"""Strategies for choosing which 10-item trade-up combinations to evaluate.

The naive approach (enumerate every C(N,10) subset) explodes for large
inventories. We use a small set of heuristics that surface the trade-ups most
players actually care about:

  1. Already-owned trade-ups: for each (rarity, stattrak) bucket, find every
     way to form 10 inputs entirely from a single collection that you already
     own enough of. Cheapest 10 from that collection.

  2. Greedy by collection mix: for each viable (rarity, stattrak) bucket,
     consider single-collection inputs (cheapest 10) AND simple two-collection
     mixes that improve EV. Skip exhaustive enumeration.

  3. Best-EV / best-WinRate: re-rank the candidates from (1) and (2) by the
     selected metric.

This is a deliberate trade-off: optimal mixed-collection trade-ups can be
missed, but the runtime is bounded and the rankings cover the cases users
actually use day-to-day.
"""
from __future__ import annotations

from collections import defaultdict
from itertools import combinations
from typing import Iterable

from .analyzer import InputItem, TradeUpResult, analyze_trade_up
from .collections import RARITY_LADDER, SkinDB, next_rarity


# Caps so the analyzer stays responsive on large inventories.
MAX_TWO_COLLECTION_PAIRS = 50      # per (rarity, stattrak) bucket
MAX_RESULTS_PER_TAB = 50


def _bucket(items: list[InputItem]) -> dict[tuple[str, bool], list[InputItem]]:
    """Group items by (rarity_id, is_stattrak)."""
    out: dict[tuple[str, bool], list[InputItem]] = defaultdict(list)
    for it in items:
        if next_rarity(it.skin.rarity_id) is None:
            continue  # Covert / unknown — can't trade up
        out[(it.skin.rarity_id, it.is_stattrak)].append(it)
    return out


def _by_collection(items: list[InputItem]) -> dict[str, list[InputItem]]:
    out: dict[str, list[InputItem]] = defaultdict(list)
    for it in items:
        out[it.collection_id].append(it)
    return out


def _cheapest_n(items: list[InputItem], n: int) -> list[InputItem] | None:
    if len(items) < n:
        return None
    return sorted(items, key=lambda i: i.price)[:n]


def already_owned_candidates(
    db: SkinDB, items: list[InputItem], price_lookup
) -> list[TradeUpResult]:
    """Single-collection trade-ups using ONLY items already in the inventory."""
    results: list[TradeUpResult] = []
    for (_rid, _st), pool in _bucket(items).items():
        for cid, group in _by_collection(pool).items():
            chosen = _cheapest_n(group, 10)
            if chosen is None:
                continue
            r = analyze_trade_up(db, chosen, price_lookup)
            if r is not None:
                results.append(r)
    return results


def two_collection_mix_candidates(
    db: SkinDB, items: list[InputItem], price_lookup
) -> list[TradeUpResult]:
    """Try simple 5+5 / 7+3 / 9+1 mixes between the two cheapest collections per
    bucket. This catches the common "your bad collection inputs improve when
    mixed with one input from a profitable collection" case without exploding."""
    results: list[TradeUpResult] = []
    for (_rid, _st), pool in _bucket(items).items():
        coll_groups = _by_collection(pool)
        # Only consider collections with >= 1 item
        coll_avg_price = sorted(
            coll_groups.items(),
            key=lambda kv: sum(i.price for i in kv[1]) / max(1, len(kv[1])),
        )
        # Take up to top 5 cheapest collections, pair them up
        top = [c for c, g in coll_avg_price[:5] if len(g) >= 1]
        seen: set[tuple] = set()
        evaluated = 0
        for ca, cb in combinations(top, 2):
            ga = sorted(coll_groups[ca], key=lambda i: i.price)
            gb = sorted(coll_groups[cb], key=lambda i: i.price)
            for k in (1, 2, 3, 5, 7, 9):
                if k > len(ga) or (10 - k) > len(gb):
                    continue
                chosen = ga[:k] + gb[:10 - k]
                key = tuple(sorted(it.asset_id for it in chosen))
                if key in seen:
                    continue
                seen.add(key)
                r = analyze_trade_up(db, chosen, price_lookup)
                if r is not None:
                    results.append(r)
                evaluated += 1
                if evaluated >= MAX_TWO_COLLECTION_PAIRS:
                    break
            if evaluated >= MAX_TWO_COLLECTION_PAIRS:
                break
    return results


def cheapest_ten_per_bucket_candidates(
    db: SkinDB, items: list[InputItem], price_lookup
) -> list[TradeUpResult]:
    """For each (rarity, stattrak) bucket with >= 10 items, take the cheapest 10
    regardless of collection. This catches 3+-collection mixes and guarantees
    that *some* candidate surfaces for any viable bucket."""
    results: list[TradeUpResult] = []
    for _bk, pool in _bucket(items).items():
        if len(pool) < 10:
            continue
        chosen = sorted(pool, key=lambda i: i.price)[:10]
        r = analyze_trade_up(db, chosen, price_lookup)
        if r is not None:
            results.append(r)
    return results


def all_candidates(
    db: SkinDB, items: list[InputItem], price_lookup
) -> list[TradeUpResult]:
    seen_keys: set[tuple] = set()
    out: list[TradeUpResult] = []
    for r in (already_owned_candidates(db, items, price_lookup)
              + two_collection_mix_candidates(db, items, price_lookup)
              + cheapest_ten_per_bucket_candidates(db, items, price_lookup)):
        key = tuple(sorted(i.asset_id for i in r.inputs))
        if key in seen_keys:
            continue
        seen_keys.add(key)
        out.append(r)
    return out


# ------- Ranking strategies -----------------------------------------------

def rank_by_ev(results: Iterable[TradeUpResult]) -> list[TradeUpResult]:
    return sorted(results, key=lambda r: r.profit_expected, reverse=True)[:MAX_RESULTS_PER_TAB]


def rank_by_win_rate(results: Iterable[TradeUpResult]) -> list[TradeUpResult]:
    # Ties broken by EV
    return sorted(
        results,
        key=lambda r: (r.profit_probability, r.profit_expected),
        reverse=True,
    )[:MAX_RESULTS_PER_TAB]


def rank_already_owned(results: Iterable[TradeUpResult]) -> list[TradeUpResult]:
    """Trade-ups using only inventory items, ranked by EV."""
    owned_only = [r for r in results if len(r.collections()) == 1]
    return sorted(owned_only, key=lambda r: r.profit_expected, reverse=True)[:MAX_RESULTS_PER_TAB]

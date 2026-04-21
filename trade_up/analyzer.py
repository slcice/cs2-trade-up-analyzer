"""Core CS2 trade-up math.

A trade-up contract takes 10 input skins, all of the same rarity (and all
StatTrak xor all non-StatTrak, no Souvenirs), and produces one output skin of
the next rarity drawn from the union of the inputs' collections.

Output selection:
  Each input contributes a 1/10 weight to its collection. Within the chosen
  collection, the output is drawn uniformly from the skins of the target rarity
  in that collection.

Output float:
  For each input, normalize its float to [0,1] within its own [min,max] wear
  range. Average those 10 normalized values. The output's float is then that
  average scaled into the output skin's [min,max] wear range:

      out_float = avg_norm * (out.max - out.min) + out.min
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Iterable

from .collections import SkinDB, SkinDef, next_rarity, wear_for_float


@dataclass(frozen=True)
class InputItem:
    """An item the user owns and could put into a trade-up."""
    asset_id: str            # Steam asset id (or any unique handle)
    skin: SkinDef            # The base skin definition
    float_value: float       # Actual float of this specific item
    is_stattrak: bool        # StatTrak status
    price: float             # USD market price for this exact item
    market_hash_name: str    # For display / lookup

    @property
    def collection_id(self) -> str:
        # If the skin is in multiple collections (rare but happens with
        # community capsules), prefer the first.
        return self.skin.collection_ids[0]

    @property
    def normalized_float(self) -> float:
        lo, hi = self.skin.min_float, self.skin.max_float
        if hi <= lo:
            return 0.0
        return max(0.0, min(1.0, (self.float_value - lo) / (hi - lo)))


@dataclass
class Outcome:
    """One possible result of a trade-up."""
    skin: SkinDef
    probability: float        # 0..1
    output_float: float
    output_wear: str
    output_market_hash_name: str
    output_price: float       # USD


@dataclass
class TradeUpResult:
    inputs: list[InputItem]
    rarity_id: str
    is_stattrak: bool
    input_cost: float                # Sum of input prices
    avg_normalized_float: float
    outcomes: list[Outcome]          # All possible output skins
    expected_value: float            # E[output_price]
    profit_probability: float        # P(output_price > input_cost)
    profit_expected: float           # EV - input_cost (negative if losing)

    def collections(self) -> dict[str, int]:
        c: dict[str, int] = {}
        for it in self.inputs:
            c[it.collection_id] = c.get(it.collection_id, 0) + 1
        return c


# ------- Pure math helpers -------------------------------------------------

def compute_avg_normalized_float(inputs: Iterable[InputItem]) -> float:
    items = list(inputs)
    if not items:
        return 0.0
    return sum(i.normalized_float for i in items) / len(items)


def scale_output_float(avg_norm: float, out_skin: SkinDef) -> float:
    return avg_norm * (out_skin.max_float - out_skin.min_float) + out_skin.min_float


def compute_outcomes(
    db: SkinDB,
    inputs: list[InputItem],
    is_stattrak: bool,
    price_lookup,
) -> tuple[list[Outcome], float]:
    """Compute (outcomes, avg_norm_float) for a trade-up.

    `price_lookup(market_hash_name) -> float | None` returns USD price for an
    output skin in its specific wear (and StatTrak-ness). Missing prices count
    as 0 (neutral, to avoid wildly inflating EV with unknowns).
    """
    avg_norm = compute_avg_normalized_float(inputs)
    coll_counts: dict[str, int] = {}
    for it in inputs:
        coll_counts[it.collection_id] = coll_counts.get(it.collection_id, 0) + 1
    n = len(inputs)

    outcomes: list[Outcome] = []
    for cid, cnt in coll_counts.items():
        out_pool = db.outputs_for(cid, inputs[0].skin.rarity_id)
        if not out_pool:
            # No outputs for this collection at next tier — Valve's trade-up
            # contract still requires every input collection to have an output.
            # If any collection has no outputs, the contract is invalid.
            return [], avg_norm
        per_skin_p = (cnt / n) * (1.0 / len(out_pool))
        for sk in out_pool:
            out_f = scale_output_float(avg_norm, sk)
            wear = wear_for_float(out_f)
            mhn = sk.market_hash_name(wear, stattrak=is_stattrak)
            price = price_lookup(mhn) or 0.0
            outcomes.append(Outcome(
                skin=sk,
                probability=per_skin_p,
                output_float=out_f,
                output_wear=wear,
                output_market_hash_name=mhn,
                output_price=price,
            ))
    return outcomes, avg_norm


def analyze_trade_up(
    db: SkinDB,
    inputs: list[InputItem],
    price_lookup,
) -> TradeUpResult | None:
    """Validate a 10-item input set and return a TradeUpResult, or None if invalid."""
    if len(inputs) != 10:
        return None
    rarity_ids = {it.skin.rarity_id for it in inputs}
    if len(rarity_ids) != 1:
        return None
    rarity_id = next(iter(rarity_ids))
    if next_rarity(rarity_id) is None:
        return None  # Covert (or unknown) — can't trade up
    st_set = {it.is_stattrak for it in inputs}
    if len(st_set) != 1:
        return None
    is_st = next(iter(st_set))

    outcomes, avg_norm = compute_outcomes(db, inputs, is_st, price_lookup)
    if not outcomes:
        return None

    input_cost = sum(it.price for it in inputs)
    ev = sum(o.probability * o.output_price for o in outcomes)
    win_p = sum(o.probability for o in outcomes if o.output_price > input_cost)

    return TradeUpResult(
        inputs=list(inputs),
        rarity_id=rarity_id,
        is_stattrak=is_st,
        input_cost=input_cost,
        avg_normalized_float=avg_norm,
        outcomes=outcomes,
        expected_value=ev,
        profit_probability=win_p,
        profit_expected=ev - input_cost,
    )

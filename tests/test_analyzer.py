"""Unit tests for trade-up math.

These use the bundled sample dataset (data/skins_sample.json) so they run
offline without hitting the network.
"""
from __future__ import annotations

import json
import math
from pathlib import Path

import pytest

from trade_up.analyzer import (
    InputItem,
    analyze_trade_up,
    compute_avg_normalized_float,
    scale_output_float,
)
from trade_up.collections import SkinDB, next_rarity, wear_for_float

SAMPLE = Path(__file__).resolve().parent.parent / "data" / "skins_sample.json"


@pytest.fixture(scope="module")
def db() -> SkinDB:
    with open(SAMPLE) as f:
        return SkinDB(json.load(f))


def _make_input(db: SkinDB, name: str, float_value: float, price: float,
                is_st: bool = False, asset_id: str | None = None) -> InputItem:
    skin = db.by_name[name]
    mhn = skin.market_hash_name(wear_for_float(float_value), stattrak=is_st)
    return InputItem(
        asset_id=asset_id or f"{name}-{float_value}",
        skin=skin,
        float_value=float_value,
        is_stattrak=is_st,
        price=price,
        market_hash_name=mhn,
    )


def test_next_rarity_ladder():
    assert next_rarity("rarity_common_weapon") == "rarity_uncommon_weapon"
    assert next_rarity("rarity_mythical_weapon") == "rarity_legendary_weapon"
    assert next_rarity("rarity_ancient_weapon") is None   # Covert, top tier
    assert next_rarity("rarity_unknown_garbage") is None


def test_wear_buckets():
    assert wear_for_float(0.02) == "Factory New"
    assert wear_for_float(0.10) == "Minimal Wear"
    assert wear_for_float(0.30) == "Field-Tested"
    assert wear_for_float(0.40) == "Well-Worn"
    assert wear_for_float(0.60) == "Battle-Scarred"


def test_normalized_float_math():
    # Skin with range 0.06-0.80 at float 0.43 -> normalized = (0.43-0.06)/0.74
    # = 0.5
    class _FakeSkin:
        min_float = 0.06
        max_float = 0.80
        collection_ids = ("c",)
        id = "x"
        rarity_id = "rarity_common_weapon"
    it = InputItem(
        asset_id="a", skin=_FakeSkin(), float_value=0.43,
        is_stattrak=False, price=0.10, market_hash_name="x",
    )
    assert math.isclose(it.normalized_float, 0.5, rel_tol=1e-6)


def test_scale_output_float_roundtrip(db: SkinDB):
    out_skin = db.by_name["MAC-10 | Indigo"]  # 0.00 - 0.60
    assert math.isclose(scale_output_float(0.0, out_skin), 0.00)
    assert math.isclose(scale_output_float(1.0, out_skin), 0.60)
    assert math.isclose(scale_output_float(0.5, out_skin), 0.30)


def test_consumer_grade_tradeup_probabilities_single_collection(db: SkinDB):
    # 10 inputs all from The Dust Collection, Consumer Grade ->
    # one output at Industrial Grade from that collection.
    # Only one Industrial skin exists in the sample Dust collection (MAC-10 Indigo),
    # so P(that output) must be 1.0.
    inputs = [
        _make_input(db, "MP9 | Storm", 0.15, 0.10, asset_id=f"s{i}")
        for i in range(5)
    ] + [
        _make_input(db, "Glock-18 | Sand Dune", 0.20, 0.08, asset_id=f"g{i}")
        for i in range(5)
    ]

    def price_lookup(_mhn: str) -> float:
        return 0.50  # constant output price

    result = analyze_trade_up(db, inputs, price_lookup)
    assert result is not None
    assert len(result.outcomes) == 1
    assert math.isclose(sum(o.probability for o in result.outcomes), 1.0, rel_tol=1e-9)
    assert math.isclose(result.outcomes[0].probability, 1.0, rel_tol=1e-9)
    assert math.isclose(result.expected_value, 0.50, rel_tol=1e-9)
    assert math.isclose(result.input_cost, 0.10 * 5 + 0.08 * 5)


def test_mixed_rarity_rejected(db: SkinDB):
    inputs = [
        _make_input(db, "MP9 | Storm", 0.15, 0.10, asset_id=f"s{i}")
        for i in range(9)
    ] + [_make_input(db, "MAC-10 | Indigo", 0.10, 0.20, asset_id="m")]  # industrial
    assert analyze_trade_up(db, inputs, lambda _n: 0.0) is None


def test_mixed_stattrak_rejected(db: SkinDB):
    # MP9 Storm doesn't have ST but let's flip one manually to test guard.
    inputs = [
        _make_input(db, "MP9 | Storm", 0.15, 0.10, asset_id=f"s{i}")
        for i in range(9)
    ] + [_make_input(db, "MP9 | Storm", 0.15, 0.10, is_st=True, asset_id="stT")]
    assert analyze_trade_up(db, inputs, lambda _n: 0.0) is None


def test_mil_spec_two_collection_mix(db: SkinDB):
    # Both collections have Mil-Spec ONLY in Phoenix (P90 Trigon, SG 553 Pulse).
    # Since sample dataset only has Phoenix at Mil-Spec, use it as single
    # collection -> 2 possible outputs, each 50% probability.
    inputs = [
        _make_input(db, "P90 | Trigon", 0.10, 1.00, asset_id=f"p{i}")
        for i in range(10)
    ]

    def price_lookup(mhn: str) -> float:
        # AK Redline (Restricted) — say $15 for FT, MP7 Skulls — say $5
        if "AK-47 | Redline" in mhn:
            return 15.00
        if "MP7 | Skulls" in mhn:
            return 5.00
        return 0.0

    result = analyze_trade_up(db, inputs, price_lookup)
    assert result is not None
    assert len(result.outcomes) == 2
    for o in result.outcomes:
        assert math.isclose(o.probability, 0.5, rel_tol=1e-9)
    # EV = 0.5 * 15 + 0.5 * 5 = 10
    assert math.isclose(result.expected_value, 10.0, rel_tol=1e-9)
    # Cost = 10 * 1.00 = 10 -> profit = 0
    assert math.isclose(result.profit_expected, 0.0, rel_tol=1e-9)
    # Win rate: AK Redline outcome > input_cost (15 > 10) -> 50%
    assert math.isclose(result.profit_probability, 0.5, rel_tol=1e-9)


def test_covert_cannot_trade_up(db: SkinDB):
    # Force-construct a fake ancient-rarity (Covert) skin def via monkey-patch
    from trade_up.collections import SkinDef
    fake = SkinDef(
        id="fk", name="Fake Covert", weapon="AK-47",
        rarity_id="rarity_ancient_weapon", rarity_name="Covert",
        min_float=0.0, max_float=1.0,
        stattrak_available=True, souvenir_available=False,
        collection_ids=("collection-set-phoenix",),
        collection_names=("Phoenix",),
    )
    inputs = [
        InputItem(
            asset_id=f"c{i}", skin=fake, float_value=0.2,
            is_stattrak=False, price=100.0,
            market_hash_name="Fake Covert (Field-Tested)",
        )
        for i in range(10)
    ]
    assert analyze_trade_up(db, inputs, lambda _n: 0.0) is None


def test_wrong_input_count_rejected(db: SkinDB):
    inputs = [
        _make_input(db, "MP9 | Storm", 0.15, 0.10, asset_id=f"s{i}")
        for i in range(9)   # only 9
    ]
    assert analyze_trade_up(db, inputs, lambda _n: 0.0) is None


def test_avg_normalized_float_is_mean():
    class _FakeSkin:
        min_float = 0.0
        max_float = 1.0
        collection_ids = ("c",)
        id = "x"
        rarity_id = "rarity_common_weapon"
    values = [0.1, 0.2, 0.3, 0.4, 0.5, 0.6, 0.7, 0.8, 0.9, 1.0]
    items = [
        InputItem(
            asset_id=f"a{i}", skin=_FakeSkin(), float_value=v,
            is_stattrak=False, price=0.0, market_hash_name="x",
        ) for i, v in enumerate(values)
    ]
    assert math.isclose(compute_avg_normalized_float(items), sum(values)/10)

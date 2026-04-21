"""Indexed view over the CS2 skin dataset for trade-up calculations.

A trade-up takes 10 skins of the same rarity from collections C1..Cn
(possibly the same collection) and produces one skin of the next rarity
chosen from the same collections. This module provides fast lookups for:

  - what skins exist at a given (collection, rarity)
  - the next rarity tier above a given rarity
  - whether a skin is eligible for use as a trade-up input
"""
from __future__ import annotations

from dataclasses import dataclass
from functools import cached_property
from typing import Iterable

from .data_loader import load_skins

# Rarity ladder, from low to high. Indices are used to find "next tier".
# Note: knife/glove rarities ("Extraordinary", "Contraband") are intentionally
# absent — they cannot be produced by or used in a normal weapon trade-up.
RARITY_LADDER = [
    "rarity_common_weapon",      # Consumer Grade   (white)
    "rarity_uncommon_weapon",    # Industrial Grade (light blue)
    "rarity_rare_weapon",        # Mil-Spec Grade   (blue)
    "rarity_mythical_weapon",    # Restricted       (purple)
    "rarity_legendary_weapon",   # Classified       (pink)
    "rarity_ancient_weapon",     # Covert           (red) — top, no trade-up
]

RARITY_DISPLAY = {
    "rarity_common_weapon": "Consumer Grade",
    "rarity_uncommon_weapon": "Industrial Grade",
    "rarity_rare_weapon": "Mil-Spec Grade",
    "rarity_mythical_weapon": "Restricted",
    "rarity_legendary_weapon": "Classified",
    "rarity_ancient_weapon": "Covert",
}


def next_rarity(rarity_id: str) -> str | None:
    """Return the rarity_id one tier above, or None if at top / unknown."""
    if rarity_id not in RARITY_LADDER:
        return None
    idx = RARITY_LADDER.index(rarity_id)
    if idx + 1 >= len(RARITY_LADDER):
        return None
    return RARITY_LADDER[idx + 1]


@dataclass(frozen=True)
class SkinDef:
    """A normalized view of a single skin definition."""
    id: str
    name: str               # e.g. "AK-47 | Redline"
    weapon: str             # e.g. "AK-47"
    rarity_id: str          # e.g. "rarity_mythical_weapon"
    rarity_name: str        # e.g. "Restricted"
    min_float: float
    max_float: float
    stattrak_available: bool
    souvenir_available: bool
    collection_ids: tuple[str, ...]
    collection_names: tuple[str, ...]
    image_url: str = ""
    rarity_color: str = ""

    def market_hash_name(self, wear: str, stattrak: bool = False) -> str:
        prefix = "StatTrak\u2122 " if stattrak else ""
        return f"{prefix}{self.name} ({wear})"


# Wear bucket ranges used by the Steam Market for naming
WEAR_BUCKETS = [
    ("Factory New",   0.00, 0.07),
    ("Minimal Wear",  0.07, 0.15),
    ("Field-Tested",  0.15, 0.38),
    ("Well-Worn",     0.38, 0.45),
    ("Battle-Scarred",0.45, 1.00),
]


def wear_for_float(f: float) -> str:
    """Return the wear-bucket name for a float value, clamped to skin's range
    by the caller if needed."""
    for name, lo, hi in WEAR_BUCKETS:
        if f < hi:
            return name
    return WEAR_BUCKETS[-1][0]


class SkinDB:
    """Indexed access to all skins."""

    def __init__(self, skins_raw: list[dict] | None = None):
        raw = skins_raw if skins_raw is not None else load_skins()
        defs: list[SkinDef] = []
        for s in raw:
            try:
                rarity = s.get("rarity") or {}
                rid = rarity.get("id")
                if not rid or rid not in RARITY_LADDER:
                    # Knife/glove/agent/etc — skip for trade-up purposes
                    continue
                cols = s.get("collections") or []
                if not cols:
                    # Skin not part of any collection (e.g. case-only) — skip
                    continue
                weapon = (s.get("weapon") or {}).get("name", "")
                if not weapon:
                    continue
                defs.append(SkinDef(
                    id=s["id"],
                    name=s.get("name", ""),
                    weapon=weapon,
                    rarity_id=rid,
                    rarity_name=rarity.get("name", RARITY_DISPLAY.get(rid, rid)),
                    min_float=float(s.get("min_float", 0.0) or 0.0),
                    max_float=float(s.get("max_float", 1.0) or 1.0),
                    stattrak_available=bool(s.get("stattrak", False)),
                    souvenir_available=bool(s.get("souvenir", False)),
                    collection_ids=tuple(c["id"] for c in cols if c.get("id")),
                    collection_names=tuple(c["name"] for c in cols if c.get("name")),
                    image_url=s.get("image", "") or "",
                    rarity_color=rarity.get("color", "") or "",
                ))
            except (KeyError, TypeError, ValueError):
                continue
        self._skins: list[SkinDef] = defs

    @cached_property
    def by_id(self) -> dict[str, SkinDef]:
        return {s.id: s for s in self._skins}

    @cached_property
    def by_name(self) -> dict[str, SkinDef]:
        # NB: byMykel data has duplicate "name" entries when a skin appears in
        # multiple collections — last write wins for lookup, but the collection
        # info is preserved on the SkinDef.
        return {s.name: s for s in self._skins}

    @cached_property
    def by_collection_rarity(self) -> dict[tuple[str, str], list[SkinDef]]:
        idx: dict[tuple[str, str], list[SkinDef]] = {}
        for s in self._skins:
            for cid in s.collection_ids:
                idx.setdefault((cid, s.rarity_id), []).append(s)
        return idx

    def all(self) -> list[SkinDef]:
        return list(self._skins)

    def outputs_for(self, collection_id: str, input_rarity_id: str) -> list[SkinDef]:
        """Skins produced when trading up inputs of (collection, rarity)."""
        nxt = next_rarity(input_rarity_id)
        if nxt is None:
            return []
        return list(self.by_collection_rarity.get((collection_id, nxt), []))

    def find_by_market_hash_name(self, mhn: str) -> tuple[SkinDef | None, str | None, bool]:
        """Parse a market_hash_name into (skin_def, wear, is_stattrak).

        Examples:
          "AK-47 | Redline (Field-Tested)"           -> (skin, "Field-Tested", False)
          "StatTrak\u2122 AK-47 | Redline (Minimal Wear)" -> (skin, "Minimal Wear", True)
        """
        s = mhn
        is_st = False
        if s.startswith("StatTrak\u2122 "):
            is_st = True
            s = s[len("StatTrak\u2122 "):]
        if s.startswith("Souvenir "):
            return None, None, False  # ineligible for trade-up
        wear = None
        if s.endswith(")") and "(" in s:
            base, _, rest = s.rpartition(" (")
            wear = rest[:-1]
            s = base
        return self.by_name.get(s), wear, is_st

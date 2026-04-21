"""Fetch a user's CS2 (appid 730) inventory from Steam.

The endpoint https://steamcommunity.com/inventory/{steamid}/730/2 returns
the full public inventory as JSON. For each asset we build an inspect link so
CSFloat can return the float value.

Inventory items whose market_hash_name contains "Souvenir" or "Case" or which
aren't marketable are skipped; they can't be used in trade-ups.
"""
from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from typing import Any
from urllib.parse import quote

import requests

log = logging.getLogger(__name__)

INV_URL = "https://steamcommunity.com/inventory/{steamid}/730/2"


@dataclass
class InventoryItem:
    asset_id: str
    class_id: str
    instance_id: str
    market_hash_name: str
    inspect_link: str | None
    marketable: bool
    tradable: bool
    icon_url: str


def _build_inspect_link(template: str, steamid: str, asset_id: str) -> str | None:
    """Replace Steam placeholders in an inspect action link template."""
    if not template:
        return None
    link = template.replace("%owner_steamid%", steamid).replace("%assetid%", asset_id)
    # Some items have listing-based inspect links — those require a listing id
    # we don't have. Skip them.
    if "%listingid%" in link:
        return None
    return link


def _extract_inspect_template(actions: list[dict[str, Any]] | None) -> str | None:
    if not actions:
        return None
    for a in actions:
        link = a.get("link") or ""
        if "+csgo_econ_action_preview" in link:
            return link
    return None


class InventoryFetchError(Exception):
    """Raised when Steam refuses to return the inventory."""


def fetch_inventory(steamid64: str, count: int = 2000, timeout: int = 30) -> list[InventoryItem]:
    """Fetch a public CS2 inventory.

    Raises InventoryFetchError with a human-friendly reason on failure.
    """
    # A browser-ish header set; Steam sometimes 400s bare-bones requests.
    headers = {
        "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
                      "AppleWebKit/537.36 (KHTML, like Gecko) "
                      "Chrome/124.0 Safari/537.36",
        "Accept": "application/json, text/javascript, */*; q=0.01",
        "Accept-Language": "en-US,en;q=0.9",
        "Referer": f"https://steamcommunity.com/profiles/{steamid64}/inventory/",
        "X-Requested-With": "XMLHttpRequest",
    }
    params = {"l": "english", "count": count}
    r = requests.get(
        INV_URL.format(steamid=steamid64),
        params=params, headers=headers, timeout=timeout,
    )
    if r.status_code == 403:
        raise InventoryFetchError(
            "Steam returned 403: your inventory (or profile) is not public. "
            "Set both Profile and Inventory to Public in Steam privacy settings."
        )
    if r.status_code == 400:
        # Steam uses 400 for a grab-bag of issues. Most commonly:
        #   - profile privacy is not fully public (sometimes this leaks 400 instead of 403)
        #   - the account doesn't have CS2 in its library
        #   - rate limit after too many recent requests
        raise InventoryFetchError(
            "Steam returned 400. Likely causes: (a) your Steam profile is not set to Public "
            "(setting just Inventory to Public is not always enough — try making your whole profile "
            "Public too), (b) the account doesn't own CS2, or (c) you've been temporarily rate-limited "
            "(wait 5 minutes). "
            f"Raw response (first 200 chars): {r.text[:200]!r}"
        )
    if r.status_code == 429:
        raise InventoryFetchError(
            "Steam returned 429 (rate limited). Wait a few minutes and try again."
        )
    r.raise_for_status()
    try:
        data = r.json()
    except ValueError:
        raise InventoryFetchError(
            f"Steam returned non-JSON (status {r.status_code}). First 200 chars: {r.text[:200]!r}"
        )
    if data is None:
        # Steam sometimes returns null for private inventories
        raise InventoryFetchError(
            "Steam returned null. The inventory is likely private or empty."
        )
    assets = data.get("assets") or []
    descs = data.get("descriptions") or []

    # Build (classid, instanceid) -> description map
    desc_map: dict[tuple[str, str], dict[str, Any]] = {}
    for d in descs:
        desc_map[(str(d["classid"]), str(d.get("instanceid", "0")))] = d

    items: list[InventoryItem] = []
    for a in assets:
        key = (str(a["classid"]), str(a.get("instanceid", "0")))
        d = desc_map.get(key)
        if not d:
            continue
        mhn = d.get("market_hash_name") or d.get("market_name") or ""
        # Quick skip filters
        if mhn.startswith("Souvenir "):
            continue
        if d.get("type", "").lower().endswith("container"):
            continue
        tradable = bool(d.get("tradable", 0))
        marketable = bool(d.get("marketable", 0))
        tmpl = _extract_inspect_template(d.get("actions"))
        link = _build_inspect_link(tmpl, steamid64, str(a["assetid"])) if tmpl else None
        items.append(InventoryItem(
            asset_id=str(a["assetid"]),
            class_id=str(a["classid"]),
            instance_id=str(a.get("instanceid", "0")),
            market_hash_name=mhn,
            inspect_link=link,
            marketable=marketable,
            tradable=tradable,
            icon_url=d.get("icon_url", ""),
        ))
    return items


# Market-hash-name parser for StatTrak / wear is in collections.py;
# this module only fetches raw items. Joining happens in the app layer.

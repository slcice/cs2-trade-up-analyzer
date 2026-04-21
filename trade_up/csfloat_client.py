"""Client for the CSFloat API.

Two endpoints we rely on:

  - Float lookup by inspect link:
      GET https://api.csfloat.com/?url=<steam_inspect_link>
    Returns item info including the exact float (iteminfo.floatvalue).

  - Market listings / pricing:
      GET https://csfloat.com/api/v1/listings?market_hash_name=<name>&sort_by=lowest_price&limit=1
    The cheapest active listing's price (in cents) is used as a live market
    price. This is closer to actual sale value than Steam Market pricing.

Both endpoints accept an optional Bearer API key for higher rate limits. Keys
are free — users generate one at https://csfloat.com under account settings.

All lookups are cached to disk; floats are effectively permanent (skins never
re-float), prices are cached with a short TTL.
"""
from __future__ import annotations

import logging
import os
import time
import urllib.parse
from pathlib import Path
from typing import Any

import requests

from .cache import JSONFileCache

log = logging.getLogger(__name__)

FLOAT_ENDPOINT = "https://api.csfloat.com/"
LISTINGS_ENDPOINT = "https://csfloat.com/api/v1/listings"


class CSFloatClient:
    def __init__(
        self,
        api_key: str | None = None,
        cache_dir: str | Path = ".cache",
        float_ttl: int = 60 * 60 * 24 * 30,     # 30 days
        price_ttl: int = 60 * 60,               # 1 hour
        min_interval_s: float = 0.25,           # polite throttle
    ):
        self.api_key = api_key or os.getenv("CSFLOAT_API_KEY") or None
        self.float_cache = JSONFileCache(Path(cache_dir) / "csfloat_floats.json")
        self.price_cache = JSONFileCache(Path(cache_dir) / "csfloat_prices.json")
        self.float_ttl = float_ttl
        self.price_ttl = price_ttl
        self._min_interval = min_interval_s
        self._last_call = 0.0
        # If CSFloat is blocked by Cloudflare from our egress IP (common on
        # cloud hosts), every request is a wasted ~1s round-trip before
        # falling back to Steam. After the first 403/503 we stop trying for
        # the lifetime of this process.
        self._blocked = False

    def _headers(self) -> dict[str, str]:
        h = {"User-Agent": "cs2-trade-up-analyzer/0.1"}
        if self.api_key:
            h["Authorization"] = self.api_key  # CSFloat accepts bare key
        return h

    def _throttle(self) -> None:
        delta = time.monotonic() - self._last_call
        if delta < self._min_interval:
            time.sleep(self._min_interval - delta)
        self._last_call = time.monotonic()

    # -------- Float lookup ------------------------------------------------

    def get_float(self, inspect_link: str) -> dict[str, Any] | None:
        """Return {floatvalue, paintseed, paintindex, ...} or None."""
        cached = self.float_cache.get(inspect_link, self.float_ttl)
        if cached is not None:
            return cached
        self._throttle()
        try:
            r = requests.get(
                FLOAT_ENDPOINT,
                params={"url": inspect_link},
                headers=self._headers(),
                timeout=20,
            )
        except requests.RequestException as e:
            log.warning("CSFloat float lookup failed: %s", e)
            return None
        if r.status_code != 200:
            log.warning("CSFloat float %s: %s", r.status_code, r.text[:200])
            return None
        data = r.json().get("iteminfo") or {}
        # Keep just the fields we care about
        clean = {
            "floatvalue": data.get("floatvalue"),
            "paintseed": data.get("paintseed"),
            "paintindex": data.get("paintindex"),
            "min": data.get("min"),
            "max": data.get("max"),
            "rarity_name": data.get("rarity_name"),
            "full_item_name": data.get("full_item_name"),
        }
        if clean["floatvalue"] is None:
            return None
        self.float_cache.set(inspect_link, clean)
        return clean

    # -------- Price lookup ------------------------------------------------

    def get_price_usd(self, market_hash_name: str) -> float | None:
        """Return cheapest active listing price in USD, or None."""
        cached = self.price_cache.get(market_hash_name, self.price_ttl)
        if cached is not None:
            return cached.get("price_usd")
        if self._blocked:
            return None
        self._throttle()
        try:
            r = requests.get(
                LISTINGS_ENDPOINT,
                params={
                    "market_hash_name": market_hash_name,
                    "sort_by": "lowest_price",
                    "limit": 1,
                    "type": "buy_now",
                },
                headers=self._headers(),
                timeout=20,
            )
        except requests.RequestException as e:
            log.warning("CSFloat price lookup failed: %s", e)
            return None
        if r.status_code in (401, 403, 503):
            # Cloudflare challenge / auth rejection — give up for this process.
            log.warning(
                "CSFloat appears blocked from this host (status %s). "
                "Falling back to Steam Market for all subsequent lookups.",
                r.status_code,
            )
            self._blocked = True
            return None
        if r.status_code != 200:
            log.warning("CSFloat price %s: %s", r.status_code, r.text[:200])
            return None
        payload = r.json()
        listings = payload.get("data") if isinstance(payload, dict) else payload
        if not listings:
            self.price_cache.set(market_hash_name, {"price_usd": None})
            return None
        # Prices are in cents
        cents = listings[0].get("price")
        price = None if cents is None else cents / 100.0
        self.price_cache.set(market_hash_name, {"price_usd": price})
        return price


# ---- Steam Market fallback ------------------------------------------------

# Steam Market aggressively rate-limits. On a cloud-hosted deployment (where
# many users may share an egress IP) bursts of requests get 429'd. We retry
# with exponential backoff and set browser-like headers.
_STEAM_BROWSER_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/124.0.0.0 Safari/537.36"
    ),
    "Accept": "application/json, text/javascript, */*; q=0.01",
    "Accept-Language": "en-US,en;q=0.9",
    "X-Requested-With": "XMLHttpRequest",
    "Referer": "https://steamcommunity.com/market/",
}


def steam_market_price_usd(
    market_hash_name: str,
    timeout: int = 10,
    max_retries: int = 3,
) -> float | None:
    """Fetch the lowest Steam Market price in USD as a fallback/second opinion.

    Handles Steam's rate-limiting: on 429 we sleep and retry with exponential
    backoff (up to max_retries). Browser-like headers reduce the odds of
    being flagged as a bot.
    """
    url = "https://steamcommunity.com/market/priceoverview/"
    backoff = 1.5
    for attempt in range(max_retries + 1):
        try:
            r = requests.get(
                url,
                params={
                    "appid": 730,
                    "currency": 1,  # USD
                    "market_hash_name": market_hash_name,
                },
                headers=_STEAM_BROWSER_HEADERS,
                timeout=timeout,
            )
        except requests.RequestException:
            return None
        if r.status_code == 429 and attempt < max_retries:
            # Respect Steam's Retry-After header if present, else backoff.
            ra = r.headers.get("Retry-After")
            try:
                sleep_s = float(ra) if ra else backoff
            except ValueError:
                sleep_s = backoff
            time.sleep(min(sleep_s, 10.0))
            backoff *= 2
            continue
        if r.status_code != 200:
            return None
        try:
            data = r.json()
        except ValueError:
            return None
        if not data.get("success"):
            return None
        for key in ("lowest_price", "median_price"):
            raw = data.get(key) or ""
            if raw.startswith("$"):
                try:
                    return float(raw[1:].replace(",", ""))
                except ValueError:
                    pass
        return None
    return None

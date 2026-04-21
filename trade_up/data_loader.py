"""Downloads and caches the CS2 skin/collection dataset from byMykel/CSGO-API.

The dataset is bundled with the repo as a fallback (data/skins_sample.json) but
on first run we try to fetch the full dataset and cache it to data/skins.json.
"""
from __future__ import annotations

import json
import logging
import os
from pathlib import Path
from typing import Any

import requests

log = logging.getLogger(__name__)

DATA_DIR = Path(__file__).resolve().parent.parent / "data"
SKINS_FILE = DATA_DIR / "skins.json"
SAMPLE_FILE = DATA_DIR / "skins_sample.json"

# Primary: raw GitHub (most reliable, no redirects, served from github.com's CDN)
# Fallback: the GitHub Pages URL (can redirect unexpectedly)
SKINS_URL_PRIMARY = "https://raw.githubusercontent.com/ByMykel/CSGO-API/main/public/api/en/skins.json"
SKINS_URL_FALLBACK = "https://bymykel.github.io/CSGO-API/api/en/skins.json"
# Kept for backwards-compat with any external callers
SKINS_URL = SKINS_URL_PRIMARY


def ensure_dataset(force_refresh: bool = False) -> Path:
    """Return the path to the skins dataset, downloading it if needed.

    Falls back to the bundled sample if download fails and no cached copy exists.
    """
    DATA_DIR.mkdir(parents=True, exist_ok=True)

    if SKINS_FILE.exists() and not force_refresh:
        return SKINS_FILE

    last_err: Exception | None = None
    for url in (SKINS_URL_PRIMARY, SKINS_URL_FALLBACK):
        try:
            log.info("Downloading CS2 skin dataset from %s", url)
            r = requests.get(
                url,
                headers={"User-Agent": "cs2-trade-up-analyzer/0.1"},
                timeout=60,
                # Follow redirects but only within hosts that plausibly serve
                # the file — we saw bymykel.github.io redirect to a 404'ing
                # bymykel.com, so we verify the response parses as JSON.
                allow_redirects=True,
            )
            r.raise_for_status()
            parsed = r.json()
            if not isinstance(parsed, list) or not parsed:
                raise RuntimeError("downloaded skins.json did not contain a JSON array")
            SKINS_FILE.write_bytes(r.content)
            log.info("Wrote %d bytes / %d skins to %s", len(r.content), len(parsed), SKINS_FILE)
            return SKINS_FILE
        except Exception as e:  # noqa: BLE001
            log.warning("Download from %s failed: %s", url, e)
            last_err = e
    # Neither URL worked — behave like the old single-URL failure path
    try:
        raise last_err or RuntimeError("unknown download failure")
    except Exception as e:  # noqa: BLE001
        log.warning("Could not download skins dataset (%s).", e)
        # When force_refresh is True we want the caller to see the real error
        # rather than silently getting the sample back.
        if force_refresh:
            raise RuntimeError(f"Dataset download failed: {e!r}") from e
        if SAMPLE_FILE.exists():
            log.warning("Falling back to bundled sample dataset.")
            return SAMPLE_FILE
        raise RuntimeError(
            "No skins dataset available and download failed. "
            "Manually download skins.json from "
            "https://bymykel.github.io/CSGO-API/api/en/skins.json into the data/ folder."
        ) from e


def load_skins(path: Path | None = None) -> list[dict[str, Any]]:
    """Load and return the list of skin records."""
    p = path or ensure_dataset()
    with open(p, encoding="utf-8") as f:
        return json.load(f)

"""Flask app — CS2 trade-up analyzer.

Run locally:
    cp .env.example .env       # fill in FLASK_SECRET_KEY at minimum
    pip install -r requirements.txt
    python app.py

Then open http://127.0.0.1:5000 in your browser.
"""
from __future__ import annotations

import logging
import os
import secrets
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

from dotenv import load_dotenv
from flask import (Flask, jsonify, redirect, render_template, request,
                   session, url_for)
from werkzeug.middleware.proxy_fix import ProxyFix

from trade_up import auth as steam_auth
from trade_up.analyzer import InputItem
from trade_up.collections import SkinDB, wear_for_float
from trade_up.csfloat_client import CSFloatClient, steam_market_price_usd
from trade_up.rankings import (all_candidates, rank_already_owned, rank_by_ev,
                               rank_by_win_rate)
from trade_up.steam_inventory import fetch_inventory

load_dotenv()
logging.basicConfig(level=logging.INFO,
                    format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("app")

app = Flask(__name__)
app.secret_key = os.getenv("FLASK_SECRET_KEY") or secrets.token_hex(32)

# Trust X-Forwarded-* from exactly one reverse proxy (Render, Heroku, Fly, etc).
# Without this, url_for(_external=True) returns http://... behind HTTPS proxies,
# which breaks Steam's OpenID return-URL check.
app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1, x_prefix=1)

# Production hardening when deployed behind HTTPS
IS_PRODUCTION = os.getenv("FLASK_ENV", "").lower() == "production"
if IS_PRODUCTION:
    app.config.update(
        SESSION_COOKIE_SECURE=True,
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        PREFERRED_URL_SCHEME="https",
    )

# Optional override for Steam OpenID return URL. When not set, we derive it from
# the incoming request (works automatically on Render, Fly.io, localhost, etc).
APP_BASE_URL = (os.getenv("APP_BASE_URL") or "").rstrip("/") or None
CACHE_DIR = os.getenv("CACHE_DIR", ".cache")

# Singletons — built lazily on first request so startup is fast
_db: SkinDB | None = None
_csfloat: CSFloatClient | None = None


def get_db() -> SkinDB:
    global _db
    if _db is None:
        log.info("Loading skin dataset...")
        _db = SkinDB()
        log.info("Loaded %d skins", len(_db.all()))
    return _db


def get_csfloat() -> CSFloatClient:
    global _csfloat
    if _csfloat is None:
        _csfloat = CSFloatClient(
            api_key=os.getenv("CSFLOAT_API_KEY") or None,
            cache_dir=CACHE_DIR,
            float_ttl=int(os.getenv("FLOAT_CACHE_TTL_SECONDS", 60 * 60 * 24 * 7)),
            price_ttl=int(os.getenv("PRICE_CACHE_TTL_SECONDS", 60 * 60)),
        )
    return _csfloat


# ---------------------------------------------------------------------------
# Routes
# ---------------------------------------------------------------------------

@app.route("/")
def index():
    return render_template("index.html",
                           steamid=session.get("steamid"),
                           login_url=url_for("login"))


@app.route("/api/refresh-dataset", methods=["GET", "POST"])
def refresh_dataset():
    """Force re-download of the CS2 skin dataset and rebuild the in-memory DB."""
    from trade_up import data_loader
    global _db
    try:
        path = data_loader.ensure_dataset(force_refresh=True)
    except Exception as e:  # noqa: BLE001
        return jsonify({"ok": False, "error": str(e)}), 502
    _db = None  # drop cached DB so it reloads from disk on next call
    db = get_db()
    return jsonify({
        "ok": True,
        "path": str(path),
        "using_sample": "sample" in path.name,
        "skin_db_size": len(db.all()),
    })


@app.route("/api/debug")
def debug():
    """Diagnostic: inventory breakdown + skin-DB stats."""
    steamid = session.get("steamid")
    if not steamid:
        return jsonify({"error": "not signed in"}), 401
    from trade_up.data_loader import SAMPLE_FILE, SKINS_FILE
    db = get_db()
    try:
        inv = fetch_inventory(steamid)
    except Exception as e:  # noqa: BLE001
        return jsonify({"error": str(e)}), 502
    matched, unmatched = [], []
    for it in inv:
        skin, wear, is_st = db.find_by_market_hash_name(it.market_hash_name)
        if skin is None or wear is None:
            unmatched.append(it.market_hash_name)
        else:
            matched.append({
                "name": it.market_hash_name,
                "rarity": skin.rarity_id,
                "collection": skin.collection_names[0] if skin.collection_names else None,
                "stattrak": is_st,
            })

    # --- Pricing diagnostics: confirm both providers work from this env ---
    import requests as _rq
    csfloat_key = os.getenv("CSFLOAT_API_KEY") or ""
    test_name = "AK-47 | Redline (Field-Tested)"
    pricing_probe: dict = {
        "test_item": test_name,
        "csfloat_key_present": bool(csfloat_key),
        "csfloat_key_length": len(csfloat_key),
    }
    # Raw CSFloat probe — capture status + body so we can see 401/403/429 etc.
    if csfloat_key:
        try:
            resp = _rq.get(
                "https://csfloat.com/api/v1/listings",
                params={"market_hash_name": test_name,
                        "sort_by": "lowest_price", "limit": 1, "type": "buy_now"},
                headers={"Authorization": csfloat_key,
                         "User-Agent": "cs2-trade-up-analyzer/0.1"},
                timeout=15,
            )
            pricing_probe["csfloat_status"] = resp.status_code
            pricing_probe["csfloat_body_preview"] = resp.text[:300]
            try:
                data = resp.json()
                listings = data.get("data") if isinstance(data, dict) else data
                pricing_probe["csfloat_listing_count"] = (
                    len(listings) if isinstance(listings, list) else None
                )
                if isinstance(listings, list) and listings:
                    cents = listings[0].get("price")
                    pricing_probe["csfloat_price_usd"] = None if cents is None else cents / 100.0
            except Exception as je:  # noqa: BLE001
                pricing_probe["csfloat_json_error"] = str(je)
        except Exception as e:  # noqa: BLE001
            pricing_probe["csfloat_error"] = str(e)
    # Steam Market probe
    try:
        steam_price = steam_market_price_usd(test_name, timeout=8)
        pricing_probe["steam_market_price_usd"] = steam_price
    except Exception as e:  # noqa: BLE001
        pricing_probe["steam_market_error"] = str(e)

    return jsonify({
        "skin_db_size": len(db.all()),
        "skin_db_file": str(SKINS_FILE if SKINS_FILE.exists() else SAMPLE_FILE),
        "skin_db_using_sample": not SKINS_FILE.exists(),
        "inventory_total": len(inv),
        "matched_count": len(matched),
        "unmatched_count": len(unmatched),
        "matched_sample": matched[:20],
        "unmatched_sample": unmatched[:40],
        "pricing_probe": pricing_probe,
    })


@app.route("/healthz")
def healthz():
    """Lightweight health check for Render / uptime probes."""
    return jsonify({"ok": True}), 200


@app.route("/login")
def login():
    # Derive the return URL from the current request so this works on any
    # domain (localhost, Render preview, custom domain) without extra config.
    if APP_BASE_URL:
        return_to = f"{APP_BASE_URL}{url_for('login_callback')}"
        realm = APP_BASE_URL + "/"
    else:
        return_to = url_for("login_callback", _external=True)
        realm = request.host_url  # already ends in "/"
    return redirect(steam_auth.build_login_redirect(return_to, realm=realm))


@app.route("/login/callback")
def login_callback():
    steamid = steam_auth.verify_response(request.args.to_dict())
    if not steamid:
        return "Steam OpenID verification failed.", 400
    session["steamid"] = steamid
    return redirect(url_for("index"))


@app.route("/logout")
def logout():
    session.pop("steamid", None)
    return redirect(url_for("index"))


@app.route("/api/analyze", methods=["POST"])
def analyze():
    """Pull inventory, look up floats + prices, and return ranked trade-ups."""
    steamid = session.get("steamid")
    if not steamid:
        return jsonify({"error": "not signed in"}), 401

    use_csfloat_prices = bool(request.json and request.json.get("use_csfloat_prices", True))
    log.info("Analyzing inventory for %s (csfloat_prices=%s)", steamid, use_csfloat_prices)

    db = get_db()
    csfloat = get_csfloat()

    # 1) Pull inventory
    try:
        inv = fetch_inventory(steamid)
    except Exception as e:  # noqa: BLE001
        log.exception("inventory fetch failed")
        return jsonify({"error": f"inventory fetch failed: {e}"}), 502

    # 2) Match each item to a skin def + parse stattrak/wear
    parsed: list[tuple[object, object, str | None, bool]] = []  # (inv_item, skin, wear_from_name, st)
    for it in inv:
        skin, wear, is_st = db.find_by_market_hash_name(it.market_hash_name)
        if skin is None or wear is None:
            continue
        parsed.append((it, skin, wear, is_st))
    log.info("inventory: %d total, %d eligible weapons", len(inv), len(parsed))

    # 3) Look up floats in parallel (CSFloat). If no inspect link or lookup
    #    fails, fall back to the wear bucket midpoint.
    inputs: list[InputItem] = []
    name_set: set[str] = set()

    def fetch_float(item):
        if item.inspect_link is None:
            return None
        return csfloat.get_float(item.inspect_link)

    with ThreadPoolExecutor(max_workers=4) as pool:
        futures = {pool.submit(fetch_float, it): (it, sk, wr, st)
                   for (it, sk, wr, st) in parsed}
        for fut in as_completed(futures):
            it, sk, wr, st = futures[fut]
            try:
                fdata = fut.result()
            except Exception:  # noqa: BLE001
                fdata = None
            float_value: float
            if fdata and fdata.get("floatvalue") is not None:
                float_value = float(fdata["floatvalue"])
            else:
                # Midpoint of the WEAR BUCKET intersected with skin's range
                from trade_up.collections import WEAR_BUCKETS
                bucket = next((b for b in WEAR_BUCKETS if b[0] == wr), None)
                if bucket is None:
                    float_value = (sk.min_float + sk.max_float) / 2
                else:
                    lo = max(bucket[1], sk.min_float)
                    hi = min(bucket[2], sk.max_float)
                    float_value = (lo + hi) / 2
            inputs.append(InputItem(
                asset_id=it.asset_id,
                skin=sk,
                float_value=float_value,
                is_stattrak=st,
                price=0.0,  # filled in step 4
                market_hash_name=it.market_hash_name,
            ))
            name_set.add(it.market_hash_name)

    # 4) Look up prices for every distinct market_hash_name in parallel
    prices: dict[str, float] = {}

    def fetch_price(name: str) -> tuple[str, float | None]:
        if use_csfloat_prices:
            p = csfloat.get_price_usd(name)
            if p is not None:
                return name, p
        return name, steam_market_price_usd(name)

    # Low concurrency: Steam Market 429s on bursts, and CSFloat is behind
    # Cloudflare challenge on datacenter IPs — no point hammering it.
    with ThreadPoolExecutor(max_workers=2) as pool:
        for fut in as_completed([pool.submit(fetch_price, n) for n in name_set]):
            name, price = fut.result()
            if price is not None:
                prices[name] = price

    # Re-attach prices to inputs (replace placeholder InputItems)
    inputs = [InputItem(
        asset_id=i.asset_id, skin=i.skin, float_value=i.float_value,
        is_stattrak=i.is_stattrak,
        price=prices.get(i.market_hash_name, 0.0),
        market_hash_name=i.market_hash_name,
    ) for i in inputs]

    # Drop items we couldn't price (price=0 makes them look free, bad signal)
    priced = [i for i in inputs if i.price > 0]
    log.info("priced %d / %d items", len(priced), len(inputs))

    # 5) Output prices need a lookup function for arbitrary market_hash_names
    def output_price_lookup(mhn: str) -> float | None:
        if mhn in prices:
            return prices[mhn]
        if use_csfloat_prices:
            p = csfloat.get_price_usd(mhn)
        else:
            p = steam_market_price_usd(mhn)
        if p is not None:
            prices[mhn] = p
        return p

    # 6) Run the rankings
    candidates = all_candidates(db, priced, output_price_lookup)
    log.info("found %d candidate trade-ups", len(candidates))

    return jsonify({
        "steamid": steamid,
        "inventory_count": len(inv),
        "eligible_count": len(parsed),
        "priced_count": len(priced),
        "candidate_count": len(candidates),
        "by_ev": [_serialize(r) for r in rank_by_ev(candidates)],
        "by_win_rate": [_serialize(r) for r in rank_by_win_rate(candidates)],
        "already_owned": [_serialize(r) for r in rank_already_owned(candidates)],
    })


def _serialize(result):
    # Prefer the first input's rarity color/name for card accent
    first_input = result.inputs[0]
    return {
        "rarity_id": result.rarity_id,
        "rarity_name": first_input.skin.rarity_name,
        "rarity_color": first_input.skin.rarity_color,
        "stattrak": result.is_stattrak,
        "input_cost": round(result.input_cost, 2),
        "expected_value": round(result.expected_value, 2),
        "profit_expected": round(result.profit_expected, 2),
        "profit_probability": round(result.profit_probability, 4),
        "avg_normalized_float": round(result.avg_normalized_float, 4),
        "inputs": [{
            "name": i.market_hash_name,
            "float": round(i.float_value, 5),
            "price": round(i.price, 2),
            "image_url": i.skin.image_url,
            "rarity_color": i.skin.rarity_color,
            "collection": i.skin.collection_names[0] if i.skin.collection_names else "",
        } for i in result.inputs],
        "outcomes": [{
            "name": o.output_market_hash_name,
            "probability": round(o.probability, 4),
            "float": round(o.output_float, 5),
            "wear": o.output_wear,
            "price": round(o.output_price, 2),
            "image_url": o.skin.image_url,
            "rarity_color": o.skin.rarity_color,
            "rarity_name": o.skin.rarity_name,
        } for o in sorted(result.outcomes, key=lambda x: x.probability, reverse=True)],
    }


if __name__ == "__main__":
    host = os.getenv("HOST", "127.0.0.1")
    port = int(os.getenv("PORT", "5000"))
    # Never enable Werkzeug's debug reloader in production — it exposes a
    # remote code-execution console via the debugger PIN.
    app.run(host=host, port=port, debug=not IS_PRODUCTION)

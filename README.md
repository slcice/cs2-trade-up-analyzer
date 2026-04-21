# CS2 Trade-Up Analyzer

A local web app that pulls your CS2 inventory from Steam, looks up real float
values and prices via CSFloat, and ranks the best trade-up contracts you can
build — by expected value, probability of profit, and "already-owned" trade-ups
that don't need any extra buying.

## What it does

1. You sign in with Steam (OpenID — no password, ever).
2. The app fetches your public CS2 inventory.
3. For each eligible skin it asks CSFloat for the exact float and a live price.
4. It then evaluates candidate 10-item trade-ups across your inventory.
5. Results are presented in three tabs:
   - **Highest Expected Value** — max `EV − cost`
   - **Highest Win Rate** — max `P(output_price > input_cost)`
   - **Already-Owned Only** — trade-ups you can build without buying anything

## Prerequisites

- Python 3.10 or newer
- Your Steam inventory must be **set to public** (Steam → Profile → Privacy).
- A CSFloat account (free) for an API key — optional but strongly recommended;
  without it, float and price lookups are heavily rate-limited.

## Setup

```bash
cd "cs2 trade up analyzer"
python -m venv venv
source venv/bin/activate          # Windows: venv\Scripts\activate
pip install -r requirements.txt

cp .env.example .env
# Edit .env and set FLASK_SECRET_KEY (required) and CSFLOAT_API_KEY (recommended).
# Generate a secret: python -c "import secrets; print(secrets.token_hex(32))"

python app.py
```

Open [http://127.0.0.1:5000](http://127.0.0.1:5000), click
"Sign in through Steam," and once you're back, hit "Analyze my inventory."

The first run will download the CS2 skin dataset (~5 MB) from
[byMykel/CSGO-API](https://github.com/ByMykel/CSGO-API) and cache it in
`data/skins.json`.

## How trade-ups are evaluated

- **Input validation:** 10 inputs, all the same rarity, all StatTrak or all
  normal, no Souvenirs, never Covert (top tier can't trade up).
- **Output probability:** if `k` of your 10 inputs come from collection `C`,
  the probability of getting a specific output skin `S` at the next rarity
  from `C` is `(k/10) × (1 / |outputs in C at next rarity|)`.
- **Output float:** each input float is normalized to [0,1] within its own
  wear range. The 10 normalized values are averaged, then scaled into the
  output skin's wear range:
  `out_float = avg_norm × (out.max − out.min) + out.min`.
- **EV:** `Σ probability(o) × price(o)` across all possible outputs.
- **Profit:** `EV − input_cost`.
- **Win rate:** `Σ probability(o) where price(o) > input_cost`.

## Ranking strategy and its limits

The analyzer does **not** exhaustively enumerate every C(N, 10) subset of your
inventory — that would be astronomical for a typical inventory. Instead it
evaluates:

- Every single-collection cheapest-10 trade-up you can build.
- A bounded set of 2-collection mixes (1+9, 3+7, 5+5, 7+3, 9+1) between the
  cheapest collections in each rarity bucket.

This covers the cases players use day-to-day but can miss exotic mixed-
collection optima. Tune `MAX_TWO_COLLECTION_PAIRS` in `trade_up/rankings.py`
if you want to push harder.

## Costs, caches, rate limits

- **Float lookups** are effectively permanent per item (skins don't re-float).
  Cached in `.cache/csfloat_floats.json`.
- **Prices** are cached with a 1-hour TTL by default (`PRICE_CACHE_TTL_SECONDS`).
- CSFloat without an API key is rate-limited aggressively; large inventories
  should use a key.
- Steam Market pricing is used as a fallback (also rate-limited; can be slow).

## Project layout

```
app.py                       # Flask app + /api/analyze endpoint
trade_up/
  auth.py                    # Steam OpenID 2.0 sign-in
  cache.py                   # JSON-file cache with per-entry TTL
  collections.py             # Skin DB, rarity ladder, wear buckets
  csfloat_client.py          # CSFloat API client (floats + prices)
  data_loader.py             # Downloads skins.json on first run
  steam_inventory.py         # Public inventory fetcher + inspect link builder
  analyzer.py                # Core trade-up math (pure functions)
  rankings.py                # Candidate generators + ranking strategies
templates/                   # index.html + base.html
static/                      # app.js + style.css
tests/                       # pytest unit tests for the math
data/
  skins_sample.json          # Small dataset used for offline tests
  skins.json                 # Auto-downloaded on first run (gitignored)
```

## Running the tests

```bash
pytest -v
```

All tests use the bundled sample dataset, so they run offline and in seconds.

## Privacy and safety

- Sign-in uses Steam OpenID — the app never sees your password.
- No data leaves your machine except requests to:
  `steamcommunity.com` (OpenID + inventory), `api.csfloat.com` /
  `csfloat.com` (floats + prices), `bymykel.github.io` (skin metadata on
  first run).
- Cached data is stored in `.cache/`, which is gitignored.

## Disclaimers

Not affiliated with Valve or CSFloat. CS2 trade-up mechanics may change; if
probabilities look off, verify against a community calculator. Don't use this
as your only source of truth before running an expensive contract.

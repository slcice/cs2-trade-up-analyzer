"""Steam OpenID 2.0 sign-in.

Steam uses an older OpenID flow (no OAuth). We issue a redirect to
https://steamcommunity.com/openid/login with the standard OpenID params; Steam
redirects back to `return_to` with params that include the user's claimed_id
like https://steamcommunity.com/openid/id/76561198xxxxxxxxx.

For verification we POST back to Steam with mode=check_authentication, which
returns a small key/value response including `is_valid:true`. This is enough
to confirm the user controls that SteamID without needing any library —
important because OpenID 2.0 Python libs are unmaintained.
"""
from __future__ import annotations

import re
from urllib.parse import urlencode

import requests

STEAM_OPENID_URL = "https://steamcommunity.com/openid/login"
STEAM_ID_RE = re.compile(r"^https?://steamcommunity\.com/openid/id/(\d{17})$")


def build_login_redirect(return_to: str, realm: str | None = None) -> str:
    """Return a URL the user's browser should be redirected to for sign-in."""
    params = {
        "openid.ns": "http://specs.openid.net/auth/2.0",
        "openid.mode": "checkid_setup",
        "openid.return_to": return_to,
        "openid.realm": realm or return_to,
        "openid.identity": "http://specs.openid.net/auth/2.0/identifier_select",
        "openid.claimed_id": "http://specs.openid.net/auth/2.0/identifier_select",
    }
    return f"{STEAM_OPENID_URL}?{urlencode(params)}"


def verify_response(query_params: dict[str, str], timeout: int = 15) -> str | None:
    """Verify a Steam OpenID callback. Returns the 17-digit SteamID64 or None.

    The caller passes the query string params from the callback request.
    """
    if query_params.get("openid.mode") != "id_res":
        return None
    claimed = query_params.get("openid.claimed_id", "")
    m = STEAM_ID_RE.match(claimed)
    if not m:
        return None
    steamid = m.group(1)

    # Round-trip all openid.* params back to Steam with mode=check_authentication
    check_params = dict(query_params)
    check_params["openid.mode"] = "check_authentication"
    try:
        r = requests.post(
            STEAM_OPENID_URL,
            data=check_params,
            timeout=timeout,
            headers={"User-Agent": "cs2-trade-up-analyzer/0.1"},
        )
    except requests.RequestException:
        return None
    if r.status_code != 200:
        return None
    # Response is key:value lines
    for line in r.text.splitlines():
        if line.strip() == "is_valid:true":
            return steamid
    return None

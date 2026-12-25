"""Supabase's two kinds of API key, and the one place that tells them apart (POST-A-893).

WHY
    Supabase's documentation ("API keys" and "Migrating to publishable and secret API keys", read 26-12-2026) says the `anon` and
    `service_role` keys are deprecated in early 2027. Their replacements, a PUBLISHABLE key and a SECRET key, are short strings and not
    signed tokens, and are sent in the `apikey` header only: as a bearer token they are refused wherever a token is checked. Both kinds
    work side by side until the old ones are switched off in the dashboard, so this product takes either in the same setting.

WHAT THIS DOES NOT DO
    It checks no signature and proves no key: Supabase does. A key of neither shape is passed on as it is.
"""
from __future__ import annotations

import base64
import binascii
import json
from typing import Optional

#: What the key may do. PUBLIC goes to every browser and is bound by row security; SERVER bypasses row security and stays on the server.
PUBLIC, SERVER = "public", "server"

_PUBLISHABLE, _SECRET = "sb_publishable_", "sb_secret_"
_ROLE_OF_A_LEGACY_KEY = {"anon": PUBLIC, "service_role": SERVER}


def is_new_kind(key: str) -> bool:
    """True for a publishable or a secret key, which is not a token and is never sent as one."""
    return key.startswith((_PUBLISHABLE, _SECRET))


def reach_of(key: str) -> Optional[str]:
    """PUBLIC or SERVER, read off the key itself; None when it says neither (a placeholder, a test's stand-in, a mangled paste)."""
    if is_new_kind(key):
        return SERVER if key.startswith(_SECRET) else PUBLIC
    parts = key.split(".")
    if len(parts) != 3:
        return None
    try:
        claims = json.loads(base64.urlsafe_b64decode(parts[1] + "=" * (-len(parts[1]) % 4)))
    except (ValueError, binascii.Error):
        return None
    return _ROLE_OF_A_LEGACY_KEY.get(str(claims.get("role"))) if isinstance(claims, dict) else None


def request_headers(key: str) -> dict[str, str]:
    """The headers a request made as the KEY itself carries, with nobody signed in."""
    return {"apikey": key} if is_new_kind(key) else {"apikey": key, "Authorization": f"Bearer {key}"}

"""How an engagement letter's signing link is kept: as a hash, never as the secret itself (POST-B-021).

WHY. The token in a signing link is a bearer secret: whoever holds the link can read the letter and accept or decline it on the client's
behalf (`routers/engagement_sign_public.py`, IT Act s.10A). `engagements.sign_token` used to hold it as it was sent, so any member of
staff who could read engagements, and anyone with a read of the database, could read every live signing link. A hash cannot be presented
as the token, so a stored value that leaks opens nothing. Staff invitations have been kept this way since POST-A-445
(`domain/firm/invite_token.py`), and this follows that module.

THE COLUMN IS THE SAME ONE. `engagements.sign_token` (migration 129, TEXT, unique while set) holds `sha256:<hex>`. Migration 790 rewrote
every token stored before it into that form, so links already sent keep working: the link carries the token, the column its hash. A
presented value already in the stored form is refused outright, or a stored hash read from anywhere could be handed back as the token.

WHAT CHANGES FOR A CA (the owner's decision of 1-12-2026). The link is shown once, in the answer to the request that created it (a send,
a resend, a regenerate), because it is not kept anywhere it could be read back from. A RESEND issues a fresh link and the earlier one
stops working, so a link pasted into WhatsApp before a resend no longer opens; the screen says so.
"""
from __future__ import annotations

import hashlib
import secrets
from typing import Optional

STORED_PREFIX = "sha256:"


def stored_form(token: str) -> str:
    """What the column holds for `token`."""
    return STORED_PREFIX + hashlib.sha256(token.encode("utf-8")).hexdigest()


def is_stored_form(value: Optional[str]) -> bool:
    return isinstance(value, str) and value.startswith(STORED_PREFIX)


def new_token() -> tuple[str, str]:
    """A fresh signing token and the form the column keeps: `(token, stored)`. The token goes into the link and nowhere else."""
    token = secrets.token_urlsafe(32)
    return token, stored_form(token)


def lookup_value(token: Optional[str]) -> Optional[str]:
    """The column value a presented token matches, or None for an empty value or one already in the stored form."""
    if not token or not isinstance(token, str) or is_stored_form(token):
        return None
    return stored_form(token)

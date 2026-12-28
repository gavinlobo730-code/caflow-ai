"""Whether a firm lets its AI read a client's books, and the one place that is changed (POST-B-082).

THE FIRM'S OWN SWITCH, on until a Partner turns it off. Off, nothing from a client's books goes to the AI: neither the figures looked up for a question
nor the books' totals for the year. It is apart from the platform's own list of firms whose AI looks figures up at all (`ai_book_lookups.enabled_for`).

A SWITCH THAT CANNOT BE READ COUNTS AS OFF. What is sent to a provider cannot be taken back, and a question answered without the books is only a poorer answer.
"""
from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any, Optional

from core import db_provider

_logger = logging.getLogger("caflow.ai.books_switch")

OFF = "Your firm has turned off the AI's reading of client books, so no figure from them was given to it. It is turned on again under Settings, AI status."


def may_read(firm_id: Optional[str]) -> bool:
    db = db_provider.service_db_or_none()
    if db is None:
        return True                       # mock mode: the books are made up
    try:
        rows = db.table("ai_firm_budgets").select("firm_id, books_off_at").eq("firm_id", firm_id).limit(1).execute().data or []
    except Exception:                     # noqa: BLE001 - a switch nobody could read is taken as off (the header)
        _logger.exception("Whether the AI may read the books could not be read, so it is not given them")
        return False
    return not (rows and rows[0].get("books_off_at"))


def state(db: Any, firm_id: str) -> dict:
    """What the Settings screen shows: whether it is on, who turned it off and when, and whether figures are looked up for this firm at all."""
    from services.ai_book_lookups import enabled_for
    rows = db.table("ai_firm_budgets").select("firm_id, books_off_at, books_off_by").eq("firm_id", firm_id).limit(1).execute().data or []
    row = rows[0] if rows else {}
    by = row.get("books_off_by")
    who = (db.table("users").select("id, full_name").eq("firm_id", firm_id).eq("id", by).limit(1).execute().data or []) if by else []
    return {"reads_books": not row.get("books_off_at"), "off_at": row.get("books_off_at"), "off_by": who[0].get("full_name") if who else None,
            "looks_figures_up": enabled_for(firm_id)}


def turn(db: Any, firm_id: str, user_id: Optional[str], *, on: bool) -> bool:
    """Turn it on or off; what it was is returned. The allowance on the same row is left as it was."""
    was = state(db, firm_id)["reads_books"]
    if was != on:
        now = datetime.now(timezone.utc).isoformat()
        db.table("ai_firm_budgets").upsert({"firm_id": firm_id, "books_off_at": None if on else now, "books_off_by": None if on else user_id, "updated_at": now},
                                           on_conflict="firm_id").execute()
    return was

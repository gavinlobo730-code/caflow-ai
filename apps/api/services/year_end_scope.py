"""Whose a year-end engagement is, and whether it may still be changed: asked by every year-end router."""
from __future__ import annotations

from typing import Any
from fastapi import HTTPException
from core.authz import can_access_client


def _check_engagement_locked(engagement: dict) -> None:
    """Refuse every modification of a locked engagement. Reopening one is `year_end_reviews.reopen`'s, which reads the status itself."""
    if engagement.get("status") == "locked":
        raise HTTPException(status_code=403, detail="Engagement is locked. No further modifications are allowed.")


def _assert_engagement_scope(current_user: dict, engagement_id: str) -> dict:
    """Resolve a year_end_engagements row and 404 unless it belongs to the
    caller's firm and the caller may access its client.

    # M2 audit finding: get_engagement and update_engagement_status resolved
    # the engagement by firm_id alone and never checked its client against
    # the caller's assignment — a Manager or Executive assigned to no client
    # in common with this engagement could still read and transition it.
    # can_access_client (not assert_client_access) so a hidden engagement and
    # a missing one raise byte-identical detail text, the same message-oracle
    # fix already applied across this sweep.
    """
    firm_id = current_user["firm_id"]

    from core.supabase_client import get_supabase
    db: Any = get_supabase()
    try:
        row = (
            db.table("year_end_engagements")
            .select("*")
            .eq("id", engagement_id)
            .eq("firm_id", firm_id)
            .single()
            .execute()
            .data
        )
    except Exception:
        # Supabase's real .single() raises (PGRST116) rather than returning
        # None on zero rows — without this the intended 404 below crashes to
        # an unhandled 500 for a missing or wrong-firm engagement_id. Same
        # shape already fixed in year_end_adjustments.py's own resolver.
        row = None
    if not row or not can_access_client(current_user, row.get("client_id")):
        raise HTTPException(status_code=404, detail="Engagement not found")
    return row

# Going from "locked" back to "approved" reverses a Partner's finalisation and reopens the client's financial year for posting, so
# `year_end_reviews.reopen` is Partner-only and must be told why.
REOPEN_REASON_REQUIRED = (
    "Reopening a finalised year needs a reason — it reverses a Partner's "
    "final approval and lets postings back into a closed year. Send it as "
    "`comment`."
)

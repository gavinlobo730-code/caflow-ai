"""An engagement letter's own records, whoever writes them: its number, its events, the lead it moves, and the letter an accepted proposal becomes."""
from __future__ import annotations

from services import lead_stage_service
from typing import Optional
from datetime import datetime, timezone, date
import uuid
from core.ist_clock import ist_date_of, ist_today
from domain.practice import proposal_terms
from core import db_provider
from core.db_provider import privileged_for
from core.observability import capture_soft_failure


def _advance_lead(lead_id, firm_id, target_stage, current_user) -> None:
    """
    Auto-advance the linked lead's pipeline stage after an engagement-letter
    transition (Objectives 1 & 2). No-op when there is no lead, and any failure is
    swallowed — an engagement action must never fail because of a sync issue.
    """
    if not lead_id:
        return
    try:
        lead_stage_service.advance_lead_stage(
            lead_id, firm_id, target_stage,
            actor_id=current_user.get("auth_user_id"),
            actor_email=current_user.get("email"),
        )
    except Exception as swallowed:
        capture_soft_failure(swallowed, operation="engagement.lead_stage_advance", firm_id=firm_id, lead_id=lead_id)


def _revert_lead(lead_id, firm_id, current_user) -> None:
    """
    Revert the linked lead's pipeline stage after an engagement letter is rejected
    or deleted, so the lead is never orphaned mid-engagement (it recomputes from
    the lead's remaining live letters, falling back to "Lead"). No-op when there
    is no lead. Mirrors _advance_lead:
    any failure is swallowed — a reject/delete must never fail on a sync issue.
    """
    if not lead_id:
        return
    try:
        lead_stage_service.revert_lead_after_engagement_closed(
            lead_id, firm_id,
            actor_id=current_user.get("auth_user_id"),
            actor_email=current_user.get("email"),
        )
    except Exception as swallowed:
        capture_soft_failure(swallowed, operation="engagement.lead_stage_revert", firm_id=firm_id, lead_id=lead_id)


def _numbering_db(request_db):
    """The client the number sequence is read with: every letter of the firm in view, not the caller's.

    The number is ONE sequence for the firm, under a unique index on (firm_id, engagement_number), and it is taken from
    the newest letter. Read as a Manager assigned to some clients, that newest letter was the newest of THEIR clients'
    letters, so once the database hides another client's letters (migration 529) the next number was one already used,
    the insert failed on the index, and it failed every time: the Manager could not raise a letter again. The route has
    authorised the caller and the client already, and what comes back is a number, so the read uses the privileged
    client. Without one (a test double) the caller's own client is the only one there is.
    """
    if not request_db:
        return None
    return db_provider.service_db_or_none() or request_db


def _next_engagement_no(db, firm_id: str) -> str:
    """Generate sequential engagement number like EL-2026-0001."""
    year = ist_today().year
    res = (
        db.table("engagements")
        .select("engagement_number")
        .eq("firm_id", firm_id)
        .order("created_at", desc=True)
        .limit(1)
        .execute()
    )
    rows = res.data or []
    if rows:
        try:
            parts = rows[0]["engagement_number"].split("-")
            last_no = int(parts[-1])
            return f"EL-{year}-{last_no + 1:04d}"
        except Exception as swallowed:
            capture_soft_failure(swallowed, operation="engagement.number_parse", firm_id=firm_id)
    return f"EL-{year}-0001"


def _display_date(value) -> str:
    """A date a CLIENT reads in a signed document, not a raw ISO string.

    Matches the frontend's own `formatDate` convention
    (`apps/web/lib/services/formatting.ts`: day 2-digit, month short, year
    numeric — "29 Sep 2026") so an engagement letter and every other screen in
    the product describe a date the same way. `value` may be a `date` already
    (the caller's own `ist_today()`) or an ISO string read back off a stored
    row (`engagements.start_date`); an unparseable value is returned AS IS
    rather than raising — this is a merge field in a document about to be
    generated, not a validated form field, and a blank date is worse than an
    un-prettified one.
    """
    if isinstance(value, date):
        d = value
    else:
        try:
            d = date.fromisoformat(str(value)[:10])
        except (TypeError, ValueError):
            return str(value or "")
    return d.strftime("%d %b %Y")


def _log_engagement_event(
    db, engagement_id: str, firm_id: str, event_type: str,
    user_id: Optional[str], metadata: Optional[dict] = None
) -> None:
    """Insert an engagement_events row. Non-fatal — never raises."""
    now = datetime.now(timezone.utc).isoformat()
    event_row = {
        "id":             str(uuid.uuid4()),
        "engagement_id":  engagement_id,
        "firm_id":        firm_id,
        "event_type":     event_type,
        "user_id":        user_id,
        "metadata":       metadata,
        "created_at":     now,
    }
    try:
        privileged_for(db).table("engagement_events").insert(event_row).execute()
    except Exception as swallowed:
        capture_soft_failure(swallowed, operation="engagement.event_log", firm_id=firm_id, engagement_id=engagement_id, event_type=event_type)


def _letter_of_proposal(db, firm_id: str, proposal_id: str) -> Optional[dict]:
    rows = (db.table("engagements").select("*").eq("firm_id", firm_id).eq("proposal_id", proposal_id).eq("is_deleted", False).limit(1).execute().data or [])
    return rows[0] if rows else None


def _template_text(db, firm_id: str, template_id: Optional[str]) -> Optional[str]:
    if not template_id:
        return None
    rows = db.table("engagement_templates").select("content").eq("id", template_id).eq("firm_id", firm_id).eq("is_deleted", False).limit(1).execute().data or []
    return rows[0].get("content") if rows else None


def write_letter_from_proposal(proposal: dict, actor: dict) -> dict:
    """The draft engagement letter of an accepted proposal (POST-A-201): its title, the fee accepted, who accepted it, and the words of what was
    agreed after the firm's template. ONE letter for a proposal, which the database holds (migration 951): asked twice, the one there is comes
    back. It is a DRAFT: the CA reads it, generates it and sends it for signature as any other.

    With the server's own client, because the client accepting through a link is nobody signed in; every row is of the proposal's own firm."""
    db = db_provider.service_db()
    firm_id, accepted = proposal["firm_id"], proposal.get("accepted_option") or {}
    there = _letter_of_proposal(db, firm_id, proposal["id"])
    if there:
        return there
    now = datetime.now(timezone.utc).isoformat()
    row = {
        "id": str(uuid.uuid4()), "firm_id": firm_id, "lead_id": proposal.get("lead_id"), "client_id": proposal.get("client_id"),
        "template_id": proposal.get("letter_template_id"), "proposal_id": proposal["id"], "title": proposal.get("title"), "status": "Draft",
        "content": proposal_terms.letter_body(proposal, accepted, _template_text(db, firm_id, proposal.get("letter_template_id")),
                                              _display_date(str(ist_date_of(proposal.get("accepted_at") or now)))),
        "fee_amount_paise": int(accepted.get("fee_paise") or 0), "recipient_name": proposal.get("accepted_by_name"),
        "recipient_email": proposal.get("link_emailed_to"), "is_deleted": False, "created_by": proposal.get("created_by"), "created_at": now, "updated_at": now,
    }
    for attempt in (1, 2):
        row["engagement_number"] = _next_engagement_no(_numbering_db(db), firm_id)
        try:
            row = (privileged_for(db).table("engagements").insert(row).execute().data or [row])[0]
            break
        except Exception:
            # Two answers at once, or a letter numbered in the same moment. The proposal's letter if it is there now, else the next number once.
            there = _letter_of_proposal(db, firm_id, proposal["id"])
            if there:
                return there
            if attempt == 2:
                raise
    _log_engagement_event(db, row["id"], firm_id, "created", actor.get("auth_user_id"),
                          {"title": row["title"], "engagement_number": row["engagement_number"], "from_proposal": proposal.get("proposal_no")})
    _advance_lead(row.get("lead_id"), firm_id, "Engagement Drafted", actor)
    return row

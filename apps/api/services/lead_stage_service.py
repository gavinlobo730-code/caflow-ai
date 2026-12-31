"""Where a lead stands in the pipeline, moved by its engagement letters: forward as one is drafted, sent and signed, and back when none is left standing."""
from __future__ import annotations

from typing import Optional
from datetime import datetime, timezone
import uuid
from services.audit_service import log_event
from core import db_provider
from core.db_provider import privileged_for
from core.observability import capture_soft_failure

_db = db_provider.request_db


def _letters_db(request_db):
    """The client a LEAD'S engagement letters are read with: every letter of the lead, not the caller's.

    A lead's stage is worked out over its letters (the most advanced live one; the most recently signed one), and a
    letter that names both the lead and a client the caller is not assigned to is hidden from the caller by the database
    (migration 529), so the computation ran over part of the evidence: a signed letter was "not found" (a 409) or a stage
    fell back further than it should. The route has authorised the caller already (the lead is looked up under the firm,
    and a named client is checked with `assert_client_access`), and what comes back is a stage or a letter to link, so the
    read uses the privileged client, narrowed by the lead and the firm as before. Without one (a test double)
    the caller's own client is the only one there is. The same reasoning as `engagement_letters._numbering_db`."""
    if not request_db:
        return None
    return db_provider.service_db_or_none() or request_db

_VALID_STAGES  = {
    "Lead",
    "Engagement Drafted", "Engagement Sent", "Engagement Signed",
    "Proposal Accepted", "Onboarding", "Active", "Dormant",
    "Renewal Due", "Exiting", "Exited", "_deleted",
}

# Canonical forward order of the pipeline stages we auto-advance through.
_PIPELINE_STAGE_ORDER = [
    "Lead",
    "Engagement Drafted", "Engagement Sent", "Engagement Signed",
    "Onboarding", "Active",
]


def _stage_rank(stage: Optional[str]) -> int:
    """Position of a stage in the canonical pipeline order, or -1 if unknown."""
    try:
        return _PIPELINE_STAGE_ORDER.index(stage)  # type: ignore[arg-type]
    except (ValueError, TypeError):
        # By design, and in the docstring: a stage this pipeline does not list ranks below every listed one.
        return -1


def _audit_auto_stage_change(db, lead_id, firm_id, old_stage, new_stage, actor_id, actor_email, now) -> None:
    """Record an automatic lead stage advance in the audit log and in the lead's own history."""
    try:
        log_event(
            firm_id, "lead", lead_id, "stage_change",
            actor_id=actor_id, actor_email=actor_email,
            old_data={"stage": old_stage},
            new_data={"stage": new_stage},
            metadata={"automatic": True, "source": "engagement_letter"},
        )
    except Exception as swallowed:
        capture_soft_failure(swallowed, operation="lifecycle.auto_advance_audit", firm_id=firm_id, lead_id=lead_id)
    try:
        privileged_for(db).table("client_lifecycle_events").insert({
            "id":          str(uuid.uuid4()),
            "firm_id":     firm_id,
            "lead_id":     lead_id,
            "event_type":  "lead_stage_changed",
            "description": f"Stage auto-advanced from '{old_stage}' to '{new_stage}' by engagement workflow",
            "from_stage":  old_stage,
            "to_stage":    new_stage,
            "created_at":  now,
        }).execute()
    except Exception as swallowed:
        capture_soft_failure(swallowed, operation="lifecycle.auto_advance_event", firm_id=firm_id, lead_id=lead_id)


def advance_lead_stage(
    lead_id: Optional[str],
    firm_id: str,
    target_stage: str,
    actor_id: Optional[str] = None,
    actor_email: Optional[str] = None,
) -> bool:
    """
    Auto-advance a lead's pipeline stage in response to an engagement-letter
    event. SAFE by construction:
      • no-op if lead_id is falsy or the lead does not exist (never crashes)
      • no-op if the lead is already converted
      • no-op if the lead is already at or beyond target_stage (no regression)
      • every applied change is audit-logged (audit_log + timeline + lifecycle event)
    Returns True if the stage changed, else False. Never raises.
    """
    if not lead_id or target_stage not in _VALID_STAGES:
        return False
    target_rank = _stage_rank(target_stage)
    if target_rank < 0:
        return False
    now = datetime.now(timezone.utc).isoformat()
    try:
        db = _db()
        rows = (
            db.table("leads").select("stage, is_converted")
            .eq("id", lead_id).eq("firm_id", firm_id)
            .limit(1).execute().data
        ) or []
        if not rows:
            return False
        if rows[0].get("is_converted"):
            return False
        old_stage = rows[0].get("stage")
        old_rank = _stage_rank(old_stage)
        if old_rank < 0 or old_rank >= target_rank:
            return False
        (privileged_for(db).table("leads")
           .update({"stage": target_stage, "updated_at": now})
           .eq("id", lead_id).eq("firm_id", firm_id).execute())
        _audit_auto_stage_change(db, lead_id, firm_id, old_stage, target_stage, actor_id, actor_email, now)
        return True
    except Exception:
        # Sync is best-effort; never break the engagement action that triggered it.
        return False

# Lead stages that represent an in-progress engagement — only these are eligible
# to be rolled back. A lead already at Onboarding/Active (or converted) is never
# pulled back by an engagement closure.
_ENGAGEMENT_PHASE_STAGES = {"Engagement Drafted", "Engagement Sent", "Engagement Signed"}

# Engagement-letter statuses that still count as a "live" mandate for the lead.
# Rejected / Expired (and soft-deleted) letters do NOT keep a lead in-engagement.
_LIVE_ENGAGEMENT_STATUSES = {"Draft", "Generated", "Sent", "Viewed", "Signed"}


def _stage_for_engagement_status(status: Optional[str]) -> str:
    """The lead pipeline stage implied by a single live engagement-letter status."""
    if status == "Signed":
        return "Engagement Signed"
    if status in ("Sent", "Viewed"):
        return "Engagement Sent"
    return "Engagement Drafted"   # Draft / Generated


def _compute_stage_from_engagements(live_engagements: list[dict]) -> str:
    """Most-advanced remaining live engagement → lead stage; 'Lead' if none remain."""
    best = "Lead"
    best_rank = _stage_rank("Lead")
    for e in live_engagements:
        stage = _stage_for_engagement_status(e.get("status"))
        rank = _stage_rank(stage)
        if rank > best_rank:
            best_rank, best = rank, stage
    return best


def _audit_lead_stage_revert(db, lead_id, firm_id, old_stage, new_stage, actor_id, actor_email, now) -> None:
    """Record a lead stage REVERT (engagement rejected/deleted) in the audit log and in the lead's own history."""
    try:
        log_event(
            firm_id, "lead", lead_id, "stage_change",
            actor_id=actor_id, actor_email=actor_email,
            old_data={"stage": old_stage},
            new_data={"stage": new_stage},
            metadata={"automatic": True, "source": "engagement_closed"},
        )
    except Exception as swallowed:
        capture_soft_failure(swallowed, operation="lifecycle.revert_audit", firm_id=firm_id, lead_id=lead_id)
    try:
        privileged_for(db).table("client_lifecycle_events").insert({
            "id":          str(uuid.uuid4()),
            "firm_id":     firm_id,
            "lead_id":     lead_id,
            "event_type":  "lead_stage_changed",
            "description": f"Stage reverted from '{old_stage}' to '{new_stage}' after an engagement was rejected/deleted",
            "from_stage":  old_stage,
            "to_stage":    new_stage,
            "created_at":  now,
        }).execute()
    except Exception as swallowed:
        capture_soft_failure(swallowed, operation="lifecycle.revert_event", firm_id=firm_id, lead_id=lead_id)


def revert_lead_after_engagement_closed(
    lead_id: Optional[str],
    firm_id: str,
    actor_id: Optional[str] = None,
    actor_email: Optional[str] = None,
) -> bool:
    """
    Recompute a lead's pipeline stage after one of its engagement letters is
    rejected or deleted, so the lead is never orphaned mid-engagement.

    The lead's stage is set to the one implied by its most-advanced REMAINING
    live letter (not rejected, not expired, not soft-deleted); if none remain,
    the lead returns to "Lead" so a new engagement can be drafted. CRM data
    (contact, value, notes, history) is untouched — only `stage` moves.

    SAFE by construction:
      • no-op if lead_id is falsy / lead missing / lead already converted
      • no-op if the lead is not currently in an engagement phase
      • only writes when the recomputed stage differs from the current one
      • audit-logged; never raises (a reject/delete must not fail on sync).
    Returns True if the stage changed, else False.
    """
    if not lead_id:
        return False
    now = datetime.now(timezone.utc).isoformat()
    try:
        db = _db()
        rows = (
            db.table("leads").select("stage, is_converted")
            .eq("id", lead_id).eq("firm_id", firm_id)
            .limit(1).execute().data
        ) or []
        if not rows or rows[0].get("is_converted"):
            return False
        old_stage = rows[0].get("stage")
        if old_stage not in _ENGAGEMENT_PHASE_STAGES:
            return False
        eng_rows = (
            _letters_db(db).table("engagements").select("status, is_deleted")
            .eq("lead_id", lead_id).eq("firm_id", firm_id)
            .execute().data
        ) or []
        live = [
            e for e in eng_rows
            if not e.get("is_deleted")
            and e.get("status") in _LIVE_ENGAGEMENT_STATUSES
        ]
        new_stage = _compute_stage_from_engagements(live)
        if new_stage == old_stage:
            return False
        (privileged_for(db).table("leads")
           .update({"stage": new_stage, "updated_at": now})
           .eq("id", lead_id).eq("firm_id", firm_id).execute())
        _audit_lead_stage_revert(db, lead_id, firm_id, old_stage, new_stage, actor_id, actor_email, now)
        return True
    except Exception:
        # Revert is best-effort; never break the reject/delete that triggered it.
        return False

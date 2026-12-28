"""
Lifecycle router — Lead pipeline, proposals, onboarding workflows, and renewals.

Covers the full client acquisition and retention lifecycle for a CA firm:
  Lead → Engagement Drafted → Engagement Sent → Engagement Signed → Onboarding → Active Client → Renewal

All monetary values stored in integer paise (₹1 = 100 paise) — never float.
"""
from core.ist_clock import ist_today
from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field, field_validator
from typing import Annotated, Any, Literal, Optional, ClassVar, FrozenSet
from datetime import datetime, timezone
import logging
import os
import uuid

from models.common import api_response
from core.authz import (
    assert_client_access, assert_lead_access, can_reach_client, can_see_lead, change_refusal, filter_by_client, filter_by_client_or_lead, of_client, scope_query_to_leads,
)
from core.permissions import can_user, rbac
from services.audit_service import audited
from core.validators import validate_pan, validate_gstin
from services.timeline_service import timeline_service
from services.audit_service import log_event
from services import named_row_ownership, proposal_follow_on_service, workflow_events
from domain.billing import practice_sac
from domain.practice import proposal_terms
from models.fy import FYLabel, OptionalFYLabel
from core import db_provider
from core.db_paging import fetch_window
from core.list_window import probe, split
from core.db_provider import privileged_for
from core.observability import capture_soft_failure
from models.iso_date import OptionalIsoDate, PatchIsoDate
from models.clearable import patch_dict

_logger = logging.getLogger("caflow.lifecycle")

router = APIRouter(prefix="/api/lifecycle", tags=["lifecycle"])


# ─── In-memory mock stores ────────────────────────────────────────────────────

_MOCK_LEADS:     list[dict] = []
_MOCK_PROPOSALS: list[dict] = []
_MOCK_ONBOARDING_WORKFLOWS: list[dict] = []
_MOCK_ONBOARDING_TASKS:     list[dict] = []
_MOCK_RENEWALS:  list[dict] = []


_db = db_provider.request_db_or_none


def _letters_db(request_db):
    """The client a LEAD'S engagement letters are read with: every letter of the lead, not the caller's.

    A lead's stage is worked out over its letters (the most advanced live one; the most recently signed one), and a
    letter that names both the lead and a client the caller is not assigned to is hidden from the caller by the database
    (migration 529), so the computation ran over part of the evidence: a signed letter was "not found" (a 409) or a stage
    fell back further than it should. The route has authorised the caller already (the lead is looked up under the firm,
    and a named client is checked with `assert_client_access`), and what comes back is a stage or a letter to link, so the
    read uses the privileged client, narrowed by the lead and the firm as before. Without one (mock mode, a test double)
    the caller's own client is the only one there is. The same reasoning as `engagement_letters._numbering_db`."""
    if not request_db:
        return None
    return db_provider.service_db_or_none() or request_db


# ── Client-assignment scope (M2) ──────────────────────────────────────────────
# `core.authz` makes only the **Partner** firm-wide (`_FIRMWIDE_ROLES`); a
# Manager, Executive or Reviewer sees only the clients in
# `user_client_assignments`. This router did not import core.authz at all.
#
# WHAT IS CLIENT DATA HERE — the lifecycle runs from before a client exists to
# after they renew, so the answer differs per table:
#   * `onboarding_workflows`, `onboarding_checklists`, `renewals` — client_id
#     NOT NULL. Guarded directly.
#   * `proposals` — client_id NULLABLE, because a proposal can be made to a
#     LEAD before conversion. A NULL is a firm-level row, not a 404.
#   * `onboarding_tasks` and `onboarding_checklist_steps` — a `firm_id` and a
#     `workflow_id`, no client_id of their own. Scoped THROUGH the parent, the
#     same shape as workflow_builder's executions/failures/approvals.
#   * `leads` — a `firm_id` and no client. A lead is not yet a client, so
#     there is no assignment to check: a member who is not a Partner sees the
#     leads assigned to them or added by them (POST-B-035, decided 01-12-2026;
#     `core.authz.can_see_lead`, and migration 877 in the database), and a
#     proposal or a letter that names a lead and no client follows the lead.

#: The tables of this router whose row may name a lead instead of a client.
_NAMES_A_LEAD = frozenset({"proposals"})


def _row_owner(db, current_user: dict, table: str, row_id: str,
               mock_rows: Optional[list] = None) -> tuple[bool, Optional[str]]:
    """`(row_exists, client_id)` for one row, firm-scoped. A row that names a lead and no client is asked about its lead: one the caller may
    not see answers as a row that does not exist.

    A pair, not just the id: several of these tables have a nullable client_id
    (a proposal to a lead), and collapsing "no client" into "not found" would
    404 every pre-client row in the firm.
    """
    firm_id = current_user["firm_id"]
    if not db:
        row = next((r for r in (mock_rows or [])
                    if r.get("id") == row_id and r.get("firm_id") == firm_id), None)
        return (row is not None, row.get("client_id") if row else None)
    rows = (db.table(table).select("client_id, lead_id" if table in _NAMES_A_LEAD else "client_id")
            .eq("id", row_id).eq("firm_id", firm_id).limit(1).execute().data) or []
    if rows and not rows[0].get("client_id") and rows[0].get("lead_id"):
        try:
            assert_lead_access(current_user, rows[0]["lead_id"], db)
        except HTTPException:
            return (False, None)
    return (bool(rows), rows[0].get("client_id") if rows else None)


def _assert_row_scope(db, current_user: dict, table: str, row_id: str, label: str,
                      mock_rows: Optional[list] = None) -> Optional[str]:
    """404 unless the caller may act on this row's client.

    404 rather than 403, and the same 404 as "no such row" — otherwise the
    status code becomes an oracle for which ids are real.
    """
    found, client_id = _row_owner(db, current_user, table, row_id, mock_rows)
    if not found:
        raise HTTPException(status_code=404, detail=f"{label} not found")
    assert_client_access(current_user, client_id, detail=f"{label} not found")
    return client_id


def _assert_via_parent(db, current_user: dict, parent_table: str, parent_id: str,
                       label: str, mock_rows: Optional[list] = None) -> Optional[str]:
    """For the child tables that carry a workflow_id and no client_id."""
    return _assert_row_scope(db, current_user, parent_table, parent_id, label, mock_rows)


def _next_lead_no(db, firm_id: str) -> str:
    """Generate sequential lead number like LEAD-0001. Mock only — leads table has no lead_no column."""
    n = len(_MOCK_LEADS) + 1
    return f"LEAD-{n:04d}"


def _next_proposal_no(db, firm_id: str) -> str:
    """Generate sequential proposal number like PROP-2026-0001."""
    year = ist_today().year
    if not db:
        n = len(_MOCK_PROPOSALS) + 1
        return f"PROP-{year}-{n:04d}"
    # The number is one line for the FIRM, so the newest proposal must be the firm's newest, not the newest of the clients the
    # caller is assigned to (`proposals` is assignment-scoped); the caller has been authorised by the route, and what comes back
    # is a number. Without a privileged client the caller's own is all there is.
    db = db_provider.service_db_or_none() or db
    res = db.table("proposals").select("proposal_no").eq("firm_id", firm_id).order("created_at", desc=True).limit(1).execute()
    rows = res.data or []
    if rows:
        try:
            parts = rows[0]["proposal_no"].split("-")
            last_no = int(parts[-1])
            return f"PROP-{year}-{last_no + 1:04d}"
        except Exception as swallowed:
            capture_soft_failure(swallowed, operation="lifecycle.proposal_number_parse", firm_id=firm_id)
    return f"PROP-{year}-0001"


# Map human-readable status values to DB-valid lowercase values
_TASK_STATUS_MAP = {
    "Pending": "pending",
    "In Progress": "in_progress",
    "Done": "done",
    "Skipped": "skipped",
    "pending": "pending",
    "in_progress": "in_progress",
    "done": "done",
    "skipped": "skipped",
}

_WORKFLOW_STATUS_MAP = {
    "Pending": "pending",
    "In Progress": "in_progress",
    "Completed": "completed",
    "Cancelled": "cancelled",
    "pending": "pending",
    "in_progress": "in_progress",
    "completed": "completed",
    "cancelled": "cancelled",
}

_RENEWAL_STATUS_MAP = {
    "Pending": "pending",
    "Sent": "sent",
    "Accepted": "accepted",
    "Rejected": "rejected",
    "Expired": "expired",
    "Overdue": "expired",    # map legacy "Overdue" to "expired"
    "Completed": "accepted", # map legacy "Completed" to "accepted"
    "Cancelled": "rejected", # map legacy "Cancelled" to "rejected"
    "pending": "pending",
    "sent": "sent",
    "accepted": "accepted",
    "rejected": "rejected",
    "expired": "expired",
}

_DEFAULT_ONBOARDING_TASKS = [
    "Obtain PAN copy",
    "Obtain GST certificate",
    "Collect bank statements",
    "KYC documents",
    "Previous year financials",
    "Director/Partner documents",
    "Engagement letter signing",
    "Add to accounting software",
    "Create login credentials",
    "Welcome call scheduled",
]

# 10-step Product Bible onboarding checklist (Chapter 7)
_ONBOARDING_CHECKLIST_STEPS = [
    (1,  "Engagement Letter",          "Generate, partner approve, send to client, client signs, archive"),
    (2,  "Client Profile",             "Legal name, entity type, incorporation date, address, industry, PAN, CIN/GSTIN, FY start"),
    (3,  "KYC",                        "PAN verification, GSTIN verification, CIN verification, directors, bank account"),
    (4,  "Services & Fees",            "Services confirmed, fee structure, billing frequency, billing start date"),
    (5,  "Compliance Calendar Setup",  "Auto-identified obligations, due dates, CA reviews and confirms"),
    (6,  "Accounting Setup",           "CoA from Schedule III, customisations, bank accounts, opening balances"),
    (7,  "Relationship Intelligence",  "Directors with DINs, shareholders, related parties, group companies, cross-client links"),
    (8,  "Team Assignment",            "Partner, Manager, Staff, internal briefing note, Timeline event"),
    (9,  "Portal Invitation",          "Primary contact invited, accepts, welcome message, first portal task"),
    (10, "Go-Live Verification",       "System checks all steps complete, first work item created, partner signs off"),
]

# Average days to complete onboarding by entity type
_AVG_DAYS_BY_ENTITY = {
    "Individual":      7,
    "Proprietorship":  7,
    "Partnership":    10,
    "LLP":            14,
    "Private Limited": 21,
    "Public Limited":  30,
    "Trust":          14,
    "Society":        14,
    "HUF":             7,
}


# ─── Pydantic Models ──────────────────────────────────────────────────────────

_VALID_SOURCES = {"referral", "website", "cold", "event", "other"}
_VALID_STAGES  = {
    "Lead",
    "Engagement Drafted", "Engagement Sent", "Engagement Signed",
    "Proposal Accepted", "Onboarding", "Active", "Dormant",
    "Renewal Due", "Exiting", "Exited", "_deleted",
}


# ─── Pipeline stage auto-sync (driven by the engagement-letter lifecycle) ──────
#
# leads.stage and engagements.status used to be two disconnected state machines
# kept in sync by hand. The engagement-letter lifecycle now drives the lead
# stage automatically (see routers/engagement_letters.py):
#     letter created          → "Engagement Drafted"
#     letter sent             → "Engagement Sent"
#     letter signed           → "Engagement Signed"
#     letter rejected/expired → no change (the lead stays where it is)
#
# Advancement is FORWARD-ONLY (a new draft must never pull a signed lead back),
# idempotent, and never raises — an engagement action must not fail because of a
# sync issue. Every applied change is audit-logged.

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


def _signed_letters_of_lead(db, lead_id: str, firm_id: str) -> list[dict]:
    """Every SIGNED engagement letter of a lead, read with `_letters_db` (see there): the signed letter is the mandate
    a conversion rests on, and a letter that also names a client the caller cannot see is still the lead's letter."""
    return (
        _letters_db(db).table("engagements")
        .select("id, fee_amount_paise, template_id, title, start_date, "
                "engagement_number, signed_at, created_at")
        .eq("lead_id", lead_id)
        .eq("firm_id", firm_id)
        .eq("status", "Signed")
        .execute()
        .data
    ) or []


def _link_signed_letter(db, letter_id: str, client_id: str, firm_id: str, now: str, current_user: dict) -> Optional[str]:
    """Stamp the signed letter with the client just made (H16), and say so when it did not take.

    The letter was READ with the privileged client, so it can be one the caller may not see (it names a client they are not
    assigned to). The write is not widened to match: a letter that already names a client the caller does not reach is left
    where it is, and one that changed hands since it was read answers no row. A conversion used to go on as though the
    letter were linked. The sentence is the refusal. Returns the warning, or None when the letter was linked.

    The caller's own sign-in used to be what refused it, by the database hiding the row; the letters are written by the
    server alone since POST-A-008, so the question is asked here."""
    try:
        held = (_letters_db(db).table("engagements").select("client_id").eq("id", letter_id).eq("firm_id", firm_id).limit(1).execute().data or [None])[0]
        names = held.get("client_id") if held else None
        if held and can_reach_client(current_user, names) and not change_refusal(current_user, names):
            done = of_client(privileged_for(db).table("engagements").update({"client_id": client_id, "updated_at": now}).eq("id", letter_id).eq("firm_id", firm_id), names).execute()
        else:
            done = None
    except Exception as e:
        return f"Client created, but linking the signed engagement to it failed: {e}"
    if not (getattr(done, "data", None) or []):
        return ("Client created, but the signed engagement letter was not linked to it: the letter belongs to a client "
                "you are not assigned to, so ask a Partner to link it.")
    return None


def _pick_signed_engagement(rows: list[dict]) -> Optional[dict]:
    """
    Choose the authoritative signed engagement when more than one exists for a
    lead (Objective 5). Rule: the most recently SIGNED letter wins (fallback:
    most recently created). Callers pass rows already filtered to
    status == 'Signed'. Deterministic and non-destructive — a CA may legitimately
    re-issue revised terms, and the latest signature represents the live mandate.
    """
    candidates = [r for r in (rows or []) if r]
    if not candidates:
        return None
    return sorted(
        candidates,
        key=lambda e: (e.get("signed_at") or "", e.get("created_at") or ""),
        reverse=True,
    )[0]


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
    if db:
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
        if not db:
            lead = next(
                (l for l in _MOCK_LEADS
                 if l.get("id") == lead_id and l.get("firm_id") == firm_id),
                None,
            )
            if not lead or lead.get("is_converted"):
                return False
            old_stage = lead.get("stage")
            old_rank = _stage_rank(old_stage)
            if old_rank < 0 or old_rank >= target_rank:
                return False
            lead["stage"] = target_stage
            lead["updated_at"] = now
        else:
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


# ─── Pipeline stage REVERT (driven by engagement rejection / deletion) ─────────
#
# advance_lead_stage() only ever moves a lead FORWARD. When an engagement letter
# is rejected or deleted, the lead must be allowed to move BACK so it is never
# orphaned mid-engagement (stuck at "Engagement Sent" with no live letter and no
# way to re-engage). revert_lead_after_engagement_closed() recomputes the lead's
# stage from its REMAINING live letters — returning it to "Lead" when none remain
# so a fresh engagement can be drafted. There is no "Lost/Closed Lost" stage in
# the pipeline (Exited is for churned ACTIVE clients), so "Lead" is the correct,
# re-engageable resting stage for a prospect whose engagement fell through.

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
    if db:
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
        if not db:
            lead = next(
                (l for l in _MOCK_LEADS
                 if l.get("id") == lead_id and l.get("firm_id") == firm_id),
                None,
            )
            if not lead or lead.get("is_converted"):
                return False
            old_stage = lead.get("stage")
            if old_stage not in _ENGAGEMENT_PHASE_STAGES:
                return False
            from routers.engagement_letters import _MOCK_ENGAGEMENTS
            live = [
                e for e in _MOCK_ENGAGEMENTS
                if e.get("lead_id") == lead_id and e.get("firm_id") == firm_id
                and not e.get("is_deleted")
                and e.get("status") in _LIVE_ENGAGEMENT_STATUSES
            ]
            new_stage = _compute_stage_from_engagements(live)
            if new_stage == old_stage:
                return False
            lead["stage"] = new_stage
            lead["updated_at"] = now
        else:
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


class LeadIn(BaseModel):
    company_name: str
    contact_name: Optional[str] = None
    email: Optional[str] = None
    phone: Optional[str] = None
    source: Optional[str] = None
    stage: str = "Lead"
    estimated_value_paise: int = 0
    assigned_to: Optional[str] = None
    expected_close_date: OptionalIsoDate = None
    notes: Optional[str] = None


class LeadUpdateIn(BaseModel):
    #: What an edit may CLEAR (POST-A-399, fifth slice; read through `models.clearable.patch_dict`): a prospect's email and phone and
    #: the note, which are soft and optional, and who it is with (a lead may be with nobody, POST-B-035). NOT the company or the stage, which
    #: every lead has; NOT the source, the estimated fee or the expected close date, which no screen sends empty (each still reads null as "not sent").
    CLEARABLE: ClassVar[FrozenSet[str]] = frozenset({"email", "phone", "notes", "assigned_to"})

    company_name: Optional[str] = None
    contact_name: Optional[str] = None
    email: Optional[str] = None
    phone: Optional[str] = None
    source: Optional[str] = None
    stage: Optional[str] = None
    estimated_value_paise: Optional[int] = None
    assigned_to: Optional[str] = None
    expected_close_date: PatchIsoDate = None
    notes: Optional[str] = None


def _billing_offer(client_id: str, fee_paise: int, service_type: str, letter_id: Optional[str]) -> dict:
    """What a converted lead is offered for billing (POST-B-193). The practice bills on the sales engine: the fee engagement the
    conversion writes is the compliance engine's record of what the practice is engaged for, and billing the client is a billing
    schedule in My practice, which the CA sets up (the cadence and the service are theirs to choose, and nothing is billed until
    they save it). The answer OFFERS one: the client and the signed letter's fee, which the convert dialog hands to My practice >
    Billing to prefill. A letter with no fee offers the client alone."""
    return {
        "client_id": client_id,
        "fee_paise": fee_paise if fee_paise > 0 else None,
        "service_type": service_type,
        # The signed letter, for the schedule to name (migration 880).
        "engagement_letter_id": letter_id,
        "sentence": ("Set up how this client is billed: My practice > Billing makes a schedule from the signed letter's fee, "
                     "and you choose how often and for which service before anything is billed."),
    }


class LeadConvertIn(BaseModel):
    client_id: Optional[str] = None
    # If client_id is None, these fields are used to create a new client
    name: Optional[str] = None
    company_name: Optional[str] = None
    email: Optional[str] = None
    phone: Optional[str] = None
    pan: Optional[str] = None
    gstin: Optional[str] = None
    entity_type: Optional[str] = None
    create_onboarding: bool = True


HowOften = Literal["one_time", "monthly", "quarterly", "annual"]


class ProposalOptionIn(BaseModel):
    """One price a proposal offers (POST-A-201)."""
    name: str = Field(..., min_length=1, max_length=120)
    detail: Optional[str] = Field(default=None, max_length=2000)
    fee_paise: int = Field(..., gt=0)
    how_often: HowOften


class ProposalBillingIn(BaseModel):
    """How the fee is billed once the letter is signed: a Partner's to say, as a billing schedule is (POST-A-201)."""
    service_id: str = Field(..., min_length=1)
    sac_code: str
    gst_rate: float = Field(..., ge=0, le=100)

    @field_validator("sac_code")
    @classmethod
    def _a_code_of_the_practice(cls, v: str) -> str:
        problem = practice_sac.sac_problem(v)
        if problem:
            raise ValueError(problem)
        return v.strip()


class ProposalIn(BaseModel):
    #: Up to six prices the client chooses one of. Empty: the one fee, `total_value_paise`, charged `how_often`.
    options: list[ProposalOptionIn] = Field(default_factory=list, max_length=proposal_terms.MOST_OPTIONS)
    how_often: Optional[HowOften] = None
    letter_template_id: Optional[str] = None
    billing: Optional[ProposalBillingIn] = None
    lead_id: Optional[str] = None
    client_id: Optional[str] = None
    title: str
    description: Optional[str] = None
    total_value_paise: int = 0
    valid_until: OptionalIsoDate = None
    #: How many days from today the proposal holds, where no date is given (POST-A-201): the server works out the day, the Indian one.
    valid_days: Optional[int] = Field(default=None, ge=1, le=365)
    status: str = "Draft"


class ProposalStatusIn(BaseModel):
    status: str  # Sent | Accepted | Rejected
    notes: Optional[str] = None
    #: Which option was accepted, where the practice records an acceptance given another way and the proposal offers several.
    option_id: Optional[str] = None


class ProposalLinkIn(BaseModel):
    #: The address to mail the link to. Absent: the link is only shown.
    email_to: Optional[str] = Field(default=None, max_length=254)


class OnboardingIn(BaseModel):
    client_id: str
    notes: Optional[str] = None


class OnboardingStatusIn(BaseModel):
    # Only "cancelled" is accepted (see update_onboarding_status's own
    # docstring) — this is a cancel action, not a general status setter.
    status: str
    notes: Optional[str] = None


class TaskStatusIn(BaseModel):
    status: str  # pending | in_progress | done | skipped (or title-cased variants)
    notes: Optional[str] = None


class ChecklistStepIn(BaseModel):
    status: str   # pending | in_progress | done | skipped
    notes: Optional[str] = None


class ChecklistStartIn(BaseModel):
    client_id: str
    entity_type: Optional[str] = "Individual"
    notes: Optional[str] = None


class RenewalIn(BaseModel):
    client_id: str
    financial_year: FYLabel
    service_type: Optional[str] = None  # migration 438 — renewals.service_type
    renewal_date: OptionalIsoDate = None
    value_paise: int = 0               # mapped to fee_paise in DB
    status: str = "pending"
    # No `assigned_to` here: `renewals` has no such column and this handler never stored one, so the field was accepted and dropped.
    # A request that names a person is asked about (`member_is_the_firms`), and a field nothing stores is deleted and not asked about.
    notes: Optional[str] = None


class RenewalStatusIn(BaseModel):
    status: str
    notes: Optional[str] = None


# ─── Leads ────────────────────────────────────────────────────────────────────

#: The most leads one read of the pipeline may ask for. The pipeline board loads its leads whole and groups them by stage in
#: the browser, so it asks for the most the server allows; it is served to the screen as `max_limit`, and a test holds the one
#: browser-side copy (`LEADS_FETCH_LIMIT`) equal to this line.
LEAD_LIST_MAX = 2000


def _lead_window(rows: list, limit: int):
    """The answer: the window, and whether the read found a row beyond it (`split` drops the probe row)."""
    leads, has_more = split(rows, limit)
    return api_response(True, {
        "leads": leads,
        "returned": len(leads),
        "has_more": has_more,
        "limit": limit,
        "max_limit": LEAD_LIST_MAX,
    })


@router.get("/leads")
def list_leads(
    stage: Optional[str] = Query(None),
    assigned_to: Optional[str] = Query(None),
    limit: Annotated[int, Query(ge=1, le=LEAD_LIST_MAX)] = 50,
    offset: int = Query(0, ge=0),
    current_user: dict = Depends(rbac("pipeline", "read")),
):
    """A window of the active pipeline leads the caller may see (a Partner the firm's, anybody else the ones assigned to them or added by
    them), newest first, and whether more exist beyond it. The board used to
    decide it had been cut short by asking whether the row count equalled the limit it had asked for (POST-A-259's family);
    `has_more` comes from the read now: one row more than the window is asked for and it is never returned."""
    db = _db()
    if not db:
        # Exclude soft-deleted and converted leads — only active pipeline leads.
        result = [
            l for l in _MOCK_LEADS
            if l.get("stage") != "_deleted" and not l.get("is_converted")
        ]
        if stage:
            result = [l for l in result if l.get("stage") == stage]
        if assigned_to:
            result = [l for l in result if l.get("assigned_to") == assigned_to]
        return _lead_window(result[offset: offset + probe(limit)], limit)

    # Exclude soft-deleted and converted leads at the query level so the pipeline
    # only ever receives active leads. is_converted is nullable, so treat NULL as
    # "not converted" (is.null OR is.false) to avoid hiding legitimate leads.
    def pipeline():
        q = (
            db.table("leads")
            .select("*")
            .eq("firm_id", current_user["firm_id"])
            .neq("stage", "_deleted")
            .or_("is_converted.is.null,is_converted.is.false")
        )
        if stage:
            q = q.eq("stage", stage)
        if assigned_to:
            q = q.eq("assigned_to", assigned_to)
        return scope_query_to_leads(q, current_user)

    # Read in requests the server will honour (a window of up to LEAD_LIST_MAX asked for in one range came back 1,000 long over a
    # firm with 1,500 leads and `has_more` read False; POST-A-295). `id` breaks a tie between two leads created at the same
    # instant, newest id first as before, so the same row is never on two windows.
    rows = fetch_window(pipeline, "created_at", count=probe(limit), start=offset, desc=True, id_desc=True)
    return _lead_window(rows, limit)


@router.post("/leads")
def create_lead(
    data: LeadIn,
    current_user: dict = Depends(rbac("pipeline", "write")),
):
    db = _db()
    # The assignee is a member of the caller's firm. `leads.assigned_to` is keyed to AUTH.USERS(id) (migration 059), unlike every other person
    # column, so the value is a member's auth id and is asked about as one: a stranger's would otherwise come back from the database as a
    # failure nobody can read.
    named_row_ownership.member_auth_id_is_the_firms(db, current_user["firm_id"], data.assigned_to)
    lead_no = _next_lead_no(db, current_user["firm_id"])  # for mock only
    now = datetime.now(timezone.utc).isoformat()

    # Mock row includes lead_no for in-memory use
    mock_row = {
        "id":                    str(uuid.uuid4()),
        "firm_id":               current_user["firm_id"],
        "lead_no":               lead_no,
        "company_name":          data.company_name,
        "contact_name":          data.contact_name,
        "email":                 data.email,
        "phone":                 data.phone,
        "source":                data.source,
        "stage":                 data.stage,
        "estimated_value_paise": int(data.estimated_value_paise),
        "assigned_to":           data.assigned_to,
        "expected_close_date":   data.expected_close_date,
        "notes":                 data.notes,
        "created_by":            current_user.get("id"),   # who added it: one of the two ways a member sees a lead (core.authz.can_see_lead)
        "is_converted":          False,
        "created_at":            now,
        "updated_at":            now,
    }

    # Validate source and stage before hitting the DB
    if data.source and data.source not in _VALID_SOURCES:
        raise HTTPException(
            status_code=422,
            detail=f"Invalid source '{data.source}'. Must be one of: {sorted(_VALID_SOURCES)}",
        )
    if data.stage not in _VALID_STAGES:
        raise HTTPException(
            status_code=422,
            detail=f"Invalid stage '{data.stage}'. Must be one of: {sorted(_VALID_STAGES)}",
        )

    # H10: immutable audit_log record for lead creation (covers mock + DB paths;
    # both reuse mock_row["id"] as the lead id).
    try:
        log_event(
            current_user["firm_id"], "lead", mock_row["id"], "create",
            actor_id=current_user.get("auth_user_id"),
            actor_email=current_user.get("email"),
            new_data={"company_name": data.company_name, "stage": data.stage},
        )
    except Exception as swallowed:
        capture_soft_failure(swallowed, operation="lifecycle.lead_create_audit_mock", firm_id=current_user.get("firm_id"), lead_id=mock_row["id"])

    if not db:
        _MOCK_LEADS.append(mock_row)
        return api_response(True, mock_row)

    # DB row — leads table has no lead_no column
    db_row = {
        "id":                    mock_row["id"],
        "firm_id":               current_user["firm_id"],
        "company_name":          data.company_name,
        "contact_name":          data.contact_name,
        "email":                 data.email,
        "phone":                 data.phone,
        "source":                data.source,
        "stage":                 data.stage,
        "estimated_value_paise": int(data.estimated_value_paise),
        "assigned_to":           data.assigned_to,   # asked about above; the screen no longer sends an entity type here (test_lead_creation)
        "expected_close_date":   data.expected_close_date,
        "notes":                 data.notes,
        "created_by":            current_user.get("id"),   # who added it: one of the two ways a member sees a lead (core.authz.can_see_lead)
        "is_converted":          False,
        "created_at":            now,
        "updated_at":            now,
    }
    try:
        privileged_for(db).table("leads").insert(db_row).execute()
    except Exception as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    try:
        privileged_for(db).table("client_lifecycle_events").insert({
            "id":          str(uuid.uuid4()),
            "firm_id":     current_user["firm_id"],
            "lead_id":     db_row["id"],
            "event_type":  "lead_created",
            "description": f"Lead created for {data.company_name}",
            "created_at":  now,
        }).execute()
    except Exception as swallowed:
        capture_soft_failure(swallowed, operation="lifecycle.lead_create_event", firm_id=current_user.get("firm_id"), lead_id=db_row.get("id"))
    return api_response(True, db_row)


@router.patch("/leads/{lead_id}")
def update_lead(
    lead_id: str,
    data: LeadUpdateIn,
    current_user: dict = Depends(rbac("pipeline", "write")),
):
    db = _db()
    # POST-A-399. An emptied email, phone or note is cleared (written NULL); every other null still reads "not sent".
    update = patch_dict(data)
    update["updated_at"] = datetime.now(timezone.utc).isoformat()
    named_row_ownership.member_auth_id_is_the_firms(db, current_user["firm_id"], update.get("assigned_to"))   # keyed to auth.users: see create_lead

    if not db:
        for lead in _MOCK_LEADS:
            if lead["id"] == lead_id:
                old_stage = lead.get("stage")
                lead.update(update)
                # H10: audit the edit (and stage move, if any).
                try:
                    log_event(
                        current_user["firm_id"], "lead", lead_id, "update",
                        actor_id=current_user.get("auth_user_id"),
                        actor_email=current_user.get("email"),
                        new_data=update,
                    )
                    if data.stage and data.stage != old_stage:
                        log_event(
                            current_user["firm_id"], "lead", lead_id, "stage_change",
                            actor_id=current_user.get("auth_user_id"),
                            actor_email=current_user.get("email"),
                            old_data={"stage": old_stage},
                            new_data={"stage": data.stage},
                        )
                except Exception as swallowed:
                    capture_soft_failure(swallowed, operation="lifecycle.lead_update_audit_mock", firm_id=current_user.get("firm_id"), lead_id=lead_id)
                return api_response(True, lead)
        raise HTTPException(status_code=404, detail="Lead not found")

    existing = (db.table("leads").select("stage, assigned_to, created_by").eq("id", lead_id).eq("firm_id", current_user["firm_id"])
                .maybe_single().execute().data)
    if not existing or not can_see_lead(current_user, existing):
        raise HTTPException(status_code=404, detail="Lead not found")

    old_stage = existing.get("stage")
    res = privileged_for(db).table("leads").update(update).eq("id", lead_id).eq("firm_id", current_user["firm_id"]).execute()
    result = (res.data or [{}])[0]

    if data.stage and data.stage != old_stage:
        now = datetime.now(timezone.utc).isoformat()
        try:
            # As the server: an edit that also hands the lead to somebody else leaves the caller unable to see it, and an event follows its lead.
            privileged_for(db).table("client_lifecycle_events").insert({
                "id":          str(uuid.uuid4()),
                "firm_id":     current_user["firm_id"],
                "lead_id":     lead_id,
                "event_type":  "lead_stage_changed",
                "description": f"Stage changed from '{old_stage}' to '{data.stage}'",
                "from_stage":  old_stage,
                "to_stage":    data.stage,
                "created_at":  now,
            }).execute()
        except Exception as swallowed:
            capture_soft_failure(swallowed, operation="lifecycle.lead_update_event", firm_id=current_user.get("firm_id"), lead_id=lead_id)

    # H10: audit the edit (and stage move, if any).
    try:
        log_event(
            current_user["firm_id"], "lead", lead_id, "update",
            actor_id=current_user.get("auth_user_id"),
            actor_email=current_user.get("email"),
            new_data=update,
        )
        if data.stage and data.stage != old_stage:
            log_event(
                current_user["firm_id"], "lead", lead_id, "stage_change",
                actor_id=current_user.get("auth_user_id"),
                actor_email=current_user.get("email"),
                old_data={"stage": old_stage},
                new_data={"stage": data.stage},
            )
    except Exception as swallowed:
        capture_soft_failure(swallowed, operation="lifecycle.lead_update_audit", firm_id=current_user.get("firm_id"), lead_id=lead_id)

    # `yours`: whether the caller still sees the lead, which an edit that gives it to somebody else can end.
    return api_response(True, {**result, "yours": can_see_lead(current_user, {**existing, **update})})


def _start_onboarding(db, firm_id: str, client_id: str, lead_id: str, signed_engagement_id: str, now: str) -> list[str]:
    """The onboarding workflow of a client just made from a lead, with its first tasks. What could not be done, in words: the client stands either way."""
    workflow_id = str(uuid.uuid4())
    try:
        db.table("onboarding_workflows").insert({
            "id":            workflow_id,
            "firm_id":       firm_id,
            "client_id":     client_id,
            "lead_id":       lead_id,             # H16: back-reference to originating lead
            "engagement_id": signed_engagement_id, # H16: back-reference to signed engagement
            "status":        "in_progress",   # lowercase — DB CHECK constraint
            "created_at":    now,
            "updated_at":    now,
        }).execute()
        tasks = [
            {
                "id":          str(uuid.uuid4()),
                "workflow_id": workflow_id,
                "firm_id":     firm_id,
                "task_name":   t,            # schema column is task_name (no title, no client_id)
                "status":      "pending",    # lowercase
                "sort_order":  i + 1,
                "created_at":  now,
                "updated_at":  now,
            }
            for i, t in enumerate(_DEFAULT_ONBOARDING_TASKS)
        ]
        privileged_for(db).table("onboarding_tasks").insert(tasks).execute()
    except Exception as e:
        return [f"Client created, but the onboarding workflow could not be created: {e}"]
    return []


def _record_conversion_event(db, firm_id: str, client_id: str, now: str) -> None:
    try:
        privileged_for(db).table("client_lifecycle_events").insert({
            "id":          str(uuid.uuid4()),
            "firm_id":     firm_id,
            "client_id":   client_id,
            "event_type":  "client_created_from_lead",
            "description": "Client created from lead",
            "created_at":  now,
        }).execute()
    except Exception as swallowed:
        capture_soft_failure(swallowed, operation="lifecycle.convert_event", firm_id=firm_id, client_id=client_id)


@router.post("/leads/{lead_id}/convert")
def convert_lead(
    lead_id: str,
    data: LeadConvertIn,
    current_user: dict = Depends(rbac("pipeline", "write")),
    # Converting a lead CREATES a client (or attaches the lead to one), so it needs the right to do that as well as the
    # pipeline's own. Before POST-A-543 this route asked `client:write` alone; the pipeline pair was added BESIDE it, not in
    # its place, so a person ticked for the pipeline only cannot make a client through this door.
    _may_create_a_client: dict = Depends(rbac("client", "write")),
):
    # LeadConvertIn.client_id is OPTIONAL: absent means "create a new client",
    # present means "attach this lead to an EXISTING one". The second case is a
    # client-scoped act — it spawns onboarding workflows and writes lifecycle
    # events against that client — and was unchecked. assert_client_access is a
    # no-op on None, which is exactly right for the create-a-new-client path:
    # there is nothing to authorise until the client exists.
    assert_client_access(current_user, data.client_id)
    db = _db()
    now = datetime.now(timezone.utc).isoformat()

    if not db:
        # Integrity: verify the lead exists and that a signed engagement gates the
        # conversion BEFORE mutating any in-memory state — otherwise a missing
        # engagement left the mock lead half-converted (state changed, then 409).
        lead = next((l for l in _MOCK_LEADS if l["id"] == lead_id), None)
        if not lead:
            raise HTTPException(status_code=404, detail="Lead not found")
        from routers.engagement_letters import _MOCK_ENGAGEMENTS
        signed = [
            e for e in _MOCK_ENGAGEMENTS
            if e.get("lead_id") == lead_id and e.get("status") == "Signed"
        ]
        if not _pick_signed_engagement(signed):
            raise HTTPException(
                status_code=409,
                detail="A signed engagement letter is required before converting a lead to a client.",
            )
        lead["is_converted"] = True
        lead["stage"] = "Active"
        lead["converted_at"] = now
        lead["converted_client_id"] = data.client_id
        lead["updated_at"] = now
        timeline_service.log(
            data.client_id or "", "lifecycle", "Lead Converted",
            "Lead converted to active client", "success",
            firm_id=current_user["firm_id"],
        )
        # H10: audit the conversion (mock path — converted client id may be None).
        try:
            log_event(
                current_user["firm_id"], "client", data.client_id, "convert",
                actor_id=current_user.get("auth_user_id"),
                actor_email=current_user.get("email"),
                new_data={"lead_id": lead_id, "converted_client_id": data.client_id},
            )
        except Exception as swallowed:
            capture_soft_failure(swallowed, operation="lifecycle.convert_audit_mock", firm_id=current_user.get("firm_id"), lead_id=lead_id)
        return api_response(True, lead)

    # A lead the caller may not see answers as one that does not exist. (A lead that was not in the database at all used to be converted from what
    # the request said about it, from the days the board kept its leads in the browser. It could not get past the signed letter below, which is
    # keyed to a stored lead, so that branch had been unreachable since the letter became a condition and is gone.)
    existing = (db.table("leads").select("*").eq("id", lead_id).eq("firm_id", current_user["firm_id"]).limit(1).execute().data or [None])[0]
    if not existing or not can_see_lead(current_user, existing):
        raise HTTPException(status_code=404, detail="Lead not found")

    # Track non-fatal integrity issues so the caller is never left guessing
    # (Objective 3 — no silent data corruption).
    warnings: list[str] = []

    # C7: Require a signed engagement letter before allowing lead conversion.
    # CGST Act Section 31 — service must be preceded by a documented engagement.
    # Objective 5: more than one signed letter can exist (revised terms); select the
    # most recently signed as the authoritative mandate rather than an arbitrary row.
    signed_engagements = _signed_letters_of_lead(db, lead_id, current_user["firm_id"])
    chosen_engagement = _pick_signed_engagement(signed_engagements)
    if not chosen_engagement:
        raise HTTPException(
            status_code=409,
            detail="A signed engagement letter is required before converting a lead to a client. "
                   "Create and obtain a signed engagement letter first."
        )
    # H16: capture the signed engagement so onboarding + the engagement row can be
    # linked back to it (Lead → Engagement → Signed → Onboarding → Client chain).
    signed_engagement_id = chosen_engagement["id"]
    if len(signed_engagements) > 1:
        warnings.append(
            f"{len(signed_engagements)} signed engagement letters exist for this lead; "
            f"used the most recently signed one "
            f"({chosen_engagement.get('engagement_number') or signed_engagement_id})."
        )
    if existing.get("is_converted"):
        raise HTTPException(status_code=409, detail="Lead already converted")

    firm_id = current_user["firm_id"]
    client_id = data.client_id

    # Create new client if no client_id provided
    if not client_id:
        client_name = (
            data.name
            or data.company_name
            or existing.get("contact_name")
            or existing.get("company_name", "")
        )
        # entity_type CHECK: Proprietorship|Partnership|LLP|Private Limited|Public Limited|Trust|Society|Individual|HUF|AOP|BOI (migration 453 added the last three)
        entity_type = data.entity_type or "Individual"

        # Validate the Indian tax identifiers BEFORE the insert (Objective 2 —
        # never rely on a DB constraint for validation). Both are OPTIONAL at
        # conversion: PAN is collected/verified during onboarding (clients.pan is
        # nullable — migration 133) and not every client is GST-registered. Each
        # is format-checked only when actually provided, and an empty value is
        # stored as NULL (an empty string would fail the clients_pan_check /
        # clients_gstin_check regex constraints).
        pan_clean = (data.pan or "").strip().upper()
        gstin_clean = (data.gstin or "").strip().upper()
        validation_errors = [
            msg for msg in (
                validate_pan(pan_clean),                          # None when empty or well-formed
                validate_gstin(gstin_clean) if gstin_clean else None,
            ) if msg
        ]
        if validation_errors:
            raise HTTPException(status_code=422, detail=" ".join(validation_errors))

        new_client = {
            "id":          str(uuid.uuid4()),
            "firm_id":     firm_id,
            "client_name": client_name,
            "entity_type": entity_type,
            "email":       data.email or existing.get("email"),
            "mobile":      data.phone or existing.get("phone"),
            "pan":         pan_clean or None,
            "gstin":       gstin_clean or None,
            "status":      "active",
            "created_at":  now,
            "updated_at":  now,
        }
        try:
            client_res = privileged_for(db).table("clients").insert(new_client).execute()
            client_id = (client_res.data or [new_client])[0]["id"]
        except HTTPException:
            raise
        except Exception as e:
            # Objective 3 — never surface raw PostgreSQL/driver errors (constraint
            # names, SQL, stack traces, JSON) to the user. Log the full detail
            # server-side and return a friendly, generic message.
            _logger.exception(
                "convert_lead: client insert failed (lead=%s firm=%s): %s",
                lead_id, firm_id, e,
            )
            raise HTTPException(
                status_code=422,
                detail="We couldn't create the client. Please check the details and try again, "
                       "or contact support if the problem continues.",
            ) from e

    # H16: stamp the signed engagement with the resulting client so it is no longer
    # lead-only — keeps the engagement from being orphaned. Reported, not silent.
    link_warning = _link_signed_letter(db, signed_engagement_id, client_id, firm_id, now, current_user)
    if link_warning:
        warnings.append(link_warning)

    # Objective 4: populate the fee engagement from the SIGNED letter instead of a
    # meaningless "General"/₹0 placeholder. The letter carries the fee and (via its
    # template) the service type; the letter is referenced in notes for traceability.
    service_type = (chosen_engagement.get("title") or "").strip()
    if chosen_engagement.get("template_id"):
        try:
            tmpl = (
                db.table("engagement_templates")
                .select("service_type")
                .eq("id", chosen_engagement["template_id"])
                .eq("firm_id", firm_id)
                .limit(1)
                .execute()
                .data
            ) or []
            if tmpl and tmpl[0].get("service_type"):
                service_type = tmpl[0]["service_type"]
        except Exception as swallowed:
            capture_soft_failure(swallowed, operation="lifecycle.convert_template_read", firm_id=firm_id, lead_id=lead_id)
    if not service_type:
        service_type = "General"
    fee_paise = int(chosen_engagement.get("fee_amount_paise") or 0)
    fe_start = chosen_engagement.get("start_date") or ist_today().isoformat()
    fe_notes = (
        f"Auto-created from signed engagement "
        f"{chosen_engagement.get('engagement_number') or signed_engagement_id}"
        + (f" — {chosen_engagement.get('title')}" if chosen_engagement.get("title") else "")
    )

    # Create fee engagement (table: fee_engagements, not engagements)
    try:
        db.table("fee_engagements").insert({
            "id":           str(uuid.uuid4()),
            "firm_id":      firm_id,
            "client_id":    client_id,
            "service_type": service_type,
            "fee_paise":    fee_paise,
            "status":       "Active",
            "start_date":   fe_start,
            "notes":        fe_notes,
            # The letter it came from (POST-B-332). Left out where the letter could not be linked to the client above: it is then not this
            # client's, and the database would refuse the whole row.
            "engagement_letter_id": None if link_warning else signed_engagement_id,
            "created_at":   now,
            "updated_at":   now,
        }).execute()
    except Exception as e:
        warnings.append(f"Client created, but the fee engagement record could not be created: {e}")

    if data.create_onboarding:
        warnings += _start_onboarding(db, firm_id, client_id, lead_id, signed_engagement_id, now)

    # CRITICAL: if this fails the client exists but the lead still shows as unconverted — surface it loudly rather
    # than corrupting the pipeline silently.
    try:
        privileged_for(db).table("leads").update({
            "is_converted":         True,
            "stage":                "Active",
            "converted_client_id":  client_id,
            "updated_at":           now,
        }).eq("id", lead_id).eq("firm_id", firm_id).execute()
    except Exception as e:
        warnings.append(
            f"CRITICAL: client {client_id} was created but the lead could not be "
            f"marked converted (it may still appear in the pipeline): {e}"
        )

    timeline_service.log(
        client_id, "lifecycle", "Lead Converted",
        "Lead converted to active client", "success",
        firm_id=firm_id,
        entity_type="lead", entity_id=lead_id,
        actor_id=current_user.get("auth_user_id"),
    )
    _record_conversion_event(db, firm_id, client_id, now)

    # H10: audit the conversion (DB path).
    try:
        log_event(
            firm_id, "client", client_id, "convert",
            actor_id=current_user.get("auth_user_id"),
            actor_email=current_user.get("email"),
            new_data={"lead_id": lead_id, "converted_client_id": client_id},
        )
    except Exception as swallowed:
        capture_soft_failure(swallowed, operation="lifecycle.convert_audit", firm_id=firm_id, client_id=client_id)

    workflow_events.client_created(firm_id, client_id)
    # Where the letter came from a proposal whose billing a Partner has set out, the billing starts now that there is a client (POST-A-201).
    started = [] if link_warning else proposal_follow_on_service.start_work(firm_id, {**chosen_engagement, "client_id": client_id, "status": "Signed"}, engagement_recorded=True)
    return api_response(True, {
        "started": started,
        "converted_client_id": client_id,
        "lead_id": lead_id,
        "warnings": warnings,
        # Nothing is offered where the billing has just started by itself: a second schedule would bill the client twice.
        "billing_offer": (None if any(s.startswith(proposal_follow_on_service.BILLING_STARTS) for s in started)
                          else _billing_offer(client_id, fee_paise, service_type, None if link_warning else signed_engagement_id)),
    })


# ─── Proposals ────────────────────────────────────────────────────────────────

@router.get("/proposals")
def list_proposals(
    lead_id: Optional[str] = Query(None),
    client_id: Optional[str] = Query(None),
    status: Optional[str] = Query(None),
    limit: int = Query(50),
    offset: int = Query(0),
    current_user: dict = Depends(rbac("client", "read")),
):
    # Optional client_id: check the one asked for, or narrow the firm-wide view.
    # filter_by_client_or_lead keeps a proposal made to a LEAD where the lead is the caller's to see.
    if client_id:
        assert_client_access(current_user, client_id)
    db = _db()
    if not db:
        result = list(_MOCK_PROPOSALS)
        if lead_id:
            result = [p for p in result if p.get("lead_id") == lead_id]
        if client_id:
            result = [p for p in result if p.get("client_id") == client_id]
        if status:
            result = [p for p in result if p.get("status") == status]
        if not client_id:
            result = filter_by_client_or_lead(current_user, result, db)
        return api_response(True, proposal_follow_on_service.what_became_of(None, current_user["firm_id"], result[offset: offset + limit], with_billing=False))

    q = db.table("proposals").select("*").eq("firm_id", current_user["firm_id"])
    if lead_id:
        q = q.eq("lead_id", lead_id)
    if client_id:
        q = q.eq("client_id", client_id)
    if status:
        q = q.eq("status", status)
    res = q.order("created_at", desc=True).range(offset, offset + limit - 1).execute()
    rows = res.data or []
    if not client_id:
        rows = filter_by_client_or_lead(current_user, rows, db)
    return api_response(True, proposal_follow_on_service.what_became_of(
        privileged_for(db), current_user["firm_id"], rows, with_billing=can_user(current_user, "billing", "read")))


@router.post("/proposals")
def create_proposal(
    data: ProposalIn,
    current_user: dict = Depends(rbac("client", "write")),
):
    assert_client_access(current_user, data.client_id)
    db = _db()
    # A lead belongs to the firm and `proposals.lead_id` is a global foreign key (POST-A-353); and it is its assignee's or its creator's (POST-B-035).
    from services import named_row_ownership
    named_row_ownership.lead_is_the_firms(db, current_user["firm_id"], data.lead_id)
    assert_lead_access(current_user, data.lead_id, db, detail="That lead was not found.")
    named_row_ownership.letter_template_is_the_firms(db, current_user["firm_id"], data.letter_template_id)
    if data.billing:
        # The practice's billing is a Partner's: whoever may write a proposal may not, by writing one, set up a billing schedule.
        if not can_user(current_user, "billing", "write"):
            raise HTTPException(status_code=403, detail="Only someone who may set up the practice's billing can say how this proposal is billed. Leave that out, or ask one of them to write it.")
        if not data.options and not data.how_often:
            raise HTTPException(status_code=422, detail="Say how often the fee is charged, so it can be billed.")
        named_row_ownership.service_is_the_practices(db, current_user["firm_id"], data.billing.service_id)
    options = [{"id": str(n), **o.model_dump()} for n, o in enumerate(data.options, 1)]
    fee_paise = options[0]["fee_paise"] if options else int(data.total_value_paise)
    proposal_no = _next_proposal_no(db, current_user["firm_id"])
    now = datetime.now(timezone.utc).isoformat()

    row = {
        "id":                 str(uuid.uuid4()),
        "firm_id":            current_user["firm_id"],
        "proposal_no":        proposal_no,
        "lead_id":            data.lead_id,
        "client_id":          data.client_id,
        "title":              data.title,
        "description":        data.description,
        "scope_of_work":      data.description,   # schema canonical column
        "total_value_paise":  fee_paise,
        "fee_paise":          fee_paise,  # schema canonical column; the first option's until one is accepted
        "options":            options,
        "how_often":          None if options else data.how_often,
        "letter_template_id": data.letter_template_id or None,
        "created_by":         current_user.get("auth_user_id"),
        "valid_until":        data.valid_until or _valid_until_from_days(data.valid_days),
        "status":             data.status,
        "created_at":         now,
        "updated_at":         now,
    }

    if not db:
        _MOCK_PROPOSALS.append(row)
        timeline_service.log(
            data.client_id or "",
            "lifecycle", "Proposal Created",
            f"Proposal {proposal_no}: {data.title}", "info",
            firm_id=current_user["firm_id"],
        )
        return api_response(True, row)

    privileged_for(db).table("proposals").insert(row).execute()
    if data.billing:
        proposal_follow_on_service.set_billing_terms(
            privileged_for(db), firm_id=current_user["firm_id"], proposal_id=row["id"], service_id=data.billing.service_id, sac_code=data.billing.sac_code,
            gst_rate=data.billing.gst_rate, set_by=current_user.get("auth_user_id"))
        log_event(current_user["firm_id"], "proposal", row["id"], "set_billing_terms", actor_id=current_user.get("auth_user_id"), actor_email=current_user.get("email"),
                  new_data=data.billing.model_dump())
    timeline_service.log(
        data.client_id or "",
        "lifecycle", "Proposal Created",
        f"Proposal {proposal_no} created: {data.title}", "info",
        firm_id=current_user["firm_id"],
        entity_type="proposal", entity_id=row["id"],
        actor_id=current_user.get("auth_user_id"),
    )
    return api_response(True, row)


def _valid_until_from_days(days: Optional[int]) -> Optional[str]:
    """The Indian day `days` after today, or None."""
    if not days:
        return None
    from datetime import timedelta
    from core.ist_clock import ist_today
    return (ist_today() + timedelta(days=int(days))).isoformat()


@router.post("/proposals/{proposal_id}/link")
@audited("proposal", "make_link")
def make_proposal_link(proposal_id: str, data: Optional[ProposalLinkIn] = None, current_user: dict = Depends(rbac("client", "write"))):
    """Make the link the client opens to accept or decline the proposal (POST-A-201). The link is in this answer only: the server
    keeps its hash, so it cannot be shown again, and making a new one stops the earlier link working. A Draft becomes Sent. With an address the
    link is mailed as well, where the practice's own mail is switched on; the answer says whether it was."""
    from domain.engagement import sign_token as token_form
    db = _db()
    named = _assert_row_scope(db, current_user, "proposals", proposal_id, "Proposal", _MOCK_PROPOSALS)
    firm_id = current_user["firm_id"]
    if not db:
        row = next((p for p in _MOCK_PROPOSALS if p["id"] == proposal_id), None)
    else:
        row = (db.table("proposals").select("id, status, proposal_no, title, valid_until").eq("id", proposal_id).eq("firm_id", firm_id)
               .limit(1).execute().data or [None])[0]
    if not row:
        raise HTTPException(status_code=404, detail="Proposal not found")
    if row.get("status") not in ("Draft", "Sent"):
        raise HTTPException(status_code=409, detail=f"This proposal is {row.get('status')}; a link is made only for a draft or a sent one.")
    token, stored = token_form.new_token()
    now = datetime.now(timezone.utc).isoformat()
    first_send = row.get("status") == "Draft"
    if not db:
        row.update({"sign_token": stored, "status": "Sent", "updated_at": now, **({"sent_at": now} if first_send else {})})
    elif first_send:
        from core import db_provider
        of_client(db_provider.service_db().table("proposals").update({
            "sign_token": stored, "status": "Sent", "sent_at": now, "updated_at": now,
        }).eq("id", proposal_id).eq("firm_id", firm_id), named).execute()
    else:
        from core import db_provider
        of_client(db_provider.service_db().table("proposals").update({
            "sign_token": stored, "status": "Sent", "updated_at": now,
        }).eq("id", proposal_id).eq("firm_id", firm_id), named).execute()
    base = os.environ.get("FRONTEND_URL", "").strip().rstrip("/")
    link = f"{base}/proposal/?t={token}" if base else None
    mailed, about_the_mail = proposal_follow_on_service.mail_the_link(firm_id, row, data.email_to if data else None, link)
    if mailed:
        sent_to = {"link_emailed_to": (data.email_to or "").strip(), "link_emailed_at": now}
        if not db:
            row.update(sent_to)
        else:
            of_client(db_provider.service_db().table("proposals").update({
                "link_emailed_to": sent_to["link_emailed_to"], "link_emailed_at": sent_to["link_emailed_at"]}).eq("id", proposal_id).eq("firm_id", firm_id), named).execute()
    note = ("Copy the link now: it is shown only this once, and making a new one stops this one working."
            if link else "The link could not be made because the app's address is not set on this server (FRONTEND_URL).")
    return api_response(True, {"id": proposal_id, "status": "Sent", "link": link, "mailed": mailed, "note": f"{about_the_mail} {note}".strip()})


@router.post("/proposals/{proposal_id}/letter")
@audited("proposal", "write_letter")
def write_proposal_letter(proposal_id: str, current_user: dict = Depends(rbac("engagement", "write"))):
    """Draft the engagement letter of an accepted proposal, where the acceptance did not leave one (it was accepted before letters were drafted
    by themselves, or the draft was deleted). The one there is comes back if there is one."""
    from routers.engagement_letters import write_letter_from_proposal
    db = _db()
    _assert_row_scope(db, current_user, "proposals", proposal_id, "Proposal", _MOCK_PROPOSALS)
    if not db:
        row = next((p for p in _MOCK_PROPOSALS if p["id"] == proposal_id), None)
    else:
        row = (db.table("proposals").select("*").eq("id", proposal_id).eq("firm_id", current_user["firm_id"]).limit(1).execute().data or [None])[0]
    if not row:
        raise HTTPException(status_code=404, detail="Proposal not found")
    if row.get("status") != "Accepted":
        raise HTTPException(status_code=409, detail=f"This proposal is {row.get('status')}; a letter is drafted from an accepted one.")
    if not row.get("accepted_option"):
        # Accepted before 951, when a proposal had one fee.
        row = {**row, "accepted_option": proposal_terms.options_of(row)[0]}
    return api_response(True, write_letter_from_proposal(row, current_user))


@router.patch("/proposals/{proposal_id}/status")
def update_proposal_status(
    proposal_id: str,
    data: ProposalStatusIn,
    current_user: dict = Depends(rbac("client", "write")),
):
    db = _db()
    _assert_row_scope(db, current_user, "proposals", proposal_id, "Proposal", _MOCK_PROPOSALS)
    now = datetime.now(timezone.utc).isoformat()
    update = {"status": data.status, "updated_at": now}
    if data.notes:
        update["notes"] = data.notes

    def _accepted(row: dict) -> dict:
        """What an acceptance recorded by the practice agreed: kept beside the status, as the client's own is."""
        if data.status != "Accepted":
            return {}
        try:
            offer = proposal_terms.chosen(row, data.option_id)
        except proposal_terms.NotOffered as why:
            raise HTTPException(status_code=422, detail=str(why)) from why
        return {"accepted_option": offer, "fee_paise": offer["fee_paise"], "total_value_paise": offer["fee_paise"], "accepted_at": now}

    severity_map = {"Accepted": "success", "Rejected": "warning", "Sent": "info"}
    severity = severity_map.get(data.status, "info")

    if not db:
        for p in _MOCK_PROPOSALS:
            if p["id"] == proposal_id:
                p.update({**update, **_accepted(p)})
                timeline_service.log(
                    p.get("client_id") or "",
                    "lifecycle", f"Proposal {data.status}",
                    f"Proposal status changed to {data.status}", severity,
                    firm_id=current_user["firm_id"],
                )
                return api_response(True, p)
        raise HTTPException(status_code=404, detail="Proposal not found")

    existing = db.table("proposals").select("*").eq("id", proposal_id).eq("firm_id", current_user["firm_id"]).maybe_single().execute().data
    if not existing:
        raise HTTPException(status_code=404, detail="Proposal not found")

    update.update(_accepted(existing))
    res = of_client(privileged_for(db).table("proposals").update(update).eq("id", proposal_id).eq("firm_id", current_user["firm_id"]), existing.get("client_id")).execute()
    timeline_service.log(
        existing.get("client_id") or "",
        "lifecycle", f"Proposal {data.status}",
        f"Proposal {existing.get('proposal_no', '')} status changed to {data.status}", severity,
        firm_id=current_user["firm_id"],
        entity_type="proposal", entity_id=proposal_id,
        actor_id=current_user.get("auth_user_id"),
    )
    return api_response(True, (res.data or [{}])[0])


# ─── Onboarding ───────────────────────────────────────────────────────────────

@router.get("/onboarding")
def list_onboarding(
    client_id: str = Query(...),
    current_user: dict = Depends(rbac("client", "read")),
):
    assert_client_access(current_user, client_id)
    db = _db()
    if not db:
        workflows = [w for w in _MOCK_ONBOARDING_WORKFLOWS if w.get("client_id") == client_id]
        for wf in workflows:
            wf["tasks"] = [t for t in _MOCK_ONBOARDING_TASKS if t.get("workflow_id") == wf["id"]]
        return api_response(True, workflows)

    res = db.table("onboarding_workflows").select("*, onboarding_tasks(*)").eq("firm_id", current_user["firm_id"]).eq("client_id", client_id).order("created_at", desc=True).execute()
    return api_response(True, res.data or [])


@router.post("/onboarding")
def create_onboarding(
    data: OnboardingIn,
    current_user: dict = Depends(rbac("client", "write")),
):
    assert_client_access(current_user, data.client_id)
    db = _db()

    # apex-overview-practice-08: the frontend already refuses a double-click
    # on "New Onboarding" (its own confirm dialog), but nothing stopped two
    # DELIBERATE clicks — a forgotten first attempt, two tabs, two sessions —
    # from giving one client two workflows "in_progress" at once, with the
    # task-status endpoint below unable to say which one a CA means. Refused
    # server-side rather than only warned client-side: a warning a browser
    # can show is a check a direct API call skips entirely.
    if not db:
        has_in_progress = any(
            w.get("client_id") == data.client_id and w.get("status") == "in_progress"
            for w in _MOCK_ONBOARDING_WORKFLOWS)
    else:
        has_in_progress = bool(
            db.table("onboarding_workflows").select("id")
              .eq("firm_id", current_user["firm_id"]).eq("client_id", data.client_id)
              .eq("status", "in_progress").limit(1).execute().data)
    if has_in_progress:
        raise HTTPException(
            status_code=409,
            detail="This client already has an onboarding workflow in progress. "
                   "Cancel it, or finish it, before starting another.")

    now = datetime.now(timezone.utc).isoformat()
    workflow_id = str(uuid.uuid4())

    workflow = {
        "id":         workflow_id,
        "firm_id":    current_user["firm_id"],
        "client_id":  data.client_id,
        "status":     "in_progress",   # lowercase — DB CHECK constraint
        "created_at": now,
        "updated_at": now,
    }

    tasks = []
    for i, task_name in enumerate(_DEFAULT_ONBOARDING_TASKS):
        tasks.append({
            "id":          str(uuid.uuid4()),
            "workflow_id": workflow_id,
            "firm_id":     current_user["firm_id"],
            "task_name":   task_name,   # schema column is task_name
            "status":      "pending",   # lowercase
            "sort_order":  i + 1,
            "created_at":  now,
            "updated_at":  now,
        })

    if not db:
        _MOCK_ONBOARDING_WORKFLOWS.append(workflow)
        _MOCK_ONBOARDING_TASKS.extend(tasks)
        workflow["tasks"] = tasks
        timeline_service.log(
            data.client_id, "lifecycle", "Onboarding Started",
            f"Onboarding workflow created with {len(tasks)} tasks", "info",
            firm_id=current_user["firm_id"],
        )
        return api_response(True, workflow)

    db.table("onboarding_workflows").insert(workflow).execute()
    if tasks:
        privileged_for(db).table("onboarding_tasks").insert(tasks).execute()

    timeline_service.log(
        data.client_id, "lifecycle", "Onboarding Started",
        f"Onboarding workflow started with {len(tasks)} tasks", "info",
        firm_id=current_user["firm_id"],
        entity_type="onboarding_workflow", entity_id=workflow_id,
        actor_id=current_user.get("auth_user_id"),
    )
    workflow["tasks"] = tasks
    return api_response(True, workflow)


@router.patch("/onboarding/{workflow_id}/tasks/{task_id}")
def update_onboarding_task(
    workflow_id: str,
    task_id: str,
    data: TaskStatusIn,
    current_user: dict = Depends(rbac("client", "write")),
):
    db = _db()
    _assert_via_parent(db, current_user, "onboarding_workflows", workflow_id, "Onboarding workflow", _MOCK_ONBOARDING_WORKFLOWS)
    now = datetime.now(timezone.utc).isoformat()
    # Normalise status to DB-valid lowercase value
    db_status = _TASK_STATUS_MAP.get(data.status, data.status.lower().replace(" ", "_"))

    if not db:
        task_found = None
        for t in _MOCK_ONBOARDING_TASKS:
            if t["id"] == task_id and t["workflow_id"] == workflow_id:
                t["status"] = db_status
                t["updated_at"] = now
                task_found = t
                break

        if not task_found:
            raise HTTPException(status_code=404, detail="Task not found")

        wf_tasks = [t for t in _MOCK_ONBOARDING_TASKS if t.get("workflow_id") == workflow_id]
        all_done = all(t["status"] in ("done", "skipped") for t in wf_tasks)
        if all_done:
            for wf in _MOCK_ONBOARDING_WORKFLOWS:
                if wf["id"] == workflow_id:
                    wf["status"] = "completed"
                    wf["completed_at"] = now
                    timeline_service.log(
                        wf["client_id"], "lifecycle", "Onboarding Completed",
                        "All onboarding tasks completed", "success",
                        firm_id=current_user["firm_id"],
                    )
                    break
        return api_response(True, task_found)

    task = db.table("onboarding_tasks").select("*").eq("id", task_id).eq("workflow_id", workflow_id).eq("firm_id", current_user["firm_id"]).maybe_single().execute().data
    if not task:
        raise HTTPException(status_code=404, detail="Task not found")

    update: dict = {"status": db_status, "updated_at": now}
    if db_status in ("done", "skipped"):
        update["completed_at"] = now
        update["completed_by"] = current_user.get("auth_user_id")
    if data.notes:
        update["description"] = data.notes  # schema uses description, not notes
    privileged_for(db).table("onboarding_tasks").update(update).eq("id", task_id).eq("workflow_id", workflow_id).eq("firm_id", current_user["firm_id"]).execute()

    all_tasks = db.table("onboarding_tasks").select("status").eq("workflow_id", workflow_id).execute().data or []
    all_done = all(t["status"] in ("done", "skipped") for t in all_tasks)
    if all_done:
        wf = db.table("onboarding_workflows").select("client_id").eq("id", workflow_id).maybe_single().execute().data
        db.table("onboarding_workflows").update({"status": "completed", "completed_at": now, "updated_at": now}).eq("id", workflow_id).execute()
        if wf:
            timeline_service.log(
                wf["client_id"], "lifecycle", "Onboarding Completed",
                "All onboarding tasks completed", "success",
                firm_id=current_user["firm_id"],
                entity_type="onboarding_workflow", entity_id=workflow_id,
                actor_id=current_user.get("auth_user_id"),
            )

    return api_response(True, {**task, **update})


@router.patch("/onboarding/{workflow_id}/status")
def update_onboarding_status(
    workflow_id: str,
    data: OnboardingStatusIn,
    current_user: dict = Depends(rbac("client", "write")),
):
    """apex-overview-practice-08 (sweep-client-misc-03's remaining work): a
    duplicate click on "New Onboarding" already got its own confirm-dialog
    fix, but there was still no way to remove an unwanted workflow short of a
    database edit. `onboarding_workflows.status` has carried 'cancelled' in
    its own CHECK constraint since the table was created (migration 059) and
    nothing ever wrote it — this is that first writer.

    Soft-cancel only, matching this router's own convention: proposals and
    renewals both PATCH a `.../status` sub-route rather than DELETE a row
    (`update_proposal_status`, `update_renewal_status`), and every status
    change here is timelined the same way theirs is. `status` is deliberately
    the only field this door accepts and 'cancelled' the only value it takes —
    a workflow COMPLETES on its own, above, once every task is done or
    skipped; this is a cancel action, not a general status setter.
    """
    status_norm = data.status.strip().lower()
    if status_norm != "cancelled":
        raise HTTPException(
            status_code=422,
            detail="Only 'cancelled' is accepted here. A workflow completes "
                   "on its own once every task is done or skipped.")

    db = _db()
    _assert_row_scope(db, current_user, "onboarding_workflows", workflow_id,
                      "Onboarding workflow", _MOCK_ONBOARDING_WORKFLOWS)
    now = datetime.now(timezone.utc).isoformat()
    update = {"status": "cancelled", "updated_at": now}

    if not db:
        for wf in _MOCK_ONBOARDING_WORKFLOWS:
            if wf["id"] == workflow_id:
                if wf.get("status") == "cancelled":
                    raise HTTPException(status_code=409, detail="This onboarding workflow is already cancelled.")
                wf.update(update)
                timeline_service.log(
                    wf.get("client_id", ""), "lifecycle", "Onboarding Cancelled",
                    data.notes or "Onboarding workflow cancelled.", "warning",
                    firm_id=current_user["firm_id"],
                )
                return api_response(True, wf)
        raise HTTPException(status_code=404, detail="Onboarding workflow not found")

    existing = db.table("onboarding_workflows").select("*").eq("id", workflow_id).eq("firm_id", current_user["firm_id"]).maybe_single().execute().data
    if not existing:
        raise HTTPException(status_code=404, detail="Onboarding workflow not found")
    if existing.get("status") == "cancelled":
        raise HTTPException(status_code=409, detail="This onboarding workflow is already cancelled.")

    res = db.table("onboarding_workflows").update(update).eq("id", workflow_id).eq("firm_id", current_user["firm_id"]).execute()
    timeline_service.log(
        existing.get("client_id", ""), "lifecycle", "Onboarding Cancelled",
        data.notes or "Onboarding workflow cancelled.", "warning",
        firm_id=current_user["firm_id"],
        entity_type="onboarding_workflow", entity_id=workflow_id,
        actor_id=current_user.get("auth_user_id"),
    )
    return api_response(True, (res.data or [{}])[0])


# ─── Onboarding Checklist (10-step Product Bible Chapter 7) ──────────────────

_CHECKLIST_STATUS_MAP = {
    "Pending":     "pending",
    "In Progress": "in_progress",
    "Done":        "done",
    "Skipped":     "skipped",
    "pending":     "pending",
    "in_progress": "in_progress",
    "done":        "done",
    "skipped":     "skipped",
}

# Mandatory steps that must all be done/skipped for go-live
_MANDATORY_CHECKLIST_STEPS = {1, 2, 3, 4, 5, 8, 9, 10}


def _build_checklist_workflow(
    workflow_id: str,
    firm_id: str,
    client_id: str,
    entity_type: str,
    now: str,
    notes: Optional[str] = None,
) -> tuple[dict, list[dict]]:
    """Construct workflow dict and 10 step dicts for mock or DB insert."""
    avg_days = _AVG_DAYS_BY_ENTITY.get(entity_type, 14)
    workflow = {
        "id":                    workflow_id,
        "firm_id":               firm_id,
        "client_id":             client_id,
        "entity_type":           entity_type,
        "status":                "in_progress",
        "progress_pct":          0,
        "avg_days_for_entity_type": avg_days,
        "notes":                 notes,
        "started_at":            now,
        "completed_at":          None,
        "created_at":            now,
        "updated_at":            now,
    }
    steps = [
        {
            "id":           str(uuid.uuid4()),
            "workflow_id":  workflow_id,
            "firm_id":      firm_id,
            "step_number":  step_no,
            "title":        title,
            "description":  desc,
            "status":       "pending",
            "notes":        None,
            "completed_at": None,
            "created_at":   now,
            "updated_at":   now,
        }
        for step_no, title, desc in _ONBOARDING_CHECKLIST_STEPS
    ]
    return workflow, steps


def _calc_progress(steps: list[dict]) -> int:
    """Integer progress percentage — 0-100."""
    if not steps:
        return 0
    done = sum(1 for s in steps if s.get("status") in ("done", "skipped"))
    return (done * 100) // len(steps)


def _enrich_workflow(workflow: dict, steps: list[dict]) -> dict:
    """Attach steps, progress_pct, days_in_progress to workflow dict."""
    now_dt = datetime.now(timezone.utc)
    started = workflow.get("started_at") or workflow.get("created_at")
    days_in_progress = 0
    if started:
        try:
            start_dt = datetime.fromisoformat(started.replace("Z", "+00:00"))
            days_in_progress = (now_dt - start_dt).days
        except Exception:
            days_in_progress = 0

    return {
        **workflow,
        "steps":            steps,
        "progress_pct":     _calc_progress(steps),
        "days_in_progress": days_in_progress,
    }


@router.post("/onboarding/checklist")
@audited("onboarding_checklist", "create")
def start_onboarding_checklist(
    data: ChecklistStartIn,
    current_user: dict = Depends(rbac("client", "write")),
):
    """Start a 10-step onboarding checklist for a client (Product Bible Ch. 7)."""
    assert_client_access(current_user, data.client_id)
    db = _db()
    now = datetime.now(timezone.utc).isoformat()
    workflow_id = str(uuid.uuid4())
    firm_id = current_user["firm_id"]

    workflow, steps = _build_checklist_workflow(
        workflow_id, firm_id, data.client_id,
        data.entity_type or "Individual", now, data.notes,
    )

    if not db:
        _MOCK_ONBOARDING_WORKFLOWS.append(workflow)
        _MOCK_ONBOARDING_TASKS.extend(steps)
        timeline_service.log(
            data.client_id, "lifecycle", "Checklist Onboarding Started",
            f"10-step onboarding checklist started ({data.entity_type})", "info",
            firm_id=firm_id,
        )
        return api_response(True, _enrich_workflow(workflow, steps))

    privileged_for(db).table("onboarding_checklists").insert(workflow).execute()
    if steps:
        privileged_for(db).table("onboarding_checklist_steps").insert(steps).execute()

    timeline_service.log(
        data.client_id, "lifecycle", "Checklist Onboarding Started",
        f"10-step onboarding checklist started ({data.entity_type})", "info",
        firm_id=firm_id,
        entity_type="onboarding_checklist", entity_id=workflow_id,
        actor_id=current_user.get("auth_user_id"),
    )
    return api_response(True, _enrich_workflow(workflow, steps))


@router.get("/onboarding/checklist/active")
def list_active_onboardings(
    current_user: dict = Depends(rbac("client", "read")),
):
    """List all active (non-completed) onboarding checklists for the firm.

    TENANT ISOLATION. This used to accept `?firm_id=` and prefer it over the
    caller's own (`firm_id or current_user["firm_id"]`), so any authenticated
    user of any firm could read another **firm's** onboarding checklists —
    client names and all — by supplying its id. That is a tenant boundary, not a
    client-assignment one: different firms are different customers.

    The parameter is gone rather than validated. There is no legitimate caller
    for it: a firm's own users already get their own firm from the token, and
    cross-firm access belongs to the platform-admin surface (routers/platform.py,
    gated by require_platform_admin), not here.
    """
    db = _db()
    effective_firm_id = current_user["firm_id"]

    if not db:
        workflows = [
            w for w in _MOCK_ONBOARDING_WORKFLOWS
            if w.get("firm_id") == effective_firm_id
            and w.get("status") != "completed"
            # Only return checklist workflows (have entity_type field)
            and "entity_type" in w
        ]
        workflows = filter_by_client(current_user, workflows)
        result = []
        for wf in workflows:
            wf_steps = [s for s in _MOCK_ONBOARDING_TASKS if s.get("workflow_id") == wf["id"] and "step_number" in s]
            result.append(_enrich_workflow(wf, wf_steps))
        return api_response(True, result)

    wf_res = db.table("onboarding_checklists").select("*").eq("firm_id", effective_firm_id).neq("status", "completed").order("started_at", desc=True).execute()
    # onboarding_checklists.client_id is NOT NULL — narrowing drops every
    # checklist outside the caller's book, which is the point of the view.
    workflows = filter_by_client(current_user, wf_res.data or [])
    result = []
    for wf in workflows:
        steps_res = db.table("onboarding_checklist_steps").select("*").eq("workflow_id", wf["id"]).order("step_number").execute()
        result.append(_enrich_workflow(wf, steps_res.data or []))
    return api_response(True, result)


@router.get("/onboarding/checklist/{workflow_id}")
def get_onboarding_checklist(
    workflow_id: str,
    current_user: dict = Depends(rbac("client", "read")),
):
    """Get full onboarding progress for a specific checklist workflow."""
    db = _db()
    _assert_row_scope(db, current_user, "onboarding_checklists", workflow_id, "Onboarding workflow", _MOCK_ONBOARDING_WORKFLOWS)

    if not db:
        wf = next((w for w in _MOCK_ONBOARDING_WORKFLOWS if w["id"] == workflow_id), None)
        if not wf:
            raise HTTPException(status_code=404, detail="Onboarding workflow not found")
        steps = [s for s in _MOCK_ONBOARDING_TASKS if s.get("workflow_id") == workflow_id and "step_number" in s]
        return api_response(True, _enrich_workflow(wf, steps))

    wf = db.table("onboarding_checklists").select("*").eq("id", workflow_id).eq("firm_id", current_user["firm_id"]).maybe_single().execute().data
    if not wf:
        raise HTTPException(status_code=404, detail="Onboarding workflow not found")
    steps = db.table("onboarding_checklist_steps").select("*").eq("workflow_id", workflow_id).order("step_number").execute().data or []
    return api_response(True, _enrich_workflow(wf, steps))


@router.put("/onboarding/checklist/{workflow_id}/step/{step_number}")
@audited("onboarding_checklist_step", "update")
def update_checklist_step(
    workflow_id: str,
    step_number: int,
    data: ChecklistStepIn,
    current_user: dict = Depends(rbac("client", "write")),
):
    """Update a single step's status in an onboarding checklist."""
    db = _db()
    of_client = _assert_via_parent(db, current_user, "onboarding_checklists", workflow_id, "Onboarding workflow", _MOCK_ONBOARDING_WORKFLOWS)
    now = datetime.now(timezone.utc).isoformat()
    db_status = _CHECKLIST_STATUS_MAP.get(data.status, data.status.lower().replace(" ", "_"))

    if not db:
        step_found = None
        for s in _MOCK_ONBOARDING_TASKS:
            if s.get("workflow_id") == workflow_id and s.get("step_number") == step_number:
                s["status"] = db_status
                s["notes"] = data.notes or s.get("notes")
                if db_status in ("done", "skipped"):
                    s["completed_at"] = now
                s["updated_at"] = now
                step_found = s
                break
        if not step_found:
            raise HTTPException(status_code=404, detail="Step not found")

        # Recalculate progress
        wf_steps = [s for s in _MOCK_ONBOARDING_TASKS if s.get("workflow_id") == workflow_id and "step_number" in s]
        pct = _calc_progress(wf_steps)
        for wf in _MOCK_ONBOARDING_WORKFLOWS:
            if wf["id"] == workflow_id:
                wf["progress_pct"] = pct
                wf["updated_at"] = now
                break
        return api_response(True, step_found)

    step = db.table("onboarding_checklist_steps").select("*").eq("workflow_id", workflow_id).eq("step_number", step_number).eq("firm_id", current_user["firm_id"]).maybe_single().execute().data
    if not step:
        raise HTTPException(status_code=404, detail="Step not found")

    update: dict[str, Any] = {"status": db_status, "updated_at": now}
    if db_status in ("done", "skipped"):
        update["completed_at"] = now
    if data.notes is not None:
        update["notes"] = data.notes
    privileged_for(db).table("onboarding_checklist_steps").update(update).eq("id", step["id"]).eq("workflow_id", workflow_id).eq("firm_id", current_user["firm_id"]).execute()

    # Update progress on workflow
    all_steps = db.table("onboarding_checklist_steps").select("status").eq("workflow_id", workflow_id).execute().data or []
    pct = _calc_progress(all_steps)
    (privileged_for(db).table("onboarding_checklists").update({"progress_pct": pct, "updated_at": now}).eq("id", workflow_id)
     .eq("firm_id", current_user["firm_id"]).eq("client_id", of_client).execute())

    return api_response(True, {**step, **update})


@router.post("/onboarding/checklist/{workflow_id}/complete")
@audited("onboarding_checklist", "complete")
def complete_onboarding_checklist(
    workflow_id: str,
    current_user: dict = Depends(rbac("client", "write")),
):
    """
    Trigger go-live verification — checks all mandatory steps are done/skipped,
    marks workflow completed, fires timeline event: client_activated.
    Mandatory steps: 1 (Engagement Letter), 2 (Client Profile), 3 (KYC),
    4 (Services & Fees), 5 (Compliance Calendar), 8 (Team Assignment),
    9 (Portal Invitation), 10 (Go-Live Verification).
    """
    db = _db()
    _assert_row_scope(db, current_user, "onboarding_checklists", workflow_id, "Onboarding workflow", _MOCK_ONBOARDING_WORKFLOWS)
    now = datetime.now(timezone.utc).isoformat()

    if not db:
        wf = next((w for w in _MOCK_ONBOARDING_WORKFLOWS if w["id"] == workflow_id), None)
        if not wf:
            raise HTTPException(status_code=404, detail="Onboarding workflow not found")
        steps = [s for s in _MOCK_ONBOARDING_TASKS if s.get("workflow_id") == workflow_id and "step_number" in s]
        step_map = {s["step_number"]: s["status"] for s in steps}
        incomplete = [n for n in _MANDATORY_CHECKLIST_STEPS if step_map.get(n) not in ("done", "skipped")]
        if incomplete:
            step_titles = {sn: t for sn, t, _ in _ONBOARDING_CHECKLIST_STEPS}
            missing = [step_titles[n] for n in sorted(incomplete)]
            raise HTTPException(status_code=422, detail=f"Mandatory steps incomplete: {', '.join(missing)}")
        wf["status"] = "completed"
        wf["completed_at"] = now
        wf["progress_pct"] = 100
        wf["updated_at"] = now
        timeline_service.log(
            wf["client_id"], "lifecycle", "Client Activated",
            "All onboarding steps verified — client activated", "success",
            firm_id=current_user["firm_id"],
        )
        return api_response(True, _enrich_workflow(wf, steps))

    wf = db.table("onboarding_checklists").select("*").eq("id", workflow_id).eq("firm_id", current_user["firm_id"]).maybe_single().execute().data
    if not wf:
        raise HTTPException(status_code=404, detail="Onboarding workflow not found")

    steps = db.table("onboarding_checklist_steps").select("step_number,status,title").eq("workflow_id", workflow_id).execute().data or []
    step_map = {s["step_number"]: s["status"] for s in steps}
    incomplete = [n for n in _MANDATORY_CHECKLIST_STEPS if step_map.get(n) not in ("done", "skipped")]
    if incomplete:
        step_titles = {s["step_number"]: s.get("title", str(s["step_number"])) for s in steps}
        missing = [step_titles.get(n, str(n)) for n in sorted(incomplete)]
        raise HTTPException(status_code=422, detail=f"Mandatory steps incomplete: {', '.join(missing)}")

    privileged_for(db).table("onboarding_checklists").update({
        "status": "completed", "completed_at": now, "progress_pct": 100, "updated_at": now,
    }).eq("id", workflow_id).eq("firm_id", current_user["firm_id"]).eq("client_id", wf["client_id"]).execute()

    # Mark client as active
    try:
        privileged_for(db).table("clients").update({"status": "active", "updated_at": now}).eq("id", wf["client_id"]).eq("firm_id", current_user["firm_id"]).execute()
    except Exception as swallowed:
        capture_soft_failure(swallowed, operation="lifecycle.onboarding_client_activate", firm_id=current_user.get("firm_id"), client_id=wf.get("client_id"))

    timeline_service.log(
        wf["client_id"], "lifecycle", "Client Activated",
        "All onboarding steps verified — client activated", "success",
        firm_id=current_user["firm_id"],
        entity_type="onboarding_checklist", entity_id=workflow_id,
        actor_id=current_user.get("auth_user_id"),
    )
    try:
        privileged_for(db).table("client_lifecycle_events").insert({
            "id":          str(uuid.uuid4()),
            "firm_id":     current_user["firm_id"],
            "client_id":   wf["client_id"],
            "event_type":  "client_activated",
            "description": "Client activated after completing onboarding checklist",
            "created_at":  now,
        }).execute()
    except Exception as swallowed:
        capture_soft_failure(swallowed, operation="lifecycle.onboarding_activate_event", firm_id=current_user.get("firm_id"), client_id=wf.get("client_id"))

    all_steps = db.table("onboarding_checklist_steps").select("*").eq("workflow_id", workflow_id).order("step_number").execute().data or []
    return api_response(True, _enrich_workflow({**wf, "status": "completed", "completed_at": now, "progress_pct": 100}, all_steps))


# ─── Renewals ─────────────────────────────────────────────────────────────────

@router.get("/renewals")
def list_renewals(
    status: Optional[str] = Query(None),
    financial_year: Annotated[OptionalFYLabel, Query()] = None,
    limit: int = Query(50),
    offset: int = Query(0),
    current_user: dict = Depends(rbac("client", "read")),
):
    db = _db()
    if not db:
        result = list(_MOCK_RENEWALS)
        if status:
            result = [r for r in result if r.get("status") == status]
        if financial_year:
            result = [r for r in result if r.get("financial_year") == financial_year]
        result = filter_by_client(current_user, result)
        return api_response(True, result[offset: offset + limit])

    q = db.table("renewals").select("*").eq("firm_id", current_user["firm_id"])
    if status:
        q = q.eq("status", status)
    if financial_year:
        q = q.eq("financial_year", financial_year)
    res = q.order("renewal_date").range(offset, offset + limit - 1).execute()
    # renewals.client_id is NOT NULL, so this drops every renewal outside the
    # caller's book rather than merely reordering the page.
    return api_response(True, filter_by_client(current_user, res.data or []))


@router.post("/renewals")
def create_renewal(
    data: RenewalIn,
    current_user: dict = Depends(rbac("client", "write")),
):
    assert_client_access(current_user, data.client_id)
    db = _db()
    now = datetime.now(timezone.utc).isoformat()
    # renewals.renewal_date is nullable (migration 438) — a renewal genuinely
    # may not have a date yet, and inventing one (this used to default to a
    # year from today) wrote a date nobody chose as if the CA had typed it.
    # Leaving it blank stores NULL; every reader already treats an absent
    # renewal_date as "no date set" rather than "overdue" (see 438's own note).
    renewal_date = data.renewal_date
    db_status = _RENEWAL_STATUS_MAP.get(data.status, "pending")

    row = {
        "id":             str(uuid.uuid4()),
        "firm_id":        current_user["firm_id"],
        "client_id":      data.client_id,
        "financial_year": data.financial_year,
        "renewal_date":   renewal_date,
        "fee_paise":      int(data.value_paise),  # schema column is fee_paise
        "status":         db_status,
        "notes":          data.notes,
        "created_at":     now,
        "updated_at":     now,
        # renewals.service_type (migration 438) — previously accepted on the
        # request and dropped before the INSERT, so it read back blank on
        # every reload. Now a real column, stored on both paths.
        "service_type":   data.service_type,
    }

    if not db:
        _MOCK_RENEWALS.append(row)
        timeline_service.log(
            data.client_id, "lifecycle", "Renewal Created",
            f"Renewal created for FY {data.financial_year}", "info",
            firm_id=current_user["firm_id"],
        )
        return api_response(True, row)

    # DB insert — updated_at is left to the column's own DEFAULT/trigger.
    db_row = {k: v for k, v in row.items() if k not in ("updated_at",)}
    db.table("renewals").insert(db_row).execute()
    timeline_service.log(
        data.client_id, "lifecycle", "Renewal Created",
        f"Renewal created for FY {data.financial_year}", "info",
        firm_id=current_user["firm_id"],
        entity_type="renewal", entity_id=row["id"],
        actor_id=current_user.get("auth_user_id"),
    )
    return api_response(True, row)


@router.patch("/renewals/{renewal_id}/status")
def update_renewal_status(
    renewal_id: str,
    data: RenewalStatusIn,
    current_user: dict = Depends(rbac("client", "write")),
):
    db = _db()
    _assert_row_scope(db, current_user, "renewals", renewal_id, "Renewal", _MOCK_RENEWALS)
    now = datetime.now(timezone.utc).isoformat()
    db_status = _RENEWAL_STATUS_MAP.get(data.status, data.status.lower())
    update: dict = {"status": db_status, "updated_at": now}
    if data.notes:
        update["notes"] = data.notes

    severity_map = {"accepted": "success", "rejected": "warning", "expired": "critical", "sent": "info"}
    severity = severity_map.get(db_status, "info")

    if not db:
        for r in _MOCK_RENEWALS:
            if r["id"] == renewal_id:
                r.update(update)
                timeline_service.log(
                    r["client_id"], "lifecycle", f"Renewal {data.status}",
                    f"Renewal status changed to {data.status}", severity,
                    firm_id=current_user["firm_id"],
                )
                return api_response(True, r)
        raise HTTPException(status_code=404, detail="Renewal not found")

    existing = db.table("renewals").select("*").eq("id", renewal_id).eq("firm_id", current_user["firm_id"]).maybe_single().execute().data
    if not existing:
        raise HTTPException(status_code=404, detail="Renewal not found")

    res = db.table("renewals").update(update).eq("id", renewal_id).eq("firm_id", current_user["firm_id"]).execute()
    timeline_service.log(
        existing["client_id"], "lifecycle", f"Renewal {data.status}",
        f"Renewal status changed to {data.status}", severity,
        firm_id=current_user["firm_id"],
        entity_type="renewal", entity_id=renewal_id,
        actor_id=current_user.get("auth_user_id"),
    )
    return api_response(True, (res.data or [{}])[0])

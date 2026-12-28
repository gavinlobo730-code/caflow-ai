"""
Health router — Client health scoring, overrides, alerts, and dashboard.

Phase 7: Unified Intelligence Layer — PracticeSync
Updated: Product Bible Chapter 16 — 7-dimension weighted health model.

Score dimensions and weights (Product Bible Chapter 16):
  compliance_health    25%  — Overdue returns (-25 each), late filings (-8), pending notices (-20)
  accounting_quality   20%  — Bank reconciliation age, unclosed periods, suspense balance
  work_progress        15%  — Overdue work items (by age), at-risk items
  document_health      15%  — Outstanding requests, missing required docs
  ai_risk_signals      10%  — Open critical insights (-20), open warnings (-10)
  open_notices         10%  — Per notice: -15 to -40 based on age and deadline proximity
  client_responsiveness 5%  — Portal login recency, average upload delay vs. baseline

Score bands (Product Bible):
  80–100  Healthy
  65–79   Good
  50–64   Needs Attention
  35–49   At Risk
  0–34    Critical

Hard overrides force Critical regardless of computed score (Product Bible Chapter 16):
  - Government notice with response deadline missed
  - Advance tax missed 2+ consecutive instalments
  - GSTR-3B overdue > 2 months
  - Income tax return overdue > 6 months
  - Bank reconciliation not done > 6 months
  - Open critical AI insight unacknowledged > 14 days

Integer arithmetic only — no float. Scores stored as integers 0–100.
Weighted contributions use integer paise-style scaling: score * weight_bp // 10000
  where weight_bp is the weight in basis points (e.g. 25% = 2500 bp).

CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT
"""
from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from typing import Optional
from datetime import datetime, timezone, date, time, timedelta
import contextvars
import uuid
from time import monotonic as _monotonic

from models.common import api_response
from core.permissions import rbac
from services import workflow_events
from services.audit_service import audited
from core.observability import capture_soft_failure as _report_soft_failure
from core.authz import filter_by_client, assert_client_access, can_access_client, effective_client_ids
from services.timeline_service import timeline_service
from core.ist_clock import IST, ist_date_of, ist_today
from domain.health.scoring import DIMENSION_WEIGHTS_BP, DIMENSIONS, grade, is_at_risk, is_critical, weighted_score
from domain.health.overrides import apply_overrides, as_payload
from domain.practice.compliance_overdue import FILED, SETTLED, overdue_records
from core import db_provider
from core.db_provider import privileged_for
from core.db_paging import fetch_all
from domain.banking import reconciliation_age as bank_age
from domain.day_text import day_text
from domain import notices as notices_domain

router = APIRouter(prefix="/api/health", tags=["health"])

#: The reads a calculation lost. Every dimension below swallows a failed read and counts as 100, so that one failed read does not look
#: like a finding about the client (the right call for a score a person is looking at). A score STORED from a calculation that lost
#: a read is a different thing: it overwrites the last good one, and a client that was Critical would read 98 and Healthy until the
#: next night. `recalculate_clients` collects the losses of each client here and stores nothing for a client that lost any.
_lost_reads: contextvars.ContextVar[Optional[list]] = contextvars.ContextVar("health_lost_reads", default=None)


def capture_soft_failure(exc: Exception, **context) -> None:
    """Report a swallowed failure (`core.observability`) and, while a calculation is being collected, note which read was lost."""
    sink = _lost_reads.get()
    if sink is not None:
        sink.append(context.get("operation"))
    _report_soft_failure(exc, **context)


class _ScoreIncomplete(Exception):
    """A calculation that lost one or more reads: its score is not stored."""


class _NothingToScore(Exception):
    """A client with nothing on record for the engine to judge: no score is stored (POST-A-288)."""


def _has_anything_to_score_db(db, client_id: str, firm_id: str) -> bool:
    """True when at least one source the engine reads holds a row for this client (POST-A-288).

    A client for whom NONE of these holds a row has given the engine nothing to judge, and the engine starts every dimension at 100
    and takes points off for what it finds, so it would score such a client near 100 (98: only the portal-login line takes points) and
    call it neither critical nor at risk. That is the absence of information read as the absence of a problem, which `client_risk`'s
    docstring exists to stop. Any row at all counts, a filed return and a closed notice included: they are what a good score is made
    of. The sources are everything the engine reads: the tables of the seven dimensions, the two the hard-override detector reads
    on its own (GSTR-3B returns and advance-tax instalments, so a client whose only record is a return overdue by more than two
    months is Critical and not "not yet scored") and the CA's own live overrides.

    A probe that cannot be read is NOT an answer: it is reported as a lost read (so the calculation is refused and nothing is
    stored, as for every other lost read) and counts as evidence here, because "we could not look" must never be turned into
    "there is nothing to look at"."""
    # One literal chain per source, so that the firm-scope reader and the visibility guards can see each query.
    probes = (
        ("compliance_records", lambda: db.table("compliance_records").select("id").eq("firm_id", firm_id).eq("client_id", client_id).limit(1)),
        ("government_notices", lambda: db.table("government_notices").select("id").eq("firm_id", firm_id).eq("client_id", client_id).limit(1)),
        ("tasks", lambda: db.table("tasks").select("id").eq("firm_id", firm_id).eq("client_id", client_id).limit(1)),
        ("document_requests", lambda: privileged_for(db).table("document_requests").select("id").eq("firm_id", firm_id).eq("client_id", client_id).limit(1)),
        ("ai_insights", lambda: db.table("ai_insights").select("id").eq("firm_id", firm_id).eq("client_id", client_id).limit(1)),
        ("bank_transactions", lambda: _bank_db(db).table("bank_transactions").select("id").eq("firm_id", firm_id).eq("client_id", client_id).limit(1)),
        ("client_portal_sessions", lambda: db.table("client_portal_sessions").select("id").eq("firm_id", firm_id).eq("client_id", client_id).limit(1)),
        ("gstr3b_returns", lambda: db.table("gstr3b_returns").select("id").eq("firm_id", firm_id).eq("client_id", client_id).limit(1)),
        ("advance_tax_payments", lambda: db.table("advance_tax_payments").select("id").eq("firm_id", firm_id).eq("client_id", client_id).limit(1)),
        ("health_overrides", lambda: db.table("health_overrides").select("id").eq("firm_id", firm_id).eq("client_id", client_id).eq("is_active", True).limit(1)),
    )
    for source, probe in probes:
        try:
            if probe().execute().data:
                return True
        except Exception as exc:
            capture_soft_failure(exc, operation="health.evidence", source=source, firm_id=firm_id, client_id=client_id)
            return True
    return False


def _forget_a_score_made_of_nothing(db, firm_id: str, client_id: str) -> bool:
    """Remove the stored score of a client that has nothing on record, so it reads "not yet scored" again; True when there was one.

    A score stored for a client the engine now has nothing to judge was made of nothing (the Calculate button and the client
    Overview's first visit stored 98 for empty clients long before the nightly sweep did), or of rows that no longer exist; either way
    it is a figure about no information, and left in place it would stay Healthy and counted for ever, while Calculate now refuses to
    refresh it. The history rows are kept: they are what was shown on the day. Pinned by firm and client."""
    gone = db.table("health_scores").delete().eq("firm_id", firm_id).eq("client_id", client_id).execute().data or []
    return bool(gone)


def _calculate_scores_or_say_a_read_was_lost(db, client_id: str, firm_id: str) -> dict:
    """The score of a client from the books as they are, or `_ScoreIncomplete` when a read behind it failed.

    Every dimension swallows a failed read and counts as 100 (right for a figure a person is looking at), so a score computed through a
    lost read is falsely healthy, and STORING it replaces the last good one: a client that was Critical would read 98 until the next
    calculation. The nightly sweep and the Recalculate button have refused to store such a score since POST-A-282; the single-client
    Calculate route did not, and this is the one place all three ask.

    `_NothingToScore` (raised by `_calculate_scores_db` for a client the engine has nothing on record to judge, POST-A-288) is not a
    lost read and is not caught here: each of the three callers words it its own way."""
    lost: list = []
    token = _lost_reads.set(lost)
    try:
        scores = _calculate_scores_db(db, client_id, firm_id)
    finally:
        _lost_reads.reset(token)
    if lost:
        # Nothing is stored: the last good score stays, or the client stays "not yet scored", and the loss is counted.
        raise _ScoreIncomplete(f"{len(lost)} read(s) lost, so no score was stored: {sorted(set(map(str, lost)))}")
    return scores


# ─── In-memory mock stores ────────────────────────────────────────────────────

_MOCK_SCORES:    dict[str, dict] = {}   # client_id → score row
_MOCK_HISTORY:   list[dict]      = []
_MOCK_OVERRIDES: list[dict]      = []
_MOCK_ALERTS:    list[dict]      = []


_db = db_provider.request_db_or_none
_service_db = db_provider.service_db_or_none


def _bank_db(db):
    """The database a client's UNRECONCILED BANK LINES are asked of.

    The health score is the server's finding about a client, the same figure for
    whoever opens it, and its bank-reconciliation age is one of its inputs. The
    bank tables answer a signed-in person only if their Banking access reaches
    them (migration 524), and a read the person's tier hides comes back as
    ZERO ROWS, not as an error: a Manager whose Banking a Partner has blocked
    would have the six-month hard override missed and `accounting_quality`
    scored 100 for a client whose bank has not been reconciled in a year, which
    is the false-clean answer a failed read is refused for. The client the score
    is for was checked by the route (`assert_client_access`) or is one of the
    firm's own in the nightly run, so the read goes through the service client
    and asks nothing more of the caller. Only a COUNT-LIKE fact comes out of it
    (is there a line older than N days), never a narration or a name.
    """
    return _service_db() or db


def _bank_gap_db(db, client_id: str, firm_id: str, before: date) -> Optional[bank_age.Gap]:
    """The earliest bank line dated before `before` that the bank is not reconciled for, or None (POST-A-683).

    `domain/banking/reconciliation_age` says what counts and why: a line nobody has dealt with, or a posted line no completed
    reconciliation of its account covers. A set-aside line and a ticked one never count. Every read goes through `_bank_db`, so a
    person whose Banking is blocked does not read a clean bank (POST-A-005). Each read of the lines is one row at most."""
    bank = _bank_db(db)

    def _lines():
        return (_bank_db(db).table("bank_transactions").select("transaction_date")
                .eq("firm_id", firm_id).eq("client_id", client_id).eq("reconciled", False)
                .lt("transaction_date", before.isoformat()))

    open_row = (_lines().or_(bank_age.open_state_filter())
                .order("transaction_date").limit(1).execute().data or [None])[0]
    gaps = [bank_age.gap_from_row(open_row, not_entered=True)]

    statements = fetch_all(lambda: bank.table("bank_statements").select("id, bank_account_id")
                           .eq("firm_id", firm_id).eq("client_id", client_id), label="health.bank_statements")
    completed = fetch_all(lambda: bank.table("bank_reconciliations").select("id, bank_account_id, period_start, period_end")
                          .eq("firm_id", firm_id).eq("client_id", client_id).eq("status", "completed"),
                          label="health.bank_reconciliations")
    spans = bank_age.covered_spans(completed)
    by_account: dict[Optional[str], list[str]] = {}
    for s in statements:
        by_account.setdefault(s.get("bank_account_id"), []).append(str(s["id"]))
    for account, ids in by_account.items():
        outside = bank_age.outside_filter(spans.get(account, []))
        for i in range(0, len(ids), 100):
            q = _lines().in_("entry_state", list(bank_age.POSTED_STATES)).in_("statement_id", ids[i:i + 100])
            if outside:
                q = q.or_(outside)
            row = (q.order("transaction_date").limit(1).execute().data or [None])[0]
            gaps.append(bank_age.gap_from_row(row, not_entered=False))
    # A line with no statement belongs to no account, so no reconciliation can cover it.
    loose = (_lines().in_("entry_state", list(bank_age.POSTED_STATES)).is_("statement_id", "null")
             .order("transaction_date").limit(1).execute().data or [None])[0]
    gaps.append(bank_age.gap_from_row(loose, not_entered=False))
    return bank_age.earliest(*gaps)




# ─── Pydantic Models ──────────────────────────────────────────────────────────

class OverrideIn(BaseModel):
    dimension: Optional[str] = None       # e.g. "compliance_health" or None for overall
    override_score: int                   # integer 0–100
    reason: str
    expires_at: Optional[str] = None


class AlertResolveIn(BaseModel):
    resolution_notes: Optional[str] = None


# ─── Product Bible Chapter 16 — the weights, bands and composite ─────────────
# MOVED to domain/health/scoring.py on 25-09-2026 and RE-EXPORTED here, so
# every existing `from routers.health import DIMENSION_WEIGHTS_BP` still works.
# The move was forced by `domain/health/overrides.py`, which has to recompute
# the composite after a CA replaces a dimension's score: a domain module
# importing a router is the wrong direction and one refactor from a cycle —
# the reasoning `domain/fixed_assets/schedule_ii.py` records for Schedule II
# Part C. Nothing about the numbers changed; a test asserts the router's names
# ARE the domain module's objects rather than copies of them.
_grade = grade
_weighted_score = weighted_score


# The Product Bible scores this dimension on two tiers, "critical" and
# "warning". ai_insights.severity has five values, and `warning` is not one of
# them: CHECK (severity IN ('critical','high','medium','low','info')). The code
# filtered on the literal 'warning', which no row can ever hold, so the -10
# branch matched nothing even once the column bug below was fixed.
#
# `high` is the mapping: it is the only severity above `medium`, so in a
# two-tier reading it is what sits directly under critical. This is the single
# judgement call in this change — a wider reading (high AND medium) would score
# clients lower, and that is a product decision, not a bug fix.
_WARNING_SEVERITY = "high"

# ─── Hard override detection ─────────────────────────────────────────────────

HARD_OVERRIDE_REASONS = {
    "notice_deadline_missed":   "Government notice with response deadline missed",
    "advance_tax_2_consecutive": "Advance tax missed 2+ consecutive instalments",
    "gstr3b_overdue_2months":   "GSTR-3B overdue > 2 months",
    "itr_overdue_6months":      "Income tax return overdue > 6 months",
    "bank_recon_6months":       "Bank reconciliation not done > 6 months",
    "critical_ai_insight_14d":  "Open critical AI insight unacknowledged > 14 days",
}


def _detect_hard_override_mock(client_id: str) -> Optional[str]:
    """Mock hard override detection — always None in mock mode."""
    return None


def _detect_hard_override_with_reason_db(db, client_id: str, firm_id: str) -> tuple[Optional[str], Optional[str]]:
    """
    Check all hard override conditions (Product Bible Chapter 16).
    Returns the first matching override key and the sentence the screen shows for it, or (None, None). The sentence is the
    key's from HARD_OVERRIDE_REASONS, except where the rule can say more (the bank's names the month, POST-A-683).
    Integer date arithmetic only.
    """
    today = ist_today()

    # 1. Government notice with response deadline missed. F5 fix: this read a
    # nonexistent "notices" table with invented column/status names — the real
    # table is government_notices (migration 052: status open/in_progress/
    # responded/closed, deadline column response_due_date).
    try:
        missed = db.table("government_notices").select("id").eq("firm_id", firm_id).eq("client_id", client_id).in_("status", ["open", "in_progress"]).lt("response_due_date", today.isoformat()).limit(1).execute().data or []
        if missed:
            return "notice_deadline_missed", HARD_OVERRIDE_REASONS["notice_deadline_missed"]
    except Exception as exc:
        capture_soft_failure(exc, operation="health.detect_hard_override_db.1", firm_id=firm_id, client_id=client_id)

    # 2. Advance tax missed 2+ consecutive instalments
    # Advance tax due dates per IT Act s.211: 15-Jun (15%), 15-Sep (45%), 15-Dec (75%), 15-Mar (100%)
    #
    # This read TWO columns that have never existed: `instalment_number` (the
    # real one is `installment_number` — the schema spells it the American way,
    # the code the British way) and `paid`, which is not a column at all. The
    # table records `paid_amount_paise` and `paid_date`, so whether an
    # instalment was missed has to be DERIVED, not read.
    #
    # PostgREST rejects an unknown column at parse time, so the whole select
    # errored on every call and the `except` below swallowed it. This override
    # has therefore never fired once, for any client, silently.
    try:
        rows = db.table("advance_tax_payments").select(
            "financial_year, installment_number, due_date, paid_amount_paise"
        ).eq("firm_id", firm_id).eq("client_id", client_id).execute().data or []

        # Missed = the statutory due date has passed and nothing was paid
        # against it. A part-paid instalment is a shortfall, not a miss — s.234C
        # charges interest on it, which is a different signal from "ignored".
        today_iso = today.isoformat()
        by_fy: dict[str, list[int]] = {}
        for r in rows:
            due = r.get("due_date") or ""
            if due and due < today_iso and not (r.get("paid_amount_paise") or 0):
                by_fy.setdefault(r.get("financial_year") or "", []).append(
                    int(r.get("installment_number") or 0))

        # Grouped by financial year on purpose: instalment numbers restart at 1
        # every year, so pooling them would read FY25-26 #1 and FY26-27 #2 as a
        # consecutive pair and flag a client who missed one instalment in each
        # of two different years.
        for nums in by_fy.values():
            ordered = sorted(set(nums))
            for i in range(len(ordered) - 1):
                if ordered[i + 1] == ordered[i] + 1:
                    return "advance_tax_2_consecutive", HARD_OVERRIDE_REASONS["advance_tax_2_consecutive"]
    except Exception as exc:
        capture_soft_failure(exc, operation="health.detect_hard_override_db.2", firm_id=firm_id, client_id=client_id)

    # 3. GSTR-3B overdue > 2 months (CGST Act s.39). F5 fix: this read a
    # nonexistent "gst_returns" table. The real gstr3b_returns (migration 036)
    # has no due-date column — periods are "MMYYYY" and the return is due the
    # 20th of the following month (CLAUDE.md), so overdue-ness is derived
    # here: any non-submitted row whose statutory due date is 61+ days past.
    try:
        rows = db.table("gstr3b_returns").select("period, status").eq("firm_id", firm_id).eq("client_id", client_id).neq("status", "submitted").execute().data or []
        for r in rows:
            period = str(r.get("period") or "")
            if len(period) != 6 or not period.isdigit():
                continue
            m, y = int(period[:2]), int(period[2:])
            if not 1 <= m <= 12:
                continue
            due_m, due_y = (m + 1, y) if m < 12 else (1, y + 1)
            if (today - date(due_y, due_m, 20)).days > 61:
                return "gstr3b_overdue_2months", HARD_OVERRIDE_REASONS["gstr3b_overdue_2months"]
    except Exception as exc:
        capture_soft_failure(exc, operation="health.detect_hard_override_db.3", firm_id=firm_id, client_id=client_id)

    # 4. Income tax return overdue > 6 months (IT Act s.139). R3.13d: reads
    # compliance_records (System A) — compliance_tasks (System B, the table
    # this used to query) is being retired, and this query referenced a
    # task_type column and a "Pending" status value that never existed on it.
    try:
        six_months_ago = (today - timedelta(days=183)).isoformat()
        itr = (db.table("compliance_records").select("id")
               .eq("firm_id", firm_id).eq("client_id", client_id)
               .eq("obligation_type", "ITR")
               .not_.in_("status", list(SETTLED))
               .lt("due_date", six_months_ago).limit(1).execute().data or [])
        if itr:
            return "itr_overdue_6months", HARD_OVERRIDE_REASONS["itr_overdue_6months"]
    except Exception as exc:
        capture_soft_failure(exc, operation="health.detect_hard_override_db.4", firm_id=firm_id, client_id=client_id)

    # 5. Bank reconciliation not done > 6 months: a line nobody has dealt with, or a posted line no completed reconciliation
    # covers, dated more than 183 days ago. A set-aside line is not one (POST-A-683, `domain/banking/reconciliation_age`).
    try:
        gap = _bank_gap_db(db, client_id, firm_id, today - timedelta(days=183))
        if gap:
            return "bank_recon_6months", f"{HARD_OVERRIDE_REASONS['bank_recon_6months']}: {gap.sentence()}"
    except Exception as exc:
        capture_soft_failure(exc, operation="health.detect_hard_override_db.5", firm_id=firm_id, client_id=client_id)

    # 6. Open critical AI insight unacknowledged > 14 days
    try:
        fourteen_days_ago = (today - timedelta(days=14)).isoformat()
        critical_insight = db.table("ai_insights").select("id").eq("firm_id", firm_id).eq("client_id", client_id).eq("severity", "critical").eq("status", "open").lt("created_at", fourteen_days_ago).limit(1).execute().data or []
        if critical_insight:
            return "critical_ai_insight_14d", HARD_OVERRIDE_REASONS["critical_ai_insight_14d"]
    except Exception as exc:
        capture_soft_failure(exc, operation="health.detect_hard_override_db.6", firm_id=firm_id, client_id=client_id)

    return None, None


def _detect_hard_override_db(db, client_id: str, firm_id: str) -> Optional[str]:
    """The first matching override key, or None (the sentence is `_detect_hard_override_with_reason_db`'s)."""
    return _detect_hard_override_with_reason_db(db, client_id, firm_id)[0]


# ─── Dimension score helpers ──────────────────────────────────────────────────

def _dim_compliance_health_db(db, client_id: str, firm_id: str) -> int:
    """
    compliance_health (25%) — Product Bible Chapter 16.
    Start 100:
      -25 per overdue return (CGST Act s.37/39, IT Act s.139)
      -8  per late filing (filed after due date)
      -20 per pending government notice
    """
    score = 100

    # R3.13d: reads compliance_records (System A) — compliance_tasks (System
    # B) is being retired, and these queries referenced a "Pending" status
    # value and a filed_late column that never existed on it.
    try:
        # THE ONE RULE (`domain/practice/compliance_overdue`, POST-A-280): the date alone missed an obligation somebody moved to "Overdue"
        # by hand with a date ahead or none, which every other reader counts. The unsettled ones are read and the rule judges them: a
        # client has a few dozen obligations a year, so this is not a read that grows with the ledger.
        unsettled = (db.table("compliance_records").select("id, status, due_date")
                     .eq("firm_id", firm_id).eq("client_id", client_id).is_("deleted_at", "null")
                     .not_.in_("status", list(SETTLED)).execute().data or [])
        score -= len(overdue_records(unsettled, ist_today())) * 25
    except Exception as exc:
        capture_soft_failure(exc, operation="health.dim_compliance_health_db.1", firm_id=firm_id, client_id=client_id)

    try:
        filed = (db.table("compliance_records").select("due_date, filed_date")
                 .eq("firm_id", firm_id).eq("client_id", client_id)
                 .in_("status", list(FILED)).execute().data or [])
        late_filings = [
            r for r in filed
            if r.get("filed_date") and r.get("due_date") and r["filed_date"] > r["due_date"]
        ]
        score -= len(late_filings) * 8
    except Exception as exc:
        capture_soft_failure(exc, operation="health.dim_compliance_health_db.2", firm_id=firm_id, client_id=client_id)

    try:
        pending_notices = db.table("government_notices").select("id").eq("firm_id", firm_id).eq("client_id", client_id).in_("status", ["open", "in_progress"]).execute().data or []
        score -= len(pending_notices) * 20
    except Exception as exc:
        capture_soft_failure(exc, operation="health.dim_compliance_health_db.3", firm_id=firm_id, client_id=client_id)

    return max(0, score)


def _dim_accounting_quality_db(db, client_id: str, firm_id: str) -> int:
    """
    accounting_quality (20%) — Product Bible Chapter 16.
    Start 100:
      -30 if bank reconciliation age > 30 days
      -50 if bank reconciliation age > 90 days
      -20 if unclosed accounting periods exist
    """
    score = 100
    today = ist_today()

    # The bank's reconciliation age is the one rule the six-month override asks (`_bank_gap_db`, POST-A-683): a set-aside line,
    # or a posted line its month's completed reconciliation covers, takes nothing off.
    try:
        if _bank_gap_db(db, client_id, firm_id, today - timedelta(days=90)):
            score -= 50
        elif _bank_gap_db(db, client_id, firm_id, today - timedelta(days=30)):
            score -= 30
    except Exception as exc:
        capture_soft_failure(exc, operation="health.dim_accounting_quality_db", firm_id=firm_id, client_id=client_id)

    return max(0, score)


def _dim_work_progress_db(db, client_id: str, firm_id: str) -> int:
    """
    work_progress (15%) — Product Bible Chapter 16.
    Start 100, -15 per overdue work item, -10 per at-risk item (within 3 days of due).
    """
    score = 100
    today = ist_today()
    at_risk_cutoff = (today + timedelta(days=3)).isoformat()

    # F5 fix: "work_items" never existed — work lives in tasks (migration 002;
    # status vocabulary is lowercase: todo/in_progress/waiting_client/…).
    try:
        overdue = db.table("tasks").select("id").eq("firm_id", firm_id).eq("client_id", client_id).eq("status", "in_progress").lt("due_date", today.isoformat()).execute().data or []
        score -= len(overdue) * 15
    except Exception as exc:
        capture_soft_failure(exc, operation="health.dim_work_progress_db.1", firm_id=firm_id, client_id=client_id)

    try:
        at_risk = db.table("tasks").select("id").eq("firm_id", firm_id).eq("client_id", client_id).eq("status", "in_progress").gte("due_date", today.isoformat()).lte("due_date", at_risk_cutoff).execute().data or []
        score -= len(at_risk) * 10
    except Exception as exc:
        capture_soft_failure(exc, operation="health.dim_work_progress_db.2", firm_id=firm_id, client_id=client_id)

    return max(0, score)


def _dim_document_health_db(db, client_id: str, firm_id: str) -> int:
    """
    document_health (15%) — Product Bible Chapter 16.
    Start 100, -15 per outstanding document request, -25 per missing required doc.
    """
    score = 100

    try:
        # SPELLED AS THE TABLE'S CHECK ALLOWS (POST-A-341): `document_requests.status` is 'pending' or 'fulfilled' (migration 024). This read
        # said "Pending", which no row can hold, so a client with outstanding requests lost nothing here, ever. Its two siblings further
        # down this file were corrected earlier and say so.
        outstanding = privileged_for(db).table("document_requests").select("id").eq("firm_id", firm_id).eq("client_id", client_id).eq("status", "pending").execute().data or []
        score -= len(outstanding) * 15
    except Exception as exc:
        capture_soft_failure(exc, operation="health.dim_document_health_db", firm_id=firm_id, client_id=client_id)

    return max(0, score)


def _dim_ai_risk_signals_db(db, client_id: str, firm_id: str) -> int:
    """
    ai_risk_signals (10%) — Product Bible Chapter 16.
    Start 100, -20 per open critical insight, -10 per open warning.
    """
    score = 100

    try:
        critical = db.table("ai_insights").select("id").eq("firm_id", firm_id).eq("client_id", client_id).eq("severity", "critical").eq("status", "open").execute().data or []
        score -= len(critical) * 20
    except Exception as exc:
        capture_soft_failure(exc, operation="health.dim_ai_risk_signals_db.1", firm_id=firm_id, client_id=client_id)

    try:
        warnings = db.table("ai_insights").select("id").eq("firm_id", firm_id).eq("client_id", client_id).eq("severity", _WARNING_SEVERITY).eq("status", "open").execute().data or []
        score -= len(warnings) * 10
    except Exception as exc:
        capture_soft_failure(exc, operation="health.dim_ai_risk_signals_db.2", firm_id=firm_id, client_id=client_id)

    return max(0, score)


def _dim_open_notices_db(db, client_id: str, firm_id: str) -> int:
    """
    open_notices (10%) — Product Bible Chapter 16.
    Start 100, per notice: -15 to -40 based on age and deadline proximity.
      < 7 days to deadline → -40
      7–30 days → -25
      > 30 days → -15
    """
    score = 100
    today = ist_today()

    try:
        notices = db.table("government_notices").select("id, response_due_date").eq("firm_id", firm_id).eq("client_id", client_id).in_("status", ["open", "in_progress"]).execute().data or []
        for notice in notices:
            deadline_str = notice.get("response_due_date")
            if deadline_str:
                try:
                    deadline = date.fromisoformat(deadline_str[:10])
                    days_left = (deadline - today).days
                    if days_left < 7:
                        score -= 40
                    elif days_left <= 30:
                        score -= 25
                    else:
                        score -= 15
                except Exception:
                    score -= 15
            else:
                score -= 15
    except Exception as exc:
        capture_soft_failure(exc, operation="health.dim_open_notices_db", firm_id=firm_id, client_id=client_id)

    return max(0, score)


def _dim_client_responsiveness_db(db, client_id: str, firm_id: str) -> int:
    """
    client_responsiveness (5%) — Product Bible Chapter 16.
    Start 100:
      -30 if no portal login in last 30 days
      -20 if no portal login in last 14 days (but within 30)
      -10 per document request outstanding > 7 days
    """
    score = 100
    today = ist_today()

    try:
        cutoff_14 = (today - timedelta(days=14)).isoformat()
        cutoff_30 = (today - timedelta(days=30)).isoformat()

        recent_login = db.table("client_portal_sessions").select("id").eq("firm_id", firm_id).eq("client_id", client_id).gte("created_at", cutoff_14).limit(1).execute().data or []
        if not recent_login:
            login_30d = db.table("client_portal_sessions").select("id").eq("firm_id", firm_id).eq("client_id", client_id).gte("created_at", cutoff_30).limit(1).execute().data or []
            if not login_30d:
                score -= 30
            else:
                score -= 20
    except Exception as exc:
        capture_soft_failure(exc, operation="health.dim_client_responsiveness_db.1", firm_id=firm_id, client_id=client_id)

    try:
        stale_cutoff = (today - timedelta(days=7)).isoformat()
        # Spelled as the table's CHECK allows, for the same reason as the document-health read above (POST-A-341).
        stale_requests = privileged_for(db).table("document_requests").select("id").eq("firm_id", firm_id).eq("client_id", client_id).eq("status", "pending").lt("created_at", stale_cutoff).execute().data or []
        score -= len(stale_requests) * 10
    except Exception as exc:
        capture_soft_failure(exc, operation="health.dim_client_responsiveness_db.2", firm_id=firm_id, client_id=client_id)

    return max(0, score)


# ─── Manual overrides: fetch, and what must never reach a write ──────────────

#: Keys `_calculate_scores_*` returns that are NOT columns of `health_scores`.
#: `dimensions` IS one (jsonb); these two are not, and the returned dict is
#: spread into an upsert at two call sites — so sending them raises PGRST204
#: against a real database and passes in mock mode, which is exactly the shape
#: migration 291 had to repair on `form_26as_reconciliations`.
_NOT_COLUMNS = ("overridden_dimensions", "ignored_overrides")


def _columns_only(scores: dict) -> dict:
    """The half of a computed score that `health_scores` can store."""
    return {k: v for k, v in scores.items() if k not in _NOT_COLUMNS}


def _overrides_mock(client_id: str) -> list[dict]:
    return [o for o in _MOCK_OVERRIDES
            if o.get("client_id") == client_id and o.get("is_active")]


def _overrides_db(db, client_id: str, firm_id: str) -> list[dict]:
    """The client's live overrides. Bounded by construction — a handful of rows
    per client — beside the seven dimension queries this calculation already
    makes, so it adds one round trip and no scan.

    Only `is_active` rows: a withdrawn override is history and the CA already
    saw it go. Expiry is NOT filtered here and is deliberately the domain
    module's job, because `expires_at` is a timestamptz and the question is
    which INDIAN day it is — a `lte` against a UTC now is wrong for five and a
    half hours of every day.
    """
    try:
        res = (db.table("health_overrides")
               .select("id, dimension, override_score, reason, expires_at, "
                       "is_active, override_at, created_at")
               .eq("firm_id", firm_id).eq("client_id", client_id)
               .eq("is_active", True).execute())
        return res.data or []
    except Exception as exc:
        capture_soft_failure(exc, operation="health.overrides_db",
                             firm_id=firm_id, client_id=client_id)
        return []


# ─── Score calculation ────────────────────────────────────────────────────────

def _calculate_scores_mock(client_id: str) -> dict:
    """
    Mock calculation — representative values for UI development.
    All arithmetic is integer — never float.
    """
    dim_scores = {
        "compliance_health":     88,
        "accounting_quality":    90,
        "work_progress":         75,
        "document_health":       85,
        "ai_risk_signals":       70,
        "open_notices":          100,
        "client_responsiveness": 48,
    }

    # The CA's own corrections replace their dimensions FIRST, and the hard
    # override is applied AFTER — so a manual override can raise a score and
    # still not mask a Chapter 16 Critical condition, which the create_override
    # handler's own comment names as the thing to prevent.
    _applied = apply_overrides(dim_scores, _overrides_mock(client_id),
                               as_at=ist_today())
    dim_scores = _applied.scores
    overall_score = _applied.overall_score
    band = _grade(overall_score)
    hard_override = _detect_hard_override_mock(client_id)
    if hard_override:
        band = "Critical"
        overall_score = min(overall_score, 34)

    return {
        **as_payload(_applied),
        **{f"{k}_score": v for k, v in dim_scores.items()},
        "dimensions": {
            k: {
                "score":    v,
                "weight":   DIMENSION_WEIGHTS_BP[k],           # stored as bp int
                "weighted": (v * DIMENSION_WEIGHTS_BP[k]) // 10000,
            }
            for k, v in dim_scores.items()
        },
        "overall_score":  overall_score,
        "grade":          band,
        "health_grade":   band,      # legacy alias
        "trend":          "+0",
        "hard_override":  hard_override,
        "hard_override_reason": HARD_OVERRIDE_REASONS.get(hard_override) if hard_override else None,
        "is_critical":    is_critical(overall_score, hard_override),
        "is_at_risk":     is_at_risk(overall_score),
        # Legacy flat columns kept for backward-compat with existing DB rows
        "compliance_score":        dim_scores["compliance_health"],
        "accounting_score":        dim_scores["accounting_quality"],
        "documents_score":         dim_scores["document_health"],
        "responsiveness_score":    dim_scores["client_responsiveness"],
        "relationship_risk_score": 100,
        "financial_risk_score":    dim_scores["open_notices"],
        "engagement_health_score": dim_scores["work_progress"],
    }


def _calculate_scores_db(db, client_id: str, firm_id: str) -> dict:
    """
    Real DB score calculation — Product Bible Chapter 16 dimensions.
    Integer arithmetic only — no float.

    Raises `_NothingToScore` for a client with no row in any source the dimensions read (POST-A-288): the engine starts every dimension
    at 100, so such a client would be stored as 98 and counted Healthy, which says "no problem" about "no information".
    """
    if not _has_anything_to_score_db(db, client_id, firm_id):
        raise _NothingToScore(f"client {client_id} has nothing on record for the engine to judge")
    dim_scores = {
        "compliance_health":     _dim_compliance_health_db(db, client_id, firm_id),
        "accounting_quality":    _dim_accounting_quality_db(db, client_id, firm_id),
        "work_progress":         _dim_work_progress_db(db, client_id, firm_id),
        "document_health":       _dim_document_health_db(db, client_id, firm_id),
        "ai_risk_signals":       _dim_ai_risk_signals_db(db, client_id, firm_id),
        "open_notices":          _dim_open_notices_db(db, client_id, firm_id),
        "client_responsiveness": _dim_client_responsiveness_db(db, client_id, firm_id),
    }

    # See the mock twin above: overrides first, hard override last.
    _applied = apply_overrides(dim_scores, _overrides_db(db, client_id, firm_id),
                               as_at=ist_today())
    dim_scores = _applied.scores
    overall_score = _applied.overall_score
    hard_override, hard_override_reason = _detect_hard_override_with_reason_db(db, client_id, firm_id)
    band = _grade(overall_score)
    if hard_override:
        band = "Critical"
        overall_score = min(overall_score, 34)

    return {
        **as_payload(_applied),
        **{f"{k}_score": v for k, v in dim_scores.items()},
        "dimensions": {
            k: {
                "score":    v,
                "weight":   DIMENSION_WEIGHTS_BP[k],
                "weighted": (v * DIMENSION_WEIGHTS_BP[k]) // 10000,
            }
            for k, v in dim_scores.items()
        },
        "overall_score":  overall_score,
        "grade":          band,
        "health_grade":   band,
        "trend":          "+0",
        "hard_override":  hard_override,
        "hard_override_reason": hard_override_reason,
        "is_critical":    is_critical(overall_score, hard_override),
        "is_at_risk":     is_at_risk(overall_score),
        # Legacy flat columns kept for backward-compat with existing DB schema
        "compliance_score":        dim_scores["compliance_health"],
        "accounting_score":        dim_scores["accounting_quality"],
        "documents_score":         dim_scores["document_health"],
        "responsiveness_score":    dim_scores["client_responsiveness"],
        "relationship_risk_score": 100,
        "financial_risk_score":    dim_scores["open_notices"],
        "engagement_health_score": dim_scores["work_progress"],
    }


# ─── Dimension detail factors ─────────────────────────────────────────────────

def _dimension_detail_mock(client_id: str, dimension: str) -> list[dict]:
    """Mock dimension detail factors for UI development."""
    details: dict[str, list[dict]] = {
        "compliance_health": [
            {"label": "GSTR-1 overdue (Apr 2026)", "impact": -25, "action_label": "File Now", "action_url": f"/clients/{client_id}/compliance/gst"},
            {"label": "Late GSTR-3B filing (Mar 2026)", "impact": -8, "action_label": "View Filing", "action_url": f"/clients/{client_id}/compliance/gst"},
        ],
        "accounting_quality": [],
        "work_progress": [
            {"label": "ITR preparation overdue by 12 days", "impact": -15, "action_label": "Assign Staff", "action_url": f"/clients/{client_id}/tasks"},
        ],
        "document_health": [
            {"label": "Bank statement request pending 5 days", "impact": -15, "action_label": "Send Reminder", "action_url": f"/clients/{client_id}/documents"},
        ],
        "ai_risk_signals": [
            {"label": "Turnover spike detected — possible scrutiny risk", "impact": -20, "action_label": "Acknowledge", "action_url": f"/clients/{client_id}/ai-insights"},
            {"label": "TDS mismatch in 26AS vs books", "impact": -10, "action_label": "Review", "action_url": f"/clients/{client_id}/ai-insights"},
        ],
        "open_notices": [],
        "client_responsiveness": [
            {"label": "No portal login in 22 days", "impact": -20, "action_label": "Send Access Link", "action_url": f"/clients/{client_id}/portal"},
            {"label": "Document request pending > 7 days", "impact": -10, "action_label": "Follow Up", "action_url": f"/clients/{client_id}/documents"},
        ],
    }
    return details.get(dimension, [])


def _dimension_detail_db(db, client_id: str, firm_id: str, dimension: str) -> list[dict]:
    """
    Real dimension detail factors from DB.
    Returns list of {label, impact, action_label, action_url}.
    """
    today = ist_today()
    factors: list[dict] = []

    if dimension == "compliance_health":
        # R3.13d: reads compliance_records (System A) — see _dim_compliance_health_db.
        try:
            # The one rule (POST-A-280), not the date alone: the unsettled obligations are read and `overdue_records` judges them.
            overdue = overdue_records((db.table("compliance_records").select("id, status, period_label, compliance_type, due_date")
                                       .eq("firm_id", firm_id).eq("client_id", client_id).is_("deleted_at", "null")
                                       .not_.in_("status", list(SETTLED)).execute().data or []), today)
            for t in overdue[:5]:
                label = t.get("period_label") or t.get("compliance_type") or "Return"
                factors.append({
                    # a hand-set Overdue may have no date, and then the label does not claim one
                    "label": f"{label} overdue" + (f" since {day_text(t['due_date'])}" if t.get("due_date") else ""),
                    "impact": -25,
                    "action_label": "File Now",
                    "action_url": f"/clients/{client_id}/compliance",
                })
        except Exception as exc:
            capture_soft_failure(exc, operation="health.dimension_detail_db.1", firm_id=firm_id, client_id=client_id)

        try:
            notices = db.table("government_notices").select("id, notice_type, section, issue_date").eq("firm_id", firm_id).eq("client_id", client_id).in_("status", ["open", "in_progress"]).execute().data or []
            for n in notices[:5]:
                factors.append({
                    "label": f"Waiting for a reply: {notices_domain.label(n)}",
                    "impact": -20,
                    "action_label": "Respond",
                    "action_url": f"/clients/{client_id}/compliance",
                })
        except Exception as exc:
            capture_soft_failure(exc, operation="health.dimension_detail_db.2", firm_id=firm_id, client_id=client_id)

    elif dimension == "accounting_quality":
        try:
            gap = _bank_gap_db(db, client_id, firm_id, today - timedelta(days=30))
            if gap:
                factors.append({
                    "label": f"Unreconciled bank transactions > 30 days old: {gap.sentence()}",
                    "impact": -30,
                    "action_label": "Reconcile",
                    "action_url": f"/clients/{client_id}/accounting",
                })
        except Exception as exc:
            capture_soft_failure(exc, operation="health.dimension_detail_db.3", firm_id=firm_id, client_id=client_id)

    elif dimension == "work_progress":
        try:
            overdue = db.table("tasks").select("id, title, due_date").eq("firm_id", firm_id).eq("client_id", client_id).eq("status", "in_progress").lt("due_date", today.isoformat()).execute().data or []
            for w in overdue[:5]:
                factors.append({
                    "label": f"{w.get('title', 'Work item')} overdue since {day_text(w.get('due_date'))}",
                    "impact": -15,
                    "action_label": "Update Status",
                    "action_url": f"/clients/{client_id}/tasks",
                })
        except Exception as exc:
            capture_soft_failure(exc, operation="health.dimension_detail_db.4", firm_id=firm_id, client_id=client_id)

    elif dimension == "document_health":
        try:
            # Two bugs on one line. `document_name` is not a column — the real
            # one is `title` — and the status filter was "Pending" while the
            # CHECK constraint only permits lowercase ('pending','fulfilled'),
            # so even with the column fixed this matched nothing.
            outstanding = privileged_for(db).table("document_requests").select("id, title, created_at").eq("firm_id", firm_id).eq("client_id", client_id).eq("status", "pending").execute().data or []
            for d in outstanding[:5]:
                factors.append({
                    "label": f"Outstanding request: {d.get('title', 'Document')}",
                    "impact": -15,
                    "action_label": "Send Reminder",
                    "action_url": f"/clients/{client_id}/documents",
                })
        except Exception as exc:
            capture_soft_failure(exc, operation="health.dimension_detail_db.5", firm_id=firm_id, client_id=client_id)

    elif dimension == "ai_risk_signals":
        try:
            critical = db.table("ai_insights").select("id, title, created_at").eq("firm_id", firm_id).eq("client_id", client_id).eq("severity", "critical").eq("status", "open").execute().data or []
            for i in critical[:5]:
                factors.append({
                    "label": i.get("title", "Critical AI insight"),
                    "impact": -20,
                    "action_label": "Acknowledge",
                    "action_url": f"/clients/{client_id}/ai-insights",
                })
        except Exception as exc:
            capture_soft_failure(exc, operation="health.dimension_detail_db.6", firm_id=firm_id, client_id=client_id)

        try:
            warnings = db.table("ai_insights").select("id, title").eq("firm_id", firm_id).eq("client_id", client_id).eq("severity", _WARNING_SEVERITY).eq("status", "open").execute().data or []
            for i in warnings[:5]:
                factors.append({
                    "label": i.get("title", "AI warning"),
                    "impact": -10,
                    "action_label": "Review",
                    "action_url": f"/clients/{client_id}/ai-insights",
                })
        except Exception as exc:
            capture_soft_failure(exc, operation="health.dimension_detail_db.7", firm_id=firm_id, client_id=client_id)

    elif dimension == "open_notices":
        try:
            notices = db.table("government_notices").select("id, notice_type, section, response_due_date").eq("firm_id", firm_id).eq("client_id", client_id).in_("status", ["open", "in_progress"]).execute().data or []
            for n in notices[:5]:
                deadline_str = n.get("response_due_date")
                if deadline_str:
                    try:
                        deadline = date.fromisoformat(deadline_str[:10])
                        days_left = (deadline - today).days
                        impact = -40 if days_left < 7 else (-25 if days_left <= 30 else -15)
                        label = f"{notices_domain.label(n)}: reply {'was due' if days_left < 0 else 'due'} {day_text(deadline)}"
                    except Exception:
                        impact = -15
                        label = notices_domain.label(n)
                else:
                    impact = -15
                    label = f"{notices_domain.label(n)}: no reply date recorded"
                factors.append({
                    "label": label,
                    "impact": impact,
                    "action_label": "Respond",
                    "action_url": f"/clients/{client_id}/compliance",
                })
        except Exception as exc:
            capture_soft_failure(exc, operation="health.dimension_detail_db.8", firm_id=firm_id, client_id=client_id)

    elif dimension == "client_responsiveness":
        try:
            cutoff_30 = (today - timedelta(days=30)).isoformat()
            login = db.table("client_portal_sessions").select("id").eq("firm_id", firm_id).eq("client_id", client_id).gte("created_at", cutoff_30).limit(1).execute().data or []
            if not login:
                factors.append({
                    "label": "No portal login in 30+ days",
                    "impact": -30,
                    "action_label": "Send Access Link",
                    "action_url": f"/clients/{client_id}/portal",
                })
        except Exception as exc:
            capture_soft_failure(exc, operation="health.dimension_detail_db.9", firm_id=firm_id, client_id=client_id)

        try:
            stale_cutoff = (today - timedelta(days=7)).isoformat()
            # The same two bugs the outstanding-requests query above carried,
            # a second time: `document_name` is not a column (it is `title`)
            # and the CHECK permits only lowercase 'pending'/'fulfilled', so
            # "Pending" matched nothing even once the name was right. Fixed
            # there and missed here because a one-off sweep found one and
            # stopped — which is why the check now runs in CI.
            stale = privileged_for(db).table("document_requests").select("id, title").eq("firm_id", firm_id).eq("client_id", client_id).eq("status", "pending").lt("created_at", stale_cutoff).execute().data or []
            for d in stale[:5]:
                factors.append({
                    "label": f"Document pending > 7 days: {d.get('title', 'Document')}",
                    "impact": -10,
                    "action_label": "Follow Up",
                    "action_url": f"/clients/{client_id}/documents",
                })
        except Exception as exc:
            capture_soft_failure(exc, operation="health.dimension_detail_db.10", firm_id=firm_id, client_id=client_id)

    return factors


# ─── Client health endpoints (Product Bible Chapter 16 API shape) ─────────────

@router.get("/clients/{client_id}")
def get_client_health(
    client_id: str,
    current_user: dict = Depends(rbac("client", "read")),
):
    """
    GET /api/health/clients/{client_id}
    Returns Product Bible Chapter 16 health shape with 7 dimensions and hard override.
    """
    assert_client_access(current_user, client_id)
    db = _db()
    # firm scope always comes from the authenticated caller — never a query
    # param (a caller-supplied firm_id here would let any authenticated user
    # read another firm's client health data; the scope must never be
    # client-controllable).
    effective_firm = current_user.get("firm_id", "")

    if not db:
        scores = _MOCK_SCORES.get(client_id) or _calculate_scores_mock(client_id)
        return api_response(True, {
            "client_id":     client_id,
            "client_name":   scores.get("client_name", "—"),
            "overall_score": scores["overall_score"],
            "grade":         scores["grade"],
            "trend":         scores.get("trend", "+0"),
            "dimensions":    scores.get("dimensions", {}),
            "hard_override": scores.get("hard_override"),
            "hard_override_reason": scores.get("hard_override_reason"),
            "is_critical":   scores["is_critical"],
            "is_at_risk":    scores["is_at_risk"],
            "last_calculated_at": scores.get("last_calculated_at"),
        })

    raw = db.table("health_scores").select("*").eq("client_id", client_id).eq("firm_id", effective_firm).limit(1).execute().data or []
    if not raw:
        # No score YET is not the same as no such client — assert_client_access
        # above already 404s a client this caller cannot see. A client that
        # exists but has never been calculated (every brand-new client, and the
        # internal practice client, which Guardrail G2 refuses to score at all)
        # answers 200 with data: null, so ClientTopBar's health-badge fetch on
        # every single client-workspace page load is not a 404 by construction
        # (sweep-accounting-hub-1-03, sweep-tds-mca-11).
        return api_response(True, None)
    row = raw[0]

    # Reconstruct dimension dict if not stored (backward compat)
    dimensions = row.get("dimensions") or {}
    if not dimensions:
        for k in DIMENSION_WEIGHTS_BP:
            legacy = row.get(f"{k}_score", 100)
            dimensions[k] = {
                "score":    legacy,
                "weight":   DIMENSION_WEIGHTS_BP[k],
                "weighted": (legacy * DIMENSION_WEIGHTS_BP[k]) // 10000,
            }

    return api_response(True, {
        "client_id":     client_id,
        "client_name":   row.get("client_name", "—"),
        "overall_score": row.get("overall_score", 0),
        "grade":         row.get("grade") or row.get("health_grade", "Critical"),
        "trend":         row.get("trend", "+0"),
        "dimensions":    dimensions,
        "hard_override": row.get("hard_override"),
        "hard_override_reason": row.get("hard_override_reason"),
        "is_critical":   bool(row.get("is_critical", False)),
        "is_at_risk":    bool(row.get("is_at_risk", False)),
        "last_calculated_at": row.get("last_calculated_at"),
    })


@router.get("/clients/{client_id}/dimension-detail")
def get_dimension_detail(
    client_id: str,
    dimension: str = Query(..., description="One of the 7 Product Bible dimensions"),
    current_user: dict = Depends(rbac("client", "read")),
):
    """
    GET /api/health/clients/{client_id}/dimension-detail?dimension=
    Returns list of factors dragging the given dimension down.
    Each factor: { label, impact, action_label, action_url }
    Powers the 'click to see detail' UI per Product Bible Chapter 16.
    """
    assert_client_access(current_user, client_id)
    valid_dims = set(DIMENSION_WEIGHTS_BP.keys())
    if dimension not in valid_dims:
        raise HTTPException(
            status_code=422,
            detail=f"dimension must be one of: {', '.join(sorted(valid_dims))}",
        )

    db = _db()
    # firm scope always comes from the authenticated caller — see get_client_health.
    effective_firm = current_user.get("firm_id", "")

    if not db:
        factors = _dimension_detail_mock(client_id, dimension)
        return api_response(True, {
            "client_id": client_id,
            "dimension": dimension,
            "factors":   factors,
        })

    factors = _dimension_detail_db(db, client_id, effective_firm, dimension)
    return api_response(True, {
        "client_id": client_id,
        "dimension": dimension,
        "factors":   factors,
    })


# ─── Scores ───────────────────────────────────────────────────────────────────

@router.get("/scores")
def list_scores(
    is_critical: Optional[bool] = Query(None),
    is_at_risk: Optional[bool] = Query(None),
    current_user: dict = Depends(rbac("client", "read")),
):
    db = _db()
    if not db:
        result = list(_MOCK_SCORES.values())
        if is_critical is not None:
            result = [s for s in result if s.get("is_critical") == is_critical]
        if is_at_risk is not None:
            result = [s for s in result if s.get("is_at_risk") == is_at_risk]
        result.sort(key=lambda s: s.get("overall_score", 100))
        return api_response(True, filter_by_client(current_user, result))

    q = db.table("health_scores").select("*").eq("firm_id", current_user["firm_id"])
    if is_critical is not None:
        q = q.eq("is_critical", is_critical)
    if is_at_risk is not None:
        q = q.eq("is_at_risk", is_at_risk)
    res = q.order("overall_score").execute()  # worst first (ascending)
    return api_response(True, filter_by_client(current_user, res.data or []))


@router.get("/scores/{client_id}")
def get_score(
    client_id: str,
    current_user: dict = Depends(rbac("client", "read")),
):
    assert_client_access(current_user, client_id)
    db = _db()
    if not db:
        score = _MOCK_SCORES.get(client_id)
        if not score:
            raise HTTPException(status_code=404, detail="Health score not found — run /calculate first")
        return api_response(True, score)

    res = db.table("health_scores").select("*").eq("client_id", client_id).eq("firm_id", current_user["firm_id"]).maybe_single().execute().data
    if not res:
        raise HTTPException(status_code=404, detail="Health score not found — run /calculate first")
    return api_response(True, res)


@router.post("/scores/{client_id}/calculate")
def calculate_score(
    client_id: str,
    current_user: dict = Depends(rbac("client", "write")),
):
    """
    Calculate (or recalculate) health score for a client.
    Saves to health_scores (upsert) and inserts a health_score_history row.
    Logs timeline event if score changed.
    """
    # M2 audit finding: row-addressed by client_id with no guard at all — any
    # member of the firm could trigger a real write (health_scores upsert +
    # health_score_history insert + a timeline event) for a client they
    # aren't assigned to.
    assert_client_access(current_user, client_id)
    db = _db()
    firm_id = current_user["firm_id"]
    now = datetime.now(timezone.utc).isoformat()

    if not db:
        scores = _calculate_scores_mock(client_id)
        old = _MOCK_SCORES.get(client_id)
        old_overall = old.get("overall_score") if old else None
        if old_overall is not None:
            scores["trend"] = f"{scores['overall_score'] - old_overall:+d}"

        row = {
            "id":                str(uuid.uuid4()),
            "client_id":         client_id,
            "firm_id":           firm_id,
            "last_calculated_at": now,
            # Stripped here too although the mock store would take anything:
            # a mock row whose SHAPE differs from the production one is how a
            # slice comes to pass under test and fail against a database.
            **_columns_only(scores),
        }
        _MOCK_SCORES[client_id] = row
        _MOCK_HISTORY.append({**row, "id": str(uuid.uuid4()), "score_id": row["id"]})

        if old_overall is not None and old_overall != scores["overall_score"]:
            timeline_service.log(
                client_id, "lifecycle", "Health Score Changed",
                f"Health score changed from {old_overall} to {scores['overall_score']} ({scores['grade']})",
                "warning" if scores["is_at_risk"] else "info",
                firm_id=firm_id,
            )

        _expire_what_was_cached_from_the_scores(firm_id, client_id)
        return api_response(True, row)

    client = db.table("clients").select("id, client_name, is_internal").eq("id", client_id).eq("firm_id", firm_id).maybe_single().execute().data
    if not client:
        raise HTTPException(status_code=404, detail="Client not found")
    # Guardrail G2: Health scoring is not applicable to the internal practice client.
    if client.get("is_internal"):
        raise HTTPException(status_code=400, detail="Health scoring does not apply to the internal practice client.")

    try:
        scores = _calculate_scores_or_say_a_read_was_lost(db, client_id, firm_id)
    except _ScoreIncomplete as incomplete:
        # 503, not a stored score: part of what this client's score is made of could not be read just now, and a score computed
        # without it would be shown as a finding. The last stored score (if any) is untouched, and each lost read was reported.
        raise HTTPException(
            status_code=503,
            detail="This client's score could not be calculated just now because part of the data behind it could not be read. "
                   "The last score, if there is one, is unchanged. Try again in a moment.") from incomplete
    except _NothingToScore as nothing:
        # 409, not a stored score: there is nothing recorded for this client for a score to be made of, and the engine would have
        # called it healthy. A score it already had, made of nothing, is removed so that the screens stop showing it.
        removed = False
        try:
            removed = _forget_a_score_made_of_nothing(db, firm_id, client_id)
            if removed:
                _expire_what_was_cached_from_the_scores(firm_id, client_id)
        except Exception as exc:
            capture_soft_failure(exc, operation="health.forget_score_made_of_nothing", firm_id=firm_id, client_id=client_id)
        raise HTTPException(
            status_code=409,
            detail="This client has nothing recorded that the health score reads (returns or obligations, GSTR-3B or advance-tax "
                   "records, tasks, document requests, notices, bank lines, insights, overrides or portal visits), so there is "
                   "nothing to score yet. A score is calculated once something is recorded."
                   + (" The score it had, which was made of nothing, has been removed." if removed else "")) from nothing

    old_row = (db.table("health_scores").select("overall_score, id, last_calculated_at")
               .eq("client_id", client_id).eq("firm_id", firm_id).limit(1).execute().data)
    old_overall = (old_row[0]["overall_score"] if old_row else None)
    trend = _trend_against_an_earlier_day(db, firm_id, client_id, scores["overall_score"], old=old_row)
    if trend is not None:
        scores["trend"] = trend

    score_id = str(uuid.uuid4())
    upsert_payload = {
        "id":                 score_id,
        "client_id":          client_id,
        "firm_id":            firm_id,
        "last_calculated_at": now,
        "client_name":        client.get("client_name", ""),
        # `_columns_only` — the computed score now carries the override
        # working, which `health_scores` has no column for. See _NOT_COLUMNS.
        **_columns_only(scores),
    }

    # A plain upsert on the (firm_id, client_id) unique key is sufficient — the
    # insert/update fallback chain this used to have was silently swallowing
    # every exception and, on the update branch, returning the unpersisted
    # upsert_payload as if it had saved when zero rows matched (the very first
    # calculation for a client). A genuine write failure should surface, not lie.
    res = db.table("health_scores").upsert(upsert_payload, on_conflict="client_id,firm_id").execute()
    saved = (res.data or [upsert_payload])[0]

    # Insert history row
    try:
        db.table("health_score_history").insert({
            "id":           str(uuid.uuid4()),
            "firm_id":      firm_id,
            "client_id":    client_id,
            "overall_score": scores["overall_score"],
            "health_grade":  scores["health_grade"],
            "recorded_at":   now,
            "snapshot_data": {k: v for k, v in _columns_only(scores).items()
                              if not isinstance(v, dict)},
        }).execute()
    except Exception as exc:
        capture_soft_failure(exc, operation="health.calculate_score", client_id=client_id)

    if old_overall is not None and old_overall != scores["overall_score"]:
        timeline_service.log(
            client_id, "lifecycle", "Health Score Changed",
            f"Health score changed from {old_overall} to {scores['overall_score']} ({scores['grade']})",
            "warning" if scores["is_at_risk"] else "info",
            firm_id=firm_id,
            entity_type="health_score", entity_id=score_id,
            actor_id=current_user.get("auth_user_id"),
        )

    _expire_what_was_cached_from_the_scores(firm_id, client_id)
    return api_response(True, saved)


# ─── History ──────────────────────────────────────────────────────────────────

def _expire_what_was_cached_from_the_scores(firm_id: str, client_id: Optional[str] = None) -> None:
    """The executive dashboard (cached for an hour) counts clients by these scores and a client's intelligence report (cached for six) states
    one, so a calculation that has just been saved makes what they cached stale: the next read recomputes. `client_id` narrows the reports
    to that client's; without it every client's goes. A failure here never fails the calculation: the cached answer is merely behind, as it was."""
    try:
        from repositories.ai_copilot_repository import ai_copilot_repo, EXECUTIVE_SUMMARY, CLIENT_SUMMARY
    except Exception as exc:
        capture_soft_failure(exc, operation="health.expire_cached_summaries", firm_id=firm_id)
        return
    try:
        ai_copilot_repo.expire_summaries(firm_id, EXECUTIVE_SUMMARY)
    except Exception as exc:
        capture_soft_failure(exc, operation="health.expire_executive_summaries", firm_id=firm_id)
    try:
        ai_copilot_repo.expire_summaries(firm_id, CLIENT_SUMMARY, client_id)
    except Exception as exc:
        capture_soft_failure(exc, operation="health.expire_client_summaries", firm_id=firm_id)


@router.get("/scores/{client_id}/history")
def get_score_history(
    client_id: str,
    limit: int = Query(20),
    current_user: dict = Depends(rbac("client", "read")),
):
    assert_client_access(current_user, client_id)
    db = _db()
    if not db:
        result = [h for h in _MOCK_HISTORY if h.get("client_id") == client_id]
        result.sort(key=lambda h: h.get("recorded_at", h.get("last_calculated_at", "")), reverse=True)
        return api_response(True, result[:limit])

    # health_score_history only has: id, overall_score, health_grade, recorded_at, snapshot_data
    res = db.table("health_score_history").select(
        "id, overall_score, health_grade, recorded_at, snapshot_data"
    ).eq("client_id", client_id).eq("firm_id", current_user["firm_id"]).order("recorded_at", desc=True).limit(limit).execute()
    return api_response(True, res.data or [])


# ─── Overrides ────────────────────────────────────────────────────────────────

def _assert_override_scope(current_user: dict, override_id: str) -> dict:
    """Resolve a health_overrides row and 404 unless it belongs to the
    caller's firm and the caller may access its client.
    health_overrides.client_id is NOT NULL (migration 059)."""
    db = _db()
    firm_id = current_user["firm_id"]
    if not db:
        row = next((o for o in _MOCK_OVERRIDES if o["id"] == override_id), None)
    else:
        rows = db.table("health_overrides").select("*").eq("id", override_id).limit(1).execute().data
        row = rows[0] if rows else None
    if (not row or row.get("firm_id") != firm_id
            or not can_access_client(current_user, row.get("client_id"))):
        raise HTTPException(status_code=404, detail="Override not found")
    return row


def _annotate_overrides(rows: list[dict], dimension_scores: dict[str, int]) -> list[dict]:
    """Say, per recorded override, whether it is in force and if not why.

    THE SCREEN MUST NOT WORK THIS OUT. Until 25-09-2026 both health screens
    read `health_overrides` straight over PostgREST and rendered every
    `is_active` row under "Active overrides" — so one that lapsed in March was
    still presented as in force in September, and one naming a dimension the
    model does not have looked identical to one that was replacing a score.
    Whether an override applies is the same rule the calculation uses, and
    there is one of it.
    """
    outcome = apply_overrides(dimension_scores, rows, as_at=ist_today())
    applied = {a.override_id: a for a in outcome.applied}
    ignored = {i.override_id: i for i in outcome.ignored}
    out: list[dict] = []
    for row in rows:
        oid = row.get("id")
        hit = applied.get(oid)
        miss = ignored.get(oid)
        out.append({
            **row,
            "in_force": hit is not None,
            # Always present, null where the override IS in force — an absent
            # key and a null key read the same to a screen and are different
            # bugs (`domain/accounting/journal_source`'s discipline).
            "not_in_force_because": None if hit else (miss.why if miss else None),
            "explanation": None if hit else (miss.explanation if miss else None),
            "computed_score": hit.computed_score if hit else None,
        })
    return out


@router.get("/overrides")
def list_overrides(
    client_id: str = Query(...),
    current_user: dict = Depends(rbac("client", "read")),
):
    """The client's recorded overrides, each saying whether it is in force.

    `is_active` still filters at the query, because a WITHDRAWN override is
    history and the CA already saw it go; what this adds is the lapsed, the
    unscored and the dimension this model does not have, all of which are
    `is_active` and none of which is replacing anything.
    """
    assert_client_access(current_user, client_id)
    db = _db()
    if not db:
        rows = [o for o in _MOCK_OVERRIDES
                if o.get("client_id") == client_id and o.get("is_active")]
        scored = _MOCK_SCORES.get(client_id) or {}
        dims = {k: int(scored.get(f"{k}_score", 100) or 100) for k in DIMENSIONS}
        return api_response(True, _annotate_overrides(rows, dims))

    firm_id = current_user["firm_id"]
    res = (db.table("health_overrides").select("*")
           .eq("firm_id", firm_id).eq("client_id", client_id)
           .eq("is_active", True).order("created_at", desc=True).execute())
    rows = res.data or []

    # The stored dimension scores, so the screen can show "48 → 90" rather than
    # a bare override figure. One keyed read; absent (no score calculated yet)
    # falls back to the same 100 `weighted_score` uses for a missing dimension.
    dims = {k: 100 for k in DIMENSIONS}
    try:
        # Written out rather than joined from DIMENSIONS, although the join
        # would be shorter: `tests/test_backend_columns_exist_pg.py` reads
        # every `.select()` as a STRING, so a projection reached through a
        # name is invisible to it — the trap `domain/firm/identity` records,
        # and its budget for unreadable projections is exact with no headroom.
        scored = (db.table("health_scores")
                  .select("compliance_health_score, accounting_quality_score, "
                          "work_progress_score, document_health_score, "
                          "ai_risk_signals_score, open_notices_score, "
                          "client_responsiveness_score")
                  .eq("firm_id", firm_id).eq("client_id", client_id)
                  .limit(1).execute().data or [])
        if scored:
            dims = {k: int(scored[0].get(f"{k}_score") or 100) for k in DIMENSIONS}
    except Exception as exc:
        capture_soft_failure(exc, operation="health.list_overrides.scores",
                             firm_id=firm_id, client_id=client_id)

    return api_response(True, _annotate_overrides(rows, dims))


def _trend_against_an_earlier_day(db, firm_id: str, client_id: str, overall: int, old: list | None = None):
    """The signed change of `overall` from the last score stored on an EARLIER Indian day, or None when there is nothing to compare
    with (the client has never been scored, or only today).

    It used to compare with whatever was stored, so a second run on the same night (a forced run, a catch-up after a kill, a
    Recalculate after the sweep) compared the day's score with the score the first run had stored a minute before, read "+0", and the
    day's real change was lost (POST-A-289). A score stored today is replaced by the last history row recorded before the start of
    today in India; one stored on an earlier day is the baseline itself, which is the ordinary one-run-a-night case and costs no
    extra read."""
    if old is None:
        old = (db.table("health_scores").select("overall_score, last_calculated_at")
               .eq("client_id", client_id).eq("firm_id", firm_id).limit(1).execute().data)
    if not old:
        return None
    baseline = old[0].get("overall_score")
    if ist_date_of(old[0].get("last_calculated_at")) == ist_today():
        start_of_today = datetime.combine(ist_today(), time.min, tzinfo=IST).astimezone(timezone.utc).isoformat()
        earlier = (db.table("health_score_history").select("overall_score")
                   .eq("client_id", client_id).eq("firm_id", firm_id).lt("recorded_at", start_of_today)
                   .order("recorded_at", desc=True).limit(1).execute().data)
        baseline = earlier[0].get("overall_score") if earlier else None
    if baseline is None:
        return None
    return f"{overall - baseline:+d}"


def clients_to_score(db, firm_id: str) -> list[dict]:
    """The clients a firm's health is calculated for: the live ones (not deleted), not archived, and never the firm's own practice client
    (guardrail G2: the internal practice client is never health-scored or triaged). `client_name` is selected because the health list
    renders it straight off `health_scores`: a row first created by a recalculation used to carry NULL and read "—" until somebody
    recalculated that one client by hand (calculate_score has always stamped it).

    This is the population every other roll-up counts (`client_repo.find_all`), so a client the dashboards would never count is not
    scored either; the Recalculate button used to score the deleted and the archived too. Paged: an unpaged read cuts at the first
    thousand rows without a word, which would leave the rest of a large firm unscored."""
    from core.db_paging import fetch_all
    return fetch_all(
        lambda: (db.table("clients").select("id, client_name")
                 .eq("firm_id", firm_id).eq("is_internal", False)
                 .is_("deleted_at", None).neq("status", "archived")),
        key="id", label="health.clients_to_score")


def recalculate_clients(db, firm_id: str, clients: list[dict], *, deadline: Optional[float] = None) -> dict:
    """Calculate, store and record the health score of each of `clients`, by the same function the single-client route uses.

    One client failing never stops the others (it is reported, and counted in `failed`). What was cached from the old scores (the
    executive dashboard, the clients' intelligence reports) is marked stale once, after the loop, if any score was saved. Called by the
    Recalculate button for the caller's own clients and by the nightly sweep for the whole firm (`jobs/health_scores_job`).

    A client whose calculation lost a read (a dimension counts as 100 when its own read fails) is NOT stored: a figure computed from a
    failed read would replace the last good one with a falsely healthy score, and a nightly run would do it to a whole firm. And a client
    with nothing on record at all (`_NothingToScore`) is not stored either, loses any score it had, and is counted in `unscored`, not
    in `failed`.

    `deadline` is a `time.monotonic()` instant after which no further client is STARTED (the one being scored finishes): the nightly sweep
    passes one so a night that overruns stops and says how many it did not reach (`not_reached`, present only when above zero) and does
    not run for hours (POST-A-289). The button passes none."""
    updated = failed = unscored = cleared = not_reached = 0
    now = datetime.now(timezone.utc).isoformat()
    before = workflow_events.grades_before(db, firm_id)
    for position, client in enumerate(clients):
        if deadline is not None and _monotonic() >= deadline:
            not_reached = len(clients) - position
            break
        try:
            scores = _calculate_scores_or_say_a_read_was_lost(db, client["id"], firm_id)
            trend = _trend_against_an_earlier_day(db, firm_id, client["id"], scores["overall_score"])
            if trend is not None:
                scores["trend"] = trend
            score_id = str(uuid.uuid4())
            upsert_payload = {
                "id": score_id, "client_id": client["id"], "firm_id": firm_id,
                "last_calculated_at": now,
                "client_name": client.get("client_name") or "",
                **_columns_only(scores),
            }
            db.table("health_scores").upsert(upsert_payload, on_conflict="client_id,firm_id").execute()
            db.table("health_score_history").insert({
                "id": str(uuid.uuid4()), "firm_id": firm_id, "client_id": client["id"],
                "overall_score": scores["overall_score"],
                "health_grade":  scores["health_grade"],
                "recorded_at":   now,
                "snapshot_data": {k: v for k, v in _columns_only(scores).items()
                                  if not isinstance(v, dict)},
            }).execute()
            updated += 1
            workflow_events.client_health_fell(firm_id, str(client["id"]), before.get(str(client["id"])), scores["health_grade"])
        except _NothingToScore:
            # Not a failure and not a score: the client has nothing on record, so it reads "not yet scored" (a score it already
            # had, made of nothing, is removed) and is counted apart from the ones that could not be calculated.
            try:
                if _forget_a_score_made_of_nothing(db, firm_id, client["id"]):
                    cleared += 1
                unscored += 1
            except Exception as exc:
                failed += 1
                capture_soft_failure(exc, operation="health.forget_score_made_of_nothing", firm_id=firm_id, client_id=client.get("id"))
        except Exception as exc:
            failed += 1
            capture_soft_failure(exc, operation="health.recalculate_all", firm_id=firm_id, client_id=client.get("id"))
    if updated or cleared:
        _expire_what_was_cached_from_the_scores(firm_id)
    outcome = {"updated": updated, "failed": failed, "unscored": unscored}
    if not_reached:
        outcome["not_reached"] = not_reached
    return outcome


@router.post("/recalculate-all")
def recalculate_all(
    current_user: dict = Depends(rbac("client", "write")),
):
    """Recalculate health scores for all clients in the firm — or, for an
    assignment-scoped caller (rbac("client","write") admits Manager, who is
    assignment-scoped under M3, not just Partner), every client they are
    actually assigned to. M2 audit finding: this write previously touched
    every client in the firm regardless of the caller's own assignment."""
    db = _db()
    firm_id = current_user["firm_id"]
    if not db:
        return api_response(True, {"updated": 0, "failed": 0, "unscored": 0, "message": "No DB — mock mode"})

    clients = clients_to_score(db, firm_id)
    eff = effective_client_ids(current_user)
    if eff is not None:
        clients = [c for c in clients if str(c["id"]) in eff]
    return api_response(True, recalculate_clients(db, firm_id, clients))


@router.post("/scores/{client_id}/override")
@audited("health_override", "create")
def create_override(
    client_id: str,
    data: OverrideIn,
    current_user: dict = Depends(rbac("client", "write")),
):
    # M2 audit finding: row-addressed by client_id with no guard at all — an
    # override can force a client's grade to anything (including masking a
    # real Critical status), and nothing checked the caller was assigned to
    # this client.
    assert_client_access(current_user, client_id)
    db = _db()
    firm_id = current_user["firm_id"]

    row = {
        "id":             str(uuid.uuid4()),
        "firm_id":        firm_id,
        "client_id":      client_id,
        "dimension":      data.dimension,
        "override_score": data.override_score,
        "reason":         data.reason,
        "expires_at":     data.expires_at,
        "is_active":      True,
        "override_by":    current_user.get("auth_user_id"),
    }

    if not db:
        _MOCK_OVERRIDES.append(row)
        return api_response(True, row)

    db_row = {k: v for k, v in row.items() if k != "id"}
    res = privileged_for(db).table("health_overrides").insert(db_row).execute()
    return api_response(True, (res.data or [row])[0])


@router.delete("/overrides/{override_id}")
@audited("health_override", "delete")
def deactivate_override(
    override_id: str,
    current_user: dict = Depends(rbac("client", "write")),
):
    # M2 audit finding: row-addressed by override_id, firm-scoped only in
    # live mode and not even that in mock mode — health_overrides.client_id
    # was never checked before deactivating.
    held = _assert_override_scope(current_user, override_id)
    db = _db()
    firm_id = current_user["firm_id"]

    if not db:
        for i, o in enumerate(_MOCK_OVERRIDES):
            if o["id"] == override_id:
                _MOCK_OVERRIDES[i]["is_active"] = False
                return api_response(True, {"override_id": override_id, "is_active": False})
        raise HTTPException(status_code=404, detail="Override not found")

    privileged_for(db).table("health_overrides").update({
        "is_active": False,
    }).eq("id", override_id).eq("firm_id", firm_id).eq("client_id", held["client_id"]).execute()

    return api_response(True, {"override_id": override_id, "is_active": False})


# ─── Alerts ───────────────────────────────────────────────────────────────────

def _assert_alert_scope(current_user: dict, alert_id: str) -> dict:
    """Resolve a health_alerts row and 404 unless it belongs to the caller's
    firm and the caller may access its client.
    health_alerts.client_id is NOT NULL (migration 059)."""
    db = _db()
    firm_id = current_user["firm_id"]
    if not db:
        row = next((a for a in _MOCK_ALERTS if a["id"] == alert_id), None)
    else:
        rows = db.table("health_alerts").select("*").eq("id", alert_id).limit(1).execute().data
        row = rows[0] if rows else None
    if (not row or row.get("firm_id") != firm_id
            or not can_access_client(current_user, row.get("client_id"))):
        raise HTTPException(status_code=404, detail="Alert not found")
    return row


@router.get("/alerts")
def list_alerts(
    client_id: Optional[str] = Query(None),
    severity: Optional[str] = Query(None),
    current_user: dict = Depends(rbac("client", "read")),
):
    if client_id:
        assert_client_access(current_user, client_id)
    db = _db()
    if not db:
        result = [a for a in _MOCK_ALERTS if not a.get("is_resolved")]
        if client_id:
            result = [a for a in result if a.get("client_id") == client_id]
        if severity:
            result = [a for a in result if a.get("severity") == severity]
        return api_response(True, filter_by_client(current_user, result))

    q = db.table("health_alerts").select("*").eq("firm_id", current_user["firm_id"]).eq("is_resolved", False)
    if client_id:
        q = q.eq("client_id", client_id)
    if severity:
        q = q.eq("severity", severity)
    res = q.order("created_at", desc=True).execute()
    return api_response(True, filter_by_client(current_user, res.data or []))


@router.post("/alerts/{alert_id}/resolve")
def resolve_alert(
    alert_id: str,
    data: AlertResolveIn,
    current_user: dict = Depends(rbac("client", "write")),
):
    # M2 audit finding: row-addressed by alert_id, firm-scoped only in live
    # mode and not even that in mock mode — health_alerts.client_id was
    # never checked before resolving.
    _assert_alert_scope(current_user, alert_id)
    db = _db()
    firm_id = current_user["firm_id"]
    now = datetime.now(timezone.utc).isoformat()

    if not db:
        for i, a in enumerate(_MOCK_ALERTS):
            if a["id"] == alert_id:
                _MOCK_ALERTS[i]["is_resolved"] = True
                _MOCK_ALERTS[i]["resolved_at"] = now
                return api_response(True, _MOCK_ALERTS[i])
        raise HTTPException(status_code=404, detail="Alert not found")

    update = {
        "is_resolved":  True,
        "resolved_at":  now,
        "resolved_by":  current_user.get("auth_user_id"),
    }

    res = db.table("health_alerts").update(update).eq("id", alert_id).eq("firm_id", firm_id).execute()
    return api_response(True, (res.data or [{}])[0])


# ─── Dashboard ────────────────────────────────────────────────────────────────

@router.get("/dashboard")
def health_dashboard(
    current_user: dict = Depends(rbac("client", "read")),
):
    # M2 audit finding: unlike list_scores/list_alerts (both already narrowed
    # via filter_by_client), this returned NAMED critical/at-risk client rows
    # and alerts for the WHOLE firm, unfiltered by assignment — a bigger leak
    # than a count, since client_name/client_id are in the response.
    db = _db()
    firm_id = current_user["firm_id"]

    if not db:
        # Also a pre-existing firm-boundary gap in mock mode: _MOCK_SCORES is
        # one process-wide store with no firm filter applied here at all.
        scores = [s for s in _MOCK_SCORES.values() if s.get("firm_id") == firm_id]
        scores = filter_by_client(current_user, scores)
        critical = [s for s in scores if s.get("is_critical")]
        at_risk  = [s for s in scores if s.get("is_at_risk") and not s.get("is_critical")]

        # Product Bible score bands
        dist: dict[str, int] = {"Healthy": 0, "Good": 0, "Needs Attention": 0, "At Risk": 0, "Critical": 0}
        for s in scores:
            g = s.get("grade") or s.get("health_grade", "Critical")
            dist[g] = dist.get(g, 0) + 1

        total_score = sum(s.get("overall_score", 0) for s in scores)
        avg_score = total_score // len(scores) if scores else 0

        top_alerts = [a for a in _MOCK_ALERTS
                      if not a.get("is_resolved") and a.get("firm_id") == firm_id]
        top_alerts = filter_by_client(current_user, top_alerts)[:10]

        return api_response(True, {
            "critical_clients":   critical,
            "at_risk_clients":    at_risk,
            "average_score":      avg_score,
            "score_distribution": dist,
            "top_alerts":         top_alerts,
        })

    critical_res = db.table("health_scores").select("client_id, overall_score, grade, health_grade, is_critical, is_at_risk, client_name").eq("firm_id", firm_id).eq("is_critical", True).order("overall_score").execute()
    critical_clients = filter_by_client(current_user, critical_res.data or [])

    at_risk_res = db.table("health_scores").select("client_id, overall_score, grade, health_grade, is_critical, is_at_risk, client_name").eq("firm_id", firm_id).eq("is_at_risk", True).eq("is_critical", False).order("overall_score").execute()
    at_risk_clients = filter_by_client(current_user, at_risk_res.data or [])

    all_scores_res = db.table("health_scores").select("client_id, overall_score, grade, health_grade").eq("firm_id", firm_id).execute()
    all_scores = filter_by_client(current_user, all_scores_res.data or [])

    dist: dict[str, int] = {"Healthy": 0, "Good": 0, "Needs Attention": 0, "At Risk": 0, "Critical": 0}
    total = 0
    for s in all_scores:
        g = s.get("grade") or s.get("health_grade", "Critical")
        dist[g] = dist.get(g, 0) + 1
        total += int(s.get("overall_score") or 0)

    # Integer division for average — never float
    avg_score = total // len(all_scores) if all_scores else 0

    # Fetch more than the final 10 before filtering — otherwise an
    # assignment-scoped caller could see fewer than 10 alerts even when more
    # of their OWN clients' alerts exist further down the firm-wide order.
    alerts_res = db.table("health_alerts").select("*").eq("firm_id", firm_id).eq("is_resolved", False).order("created_at", desc=True).limit(50).execute()
    top_alerts = filter_by_client(current_user, alerts_res.data or [])[:10]

    return api_response(True, {
        "critical_clients":   critical_clients,
        "at_risk_clients":    at_risk_clients,
        "average_score":      avg_score,
        "score_distribution": dist,
        "top_alerts":         top_alerts,
    })

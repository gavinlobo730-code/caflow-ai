"""
GST Workspace router — filing dashboard, return management, GSTR-2B reconciliation.

CGST Act §37 (GSTR-1 outward supplies), §39 (GSTR-3B monthly return), §44 (GSTR-9 annual).
All monetary amounts in integer paise — never float.

# CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT to GSTN or any government portal.
"""
from __future__ import annotations

import os
import uuid
import logging
from datetime import datetime
from typing import Annotated, Optional
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from domain.day_text import day_text
from models.answers import answers
from models.gstr1_answers import Gstr1Kept
from models.gstr3b_answers import Gstr3bKept
from models.common import api_response
from services.audit_service import audited
from models.gst_period import PeriodMMYYYY, OptionalPeriodMMYYYY
from core.authz import assert_client_access, can_access_client, can_reach_client, change_refusal, effective_client_ids
from core.exceptions import refusal_sentence
from core.permission_words import refused_sentence
from core.permissions import can_user, rbac
from core import db_provider
from core.ist_clock import ist_today
from core.validators import validate_gstin
from core.query_day import query_day
from services.audit_service import log_event
from services.timeline_service import timeline_service
from services import gst_2b_bulk_service, gst_2b_drop_record, gst_2b_reconciliation_service
from domain.gst import credit_ledger, gstr2b_intake, return_period
from domain.gst.gstr2b import parse_gstr2b, paise as gstr2b_paise
from services.period_validation_service import period_validation_service
from domain.compliance import dates_in_force
from services.compliance_engine import (
    iff_due_date,
    gst_state_category, gst_period_month_in_quarter, MONTHLY, QUARTERLY,
)
from services.gst_filing_record_service import (
    FILING_TYPE_GSTR1, FILING_TYPE_GSTR3B, FiledDateRefused, checked_filed_date,
    record_filing, return_status_patch,
)
from domain.money_text import rupees_paise
from domain.spreadsheet_file import safe_writer

router = APIRouter(prefix="/api/gst-workspace", tags=["gst_workspace"])
_logger = logging.getLogger("caflow.gst_workspace")

_USE_MOCK = not os.environ.get("SUPABASE_URL")

# ── Mock stores ───────────────────────────────────────────────────────────────
_MOCK_GSTR1: dict[str, dict] = {}
_MOCK_GSTR3B: dict[str, dict] = {}
_MOCK_GSTR2B: dict[str, dict] = {}


# ── Helpers ───────────────────────────────────────────────────────────────────
# R3.1: these used to hand-roll the same CGST §37/§39 due-date arithmetic
# services/compliance_engine.py already computes canonically (and every other
# caller of due dates already uses) — now thin string<->date adapters over it.

def _gstr1_due_date(period: str, frequency: str = MONTHLY, state_code: Optional[str] = None) -> str:
    """CGST Act §37 with Rule 59 — 11th of the following month, or the 13th of
    the month after the QUARTER for a QRMP filer; a recorded extension moves it
    (domain/compliance/dates_in_force, POST-A-624)."""
    mm, yyyy = int(period[:2]), int(period[2:])
    return dates_in_force.gstr1(yyyy, mm, frequency, state_code).isoformat()


def _gstr3b_due_date(period: str, frequency: str = MONTHLY,
                     state_code: Optional[str] = None) -> str:
    """CGST Act §39 with Rule 61 — 20th of the following month, or the 22nd/24th
    of the month after the quarter for a QRMP filer, by state; a recorded
    extension moves it (POST-A-624)."""
    mm, yyyy = int(period[:2]), int(period[2:])
    return dates_in_force.gstr3b(yyyy, mm, frequency, state_code).isoformat()


def _gst_regime(client_id: str, firm_id: str) -> dict:
    """What filing regime this client is on, and everything that follows from it.

    clients.gst_filing_frequency has existed since migration 001 and was
    settable on the client form, but no code read it: every client was quoted
    the monthly 11th and 20th. A QRMP filer's GSTR-1 is due the 13th of the
    month after the QUARTER and their GSTR-3B the 22nd or 24th by state, and
    they owe PMT-06 challans a monthly filer does not. §47 charges Rs 50 a day
    for filing late, so quoting the wrong date is not a display bug.

    `state_category` is null when the client has no state_code. That is not an
    error to swallow: the quarterly GSTR-3B date genuinely cannot be determined
    without it, so the date returned is the EARLIER of the two and the screen
    is told to present it as assumed.
    """
    from repositories.client_repository import client_repo
    try:
        c = client_repo.find_by_id(client_id, firm_id=firm_id) or {}
    except Exception:  # noqa: BLE001
        c = {}
    freq = (c.get("gst_filing_frequency") or MONTHLY).strip().lower()
    if freq not in (MONTHLY, QUARTERLY):
        freq = MONTHLY
    return {
        "frequency": freq,
        "state_code": c.get("state_code"),
        "state_category": gst_state_category(c.get("state_code")) if freq == QUARTERLY else None,
    }


# ── Request Models ─────────────────────────────────────────────────────────────

class SaveGSTR1Request(BaseModel):
    client_id: str
    period: PeriodMMYYYY = Field(..., description="MMYYYY e.g. 042025")
    gstin: str
    payload_json: dict = Field(default_factory=dict)
    summary_json: dict = Field(default_factory=dict)
    total_taxable_paise: int = Field(default=0, description="Integer paise only")
    total_igst_paise: int = Field(default=0)
    total_cgst_paise: int = Field(default=0)
    total_sgst_paise: int = Field(default=0)
    total_cess_paise: int = Field(default=0)


def _cash_payable(cash_paise, net_tax_paise) -> int:
    """The challan figure, falling back to the set-off residual.

    Migration 339 added `cash_payable_paise` with a DEFAULT 0, and rows saved
    before it have never carried one. 0 there means "not stated", not "nothing
    to pay" — so the fallback states the figure that WAS recorded rather than
    reporting a zero challan for every historic return.

    A backfill is deliberately not attempted: recomputing the set-off would run
    it against books that may have moved since the return was saved, which
    would silently restate a filed period.
    """
    cash = int(cash_paise or 0)
    return cash if cash > 0 else int(net_tax_paise or 0)


class SaveGSTR3BRequest(BaseModel):
    client_id: str
    period: PeriodMMYYYY = Field(..., description="MMYYYY e.g. 042025")
    gstin: str
    payload_json: dict = Field(default_factory=dict)
    summary_json: dict = Field(default_factory=dict)
    tax_liability_paise: int = Field(default=0)
    itc_claimed_paise: int = Field(default=0)
    # The Table 6 set-off residual. DELIBERATELY NOT the challan — see the two
    # fields below, which is the whole of GST-01's remaining half.
    net_tax_paise: int = Field(default=0)
    # Table 3.1(d), which §49(4) with §2(82) makes payable in CASH: the credit
    # ledger may pay only "output tax", and output tax excludes "tax payable by
    # him on reverse charge basis". So this is never set off, and
    # cash_payable_paise — the residual PLUS this — is the challan the CA
    # actually pays. `filings.tax_payable_paise` is written from it.
    #
    # Defaulted to 0 rather than required, because a caller that has not been
    # updated must not start failing: 0 means "not stated", and the save path
    # falls back to net_tax_paise, which is what was recorded before.
    rcm_cash_paise: int = Field(default=0)
    cash_payable_paise: int = Field(default=0)
    # The `credit_ledger` block /from-books served (gst-06): the opening balance
    # of the electronic credit ledger this return was set off against, and what
    # it LEFT. Carried back unchanged and turned into columns by
    # `domain.gst.credit_ledger.statement_columns` — the next return opens with
    # this return's closing. None means "not stated" and leaves whatever a
    # saved return already records untouched; it is never read as a nil ledger.
    credit_ledger: Optional[dict] = None


class UpdateStatusRequest(BaseModel):
    status: str
    ca_approved: bool = False
    # Approving a return whose books have moved is refused by default. This is
    # the deliberate override — a CA who has looked at the difference and wants
    # the figures as computed. It is NOT defaulted true and NOT settable by
    # omission, because the whole point is that the refusal is seen.
    acknowledge_stale: bool = False
    # The acknowledgement the portal returns. Optional because the CA files on
    # the GST portal and may not have it to hand when they mark it submitted
    # here; recorded on both the return and the filings row when supplied.
    arn: Optional[str] = None
    # When the return was actually filed on the portal. REQUIRED when `status`
    # is "submitted" (PRE-A-007) and read on no other status: marking it in this
    # app can lag the portal by days, and the period lock and the s.37(3)
    # correction window key on the real filing date, not on when someone got
    # round to recording it. It is Optional in the model only because every
    # other status leaves it out; the route refuses a submit without it.
    #: judged by `_filed_date_or_refusal` (`checked_filed_date`) only when the status files the return, against the return's own period; a date sent with a status that
    #: files nothing is not judged, on purpose, and its refusal is the routes' own sentence (POST-A-380: bare on purpose)
    filed_date: Optional[str] = None


class GSTR2BBulkFile(BaseModel):
    #: The file's name as the browser knew it. Shown back beside its result and
    #: never trusted for anything: the month and the client both come from the
    #: file's own contents (gst-10).
    name: str = Field(default="", max_length=300)
    raw_data: dict = Field(default_factory=dict, description="GSTR-2B JSON from portal")


class GSTR2BBulkRequest(BaseModel):
    """Several clients' files in one action. NO client_id and NO period: each
    file says whose it is and which month it is for (gst-10)."""
    files: list[GSTR2BBulkFile] = Field(
        ..., min_length=1, max_length=gst_2b_bulk_service.MAX_FILES_PER_REQUEST)
    #: The drop this request belongs to (POST-A-057): absent on a drop's first
    #: request, which answers the id; every later request of the drop names it.
    drop_id: Optional[UUID] = None


class GSTR2BUploadRequest(BaseModel):
    client_id: str
    # gst-09: the month is READ OFF THE FILE (`data.rtnprd`), so a caller no
    # longer has to type it. Optional and only ever a CHECK: one that disagrees
    # with the file refuses the upload (`domain/gst/gstr2b_intake`). It is still
    # accepted because an API caller predating the file chooser sends one, and
    # because a file that names no period falls back to it.
    period: OptionalPeriodMMYYYY = None
    file_url: Optional[str] = None
    raw_data: dict = Field(default_factory=dict, description="GSTR-2B JSON from portal")


# ── Client-assignment scope (M2) ──────────────────────────────────────────────
# Same shape as tds_workspace, and the same two answers. This router already
# called assert_client_access on its four POST bodies (task #231); every
# endpoint taking its client from a QUERY PARAMETER and every one addressed by
# a ROW id was unguarded.
#
#   * Endpoints that NAME a client get `assert_client_access` (404), placed
#     BEFORE the `try` — every handler here ends in a bare `except Exception`
#     that would otherwise turn the refusal into a generic failure.
#
#   * Endpoints addressed by a ROW id go through `_visible_or_none`, so a row of
#     somebody else's client comes back down the router's own not-found path and
#     reads exactly as a missing one.

def _visible_or_none(current_user: dict, rec: Optional[dict]) -> Optional[dict]:
    """`rec` if the caller may see its client, otherwise None."""
    if rec is None:
        return None
    if not can_access_client(current_user, rec.get("client_id")):
        return None
    return rec


def _existing_return(current_user: dict, table: str, mock_store: dict,
                     client_id: str, period: str, gstin: str) -> Optional[dict]:
    """The return already on file for this (client, period, REGISTRATION), if any.

    Both save endpoints need it for the same two reasons: to revise a draft in
    place rather than colliding with the unique index, and to refuse a change to
    one that has been filed.

    THE GSTIN IS PART OF THE KEY (GST-20, migration 390). It was not, and could
    not have been: `UNIQUE (client_id, period)` on both tables meant a client
    with two registrations could hold only one month's return between them. With
    the key narrowed, a lookup that still matched on (client, period) alone
    would find the OTHER registration's return and revise it — silently
    replacing one state's figures with another's, which is worse than the
    collision it replaced. Not defaulted: a caller that has not decided which
    registration it means has not decided what it is saving.
    """
    wanted = (gstin or "").strip().upper()
    if _USE_MOCK:
        for rec in mock_store.values():
            if (rec.get("client_id") == client_id and rec.get("period") == period
                    and (rec.get("gstin") or "").strip().upper() == wanted):
                return rec
        return None
    from core.supabase_client import get_supabase
    rows = (get_supabase().table(table).select("*")
            .eq("firm_id", current_user["firm_id"])
            .eq("client_id", client_id).eq("period", period)
            .eq("gstin", wanted)
            .limit(1).execute().data) or []
    return rows[0] if rows else None


def _load_return_or_none(current_user: dict, table: str, mock_store: dict,
                         return_id: str) -> Optional[dict]:
    """Read a GST return the caller may see, or None.

    The two status endpoints had NO read at all — they fired the UPDATE and used
    whatever came back. There is no way to check a client that way: by the time
    the row is in hand the return has already been moved to "submitted". So the
    read is added, and the refusal happens before the write.
    """
    if _USE_MOCK:
        rec = mock_store.get(return_id)
    else:
        from core.supabase_client import get_supabase
        rows = (get_supabase().table(table).select("*")
                .eq("id", return_id).eq("firm_id", current_user.get("firm_id"))
                .execute().data)
        rec = rows[0] if rows else None
    return _visible_or_none(current_user, rec)


#: A return in either of these states changes only in the hands of someone who may approve GST returns. Migration
#: 491 asks the DATABASE the same question with the same `my_permission` pair, so a direct call with a caller's own
#: sign-in is refused too; the route says it first, in words, rather than meeting a bare policy error or, for an
#: UPDATE or DELETE, a quiet zero rows. (POST-A-223.)
_NEEDS_AN_APPROVER = ("ca_approved", "submitted")


def _return_writer():
    """The client that writes a GST return row (POST-A-619, 12-12-2026, IST): the server's privileged client carrying the
    signed-in person for the row-level edit log (core.db_provider.privileged_for, migration 547), so no write leans on the
    signed-in role's grant on gstr1_returns or gstr3b_returns, which a later migration takes away. Every writer keeps its own
    firm filter, its permission check and the approver-only rule (`_approval_needed_to_change`), which is what migration 491's
    policy duplicated; mock mode keeps the request client."""
    from core.supabase_client import get_supabase
    return db_provider.privileged_for(get_supabase())


def _approval_needed_to_change(current_user: dict, rec: Optional[dict]) -> Optional[str]:
    """The refusal for a caller who may compute but not approve, about a return that has been approved or filed;
    None when nothing stops them. Per person (`can_user`), so a Partner's grid decision counts here as it does
    in the database."""
    if not rec or (rec.get("status") or "draft") not in _NEEDS_AN_APPROVER:
        return None
    if can_user(current_user, "gst", "approve"):
        return None
    return ("This return has been approved or filed, so only someone who may approve GST returns can change, "
            "reopen, recompute or delete it.")


def _revise_in_place(current_user: dict, existing: dict, record: dict) -> None:
    """Turn `record` into the REVISION of `existing`: the same row, the status it had, and an approval of the earlier
    figures voided (new figures are not the ones that were approved, as in a recompute). Raises 403 for a caller who
    may compute but not approve, about a return that has been approved. One place for both saves, so the two cannot
    drift."""
    refusal = _approval_needed_to_change(current_user, existing)
    if refusal:
        raise HTTPException(status_code=403, detail=refusal)
    record["id"] = existing["id"]
    record["status"] = existing.get("status") or "draft"
    if record["status"] == "ca_approved":
        record["status"] = "draft"
        record["ca_approved_by"] = None
        record["ca_approved_at"] = None
    record.pop("created_at", None)


_NOT_CHANGED = "The return was not changed. Check that you may approve GST returns."


def _write_gstr1_status(firm_id: str, return_id: str, patch: dict) -> Optional[dict]:
    """The GSTR-1 row after the status UPDATE, or None when the database changed nothing (a refused UPDATE affects zero
    rows without an error, and reading that as success would tell the CA a return was approved or filed when it
    declined to move). Written out per table, not `.table(name)`: a dynamic table name is invisible to
    tests/test_backend_columns_exist_pg.py."""
    if _USE_MOCK:
        _MOCK_GSTR1[return_id].update(patch)
        return _MOCK_GSTR1[return_id]
    rows = _return_writer().table("gstr1_returns").update(patch).eq("id", return_id).eq("firm_id", firm_id).execute().data
    return rows[0] if rows else None


def _write_gstr3b_status(firm_id: str, return_id: str, patch: dict) -> Optional[dict]:
    """The GSTR-3B twin of `_write_gstr1_status`."""
    if _USE_MOCK:
        _MOCK_GSTR3B[return_id].update(patch)
        return _MOCK_GSTR3B[return_id]
    rows = _return_writer().table("gstr3b_returns").update(patch).eq("id", return_id).eq("firm_id", firm_id).execute().data
    return rows[0] if rows else None


def _close_the_obligation(current_user: dict, obligation_type: str, rec: dict,
                          filed_date: Optional[str], arn: Optional[str],
                          frequency: Optional[str] = None) -> dict:
    """Close the compliance obligation a return recorded as filed stands for, and say what happened (POST-A-254).

    NEVER FAILS THE FILING: the return is filed and the CA has said so. Whatever stops the obligation closing comes
    back in the answer for the screen to show, and goes to the error reporter, so a failure is seen twice and lost
    never. Mock mode has no calendar to close.
    """
    if _USE_MOCK:
        return {"state": "not_closed", "closed": False, "obligation_id": None,
                "message": "There is no compliance calendar in this mode."}
    from core.observability import capture_soft_failure
    from core.supabase_client import get_supabase
    from services import gst_return_closes_obligation as closes
    firm_id = current_user["firm_id"]
    try:
        return closes.close_for_filed_return(
            get_supabase(), firm_id=firm_id, client_id=rec.get("client_id") or "",
            obligation_type=obligation_type, period=rec.get("period") or "", frequency=frequency,
            filed_date=filed_date, arn=arn, actor=current_user,
            may_write_compliance=can_user(current_user, "compliance", "write"))
    except Exception as exc:                                    # noqa: BLE001
        capture_soft_failure(exc, operation="gst_workspace.close_the_obligation",
                             firm_id=firm_id, client_id=rec.get("client_id"))
        return {"state": "not_closed", "closed": False, "obligation_id": None,
                "message": "The return is recorded as filed, but the compliance calendar could not be updated just now. "
                           "Mark the obligation filed from Compliance."}


def _answered_with_the_obligation(current_user: dict, obligation_type: str, rec: dict, status: str,
                                  filed_date: Optional[str], arn: Optional[str], reg) -> dict:
    """`rec`, plus what became of the compliance obligation when the status is the move to submitted (POST-A-264).
    Any other status is answered as it always was."""
    if status != "submitted":
        return rec
    return {**rec, "compliance_obligation": _close_the_obligation(
        current_user, obligation_type, rec, filed_date, arn, reg.filing_frequency if reg else None)}


def _filed_date_or_refusal(status: str, firm_id: str, filing_type: str,
                           filed_date: Optional[str], rec: dict):
    """(date, refusal, registration) for a return about to be marked submitted.
    Any other status files nothing and is not judged: (None, None, None).

    PRE-A-007. The date a return was filed on is the CA's statement, never the
    clock's: `record_filing` used to fall back to today, so a return filed on
    the portal on the 11th and recorded on the 14th was stamped the 14th, and
    that is the date the period lock quotes and the s.37(3)/39(9)/16(4)
    correction window is measured from.

    It is asked HERE, before the status moves, and not left to `record_filing`:
    the call to that function sits in a `try` that logs and carries on (the
    return IS filed; failing the request would leave the CA unable to record
    reality), so a refusal raised inside it would be swallowed after the status
    had already moved to submitted, leaving a return Filed with no `filings` row
    and so no lock. A refusal is returned as a sentence, in the envelope every
    other refusal in these two routes uses.

    The registration is resolved once and handed back, because its filing
    frequency decides whether the period the date is judged against is a month
    or a QRMP quarter (Rule 61A with the proviso to CGST s.39(1)), and the
    filing record that follows needs the same answer. None in mock mode, which
    has no registrations table."""
    if status != "submitted":
        return None, None, None
    reg = None
    if not _USE_MOCK:
        from core.supabase_client import get_supabase
        reg = _registration_for(get_supabase(), firm_id, rec)
    try:
        filed = checked_filed_date(
            filing_type, filed_date, period=rec.get("period") or "",
            frequency=(reg.filing_frequency if reg else None),
            registrations=((reg,) if reg else ()))
    except FiledDateRefused as e:
        return None, e.sentence, reg
    return filed, None, reg


def _registration_refusal(status: str, firm_id: str, rec: dict) -> Optional[str]:
    """GST-20: the sentence refusing an approval or a filing under a GSTIN this
    client no longer holds, or None.

    The return's own GSTIN must still be one this client holds before a CA
    rubber-stamps it. save_gstr3b already refuses this at save time, but a
    registration recorded in error and corrected afterwards, or a return written
    before that check existed, would otherwise reach approval/filing unchecked.
    Same registrations service the compute paths use; its sentence is handed
    back for update_gstr3b_status to refuse with, rather than the generic message there.
    (Moved out of that function unchanged, because it may not grow: the lint
    ratchet holds a function already over the complexity limit to its size.)"""
    if status not in ("ca_approved", "submitted") or _USE_MOCK:
        return None
    from core.supabase_client import get_supabase
    from services import client_gst_registration_service as regs
    try:
        regs.resolve(get_supabase(), firm_id, rec.get("client_id") or "",
                     rec.get("gstin") or None)
    except HTTPException as e:
        return refusal_sentence(e)
    return None


# ── Filing demos live in services/filing_demo/, not here ─────────────────────
#
# GSTR-3B used to carry its own walk-through — POST /gstr3b/{id}/simulate-filing
# with a bespoke modal in the GST page — because it was the first one built.
# Every other statutory filing then went through the shared framework, and a
# second implementation of the same idea is exactly what CLAUDE.md warns
# against: two demos of one return drift, and the safety argument has to be
# re-made for each. The endpoint and its specimen/declaration/Table 6.1 helpers
# are gone; services/filing_demo/gstr3b.py is the walk-through, served by
# POST /api/filing-demo/gstr3b/preview like every other flow.
#
# What stays here is the genuine path, untouched by any of it: PATCH
# /gstr3b/{id}/status with status=submitted, which records the real ARN, the
# filing date and the gst_filings row that journal_period_lock_reason reads.
#
# The flag below is still read here, for the dashboard capability the screens
# probe. Canonical definition (and the default-ON rationale) lives in
# services/filing_demo/common.py; imported so there is exactly one reading of
# the switch, and it remains the KILL SWITCH for any deployment that records
# real filings.
from services.filing_demo.common import filing_simulation_enabled  # noqa: E402,F401
from models.fy import FYLabel
from models.gst_from_books import FromBooksRequest, GSTR1FromBooksRequest  # noqa: E402
from models.gst_rule_42 import Rule42Declared, Rule42PeriodIn, Rule42YearIn  # noqa: E402
# The from-books builds themselves, called by the build-and-keep doors so the figures kept are that endpoint's own,
# refusals included, and not a copy of its glue (POST-A-619). On tests/fixtures/upward_imports.txt with that reason.
import routers.gst as _from_books  # noqa: E402


# ── Endpoints ─────────────────────────────────────────────────────────────────

@router.get("/")
def gst_dashboard(
    client_id: str = Query(...),
    current_user: dict = Depends(rbac("gst", "read")),
):
    """GST filing dashboard with upcoming due dates."""
    assert_client_access(current_user, client_id)
    try:
        firm_id = current_user["firm_id"]
        today = ist_today()
        current_period = f"{today.month:02d}{today.year}"
        regime = _gst_regime(client_id, firm_id)

        if _USE_MOCK:
            gstr1_list = [r for r in _MOCK_GSTR1.values() if r["client_id"] == client_id]
            gstr3b_list = [r for r in _MOCK_GSTR3B.values() if r["client_id"] == client_id]
        else:
            from core.supabase_client import get_supabase
            sb = get_supabase()
            gstr1_list = sb.table("gstr1_returns").select("*").eq("firm_id", firm_id).eq("client_id", client_id).execute().data or []
            gstr3b_list = sb.table("gstr3b_returns").select("*").eq("firm_id", firm_id).eq("client_id", client_id).execute().data or []

        return api_response(True, {
            "gstr1_returns": gstr1_list,
            "gstr3b_returns": gstr3b_list,
            "regime": regime,
            # WHAT THIS BUILD CAN ACTUALLY DO.
            # The "Preview filing (demo)" button used to render unconditionally
            # and error on click when ENABLE_FILING_SIMULATION was off — a dead
            # control, which is exactly the fault the health badge was fixed for
            # a day earlier. A capability the server does not have should not be
            # offered by the screen; the server is the only thing that knows.
            "capabilities": {
                "filing_simulation": filing_simulation_enabled(),
                # Stated so no screen ever has to infer it. Real filing needs
                # GSP registration and does not exist; see CLAUDE.md.
                "real_filing": False,
            },
            "upcoming_due_dates": {
                "gstr1": _gstr1_due_date(current_period, regime["frequency"], regime["state_code"]),
                "gstr3b": _gstr3b_due_date(current_period, regime["frequency"],
                                           regime["state_code"]),
                # Rule 61A: a QRMP filer still pays monthly by challan for the
                # first two months of the quarter. Null in month 3, and for a
                # monthly filer, because nothing is due — not because it is
                # unknown.
                "pmt06": (_pmt06.isoformat()
                          if regime["frequency"] == QUARTERLY
                          and (_pmt06 := dates_in_force.pmt06(int(current_period[2:]), int(current_period[:2]),
                                                              regime["state_code"])) is not None
                          else None),
                # Optional (Rule 59(2)), offered so the recipient's ITC does not
                # wait a quarter. Reported as a date, never as an obligation.
                "iff_optional": (iff_due_date(int(current_period[2:]), int(current_period[:2])).isoformat()
                                 if regime["frequency"] == QUARTERLY
                                 and iff_due_date(int(current_period[2:]), int(current_period[:2]))
                                 else None),
                "month_in_quarter": (gst_period_month_in_quarter(int(current_period[:2]))
                                     if regime["frequency"] == QUARTERLY else None),
                "current_period": current_period,
            },
        })
    except Exception as exc:
        _logger.exception("gst_dashboard error")
        raise HTTPException(status_code=500, detail="Unable to complete GST operation. Please try again.") from exc


def _latest_first(rows):
    """Latest period first, the order a CA reads a filing history in. The id breaks a tie so a window never repeats or
    skips a row between two requests."""
    return sorted(rows, key=lambda r: (return_period.chronological_key(r.get("period")), str(r.get("id") or "")),
                  reverse=True)


def _ranked(rows):
    """Each row with `period_order`, the integer a screen merging GSTR-1 and GSTR-3B sorts by (copies; a mock store's
    own dicts are not touched)."""
    return [{**r, "period_order": return_period.chronological_rank(r.get("period"))} for r in rows]


# The four reads behind a window, each a LITERAL table with its firm filter in the same chain: a table named by a
# variable is invisible to the firm-scope reader and to the column check, which is why this is four small functions
# and not one that takes a table name.
def _gstr1_keys(sb, firm_id: str, client_id: str, *, return_type=None, status=None):
    q = sb.table("gstr1_returns").select("id, period").eq("firm_id", firm_id).eq("client_id", client_id)
    if return_type:
        q = q.eq("return_type", return_type)
    return q.eq("status", status) if status else q


def _gstr1_rows(sb, firm_id: str, client_id: str, ids: list):
    return (sb.table("gstr1_returns").select("*").eq("firm_id", firm_id).eq("client_id", client_id)
            .in_("id", ids).execute().data)


def _gstr3b_keys(sb, firm_id: str, client_id: str, *, status=None):
    q = sb.table("gstr3b_returns").select("id, period").eq("firm_id", firm_id).eq("client_id", client_id)
    return q.eq("status", status) if status else q


def _gstr3b_rows(sb, firm_id: str, client_id: str, ids: list):
    return (sb.table("gstr3b_returns").select("*").eq("firm_id", firm_id).eq("client_id", client_id)
            .in_("id", ids).execute().data)


def _window_of_returns(keys, rows_of, offset: int, limit: int, label: str):
    """(the rows of one window of a client's returns, latest period first; how many the client has).

    Two reads, because the answer is a window and not the table: every row's `id` and `period` (a few dozen a year,
    and no payload), put in order here, then the full rows of just the window by id. The first version read every
    full row, payloads included, and discarded all but the window; a return's payload grows with the client's volume.
    `keys()` builds the first read (with whatever filters the caller wants) and `rows_of(ids)` fetches the window.
    """
    from core.db_paging import fetch_all

    ordered = _latest_first(fetch_all(keys, "id", label=label))
    ids = [r["id"] for r in ordered[offset:offset + limit]]
    if not ids:
        return [], len(ordered)
    by_id = {r["id"]: r for r in (rows_of(ids) or [])}
    return [by_id[i] for i in ids if i in by_id], len(ordered)


@router.get("/returns")
def list_returns(
    client_id: str = Query(...),
    return_type: Optional[str] = Query(
        None, description="Filter the gstr1_returns store by return_type "
        "('gstr1' or 'gstr9'). The store holds BOTH since migration 053, so "
        "without this filter GSTR-9 annual rows appear in the 'gstr1' list. "
        "gstr3b_returns is single-type and unaffected."),
    limit: int = Query(50, ge=1, le=500),
    offset: int = Query(0, ge=0),
    current_user: dict = Depends(rbac("gst", "read")),
):
    """List all GST returns (GSTR-1 + GSTR-3B) for a client.

    Omitting return_type keeps the historical behaviour (every row of the
    shared store, GSTR-9 drafts included) for any caller relying on it.
    """
    # Unit tests call this function directly, where an omitted parameter is
    # FastAPI's truthy Query default object, not None — normalise so a direct
    # call without the argument behaves like an HTTP request without it.
    if not isinstance(return_type, str):
        return_type = None
    assert_client_access(current_user, client_id)
    try:
        firm_id = current_user["firm_id"]
        if _USE_MOCK:
            g1 = [r for r in _MOCK_GSTR1.values() if r["client_id"] == client_id]
            if return_type:
                # A row saved before migration 053 carries no return_type;
                # the column's DB default is 'gstr1', so absence means the
                # same thing here as it does in Postgres.
                g1 = [r for r in g1
                      if (r.get("return_type") or "gstr1") == return_type]
            g3b = [r for r in _MOCK_GSTR3B.values() if r["client_id"] == client_id]
            g1, g3b = _latest_first(g1), _latest_first(g3b)
            n1, n3b = len(g1), len(g3b)
            g1, g3b = g1[offset:offset + limit], g3b[offset:offset + limit]
        else:
            from core.supabase_client import get_supabase
            sb = get_supabase()
            # Ordered and windowed here and not by the database's `.range()`, which on an unordered query returned the
            # rows in physical order: each status change rewrites the row and moves it to the end, so a return list
            # showed April after November the moment either was approved. The page size is applied to the ANSWER.
            g1, n1 = _window_of_returns(
                lambda: _gstr1_keys(sb, firm_id, client_id, return_type=return_type),
                lambda ids: _gstr1_rows(sb, firm_id, client_id, ids),
                offset, limit, "gst_workspace.returns.gstr1")
            g3b, n3b = _window_of_returns(
                lambda: _gstr3b_keys(sb, firm_id, client_id),
                lambda ids: _gstr3b_rows(sb, firm_id, client_id, ids),
                offset, limit, "gst_workspace.returns.gstr3b")

        # The totals are the client's, not the page's: a screen that shows `limit` rows must be able to say "of N".
        return api_response(True, {"gstr1": _ranked(g1), "gstr3b": _ranked(g3b),
                                   "gstr1_total": n1, "gstr3b_total": n3b})
    except Exception as exc:
        raise HTTPException(status_code=500, detail="Unable to complete GST operation. Please try again.") from exc


@router.post("/gstr1")
def save_gstr1(
    body: SaveGSTR1Request,
    current_user: dict = Depends(rbac("gst", "compute")),
):
    """Save GSTR-1 return as draft. CGST Act §37."""
    try:
        firm_id = current_user["firm_id"]
        # task #231 audit finding: client_id was never checked against the
        # caller's firm — unlike save_gstr9's existing "F4 fix" (which only
        # scoped the update-if-exists lookup by firm_id), this endpoint had
        # no ownership check at all, letting a caller plant a GSTR-1 draft
        # cross-referencing another firm's real client_id and tax figures.
        assert_client_access(current_user, body.client_id)
        gstin = body.gstin.strip().upper()
        err = validate_gstin(gstin)
        if err:
            raise HTTPException(status_code=422, detail=err)
        # Validate period date
        period_date = f"{body.period[2:]}-{body.period[:2]}-01"
        period_validation_service.validate_posting_date(firm_id, period_date)

        record = {
            "id": str(uuid.uuid4()),
            "firm_id": firm_id,
            "client_id": body.client_id,
            "period": body.period,
            "gstin": gstin,
            "payload_json": body.payload_json,
            "summary_json": body.summary_json,
            "total_taxable_paise": body.total_taxable_paise,
            "total_igst_paise": body.total_igst_paise,
            "total_cgst_paise": body.total_cgst_paise,
            "total_sgst_paise": body.total_sgst_paise,
            "total_cess_paise": body.total_cess_paise,
            "status": "draft",
            "created_at": datetime.utcnow().isoformat(),
        }

        # One return per (client, period, REGISTRATION) — the unique index says
        # so (migration 390, narrowing migration 036's (client_id, period)), and
        # so does the law: there is one GSTR-1 per registration for a month. So a
        # second save is a REVISION of that draft, not a new return, and the
        # insert that used to happen here failed the unique constraint and
        # surfaced as "Unable to complete GST operation. Please try again."
        #
        # Once submitted it freezes. A GST return cannot be revised (CGST §37);
        # corrections are declared in a later period's amendment tables. A
        # payload that could still change after filing would also make the
        # exception report compare the books against a moving target.
        existing = _existing_return(current_user, "gstr1_returns", _MOCK_GSTR1,
                                    body.client_id, body.period, gstin)
        if existing:
            if existing.get("status") == "submitted":
                raise HTTPException(
                    status_code=422,
                    detail=f"GSTR-1 for {body.period} has already been filed and cannot be "
                           "changed. Corrections are declared as an amendment in a later return.")
            _revise_in_place(current_user, existing, record)

        if _USE_MOCK:
            if existing:
                _MOCK_GSTR1[record["id"]].update(record)
                record = _MOCK_GSTR1[record["id"]]
            else:
                _MOCK_GSTR1[record["id"]] = record
        else:
            sb = _return_writer()
            if existing:
                sb.table("gstr1_returns").update(record).eq("id", record["id"]).eq("firm_id", firm_id).execute()
            else:
                sb.table("gstr1_returns").insert(record).execute()

        log_event(firm_id, "gstr1_return", record["id"], "create",
                  actor_id=current_user.get("auth_user_id"), new_data=record)
        timeline_service.log_timeline_event(
            client_id=body.client_id, firm_id=firm_id,
            financial_year="", category="gst", event_type="gstr1_draft_saved",
            title=f"GSTR-1 draft saved for {body.period}",
        )
        return api_response(True, record)
    except HTTPException:
        # period_validation_service's locked-FY rejection (CGST §37) carries a real,
        # actionable message the CA needs — collapsing it into "Please try again" is
        # actively misleading, since retrying identical input will never succeed.
        raise
    except Exception as exc:
        raise HTTPException(status_code=500, detail="Unable to complete GST operation. Please try again.") from exc


@router.patch("/gstr1/{return_id}/status")
def update_gstr1_status(
    return_id: str,
    body: UpdateStatusRequest,
    current_user: dict = Depends(rbac("gst", "compute")),
):
    """
    Update GSTR-1 status: draft → validated → ca_approved.
    # CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT to GSTN.
    """
    try:
        firm_id = current_user["firm_id"]
        allowed = {"draft", "validated", "ca_approved", "submitted"}
        if body.status not in allowed:
            raise HTTPException(status_code=422, detail=f"Invalid status. Allowed: {allowed}")

        # CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT
        if body.status in ("ca_approved", "submitted") and not body.ca_approved:
            raise HTTPException(status_code=422, detail="Explicit ca_approved=true required for ca_approved/submitted status. CA must confirm.")

        # CGST Act §37: only Manager+ can approve/submit a GSTR-1 return —
        # ca_approved=true alone is a caller-supplied flag, not proof of role.
        # PER PERSON (`can_user`), not per role: migration 491 asks the database the same pair through
        # `my_permission`, so a Partner's grid decision has to be the answer in both places.
        if body.status in ("ca_approved", "submitted"):
            if not can_user(current_user, "gst", "approve"):
                raise HTTPException(status_code=403, detail="Only someone who may approve GST returns can approve or submit a GST return.")

        # Read first. Moving a return to "submitted" is the write this router
        # exists to gate (CGST §37/§39) — a check that happens after it has
        # already moved is not a check.
        existing = _load_return_or_none(current_user, "gstr1_returns", _MOCK_GSTR1, return_id)
        if existing is None:
            raise HTTPException(status_code=404, detail="Not found")
        # Moving an approved or filed return to ANY status, draft included, is a reopening.
        refusal = _approval_needed_to_change(current_user, existing)
        if refusal:
            raise HTTPException(status_code=403, detail=refusal)

        # PRE-A-007: the date it was filed on the portal is the CA's to state
        # and is refused before anything moves. Asked after the read, so a
        # return the caller may not see is "Not found" and nothing else.
        filed_date, refusal, _reg = _filed_date_or_refusal(
            body.status, firm_id, FILING_TYPE_GSTR1, body.filed_date, existing)
        if refusal:
            raise HTTPException(status_code=422, detail=refusal)

        # Record WHAT was filed, not merely that the status moved. submitted_at,
        # the approver and the ARN are columns migration 036 created and nothing
        # had ever written; the exception report and the period lock both read
        # what lands here.
        patch = return_status_patch(
            body.status, actor_id=current_user.get("id"), arn=body.arn,
            now_iso=datetime.utcnow().isoformat(),
        )
        rec = _write_gstr1_status(firm_id, return_id, patch)
        if rec is None:
            raise HTTPException(status_code=409, detail=_NOT_CHANGED)

        # The filings row. This is what journal_period_lock_reason (migration
        # 266) reads to refuse an edit inside a filed period — and until now
        # nothing anywhere wrote that table, so the lock could never fire.
        if body.status == "submitted" and not _USE_MOCK:
            from core.supabase_client import get_supabase
            try:
                _db = get_supabase()
                # THE REGISTRATION'S OWN REGIME DECIDES WHAT IS LOCKED
                # (GST-11). A QRMP return (Rule 61A) really covered three
                # months, so a `filings` row derived as ONE would leave the
                # other two editable after a return declaring them was filed —
                # and journal_period_lock_reason reads nothing but this row.
                # (`_reg` was resolved above, with the filed date it judges.)
                record_filing(
                    _db, firm_id=firm_id,
                    client_id=rec.get("client_id") or "",
                    filing_type=FILING_TYPE_GSTR1, period=rec.get("period") or "",
                    filed_date=filed_date, arn=body.arn,
                    tax_payable_paise=rec.get("total_taxable_paise"),
                    summary=rec.get("summary_json"),
                    frequency=(_reg.filing_frequency if _reg else None),
                    registrations=((_reg,) if _reg else ()),
                )
            except Exception:
                # The return IS filed; the CA marked it so. Failing the request
                # now would leave them unable to record reality. Log loudly —
                # the missing row means the period lock will not bite for this
                # return until it is written.
                _logger.exception(
                    "filings row not written for %s %s/%s — the period lock will "
                    "not cover this return", FILING_TYPE_GSTR1, rec.get("client_id"), rec.get("period"))

        log_event(firm_id, "gstr1_return", return_id, "status_change",
                  actor_id=current_user.get("auth_user_id"), new_data={"status": body.status})
        if body.status == "submitted":
            timeline_service.log_timeline_event(
                client_id=rec.get("client_id", ""), firm_id=firm_id,
                financial_year="", category="gst", event_type="gstr1_filed",
                title=f"GSTR-1 filed for {rec.get('period', '')}",
            )
        return api_response(True, _answered_with_the_obligation(
            current_user, "GSTR1", rec, body.status, filed_date, body.arn, _reg))
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=500, detail="Unable to complete GST operation. Please try again.") from exc


@router.post("/gstr3b")
def save_gstr3b(
    body: SaveGSTR3BRequest,
    current_user: dict = Depends(rbac("gst", "compute")),
):
    """Save GSTR-3B return as draft. CGST Act §39."""
    try:
        firm_id = current_user["firm_id"]
        # task #231 audit finding: same client_id ownership gap as save_gstr1.
        assert_client_access(current_user, body.client_id)
        gstin = body.gstin.strip().upper()
        err = validate_gstin(gstin)
        if err:
            raise HTTPException(status_code=422, detail=err)

        # GST-20: a well-formed GSTIN is not necessarily one this CLIENT
        # holds. The GSTR-9/GSTR-9C/IFF compute paths in this file already
        # refuse a GSTIN the client does not hold by resolving it through
        # client_gst_registration_service before building anything off it;
        # this save path only ever checked the checksum, so a CA could save a
        # GSTR-3B under a registration belonging to somebody else — correctable
        # afterwards only by an amendment inside the s.37(3) window. Skipped in
        # mock mode, which has no client_gst_registrations table to resolve
        # against, matching every other resolve() call site in this file.
        if not _USE_MOCK:
            from core.supabase_client import get_supabase
            from services import client_gst_registration_service as regs
            regs.resolve(get_supabase(), firm_id, body.client_id, gstin)

        period_date = f"{body.period[2:]}-{body.period[:2]}-01"
        period_validation_service.validate_posting_date(firm_id, period_date)

        record = {
            "id": str(uuid.uuid4()),
            "firm_id": firm_id,
            "client_id": body.client_id,
            "period": body.period,
            "gstin": gstin,
            "payload_json": body.payload_json,
            "summary_json": body.summary_json,
            "tax_liability_paise": body.tax_liability_paise,
            "itc_claimed_paise": body.itc_claimed_paise,
            "net_tax_paise": body.net_tax_paise,
            # Migration 339. Stored beside the set-off residual rather than
            # instead of it: the two are different facts, and a reader has to be
            # able to tell a return carrying reverse charge from one where the
            # credit simply ran out.
            "rcm_cash_paise": body.rcm_cash_paise,
            "cash_payable_paise": _cash_payable(body.cash_payable_paise, body.net_tax_paise),
            "status": "draft",
            "created_at": datetime.utcnow().isoformat(),
        }

        # THE CREDIT LEDGER THIS RETURN OPENED WITH AND LEFT (gst-06). Stored so
        # the NEXT return's opening can be this one's closing. Refused where the
        # statement is not whole, or where its closing date is not the end of the
        # window this return covers — the chain looks the previous return up by
        # that exact date, so a wrong one would orphan or mis-chain every return
        # after it.
        if body.credit_ledger is not None:
            try:
                record.update(credit_ledger.statement_columns(body.credit_ledger))
            except credit_ledger.CreditLedgerError as e:
                raise HTTPException(status_code=422, detail=str(e)) from e
            if not _USE_MOCK:
                from core.supabase_client import get_supabase
                from services import client_gst_registration_service as _regs
                _reg = _regs.resolve(get_supabase(), firm_id, body.client_id, gstin)
                try:
                    _window = return_period.resolve(body.period, _reg.filing_frequency)
                except ValueError as e:
                    raise HTTPException(status_code=422, detail=str(e)) from e
                if record["credit_closing_as_of"] != _window.end:
                    raise HTTPException(
                        status_code=422,
                        detail=f"The credit-ledger statement is dated "
                               f"{day_text(record['credit_closing_as_of'])}, but the return for "
                               f"{_window.key} ends on {day_text(_window.end)}. Compute the return "
                               "again and save that.")

        # One return per (client, period) — the table says so (UNIQUE, migration
        # 036), and so does the law: there is one GSTR-3B for a month. So a second
        # save is a REVISION of the draft, not a new return, and the insert that
        # used to happen here failed the unique constraint and surfaced as
        # "Unable to complete GST operation. Please try again."
        #
        # Once submitted it freezes. A GST return cannot be revised (CGST §37);
        # corrections are declared in a later period's amendment tables. A
        # payload that could still change after filing would also make the
        # exception report compare the books against a moving target.
        existing = _existing_return(current_user, "gstr3b_returns", _MOCK_GSTR3B,
                                    body.client_id, body.period, gstin)
        if existing:
            if existing.get("status") == "submitted":
                raise HTTPException(
                    status_code=422,
                    detail=f"GSTR-3B for {body.period} has already been filed and cannot be "
                           "changed. Corrections are declared as an amendment in a later return.")
            _revise_in_place(current_user, existing, record)

        if _USE_MOCK:
            if existing:
                _MOCK_GSTR3B[record["id"]].update(record)
                record = _MOCK_GSTR3B[record["id"]]
            else:
                _MOCK_GSTR3B[record["id"]] = record
        else:
            from core.supabase_client import get_supabase
            sb = _return_writer()
            if existing:
                sb.table("gstr3b_returns").update(record).eq("id", record["id"]).eq("firm_id", firm_id).execute()
            else:
                sb.table("gstr3b_returns").insert(record).execute()

        log_event(firm_id, "gstr3b_return", record["id"], "create",
                  actor_id=current_user.get("auth_user_id"), new_data=record)
        return api_response(True, record)
    except HTTPException:
        # period_validation_service's locked-FY rejection (CGST §39) carries a real,
        # actionable message the CA needs — collapsing it into "Please try again" is
        # actively misleading, since retrying identical input will never succeed.
        raise
    except Exception as exc:
        raise HTTPException(status_code=500, detail="Unable to complete GST operation. Please try again.") from exc


def _keep_built_return(current_user: dict, table: str, mock_store: dict, label: str,
                       client_id: str, record: dict) -> dict:
    """Keep a return the server has just built from the books as the period's draft, and say which row it is in
    (POST-A-619, 12-12-2026, IST). The browser used to write this row itself over PostgREST after asking the server to
    build it, so rbac() and the per-person grid never ran on the save of the draft a return is approved and filed from.

    The same rules as the API's other saves, because it IS one: a filed return is refused (CGST s.37(3) and s.39(9): a
    correction is declared in a later period), an approved one changes only in the hands of someone who may approve GST
    returns and its approval of the earlier figures is voided (`_revise_in_place`), and a period in a year the firm has
    locked is refused by the validator the plain save asks."""
    firm_id = current_user["firm_id"]
    period = record["period"]
    period_validation_service.validate_posting_date(firm_id, f"{period[2:]}-{period[:2]}-01")
    existing = _existing_return(current_user, table, mock_store, client_id, period, record["gstin"])
    if existing:
        if existing.get("status") == "submitted":
            raise HTTPException(
                status_code=422,
                detail=f"{label} for {period} has already been filed and cannot be changed. "
                       "Corrections are declared as an amendment in a later return.")
        kept_status = record["status"]
        _revise_in_place(current_user, existing, record)
        # A rebuild states the return's figures afresh, so its status is what THESE figures earn (a GSTR-1 with no
        # errors and no gaps is validated), not what the earlier ones had; `_revise_in_place` has already voided any
        # approval and refused a caller who may not touch an approved return.
        record["status"] = kept_status
    if _USE_MOCK:
        if existing:
            mock_store[record["id"]].update(record)
        else:
            mock_store[record["id"]] = record
    else:
        sb = _return_writer()
        if table == "gstr1_returns":
            if existing:
                sb.table("gstr1_returns").update(record).eq("id", record["id"]).eq("firm_id", firm_id).execute()
            else:
                sb.table("gstr1_returns").insert(record).execute()
        else:
            if existing:
                sb.table("gstr3b_returns").update(record).eq("id", record["id"]).eq("firm_id", firm_id).execute()
            else:
                sb.table("gstr3b_returns").insert(record).execute()
    log_event(firm_id, f"{table[:-8]}_return", record["id"], "update" if existing else "create",
              actor_id=current_user.get("auth_user_id"),
              old_data={"status": existing.get("status")} if existing else None,
              new_data={"period": period, "gstin": record["gstin"], "status": record["status"]})
    return {"id": record["id"], "status": record["status"], "revised": bool(existing)}


@router.post("/gstr3b/build", responses=answers(Gstr3bKept))
def build_and_keep_gstr3b(req: FromBooksRequest, current_user: dict = Depends(rbac("gst", "compute"))):
    """Build GSTR-3B from the books and keep it as the period's draft, in one request (POST-A-619).

    The figures are the server's own build (`/api/gst/gstr3b/from-books`, called here, not repeated); nothing the
    browser sends becomes a figure. The answer is that build, plus `saved` naming the row it is kept in.

    # CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT
    """
    # Asked here as well as inside the build, so this door states its own client scope (the build asks it again).
    assert_client_access(current_user, req.client_id)
    data = _from_books.gstr3b_from_books_endpoint(req, current_user)["data"]
    net = (data.get("working") or {}).get("net_payable") or {}
    now = datetime.utcnow().isoformat()
    record = {
        "id": str(uuid.uuid4()),
        "firm_id": current_user["firm_id"],
        "client_id": req.client_id,
        # The period the BUILD answers, never the one asked for (GST-11): a QRMP registration's return is keyed on its
        # quarter's first month.
        "period": data.get("period") or req.period,
        "gstin": (data.get("gstin") or "").strip().upper(),
        "payload_json": data.get("payload"),
        "summary_json": data.get("working"),
        "validation_errors": data.get("validation_warnings") or [],
        "tax_liability_paise": int(data.get("tax_liability_paise") or 0),
        "itc_claimed_paise": int(data.get("itc_claimed_paise") or 0),
        "net_tax_paise": int(data.get("net_tax_paise") or 0),
        "net_igst_paise": net.get("igst_paise"),
        "net_cgst_paise": net.get("cgst_paise"),
        "net_sgst_paise": net.get("sgst_paise"),
        "rcm_cash_paise": int(data.get("rcm_cash_paise") or 0),
        "cash_payable_paise": _cash_payable(data.get("cash_payable_paise"), int(data.get("net_tax_paise") or 0)),
        "status": "draft",
        "ca_approved_by": None,
        "ca_approved_at": None,
        "created_at": now,
        "updated_at": now,
    }
    # The credit ledger this return opened with and left (gst-06), whole or not at all (POST-A-360): a block missing a
    # part leaves whatever the row already records, never half a ledger or a zero, as the browser's save did. The build
    # answers it for its own window, so its closing date is that window's end by construction.
    try:
        record.update(credit_ledger.statement_columns(data.get("credit_ledger")))
    except credit_ledger.CreditLedgerError as e:
        _logger.warning("GSTR-3B %s for client %s kept without its credit-ledger columns: %s", record["period"],
                        req.client_id, e)
    saved = _keep_built_return(current_user, "gstr3b_returns", _MOCK_GSTR3B, "GSTR-3B", req.client_id, record)
    return api_response(True, {**data, "saved": saved})


@router.post("/gstr1/build", responses=answers(Gstr1Kept))
def build_and_keep_gstr1(req: GSTR1FromBooksRequest, current_user: dict = Depends(rbac("gst", "compute"))):
    """Build GSTR-1 from the books and keep it as the period's draft, in one request (POST-A-619). A build with no
    validation error and no payload gap is kept as validated, as the browser's save did; any other as a draft.

    # CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT
    """
    # Asked here as well as inside the build, so this door states its own client scope (the build asks it again).
    assert_client_access(current_user, req.client_id)
    data = _from_books.gstr1_from_books_endpoint(req, current_user)["data"]
    errors = list(data.get("validation_errors") or [])
    ready = not errors and not (data.get("payload_gaps") or [])
    now = datetime.utcnow().isoformat()
    record = {
        "id": str(uuid.uuid4()),
        "firm_id": current_user["firm_id"],
        "client_id": req.client_id,
        "period": data.get("period") or req.period,
        "gstin": (data.get("gstin") or "").strip().upper(),
        "payload_json": data.get("payload"),
        "summary_json": data.get("summary"),
        "validation_errors": errors + list(data.get("validation_warnings") or []),
        "status": "validated" if ready else "draft",
        "validated_at": now if ready else None,
        "ca_approved_by": None,
        "ca_approved_at": None,
        "created_at": now,
        "updated_at": now,
    }
    saved = _keep_built_return(current_user, "gstr1_returns", _MOCK_GSTR1, "GSTR-1", req.client_id, record)
    return api_response(True, {**data, "saved": saved})


@router.get("/gstr3b/{return_id}")
def get_gstr3b(return_id: str, current_user: dict = Depends(rbac("gst", "read"))):
    """Get GSTR-3B return by ID."""
    try:
        firm_id = current_user["firm_id"]
        if _USE_MOCK:
            rec = _MOCK_GSTR3B.get(return_id)
        else:
            from core.supabase_client import get_supabase
            rows = get_supabase().table("gstr3b_returns").select("*").eq("id", return_id).eq("firm_id", firm_id).execute().data
            rec = rows[0] if rows else None
        rec = _visible_or_none(current_user, rec)
        if not rec:
            raise HTTPException(status_code=404, detail="Not found")

        return api_response(True, rec)
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=500, detail="Unable to complete GST operation. Please try again.") from exc


def _refuse_a_gstr3b_status_request_on_its_face(body: UpdateStatusRequest) -> None:
    """Refuse what is wrong with a GSTR-3B status request on its face (the status and the CA's confirmation), or return.
    Moved out of `update_gstr3b_status` unchanged when its refusals became error statuses (POST-A-033), which took it
    past the complexity limit. The permission is asked in the route itself, where a reader of the route sees it."""
    allowed = {"draft", "validated", "ca_approved", "submitted"}
    if body.status not in allowed:
        raise HTTPException(status_code=422, detail=f"Invalid status. Allowed: {allowed}")

    # CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT
    if body.status in ("ca_approved", "submitted") and not body.ca_approved:
        raise HTTPException(status_code=422, detail="Explicit ca_approved=true required for ca_approved/submitted status. CA must confirm.")


@router.patch("/gstr3b/{return_id}/status")
def update_gstr3b_status(
    return_id: str,
    body: UpdateStatusRequest,
    current_user: dict = Depends(rbac("gst", "compute")),
):
    """
    Update GSTR-3B status: draft → validated → ca_approved.
    # CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT to GSTN.
    """
    try:
        firm_id = current_user["firm_id"]
        _refuse_a_gstr3b_status_request_on_its_face(body)

        # CGST Act §39: only Manager+ can approve/submit a GSTR-3B return —
        # ca_approved=true alone is a caller-supplied flag, not proof of role. Per person: see update_gstr1_status.
        if body.status in ("ca_approved", "submitted") and not can_user(current_user, "gst", "approve"):
            raise HTTPException(status_code=403, detail="Only someone who may approve GST returns can approve or submit a GST return.")

        # Read first. Moving a return to "submitted" is the write this router
        # exists to gate (CGST §37/§39) — a check that happens after it has
        # already moved is not a check.
        existing = _load_return_or_none(current_user, "gstr3b_returns", _MOCK_GSTR3B, return_id)
        if existing is None:
            raise HTTPException(status_code=404, detail="Not found")
        # PRE-A-007: the date it was filed on the portal is the CA's to state
        # and is refused before anything moves, ahead of the more expensive
        # checks below.
        filed_date, refusal, _reg = _filed_date_or_refusal(
            body.status, firm_id, FILING_TYPE_GSTR3B, body.filed_date, existing)
        # GST-20 follows, and only when the date was acceptable. Moving an approved or filed return to ANY status,
        # draft included, is a reopening, and it is the first thing asked.
        approval = _approval_needed_to_change(current_user, existing)
        if approval:
            raise HTTPException(status_code=403, detail=approval)
        refusal = refusal or _registration_refusal(body.status, firm_id, existing)
        if refusal:
            raise HTTPException(status_code=422, detail=refusal)

        # ── The books may have moved since this return was computed ──────────
        #
        # A CA computes April, saves it, then corrects an invoice. The saved
        # figures now describe a period that no longer exists, and nothing said
        # so. Approval is the CA stating these figures are right, so approval is
        # where that has to be caught.
        #
        # Only ca_approved is blocked. "submitted" is NOT: it records something
        # that already happened on the portal, and refusing to let a CA write
        # down reality — because our copy drifted — would be the wrong failure.
        # A stale submitted return is reported instead, in stale_at_submission,
        # so the difference is on the record rather than lost.
        stale_state = None
        if body.status in ("ca_approved", "submitted") and not _USE_MOCK:
            try:
                stale_state = _staleness(existing, _books_now(current_user, existing))
            except Exception:  # noqa: BLE001
                # A comparison that cannot be made must not block a CA from
                # recording a filing. Logged, not swallowed silently.
                _logger.exception("staleness check failed for gstr3b %s", return_id)

        if (body.status == "ca_approved" and stale_state and stale_state["stale"]
                and not body.acknowledge_stale):
            d = stale_state["differences"]
            parts = ", ".join(
                f"{k.replace('_paise', '').replace('_', ' ')} "
                f"{rupees_paise(v['saved_paise'])} -> {rupees_paise(v['books_paise'])}"
                for k, v in d.items())
            raise HTTPException(status_code=409, detail="The books have changed since this return was computed, so these "
                f"figures no longer match them ({parts}). Recompute it before "
                "approving, or delete it and compute again.")

        # Record WHAT was filed, not merely that the status moved. submitted_at,
        # the approver and the ARN are columns migration 036 created and nothing
        # had ever written; the exception report and the period lock both read
        # what lands here.
        patch = return_status_patch(
            body.status, actor_id=current_user.get("id"), arn=body.arn,
            now_iso=datetime.utcnow().isoformat(),
        )
        rec = _write_gstr3b_status(firm_id, return_id, patch)
        if rec is None:
            raise HTTPException(status_code=409, detail=_NOT_CHANGED)

        # The filings row. This is what journal_period_lock_reason (migration
        # 266) reads to refuse an edit inside a filed period — and until now
        # nothing anywhere wrote that table, so the lock could never fire.
        if body.status == "submitted" and not _USE_MOCK:
            from core.supabase_client import get_supabase
            try:
                _db = get_supabase()
                # See the GSTR-1 path above — a QRMP quarter locks three months.
                record_filing(
                    _db, firm_id=firm_id,
                    client_id=rec.get("client_id") or "",
                    filing_type=FILING_TYPE_GSTR3B, period=rec.get("period") or "",
                    filed_date=filed_date, arn=body.arn,
                    frequency=(_reg.filing_frequency if _reg else None),
                    registrations=((_reg,) if _reg else ()),
                    # WHAT WAS PAID, not what the set-off left. §49(4) with
                    # §2(82) makes reverse-charge tax payable in cash on top of
                    # the residual, so net_tax_paise is smaller than the challan
                    # for any return carrying 3.1(d) — and this row is meant to
                    # be the evidence of what was filed.
                    tax_payable_paise=_cash_payable(rec.get("cash_payable_paise"),
                                                    rec.get("net_tax_paise")),
                    summary=rec.get("summary_json"),
                )
            except Exception:
                # The return IS filed; the CA marked it so. Failing the request
                # now would leave them unable to record reality. Log loudly —
                # the missing row means the period lock will not bite for this
                # return until it is written.
                _logger.exception(
                    "filings row not written for %s %s/%s — the period lock will "
                    "not cover this return", FILING_TYPE_GSTR3B, rec.get("client_id"), rec.get("period"))

        submitted_stale = bool(body.status == "submitted" and stale_state
                               and stale_state["stale"])
        if submitted_stale:
            _logger.warning(
                "gstr3b %s submitted while its figures differ from the books: %s",
                return_id, stale_state["differences"])

        log_event(firm_id, "gstr3b_return", return_id, "status_change",
                  actor_id=current_user.get("auth_user_id"),
                  new_data={"status": body.status},
                  metadata=({"stale_at_submission": stale_state["differences"]}
                            if submitted_stale else None))
        if body.status == "submitted":
            timeline_service.log_timeline_event(
                client_id=rec.get("client_id", ""), firm_id=firm_id,
                financial_year="", category="gst", event_type="gstr3b_filed",
                title=f"GSTR-3B filed for {rec.get('period', '')}",
            )
        # Reported, not hidden: what was filed differs from what the books now
        # say, and the CA should see that on the screen they filed from.
        out = {**rec, "stale_at_submission": stale_state["differences"] if submitted_stale else None}
        return api_response(True, _answered_with_the_obligation(
            current_user, "GSTR3B", out, body.status, filed_date, body.arn, _reg))
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=500, detail="Unable to complete GST operation. Please try again.") from exc


@router.get("/filing-history")
def filing_history(
    client_id: str = Query(...),
    limit: int = Query(50, ge=1, le=500),
    offset: int = Query(0, ge=0),
    current_user: dict = Depends(rbac("gst", "read")),
):
    """List filed returns (status=submitted) with ARN and filing date."""
    assert_client_access(current_user, client_id)
    try:
        firm_id = current_user["firm_id"]
        if _USE_MOCK:
            g1 = _latest_first([r for r in _MOCK_GSTR1.values()
                                if r["client_id"] == client_id and r.get("status") == "submitted"])
            g3b = _latest_first([r for r in _MOCK_GSTR3B.values()
                                 if r["client_id"] == client_id and r.get("status") == "submitted"])
            n1, n3b = len(g1), len(g3b)
            g1 = g1[offset:offset + limit]
            g3b = g3b[offset:offset + limit]
        else:
            from core.supabase_client import get_supabase
            sb = get_supabase()
            # The same ordered window as the return list: an unordered `.range()` gave a client with more filed returns
            # than the window an arbitrary slice of them, in the order the rows happened to be stored.
            g1, n1 = _window_of_returns(
                lambda: _gstr1_keys(sb, firm_id, client_id, status="submitted"),
                lambda ids: _gstr1_rows(sb, firm_id, client_id, ids),
                offset, limit, "gst_workspace.filing_history.gstr1")
            g3b, n3b = _window_of_returns(
                lambda: _gstr3b_keys(sb, firm_id, client_id, status="submitted"),
                lambda ids: _gstr3b_rows(sb, firm_id, client_id, ids),
                offset, limit, "gst_workspace.filing_history.gstr3b")

        return api_response(True, {"gstr1_filed": _ranked(g1), "gstr3b_filed": _ranked(g3b),
                                   "gstr1_filed_total": n1, "gstr3b_filed_total": n3b})
    except Exception as exc:
        raise HTTPException(status_code=500, detail="Unable to complete GST operation. Please try again.") from exc


def _txval_to_paise(txval) -> int:
    """GSTR-2B JSON txval is portal-supplied rupees (a JSON number, often with
    a fractional part) -- Decimal(str(...)) never float(...) * 100, per
    project rule (a raw float multiply is not guaranteed to round-trip
    exactly through IEEE-754 binary imprecision).

    DELEGATES to domain.gst.gstr2b.paise, which is the one that runs on every
    document the parser reads. Kept as a name here because it is what this
    module's callers and tests know it as, and two implementations of one
    conversion is how the two drift."""
    return gstr2b_paise(txval)


def _2b_intake(current_user: dict, body: "GSTR2BUploadRequest"):
    """(parsed file, what it may be reconciled as) — the ONE place a 2B is judged.

    Asked by `POST /gstr2b/inspect` (so the screen can say it before anything is
    uploaded) and again by `POST /gstr2b/upload` (which acts on it): the preview
    is the upload's own walk, not a second composition of the same rule.

    The registrations are fetched here because this is where the firm and the
    database are. Mock mode has no `client_gst_registrations` table to read, so
    it passes None and the rule says the GSTIN was not checked rather than
    saying it matched — the same carve-out every `regs.resolve` call in this
    file takes.
    """
    parsed = parse_gstr2b(body.raw_data)
    registrations = None
    if not _USE_MOCK:
        from core.supabase_client import get_supabase
        from services import client_gst_registration_service as regs
        registrations = regs.held(get_supabase(), current_user["firm_id"],
                                  body.client_id)
    return parsed, gstr2b_intake.assess(
        parsed, typed_period=body.period, registrations=registrations)


@router.post("/gstr2b/upload")
@audited("gstr2b_upload", "create")
def upload_gstr2b(
    body: GSTR2BUploadRequest,
    current_user: dict = Depends(rbac("gst", "compute")),
):
    """
    Reconcile a GSTR-2B download against the client's own purchase bills.
    CGST Act §38 with §16(2)(aa).

    WHAT THIS USED TO DO, AND WHY IT ANSWERED NOTHING
        It looked for `data.docDetails[]` keyed on `sgstin` — neither key
        exists in a GSTR-2B — and it took the BOOKS side out of the same pasted
        JSON, `raw["book_invoices"]`. So a CA who pasted a genuine portal
        download got "Matched 0, Mismatched 0, Missing 0": a clean result from
        comparing nothing against nothing. Nothing was written to
        `gstr2a_records` either, so every GSTR-3B printed
        `gstr2a_record_count: 0` in its Rule 36(4) working.

    THE BOOKS ARE READ HERE. The caller sends the portal file and nothing else.
    Asking a screen to supply the purchase register it is reconciling is asking
    it to supply the answer.

    THE FILE SAYS WHICH MONTH AND WHOSE (gst-09). The period is read off
    `data.rtnprd` and the file's GSTIN must be one this client holds; a typed
    period is only a check, and a file that disagrees with it, names a
    registration the client does not hold, or names none at all is REFUSED (422)
    before anything is read or written. A refused file is not kept either: it is
    another taxpayer's list of suppliers, and storing it under this client would
    be filing it under the wrong person. `POST /gstr2b/inspect` asks the same
    question without acting, so the screen can say it before the upload.
    """
    try:
        firm_id = current_user["firm_id"]
        assert_client_access(current_user, body.client_id)

        parsed, intake = _2b_intake(current_user, body)
        if intake.refusals:
            raise HTTPException(status_code=422, detail=" ".join(intake.refusals))
        # A file that is not a 2B at all resolves no month (there is nothing to
        # read one from); the service reports it and persists nothing.
        period = intake.period or (body.period or "")
        extra_problems = list(intake.notes) + (
            [intake.registration_caveat] if intake.registration_caveat else [])

        if _USE_MOCK:
            # Mock mode has no purchase ledger to read, so the parse is real and
            # the match is against nothing. Reported as such rather than shown
            # as a clean reconciliation, which is the defect this replaces.
            return api_response(True, {
                "period": period,
                "period_source": intake.period_source,
                "gstin": parsed.gstin,
                "return_period_in_file": parsed.return_period,
                "generated_on": parsed.generated_on,
                "sections_seen": parsed.sections_seen,
                "problems": parsed.problems + extra_problems + [
                    "Running without a database: the file was parsed and NOT "
                    "matched against any purchase bill."],
                "registration_caveat": intake.registration_caveat,
                "persisted": False,
                "portal_document_count": len(parsed.documents),
                "summary": None, "matches": [], "defaulters": [],
                "probable_matches": [],
            })

        from core.supabase_client import get_supabase
        db = get_supabase()
        result = gst_2b_reconciliation_service.reconcile_2b(
            db, firm_id=firm_id, client_id=body.client_id,
            period=period, raw=body.raw_data)
        result["problems"] = list(result.get("problems") or []) + extra_problems
        result["period_source"] = intake.period_source
        result["registration_caveat"] = intake.registration_caveat

        # The upload itself is kept whether or not it reconciled — a file that
        # would not parse is exactly the one a CA needs to be able to point at.
        # One writer, shared with the bulk door (gst-10).
        gst_2b_reconciliation_service.keep_upload(
            db, firm_id=firm_id, client_id=body.client_id, period=period,
            raw=body.raw_data, file_url=body.file_url,
            created_by=current_user.get("id"), result=result)

        gst_2b_reconciliation_service.log_discrepancies(
            timeline_service, firm_id=firm_id, client_id=body.client_id,
            period=period, summary=result.get("summary"))
        return api_response(True, result)
    except HTTPException:
        raise
    except ValueError as e:
        # A bad period is the caller's mistake and its message is useful.
        raise HTTPException(status_code=422, detail=str(e)) from e
    except Exception as exc:
        _logger.exception("gstr2b reconciliation failed for %s %s",
                          body.client_id, body.period)
        raise HTTPException(status_code=500, detail="Unable to complete GST operation. Please try again.") from exc


@router.post("/gstr2b/inspect")
def inspect_gstr2b(
    body: GSTR2BUploadRequest,
    current_user: dict = Depends(rbac("gst", "compute")),
):
    """What this GSTR-2B file is, before anything is reconciled (gst-09).

    Reads the month and the recipient GSTIN off the FILE and says whether the
    client holds that registration — the two facts the screen used to ask a CA
    to type and to trust. WRITES NOTHING, and is a POST only because the request
    carries a multi-megabyte file: `test_a_2b_file_says_which_month_and_whose`
    counts the writes the database saw either side of the call.

    `ok` is the upload's own answer: true means `POST /gstr2b/upload` with this
    file will not be refused on the file's account. A refusal comes back as DATA
    (`ok: false` with `refusals`), not as an error, because a screen choosing a
    file needs to say what is wrong with it beside the file's name.

    # CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT. Nothing is sent to a portal; the
    # file the CA downloaded from gst.gov.in is read here and nowhere else.
    """
    try:
        assert_client_access(current_user, body.client_id)
        parsed, intake = _2b_intake(current_user, body)
        reg = intake.registration
        return api_response(True, {
            "ok": intake.can_reconcile,
            "is_gstr2b": intake.is_gstr2b,
            "period": intake.period,
            "period_source": intake.period_source,
            "gstin": intake.gstin,
            "registration": ({"gstin": reg.gstin, "label": reg.label,
                              "is_primary": reg.is_primary} if reg else None),
            # A file that is not a 2B has no rule to fail: the parser's own
            # sentences are what is wrong with it.
            "refusals": (list(intake.refusals) if intake.is_gstr2b
                         else list(parsed.problems)),
            "problems": ((list(parsed.problems) + list(intake.notes))
                         if intake.is_gstr2b else []),
            "registration_caveat": intake.registration_caveat,
            "document_count": len(parsed.documents),
            "sections_seen": parsed.sections_seen,
            "generated_on": parsed.generated_on,
        })
    except HTTPException:
        raise
    except Exception as exc:
        _logger.exception("gstr2b inspect failed for %s", body.client_id)
        raise HTTPException(status_code=500, detail="Unable to complete GST operation. Please try again.") from exc


@router.post("/gstr2b/bulk")
@audited("gstr2b_bulk_upload", "create")
def bulk_gstr2b(
    body: GSTR2BBulkRequest,
    current_user: dict = Depends(rbac("gst", "compute")),
):
    """Reconcile several clients' GSTR-2B files in one action, each routed by the
    GSTIN inside it (gst-10).

    # CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT. Nothing is sent to a portal; the
    # files the CA downloaded from gst.gov.in are read here and nowhere else.

    The request names no client: a file's recipient GSTIN (`data.gstin`) is
    matched against the registrations clients of THIS firm hold, narrowed to the
    clients the CALLER may see (`effective_client_ids` — a Partner sees every
    client of the firm, anyone else only their assigned book). A file whose
    GSTIN matches no such client is REPORTED and not stored, never defaulted to
    some client, and a file for a client outside the caller's book reads exactly
    like one nobody holds. See `services/gst_2b_bulk_service`.

    The answer is one row per file with its own status — reconciled,
    unmatched_gstin, ambiguous_gstin, refused, unreadable or failed — and never
    the per-document matches, which stay one click away on the client's own
    GSTR-2B tab. One file's failure is one row's, never the batch's.

    A request takes at most `MAX_FILES_PER_REQUEST` files: the browser aborts at
    45 seconds and never retries, so the screen sends them in turn.
    """
    try:
        firm_id = current_user["firm_id"]
        files = [{"name": f.name, "raw": f.raw_data} for f in body.files]

        if _USE_MOCK:
            return api_response(True, gst_2b_bulk_service.without_a_database(files))

        from core.supabase_client import get_service_supabase, get_supabase
        # WHAT THE DROP DID IS KEPT (POST-A-057, migration 715), on the
        # privileged client naming the firm: nothing signed in reaches the two
        # tables. A drop named that is not this member's is refused before any
        # file is touched; one that cannot be recorded is reconciled as before
        # and the answer says it was not recorded.
        record_db = get_service_supabase()
        try:
            drop_id = gst_2b_drop_record.open_drop(
                record_db, firm_id=firm_id, member_id=current_user.get("id"),
                drop_id=str(body.drop_id) if body.drop_id else None)
        except gst_2b_drop_record.DropRefused as refused:
            raise HTTPException(status_code=409, detail=str(refused)) from refused
        try:
            out = gst_2b_bulk_service.process(
                get_supabase(), firm_id=firm_id, files=files,
                visible=effective_client_ids(current_user),
                can_access=lambda cid: can_reach_client(current_user, cid),
                change_refused=lambda cid: change_refusal(current_user, cid),
                created_by=current_user.get("id"), timeline=timeline_service)
        except Exception:
            # The request failed after its drop was opened: these files reached
            # the server and nothing says what became of them, so the drop
            # counts them rather than reading as complete.
            gst_2b_drop_record.count_unrecorded(record_db, firm_id=firm_id, drop_id=drop_id, n=len(files))
            raise
        recorded = gst_2b_drop_record.record(
            record_db, firm_id=firm_id, drop_id=drop_id, results=out["results"])
        out = {**out, "drop_id": drop_id, "recorded": recorded,
               "not_recorded": None if recorded else gst_2b_drop_record.NOT_RECORDED}
        return api_response(True, out)
    except HTTPException:
        raise
    except Exception as exc:
        _logger.exception("gstr2b bulk reconciliation failed")
        raise HTTPException(status_code=500, detail="Unable to complete GST operation. Please try again.") from exc


@router.get("/gstr2b/bulk/drops")
def read_gstr2b_bulk_drops(current_user: dict = Depends(rbac("gst", "read"))):
    """What the caller's latest bulk GSTR-2B drops did to each file (POST-A-057).

    Only the caller's own drops, newest first, each file in the order the
    server answered it. A file routed to a client the caller cannot see NOW is
    listed with its status and nothing about the client or what was found. A
    file the browser could not read never reached the server and is not here;
    the answer says so. Reads only; reconciles nothing again.
    """
    if _USE_MOCK:
        return api_response(True, {
            "drops": [], "limited_to": gst_2b_drop_record.READ_BACK_DROPS, "more": False,
            "browser_only": gst_2b_drop_record.BROWSER_ONLY, "recorded": False,
            "not_recorded": "Running without a database: no drop is recorded."})
    try:
        from core.supabase_client import get_service_supabase
        return api_response(True, gst_2b_drop_record.read_back(
            get_service_supabase(), firm_id=current_user["firm_id"],
            member_id=current_user.get("id"),
            may_see=lambda cid: can_access_client(current_user, cid)))
    except HTTPException:
        raise
    except Exception as exc:
        _logger.exception("gstr2b bulk drops read failed")
        raise HTTPException(status_code=503, detail="The record of your GSTR-2B drops could not be read. Please try again.") from exc


@router.get("/gstr2b/reconciliation")
def read_gstr2b_reconciliation(
    client_id: str = Query(...),
    *,
    period: Annotated[PeriodMMYYYY, Query(description='MMYYYY e.g. 042025')],
    gstin: Annotated[Optional[str], Query(description="Which registration's reconciliation; omit for the main one (POST-B-091)")] = None,
    current_user: dict = Depends(rbac("gst", "read")),
):
    """What the last reconciliation for this period found, for one registration: each keeps its own (migration 794).

    The reason this exists at all: the reconciliation it replaces ran in the
    browser and threw its answer away on refresh, so reopening the screen next
    month started from zero and nothing on the Purchases tab could say whether
    a bill had been filed by its supplier.
    """
    assert_client_access(current_user, client_id)
    if _USE_MOCK:
        return api_response(True, {"period": period, "record_count": 0,
                                   "by_status": {}, "records": []})
    from core.supabase_client import get_supabase
    return api_response(True, gst_2b_reconciliation_service.read_reconciliation(
        get_supabase(), firm_id=current_user["firm_id"],
        client_id=client_id, period=period, gstin=gstin))


def _ims_sheet(current_user: dict, client_id: str, period: str, gstin: Optional[str]) -> dict:
    """The stored reconciliation for the period and registration, turned into the IMS worksheet (POST-B-092)."""
    from domain.gst import ims_worksheet
    if _USE_MOCK:
        return {**ims_worksheet.worksheet([]), "period": period, "reconciled": False, "gstin": gstin}
    from core.supabase_client import get_supabase
    saved = gst_2b_reconciliation_service.read_reconciliation(
        get_supabase(), firm_id=current_user["firm_id"], client_id=client_id, period=period, gstin=gstin)
    return {**ims_worksheet.worksheet(saved.get("records") or []), "period": period,
            "reconciled": bool(saved.get("reconciled")), "gstin": saved.get("gstin") or gstin,
            "reconciled_at": saved.get("reconciled_at")}


@router.get("/gstr2b/ims-worksheet")
def read_ims_worksheet(
    client_id: str = Query(...),
    *,
    period: Annotated[PeriodMMYYYY, Query(description='MMYYYY e.g. 042025')],
    gstin: Annotated[Optional[str], Query(description="Which registration; omit for the main one (POST-B-091)")] = None,
    current_user: dict = Depends(rbac("gst", "read")),
):
    """For each supplier document in this month's reconciled GSTR-2B, a suggestion for the Invoice Management System on the
    portal (accept, or keep pending) with the reason, read from the reconciliation (POST-B-092). Prepare-only: it writes nothing,
    acts on nothing and never suggests a rejection by itself. `reconciled` false means there is no reconciliation to read yet,
    which is not the same as a month with no supplier documents.
    # CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT
    """
    assert_client_access(current_user, client_id)
    return api_response(True, _ims_sheet(current_user, client_id, period, gstin))


@router.get("/gstr2b/ims-worksheet.csv")
def download_ims_worksheet(
    client_id: str = Query(...),
    *,
    period: Annotated[PeriodMMYYYY, Query(description='MMYYYY e.g. 042025')],
    gstin: Annotated[Optional[str], Query(description="Which registration; omit for the main one (POST-B-091)")] = None,
    current_user: dict = Depends(rbac("gst", "read")),
):
    """The IMS worksheet as a CSV, headed by what it is (POST-B-092). Refused in words when the month has not been reconciled.
    # CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT
    """
    import io

    from fastapi.responses import Response

    from domain.gst import ims_worksheet
    assert_client_access(current_user, client_id)
    sheet = _ims_sheet(current_user, client_id, period, gstin)
    if not sheet["reconciled"]:
        raise HTTPException(status_code=409, detail="This month's GSTR-2B has not been reconciled yet: upload it first, then "
                                                    "download the IMS worksheet.")
    buf = io.StringIO()
    writer = safe_writer(buf)
    writer.writerow([ims_worksheet.WHAT_THIS_IS])
    for row in ims_worksheet.csv_rows(sheet):
        writer.writerow(row)
    return Response(content=buf.getvalue().encode("utf-8-sig"), media_type="text/csv",
                    headers={"Content-Disposition": f'attachment; filename="ims-worksheet-{period}.csv"'})


class GSTR9In(BaseModel):
    client_id: str
    financial_year: FYLabel  # e.g. "2025-26"
    gstin: str
    payload_json: dict = Field(default_factory=dict)
    summary_json: dict = Field(default_factory=dict)
    total_taxable_paise: int = 0
    total_igst_paise: int = 0
    total_cgst_paise: int = 0
    total_sgst_paise: int = 0
    total_tax_paise: int = 0


@router.get("/iff/compute")
def compute_iff(
    client_id: str = Query(...),
    *,
    period: Annotated[PeriodMMYYYY, Query(description='MMYYYY of the CALENDAR MONTH to furnish for')],
    gstin: Optional[str] = Query(None),
    current_user: dict = Depends(rbac("gst", "compute")),
):
    """One month's Invoice Furnishing Facility — CGST Rule 59(2).

    A QRMP filer furnishes GSTR-1 once a quarter, and their customer's input
    tax credit rests on s.16(2)(aa) — the SUPPLIER's furnished invoice as
    communicated in GSTR-2B. So a January invoice reaches the buyer's 2B in
    April unless this facility is used: months 1 and 2 of a quarter, documents
    to a REGISTERED person only, between the 1st and the 13th of the following
    month.

    `period` is a CALENDAR MONTH and is deliberately not widened to the client's
    filing frequency, which every other return endpoint here does. Widening it
    would answer with the quarter — the very thing the facility exists to get
    ahead of.

    `gstin` selects the REGISTRATION (GST-20); omitting it means the primary.

    Optional in the strict sense — nothing is owed if it is not used — so this
    raises no deadline and refuses no return. Writes nothing and transmits
    nothing.
    # CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT
    """
    assert_client_access(current_user, client_id)
    if _USE_MOCK:
        return api_response(True, {"period": period, "available": True,
                                   "payload": {}, "summary": {}, "notes": [],
                                   "not_carried": [], "document_count": 0,
                                   "cap_exceeded": False, "documents": [], "furnished": None})
    from core.supabase_client import get_supabase
    from services import client_gst_registration_service as regs
    from services import gst_iff_service
    db = get_supabase()
    firm_id = current_user.get("firm_id")
    registration = regs.resolve(db, firm_id, client_id, gstin)
    return api_response(True, gst_iff_service.month(db, firm_id, client_id, period, registration.gstin))


@router.get("/cmp08/compute")
def compute_cmp08(
    client_id: str = Query(...),
    *,
    period: Annotated[PeriodMMYYYY, Query(description='MMYYYY of any month in the quarter')],
    gstin: Optional[str] = Query(None),
    interest_paise: int = Query(0, ge=0),
    current_user: dict = Depends(rbac("gst", "compute")),
):
    """FORM GST CMP-08 for one quarter — a COMPOSITION registration's flat-rate
    statement under CGST s.10 (GST-25), never GSTR-1/GSTR-3B.

    `gstin` selects the registration (GST-20); omitting it means the primary —
    the common case for a small composition dealer holding one GSTIN. A
    registration that is not composition, or a GSTIN the client does not hold,
    is refused with a 422 naming which.

    `interest_paise` is the CA's own figure (row 4) — s.50(1) interest on a
    late CMP-08 depends on how late the PAYMENT actually was, which this
    computation has no visibility into; see domain/gst/composition.py.

    The central half of each rate is read off Rule 7 and the State half in Maharashtra alone: `composition_rates_note` on the
    response says which — and this reads and writes nothing but this request.
    # CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT
    """
    assert_client_access(current_user, client_id)
    if _USE_MOCK:
        from domain.gst import composition as cmp
        from domain.gst.late_filing import CMP08_LATE_FEE_NOTE
        return api_response(True, {
            "period": period, "gstin": gstin, "financial_year": None,
            "quarter": None, "category": None, "rate_bps": None,
            "outward_supplies": {"taxable_value_paise": 0, "igst_paise": 0,
                                 "cgst_paise": 0, "sgst_paise": 0,
                                 "cess_paise": 0, "tax_paise": 0},
            "inward_rcm_supplies": {"taxable_value_paise": 0, "igst_paise": 0,
                                    "cgst_paise": 0, "sgst_paise": 0,
                                    "cess_paise": 0, "tax_paise": 0},
            "tax_paid": {"taxable_value_paise": 0, "igst_paise": 0,
                        "cgst_paise": 0, "sgst_paise": 0, "cess_paise": 0,
                        "tax_paise": 0},
            "interest_paise": interest_paise, "gaps": [],
            "composition_rates_verified": cmp.rates_read(gstin),
            "composition_rates_note": cmp.rate_note(gstin),
            "late_fee_note": CMP08_LATE_FEE_NOTE,
        })
    from core.supabase_client import get_supabase
    from services import gst_return_service
    db = get_supabase()
    firm_id = current_user.get("firm_id")
    try:
        return api_response(True, gst_return_service.cmp08_statement(
            db, firm_id, client_id, period, gstin,
            interest_paise=interest_paise))
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e)) from e


@router.get("/gstr8/compute")
def compute_gstr8(
    client_id: str = Query(...),
    *,
    period: Annotated[PeriodMMYYYY, Query(description='MMYYYY')],
    gstin: Optional[str] = Query(None),
    current_user: dict = Depends(rbac("gst", "compute")),
):
    """FORM GSTR-8 for one month — a s.52 e-commerce operator's TCS statement
    (GST-25), built from the seller-supply rows recorded under
    `/api/ecommerce-operator/supplies`, never from this client's own books.

    `gstin` selects the registration (GST-20); omitting it means the primary.
    A registration that is not a TCS_COLLECTOR, or a GSTIN the client does not
    hold, is refused with a 422 naming which.

    This CHECKS the CA-entered IGST/CGST/SGST split against the statutory
    rate band rather than deriving it — see `domain/gst/gstr8.py` for why.
    The State half of the rate is read in Maharashtra alone: `gstr8_rates_note` on the response says which. It reads and
    writes nothing but this request.
    # CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT
    """
    assert_client_access(current_user, client_id)
    if _USE_MOCK:
        from domain.gst import gstr8
        return api_response(True, {
            "period": period, "period_window": None, "gstin": gstin,
            "registration_type": None, "financial_year": None,
            "pos_required": False, "rate_band_bps": [50, 100],
            "total_net_liable_paise": 0, "total_igst_paise": 0,
            "total_cgst_paise": 0, "total_sgst_paise": 0,
            "total_unregistered_net_paise": 0, "supplier_count": 0,
            "unregistered_supplier_count": 0, "findings": [],
            "supplies": [], "unregistered_supplies": [],
            "gstr8_rates_verified": gstr8.rates_read(gstin),
            "gstr8_rates_note": gstr8.rate_note(gstin),
        })
    from core.supabase_client import get_supabase
    from services import gst_return_service
    db = get_supabase()
    firm_id = current_user.get("firm_id")
    try:
        return api_response(True, gst_return_service.gstr8_statement(
            db, firm_id, client_id, period, gstin))
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e)) from e


@router.get("/gstr4-annual/compute")
def compute_gstr4_annual(
    client_id: str = Query(...),
    # `Annotated[...]`, NOT `FYLabel = Query(...)` — see compute_gstr9's own
    # comment; FastAPI discards the validator silently in the other form.
    *,
    financial_year: Annotated[FYLabel, Query(...)],
    gstin: Optional[str] = Query(None),
    current_user: dict = Depends(rbac("gst", "compute")),
):
    """FORM GSTR-4 Annual for one financial year — a COMPOSITION
    registration's annual return under CGST s.39(2)/Rule 62(1)(ii) (GST-25), built
    from Tables 4A-4D recorded under `/api/gstr4-annual/*` plus Table 5,
    which is four already-computed CMP-08 statements summed.

    `gstin` selects the registration (GST-20); omitting it means the
    primary. A registration that is not COMPOSITION, or a GSTIN the client
    does not hold, is refused with a 422 naming which.

    Reads and writes nothing but this request.
    # CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT
    """
    assert_client_access(current_user, client_id)
    if _USE_MOCK:
        return api_response(True, {
            "financial_year": financial_year, "gstin": gstin,
            "registration_type": None,
            "b2b_supplies": [], "b2b_rc_supplies": [], "urp_supplies": [],
            "import_of_services": [],
            "b2b_total_taxable_paise": 0, "liability_taxable_paise": 0,
            "liability_tax_paise": 0, "findings": [],
            "table_5": {"outward_taxable_paise": 0, "outward_tax_paise": 0,
                       "inward_rcm_taxable_paise": 0, "inward_rcm_tax_paise": 0,
                       "tax_paid_paise": 0, "interest_paise": 0, "gaps": []},
            "gaps": [], "gstr4_annual_verified": False,
        })
    from core.supabase_client import get_supabase
    from services import gstr4_annual_service
    db = get_supabase()
    firm_id = current_user.get("firm_id")
    try:
        return api_response(True, gstr4_annual_service.gstr4_annual_statement(
            db, firm_id, client_id, financial_year, gstin))
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e)) from e


@router.get("/gstr9/compute")
def compute_gstr9(
    client_id: str = Query(...),
    # `Annotated[...]`, NOT `FYLabel = Query(...)`: FastAPI builds the field
    # from `Query()` in the default position and DISCARDS the Annotated
    # metadata carrying the validator, silently (CLAUDE.md). `2026-28` would
    # then reach `gstr9_fy_periods` and mean 2026-27.
    *,
    financial_year: Annotated[FYLabel, Query(...)],
    gstin: Optional[str] = Query(None),
    current_user: dict = Depends(rbac("gst", "compute")),
):
    """The annual return's working, consolidated from the year's own returns.

    CGST Act s.44 with Rule 80(1): the annual return consolidates the financial
    year's GSTR-1 and GSTR-3B, and the portal opens FORM GSTR-9 once every one
    of them is furnished. So this reads twenty-four header rows and their stored
    payloads — never a year of transactions — and says which months are
    outstanding rather than presenting eleven months as twelve.

    `gstin` selects the REGISTRATION (GST-20): a client may hold several, each
    files its own annual return, and omitting it means the primary.

    The CA's own figures for the rows the monthly returns do not carry
    (POST-A-630) are the year's GSTR-9 draft's, if it holds any; POST
    /gstr9/working takes them typed.

    Writes nothing and transmits nothing.
    # CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT
    """
    assert_client_access(current_user, client_id)
    return _gstr9_working(current_user, client_id, financial_year, gstin, None)


def _gstr9_working(current_user: dict, client_id: str, financial_year: str, gstin: Optional[str],
                   sent: Optional[dict]) -> dict:
    """The year's working, built with the figures sent or, none sent, the year's draft's own (POST-A-630), saying which."""
    from services import gstr9_service
    if _USE_MOCK:
        return api_response(True, {"financial_year": financial_year, "tables": {}, "hsn": [], "months": [],
                                   "gaps": [], "is_complete": False, "figures": {}, "figures_from": "none",
                                   "figure_rows": gstr9_service.figure_rows(financial_year)})
    from core.supabase_client import get_supabase
    from services import client_gst_registration_service as regs
    from services import late_credit_service
    db = get_supabase()
    firm_id = current_user.get("firm_id")
    registration = regs.resolve(db, firm_id, client_id, gstin)
    if sent is not None:
        figures, source = sent, "sent"
    else:
        figures = gstr9_service.saved_figures(db, firm_id, client_id, financial_year, registration.gstin)
        source = "saved draft" if figures else "none"
    working = gstr9_service.build(db, firm_id, client_id, financial_year=financial_year,
                                  gstin=registration.gstin, inputs=gstr9_service.inputs_from(figures))
    books_say = late_credit_service.beside_the_figures(db, firm_id, client_id, financial_year, registration.gstin)
    return api_response(True, {**working, "figures": figures or {}, "figures_from": source,
                               "figure_rows": gstr9_service.figure_rows(financial_year, working, figures, books_say)})


class GSTR9WorkingIn(BaseModel):
    client_id: str
    financial_year: FYLabel
    gstin: Optional[str] = None
    figures: Optional[GSTR9FiguresIn] = None


@router.post("/gstr9/working")
def compute_gstr9_with_figures(
    data: GSTR9WorkingIn,
    current_user: dict = Depends(rbac("gst", "compute")),
):
    """The annual return's working with the CA's own figures for the rows the monthly returns do not carry (POST-A-630).

    The same working as GET /gstr9/compute (CGST Act s.44 with Rule 80(1); the form of Notification 13/2025-Central Tax from FY
    2024-25), built with Table 6B's split into inputs, capital goods and input services, 8C, and from FY 2024-25 6A1 and 8H1,
    each by tax head. Figures sent are used; none sent, the year's GSTR-9 draft's own are, if it holds any; and `figures_from`
    says which. A figure not stated stays a named gap, never a nil. Writes nothing and transmits nothing: it is a POST only
    because the figures travel in the body.
    # CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT
    """
    assert_client_access(current_user, data.client_id)
    return _gstr9_working(current_user, data.client_id, data.financial_year, data.gstin,
                          data.figures.stored() if data.figures is not None else None)


@router.get("/gstr9c/compute")
def compute_gstr9c(
    client_id: str = Query(...),
    *,
    financial_year: Annotated[FYLabel, Query(...)],
    gstin: Optional[str] = Query(None),
    current_user: dict = Depends(rbac("gst", "compute")),
):
    """FORM GSTR-9C for one financial year — the audited-books reconciliation
    a registered person above the notified turnover files alongside GSTR-9
    (CGST s.44, Rule 80(3), GST-25). Built from the CA-recorded reconciling
    figures under `/api/gstr9c/*` plus the already-built GSTR-9 for the same
    registration and year.

    `gstin` selects the registration (GST-20); omitting it means the primary.

    `threshold_table` and `self_certification_from_fy` on the response are
    REFERENCE ONLY — see domain/gst/gstr9c.py — this endpoint never places a
    client in a band or decides whether the form is required.

    Reads and writes nothing but this request.
    # CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT
    """
    assert_client_access(current_user, client_id)
    if _USE_MOCK:
        return api_response(True, {
            "financial_year": financial_year, "gstin": gstin,
            "registration_type": None, "reconciliation_id": None, "act_name": None,
            "table5": {"audited_turnover_paise": None, "adjustments_total_paise": None,
                      "turnover_after_adjustments_paise": None, "worked_paise": None,
                      "declared_turnover_paise": 0, "unreconciled_paise": None,
                      "reasons": []},
            "table7": {"taxable_turnover_after_adjustments_paise": None, "worked_paise": None,
                      "declared_taxable_turnover_paise": 0, "unreconciled_paise": None,
                      "reasons": []},
            "table9": {"lines": [], "total_payable_paise": {}, "declared": {},
                      "declared_tax_paid_paise": 0},
            "table11": {"lines": [], "total_paise": {}},
            "table12": {"itc_per_audited_fs_paise": None,
                       "booked_earlier_claimed_this_fy_paise": None,
                       "booked_this_fy_claimed_later_fy_paise": None,
                       "audited_adjusted_paise": None, "itc_claim_paise": 0,
                       "itc_claim_alternate_paise": 0, "unreconciled_paise": None,
                       "reasons": []},
            "table14": {"lines": [], "total_value_paise": 0, "total_itc_paise": 0,
                       "total_eligible_itc_availed_paise": 0, "itc_claim_paise": 0,
                       "unreconciled_paise": 0},
            "table16": {"tax_igst_paise": None, "tax_cgst_paise": None,
                       "tax_sgst_paise": None, "tax_cess_paise": None,
                       "interest_paise": None, "penalty_paise": None, "reasons": []},
            "part_v": {"lines": [], "total_paise": {}},
            "gaps": [], "threshold_table": [], "self_certification_from_fy": "2020-21",
            "gstr9c_verified": False,
        })
    from core.supabase_client import get_supabase
    from services import gstr9c_service
    db = get_supabase()
    firm_id = current_user.get("firm_id")
    try:
        return api_response(True, gstr9c_service.gstr9c_statement(
            db, firm_id, client_id, financial_year, gstin))
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e)) from e


@router.post("/gstr9")
def save_gstr9(
    data: GSTR9In,
    current_user: dict = Depends(rbac("gst", "compute")),
):
    """
    Save GSTR-9 annual return draft.
    CGST Act §44: Annual return to be filed by 31st December following FY end.
    All amounts in integer paise.
    """
    try:
        firm_id   = current_user.get("firm_id")
        client_id = data.client_id
        # task #231 audit finding: the existing "F4 fix" below only scoped
        # the update-if-exists lookup by firm_id — it stopped a cross-firm
        # OVERWRITE of an existing draft, but a first-time save for another
        # firm's client_id still inserted unchecked. Close that too.
        assert_client_access(current_user, client_id)
        fy        = data.financial_year  # e.g. "2025-26"
        gstin     = data.gstin.strip().upper()
        err = validate_gstin(gstin)
        if err:
            raise HTTPException(status_code=422, detail=err)

        # CGST Act §44 — GSTR-9 is annual; use April 1 of the FY for period validation
        fy_start_year = int(fy.split("-")[0]) if fy else ist_today().year
        period_validation_service.validate_posting_date(firm_id or "", f"{fy_start_year}-04-01")

        payload = {
            "firm_id":              firm_id,
            "client_id":            client_id,
            "financial_year":       fy,
            "period":               f"FY{fy}",
            "return_type":          "gstr9",
            "gstin":                gstin,
            "status":               "draft",
            "payload_json":         data.payload_json,
            "summary_json":         data.summary_json,
            "total_taxable_paise":  data.total_taxable_paise,
            "total_igst_paise":     data.total_igst_paise,
            "total_cgst_paise":     data.total_cgst_paise,
            "total_sgst_paise":     data.total_sgst_paise,
            "total_tax_paise":      data.total_tax_paise,
            "created_at":           datetime.utcnow().isoformat(),
        }

        if _USE_MOCK:
            rec = {**payload, "id": str(uuid.uuid4())}
            _MOCK_GSTR1[rec["id"]] = rec  # reuse same mock store
            return api_response(True, rec)

        db = _return_writer()
        # CGST Act §44: GSTR-9 unique per client, registration and FY. F4 fix: also scope by
        # firm_id -- without it, a firm that merely knew/guessed another
        # firm's client_id could overwrite that firm's existing annual return
        # draft via this same "update if exists" path.
        # And by the registration (POST-A-756): each GSTIN files its own annual return, so a second registration's save must not
        # replace the first's draft.
        existing = (db.table("gstr1_returns").select("id, status").eq("client_id", client_id)
                    .eq("financial_year", fy).eq("return_type", "gstr9").eq("gstin", gstin)
                    .eq("firm_id", firm_id).limit(1).execute())
        if existing.data:
            # A filed annual return is not rewritten (CGST §44): the save below writes `draft` over whatever the
            # row held, so a submitted GSTR-9 came back as an unfiled draft with its ARN still on the row.
            prior = existing.data[0]
            if prior.get("status") == "submitted":
                raise HTTPException(
                    status_code=422,
                    detail=f"GSTR-9 for {fy} has already been filed and cannot be changed.")
            refusal = _approval_needed_to_change(current_user, prior)
            if refusal:
                raise HTTPException(status_code=403, detail=refusal)
            # New figures are not the ones that were approved.
            payload["ca_approved_by"] = None
            payload["ca_approved_at"] = None
            # Update existing draft
            upd = db.table("gstr1_returns").update(payload).eq("id", existing.data[0]["id"]).execute()
            rec = upd.data[0] if upd.data else {**payload, "id": existing.data[0]["id"]}
        else:
            ins = db.table("gstr1_returns").insert(payload).execute()
            rec = ins.data[0] if ins.data else payload

        log_event(
            firm_id or "", "gstr9_return", rec.get("id", ""),
            "create", actor_id=current_user.get("auth_user_id"),
            actor_email=current_user.get("email"), new_data=rec,
        )
        timeline_service.log(
            client_id, "gst", "GSTR-9 Draft Saved",
            f"Annual return draft for FY {fy} saved",
            "info", firm_id=firm_id or "",
            entity_type="gstr9_return", entity_id=rec.get("id", ""),
            actor_id=current_user.get("auth_user_id"),
        )
        return api_response(True, rec)
    except HTTPException:
        raise
    except Exception as e:
        _logger.error("save_gstr9: %s", e)
        raise HTTPException(status_code=500, detail="Unable to complete GST operation. Please try again.") from e


class GSTR9HeadsIn(BaseModel):
    """One of the CA's annual figures, by tax head, in paise (POST-A-630)."""
    igst_paise: int = Field(0, ge=0, le=10**15)
    cgst_paise: int = Field(0, ge=0, le=10**15)
    sgst_paise: int = Field(0, ge=0, le=10**15)
    cess_paise: int = Field(0, ge=0, le=10**15)


class GSTR9DemandHeadsIn(GSTR9HeadsIn):
    """A confirmed demand, which can carry interest, penalty and late fee beside the tax (FORM GSTR-9 Table 15E to 15G)."""
    interest_paise: int = Field(0, ge=0, le=10**15)
    penalty_paise: int = Field(0, ge=0, le=10**15)
    late_fee_paise: int = Field(0, ge=0, le=10**15)


class GSTR9FiguresIn(BaseModel):
    """The figures the year's monthly returns do not carry (POST-A-630). A figure left out is not stated, never nil."""
    itc_inputs: Optional[GSTR9HeadsIn] = None
    itc_capital_goods: Optional[GSTR9HeadsIn] = None
    itc_input_services: Optional[GSTR9HeadsIn] = None
    itc_availed_next_fy: Optional[GSTR9HeadsIn] = None
    itc_of_preceding_fy: Optional[GSTR9HeadsIn] = None
    igst_imports_availed_next_fy: Optional[GSTR9HeadsIn] = None
    rcm_unregistered_inputs: Optional[GSTR9HeadsIn] = None
    rcm_unregistered_capital_goods: Optional[GSTR9HeadsIn] = None
    rcm_unregistered_input_services: Optional[GSTR9HeadsIn] = None
    rcm_registered_inputs: Optional[GSTR9HeadsIn] = None
    rcm_registered_capital_goods: Optional[GSTR9HeadsIn] = None
    rcm_registered_input_services: Optional[GSTR9HeadsIn] = None
    late_fee_paid: Optional[GSTR9HeadsIn] = None
    itc_reversed_next_fy: Optional[GSTR9HeadsIn] = None
    itc_of_year_availed_next_fy: Optional[GSTR9HeadsIn] = None
    differential_tax_paid: Optional[GSTR9HeadsIn] = None
    # Table 15 (POST-B-098).
    refund_claimed: Optional[GSTR9HeadsIn] = None
    refund_sanctioned: Optional[GSTR9HeadsIn] = None
    refund_rejected: Optional[GSTR9HeadsIn] = None
    refund_pending: Optional[GSTR9HeadsIn] = None
    demand_confirmed: Optional[GSTR9DemandHeadsIn] = None
    demand_paid: Optional[GSTR9DemandHeadsIn] = None
    demand_pending: Optional[GSTR9DemandHeadsIn] = None

    def stored(self) -> dict:
        return {k: v.model_dump() for k, v in self if v is not None}


class GSTR9FromWorkingIn(BaseModel):
    client_id: str
    financial_year: FYLabel
    gstin: Optional[str] = None
    #: The CA's annual figures (POST-A-630). Sent, they are built into the draft and kept on it; left out, the year's draft's own
    #: figures are used, if it holds any.
    figures: Optional[GSTR9FiguresIn] = None


#: The row of the working the draft's headline figures are read from: GSTR-9 Table 4N, "Supplies and advances on which tax is to be
#: paid (H + M above)", the year's taxable outward supplies and the tax on them, as the notified form names it.
GSTR9_HEADLINE_ROW = "4N"


@router.post("/gstr9/save-working")
def save_gstr9_working(
    data: GSTR9FromWorkingIn,
    current_user: dict = Depends(rbac("gst", "compute")),
):
    """Save the year's annual return working as its draft, built HERE from the year's own returns (CGST Act s.44 with Rule 80(1)).

    The draft is never figures a screen sends: the server builds the working (`gstr9_service.build`, the same one the working tab
    shows) and stores it, with the headline figures read off Table 4N. It is refused, in words naming the months, while any month of
    the year lacks a furnished GSTR-1 or GSTR-3B, because the portal opens GSTR-9 only once every one is furnished and eleven months
    saved as twelve would be a wrong return. Saving again replaces an unfiled draft, as `save_gstr9` does, and a filed one is not
    rewritten. Nothing is transmitted.
    # CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT
    """
    assert_client_access(current_user, data.client_id)
    if _USE_MOCK:
        raise HTTPException(status_code=503, detail="The annual return is built from the database; mock mode holds none.")
    from core.supabase_client import get_supabase
    from services import client_gst_registration_service as regs
    from services import gstr9_service
    db = get_supabase()
    firm_id = current_user.get("firm_id")
    registration = regs.resolve(db, firm_id, data.client_id, data.gstin)
    figures = data.figures.stored() if data.figures is not None else gstr9_service.saved_figures(
        db, firm_id, data.client_id, data.financial_year, registration.gstin)
    working = gstr9_service.build(db, firm_id, data.client_id, financial_year=data.financial_year, gstin=registration.gstin,
                                  inputs=gstr9_service.inputs_from(figures))
    if not working.get("is_complete"):
        # The months outstanding, in the builder's own words for each return.
        import re as _re
        said = " ".join(str(g) for g in (working.get("gaps") or []))
        outstanding = " ".join(_re.findall(r"GSTR-(?:1|3B) outstanding: [^.]*\.", said))
        raise HTTPException(status_code=422, detail=(
            f"The GSTR-9 for {data.financial_year} cannot be saved yet: the portal opens it only once every month's GSTR-1 and "
            f"GSTR-3B are furnished. {outstanding}".strip()))
    headline = next((r for r in (working.get("tables") or {}).get("4", []) if r.get("code") == GSTR9_HEADLINE_ROW), None) or {}
    igst, cgst, sgst, cess = (int(headline.get(k) or 0) for k in ("igst_paise", "cgst_paise", "sgst_paise", "cess_paise"))
    return save_gstr9(GSTR9In(
        client_id=data.client_id, financial_year=data.financial_year, gstin=registration.gstin,
        payload_json={"tables": working.get("tables"), "hsn": working.get("hsn"), "hsn_inward": working.get("hsn_inward"), "months": working.get("months")},
        summary_json={"headline_row": GSTR9_HEADLINE_ROW, "gaps": working.get("gaps") or [], "source": working.get("source"),
                      # The CA's annual figures the draft was built with (POST-A-630), read back by the working on the next visit.
                      "ca_figures": figures or {}},
        total_taxable_paise=int(headline.get("txval_paise") or 0), total_igst_paise=igst, total_cgst_paise=cgst,
        total_sgst_paise=sgst, total_tax_paise=igst + cgst + sgst + cess), current_user)


@router.get("/gstr9")
def get_gstr9(
    client_id: str = Query(...),
    *,
    financial_year: Annotated[FYLabel, Query(description="FY string e.g. '2025-26'")],
    gstin: Annotated[Optional[str], Query(description="Which registration's annual return; omit for the main one (POST-A-756)")] = None,
    current_user: dict = Depends(rbac("gst", "read")),
):
    """
    Retrieve saved GSTR-9 draft for a client, a registration and a financial year.
    CGST Act §44: Annual return filed by 31st December following FY end, by each
    registered person, so each GSTIN has its own (migration 390 keys the store on
    it). With no GSTIN named, a client with drafts for several registrations is
    answered with the main registration's (POST-A-756).
    """
    assert_client_access(current_user, client_id)
    wanted = gstin.strip().upper() if gstin else None
    try:
        if _USE_MOCK:
            rec = next(
                (v for v in _MOCK_GSTR1.values()
                 if v.get("client_id") == client_id
                 and v.get("financial_year") == financial_year
                 and v.get("return_type") == "gstr9"
                 and (wanted is None or v.get("gstin") == wanted)),
                None,
            )
            return api_response(True, rec)

        from core.supabase_client import get_supabase
        db = get_supabase()
        # F4 fix: scope by firm_id too -- otherwise any firm that knew/guessed
        # another firm's client_id could read that firm's annual return draft.
        query = (
            db.table("gstr1_returns")
            .select("*")
            .eq("client_id", client_id)
            .eq("financial_year", financial_year)
            .eq("return_type", "gstr9")
            .eq("firm_id", current_user.get("firm_id"))
        )
        if wanted:
            query = query.eq("gstin", wanted)
        rows = query.limit(50).execute().data or []
        if not wanted and len(rows) > 1:
            from services import client_gst_registration_service as regs
            main = regs.resolve(db, current_user.get("firm_id"), client_id, None).gstin
            rows = [r for r in rows if r.get("gstin") == main]
        return api_response(True, rows[0] if rows else None)
    except HTTPException:
        raise
    except Exception as e:
        _logger.error("get_gstr9: %s", e)
        raise HTTPException(status_code=500, detail="Unable to complete GST operation. Please try again.") from e


# `GET /gstr2b/{upload_id}` (read one GSTR-2B upload) was deleted on 21-11-2026 (POST-A-547): no screen opened it. The reconciliation a CA
# reads is `GET /gstr2b/reconciliation`, kept per client and period; an upload answers with its own result when it is made.


@router.get("/gstr1/amendments")
def gstr1_outstanding_amendments(
    client_id: str = Query(..., description="Client whose filed periods to check"),
    *,
    period: Annotated[PeriodMMYYYY, Query(description='MMYYYY of the return being prepared')],
    gstin: Annotated[Optional[str], Query(description="Which registration's return; omit for the main one (POST-B-091)")] = None,
    current_user: dict = Depends(rbac("gst", "read")),
):
    """What this period's GSTR-1 must carry from earlier periods already filed, for one registration (each files its own).

    CGST Act §37: a filed GSTR-1 cannot be revised, so a correction to it is
    declared in a LATER return's amendment tables — 9A for invoices, 9C for
    credit and debit notes, 10 for B2C-others. Every amended entry names the
    original document (or, for B2C-others, the original month) so GSTN knows
    which entry it supersedes.

    Two things here are deliberately NOT amendments. An invoice raised after its
    period was filed was never declared, so there is nothing to supersede — it
    belongs in this period's ordinary table, and it is listed separately because
    the date-range read would otherwise miss it entirely. A document cancelled
    after filing has no single right answer (amend to nil, or raise a credit
    note) and is surfaced for the CA rather than resolved.

    The 30 November window (§37(3), Finance Act 2022) is not applied here —
    dropping an out-of-time amendment silently would hide exactly what the CA
    most needs to see.

    # CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT. This proposes; nothing reaches a
    # return until the CA confirms it.
    """
    assert_client_access(current_user, client_id)
    if _USE_MOCK:
        return api_response(True, {
            "period": period, "source_periods": [], "proposals": [], "sections": {},
            "carry_forward": [], "needs_decision": [],
            "counts": {"amendments": 0, "carry_forward": 0, "needs_decision": 0,
                       "source_periods": 0},
            "ca_review_required": True,
        })
    from core.supabase_client import get_supabase
    from services.gst_amendment_service import outstanding_amendments
    return api_response(True, outstanding_amendments(
        get_supabase(), current_user["firm_id"], client_id, period, gstin=gstin))


@router.get("/gstr1/exceptions")
def gstr1_exception_report(
    client_id: str = Query(..., description="Client whose filed period to check"),
    *,
    period: Annotated[PeriodMMYYYY, Query(description='MMYYYY, e.g. 062025')],
    gstin: Optional[str] = Query(
        None, description="Which registration — omit for the primary (GST-04)"),
    current_user: dict = Depends(rbac("gst", "read")),
):
    """What the books say now, against what the GSTR-1 actually said.

    A filed GSTR-1 can never be revised (CGST Act §37). If an invoice in a filed
    period is edited, raised late or cancelled, the books move and the return
    cannot — and nothing connected the two until this. Each finding names the
    amendment table the correction has to be declared in: 9A for an invoice, 9C
    for a credit or debit note, 10 for B2C-others.

    B2C-others is compared as totals rather than per invoice because that is all
    GSTR-1 declares for it — no invoice number appears in table 7, and amendment
    table 10 corrects it at the same aggregate grain.

    # CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT. This reports drift; it drafts no
    # amendment, touches no invoice and alters no return.
    """
    assert_client_access(current_user, client_id)
    if _USE_MOCK:
        return api_response(True, {
            "status": "not_filed", "period": period,
            "message": "This period's GSTR-1 has not been filed, so there is nothing "
                       "to compare the books against.",
        })
    from core.supabase_client import get_supabase
    from services.gst_exception_service import gstr1_exceptions
    return api_response(True, gstr1_exceptions(
        get_supabase(), current_user["firm_id"], client_id, period, gstin))


class ITCReversalIn(BaseModel):
    client_id: str
    journal_entry_id: str
    period: PeriodMMYYYY = Field(..., description="MMYYYY of the GSTR-3B this is declared in")
    reason_code: str = Field(..., description="rule_37 | rule_37a | section_16_2b | section_16_2c | other")
    igst_paise: int = Field(default=0, ge=0)
    cgst_paise: int = Field(default=0, ge=0)
    sgst_paise: int = Field(default=0, ge=0)
    cess_paise: int = Field(default=0, ge=0)
    purchase_bill_id: Optional[str] = None
    notes: Optional[str] = None


class ITCReclaimIn(BaseModel):
    client_id: str
    journal_entry_id: str
    period: PeriodMMYYYY
    reverses_id: str
    igst_paise: int = Field(default=0, ge=0)
    cgst_paise: int = Field(default=0, ge=0)
    sgst_paise: int = Field(default=0, ge=0)
    cess_paise: int = Field(default=0, ge=0)
    notes: Optional[str] = None


@router.get("/itc/paid-without-credit")
def itc_paid_without_credit(
    client_id: str = Query(...), *, financial_year: Annotated[FYLabel, Query(description="The year the money was paid in, e.g. 2026-27")],
    current_user: dict = Depends(rbac("gst", "read")),
):
    """Suppliers paid in the year whose GST the client's GSTR-2B does not give back as credit (POST-B-231). Read-only: it changes no credit and no payment.

    WHO WAS PAID AND WHEN IS THE BOOKS' OWN FACT, so the books' pair is asked too: a member whose access to them is switched off is told so."""
    assert_client_access(current_user, client_id)
    if not can_user(current_user, "accounting", "read"):
        raise HTTPException(status_code=403, detail=f"This report shows what suppliers were paid. {refused_sentence('accounting', 'read')}")
    if _USE_MOCK:
        from domain.gst import paid_without_credit as rule
        return api_response(True, rule.report([], financial_year=financial_year, unpaid={"count": 0, "credit_paise": 0}, not_compared=[], unexamined=0))
    from core.supabase_client import get_supabase
    from services import paid_without_credit_service
    return api_response(True, paid_without_credit_service.for_year(get_supabase(), current_user["firm_id"], client_id, financial_year, as_of=ist_today()))


@router.get("/itc/time-bar")
def itc_time_bar(
    client_id: str = Query(...),
    current_user: dict = Depends(rbac("gst", "read")),
):
    """Credit not yet claimed, each row with the date it lapses — CGST §16(4)
    (gst-15). Nearest lapse first.

    # CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT. Read-only: nothing is claimed,
    # posted or sent to a portal.

    `domain/gst/itc_time_bar` is the rule and `correction_window` is the one
    place that knows the date (30 November following the invoice's financial
    year, or the GSTR-9 date from the books if earlier). The rows are the bills
    the per-document §16(2)(aa) pass WITHHOLDS and the 2B documents the books
    have no bill for; the answer also lists the months with no reconciliation at
    all, and counts, without dating them, the bills the portal itself blocked.
    "Today" is the Indian date.
    """
    assert_client_access(current_user, client_id)
    if _USE_MOCK:
        return api_response(True, {
            "items": [], "periods_not_reconciled": [], "by_financial_year": [],
            "notes": ["Running without a database: no bill or GSTR-2B was read."],
            "totals": {"credit_at_risk_paise": 0, "open_paise": 0,
                       "closing_soon_paise": 0, "lapsed_paise": 0},
        })
    from core.supabase_client import get_supabase
    from services import itc_time_bar_service
    try:
        return api_response(True, itc_time_bar_service.radar(
            get_supabase(), firm_id=current_user["firm_id"],
            client_id=client_id, as_of=ist_today()))
    except HTTPException:
        raise
    except Exception as exc:
        _logger.exception("itc time bar failed for %s", client_id)
        raise HTTPException(status_code=500, detail="Unable to complete GST operation. Please try again.") from exc


@router.get("/itc/register")
def itc_register_for_period(
    client_id: str = Query(...),
    *,
    period: Annotated[PeriodMMYYYY, Query(description='MMYYYY')],
    current_user: dict = Depends(rbac("gst", "read")),
):
    """What this period's GSTR-3B declares in Table 4(B)(2) and Table 4(D)(1)."""
    assert_client_access(current_user, client_id)
    if _USE_MOCK:
        return api_response(True, {
            "period": period, "reversals": [], "reclaims": [],
            "reversal_totals": {}, "reclaim_totals": {}, "ca_review_required": True})
    from core.supabase_client import get_supabase
    from services.itc_register_service import for_period
    return api_response(True, for_period(
        get_supabase(), current_user["firm_id"], client_id, period))


@router.post("/itc/register/reversal")
@audited("itc_reversal", "create")
def itc_register_reversal(
    body: ITCReversalIn,
    current_user: dict = Depends(rbac("gst", "compute")),
):
    """Classify an already-posted journal as a Table 4(B)(2) reversal.

    This does NOT post anything. Giving credit back is a real movement and it
    goes through the one posting kernel like every other entry — the CA raises
    the journal, and this says what it was, so the return can declare it.
    Registering a row that claims more than its journal actually moved is
    refused: a return figure the ledger cannot support is the failure this
    exists to prevent.

    # CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT.
    """
    assert_client_access(current_user, body.client_id)
    from core.supabase_client import get_supabase
    from services.itc_register_service import ITCRegisterError, record_reversal
    try:
        return api_response(True, record_reversal(
            get_supabase(), current_user["firm_id"], body.client_id,
            journal_entry_id=body.journal_entry_id, period=body.period,
            reason_code=body.reason_code,
            amounts=body.model_dump(),
            purchase_bill_id=body.purchase_bill_id, notes=body.notes,
            actor_id=current_user.get("id")))
    except ITCRegisterError as e:
        raise HTTPException(status_code=422, detail=str(e)) from e


@router.post("/itc/register/reclaim")
@audited("itc_reversal", "reclaim")
def itc_register_reclaim(
    body: ITCReclaimIn,
    current_user: dict = Depends(rbac("gst", "compute")),
):
    """Classify an already-posted journal as a Table 4(D)(1) reclaim.

    Refused if it would reclaim more than the reversal it names still has
    outstanding — credit can only come back once.

    # CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT.
    """
    assert_client_access(current_user, body.client_id)
    from core.supabase_client import get_supabase
    from services.itc_register_service import ITCRegisterError, record_reclaim
    try:
        return api_response(True, record_reclaim(
            get_supabase(), current_user["firm_id"], body.client_id,
            journal_entry_id=body.journal_entry_id, period=body.period,
            reverses_id=body.reverses_id, amounts=body.model_dump(),
            notes=body.notes, actor_id=current_user.get("id")))
    except ITCRegisterError as e:
        raise HTTPException(status_code=422, detail=str(e)) from e


@router.get("/gstr1/advances")
def gstr1_advances(
    client_id: str = Query(..., description="Client whose receipts to check"),
    *,
    period: Annotated[PeriodMMYYYY, Query(description='MMYYYY of the return being prepared')],
    current_user: dict = Depends(rbac("gst", "read")),
):
    """Advances received against no invoice — GSTR-1 Table 11.

    The LIST of receipts still unadjusted at the period end, so a CA preparing
    the return can see what is sitting there. The declared Table 11A/11B rows
    are a different question and a different function
    (`gst_advance_service.table_11_sections`, merged into the GSTR-1 payload
    and paid by GSTR-3B Table 3.1(a)); this endpoint reads no rate at all.

    Whether Table 11 applies is a fact about the client's business: CGST Act
    §13(2) makes an advance for SERVICES taxable on receipt, and Notification
    66/2017-Central Tax removed the charge for GOODS, where the liability
    arises at the invoice instead. So the payload's `table_11_computed`
    carries the client's own setting rather than a constant — an empty Table
    11 means "no advances" for one client and "not switched on" for another.

    # CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT. This reports; it writes nothing
    # and files nothing.
    """
    assert_client_access(current_user, client_id)
    if _USE_MOCK:
        # Mock mode has no clients table to read the flag from, so the honest
        # answer is the off one — not a leftover of the constant this field
        # used to be on the real path.
        return api_response(True, {
            "period": period, "unadjusted_advances": [], "count": 0,
            "total_unadjusted_paise": 0, "table_11_computed": False,
            "ca_review_required": True,
        })
    from core.supabase_client import get_supabase
    from services.gst_advance_service import advances_report
    return api_response(True, advances_report(
        get_supabase(), current_user["firm_id"], client_id, period))


@router.get("/itc/rule-43")
def rule43_capital_goods(
    client_id: str = Query(..., description="Client whose capital-goods register to apportion"),
    *,
    period: Annotated[PeriodMMYYYY, Query(description='MMYYYY of the tax period')],
    exempt_turnover_paise: Optional[int] = Query(
        None, description="E, where the proviso to Rule 43(1)(g) applies — the "
                          "LAST period for which turnover is available. Send "
                          "both or neither."),
    total_turnover_paise: Optional[int] = Query(
        None, description="F, the same period as exempt_turnover_paise."),
    current_user: dict = Depends(rbac("gst", "read")),
):
    """One-sixtieth of the credit on common capital goods, apportioned by exempt turnover.

    CGST Rule 43. A registered person making both taxable and exempt supplies
    cannot keep the whole input tax credit on a machine used for both, so the
    rule spreads that credit over SIXTY tax periods and adds the exempt share
    of each instalment back to output tax:

        A   the credit taken on one common capital good        43(1)(c)
        Tm  a period's share of it, A ÷ 60                     43(1)(e)
        Tr  Σ Tm over goods whose useful life REMAINS          43(1)(f)
        Te  (E ÷ F) × Tr, added to output tax                  43(1)(g)/(h)

    computed per head, because 43(2) says to. E is the aggregate value of
    exempt supplies (§2(47) with §2(78), so nil-rated, exempt and non-GST
    together, and NOT zero-rated); F is the total turnover in the State
    (§2(112)). Both are read off the same posted documents that build GSTR-3B
    Table 3.1, so this working and the return cannot disagree.

    AN ASSET NOBODY HAS CLASSIFIED IS LEFT OUT AND NAMED. `rule_43_use`
    (migration 372) is the CA's own determination of which of 43(1)(a), (b) or
    (c) the asset falls in, and guessing is unsafe in both directions —
    assuming common reverses credit §16(1) gives, assuming exclusively taxable
    leaves Te unpaid with 43(1)(h) interest running on it.

    `exempt_turnover_paise` / `total_turnover_paise` exist for the proviso to
    43(1)(g): where a period's turnover is nil or unavailable, E and F come
    from the last period for which they are. Those are a different period's
    figures, so they are never substituted automatically — the working refuses
    and says so, and a CA who has looked them up passes them here.

    # CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT. This computes a working. It
    # posts no journal, writes no register row and files nothing: Te reaches
    # Table 4(B)(1) only when the CA raises the reversal journal and registers
    # it with ground 'rule_43'.
    """
    assert_client_access(current_user, client_id)
    supplied = (exempt_turnover_paise is not None) or (total_turnover_paise is not None)
    if supplied and (exempt_turnover_paise is None or total_turnover_paise is None):
        # E without F is a fraction with no denominator, and F without E would
        # silently read as nil exempt turnover — a Te of zero that looks
        # computed. Both or neither.
        raise HTTPException(
            status_code=422,
            detail="Send both exempt_turnover_paise and total_turnover_paise, "
                   "or neither. One alone is not a turnover fraction.")
    override = ({"exempt_paise": exempt_turnover_paise,
                 "total_paise": total_turnover_paise} if supplied else None)
    if _USE_MOCK:
        return api_response(True, {
            "period": period, "te_paise": {"igst": 0, "cgst": 0, "sgst": 0},
            "te_total_paise": 0,
            "common_credit_paise": {"igst": 0, "cgst": 0, "sgst": 0},
            "exempt_turnover_paise": None, "total_turnover_paise": None,
            "useful_life_months": 60, "assets": [], "gaps": [],
            "caveats": [], "refused": False, "refusal": "",
            "turnover_source": "mock", "turnover_breakdown": None,
            "how_to_declare": "", "ca_review_required": True,
        })
    from core.supabase_client import get_supabase
    from services.gst_rule_43_service import Rule43Error, for_period
    try:
        return api_response(True, for_period(
            get_supabase(), current_user["firm_id"], client_id, period,
            turnover=override))
    except Rule43Error as e:
        raise HTTPException(status_code=422, detail=str(e)) from e


@router.post("/itc/rule-42")
def rule42_inputs(body: "Rule42PeriodIn", current_user: dict = Depends(rbac("gst", "read"))):
    """The common credit on inputs and input services attributable to exempt supplies and to non-business use, for one period, head by
    head (CGST Rule 42(1), POST-B-093). D1 + D2 is the reversal for GSTR-3B Table 4(B)(1).

    T to T4 are the registered person's own determination (Rule 42(1)(g)), sent in the body; E and F are read off the same posted
    documents that build GSTR-3B Table 3.1, as for Rule 43, unless the second proviso to 42(1)(i) applies, when the caller sends the last
    period's. A POST because it carries those figures; it writes nothing.

    # CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT. This computes a working. It posts no journal, writes no register row and files nothing:
    # D1 + D2 reaches Table 4(B)(1) only when the CA posts the reversal, which registers it with ground 'rule_42' (`itc_reversals`).
    """
    from domain.gst import rule_42
    assert_client_access(current_user, body.client_id)
    sent = (body.exempt_turnover_paise is not None) or (body.total_turnover_paise is not None)
    if sent and (body.exempt_turnover_paise is None or body.total_turnover_paise is None):
        raise HTTPException(status_code=422, detail="Send both exempt_turnover_paise and total_turnover_paise, or neither. One alone is "
                                                    "not a turnover fraction.")
    turnover_caveats: list[str] = []
    if sent:
        e_paise, f_paise, source = int(body.exempt_turnover_paise), int(body.total_turnover_paise), "supplied"
    elif _USE_MOCK:
        raise HTTPException(status_code=503, detail="No database is configured, so the period's turnover cannot be read. Send E and F.")
    else:
        from core.supabase_client import get_supabase
        from services import gst_exempt_turnover_service
        book = gst_exempt_turnover_service.turnover(get_supabase(), current_user["firm_id"], body.client_id, body.period)
        e_paise, f_paise, source = int(book["exempt_paise"]), int(book["total_paise"]), "books"
        # How E and F were measured belongs on the answer they produced, as on
        # the Rule 43 working (POST-A-055: an outward reverse-charge supply
        # counted in F is said).
        turnover_caveats = list(book.get("caveats") or [])
    try:
        w = rule_42.compute(_rule42_declared(body.declared), exempt_paise=e_paise, total_turnover_paise=f_paise,
                            non_business_common=body.non_business_common)
    except rule_42.Rule42Error as e:
        raise HTTPException(status_code=422, detail=str(e)) from e
    return api_response(True, {
        "period": body.period, "heads": {h: vars(x) for h, x in w.heads.items()},
        "exempt_turnover_paise": w.exempt_paise, "total_turnover_paise": w.total_turnover_paise, "turnover_source": source,
        "non_business_common": w.non_business_common, "reversal_total_paise": w.reversal_total_paise,
        "caveats": list(w.caveats) + turnover_caveats,
        "how_to_declare": ("Reverse D1 + D2 of each head in GSTR-3B Table 4(B)(1) (or through DRC-03). \"Prepare the reversal\" drafts the "
                           "entry and its register row (ground 'rule_42'), which is what the return counts. Nothing is posted until you "
                           "check the entry and post it."),
        "ca_review_required": True,
    })


@router.post("/itc/rule-42/year")
def rule42_true_up(body: "Rule42YearIn", current_user: dict = Depends(rbac("gst", "read"))):
    """The annual true-up of Rule 42 (Rule 42(2), POST-B-093): the year's final D1 + D2 against what was reversed month by month. A
    further reversal is made by the September return after the year, with section 50(1) interest from 1 April of the next year to the
    date of payment; a shortfall is claimed back as credit by the same return. Writes nothing.

    # CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT.
    """
    from datetime import date as _date
    from domain.gst import late_filing, rule_42
    assert_client_access(current_user, body.client_id)
    try:
        final = rule_42.compute(_rule42_declared(body.declared), exempt_paise=body.exempt_turnover_paise,
                                total_turnover_paise=body.total_turnover_paise, non_business_common=body.non_business_common)
        result = rule_42.true_up(final, {"igst": body.reversed_igst_paise, "cgst": body.reversed_cgst_paise,
                                         "sgst": body.reversed_sgst_paise})
    except rule_42.Rule42Error as e:
        raise HTTPException(status_code=422, detail=str(e)) from e
    fy_end = _date(int(str(body.financial_year)[:4]) + 1, 3, 31)
    paid_on = _date.fromisoformat(str(body.paid_on)[:10]) if body.paid_on else ist_today()
    further = sum(t.further_reversal_paise for t in result.values())
    interest = late_filing.interest_on_rule_42_true_up(further_reversal_paise=further, financial_year_end=fy_end, paid_on=paid_on)
    return api_response(True, {
        "financial_year": str(body.financial_year), "heads": {h: vars(t) for h, t in result.items()},
        "further_reversal_paise": further, "credit_back_paise": sum(t.credit_back_paise for t in result.values()),
        "interest": interest.as_dict(), "interest_to": paid_on.isoformat(),
        "by_return": f"the return for September {fy_end.year}",
        "caveats": final.caveats, "ca_review_required": True,
    })


def _rule42_declared(d: "Rule42Declared") -> dict:
    from domain.gst import rule_42
    return {h: rule_42.Declared(t=x.t, t1=x.t1, t2=x.t2, t3=x.t3, t4=x.t4)
            for h, x in (("igst", d.igst), ("cgst", d.cgst), ("sgst", d.sgst))}


@router.get("/itc/rule37")
def rule37_itc_reversal(
    client_id: str = Query(..., description="Client whose purchase ledger to check"),
    as_of: Optional[str] = Query(None, description="YYYY-MM-DD; defaults to today (IST)"),
    current_user: dict = Depends(rbac("gst", "read")),
):
    """Purchase bills 180 days unpaid, and the input tax credit that reverses.

    CGST Act §16(2) second proviso and Rule 37: credit taken on an inward supply
    is reversed, proportionate to the amount not paid, when the supplier goes
    unpaid for 180 days from the invoice date. It is not optional and it is not
    a warning — the credit stops being available whether or not anyone noticed,
    and interest under §50 runs from the date it was availed.

    `as_of` because the CA asks this at a period end, not on the day they open
    the screen: the reversal belongs in one specific return (Rule 37(1) — the
    period immediately following the one the 180 days expired in).

    # CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT. This reports; it posts no journal
    # and files nothing.
    """
    assert_client_access(current_user, client_id)
    as_of = query_day(as_of, "as_of")
    if _USE_MOCK:
        return api_response(True, {
            "as_of": as_of or "", "rule": "CGST Act §16(2) second proviso; CGST Rule 37",
            "bills": [], "bill_count": 0,
            "totals": {"cgst_paise": 0, "sgst_paise": 0, "igst_paise": 0, "total_paise": 0},
            "ca_review_required": True,
        })
    from core.supabase_client import get_supabase
    from services.itc_reversal_service import rule37_report
    return api_response(True, rule37_report(
        get_supabase(), current_user["firm_id"], client_id, as_of=as_of))


@router.get("/itc/rule37a")
def rule37a_supplier_not_filed(
    client_id: str = Query(..., description="Client whose credit to check"),
    *,
    financial_year: Annotated[FYLabel, Query(
        description="The FY the credit was AVAILED in, e.g. 2025-26")],
    current_user: dict = Depends(rbac("gst", "read")),
):
    """The credit that rests on a supplier having filed their GSTR-3B.

    CGST Rule 37A (Notification 26/2022-Central Tax): where a supplier declared
    the invoice in GSTR-1 but has NOT furnished the GSTR-3B for that period by
    the 30th of September following the end of the financial year the credit
    was availed in, the recipient reverses it on or before the 30th of
    November following — and an unreversed credit is payable with §50 interest.

    THIS IS NOT RULE 37 AND SHARES ONLY A BOX. Rule 37 is about what the
    RECIPIENT did (the supplier went unpaid for 180 days); this is about what
    the SUPPLIER did. One the client can fix by paying, the other only the
    supplier can fix.

    The one fact this product cannot hold — whether the supplier filed — is
    NAMED on every answer rather than guessed, because guessing either way is
    expensive in opposite directions.

    # CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT. This reports; it posts no
    # journal and files nothing.
    """
    assert_client_access(current_user, client_id)
    if _USE_MOCK:
        from domain.gst import rule_37a as _r
        return api_response(True, {
            "financial_year": financial_year, "as_of": "",
            "rule": _r.RULE,
            "supplier_deadline": _r.supplier_deadline(financial_year).isoformat(),
            "recipient_deadline": _r.recipient_deadline(financial_year).isoformat(),
            "supplier_deadline_passed": False,
            "recipient_deadline_passed": False,
            "suppliers": [], "totals": {}, "gaps": [],
            "caveats": [_r.SUPPLIER_FILING_NOT_HELD, _r.RE_AVAILMENT,
                        _r.INTEREST_FROM_1_DECEMBER, _r.POSTS_NOTHING],
            "ca_review_required": True,
        })
    from core.supabase_client import get_supabase
    from services.rule_37a_service import build as rule37a_build
    return api_response(True, rule37a_build(
        get_supabase(), current_user["firm_id"], client_id,
        financial_year=financial_year))


# ── A draft return is not a filing, and must be deletable ────────────────────
#
# WHY THESE EXIST
#   A CA presses Compute from Books to SEE a number — what does April owe? —
#   and saving is the only way to keep it. That leaves a row behind that looks
#   like a return in progress, and there was no way to remove it. Worse, the
#   books move afterwards: an invoice is corrected, a bill is received late, and
#   the saved figures quietly stop describing the period they are named after.
#
#   Three things follow, and they are one feature:
#     delete      — a draft nobody filed is a working note, not a record
#     recompute   — re-derive it from the books as they are now
#     the gate    — refuse to APPROVE a return whose figures the books no
#                   longer support, because approval is the CA saying they are
#                   right
#
# WHAT IS NEVER DELETABLE
#   A submitted return. It carries the real ARN and the gst_filings row that
#   journal_period_lock_reason (migration 266) reads to refuse edits inside a
#   filed period. Deleting it would silently unlock a filed period and let the
#   books move under a return already with the government. There is no override
#   flag for that: it is refused, and the CA is told to record reality instead.

_DELETABLE_STATUSES = ("draft", "validated", "ca_approved")


def _delete_return(current_user: dict, table: str, mock_store: dict,
                   return_id: str, kind: str, rec: Optional[dict] = None):
    """Delete an unfiled return, writing what it held to the audit log first.

    `rec` is resolved by the CALLER via _load_return_or_none rather than here.
    tests/test_router_client_scope.py reads each endpoint's own source for a
    scope check, and a guard buried one call deep is a guard the next person
    editing the endpoint cannot see. It is also the right shape: the endpoint
    that owns the route owns the question of who may reach the row.
    """
    if rec is None:
        rec = _load_return_or_none(current_user, table, mock_store, return_id)
    if rec is None:
        raise HTTPException(status_code=404, detail="Not found")

    status = rec.get("status") or "draft"
    if status not in _DELETABLE_STATUSES:
        raise HTTPException(status_code=409, detail=f"This {kind} is marked {status} and cannot be deleted. A filed return "
            "carries its ARN and the filing record that locks the period; removing "
            "it would unlock a period already filed with the government. If it was "
            "not actually filed, correct the status first.")

    refusal = _approval_needed_to_change(current_user, rec)
    if refusal:
        raise HTTPException(status_code=403, detail=refusal)

    firm_id = current_user["firm_id"]
    # Logged BEFORE the delete and with the whole row, so what was removed is
    # recoverable from the log rather than merely noted as having happened.
    log_event(
        firm_id=firm_id, entity_type=table, entity_id=return_id,
        action="delete", actor_id=current_user.get("auth_user_id"),
        actor_email=current_user.get("email"), old_data=rec,
        metadata={"period": rec.get("period"), "status": status,
                  "reason": "unfiled return deleted by user"},
    )

    if _USE_MOCK:
        mock_store.pop(return_id, None)
    else:
        db = _return_writer()
        # Written out per table rather than `.table(table)`. The same reason as
        # _customer_names in gst_return_service: a dynamic table name is
        # invisible to tests/test_backend_columns_exist_pg.py, and this one
        # DELETES — the reference the schema check would least like to lose
        # sight of.
        if table == "gstr3b_returns":
            db.table("gstr3b_returns").delete().eq("id", return_id).eq("firm_id", firm_id).execute()
        elif table == "gstr1_returns":
            db.table("gstr1_returns").delete().eq("id", return_id).eq("firm_id", firm_id).execute()
        else:
            # Refused rather than executed: reaching here means a caller passed
            # a table this helper has never been reviewed against, and a delete
            # is not the operation to be permissive about.
            _logger.error("refusing to delete from unexpected table %r", table)
            raise HTTPException(status_code=500, detail="Unable to complete GST operation. Please try again.")
    return api_response(True, {"deleted": True, "id": return_id,
                               "period": rec.get("period")})


def _registration_for(db, firm_id: str, rec: dict):
    """The registration a STORED return row was prepared under, or None.

    Which filing regime a return belongs to is a fact about the REGISTRATION
    (GST-20 put `filing_frequency` on each), and every caller here holds a row
    carrying `client_id` and `gstin` rather than a request. Resolving it is
    what lets a recompute and a filing record cover the same three months a
    QRMP return actually covered (GST-11).

    None rather than an exception: a stored row whose GSTIN the client no
    longer holds must still be readable and must still be markable as filed —
    the monthly window is then what it always was, which is the behaviour every
    one of these paths had before.
    """
    from services import client_gst_registration_service as regs
    try:
        return regs.resolve(db, firm_id, rec.get("client_id") or "",
                            rec.get("gstin") or None)
    except Exception:  # noqa: BLE001 — see the docstring
        return None


def _books_now(current_user: dict, rec: dict) -> dict:
    """The figures this period's books produce RIGHT NOW.

    Over the SAME window the saved return covers. Recomputing a QRMP quarter as
    one month would report every quarterly return as stale by two months of
    supplies and refuse the CA's own approval (GST-11).
    """
    from core.supabase_client import get_supabase
    from services import gst_return_service
    db = get_supabase()
    firm_id = current_user["firm_id"]
    reg = _registration_for(db, firm_id, rec)
    return gst_return_service.gstr3b_from_books(
        db, firm_id, rec.get("client_id") or "",
        rec.get("period") or "", rec.get("gstin") or "",
        frequency=(reg.filing_frequency if reg else None),
        state_code=(reg.state_code if reg else None))


_COMPARED = ("tax_liability_paise", "itc_claimed_paise", "net_tax_paise")


def _staleness(rec: dict, fresh: dict) -> dict:
    """How the saved return differs from the books as they stand.

    Compares the three figures the screen shows and the row stores. A return
    whose books have not moved is not stale; one whose books have is, and by
    how much — "changed" alone tells a CA nothing about whether it matters.
    """
    diffs = {}
    for k in _COMPARED:
        saved, now = int(rec.get(k) or 0), int(fresh.get(k) or 0)
        if saved != now:
            diffs[k] = {"saved_paise": saved, "books_paise": now,
                        "difference_paise": now - saved}
    return {
        "stale": bool(diffs),
        "differences": diffs,
        "saved": {k: int(rec.get(k) or 0) for k in _COMPARED},
        "books": {k: int(fresh.get(k) or 0) for k in _COMPARED},
    }


@router.delete("/gstr3b/{return_id}")
def delete_gstr3b(return_id: str,
                  current_user: dict = Depends(rbac("gst", "compute"))):
    """Delete an unfiled GSTR-3B. Refused once submitted — see the block above."""
    rec = _load_return_or_none(current_user, "gstr3b_returns", _MOCK_GSTR3B, return_id)
    if rec is None:
        raise HTTPException(status_code=404, detail="Not found")
    return _delete_return(current_user, "gstr3b_returns", _MOCK_GSTR3B,
                          return_id, "GSTR-3B", rec)


@router.delete("/gstr1/{return_id}")
def delete_gstr1(return_id: str,
                 current_user: dict = Depends(rbac("gst", "compute"))):
    """Delete an unfiled GSTR-1. Refused once submitted."""
    rec = _load_return_or_none(current_user, "gstr1_returns", _MOCK_GSTR1, return_id)
    if rec is None:
        raise HTTPException(status_code=404, detail="Not found")
    return _delete_return(current_user, "gstr1_returns", _MOCK_GSTR1,
                          return_id, "GSTR-1", rec)


@router.post("/gstr3b/{return_id}/recompute")
def recompute_gstr3b(return_id: str,
                     dry_run: bool = Query(True, description="Compare only; do not write"),
                     current_user: dict = Depends(rbac("gst", "compute"))):
    """Re-derive a saved GSTR-3B from the books as they stand now.

    dry_run=true (the default) answers "have the books moved since this was
    saved, and by how much" without touching the row. The default is the
    read-only one deliberately: a CA asking whether a figure is still right
    should never have that question change the figure.

    # CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT
    """
    rec = _load_return_or_none(current_user, "gstr3b_returns", _MOCK_GSTR3B, return_id)
    if rec is None:
        raise HTTPException(status_code=404, detail="Not found")
    if _USE_MOCK:
        raise HTTPException(status_code=503, detail="Recompute needs a live database.")

    fresh = _books_now(current_user, rec)
    state = _staleness(rec, fresh)

    if dry_run:
        return api_response(True, {**state, "written": False,
                                   "period": rec.get("period")})

    # Recomputing voids an approval, which is the approver's to void.
    refusal = _approval_needed_to_change(current_user, rec)
    if refusal:
        raise HTTPException(status_code=403, detail=refusal)

    if (rec.get("status") or "draft") not in _DELETABLE_STATUSES:
        raise HTTPException(status_code=409, detail="This return is submitted. A filed return's figures are fixed — a "
            "correction is declared in a later period's return "
            "(CGST §39(9)), not by rewriting what was filed.")
    # Written as a literal rather than built into a variable and passed in.
    # tests/_backend_query_parser reads the keys of an inline dict and checks
    # every one against the real schema; `.update(patch)` with a Name hides all
    # nine, so a column renamed underneath this would fail in production. Same
    # lesson as the dynamic table name a few lines up, and as _customer_names.
    # The credit ledger this return now opens with and leaves (gst-06). Recomputing
    # re-reads the opening, so the closing the NEXT return chains from has to move
    # with it — leaving the old figures would chain a stale balance forward.
    _credit = credit_ledger.statement_columns(fresh.get("credit_ledger"))
    _return_writer().table("gstr3b_returns").update({
        "tax_liability_paise": int(fresh.get("tax_liability_paise") or 0),
        "itc_claimed_paise": int(fresh.get("itc_claimed_paise") or 0),
        "net_tax_paise": int(fresh.get("net_tax_paise") or 0),
        "credit_opening_igst_paise": _credit["credit_opening_igst_paise"],
        "credit_opening_cgst_paise": _credit["credit_opening_cgst_paise"],
        "credit_opening_sgst_paise": _credit["credit_opening_sgst_paise"],
        "credit_opening_cess_paise": _credit["credit_opening_cess_paise"],
        "credit_closing_igst_paise": _credit["credit_closing_igst_paise"],
        "credit_closing_cgst_paise": _credit["credit_closing_cgst_paise"],
        "credit_closing_sgst_paise": _credit["credit_closing_sgst_paise"],
        "credit_closing_cess_paise": _credit["credit_closing_cess_paise"],
        "credit_closing_as_of": _credit["credit_closing_as_of"],
        "credit_opening_source": _credit["credit_opening_source"],
        "payload_json": fresh.get("payload"),
        "summary_json": fresh.get("working"),
        "updated_at": datetime.utcnow().isoformat(),
        # Recomputing changes what the return says, so any approval of the
        # earlier figures no longer applies to it.
        "status": "draft",
        "ca_approved_by": None,
        "ca_approved_at": None,
    }).eq("id", return_id).eq("firm_id", current_user["firm_id"]).execute()
    written = {k: int(fresh.get(k) or 0) for k in _COMPARED}
    log_event(
        firm_id=current_user["firm_id"], entity_type="gstr3b_returns",
        entity_id=return_id, action="recompute", actor_id=current_user.get("auth_user_id"),
        actor_email=current_user.get("email"),
        old_data={k: rec.get(k) for k in _COMPARED},
        new_data=written,
        metadata={"period": rec.get("period"), "was_stale": state["stale"]},
    )
    return api_response(True, {**state, "written": True,
                               "period": rec.get("period"),
                               "status": "draft"})


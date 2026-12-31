"""GST Engine API router.

Endpoints for GSTR-1/3B computation, validation, CA approval, and JSON download.
All computation is pure Python — no external dependencies.
Data is passed in from frontend (which reads Supabase directly).

# CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT to any government portal.
"""
from __future__ import annotations

import logging
from typing import Annotated, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from models.answers import answers
from models.gstr1_answers import Gstr1FromBooks
from models.gstr3b_answers import Gstr3bFromBooks
from models.common import api_response
from models.gst_period import PeriodMMYYYY
from core.permissions import rbac
from core.authz import assert_client_access
from domain.gst.classifier import (
    TransactionForClassification,
    classify_transactions,
)
from domain.gst.validator import GSTValidator
from services import gst_iff_service, gst_return_service

router = APIRouter(prefix="/api/gst", tags=["gst"])
_logger = logging.getLogger("caflow.gst")

# ── Client-assignment scope (M2) ──────────────────────────────────────────────
# This router imported no authz. Only `FromBooksRequest` carries a client_id,
# and both endpoints that take one read a client's posted invoices, credit
# notes and GL control accounts straight out of the ledger — and resolve the
# client's own GSTIN on the way.
#
# The other five endpoints are exempt and stay that way: /classify, /gstr1/build,
# /gstr3b/compute and the two /validate endpoints are pure functions over rows
# the caller supplied in the request, and their models have NO client_id at all.
# That is a stronger exemption than the TDS /compute pair had, where the field
# existed and was merely unused — here there is nothing to check.

_validator = GSTValidator()

# The two from-books request shapes live in models/ so another door can take them without importing this router
# (POST-A-619: the GST workspace's build-and-keep takes them too).
from models.gst_from_books import FromBooksRequest, GSTR1FromBooksRequest  # noqa: E402,F401


# ── Request / Response Models ─────────────────────────────────────────────────

class TransactionClassifyRequest(BaseModel):
    transactions: list[dict] = Field(
        description="List of transaction records from Supabase transactions table"
    )


class ClassifyResponse(BaseModel):
    results: dict[str, str]   # transaction_id → category
    counts: dict[str, int]


# ── Helpers ───────────────────────────────────────────────────────────────────

# ── Endpoints ─────────────────────────────────────────────────────────────────

def _no_return_for(errors) -> HTTPException:
    """A registration number or a period no return can be built for, in the sentences a person reads, with each error beside them for a program. It used to carry
    the list alone, so a screen printed the answer's own text."""
    said = " ".join(e.message if e.message.endswith(".") else f"{e.message}." for e in errors)
    return HTTPException(status_code=422, detail={"message": said, "validation_errors": [e.as_dict() for e in errors]})


@router.post("/classify")
def classify_invoices(req: TransactionClassifyRequest, current_user: dict = Depends(rbac("gst", "compute"))):
    """Classify transactions into GSTN invoice categories.

    Returns classification for each transaction_id.
    Frontend should persist gst_invoice_category back to Supabase.
    """
    txns = [
        TransactionForClassification(
            id=r.get("id", ""),
            transaction_type=r.get("transaction_type", "sales_invoice"),
            party_gstin=r.get("party_gstin"),
            is_interstate=bool(r.get("is_interstate", False)),
            taxable_amount_paise=int(r.get("taxable_amount_paise", 0)),
            supply_type=r.get("supply_type", "taxable"),
            invoice_type=r.get("invoice_type", "Regular"),
            place_of_supply=r.get("place_of_supply"),
            invoice_value_paise=(int(r.get("taxable_amount_paise", 0) or 0)
                             + int(r.get("cgst_paise", 0) or 0)
                             + int(r.get("sgst_paise", 0) or 0)
                             + int(r.get("igst_paise", 0) or 0)
                             + int(r.get("cess_paise", 0) or 0)
                             + int(r.get("round_off_paise", 0) or 0)),
            transaction_date=r.get("transaction_date"),
        )
        for r in req.transactions
    ]
    results = classify_transactions(txns)
    counts: dict[str, int] = {}
    for cat in results.values():
        counts[cat.value] = counts.get(cat.value, 0) + 1

    return api_response(True, {
        "results": {k: v.value for k, v in results.items()},
        "counts": counts,
        "total": len(results),
    })


def _with_outstanding_amendments(db, firm_id: str, client_id: str, period: str,
                                 base: dict) -> tuple[dict, dict]:
    """(payload with the outstanding amendments folded in, the block describing them).

    ONE IMPLEMENTATION for `/gstr1/from-books` and `/gstr1/with-amendments`, so
    the default build and the file the Amendments tab downloads cannot differ.

    THE PERIOD THE RETURN WAS ACTUALLY BUILT FOR, not the month asked for
    (GST-11). A QRMP quarter is keyed on its first month, and which earlier
    corrections are still inside the s.37(3) window is measured against THAT
    period — asking with a month two later would carry amendments this return
    does not declare.

    Out-of-time corrections are already excluded upstream — outstanding_
    amendments only collects entries for a period whose §37(3) window is still
    open — so nothing here can declare an amendment that the law no longer
    allows. Amounts the CA must decide on (a document cancelled after filing),
    invoices that were never declared at all, and corrections an earlier return
    has ALREADY declared stay OUT of the payload and come back in the block,
    because none of them is an amendment to make now.
    """
    from services.gst_amendment_service import apply_amendments, outstanding_amendments
    outstanding = outstanding_amendments(db, firm_id, client_id,
                                         base.get("period") or period, gstin=base.get("gstin"))
    return apply_amendments(base["payload"], outstanding), {
        "included": True,
        "sections": sorted((outstanding.get("sections") or {}).keys()),
        "counts": outstanding.get("counts") or {},
        "source_periods": outstanding.get("source_periods") or [],
        "expired": outstanding.get("expired") or [],
        "needs_decision": outstanding.get("needs_decision") or [],
        "carry_forward": outstanding.get("carry_forward") or [],
        "closing_soon": outstanding.get("closing_soon") or [],
        "already_declared": outstanding.get("already_declared") or [],
    }


def _client_registration(db, firm_id: str, client_id: str,
                         gstin: Optional[str] = None):
    """Which GST registration this request is for, firm-scoped.

    Delegates to `domain/gst/registrations` through its service rather than
    reading `clients.gstin` directly, so the answer is the same one the
    registration screen shows and a second registration is reachable at all
    (GST-20). With no `gstin` the answer is the primary, which is exactly what
    this function returned before.

    THE WHOLE REGISTRATION, not only its number (GST-11). It has always carried
    `filing_frequency` and `state_code`, and the return engine threw both away
    — so a QRMP registration (Rule 61A) was quoted the quarterly due date by
    the compliance layer and then handed a one-month return by this one.
    """
    from services import client_gst_registration_service as regs
    return regs.resolve(db, firm_id, client_id, gstin)


def _client_gstin(db, firm_id: str, client_id: str,
                  gstin: Optional[str] = None) -> str:
    """The registration's GSTIN alone, for callers that need nothing else."""
    return _client_registration(db, firm_id, client_id, gstin).gstin


@router.post("/gstr3b/from-books", responses=answers(Gstr3bFromBooks))
def gstr3b_from_books_endpoint(req: FromBooksRequest, current_user: dict = Depends(rbac("gst", "compute"))):
    """Compute GSTR-3B ENTIRELY from posted accounting data and reconcile it to the
    General Ledger — the single source of truth (audit H8). Returns a reconciliation
    block proving the return's output tax and ITC equal the GL GST control accounts.

    # CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT
    """
    # Before the database is touched at all, let alone the client's ledger.
    assert_client_access(current_user, req.client_id)
    from core.supabase_client import get_supabase
    db = get_supabase()
    firm_id = current_user.get("firm_id")
    reg = _client_registration(db, firm_id, req.client_id, req.gstin)
    gstin = reg.gstin
    errs = _validator.validate_gstin(gstin) + _validator.validate_period(req.period)
    if errs:
        raise _no_return_for(errs)
    try:
        data = gst_return_service.gstr3b_from_books(
            db, firm_id, req.client_id, req.period, gstin, filed_on=req.filed_on,
            # The REGISTRATION's own regime (GST-11). A QRMP filer's return
            # covers the quarter and its s.50(1) clock runs off the 22nd/24th
            # by state, which is why both travel together.
            frequency=req.filing_frequency or reg.filing_frequency,
            state_code=reg.state_code,
            cash_in_ledger=req.cash_in_ledger.model_dump() if req.cash_in_ledger else None)
    except ValueError as ve:
        raise HTTPException(status_code=422, detail=str(ve)) from ve
    return api_response(True, data)


@router.get("/gstr3b/detail")
def gstr3b_detail_endpoint(
    client_id: str = Query(...),
    *,
    period: Annotated[PeriodMMYYYY, Query(description='MMYYYY e.g. 042026')],
    line: str = Query(..., description="One of 3.1a, 3.1d, 4A, 4B1, 4B2"),
    gstin: Optional[str] = Query(
        None, description="Which registration — omit for the primary (GST-20)"),
    current_user: dict = Depends(rbac("gst", "read")),
):
    """The documents behind one GSTR-3B figure — the detail half of the return.

    GSTR-1 has had this since it shipped (B2B/B2CS/B2CL/HSN, invoice by invoice).
    GSTR-3B had nothing: a CA could see ITC of Rs 54,32,625.99 with no way to ask
    which bills that was. The summary is what gets filed; this is what gets
    checked before filing.

    Reads the SAME fetchers gstr3b_from_books uses, so the detail and the summary
    cannot disagree, and returns its own totals so the screen can print both.

    AND THE SAME WINDOW (GST-11): the registration's own filing frequency is
    resolved here too, so a QRMP client's drill-down lists the quarter's
    documents rather than one month of them against a three-month figure.

    # CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT
    """
    assert_client_access(current_user, client_id)
    from core.supabase_client import get_supabase
    db = get_supabase()
    firm_id = current_user.get("firm_id")
    errs = _validator.validate_period(period)
    if errs:
        raise _no_return_for(errs)
    reg = _client_registration(db, firm_id, client_id, gstin)
    try:
        data = gst_return_service.gstr3b_detail(
            db, firm_id, client_id, period, line,
            frequency=reg.filing_frequency, gstin=reg.gstin)
    except ValueError as ve:
        raise HTTPException(status_code=422, detail=str(ve)) from ve
    return api_response(True, data)


@router.get("/gstr1/irn-check")
def gstr1_irn_check(
    *,
    client_id: str = Query(...),
    period: Annotated[PeriodMMYYYY, Query()],
    gstin: Optional[str] = Query(None),
    current_user: dict = Depends(rbac("gst", "read")),
):
    """The period's live IRN records against the GSTR-1 the books build for it (POST-A-066): every IRN recorded as live for an
    invoice this return does not declare, with the reason (cancelled in the books, a draft, a carried-over document, another
    period, not declared as a B2B supply or an export, or no invoice at all), and every record whose invoice number or date is
    not its invoice's. The converse, an invoice that owes an IRN and has none, is the missing-IRN list. It reads and reports;
    nothing reaches the IRP or the portal.

    # CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT
    """
    assert_client_access(current_user, client_id)
    from core.supabase_client import get_supabase
    from services import irn_return_check_service
    db = get_supabase()
    firm_id = current_user.get("firm_id")
    reg = _client_registration(db, firm_id, client_id, gstin)
    try:
        return api_response(True, irn_return_check_service.check(
            db, firm_id, client_id, period, reg.gstin, reg.filing_frequency))
    except ValueError as ve:
        raise HTTPException(status_code=422, detail=str(ve)) from ve


@router.post("/gstr1/from-books", responses=answers(Gstr1FromBooks))
def gstr1_from_books_endpoint(req: GSTR1FromBooksRequest, current_user: dict = Depends(rbac("gst", "compute"))):
    """Build GSTR-1 ENTIRELY from posted sales invoices + issued credit notes and
    reconcile the net output tax to the General Ledger (audit H8).

    ONE FILE TO UPLOAD (gst-33). The amendment tables this period owes — 9A for
    invoices, 9C for notes, 10 for B2C-others, CGST Act §37 — are folded into
    `payload` by default, with `amendments` saying what was added and the same
    counts `/gstr1/with-amendments` returns. Before this the corrections lived
    in a second file and a CA had to know to upload that one for the month.
    `include_amendments=false` builds the return without them; the totals,
    `summary` and `reconciliation` are the period's OWN either way, because
    amendments are separate tables and not part of this period's supplies.

    IF THE AMENDMENTS CANNOT BE WORKED OUT THE BUILD FAILS, NAMING THE SWITCH.
    Falling back to the plain return would hand a CA a file that looks complete
    and is not, which is worse than an error; `include_amendments=false` is the
    deliberate way to ask for the return without them.

    # CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT. This produces a file; uploading
    # it to gst.gov.in remains a deliberate human act.
    """
    # Before the database is touched at all, let alone the client's ledger.
    assert_client_access(current_user, req.client_id)
    from core.supabase_client import get_supabase
    db = get_supabase()
    firm_id = current_user.get("firm_id")
    reg = _client_registration(db, firm_id, req.client_id, req.gstin)
    gstin = reg.gstin
    errs = _validator.validate_gstin(gstin) + _validator.validate_period(req.period)
    if errs:
        raise _no_return_for(errs)
    try:
        data = gst_return_service.gstr1_from_books(
            db, firm_id, req.client_id, req.period, gstin,
            req.aggregate_turnover_paise,
            frequency=req.filing_frequency or reg.filing_frequency)
    except ValueError as ve:
        raise HTTPException(status_code=422, detail=str(ve)) from ve

    if not req.include_amendments:
        # Nothing is computed for an excluded build: it must keep working when
        # the amendment walk cannot, and `included: false` is the whole claim.
        return api_response(True, {**data, "amendments": {"included": False},
                                   **gst_iff_service.quarter_file(db, firm_id, req.client_id, data, data["payload"])})

    try:
        payload, block = _with_outstanding_amendments(
            db, firm_id, req.client_id, req.period, data)
    except Exception as _cause:                                           # noqa: BLE001
        _logger.exception("gstr1 from-books: outstanding amendments failed for "
                          "client %s period %s", req.client_id, req.period)
        raise HTTPException(status_code=500, detail=(
            "The amendments this GSTR-1 has to carry could not be worked out, "
            "so the return was NOT built — a file that silently left them out "
            "would look complete. Build it again with amendments switched off "
            "to get the return without them, and check the Amendments tab.")) from _cause
    return api_response(True, {**data, "payload": payload, "amendments": block,
                               **gst_iff_service.quarter_file(db, firm_id, req.client_id, data, payload)})


@router.post("/gstr1/with-amendments", responses=answers(Gstr1FromBooks))
def gstr1_with_amendments_endpoint(req: FromBooksRequest, current_user: dict = Depends(rbac("gst", "compute"))):
    """GSTR-1 from books, with the amendment tables this period has to carry.

    CGST Act §37: a filed GSTR-1 can never be revised, so a correction to an
    earlier period is declared in a LATER return's amendment tables — 9A for
    invoices, 9C for notes, 10 for B2C-others. services/gst_amendment_service
    has worked out which corrections are outstanding since it was built, and
    domain/gst/amendments.merge_into_payload has been able to fold them into a
    payload for just as long. NOTHING CONNECTED THE TWO: there was no route
    that produced the merged payload, so a CA could see the amendments and had
    no way to file them.

    Out-of-time corrections are already excluded upstream — outstanding_
    amendments only collects entries for a period whose §37(3) window is still
    open — so nothing here can declare an amendment that the law no longer
    allows. Amounts the CA must decide on (a document cancelled after filing)
    and invoices that were never declared at all stay OUT of the payload and
    are returned alongside it, because neither is an amendment.

    # CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT. This produces a file; uploading
    # it to gst.gov.in remains a deliberate human act.
    """
    assert_client_access(current_user, req.client_id)
    from core.supabase_client import get_supabase
    db = get_supabase()
    firm_id = current_user.get("firm_id")
    reg = _client_registration(db, firm_id, req.client_id, req.gstin)
    gstin = reg.gstin
    errs = _validator.validate_gstin(gstin) + _validator.validate_period(req.period)
    if errs:
        raise _no_return_for(errs)
    try:
        base = gst_return_service.gstr1_from_books(
            db, firm_id, req.client_id, req.period, gstin,
            req.aggregate_turnover_paise,
            frequency=req.filing_frequency or reg.filing_frequency)
    except ValueError as ve:
        raise HTTPException(status_code=422, detail=str(ve)) from ve
    # The same fold `/gstr1/from-books` now does by default (gst-33), through
    # the one helper — see `_with_outstanding_amendments` for the period rule.
    payload, block = _with_outstanding_amendments(
        db, firm_id, req.client_id, req.period, base)
    return api_response(True, {
        **base,
        "payload": payload,
        "amendments": block,
        # What a quarterly filer uploads: the quarter less what it furnished early (CGST Rule 59(3), POST-A-850).
        **gst_iff_service.quarter_file(db, firm_id, req.client_id, base, payload),
        "ca_review_required": True,   # CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT
    })

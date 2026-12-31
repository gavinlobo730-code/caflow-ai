"""GSTR-1 and GSTR-3B built entirely from posted documents, and the documents behind one GSTR-3B figure."""

from __future__ import annotations


import logging
from typing import Optional
from fastapi import HTTPException
from models.gst_period import PeriodMMYYYY
from core.authz import assert_client_access
from services import gst_iff_service, gst_return_service
from models.gst_from_books import FromBooksRequest, GSTR1FromBooksRequest
from domain.gst.validator import GSTValidator
from services.gst_from_books import books_registration

_validator = GSTValidator()

_logger = logging.getLogger("caflow.gst")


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


def gstr3b_from_books_endpoint(*, req: FromBooksRequest, current_user: dict):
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
    reg = books_registration._client_registration(db, firm_id, req.client_id, req.gstin)
    gstin = reg.gstin
    errs = _validator.validate_gstin(gstin) + _validator.validate_period(req.period)
    if errs:
        raise books_registration._no_return_for(errs)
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
    return data


def gstr3b_detail_endpoint(*, client_id: str, period: PeriodMMYYYY, line: str, gstin: Optional[str], current_user: dict):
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
        raise books_registration._no_return_for(errs)
    reg = books_registration._client_registration(db, firm_id, client_id, gstin)
    try:
        data = gst_return_service.gstr3b_detail(
            db, firm_id, client_id, period, line,
            frequency=reg.filing_frequency, gstin=reg.gstin)
    except ValueError as ve:
        raise HTTPException(status_code=422, detail=str(ve)) from ve
    return data


def gstr1_from_books_endpoint(*, req: GSTR1FromBooksRequest, current_user: dict):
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
    reg = books_registration._client_registration(db, firm_id, req.client_id, req.gstin)
    gstin = reg.gstin
    errs = _validator.validate_gstin(gstin) + _validator.validate_period(req.period)
    if errs:
        raise books_registration._no_return_for(errs)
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
        return {**data, "amendments": {"included": False},
                                   **gst_iff_service.quarter_file(db, firm_id, req.client_id, data, data["payload"])}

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
    return {**data, "payload": payload, "amendments": block,
                               **gst_iff_service.quarter_file(db, firm_id, req.client_id, data, payload)}


def gstr1_with_amendments_endpoint(*, req: FromBooksRequest, current_user: dict):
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
    reg = books_registration._client_registration(db, firm_id, req.client_id, req.gstin)
    gstin = reg.gstin
    errs = _validator.validate_gstin(gstin) + _validator.validate_period(req.period)
    if errs:
        raise books_registration._no_return_for(errs)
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
    return {
        **base,
        "payload": payload,
        "amendments": block,
        # What a quarterly filer uploads: the quarter less what it furnished early (CGST Rule 59(3), POST-A-850).
        **gst_iff_service.quarter_file(db, firm_id, req.client_id, base, payload),
        "ca_review_required": True,   # CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT
    }

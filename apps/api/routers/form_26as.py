"""
Form 26AS Reconciliation routes.

IT Act 1961 s.285BB with Rule 114-I — the Annual Information Statement, under
which Form 26AS is issued. (s.203AA, cited here until now, was omitted by the
Finance Act 2020 w.e.f. 01-06-2020.)

# CA REVIEW REQUIRED — Reconciliation output must be reviewed before filing
"""
from __future__ import annotations
import logging
from typing import Optional
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from core.permissions import rbac
from services.audit_service import audited
from core.authz import assert_client_access, can_access_client
from core import db_provider
from models.common import api_response
from services.timeline_service import timeline_service
from models.fy import FYLabel, OptionalFYLabel
from services import named_row_ownership

router = APIRouter(prefix="/api/form-26as", tags=["form_26as"])
_logger = logging.getLogger("caflow.form26as.router")


def _assert_upload_scope(upload_id: str, current_user: dict) -> dict:
    """Resolve upload_id to its row inside the caller's firm AND assigned book.

    Both routes below are row-addressed and carry no client_id, so the
    mount-level guard never fires on them. They previously scoped on firm_id
    alone — and mark_26as_uploaded's mock branch checked nothing at all, so
    it did not even enforce the firm. A 26AS upload is the client's full
    annual tax statement (IT Act s.285BB), so this is taxpayer data, not
    metadata. ONE fixed message covers missing, wrong-firm and unassigned
    alike, so the response is not an existence oracle."""
    from domain.income_tax.form26as_service import get_upload
    upload = get_upload(current_user["firm_id"], upload_id)
    if not upload:
        raise HTTPException(status_code=404, detail="Upload not found")
    if not can_access_client(current_user, upload.get("client_id")):
        raise HTTPException(status_code=404, detail="Upload not found")
    return upload


class CreateUploadRequest(BaseModel):
    client_id: str
    financial_year: FYLabel
    document_id: Optional[str] = None


class ParseRequest(BaseModel):
    raw_text: str


class RunReconRequest(BaseModel):
    client_id: str
    financial_year: FYLabel


@router.post("/uploads")
def create_upload(
    req: CreateUploadRequest,
    current_user: dict = Depends(rbac("income_tax", "compute")),
):
    """Create 26AS upload record."""
    assert_client_access(current_user, req.client_id)
    # The stored file the upload names has to be this client's (POST-A-353): the foreign key on the column is not client-aware, so the
    # id of a sibling client's file was stored as this upload's. Asked before the try, whose handler would turn the 404 into a 500.
    named_row_ownership.client_document_is_the_clients(
        db_provider.request_db_or_none(), current_user["firm_id"], req.client_id, req.document_id)
    from domain.income_tax.form26as_service import create_upload
    try:
        upload = create_upload(
            firm_id=current_user["firm_id"],
            client_id=req.client_id,
            financial_year=req.financial_year,
            uploaded_by=current_user["id"],
            document_id=req.document_id,
        )
        return api_response(True, upload)
    except Exception as e:
        raise HTTPException(500, detail=str(e)) from e


@router.post("/uploads/{upload_id}/parse")
@audited("form_26as_upload", "parse")
def parse_upload(
    upload_id: str,
    req: ParseRequest,
    current_user: dict = Depends(rbac("income_tax", "compute")),
):
    """
    Parse Form 26AS text content into structured records.
    Upload the raw text from TRACES portal (PDF → text extraction).
    """
    from domain.income_tax.form26as_service import (
        read_26as_text, save_parsed_records
    )
    # Resolves the row, the firm AND the assigned book in one place — this
    # replaces the old inline mock/real lookup, whose mock branch skipped the
    # firm_id check entirely.
    upload = _assert_upload_scope(upload_id, current_user)

    try:
        reading = read_26as_text(req.raw_text)
        # IT-24. What the parser could NOT read travels with what it could.
        # A dropped line is a tax credit the client is entitled to and the
        # reconciliation will report as "missing in 26AS", sending the CA to
        # chase a deductor who filed correctly. The upload is still saved —
        # a partial read is better than none — but it can never again be
        # presented as complete.
        if reading.looks_unrecognised:
            raise HTTPException(
                422,
                detail=(
                    f"None of the {reading.data_lines_seen} data line(s) in this "
                    f"file could be read. Form 26AS is read here from a text file "
                    f"whose columns are separated by tabs or by the | character, "
                    f"and has not yet been checked against a file downloaded "
                    f"from TRACES; text pasted out of a PDF viewer is "
                    f"separated by spaces and cannot be told "
                    f"apart from a deductor's name. Nothing has been saved."))
        result = save_parsed_records(
            firm_id=current_user["firm_id"],
            upload_id=upload_id,
            client_id=upload["client_id"],
            financial_year=upload["financial_year"],
            records=reading.records,
        )
        return api_response(True, {
            "upload": result,
            "records_parsed": len(reading.records),
            "lines_skipped": len(reading.skipped),
            "skipped": [
                {"line_no": s.line_no, "text": s.text, "reason": s.reason}
                for s in reading.skipped
            ],
            "reading_is_complete": not reading.skipped,
        })
    except HTTPException:
        raise
    except Exception as e:
        _logger.exception("Parse failed")
        raise HTTPException(500, detail=str(e)) from e


@router.get("/uploads")
def list_uploads(
    client_id: str,
    financial_year: OptionalFYLabel = None,
    current_user: dict = Depends(rbac("income_tax", "read")),
):
    from domain.income_tax.form26as_service import list_uploads as _list
    # Mount-guard-covered (required client_id query param); explicit so the
    # scope check is visible at the read.
    assert_client_access(current_user, client_id)
    return api_response(True, _list(current_user["firm_id"], client_id, financial_year))


@router.post("/reconcile")
def run_reconciliation(
    req: RunReconRequest,
    current_user: dict = Depends(rbac("income_tax", "compute")),
):
    """
    Reconcile the client's parsed 26AS against the TDS credits in its books,
    in BOTH directions.

    26AS → books surfaces credits a deductor reported that the books do not
    show. books → 26AS surfaces credits the books claim that no deductor
    reported: under Rule 37BA(1) credit is given on the basis of the deductor's
    own information, so those are not claimable in the return until the deductor
    files a correction. That second direction is the one a CA acts on before
    filing, and it is what `not_in_26as_count` / `unsupported_credit_paise`
    carry.

    # CA REVIEW REQUIRED — Review results before acting. Nothing here files
    # anything; the output is a working paper.
    """
    assert_client_access(current_user, req.client_id)
    from domain.income_tax.form26as_service import list_uploads, run_reconciliation as _run

    uploads = list_uploads(current_user["firm_id"], req.client_id, req.financial_year)
    parsed_uploads = [u for u in uploads if u.get("parse_status") == "parsed"]
    if not parsed_uploads:
        raise HTTPException(400, detail="No parsed 26AS upload found for this financial year")

    latest_upload = parsed_uploads[0]
    try:
        result = _run(
            firm_id=current_user["firm_id"],
            client_id=req.client_id,
            upload_id=latest_upload["id"],
            financial_year=req.financial_year,
            created_by=current_user["id"],
        )
        # Was `action=..., metadata=result` — parameters log() does not have.
        # The reconciliation above had ALREADY been written, and this call then
        # raised TypeError into the except below, so every successful
        # reconciliation was reported to the CA as a 500 carrying Python's
        # "unexpected keyword argument" text.
        timeline_service.log(
            client_id=req.client_id,
            firm_id=current_user["firm_id"],
            category="tax",
            title="26AS reconciled",
            entity_type="form_26as_reconciliation",
            entity_id=result.get("id") or None,
            description=(
                f"26AS reconciliation completed for FY {req.financial_year}: "
                f"{result.get('matched_count', 0)} matched, "
                f"{result.get('mismatch_count', 0)} with an amount variance, "
                f"{result.get('missing_in_books_count', 0)} not in the books, "
                f"{result.get('not_in_26as_count', 0)} in the books but not in 26AS"
            ),
            # Anything unreported by a deductor is a warning regardless of the
            # amount variance — it is credit that cannot be claimed as things
            # stand (Rule 37BA(1)), not a bookkeeping difference.
            severity="success" if (
                result.get("mismatch_count", 0) == 0
                and result.get("missing_in_books_count", 0) == 0
                and result.get("not_in_26as_count", 0) == 0
            ) else "warning",
        )
        return api_response(True, {**result, "ca_review_required": True})
    except Exception as e:
        _logger.exception("Reconciliation failed")
        raise HTTPException(500, detail=str(e)) from e


@router.get("/claimable")
def get_claimable_credit(
    client_id: str,
    financial_year: FYLabel,
    current_user: dict = Depends(rbac("income_tax", "read")),
):
    """What the return may claim off Form 26AS for the year (IT-31).

    Rule 37BA(1) gives credit "on the basis of information relating to
    deduction of tax furnished by the deductor to the income-tax authority" —
    the deductor's own statement, which 26AS reproduces. So the claim comes off
    26AS and the books are the CHECK on it; a credit the books assert and 26AS
    does not report is exactly the one the rule does not allow, which is what
    the reconciliation's `unsupported_credit_paise` measures.

    FOUR FIGURES, because the return has four lines: TDS (Schedule TDS), TCS
    (Schedule TCS, §206C(4)), tax the client paid itself (Part C, its own
    line), and a refund already received (Part D, not a credit at all).
    Anything not booked FINAL at TRACES is reported separately and excluded —
    see domain/income_tax/claimable_credit.

    # CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT. This prefills a working paper;
    # nothing here files anything, and the CA may override every figure.
    """
    from domain.income_tax import act_2025_places
    from domain.income_tax.form26as_service import claimable_credit
    # Mount-guard-covered (required client_id query param); explicit so the
    # scope check is visible at the read.
    assert_client_access(current_user, client_id)
    return api_response(True, act_2025_places.say(claimable_credit(
        current_user["firm_id"], client_id, financial_year), financial_year))


@router.post("/uploads/{upload_id}/uploaded")
@audited("form_26as_upload", "mark_uploaded")
def mark_26as_uploaded(
    upload_id: str,
    current_user: dict = Depends(rbac("income_tax", "compute")),
):
    """Mark that CA has uploaded 26AS from TRACES portal."""
    # One resolver for both modes — the old mock branch read _MOCK_UPLOADS
    # directly and enforced neither firm nor assignment.
    upload = _assert_upload_scope(upload_id, current_user)
    # Was `action=..., metadata=...` — parameters log() does not have — so this
    # endpoint raised TypeError on EVERY call and has never once answered 200.
    timeline_service.log(
        client_id=upload.get("client_id", ""),
        firm_id=current_user["firm_id"],
        category="tax",
        title="Form 26AS uploaded",
        description=f"Form 26AS uploaded for FY {upload.get('financial_year')}",
        severity="info",
        entity_type="form_26as_upload",
        entity_id=upload_id,
    )
    return api_response(True, upload)

"""Document Intelligence v1 — Invoice PDF/Image upload and AI extraction.
Extracts vendor name, GSTIN, invoice number, date, tax values, total amount.
Creates a DRAFT purchase bill — human CA approval required before posting.
# CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT
"""
import logging

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from models.common import api_response
from core.permissions import rbac
from core.rate_limit import ai_limit
from core.uploads import read_limited
from core.authz import assert_client_access
from services.internal_client_service import assert_partner_for_internal_id
from domain.extraction_totals import check_totals
from domain.extraction_checks import check_supplier
from services.invoice_reading import (
    _upload_bill_document, _client_for_checks, _run_extraction, _estimate_confidence)

_logger = logging.getLogger("caflow.doc_intelligence_v1")

router = APIRouter(prefix="/api/document-intelligence-v1", tags=["document_intelligence_v1"])


# The document is NOT part of this prompt any more (ai-16): it travels in its own
# message, between markers the system message names as untrusted data
# (domain/ai/untrusted), so a file that says "ignore the above" is read as a
# file that says it.


@router.post("/extract-invoice")
def extract_invoice(
    file: UploadFile = File(...),
    client_id: str = Form(...),
    current_user: dict = Depends(rbac("document", "write")),
    _limit: None = Depends(ai_limit("extract")),
):
    """
    Upload invoice PDF or image. AI extracts fields and returns a DRAFT purchase bill payload.

    # CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT
    Human must review extracted data and call POST /api/purchase-bills to create the bill,
    or POST /api/purchase-bills/from-document to create draft directly.

    Returns:
      extracted data + requires_review: true flag always set.
    """
    # Client scope: multipart form client_id bypasses the central JSON guard, so
    # enforce internal-client (G1) + assignment (M2) here explicitly.
    assert_partner_for_internal_id(client_id, current_user)
    assert_client_access(current_user, client_id)
    # File size guard (10 MB)
    MAX_BYTES = 10 * 1024 * 1024
    # Bounded read (SECURITY-PRIVACY-20): it used to read the whole body and then
    # compare its length, so the cap protected nothing it was written to protect.
    content = read_limited(file, MAX_BYTES, message="File too large (max 10 MB)")

    content_type = (file.content_type or "").lower()
    filename = file.filename or ""

    # Retain the original file as ITC/audit evidence regardless of whether AI
    # extraction succeeds — CGST Rule 36(1) conditions ITC on possession of
    # the vendor's tax invoice, and extraction only ever reads the bytes into
    # memory. Best-effort: a storage failure must never block extraction or
    # manual bill entry.
    document_url = _upload_bill_document(content, content_type, filename, current_user.get("firm_id"), client_id)

    extracted, error, status_code = _run_extraction(
        content, content_type, filename,
        firm_id=current_user.get("firm_id"), user_id=current_user.get("id"))
    if error or extracted is None:
        # R2.8/F19: no more fabricated fallback data — surface the failure
        # honestly so the CA knows to enter the bill manually, instead of a
        # plausible-looking invoice silently flowing into the draft bill form.
        # The attachment (if it uploaded) is still worth returning — the CA
        # can enter the bill by hand and the original stays attached.
        raise HTTPException(status_code=status_code, detail={"message": error, "document_url": document_url} if document_url else error)

    # Does the reading add up? The five header figures are the model's reading
    # of five printed numbers whose relationship the document itself asserts,
    # and nothing checked it (PUR-21). Warns, never refuses — see
    # domain/extraction_totals.py for the tolerance and why.
    totals = check_totals(extracted)
    # And does the SUPPLIER it names exist, and is the tax the kind its place
    # gives (ai-02)? The GSTIN is fifteen characters the model typed, and the
    # editor then matches a vendor on it. Reports; refuses and rewrites nothing.
    supplier = check_supplier(
        extracted, _client_for_checks(client_id, current_user.get("firm_id")))
    return api_response(True, {
        "extracted": extracted,
        "confidence": _estimate_confidence(extracted, totals, supplier),
        "totals_check": totals,
        "supplier_check": supplier,
        "requires_review": True,  # CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT
        "client_id": client_id,
        "document_url": document_url,
    })



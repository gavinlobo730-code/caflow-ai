"""How one client's own invoices look and ask to be paid (POST-B-207).

A person who raises the client's invoices reads it. WHOM A CUSTOMER PAYS is set by whoever may change branding (a Partner, or somebody a Partner gave it to), as it is for the practice's own invoices (`branding:write`), and every
change is in the audit log with what it was before.
"""
import os

from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile
from fastapi.responses import Response

from core import db_provider
from core.authz import assert_client_access
from core.permissions import rbac
from core.uploads import accept_upload
from models.client_invoice_look import ClientInvoiceLookIn
from models.common import api_response
from services import client_invoice_look_service as looks
from services import invoice_pdf_service

router = APIRouter(prefix="/api/invoice-look", tags=["invoice_look"])
_db = db_provider.service_db


def _mock() -> bool:
    return not os.environ.get("SUPABASE_URL")


@router.get("")
def read_invoice_look(client_id: str = Query(...), current_user: dict = Depends(rbac("invoice", "read"))):
    """The client's look, the bank accounts it can choose from, and the fields its mail may use."""
    assert_client_access(current_user, client_id)
    if _mock():
        return api_response(True, {"look": {}, "has_logo": False, "accounts": [], "account_switched_off": False, "fields": [], "practice": None})
    return api_response(True, looks.look_for_the_screen(_db(), current_user["firm_id"], client_id))


@router.put("")
def save_invoice_look(payload: ClientInvoiceLookIn, client_id: str = Query(...), current_user: dict = Depends(rbac("branding", "write"))):
    assert_client_access(current_user, client_id)
    if _mock():
        return api_response(True, {"look": payload.model_dump(), "has_logo": False, "accounts": [], "account_switched_off": False, "fields": [], "practice": None})
    return api_response(True, looks.keep_look(_db(), current_user, client_id, payload.model_dump()))


@router.post("/logo")
def save_invoice_logo(client_id: str = Query(...), file: UploadFile = File(...), current_user: dict = Depends(rbac("branding", "write"))):
    """A PNG, JPEG or WebP picture of up to 2 MB, kept in the client's own private folder."""
    assert_client_access(current_user, client_id)
    logo = accept_upload(file, max_bytes=looks.LOGO_MAX_BYTES, allowed=looks.LOGO_TYPES, message="The logo can be 2 MB at most.")
    if _mock():
        return api_response(True, {"look": {}, "has_logo": True, "accounts": [], "account_switched_off": False, "fields": [], "practice": None})
    return api_response(True, looks.keep_logo(_db(), current_user, client_id, logo))


@router.delete("/logo")
def remove_invoice_logo(client_id: str = Query(...), current_user: dict = Depends(rbac("branding", "write"))):
    assert_client_access(current_user, client_id)
    if _mock():
        return api_response(True, {"look": {}, "has_logo": False, "accounts": [], "account_switched_off": False, "fields": [], "practice": None})
    return api_response(True, looks.keep_logo(_db(), current_user, client_id, None))


@router.get("/sample")
def sample_invoice(client_id: str = Query(...), current_user: dict = Depends(rbac("invoice", "read"))):
    """A made-up invoice in the client's saved look, marked as a sample. It is no document of the client's and is stored nowhere."""
    assert_client_access(current_user, client_id)
    if _mock():
        raise HTTPException(status_code=501, detail="PDF not available in mock mode")
    body = invoice_pdf_service.sample_sales_invoice(_db(), current_user["firm_id"], client_id)
    return Response(content=body, media_type="application/pdf", headers={"Content-Disposition": 'attachment; filename="sample-invoice.pdf"'})

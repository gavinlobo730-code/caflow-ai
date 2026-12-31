"""Purchase bills listed and opened, and the supplier's own paper behind one."""

import logging
from typing import Optional
from fastapi import HTTPException
from domain.purchases import supplier_date
from domain.gst import cess_in_force
from core.authz import assert_client_access
from core.exceptions import document_failure_detail, document_failure_status, log_door_failure
from core.storage_door import StoragePathRefused, storage_folder
from services.statement_currency import with_its_own_decimals
from core.query_day import query_day
from services import personal_data_access
from services.purchase_bills import bill_scope

_logger = logging.getLogger("caflow.purchase_bills")


# ---------------------------------------------------------------------------
# Endpoints
# ---------------------------------------------------------------------------
def list_purchase_bills(*, client_id: str, vendor_id: Optional[str], status: Optional[str], from_date: Optional[str], to_date: Optional[str], limit:
                        int, offset: int, current_user: dict):
    """List purchase bills with optional filters."""
    assert_client_access(current_user, client_id)
    from_date = query_day(from_date, "from_date")
    to_date = query_day(to_date, "to_date")
    try:

        from core.supabase_client import get_supabase
        db = get_supabase()
        q = db.table("purchase_bills").select("*").eq("firm_id", current_user["firm_id"]).eq("client_id", client_id).is_("deleted_at", None)
        if vendor_id:
            q = q.eq("vendor_id", vendor_id)
        if status:
            q = q.eq("status", status)
        if from_date:
            q = q.gte("bill_date", from_date)
        if to_date:
            q = q.lte("bill_date", to_date)
        resp = q.order("bill_date", desc=True).range(offset, offset + limit - 1).execute()
        return resp.data or []
    except HTTPException:
        raise
    except Exception as e:
        log_door_failure(_logger, e, "list_purchase_bills")
        raise HTTPException(status_code=document_failure_status(e), detail=document_failure_detail(e, action="list the purchase bills")) from e


def get_purchase_bill(*, bill_id: str, current_user: dict):
    """Get a purchase bill with line items."""
    bill_scope._assert_bill_scope(current_user, bill_id)
    try:

        from core.supabase_client import get_supabase
        db = get_supabase()
        resp = db.table("purchase_bills").select("*").eq("id", bill_id).eq("firm_id", current_user.get("firm_id")).is_("deleted_at", None).limit(1).execute()
        if not resp.data:
            raise HTTPException(status_code=404, detail=f"Purchase bill {bill_id} not found")
        bill = resp.data[0]
        lines_resp = db.table("purchase_bill_lines").select("*").eq("bill_id", bill_id).order("sort_order").execute()
        bill["lines"] = lines_resp.data or []
        bill["cess_notice"] = cess_in_force.for_document(supplier_date.document_day(bill), bill["lines"], cess_in_force.PURCHASE)
        return with_its_own_decimals(db, bill)
    except HTTPException:
        raise
    except Exception as e:
        log_door_failure(_logger, e, "get_purchase_bill")
        raise HTTPException(status_code=document_failure_status(e), detail=document_failure_detail(e, action="read the purchase bill")) from e


def get_purchase_bill_document_url(*, bill_id: str, current_user: dict):
    """Mint a fresh signed URL for the bill's attached original invoice.
    document_url on the bill is a private-bucket storage PATH, not a
    browser-openable URL — signed URLs expire, so one is generated on
    demand here rather than stored (mirrors routers/client_documents.py's
    get_download_url). 404 when no document is attached."""
    bill_scope._assert_bill_scope(current_user, bill_id)
    try:

        from core.supabase_client import get_supabase
        db = get_supabase()
        resp = db.table("purchase_bills").select("document_url, client_id").eq("id", bill_id).eq("firm_id", current_user.get("firm_id")).limit(1).execute()
        if not resp.data:
            raise HTTPException(status_code=404, detail=f"Purchase bill {bill_id} not found")
        path = resp.data[0].get("document_url")
        if not path:
            raise HTTPException(status_code=404, detail="No document attached to this bill")
        # Signed by the server, and only for a key under this bill's own firm and client folder: the column is writable over
        # PostgREST by an Executive, so a row can be made to name somebody else's object, and that one is a fixed 404.
        try:
            signed = storage_folder("Documents", current_user.get("firm_id"), resp.data[0].get("client_id")).create_signed_url(path, 3600)
        except StoragePathRefused as refused:
            raise HTTPException(status_code=404, detail="No document attached to this bill") from refused
        url = signed.get("signedURL") if isinstance(signed, dict) else None
        if not url:
            raise HTTPException(status_code=502, detail="Unable to generate a download link. Please try again.")
        # Who opened which document is kept (POST-B-008): recorded before the link leaves, or the link is not given.
        personal_data_access.record(current_user, kind="document", what="the purchase bill's attached document",
                                    route="/api/purchase-bills/{bill_id}/document-url", client_id=resp.data[0].get("client_id"),
                                    record_type="purchase_bill", record_id=bill_id)
        return {"url": url}
    except HTTPException:
        raise
    except Exception as e:
        log_door_failure(_logger, e, "get_purchase_bill_document_url")
        raise HTTPException(status_code=document_failure_status(e), detail=document_failure_detail(e, action="open the bill's document")) from e

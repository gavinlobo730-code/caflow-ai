"""A bill that may be a second copy of one already held, and what a supplier's earlier bills say about the one being typed."""

import logging
from typing import Optional
from fastapi import HTTPException
from dataclasses import asdict
from domain.purchases import near_duplicate
from core.authz import assert_client_access
from models.purchase_bill_requests import NearDuplicateProbeIn

_logger = logging.getLogger("caflow.purchase_bills")


def probe_near_duplicates(*, data: NearDuplicateProbeIn, current_user: dict):
    """Bills of this vendor the one being typed may be a second copy of.

    The same rule the create path applies, offered BEFORE the save so the CA
    can look at the other document while the form is still open. Read-only,
    and it never refuses anything: `domain/purchases/near_duplicate` carries
    the argument for warning rather than blocking.

    Deliberately a POST rather than a GET despite reading nothing: an invoice
    number is a document identifier that has no business in a URL, a query
    string or an access log, and the same reasoning already keeps
    `/tds-preview` a POST.
    """
    assert_client_access(current_user, data.client_id)
    try:
        from core.supabase_client import get_supabase
        found = _near_duplicates(
            get_supabase(), data.client_id, data.vendor_id,
            bill_no=data.bill_no, bill_date=data.bill_date,
            total_paise=data.total_paise)
        return {"checked": True, "near_duplicates": found}
    except HTTPException:
        raise
    except Exception as e:                                      # noqa: BLE001
        _logger.error("probe_near_duplicates: %s", e)
        raise HTTPException(status_code=500, detail="Could not check for similar bills.") from e


def vendor_history(*, client_id: str, vendor_id: str, hsn: Optional[list[str]], current_user: dict):
    """What this supplier's earlier bills say about the one being typed (ai-23).

    A proposal and nothing more: the expense account and the §17(5) treatment
    the firm gave this supplier's lines before — per HSN/SAC, falling back to the
    supplier as a whole — each with the evidence ("coded this way 3 of 3 times"),
    and a notice where earlier bills were assessed under a TDS section the
    supplier record no longer carries. Nothing is written and the editor applies
    a suggestion only on a click. `domain/purchases/bill_history` is the rule and
    `services/purchase_history_service` fetches; this decides nothing.

    Declared BEFORE `/{bill_id}`, which would otherwise take "vendor-history" as
    a bill id. A GET because it reads and writes nothing and carries no document
    identifier — unlike `/near-duplicates`, which takes an invoice number.
    """
    assert_client_access(current_user, client_id)
    try:
        from core.supabase_client import get_supabase
        from services import purchase_history_service
        return purchase_history_service.vendor_history(
            get_supabase(), current_user["firm_id"], client_id, vendor_id, hsn or [])
    except HTTPException:
        raise
    except Exception as e:                                      # noqa: BLE001
        _logger.error("vendor_history: %s", e)
        # A suggestion that could not be computed is silence, never a blocked bill.
        raise HTTPException(status_code=500, detail="Could not look up this supplier's earlier bills.") from e


def _duplicate_bill_id(db, client_id: str, vendor_id: str,
                       bill_no: Optional[str]) -> Optional[str]:
    """The id of a live bill already carrying this vendor's invoice number.

    Matched the way migration 313's unique index matches — case- and
    whitespace-insensitively, ignoring cancelled and soft-deleted bills, and
    ignoring a blank number. The index is the real guard and closes the direct
    PostgREST path too; this exists so the API can say something a CA can act
    on instead of surfacing a constraint name.

    The two must agree. If this is ever loosened without loosening the index,
    the CA gets a raw 23505; if the index is loosened without this, duplicates
    return. tests/test_no_duplicate_purchase_bill.py holds them together.
    """
    key = (bill_no or "").strip().lower()
    if not key or not client_id or not vendor_id:
        return None
    try:
        rows = (db.table("purchase_bills")
                .select("id, bill_no, status")
                .eq("client_id", client_id).eq("vendor_id", vendor_id)
                .neq("status", "cancelled").is_("deleted_at", "null")
                .execute().data) or []
    except Exception:                                           # noqa: BLE001
        # A failed lookup must not block a legitimate bill — the index still
        # refuses a real duplicate, and this only chooses the wording.
        return None
    for r in rows:
        if (r.get("bill_no") or "").strip().lower() == key:
            return r.get("id")
    return None


def _near_duplicates(db, client_id: str, vendor_id: str, *, bill_no,
                     bill_date, total_paise: int) -> list[dict]:
    """Live bills of the same vendor this one may be a second copy of.

    The EXACT check above refuses; this one only reports, and the difference
    is deliberate — see domain/purchases/near_duplicate for why two identical
    bills on one day are lawful and common. A failed lookup returns nothing:
    a warning that could not be computed must never block a legitimate bill.
    """
    if not client_id or not vendor_id:
        return []
    try:
        rows = (db.table("purchase_bills")
                .select("id, bill_no, bill_date, supplier_invoice_date, total_paise, status, deleted_at")
                .eq("client_id", client_id).eq("vendor_id", vendor_id)
                .neq("status", "cancelled").is_("deleted_at", "null")
                .order("bill_date", desc=True).limit(200)
                .execute().data) or []
    except Exception:                                           # noqa: BLE001
        return []
    return [asdict(n) for n in near_duplicate.near_duplicates(
        bill_no=bill_no, bill_date=bill_date,
        total_paise=int(total_paise or 0), existing=rows)]


def _duplicate_bill_message(bill_no: str, existing_id: str) -> str:
    return (
        f"Bill {bill_no} is already recorded against this vendor "
        f"(bill {existing_id}). Booking a supplier invoice twice double-counts "
        f"the expenditure, claims the input GST credit twice under CGST s.16, "
        f"and — where TDS was deducted — files the deductee twice. Open the "
        f"existing bill, or cancel it first if this one replaces it."
    )

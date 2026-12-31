"""Sales invoices listed and opened."""

import logging
from typing import Optional
from fastapi import HTTPException
from domain.gst import cess_in_force
from core.authz import assert_client_access
from services import supply_document_service
from domain.gst import ecommerce_operator, supply_classification
from services.statement_currency import with_its_own_decimals
from core.query_day import query_day
from services.sales_invoices import invoice_scope, supply_treatment

_logger = logging.getLogger("caflow.sales_invoices")


def _resolve_creator_name(db, invoice_id: str, created_by: Optional[str]) -> Optional[str]:
    """Best-effort display name for who created an invoice (detail view, UX only).
    Tries the users table by auth_user_id then id; falls back to the 'create'
    audit event's actor_email for legacy rows. Never raises."""
    try:
        if created_by:
            for col in ("auth_user_id", "id"):
                u = (
                    db.table("users").select("full_name,email")
                    .eq(col, created_by).limit(1).execute()
                )
                if u.data:
                    return u.data[0].get("full_name") or u.data[0].get("email")
        a = (
            db.table("audit_log").select("actor_email")
            .eq("entity_id", invoice_id).eq("action", "create")
            .order("created_at").limit(1).execute()
        )
        if a.data:
            return a.data[0].get("actor_email")
    except Exception as e:
        _logger.warning("creator name resolve skipped: %s", e)
    return None


def list_invoices(*, client_id: str, customer_id: Optional[str], status: Optional[str], date_from: Optional[str], date_to: Optional[str], from_date:
                  Optional[str], to_date: Optional[str], search: Optional[str], limit: int, offset: int, current_user: dict):
    """List sales invoices with optional filters. Soft-deleted drafts are excluded."""
    assert_client_access(current_user, client_id)
    date_from = query_day(date_from, "date_from")
    date_to = query_day(date_to, "date_to")
    from_date = query_day(from_date, "from_date")
    to_date = query_day(to_date, "to_date")
    try:
        # Support both date_from/date_to and from_date/to_date aliases
        effective_from = date_from or from_date
        effective_to = date_to or to_date

        from core.supabase_client import get_supabase
        db = get_supabase()
        # Tenant isolation: service-role bypasses RLS, so firm_id is the only guard
        # against a cross-tenant read via a guessed client_id (H15).
        q = (db.table("client_sales_invoices").select("*")
             .eq("firm_id", current_user.get("firm_id")).eq("client_id", client_id))
        if customer_id:
            q = q.eq("customer_id", customer_id)
        if status:
            q = q.eq("status", status)
        if effective_from:
            q = q.gte("invoice_date", effective_from)
        if effective_to:
            q = q.lte("invoice_date", effective_to)
        if search:
            q = q.ilike("invoice_no", f"%{search}%")
        # Exclude soft-deleted drafts (migration 100).
        q = q.is_("deleted_at", None)
        resp = q.order("invoice_date", desc=True).range(offset, offset + limit - 1).execute()
        invoices = resp.data or []

        # Batch-fetch lines for the whole page in ONE query (was N+1 — audit H19):
        # 51 queries per 50-row page → 2. Group in Python.
        inv_ids = [inv["id"] for inv in invoices]
        lines_by_inv: dict[str, list] = {}
        if inv_ids:
            lr = (db.table("client_sales_invoice_lines").select("*")
                  .in_("sales_invoice_id", inv_ids).order("sort_order").execute().data) or []
            for l in lr:
                lines_by_inv.setdefault(l.get("sales_invoice_id"), []).append(l)
        for inv in invoices:
            inv["lines"] = lines_by_inv.get(inv["id"], [])

        return invoices
    except Exception as e:
        # Full exception + traceback go to server logs only; client sees a generic message. Nothing in the `try` raises an error
        # status of its own (the client is asked before it), so this is the one answer a failure here can have.
        _logger.error("list_invoices failed: %s", e, exc_info=True)
        raise HTTPException(status_code=500, detail="Unable to complete invoice operation. Please try again.") from e


def _as_its_own_page_shows_it(invoice: dict, lines: list, *, db=None, firm_id: Optional[str] = None) -> dict:
    """One invoice with its lines and everything the server says of it, each notice null where there is nothing to say (`models/money_answers.SalesInvoiceDetail`)."""
    shown = {**invoice, "lines": lines, "customers": invoice.get("customers")}
    treatment = supply_treatment._gst_treatment(shown)
    return {
        **shown,
        "eway_assessment": supply_treatment._eway_assessment(lines),
        "gst_treatment": treatment,
        "cess_notice": cess_in_force.for_document(shown.get("invoice_date"), lines),
        "classification_notice": supply_classification.classification_notice_for(shown),
        "operator_notice": ecommerce_operator.notice_for(shown),
        "document_notice": supply_document_service.question_for(db, str(firm_id), shown),
        "irn_assessment": supply_treatment._irn_assessment(shown, treatment, db, firm_id),
        # Resolve a human "Created By" for the detail view (UX only). Prefer the
        # users table; fall back to the create event in the audit trail (covers
        # invoices created before created_by was captured). Never fatal.
        "created_by_name": _resolve_creator_name(db, str(shown["id"]), shown.get("created_by")),
    }


def get_invoice(*, invoice_id: str, current_user: dict):
    """Get a single invoice with its line items."""
    invoice_scope._assert_invoice_scope(current_user, invoice_id)
    try:

        from core.supabase_client import get_supabase
        db = get_supabase()
        resp = (
            db.table("client_sales_invoices")
            .select("*, customers(id,name,email,gstin,phone)")
            .eq("id", invoice_id)
            .eq("firm_id", current_user.get("firm_id"))
            .is_("deleted_at", None)
            .limit(1)
            .execute()
        )
        if not resp.data:
            raise HTTPException(status_code=404, detail=f"Invoice {invoice_id} not found")
        invoice = resp.data[0]
        lines_resp = (
            db.table("client_sales_invoice_lines")
            .select("*")
            .eq("sales_invoice_id", invoice_id)
            .order("sort_order")
            .execute()
        )
        shown = _as_its_own_page_shows_it(invoice, lines_resp.data or [], db=db, firm_id=current_user.get("firm_id"))
        return with_its_own_decimals(db, shown)
    except HTTPException:
        raise
    except Exception as e:
        # Full exception + traceback go to server logs only; client sees a generic message.
        _logger.error("get_invoice failed: %s", e, exc_info=True)
        raise HTTPException(status_code=500, detail="Unable to complete invoice operation. Please try again.") from e

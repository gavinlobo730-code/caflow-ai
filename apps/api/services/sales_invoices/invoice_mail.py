"""The invoice's PDF, and the mails that carried it to the customer."""

import logging
from datetime import datetime, timezone
from fastapi import HTTPException
from models.common import api_response
from core.db_provider import privileged_for
from services.audit_service import log_event
from services.email_service import GENERIC_SEND_FAILURE_MESSAGE
from domain.day_text import day_text
from domain.money_sentence import rupee_text
from models.sales_invoice_requests import _SendInvoiceBody
from services.sales_invoices import invoice_scope

_logger = logging.getLogger("caflow.sales_invoices")


def download_sales_invoice_pdf(*, invoice_id: str, current_user: dict):
    """Download a GST tax invoice PDF for a client_sales_invoice."""
    invoice_scope._assert_invoice_scope(current_user, invoice_id)
    from fastapi.responses import Response
    from services.invoice_pdf_service import get_sales_invoice_pdf
    firm_id = current_user.get("firm_id", "")
    try:
        pdf_bytes, filename = get_sales_invoice_pdf(invoice_id, firm_id)
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e)) from e
    except HTTPException:
        raise
    except Exception as e:
        _logger.error("download_sales_invoice_pdf %s: %s", invoice_id, e)
        raise HTTPException(status_code=500, detail="PDF generation failed") from e
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


def _do_send_invoice(invoice_id: str, body: _SendInvoiceBody, current_user: dict) -> dict:
    """
    Core send logic shared by /send and /resend.
    Creates a new invoice_deliveries row on every call — re-send always appends,
    preserving the full delivery history. Returns the standard API response dict.
    """
    from core.supabase_client import get_supabase
    from services.invoice_pdf_service import get_sales_invoice_pdf
    from services.client_invoice_look_service import wording_of
    from services.email_service import send_fee_invoice_to_client, send_invoice_to_customer

    db = get_supabase()
    firm_id     = current_user.get("firm_id", "")
    actor_id    = current_user.get("auth_user_id")
    actor_email = current_user.get("email")

    # 1. Load invoice — must belong to this firm
    inv_resp = (
        db.table("client_sales_invoices")
        .select("*, customers(id,name,email)")
        .eq("id", invoice_id)
        .eq("firm_id", firm_id)
        .maybe_single()
        .execute()
    )
    if not inv_resp.data:
        raise HTTPException(status_code=404, detail="Invoice not found")
    inv      = inv_resp.data
    customer = inv.get("customers") or {}

    # 2. Status guard: only issued invoices may be sent
    status = inv.get("status", "")
    if status == "draft":
        raise HTTPException(status_code=422, detail="Issue the invoice before sending it")
    if status == "cancelled":
        raise HTTPException(status_code=422, detail="Cannot send a cancelled invoice")

    # 3. Resolve destination email
    to_email = body.to_email or customer.get("email")
    if not to_email:
        raise HTTPException(
            status_code=422,
            detail="No email address available — add one to the customer record or provide it in the request",
        )

    # 4. Validate email format
    try:
        from email_validator import validate_email as _ve
        _ve(to_email, check_deliverability=False)
    except HTTPException:
        raise
    except Exception as _cause:
        raise HTTPException(status_code=422, detail=f"Invalid email address: {to_email}") from _cause

    # 5. Create delivery record (status=sending). Written with the privileged client (POST-A-008, the payment and delivery records):
    # both routes asked the person's invoice permission and that the invoice is a client's they may act for.
    delivery = (
        privileged_for(db).table("invoice_deliveries")
        .insert({
            "firm_id":       firm_id,
            "client_id":     inv["client_id"],
            "invoice_id":    invoice_id,
            "sent_to":       to_email,
            "sent_by_id":    actor_id,
            "sent_by_email": actor_email,
            "status":        "sending",
        })
        .execute()
    ).data[0]
    delivery_id = delivery["id"]

    # 6. Generate PDF
    try:
        pdf_bytes, pdf_filename = get_sales_invoice_pdf(invoice_id, firm_id)
    except HTTPException:
        raise
    except Exception as e:
        _logger.error("PDF gen failed for invoice %s: %s", invoice_id, e)
        privileged_for(db).table("invoice_deliveries").update({
            "status":        "failed",
            "error_message": f"PDF generation failed: {str(e)[:200]}",
        }).eq("id", delivery_id).eq("firm_id", firm_id).eq("client_id", inv["client_id"]).execute()
        raise HTTPException(status_code=500, detail="PDF generation failed") from e

    # 7. WHOSE INVOICE THIS IS, for the email body.
    #
    # THE CLIENT'S, NOT THE PRACTICE'S (no finding; found building SALES-13).
    # This mail carries a CLIENT's sales invoice to that client's CUSTOMER —
    # the PDF has refused the practice's name, logo and bank details since
    # `build_sales_invoice_pdf` was written, and the covering email was still
    # saying "Invoice INV/001 from Sharma & Co" and "Regards, Sharma & Co" to
    # somebody who bought goods from Acme Traders. It misstates who supplied,
    # and it tells the customer who their supplier's accountant is.
    #
    # `legal_name` first, then `client_name`: the same preference
    # `invoice_pdf_service._client_party(legal_name_first=True)` applies to
    # this very document, because Rule 46(b) wants the name the registration
    # is held in and the covering mail must agree with the invoice it carries.
    #
    # `email` rides on the same read (practice_management-04): it is the
    # CLIENT's contact address, the Reply-To of this mail, so a customer who
    # answers the invoice reaches the supplier who issued it. The client's
    # name is the From display name, but only where there IS one — the neutral
    # "Your supplier" is body text and is never put on a header.
    supplier_row = (
        db.table("clients").select("legal_name, client_name, email, is_internal")
        .eq("id", inv["client_id"]).eq("firm_id", firm_id)
        .maybe_single().execute()
    ).data or {}
    real_supplier_name = (supplier_row.get("legal_name")
                          or supplier_row.get("client_name"))
    firm_name = real_supplier_name or "Your supplier"

    # 8. Send via Resend
    letter = {
        "to": to_email, "firm_name": firm_name, "invoice_no": inv["invoice_no"], "invoice_date": str(inv["invoice_date"])[:10],
        "due_date": str(inv["due_date"])[:10] if inv.get("due_date") else None, "total_paise": inv.get("total_paise", 0),
        "pdf_bytes": pdf_bytes, "pdf_filename": pdf_filename, "sender_name": real_supplier_name, "reply_to": supplier_row.get("email"),
    }
    if supplier_row.get("is_internal"):
        # The practice's own fee invoice: the supplier IS the practice, so its own wording opens the mail (POST-A-960).
        success, provider_id = send_fee_invoice_to_client(client_name=customer.get("name") or "Client", firm_id=firm_id, **letter)
    else:
        opening = wording_of(db, firm_id, str(inv["client_id"]), {
            "customer_name": customer.get("name"), "business_name": real_supplier_name, "invoice_number": inv["invoice_no"],
            "invoice_amount": rupee_text(int(inv.get("total_paise") or 0)), "due_date": day_text(inv["due_date"]) if inv.get("due_date") else None})
        success, provider_id = send_invoice_to_customer(customer_name=customer.get("name") or "Customer", opening=opening, **letter)

    # 9. Update delivery status
    now_iso = datetime.now(timezone.utc).isoformat()
    update_data: dict = {"status": "sent" if success else "failed"}
    if provider_id:
        update_data["provider_message_id"] = provider_id
    if success:
        update_data["sent_at"] = now_iso
    else:
        update_data["error_message"] = GENERIC_SEND_FAILURE_MESSAGE
    privileged_for(db).table("invoice_deliveries").update(update_data).eq("id", delivery_id).eq(
        "firm_id", firm_id).eq("client_id", inv["client_id"]).execute()

    # 10. Audit log
    log_event(
        firm_id, "sales_invoice", invoice_id, "send",
        actor_id=actor_id, actor_email=actor_email,
        metadata={
            "sent_to":     to_email,
            "delivery_id": delivery_id,
            "status":      update_data["status"],
        },
    )

    if not success:                 # the attempt is kept as a failed delivery above, and the person is told it did not go
        raise HTTPException(status_code=502, detail=GENERIC_SEND_FAILURE_MESSAGE)
    final = (
        db.table("invoice_deliveries").select("*").eq("id", delivery_id).maybe_single().execute()
    ).data
    return api_response(True, final)


def send_invoice(*, invoice_id: str, body: _SendInvoiceBody, current_user: dict):
    """Send an issued sales invoice PDF to the customer by email. Creates a delivery record."""
    invoice_scope._assert_invoice_scope(current_user, invoice_id)
    try:
        return _do_send_invoice(invoice_id, body, current_user)
    except HTTPException:
        raise
    except Exception as e:
        _logger.error("send_invoice %s: %s", invoice_id, e)
        raise HTTPException(status_code=500, detail="Unable to send invoice. Please try again.") from e


def resend_invoice(*, invoice_id: str, body: _SendInvoiceBody, current_user: dict):
    """Re-send an invoice PDF — identical to /send but semantically a resend. Always appends a new delivery record."""
    invoice_scope._assert_invoice_scope(current_user, invoice_id)
    try:
        return _do_send_invoice(invoice_id, body, current_user)
    except HTTPException:
        raise
    except Exception as e:
        _logger.error("resend_invoice %s: %s", invoice_id, e)
        raise HTTPException(status_code=500, detail="Unable to resend invoice. Please try again.") from e


def list_invoice_deliveries(*, invoice_id: str, current_user: dict):
    """List all delivery attempts for an invoice, newest first."""
    invoice_scope._assert_invoice_scope(current_user, invoice_id)
    try:
        from core.supabase_client import get_supabase
        db = get_supabase()
        firm_id = current_user.get("firm_id", "")
        # Verify invoice belongs to this firm before returning delivery records
        exists = (
            db.table("client_sales_invoices")
            .select("id")
            .eq("id", invoice_id)
            .eq("firm_id", firm_id)
            .maybe_single()
            .execute()
        ).data
        if not exists:
            raise HTTPException(status_code=404, detail="Invoice not found")
        rows = (
            db.table("invoice_deliveries")
            .select("*")
            .eq("invoice_id", invoice_id)
            .order("created_at", desc=True)
            .execute()
        ).data or []
        return rows
    except HTTPException:
        raise
    except Exception as e:
        _logger.error("list_invoice_deliveries %s: %s", invoice_id, e)
        raise HTTPException(status_code=500, detail="Unable to fetch delivery history. Please try again.") from e


# ---------------------------------------------------------------------------
# Phase 4.2 — Payment Reminders (collections only — posts no journal, changes
# no accounting figure; reminders reuse invoice_deliveries with kind='reminder').
# ---------------------------------------------------------------------------
def remind_invoice(*, invoice_id: str, current_user: dict):
    """Manually send an overdue-payment reminder (with the invoice PDF) to the
    customer. Allowed for any overdue invoice; bypasses the automatic cadence but
    never sends before the invoice is due. Records the send in invoice_deliveries."""
    invoice_scope._assert_invoice_scope(current_user, invoice_id)
    from services import collections_service
    try:
        result = collections_service.send_invoice_reminder(
            current_user.get("firm_id", ""), invoice_id,
            actor_id=current_user.get("auth_user_id"))
        return result
    except HTTPException:
        raise
    except Exception as e:
        _logger.error("remind_invoice %s: %s", invoice_id, e)
        raise HTTPException(status_code=500, detail="Unable to send reminder. Please try again.") from e


def list_invoice_reminders(*, invoice_id: str, current_user: dict):
    """List all reminder sends for an invoice, newest first (kind='reminder')."""
    invoice_scope._assert_invoice_scope(current_user, invoice_id)
    from services import collections_service
    try:
        rows = collections_service.invoice_reminder_history(current_user.get("firm_id", ""), invoice_id)
        return rows
    except HTTPException:
        raise
    except Exception as e:
        _logger.error("list_invoice_reminders %s: %s", invoice_id, e)
        raise HTTPException(status_code=500, detail="Unable to fetch reminder history. Please try again.") from e

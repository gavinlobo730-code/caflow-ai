"""The printed credit note or debit note a client gives its customer (POST-A-922).

CGST s.34(1) and (3) have a registered person issue a credit or debit note to the recipient, and Rule 53(1A) lists what it holds. The product numbered, posted and
returned them, and there was nothing to give the customer. The page is `invoice_pdf_service.build_note_pdf`; this reads the note, its lines, both parties and the
invoice it corrects, each under the firm and the note's own client.

A note is in the currency of its invoice (POST-A-585), and the page is in rupees as the invoice's own is: its lines are converted by the header's rate and the line under
the figures says what the note comes to in that currency.
"""
from __future__ import annotations

from typing import Any, Optional

from fastapi import HTTPException
from fastapi.responses import Response

from core.supabase_client import get_supabase
from domain.currency.document_currency import document_currency_from_row
from domain.currency.lines_in_rupees import in_rupees, is_foreign
from domain.money_text import minor_units_text
from services import invoice_pdf_service as pdf

STILL_A_DRAFT = "Issue the note first. A draft has no number of its own yet, and nothing has been posted for it."


def _credit_note(db, note_id: str, firm_id: str) -> tuple[Optional[dict], list[dict]]:
    row = db.table("credit_notes").select("*").eq("id", note_id).eq("firm_id", firm_id).is_("deleted_at", None).maybe_single().execute()
    note = getattr(row, "data", None)
    if not note:
        return None, []
    lines = db.table("credit_note_lines").select("*").eq("credit_note_id", note_id).order("sort_order").execute().data or []
    return {**note, "invoice_no": note.get("credit_note_no"), "invoice_date": note.get("credit_note_date")}, lines


def _debit_note(db, note_id: str, firm_id: str) -> tuple[Optional[dict], list[dict]]:
    row = db.table("sales_debit_notes").select("*").eq("id", note_id).eq("firm_id", firm_id).is_("deleted_at", None).maybe_single().execute()
    note = getattr(row, "data", None)
    if not note:
        return None, []
    lines = db.table("sales_debit_note_lines").select("*").eq("debit_note_id", note_id).order("sort_order").execute().data or []
    return {**note, "invoice_no": note.get("debit_note_no"), "invoice_date": note.get("debit_note_date")}, lines


def _in_its_invoices_currency(db, note: dict) -> Optional[str]:
    if not is_foreign(note):
        return None
    c = document_currency_from_row(db, note)
    return (f"In {c.currency}, the currency of the invoice it corrects: {minor_units_text(int(note.get('txn_total') or 0), c.minor_unit)} {c.currency}. "
            f"The figures above are in rupees, at that invoice's rate of Rs. {c.rate.normalize():f} to 1 {c.currency}.")


def _one(query) -> dict[str, Any]:
    return getattr(query.maybe_single().execute(), "data", None) or {}


def get_note_pdf(kind: str, note_id: str, firm_id: str) -> tuple[bytes, str]:
    """(pdf bytes, file name). `kind` is "credit" or "debit". THE CALLER HAS ASKED whether the person may act on the note's client. A missing note, and a note whose
    client is not there to read, answer in the words the note's own screen uses."""
    missing = HTTPException(status_code=404, detail="Credit note not found" if kind == "credit" else "Debit note not found")
    db = get_supabase()
    note, lines = (_credit_note if kind == "credit" else _debit_note)(db, note_id, firm_id)
    if note is None:
        raise missing
    if note.get("status") == "draft":
        raise HTTPException(status_code=422, detail=STILL_A_DRAFT)
    client_id = str(note.get("client_id"))
    client = _one(db.table("clients").select(
        "id,client_name,legal_name,trade_name,gstin,pan,address_line1,address_line2,city,state,pincode,state_code,gst_registration_type").eq("id", client_id).eq("firm_id", firm_id))
    if not client:
        raise missing
    customer = _one(db.table("customers").select("id,name,gstin,pan,address,state_code,city,state,pincode")
                    .eq("id", note.get("customer_id")).eq("firm_id", firm_id).eq("client_id", client_id))
    against = _one(db.table("client_sales_invoices").select("invoice_no,invoice_date,supply_state_code,delivery_address")
                   .eq("id", note["sales_invoice_id"]).eq("firm_id", firm_id).eq("client_id", client_id)) if note.get("sales_invoice_id") else {}
    supplier = pdf._supplier_under_registration(db, firm_id, client, note.get("registration_gstin"))
    body = pdf.build_note_pdf(kind, {**note, "amount_paise": note.get("taxable_amount_paise", 0), "supply_state_code": against.get("supply_state_code"), "lines": in_rupees(note, lines),
                                     "billed_in": _in_its_invoices_currency(db, note)},
                              supplier, customer, against)
    number = str(note.get("invoice_no") or note_id).replace("/", "-")
    return body, f"{kind}-note-{number}.pdf"


def note_pdf_response(kind: str, note_id: str, firm_id: str) -> Response:
    body, name = get_note_pdf(kind, note_id, firm_id)
    return Response(content=body, media_type="application/pdf", headers={"Content-Disposition": f'attachment; filename="{name}"'})

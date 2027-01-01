"""A draft sales debit note: its lines worked, its number taken and the note stored. Issuing it is a person's act and is the route's."""
from __future__ import annotations

import logging
from datetime import datetime, timezone
from decimal import Decimal
from typing import Optional
from fastapi import HTTPException
from models.common import api_response
from domain.gst import compensation_cess
from domain.gst.uqc import recorded as unit_recorded
from services import note_kinds, note_money
from core.authz import assert_client_access
from services import named_row_ownership
from services import document_registration
from services import tax_heads_service
from services import income_ledger
from services.line_item_ownership import ItemOwner, check as check_items_are_the_clients
from services.period_validation_service import period_validation_service
from services import period_lock_service
from core.ist_clock import fy_code
from models.sales_debit_notes import SalesDebitNoteIn

_logger = logging.getLogger("caflow.sales_debit_notes")


def _next_sdn_seq(db, firm_id: str, client_id: str, fy: str) -> int:
    from services.numbering import next_sequence
    return next_sequence(db, "sales_debit_notes", f"SDN-{fy}-",
                         firm_id=firm_id, client_id=client_id)


def _compute_line_gst(taxable: int, gst_rate_bps: int, is_interstate: bool) -> tuple[int, int, int]:
    if is_interstate:
        return 0, 0, (taxable * gst_rate_bps) // 10000
    # Full tax first, then split (SGST carries any odd paise) — matches the
    # sales-side fix in routers/sales_invoices.py.
    full_gst = (taxable * gst_rate_bps) // 10000
    cgst = full_gst // 2
    return cgst, full_gst - cgst, 0


def _compute_lines(lines_data: list, is_interstate: bool, owner: Optional[ItemOwner] = None):
    # Every line names an item of the note's own client (POST-A-246); None means there is no catalogue to read.
    check_items_are_the_clients(owner, lines_data)
    computed, total_taxable, total_cgst, total_sgst, total_igst = [], 0, 0, 0, 0
    for ln in lines_data:
        ln = ln if isinstance(ln, dict) else ln.model_dump()
        qty = ln.get("quantity", 1)
        rate_paise = int(ln.get("rate_paise", 0))
        gst_rate_bps = int(ln.get("gst_rate_bps") or 0)
        if not gst_rate_bps and ln.get("gst_rate_percent"):
            gst_rate_bps = int(round(float(ln.get("gst_rate_percent")) * 100))
        taxable = int(Decimal(str(qty)) * rate_paise)
        cgst, sgst, igst = _compute_line_gst(taxable, gst_rate_bps, is_interstate)
        # Compensation cess on the SAME value of supply the three heads are charged on, by the one derivation every line table
        # that carries it uses (migration 615): a note adjusts a document whose lines were charged that way.
        cess = compensation_cess.line_columns(ln, taxable_paise=taxable, quantity=qty)
        total_taxable += taxable; total_cgst += cgst; total_sgst += sgst; total_igst += igst
        computed.append({
            "description": ln.get("description", ""), "hsn_sac": ln.get("hsn_sac", ""),
            "quantity": qty, "unit": unit_recorded(ln.get("unit")), "rate_paise": rate_paise, "gst_rate_bps": gst_rate_bps,
            "taxable_amount_paise": taxable, "cgst_paise": cgst, "sgst_paise": sgst,
            "igst_paise": igst, **cess,
            "line_total_paise": taxable + cgst + sgst + igst + cess["cess_paise"],
            "service_catalogue_id": ln.get("service_catalogue_id"),
            "cost_centre_id": ln.get("cost_centre_id"),
            "charge_kind": ln.get("charge_kind"),     # the invoice's freight, packing or insurance, corrected (POST-B-199)
        })
    return computed, total_taxable, total_cgst, total_sgst, total_igst


def create_sales_debit_note(data: SalesDebitNoteIn, current_user: dict):
    """Create a DRAFT sales debit note. Never auto-posts — a human must issue it."""
    try:
        data = data.model_dump()
        firm_id = current_user.get("firm_id")
        client_id = data["client_id"]
        assert_client_access(current_user, client_id)
        from core.supabase_client import get_supabase
        db = get_supabase()
        # THE CUSTOMER IS THIS CLIENT'S (POST-A-338): the foreign key is not client-aware.
        named_row_ownership.customer_is_the_clients(db, firm_id, client_id, data["customer_id"])
        named_row_ownership.note_invoice_is_its_customers(db, firm_id, client_id, data)   # the invoice it debits is this customer's (POST-A-553)
        is_interstate = tax_heads_service.of_a_new_note(db, firm_id or "", client_id, side="sale", data=data)
        computed, *_ = _compute_lines(
            data.get("lines", []), is_interstate,
            owner=ItemOwner.live(firm_id or "", client_id))
        period_validation_service.validate_posting_date(firm_id or "", data["debit_note_date"])
        # ...and not inside a period whose GSTR-1 has already been filed. The FY
        # lock above is the CA's own switch; this is the portal's. §34(3) makes a
        # debit note a declaration in the return for the month it is issued in,
        # and a filed return can no longer take one (CGST §37) — the increase
        # goes in a later period's amendment tables.
        from core.supabase_client import get_supabase
        period_lock_service.assert_open(
            get_supabase(), firm_id or "", client_id, data["debit_note_date"], outward=True)
        # The FY of the NUMBER comes from the DOCUMENT'S OWN DATE, not from
        # today (SALES-24). A March-dated document keyed in April used to be
        # numbered into next year's series and sat out of order in the year it
        # belongs to; the lock and period checks above used the document date
        # correctly all along. core.ist_clock.fy_code also fixes the second
        # half of the same line: `datetime.now(timezone.utc)` is still on
        # 31 March between 00:00 and 05:30 IST on 1 April.
        fy = fy_code(data["debit_note_date"])
        # What it comes to, in rupees and in the invoice's own currency where that is another (POST-A-585).
        money = note_money.for_a_new_note(get_supabase(), note_kinds.SALES_DEBIT_NOTE, firm_id or "", client_id, data, computed)

        payload = {
            "firm_id": firm_id, "client_id": client_id, "customer_id": data["customer_id"],
            "sales_invoice_id": data.get("sales_invoice_id"),
            "debit_note_date": data["debit_note_date"], "reason": data.get("reason", ""),
            "notes": data.get("notes"),
            "is_interstate": is_interstate, **money,
            "status": "draft", "created_at": datetime.now(timezone.utc).isoformat(),
        }

        from core.supabase_client import get_supabase
        from services.numbering import insert_numbered_document_with_lines
        # WHICH REGISTRATION ISSUES IT (POST-B-091): the invoice's, for a note against one; the one chosen, for a note against none.
        payload["registration_gstin"] = document_registration.for_note(
            db, firm_id or "", client_id, original_table=document_registration.SALES_INVOICE, original_id=data.get("sales_invoice_id"),
            chosen=data.get("registration_gstin"), on=data["debit_note_date"], note="debit note").stored
        # The ledger each line adds to: the invoice's own, unless the line says another (POST-B-177).
        income_ledger.put_on(db, firm_id or "", client_id, computed, data.get("lines", []), invoice_id=data.get("sales_invoice_id"))
        sdn = insert_numbered_document_with_lines(
            db, "sales_debit_notes", payload, "debit_note_no",
            lambda s: f"SDN-{fy}-{s:04d}",
            lambda: _next_sdn_seq(db, firm_id, client_id, fy),
            "sales_debit_note_lines", computed, "debit_note_id")
        return api_response(True, {**sdn, "lines": computed})
    except HTTPException:
        raise
    except Exception as e:
        _logger.error("create_sales_debit_note: %s", e)
        raise HTTPException(status_code=500, detail="Unable to complete debit note operation. Please try again.") from e

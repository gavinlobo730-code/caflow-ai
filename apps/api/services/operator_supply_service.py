"""Credit and debit notes on a sale made through an e-commerce operator who pays its tax (POST-B-094)."""
from __future__ import annotations

from fastapi import HTTPException

from domain.gst import ecommerce_operator
from domain.money_sentence import rupee_text


def refuse_tax_the_operator_pays(db, note: dict) -> None:
    """422 where a note about to be issued carries GST and its invoice is one the operator pays the tax on.

    That invoice charged the customer no tax, so a credit note has none to give back (CGST Act s.34(1), "the tax charged in that tax invoice") and
    a debit note would charge through this client a tax s.9(5) puts on the operator. A note names its invoice under its own firm and client."""
    tax = sum(int(note.get(f"{h}_paise") or 0) for h in ("igst", "cgst", "sgst"))
    if not tax or not note.get("sales_invoice_id"):
        return
    rows = (db.table("client_sales_invoices").select("invoice_no, ecommerce_supply").eq("id", note["sales_invoice_id"])
            .eq("firm_id", note.get("firm_id")).eq("client_id", note.get("client_id")).limit(1).execute().data) or []
    if rows and rows[0].get("ecommerce_supply") == ecommerce_operator.PAYS_TAX:
        raise HTTPException(status_code=422, detail=(
            f"This note carries {rupee_text(tax)} of GST, but the e-commerce operator pays the tax on invoice {rows[0].get('invoice_no') or ''} (CGST Act "
            "section 9(5)), so that invoice charged none. Set the note's line rates to 0%."))

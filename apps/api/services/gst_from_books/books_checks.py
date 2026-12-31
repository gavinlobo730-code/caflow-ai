"""A transaction's GSTN category, and the period's live e-invoice records held against the GSTR-1 the books build."""

from __future__ import annotations


from typing import Optional
from fastapi import HTTPException
from models.gst_period import PeriodMMYYYY
from core.authz import assert_client_access
from domain.gst.classifier import TransactionForClassification, classify_transactions
from models.gst_requests import TransactionClassifyRequest
from services.gst_from_books import books_registration


def classify_invoices(*, req: TransactionClassifyRequest, current_user: dict):
    """Classify transactions into GSTN invoice categories.

    Returns classification for each transaction_id.
    Frontend should persist gst_invoice_category back to Supabase.
    """
    txns = [
        TransactionForClassification(
            id=r.get("id", ""),
            transaction_type=r.get("transaction_type", "sales_invoice"),
            party_gstin=r.get("party_gstin"),
            is_interstate=bool(r.get("is_interstate", False)),
            taxable_amount_paise=int(r.get("taxable_amount_paise", 0)),
            supply_type=r.get("supply_type", "taxable"),
            invoice_type=r.get("invoice_type", "Regular"),
            place_of_supply=r.get("place_of_supply"),
            invoice_value_paise=(int(r.get("taxable_amount_paise", 0) or 0)
                             + int(r.get("cgst_paise", 0) or 0)
                             + int(r.get("sgst_paise", 0) or 0)
                             + int(r.get("igst_paise", 0) or 0)
                             + int(r.get("cess_paise", 0) or 0)
                             + int(r.get("round_off_paise", 0) or 0)),
            transaction_date=r.get("transaction_date"),
        )
        for r in req.transactions
    ]
    results = classify_transactions(txns)
    counts: dict[str, int] = {}
    for cat in results.values():
        counts[cat.value] = counts.get(cat.value, 0) + 1

    return {
        "results": {k: v.value for k, v in results.items()},
        "counts": counts,
        "total": len(results),
    }


def gstr1_irn_check(*, client_id: str, period: PeriodMMYYYY, gstin: Optional[str], current_user: dict):
    """The period's live IRN records against the GSTR-1 the books build for it (POST-A-066): every IRN recorded as live for an
    invoice this return does not declare, with the reason (cancelled in the books, a draft, a carried-over document, another
    period, not declared as a B2B supply or an export, or no invoice at all), and every record whose invoice number or date is
    not its invoice's. The converse, an invoice that owes an IRN and has none, is the missing-IRN list. It reads and reports;
    nothing reaches the IRP or the portal.

    # CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT
    """
    assert_client_access(current_user, client_id)
    from core.supabase_client import get_supabase
    from services import irn_return_check_service
    db = get_supabase()
    firm_id = current_user.get("firm_id")
    reg = books_registration._client_registration(db, firm_id, client_id, gstin)
    try:
        return irn_return_check_service.check(
            db, firm_id, client_id, period, reg.gstin, reg.filing_frequency)
    except ValueError as ve:
        raise HTTPException(status_code=422, detail=str(ve)) from ve

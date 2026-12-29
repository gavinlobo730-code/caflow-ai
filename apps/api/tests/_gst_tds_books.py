"""A client registered to deduct GST from its suppliers beside its ordinary registrations, for the tests of POST-B-102's second half. Not a test."""
from __future__ import annotations

from datetime import date

import services.gst_tds_credit_service as credits_
import services.gst_tds_service as service
from tests.e2e_harness import FakeDB, seed_standard_coa, wire_e2e

FIRM, CLIENT, OTHER = "FIRM-T", "CLI-T", "CLI-OTHER"
MH, KA, DEDUCTOR = "27AAAAA0000A1Z2", "29AAAAA0000A1ZY", "27AAAAA0000A1DB"
SCRAP_DEALER, FAR_DEALER = "27CCCCC2222C1Z8", "29DDDDD3333D1ZP"
AUGUST, SEPTEMBER, OCTOBER = "082026", "092026", "102026"


def a_client_that_deducts(monkeypatch, *, deducts_on="metal_scrap") -> FakeDB:
    db = FakeDB()
    wire_e2e(monkeypatch, db, [service, credits_])
    monkeypatch.setenv("SUPABASE_URL", "test://db")
    for module in (service, credits_):
        monkeypatch.setattr(module, "ist_today", lambda: date(2026, 10, 8))
    db.seed("firms", {"id": FIRM, "name": "F", "locked_financial_years": []})
    for client in (CLIENT, OTHER):
        db.seed("clients", {"id": client, "firm_id": FIRM, "client_name": "A Ltd", "legal_name": "A Limited", "gstin": MH if client == CLIENT else None, "state_code": "27"})
    for gstin, kind in ((KA, "regular"), (DEDUCTOR, "tds_deductor")):
        db.seed("client_gst_registrations", {"firm_id": FIRM, "client_id": CLIENT, "gstin": gstin, "state_code": gstin[:2], "registration_type": kind, "filing_frequency": "monthly", "trade_name": None,
                                             "effective_from": None, "effective_to": None, "deleted_at": None, "composition_category": None,
                                             "deducts_on": deducts_on if kind == "tds_deductor" else None})
    for vendor, name, gstin in (("V-1", "Bharat Scrap", SCRAP_DEALER), ("V-2", "Kaveri Metals", FAR_DEALER), ("V-3", "Roadside", None)):
        db.seed("vendors", {"id": vendor, "firm_id": FIRM, "client_id": CLIENT, "name": name, "gstin": gstin})
    db.seed("customers", {"id": "C-1", "firm_id": FIRM, "client_id": CLIENT, "name": "Public Works"})
    seed_standard_coa(db, FIRM, CLIENT)
    return db


def a_bill(db, bill_id, *, day="2026-09-10", rupees=4_00_000, inter=False, hsn="72044900", vendor="V-1", under=None, rcm=False, status="received", rate=1800, client=CLIENT, **more) -> dict:
    tax = rupees * rate // 100
    heads = {"igst_paise": tax, "cgst_paise": 0, "sgst_paise": 0} if inter else {"igst_paise": 0, "cgst_paise": tax // 2, "sgst_paise": tax // 2}
    row = db.seed("purchase_bills", {
        "id": bill_id, "firm_id": FIRM, "client_id": client, "vendor_id": vendor, "registration_gstin": under, "bill_no": f"SC/{bill_id}", "our_reference": f"PB/{bill_id}", "bill_date": day,
        "supplier_invoice_date": None, "status": status, "is_opening": False, "is_reverse_charge": rcm, "is_interstate": inter, "taxable_amount_paise": rupees * 100, **heads,
        "total_paise": rupees * 100 + tax, "net_payable_paise": rupees * 100 + tax, "paid_paise": 0, "txn_currency": "INR", "deleted_at": None, **more})
    db.seed("purchase_bill_lines", {"bill_id": bill_id, "hsn_sac": hsn, "gst_rate_bps": rate, "taxable_amount_paise": rupees * 100})
    return row


def month(db, period=SEPTEMBER) -> dict:
    return service.month_answer(db, FIRM, CLIENT, DEDUCTOR, period)


def deduct(db, bill_id, *, on="2026-09-12", liable=None) -> dict:
    return service.deduct_from_a_bill(db, FIRM, CLIENT, DEDUCTOR, bill_id, on=on, liable_paise=liable, by="U-1")


def filed(db, period=SEPTEMBER, on="2026-10-08") -> dict:
    return service.record_the_month_filed(db, FIRM, CLIENT, DEDUCTOR, period, filed_on=on, arn="AA270926000001A", by="U-1")


def said_again(db, ids, *, on="2026-10-05", vendor="V-1", number="SC/B1", dated="2026-09-10", value=4_72_000_00, inter=False, liable=3_00_000_00) -> dict:
    return service.say_a_filed_row_again(db, FIRM, CLIENT, DEDUCTOR, ids, on=on, vendor_id=vendor, number=number, dated=dated, value_paise=value, inter_state=inter, liable_paise=liable, by="U-1")

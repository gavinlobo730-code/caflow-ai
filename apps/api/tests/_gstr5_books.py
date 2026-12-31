"""A non-resident taxable person registered in Maharashtra from 10 August 2026, and one busy month of it, for the tests of POST-A-966. Not a test."""
from __future__ import annotations

from datetime import date

import services.gst_exception_service as exceptions
import services.gst_filing_record_service as filing_record
import services.gst_return_service as grs
import services.gstr5_service as service
from tests.e2e_harness import FakeDB, seed_standard_coa, wire_e2e

FIRM, CLIENT = "FIRM-5", "CLI-5"
NRTP, BUYER_KA, BUYER_MH = "27AAAAA0000A1Z2", "29DDDDD3333D1ZP", "27CCCCC2222C1Z8"
SEPTEMBER, OCTOBER, NOVEMBER = "092026", "102026", "112026"
LAKH = 1_00_000_00


def a_non_resident(monkeypatch, *, today=date(2026, 10, 10), kind="non_resident_taxable_person", began="2026-09-01", ended=None) -> FakeDB:
    db = FakeDB()
    wire_e2e(monkeypatch, db, [service, grs, exceptions, filing_record])
    monkeypatch.setenv("SUPABASE_URL", "test://db")
    monkeypatch.setattr(service, "ist_today", lambda: today)
    db.seed("firms", {"id": FIRM, "name": "F", "locked_financial_years": []})
    db.seed("clients", {"id": CLIENT, "firm_id": FIRM, "client_name": "Helvetia", "legal_name": "Helvetia Trading AG", "gstin": NRTP, "state_code": "27", "is_internal": False, "deleted_at": None,
                        "gst_registration_type": kind, "gst_registration_date": began, "gst_registration_end_date": ended, "financial_year_start": "2026-04-01"})
    for who, gstin, state in (("KA", BUYER_KA, "29"), ("MH", BUYER_MH, "27"), ("WALKIN", None, "27")):
        db.seed("customers", {"id": who, "firm_id": FIRM, "client_id": CLIENT, "name": who, "gstin": gstin, "state_code": state, "is_active": True})
    db.seed("vendors", {"id": "V", "firm_id": FIRM, "client_id": CLIENT, "name": "Advocate", "gstin": BUYER_MH})
    seed_standard_coa(db, FIRM, CLIENT)
    return db


def _tax(taxable, inter, rate):
    tax = taxable * rate // 100
    return {"igst_paise": tax, "cgst_paise": 0, "sgst_paise": 0} if inter else {"igst_paise": 0, "cgst_paise": tax // 2, "sgst_paise": tax // 2}


def sale(db, no, taxable, *, to="WALKIN", inter=False, day="2026-09-15", rate=18, supply="taxable", rcm=False, place=None, **more) -> dict:
    heads = _tax(taxable, inter, rate if supply == "taxable" else 0)
    return db.seed("client_sales_invoices", {"id": no, "firm_id": FIRM, "client_id": CLIENT, "customer_id": to, "invoice_no": no, "invoice_date": day, "status": "issued", "supply_type": supply,
                                             "invoice_type": "Regular", "is_reverse_charge": rcm, "is_interstate": inter, "supply_state_code": place or ("29" if inter else "27"), "deleted_at": None,
                                             "is_opening": False, "taxable_amount_paise": taxable, **heads, "cess_paise": 0, "total_paise": taxable + sum(heads.values()), "registration_gstin": None, **more})


def credit_note(db, no, taxable, against, *, to="KA", inter=True, day="2026-09-25", rate=18) -> dict:
    heads = _tax(taxable, inter, rate)
    return db.seed("credit_notes", {"id": no, "firm_id": FIRM, "client_id": CLIENT, "customer_id": to, "credit_note_no": no, "credit_note_date": day, "status": "issued", "sales_invoice_id": against,
                                    "is_interstate": inter, "supply_state_code": "29" if inter else "27", "taxable_amount_paise": taxable, **heads, "cess_paise": 0,
                                    "total_paise": taxable + sum(heads.values()), "registration_gstin": None, "deleted_at": None})


def bill(db, no, taxable, *, rcm=False, day="2026-09-12", rate=18, lines=True) -> dict:
    heads = _tax(taxable, False, rate)
    row = db.seed("purchase_bills", {"id": no, "firm_id": FIRM, "client_id": CLIENT, "vendor_id": "V", "registration_gstin": None, "bill_no": no, "bill_date": day, "status": "received", "is_opening": False,
                                     "is_reverse_charge": rcm, "is_interstate": False, "taxable_amount_paise": taxable, **heads, "cess_paise": 0, "ineligible_itc_igst_paise": 0,
                                     "ineligible_itc_cgst_paise": 0, "ineligible_itc_sgst_paise": 0, "ineligible_itc_cess_paise": 0, "txn_currency": "INR", "deleted_at": None})
    if lines:
        db.seed("purchase_bill_lines", {"bill_id": no, "gst_rate_bps": rate * 100, "taxable_amount_paise": taxable, **heads, "cess_paise": 0, "hsn_sac": "998211"})
    return row


def bill_of_entry(db, no, *, day="2026-09-05", assessable=8 * LAKH, customs=80_000_00, surcharge=8_000_00, igst=1_59_840_00, blocked=0, port="INNSA1", **more) -> dict:
    return db.seed("bills_of_entry", {"id": f"BE-{no}", "firm_id": FIRM, "client_id": CLIENT, "be_number": no, "be_date": day, "port_code": port, "vendor_id": None, "purchase_bill_id": None,
                                      "assessable_value_paise": assessable, "basic_customs_duty_paise": customs, "social_welfare_surcharge_paise": surcharge, "other_duty_paise": 0, "igst_paise": igst,
                                      "cess_paise": 0, "ineligible_igst_paise": blocked, "ineligible_cess_paise": 0, "is_sez": False, "status": "posted", "is_deferred": False, "deleted_at": None, **more})


def a_busy_september(db) -> None:
    """Every table the form has, and each kind of sale it has none for."""
    sale(db, "S-1", 10 * LAKH, to="KA", inter=True)
    sale(db, "S-2", 2 * LAKH, to="MH")
    sale(db, "S-3", 1_50_000_00, inter=True)
    sale(db, "S-4", 50_000_00, inter=True)
    sale(db, "S-5", 40_000_00)
    credit_note(db, "CN-1", 1 * LAKH, "S-1")
    sale(db, "S-6", 5 * LAKH, inter=True, supply="zero_rated", place="96")
    sale(db, "S-7", 10_000_00, supply="exempt")
    sale(db, "S-8", 60_000_00, to="MH", rcm=True)
    bill_of_entry(db, "7654321")
    bill(db, "LAW-1", 50_000_00, rcm=True)
    bill(db, "RENT-1", 30_000_00)


def month(db, period=SEPTEMBER) -> dict:
    return service.month_answer(db, FIRM, CLIENT, NRTP, period)


def filed(db, period=SEPTEMBER, on=date(2026, 10, 10)) -> dict:
    return service.record_filed(db, FIRM, CLIENT, NRTP, period, filed_on=on, arn="AA270926000001A", by="U-1")

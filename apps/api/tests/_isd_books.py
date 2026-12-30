"""A client with an Input Service Distributor and three ordinary registrations, for the tests of POST-B-102. Not a test."""
from __future__ import annotations

from datetime import date

import services.gst_return_service as grs
import services.isd_records_service as records
import services.isd_service as service
from tests.e2e_harness import FakeDB, seed_standard_coa, wire_e2e

FIRM, CLIENT, OTHER = "FIRM-I", "CLI-I", "CLI-OTHER"
MH, ISD, KA, GJ = "27AAAAA0000A1Z2", "27AAAAA0000A2Z1", "29AAAAA0000A1ZY", "24AAAAA0000A1Z8"
MAY, JUNE = "052026", "062026"
HEAD_LEDGERS = (("gst_input_igst", "Input IGST"), ("gst_input_cgst", "Input CGST"), ("gst_input_sgst", "Input SGST"))


def a_client_with_a_distributor(monkeypatch, *, ledger_per_head: bool = False) -> FakeDB:
    db = FakeDB()
    wire_e2e(monkeypatch, db, [grs, service])
    monkeypatch.setenv("SUPABASE_URL", "test://db")
    for module in (records, service):
        monkeypatch.setattr(module, "ist_today", lambda: date(2026, 10, 8))
    db.seed("firms", {"id": FIRM, "name": "F", "locked_financial_years": []})
    for client in (CLIENT, OTHER):
        db.seed("clients", {"id": client, "firm_id": FIRM, "client_name": "A Ltd", "legal_name": "A Limited", "gstin": MH if client == CLIENT else None, "state_code": "27",
                            "address_line1": "1 Main Road", "city": "Mumbai", "state": "Maharashtra", "pincode": "400001"})
    for gstin, kind in ((ISD, "input_service_distributor"), (KA, "regular"), (GJ, "regular")):
        db.seed("client_gst_registrations", {"firm_id": FIRM, "client_id": CLIENT, "gstin": gstin, "state_code": gstin[:2], "registration_type": kind, "filing_frequency": "monthly",
                                             "trade_name": None, "address_line1": f"Office {gstin[:2]}", "address_line2": None, "city": "City", "pincode": "100001", "effective_from": None,
                                             "effective_to": None, "notes": None, "created_at": "2026-04-01T00:00:00+00:00", "deleted_at": None, "composition_category": None})
    db.seed("vendors", {"id": "V-1", "firm_id": FIRM, "client_id": CLIENT, "name": "Airtel", "gstin": "27CCCCC2222C1Z8", "state_code": "27"})
    seed_standard_coa(db, FIRM, CLIENT)
    if ledger_per_head:
        db._tables["chart_of_accounts"] = [r for r in db.rows("chart_of_accounts") if r["system_account_key"] != "gst_input"]
        for key, name in HEAD_LEDGERS:
            db.seed("chart_of_accounts", {"firm_id": FIRM, "client_id": CLIENT, "system_account_key": key, "account_name": name, "account_type": "Asset", "is_active": True})
    return db


def turned_over(db, year="2025-26", **by_state) -> None:
    """turned_over(db, MH=.., KA=.., GJ=..) in rupees."""
    for name, rupees in by_state.items():
        records.record_an_isd_recipients_year(db, FIRM, CLIENT, recipient={"MH": MH, "KA": KA, "GJ": GJ}[name], place=None, financial_year=year, turnover_paise=rupees * 100,
                                              quarters=(None,) * 4, operating=True, by="U-1")


def a_bill(db, bill_id, *, under=ISD, day="2026-05-10", rupees=1_00_000, inter=False, blocked=False, rcm=False, status="received", sac="9984", vendor="V-1", **more) -> dict:
    tax = rupees * 18
    heads = {"igst_paise": tax, "cgst_paise": 0, "sgst_paise": 0} if inter else {"igst_paise": 0, "cgst_paise": tax // 2, "sgst_paise": tax // 2}
    off = {f"ineligible_itc_{h}_paise": heads[f"{h}_paise"] if blocked else 0 for h in ("igst", "cgst", "sgst")}
    row = db.seed("purchase_bills", {
        "id": bill_id, "firm_id": FIRM, "client_id": CLIENT, "vendor_id": vendor, "registration_gstin": under, "bill_no": f"INV-{bill_id}", "our_reference": f"PB/{bill_id}",
        "bill_date": day, "supplier_invoice_date": None, "status": status, "cancelled_at": None, "is_opening": False, "is_reverse_charge": rcm, "is_interstate": inter,
        "taxable_amount_paise": rupees * 100, **heads, "cess_paise": 0, **off, "ineligible_itc_cess_paise": 0, "total_paise": rupees * 100 + tax, "net_payable_paise": rupees * 100 + tax,
        "deleted_at": None, **more})
    db.seed("purchase_bill_lines", {"bill_id": bill_id, "hsn_sac": sac, "gst_rate_bps": 1800, "taxable_amount_paise": rupees * 100, **heads, "cess_paise": 0, "itc_eligible": not blocked})
    return row


def a_suppliers_note(db, note_id, *, bill, day="2026-05-20", rupees=10_000, inter=False, rise=False, under=ISD, rcm=False) -> dict:
    """The supplier's credit note (a purchase return in these books), or with `rise` its debit note."""
    tax = rupees * 18
    heads = {"igst_paise": tax, "cgst_paise": 0, "sgst_paise": 0} if inter else {"igst_paise": 0, "cgst_paise": tax // 2, "sgst_paise": tax // 2}
    table, no, on, parent = (("purchase_credit_notes", "credit_note_no", "credit_note_date", "credit_note_id") if rise
                             else ("debit_notes", "debit_note_no", "debit_note_date", "debit_note_id"))
    row = db.seed(table, {"id": note_id, "firm_id": FIRM, "client_id": CLIENT, "vendor_id": "V-1", "purchase_bill_id": bill, no: f"N-{note_id}", on: day, "status": "issued",
                          "is_reverse_charge": rcm, "registration_gstin": under, "taxable_amount_paise": rupees * 100, **heads, "cess_paise": 0, "ineligible_itc_igst_paise": 0,
                          "ineligible_itc_cgst_paise": 0, "ineligible_itc_sgst_paise": 0, "ineligible_itc_cess_paise": 0, "deleted_at": None})
    db.seed("purchase_credit_note_lines" if rise else "debit_note_lines",
            {parent: note_id, "hsn_sac": "9984", "gst_rate_bps": 1800, "taxable_amount_paise": rupees * 100, **heads, "cess_paise": 0, "itc_eligible": True})
    return row


def used_by(db, source_id, *recipients, kind="bill") -> dict:
    return records.record_who_used_an_isd_service(db, FIRM, CLIENT, ISD, source_kind=kind, source_id=source_id, to_all=not recipients, recipients=recipients, by="U-1")


def month(db, period=MAY) -> dict:
    return records.isd_month_on_screen(db, FIRM, CLIENT, ISD, period)


def issue(db, period=MAY, dated="2026-05-31", also=()) -> dict:
    return service.issue_isd_month(db, FIRM, CLIENT, ISD, period, dated=dated, also=also, by="U-1")


def filed(db, period=MAY, on="2026-06-12") -> dict:
    return records.record_an_isd_month_filed(db, FIRM, CLIENT, ISD, period, filed_on=on, arn="AA270526000001A", by="U-1")

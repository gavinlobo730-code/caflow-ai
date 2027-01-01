"""A client that sells scrap and collects tax from its buyers, for the tests of POST-A-590. Not a test."""
from __future__ import annotations

from datetime import date
from types import SimpleNamespace

import routers.sales_invoices as si
import services.tcs_service as tcs
from models.invoices import InvoiceLineIn, SalesInvoiceIn, TcsIn
from tests.e2e_harness import FakeDB, seed_standard_coa, wire_e2e

FIRM, CLIENT = "FIRM-C", "CLI-C"
CALLER = {"firm_id": FIRM, "id": "u", "auth_user_id": "auth", "email": "ca@f.test", "role": "Partner"}
WHO = SimpleNamespace(tan="PNES12345B", name="Shree Scrap Traders", pan="AAPFU0939F", address="12 Station Road, Pune")
SCRAP = TcsIn(kind="scrap")


def a_client_that_collects(monkeypatch, today=date(2026, 12, 20)) -> FakeDB:
    db = FakeDB()
    wire_e2e(monkeypatch, db, [si, tcs])
    monkeypatch.setenv("SUPABASE_URL", "test://db")
    monkeypatch.setattr(tcs, "ist_today", lambda: today)
    db.seed("clients", {"id": CLIENT, "firm_id": FIRM, "client_name": "Shree Scrap Traders", "gstin": "27AAAAA0000A1Z2", "financial_year_start": "2026-04-01"})
    for key, name, pan in (("FOUNDRY", "Kaveri Foundry", "AAPFU0939F"), ("LIMITED", "Apex Alloys Limited", "AAACA1234B"), ("NOPAN", "Roadside Dealer", None),
                           ("ASHA", "Asha Kulkarni", "ABCPK1234L")):
        db.seed("customers", {"id": key, "firm_id": FIRM, "client_id": CLIENT, "name": name, "pan": pan, "is_active": True, "opening_balance_paise": 0})
    seed_standard_coa(db, FIRM, CLIENT)
    db.seed("service_catalogue", {"id": "SVC", "firm_id": FIRM, "client_id": CLIENT, "name": "MS scrap", "kind": "good"})
    return db


def a_draft(number, *, to="FOUNDRY", on="2026-10-12", rupees=1_00_000, tcs=SCRAP, **more) -> dict:
    """An invoice of one line at 18% GST, as the API answers it."""
    line = InvoiceLineIn(description="MS scrap", quantity=1, rate_paise=rupees * 100, gst_rate_percent=18.0, service_catalogue_id="SVC", hsn_sac="7204", unit="KGS")
    said = si.create_invoice(SalesInvoiceIn(client_id=CLIENT, customer_id=to, invoice_no=number, invoice_date=on, supply_state_code="27", lines=[line], tcs=tcs, **more), CALLER)
    assert said["success"] is True, said
    return said["data"]


def issued(db, number, **more) -> dict:
    draft = a_draft(number, **more)
    said = si.issue_invoice(draft["id"], CALLER)
    assert said["success"] is True, said
    return stored(db, draft["id"])


def stored(db, invoice_id) -> dict:
    return next(r for r in db.rows("client_sales_invoices") if r["id"] == invoice_id)


def challan(db, rupees, *, on="2026-11-05", quarter="Q3", no="00091", section="206C", **more) -> dict:
    return db.seed("tds_challans", {"firm_id": FIRM, "client_id": CLIENT, "challan_no": no, "bsr_code": "0510308", "payment_date": on, "financial_year": "2026-27",
                                    "quarter": quarter, "section": section, "tds_paise": rupees * 100, "surcharge_paise": 0, "interest_paise": 0, "penalty_paise": 0,
                                    "total_paise": rupees * 100, "minor_head": "200", "status": "deposited", "journal_entry_id": None, **more})

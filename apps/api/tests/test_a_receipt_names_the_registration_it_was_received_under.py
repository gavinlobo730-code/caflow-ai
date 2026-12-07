"""A receipt names the GST registration it was received under, and each registration's GSTR-1 Table 11 declares its own advances
(POST-B-091: `services/receipt_service.py`, `services/gst_advance_service.table_11_sections`, migration 795).

THE RULES UNDER TEST
    * a receipt stores the registration chosen (none: the main one), and a GSTIN the client does not hold is refused;
    * Table 11A for a registration declares the advances it received, and not another registration's;
    * an advance adjusted against an invoice another registration issued is not counted as adjusted and is named (whether one
      registration may adjust its advance against another's invoice was read on 7-12-2026: CGST s. 25(4) and s. 31(3)(e), POST-A-608).
"""
from __future__ import annotations

import pytest
from fastapi import HTTPException

import services.gst_advance_service as adv
import services.gst_registration_scope as scope
import services.gst_return_service as grs
from tests.e2e_harness import FakeDB, wire_e2e

FIRM, CLIENT, PERIOD = "FIRM-RC", "CLI-RC", "062025"
MAIN, KA, NOBODYS = "27AAAAA0000A1Z2", "29AAAAA0000A1Z5", "24AAPFU0939F1ZX"


@pytest.fixture
def db(monkeypatch):
    d = FakeDB()
    wire_e2e(monkeypatch, d, [adv, grs])
    monkeypatch.setenv("SUPABASE_URL", "test://db")
    d.seed("clients", {"id": CLIENT, "firm_id": FIRM, "gstin": MAIN, "state_code": "27", "financial_year_start": "2025-04-01",
                       "gst_advance_tax_applicable": True})
    d.seed("client_gst_registrations", {"firm_id": FIRM, "client_id": CLIENT, "gstin": KA, "state_code": "29",
                                        "registration_type": "regular", "filing_frequency": "monthly", "deleted_at": None})
    d.seed("customers", {"id": "CUST", "firm_id": FIRM, "client_id": CLIENT, "name": "Acme", "state_code": "27", "is_active": True})
    return d


def _advance(db, no, gstin=None, **over):
    row = {"firm_id": FIRM, "client_id": CLIENT, "customer_id": "CUST", "receipt_no": no, "receipt_date": "2025-06-10",
           "amount_paise": 1_18_000, "unallocated_paise": 1_18_000, "gst_rate_bps": 1800, "place_of_supply": "27",
           "is_interstate": False, "registration_gstin": gstin}
    row.update(over)
    return db.seed("receipts", row)


def _declared(db, gstin):
    with scope.for_gstin(db, FIRM, CLIENT, gstin):
        return adv.table_11_sections(db, FIRM, CLIENT, PERIOD)


def test_each_registrations_table_11a_declares_its_own_advances(db):
    _advance(db, "R-MAIN")
    _advance(db, "R-KA", KA, amount_paise=2_36_000, unallocated_paise=2_36_000)
    main, ka = _declared(db, MAIN), _declared(db, KA)
    assert main["paise"]["at"] and ka["paise"]["at"]
    assert sum(v for v in main["paise"]["at"].values() if isinstance(v, int)) != sum(
        v for v in ka["paise"]["at"].values() if isinstance(v, int)), "two different advances, not the same two in both"
    assert _declared(db, MAIN)["at"] != _declared(db, KA)["at"]


def test_an_advance_adjusted_against_another_registrations_invoice_is_named_and_not_counted(db):
    receipt = _advance(db, "R-KA", KA, receipt_date="2025-05-10")
    db.seed("client_sales_invoices", {"id": "INV-MH", "firm_id": FIRM, "client_id": CLIENT, "customer_id": "CUST", "invoice_no": "MH-9",
                                      "registration_gstin": None, "invoice_date": "2025-06-12", "status": "issued"})
    db.seed("receipt_allocations", {"receipt_id": receipt["id"], "sales_invoice_id": "INV-MH", "allocated_paise": 1_18_000,
                                    "created_at": "2025-06-12T06:00:00+00:00", "is_voided": False})
    ka = _declared(db, KA)
    assert ka["txpd"] == [], "not adjusted in Table 11B"
    [gap] = [g for g in ka["gaps"] if g["kind"] == "TABLE_11B"]
    # Read 7-12-2026 (POST-A-608): each registration a distinct person, and a refund voucher where no supply is made.
    assert "MH-9" in gap["reason"] and "CGST s. 25(4)" in gap["reason"] and "s. 31(3)(e)" in gap["reason"]
    import pathlib, re
    act = re.sub(r"\s+", " ", (pathlib.Path(__file__).resolve().parents[3] / "docs" / "compliance" / "sources" / "gst-acts" /
                               "cgst-act-2017-sections-25-31.txt").read_text(encoding="utf-8"))
    assert "in respect of each such registration, be treated as distinct persons for the purposes of this Act" in act
    assert "the said registered person may issue to the person who had made the payment, a refund voucher" in act


def test_a_receipt_stores_the_registration_chosen_and_refuses_one_not_held(db):
    from services import document_registration as docreg
    assert docreg.choose(db, FIRM, CLIENT, KA, on="2025-06-10").stored == KA
    assert docreg.choose(db, FIRM, CLIENT, None, on="2025-06-10").stored is None
    with pytest.raises(HTTPException):
        docreg.choose(db, FIRM, CLIENT, NOBODYS, on="2025-06-10")
    import inspect
    import services.receipt_service as rs
    src = inspect.getsource(rs)
    assert src.count('"registration_gstin": document_registration.choose(') == 2, "the rupee and the foreign receipt both name it"

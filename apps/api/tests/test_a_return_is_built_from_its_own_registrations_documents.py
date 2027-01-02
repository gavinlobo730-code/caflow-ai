"""A GST return for one of a client's registrations is built from the documents recorded under it (POST-B-091:
`services/gst_registration_scope.py`, `services/gst_return_service.py`).

THE RULES UNDER TEST
    * GSTR-1 and GSTR-3B for a registration declare its own invoices, notes and bills; a document with none named is the main
      registration's (and, for a client with no main GSTIN, the first additional registration's).
    * What names no registration (here: the ITC reversal register and bank lines declaring GST) is in the main registration's GSTR-3B
      and not in another's, and the other's return says so.
    * The books-against-ledger check of a client with several registrations compares all of the client's documents with the ledger,
      and says so, on every registration's return; a client with one registration is checked as before, with no such note.
    * The GSTR-3B drill-down for a registration lists the documents its own return declares.
    * A build outside any registration (no scope) reads every document, as before.
"""
from __future__ import annotations

import pytest

import services.gst_registration_scope as scope
import services.gst_return_service as grs
from domain.gst import registrations as reg
from tests.e2e_harness import FakeDB, seed_standard_coa, wire_e2e

FIRM, CLIENT, PERIOD = "FIRM-S", "CLI-S", "062025"
MAIN, KA = "27AAAAA0000A1Z2", "29AAAAA0000A1Z5"


def _invoice(no, gstin=None, *, inter=False, day="2025-06-10"):
    tax = {"cgst_paise": 0, "sgst_paise": 0, "igst_paise": 18_000} if inter else {"cgst_paise": 9_000, "sgst_paise": 9_000, "igst_paise": 0}
    return {"firm_id": FIRM, "client_id": CLIENT, "customer_id": "CUST", "registration_gstin": gstin, "invoice_no": no,
            "invoice_date": day, "status": "issued", "taxable_amount_paise": 100_000, **tax, "total_paise": 118_000,
            "is_interstate": inter, "supply_state_code": "27", "supply_type": "taxable", "invoice_type": "Regular",
            "is_reverse_charge": False, "deleted_at": None}


def _bill(no, gstin=None):
    return {"firm_id": FIRM, "client_id": CLIENT, "vendor_id": "VEND", "registration_gstin": gstin, "bill_no": no,
            "bill_date": "2025-06-11", "status": "received", "taxable_amount_paise": 50_000, "cgst_paise": 4_500,
            "sgst_paise": 4_500, "igst_paise": 0, "total_paise": 59_000, "net_payable_paise": 59_000, "is_interstate": False,
            "is_reverse_charge": False, "deleted_at": None}


@pytest.fixture
def db(monkeypatch):
    d = FakeDB()
    wire_e2e(monkeypatch, d, [grs])
    monkeypatch.setenv("SUPABASE_URL", "test://db")
    d.seed("firms", {"id": FIRM, "name": "F", "locked_financial_years": []})
    d.seed("clients", {"id": CLIENT, "firm_id": FIRM, "gstin": MAIN, "state_code": "27", "financial_year_start": "2025-04-01",
                       "gst_registration_type": "regular", "gst_filing_frequency": "monthly"})
    d.seed("client_gst_registrations", {"firm_id": FIRM, "client_id": CLIENT, "gstin": KA, "state_code": "29",
                                        "registration_type": "regular", "filing_frequency": "monthly", "deleted_at": None})
    d.seed("customers", {"id": "CUST", "firm_id": FIRM, "client_id": CLIENT, "name": "Acme", "gstin": "27BBBBB1111B1ZN",
                         "state_code": "27", "is_active": True})
    d.seed("vendors", {"id": "VEND", "firm_id": FIRM, "client_id": CLIENT, "name": "Supplier", "gstin": "27CCCCC2222C1Z5",
                       "state_code": "27"})
    seed_standard_coa(d, FIRM, CLIENT)
    d.seed("client_sales_invoices", _invoice("MH-1"))
    d.seed("client_sales_invoices", _invoice("KA-1", KA, inter=True))
    d.seed("purchase_bills", _bill("B-MH"))
    d.seed("purchase_bills", _bill("B-KA", KA))
    return d


def _b2b(out):
    return sorted(inv["inum"] for b in out["payload"].get("b2b", []) for inv in b["inv"])


def test_gstr1_declares_each_registrations_own_invoices(db):
    assert _b2b(grs.gstr1_from_books(db, FIRM, CLIENT, PERIOD, MAIN)) == ["MH-1"]
    assert _b2b(grs.gstr1_from_books(db, FIRM, CLIENT, PERIOD, KA)) == ["KA-1"]


def test_gstr3b_declares_each_registrations_own_supplies_and_credit(db):
    main = grs.gstr3b_from_books(db, FIRM, CLIENT, PERIOD, MAIN)
    ka = grs.gstr3b_from_books(db, FIRM, CLIENT, PERIOD, KA)
    osup = lambda r: r["payload"]["sup_details"]["osup_det"]
    itc_other = lambda r: [x for x in r["payload"]["itc_elg"]["itc_avl"] if x["ty"] == "OTH"][0]
    assert (osup(main)["camt"], osup(main)["iamt"]) == (90, 0), "the main registration's intra-State invoice alone"
    assert (osup(ka)["camt"], osup(ka)["iamt"]) == (0, 180), "the Karnataka registration's inter-State invoice alone"
    assert itc_other(main)["camt"] == itc_other(ka)["camt"] == 45, "each registration's own bill, not both"
    assert main["registration_caveat"] is None
    assert MAIN in ka["registration_caveat"] and "do not record a registration yet" in ka["registration_caveat"]


def test_the_ledger_check_of_a_client_with_several_registrations_is_the_clients_and_says_so(db):
    for gstin in (MAIN, KA):
        rec = grs.gstr3b_from_books(db, FIRM, CLIENT, PERIOD, gstin)["reconciliation"]
        assert rec["scope"] == "client" and rec["scope_note"] == scope.LEDGER_IS_THE_CLIENTS
        assert rec["output_gst"]["books_paise"] == 9_000 * 2 + 18_000, "every registration's invoices, against the one ledger"
        one = grs.gstr1_from_books(db, FIRM, CLIENT, PERIOD, gstin)["reconciliation"]
        assert one["scope"] == "client" and one["net_output_gst"]["books_paise"] == 36_000


def test_a_client_with_one_registration_is_checked_as_before(db):
    db.table("client_gst_registrations").delete().eq("gstin", KA).execute()
    db.table("client_sales_invoices").delete().eq("invoice_no", "KA-1").execute()
    rec = grs.gstr3b_from_books(db, FIRM, CLIENT, PERIOD, MAIN)["reconciliation"]
    assert "scope" not in rec and rec["output_gst"]["books_paise"] == 18_000


def test_the_drill_down_lists_the_documents_its_own_return_declares(db):
    main = grs.gstr3b_detail(db, FIRM, CLIENT, PERIOD, "3.1a", gstin=MAIN)
    ka = grs.gstr3b_detail(db, FIRM, CLIENT, PERIOD, "3.1a", gstin=KA)
    numbers = lambda d: sorted(r.get("document_no") or r.get("number") or r.get("reference_no") or "" for r in d["rows"])
    assert len(main["rows"]) == len(ka["rows"]) == 1 and numbers(main) != numbers(ka)


def test_with_no_scope_open_every_document_is_read(db):
    rows = grs._posted_sales(db, FIRM, CLIENT, "2025-06-01", "2025-06-30")
    assert sorted(r["invoice_no"] for r in rows) == ["KA-1", "MH-1"]


def test_a_document_with_none_named_is_the_first_registrations_when_there_is_no_main_one():
    ka = reg.Registration(gstin=KA, state_code="29")
    tn = reg.Registration(gstin="33AAAAA0000A1Z5", state_code="33")
    assert reg.belongs_to(None, ka, [ka, tn]) and not reg.belongs_to(None, tn, [ka, tn])


def test_what_names_no_registration_is_read_by_the_main_registrations_return_alone(db, monkeypatch):
    seen = ["a line"]
    monkeypatch.setattr(grs, "_bank_lines_declaring_gst_unscoped", lambda *a: seen)
    monkeypatch.setattr(grs, "_disposals_declaring_gst_unscoped", lambda *a: seen)
    window = ("2025-06-01", "2025-06-30")
    with scope.for_gstin(db, FIRM, CLIENT, MAIN):
        assert grs._bank_lines_declaring_gst(db, FIRM, CLIENT, *window) is seen
        assert grs._disposals_declaring_gst(db, FIRM, CLIENT, *window) is seen
    with scope.for_gstin(db, FIRM, CLIENT, KA):
        assert grs._bank_lines_declaring_gst(db, FIRM, CLIENT, *window) == []
        assert grs._disposals_declaring_gst(db, FIRM, CLIENT, *window) == []
    assert grs._bank_lines_declaring_gst(db, FIRM, CLIENT, *window) is seen, "no scope: as before"

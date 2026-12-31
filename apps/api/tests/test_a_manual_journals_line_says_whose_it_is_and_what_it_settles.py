"""A line of a manual journal names the customer or supplier it is for, and the invoice or bill it settles (POST-B-180, POST-B-186).

The settlement itself is migration 983's (`test_983_…_pg.py`). Held here: what the door asks before anything is written, that every way the lines are written carries
the names, that a reversal carries them and the department too, and that the reports which add up a party count them once.
"""
from __future__ import annotations

import pytest
from fastapi import HTTPException

from domain.accounting import journal_parties as rule
from domain.accounting import party_ledger
from domain.reporting.export_builders import ageing_document
from services import journal_party_service as service
from services.customer_statement_service import customer_statement_service
from services.manual_journal_service import manual_journal_service
from services.phase2_journal_service import phase2_journal_service
from tests.e2e_harness import FakeDB, coa_id, seed_standard_coa, wire_e2e

FIRM, CLIENT, OTHER = "firm-1", "client-1", "client-2"
CUST, CUST_2, VEND, INV, INV_2, BILL = "cu-1", "cu-2", "ve-1", "inv-1", "inv-2", "bill-1"


@pytest.fixture
def db(monkeypatch):
    db = FakeDB()
    wire_e2e(monkeypatch, db, [])
    seed_standard_coa(db, FIRM, CLIENT)
    db.seed("chart_of_accounts", {"id": "rent", "firm_id": FIRM, "client_id": CLIENT, "account_code": "5001", "account_name": "Rent", "account_type": "Expense", "is_active": True})
    db.seed("clients", {"id": CLIENT, "firm_id": FIRM, "client_name": "Client"})
    for cid, client in ((CUST, CLIENT), (CUST_2, CLIENT), ("cu-x", OTHER)):
        db.seed("customers", {"id": cid, "firm_id": FIRM, "client_id": client, "name": f"Name {cid}", "is_active": True})
    db.seed("vendors", {"id": VEND, "firm_id": FIRM, "client_id": CLIENT, "name": "Name ve-1", "is_active": True})
    for iid, customer, paise in ((INV, CUST, 100_000), (INV_2, CUST_2, 50_000)):
        db.seed("client_sales_invoices", {"id": iid, "firm_id": FIRM, "client_id": CLIENT, "customer_id": customer, "invoice_no": iid.upper(), "invoice_date": "2026-04-05",
                                          "total_paise": paise, "paid_paise": 0, "status": "issued", "txn_currency": "INR", "deleted_at": None})
    db.seed("purchase_bills", {"id": BILL, "firm_id": FIRM, "client_id": CLIENT, "vendor_id": VEND, "bill_no": "B-1", "bill_date": "2026-04-05", "net_payable_paise": 40_000,
                               "total_paise": 40_000, "paid_paise": 0, "status": "received", "txn_currency": "INR", "deleted_at": None})
    return db


def _lines(db, paise=30_000, **named):
    return [{"account_id": "rent", "debit_paise": paise, "credit_paise": 0},
            {"account_id": coa_id(db, FIRM, "ar"), "debit_paise": 0, "credit_paise": paise, **named}]


def _create(db, lines, status="posted", on="2026-06-30"):
    return manual_journal_service.create(db, FIRM, {"client_id": CLIENT, "entry_date": on, "narration": "Written off", "status": status, "lines": lines}, actor_id="u-1")["id"]


def _named(db, entry_id):
    return [{k: r.get(k) for k in rule.NAMES} for r in db.rows("journal_lines") if r["journal_entry_id"] == entry_id and r.get("customer_id")]


# ── what the door asks ───────────────────────────────────────────────────────

@pytest.mark.parametrize("named, status, said", [
    ({"customer_id": "cu-x"}, 404, "Customer not found"),
    ({"customer_id": "nobody"}, 404, "Customer not found"),
    ({"customer_id": CUST, "settles_invoice_id": INV_2}, 404, "Invoice not found"),
    ({"settles_invoice_id": INV}, 422, "Choose whom the line is for"),
    ({"customer_id": CUST, "vendor_id": VEND}, 422, "not both"),
    ({"vendor_id": VEND}, 422, "Only a line on Trade Payables names a supplier"),
])
def test_a_name_that_cannot_be_right_is_refused_before_anything_is_written(db, named, status, said):
    with pytest.raises(HTTPException) as e:
        _create(db, _lines(db, **named))
    assert e.value.status_code == status and said in e.value.detail
    assert not db.rows("journal_entries")


def test_only_the_receivables_account_names_a_customer(db):
    lines = _lines(db)
    lines[0]["customer_id"] = CUST
    with pytest.raises(HTTPException) as e:
        _create(db, lines)
    assert "Only a line on Trade Receivables names a customer" in e.value.detail


def test_a_document_is_settled_from_the_side_that_lowers_what_is_owed(db):
    lines = _lines(db, customer_id=CUST, settles_invoice_id=INV)
    for ln in lines:
        ln["debit_paise"], ln["credit_paise"] = ln["credit_paise"], ln["debit_paise"]
    with pytest.raises(HTTPException) as e:
        _create(db, lines)
    assert "An invoice is settled by a credit" in e.value.detail


def test_a_line_that_names_nobody_asks_nothing(db):
    assert service.names_for(None, FIRM, CLIENT, [{"account_id": "a"}, {"account_id": "b"}]) == [dict.fromkeys(rule.NAMES)] * 2


# ── every way the lines are written ──────────────────────────────────────────

def test_a_new_entry_a_saved_draft_and_the_screen_all_carry_the_names(db):
    entry = _create(db, _lines(db, customer_id=CUST, settles_invoice_id=INV), status="draft")
    want = {"customer_id": CUST, "vendor_id": None, "settles_invoice_id": INV, "settles_bill_id": None}
    assert _named(db, entry) == [want]
    manual_journal_service.update(db, FIRM, entry, {"lines": _lines(db, 20_000, customer_id=CUST_2)})
    assert _named(db, entry) == [{**want, "customer_id": CUST_2, "settles_invoice_id": None}]
    manual_journal_service.update(db, FIRM, entry, {"lines": _lines(db, 20_000, customer_id=CUST, settles_invoice_id=INV)})
    shown = next(ln for ln in db.rows("journal_lines") if ln["journal_entry_id"] == entry and ln.get("customer_id"))
    service.with_what_they_name(db, FIRM, CLIENT, [shown])
    assert (shown["party_name"], shown["settles_no"]) == ("Name cu-1", "INV-1")


def test_a_correction_of_a_posted_entry_sends_the_names(db, monkeypatch):
    entry = _create(db, _lines(db, customer_id=CUST, settles_invoice_id=INV))
    sent = {}

    class _Rpc:
        data = None

        def execute(self):
            return self
    monkeypatch.setattr(db, "rpc", lambda fn, params: sent.update(params) or _Rpc())
    monkeypatch.setattr(manual_journal_service, "_lock_reason", lambda *a, **k: None)
    manual_journal_service.update(db, FIRM, entry, {"lines": _lines(db, customer_id=CUST, settles_invoice_id=INV)})
    assert [{k: ln[k] for k in rule.NAMES} for ln in sent["p_lines"]][1] == {"customer_id": CUST, "vendor_id": None, "settles_invoice_id": INV, "settles_bill_id": None}


def test_a_reversal_keeps_the_party_the_document_and_the_department(db):
    """The department was lost before: its cost stayed on it and the reversal went to none, so the department's result never came back."""
    entry = _create(db, _lines(db, customer_id=CUST, settles_invoice_id=INV))
    for r in db.rows("journal_lines"):
        r["cost_centre_id"] = "cc-1"
    reversal = phase2_journal_service.reverse_entry(db, FIRM, entry, "2026-07-01")
    back = [r for r in db.rows("journal_lines") if r["journal_entry_id"] == reversal]
    assert {r["cost_centre_id"] for r in back} == {"cc-1"}
    assert [(r["settles_invoice_id"], r["debit_paise"]) for r in back if r.get("customer_id")] == [(INV, 30_000)]


@pytest.mark.parametrize("said, words", [
    ("ERROR: JOURNAL_SETTLES_TOO_MUCH|invoice|S-9|12345\nCONTEXT: x", "Invoice S-9 has ₹123.45 left to settle"),
    ("JOURNAL_SETTLES_TOO_MUCH|bill||0", "Bill with no number has ₹0"),
    ("{'message': 'JOURNAL_SETTLES_NOT_LIVE|bill|B-2', 'code': '23514'}", "Bill B-2"),
    ("JOURNAL_SETTLES_FOREIGN|invoice|S-3", "billed in a foreign currency"),
    ("JOURNAL_PARTY: the customer is not one of this client's", "the customer is not one of this client's"),
])
def test_the_databases_refusal_is_said_in_words(said, words):
    assert words in rule.refusal(said)


def test_another_error_is_left_as_it_is():
    assert rule.refusal("connection reset") is None and service.refused(RuntimeError("connection reset")) is None


# ── whoever adds up a party ──────────────────────────────────────────────────

def test_the_statement_shows_it_and_the_ageing_counts_what_is_on_account_once(db):
    _create(db, _lines(db, 5_000, customer_id=CUST), on="2026-06-10")
    _create(db, _lines(db, 1_000, customer_id=CUST, settles_invoice_id=INV), on="2026-06-11")
    undone = _create(db, _lines(db, 7_000, customer_id=CUST), on="2026-06-12")
    phase2_journal_service.reverse_entry(db, FIRM, undone, "2026-06-13")
    events = service.statement_events(db, FIRM, CLIENT, "customer", CUST, None, None)
    assert sum(e["credit_paise"] - e["debit_paise"] for e in events) == 6_000 and all(e["type"] == "journal" for e in events)
    ageing = customer_statement_service.ar_aging(db, FIRM, CLIENT, "2026-06-30")
    assert [(j["party_name"], j["lowers_paise"]) for j in ageing["journals_on_account"]] == [("Name cu-1", 5_000)]
    assert ageing["net_receivable_paise"] == ageing["total_outstanding_paise"] - 5_000


def test_what_a_journal_takes_off_a_supplier_lowers_what_the_client_owes(db):
    from services.vendor_statement_service import vendor_statement_service
    _create(db, [{"account_id": coa_id(db, FIRM, "ap"), "debit_paise": 5_000, "credit_paise": 0, "vendor_id": VEND},
                 {"account_id": "rent", "debit_paise": 0, "credit_paise": 5_000}], on="2026-06-10")
    ageing = vendor_statement_service.ap_aging(db, FIRM, CLIENT, "2026-06-30")
    assert [j["lowers_paise"] for j in ageing["journals_on_account"]] == [5_000]
    assert ageing["net_payable_paise"] == ageing["total_outstanding_paise"] - 5_000


def test_the_downloaded_ageing_lists_it_and_its_net_is_the_servers(db):
    _create(db, _lines(db, 5_000, customer_id=CUST), on="2026-06-10")
    report = ageing_document(customer_statement_service.ar_aging(db, FIRM, CLIENT, "2026-06-30"), payable=False)
    table = next(t for t in report.tables if "Manual journals" in (t.heading or ""))
    assert table.rows[0].cells[0] == "Name cu-1" and table.rows[-1].cells[-1] == 5_000


def test_what_the_screen_offers_is_this_clients_and_open(db):
    offered = service.journal_party_choices(db, FIRM, CLIENT, "customer")
    assert [p["id"] for p in offered["parties"]] == [CUST, CUST_2]
    assert offered["accounts"] == {"customer": coa_id(db, FIRM, "ar"), "vendor": coa_id(db, FIRM, "ap")}
    assert service.journal_party_choices(db, FIRM, CLIENT)["parties"] is None
    db.seed("client_sales_invoices", {"id": "usd", "firm_id": FIRM, "client_id": CLIENT, "customer_id": CUST, "invoice_no": "USD-1", "invoice_date": "2026-05-01", "total_paise": 9,
                                      "paid_paise": 0, "status": "issued", "txn_currency": "USD", "deleted_at": None})
    found = service.documents_a_journal_can_settle(db, FIRM, CLIENT, "customer", CUST)
    assert [d["number"] for d in found["documents"]] == ["INV-1"] and found["in_foreign_currency"] == 1 and found["stopped_at"] is None


def test_an_unnamed_line_says_how_to_name_it():
    assert "choose whom the line is for" in party_ledger.NO_PARTY_REASON["manual"]


# ── what turns on payment, and what a delete asks ────────────────────────────

def _bill_settled(db, paise=10_000):
    return _create(db, [{"account_id": coa_id(db, FIRM, "ap"), "debit_paise": paise, "credit_paise": 0, "vendor_id": VEND, "settles_bill_id": BILL},
                        {"account_id": "rent", "debit_paise": 0, "credit_paise": paise}], on="2026-05-01")


def test_a_bill_a_journal_settled_is_named_where_payment_is_what_matters(db):
    from datetime import date

    from services import itc_reversal_service
    entry = _bill_settled(db)
    assert service.bills_settled_by_journal(db, FIRM, CLIENT, "2026-05-31") == {BILL}
    assert service.bills_settled_by_journal(db, FIRM, CLIENT, "2026-04-30") == set()
    assert "counts what it settled as paid" in itc_reversal_service._settled_by_journal_note(db, FIRM, CLIENT, date(2026, 5, 31))
    phase2_journal_service.reverse_entry(db, FIRM, entry, "2026-05-02")
    assert service.bills_settled_by_journal(db, FIRM, CLIENT, "2026-05-31") == set()
    assert itc_reversal_service._settled_by_journal_note(db, FIRM, CLIENT, date(2026, 5, 31)) is None


def test_a_party_a_journal_names_is_not_deleted_for_good(db):
    from routers.customers import _customer_dependencies
    from routers.vendors import _vendor_dependencies
    from services.party_dependencies import imported_parties_with_records
    _create(db, _lines(db, customer_id=CUST_2))
    _bill_settled(db)
    assert _customer_dependencies(db, CUST_2, 0)["counts"]["journals"] == 1
    assert _vendor_dependencies(db, VEND, 0)["counts"]["journals"] == 1
    assert "lines of journal entries" in imported_parties_with_records(db, FIRM, "customers", [CUST, CUST_2])[CUST_2]

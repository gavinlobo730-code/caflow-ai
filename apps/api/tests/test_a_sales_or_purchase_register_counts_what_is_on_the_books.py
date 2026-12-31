"""A client's sales register and purchase register (POST-A-681, migration 820): the rule, the route, and the twin's answer in the
shape the database gives.

The database function and the twin are held identical by `tests/test_document_register_parity_pg.py`; this file holds the rule
itself in mock mode (what is counted and what is not), the order of the two lists, and the route's door: a register is one client's,
asked of whoever may see that client, for a year that is a year.
"""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from core.auth import get_current_user
from domain.reporting.document_register import FIGURES, register
from main import app

ITS_CLIENTS = {"f-1": ["c-1"]}

FY = ("2026-04-01", "2027-03-31")


def _inv(day, party, taxable, status="issued", opening=False, **tax):
    return {"invoice_date": day, "customer_id": party, "status": status, "is_opening": opening,
            "taxable_amount_paise": taxable, "total_paise": taxable + sum(tax.values()), **tax}


def test_only_documents_on_the_books_and_issued_here_in_the_range_are_counted():
    rows = [
        _inv("2026-04-01", "a", 100, cgst_paise=9, sgst_paise=9),       # first day counted
        _inv("2027-03-31", "b", 50, igst_paise=9),                       # last day counted
        _inv("2026-05-01", "a", 10, status="partially_paid"),
        _inv("2026-05-02", "a", 20, status="paid"),
        _inv("2026-05-03", "a", 1000, status="draft"),
        _inv("2026-05-04", "a", 1000, status="cancelled"),
        _inv("2026-05-05", "b", 1000, opening=True),
        _inv("2026-03-31", "a", 1000),
        _inv("2027-04-01", "a", 1000),
    ]
    out = register(rows, "sales", *FY)
    assert out["totals"]["documents"] == 4
    assert out["totals"]["taxable_paise"] == 180
    assert out["totals"]["total_paise"] == 118 + 59 + 10 + 20
    assert [m["month"] for m in out["by_month"]] == ["2026-04", "2026-05", "2027-03"]


def test_the_party_list_is_largest_first_then_by_id_with_no_party_last():
    rows = [_inv("2026-06-01", "b", 10), _inv("2026-06-01", "a", 10), _inv("2026-06-01", None, 50), _inv("2026-06-01", "c", 99)]
    out = register(rows, "sales", *FY)
    assert [p["party_id"] for p in out["by_party"]] == ["c", None, "a", "b"]
    rows = [_inv("2026-06-01", None, 10), _inv("2026-06-01", "a", 10)]
    assert [p["party_id"] for p in register(rows, "sales", *FY)["by_party"]] == ["a", None]


def test_a_bill_is_on_the_books_when_received_and_a_sales_status_does_not_count():
    bill = {"bill_date": "2026-07-01", "vendor_id": "v", "taxable_amount_paise": 70, "total_paise": 70, "is_opening": False}
    assert register([{**bill, "status": "received"}], "purchases", *FY)["totals"]["documents"] == 1
    assert register([{**bill, "status": "issued"}], "purchases", *FY)["totals"]["documents"] == 0
    with pytest.raises(ValueError):
        register([], "journals", *FY)


def test_an_empty_register_has_the_whole_shape_and_every_figure_nil():
    out = register([], "purchases", *FY)
    assert out == {"by_month": [], "by_party": [], "totals": {"documents": 0, **{f: 0 for f in FIGURES}}}


@pytest.fixture
def partner():
    app.dependency_overrides[get_current_user] = lambda: {
        "id": "u-1", "user_id": "u-1", "firm_id": "f-1", "role": "Partner", "email": "p@example.com"}
    yield TestClient(app)
    app.dependency_overrides.pop(get_current_user, None)


def test_the_route_serves_a_register_and_says_what_it_covers(partner):
    r = partner.get("/api/accounting/registers/sales", params={"client_id": "c-1", "fy": "2026-27"})
    assert r.status_code == 200, r.text
    data = r.json()["data"]
    assert (data["kind"], data["financial_year"], data["from"], data["to"]) == ("sales", "2026-27", "2026-04-01", "2027-03-31")
    assert data["totals"]["documents"] == 0 and data["by_month"] == [] and data["by_party"] == []
    assert "credit and debit notes are not in it" in data["covers"]
    assert "Bills received" in partner.get("/api/accounting/registers/purchases",
                                           params={"client_id": "c-1", "fy": "2026-27"}).json()["data"]["covers"]


def test_the_route_refuses_what_is_not_a_register_or_not_a_year(partner):
    assert partner.get("/api/accounting/registers/journals", params={"client_id": "c-1", "fy": "2026-27"}).status_code == 422
    assert partner.get("/api/accounting/registers/sales", params={"client_id": "c-1", "fy": "2026-28"}).status_code == 422
    assert partner.get("/api/accounting/registers/sales", params={"client_id": "c-1"}).status_code == 422
    assert partner.get("/api/accounting/registers/sales", params={"fy": "2026-27"}).status_code == 422


def test_the_service_names_each_party_from_the_clients_own_list_and_reads_only_its_firm_and_client(monkeypatch):
    """The production path: the database's register (here the in-memory double's, which runs the twin), with each customer named
    from the client's own customers. Another firm's or another client's document is not in it, and their party is not named."""
    from core import db_provider
    from services import document_register_service as svc
    from tests.e2e_harness import FakeDB

    db = FakeDB()
    db.seed("customers", {"id": "cu-1", "firm_id": "f-1", "client_id": "c-1", "name": "Shree Ganesh Traders"})
    db.seed("customers", {"id": "cu-2", "firm_id": "f-2", "client_id": "c-9", "name": "Another firm's customer"})
    for firm, client, party, taxable in (("f-1", "c-1", "cu-1", 500), ("f-1", "c-2", "cu-1", 7), ("f-2", "c-9", "cu-2", 9)):
        db.seed("client_sales_invoices", {"firm_id": firm, "client_id": client, "customer_id": party, "status": "issued",
                                          "is_opening": False, "invoice_date": "2026-06-10", "taxable_amount_paise": taxable,
                                          "total_paise": taxable})
    monkeypatch.setattr(db_provider, "service_db", lambda: db)
    out = svc.register("f-1", "c-1", "sales", "2026-27")
    assert out["totals"]["documents"] == 1 and out["totals"]["taxable_paise"] == 500
    assert [(p["party_id"], p["party_name"]) for p in out["by_party"]] == [("cu-1", "Shree Ganesh Traders")]
    assert out["by_month"][0]["month"] == "2026-06"

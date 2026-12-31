"""What the screens of POST-A-162 ask for the first time is answered, and answered right.

Each of these routes was built, tested as a function and called by nothing. Giving one a screen meant reading what it did, and several did the wrong thing or
could not do the thing the screen is for: a person could not be taken off a deadline, an engagement could not be ended and begun again, the search for cash
payments recorded other years' payments as this year's and added the same one at every press, and an ownership link could be written and never seen.
"""
from __future__ import annotations

from decimal import Decimal

import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient

from core.auth import get_current_user
from domain.income_tax import computation_workspace as cw
from domain.sales import order_cycle as oc
from tests.e2e_harness import FakeDB, wire_e2e

FIRM = "firm-1"
PARTNER = {"id": "p-1", "firm_id": FIRM, "role": "Partner", "email": "p@f1.test", "auth_user_id": "auth-p1"}


@pytest.fixture
def db(monkeypatch) -> FakeDB:
    held = FakeDB()
    wire_e2e(monkeypatch, held, [])
    monkeypatch.setenv("SUPABASE_URL", "https://example.supabase.co")
    return held


def _client(*modules) -> TestClient:
    app = FastAPI()
    for module in modules:
        app.include_router(module.router)
    app.dependency_overrides[get_current_user] = lambda: PARTNER
    return TestClient(app, raise_server_exceptions=False)


# ── section 40A(3): the cash payments of the year asked for, each once ─────────────────────────────────────────────────────

class _Ledger:
    """The database's answer: every cash payment over the limit in the whole ledger, whatever its year."""
    data = [
        {"entry_date": "2025-06-10", "journal_entry_id": "j-1", "amount_paise": 25_000_00, "counterparty_account": "Freight", "entry_count": 1},
        {"entry_date": "2025-06-10", "journal_entry_id": "j-1", "amount_paise": 12_000_00, "counterparty_account": "Repairs", "entry_count": 1},
        {"entry_date": "2024-06-10", "journal_entry_id": "j-0", "amount_paise": 30_000_00, "counterparty_account": "Freight", "entry_count": 1},
        {"entry_date": "2026-04-01", "journal_entry_id": "j-2", "amount_paise": 40_000_00, "counterparty_account": "Freight", "entry_count": 1},
    ]

    def rpc(self, *_a, **_k):
        return self

    def execute(self):
        return self


def test_the_search_for_cash_payments_reads_the_year_asked_for_and_adds_each_payment_once(monkeypatch):
    listed: list[dict] = []
    monkeypatch.setattr(cw, "_USE_MOCK", False)
    monkeypatch.setattr(cw, "_supabase", _Ledger)
    monkeypatch.setattr(cw, "list_disallowances", lambda *_a: listed)
    monkeypatch.setattr(cw, "create_disallowance", lambda **k: listed.append(k) or k)

    first = cw.auto_detect_40a3(FIRM, "c-1", "2025-26", "p-1")
    assert [r["amount_paise"] for r in first] == [25_000_00, 12_000_00], "a payment of another year is not this year's disallowance"
    assert {r["financial_year"] for r in first} == {"2025-26"}
    listed[0]["status"] = "rejected"                      # the CA turned one down: it is not proposed again
    assert cw.auto_detect_40a3(FIRM, "c-1", "2025-26", "p-1") == [] and len(listed) == 2


# ── who does an obligation ─────────────────────────────────────────────────────────────────────────────────────────────────

def test_a_person_is_put_on_an_obligation_replaced_and_taken_off_and_one_not_named_stays(monkeypatch):
    from services import compliance_obligation_service as obligations
    row = {"id": "ob-1", "firm_id": FIRM, "client_id": "c-1", "preparer_id": None, "reviewer_id": "r-1"}
    monkeypatch.setattr(obligations.compliance_records_repo, "find_by_id", lambda *_a, **_k: dict(row))
    monkeypatch.setattr(obligations.compliance_records_repo, "update", lambda _i, updates, **_k: row.update(updates) or dict(row))
    monkeypatch.setattr("services.audit_service.log_event", lambda *a, **k: None)

    obligations.assign(FIRM, "ob-1", {"preparer_id": "m-1"})
    assert (row["preparer_id"], row["assigned_to"], row["reviewer_id"]) == ("m-1", "m-1", "r-1")
    obligations.assign(FIRM, "ob-1", {"preparer_id": None})
    assert (row["preparer_id"], row["assigned_to"], row["reviewer_id"]) == (None, None, "r-1"), "only the person named as nobody is taken off"
    with pytest.raises(HTTPException) as nobody:
        obligations.assign(FIRM, "ob-1", {})
    assert nobody.value.status_code == 422


# ── an engagement ends and begins again ────────────────────────────────────────────────────────────────────────────────────

def test_work_that_starts_again_has_not_ended(monkeypatch):
    from routers import engagements
    held = {"id": "e-1", "firm_id": FIRM, "client_id": "c-1", "status": "Active", "end_date": None, "service_type": "GST Returns"}
    monkeypatch.setattr(engagements.engagement_repo, "find_by_id", lambda *_a, **_k: dict(held))
    monkeypatch.setattr(engagements.engagement_repo, "update", lambda _i, updates, **_k: held.update(updates) or dict(held))
    client = _client(engagements)

    assert client.patch("/api/engagements/e-1", json={"status": "Completed", "end_date": "2026-11-30"}).status_code == 200
    assert (held["status"], held["end_date"]) == ("Completed", "2026-11-30")
    assert client.patch("/api/engagements/e-1", json={"notes": "They may come back"}).status_code == 200
    assert held["end_date"] == "2026-11-30", "an edit that does not touch the status leaves the day it ended"
    assert client.patch("/api/engagements/e-1", json={"status": "Active"}).status_code == 200
    assert (held["status"], held["end_date"]) == ("Active", None)


# ── what a sales order may become ──────────────────────────────────────────────────────────────────────────────────────────

def _line(ordered, delivered=0, invoiced=0) -> oc.OpenLine:
    return oc.OpenLine("l-1", "Bolts", Decimal(ordered), Decimal(delivered), Decimal(invoiced))


@pytest.mark.parametrize("status, line, offered", [
    ("draft", _line(10), ["confirmed", "cancelled"]),
    ("confirmed", _line(10), ["closed", "cancelled"]),
    ("partially_delivered", _line(10, 4), ["closed"]),          # goods have gone: it is closed, never cancelled
    ("closed", _line(10, 4), ["partially_delivered"]),          # opened again as what it is, from its own lines
    ("cancelled", _line(10), []),
])
def test_a_sales_order_offers_the_moves_its_own_lines_allow(status, line, offered):
    assert [m["status"] for m in oc.order_moves([line], status)] == offered


def test_every_move_an_order_offers_is_a_status_an_order_can_have_and_says_what_it_does():
    seen = [m for status in oc.ORDER_STATUSES for m in oc.order_moves([_line(10, 0 if status in ("draft", "confirmed") else 4)], status)]
    assert len(seen) >= 5 and {m["status"] for m in seen} <= set(oc.ORDER_STATUSES)
    assert all(m["label"] and m["says"] for m in seen)


# ── who owns whom ──────────────────────────────────────────────────────────────────────────────────────────────────────────

@pytest.fixture
def register(db):
    from routers import relationships
    for who, kind in (("alpha", "Private Limited"), ("beta", "Private Limited"), ("asha", "Individual"), ("ravi", "Individual")):
        db.seed("entities", {"id": who, "firm_id": FIRM, "full_name": who.title(), "entity_type": kind, "is_active": True})
    return db, _client(relationships)


def test_an_ownership_link_is_seen_from_both_companies_and_one_recorded_by_mistake_is_taken_off(register, monkeypatch):
    db, client = register
    logged = []
    monkeypatch.setattr("routers.relationships.log_event", lambda *a, **k: logged.append((a, k)))
    made = client.post("/api/relationships/entity-to-entity", json={"from_entity_id": "alpha", "to_entity_id": "beta", "relationship_type": "holding", "ownership_percent": 60})
    assert made.status_code == 200, made.text
    for who, other in (("alpha", "Beta"), ("beta", "Alpha")):
        (link,) = client.get(f"/api/relationships/entities/{who}").json()["data"]["ownership"]
        assert (link["relationship_type"], link["from_entity_id"], link["related_entity_name"], link["ownership_percent"]) == ("holding", "alpha", other, 60)

    link_id = made.json()["data"]["id"]
    assert client.delete(f"/api/relationships/relationships/{link_id}").status_code == 404, "a company link is not a family one"
    assert client.delete(f"/api/relationships/entity-to-entity/{link_id}").status_code == 200
    assert db.rows("entity_to_entity_relationships") == []
    assert [k["old_data"]["id"] for _a, k in logged if k.get("old_data")] == [link_id], "what it said is in the audit log"


def test_a_link_of_another_firm_is_not_found_and_is_left_where_it_is(register):
    db, client = register
    db.seed("entity_relationships", {"id": "theirs", "firm_id": "firm-2", "from_entity_id": "x", "to_entity_id": "y", "relationship_type": "Spouse"})
    assert client.delete("/api/relationships/relationships/theirs").status_code == 404
    assert len(db.rows("entity_relationships")) == 1


@pytest.mark.parametrize("door, body", [
    ("entity-to-entity", {"relationship_type": "owns"}),
    ("entity-to-entity", {"relationship_type": "holding", "ownership_percent": 160}),
    ("relationships", {"relationship_type": "holding"}),
])
def test_a_link_says_one_of_the_kinds_the_screens_can_read(register, door, body):
    db, client = register
    answer = client.post(f"/api/relationships/{door}", json={"from_entity_id": "alpha", "to_entity_id": "beta", **body})
    assert answer.status_code == 422, answer.text
    assert db.rows("entity_relationships") == [] == db.rows("entity_to_entity_relationships")

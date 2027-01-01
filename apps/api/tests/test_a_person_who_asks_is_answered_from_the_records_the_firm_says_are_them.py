"""The answer to "what do you hold about me?" (POST-A-954, DPDP Act section 11(1)): the search offers and the firm decides, nothing is said to have been shared that no record shows
and the firm did not tick, a kind the caller may not see is named and not read, and an identifier leaves by its last four characters."""
from __future__ import annotations

import io

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from pypdf import PdfReader

import core.permissions as permissions
from domain.dpdp import person_record
from main import app
from services import data_rights_service, person_answer_service as svc, personal_data_access
from tests.e2e_harness import FakeDB

FIRM, CO, ASHA_CLIENT = "firm-1", "client-1", "client-2"
USER = {"id": "u1", "firm_id": FIRM, "role": "Partner", "email": "p@f.in", "auth_user_id": "a1"}
REQUEST = {"id": "r1", "firm_id": FIRM, "requester_name": "Asha Rao", "requester_contact": "asha@x.in", "received_on": "2026-12-20", "kind": "access", "status": "open"}
ROUTE = "/api/data-protection/requests/{request_id}/people"


@pytest.fixture
def db(monkeypatch):
    d = FakeDB()
    for mod in (svc.db_provider, data_rights_service.db_provider, personal_data_access.db_provider):
        monkeypatch.setattr(mod, "service_db_or_none", lambda: d)
        monkeypatch.setattr(mod, "service_db", lambda: d)
        monkeypatch.setattr(mod, "privileged_for", lambda _db=None: d)
    monkeypatch.setattr(svc, "effective_client_ids", lambda _u: None)
    d.seed("firms", {"id": FIRM, "name": "Lobo & Co"})
    d.seed("clients", {"id": CO, "firm_id": FIRM, "client_name": "Mill Ltd", "entity_type": "Private Limited", "is_deleted": False})
    d.seed("clients", {"id": ASHA_CLIENT, "firm_id": FIRM, "client_name": "Asha Rao", "entity_type": "Individual", "pan": "ABCPR1234K", "is_deleted": False})
    d.seed("payroll_employees", {"id": "e1", "firm_id": FIRM, "client_id": CO, "name": "Asha Rao", "email": "asha@x.in", "pan": "ABCPR1234K", "uan": "100200300400", "basic_paise": 30_000_00,
                                 "bank_account_no": "5550001234", "date_of_birth": "1990-04-01", "person_with_disability": False, "portal_invite_token_hash": "secret-hash"})
    d.seed("payroll_employees", {"id": "e2", "firm_id": FIRM, "client_id": CO, "name": "Asha Raote", "pan": "ZZZPZ9999Z"})
    d.seed("payroll_employees", {"id": "e9", "firm_id": "firm-2", "client_id": "other", "name": "Asha Rao"})
    d.seed("customers", {"id": "c1", "firm_id": FIRM, "client_id": CO, "name": "A Rao", "phone": "+91 98200 11111"})
    for n in range(2):
        d.seed("payroll_slips", {"id": f"s{n}", "firm_id": FIRM, "employee_id": "e1"})
    d.seed("data_principal_requests", dict(REQUEST))
    return d


def _people(**asked):
    return svc.people(USER, asked, route=ROUTE)


def _build(*chosen):
    return svc.build(USER, REQUEST, [{"kind": k, "id": i} for k, i in chosen], route=ROUTE)


def test_the_search_offers_every_record_that_agrees_and_says_what_agreed(db):
    found = _people(name="asha rao", email="ASHA@x.in")
    assert [(p["kind"], p["id"], p["matched_on"], p["client_name"]) for p in found["people"]] == [
        ("employee", "e1", ["name", "e-mail"], "Mill Ltd"), ("employee", "e2", ["name"], "Mill Ltd"), ("client", ASHA_CLIENT, ["name"], None)]
    assert found["people"][0]["shows"] == "asha@x.in · PAN ending 234K" and "bank statement lines" in found["not_searched"] and not found["not_looked_at"]
    assert [p["id"] for p in _people(phone="098200-11111")["people"]] == ["c1"]


def test_a_company_is_not_a_person_and_another_firms_person_is_not_found(db):
    assert _people(name="Mill Ltd")["people"] == []
    with pytest.raises(HTTPException) as e:
        _build(("client", CO))
    assert e.value.status_code == 404
    with pytest.raises(HTTPException) as e:
        _build(("employee", "e9"))
    assert e.value.status_code == 404


@pytest.mark.parametrize("asked", [{}, {"name": "As"}, {"phone": "982"}])
def test_too_little_to_look_for_is_refused_in_words(db, asked):
    with pytest.raises(HTTPException) as e:
        _people(**asked)
    assert e.value.status_code == 422


def test_a_name_with_a_pattern_sign_is_looked_for_as_it_is_typed():
    assert svc._like("50%_x") == "%50\\%\\_x%"


def test_a_kind_the_caller_may_not_see_is_named_and_not_read(db, monkeypatch):
    monkeypatch.setattr(svc, "can_user", lambda _u, resource, _a: resource != "payroll")
    found = _people(name="Asha Rao")
    assert "employee" not in {p["kind"] for p in found["people"]} and found["not_looked_at"] == ["Employee on a client's payroll"]
    with pytest.raises(HTTPException) as e:
        _build(("employee", "e1"))
    assert e.value.status_code == 404


def test_a_caller_with_some_clients_finds_the_people_of_those_clients(db, monkeypatch):
    monkeypatch.setattr(svc, "effective_client_ids", lambda _u: {ASHA_CLIENT})
    found = _people(name="Asha Rao")
    assert [p["id"] for p in found["people"]] == [ASHA_CLIENT] and found["narrowed"]
    with pytest.raises(HTTPException):
        _build(("employee", "e1"))
    monkeypatch.setattr(svc, "effective_client_ids", lambda _u: set())
    assert _people(name="Asha Rao")["people"] == []


def test_reading_an_employee_this_way_is_logged_before_it_is_shown(db):
    _people(name="Asha Rao")
    assert [(r["client_id"], r["kind"]) for r in db.rows("personal_data_access_log")] == [(CO, "payroll")]


def test_the_answer_says_what_is_held_by_its_last_four_and_carries_nothing_of_the_products_own(db):
    answer = _build(("employee", "e1"))
    held = {h["label"]: h["value"] for h in answer["records"][0]["held"]}
    assert held["PAN"] == "ending 234K" and held["Bank account"] == "ending 1234" and held["Basic salary a month"] == "₹30,000.00" and held["Recorded as a person with a disability"] == "No"
    assert "City" not in held and "secret-hash" not in str(answer) and "ABCPR1234K" not in str(answer)
    assert answer["records"][0]["also"] == ["2 salary slips"] and answer["records"][0]["title"] == "In the records of Mill Ltd, your employer"
    assert any("Data Fiduciary for an employee" in g for g in answer["gaps"]) and any("published no contact" in g for g in answer["gaps"])


def test_nothing_is_said_to_be_shared_that_no_record_shows(db):
    lines = {s["who"]: s for s in _build(("employee", "e1"))["shared"]}
    assert lines["Mill Ltd"]["ticked"] and lines["Employees' Provident Fund Organisation"]["ticked"] is False and lines["Income Tax Department"]["evidence"] is None
    db.seed("epfo_ecr_filings", {"id": "f1", "firm_id": FIRM, "client_id": CO, "deleted_at": None})
    db.seed("tds_returns", {"id": "t1", "firm_id": FIRM, "client_id": CO, "return_type": "24Q", "status": "prepared"})
    lines = {s["who"]: s for s in _build(("employee", "e1"))["shared"]}
    assert "1 monthly provident fund return" in lines["Employees' Provident Fund Organisation"]["evidence"] and lines["Income Tax Department"]["ticked"] is False


def test_a_supplier_gst_was_deducted_from_is_told_of_it_and_of_the_return_it_is_in(db):
    """POST-B-102: a GSTR-7 names the supplier and each of its invoices, so the tax department has them once one is filed, and not before."""
    db.seed("vendors", {"id": "v1", "firm_id": FIRM, "client_id": CO, "name": "Asha Rao", "gstin": "27ABCPR1234K1Z5"})
    db.seed("gst_tds_deductions", {"id": "d1", "firm_id": FIRM, "client_id": CO, "vendor_id": "v1"})
    before = _build(("supplier", "v1"))
    assert "1 deductions of GST" in before["records"][0]["also"]
    line = next(x for x in before["shared"] if "GST deducted" in x["what"])
    assert line["evidence"] is None and not line["ticked"], "nothing is said to be shared before a return is filed"
    db.seed("gst_tds_returns", {"id": "g1", "firm_id": FIRM, "client_id": CO, "period": "092026"})
    after = next(x for x in _build(("supplier", "v1"))["shared"] if "GST deducted" in x["what"])
    assert after["evidence"] == "1 GSTR-7 of this client is recorded as filed." and after["ticked"]


def test_a_buyer_tax_was_collected_from_is_told_of_the_statement_it_is_in(db):
    """POST-A-590: the seller's quarterly statement names the buyer, its PAN and the tax, so the Department has them once one is filed: not before, and not for
    a buyer nothing was collected from."""
    for buyer, kind in (("c1", "scrap"), ("c2", None)):
        db.seed("customers", {"id": buyer, "firm_id": FIRM, "client_id": CO, "name": "Asha Rao", "pan": "ABCPR1234K"})
        db.seed("client_sales_invoices", {"id": f"i-{buyer}", "firm_id": FIRM, "client_id": CO, "customer_id": buyer, "status": "issued", "tcs_kind": kind})

    def line(buyer: str) -> dict:
        return next(x for x in _build(("customer", buyer))["shared"] if x["who"] == "Income Tax Department")
    assert line("c1")["evidence"] is None and not line("c1")["ticked"], "nothing is said to be shared before a statement is filed"
    db.seed("tds_returns", {"id": "t9", "firm_id": FIRM, "client_id": CO, "return_type": "26Q", "status": "filed"})
    assert line("c1")["evidence"] is None, "a statement of tax deducted names no buyer"
    db.seed("tds_returns", {"id": "t8", "firm_id": FIRM, "client_id": CO, "return_type": "27EQ", "status": "filed"})
    assert line("c1")["evidence"] == "1 quarterly statement of this client is recorded as filed." and line("c1")["ticked"]
    assert line("c2")["evidence"] is None and "income tax collected from you" in line("c1")["what"]


def test_the_same_organisation_reached_from_two_records_is_one_line(db):
    db.seed("itr_filings", {"id": "i1", "firm_id": FIRM, "client_id": ASHA_CLIENT, "acknowledgement_number": "123"})
    tax = [s for s in _build(("employee", "e1"), ("client", ASHA_CLIENT))["shared"] if s["who"] == "Income Tax Department"]
    assert len(tax) == 1 and tax[0]["ticked"] and "salary" in tax[0]["what"] and "return of income" in tax[0]["what"]


def _text(pdf: bytes) -> str:
    return " ".join(" ".join(p.extract_text() for p in PdfReader(io.BytesIO(pdf)).pages).split())


@pytest.mark.usefixtures("dev_header_auth")
def test_the_letter_says_only_what_the_firm_said_yes_to_and_the_request_stays_open(db, monkeypatch):
    monkeypatch.setattr("routers.data_protection.log_event", lambda *_a, **_k: None)
    http = TestClient(app, raise_server_exceptions=False)
    head = {"X-User-Role": "Partner", "X-Firm-Id": FIRM, "X-User-Id": "u1"}
    body = {"people": [{"kind": "employee", "id": "e1"}]}
    r = http.post("/api/data-protection/requests/r1/answer", json=body, headers=head)
    assert r.status_code == 200, r.text
    answer = r.json()["data"]
    keys = [s["key"] for s in answer["shared"] if s["who"] in ("Mill Ltd", "Employees' State Insurance Corporation")]
    r = http.post("/api/data-protection/requests/r1/answer.pdf", json={**body, "ticked": keys, "others": [{"who": "ABC <b>Insurance</b>", "what": "Name and age"}]}, headers=head)
    text = _text(r.content)
    assert r.status_code == 200 and "What Lobo & Co holds about you" in text and "Employees' State Insurance Corporation" in text and "ABC <b>Insurance</b>: Name and age" in text
    assert "Provident Fund Organisation" not in text and "Supabase" not in text and "Rs. 30,000.00" in text
    assert db.rows("data_principal_requests")[0]["status"] == "open"
    assert http.post("/api/data-protection/requests/r1/answer.pdf", json={**body, "ticked": ["gone:9"]}, headers=head).status_code == 422
    assert http.post("/api/data-protection/requests/nope/answer", json=body, headers=head).status_code == 404
    assert http.get("/api/data-protection/requests/r1/people?name=Asha", headers={**head, "X-User-Role": "Reviewer"}).status_code == 403


def test_every_kind_has_a_query_and_a_permission_the_product_knows():
    known = {(r, a) for r, acts in permissions.PERMISSIONS.items() for a in acts}
    assert set(svc._ROWS) == set(person_record.BY_KEY) and {(r.table, r.column) for k in person_record.KINDS for r in k.related} == set(svc._COUNTS)
    for k in person_record.KINDS:
        assert k.may in known, (k.key, k.may)
        assert bool(k.of_client) == any("{client}" in s.who for s in k.shared), k.key

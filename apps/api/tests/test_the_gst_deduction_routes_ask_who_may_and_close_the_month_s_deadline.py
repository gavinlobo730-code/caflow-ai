"""The routes of GST deducted at source (POST-B-102: `routers/gst_tds.py`), and the client doors a registration to deduct or to collect is recorded through.

THE RULES UNDER TEST
    * reading asks `gst.read`, everything that changes a month `gst.compute`, and recording or taking off the return filed on the portal `gst.approve`;
    * a client out of the caller's reach is refused by every route, before anything is read;
    * a body that cannot be right is a 422, and never reaches the books;
    * recording the GSTR-7 closes the calendar's own GSTR-7 for that month;
    * a purchase bill tax was deducted from, and an invoice a customer deducted from, are not cancelled;
    * a client's main number is checked by the shape of the kind of registration it is, on create and on edit.
"""
from __future__ import annotations

import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient
from pydantic import ValidationError

import routers.clients as clients
import routers.gst_tds as routes
import routers.purchase_bills as bills
import routers.sales_invoices as invoices
from core.auth import get_current_user
from domain import compliance_record_service as crs
from mock_data import MOCK_COMPLIANCE_RECORDS
from models.client import ClientCreate, ClientUpdate
from repositories.compliance_records_repository import compliance_records_repo
from tests._gst_tds_books import CLIENT, DEDUCTOR, FIRM, MH, SEPTEMBER, a_bill, a_client_that_deducts, deduct

USER = {"id": "U-1", "auth_user_id": "A-1", "firm_id": FIRM, "role": "Partner", "email": "p@f.test"}
OF_A_DEDUCTOR, OF_AN_OPERATOR = "27AAAAA0000A1DB", "27AAAAA0000A1CD"


@pytest.fixture
def db(monkeypatch):
    d = a_client_that_deducts(monkeypatch)
    monkeypatch.setattr(routes, "_db", lambda: d)
    monkeypatch.setattr(routes, "log_event", lambda *a, **k: None)
    return d


def _app(user=None) -> TestClient:
    app = FastAPI()
    app.include_router(routes.router)
    app.dependency_overrides[get_current_user] = lambda: user or USER
    return TestClient(app)


def _pairs() -> dict[tuple[str, str], tuple[str, str]]:
    out = {}
    for r in routes.router.routes:
        asked = [d.call for d in r.dependant.dependencies if hasattr(d.call, "rbac_resource")]
        assert len(asked) == 1, r.path
        out[(sorted(r.methods)[0], r.path.removeprefix("/api/gst-tds"))] = (asked[0].rbac_resource, asked[0].rbac_action)
    return out


def test_each_route_asks_the_permission_its_work_needs():
    pairs = _pairs()
    assert {k for k, v in pairs.items() if v == ("gst", "read")} == {k for k in pairs if k[0] == "GET"}
    assert {k[1] for k, v in pairs.items() if v == ("gst", "approve")} == {"/filed", "/filed/take-back"}
    assert {v for k, v in pairs.items() if k[0] == "POST"} == {("gst", "compute"), ("gst", "approve")} and len(pairs) == 15


_DOCUMENT = {"client_id": CLIENT, "gstin": DEDUCTOR, "vendor_id": "V-1", "document_no": "ADV/1", "document_date": "2026-09-02", "document_value_paise": 2_36_000_00, "inter_state": False,
             "deducted_on": "2026-09-02", "liable_paise": 2_00_000_00}


@pytest.mark.parametrize("method, path, body", [
    ("get", f"/month?client_id={CLIENT}&gstin={DEDUCTOR}&period={SEPTEMBER}", None), ("get", f"/entries/d?client_id={CLIENT}", None), ("get", f"/credits?client_id={CLIENT}", None),
    ("post", "/deducts-on", {"client_id": CLIENT, "gstin": DEDUCTOR, "deducts_on": "metal_scrap"}),
    ("post", "/deductions/bill", {"client_id": CLIENT, "gstin": DEDUCTOR, "purchase_bill_id": "b", "deducted_on": "2026-09-12"}), ("post", "/deductions/document", _DOCUMENT),
    ("post", "/deductions/correct", {**_DOCUMENT, "replaces": ["d"]}), ("post", f"/deductions/d/take-back?client_id={CLIENT}", None),
    ("post", "/not-due", {"client_id": CLIENT, "gstin": DEDUCTOR, "purchase_bill_ids": ["b"], "reason": "not_metal_scrap"}), ("post", "/not-due/ask-again", {"client_id": CLIENT, "purchase_bill_id": "b"}),
    ("post", "/filed", {"client_id": CLIENT, "gstin": DEDUCTOR, "period": SEPTEMBER, "filed_on": "2026-10-08", "arn": "A"}),
    ("post", "/filed/take-back", {"client_id": CLIENT, "gstin": DEDUCTOR, "period": SEPTEMBER}),
    ("post", "/credits", {"client_id": CLIENT, "gstin": MH, "kind": "tds", "customer_id": "C-1", "taken_on": "2026-09-20", "liable_paise": 100, "igst_paise": 2}),
    ("post", "/credits/c/accepted", {"client_id": CLIENT, "accepted_on": "2026-10-02"}), ("post", f"/credits/c/take-back?client_id={CLIENT}", None)])
def test_a_client_out_of_reach_is_refused_by_every_route(db, monkeypatch, method, path, body):
    def no(_user, client_id):
        raise HTTPException(status_code=404, detail="Client not found")
    monkeypatch.setattr(routes, "assert_client_access", no)
    answered = getattr(_app(), method)(f"/api/gst-tds{path}", **({"json": body} if body is not None else {}))
    assert (answered.status_code, answered.json()["detail"]) == (404, "Client not found")


@pytest.mark.parametrize("path, body", [
    ("/deducts-on", {"client_id": CLIENT, "gstin": DEDUCTOR, "deducts_on": "everything"}),
    ("/deductions/bill", {"client_id": CLIENT, "gstin": DEDUCTOR, "purchase_bill_id": "b", "deducted_on": "31/09/2026"}),
    ("/deductions/bill", {"client_id": CLIENT, "gstin": DEDUCTOR, "purchase_bill_id": "b", "deducted_on": "2026-09-12", "liable_paise": 0}),
    ("/deductions/document", {**_DOCUMENT, "document_no": "   "}), ("/deductions/document", {**_DOCUMENT, "document_value_paise": 0}), ("/deductions/document", {**_DOCUMENT, "liable_paise": -1}),
    ("/deductions/correct", {**_DOCUMENT, "replaces": []}), ("/not-due", {"client_id": CLIENT, "gstin": DEDUCTOR, "purchase_bill_ids": [], "reason": "other"}),
    ("/not-due", {"client_id": CLIENT, "gstin": DEDUCTOR, "purchase_bill_ids": ["b"], "reason": "because"}),
    ("/filed", {"client_id": CLIENT, "gstin": DEDUCTOR, "period": "132026", "filed_on": "2026-10-08", "arn": "A"}),
    ("/filed", {"client_id": CLIENT, "gstin": DEDUCTOR, "period": SEPTEMBER, "filed_on": "2026-10-08", "arn": "  "}),
    ("/credits", {"client_id": CLIENT, "gstin": MH, "kind": "gift", "customer_id": "C-1", "taken_on": "2026-09-20", "liable_paise": 100})])
def test_a_body_that_cannot_be_right_never_reaches_the_books(db, path, body):
    assert _app().post(f"/api/gst-tds{path}", json=body).status_code == 422
    assert not db.rows("gst_tds_deductions") and not db.rows("gst_tds_returns") and not db.rows("gst_tds_credits")


def test_a_month_is_worked_through_the_routes_from_the_bill_to_the_filing(db, monkeypatch):
    monkeypatch.setattr(routes.gst_return_closes_obligation, "close_for_filed_return", lambda *a, **k: {"closed": True})
    a_bill(db, "B1")
    app = _app()
    made = app.post("/api/gst-tds/deductions/bill", json={"client_id": CLIENT, "gstin": DEDUCTOR, "purchase_bill_id": "B1", "deducted_on": "2026-09-12"}).json()["data"]
    assert made["voucher_no"] == "GTD/26-27/0001"
    filed = app.post("/api/gst-tds/filed", json={"client_id": CLIENT, "gstin": DEDUCTOR, "period": SEPTEMBER, "filed_on": "2026-10-08", "arn": " aa270926000001a "}).json()["data"]
    assert filed["arn"] == "AA270926000001A" and filed["obligation"] == {"closed": True}
    month = app.get(f"/api/gst-tds/month?client_id={CLIENT}&gstin={DEDUCTOR}&period={SEPTEMBER}").json()["data"]
    assert month["filed"]["arn"] == "AA270926000001A" and month["return"]["tax_paise"] == 8_000_00


@pytest.fixture
def calendar(monkeypatch, db):
    import services.audit_service as au
    import services.timeline_service as ts
    MOCK_COMPLIANCE_RECORDS.clear()
    monkeypatch.setattr(crs, "_filing_db", lambda: db)
    monkeypatch.setattr(au, "log_event", lambda *a, **k: None)
    monkeypatch.setattr(ts.timeline_service, "log", lambda *a, **k: None)
    for kind, first, last in (("GSTR7", "2026-09-01", "2026-09-30"), ("GSTR7", "2026-08-01", "2026-08-31"), ("GSTR3B", "2026-09-01", "2026-09-30")):
        compliance_records_repo.create({"firm_id": FIRM, "client_id": CLIENT, "compliance_type": "GST", "obligation_type": kind, "period_label": kind, "period_start": first, "period_end": last,
                                        "due_date": "2026-10-10", "status": "Not Started"})
    yield
    MOCK_COMPLIANCE_RECORDS.clear()


def test_recording_the_return_closes_its_own_month_s_deadline_and_locks_nothing(db, calendar):
    said = _app().post("/api/gst-tds/filed", json={"client_id": CLIENT, "gstin": DEDUCTOR, "period": SEPTEMBER, "filed_on": "2026-10-08", "arn": "AA270926000001A"}).json()["data"]
    assert said["obligation"]["closed"] is True
    kept = {(r["obligation_type"], r["period_start"]): r["status"] for r in compliance_records_repo.find_all(firm_id=FIRM, client_id=CLIENT, compliance_type="GST")}
    assert kept == {("GSTR7", "2026-09-01"): "Filed", ("GSTR7", "2026-08-01"): "Not Started", ("GSTR3B", "2026-09-01"): "Not Started"} and db.rows("filings") == []


def test_a_deadline_that_cannot_be_closed_is_said_and_the_filing_stays(db, monkeypatch):
    def broken(*_a, **_k):
        raise RuntimeError("the calendar is away")
    monkeypatch.setattr(routes.gst_return_closes_obligation, "close_for_filed_return", broken)
    said = _app().post("/api/gst-tds/filed", json={"client_id": CLIENT, "gstin": DEDUCTOR, "period": SEPTEMBER, "filed_on": "2026-10-08", "arn": "A1"}).json()["data"]
    assert said["obligation"]["closed"] is False and "could not be closed" in str(said["obligation"]) and len(db.rows("gst_tds_returns")) == 1


def test_a_bill_tax_was_deducted_from_and_an_invoice_a_customer_deducted_from_are_not_cancelled(db, monkeypatch):
    monkeypatch.setattr(bills, "_USE_MOCK", False)
    monkeypatch.setattr(invoices, "_USE_MOCK", False)
    monkeypatch.setattr(bills, "_assert_bill_scope", lambda *a, **k: None)
    monkeypatch.setattr(invoices, "_assert_invoice_scope", lambda *a, **k: None)
    monkeypatch.setattr("core.supabase_client.get_supabase", lambda *a, **k: db)
    a_bill(db, "B1", debited_paise=0, credit_note_paise=0)
    deduct(db, "B1")
    with pytest.raises(HTTPException) as no:
        bills.cancel_purchase_bill("B1", current_user=USER)
    assert no.value.status_code == 409 and "GST was deducted at source from this bill" in no.value.detail
    db.seed("client_sales_invoices", {"id": "I-1", "firm_id": FIRM, "client_id": CLIENT, "customer_id": "C-1", "invoice_no": "INV/7", "invoice_date": "2026-09-05", "status": "issued",
                                      "total_paise": 100, "paid_paise": 0, "credited_paise": 0, "debit_note_paise": 0, "deleted_at": None})
    db.seed("gst_tds_credits", {"firm_id": FIRM, "client_id": CLIENT, "voucher_no": "GTC/26-27/0001", "sales_invoice_id": "I-1", "cancelled_at": None})
    with pytest.raises(HTTPException) as no:
        invoices.cancel_invoice("I-1", current_user=USER)
    assert no.value.status_code == 409 and "GTC/26-27/0001" in no.value.detail


# ── The client's own number ──────────────────────────────────────────────────

def _client(**more) -> dict:
    return {"client_name": "Public Works Division", "entity_type": "Private Limited", "pan": "AAPFU0939F", **more}


@pytest.mark.parametrize("kind, number", [(None, "27AAAAA0000A1Z2"), ("regular", "27AAAAA0000A1Z2"), ("tds_deductor", OF_A_DEDUCTOR), ("tcs_collector", OF_AN_OPERATOR)])
def test_a_main_number_of_its_own_kind_is_taken(kind, number):
    assert ClientCreate(**_client(gstin=number.lower(), gst_registration_type=kind)).gstin == number
    assert ClientUpdate(gstin=number.lower(), gst_registration_type=kind).gstin == number


@pytest.mark.parametrize("kind, number", [("regular", OF_A_DEDUCTOR), (None, OF_AN_OPERATOR), ("tcs_collector", "27AAAAA0000A1Z2"), ("tds_deductor", "27AAAAA0000A1DC")])
def test_a_number_of_another_kind_is_refused_on_create(kind, number):
    with pytest.raises(ValidationError) as no:
        ClientCreate(**_client(gstin=number, gst_registration_type=kind))
    assert no.value.error_count() == 1 and "PAN: its" not in str(no.value)


def test_an_edit_that_sends_the_number_alone_is_judged_with_the_kind_on_record():
    """The body cannot know the stored kind, so it refuses only what is no number at all, and the route asks with the row."""
    assert ClientUpdate(gstin=OF_A_DEDUCTOR).gstin == OF_A_DEDUCTOR
    with pytest.raises(ValidationError):
        ClientUpdate(gstin="27AAAAA0000A1DC")
    with pytest.raises(HTTPException) as no:
        clients._refuse_a_number_of_another_kind({"gst_registration_type": "regular", "gstin": OF_A_DEDUCTOR}, {"gstin": OF_A_DEDUCTOR})
    assert no.value.status_code == 422
    clients._refuse_a_number_of_another_kind({"gst_registration_type": "tds_deductor", "gstin": OF_A_DEDUCTOR}, {"gstin": OF_A_DEDUCTOR})
    with pytest.raises(HTTPException):
        clients._refuse_a_number_of_another_kind({"gst_registration_type": "regular", "gstin": OF_A_DEDUCTOR}, {"gst_registration_type": "regular"})
    clients._refuse_a_number_of_another_kind({"gst_registration_type": "regular", "gstin": OF_A_DEDUCTOR}, {"mobile": "1"})

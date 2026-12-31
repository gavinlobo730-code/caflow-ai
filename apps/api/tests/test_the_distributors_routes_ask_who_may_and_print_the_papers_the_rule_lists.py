"""The routes of an Input Service Distributor's month, its printed papers and its deadline (POST-B-102: `routers/isd.py`, `services/isd_pdf_service.py`).

THE RULES UNDER TEST
    * reading asks `gst.read`, everything that changes the month `gst.compute`, and recording or taking off the return filed on the portal `gst.approve`;
    * a client out of the caller's reach is refused by every route, before anything is read;
    * a body that cannot be right is a 422 with a sentence, and never reaches the books;
    * the ISD invoice, its credit note and the Rule 54(1A) document print the particulars Rule 54 lists, each registration with its own address, and say what they are for;
    * recording the GSTR-6 closes the calendar's own GSTR-6 for that month, and writes no `filings` row: no return of the client is locked by it;
    * a purchase bill whose credit was distributed and not filed is not cancelled.
"""
from __future__ import annotations

import io

import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient
from pypdf import PdfReader

import routers.isd as routes
import routers.purchase_bills as bills
import services.isd_records_service as records
from core import authz
from core.auth import get_current_user
from services import compliance_record_service as crs
from repositories.compliance_records_repository import compliance_records_repo
from services import isd_pdf_service as printed
from tests._isd_books import CLIENT, FIRM, ISD, KA, MAY, MH, OTHER, a_bill, a_client_with_a_distributor, a_suppliers_note, filed, issue, turned_over, used_by
from tests import stores

ITS_MEMBERS = {"FIRM-I": ["U-1"]}
ITS_CLIENTS = {FIRM: [CLIENT]}

USER = {"id": "U-1", "auth_user_id": "A-1", "firm_id": FIRM, "role": "Partner", "email": "p@f.test"}


@pytest.fixture
def db(monkeypatch):
    d = a_client_with_a_distributor(monkeypatch)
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
        out[(sorted(r.methods)[0], r.path.removeprefix("/api/isd"))] = (asked[0].rbac_resource, asked[0].rbac_action)
    return out


def test_each_route_asks_the_permission_its_work_needs():
    pairs = _pairs()
    assert {k for k, v in pairs.items() if v == ("gst", "read")} == {k for k in pairs if k[0] == "GET"}
    assert {k[1] for k, v in pairs.items() if v == ("gst", "approve")} == {"/filed", "/filed/take-back"}
    assert {v for k, v in pairs.items() if k[0] == "POST"} == {("gst", "compute"), ("gst", "approve")} and len(pairs) == 17


@pytest.mark.parametrize("method, path, body", [
    ("get", f"/month?client_id={CLIENT}&gstin={ISD}&period={MAY}", None), ("get", f"/received?client_id={CLIENT}&gstin={KA}", None), ("get", f"/runs/r?client_id={CLIENT}", None),
    ("post", "/recipient-year", {"client_id": CLIENT, "recipient": KA, "financial_year": "2025-26", "turnover_paise": 1}), ("post", "/recipient/remove", {"client_id": CLIENT, "state_code": "33"}),
    ("post", "/used-by", {"client_id": CLIENT, "gstin": ISD, "source_kind": "bill", "source_id": "b-1", "to_all": True}),
    ("post", "/issue", {"client_id": CLIENT, "gstin": ISD, "period": MAY, "dated": "2026-05-31"}), ("post", "/take-back", {"client_id": CLIENT, "gstin": ISD, "period": MAY}),
    ("post", "/put-right", {"client_id": CLIENT, "gstin": ISD, "period": MAY, "source_id": "b-1", "to_all": True}),
    ("post", "/transfers", {"client_id": CLIENT, "gstin": ISD, "source_kind": "bill", "source_id": "b-1", "dated": "2026-05-31"}), ("post", f"/transfers/t/take-back?client_id={CLIENT}", None),
    ("post", "/received", {"client_id": CLIENT, "gstin": KA, "isd_gstin": ISD, "kind": "invoice", "document_no": "A", "document_date": "2026-05-31", "period": MAY}),
    ("post", f"/received/d/take-back?client_id={CLIENT}", None), ("post", "/filed", {"client_id": CLIENT, "gstin": ISD, "period": MAY, "filed_on": "2026-06-12", "arn": "A"}),
    ("post", "/filed/take-back", {"client_id": CLIENT, "gstin": ISD, "period": MAY}), ("get", f"/documents/d/pdf?client_id={CLIENT}", None), ("get", f"/transfers/t/pdf?client_id={CLIENT}", None)])
def test_a_client_out_of_reach_is_refused_by_every_route(db, monkeypatch, method, path, body):
    def _no(user, client_id, **_):
        raise HTTPException(status_code=404, detail="Client not found")
    monkeypatch.setattr(routes, "assert_client_access", _no)
    said = getattr(_app(), method)(f"/api/isd{path}", **({"json": body} if body else {}))
    assert said.status_code == 404 and said.json()["detail"] == "Client not found"


def test_an_executive_prepares_the_month_and_does_not_record_it_filed(db):
    executive = _app({**USER, "role": "Executive"})
    a_bill(db, "b-1")
    assert executive.post("/api/isd/used-by", json={"client_id": CLIENT, "gstin": ISD, "source_kind": "bill", "source_id": "b-1", "to_all": False, "recipients": [KA]}).status_code == 200
    assert executive.post("/api/isd/issue", json={"client_id": CLIENT, "gstin": ISD, "period": MAY, "dated": "2026-05-31"}).json()["data"]["documents"][0]["document_no"] == "ISD/26-27/0001"
    assert executive.post("/api/isd/filed", json={"client_id": CLIENT, "gstin": ISD, "period": MAY, "filed_on": "2026-06-12", "arn": "AA1"}).status_code == 403
    assert _app({**USER, "role": "Reviewer"}).post("/api/isd/take-back", json={"client_id": CLIENT, "gstin": ISD, "period": MAY}).status_code == 403
    assert _app({**USER, "role": "Reviewer"}).get(f"/api/isd/month?client_id={CLIENT}&gstin={ISD}&period={MAY}").json()["data"]["documents"][0]["name"] == "Karnataka"


@pytest.mark.parametrize("path, body, said", [
    ("/put-right", {"client_id": CLIENT, "gstin": ISD, "period": MAY, "source_id": "b", "to_all": True, "recipients": [KA]}, "Choose who really used this service"),
    ("/filed", {"client_id": CLIENT, "gstin": ISD, "period": MAY, "filed_on": "2026-06-12", "arn": "  "}, "Enter the acknowledgement number"),
    ("/issue", {"client_id": CLIENT, "gstin": ISD, "period": "132026", "dated": "2026-05-31"}, "period"),
    ("/received", {"client_id": CLIENT, "gstin": KA, "isd_gstin": ISD, "kind": "invoice", "document_no": "a very long number", "document_date": "2026-05-31", "period": MAY}, "document_no"),
    ("/recipient-year", {"client_id": CLIENT, "recipient": KA, "financial_year": "2025-27", "turnover_paise": 1}, "financial_year"),
    ("/recipient-year", {"client_id": CLIENT, "recipient": KA, "financial_year": "2025-26", "turnover_paise": -1}, "turnover_paise")])
def test_a_body_that_cannot_be_right_is_refused_at_the_door(db, path, body, said):
    answer = _app().post(f"/api/isd{path}", json=body)
    assert answer.status_code == 422 and said in answer.text


def test_the_entry_of_a_distribution_opens_its_own_distributors_month_even_once_taken_back(db):
    """The ledger row of the entry that moves central and State credit to integrated tax names the RUN. A run of another client, or an ISD invoice typed here, is not found."""
    a_bill(db, "b-1")
    used_by(db, "b-1", KA)
    issue(db)
    run = db.rows("isd_documents")[0]["run_id"]
    here, asked = _app(), f"/api/isd/runs/{run}?client_id={CLIENT}"
    assert run and here.get(asked).json()["data"] == {"gstin": ISD, "period": MAY}
    assert here.get(f"/api/isd/runs/{run}?client_id={OTHER}").status_code == 404 and here.get(f"/api/isd/runs/nobody?client_id={CLIENT}").status_code == 404
    assert here.post("/api/isd/take-back", json={"client_id": CLIENT, "gstin": ISD, "period": MAY}).status_code == 200
    assert here.get(asked).json()["data"] == {"gstin": ISD, "period": MAY}, "the entry and its reversal stay in the books, and still open"


# ── The papers ───────────────────────────────────────────────────────────────

def _words(content: bytes) -> str:
    return " ".join(" ".join(p.extract_text() or "" for p in PdfReader(io.BytesIO(content)).pages).split())


def test_the_isd_invoice_prints_rule_54_1s_particulars_and_says_what_it_is_for(db):
    turned_over(db, MH=50, KA=30, GJ=20)
    a_bill(db, "b-1")
    a_bill(db, "b-2", blocked=True, rupees=1_000)
    for b in ("b-1", "b-2"):
        used_by(db, b)
    issue(db)
    ka = next(d for d in db.rows("isd_documents") if d["recipient"] == KA)
    answer = _app().get(f"/api/isd/documents/{ka['id']}/pdf?client_id={CLIENT}")
    assert answer.headers["content-type"] == "application/pdf" and f'filename="{ka["document_no"].replace("/", "-")}.pdf"' in answer.headers["content-disposition"]
    text = _words(answer.content)
    for part in ("Input Service Distributor invoice", printed.ONLY_TO_DISTRIBUTE, ka["document_no"], "31 May 2026", "A Limited", ISD, "Office 27", KA, "Office 29",
                 "Integrated tax Rs. 5,400.00 Rs. 54.00 Rs. 5,454.00", "Authorised signatory"):
        assert part in text, part
    assert "₹" not in text and "cancelled" not in text


def test_an_isd_credit_note_names_the_invoice_it_answers_and_a_cancelled_one_says_so(db):
    a_bill(db, "b-1", inter=True)
    a_suppliers_note(db, "n-1", bill="b-1", inter=True)
    used_by(db, "b-1", MH)
    issue(db)
    note = next(d for d in db.rows("isd_documents") if d["kind"] == "credit_note")
    text = _words(printed.isd_document_page(db, FIRM, CLIENT, note["id"])[0])
    assert "Input Service Distributor credit note" in text and "Against invoice ISD/26-27/0001 of 31 May 2026" in text and "1 Main Road" in text, "the main registration prints the client's own address"
    note["cancelled_at"] = "2026-06-01T00:00:00+00:00"
    assert "This document was cancelled." in _words(printed.isd_document_page(db, FIRM, CLIENT, note["id"])[0])


def test_the_rule_54_1a_document_prints_the_supplier_the_value_the_rate_and_the_credit(db):
    a_bill(db, "r-1", under=None, rcm=True)
    made = records.pass_credit_to_an_isd(db, FIRM, CLIENT, ISD, source_kind="bill", source_id="r-1", dated="2026-05-15", by=None)
    text = _words(_app().get(f"/api/isd/transfers/{made['id']}/pdf?client_id={CLIENT}").content)
    for part in ("Invoice to transfer the credit of a common input service", "Rule 54(1A)", "RCI/26-27/0001", "15 May 2026", "Airtel, GSTIN 27CCCCC2222C1Z8", "INV-r-1", MH, ISD,
                 "9984 Rs. 1,00,000.00 18% Rs. 9,000.00 Rs. 9,000.00"):
        assert part in text, part


def test_a_paper_of_another_client_or_one_received_is_not_found(db):
    a_bill(db, "b-1")
    used_by(db, "b-1", KA)
    issue(db)
    paper = db.rows("isd_documents")[0]
    for client in (OTHER, "nobody"):
        assert _app().get(f"/api/isd/documents/{paper['id']}/pdf?client_id={client}").status_code == 404
    paper["origin"] = "received"
    assert _app().get(f"/api/isd/documents/{paper['id']}/pdf?client_id={CLIENT}").status_code == 404, "that is the distributor's own paper"


# ── The deadline ─────────────────────────────────────────────────────────────

@pytest.fixture
def calendar(monkeypatch, db):
    import services.audit_service as au
    import services.timeline_service as ts
    stores.COMPLIANCE_RECORDS_ROWS.clear()
    monkeypatch.setattr(crs, "_filing_db", lambda: db)
    monkeypatch.setattr(au, "log_event", lambda *a, **k: None)
    monkeypatch.setattr(ts.timeline_service, "log", lambda *a, **k: None)
    made = {kind: compliance_records_repo.create({
        "firm_id": FIRM, "client_id": CLIENT, "compliance_type": "GST", "obligation_type": kind, "period_label": kind, "period_start": "2026-05-01", "period_end": "2026-05-31",
        "due_date": "2026-06-13", "status": "Not Started"}) for kind in ("GSTR6", "GSTR3B")}
    yield made
    stores.COMPLIANCE_RECORDS_ROWS.clear()


def _filed_through_the_door(user=None):
    return _app(user).post("/api/isd/filed", json={"client_id": CLIENT, "gstin": ISD, "period": MAY, "filed_on": "2026-06-12", "arn": " aa270526000001a "}).json()["data"]


def test_recording_the_return_closes_its_own_deadline_and_locks_nothing(db, calendar):
    said = _filed_through_the_door()
    assert said["obligation"]["closed"] is True and said["arn"] == "AA270526000001A"
    kept = {r["obligation_type"]: r["status"] for r in compliance_records_repo.find_all(firm_id=FIRM, client_id=CLIENT, compliance_type="GST")}
    assert kept == {"GSTR6": "Filed", "GSTR3B": "Not Started"} and db.rows("filings") == []


def test_a_second_distributor_still_to_file_keeps_it_open(db, calendar):
    db.seed("client_gst_registrations", {**{k: v for k, v in db.rows("client_gst_registrations")[0].items() if k != "id"}, "gstin": "27AAAAA0000A3Z0"})
    said = _filed_through_the_door()["obligation"]
    assert said["closed"] is False and "27AAAAA0000A3Z0" in said["message"] and "files GSTR-6 under 2 registrations" in said["message"]


def test_somebody_without_compliance_records_the_return_and_is_told_the_deadline_is_open(db, calendar):
    said = _filed_through_the_door({**USER, "permission_overrides": {"compliance:write": False}})
    assert said["obligation"]["closed"] is False and "Your access does not include Compliance" in said["obligation"]["message"]


# ── Cancelling a bill ────────────────────────────────────────────────────────

def test_a_purchase_bill_is_not_cancelled_under_its_distribution(db, monkeypatch):
    from tests.e2e_harness import wire_e2e
    wire_e2e(monkeypatch, db, [bills])
    a_bill(db, "b-1", paid_paise=0, debited_paise=0, credit_note_paise=0, journal_entry_id="J-1")
    used_by(db, "b-1", KA)
    issue(db)
    with pytest.raises(HTTPException) as e:
        bills.cancel_purchase_bill("b-1", current_user=USER)
    assert e.value.status_code == 409 and "Take that month's distribution back first" in e.value.detail and db.rows("purchase_bills")[0]["status"] == "received"


def test_authz_is_the_one_every_client_route_asks():
    assert routes.assert_client_access is authz.assert_client_access


def test_a_month_filed_twice_keeps_the_last_word(db):
    filed(db)
    filed(db, on="2026-06-13")
    assert [r["filed_on"] for r in db.rows("isd_returns")] == ["2026-06-13"]

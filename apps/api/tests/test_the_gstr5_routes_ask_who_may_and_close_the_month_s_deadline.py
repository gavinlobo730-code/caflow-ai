"""The routes of FORM GSTR-5 (POST-A-966, `routers/gstr5.py`).

THE RULES UNDER TEST
    * reading asks `gst.read`, and recording or taking off the return filed on the portal asks `gst.approve`, because it closes the month;
    * a client out of the caller's reach is refused by every route, before anything is read;
    * a body that cannot be right is a 422 and records nothing;
    * recording the return closes the calendar's own GSTR-5 of that month, and the calendar's own tick closes the month to new entries as a GSTR-1's does;
    * the sheet to type from holds every row of every table.
"""
from __future__ import annotations

import csv
import io

import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient

import routers.gstr5 as routes
from core.auth import get_current_user
from domain import compliance_record_service as crs
from mock_data import MOCK_COMPLIANCE_RECORDS
from repositories.compliance_records_repository import compliance_records_repo
from services import gst_filing_record_service as filings, period_lock_service
from tests import _gstr5_books as b
from tests._gstr5_books import CLIENT, FIRM, NRTP, SEPTEMBER

USER = {"id": "U-1", "auth_user_id": "A-1", "firm_id": FIRM, "role": "Partner", "email": "p@f.test"}
MONTH = f"client_id={CLIENT}&gstin={NRTP}&period={SEPTEMBER}"
FILED = {"client_id": CLIENT, "gstin": NRTP, "period": SEPTEMBER, "filed_on": "2026-10-10", "arn": " aa270926000001a "}


@pytest.fixture
def db(monkeypatch):
    d = b.a_non_resident(monkeypatch)
    monkeypatch.setattr(routes, "_db", lambda: d)
    monkeypatch.setattr(routes, "log_event", lambda *a, **k: None)
    return d


def _app() -> TestClient:
    app = FastAPI()
    app.include_router(routes.router)
    app.dependency_overrides[get_current_user] = lambda: USER
    return TestClient(app)


def test_each_route_asks_the_permission_its_work_needs():
    pairs = {}
    for r in routes.router.routes:
        asked = [d.call for d in r.dependant.dependencies if hasattr(d.call, "rbac_resource")]
        assert len(asked) == 1, r.path
        pairs[(sorted(r.methods)[0], r.path.removeprefix("/api/gstr5"))] = (asked[0].rbac_resource, asked[0].rbac_action)
    assert pairs == {("GET", ""): ("gst", "read"), ("GET", "/csv"): ("gst", "read"), ("POST", "/filed"): ("gst", "approve"), ("POST", "/filed/take-back"): ("gst", "approve")}


@pytest.mark.parametrize("method,path,body", [("get", f"?{MONTH}", None), ("get", f"/csv?{MONTH}", None), ("post", "/filed", FILED), ("post", "/filed/take-back", {k: FILED[k] for k in ("client_id", "gstin", "period")})])
def test_a_client_out_of_reach_is_refused_by_every_route(db, monkeypatch, method, path, body):
    def no(_user, _client_id):
        raise HTTPException(status_code=404, detail="Client not found")
    monkeypatch.setattr(routes, "assert_client_access", no)
    answered = getattr(_app(), method)(f"/api/gstr5{path}", **({"json": body} if body else {}))
    assert (answered.status_code, answered.json()["detail"]) == (404, "Client not found")


@pytest.mark.parametrize("wrong", [{"period": "132026"}, {"filed_on": "10/10/2026"}, {"arn": "   "}, {"gstin": "27"}])
def test_a_body_that_cannot_be_right_records_nothing(db, wrong):
    assert _app().post("/api/gstr5/filed", json={**FILED, **wrong}).status_code == 422
    assert not db.rows("gstr5_returns") and not db.rows("filings")


@pytest.fixture
def calendar(monkeypatch, db):
    import services.audit_service as au
    import services.timeline_service as ts
    MOCK_COMPLIANCE_RECORDS.clear()
    monkeypatch.setattr(crs, "_filing_db", lambda: db)
    monkeypatch.setattr(au, "log_event", lambda *a, **k: None)
    monkeypatch.setattr(ts.timeline_service, "log", lambda *a, **k: None)
    row = compliance_records_repo.create({"firm_id": FIRM, "client_id": CLIENT, "obligation_type": "GSTR5", "compliance_type": "GST", "period_label": "GSTR-5 September 2026", "period_start": "2026-09-01",
                                          "period_end": "2026-09-30", "due_date": "2026-10-13", "status": "Not Started", "priority": "High"})
    yield row
    MOCK_COMPLIANCE_RECORDS.clear()


def test_recording_the_return_closes_its_deadline_and_taking_it_back_opens_the_month(db, calendar):
    app = _app()
    out = app.post("/api/gstr5/filed", json=FILED).json()["data"]
    assert out["arn"] == "AA270926000001A" and out["obligation"]["closed"] is True
    held = compliance_records_repo.find_by_id(calendar["id"], firm_id=FIRM)
    assert held["status"] == "Filed" and len([f for f in db.rows("filings") if not f.get("deleted_at")]) == 1
    assert app.get(f"/api/gstr5?{MONTH}").json()["data"]["filed"] == {"filed_on": "2026-10-10", "arn": "AA270926000001A"}
    assert app.post("/api/gstr5/filed/take-back", json={k: FILED[k] for k in ("client_id", "gstin", "period")}).status_code == 200
    assert period_lock_service.lock_reason(db, FIRM, CLIENT, "2026-09-20") is None


def test_the_calendars_own_tick_closes_the_month_too(db):
    """`public.filings` is what the period lock reads, and a GSTR-5 is the non-resident's GSTR-1 and GSTR-3B in one."""
    row = filings.record_obligation_filing(db, record={"firm_id": FIRM, "client_id": CLIENT, "obligation_type": "GSTR5", "period_start": "2026-09-01", "period_end": "2026-09-30"}, filed_date="2026-10-11")
    assert row["filing_type"] == "GSTR-5"
    assert period_lock_service.lock_reason(db, FIRM, CLIENT, "2026-09-20").startswith("GSTR-5 covering this date was filed on 11 Oct 2026")
    # The workspace's own record afterwards fills that row in and does not make a second.
    _app().post("/api/gstr5/filed", json=FILED)
    live = [f for f in db.rows("filings") if not f.get("deleted_at")]
    assert [(f["filed_date"], f["acknowledgement_number"]) for f in live] == [("2026-10-10", "AA270926000001A")]


def test_the_sheet_holds_every_row_of_every_table(db):
    b.a_busy_september(db)
    answered = _app().get(f"/api/gstr5/csv?{MONTH}")
    assert answered.headers["content-disposition"] == f'attachment; filename="gstr-5-{NRTP}-{SEPTEMBER}.csv"'
    rows = list(csv.DictReader(io.StringIO(answered.text)))
    assert [(r["Table"], r["Number"], r["Taxable value"]) for r in rows] == [
        ("3", "7654321", "888000.00"), ("5", "S-1", "1000000.00"), ("5", "S-2", "200000.00"), ("6", "S-3", "150000.00"), ("8B", "CN-1", "100000.00"), ("7A", "", "40000.00"), ("7B", "", "50000.00"),
        ("10A", "", "1340000.00"), ("10C", "", "50000.00")]
    assert (rows[0]["Credit: integrated tax"], rows[4]["Original number"], rows[4]["What"]) == ("159840.00", "S-1", "Credit note")

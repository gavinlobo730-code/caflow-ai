"""
The firm-level tracker's Mark Filed walks the obligation to Filed through its own door, and that closes the period — GST-14, POST-B-326.

WHAT WAS WRONG, TWICE
    GST-14: the /gst tracker wrote filing_status, filed_date and arn_number straight into compliance_calendar over PostgREST, so rbac()
    never ran, nothing reached public.filings (the ONLY table journal_period_lock_reason reads) and a return marked filed did not lock its
    period. The fix sent the tick through the API and wrote the filings row beside the calendar row.

    POST-B-326: that still left two deadline lists. The tick moved the calendar row to filed and left the obligation on Deadlines, the
    client's Compliance tab and the risk engine "Not Started", so one GSTR-3B was filed on one screen and not started on the next
    (production had exactly that row). The owner decided on 1-12-2026 that there is one list: the tracker lists the obligations, and its
    tick is the obligation's own door, `compliance_record_service.mark_filed`.

WHAT THIS ASSERTS
    The tick walks the obligation to Filed, writes the filings row and therefore closes the period, over the obligation's OWN bounds (a QRMP
    quarter locks all three months); a second tick records nothing again and says so; where a type closes no period it SAYS SO; a prepared
    return still in draft in the workspace is reported back; another firm's obligation is not found; a malformed or future date is refused
    before anything moves.
"""
from __future__ import annotations

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from core.auth import get_current_user
from domain import compliance_record_service as crs
from mock_data import MOCK_COMPLIANCE_RECORDS
from repositories.compliance_records_repository import compliance_records_repo
from services import period_lock_service
from tests.e2e_harness import FakeDB

PARTNER = {"id": "u1", "firm_id": "F1", "role": "Partner",
           "email": "p@f1.test", "auth_user_id": "auth-partner"}


@pytest.fixture
def app_db(monkeypatch):
    import routers.compliance as mod
    import services.audit_service as au
    import services.timeline_service as ts
    MOCK_COMPLIANCE_RECORDS.clear()
    db = FakeDB()
    db.seed("firms", {"id": "F1", "name": "F1", "locked_financial_years": []})
    # The obligation store runs in its mock mode; the filing row and the workspace's returns are in the one in-memory database.
    monkeypatch.setattr(crs, "_filing_db", lambda: db)
    monkeypatch.setattr(mod, "_USE_MOCK", False)
    monkeypatch.setattr(mod, "_tracker_db", lambda: db)
    monkeypatch.setattr(au, "log_event", lambda *a, **k: None)
    monkeypatch.setattr(ts.timeline_service, "log", lambda *a, **k: None)
    app = FastAPI()
    app.include_router(mod.router)
    app.dependency_overrides[get_current_user] = lambda: PARTNER
    yield app, db
    MOCK_COMPLIANCE_RECORDS.clear()


def _obligation(otype="GSTR3B", start="2026-06-01", end="2026-06-30", firm="F1", client="C1", status="Not Started"):
    return compliance_records_repo.create({
        "firm_id": firm, "client_id": client, "compliance_type": "GST", "obligation_type": otype,
        "period_label": f"{otype} {start}", "period_start": start, "period_end": end, "due_date": "2026-07-20", "status": status})


def _mark(app, rec, body=None):
    return TestClient(app, raise_server_exceptions=False).patch(
        f"/api/compliance/calendar/{rec['id']}/filed",
        json=body or {"filed_date": "2026-07-20", "arn": "AA2706260000001"})


def _now(rec):
    return compliance_records_repo.find_by_id(rec["id"])


# ── the defect ───────────────────────────────────────────────────────────────

def test_marking_a_gstr3b_filed_closes_its_period(app_db):
    app, db = app_db
    rec = _obligation()
    assert period_lock_service.lock_reason(db, "F1", "C1", "2026-06-15") is None

    r = _mark(app, rec)

    assert r.status_code == 200, r.text
    data = r.json()["data"]
    assert data["filing_recorded"] is True and data["filing_not_recorded_reason"] is None
    assert (data["period_locked_from"], data["period_locked_to"]) == ("2026-06-01", "2026-06-30")
    reason = period_lock_service.lock_reason(db, "F1", "C1", "2026-06-15")
    assert reason is not None and "GSTR-3B" in reason


def test_the_obligation_itself_is_filed_so_every_screen_says_the_same(app_db):
    """POST-B-326. The tick used to move a calendar row and leave this obligation "Not Started" on Deadlines."""
    app, _db = app_db
    rec = _obligation()

    row = _mark(app, rec).json()["data"]["record"]

    now = _now(rec)
    assert now["status"] == "Filed" and str(now["filed_date"])[:10] == "2026-07-20"
    assert now["acknowledgement_no"] == "AA2706260000001"
    assert (row["filing_status"], row["arn_number"], row["compliance_type"]) == ("filed", "AA2706260000001", "GSTR3B")


def test_the_filings_row_is_what_the_lock_reads(app_db):
    app, db = app_db
    _mark(app, _obligation())

    rows = db.rows("filings")
    assert len(rows) == 1
    row = rows[0]
    assert row["filing_type"] == "GSTR-3B" and row["client_id"] == "C1" and row["filed_date"] == "2026-07-20"
    assert row["period_start"] == "2026-06-01" and row["period_end"] == "2026-06-30"
    assert row["acknowledgement_number"] == "AA2706260000001"


def test_a_gstr1_tick_records_a_gstr1_filing(app_db):
    app, db = app_db
    _mark(app, _obligation("GSTR1", end="2026-06-30"), {"filed_date": "2026-07-11", "arn": "AA1"})
    assert db.rows("filings")[0]["filing_type"] == "GSTR-1"


def test_marking_it_twice_records_nothing_the_second_time_and_says_so(app_db):
    """Two rows claiming the same filing is a lie about the world. The obligation is already Filed, so the second tick records no filing
    and says why, and the filing date stays the one first stated."""
    app, db = app_db
    rec = _obligation()
    _mark(app, rec)

    second = _mark(app, rec, {"filed_date": "2026-07-21", "arn": "AA2706260000002"}).json()["data"]

    assert second["filing_recorded"] is False and "already recorded as filed" in second["filing_not_recorded_reason"]
    assert len(db.rows("filings")) == 1 and db.rows("filings")[0]["filed_date"] == "2026-07-20"


# ── a quarter is a quarter ───────────────────────────────────────────────────

def test_a_qrmp_quarter_locks_the_whole_quarter(app_db):
    app, db = app_db
    _mark(app, _obligation("GSTR1", start="2026-04-01", end="2026-06-30"), {"filed_date": "2026-07-13", "arn": "AA2706260000009"})

    for day in ("2026-04-15", "2026-05-15", "2026-06-15"):
        assert period_lock_service.lock_reason(db, "F1", "C1", day) is not None, day
    assert period_lock_service.lock_reason(db, "F1", "C1", "2026-07-15") is None


# ── what it deliberately does NOT lock, said out loud ────────────────────────

def test_a_gstr9_tick_is_recorded_and_says_it_locked_nothing(app_db):
    """GSTR-9 closes the CORRECTION WINDOW under s.37(3)/s.39(9)/s.16(4), a different rule; recording it here would freeze a whole year."""
    app, db = app_db
    rec = _obligation("GSTR9", start="2025-04-01", end="2026-03-31")

    body = _mark(app, rec, {"filed_date": "2026-08-31", "arn": "AA2708260000001"}).json()["data"]

    assert body["filing_recorded"] is False
    assert "annual return" in body["filing_not_recorded_reason"]
    assert db.rows("filings") == []
    assert _now(rec)["status"] == "Filed"


# ── the disagreement is reported, not hidden ─────────────────────────────────

def test_a_prepared_return_still_in_draft_is_reported_back(app_db):
    app, db = app_db
    rec = _obligation()
    db.seed("gstr3b_returns", {"id": "R1", "firm_id": "F1", "client_id": "C1", "period": "062026", "status": "draft"})

    body = _mark(app, rec).json()["data"]

    assert body["workspace_return"] == {"id": "R1", "period": "062026", "status": "draft", "table": "gstr3b_returns"}


def test_a_return_already_submitted_there_is_not_reported(app_db):
    app, db = app_db
    rec = _obligation()
    db.seed("gstr3b_returns", {"id": "R1", "firm_id": "F1", "client_id": "C1", "period": "062026", "status": "submitted"})

    assert _mark(app, rec).json()["data"]["workspace_return"] is None


# ── scope ────────────────────────────────────────────────────────────────────

def test_another_firms_obligation_is_not_found(app_db):
    app, db = app_db
    rec = _obligation(firm="F2", client="C9")

    assert _mark(app, rec).status_code == 404
    assert db.rows("filings") == [] and _now(rec)["status"] == "Not Started"


# ── the date is validated at the boundary ────────────────────────────────────

def test_a_malformed_filed_date_is_refused_before_anything_moves(app_db):
    app, db = app_db
    rec = _obligation()

    r = _mark(app, rec, {"filed_date": "20-07-2026", "arn": "AA1"})

    assert r.status_code == 422
    assert db.rows("filings") == [] and _now(rec)["status"] == "Not Started"


def test_a_filing_date_in_the_future_is_refused(app_db):
    app, db = app_db
    rec = _obligation()

    r = _mark(app, rec, {"filed_date": "2099-07-20", "arn": "AA1"})

    assert r.status_code == 422
    assert db.rows("filings") == [] and _now(rec)["status"] == "Not Started"


def test_a_filing_date_before_the_period_ends_is_refused_and_nothing_moves(app_db):
    """PRE-A-007, asked by the obligation's door: a June GSTR-3B cannot have been filed on 20 June."""
    app, db = app_db
    rec = _obligation()

    r = _mark(app, rec, {"filed_date": "2026-06-20", "arn": "AA1"})

    assert r.status_code == 422
    assert db.rows("filings") == [] and _now(rec)["status"] == "Not Started"

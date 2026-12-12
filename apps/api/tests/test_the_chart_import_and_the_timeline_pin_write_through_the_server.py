"""THE CHART-OF-ACCOUNTS IMPORT AND THE TIMELINE PIN WRITE THROUGH THE SERVER (POST-A-619, third part, 12-12-2026, IST).

WHAT WAS WRONG. The chart import read the firm's shared chart and inserted the new accounts itself over PostgREST, and the
client feed's pin button wrote `client_timeline_events.is_pinned` the same way, so rbac() and the person's own permission
grid never ran on either. The rules the screens carried now live in two server doors, held here:

* `POST /api/accounting/accounts/import`: a code the firm's shared chart already holds is skipped and counted; a code given
  twice in the file is refused before anything is written; the new accounts go in one statement; it asks accounting:write.
* `PATCH /api/timeline/events/{id}/pin`: the event is found in the caller's firm, its client must be one they may act on
  (404 otherwise, as for an event that does not exist), and only `is_pinned` changes.

`apps/web/scripts/the-chart-import-and-the-timeline-pin-write-through-the-server.test.ts` holds that the screens use them.
"""
from __future__ import annotations

import inspect
from uuid import uuid4

import pytest
from fastapi import HTTPException

import routers.accounting as acct
import routers.timeline as tl
from tests.e2e_harness import FakeDB

FIRM = "firm-1"
USER = {"id": "u1", "firm_id": FIRM, "auth_user_id": "u1", "email": "ca@f.test", "role": "Partner"}


def _row(code, name="Cash", kind="asset", **over):
    return acct.AccountImportRow(account_code=code, account_name=name, account_type=kind, **over)


@pytest.fixture
def chart(monkeypatch):
    db = FakeDB()
    db.seed("chart_of_accounts", {"id": str(uuid4()), "firm_id": FIRM, "client_id": None, "account_code": "1000",
                                  "account_name": "Cash", "account_type": "asset", "is_active": True})
    db.seed("chart_of_accounts", {"id": str(uuid4()), "firm_id": "other-firm", "client_id": None, "account_code": "2000",
                                  "account_name": "Theirs", "account_type": "liability", "is_active": True})
    monkeypatch.setattr(acct, "_prod_db", lambda: db)
    monkeypatch.setattr(acct, "log_event", lambda *a, **k: None)
    return db


def test_a_code_the_firm_already_holds_is_skipped_and_the_rest_go_in(chart):
    res = acct.import_accounts(acct.AccountImportIn(accounts=[
        _row("1000"), _row(" 2000 ", "Creditors", "liability", tax_category=" GST "), _row("3000", "Capital", "equity"),
    ]), current_user=USER)
    assert res["data"] == {"inserted": 2, "attempted": 2, "skipped": 1}
    mine = sorted(r["account_code"] for r in chart.rows("chart_of_accounts") if r["firm_id"] == FIRM)
    assert mine == ["1000", "2000", "3000"], "another firm's 2000 does not make this firm's 2000 a duplicate"
    added = next(r for r in chart.rows("chart_of_accounts") if r["firm_id"] == FIRM and r["account_code"] == "2000")
    assert added["client_id"] is None and added["tax_category"] == "GST" and added["is_active"] is True


def test_a_code_given_twice_is_refused_and_nothing_is_written(chart):
    before = len(chart.rows("chart_of_accounts"))
    with pytest.raises(HTTPException) as e:
        acct.import_accounts(acct.AccountImportIn(accounts=[_row("4000"), _row("4000 ", "Again")]), current_user=USER)
    assert e.value.status_code == 422 and "4000" in e.value.detail and "nothing was imported" in e.value.detail
    assert len(chart.rows("chart_of_accounts")) == before


def test_a_blank_code_is_refused(chart):
    with pytest.raises(HTTPException) as e:
        acct.import_accounts(acct.AccountImportIn(accounts=[_row("  ")]), current_user=USER)
    assert e.value.status_code == 422


def test_the_import_asks_accounting_write():
    assert 'rbac("accounting", "write")' in inspect.getsource(acct.import_accounts)


# ── the pin ──────────────────────────────────────────────────────────────────

@pytest.fixture
def feed(monkeypatch):
    db = FakeDB()
    monkeypatch.setattr(tl, "_USE_MOCK", False)
    import core.supabase_client as sc
    monkeypatch.setattr(sc, "get_supabase", lambda: db)
    return db


def _event(db, firm=FIRM, client="client-1", pinned=False):
    eid = str(uuid4())
    db.seed("client_timeline_events", {"id": eid, "firm_id": firm, "client_id": client, "is_pinned": pinned,
                                       "title": "GSTR-1 filed"})
    return eid


def test_an_event_is_pinned_and_unpinned_and_nothing_else_changes(feed, monkeypatch):
    monkeypatch.setattr("core.authz.assert_client_access", lambda *a, **k: None)
    eid = _event(feed)
    res = tl.pin_timeline_event(event_id=eid, body=tl.TimelinePinIn(pinned=True), current_user=USER)
    assert res["data"] == {"id": eid, "is_pinned": True}
    row = feed.rows("client_timeline_events")[0]
    assert row["is_pinned"] is True and row["title"] == "GSTR-1 filed"
    tl.pin_timeline_event(event_id=eid, body=tl.TimelinePinIn(pinned=False), current_user=USER)
    assert feed.rows("client_timeline_events")[0]["is_pinned"] is False


def test_another_firms_event_is_not_found(feed):
    eid = _event(feed, firm="other-firm")
    with pytest.raises(HTTPException) as e:
        tl.pin_timeline_event(event_id=eid, body=tl.TimelinePinIn(pinned=True), current_user=USER)
    assert e.value.status_code == 404
    assert feed.rows("client_timeline_events")[0]["is_pinned"] is False


def test_an_event_of_a_client_the_caller_may_not_act_on_is_not_found(feed, monkeypatch):
    def refuse(user, client_id, detail="Not found"):
        raise HTTPException(status_code=404, detail=detail)
    monkeypatch.setattr("core.authz.assert_client_access", refuse)
    eid = _event(feed)
    with pytest.raises(HTTPException) as e:
        tl.pin_timeline_event(event_id=eid, body=tl.TimelinePinIn(pinned=True), current_user=USER)
    assert e.value.status_code == 404 and e.value.detail == "Event not found"
    assert feed.rows("client_timeline_events")[0]["is_pinned"] is False

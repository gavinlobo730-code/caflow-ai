"""The data-protection registers and the record of processing, through the API (POST-B-009, migration 800).

THE RULES UNDER TEST
    * A request is recorded open, listed newest first with its total, and closed by saying how it ended: an answer or a refusal says
      what it was, every closing has a day, and a day is never in the future or before the receipt. Said in words, before the database.
    * A breach is recorded open; each moment of telling is no earlier than the discovery and not in the future; it is closed with a day.
    * A row that names a client asks the client's assignment; another firm's row is not found.
    * Only the firm's `admin` pair reaches the registers (a Partner's to start with).
    * The audit log is told who changed a register and how, and never the requester's name, contact or what they asked about.
    * The record of processing is a CSV of every retention category and duty, and an unestablished period is said as such.
    * Nothing computes a statutory deadline (the owner's list, S2).
"""
from __future__ import annotations

import csv
import io
from datetime import date, timedelta

import pytest
from fastapi import HTTPException

import routers.data_protection as D
from core.ist_clock import ist_now, ist_today
from core.permissions import can_user

FIRM = "00000000-0000-4000-8000-0000000009f1"
PARTNER = {"id": "00000000-0000-4000-8000-0000000009a1", "auth_user_id": "auth-p", "firm_id": FIRM, "role": "Partner",
           "email": "p@dp.in"}
EXEC = {**PARTNER, "id": "00000000-0000-4000-8000-0000000009a2", "role": "Executive"}
CLIENT = "00000000-0000-4000-8000-0000000009c1"


@pytest.fixture(autouse=True)
def _fresh(monkeypatch):
    for rows in D._MOCK.values():
        rows.clear()
    events = []
    monkeypatch.setattr(D, "log_event", lambda *a, **k: events.append((a, k)))
    monkeypatch.setattr(D, "assert_client_access", lambda user, cid, **k: events.append((("scope", cid), {})))
    yield events
    for rows in D._MOCK.values():
        rows.clear()


def _request(**over):
    body = dict(kind="access", requester_name="R. Person", requester_contact="r@example.in", about="their payslips",
                received_on=ist_today() - timedelta(days=2))
    body.update(over)
    return D.record_request(D.RequestIn(**body), current_user=PARTNER)["data"]


def test_a_request_is_recorded_open_and_listed_newest_first_with_its_total():
    older = _request(received_on=ist_today() - timedelta(days=5))
    newer = _request()
    out = D.list_requests(status=None, limit=50, offset=0, current_user=PARTNER)["data"]
    assert out["total"] == 2 and [r["id"] for r in out["rows"]] == [newer["id"], older["id"]]
    assert newer["status"] == "open" and newer["outcome"] is None and newer["closed_on"] is None
    assert "respond_by" in newer and newer["respond_by"] is None, "the product sets no answer-by day of its own"


@pytest.mark.parametrize("over, words", [
    # Days are read when the test RUNS, not when the file is collected, so a run that crosses midnight IST compares one day.
    (dict(received_on=lambda: ist_today() + timedelta(days=1)), "cannot be after today"),
    (dict(respond_by=lambda: ist_today() - timedelta(days=9)), "cannot be before the day the request was received"),
])
def test_a_request_with_an_impossible_day_is_refused_in_words(over, words):
    over = {k: (v() if callable(v) else v) for k, v in over.items()}
    with pytest.raises(HTTPException) as e:
        _request(**over)
    assert e.value.status_code == 422 and words in e.value.detail


def test_a_request_is_closed_by_saying_how_it_ended_and_on_a_day():
    made = _request()
    today = ist_today()
    for change, words in ((dict(status="answered", closed_on=today), "Say what the answer was"),
                          (dict(status="refused", outcome="kept by law"), "Give the day"),
                          (dict(status="withdrawn", closed_on=today + timedelta(days=1)), "cannot be after today"),
                          (dict(outcome="something"), "An open request has no outcome")):
        with pytest.raises(HTTPException) as e:
            D.change_request(made["id"], D.RequestChange(**change), current_user=PARTNER)
        assert e.value.status_code == 422 and words in e.value.detail, change
    done = D.change_request(made["id"], D.RequestChange(status="answered", outcome="sent a copy", closed_on=today),
                            current_user=PARTNER)["data"]
    assert done["status"] == "answered" and done["outcome"] == "sent a copy" and done["updated_by"] == PARTNER["id"]


def test_a_breach_is_told_no_earlier_than_discovered_never_in_the_future_and_closed_with_a_day():
    found = ist_now() - timedelta(hours=5)
    made = D.record_breach(D.BreachIn(discovered_at=found, what_happened="a laptop was lost"), current_user=PARTNER)["data"]
    assert made["status"] == "open" and made["board_intimated_at"] is None
    for change, words in ((dict(board_intimated_at=found - timedelta(hours=1)), "cannot be before the breach was discovered"),
                          (dict(certin_reported_at=ist_now() + timedelta(hours=1)), "cannot be in the future"),
                          (dict(status="closed"), "Give the day the breach was closed")):
        with pytest.raises(HTTPException) as e:
            D.change_breach(made["id"], D.BreachChange(**change), current_user=PARTNER)
        assert e.value.status_code == 422 and words in e.value.detail, change
    told = D.change_breach(made["id"], D.BreachChange(board_intimated_at=found + timedelta(hours=2), status="closed",
                                                      closed_on=ist_today()), current_user=PARTNER)["data"]
    assert told["status"] == "closed"


def test_a_row_that_names_a_client_asks_its_assignment_and_another_firms_row_is_not_found(_fresh):
    made = _request(client_id=CLIENT)
    assert (("scope", CLIENT), {}) in _fresh
    stranger = {**PARTNER, "firm_id": "00000000-0000-4000-8000-0000000009f2"}
    with pytest.raises(HTTPException) as e:
        D.change_request(made["id"], D.RequestChange(about="x"), current_user=stranger)
    assert e.value.status_code == 404 and e.value.detail == D.NOT_FOUND_REQUEST


def test_only_the_firms_admin_pair_reaches_the_registers():
    assert can_user(PARTNER, "firm", "admin") and not can_user(EXEC, "firm", "admin")
    import inspect
    for fn in (D.list_requests, D.record_request, D.change_request, D.list_breaches, D.record_breach, D.change_breach,
               D.processing_record):
        assert 'rbac("firm", "admin")' in inspect.getsource(fn), fn.__name__


def test_the_audit_log_is_told_who_and_how_and_never_what_a_requester_said(_fresh):
    made = _request()
    D.change_request(made["id"], D.RequestChange(status="withdrawn", closed_on=ist_today()), current_user=PARTNER)
    audits = [(a, k) for a, k in _fresh if a and a[0] == FIRM]
    assert [a[3] for a, _ in audits] == ["create", "update"] and all(k["actor_id"] == "auth-p" for _, k in audits)
    said = repr(audits)
    for private in ("R. Person", "r@example.in", "their payslips"):
        assert private not in said, private


def test_the_record_of_processing_lists_every_category_and_says_an_unestablished_period():
    resp = D.processing_record(current_user=PARTNER)
    rows = list(csv.reader(io.StringIO(resp.body.decode())))
    assert rows[0][:3] == ["category", "what it holds", "tables"]
    from domain.dpdp import retention
    labels = {c["label"] for c in retention.position()}
    assert labels <= {r[0] for r in rows[1:]}
    established = {r[7] for r in rows[1:]}
    assert "yes" in established and "no" in established, "an unestablished period must be said, not filled in"


def test_nothing_here_computes_a_statutory_deadline():
    import inspect
    src = inspect.getsource(D)
    for figure in ("72", "timedelta(days", "timedelta(hours", "+ 30", "+ 90"):
        assert figure not in src.split('"""', 2)[-1], f"a statutory figure crept in: {figure}"
    assert date  # (imported for the reader)

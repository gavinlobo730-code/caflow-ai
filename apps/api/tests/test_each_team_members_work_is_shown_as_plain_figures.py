"""A Partner sees each team member's work for a year as plain figures (POST-B-344, migration 802).

THE RULES UNDER TEST
    * the figures are the database's (`public.team_performance`), for the year's own days, judged on the Indian day, naming the firm;
    * a caller scoped to some clients asks for those clients only, and a firm-wide caller narrows nothing;
    * a member who has left is listed only where the year holds something of theirs;
    * the measures nothing records are named with why, never shown as a zero, and there is no combined score;
    * a move from Ready For Review back to In Progress is counted on the obligation, and a year that began before the count says so;
    * whoever may manage the team reads it (`team` `write`, a Partner's to start with), and with no database it says so.
"""
from __future__ import annotations

import inspect

import pytest
from fastapi import HTTPException

import routers.team as T
from core.ist_clock import ist_today
from core.permissions import can_user

FIRM = "00000000-0000-4000-8000-0000000034f1"
PARTNER = {"id": "u-p", "firm_id": FIRM, "role": "Partner", "email": "p@perf.in"}
MANAGER = {**PARTNER, "id": "u-m", "role": "Manager"}


class _Db:
    def __init__(self, rows):
        self.rows, self.calls = rows, []

    def rpc(self, name, params):
        self.calls.append((name, params))
        rows = self.rows

        class _Q:
            def execute(self_inner):
                return type("R", (), {"data": rows})()
        return _Q()


def _member(uid, *, active=True, **figures):
    base = {k: 0 for k in ("tasks_due", "tasks_on_time", "tasks_late", "tasks_done_when_unrecorded", "tasks_overdue",
                           "tasks_open", "filings_due", "filings_on_time", "filings_late", "filings_filed_undated",
                           "filings_not_required", "filings_overdue", "filings_open", "wait_measured", "wait_unmeasured",
                           "minutes_logged", "clients_carried", "client_filings_late", "client_filings_overdue")}
    return {"user_id": uid, "name": uid, "is_active": active, "wait_median_days": None, **base, **figures}


def test_the_figures_are_the_databases_for_the_years_days_on_the_indian_day(monkeypatch):
    db = _Db([_member("asha", tasks_due=3)])
    monkeypatch.setattr(T.db_provider, "service_db_or_none", lambda: db)
    monkeypatch.setattr(T, "effective_client_ids", lambda user: None)
    out = T.team_performance(financial_year="2026-27", current_user=PARTNER)["data"]
    name, params = db.calls[0]
    assert name == "team_performance"
    assert params == {"p_firm_id": FIRM, "p_from": "2026-04-01", "p_to": "2027-03-31", "p_today": ist_today().isoformat(),
                      "p_client_ids": None}
    assert out["members"][0]["tasks_due"] == 3 and out["scoped"] is False
    assert "score" not in repr(out).lower(), "there is no combined score"


def test_a_scoped_caller_asks_for_their_own_clients_only(monkeypatch):
    db = _Db([])
    monkeypatch.setattr(T.db_provider, "service_db_or_none", lambda: db)
    monkeypatch.setattr(T, "effective_client_ids", lambda user: {"c2", "c1"})
    out = T.team_performance(financial_year="2026-27", current_user=MANAGER)["data"]
    assert db.calls[0][1]["p_client_ids"] == ["c1", "c2"] and out["scoped"] is True


def test_a_member_who_has_left_is_listed_only_where_the_year_holds_something_of_theirs(monkeypatch):
    db = _Db([_member("here"), _member("gone-quiet", active=False), _member("gone-busy", active=False, minutes_logged=30)])
    monkeypatch.setattr(T.db_provider, "service_db_or_none", lambda: db)
    monkeypatch.setattr(T, "effective_client_ids", lambda user: None)
    out = T.team_performance(financial_year="2026-27", current_user=PARTNER)["data"]
    assert [m["user_id"] for m in out["members"]] == ["here", "gone-busy"]


def test_what_nothing_records_is_named_with_why_and_never_a_zero(monkeypatch):
    monkeypatch.setattr(T.db_provider, "service_db_or_none", lambda: _Db([_member("a")]))
    monkeypatch.setattr(T, "effective_client_ids", lambda user: None)
    out = T.team_performance(financial_year="2026-27", current_user=PARTNER)["data"]
    measures = {n["measure"] for n in out["not_counted"]}
    assert measures == {"What late filings cost in fee and interest"}
    assert all(n["why"] for n in out["not_counted"])
    for absent in ("late_fee_paise", "interest_paise"):
        assert absent not in out["members"][0]


def test_a_year_that_began_before_the_count_says_from_when_work_sent_back_is_counted(monkeypatch):
    monkeypatch.setattr(T.db_provider, "service_db_or_none", lambda: _Db([_member("a")]))
    monkeypatch.setattr(T, "effective_client_ids", lambda user: None)
    note = T.team_performance(financial_year="2026-27", current_user=PARTNER)["data"]["sent_back_note"]
    assert note.startswith("Work sent back from review is counted from 27 Dec 2026.")
    assert T.team_performance(financial_year="2027-28", current_user=PARTNER)["data"]["sent_back_note"] is None


@pytest.fixture
def obligation(monkeypatch):
    """One obligation in memory, moved by the one door that moves one."""
    from domain import compliance_record_service as crs
    row = {"id": "o1", "firm_id": FIRM, "client_id": "c1", "status": "Ready For Review", "obligation_type": "MCA_AOC4", "due_date": "2026-12-30",
           "created_at": "2026-10-01T00:00:00+00:00"}

    def update(record_id, values, **_kw):
        row.update(values)
        return dict(row)
    monkeypatch.setattr(crs.compliance_records_repo, "find_by_id", lambda i, **_kw: dict(row) if i == "o1" else None)
    monkeypatch.setattr(crs.compliance_records_repo, "update", update)
    monkeypatch.setattr(crs, "_audit_transition", lambda *a, **k: None)
    return row, lambda status: crs.compliance_record_service.update_record("o1", {"status": status}, firm_id=FIRM, actor=PARTNER)


def test_an_obligation_sent_back_from_review_is_counted_each_time_and_no_other_move_is(obligation):
    row, move = obligation
    move("In Progress")
    assert row["review_returns"] == 1
    move("Awaiting Documents")
    move("In Progress")
    assert row["review_returns"] == 1, "documents asked for is not work sent back by a reviewer"
    move("Ready For Review")
    move("In Progress")
    assert row["review_returns"] == 2
    move("Ready For Review")
    move("Ready To File")
    assert row["review_returns"] == 2


def test_with_no_database_it_says_so_in_words(monkeypatch):
    monkeypatch.setattr(T.db_provider, "service_db_or_none", lambda: None)
    with pytest.raises(HTTPException) as e:
        T.team_performance(financial_year="2026-27", current_user=PARTNER)
    assert e.value.status_code == 503 and "database" in e.value.detail


def test_whoever_may_manage_the_team_reads_it():
    assert 'rbac("team", "write")' in inspect.getsource(T.team_performance)
    assert can_user(PARTNER, "team", "write") and not can_user(MANAGER, "team", "write")

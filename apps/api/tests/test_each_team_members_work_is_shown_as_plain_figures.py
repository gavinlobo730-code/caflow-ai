"""A Partner sees each team member's work for a year as plain figures (POST-B-344, migration 802).

THE RULES UNDER TEST
    * the figures are the database's (`public.team_performance`), for the year's own days, judged on the Indian day, naming the firm;
    * a caller scoped to some clients asks for those clients only, and a firm-wide caller narrows nothing;
    * a member who has left is listed only where the year holds something of theirs;
    * the measures nothing records are named with why, never shown as a zero, and there is no combined score;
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
    assert measures == {"Returns that came back from review", "Hours against the engagement's budget",
                        "What late filings cost in fee and interest"}
    assert all(n["why"] for n in out["not_counted"])
    for absent in ("review_returns", "budget_hours", "late_fee_paise", "interest_paise"):
        assert absent not in out["members"][0]


def test_with_no_database_it_says_so_in_words(monkeypatch):
    monkeypatch.setattr(T.db_provider, "service_db_or_none", lambda: None)
    with pytest.raises(HTTPException) as e:
        T.team_performance(financial_year="2026-27", current_user=PARTNER)
    assert e.value.status_code == 503 and "database" in e.value.detail


def test_whoever_may_manage_the_team_reads_it():
    assert 'rbac("team", "write")' in inspect.getsource(T.team_performance)
    assert can_user(PARTNER, "team", "write") and not can_user(MANAGER, "team", "write")

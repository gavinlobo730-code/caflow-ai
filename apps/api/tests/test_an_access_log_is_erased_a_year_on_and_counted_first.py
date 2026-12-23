"""Access and traffic logs go a year on, counted before anything is erased (POST-A-769; rule 8(3), DPDP Rules 2025, in force 13-05-2027).

    * A run counts first. Before the rule is in force, or with nothing due, the erasing call is never made.
    * When rows are due it erases once, says how many of each log went and how many are left for the next day.
    * A database that cannot answer fails the step: a log kept past its year must not look like nothing was due.
    * Every log the product writes about a person's data is either on the list with what becomes of it, or named with the law that keeps
      it; the retention register's access-log category names the same tables.
    * The step is one of the daily sweep's, and its answer is on the run log.
"""
from __future__ import annotations

import pytest

import jobs.scheduler as scheduler
import services.access_log_erasure_service as E
from domain.dpdp import log_erasure, retention

FIRM = "00000000-0000-4000-8000-0000000076f1"


class _DB:
    def __init__(self, due: dict, *, in_force: bool = True, erased: dict | None = None, data=None):
        self.due, self.in_force, self.erased, self.data, self.calls = due, in_force, erased or {}, data, []

    def rpc(self, name, params):
        self.calls.append((name, params))
        self._last = params
        return self

    def execute(self):
        answer = {"in_force": self.in_force, "due": self.due, "erased": self.erased if self._last["p_apply"] else {}}
        return type("R", (), {"data": answer if self.data is None else self.data})()


@pytest.fixture()
def use(monkeypatch):
    def _use(db):
        monkeypatch.setattr(E, "_USE_MOCK", False)
        monkeypatch.setattr(E, "_get_db", lambda: db)
        return db
    return _use


NONE_DUE = dict.fromkeys(log_erasure.TABLES, 0)


@pytest.mark.parametrize("in_force, due", [(False, NONE_DUE), (True, NONE_DUE), (False, {**NONE_DUE, "login_events": 4})])
def test_nothing_is_erased_before_the_rule_or_when_nothing_is_due(use, in_force, due):
    db = use(_DB(due, in_force=in_force))
    got = E.erase_for_firm(FIRM)
    assert [c[1]["p_apply"] for c in db.calls] == [False], "only the count was asked for"
    assert got["due"] == due and not any(got["erased"].values()) and got["in_force"] is in_force
    assert got["in_force_from"] == "2027-05-13"


def test_what_is_due_is_counted_then_erased_once_and_what_is_left_is_said(use):
    db = use(_DB({**NONE_DUE, "login_events": 7000, "login_sessions": 3}, erased={"login_events": 5000, "login_sessions": 3}))
    got = E.erase_for_firm(FIRM)
    assert [(c[0], c[1]["p_firm_id"], c[1]["p_apply"], c[1]["p_at_most"]) for c in db.calls] == [
        ("erase_expired_access_logs", FIRM, False, E.AT_MOST), ("erase_expired_access_logs", FIRM, True, E.AT_MOST)]
    assert got["erased"] == {"login_events": 5000, "login_sessions": 3} and got["left_for_tomorrow"] == 2000


@pytest.mark.parametrize("data", [[], {}, {"in_force": True}])
def test_an_answer_that_cannot_be_read_fails_the_step(use, monkeypatch, data):
    use(_DB(NONE_DUE, data=data))
    with pytest.raises(RuntimeError):
        E.erase_for_firm(FIRM)
    logged = []
    monkeypatch.setattr(scheduler, "_log_run", lambda name, fid, status, outcome, started_at=None: logged.append((name, status)))
    result: dict = {}
    scheduler._sweep_access_log_erasure(FIRM, result)
    assert logged == [("access_log_erasure", "failed")] and "error" in result["access_log_erasure"]


def test_the_step_is_in_the_daily_sweep_and_its_answer_is_on_the_run_log(use, monkeypatch):
    assert "access_log_erasure" in scheduler.KNOWN_JOBS
    use(_DB(NONE_DUE))
    logged = []
    monkeypatch.setattr(scheduler, "_log_run", lambda name, fid, status, outcome, started_at=None: logged.append((name, status, outcome)))
    result: dict = {}
    scheduler._sweep_access_log_erasure(FIRM, result)
    assert logged == [("access_log_erasure", "success", result["access_log_erasure"])] and logged[0][2]["due"] == NONE_DUE


def test_every_access_log_is_erased_or_named_with_the_law_that_keeps_it():
    category = retention.CATEGORIES["access_logs"]
    named = set(log_erasure.TABLES) | set(log_erasure.KEPT)
    assert set(category.tables) <= named, f"no decision for {set(category.tables) - named}"
    assert not set(log_erasure.TABLES) & set(log_erasure.KEPT)
    assert log_erasure.IN_FORCE_FROM.isoformat() == "2027-05-13" and "Companies (Accounts) Rules 2014" in log_erasure.KEPT["audit_log"]


def test_without_a_database_nothing_is_claimed(monkeypatch):
    monkeypatch.setattr(E, "_USE_MOCK", True)
    assert E.erase_for_firm(FIRM) == {"skipped": "no database"}

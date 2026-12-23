"""A client's old daily profiles go after ninety days, and the current one never does (POST-B-313; the owner's decision of 30-11-2026).

    * The delete names the firm, asks for superseded rows only, and only those computed more than ninety days ago.
    * It never asks for the rows back: a firm that has never been cleaned holds one per client per day.
    * A database that cannot answer fails the step and the run log says so.
    * The step is one of the daily sweep's, before the memory pipeline, which stays last; the retention register names both tables.
The cascade onto the snapshots, and that a current profile survives however old, are held against a real database in the test of migration 878.
"""
from __future__ import annotations

from datetime import datetime, timedelta

import pytest

import jobs.scheduler as scheduler
import services.client_profile_retention_service as R
from core.ist_clock import IST
from domain.dpdp import retention

FIRM = "00000000-0000-4000-8000-0000000313f1"
NOW = datetime(2026, 12, 24, 6, 0, tzinfo=IST)


class _DB:
    def __init__(self, count=0, fail=False):
        self.count, self.fail, self.asked = count, fail, []

    def table(self, name):
        self.asked.append(("table", name))
        return self

    def __getattr__(self, name):
        if name.startswith("_"):
            raise AttributeError(name)

        def call(*args, **kwargs):
            self.asked.append((name, *args, *sorted(kwargs.items())))
            return self
        return call

    def execute(self):
        if self.fail:
            raise RuntimeError("the database did not answer")
        return type("R", (), {"data": [], "count": self.count})()


@pytest.fixture()
def use(monkeypatch):
    def _use(db):
        monkeypatch.setattr(R, "_USE_MOCK", False)
        monkeypatch.setattr(R, "_get_db", lambda: db)
        monkeypatch.setattr(R, "ist_now", lambda: NOW)
        return db
    return _use


def test_only_a_superseded_version_older_than_ninety_days_of_that_firm_is_asked_for(use):
    db = use(_DB(count=12))
    assert R.forget_old_versions(FIRM) == {"deleted": 12, "kept_for_days": 90}
    assert db.asked == [("table", "client_profiles"), ("delete", ("count", "exact"), ("returning", "minimal")), ("eq", "firm_id", FIRM),
                        ("eq", "is_current", False), ("lt", "created_at", (NOW - timedelta(days=90)).isoformat())]


def test_nothing_due_is_a_nil_and_not_a_failure(use):
    use(_DB())
    assert R.forget_old_versions(FIRM)["deleted"] == 0


@pytest.mark.parametrize("fail, status", [(False, "success"), (True, "failed")])
def test_the_run_log_says_how_it_went(use, monkeypatch, fail, status):
    use(_DB(count=3, fail=fail))
    logged = []
    monkeypatch.setattr(scheduler, "_log_run", lambda name, fid, st, outcome, started_at=None: logged.append((name, st, outcome)))
    result: dict = {}
    scheduler._sweep_client_profile_retention(FIRM, result)
    assert [(n, st) for n, st, _ in logged] == [("client_profile_retention", status)]
    assert result["client_profile_retention"] == logged[0][2] and ("error" in logged[0][2]) is fail


def test_the_step_is_in_the_daily_sweep():
    assert "client_profile_retention" in scheduler.KNOWN_JOBS


def test_the_retention_register_names_both_tables_and_no_law_that_keeps_them():
    c = retention.CATEGORIES["client_profiles"]
    assert set(c.tables) == {"client_profiles", "client_profile_history"} and c.rules == ()
    assert str(R.KEEP_DAYS) == "90" and "ninety days" in c.holds

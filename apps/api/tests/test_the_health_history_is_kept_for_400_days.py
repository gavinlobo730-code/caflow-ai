"""POST-B-343 — the nightly client-health history is kept for 400 days, the owner's choice of 30-11-2026.

WHAT IS HELD
    * The nightly run deletes this firm's history rows recorded before the Indian day 400 days ago, and no other firm's, and keeps
      a row recorded on that day.
    * The window is the Render setting HEALTH_HISTORY_KEEP_DAYS, 400 when unset.
    * A setting that is not a whole number of at least one day deletes nothing: a typo never empties the history.
    * The summary says how many rows went, and only when some did, so an ordinary night's summary is unchanged.
"""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone

import pytest

import jobs.health_scores_job as job
from core.ist_clock import IST
from tests.e2e_harness import FakeDB

FIRM, OTHER = "firm-h", "firm-other"
TODAY = date(2026, 12, 6)


def _row(db, firm, day: date, hour=12):
    stamp = datetime(day.year, day.month, day.day, hour, tzinfo=IST).astimezone(timezone.utc).isoformat()
    db.seed("health_score_history", {"firm_id": firm, "client_id": "c", "overall_score": 70, "recorded_at": stamp})


def test_rows_older_than_the_window_go_and_the_boundary_day_and_other_firms_stay():
    db = FakeDB()
    cutoff = TODAY - timedelta(days=400)
    _row(db, FIRM, cutoff - timedelta(days=1))
    _row(db, FIRM, cutoff, hour=0)          # the boundary day itself is kept, from its first hour
    _row(db, FIRM, TODAY)
    _row(db, OTHER, cutoff - timedelta(days=30))
    assert job.prune_history(db, FIRM, 400, today=TODAY) == 1
    rows = db._tables["health_score_history"]
    assert len(rows) == 3
    assert sum(1 for r in rows if r["firm_id"] == OTHER) == 1, "another firm's history is not this firm's to delete"


def test_an_indian_day_is_the_unit_not_a_utc_one():
    """00:30 IST on the boundary day is the previous day in UTC; it is still the boundary day and is kept."""
    db = FakeDB()
    cutoff = TODAY - timedelta(days=400)
    stamp = datetime(cutoff.year, cutoff.month, cutoff.day, 0, 30, tzinfo=IST).astimezone(timezone.utc).isoformat()
    db.seed("health_score_history", {"firm_id": FIRM, "client_id": "c", "overall_score": 70, "recorded_at": stamp})
    assert stamp[:10] != cutoff.isoformat(), "the premise: the UTC calendar puts it on the day before"
    assert job.prune_history(db, FIRM, 400, today=TODAY) == 0


@pytest.mark.parametrize("value, expected", [(None, 400), ("400", 400), (" 30 ", 30), ("1", 1)])
def test_the_window_is_the_setting_or_400(monkeypatch, value, expected):
    if value is None:
        monkeypatch.delenv("HEALTH_HISTORY_KEEP_DAYS", raising=False)
    else:
        monkeypatch.setenv("HEALTH_HISTORY_KEEP_DAYS", value)
    assert job.history_keep_days() == expected


@pytest.mark.parametrize("value", ["0", "-5", "a year", "400.5"])
def test_a_setting_that_is_not_a_window_deletes_nothing(monkeypatch, value):
    monkeypatch.setenv("HEALTH_HISTORY_KEEP_DAYS", value)
    assert job.history_keep_days() is None


def test_the_nightly_run_prunes_and_says_so_only_when_rows_went(monkeypatch):
    db = FakeDB()
    monkeypatch.setattr(job, "_USE_MOCK", False)
    monkeypatch.setattr(job, "_get_db", lambda: db)
    monkeypatch.setattr("jobs.memory_job.is_firm_active", lambda firm_id: True)
    import routers.health as hl
    monkeypatch.setattr(hl, "clients_to_score", lambda _db, _f: [])
    monkeypatch.setattr(hl, "recalculate_clients",
                        lambda _db, _f, _c, deadline=None: {"updated": 0, "failed": 0, "unscored": 0})
    monkeypatch.delenv("HEALTH_HISTORY_KEEP_DAYS", raising=False)
    assert "history_pruned" not in job.run_health_scores_for_firm(FIRM)
    _row(db, FIRM, date(2020, 1, 1))
    assert job.run_health_scores_for_firm(FIRM)["history_pruned"] == 1
    monkeypatch.setenv("HEALTH_HISTORY_KEEP_DAYS", "nonsense")
    _row(db, FIRM, date(2020, 1, 1))
    assert "history_pruned" not in job.run_health_scores_for_firm(FIRM)
    assert len(db._tables["health_score_history"]) == 1, "a setting that cannot be read deletes nothing"

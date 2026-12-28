"""Migration 962 on a real database: which coming deadlines a firm's rule names (POST-B-322, the deadline half).

WHAT ONLY POSTGRES CAN PROVE: a firm that had a rule, and one that writes a new one, has chosen no deadline; the days before are one to three, each from 1 to 30, and
never empty or null; the words are bounded; the table is still the API's alone; the migration runs twice and its rollback takes the three columns and no rule.

Runs only when HARNESS_PG is set + psql on PATH; skips in the mock-mode job.
"""
from __future__ import annotations

import os
import shutil
from pathlib import Path

import pytest

from tests.test_835_a_firm_may_switch_on_reminders_to_clients_about_documents_it_has_asked_for_pg import (  # noqa: F401 - `dsn` is the seeded database
    FIRM, OTHER_FIRM, _psql, _rule, _run, dsn)

API_ROOT = Path(__file__).resolve().parents[1]
ROLLBACK = next(API_ROOT.glob("migrations/962_*_rollback.sql"))
MIGRATION = next(p for p in API_ROOT.glob("migrations/962_*.sql") if p != ROLLBACK)
pytestmark = pytest.mark.skipif(not os.environ.get("HARNESS_PG") or shutil.which("psql") is None, reason="requires HARNESS_PG + psql")


def _one(db: str, sql: str) -> str:
    r = _psql(db, sql, tuples=True)
    assert r.returncode == 0, r.stderr
    return r.stdout.strip()


def test_a_rule_that_was_there_before_names_no_deadline(dsn):  # noqa: F811
    _run(dsn, ROLLBACK)
    assert _rule(dsn, ", automatic_on", ", true").returncode == 0
    _run(dsn, MIGRATION)
    assert _rule(dsn, firm=OTHER_FIRM).returncode == 0
    assert _one(dsn, "SELECT string_agg(deadline_kinds::text || deadline_days_before::text || (deadline_message IS NULL), ' ') FROM client_reminder_settings") == "{}{7,1}true {}{7,1}true"


@pytest.mark.parametrize("days, held", [
    ("'{1}'", True), ("'{30,7,1}'", True), ("'{}'", False), ("'{30,7,3,1}'", False), ("'{0}'", False), ("'{31}'", False), ("'{7,NULL}'", False),
])
def test_the_days_before_are_bounded(dsn, days, held):  # noqa: F811
    r = _rule(dsn, ", deadline_days_before", f", {days}")
    assert (r.returncode == 0) is held and (held or "client_reminder_settings_days_before_check" in r.stderr)


def test_the_words_are_bounded_and_the_table_is_still_the_apis_alone(dsn):  # noqa: F811
    for words in ("''", "repeat('x', 1001)"):
        assert "client_reminder_settings_deadline_message_check" in _rule(dsn, ", deadline_message", f", {words}").stderr
    assert _one(dsn, "SELECT has_table_privilege('authenticated', 'public.client_reminder_settings', 'SELECT')") == "f"


def test_it_runs_twice_and_its_rollback_keeps_the_rule(dsn):  # noqa: F811
    assert _rule(dsn, ", automatic_on, deadline_kinds", ", true, '{GSTR3B}'").returncode == 0
    _run(dsn, MIGRATION)
    assert _one(dsn, "SELECT deadline_kinds FROM client_reminder_settings") == "{GSTR3B}"
    _run(dsn, ROLLBACK)
    _run(dsn, ROLLBACK)
    assert _one(dsn, f"SELECT automatic_on FROM client_reminder_settings WHERE firm_id = '{FIRM}'") == "t"
    _run(dsn, MIGRATION)

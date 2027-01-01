"""Migration 1020 on a real database: a line of a stock count holds "nobody has said" until somebody does (POST-A-998).

Runs only when HARNESS_PG is set + psql on PATH; skips in the mock-mode job.
"""
from __future__ import annotations

from pathlib import Path

from tests import test_a_stock_count_session_exists_pg as count
from tests.test_a_stock_count_session_exists_pg import db, pytestmark  # noqa: F401  (the fixture, and when it runs)

MIGRATION = next((Path(__file__).resolve().parents[1] / "migrations").glob("1020_*.sql"))
ASKED = "SELECT coalesce(itc_reversal_is_interstate::text, 'not said') FROM stock_count_lines WHERE session_id = '{}'"


def test_a_line_nobody_answered_says_so_and_not_no(db):  # noqa: F811
    sheet = count._one_session(db)
    assert count._line(db, sheet).returncode == 0
    assert count._rows(db, ASKED.format(sheet)) == ["not said"]


def test_the_old_no_is_put_back_to_not_said_on_an_open_sheet_and_left_on_a_posted_one(db):  # noqa: F811
    assert count._psql(db, "ALTER TABLE stock_count_lines ALTER COLUMN itc_reversal_is_interstate SET DEFAULT false; "
                           "ALTER TABLE stock_count_lines ALTER COLUMN itc_reversal_is_interstate SET NOT NULL").returncode == 0
    ids = {}
    for ref, date, status in (("PC-1", "2026-03-31", "open"), ("PC-2", "2026-03-30", "open"), ("PC-3", "2026-03-29", "open")):
        assert count._session(db, ref=ref, date=date, status=status).returncode == 0
        ids[ref] = count._rows(db, f"SELECT id FROM stock_count_sessions WHERE reference_no = '{ref}'")[0]
    assert count._line(db, ids["PC-1"]).returncode == 0
    assert count._line(db, ids["PC-2"], itc_reversal_is_interstate="true").returncode == 0
    assert count._line(db, ids["PC-3"]).returncode == 0
    closed = count._psql(db, f"UPDATE stock_count_sessions SET status = 'posted' WHERE id = '{ids['PC-3']}'")
    assert closed.returncode == 0, closed.stderr

    for _again in range(2):
        done = count._psql(db, MIGRATION.read_text(encoding="utf-8"))
        assert done.returncode == 0, done.stderr
        assert count._rows(db, ASKED.format(ids["PC-1"])) == ["not said"]
        assert count._rows(db, ASKED.format(ids["PC-2"])) == ["true"], "an answer somebody gave is kept"
        assert count._rows(db, ASKED.format(ids["PC-3"])) == ["false"], "a posted sheet stays as it was posted"

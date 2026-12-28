"""Migration 961: the late filings `team_performance` counts, one row each (POST-B-344, its last measure).

THE RULE UNDER TEST: the list and the count are ONE population. For every member the number of rows naming them is the count the table shows, whatever the mix of
statuses and dates; a client nobody is assigned to is in neither; a list of clients narrows both; the signed-in and anonymous roles cannot call it.

Runs only when HARNESS_PG is set + psql on PATH; skips in the mock-mode job.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest

from tests.test_802_each_team_members_work_is_counted_in_the_database_pg import (  # noqa: F401 - `dsn` is the seeded database
    ASHA, CLIENT, FIRM, FROM, ME, OTHER, RAVI, TO, TODAY, _ob, _ok, _psql, _val, dsn)

API_ROOT = Path(__file__).resolve().parents[1]
ROLLBACK = next(API_ROOT.glob("migrations/961_*_rollback.sql"))
MIGRATION = next(p for p in API_ROOT.glob("migrations/961_*.sql") if p != ROLLBACK)
pytestmark = pytest.mark.skipif(not os.environ.get("HARNESS_PG") or shutil.which("psql") is None, reason="requires HARNESS_PG + psql")
NOBODYS = "82000000-1111-0000-0000-000000000009"


def _both(db: str, clients: str = "NULL") -> tuple[dict[str, int], dict[str, int], list[dict]]:
    counted = json.loads(_val(db, f"SELECT public.team_performance('{FIRM}', '{FROM}', '{TO}', '{TODAY}', {clients})"))
    listed = json.loads(_val(db, f"SELECT public.team_late_filings('{FIRM}', '{FROM}', '{TO}', {clients})"))
    return ({m["user_id"]: m["client_filings_late"] for m in counted}, {u: sum(u in f["members"] for f in listed) for u in (ME, ASHA, RAVI)}, listed)


@pytest.fixture()
def more(dsn):  # noqa: F811
    _ok(dsn, f"INSERT INTO clients (id, firm_id, client_name, entity_type) VALUES ('{NOBODYS}', '{FIRM}', 'N', 'LLP');" + "".join([
        f"INSERT INTO user_client_assignments (firm_id, user_id, client_id) VALUES ('{FIRM}', '{RAVI}', '{CLIENT}');",
        _ob("GSTR1", "2026-08-01", "2026-10-12", "Completed", filed="2026-10-13"),
        _ob("GSTR1", "2026-07-01", "2026-10-12", "Overdue", filed="2026-10-13"),
        _ob("GSTR9", "2026-07-01", "2026-12-31", "Filed", filed="2027-01-10"),
        _ob("GSTR1", "2026-06-01", "2026-10-12", "Filed", filed="2026-10-20", client=OTHER),
        _ob("GSTR1", "2026-06-01", "2026-10-12", "Filed", filed="2026-10-20", client=NOBODYS),
        _ob("GSTR1", "2026-05-01", "2026-10-12", "Filed", filed="2026-10-20"),
        "UPDATE compliance_records SET deleted_at = now() WHERE period_start = '2026-05-01';"]))
    return dsn


def test_the_list_is_what_the_count_counts(more):
    counted, listed, rows = _both(more)
    assert counted == listed == {ME: 0, ASHA: 2, RAVI: 3}
    assert {(r["obligation_type"], r["filed_date"]) for r in rows if r["client_id"] == CLIENT} == {("GSTR3B", "2026-10-25"), ("GSTR1", "2026-10-13")}
    assert NOBODYS not in {r["client_id"] for r in rows}
    assert [r["due_date"] for r in rows] == sorted(r["due_date"] for r in rows) and rows[0]["entity_type"] == "Private Limited"


def test_a_list_of_clients_narrows_both(more):
    counted, listed, rows = _both(more, f"ARRAY['{OTHER}']::uuid[]")
    assert counted == listed == {ME: 0, ASHA: 0, RAVI: 1} and {r["client_id"] for r in rows} == {OTHER}


def test_another_firm_sees_none_and_nobody_signed_in_may_call_it(more):
    assert _val(more, f"SELECT public.team_late_filings('{ME}', '{FROM}', '{TO}')") == "[]"
    for role in ("authenticated", "anon"):
        refused = _psql(more, f"SET ROLE {role}; SELECT public.team_late_filings('{FIRM}', '{FROM}', '{TO}');")
        assert refused.returncode != 0 and "permission denied" in refused.stderr
    assert _psql(more, f"SET ROLE service_role; SELECT public.team_late_filings('{FIRM}', '{FROM}', '{TO}');").returncode == 0


def test_it_runs_twice_and_its_rollback_removes_it(more):
    for path in (MIGRATION, ROLLBACK, ROLLBACK, MIGRATION):
        r = subprocess.run(["psql", more, "-v", "ON_ERROR_STOP=1", "-X", "-q", "-f", str(path)], capture_output=True, text=True)
        assert r.returncode == 0, r.stderr

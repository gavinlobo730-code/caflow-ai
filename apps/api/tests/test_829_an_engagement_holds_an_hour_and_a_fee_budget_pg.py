"""Migration 829 on a real database: an engagement's hour budget, fee budget and alert level (POST-B-325).

WHAT ONLY POSTGRES CAN PROVE: the three columns exist and start NULL ("no budget", never zero); a zero or negative budget and an
alert level outside 1 to 100 are refused by their checks; the migration runs twice; its rollback removes the columns, after which
the migration applies again.

Runs only when HARNESS_PG is set + psql on PATH; skips in the mock-mode job.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import uuid
from pathlib import Path

import pytest

API_ROOT = Path(__file__).resolve().parents[1]
MIGRATION = next(p for p in API_ROOT.glob("migrations/829_*.sql") if not p.name.endswith("_rollback.sql"))
ROLLBACK = next(API_ROOT.glob("migrations/829_*_rollback.sql"))
_ADMIN = os.environ.get("HARNESS_PG")

pytestmark = pytest.mark.skipif(not _ADMIN or shutil.which("psql") is None, reason="requires HARNESS_PG + psql")

FIRM, CLIENT, ENG = ("82900000-0000-0000-0000-000000000001", "82900000-0000-0000-0000-0000000000c1",
                     "82900000-0000-0000-0000-0000000000e1")


def _psql(dsn: str, sql: str, tuples: bool = False) -> subprocess.CompletedProcess:
    args = ["psql", dsn, "-v", "ON_ERROR_STOP=1", "-X", "-q"] + (["-tA"] if tuples else [])
    return subprocess.run(args + ["-c", sql], capture_output=True, text=True)


def _run(dsn: str, path: Path) -> None:
    r = subprocess.run(["psql", dsn, "-v", "ON_ERROR_STOP=1", "-X", "-q", "-f", str(path)], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr


@pytest.fixture()
def dsn(pg_template):
    admin = _ADMIN.strip()
    name = f"e829_{uuid.uuid4().hex[:12]}"
    admin_dsn = f"{admin} dbname=postgres"
    if _psql(admin_dsn, f'CREATE DATABASE "{name}" TEMPLATE "{pg_template.name}";').returncode != 0:
        pytest.skip("could not create throwaway db")
    d = f"{admin} dbname={name}"
    try:
        r = _psql(d, f"""
            INSERT INTO firms (id, name, email) VALUES ('{FIRM}', 'F', 'f@t.in');
            INSERT INTO clients (id, firm_id, client_name, entity_type) VALUES ('{CLIENT}', '{FIRM}', 'C', 'Private Limited');
            INSERT INTO fee_engagements (id, firm_id, client_id, service_type) VALUES ('{ENG}', '{FIRM}', '{CLIENT}', 'GST Filing');
        """)
        assert r.returncode == 0, r.stderr
        yield d
    finally:
        _psql(admin_dsn, f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE);')


def _set(dsn: str, sql: str) -> subprocess.CompletedProcess:
    return _psql(dsn, f"UPDATE fee_engagements SET {sql} WHERE id = '{ENG}';")


def test_the_columns_start_as_no_budget_and_take_a_real_one(dsn):
    r = _psql(dsn, f"SELECT budget_minutes IS NULL, budget_fee_paise IS NULL, budget_alert_percent IS NULL "
                   f"FROM fee_engagements WHERE id = '{ENG}';", tuples=True)
    assert r.stdout.strip() == "t|t|t"
    assert _set(dsn, "budget_minutes = 600, budget_fee_paise = 5000000, budget_alert_percent = 80").returncode == 0


@pytest.mark.parametrize("bad", ["budget_minutes = 0", "budget_minutes = -60", "budget_fee_paise = 0",
                                 "budget_alert_percent = 0", "budget_alert_percent = 101"])
def test_a_budget_of_nothing_or_an_alert_outside_one_to_a_hundred_is_refused(dsn, bad):
    r = _set(dsn, bad)
    assert r.returncode != 0 and "check" in r.stderr


def test_it_runs_twice_and_its_rollback_takes_the_columns_away(dsn):
    _run(dsn, MIGRATION)
    _run(dsn, ROLLBACK)
    r = _psql(dsn, "SELECT count(*) FROM information_schema.columns WHERE table_name = 'fee_engagements' "
                   "AND column_name LIKE 'budget_%';", tuples=True)
    assert r.stdout.strip() == "0"
    _run(dsn, MIGRATION)
    assert _set(dsn, "budget_minutes = 600").returncode == 0

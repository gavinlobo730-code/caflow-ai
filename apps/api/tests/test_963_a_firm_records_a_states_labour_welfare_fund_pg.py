"""Migration 963 on real PostgreSQL: a State's Labour Welfare Fund as a firm read it (POST-B-159).

WHAT IS PROVEN HERE: one set a firm, a State and a day; no set without the notification it came from, without months, or with a sum below nil; a signed-in session
reaches none of it; the migration runs twice and the rollback takes only the table.

Runs only when HARNESS_PG is set and psql is on PATH, like every *_pg test.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import uuid
from pathlib import Path

import pytest

MIGRATIONS = Path(__file__).resolve().parents[1] / "migrations"
_ADMIN = os.environ.get("HARNESS_PG")

pytestmark = pytest.mark.skipif(not _ADMIN or shutil.which("psql") is None, reason="needs HARNESS_PG and psql on PATH")

FIRM, OTHER = "96300000-0000-0000-0000-0000000000f1", "96300000-0000-0000-0000-0000000000f2"


def _file(rollback: bool) -> Path:
    return next(p for p in sorted(MIGRATIONS.glob("963_*.sql")) if ("rollback" in p.name) == rollback)


def _psql(dsn: str, sql: str, tuples: bool = False) -> subprocess.CompletedProcess:
    args = ["psql", dsn, "-X", "-q", "-v", "ON_ERROR_STOP=1"] + (["-tA"] if tuples else [])
    return subprocess.run(args + ["-c", sql], capture_output=True, text=True)


def _run(dsn: str, rollback: bool) -> subprocess.CompletedProcess:
    return subprocess.run(["psql", dsn, "-X", "-q", "-v", "ON_ERROR_STOP=1", "-f", str(_file(rollback))], capture_output=True, text=True)


@pytest.fixture()
def db(pg_template):
    admin = _ADMIN.strip()
    name = f"m963_{uuid.uuid4().hex[:12]}"
    admin_dsn = f"{admin} dbname=postgres"
    if _psql(admin_dsn, f'CREATE DATABASE "{name}" TEMPLATE "{pg_template.name}";').returncode != 0:
        pytest.skip("could not create throwaway db")
    dsn = f"{admin} dbname={name}"
    try:
        assert _file(False).name not in pg_template.failed, "migration 963 did not apply, so everything below would pass vacuously"
        seed = _psql(dsn, f"""
            INSERT INTO firms (id, name, email) VALUES ('{FIRM}', 'F963', 'f963@t.in'), ('{OTHER}', 'G963', 'g963@t.in');
        """)
        assert seed.returncode == 0, seed.stderr
        yield dsn
    finally:
        _psql(admin_dsn, f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE);')


def _one(dsn: str, sql: str) -> str:
    r = _psql(dsn, sql, tuples=True)
    assert r.returncode == 0, r.stderr
    return r.stdout.strip()


def _record(dsn: str, *, firm: str = FIRM, state: str = "GJ", begins: str = "2026-01-01", **over: str) -> subprocess.CompletedProcess:
    row = {"employee_paise": "1200", "employer_paise": "2400", "count_months": "'{6,12}'", "pay_by_months": "1", "pay_by_day": "14", "establishment": "'a factory'",
           "from_people": "10", "leaves_out": "'{apprentice}'", "notification_reference": "'GHR/1'", "notification_date": "'2025-12-20'", **over}
    return _psql(dsn, f"INSERT INTO public.firm_lwf_amounts (firm_id, state, effective_from, {', '.join(row)}) "
                      f"VALUES ('{firm}', '{state}', '{begins}', {', '.join(row.values())});")


def test_one_set_a_firm_a_state_and_a_day(db):
    assert _record(db).returncode == 0
    assert _record(db).returncode != 0, "the same day twice"
    assert _record(db, begins="2027-01-01").returncode == 0 and _record(db, state="WB").returncode == 0 and _record(db, firm=OTHER).returncode == 0
    assert _one(db, "SELECT count(*) FROM public.firm_lwf_amounts") == "4"


@pytest.mark.parametrize("over", [
    {"notification_reference": "NULL"}, {"notification_reference": "' '"}, {"notification_date": "NULL"}, {"establishment": "''"}, {"employee_paise": "-1"},
    {"employee_paise": "0", "employer_paise": "0"}, {"count_months": "'{}'"}, {"count_months": "'{13}'"}, {"count_months": "ARRAY[NULL]::int[]"},
    {"pay_by_day": "32"}, {"pay_by_months": "12"}, {"from_people": "0"}, {"leaves_out": "'{director}'"}])
def test_a_set_that_cannot_be_right_is_not_stored(db, over):
    assert _record(db, **over).returncode != 0


def test_a_signed_in_session_reaches_none_of_it(db):
    assert _record(db).returncode == 0
    for verb in ("SELECT", "INSERT", "UPDATE", "DELETE"):
        assert _one(db, f"SELECT has_table_privilege('authenticated', 'public.firm_lwf_amounts', '{verb}')") == "f"
        assert _one(db, f"SELECT has_table_privilege('service_role', 'public.firm_lwf_amounts', '{verb}')") == "t"
    assert _one(db, "SELECT relrowsecurity FROM pg_class WHERE oid = 'public.firm_lwf_amounts'::regclass") == "t"


def test_it_runs_twice_and_the_rollback_takes_only_the_table(db):
    assert _run(db, rollback=False).returncode == 0
    for _ in range(2):
        r = _run(db, rollback=True)
        assert r.returncode == 0, r.stderr
    assert _one(db, "SELECT to_regclass('public.firm_lwf_amounts') IS NULL AND to_regclass('public.client_lwf_registrations') IS NOT NULL") == "t"

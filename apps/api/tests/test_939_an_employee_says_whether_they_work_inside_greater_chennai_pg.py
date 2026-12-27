"""Migration 939 on real PostgreSQL: whether a Tamil Nadu employee works inside Greater Chennai, and the income stated for them (POST-A-885).

WHAT IS PROVEN HERE: every existing employee has nothing recorded; the place is one of two words; an income has its year and is not below nil; the
migration runs twice; the rollback removes the columns (the negative control).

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

FIRM = "93900000-0000-0000-0000-0000000000f1"
CLIENT = "93900000-0000-0000-0000-0000000000c1"
EMP = "93900000-0000-0000-0000-0000000000a1"


def _file(rollback: bool) -> Path:
    return next(p for p in sorted(MIGRATIONS.glob("939_*.sql")) if ("rollback" in p.name) == rollback)


def _psql(dsn: str, sql: str, tuples: bool = False) -> subprocess.CompletedProcess:
    args = ["psql", dsn, "-X", "-q", "-v", "ON_ERROR_STOP=1"] + (["-tA"] if tuples else [])
    return subprocess.run(args + ["-c", sql], capture_output=True, text=True)


@pytest.fixture()
def db(pg_template):
    admin = _ADMIN.strip()
    name = f"m939_{uuid.uuid4().hex[:12]}"
    admin_dsn = f"{admin} dbname=postgres"
    if _psql(admin_dsn, f'CREATE DATABASE "{name}" TEMPLATE "{pg_template.name}";').returncode != 0:
        pytest.skip("could not create throwaway db")
    dsn = f"{admin} dbname={name}"
    try:
        assert _file(False).name not in pg_template.failed, "migration 939 did not apply, so everything below would pass vacuously"
        seed = _psql(dsn, f"""
            INSERT INTO firms (id, name, email) VALUES ('{FIRM}', 'F939', 'f939@t.in');
            INSERT INTO clients (id, firm_id, client_name, entity_type, pan)
              VALUES ('{CLIENT}', '{FIRM}', 'C939', 'Private Limited', 'AAACA1234A');
            INSERT INTO payroll_employees (id, firm_id, client_id, name, date_of_birth)
              VALUES ('{EMP}', '{FIRM}', '{CLIENT}', 'E', DATE '1990-08-15');
        """)
        assert seed.returncode == 0, seed.stderr
        yield dsn
    finally:
        _psql(admin_dsn, f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE);')


def _one(dsn: str, sql: str) -> str:
    r = _psql(dsn, sql, tuples=True)
    assert r.returncode == 0, r.stderr
    return r.stdout.strip()


def _set(db, **cols):
    return _psql(db, "UPDATE payroll_employees SET " + ", ".join(f"{k} = {v}" for k, v in cols.items()) + f" WHERE id = '{EMP}'").returncode == 0


def test_an_existing_employee_has_nothing_recorded(db):
    assert _one(db, f"SELECT pt_local_body IS NULL AND pt_half_yearly_income_paise IS NULL AND pt_half_yearly_income_fy IS NULL "
                    f"FROM payroll_employees WHERE id = '{EMP}'") == "t"


def test_the_place_is_one_of_two_words(db):
    assert _set(db, pt_local_body="'greater_chennai'") and _set(db, pt_local_body="'elsewhere'") and _set(db, pt_local_body="NULL")
    assert not _set(db, pt_local_body="'madurai'")


def test_an_income_is_of_a_year_and_is_not_below_nil(db):
    assert _set(db, pt_half_yearly_income_paise=0, pt_half_yearly_income_fy="'2025-26'")
    assert not _set(db, pt_half_yearly_income_paise=-1) and not _set(db, pt_half_yearly_income_fy="NULL") and not _set(db, pt_half_yearly_income_paise="NULL")
    assert not _set(db, pt_half_yearly_income_fy="'2025'")
    assert _set(db, pt_half_yearly_income_paise="NULL", pt_half_yearly_income_fy="NULL")


def test_the_migration_runs_twice_and_its_rollback_removes_the_columns(db):
    for rollback in (False, True):
        assert subprocess.run(["psql", db, "-X", "-q", "-v", "ON_ERROR_STOP=1", "-f", str(_file(rollback))], capture_output=True).returncode == 0
    assert _one(db, "SELECT count(*) FROM information_schema.columns WHERE table_name = 'payroll_employees' "
                    "AND column_name IN ('pt_local_body', 'pt_half_yearly_income_paise', 'pt_half_yearly_income_fy')") == "0"

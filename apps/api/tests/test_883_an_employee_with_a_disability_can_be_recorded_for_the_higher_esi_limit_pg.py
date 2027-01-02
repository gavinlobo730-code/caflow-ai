"""Migration 883 on real PostgreSQL: an employee with a disability can be recorded for the higher ESI limit (POST-B-145).

WHAT IS PROVEN HERE: an employee nobody said it of reads not recorded, which has been NULL and not a "no" since migration 1023 (POST-A-998); it can be
recorded either way and taken back to not recorded; the migration runs twice; the rollback removes the column (the negative control).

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

FIRM = "88300000-0000-0000-0000-0000000000f1"
CLIENT = "88300000-0000-0000-0000-0000000000c1"
EMP = "88300000-0000-0000-0000-0000000000a1"


def _file(rollback: bool) -> Path:
    return next(p for p in sorted(MIGRATIONS.glob("883_*.sql")) if ("rollback" in p.name) == rollback)


def _psql(dsn: str, sql: str, tuples: bool = False) -> subprocess.CompletedProcess:
    args = ["psql", dsn, "-X", "-q", "-v", "ON_ERROR_STOP=1"] + (["-tA"] if tuples else [])
    return subprocess.run(args + ["-c", sql], capture_output=True, text=True)


@pytest.fixture()
def db(pg_template):
    admin = _ADMIN.strip()
    name = f"m883_{uuid.uuid4().hex[:12]}"
    admin_dsn = f"{admin} dbname=postgres"
    if _psql(admin_dsn, f'CREATE DATABASE "{name}" TEMPLATE "{pg_template.name}";').returncode != 0:
        pytest.skip("could not create throwaway db")
    dsn = f"{admin} dbname={name}"
    try:
        assert _file(False).name not in pg_template.failed, "migration 883 did not apply, so everything below would pass vacuously"
        seed = _psql(dsn, f"""
            INSERT INTO firms (id, name, email) VALUES ('{FIRM}', 'F883', 'f883@t.in');
            INSERT INTO clients (id, firm_id, client_name, entity_type, pan)
              VALUES ('{CLIENT}', '{FIRM}', 'C883', 'Private Limited', 'AAACA1234A');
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


def test_an_employee_nobody_said_it_of_reads_not_recorded(db):
    assert _one(db, f"SELECT person_with_disability IS NULL FROM payroll_employees WHERE id = '{EMP}'") == "t"


def test_it_can_be_recorded_either_way_and_taken_back_to_not_recorded(db):
    for said, reads in (("true", "t"), ("false", "f"), ("NULL", "")):
        assert _psql(db, f"UPDATE payroll_employees SET person_with_disability = {said} WHERE id = '{EMP}'").returncode == 0
        assert _one(db, f"SELECT person_with_disability FROM payroll_employees WHERE id = '{EMP}'") == reads


def test_the_migration_runs_twice_and_its_rollback_removes_the_column(db):
    assert subprocess.run(["psql", db, "-X", "-q", "-v", "ON_ERROR_STOP=1", "-f", str(_file(False))], capture_output=True).returncode == 0
    assert subprocess.run(["psql", db, "-X", "-q", "-v", "ON_ERROR_STOP=1", "-f", str(_file(True))], capture_output=True).returncode == 0
    assert _one(db, "SELECT count(*) FROM information_schema.columns WHERE table_name = 'payroll_employees' "
                    "AND column_name = 'person_with_disability'") == "0"

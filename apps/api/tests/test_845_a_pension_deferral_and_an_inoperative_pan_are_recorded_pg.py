"""Migration 845 on real PostgreSQL: a pension deferral and an inoperative PAN can be recorded (POST-A-521, POST-A-408).

WHAT IS PROVEN HERE: every existing employee reads no deferral (FALSE, never NULL) and every existing supplier no inoperative PAN
(NULL); both can be set; the migration runs twice; the rollback removes both columns (the negative control).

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

FIRM = "84500000-0000-0000-0000-0000000000f1"
CLIENT = "84500000-0000-0000-0000-0000000000c1"
VENDOR = "84500000-0000-0000-0000-0000000000e1"
EMP = "84500000-0000-0000-0000-0000000000a1"


def _file(rollback: bool) -> Path:
    return next(p for p in sorted(MIGRATIONS.glob("845_*.sql")) if ("rollback" in p.name) == rollback)


def _psql(dsn: str, sql: str, tuples: bool = False) -> subprocess.CompletedProcess:
    args = ["psql", dsn, "-X", "-q", "-v", "ON_ERROR_STOP=1"] + (["-tA"] if tuples else [])
    return subprocess.run(args + ["-c", sql], capture_output=True, text=True)


@pytest.fixture()
def db(pg_template):
    admin = _ADMIN.strip()
    name = f"m845_{uuid.uuid4().hex[:12]}"
    admin_dsn = f"{admin} dbname=postgres"
    if _psql(admin_dsn, f'CREATE DATABASE "{name}" TEMPLATE "{pg_template.name}";').returncode != 0:
        pytest.skip("could not create throwaway db")
    dsn = f"{admin} dbname={name}"
    try:
        assert _file(False).name not in pg_template.failed, "migration 845 did not apply, so everything below would pass vacuously"
        seed = _psql(dsn, f"""
            INSERT INTO firms (id, name, email) VALUES ('{FIRM}', 'F845', 'f845@t.in');
            INSERT INTO clients (id, firm_id, client_name, entity_type, pan)
              VALUES ('{CLIENT}', '{FIRM}', 'C845', 'Private Limited', 'AAACA1234A');
            INSERT INTO vendors (id, firm_id, client_id, name, pan) VALUES ('{VENDOR}', '{FIRM}', '{CLIENT}', 'V', 'AAACB5678B');
            INSERT INTO payroll_employees (id, firm_id, client_id, name, date_of_birth)
              VALUES ('{EMP}', '{FIRM}', '{CLIENT}', 'E', DATE '1968-08-15');
        """)
        assert seed.returncode == 0, seed.stderr
        yield dsn
    finally:
        _psql(admin_dsn, f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE);')


def _one(dsn: str, sql: str) -> str:
    r = _psql(dsn, sql, tuples=True)
    assert r.returncode == 0, r.stderr
    return r.stdout.strip()


def test_existing_rows_read_no_deferral_and_no_inoperative_pan(db):
    assert _one(db, f"SELECT eps_deferred_to_60 FROM payroll_employees WHERE id = '{EMP}'") == "f"
    assert _one(db, f"SELECT pan_inoperative_from IS NULL FROM vendors WHERE id = '{VENDOR}'") == "t"


def test_both_can_be_recorded(db):
    assert _psql(db, f"UPDATE payroll_employees SET eps_deferred_to_60 = true WHERE id = '{EMP}'").returncode == 0
    assert _psql(db, f"UPDATE vendors SET pan_inoperative_from = DATE '2026-07-01' WHERE id = '{VENDOR}'").returncode == 0
    assert _one(db, f"SELECT pan_inoperative_from FROM vendors WHERE id = '{VENDOR}'") == "2026-07-01"
    # NOT NULL: a deferral is recorded or it is not, never unknown.
    assert _psql(db, f"UPDATE payroll_employees SET eps_deferred_to_60 = NULL WHERE id = '{EMP}'").returncode != 0


def test_the_migration_runs_twice_and_its_rollback_removes_both(db):
    assert subprocess.run(["psql", db, "-X", "-q", "-v", "ON_ERROR_STOP=1", "-f", str(_file(False))], capture_output=True).returncode == 0
    assert subprocess.run(["psql", db, "-X", "-q", "-v", "ON_ERROR_STOP=1", "-f", str(_file(True))], capture_output=True).returncode == 0
    assert _one(db, "SELECT count(*) FROM information_schema.columns WHERE (table_name, column_name) IN "
                    "(('payroll_employees', 'eps_deferred_to_60'), ('vendors', 'pan_inoperative_from'))") == "0"

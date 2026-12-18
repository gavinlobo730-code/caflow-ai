"""Migration 846 on real PostgreSQL: a composition manufacturer and any other composition supplier are two categories (POST-A-742).

WHAT IS PROVEN HERE: both columns accept 'manufacturer' and 'other_supplier' (Rule 7 rows 1 and 3), still accept the old single
value and the other two, still refuse a value that is no category; the migration runs twice; and the rollback restores the narrow
check, so 'manufacturer' is refused again (the negative control).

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

FIRM = "84600000-0000-0000-0000-0000000000f1"
CLIENT = "84600000-0000-0000-0000-0000000000c1"


def _file(rollback: bool) -> Path:
    return next(p for p in sorted(MIGRATIONS.glob("846_*.sql")) if ("rollback" in p.name) == rollback)


def _psql(dsn: str, sql: str, tuples: bool = False) -> subprocess.CompletedProcess:
    args = ["psql", dsn, "-X", "-q", "-v", "ON_ERROR_STOP=1"] + (["-tA"] if tuples else [])
    return subprocess.run(args + ["-c", sql], capture_output=True, text=True)


@pytest.fixture()
def db(pg_template):
    admin = _ADMIN.strip()
    name = f"m846_{uuid.uuid4().hex[:12]}"
    admin_dsn = f"{admin} dbname=postgres"
    if _psql(admin_dsn, f'CREATE DATABASE "{name}" TEMPLATE "{pg_template.name}";').returncode != 0:
        pytest.skip("could not create throwaway db")
    dsn = f"{admin} dbname={name}"
    try:
        assert _file(False).name not in pg_template.failed, "migration 846 did not apply, so everything below would pass vacuously"
        seed = _psql(dsn, f"""
            INSERT INTO firms (id, name, email) VALUES ('{FIRM}', 'F846', 'f846@t.in');
            INSERT INTO clients (id, firm_id, client_name, entity_type, pan)
              VALUES ('{CLIENT}', '{FIRM}', 'C846', 'Proprietorship', 'ABCPA1234A');
        """)
        assert seed.returncode == 0, seed.stderr
        yield dsn
    finally:
        _psql(admin_dsn, f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE);')


def _set_client(dsn: str, value: str) -> int:
    return _psql(dsn, f"UPDATE clients SET composition_category = {value} WHERE id = '{CLIENT}'").returncode


@pytest.mark.parametrize("value", ["'manufacturer'", "'other_supplier'", "'manufacturer_trader'", "'restaurant'",
                                   "'other_services'", "NULL"])
def test_the_client_column_accepts_every_category(db, value):
    assert _set_client(db, value) == 0


def test_the_client_column_still_refuses_what_is_no_category(db):
    assert _set_client(db, "'trader'") != 0


def test_the_registration_column_holds_the_same_list(db):
    check = _psql(db, "SELECT pg_get_constraintdef(oid) FROM pg_constraint "
                      "WHERE conname = 'client_gst_registrations_composition_category_check'", tuples=True)
    assert check.returncode == 0, check.stderr
    assert "'manufacturer'" in check.stdout and "'other_supplier'" in check.stdout and "'manufacturer_trader'" in check.stdout


def test_the_migration_runs_twice_and_its_rollback_narrows_the_check_again(db):
    assert subprocess.run(["psql", db, "-X", "-q", "-v", "ON_ERROR_STOP=1", "-f", str(_file(False))], capture_output=True).returncode == 0
    assert subprocess.run(["psql", db, "-X", "-q", "-v", "ON_ERROR_STOP=1", "-f", str(_file(True))], capture_output=True).returncode == 0
    assert _set_client(db, "'manufacturer'") != 0
    assert _set_client(db, "'manufacturer_trader'") == 0

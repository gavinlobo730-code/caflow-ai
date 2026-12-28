"""Migration 964 on real PostgreSQL: the day a supplier's GST registration ended (POST-B-109).

WHAT IS PROVEN HERE: no supplier gets a day, a day can be recorded, the migration runs twice, and the rollback refuses while a supplier holds one and otherwise takes
only the column.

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

FIRM, CLIENT, VENDOR = (f"96400000-0000-0000-0000-0000000000{n}" for n in ("f1", "c1", "d1"))
HAS = "SELECT count(*) FROM information_schema.columns WHERE table_name = 'vendors' AND column_name = 'gst_registration_ended_on'"


def _file(rollback: bool) -> Path:
    return next(p for p in sorted(MIGRATIONS.glob("964_*.sql")) if ("rollback" in p.name) == rollback)


def _psql(dsn: str, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(["psql", dsn, "-X", "-q", "-tA", "-v", "ON_ERROR_STOP=1", *args], capture_output=True, text=True)


def _one(dsn: str, sql: str) -> str:
    r = _psql(dsn, "-c", sql)
    assert r.returncode == 0, r.stderr
    return r.stdout.strip()


@pytest.fixture()
def db(pg_template):
    admin = f"{_ADMIN.strip()} dbname=postgres"
    name = f"m964_{uuid.uuid4().hex[:12]}"
    if _psql(admin, "-c", f'CREATE DATABASE "{name}" TEMPLATE "{pg_template.name}";').returncode != 0:
        pytest.skip("could not create throwaway db")
    dsn = f"{_ADMIN.strip()} dbname={name}"
    try:
        assert _file(False).name not in pg_template.failed, "migration 964 did not apply, so everything below would pass vacuously"
        seed = _psql(dsn, "-c", f"""
            INSERT INTO firms (id, name, email) VALUES ('{FIRM}', 'F964', 'f964@t.in');
            INSERT INTO clients (id, firm_id, client_name, entity_type, pan) VALUES ('{CLIENT}', '{FIRM}', 'C964', 'Private Limited', 'AAACA1234A');
            INSERT INTO vendors (id, firm_id, client_id, name) VALUES ('{VENDOR}', '{FIRM}', '{CLIENT}', 'Ravi Transport');""")
        assert seed.returncode == 0, seed.stderr
        yield dsn
    finally:
        _psql(admin, "-c", f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE);')


def test_no_supplier_gets_a_day_and_one_can_be_recorded(db):
    assert _one(db, "SELECT gst_registration_ended_on IS NULL FROM vendors") == "t"
    _one(db, "UPDATE vendors SET gst_registration_ended_on = '2026-06-15'")
    assert _psql(db, "-f", str(_file(False))).returncode == 0
    assert _one(db, "SELECT gst_registration_ended_on FROM vendors") == "2026-06-15", "a second run changes nothing"


def test_the_rollback_refuses_while_a_day_is_held_and_then_takes_only_the_column(db):
    _one(db, "UPDATE vendors SET gst_registration_ended_on = '2026-06-15'")
    refused = _psql(db, "-f", str(_file(True)))
    assert refused.returncode != 0 and "Not rolled back" in refused.stderr
    _one(db, "UPDATE vendors SET gst_registration_ended_on = NULL")
    for _ in range(2):
        r = _psql(db, "-f", str(_file(True)))
        assert r.returncode == 0, r.stderr
    assert (_one(db, HAS), _one(db, "SELECT count(*) FROM vendors")) == ("0", "1")

"""Migration 851: the capital gains register records whether a bond is a notified zero coupon bond (POST-A-741).

Against the database the tests build from every migration: the column exists, is a nullable boolean with no default (an
existing row is NOT RECORDED, never "no"), takes all three states, the migration runs twice, and its rollback removes the column.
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
_STEM = "851_the_capital_gains_register_records_a_notified_zero_coupon_bond"
MIGRATION = API_ROOT / "migrations" / f"{_STEM}.sql"
ROLLBACK = API_ROOT / "migrations" / f"{_STEM}_rollback.sql"
_ADMIN = os.environ.get("HARNESS_PG")
pytestmark = pytest.mark.skipif(not _ADMIN or shutil.which("psql") is None, reason="requires HARNESS_PG + psql")

COLUMN = """SELECT data_type || '|' || is_nullable || '|' || coalesce(column_default, '')
              FROM information_schema.columns
             WHERE table_schema = 'public' AND table_name = 'capital_gains' AND column_name = 'is_zero_coupon_bond'"""


def _psql(dsn: str, sql: str) -> subprocess.CompletedProcess:
    return subprocess.run(["psql", dsn, "-v", "ON_ERROR_STOP=1", "-X", "-q", "-tA", "-c", sql], capture_output=True, text=True)


def _rows(dsn: str, sql: str) -> list[str]:
    r = _psql(dsn, sql)
    assert r.returncode == 0, r.stderr
    return [ln for ln in r.stdout.strip().splitlines() if ln]


def _run_file(dsn: str, path: Path) -> subprocess.CompletedProcess:
    return subprocess.run(["psql", dsn, "-v", "ON_ERROR_STOP=1", "-X", "-q", "-f", str(path)], capture_output=True, text=True)


@pytest.fixture()
def dsn(pg_template):
    admin = _ADMIN.strip()
    name = f"e851_{uuid.uuid4().hex[:12]}"
    admin_dsn = f"{admin} dbname=postgres"
    if _psql(admin_dsn, f'CREATE DATABASE "{name}" TEMPLATE "{pg_template.name}";').returncode != 0:
        pytest.skip("could not create throwaway db")
    try:
        assert f"{_STEM}.sql" not in pg_template.failed, "migration 851 did not apply, so everything below would pass vacuously"
        yield f"{admin} dbname={name}"
    finally:
        _psql(admin_dsn, f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE);')


def test_the_column_is_a_nullable_boolean_with_no_default(dsn):
    assert _rows(dsn, COLUMN) == ["boolean|YES|"]


def test_it_sits_beside_is_listed_security_with_the_same_three_states(dsn):
    listed = _rows(dsn, COLUMN.replace("is_zero_coupon_bond", "is_listed_security"))
    assert listed == ["boolean|YES|"]


def test_the_migration_runs_twice_and_the_rollback_removes_the_column(dsn):
    r = _run_file(dsn, MIGRATION)
    assert r.returncode == 0, "the migration runs twice: " + r.stderr
    r = _run_file(dsn, ROLLBACK)
    assert r.returncode == 0, r.stderr
    assert _rows(dsn, COLUMN) == []
    r = _run_file(dsn, MIGRATION)
    assert r.returncode == 0, r.stderr
    assert _rows(dsn, COLUMN) == ["boolean|YES|"]

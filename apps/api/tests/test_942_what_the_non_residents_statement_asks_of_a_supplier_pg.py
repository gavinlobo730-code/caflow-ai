"""Migration 942 on real PostgreSQL: the three facts the non-residents' TDS statement asks of a supplier (POST-B-132).

WHAT IS PROVEN HERE: every existing supplier has nothing recorded; the kind of person is one of the list's ten or nothing; the migration runs twice; the
rollback removes the columns (the negative control).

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

FIRM, CLIENT, VENDOR = (f"94200000-0000-0000-0000-0000000000{x}" for x in ("f1", "c1", "a1"))


def _file(rollback: bool) -> Path:
    return next(p for p in sorted(MIGRATIONS.glob("942_*.sql")) if ("rollback" in p.name) == rollback)


def _psql(dsn: str, sql: str, tuples: bool = False) -> subprocess.CompletedProcess:
    args = ["psql", dsn, "-X", "-q", "-v", "ON_ERROR_STOP=1"] + (["-tA"] if tuples else [])
    return subprocess.run(args + ["-c", sql], capture_output=True, text=True)


@pytest.fixture()
def db(pg_template):
    admin = _ADMIN.strip()
    name = f"m942_{uuid.uuid4().hex[:12]}"
    admin_dsn = f"{admin} dbname=postgres"
    if _psql(admin_dsn, f'CREATE DATABASE "{name}" TEMPLATE "{pg_template.name}";').returncode != 0:
        pytest.skip("could not create throwaway db")
    dsn = f"{admin} dbname={name}"
    try:
        assert _file(False).name not in pg_template.failed, "migration 942 did not apply, so everything below would pass vacuously"
        seed = _psql(dsn, f"""
            INSERT INTO firms (id, name, email) VALUES ('{FIRM}', 'F942', 'f942@t.in');
            INSERT INTO clients (id, firm_id, client_name, entity_type) VALUES ('{CLIENT}', '{FIRM}', 'C942', 'Private Limited');
            INSERT INTO vendors (id, firm_id, client_id, name) VALUES ('{VENDOR}', '{FIRM}', '{CLIENT}', 'Lim Consulting');
        """)
        assert seed.returncode == 0, seed.stderr
        yield dsn
    finally:
        _psql(admin_dsn, f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE);')


def test_nothing_is_recorded_until_somebody_says_and_the_kind_is_one_of_ten(db):
    three = f"SELECT tds_statement_status, tds_opts_out_of_new_regime, tds_grossed_up FROM vendors WHERE id = '{VENDOR}'"
    assert _psql(db, three, tuples=True).stdout.strip() == "||"
    for status, taken in ((1, True), (10, True), (0, False), (11, False)):
        assert (_psql(db, f"UPDATE vendors SET tds_statement_status = {status} WHERE id = '{VENDOR}'").returncode == 0) is taken
    assert _psql(db, f"UPDATE vendors SET tds_statement_status = NULL, tds_opts_out_of_new_regime = FALSE, tds_grossed_up = TRUE WHERE id = '{VENDOR}'").returncode == 0
    assert _psql(db, three, tuples=True).stdout.strip() == "|f|t"


def test_it_runs_twice_and_its_rollback_takes_the_columns_away(db):
    assert _psql(db, _file(False).read_text(encoding="utf-8")).returncode == 0
    assert _psql(db, _file(True).read_text(encoding="utf-8")).returncode == 0
    left = "SELECT count(*) FROM information_schema.columns WHERE table_name = 'vendors' AND column_name IN ('tds_statement_status', 'tds_opts_out_of_new_regime', 'tds_grossed_up')"
    assert _psql(db, left, tuples=True).stdout.strip() == "0"

"""Migration 854: a supplier records whether it is an institution interest paid to bears no TDS (POST-A-737).

Against the database the tests build from every migration: the column takes the institutions the clauses name, 'none', or
nothing; it refuses anything else; the migration runs twice; and its rollback is refused while a supplier carries one. Runs only
when HARNESS_PG is set + psql on PATH.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import uuid
from pathlib import Path

import pytest

API_ROOT = Path(__file__).resolve().parents[1]
_STEM = "854_a_supplier_records_whether_it_is_an_institution_interest_to_which_bears_no_tds"
MIGRATION = API_ROOT / "migrations" / f"{_STEM}.sql"
ROLLBACK = API_ROOT / "migrations" / f"{_STEM}_rollback.sql"
_ADMIN = os.environ.get("HARNESS_PG")
pytestmark = pytest.mark.skipif(not _ADMIN or shutil.which("psql") is None, reason="requires HARNESS_PG + psql")

FIRM = "00000000-0000-0000-0000-00000000f954"
CLIENT = "00000000-0000-0000-0000-00000000c954"
VENDOR = "00000000-0000-0000-0000-00000000d954"
INSTITUTIONS = ("none", "banking_company", "cooperative_bank", "financial_corporation", "lic", "uti", "insurer",
                "notified_institution")


def _psql(dsn: str, sql: str) -> subprocess.CompletedProcess:
    return subprocess.run(["psql", dsn, "-v", "ON_ERROR_STOP=1", "-X", "-q", "-tA", "-c", sql], capture_output=True, text=True)


def _ok(dsn: str, sql: str) -> None:
    r = _psql(dsn, sql)
    assert r.returncode == 0, r.stderr


def _val(dsn: str, sql: str) -> str:
    r = _psql(dsn, sql)
    assert r.returncode == 0, r.stderr
    return r.stdout.strip()


def _run_file(dsn: str, path: Path) -> subprocess.CompletedProcess:
    return subprocess.run(["psql", dsn, "-v", "ON_ERROR_STOP=1", "-X", "-q", "-f", str(path)], capture_output=True, text=True)


@pytest.fixture()
def dsn(pg_template):
    admin = _ADMIN.strip()
    name = f"e854_{uuid.uuid4().hex[:12]}"
    admin_dsn = f"{admin} dbname=postgres"
    if _psql(admin_dsn, f'CREATE DATABASE "{name}" TEMPLATE "{pg_template.name}";').returncode != 0:
        pytest.skip("could not create throwaway db")
    d = f"{admin} dbname={name}"
    try:
        assert f"{_STEM}.sql" not in pg_template.failed, "migration 854 did not apply, so everything below would pass vacuously"
        _ok(d, f"""
            INSERT INTO firms (id, name, email) VALUES ('{FIRM}', 'F', 'f@m854.in');
            INSERT INTO clients (id, firm_id, client_name, entity_type) VALUES ('{CLIENT}', '{FIRM}', 'C', 'Private Limited');
            INSERT INTO vendors (id, firm_id, client_id, name) VALUES ('{VENDOR}', '{FIRM}', '{CLIENT}', 'V');
        """)
        yield d
    finally:
        _psql(admin_dsn, f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE);')


def _set(dsn: str, value: str) -> subprocess.CompletedProcess:
    return _psql(dsn, f"UPDATE vendors SET interest_payee_institution = {value} WHERE id = '{VENDOR}'")


def test_a_supplier_starts_with_nothing_said(dsn):
    assert _val(dsn, f"SELECT interest_payee_institution IS NULL FROM vendors WHERE id = '{VENDOR}'") == "t"


@pytest.mark.parametrize("institution", INSTITUTIONS)
def test_each_institution_the_clauses_name_is_held(dsn, institution):
    assert _set(dsn, f"'{institution}'").returncode == 0
    assert _val(dsn, f"SELECT interest_payee_institution FROM vendors WHERE id = '{VENDOR}'") == institution


@pytest.mark.parametrize("bad", ["'bank'", "'BANKING_COMPANY'", "''", "'post_office'"])
def test_a_value_the_clauses_do_not_name_is_refused(dsn, bad):
    r = _set(dsn, bad)
    assert r.returncode != 0 and "vendors_interest_payee_institution_check" in r.stderr, r.stderr


def test_the_migration_runs_twice_and_its_rollback_is_refused_while_a_supplier_carries_one(dsn):
    assert _run_file(dsn, MIGRATION).returncode == 0
    assert _set(dsn, "'insurer'").returncode == 0
    refused = _run_file(dsn, ROLLBACK)
    assert refused.returncode != 0 and "institution is held" in refused.stderr
    _ok(dsn, "UPDATE vendors SET interest_payee_institution = NULL")
    assert _run_file(dsn, ROLLBACK).returncode == 0
    assert _val(dsn, "SELECT count(*) FROM information_schema.columns WHERE table_name = 'vendors' "
                     "AND column_name = 'interest_payee_institution'") == "0"
    assert _run_file(dsn, MIGRATION).returncode == 0

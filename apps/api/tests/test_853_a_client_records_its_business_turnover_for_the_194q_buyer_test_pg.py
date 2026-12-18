"""Migration 853: a client records its business turnover for a year, the s.194Q buyer test (POST-A-612).

Against the database the tests build from every migration: a turnover is one row per client and year, never below nil; the row
names a client and a member of its own firm; only the API's role reaches the table; the migration runs twice; and its rollback is
refused while a turnover is held. Runs only when HARNESS_PG is set + psql on PATH.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import uuid
from pathlib import Path

import pytest

API_ROOT = Path(__file__).resolve().parents[1]
_STEM = "853_a_client_records_its_business_turnover_for_the_194q_buyer_test"
MIGRATION = API_ROOT / "migrations" / f"{_STEM}.sql"
ROLLBACK = API_ROOT / "migrations" / f"{_STEM}_rollback.sql"
_ADMIN = os.environ.get("HARNESS_PG")
pytestmark = pytest.mark.skipif(not _ADMIN or shutil.which("psql") is None, reason="requires HARNESS_PG + psql")

FIRM, OTHER_FIRM = "00000000-0000-0000-0000-00000000f952", "00000000-0000-0000-0000-00000000f953"
CLIENT, OTHER_CLIENT = "00000000-0000-0000-0000-00000000c952", "00000000-0000-0000-0000-00000000c953"
ME, STRANGER = "00000000-0000-0000-0000-00000000a952", "00000000-0000-0000-0000-00000000a953"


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
    name = f"e853_{uuid.uuid4().hex[:12]}"
    admin_dsn = f"{admin} dbname=postgres"
    if _psql(admin_dsn, f'CREATE DATABASE "{name}" TEMPLATE "{pg_template.name}";').returncode != 0:
        pytest.skip("could not create throwaway db")
    d = f"{admin} dbname={name}"
    try:
        assert f"{_STEM}.sql" not in pg_template.failed, "migration 853 did not apply, so everything below would pass vacuously"
        _ok(d, f"""
            INSERT INTO firms (id, name, email) VALUES ('{FIRM}', 'F', 'f@m853.in'), ('{OTHER_FIRM}', 'G', 'g@m853.in');
            INSERT INTO clients (id, firm_id, client_name, entity_type) VALUES ('{CLIENT}', '{FIRM}', 'C', 'Private Limited'),
                                                                               ('{OTHER_CLIENT}', '{OTHER_FIRM}', 'D', 'Private Limited');
            INSERT INTO users (id, firm_id, email, full_name, role) VALUES ('{ME}', '{FIRM}', 'me@m853.in', 'Me', 'Partner'),
                                                                           ('{STRANGER}', '{OTHER_FIRM}', 's@m853.in', 'S', 'Partner');
        """)
        yield d
    finally:
        _psql(admin_dsn, f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE);')


def _turnover(dsn: str, *, client: str = CLIENT, year: str = "2025-26", paise: int = 12_00_00_000_00,
              by: str = ME) -> subprocess.CompletedProcess:
    return _psql(dsn, "INSERT INTO client_business_turnover (firm_id, client_id, financial_year, turnover_paise, stated_by) VALUES "
                      f"('{FIRM}', '{client}', '{year}', {paise}, '{by}')")


def test_a_turnover_is_one_row_per_client_and_year(dsn):
    assert _turnover(dsn).returncode == 0
    again = _turnover(dsn, paise=1)
    assert again.returncode != 0 and "uq_client_business_turnover" in again.stderr
    assert _turnover(dsn, year="2024-25").returncode == 0


@pytest.mark.parametrize("bad, constraint", [
    (dict(paise=-1), "client_business_turnover_amount_check"),
    (dict(year="2025"), "client_business_turnover_year_check"),
])
def test_a_turnover_the_table_cannot_hold_is_refused(dsn, bad, constraint):
    r = _turnover(dsn, **bad)
    assert r.returncode != 0 and constraint in r.stderr, r.stderr


def test_the_row_names_a_client_and_a_member_of_its_own_firm(dsn):
    assert _turnover(dsn, client=OTHER_CLIENT).returncode != 0, "another firm's client was recorded"
    assert _turnover(dsn, by=STRANGER).returncode != 0, "another firm's member was recorded"


def test_only_the_api_reaches_the_turnover(dsn):
    for role in ("authenticated", "anon"):
        assert _val(dsn, f"SELECT has_table_privilege('{role}', 'public.client_business_turnover', "
                         "'SELECT, INSERT, UPDATE, DELETE, TRUNCATE, REFERENCES, TRIGGER')") == "f", role
    assert _val(dsn, "SELECT relrowsecurity FROM pg_class WHERE oid = 'public.client_business_turnover'::regclass") == "t"
    assert _val(dsn, "SELECT count(*) FROM pg_trigger WHERE tgrelid = 'public.client_business_turnover'::regclass "
                     "AND tgname = 'trg_audit_capture'") == "1"


def test_the_migration_runs_twice_and_its_rollback_is_refused_while_a_turnover_is_held(dsn):
    assert _run_file(dsn, MIGRATION).returncode == 0
    assert _turnover(dsn).returncode == 0
    refused = _run_file(dsn, ROLLBACK)
    assert refused.returncode != 0 and "turnover is held" in refused.stderr
    _ok(dsn, "DELETE FROM client_business_turnover")
    assert _run_file(dsn, ROLLBACK).returncode == 0
    assert _val(dsn, "SELECT to_regclass('public.client_business_turnover') IS NULL") == "t"
    assert _run_file(dsn, MIGRATION).returncode == 0

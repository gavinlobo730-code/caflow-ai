"""Migration 882 — a fixed deposit's terms, and a maturity amount that may be unknown (POST-A-266).

WHAT IS HELD, against a real Postgres built from every migration
    * the three terms are stored, each only in its own words, and a compounding period is there exactly when the interest is compounded;
    * the maturity amount may be NULL, but not on a row that says it is the receipt's;
    * the record the API writes is one the table takes;
    * it applies twice, and its rollback refuses while a deposit has no amount, and otherwise puts the table back.

Runs only when HARNESS_PG is set + psql on PATH; skips in the mock-mode CI job.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import uuid
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest

API_ROOT = Path(__file__).resolve().parents[1]
_STEM = "882_a_fixed_deposit_keeps_the_terms_its_maturity_amount_is_worked_out_from"
MIGRATION = API_ROOT / "migrations" / f"{_STEM}.sql"
ROLLBACK = API_ROOT / "migrations" / f"{_STEM}_rollback.sql"
_ADMIN = os.environ.get("HARNESS_PG")

pytestmark = pytest.mark.skipif(not _ADMIN or shutil.which("psql") is None, reason="the column proofs require HARNESS_PG + psql")

FIRM = "88100000-0000-0000-0000-000000000001"
CLIENT = "88100000-0000-0000-0000-0000000000c1"


def _psql(dsn: str, sql: str) -> subprocess.CompletedProcess:
    return subprocess.run(["psql", dsn, "-v", "ON_ERROR_STOP=1", "-X", "-q", "-tA", "-f", "-"], input=sql, capture_output=True, text=True)


def _ok(dsn: str, sql: str) -> str:
    r = _psql(dsn, sql)
    assert r.returncode == 0, r.stderr
    return r.stdout.strip()


@pytest.fixture()
def db(pg_template):
    admin = _ADMIN.strip()
    dbname = f"chk_m881_{uuid.uuid4().hex[:8]}"
    admin_dsn = f"{admin} dbname=postgres"
    assert _psql(admin_dsn, f'CREATE DATABASE "{dbname}" TEMPLATE "{pg_template.name}";').returncode == 0
    dsn = f"{admin} dbname={dbname}"
    try:
        assert f"{_STEM}.sql" not in pg_template.failed, "migration 882 did not apply, so everything below would pass vacuously"
        _ok(dsn, f"""
            INSERT INTO firms (id, name, email) VALUES ('{FIRM}', 'M881 Firm', 'm881@test.in');
            INSERT INTO clients (id, firm_id, client_name, entity_type) VALUES ('{CLIENT}', '{FIRM}', 'Client A', 'Private Limited');
        """)
        yield dsn
    finally:
        _psql(admin_dsn, f'DROP DATABASE IF EXISTS "{dbname}" WITH (FORCE);')


def _insert(**over) -> str:
    cols = {"maturity_amount_paise": "NULL", "maturity_amount_is_estimate": "true", **over}
    return (f"INSERT INTO fixed_deposits (firm_id, client_id, bank_name, principal_paise, interest_rate_percent, start_date, maturity_date, "
            f"{', '.join(cols)}) VALUES ('{FIRM}', '{CLIENT}', 'SBI', 10000000, 7.00, '2026-04-01', '2027-04-01', {', '.join(cols.values())});")


@pytest.mark.parametrize("over", [
    {},
    {"interest_terms": "'paid_out'", "maturity_amount_paise": "10000000"},
    {"interest_terms": "'at_maturity'", "days_left_terms": "'simple_actual'"},
    {"interest_terms": "'compounded'", "compounding_months": "3", "days_left_terms": "'none'"},
    {"maturity_amount_paise": "10718600", "maturity_amount_is_estimate": "false"},
])
def test_a_deposit_with_its_terms_or_without_them_is_taken(db, over):
    _ok(db, _insert(**over))


@pytest.mark.parametrize("over,constraint", [
    ({"interest_terms": "'cumulative'"}, "fixed_deposits_terms_are_known"),
    ({"interest_terms": "'compounded'"}, "fixed_deposits_terms_are_known"),
    ({"interest_terms": "'compounded'", "compounding_months": "2"}, "fixed_deposits_terms_are_known"),
    ({"interest_terms": "'paid_out'", "compounding_months": "3"}, "fixed_deposits_terms_are_known"),
    ({"compounding_months": "3"}, "fixed_deposits_terms_are_known"),
    ({"days_left_terms": "'actual'"}, "fixed_deposits_terms_are_known"),
    ({"maturity_amount_is_estimate": "false"}, "fixed_deposits_a_receipts_amount_is_there"),
])
def test_terms_nobody_defined_and_a_receipt_with_no_amount_are_refused(db, over, constraint):
    r = _psql(db, _insert(**over))
    assert r.returncode != 0 and constraint in r.stderr, r.stderr


def test_the_record_the_api_writes_is_one_the_table_takes(db):
    from services import loans_and_deposits_service as LD
    from tests._signed_in_postgrest import SignedInDb
    conn = SignedInDb(db, role="service_role", auth_user_id=str(uuid.uuid4()))
    base = {"client_id": CLIENT, "bank_name": "SBI", "principal_paise": 1_00_000_00, "interest_rate_percent": Decimal("7.00"),
            "start_date": date(2026, 4, 1), "maturity_date": date(2027, 4, 1), "tds_applicable": True}
    for terms in ({}, {"interest_terms": "paid_out"}, {"interest_terms": "at_maturity", "days_left_terms": "simple_365"},
                  {"interest_terms": "compounded", "compounding_months": 3}, {"maturity_amount_paise": 1_07_186_00}):
        LD.record_deposit(conn, conn, FIRM, {**base, **terms})
    assert _ok(db, "SELECT string_agg(COALESCE(maturity_amount_paise::text, 'none'), ',' ORDER BY maturity_amount_paise) FROM fixed_deposits;") \
        == "10000000,10700000,10718590,10718600,none"


def test_it_applies_twice_and_the_rollback_refuses_over_a_deposit_with_no_amount(db):
    for _ in range(2):
        _ok(db, MIGRATION.read_text(encoding="utf-8"))
    _ok(db, _insert())
    r = _psql(db, ROLLBACK.read_text(encoding="utf-8"))
    assert r.returncode != 0 and "no maturity amount recorded" in r.stderr, r.stderr
    _ok(db, "UPDATE fixed_deposits SET maturity_amount_paise = 10700000;")
    _ok(db, ROLLBACK.read_text(encoding="utf-8"))
    has = "SELECT count(*) FROM information_schema.columns WHERE table_name='fixed_deposits' AND column_name IN ('interest_terms','compounding_months','days_left_terms');"
    assert _ok(db, has) == "0"
    assert _psql(db, _insert()).returncode != 0, "the amount is required again"
    _ok(db, MIGRATION.read_text(encoding="utf-8"))
    assert _ok(db, has) == "3"

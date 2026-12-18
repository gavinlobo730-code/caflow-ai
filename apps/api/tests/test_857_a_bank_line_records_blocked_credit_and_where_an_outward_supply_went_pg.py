"""Migration 857: a bank line that carries GST records whether its credit is blocked under section 17(5), and, for money received,
the place of supply and the recipient's class for GSTR-3B Table 3.2 (POST-A-615).

Against the database the tests build from every migration: a line starts with none of them; each clause of s.17(5) is held on a
payment with a rate and refused on a receipt or a line with no rate; a state code and a recipient class are held on a receipt with a
rate and refused on a payment, a malformed code and an unknown class; the migration runs twice; and its rollback is refused while a
line carries one. Runs only when HARNESS_PG is set + psql on PATH.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import uuid
from pathlib import Path

import pytest

API_ROOT = Path(__file__).resolve().parents[1]
_STEM = "857_a_bank_line_records_blocked_credit_and_where_an_outward_supply_went"
MIGRATION = API_ROOT / "migrations" / f"{_STEM}.sql"
ROLLBACK = API_ROOT / "migrations" / f"{_STEM}_rollback.sql"
_ADMIN = os.environ.get("HARNESS_PG")
pytestmark = pytest.mark.skipif(not _ADMIN or shutil.which("psql") is None, reason="requires HARNESS_PG + psql")

FIRM = "00000000-0000-0000-0000-00000000f957"
CLIENT = "00000000-0000-0000-0000-00000000c957"
STMT = "00000000-0000-0000-0000-00000000d957"
PAID = "00000000-0000-0000-0000-00000000a957"
RECEIVED = "00000000-0000-0000-0000-00000000b957"
CLAUSES = ("a", "aa", "ab", "b_i", "b_ii", "b_iii", "c", "d", "e", "f", "g", "h", "i")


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
    name = f"e857_{uuid.uuid4().hex[:12]}"
    admin_dsn = f"{admin} dbname=postgres"
    if _psql(admin_dsn, f'CREATE DATABASE "{name}" TEMPLATE "{pg_template.name}";').returncode != 0:
        pytest.skip("could not create throwaway db")
    d = f"{admin} dbname={name}"
    try:
        assert f"{_STEM}.sql" not in pg_template.failed, "migration 857 did not apply, so everything below would pass vacuously"
        _ok(d, f"""
            INSERT INTO firms (id, name, email) VALUES ('{FIRM}', 'F', 'f@m857.in');
            INSERT INTO clients (id, firm_id, client_name, entity_type) VALUES ('{CLIENT}', '{FIRM}', 'C', 'Private Limited');
            INSERT INTO bank_statements (id, firm_id, client_id, bank_name, statement_from, statement_to)
                 VALUES ('{STMT}', '{FIRM}', '{CLIENT}', 'B', '2026-04-01', '2026-04-30');
            INSERT INTO bank_transactions (id, statement_id, firm_id, client_id, transaction_date, description, debit_paise, gst_rate_bps)
                 VALUES ('{PAID}', '{STMT}', '{FIRM}', '{CLIENT}', '2026-04-02', 'Lunch for staff', 118000, 1800);
            INSERT INTO bank_transactions (id, statement_id, firm_id, client_id, transaction_date, description, credit_paise, gst_rate_bps)
                 VALUES ('{RECEIVED}', '{STMT}', '{FIRM}', '{CLIENT}', '2026-04-03', 'Fee received', 118000, 1800);
        """)
        yield d
    finally:
        _psql(admin_dsn, f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE);')


def _set(dsn: str, row: str, column: str, value: str) -> subprocess.CompletedProcess:
    return _psql(dsn, f"UPDATE bank_transactions SET {column} = {value} WHERE id = '{row}'")


def test_a_line_starts_with_nothing_said(dsn):
    assert _val(dsn, "SELECT count(*) FROM bank_transactions WHERE gst_credit_blocked_clause IS NOT NULL "
                     "OR gst_place_of_supply IS NOT NULL OR gst_recipient_class IS NOT NULL") == "0"


@pytest.mark.parametrize("clause", CLAUSES)
def test_each_clause_of_17_5_is_held_on_a_payment_with_a_rate(dsn, clause):
    assert _set(dsn, PAID, "gst_credit_blocked_clause", f"'{clause}'").returncode == 0


@pytest.mark.parametrize("row, value", [(RECEIVED, "'b_i'"), (PAID, "'j'"), (PAID, "'B_I'")])
def test_a_blocked_clause_on_a_receipt_or_one_the_section_does_not_have_is_refused(dsn, row, value):
    r = _set(dsn, row, "gst_credit_blocked_clause", value)
    assert r.returncode != 0 and "bank_transactions_gst_credit_blocked_clause_check" in r.stderr, r.stderr


def test_a_blocked_clause_on_a_payment_with_no_rate_is_refused(dsn):
    _ok(dsn, f"UPDATE bank_transactions SET gst_rate_bps = NULL WHERE id = '{PAID}'")
    r = _set(dsn, PAID, "gst_credit_blocked_clause", "'b_i'")
    assert r.returncode != 0 and "bank_transactions_gst_credit_blocked_clause_check" in r.stderr


def test_a_receipt_holds_a_place_of_supply_and_a_recipient_class(dsn):
    assert _set(dsn, RECEIVED, "gst_place_of_supply", "'29'").returncode == 0
    for klass in ("unregistered", "composition", "uin"):
        assert _set(dsn, RECEIVED, "gst_recipient_class", f"'{klass}'").returncode == 0


@pytest.mark.parametrize("row, column, value, constraint", [
    (PAID, "gst_place_of_supply", "'29'", "bank_transactions_gst_place_of_supply_check"),
    (RECEIVED, "gst_place_of_supply", "'KA'", "bank_transactions_gst_place_of_supply_check"),
    (RECEIVED, "gst_place_of_supply", "'9'", "bank_transactions_gst_place_of_supply_check"),
    (PAID, "gst_recipient_class", "'unregistered'", "bank_transactions_gst_recipient_class_check"),
    (RECEIVED, "gst_recipient_class", "'registered'", "bank_transactions_gst_recipient_class_check"),
])
def test_a_place_or_class_on_a_payment_or_out_of_vocabulary_is_refused(dsn, row, column, value, constraint):
    r = _set(dsn, row, column, value)
    assert r.returncode != 0 and constraint in r.stderr, r.stderr


def test_the_migration_runs_twice_and_its_rollback_is_refused_while_a_line_carries_one(dsn):
    assert _run_file(dsn, MIGRATION).returncode == 0
    assert _set(dsn, PAID, "gst_credit_blocked_clause", "'b_i'").returncode == 0
    refused = _run_file(dsn, ROLLBACK)
    assert refused.returncode != 0 and "blocked credit or place of supply is held" in refused.stderr
    _ok(dsn, "UPDATE bank_transactions SET gst_credit_blocked_clause = NULL")
    assert _run_file(dsn, ROLLBACK).returncode == 0
    assert _val(dsn, "SELECT count(*) FROM information_schema.columns WHERE table_name = 'bank_transactions' AND column_name IN "
                     "('gst_credit_blocked_clause', 'gst_place_of_supply', 'gst_recipient_class')") == "0"
    assert _run_file(dsn, MIGRATION).returncode == 0

"""Migration 930 on real Postgres: what a sales invoice may say of where its goods go, and what the database refuses (POST-A-920)."""
from __future__ import annotations

import os
import shutil
import subprocess
import uuid
from pathlib import Path

import pytest

_ADMIN = os.environ.get("HARNESS_PG")
pytestmark = pytest.mark.skipif(not _ADMIN or not shutil.which("psql"), reason="needs HARNESS_PG and psql on PATH")

MIGRATIONS = Path(__file__).resolve().parents[1] / "migrations"
FIRM = "93000000-0000-0000-0000-000000000001"
CLIENT = "93000000-0000-0000-0000-0000000000c1"
CUSTOMER = "93000000-0000-0000-0000-0000000000a1"
INVOICE = "93000000-0000-0000-0000-0000000000e1"
WORDS = "client_sales_invoices_delivery_address_is_words"
ABROAD = "client_sales_invoices_destination_is_another_country"


def _psql(dsn, sql):
    return subprocess.run(["psql", dsn, "-v", "ON_ERROR_STOP=1", "-X", "-tA", "-c", sql], capture_output=True, text=True)


def _one(dsn, sql) -> str:
    r = _psql(dsn, sql)
    assert r.returncode == 0, r.stderr
    return r.stdout.strip()


@pytest.fixture()
def db(pg_template):
    admin = _ADMIN.strip()
    name = f"c5_m930_{uuid.uuid4().hex[:12]}"
    if _psql(f"{admin} dbname=postgres", f'CREATE DATABASE "{name}" TEMPLATE "{pg_template.name}";').returncode != 0:
        pytest.skip("could not create throwaway db")
    dsn = f"{admin} dbname={name}"
    try:
        _one(dsn, f"""
          INSERT INTO firms (id, name, email) VALUES ('{FIRM}', 'F', 'f@t.in');
          INSERT INTO clients (id, firm_id, client_name, entity_type) VALUES ('{CLIENT}', '{FIRM}', 'C', 'Private Limited');
          INSERT INTO customers (id, firm_id, client_id, name) VALUES ('{CUSTOMER}', '{FIRM}', '{CLIENT}', 'Cust');
          INSERT INTO client_sales_invoices (id, firm_id, client_id, customer_id, invoice_no, invoice_date, status)
            VALUES ('{INVOICE}', '{FIRM}', '{CLIENT}', '{CUSTOMER}', 'INV/1', '2026-11-05', 'draft');""")
        yield dsn
    finally:
        _psql(f"{admin} dbname=postgres", f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE);')


def _set(column: str, value: str) -> str:
    return f"UPDATE client_sales_invoices SET {column} = {value} WHERE id = '{INVOICE}';"


def test_an_invoice_made_before_says_neither(db):
    assert _one(db, "SELECT num_nonnulls(delivery_address, destination_country) FROM client_sales_invoices") == "0"


@pytest.mark.parametrize("column, value", [
    ("delivery_address", "'Jebel Ali Free Zone, Dubai'"), ("delivery_address", "repeat('a', 500)"), ("delivery_address", "NULL"),
    ("destination_country", "'AE'"), ("destination_country", "NULL")])
def test_what_it_may_say(db, column, value):
    _one(db, _set(column, value))


@pytest.mark.parametrize("column, value, constraint", [
    ("delivery_address", "''", WORDS), ("delivery_address", "'   '", WORDS), ("delivery_address", "repeat('a', 501)", WORDS),
    ("destination_country", "'IN'", ABROAD), ("destination_country", "'ae'", ABROAD), ("destination_country", "'UAE'", ABROAD), ("destination_country", "''", ABROAD)])
def test_what_it_refuses(db, column, value, constraint):
    r = _psql(db, _set(column, value))
    assert r.returncode != 0 and constraint in r.stderr, r.stderr or "it was accepted"


def test_a_signed_in_session_still_writes_neither(db):
    for column in ("delivery_address", "destination_country"):
        assert _one(db, f"SELECT has_column_privilege('authenticated', 'public.client_sales_invoices', '{column}', 'UPDATE')") == "f"


def test_a_second_run_changes_nothing_and_the_rollback_puts_the_table_back(db):
    up = next(p for p in MIGRATIONS.glob("930_*.sql") if not p.name.endswith("_rollback.sql"))
    down = next(MIGRATIONS.glob("930_*_rollback.sql"))
    columns = "SELECT count(*) FROM information_schema.columns WHERE table_schema = 'public' AND table_name = 'client_sales_invoices'"
    before = int(_one(db, columns))
    _one(db, up.read_text(encoding="utf-8"))
    assert int(_one(db, columns)) == before
    _one(db, down.read_text(encoding="utf-8"))
    assert int(_one(db, columns)) == before - 2
    _one(db, up.read_text(encoding="utf-8"))
    assert int(_one(db, columns)) == before

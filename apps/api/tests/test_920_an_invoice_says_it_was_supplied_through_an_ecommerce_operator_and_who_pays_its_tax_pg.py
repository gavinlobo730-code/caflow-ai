"""Migration 920 on real Postgres: what a sales invoice may say of a supply through an e-commerce operator, and what the database refuses
(POST-B-094)."""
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
FIRM = "92000000-0000-0000-0000-000000000001"
CLIENT = "92000000-0000-0000-0000-0000000000c1"
CUSTOMER = "92000000-0000-0000-0000-0000000000a1"
INVOICE = "92000000-0000-0000-0000-0000000000e1"
GSTIN = "27AAACE1234F1Z5"
ONE_OF_THREE = "client_sales_invoices_ecommerce_supply_is_one_of_three"
NAMED = "client_sales_invoices_an_operator_is_named_by_its_gstin"


def _psql(dsn, sql):
    return subprocess.run(["psql", dsn, "-v", "ON_ERROR_STOP=1", "-X", "-tA", "-c", sql], capture_output=True, text=True)


def _one(dsn, sql) -> str:
    r = _psql(dsn, sql)
    assert r.returncode == 0, r.stderr
    return r.stdout.strip()


@pytest.fixture()
def db(pg_template):
    admin = _ADMIN.strip()
    name = f"c5_m920_{uuid.uuid4().hex[:12]}"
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


def _set(supply: str, gstin: str) -> str:
    return f"UPDATE client_sales_invoices SET ecommerce_supply = {supply}, ecommerce_gstin = {gstin} WHERE id = '{INVOICE}';"


def test_an_invoice_made_before_is_an_ordinary_supply(db):
    assert _one(db, "SELECT num_nonnulls(ecommerce_supply, ecommerce_gstin) FROM client_sales_invoices") == "0"


@pytest.mark.parametrize("supply, gstin", [
    ("'operator_collects_tcs'", f"'{GSTIN}'"),
    ("'operator_pays_tax'", f"'{GSTIN}'"),
    ("'client_is_operator'", f"'{GSTIN}'"),
    ("'client_is_operator'", "NULL"),
    ("NULL", "NULL"),
])
def test_what_it_may_say(db, supply, gstin):
    _one(db, _set(supply, gstin))


@pytest.mark.parametrize("supply, gstin, constraint", [
    ("'operator'", f"'{GSTIN}'", ONE_OF_THREE),
    ("''", f"'{GSTIN}'", ONE_OF_THREE),
    ("'operator_collects_tcs'", "NULL", NAMED),
    ("'operator_pays_tax'", "NULL", NAMED),
    ("'operator_pays_tax'", "''", NAMED),
    ("'operator_pays_tax'", "'27aaace1234f1z5'", NAMED),
    ("'client_is_operator'", "''", NAMED),
    ("NULL", f"'{GSTIN}'", NAMED),
])
def test_what_it_refuses(db, supply, gstin, constraint):
    r = _psql(db, _set(supply, gstin))
    assert r.returncode != 0 and constraint in r.stderr, r.stderr or "it was accepted"


def test_a_signed_in_session_still_writes_neither(db):
    for column in ("ecommerce_supply", "ecommerce_gstin"):
        assert _one(db, f"SELECT has_column_privilege('authenticated', 'public.client_sales_invoices', '{column}', 'UPDATE')") == "f"


def test_a_second_run_changes_nothing_and_the_rollback_puts_the_table_back(db):
    up = next(p for p in MIGRATIONS.glob("920_*.sql") if not p.name.endswith("_rollback.sql"))
    down = next(MIGRATIONS.glob("920_*_rollback.sql"))
    columns = "SELECT count(*) FROM information_schema.columns WHERE table_schema = 'public' AND table_name = 'client_sales_invoices'"
    before = int(_one(db, columns))
    _one(db, up.read_text(encoding="utf-8"))
    assert int(_one(db, columns)) == before
    _one(db, down.read_text(encoding="utf-8"))
    assert int(_one(db, columns)) == before - 2
    _one(db, up.read_text(encoding="utf-8"))
    assert int(_one(db, columns)) == before

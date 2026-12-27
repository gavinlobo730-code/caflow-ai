"""Migration 946 on real Postgres: a document brought in from other books keeps the id it had there, one a client (POST-B-175)."""
from __future__ import annotations

import os
import shutil
import subprocess
import uuid
from pathlib import Path

import pytest

ADMIN = os.environ.get("HARNESS_PG")
pytestmark = pytest.mark.skipif(not ADMIN or shutil.which("psql") is None, reason="requires HARNESS_PG + psql")
MIGRATIONS = Path(__file__).resolve().parents[1] / "migrations"
ROLLBACK = MIGRATIONS / "946_this_years_tally_sales_and_purchases_are_invoices_and_bills_rollback.sql"
FIRM, ONE, OTHER, VENDOR, VENDOR_2, CUSTOMER, JOB, PERSON = (f"94600000-0000-0000-0000-00000000000{n}" for n in range(1, 9))


def _run(dsn: str, sql: str) -> subprocess.CompletedProcess:
    return subprocess.run(["psql", dsn, "-v", "ON_ERROR_STOP=1", "-Atq", "-c", sql], capture_output=True, text=True)


def _bill(client: str, vendor: str, number: str, key: str | None) -> str:
    return (f"INSERT INTO purchase_bills (firm_id, client_id, vendor_id, bill_no, bill_date, taxable_amount_paise, total_paise, net_payable_paise, source_key) VALUES "
            f"('{FIRM}', '{client}', '{vendor}', '{number}', '2026-06-10', 100, 100, 100, {'NULL' if key is None else repr(key)});")


def _invoice(number: str, key: str | None) -> str:
    return (f"INSERT INTO client_sales_invoices (firm_id, client_id, customer_id, invoice_no, invoice_date, taxable_amount_paise, total_paise, source_key) VALUES "
            f"('{FIRM}', '{ONE}', '{CUSTOMER}', '{number}', '2026-06-10', 100, 100, {'NULL' if key is None else repr(key)});")


@pytest.fixture()
def db(pg_template):
    name = f"m946_{uuid.uuid4().hex[:10]}"
    made = _run(f"{ADMIN} dbname=postgres", f'CREATE DATABASE "{name}" TEMPLATE "{pg_template.name}"')
    assert made.returncode == 0, made.stderr
    dsn = f"{ADMIN} dbname={name}"
    seeded = _run(dsn, f"""
        INSERT INTO firms (id, name, email) VALUES ('{FIRM}', 'Firm', 'f946@t.in');
        INSERT INTO clients (id, firm_id, client_name, entity_type) VALUES ('{ONE}', '{FIRM}', 'C', 'Proprietorship'), ('{OTHER}', '{FIRM}', 'D', 'Proprietorship');
        INSERT INTO vendors (id, firm_id, client_id, name) VALUES ('{VENDOR}', '{FIRM}', '{ONE}', 'V'), ('{VENDOR_2}', '{FIRM}', '{OTHER}', 'V');
        INSERT INTO customers (id, firm_id, client_id, name) VALUES ('{CUSTOMER}', '{FIRM}', '{ONE}', 'K');
        INSERT INTO auth.users (id) VALUES ('{PERSON}');
        INSERT INTO users (id, firm_id, auth_user_id, full_name, email, role) VALUES ('{PERSON}', '{FIRM}', '{PERSON}', 'P', 'p946@t.in', 'Partner');
        INSERT INTO tally_migration_jobs (id, firm_id, client_id, name, target_financial_year, source_file_name, created_by)
        VALUES ('{JOB}', '{FIRM}', '{ONE}', 'J', '2026-27', 'f', '{PERSON}');""")
    assert seeded.returncode == 0, seeded.stderr
    yield dsn
    _run(f"{ADMIN} dbname=postgres", f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)')


def test_one_voucher_is_one_bill_and_one_invoice_a_client(db):
    assert _run(db, _bill(ONE, VENDOR, "1", "co-1") + _invoice("1", "co-9")).returncode == 0
    assert "purchase_bills_source_key_once" in _run(db, _bill(ONE, VENDOR, "2", "co-1")).stderr
    assert "client_sales_invoices_source_key_once" in _run(db, _invoice("2", "co-9")).stderr
    # Another client may hold a copy of the same company, and one made here has no key at all.
    assert _run(db, _bill(OTHER, VENDOR_2, "1", "co-1") + _bill(ONE, VENDOR, "3", None) + _bill(ONE, VENDOR, "4", None)
                + _invoice("3", None) + _invoice("4", None)).returncode == 0


def test_an_import_holds_the_two_kinds_and_what_its_file_said_of_the_tax_ledgers(db):
    for kind in ("sales_invoice", "purchase_bill"):
        said = _run(db, f"INSERT INTO tally_migration_items (firm_id, job_id, item_type, tally_id, tally_data) VALUES ('{FIRM}', '{JOB}', '{kind}', 'x', '{{}}')")
        assert said.returncode == 0, said.stderr
    assert _run(db, f"UPDATE tally_migration_jobs SET tax_ledgers = '{{\"cgst\": \"cgst_paise\"}}' WHERE id = '{JOB}'").returncode == 0


def test_the_rollback_refuses_while_one_is_there_and_then_puts_the_tables_back(db):
    assert _run(db, _bill(ONE, VENDOR, "1", "co-1")).returncode == 0
    sql = ROLLBACK.read_text(encoding="utf-8")
    assert "not rolled back while they are there" in _run(db, sql).stderr
    assert _run(db, "DELETE FROM purchase_bills").returncode == 0
    assert _run(db, sql).returncode == 0
    assert _run(db, "SELECT count(*) FROM information_schema.columns WHERE column_name = 'source_key' AND table_name IN ('purchase_bills', 'client_sales_invoices')"
                ).stdout.strip() == "0"

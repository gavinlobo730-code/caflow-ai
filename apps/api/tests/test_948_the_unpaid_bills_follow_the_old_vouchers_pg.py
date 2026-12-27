"""Migration 948 on real Postgres: what the old vouchers moved for each party, and what a carried-over bill was on the opening day (POST-A-946)."""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import uuid
from pathlib import Path

import pytest

ADMIN = os.environ.get("HARNESS_PG")
pytestmark = pytest.mark.skipif(not ADMIN or shutil.which("psql") is None, reason="requires HARNESS_PG + psql")
ROLLBACK = (Path(__file__).resolve().parents[1] / "migrations"
            / "948_an_opening_bill_keeps_what_was_unpaid_when_the_old_books_paid_some_of_it_rollback.sql")
FIRM, CLIENT, OTHER, VENDOR, CUSTOMER, VENDOR_2 = (f"94800000-0000-0000-0000-00000000000{n}" for n in range(1, 7))


def _run(dsn: str, sql: str) -> subprocess.CompletedProcess:
    return subprocess.run(["psql", dsn, "-v", "ON_ERROR_STOP=1", "-Atq", "-c", sql], capture_output=True, text=True)


def _voucher(n: int, *, client: str = CLIENT, customer: str | None = None, vendor: str | None = None, debit: int = 0, credit: int = 0) -> str:
    entry, voucher = f"94800000-0000-0000-0001-{n:012d}", f"94800000-0000-0000-0002-{n:012d}"
    who = f"'{customer}', NULL" if customer else f"NULL, '{vendor}'"
    return f"""
        INSERT INTO journal_entries (id, firm_id, client_id, entry_date, reference_no, narration, entry_type, source_type)
        VALUES ('{entry}', '{FIRM}', '{client}', '2025-05-10', 'V{n}', 'n', 'Journal', 'carried_over_voucher');
        INSERT INTO carried_over_vouchers (id, firm_id, client_id, source_key, voucher_type, base_type, voucher_date, journal_entry_id, total_paise, fingerprint)
        VALUES ('{voucher}', '{FIRM}', '{client}', 'k{n}', 'Journal', 'Journal', '2025-05-10', '{entry}', {debit or credit}, 'f');
        INSERT INTO carried_over_voucher_parties (firm_id, client_id, voucher_id, line_order, customer_id, vendor_id, voucher_date, debit_paise, credit_paise)
        VALUES ('{FIRM}', '{client}', '{voucher}', 0, {who}, '2025-05-10', {debit}, {credit});"""


@pytest.fixture()
def db(pg_template):
    name = f"m948_{uuid.uuid4().hex[:10]}"
    made = _run(f"{ADMIN} dbname=postgres", f'CREATE DATABASE "{name}" TEMPLATE "{pg_template.name}"')
    assert made.returncode == 0, made.stderr
    dsn = f"{ADMIN} dbname={name}"
    seeded = _run(dsn, f"""
        INSERT INTO firms (id, name, email) VALUES ('{FIRM}', 'Firm', 'f948@t.in');
        INSERT INTO clients (id, firm_id, client_name, entity_type) VALUES ('{CLIENT}', '{FIRM}', 'C', 'Proprietorship'), ('{OTHER}', '{FIRM}', 'D', 'Proprietorship');
        INSERT INTO vendors (id, firm_id, client_id, name) VALUES ('{VENDOR}', '{FIRM}', '{CLIENT}', 'V'), ('{VENDOR_2}', '{FIRM}', '{OTHER}', 'V');
        INSERT INTO customers (id, firm_id, client_id, name) VALUES ('{CUSTOMER}', '{FIRM}', '{CLIENT}', 'K');""")
    assert seeded.returncode == 0, seeded.stderr
    yield dsn
    _run(f"{ADMIN} dbname=postgres", f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)')


def test_what_the_old_vouchers_moved_is_added_up_for_each_party_of_the_client(db):
    ask = f"SELECT public.carried_over_moved('{FIRM}', '{CLIENT}')"
    assert json.loads(_run(db, ask).stdout) == {"customer": {}, "vendor": {}}
    made = _run(db, _voucher(1, customer=CUSTOMER, debit=900) + _voucher(2, customer=CUSTOMER, credit=250) + _voucher(3, vendor=VENDOR, credit=70)
                + _voucher(4, client=OTHER, vendor=VENDOR_2, credit=11))
    assert made.returncode == 0, made.stderr
    assert json.loads(_run(db, ask).stdout) == {"customer": {CUSTOMER: 650}, "vendor": {VENDOR: 70}}


def test_only_the_server_may_ask_it(db):
    said = _run(db, "SELECT string_agg(r, ',' ORDER BY r) FROM unnest(ARRAY['anon', 'authenticated', 'service_role']) r "
                    "WHERE has_function_privilege(r, 'public.carried_over_moved(uuid, uuid)', 'EXECUTE')")
    assert said.stdout.strip() == "service_role"


def test_only_a_carried_over_bill_has_an_opening_day_figure_and_what_is_unpaid_follows_the_change(db):
    bill = (f"INSERT INTO purchase_bills (firm_id, client_id, vendor_id, bill_no, bill_date, taxable_amount_paise, total_paise, net_payable_paise, is_opening, opening_day_paise) "
            f"VALUES ('{FIRM}', '{CLIENT}', '{VENDOR}', 'B1', '2025-03-10', 0, 500, 500, %s, %s) RETURNING id")
    invoice = (f"INSERT INTO client_sales_invoices (firm_id, client_id, customer_id, invoice_no, invoice_date, taxable_amount_paise, total_paise, is_opening, opening_day_paise) "
               f"VALUES ('{FIRM}', '{CLIENT}', '{CUSTOMER}', 'S1', '2025-03-10', 0, 500, %s, %s) RETURNING id")
    for sql in (bill, invoice):
        assert "opening_day_check" in _run(db, sql % ("false", "500")).stderr
        assert "opening_day_check" in _run(db, sql % ("true", "-1")).stderr
        made = _run(db, sql % ("true", "NULL"))
        assert made.returncode == 0, made.stderr
    for table, more in (("purchase_bills", ", net_payable_paise = 200"), ("client_sales_invoices", "")):
        moved = _run(db, f"SET ROLE service_role; UPDATE {table} SET total_paise = 200{more}, opening_day_paise = 500 WHERE is_opening RETURNING outstanding_paise")
        assert moved.stdout.strip() == "200", moved.stderr
    assert "brought up to the old vouchers" in _run(db, ROLLBACK.read_text(encoding="utf-8")).stderr
    assert _run(db, "UPDATE purchase_bills SET opening_day_paise = NULL; UPDATE client_sales_invoices SET opening_day_paise = NULL").returncode == 0
    back = _run(db, ROLLBACK.read_text(encoding="utf-8"))
    assert back.returncode == 0, back.stderr
    assert _run(db, "SELECT count(*) FROM information_schema.columns WHERE column_name = 'opening_day_paise'").stdout.strip() == "0"

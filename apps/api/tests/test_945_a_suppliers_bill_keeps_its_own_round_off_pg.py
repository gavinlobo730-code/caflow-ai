"""Migration 945 on real Postgres: a supplier's bill keeps its round-off, under a rupee, and what is still owed follows it (POST-A-948)."""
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
ROLLBACK = MIGRATIONS / "945_a_suppliers_bill_keeps_its_own_round_off_rollback.sql"
FIRM, CLIENT, VENDOR, BILL = (f"94500000-0000-0000-0000-00000000000{n}" for n in range(1, 5))


def _run(dsn: str, sql: str) -> subprocess.CompletedProcess:
    return subprocess.run(["psql", dsn, "-v", "ON_ERROR_STOP=1", "-Atq", "-c", sql], capture_output=True, text=True)


@pytest.fixture()
def db(pg_template):
    name = f"m945_{uuid.uuid4().hex[:10]}"
    made = _run(f"{ADMIN} dbname=postgres", f'CREATE DATABASE "{name}" TEMPLATE "{pg_template.name}"')
    assert made.returncode == 0, made.stderr
    dsn = f"{ADMIN} dbname={name}"
    seeded = _run(dsn, f"""
        INSERT INTO firms (id, name, email) VALUES ('{FIRM}', 'Firm', 'f945@t.in');
        INSERT INTO clients (id, firm_id, client_name, entity_type) VALUES ('{CLIENT}', '{FIRM}', 'C', 'Proprietorship');
        INSERT INTO vendors (id, firm_id, client_id, name) VALUES ('{VENDOR}', '{FIRM}', '{CLIENT}', 'V');
        INSERT INTO purchase_bills (id, firm_id, client_id, vendor_id, bill_no, bill_date, taxable_amount_paise, cgst_paise, sgst_paise, total_gst_paise,
                                    round_off_paise, total_paise, net_payable_paise, status)
        VALUES ('{BILL}', '{FIRM}', '{CLIENT}', '{VENDOR}', 'B/1', '2026-06-10', 100100, 2503, 2503, 5006, -6, 105100, 105100, 'received');""")
    assert seeded.returncode == 0, seeded.stderr
    yield dsn
    _run(f"{ADMIN} dbname=postgres", f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)')


def test_what_is_owed_is_the_total_on_the_paper(db):
    assert _run(db, f"SELECT outstanding_paise, round_off_paise, tax_as_printed FROM purchase_bills WHERE id = '{BILL}'").stdout.strip() == "105100|-6|f"


@pytest.mark.parametrize("paise,ok", [(99, True), (-99, True), (100, False), (-100, False)])
def test_a_rupee_or_more_is_no_round_off(db, paise, ok):
    said = _run(db, f"UPDATE purchase_bills SET round_off_paise = {paise} WHERE id = '{BILL}'")
    assert (said.returncode == 0) is ok
    assert ok or "purchase_bills_round_off_is_under_a_rupee" in said.stderr


def test_the_rollback_refuses_while_a_bill_holds_one_and_then_takes_the_columns_away(db):
    sql = ROLLBACK.read_text(encoding="utf-8")
    assert "not rolled back while they do" in _run(db, sql).stderr
    assert _run(db, f"DELETE FROM purchase_bills WHERE id = '{BILL}'").returncode == 0
    assert _run(db, sql).returncode == 0
    assert _run(db, "SELECT count(*) FROM information_schema.columns WHERE table_name = 'purchase_bills' AND column_name IN "
                    "('round_off_paise', 'tax_as_printed')").stdout.strip() == "0"

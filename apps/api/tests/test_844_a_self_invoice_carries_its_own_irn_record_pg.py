"""Migration 844 on real PostgreSQL: an IRN record can name a self-invoice, with the supply type it was obtained under (POST-A-711).

WHAT IS PROVEN HERE
    * a record names a self-invoice (rcm_document_id) with its supply type, RCMDOM or RCMIMP, the two codes Notification
      05/2026-Central Tax item 67 adds to FORM GST INV-01; any other type is refused;
    * a record for a self-invoice must carry its type, and a sales invoice's record may not carry one;
    * a record names a sales invoice OR a self-invoice, never both;
    * a record that names no document (a self-invoice raised outside the product) may carry a type;
    * one live record per self-invoice, as migration 518 holds for a sales invoice: a cancelled one does not count;
    * the migration is idempotent and its rollback removes the columns, checks and index (the negative control).

Runs only when HARNESS_PG is set and psql is on PATH, like every *_pg test.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import uuid
from pathlib import Path

import pytest

API_ROOT = Path(__file__).resolve().parents[1]
MIGRATIONS = API_ROOT / "migrations"
_ADMIN = os.environ.get("HARNESS_PG")

pytestmark = pytest.mark.skipif(
    not _ADMIN or shutil.which("psql") is None,
    reason="needs HARNESS_PG and psql on PATH",
)

FIRM = "84400000-0000-0000-0000-0000000000f1"
CLIENT = "84400000-0000-0000-0000-0000000000c1"
CUSTOMER = "84400000-0000-0000-0000-0000000000d2"
VENDOR = "84400000-0000-0000-0000-0000000000e1"
BILL = "84400000-0000-0000-0000-0000000000b1"
SELF_INVOICE = "84400000-0000-0000-0000-0000000000a1"
SALES_INVOICE = "84400000-0000-0000-0000-0000000000a2"
USER_ID = "84400000-0000-0000-0000-00000000b001"
USER_AUTH = "84400000-0000-0000-0000-00000000a001"


def _file(rollback: bool) -> Path:
    return next(p for p in sorted(MIGRATIONS.glob("844_*.sql")) if ("rollback" in p.name) == rollback)


def _psql(dsn: str, sql: str, tuples: bool = False) -> subprocess.CompletedProcess:
    args = ["psql", dsn, "-X", "-q", "-v", "ON_ERROR_STOP=1"] + (["-tA"] if tuples else [])
    return subprocess.run(args + ["-c", sql], capture_output=True, text=True)


def _run_file(dsn: str, path: Path) -> subprocess.CompletedProcess:
    return subprocess.run(["psql", dsn, "-X", "-q", "-v", "ON_ERROR_STOP=1", "-f", str(path)], capture_output=True, text=True)


@pytest.fixture()
def db(pg_template):
    admin = _ADMIN.strip()
    name = f"m844_{uuid.uuid4().hex[:12]}"
    admin_dsn = f"{admin} dbname=postgres"
    if _psql(admin_dsn, f'CREATE DATABASE "{name}" TEMPLATE "{pg_template.name}";').returncode != 0:
        pytest.skip("could not create throwaway db")
    dsn = f"{admin} dbname={name}"
    try:
        assert _file(False).name not in pg_template.failed, "migration 844 did not apply, so everything below would pass vacuously"
        seed = _psql(dsn, f"""
            INSERT INTO auth.users (id, email) VALUES ('{USER_AUTH}', 'p844@t.in');
            INSERT INTO firms (id, name, email) VALUES ('{FIRM}', 'F844', 'f844@t.in');
            INSERT INTO users (id, firm_id, auth_user_id, email, full_name, role, is_active)
              VALUES ('{USER_ID}', '{FIRM}', '{USER_AUTH}', 'p844@t.in', 'Partner', 'Partner', true);
            INSERT INTO clients (id, firm_id, client_name, entity_type, pan)
              VALUES ('{CLIENT}', '{FIRM}', 'C844', 'Private Limited', 'AAACA1234A');
            INSERT INTO vendors (id, firm_id, client_id, name) VALUES ('{VENDOR}', '{FIRM}', '{CLIENT}', 'Ramesh Transport');
            INSERT INTO purchase_bills (id, firm_id, client_id, vendor_id, bill_date)
              VALUES ('{BILL}', '{FIRM}', '{CLIENT}', '{VENDOR}', DATE '2027-01-05');
            INSERT INTO rcm_documents (id, firm_id, client_id, vendor_id, kind, purchase_bill_id, document_no, document_date)
              VALUES ('{SELF_INVOICE}', '{FIRM}', '{CLIENT}', '{VENDOR}', 'self_invoice', '{BILL}', 'RCM-SI/2026-27/001', DATE '2027-01-05');
            INSERT INTO customers (id, firm_id, client_id, name) VALUES ('{CUSTOMER}', '{FIRM}', '{CLIENT}', 'Acme');
            INSERT INTO client_sales_invoices (id, firm_id, client_id, customer_id, invoice_no, invoice_date, due_date, total_paise, status)
              VALUES ('{SALES_INVOICE}', '{FIRM}', '{CLIENT}', '{CUSTOMER}', 'INV-1', '2027-01-05', '2027-02-04', 118000, 'issued');
        """)
        assert seed.returncode == 0, seed.stderr
        yield dsn
    finally:
        _psql(admin_dsn, f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE);')


def _record(dsn: str, *, rcm: str | None = None, sales: str | None = None, kind: str | None = None,
            status: str = "draft") -> subprocess.CompletedProcess:
    q = lambda v: f"'{v}'" if v else "NULL"  # noqa: E731
    return _psql(dsn, f"""
        INSERT INTO einvoice_records (firm_id, client_id, sales_invoice_id, rcm_document_id, irp_supply_type,
                                      invoice_number, invoice_date, status, created_by)
        VALUES ('{FIRM}', '{CLIENT}', {q(sales)}, {q(rcm)}, {q(kind)}, 'RCM-SI/2026-27/001', '2027-01-05', '{status}', '{USER_ID}');
    """)


def _ok(r: subprocess.CompletedProcess) -> None:
    assert r.returncode == 0, r.stderr


def _refused(r: subprocess.CompletedProcess, by: str) -> None:
    assert r.returncode != 0, "the insert was accepted"
    assert by in r.stderr, r.stderr


@pytest.mark.parametrize("kind", ["RCMDOM", "RCMIMP"])
def test_a_self_invoice_record_carries_one_of_the_two_types(db, kind):
    _ok(_record(db, rcm=SELF_INVOICE, kind=kind))


def test_any_other_type_is_refused(db):
    _refused(_record(db, rcm=SELF_INVOICE, kind="B2B"), "einvoice_records_irp_supply_type_check")


def test_a_self_invoice_record_without_its_type_is_refused(db):
    _refused(_record(db, rcm=SELF_INVOICE), "einvoice_records_self_invoice_type_matches")


def test_a_sales_invoice_record_may_not_carry_a_self_invoice_type(db):
    _refused(_record(db, sales=SALES_INVOICE, kind="RCMDOM"), "einvoice_records_self_invoice_type_matches")
    _ok(_record(db, sales=SALES_INVOICE))


def test_a_record_names_one_document(db):
    _refused(_record(db, rcm=SELF_INVOICE, sales=SALES_INVOICE, kind="RCMDOM"), "einvoice_records_names_one_document")


def test_a_record_for_a_self_invoice_raised_elsewhere_may_carry_a_type(db):
    _ok(_record(db, kind="RCMIMP"))


def test_one_live_record_per_self_invoice_and_a_cancelled_one_does_not_count(db):
    _ok(_record(db, rcm=SELF_INVOICE, kind="RCMDOM", status="cancelled"))
    _ok(_record(db, rcm=SELF_INVOICE, kind="RCMDOM"))
    _refused(_record(db, rcm=SELF_INVOICE, kind="RCMDOM", status="generated"), "uq_einvoice_records_one_live_per_self_invoice")


def test_the_migration_runs_twice_and_its_rollback_removes_everything(db):
    again = _run_file(db, _file(False))
    assert again.returncode == 0, again.stderr
    back = _run_file(db, _file(True))
    assert back.returncode == 0, back.stderr
    cols = _psql(db, "SELECT count(*) FROM information_schema.columns WHERE table_name = 'einvoice_records' "
                     "AND column_name IN ('rcm_document_id', 'irp_supply_type');", tuples=True)
    assert cols.stdout.strip() == "0"
    idx = _psql(db, "SELECT count(*) FROM pg_indexes WHERE indexname = 'uq_einvoice_records_one_live_per_self_invoice';", tuples=True)
    assert idx.stdout.strip() == "0"
    # The negative control: with the rollback applied the old shape stands, and a sales invoice record is still accepted.
    _ok(_psql(db, f"""INSERT INTO einvoice_records (firm_id, client_id, sales_invoice_id, invoice_number, invoice_date, status, created_by)
                      VALUES ('{FIRM}', '{CLIENT}', '{SALES_INVOICE}', 'INV-1', '2027-01-05', 'draft', '{USER_ID}');"""))

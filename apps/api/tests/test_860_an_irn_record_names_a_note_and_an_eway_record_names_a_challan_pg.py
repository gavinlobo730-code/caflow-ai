"""Migration 860 on real PostgreSQL: an IRN record can name a credit or debit note (POST-A-067) and an e-way bill record a delivery
challan (POST-A-439).

WHAT IS PROVEN HERE
    * a record names one document at most, across the four an IRN record can name and the two an e-way record can;
    * a self-invoice's supply type stays off a note's record;
    * one live IRN record per note, a cancelled one not counting; several e-way records may name one challan;
    * the migration runs twice, and its rollback puts migration 844's checks back (the negative control).

Runs only when HARNESS_PG is set and psql is on PATH, like every *_pg test.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import uuid
from pathlib import Path

import pytest

MIGRATIONS = Path(__file__).resolve().parents[1] / "migrations"
_ADMIN = os.environ.get("HARNESS_PG")

pytestmark = pytest.mark.skipif(not _ADMIN or shutil.which("psql") is None, reason="needs HARNESS_PG and psql on PATH")

P = "86000000-0000-0000-0000-0000000000"
FIRM, CLIENT, CUSTOMER, INVOICE = f"{P}f1", f"{P}c1", f"{P}d2", f"{P}a2"
CREDIT, DEBIT, CHALLAN, USER_ID, USER_AUTH = f"{P}a3", f"{P}a4", f"{P}a5", f"{P}b1", f"{P}b2"


def _file(rollback: bool) -> Path:
    return next(p for p in sorted(MIGRATIONS.glob("860_*.sql")) if ("rollback" in p.name) == rollback)


def _psql(dsn: str, sql: str, tuples: bool = False) -> subprocess.CompletedProcess:
    args = ["psql", dsn, "-X", "-q", "-v", "ON_ERROR_STOP=1"] + (["-tA"] if tuples else [])
    return subprocess.run(args + ["-c", sql], capture_output=True, text=True)


def _run_file(dsn: str, path: Path) -> subprocess.CompletedProcess:
    return subprocess.run(["psql", dsn, "-X", "-q", "-v", "ON_ERROR_STOP=1", "-f", str(path)], capture_output=True, text=True)


@pytest.fixture()
def db(pg_template):
    admin = _ADMIN.strip()
    name = f"m860_{uuid.uuid4().hex[:12]}"
    if _psql(f"{admin} dbname=postgres", f'CREATE DATABASE "{name}" TEMPLATE "{pg_template.name}";').returncode != 0:
        pytest.skip("could not create throwaway db")
    dsn = f"{admin} dbname={name}"
    try:
        assert _file(False).name not in pg_template.failed, "migration 860 did not apply, so everything below would pass vacuously"
        seed = _psql(dsn, f"""
            INSERT INTO auth.users (id, email) VALUES ('{USER_AUTH}', 'p860@t.in');
            INSERT INTO firms (id, name, email) VALUES ('{FIRM}', 'F860', 'f860@t.in');
            INSERT INTO users (id, firm_id, auth_user_id, email, full_name, role, is_active)
              VALUES ('{USER_ID}', '{FIRM}', '{USER_AUTH}', 'p860@t.in', 'Partner', 'Partner', true);
            INSERT INTO clients (id, firm_id, client_name, entity_type, pan) VALUES ('{CLIENT}', '{FIRM}', 'C860', 'Private Limited', 'AAACA1234A');
            INSERT INTO customers (id, firm_id, client_id, name) VALUES ('{CUSTOMER}', '{FIRM}', '{CLIENT}', 'Acme');
            INSERT INTO client_sales_invoices (id, firm_id, client_id, customer_id, invoice_no, invoice_date, due_date, total_paise, status)
              VALUES ('{INVOICE}', '{FIRM}', '{CLIENT}', '{CUSTOMER}', 'INV-1', '2026-10-05', '2026-11-04', 118000, 'issued');
            INSERT INTO credit_notes (id, firm_id, client_id, customer_id, credit_note_no, credit_note_date)
              VALUES ('{CREDIT}', '{FIRM}', '{CLIENT}', '{CUSTOMER}', 'CN-1', '2026-10-06');
            INSERT INTO sales_debit_notes (id, firm_id, client_id, customer_id, debit_note_no, debit_note_date)
              VALUES ('{DEBIT}', '{FIRM}', '{CLIENT}', '{CUSTOMER}', 'DN-1', '2026-10-06');
            INSERT INTO delivery_challans (id, firm_id, client_id, customer_id, document_no, document_date, reason)
              VALUES ('{CHALLAN}', '{FIRM}', '{CLIENT}', '{CUSTOMER}', 'DC-1', '2026-10-06', 'job_work');
        """)
        assert seed.returncode == 0, seed.stderr
        yield dsn
    finally:
        _psql(f"{admin} dbname=postgres", f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE);')


def _irn(dsn: str, status: str = "draft", **named) -> subprocess.CompletedProcess:
    cols, vals = "".join(f", {k}" for k in named), "".join(f", '{v}'" for v in named.values())
    return _psql(dsn, f"""INSERT INTO einvoice_records (firm_id, client_id, invoice_number, invoice_date, status, created_by{cols})
                          VALUES ('{FIRM}', '{CLIENT}', 'X-1', '2026-10-06', '{status}', '{USER_ID}'{vals});""")


def _eway(dsn: str, **named) -> subprocess.CompletedProcess:
    cols, vals = "".join(f", {k}" for k in named), "".join(f", '{v}'" for v in named.values())
    return _psql(dsn, f"""INSERT INTO eway_bill_records (firm_id, client_id, invoice_number, dispatch_from, ship_to, goods_description, taxable_value_paise, status, created_by{cols})
                          VALUES ('{FIRM}', '{CLIENT}', 'DC-1', '27', '24', 'Castings', 8000000, 'draft', '{USER_ID}'{vals});""")


def _ok(r: subprocess.CompletedProcess) -> None:
    assert r.returncode == 0, r.stderr


def _refused(r: subprocess.CompletedProcess, by: str) -> None:
    assert r.returncode != 0 and by in r.stderr, r.stderr or "the insert was accepted"


@pytest.mark.parametrize("column,note,index", [("sales_credit_note_id", CREDIT, "uq_einvoice_records_one_live_per_credit_note"),
                                               ("sales_debit_note_id", DEBIT, "uq_einvoice_records_one_live_per_debit_note")])
def test_a_note_has_one_live_record_and_a_cancelled_one_does_not_count(db, column, note, index):
    _ok(_irn(db, "cancelled", **{column: note}))
    _ok(_irn(db, **{column: note}))
    _refused(_irn(db, "generated", **{column: note}), index)
    _refused(_irn(db, irp_supply_type="RCMDOM", **{column: note}), "einvoice_records_self_invoice_type_matches")


def test_an_irn_record_names_one_document(db):
    for other in ({"sales_invoice_id": INVOICE}, {"sales_debit_note_id": DEBIT}):
        _refused(_irn(db, sales_credit_note_id=CREDIT, **other), "einvoice_records_names_one_document")
    _ok(_irn(db, sales_invoice_id=INVOICE))


def test_several_e_way_bills_may_name_one_challan_and_none_names_an_invoice_too(db):
    _ok(_eway(db, delivery_challan_id=CHALLAN))
    _ok(_eway(db, delivery_challan_id=CHALLAN))
    _refused(_eway(db, delivery_challan_id=CHALLAN, sales_invoice_id=INVOICE), "eway_bill_records_names_one_document")


def test_it_runs_twice_and_its_rollback_puts_the_earlier_checks_back(db):
    _ok(_run_file(db, _file(False)))
    _ok(_run_file(db, _file(True)))
    left = _psql(db, "SELECT count(*) FROM information_schema.columns WHERE table_schema = 'public' AND (table_name, column_name) IN "
                     "(('einvoice_records', 'sales_credit_note_id'), ('einvoice_records', 'sales_debit_note_id'), ('eway_bill_records', 'delivery_challan_id'));", tuples=True)
    assert left.stdout.strip() == "0"
    checks = _psql(db, "SELECT count(*) FROM pg_constraint WHERE conname IN ('einvoice_records_names_one_document', 'einvoice_records_self_invoice_type_matches');", tuples=True)
    assert checks.stdout.strip() == "2", "844's two checks are not back"
    _refused(_irn(db, sales_invoice_id=INVOICE, irp_supply_type="RCMDOM"), "einvoice_records_self_invoice_type_matches")

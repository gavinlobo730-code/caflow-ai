"""Migration 826: a receipt that settles an invoice short writes the rest off, books-only (POST-B-172).

THE RULES UNDER TEST, against a database built from every migration
    * the receipt function's body is migration 795's with exactly the two write-off columns added to the receipt's INSERT; it runs
      twice; its rollback restores 795's and drops the columns;
    * a receipt that writes off stores the amount and its kind, and settles the invoice in full (cash + write-off), with the journal
      the API built (Dr Bank, Dr Bad Debts, Cr Trade Receivables); a receipt naming neither stores 0 and none;
    * the table refuses a write-off with no kind, a kind with no write-off, an unknown kind and a negative amount;
    * every firm-level chart gains a Bad Debts, a Discount Allowed and a Discount Received ledger once, and a firm that has them keeps
      its own; a supplier payment records its discount and refuses a negative one;
    * the wrapper still guards the body and a signed-in session still cannot run it.

Runs only when HARNESS_PG is set + psql on PATH; skips in the mock-mode job.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import uuid
from pathlib import Path

import pytest

API_ROOT = Path(__file__).resolve().parents[1]
MIGRATIONS = API_ROOT / "migrations"
_S826 = "826_a_receipt_that_settles_an_invoice_short_writes_the_rest_off"
F826, R826 = MIGRATIONS / f"{_S826}.sql", MIGRATIONS / f"{_S826}_rollback.sql"
F795 = MIGRATIONS / "795_a_receipt_records_the_gst_registration_it_was_received_under.sql"
_ADMIN = os.environ.get("HARNESS_PG")

pytestmark = pytest.mark.skipif(not _ADMIN or shutil.which("psql") is None, reason="requires HARNESS_PG + psql")

FIRM, OTHER_FIRM, CLIENT, PAYER, INVOICE = (str(uuid.uuid4()) for _ in range(5))
BANK_ACC, AR_ACC, BAD_ACC = (str(uuid.uuid4()) for _ in range(3))
FUNCTION = "public.settle_receipt_atomic__unguarded(jsonb, jsonb, jsonb, jsonb)"


def _run(dsn: str, sql: str, *, scalar: bool = False) -> subprocess.CompletedProcess:
    args = ["psql", dsn, "-v", "ON_ERROR_STOP=1", "-X", "-q"] + (["-tA"] if scalar else []) + ["-c", sql]
    return subprocess.run(args, capture_output=True, text=True)


def _scalar(dsn: str, sql: str) -> str:
    r = _run(dsn, sql, scalar=True)
    assert r.returncode == 0, r.stderr
    return r.stdout.strip()


def _file(dsn: str, path: Path) -> subprocess.CompletedProcess:
    return subprocess.run(["psql", dsn, "-v", "ON_ERROR_STOP=1", "-X", "-q", "-f", str(path)], capture_output=True, text=True,
                          env={**os.environ, "PGOPTIONS": "-c client_min_messages=warning"})


def _body(dsn: str) -> str:
    return _scalar(dsn, f"SELECT prosrc FROM pg_proc WHERE oid = '{FUNCTION}'::regprocedure;")


def _receipt(number: str, *, cash: int, writeoff: int = 0, kind: str | None = None, invoice: bool = True) -> str:
    receipt = {"id": str(uuid.uuid4()), "firm_id": FIRM, "client_id": CLIENT, "customer_id": PAYER, "receipt_no": number,
               "receipt_date": "2026-04-05", "amount_paise": cash, "tds_paise": 0, "unallocated_paise": 0, "payment_mode": "bank"}
    if writeoff:
        receipt |= {"writeoff_paise": writeoff, "writeoff_kind": kind}
    entry = {"firm_id": FIRM, "client_id": CLIENT, "entry_date": "2026-04-05", "reference_no": number, "narration": "Receipt",
             "entry_type": "Receipt", "is_posted": True, "status": "posted", "source_type": "receipt", "source_id": receipt["id"]}
    lines = [{"account_id": BANK_ACC, "debit_paise": cash, "credit_paise": 0, "narration": "bank"}]
    if writeoff:
        lines.append({"account_id": BAD_ACC, "debit_paise": writeoff, "credit_paise": 0, "narration": "written off"})
    lines.append({"account_id": AR_ACC, "debit_paise": 0, "credit_paise": cash + writeoff, "narration": "ar"})
    allocations = [{"sales_invoice_id": INVOICE, "allocated_paise": cash + writeoff}] if invoice else []
    j = lambda x: json.dumps(x).replace("'", "''")          # noqa: E731
    return (f"SELECT public.settle_receipt_atomic('{j(receipt)}'::jsonb,'{j(entry)}'::jsonb,'{j(lines)}'::jsonb,"
            f"'{j(allocations)}'::jsonb)::text;")


@pytest.fixture()
def db(pg_template):
    admin = _ADMIN.strip()
    name = f"t826_{uuid.uuid4().hex[:12]}"
    admin_dsn = f"{admin} dbname=postgres"
    if _run(admin_dsn, f'CREATE DATABASE "{name}" TEMPLATE "{pg_template.name}";').returncode != 0:
        pytest.skip("could not create throwaway db")
    dsn = f"{admin} dbname={name}"
    try:
        assert f"{_S826}.sql" not in pg_template.failed, "migration 826 did not apply, so everything below would pass vacuously"
        r = _run(dsn, f"""
        INSERT INTO firms (id, name, email) VALUES ('{FIRM}','826 Firm','f826@test.in'), ('{OTHER_FIRM}','826 Other','o826@test.in');
        INSERT INTO clients (id, firm_id, client_name, entity_type, pan) VALUES ('{CLIENT}','{FIRM}','826 Client','Private Limited','AAPFU0939F');
        INSERT INTO customers (id, firm_id, client_id, name) VALUES ('{PAYER}','{FIRM}','{CLIENT}','Payer');
        INSERT INTO chart_of_accounts (id, firm_id, client_id, account_code, account_name, account_type) VALUES
          ('{BANK_ACC}','{FIRM}','{CLIENT}','BANK-1','Bank Account','Asset'), ('{AR_ACC}','{FIRM}','{CLIENT}','AR-1','Trade Receivables','Asset'),
          ('{BAD_ACC}','{FIRM}','{CLIENT}','BD-1','Bad Debts','Expense');
        INSERT INTO client_sales_invoices (id, firm_id, client_id, customer_id, invoice_no, invoice_date, total_paise, status)
          VALUES ('{INVOICE}','{FIRM}','{CLIENT}','{PAYER}','INV-1','2026-04-01',100000,'issued');""")
        assert r.returncode == 0, r.stderr
        yield dsn
    finally:
        _run(admin_dsn, f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE);')


def test_a_receipt_that_writes_off_the_rest_settles_the_invoice_in_full(db):
    assert _run(db, _receipt("R-1", cash=90000, writeoff=10000, kind="bad_debt")).returncode == 0
    assert _scalar(db, "SELECT writeoff_paise || '/' || writeoff_kind FROM receipts WHERE receipt_no = 'R-1'") == "10000/bad_debt"
    assert _scalar(db, f"SELECT paid_paise || '/' || status FROM client_sales_invoices WHERE id = '{INVOICE}'") == "100000/paid"
    assert _scalar(db, f"SELECT sum(debit_paise) FROM journal_lines WHERE account_id = '{BAD_ACC}'") == "10000"


def test_a_receipt_naming_no_write_off_stores_none(db):
    assert _run(db, _receipt("R-2", cash=40000)).returncode == 0
    assert _scalar(db, "SELECT writeoff_paise || '/' || COALESCE(writeoff_kind, '-') FROM receipts WHERE receipt_no = 'R-2'") == "0/-"


@pytest.mark.parametrize("cols, words", [
    ("writeoff_paise = 100", "receipts_writeoff_has_its_kind"),
    ("writeoff_kind = 'discount'", "receipts_writeoff_has_its_kind"),
    ("writeoff_paise = 100, writeoff_kind = 'gift'", "receipts_writeoff_kind_is_known"),
    ("writeoff_paise = -1, writeoff_kind = 'discount'", "receipts_writeoff_is_not_negative"),
])
def test_the_table_holds_a_write_off_to_its_kind(db, cols, words):
    assert _run(db, _receipt("R-3", cash=1000, invoice=False)).returncode == 0
    r = _run(db, f"UPDATE receipts SET {cols} WHERE receipt_no = 'R-3'")
    assert r.returncode != 0 and words in r.stderr, r.stderr


def test_every_firm_chart_gains_the_two_ledgers_once(db):
    _run(db, f"""INSERT INTO chart_of_accounts (firm_id, client_id, account_code, account_name, account_type) VALUES
                 ('{OTHER_FIRM}', NULL, '1001', 'Cash', 'Asset'), ('{OTHER_FIRM}', NULL, '5401', 'Office Rent', 'Expense');""")
    assert _file(db, F826).returncode == 0
    got = _scalar(db, f"""SELECT string_agg(account_code || ' ' || account_name || ' ' || account_subtype, ',' ORDER BY account_code)
                          FROM chart_of_accounts WHERE firm_id = '{OTHER_FIRM}' AND account_type = 'Expense'""")
    # 5401 is the firm's own Office Rent, so Bad Debts takes the next free code in its range; nothing the firm had is moved.
    assert got == "5402 Bad Debts Other Expense,5411 Discount Allowed Other Expense", got
    assert _scalar(db, f"""SELECT account_code || ' ' || account_type || ' ' || account_subtype FROM chart_of_accounts
                           WHERE firm_id = '{OTHER_FIRM}' AND account_name = 'Discount Received'""") == "4111 Revenue Other Income"
    assert _scalar(db, f"SELECT account_name FROM chart_of_accounts WHERE firm_id = '{OTHER_FIRM}' AND account_code = '5401'") == "Office Rent"
    assert _file(db, F826).returncode == 0
    assert _scalar(db, f"""SELECT count(*) FROM chart_of_accounts WHERE firm_id = '{OTHER_FIRM}'
                           AND account_name IN ('Bad Debts', 'Discount Allowed', 'Discount Received')""") == "3"
    # A firm with no firm-level chart gets nothing: it has no chart to complete.
    assert _scalar(db, f"SELECT count(*) FROM chart_of_accounts WHERE firm_id = '{FIRM}' AND client_id IS NULL") == "0"


def test_the_body_is_migration_795s_with_the_two_columns_added(db):
    # Migration 1006 restated the function (an invoice's notes are counted in its currency), so it is taken off first, and 1007 to 1009, which stand on it, before it.
    for later in (1009, 1008, 1007, 1006):
        assert _file(db, next(MIGRATIONS.glob(f"{later}_*_rollback.sql"))).returncode == 0
    with_826 = _body(db)
    assert _file(db, R826).returncode == 0
    rolled_back = _body(db)
    assert _scalar(db, "SELECT count(*) FROM information_schema.columns WHERE table_name = 'receipts' AND column_name LIKE 'writeoff%'") == "0"
    assert _file(db, F795).returncode == 0 and _body(db) == rolled_back, "the rollback does not hold the body migration 795 defines"
    stripped = with_826.replace("registration_gstin,  -- migration 795 (POST-B-091)\n    writeoff_paise, writeoff_kind   -- migration 826 (POST-B-172)\n  )",
                                "registration_gstin   -- migration 795 (POST-B-091)\n  )", 1)
    stripped = stripped.replace("NULLIF(btrim(p_receipt->>'registration_gstin'), ''),\n    COALESCE((p_receipt->>'writeoff_paise')::bigint, 0),\n"
                                "    NULLIF(btrim(p_receipt->>'writeoff_kind'), '')\n  )",
                                "NULLIF(btrim(p_receipt->>'registration_gstin'), '')\n  )", 1)
    assert stripped == rolled_back, "826 changed something other than the two columns"
    assert _file(db, F826).returncode == 0 and _body(db) == with_826
    assert _file(db, F826).returncode == 0 and _body(db) == with_826, "running 826 twice changed the function"


def test_the_function_keeps_who_may_run_it(db):
    assert _scalar(db, f"SELECT has_function_privilege('authenticated', '{FUNCTION}', 'EXECUTE')") == "f"
    assert _scalar(db, f"SELECT prosecdef FROM pg_proc WHERE oid = '{FUNCTION}'::regprocedure") == "t"


def test_a_supplier_payment_records_its_discount_and_refuses_a_negative_one(db):
    assert _scalar(db, "SELECT column_default FROM information_schema.columns WHERE table_name = 'purchase_payments' AND column_name = 'discount_paise'") == "0"
    r = _run(db, f"""INSERT INTO vendors (id, firm_id, client_id, name) VALUES ('{PAYER}', '{FIRM}', '{CLIENT}', 'Supplier');
                    INSERT INTO purchase_payments (firm_id, client_id, vendor_id, payment_no, payment_date, amount_paise, discount_paise)
                    VALUES ('{FIRM}', '{CLIENT}', '{PAYER}', 'VP-1', '2026-04-05', 97000, -1);""")
    assert r.returncode != 0 and "purchase_payments_discount_is_not_negative" in r.stderr, r.stderr

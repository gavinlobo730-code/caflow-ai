"""Migration 985 on real PostgreSQL: what had arrived by a day and was not billed by it (POST-B-210).

WHAT IS PROVEN HERE: the function counts what was kept (not what was rejected, not a cancelled receipt), takes off what bills in the books by that day bill (not a draft,
not a cancelled bill, not one dated after), asks one client only, and lists a delivery nobody ordered until its bill is named; a bill line cannot name another client's
order line; one run of a day has one number; every firm has the two ledgers and the owed one is marked as holding unbilled dues; a ledger of another client is refused; an
undone Tally import is told an accrual names the account; a signed-in session reaches no table and no function; the migration runs twice and rolls back.

Runs only when HARNESS_PG is set and psql is on PATH, like every *_pg test.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import uuid
from pathlib import Path

import pytest
from tests._tables_before_879 import put_the_nine_empty_tables_back

MIGRATIONS = Path(__file__).resolve().parents[1] / "migrations"
_ADMIN = os.environ.get("HARNESS_PG")

pytestmark = pytest.mark.skipif(not _ADMIN or shutil.which("psql") is None, reason="needs HARNESS_PG and psql on PATH")


def _i(tail: str) -> str:
    return f"98500000-0000-0000-0000-0000000000{tail}"


FIRM, CLIENT, SECOND, VENDOR, THEIRS = _i("f1"), _i("c1"), _i("c2"), _i("a1"), _i("a2")
ORDER, LINE, THEIR_ORDER, THEIR_LINE = _i("d1"), _i("d2"), _i("d3"), _i("d4")
BILLS = {n: _i(f"b{i}") for i, n in enumerate(("in_time", "draft", "cancelled", "later", "theirs"), 1)}
LEDGER, THEIR_LEDGER = _i("e1"), _i("e2")


def _file(rollback: bool) -> Path:
    return next(p for p in sorted(MIGRATIONS.glob("985_*.sql")) if ("rollback" in p.name) == rollback)


def _psql(dsn: str, sql: str) -> subprocess.CompletedProcess:
    return subprocess.run(["psql", dsn, "-X", "-q", "-tA", "-v", "ON_ERROR_STOP=1", "-f", "-"], input=sql, capture_output=True, text=True)


def _run(dsn: str, rollback: bool) -> subprocess.CompletedProcess:
    put_the_nine_empty_tables_back(dsn)             # this migration was written while they stood (1013 drops them)
    return subprocess.run(["psql", dsn, "-X", "-q", "-v", "ON_ERROR_STOP=1", "-f", str(_file(rollback))], capture_output=True, text=True)


def _one(dsn: str, sql: str) -> str:
    r = _psql(dsn, sql)
    assert r.returncode == 0, r.stderr
    return r.stdout.strip()


@pytest.fixture()
def db(pg_template):
    admin = _ADMIN.strip()
    name, admin_dsn = f"m985_{uuid.uuid4().hex[:12]}", f"{admin} dbname=postgres"
    if _psql(admin_dsn, f'CREATE DATABASE "{name}" TEMPLATE "{pg_template.name}";').returncode != 0:
        pytest.skip("could not create throwaway db")
    dsn = f"{admin} dbname={name}"
    try:
        assert _file(False).name not in pg_template.failed, "migration 985 did not apply, so everything below would pass vacuously"
        bills = ", ".join(f"('{BILLS[n]}', '{FIRM}', '{c}', '{v}', '{n}', '{day}', '{status}')" for n, c, v, day, status in (
            ("in_time", CLIENT, VENDOR, "2026-03-31", "received"), ("draft", CLIENT, VENDOR, "2026-03-30", "draft"), ("cancelled", CLIENT, VENDOR, "2026-03-30", "cancelled"),
            ("later", CLIENT, VENDOR, "2026-04-02", "received"), ("theirs", SECOND, THEIRS, "2026-03-31", "received")))
        _one(dsn, f"""
            INSERT INTO firms (id, name, email) VALUES ('{FIRM}', 'F985', 'f985@t.in');
            INSERT INTO clients (id, firm_id, client_name, entity_type, pan) VALUES ('{CLIENT}', '{FIRM}', 'C985', 'Private Limited', 'AAACA1234A'),
                ('{SECOND}', '{FIRM}', 'D985', 'Private Limited', 'AAACA1234B');
            INSERT INTO vendors (id, firm_id, client_id, name) VALUES ('{VENDOR}', '{FIRM}', '{CLIENT}', 'Sahyadri Steels'), ('{THEIRS}', '{FIRM}', '{SECOND}', 'Deccan Works');
            INSERT INTO chart_of_accounts (id, firm_id, client_id, account_code, account_name, account_type) VALUES
                ('{LEDGER}', '{FIRM}', '{CLIENT}', '9851', 'Repairs', 'Expense'), ('{THEIR_LEDGER}', '{FIRM}', '{SECOND}', '9852', 'Repairs', 'Expense');
            INSERT INTO purchase_orders (id, firm_id, client_id, vendor_id, document_no, document_date, status) VALUES
                ('{ORDER}', '{FIRM}', '{CLIENT}', '{VENDOR}', 'PO/1', '2026-03-01', 'approved'), ('{THEIR_ORDER}', '{FIRM}', '{SECOND}', '{THEIRS}', 'PO/1', '2026-03-01', 'approved');
            INSERT INTO purchase_order_lines (id, firm_id, client_id, order_id, description, quantity, unit, rate_paise, gst_rate_percent, itc_eligible) VALUES
                ('{LINE}', '{FIRM}', '{CLIENT}', '{ORDER}', 'Steel rod', 20, 'KGS', 5000, 18, true), ('{THEIR_LINE}', '{FIRM}', '{SECOND}', '{THEIR_ORDER}', 'Steel rod', 20, 'KGS', 5000, 18, true);
            INSERT INTO purchase_bills (id, firm_id, client_id, vendor_id, bill_no, bill_date, status) VALUES {bills};
        """)
        yield dsn
    finally:
        _psql(admin_dsn, f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE);')


def _arrives(dsn, qty, rejected=0, on="2026-03-28", status="draft", order=True, client=CLIENT) -> str:
    receipt = str(uuid.uuid4())
    mine = client == CLIENT
    line = (LINE if mine else THEIR_LINE) if order else None
    _one(dsn, f"""
        INSERT INTO goods_receipt_notes (id, firm_id, client_id, vendor_id, order_id, document_no, received_on, status) VALUES
            ('{receipt}', '{FIRM}', '{client}', '{VENDOR if mine else THEIRS}', {f"'{ORDER if mine else THEIR_ORDER}'" if order else 'NULL'}, '{receipt[:8]}', '{on}', '{status}');
        INSERT INTO goods_receipt_lines (firm_id, client_id, receipt_id, order_line_id, description, quantity, rejected_qty) VALUES
            ('{FIRM}', '{client}', '{receipt}', {f"'{line}'" if line else 'NULL'}, 'Steel rod', {qty}, {rejected});""")
    return receipt


def _billed(dsn, which, qty, line=LINE) -> subprocess.CompletedProcess:
    return _psql(dsn, f"INSERT INTO purchase_bill_lines (bill_id, description, quantity, rate_paise, purchase_order_line_id) VALUES ('{BILLS[which]}', 'Steel rod', {qty}, 5200, '{line}');")


def _asked(dsn, day="2026-03-31", client=CLIENT) -> list[dict]:
    return json.loads(_one(dsn, f"SELECT goods_received_not_billed('{FIRM}', '{client}', '{day}');"))


def test_what_was_kept_less_what_bills_in_the_books_by_that_day_bill(db):
    _arrives(db, 6, rejected=1)
    _arrives(db, 5)
    _arrives(db, 4, status="cancelled")
    _arrives(db, 3, on="2026-04-01")
    for which, qty in (("in_time", 4), ("draft", 2), ("cancelled", 2), ("later", 3)):
        assert _billed(db, which, qty).returncode == 0
    row, = _asked(db)
    assert (row["received"], row["billed"], row["unbilled"]) == ("10.000", "4.000", "6.000")
    assert (row["document_no"], row["vendor_name"], row["rate_paise"], row["gst_rate_percent"], row["last_received_on"]) == ("PO/1", "Sahyadri Steels", 5000, "18.00", "2026-03-28")
    later, = _asked(db, "2026-04-02")
    assert later["unbilled"] == "6.000"                                              # three more came and three more were billed
    assert _asked(db, "2026-03-27") == []


def test_more_billed_than_received_is_not_this_and_another_clients_is_not_ours(db):
    _arrives(db, 4)
    assert _billed(db, "in_time", 5).returncode == 0
    _arrives(db, 7, client=SECOND)
    assert _asked(db) == [] and [r["unbilled"] for r in _asked(db, client=SECOND)] == ["7.000"]


def test_a_delivery_nobody_ordered_is_listed_until_its_bill_is_named(db):
    receipt = _arrives(db, 5, rejected=2, order=False)
    row, = _asked(db)
    assert row["order_line_id"] is None and row["rate_paise"] is None and row["unbilled"] == "3.000" and row["receipt_id"] == receipt
    name = "INSERT INTO goods_receipts_billed (receipt_id, firm_id, client_id, bill_id) VALUES ('{}', '{}', '{}', '{}') ON CONFLICT (receipt_id) DO UPDATE SET bill_id = EXCLUDED.bill_id;"
    _one(db, name.format(receipt, FIRM, CLIENT, BILLS["draft"]))
    assert len(_asked(db)) == 1
    _one(db, name.format(receipt, FIRM, CLIENT, BILLS["later"]))
    assert len(_asked(db)) == 1 and _asked(db, "2026-04-02") == []


def test_a_bill_line_cannot_name_another_clients_order_line(db):
    refused = _billed(db, "in_time", 1, line=THEIR_LINE)
    assert refused.returncode != 0 and "only an order line of the bill's own client" in refused.stderr
    assert _billed(db, "theirs", 1, line=THEIR_LINE).returncode == 0


def test_a_days_run_has_one_number_and_its_ledger_is_the_clients(db):
    run = f"INSERT INTO goods_accruals (id, firm_id, client_id, as_at, run_no, total_paise) VALUES ('{{}}', '{FIRM}', '{CLIENT}', '2026-03-31', 1, 100);"
    first = str(uuid.uuid4())
    _one(db, run.format(first))
    assert "goods_accruals_client_id_as_at_run_no_key" in _psql(db, run.format(uuid.uuid4())).stderr
    line = (f"INSERT INTO goods_accrual_lines (firm_id, client_id, accrual_id, line_no, description, quantity, rate_paise, value_paise, goes_to, account_id) "
            f"VALUES ('{FIRM}', '{CLIENT}', '{first}', 1, 'Repairs', 1, 100, 100, 'cost', '{{}}');")
    assert _psql(db, line.format(THEIR_LEDGER)).returncode != 0
    _one(db, line.format(LEDGER))
    assert _one(db, f"SELECT named_by FROM accounts_named_elsewhere('{FIRM}', ARRAY['{LEDGER}']::uuid[]);") == "purchases"
    _one(db, f"DELETE FROM goods_accruals WHERE id = '{first}';")
    assert _one(db, "SELECT count(*) FROM goods_accrual_lines;") == "0"


def test_every_firm_has_the_two_ledgers_and_the_owed_one_holds_unbilled_dues(db):
    _one(db, f"INSERT INTO chart_of_accounts (firm_id, account_code, account_name, account_type) VALUES ('{FIRM}', '1203', 'Something Else', 'Asset');")
    again = _run(db, False)
    assert again.returncode == 0, again.stderr
    said = _one(db, f"SELECT string_agg(concat_ws('|', account_code, account_name, account_type, account_subtype, system_account_key, unbilled_dues_side), ';' ORDER BY account_type) "
                    f"FROM chart_of_accounts WHERE firm_id = '{FIRM}' AND system_account_key LIKE 'goods%';")
    assert said == ("1203-GRNI|Goods Received, Bill Awaited|Asset|Inventory|goods_bill_awaited;2015|Goods Received Not Invoiced|Liability|Payable|goods_not_invoiced|payable")
    assert _run(db, False).returncode == 0 and _one(db, f"SELECT count(*) FROM chart_of_accounts WHERE firm_id = '{FIRM}' AND system_account_key LIKE 'goods%';") == "2"


def test_nobody_signed_in_reaches_a_table_or_a_function(db):
    tables = ("goods_receipts_billed", "goods_accruals", "goods_accrual_lines")
    assert _one(db, "SELECT count(*) FROM unnest(ARRAY['anon', 'authenticated']) r, unnest(ARRAY[%s]) t, unnest(ARRAY['SELECT', 'INSERT', 'UPDATE', 'DELETE']) p "
                    "WHERE has_table_privilege(r, 'public.' || t, p);" % ", ".join(f"'{t}'" for t in tables)) == "0"
    said = _one(db, "SELECT string_agg(has_function_privilege(r, 'public.goods_received_not_billed(uuid, uuid, date)', 'execute')::text, ' ' ORDER BY r) "
                    "FROM unnest(ARRAY['anon', 'authenticated', 'service_role']) r;")
    assert said == "false false true"


def test_the_migration_rolls_back_and_goes_on_again(db):
    _one(db, f"INSERT INTO chart_of_accounts (firm_id, account_code, account_name, account_type) VALUES ('{FIRM}', '1', 'Cash', 'Asset');")
    assert _run(db, False).returncode == 0
    for rollback in (True, True, False):
        done = _run(db, rollback)
        assert done.returncode == 0, done.stderr
        assert _one(db, "SELECT count(*) FROM pg_class WHERE relname IN ('goods_receipts_billed', 'goods_accruals', 'goods_accrual_lines');") == ("0" if rollback else "3")
        assert _one(db, "SELECT count(*) FROM chart_of_accounts WHERE system_account_key LIKE 'goods%';") == ("0" if rollback else "2")

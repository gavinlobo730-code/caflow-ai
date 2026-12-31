"""Migration 969 on real PostgreSQL: a Bill of Entry's items, a deferred duty and a refund of duty (POST-B-197, POST-B-198).

WHAT IS PROVEN HERE: a posted import with no duty needs no duty account and one with duty does; a deferral names its permission and its day, and a payment its account
and journal; an item's tariff number, amounts and quantity; one landed charge an item and one spread charge a document; deleting the document's items while a charge
names one is refused, and a deleted bill line leaves the item with no line; a refund's sums and its journal; a signed-in session reaches neither new table; and the
rollback refuses while anything uses what was added.

Runs only when HARNESS_PG is set and psql is on PATH, like every *_pg test.
"""
from __future__ import annotations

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


def _id(n: str) -> str:
    return f"96900000-0000-0000-0000-0000000000{n}"


FIRM, OTHER, CLIENT, THEIRS = _id("f1"), _id("f2"), _id("c1"), _id("c2")
CASH, DUTY, JOURNAL, VENDOR, BILL, LINE = _id("a1"), _id("a2"), _id("e1"), _id("b0"), _id("b1"), _id("b2")
BOE, ITEM = _id("d1"), _id("d2")


def _file(rollback: bool) -> Path:
    return next(p for p in sorted(MIGRATIONS.glob("969_*.sql")) if ("rollback" in p.name) == rollback)


def _psql(dsn: str, sql: str, tuples: bool = False) -> subprocess.CompletedProcess:
    args = ["psql", dsn, "-X", "-q", "-v", "ON_ERROR_STOP=1"] + (["-tA"] if tuples else [])
    return subprocess.run(args + ["-c", sql], capture_output=True, text=True)


def _run(dsn: str, rollback: bool) -> subprocess.CompletedProcess:
    put_the_nine_empty_tables_back(dsn)             # this migration was written while they stood (1013 drops them)
    return subprocess.run(["psql", dsn, "-X", "-q", "-v", "ON_ERROR_STOP=1", "-f", str(_file(rollback))], capture_output=True, text=True)


@pytest.fixture()
def db(pg_template):
    admin = _ADMIN.strip()
    name = f"m969_{uuid.uuid4().hex[:12]}"
    admin_dsn = f"{admin} dbname=postgres"
    if _psql(admin_dsn, f'CREATE DATABASE "{name}" TEMPLATE "{pg_template.name}";').returncode != 0:
        pytest.skip("could not create throwaway db")
    dsn = f"{admin} dbname={name}"
    try:
        assert _file(False).name not in pg_template.failed, "migration 969 did not apply, so everything below would pass vacuously"
        seed = _psql(dsn, f"""
            INSERT INTO firms (id, name, email) VALUES ('{FIRM}', 'F969', 'f969@t.in'), ('{OTHER}', 'G969', 'g969@t.in');
            INSERT INTO clients (id, firm_id, client_name, legal_name, entity_type, financial_year_start) VALUES
              ('{CLIENT}', '{FIRM}', 'C', 'C', 'Private Limited', '2026-04-01'), ('{THEIRS}', '{OTHER}', 'D', 'D', 'Private Limited', '2026-04-01');
            INSERT INTO chart_of_accounts (id, firm_id, client_id, account_code, account_name, account_type) VALUES
              ('{CASH}', '{FIRM}', '{CLIENT}', 'X1', 'Current Account', 'Asset'), ('{DUTY}', '{FIRM}', '{CLIENT}', 'X2', 'Customs Duty', 'Expense');
            INSERT INTO journal_entries (id, firm_id, client_id, entry_date, narration, reference_no, entry_type, is_posted, status) VALUES
              ('{JOURNAL}', '{FIRM}', '{CLIENT}', '2026-06-20', 'x', 'R969', 'Journal', TRUE, 'posted');
            INSERT INTO vendors (id, firm_id, client_id, name) VALUES ('{VENDOR}', '{FIRM}', '{CLIENT}', 'Overseas Ltd');
            INSERT INTO purchase_bills (id, firm_id, client_id, vendor_id, bill_no, bill_date) VALUES ('{BILL}', '{FIRM}', '{CLIENT}', '{VENDOR}', 'S-1', '2026-06-18');
            INSERT INTO purchase_bill_lines (id, bill_id, description, quantity, rate_paise, taxable_amount_paise) VALUES ('{LINE}', '{BILL}', 'Bearings', 1, 100, 100);
        """)
        assert seed.returncode == 0, seed.stderr
        yield dsn
    finally:
        _psql(admin_dsn, f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE);')


def _one(dsn: str, sql: str) -> str:
    r = _psql(dsn, sql, tuples=True)
    assert r.returncode == 0, r.stderr
    return r.stdout.strip()


def _insert(dsn: str, table: str, row: dict) -> subprocess.CompletedProcess:
    return _psql(dsn, f"INSERT INTO public.{table} ({', '.join(row)}) VALUES ({', '.join(row.values())});")


def _boe(dsn: str, **over: str) -> subprocess.CompletedProcess:
    return _insert(dsn, "bills_of_entry", {"id": f"'{BOE}'", "firm_id": f"'{FIRM}'", "client_id": f"'{CLIENT}'", "be_number": "'1'", "be_date": "'2026-06-20'",
                                           "port_code": "'INNSA1'", "igst_paise": "100", **over})


def _item(dsn: str, **over: str) -> subprocess.CompletedProcess:
    return _insert(dsn, "bill_of_entry_lines", {"id": f"'{ITEM}'", "firm_id": f"'{FIRM}'", "client_id": f"'{CLIENT}'", "bill_of_entry_id": f"'{BOE}'", "position": "1",
                                                "igst_paise": "100", "purchase_bill_line_id": f"'{LINE}'", **over})


def _charge(dsn: str, **over: str) -> subprocess.CompletedProcess:
    return _insert(dsn, "purchase_bill_landed_costs", {"firm_id": f"'{FIRM}'", "client_id": f"'{CLIENT}'", "bill_id": f"'{BILL}'", "description": "'Duty'",
                                                       "amount_paise": "100", "source": "'bill_of_entry'", "bill_of_entry_id": f"'{BOE}'", **over})


def _refund(dsn: str, **over: str) -> subprocess.CompletedProcess:
    return _insert(dsn, "customs_duty_refunds", {"firm_id": f"'{FIRM}'", "client_id": f"'{CLIENT}'", "bill_of_entry_id": f"'{BOE}'", "applied_on": "'2026-07-10'",
                                                 "amount_paise": "50000", "basis": "'payment'", "reason": "'Wrong rate'", **over})


POSTED = {"status": "'posted'", "journal_entry_id": f"'{JOURNAL}'", "payment_account_id": f"'{CASH}'"}
DEFERRED = {**POSTED, "is_deferred": "true", "deferral_class": "'aeo_tier_two'", "returned_for_payment_on": "'2026-06-20'"}
PAID = {"duty_paid_on": "'2026-07-01'", "duty_paid_from_account_id": f"'{CASH}'", "duty_payment_journal_id": f"'{JOURNAL}'"}


def test_an_import_with_no_duty_posts_with_no_duty_account_and_one_with_duty_does_not(db):
    """It posted its journal and was then refused here, which left a journal with no document behind it."""
    assert _boe(db, **POSTED, basic_customs_duty_paise="1").returncode != 0
    assert _boe(db, **POSTED, ineligible_igst_paise="1").returncode != 0
    r = _boe(db, **POSTED)
    assert r.returncode == 0, r.stderr


@pytest.mark.parametrize("over", [
    {**DEFERRED, "deferral_class": "NULL"}, {**DEFERRED, "returned_for_payment_on": "NULL"}, {**DEFERRED, "deferral_class": "'anybody'"},
    {**POSTED, **PAID}, {**DEFERRED, **PAID, "duty_paid_from_account_id": "NULL"}, {**DEFERRED, **PAID, "duty_payment_journal_id": "NULL"},
    {**DEFERRED, **PAID, "status": "'draft'"}, {**DEFERRED, "duty_interest_paise": "5"}, {**DEFERRED, **PAID, "duty_interest_paise": "5"}])
def test_a_deferral_or_a_payment_that_says_too_little_is_not_stored(db, over):
    assert _boe(db, **over).returncode != 0


def test_a_deferred_document_and_its_payment_are_stored(db):
    r = _boe(db, **DEFERRED, **PAID, duty_interest_paise="5", duty_interest_account_id=f"'{DUTY}'")
    assert r.returncode == 0, r.stderr


@pytest.mark.parametrize("over", [
    {"hsn_code": "'8482'"}, {"igst_paise": "-1"}, {"ineligible_igst_paise": "101"}, {"quantity": "0"}, {"client_id": f"'{THEIRS}'"}])
def test_an_item_that_cannot_be_is_not_stored(db, over):
    assert _boe(db).returncode == 0
    assert _item(db, **over).returncode != 0


def test_one_charge_an_item_and_one_spread_charge_a_document(db):
    assert _boe(db).returncode == 0 and _item(db).returncode == 0
    assert _charge(db).returncode == 0 and _charge(db, bill_of_entry_line_id=f"'{ITEM}'").returncode == 0
    assert "uq_purchase_bill_landed_costs_spread_per_boe" in _charge(db).stderr
    assert "uq_purchase_bill_landed_costs_per_boe_line" in _charge(db, bill_of_entry_line_id=f"'{ITEM}'").stderr
    assert _charge(db, bill_of_entry_id="NULL", source="'manual'", bill_of_entry_line_id=f"'{ITEM}'").returncode != 0


def test_a_charge_keeps_its_item_and_a_deleted_bill_line_leaves_the_item(db):
    assert _boe(db).returncode == 0 and _item(db).returncode == 0
    assert _charge(db, bill_of_entry_line_id=f"'{ITEM}'").returncode == 0
    assert _psql(db, "DELETE FROM public.bill_of_entry_lines").returncode != 0, "the charge goes first, or the duty would lose what it was charged on"
    assert _psql(db, f"DELETE FROM public.purchase_bill_lines WHERE id = '{LINE}'").returncode == 0
    assert _one(db, "SELECT count(*) || ' ' || count(purchase_bill_line_id) FROM public.bill_of_entry_lines") == "1 0"


@pytest.mark.parametrize("over", [
    {"amount_paise": "9999"}, {"basis": "'because'"}, {"reason": "' '"}, {"received_paise": "10000"}, {"decided_on": "'2026-07-15'", "received_paise": "10000"},
    {"decided_on": "'2026-07-15'", "to_the_fund_paise": "50001"}, {"client_id": f"'{THEIRS}'"},
    {"decided_on": "'2026-07-15'", "received_paise": "10000", "journal_entry_id": f"'{JOURNAL}'"}])
def test_a_refund_that_cannot_be_is_not_stored(db, over):
    assert _boe(db, **POSTED).returncode == 0
    assert _refund(db, **over).returncode != 0


def test_a_claim_a_refusal_and_money_received_are_stored(db):
    assert _boe(db, **POSTED).returncode == 0
    for over in ({}, {"decided_on": "'2026-07-15'"}, {"decided_on": "'2026-07-15'", "to_the_fund_paise": "50000"},
                 {"decided_on": "'2026-07-15'", "received_on": "'2026-07-16'", "received_paise": "50000", "received_in_account_id": f"'{CASH}'", "journal_entry_id": f"'{JOURNAL}'"}):
        r = _refund(db, **over)
        assert r.returncode == 0, r.stderr


def test_the_database_takes_exactly_what_the_product_offers(db):
    from domain.gst import customs_deferral, customs_refund
    assert _boe(db, **POSTED).returncode == 0
    for basis in customs_refund.BASES:
        assert _refund(db, basis=f"'{basis}'").returncode == 0, basis
    for key in customs_deferral.CLASSES:
        assert _psql(db, f"UPDATE public.bills_of_entry SET deferral_class = '{key}'").returncode == 0, key


def test_a_signed_in_session_reaches_neither_table(db):
    for table in ("bill_of_entry_lines", "customs_duty_refunds"):
        for verb in ("SELECT", "INSERT", "UPDATE", "DELETE"):
            assert _one(db, f"SELECT has_table_privilege('authenticated', 'public.{table}', '{verb}')") == "f"
            assert _one(db, f"SELECT has_table_privilege('service_role', 'public.{table}', '{verb}')") == "t"
        assert _one(db, f"SELECT relrowsecurity FROM pg_class WHERE oid = 'public.{table}'::regclass") == "t"


def test_it_runs_twice_and_the_rollback_refuses_while_anything_uses_it(db):
    assert _run(db, rollback=False).returncode == 0
    assert _boe(db, **POSTED).returncode == 0
    assert "cannot be rolled back" in _run(db, rollback=True).stderr, "a posted document with no duty account would fail the old rule"
    assert _psql(db, "DELETE FROM public.bills_of_entry").returncode == 0
    assert _boe(db).returncode == 0 and _item(db).returncode == 0
    assert "cannot be rolled back" in _run(db, rollback=True).stderr
    assert _psql(db, "DELETE FROM public.bills_of_entry").returncode == 0
    r = _run(db, rollback=True)
    assert r.returncode == 0, r.stderr
    assert _one(db, "SELECT to_regclass('public.bill_of_entry_lines') IS NULL AND to_regclass('public.customs_duty_refunds') IS NULL") == "t"
    assert _run(db, rollback=False).returncode == 0

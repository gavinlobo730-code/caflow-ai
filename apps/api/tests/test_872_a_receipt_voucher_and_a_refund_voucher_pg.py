"""Migration 872 on real PostgreSQL (POST-A-770): the receipt vouchers and refund vouchers of an advance.

WHAT IS PROVEN HERE
    * a voucher hangs from a receipt of its own client and customer, one of each kind, and its number is used once in its kind's series;
    * a refund voucher answers the receipt voucher of the same receipt and states no more than it did, and only a refund voucher names one;
    * the tax is inside the amount, and a number is at most sixteen characters (Rules 50(b) and 51(b));
    * no signed-in session reads or writes the table, and the migration runs twice, rolls back twice and applies again.

Runs only when HARNESS_PG is set and psql is on PATH, like every *_pg test.
"""
from __future__ import annotations

import pytest

from domain.gst.advance_vouchers import KINDS
from domain.gst.invoice_series import MAX_LENGTH
from tests.test_591_an_assets_place_and_keeper_have_a_dated_history_pg import (  # noqa: F401  (dsn is the fixture)
    API_ROOT, CLIENT_A, CLIENT_B, FIRM, PEOPLE, _ok, _psql, _refused_as, _run, _val, dsn, pytestmark)

MIGRATION = next(p for p in API_ROOT.glob("migrations/872_*.sql") if "rollback" not in p.name)
ROLLBACK = next(API_ROOT.glob("migrations/872_*_rollback.sql"))
T = "public.advance_vouchers"
BUYER, OTHER_BUYER, B_BUYER, R1, R2, B_R = (f"87200000-0000-0000-0000-0000000000{n:02d}" for n in range(1, 7))


@pytest.fixture
def money(dsn):  # noqa: F811
    _ok(dsn, "SET session_replication_role = replica; " + f"""
        INSERT INTO customers (id, firm_id, client_id, name) VALUES ('{BUYER}', '{FIRM}', '{CLIENT_A}', 'Buyer 872'),
            ('{OTHER_BUYER}', '{FIRM}', '{CLIENT_A}', 'Other 872'), ('{B_BUYER}', '{FIRM}', '{CLIENT_B}', 'Buyer B 872');
        INSERT INTO receipts (id, firm_id, client_id, customer_id, receipt_no, receipt_date, amount_paise) VALUES
            ('{R1}', '{FIRM}', '{CLIENT_A}', '{BUYER}', 'R-1', '2026-11-05', 118000), ('{R2}', '{FIRM}', '{CLIENT_A}', '{BUYER}', 'R-2', '2026-11-06', 1000),
            ('{B_R}', '{FIRM}', '{CLIENT_B}', '{B_BUYER}', 'R-1', '2026-11-05', 1000);""")
    return dsn


def _voucher(d, no="RV/2026-27/001", kind="receipt_voucher", receipt=R1, customer=BUYER, client=CLIENT_A, amount=118000, tax=(9000, 9000, 0), answers=None):
    taxable = amount - sum(tax)
    named = f"(SELECT id FROM {T} WHERE receipt_id = '{answers}' AND kind = 'receipt_voucher')" if answers else "NULL"
    return _psql(d, f"INSERT INTO {T} (firm_id, client_id, customer_id, receipt_id, kind, receipt_voucher_id, document_no, document_date, particulars_json, "
                    f"amount_paise, taxable_paise, cgst_paise, sgst_paise, igst_paise, created_by) VALUES ('{FIRM}', '{client}', '{customer}', '{receipt}', "
                    f"'{kind}', {named}, '{no}', '2026-11-05', '{{}}', {amount}, {taxable}, {tax[0]}, {tax[1]}, {tax[2]}, '{PEOPLE['partner'][0]}');")


def _refund(d, **kw):
    return _voucher(d, **{**dict(no="RFV/2026-27/001", kind="refund_voucher", answers=R1, amount=1180, tax=(90, 90, 0)), **kw})


def test_a_receipt_has_one_voucher_of_each_kind_and_a_refund_answers_the_receipt_voucher(money):
    assert _refund(money).returncode != 0, "a refund voucher was taken with no receipt voucher before it"
    assert (r := _voucher(money)).returncode == 0, r.stderr
    again = _voucher(money, no="RV/2026-27/002")
    assert again.returncode != 0 and "one_of_each_a_receipt" in again.stderr
    used = _voucher(money, receipt=R2, amount=1000, tax=(0, 0, 0))
    assert used.returncode != 0 and "number_is_used_once" in used.stderr
    more = _refund(money, amount=118001, tax=(0, 0, 0))
    assert more.returncode != 0 and "no more than it did" in more.stderr
    other = _refund(money, receipt=R2)
    assert other.returncode != 0 and "answers the receipt voucher of the same receipt" in other.stderr
    unnamed = _refund(money, answers=None)
    assert unnamed.returncode != 0 and "a_refund_answers_a_receipt_voucher" in unnamed.stderr
    assert (r := _refund(money)).returncode == 0, r.stderr


@pytest.mark.parametrize("kw, words", [
    (dict(receipt=B_R), "not this client"), (dict(customer=OTHER_BUYER), "not from this customer"), (dict(no="X" * (MAX_LENGTH + 1)), "number_fits"),
    (dict(no=""), "number_fits"), (dict(amount=0, tax=(0, 0, 0)), "tax_is_inside_the_amount"), (dict(kind="advance_note"), "kind_is_known")])
def test_a_voucher_of_another_clients_money_or_of_no_shape_is_refused(money, kw, words):
    r = _voucher(money, **kw)
    assert r.returncode != 0 and words in r.stderr, r.stderr


def test_the_number_fits_the_rules_sixteen_characters_and_the_kinds_are_the_products_own(money):
    assert _voucher(money, no="Y" * MAX_LENGTH).returncode == 0
    held = _val(money, "SELECT pg_get_constraintdef(oid) FROM pg_constraint WHERE conname = 'advance_vouchers_kind_is_known'")
    assert all(f"'{k}'" in held for k in KINDS) and held.count("::text") - 1 <= len(KINDS) + 1


def test_the_same_number_may_head_the_other_kind_and_another_clients_series(money):
    assert _voucher(money, no="A/1").returncode == 0
    assert (r := _refund(money, no="A/1")).returncode == 0, r.stderr
    assert (r := _voucher(money, no="A/1", client=CLIENT_B, customer=B_BUYER, receipt=B_R, amount=1000, tax=(0, 0, 0))).returncode == 0, r.stderr


def test_no_signed_in_session_reaches_a_voucher(money):
    _voucher(money)
    for person in ("partner", "manager_a"):
        assert _refused_as(money, person, f"SELECT count(*) FROM {T};")
        assert _refused_as(money, person, f"UPDATE {T} SET amount_paise = 1;")


def test_it_runs_twice_and_rolls_back_twice_and_applies_again(money):
    for path in (MIGRATION, ROLLBACK, ROLLBACK, MIGRATION, MIGRATION):
        _run(money, path)
    assert (r := _voucher(money)).returncode == 0, r.stderr

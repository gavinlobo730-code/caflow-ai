"""Migration 875 on real PostgreSQL (POST-B-229, POST-B-230, POST-B-234): the memo, GST on the parts of a split, and a returned cheque.

WHAT IS PROVEN HERE
    * a memo is words and not blanks, and the voucher takes it only where there is one;
    * a posted line's GST is on the line or on its parts and never on both; a part takes the clauses, the place and the recipient the same way a
      whole line does, and the function that writes the parts refuses blocked credit on money received and a place of supply on money paid;
    * the function still refuses parts that do not come to the line, and writes nothing where it refuses;
    * a held cheque carries tax only where it was received, and a reason for a return never stands without its day;
    * the rates the database takes are the code's own list, on a line, a rule, a part and an asset's sale;
    * the migration runs twice, rolls back twice to what stood before it and applies again, and the rollback refuses while it would lose GST.

Runs only when HARNESS_PG is set and psql is on PATH, like every *_pg test.
"""
from __future__ import annotations

import json
import re

import pytest

from domain.banking.charge_gst import ALLOWED_RATES_BPS
from domain.gst.bank_charge_gst import BLOCKED_CLAUSES as CLAUSES
from tests.test_591_an_assets_place_and_keeper_have_a_dated_history_pg import (  # noqa: F401  (dsn is the fixture)
    API_ROOT, CLIENT_A, FIRM, _ok, _psql, _refused_as, _run, _val, dsn, pytestmark)

MIGRATION = next(p for p in API_ROOT.glob("migrations/875_*.sql") if "rollback" not in p.name)
ROLLBACK = next(API_ROOT.glob("migrations/875_*_rollback.sql"))
STMT, PAID, RECEIVED, JOURNAL = (f"87500000-0000-0000-0000-00000000000{n}" for n in (1, 2, 3, 4))
RENT, PARKING, CUSTOMER, RECEIPT, CHEQUE = (f"87500000-0000-0000-0000-0000000000{n}" for n in (11, 12, 13, 14, 15))


@pytest.fixture
def bank(dsn):  # noqa: F811
    _ok(dsn, "SET session_replication_role = replica; " + f"""
        INSERT INTO chart_of_accounts (id, firm_id, client_id, account_code, account_name, account_type) VALUES
            ('{RENT}', '{FIRM}', '{CLIENT_A}', '8751', 'Rent 875', 'Expense'), ('{PARKING}', '{FIRM}', '{CLIENT_A}', '8752', 'Parking 875', 'Expense');
        INSERT INTO bank_statements (id, firm_id, client_id, bank_name, statement_from, statement_to) VALUES ('{STMT}', '{FIRM}', '{CLIENT_A}', 'B', '2026-04-01', '2026-04-30');
        INSERT INTO bank_transactions (id, statement_id, firm_id, client_id, transaction_date, description, debit_paise) VALUES
            ('{PAID}', '{STMT}', '{FIRM}', '{CLIENT_A}', '2026-04-02', 'Rent and parking', 118000);
        INSERT INTO bank_transactions (id, statement_id, firm_id, client_id, transaction_date, description, credit_paise) VALUES
            ('{RECEIVED}', '{STMT}', '{FIRM}', '{CLIENT_A}', '2026-04-03', 'Fees received', 118000);
        INSERT INTO journal_entries (id, firm_id, client_id, entry_date, entry_type, narration, status) VALUES ('{JOURNAL}', '{FIRM}', '{CLIENT_A}', '2026-04-02', 'Journal', 'J 875', 'draft');
        INSERT INTO customers (id, firm_id, client_id, name) VALUES ('{CUSTOMER}', '{FIRM}', '{CLIENT_A}', 'Customer 875');
        INSERT INTO receipts (id, firm_id, client_id, customer_id, receipt_no, receipt_date, amount_paise) VALUES
            ('{RECEIPT}', '{FIRM}', '{CLIENT_A}', '{CUSTOMER}', 'R-875', '2026-04-03', 118000);""")
    return dsn


def _line(d, sets, row=PAID):
    return _psql(d, f"SET session_replication_role = replica; UPDATE bank_transactions SET {sets} WHERE id = '{row}';")


def _refused(r, words):
    assert r.returncode != 0 and words in r.stderr, r.stderr or "it was accepted"


def _split(d, *parts, row=PAID):
    body = json.dumps([{"account_id": a, "amount_paise": n, **more} for a, n, more in parts])
    return _psql(d, f"SELECT count(*) FROM public.replace_bank_transaction_splits('{FIRM}', '{row}', '{body}'::jsonb, NULL);")


def test_a_memo_is_words_and_the_voucher_takes_one_only_where_there_is_one(bank):
    assert _val(bank, "SELECT count(*) FROM bank_transactions WHERE memo IS NOT NULL OR memo_is_narration OR gst_by_leg") == "0"
    assert _line(bank, "memo = 'Diwali gifts', memo_is_narration = true").returncode == 0
    for bad in ("memo = NULL", "memo = '  '", f"memo = '{'x' * 501}'"):
        _refused(_line(bank, bad), "bank_transactions_memo_check")


def test_a_lines_gst_is_on_the_line_or_on_its_parts_and_never_on_both(bank):
    _refused(_line(bank, "gst_by_leg = true"), "gst_by_leg_check")  # not in the books
    assert _line(bank, f"gst_by_leg = true, posted_journal_id = '{JOURNAL}'").returncode == 0
    _refused(_line(bank, "gst_rate_bps = 1800"), "gst_by_leg_check")
    _refused(_line(bank, "posted_journal_id = NULL"), "gst_by_leg_check")


def test_the_parts_keep_what_was_stated_on_each_and_the_other_says_nothing(bank):
    r = _split(bank, (RENT, 100000, {"gst_rate_bps": 1800, "gst_credit_blocked_clause": "b_i"}), (PARKING, 18000, {}))
    assert r.returncode == 0, r.stderr
    rows = _val(bank, "SELECT string_agg(coalesce(gst_rate_bps::text, '-') || '/' || coalesce(gst_credit_blocked_clause, '-') || '/' || gst_is_interstate, ' ' "
                      f"ORDER BY sequence_no) FROM bank_transaction_splits WHERE bank_transaction_id = '{PAID}'")
    assert rows == "1800/b_i/false -/-/false"
    place = {"gst_rate_bps": 1800, "gst_is_interstate": True, "gst_place_of_supply": "29", "gst_recipient_class": "unregistered"}
    assert _split(bank, (RENT, 100000, place), (PARKING, 18000, {"gst_rate_bps": 0}), row=RECEIVED).returncode == 0


@pytest.mark.parametrize("row, more, words", [
    (RECEIVED, {"gst_rate_bps": 1800, "gst_credit_blocked_clause": "b_i"}, "Only money paid out"),
    (PAID, {"gst_rate_bps": 1800, "gst_is_interstate": True, "gst_place_of_supply": "29", "gst_recipient_class": "uin"}, "only on money received"),
    (PAID, {"gst_rate_bps": 0, "gst_credit_blocked_clause": "b_i"}, "blocked_clause_check"), (PAID, {"gst_credit_blocked_clause": "b_i"}, "blocked_clause_check"),
    (PAID, {"gst_rate_bps": 1800, "gst_credit_blocked_clause": "z"}, "blocked_clause_check"), (PAID, {"gst_rate_bps": 1801}, "gst_rate_bps_check"),
    (RECEIVED, {"gst_rate_bps": 1800, "gst_is_interstate": True, "gst_place_of_supply": "29"}, "table_3_2_check"),
    (RECEIVED, {"gst_rate_bps": 1800, "gst_place_of_supply": "29", "gst_recipient_class": "uin"}, "table_3_2_check"),
    (RECEIVED, {"gst_rate_bps": 1800, "gst_is_interstate": True, "gst_place_of_supply": "KA", "gst_recipient_class": "uin"}, "table_3_2_check"),
    (RECEIVED, {"gst_rate_bps": 1800, "gst_is_interstate": True, "gst_recipient_class": "uin"}, "table_3_2_check")])
def test_a_part_that_says_what_it_cannot_is_refused_and_the_parts_before_it_stand(bank, row, more, words):
    assert _split(bank, (RENT, 118000 - 1, {}), (PARKING, 1, {}), row=row).returncode == 0
    _refused(_split(bank, (RENT, 100000, more), (PARKING, 18000, {}), row=row), words)
    assert _val(bank, f"SELECT count(*) FILTER (WHERE amount_paise = 1) FROM bank_transaction_splits WHERE bank_transaction_id = '{row}'") == "1"


def test_the_function_still_refuses_parts_that_do_not_come_to_the_line_and_a_line_in_the_books(bank):
    _refused(_split(bank, (RENT, 100000, {}), (PARKING, 17999, {})), "Every")
    _refused(_split(bank, (RENT, 118000, {})), "at least two")
    _refused(_split(bank, (RENT, 118001, {}), (PARKING, -1, {})), "positive")
    assert _line(bank, f"posted_journal_id = '{JOURNAL}'").returncode == 0
    _refused(_split(bank, (RENT, 100000, {}), (PARKING, 18000, {})), "already has a journal")


def test_only_the_server_writes_the_parts(bank):
    for person in ("partner", "manager_a"):
        assert _refused_as(bank, person, f"SELECT * FROM public.replace_bank_transaction_splits('{FIRM}', '{PAID}', '[]'::jsonb, NULL);")


def test_tax_on_a_held_cheque_is_a_received_ones_and_a_reason_for_a_return_has_its_day(bank):
    held = ("INSERT INTO post_dated_cheques (id, firm_id, client_id, direction, customer_id, vendor_id, cheque_no, cheque_date, amount_paise, tds_paise) VALUES "
            "('{0}', '" + FIRM + "', '" + CLIENT_A + "', '{1}', {2}, {3}, '000875', '2026-12-01', 100000, {4});")
    replica = "SET session_replication_role = replica; "
    _refused(_psql(bank, replica + held.format(CHEQUE, "issued", "NULL", f"'{CUSTOMER}'", 1000)), "tds_is_a_receipts")
    _refused(_psql(bank, replica + held.format(CHEQUE, "received", f"'{CUSTOMER}'", "NULL", -1)), "tds_is_a_receipts")
    _ok(bank, replica + held.format(CHEQUE, "received", f"'{CUSTOMER}'", "NULL", 1000))
    returned = replica + "UPDATE receipts SET {} WHERE id = '" + RECEIPT + "';"
    _refused(_psql(bank, returned.format("cheque_return_reason = 'Funds insufficient'")), "a_return_reason_has_a_day")
    _ok(bank, returned.format("cheque_returned_on = '2026-04-09', cheque_return_reason = 'Funds insufficient'"))
    _refused(_line(bank, "cheque_returned_on = '2026-04-09'"), "a_returned_cheque_is_posted")


def _list(d, name):
    return {int(n) for n in re.findall(r"\b(\d+)\b", _val(d, f"SELECT pg_get_constraintdef(oid) FROM pg_constraint WHERE conname = '{name}'"))}


def test_the_database_takes_the_rates_and_the_clauses_the_code_names(bank):
    for name in ("bank_transactions_gst_rate_bps_check", "bank_matching_rules_gst_rate_bps_check", "bank_transaction_splits_gst_rate_bps_check",
                 "fixed_assets_disposal_gst_rate_bps_check"):
        assert _list(bank, name) == set(ALLOWED_RATES_BPS), name
    clause = _val(bank, "SELECT pg_get_constraintdef(oid) FROM pg_constraint WHERE conname = 'bank_transaction_splits_gst_credit_blocked_clause_check'")
    # 'fa' reached the database first (migration 908) and the code names it in the change after: a migration merges alone. Nothing else may differ.
    assert set(re.findall(r"'([a-z_]+)'", clause)) - {"fa"} == set(CLAUSES) - {"fa"}


def test_it_runs_twice_and_rolls_back_twice_and_applies_again(bank):
    for path in (MIGRATION, ROLLBACK, ROLLBACK, MIGRATION, MIGRATION):
        _run(bank, path)
    assert _split(bank, (RENT, 100000, {"gst_rate_bps": 4000}), (PARKING, 18000, {})).returncode == 0


@pytest.mark.parametrize("sets, words", [(f"gst_by_leg = true, posted_journal_id = '{JOURNAL}'", "on the parts of a split"), ("gst_rate_bps = 4000", "3% or 40% GST")])
def test_the_rollback_refuses_while_it_would_lose_gst(bank, sets, words):
    assert _line(bank, sets).returncode == 0
    _refused(_psql(bank, ROLLBACK.read_text(encoding="utf-8")), words)
    assert _val(bank, "SELECT count(*) FROM information_schema.columns WHERE table_name = 'bank_transactions' AND column_name = 'gst_by_leg'") == "1"

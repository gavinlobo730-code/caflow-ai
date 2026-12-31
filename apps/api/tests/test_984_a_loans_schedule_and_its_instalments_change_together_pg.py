"""Migration 984 on real PostgreSQL: a loan's schedule and its instalments (POST-B-240).

WHAT IS PROVEN HERE: a schedule and its instalments are replaced together or not at all; an instalment whose bank line is in the books stays, and one whose line was
taken back out goes; one line pays one instalment; an instalment is its two parts; another client's loan, ledger or firm is refused; the bank queue takes the sixth
source and no seventh; an undone Tally import is told a loan names the account; a signed-in session reaches neither table nor the function; the migration runs twice and
rolls back with the drafts it added cleared.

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

FIRM, OTHER = "98400000-0000-0000-0000-0000000000f1", "98400000-0000-0000-0000-0000000000f2"
CLIENT, SECOND = "98400000-0000-0000-0000-0000000000c1", "98400000-0000-0000-0000-0000000000c2"
LOAN, THEIR_LOAN = "98400000-0000-0000-0000-0000000000a1", "98400000-0000-0000-0000-0000000000a2"
OWED, INTEREST, NOT_OURS = (f"98400000-0000-0000-0000-0000000000b{i}" for i in (1, 2, 3))
BANK, STATEMENT = "98400000-0000-0000-0000-0000000000d1", "98400000-0000-0000-0000-0000000000d2"
LINES = [f"98400000-0000-0000-0000-0000000000e{i}" for i in (1, 2)]


def _file(rollback: bool) -> Path:
    return next(p for p in sorted(MIGRATIONS.glob("984_*.sql")) if ("rollback" in p.name) == rollback)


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
    name, admin_dsn = f"m984_{uuid.uuid4().hex[:12]}", f"{admin} dbname=postgres"
    if _psql(admin_dsn, f'CREATE DATABASE "{name}" TEMPLATE "{pg_template.name}";').returncode != 0:
        pytest.skip("could not create throwaway db")
    dsn = f"{admin} dbname={name}"
    try:
        assert _file(False).name not in pg_template.failed, "migration 984 did not apply, so everything below would pass vacuously"
        accounts = ", ".join(f"('{i}', '{FIRM}', '{c}', '{code}', '{n}', '{t}')" for i, c, code, n, t in (
            (OWED, CLIENT, "9841", "Term Loan", "Liability"), (INTEREST, CLIENT, "9842", "Interest on Loans", "Expense"), (NOT_OURS, SECOND, "9843", "Term Loan", "Liability")))
        _one(dsn, f"""
            INSERT INTO firms (id, name, email) VALUES ('{FIRM}', 'F984', 'f984@t.in'), ('{OTHER}', 'G984', 'g984@t.in');
            INSERT INTO clients (id, firm_id, client_name, entity_type, pan) VALUES ('{CLIENT}', '{FIRM}', 'C984', 'Private Limited', 'AAACA1234A'),
                ('{SECOND}', '{FIRM}', 'D984', 'Private Limited', 'AAACA1234B');
            INSERT INTO chart_of_accounts (id, firm_id, client_id, account_code, account_name, account_type) VALUES {accounts};
            INSERT INTO loans (id, firm_id, client_id, loan_type, lender_name, principal_paise, outstanding_paise, interest_rate_percent, disbursement_date)
                VALUES ('{LOAN}', '{FIRM}', '{CLIENT}', 'term_loan', 'Sahyadri Bank', 30000000, 30000000, 12, '2026-03-20'),
                       ('{THEIR_LOAN}', '{FIRM}', '{SECOND}', 'term_loan', 'Deccan Bank', 30000000, 30000000, 12, '2026-03-20');
            INSERT INTO bank_accounts (id, firm_id, client_id, bank_name, account_no) VALUES ('{BANK}', '{FIRM}', '{CLIENT}', 'Sahyadri Bank', '984');
            INSERT INTO bank_statements (id, firm_id, client_id, bank_account_id, bank_name, statement_from, statement_to)
                VALUES ('{STATEMENT}', '{FIRM}', '{CLIENT}', '{BANK}', 'Sahyadri Bank', '2026-04-01', '2026-04-30');
            INSERT INTO bank_transactions (id, firm_id, client_id, statement_id, transaction_date, description, debit_paise, credit_paise)
                VALUES {", ".join(f"('{i}', '{FIRM}', '{CLIENT}', '{STATEMENT}', '2026-04-06', 'ACH', 3200000, 0)" for i in LINES)};
        """)
        yield dsn
    finally:
        _psql(admin_dsn, f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE);')


def _rows(*numbers, interest=300000):
    return json.dumps([{"instalment_no": n, "due_on": f"2026-{3 + n:02d}-05", "instalment_paise": 3200000, "principal_paise": 3200000 - interest, "interest_paise": interest,
                        "balance_paise": 30000000 - n * 2900000} for n in numbers])


def _call(loan=LOAN, client=CLIENT, firm=FIRM, rows=None, principal=OWED, source="lenders_own"):
    s = json.dumps({"source": source, "principal_account_id": principal, "interest_account_id": INTEREST, "lender_is_a_bank": None, "annual_rate_bps": None,
                    "file_name": "x.xlsx", "made_by": None})
    return f"SELECT replace_loan_schedule('{firm}', '{client}', '{loan}', '{s}'::jsonb, '{rows if rows is not None else _rows(1, 2, 3)}'::jsonb)"


def test_a_schedule_and_its_instalments_are_replaced_together_or_not_at_all(db):
    assert _one(db, _call()) == "3"
    assert _one(db, _call(rows=_rows(1, 2))) == "2"
    assert _one(db, "SELECT count(*) FROM loan_instalments") == "2" and _one(db, "SELECT count(*) FROM loan_schedules") == "1"
    bad = json.loads(_rows(1, 2))
    bad[1]["principal_paise"] += 1
    refused = _psql(db, _call(source="worked_out", rows=json.dumps(bad)))
    assert refused.returncode != 0 and "loan_instalments_two_parts" in refused.stderr
    assert _one(db, "SELECT source || ' ' || (SELECT count(*) FROM loan_instalments) FROM loan_schedules") == "lenders_own 2"


def test_what_is_in_the_books_stays_and_what_was_taken_back_out_goes(db):
    _one(db, _call())
    _one(db, f"UPDATE loan_instalments SET bank_transaction_id = '{LINES[0]}' WHERE instalment_no = 1; UPDATE loan_instalments SET bank_transaction_id = '{LINES[1]}' WHERE instalment_no = 2;"
             f"UPDATE bank_transactions SET match_status = 'posted' WHERE id = '{LINES[0]}';")
    assert _one(db, _call(rows=_rows(2, 3, interest=310000))) == "2"
    assert _one(db, "SELECT string_agg(instalment_no || ':' || interest_paise || ':' || (bank_transaction_id IS NOT NULL), ' ' ORDER BY instalment_no) FROM loan_instalments") == (
        "1:300000:true 2:310000:false 3:310000:false")


def test_one_line_pays_one_instalment(db):
    _one(db, _call())
    _one(db, f"UPDATE loan_instalments SET bank_transaction_id = '{LINES[0]}' WHERE instalment_no = 1")
    twice = _psql(db, f"UPDATE loan_instalments SET bank_transaction_id = '{LINES[0]}' WHERE instalment_no = 2")
    assert twice.returncode != 0 and "loan_instalments_one_line_idx" in twice.stderr


@pytest.mark.parametrize("kw,words", [({"client": SECOND}, "LOAN_NOT_FOUND"), ({"loan": THEIR_LOAN}, "LOAN_NOT_FOUND"), ({"firm": OTHER}, "LOAN_NOT_FOUND"),
                                      ({"principal": NOT_OURS}, "another client or firm"), ({"principal": INTEREST}, "loan_schedules_two_ledgers"), ({"source": "guess"}, "source_check")])
def test_another_clients_loan_or_ledger_is_refused(db, kw, words):
    r = _psql(db, _call(**kw))
    assert r.returncode != 0 and words in r.stderr, r.stderr
    assert _one(db, "SELECT count(*) FROM loan_schedules") == "0"


def test_removing_the_schedule_takes_its_instalments_with_it(db):
    _one(db, _call())
    _one(db, "DELETE FROM loan_schedules")
    assert _one(db, "SELECT count(*) FROM loan_instalments") == "0"


def test_the_queue_takes_the_new_source_and_no_other(db):
    _one(db, f"UPDATE bank_transactions SET draft_source = 'loan_instalment', draft_grade = 'proposed' WHERE id = '{LINES[0]}'")
    assert _one(db, f"SELECT entry_state FROM bank_transactions WHERE id = '{LINES[0]}'") == "proposed"
    assert _psql(db, f"UPDATE bank_transactions SET draft_source = 'guess', draft_grade = 'proposed' WHERE id = '{LINES[1]}'").returncode != 0


def test_an_undone_import_is_told_that_a_loan_names_the_account(db):
    asked = f"SELECT string_agg(DISTINCT named_by, ',') FROM accounts_named_elsewhere('{FIRM}', ARRAY['{OWED}', '{INTEREST}']::uuid[])"
    assert _one(db, asked) == ""
    _one(db, _call())
    assert _one(db, asked) == "loan"


def test_a_signed_in_session_reaches_neither_the_tables_nor_the_function(db):
    for what in ("SELECT count(*) FROM loan_schedules", "SELECT count(*) FROM loan_instalments", _call()):
        r = _psql(db, f"SET ROLE authenticated; {what}")
        assert r.returncode != 0 and "permission denied" in r.stderr, what


def test_it_runs_twice_and_the_rollback_clears_what_it_proposed(db):
    _one(db, f"UPDATE bank_transactions SET draft_source = 'loan_instalment', draft_grade = 'proposed' WHERE id = '{LINES[0]}'")
    assert _run(db, False).returncode == 0
    back = _run(db, True)
    assert back.returncode == 0, back.stderr
    assert _one(db, f"SELECT coalesce(draft_source, 'none') FROM bank_transactions WHERE id = '{LINES[0]}'") == "none"
    assert _one(db, "SELECT to_regclass('public.loan_instalments') IS NULL AND to_regclass('public.loan_schedules') IS NULL") == "t"
    assert _one(db, f"SELECT count(*) FROM accounts_named_elsewhere('{FIRM}', ARRAY['{OWED}']::uuid[])") == "0"
    assert _run(db, True).returncode == 0 and _run(db, False).returncode == 0

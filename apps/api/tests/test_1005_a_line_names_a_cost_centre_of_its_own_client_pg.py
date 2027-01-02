"""Migration 1005 on real PostgreSQL (POST-A-965): what may name a cost centre, whose centre it may be, and the two functions that list the columns they write.

    * Each table takes a centre of its own client or none, and refuses another client's on insert and on update. The tables are read off the foreign keys, so one added
      later without the guard fails here.
    * A note's first save and a bank line's parts go through a database function with a column list of its own: each keeps the centre, and what it kept before.
    * It runs twice, and its rollback puts the tables and both functions back.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import uuid
from pathlib import Path

import pytest

MIGRATIONS = Path(__file__).resolve().parents[1] / "migrations"
_ADMIN = os.environ.get("HARNESS_PG")
pytestmark = pytest.mark.skipif(not _ADMIN or shutil.which("psql") is None, reason="needs HARNESS_PG and psql on PATH")

P = "10050000-0000-0000-0000-0000000000"
F, C, D, WORKS, THEIRS, ITEM, CUSTOMER, VENDOR, RENT, PERSON, RUN, INVOICE, BILL, RINV, RBILL, STMT, TXN = (
    f"{P}{x}" for x in ("f1", "c1", "c2", "a1", "a2", "b1", "b2", "b3", "b4", "b5", "b6", "d1", "d2", "d3", "d4", "d5", "d6"))
WORDS = "belongs to another client"
#: table -> (the columns a row of it needs, their values). The four notes' lines are asked through the function that writes them, below.
_LINE = "description, quantity, rate_paise, gst_rate_bps, taxable_amount_paise, line_total_paise", "'x', 1, 1, 0, 1, 1"
ROWS = {
    "client_sales_invoice_lines": (f"sales_invoice_id, {_LINE[0]}", f"'{INVOICE}', {_LINE[1]}"),
    "purchase_bill_lines": (f"bill_id, {_LINE[0]}", f"'{BILL}', {_LINE[1]}"),
    "recurring_invoice_template_lines": ("template_id, description, service_catalogue_id, quantity, gst_rate_bps", f"'{RINV}', 'x', '{ITEM}', 1, 1800"),
    "recurring_purchase_bill_template_lines": ("template_id, description, service_catalogue_id", f"'{RBILL}', 'x', '{ITEM}'"),
    "purchase_bill_landed_costs": ("firm_id, client_id, bill_id, description, amount_paise", f"'{F}', '{C}', '{BILL}', 'Freight', 100"),
    "bank_transactions": ("statement_id, firm_id, client_id, transaction_date, description, debit_paise", f"'{STMT}', '{F}', '{C}', '2026-04-02', 'Rent', 100"),
    "bank_transaction_splits": ("firm_id, client_id, bank_transaction_id, sequence_no, account_id, amount_paise", f"'{F}', '{C}', '{TXN}', 9, '{RENT}', 100"),
    "payroll_employees": ("firm_id, client_id, name", f"'{F}', '{C}', 'Ravi'"),
    "payroll_slips": ("run_id, employee_id, gross_paise, net_paise", f"'{RUN}', '{PERSON}', 100, 100"),
}
NOTES = {
    "credit_note_lines": ("credit_notes", "credit_note_no", "credit_note_date", "customer_id", CUSTOMER, "credit_note_id"),
    "sales_debit_note_lines": ("sales_debit_notes", "debit_note_no", "debit_note_date", "customer_id", CUSTOMER, "debit_note_id"),
    "debit_note_lines": ("debit_notes", "debit_note_no", "debit_note_date", "vendor_id", VENDOR, "debit_note_id"),
    "purchase_credit_note_lines": ("purchase_credit_notes", "credit_note_no", "credit_note_date", "vendor_id", VENDOR, "credit_note_id"),
}
#: What names a centre and is held by a rule of its own.
ELSEWHERE = {"journal_lines": "the statement trigger of migration 418", "cost_centre_parents": "migration 995", "cost_centre_budgets": "migration 995"}


def _file(rollback: bool) -> Path:
    return next(p for p in sorted(MIGRATIONS.glob("1005_*.sql")) if ("rollback" in p.name) == rollback)


def _psql(dsn: str, sql: str) -> subprocess.CompletedProcess:
    return subprocess.run(["psql", dsn, "-X", "-q", "-tA", "-v", "ON_ERROR_STOP=1", "-f", "-"], input=sql, capture_output=True, text=True)


def _one(dsn: str, sql: str) -> str:
    out = _psql(dsn, sql)
    assert out.returncode == 0, out.stderr
    return out.stdout.strip()


def _run_file(dsn: str, path: Path) -> subprocess.CompletedProcess:
    return subprocess.run(["psql", dsn, "-X", "-q", "-v", "ON_ERROR_STOP=1", "-f", str(path)], capture_output=True, text=True)


@pytest.fixture()
def db(pg_template):
    admin = _ADMIN.strip()
    name = f"m1005_{uuid.uuid4().hex[:12]}"
    if _psql(f"{admin} dbname=postgres", f'CREATE DATABASE "{name}" TEMPLATE "{pg_template.name}";').returncode != 0:
        pytest.skip("could not create throwaway db")
    dsn = f"{admin} dbname={name}"
    try:
        assert _file(False).name not in pg_template.failed, "migration 1005 did not apply, so everything below would pass vacuously"
        seed = _psql(dsn, f"""
            INSERT INTO firms (id, name, email) VALUES ('{F}', 'F1005', 'f1005@t.in');
            INSERT INTO clients (id, firm_id, client_name, entity_type, pan) VALUES ('{C}', '{F}', 'C', 'Private Limited', 'AAACA1234A'), ('{D}', '{F}', 'D', 'Private Limited', 'AAACB1234B');
            INSERT INTO cost_centres (id, firm_id, client_id, code, name) VALUES ('{WORKS}', '{F}', '{C}', 'W', 'Works'), ('{THEIRS}', '{F}', '{D}', 'W', 'Works');
            INSERT INTO chart_of_accounts (id, firm_id, client_id, account_code, account_name, account_type) VALUES ('{RENT}', '{F}', '{C}', '5001', 'Rent', 'Expense');
            INSERT INTO service_catalogue (id, firm_id, client_id, name, kind) VALUES ('{ITEM}', '{F}', '{C}', 'Work', 'service');
            INSERT INTO customers (id, firm_id, client_id, name) VALUES ('{CUSTOMER}', '{F}', '{C}', 'Buyer');
            INSERT INTO vendors (id, firm_id, client_id, name) VALUES ('{VENDOR}', '{F}', '{C}', 'Seller');
            INSERT INTO client_sales_invoices (id, firm_id, client_id, customer_id, invoice_no, invoice_date, status) VALUES ('{INVOICE}', '{F}', '{C}', '{CUSTOMER}', 'INV-1', '2026-06-01', 'draft');
            INSERT INTO purchase_bills (id, firm_id, client_id, vendor_id, bill_no, bill_date, status) VALUES ('{BILL}', '{F}', '{C}', '{VENDOR}', 'B-1', '2026-06-01', 'draft');
            INSERT INTO recurring_invoice_templates (id, firm_id, client_id, customer_id, title, frequency, start_date, next_run_date) VALUES ('{RINV}', '{F}', '{C}', '{CUSTOMER}', 't', 'monthly', '2026-06-01', '2026-06-01');
            INSERT INTO recurring_purchase_bill_templates (id, firm_id, client_id, vendor_id, title, frequency, start_date, next_run_date) VALUES ('{RBILL}', '{F}', '{C}', '{VENDOR}', 't', 'monthly', '2026-06-01', '2026-06-01');
            INSERT INTO bank_statements (id, firm_id, client_id, bank_name, statement_from, statement_to) VALUES ('{STMT}', '{F}', '{C}', 'B', '2026-04-01', '2026-04-30');
            INSERT INTO bank_transactions (id, statement_id, firm_id, client_id, transaction_date, description, debit_paise) VALUES ('{TXN}', '{STMT}', '{F}', '{C}', '2026-04-02', 'Rent', 1000);
            INSERT INTO payroll_employees (id, firm_id, client_id, name) VALUES ('{PERSON}', '{F}', '{C}', 'Asha');
            INSERT INTO payroll_runs (id, firm_id, client_id, month) VALUES ('{RUN}', '{F}', '{C}', '2026-06');
        """)
        assert seed.returncode == 0, seed.stderr
        yield dsn
    finally:
        _psql(f"{admin} dbname=postgres", f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE);')


def _note(dsn: str, table: str, lines: list) -> subprocess.CompletedProcess:
    """A note saved the way the API saves its first draft: through `numbered_document_atomic`, as the server."""
    header, number, day, party, party_id, fk = NOTES[table]
    row = {"firm_id": F, "client_id": C, party: party_id, number: f"N-{uuid.uuid4().hex[:8]}", day: "2026-06-10", "status": "draft", "taxable_amount_paise": 100, "total_paise": 100}
    return _psql(dsn, f"""SET ROLE service_role;
        SELECT public.numbered_document_atomic('{header}', $j${json.dumps(row)}$j$::jsonb, '{table}', $j${json.dumps(lines)}$j$::jsonb, '{fk}') ->> 'id';""")


def _line(centre: str | None, **more) -> dict:
    return {"description": "x", "hsn_sac": "9988", "quantity": 1, "rate_paise": 100, "gst_rate_bps": 0, "taxable_amount_paise": 100, "cgst_paise": 0, "sgst_paise": 0,
            "igst_paise": 0, "line_total_paise": 100, "cost_centre_id": centre, **more}


def test_everything_that_names_a_centre_is_guarded_or_is_held_by_a_rule_of_its_own(db):
    named = set(_one(db, "SELECT DISTINCT conrelid::regclass FROM pg_constraint WHERE contype = 'f' AND confrelid = 'public.cost_centres'::regclass;").split())
    guarded = set(_one(db, "SELECT tgrelid::regclass FROM pg_trigger WHERE tgname = 'row_cost_centre_is_its_clients';").split())
    assert guarded == {*ROWS, *NOTES} and named - guarded == set(ELSEWHERE)


@pytest.mark.parametrize("table", sorted(ROWS))
def test_a_row_names_a_centre_of_its_own_client_and_no_others(db, table):
    columns, values = ROWS[table]

    def insert(centre: str) -> subprocess.CompletedProcess:
        return _psql(db, f"INSERT INTO public.{table} ({columns}, cost_centre_id) VALUES ({values}, {centre}) RETURNING id;")
    kept = insert(f"'{WORKS}'")
    assert kept.returncode == 0, kept.stderr
    assert WORDS in insert(f"'{THEIRS}'").stderr
    row = kept.stdout.strip()
    assert WORDS in _psql(db, f"UPDATE public.{table} SET cost_centre_id = '{THEIRS}' WHERE id = '{row}';").stderr
    assert _psql(db, f"UPDATE public.{table} SET cost_centre_id = NULL WHERE id = '{row}';").returncode == 0


@pytest.mark.parametrize("table", sorted(NOTES))
def test_a_notes_first_save_keeps_each_lines_centre_and_refuses_another_clients(db, table):
    fk = NOTES[table][5]
    blocked = {"itc_eligible": False, "blocked_credit_reason": "motor_vehicle"} if NOTES[table][3] == "vendor_id" else {}
    saved = _note(db, table, [_line(WORKS, **blocked), _line(None)])
    assert saved.returncode == 0, saved.stderr
    held = f"SELECT string_agg(coalesce(cost_centre_id::text, 'none'), ',' ORDER BY cost_centre_id NULLS LAST) FROM public.{table} WHERE {fk} = '{saved.stdout.strip()}';"
    assert _one(db, held) == f"{WORKS},none"
    if blocked:
        assert _one(db, f"SELECT blocked_credit_reason FROM public.{table} WHERE cost_centre_id = '{WORKS}';") == "motor_vehicle", "the mark the function kept before is lost"
    assert WORDS in _note(db, table, [_line(THEIRS)]).stderr


def _split(dsn: str, *centres: str | None) -> subprocess.CompletedProcess:
    parts = [{"account_id": RENT, "amount_paise": 1000 // len(centres), "gst_rate_bps": 0, "cost_centre_id": centre} for centre in centres]
    return _psql(dsn, f"SELECT public.replace_bank_transaction_splits('{F}', '{TXN}', '{json.dumps(parts)}'::jsonb, NULL);")


def test_the_parts_of_a_bank_line_keep_their_centres_and_their_gst(db):
    saved = _split(db, WORKS, None)
    assert saved.returncode == 0, saved.stderr
    assert _one(db, "SELECT string_agg(coalesce(cost_centre_id::text, 'none') || '/' || gst_rate_bps, ' ' ORDER BY sequence_no) FROM bank_transaction_splits;") == f"{WORKS}/0 none/0"
    assert WORDS in _split(db, WORKS, THEIRS).stderr
    assert _one(db, "SELECT count(*) FROM bank_transaction_splits;") == "2", "the parts before a refused save did not stand"


def test_a_centre_taken_away_leaves_the_line_with_none(db):
    _one(db, f"INSERT INTO public.purchase_bill_lines (bill_id, {_LINE[0]}, cost_centre_id) VALUES ('{BILL}', {_LINE[1]}, '{WORKS}');")
    _one(db, f"DELETE FROM public.cost_centres WHERE id = '{WORKS}';")
    assert _one(db, "SELECT count(*) FROM public.purchase_bill_lines WHERE cost_centre_id IS NULL;") == "1"


@pytest.mark.parametrize("function", ["guard_cost_centre(regclass, regclass, text)", "assert_row_names_a_cost_centre_of_its_client()"])
def test_neither_function_is_for_somebody_signed_in(db, function):
    assert _one(db, f"SELECT has_function_privilege('authenticated', 'public.{function}', 'EXECUTE') OR has_function_privilege('anon', 'public.{function}', 'EXECUTE');") == "f"


def test_it_runs_twice_and_its_rollback_puts_the_tables_and_both_functions_back(db):
    columns = "SELECT count(*) FROM information_schema.columns WHERE table_schema = 'public' AND column_name = 'cost_centre_id' AND table_name NOT LIKE 'cost_centre%' AND table_name <> 'journal_lines';"
    names = "SELECT count(*) FROM pg_proc WHERE proname IN ('numbered_document_atomic__unguarded', 'replace_bank_transaction_splits') AND prosrc LIKE '%cost_centre_id%';"
    assert _run_file(db, _file(False)).returncode == 0
    before = (_one(db, columns), _one(db, names))
    assert before == (str(len(ROWS) + len(NOTES)), "2")
    for _ in range(2):
        out = _run_file(db, _file(True))
        assert out.returncode == 0, out.stderr
    assert (_one(db, columns), _one(db, names)) == ("0", "0")
    assert _note(db, "credit_note_lines", [{k: v for k, v in _line(None).items() if k != "cost_centre_id"}]).returncode == 0, "the function put back does not save a note"
    assert _split(db, None, None).returncode == 0, "the function put back does not save the parts"
    assert _run_file(db, _file(False)).returncode == 0 and (_one(db, columns), _one(db, names)) == before

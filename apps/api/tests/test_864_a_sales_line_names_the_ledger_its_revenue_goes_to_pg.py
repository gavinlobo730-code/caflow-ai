"""Migration 864 on real PostgreSQL (POST-B-177).

WHAT IS PROVEN HERE
    * A sales invoice line, a sales credit or debit note line and a catalogue item may name a ledger of their own client or one their firm
      keeps for every client, or none; another client's and another firm's are refused on insert and on update.
    * A note's FIRST save, which goes through the numbering function's fixed column list, keeps the ledger; the purchase notes, whose line
      tables do not have the column, still save through the same function; a draft's later save keeps it too.
    * The migration runs twice, and its rollback puts the function and the tables back.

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

MIGRATIONS = Path(__file__).resolve().parents[1] / "migrations"
_ADMIN = os.environ.get("HARNESS_PG")
pytestmark = pytest.mark.skipif(not _ADMIN or shutil.which("psql") is None, reason="needs HARNESS_PG and psql on PATH")

P = "86400000-0000-0000-0000-0000000000"
F, G, C, D, CG = f"{P}f1", f"{P}f2", f"{P}c1", f"{P}c2", f"{P}c3"
EXPORT, SHARED, OTHERS, STRANGERS = f"{P}a1", f"{P}a2", f"{P}a3", f"{P}a4"
CUSTOMER, VENDOR, INVOICE = f"{P}b1", f"{P}b2", f"{P}d1"
WORDS = "another client or firm"
#: table -> (its document's table, the column that points at it)
LINES = {"client_sales_invoice_lines": ("client_sales_invoices", "sales_invoice_id"),
         "credit_note_lines": ("credit_notes", "credit_note_id"),
         "sales_debit_note_lines": ("sales_debit_notes", "debit_note_id")}


def _file(rollback: bool) -> Path:
    return next(p for p in sorted(MIGRATIONS.glob("864_*.sql")) if ("rollback" in p.name) == rollback)


def _psql(dsn: str, sql: str) -> subprocess.CompletedProcess:
    return subprocess.run(["psql", dsn, "-X", "-q", "-tA", "-v", "ON_ERROR_STOP=1", "-f", "-"], input=sql, capture_output=True, text=True)


def _one(dsn: str, sql: str) -> str:
    out = _psql(dsn, sql)
    assert out.returncode == 0, out.stderr
    return out.stdout.strip()


def _run_file(dsn: str, path: Path) -> subprocess.CompletedProcess:
    return subprocess.run(["psql", dsn, "-X", "-q", "-v", "ON_ERROR_STOP=1", "-f", str(path)], capture_output=True, text=True)


def _line(account: str | None) -> dict:
    return {"description": "Goods sold abroad", "hsn_sac": "9988", "quantity": 1, "rate_paise": 1_000_00, "gst_rate_bps": 0,
            "taxable_amount_paise": 1_000_00, "cgst_paise": 0, "sgst_paise": 0, "igst_paise": 0, "line_total_paise": 1_000_00,
            "income_account_id": account}


def _note(dsn: str, header: str, lines_table: str, number: str, date_column: str, party: str, party_id: str, fk: str, lines: list) -> str:
    """A note saved the way the API saves its first draft: through `numbered_document_atomic`, as the server."""
    row = {"firm_id": F, "client_id": C, party: party_id, number: f"N-{uuid.uuid4().hex[:8]}", date_column: "2026-06-10", "status": "draft",
           "taxable_amount_paise": 1_000_00, "total_paise": 1_000_00}
    return _one(dsn, f"""SET ROLE service_role;
        SELECT public.numbered_document_atomic('{header}', $j${json.dumps(row)}$j$::jsonb, '{lines_table}', $j${json.dumps(lines)}$j$::jsonb,
                                               '{fk}') ->> 'id';""")


@pytest.fixture()
def db(pg_template):
    admin = _ADMIN.strip()
    name = f"m864_{uuid.uuid4().hex[:12]}"
    if _psql(f"{admin} dbname=postgres", f'CREATE DATABASE "{name}" TEMPLATE "{pg_template.name}";').returncode != 0:
        pytest.skip("could not create throwaway db")
    dsn = f"{admin} dbname={name}"
    try:
        assert _file(False).name not in pg_template.failed, "migration 864 did not apply, so everything below would pass vacuously"
        seed = _psql(dsn, f"""
            INSERT INTO firms (id, name, email) VALUES ('{F}', 'F864', 'f864@t.in'), ('{G}', 'G864', 'g864@t.in');
            INSERT INTO clients (id, firm_id, client_name, entity_type) VALUES ('{C}', '{F}', 'C', 'Private Limited'),
                ('{D}', '{F}', 'D', 'Private Limited'), ('{CG}', '{G}', 'CG', 'Private Limited');
            INSERT INTO chart_of_accounts (id, firm_id, client_id, account_code, account_name, account_type) VALUES
                ('{EXPORT}', '{F}', '{C}', '4002', 'Export Sales', 'Revenue'), ('{SHARED}', '{F}', NULL, '4001', 'Sales Revenue', 'Revenue'),
                ('{OTHERS}', '{F}', '{D}', '4002', 'Export Sales', 'Revenue'), ('{STRANGERS}', '{G}', NULL, '4001', 'Sales', 'Revenue');
            INSERT INTO customers (id, firm_id, client_id, name) VALUES ('{CUSTOMER}', '{F}', '{C}', 'Buyer');
            INSERT INTO vendors (id, firm_id, client_id, name) VALUES ('{VENDOR}', '{F}', '{C}', 'Seller');
            INSERT INTO client_sales_invoices (id, firm_id, client_id, customer_id, invoice_no, invoice_date, status, taxable_amount_paise, total_paise)
                VALUES ('{INVOICE}', '{F}', '{C}', '{CUSTOMER}', 'INV-1', '2026-06-01', 'draft', 100000, 100000);
        """)
        assert seed.returncode == 0, seed.stderr
        yield dsn
    finally:
        _psql(f"{admin} dbname=postgres", f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE);')


def _document(dsn: str, lines_table: str) -> str:
    if lines_table == "client_sales_invoice_lines":
        return INVOICE
    header = LINES[lines_table][0]
    number, day = ("credit_note_no", "credit_note_date") if header == "credit_notes" else ("debit_note_no", "debit_note_date")
    return _note(dsn, header, lines_table, number, day, "customer_id", CUSTOMER, LINES[lines_table][1], [])


@pytest.mark.parametrize("table", sorted(LINES))
def test_a_line_names_a_ledger_of_its_own_client_or_of_its_firm_and_no_other(db, table):
    doc, fk = _document(db, table), LINES[table][1]

    def insert(account: str) -> subprocess.CompletedProcess:
        return _psql(db, f"INSERT INTO public.{table} ({fk}, description, quantity, rate_paise, gst_rate_bps, taxable_amount_paise, "
                         f"line_total_paise, income_account_id) VALUES ('{doc}', 'x', 1, 1, 0, 1, 1, {account});")
    for account in (f"'{EXPORT}'", f"'{SHARED}'", "NULL"):
        out = insert(account)
        assert out.returncode == 0, out.stderr
    for account in (OTHERS, STRANGERS):
        assert WORDS in insert(f"'{account}'").stderr
        assert WORDS in _psql(db, f"UPDATE public.{table} SET income_account_id = '{account}' WHERE {fk} = '{doc}';").stderr
    assert _one(db, f"SELECT count(*) FROM public.{table} WHERE {fk} = '{doc}';") == "3"


def test_an_item_names_a_ledger_of_its_own_client_or_of_its_firm_and_no_other(db):
    def insert(name: str, account: str) -> subprocess.CompletedProcess:
        return _psql(db, f"INSERT INTO public.service_catalogue (firm_id, client_id, name, kind, income_account_id) "
                         f"VALUES ('{F}', '{C}', '{name}', 'service', '{account}');")
    assert insert("a", EXPORT).returncode == 0 and insert("b", SHARED).returncode == 0
    assert WORDS in insert("c", OTHERS).stderr and WORDS in insert("d", STRANGERS).stderr
    assert WORDS in _psql(db, f"UPDATE public.service_catalogue SET income_account_id = '{OTHERS}' WHERE name = 'a';").stderr


@pytest.mark.parametrize("header, table, number, day, fk", [
    ("credit_notes", "credit_note_lines", "credit_note_no", "credit_note_date", "credit_note_id"),
    ("sales_debit_notes", "sales_debit_note_lines", "debit_note_no", "debit_note_date", "debit_note_id")])
def test_a_sales_notes_first_save_and_its_later_save_keep_the_ledger(db, header, table, number, day, fk):
    note = _note(db, header, table, number, day, "customer_id", CUSTOMER, fk, [_line(EXPORT), _line(None)])
    held = f"SELECT string_agg(coalesce(income_account_id::text, 'none'), ',' ORDER BY income_account_id NULLS LAST) FROM public.{table} WHERE {fk} = '{note}';"
    assert _one(db, held) == f"{EXPORT},none"
    kind = "credit_note" if header == "credit_notes" else "sales_debit_note"
    _one(db, f"""SET ROLE service_role; SELECT public.replace_draft_document_lines('{kind}', '{note}', '{F}', $j${json.dumps([_line(SHARED)])}$j$::jsonb);""")
    assert _one(db, held) == SHARED


@pytest.mark.parametrize("header, table, number, day, fk", [
    ("debit_notes", "debit_note_lines", "debit_note_no", "debit_note_date", "debit_note_id"),
    ("purchase_credit_notes", "purchase_credit_note_lines", "credit_note_no", "credit_note_date", "credit_note_id")])
def test_a_purchase_note_still_saves_and_keeps_its_blocked_mark(db, header, table, number, day, fk):
    line = {**_line(None), "itc_eligible": False, "blocked_credit_reason": "motor_vehicle"}
    note = _note(db, header, table, number, day, "vendor_id", VENDOR, fk, [line])
    assert _one(db, f"SELECT itc_eligible, blocked_credit_reason FROM public.{table} WHERE {fk} = '{note}';") == "f|motor_vehicle"


def test_it_runs_twice_and_its_rollback_puts_the_tables_and_the_function_back(db):
    assert _run_file(db, _file(False)).returncode == 0
    note = _note(db, "credit_notes", "credit_note_lines", "credit_note_no", "credit_note_date", "customer_id", CUSTOMER, "credit_note_id", [_line(EXPORT)])
    assert _one(db, f"SELECT income_account_id FROM public.credit_note_lines WHERE credit_note_id = '{note}';") == EXPORT
    out = _run_file(db, _file(True))
    assert out.returncode == 0, out.stderr
    left = "SELECT count(*) FROM information_schema.columns WHERE table_schema = 'public' AND column_name = 'income_account_id';"
    assert _one(db, left) == "0"
    assert _one(db, "SELECT count(*) FROM pg_trigger WHERE tgname LIKE 'row_ledger_account_income_account_id%';") == "0"
    _note(db, "credit_notes", "credit_note_lines", "credit_note_no", "credit_note_date", "customer_id", CUSTOMER, "credit_note_id", [_line(None)])
    assert _run_file(db, _file(False)).returncode == 0 and _one(db, left) == "4"

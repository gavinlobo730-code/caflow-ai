"""Migration 793: each of the seven documents a GST return reads names the client's GST registration it was issued or received
under, and the database refuses a registration that is not the client's own (POST-B-091).

THE RULES UNDER TEST, against a database built from every migration, on every one of the seven tables
    * no registration named (NULL) is the client's main one, and is accepted: every document written before 793 is such a document;
    * the client's main GSTIN (`clients.gstin`) and its additional registrations (`client_gst_registrations`) are accepted;
    * another client's GSTIN, a well-shaped GSTIN nobody holds, and a withdrawn registration are refused, by the trigger, in words;
    * a value that is not a GSTIN's shape is refused by the column's CHECK;
    * changing a document to another client's GSTIN is refused, while saving an old document again is not, even when the client has
      since corrected its main GSTIN (the trigger asks only when the value is written or changed, and a save that sets it to what it
      already was is not a change);
    * the migration runs twice, and its rollback removes the columns, the triggers and the function.

Runs only when HARNESS_PG is set + psql on PATH; skips in the mock-mode job.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import uuid
from pathlib import Path

import pytest

API_ROOT = Path(__file__).resolve().parents[1]
_STEM = "793_a_document_names_the_gst_registration_it_was_issued_or_received_under"
MIGRATION = API_ROOT / "migrations" / f"{_STEM}.sql"
ROLLBACK = API_ROOT / "migrations" / f"{_STEM}_rollback.sql"
_ADMIN = os.environ.get("HARNESS_PG")

pytestmark = pytest.mark.skipif(not _ADMIN or shutil.which("psql") is None, reason="requires HARNESS_PG + psql")

FIRM = "79300000-0000-0000-0000-000000000001"
CLIENT, OTHER_CLIENT = "79300000-1111-0000-0000-000000000001", "79300000-1111-0000-0000-000000000002"
CUSTOMER, VENDOR = "79300000-2222-0000-0000-000000000001", "79300000-3333-0000-0000-000000000001"

MAIN = "27AAPFU0939F1ZV"            # the client's main registration (Maharashtra), on `clients.gstin`
SECOND = "29AAPFU0939F1ZR"          # its additional registration (Karnataka)
WITHDRAWN = "33AAPFU0939F1ZS"       # an additional registration recorded in error and withdrawn (Tamil Nadu)
OTHERS = "27AAACB1234B1ZM"          # the other client's main registration
NOBODYS = "24AAPFU0939F1ZX"         # well-shaped, held by no client

# Each table with the columns a row needs (the NOT NULL ones without a default, read off a migration-built database).
TABLES = {
    "client_sales_invoices": "customer_id, invoice_no, invoice_date",
    "credit_notes": "customer_id, credit_note_no, credit_note_date",
    "sales_debit_notes": "customer_id, debit_note_no, debit_note_date",
    "receipts": "customer_id, receipt_no, receipt_date",
    "purchase_bills": "vendor_id, bill_date",
    "purchase_credit_notes": "vendor_id, credit_note_date",
    "debit_notes": "vendor_id, debit_note_date",
}


def _party_values(table: str, n: int) -> str:
    if "customer_id" in TABLES[table]:
        return f"'{CUSTOMER}', 'D-{n}', DATE '2026-11-15'"
    return f"'{VENDOR}', DATE '2026-11-15'"


def _psql(dsn: str, sql: str, tuples: bool = False) -> subprocess.CompletedProcess:
    args = ["psql", dsn, "-v", "ON_ERROR_STOP=1", "-X", "-q"] + (["-tA"] if tuples else [])
    return subprocess.run(args + ["-c", sql], capture_output=True, text=True)


def _ok(dsn: str, sql: str) -> None:
    r = _psql(dsn, sql)
    assert r.returncode == 0, r.stderr


def _val(dsn: str, sql: str) -> str:
    r = _psql(dsn, sql, tuples=True)
    assert r.returncode == 0, r.stderr
    return r.stdout.strip()


def _run_file(dsn: str, path: Path) -> subprocess.CompletedProcess:
    return subprocess.run(["psql", dsn, "-v", "ON_ERROR_STOP=1", "-X", "-q", "-f", str(path)], capture_output=True, text=True)


_N = iter(range(1, 10_000))


def _insert(dsn: str, table: str, gstin: str | None, *, client: str = CLIENT) -> subprocess.CompletedProcess:
    value = "NULL" if gstin is None else f"'{gstin}'"
    n = next(_N)
    return _psql(dsn, f"INSERT INTO public.{table} (id, firm_id, client_id, {TABLES[table]}, registration_gstin) "
                      f"VALUES ('{uuid.UUID(int=n)}', '{FIRM}', '{client}', {_party_values(table, n)}, {value});")


@pytest.fixture()
def dsn(pg_template):
    admin = _ADMIN.strip()
    name = f"e793_{uuid.uuid4().hex[:12]}"
    admin_dsn = f"{admin} dbname=postgres"
    if _psql(admin_dsn, f'CREATE DATABASE "{name}" TEMPLATE "{pg_template.name}";').returncode != 0:
        pytest.skip("could not create throwaway db")
    d = f"{admin} dbname={name}"
    try:
        assert f"{_STEM}.sql" not in pg_template.failed, "migration 793 did not apply, so everything below would pass vacuously"
        _ok(d, f"""
            INSERT INTO firms (id, name, email) VALUES ('{FIRM}', 'F', 'f@t.in');
            INSERT INTO clients (id, firm_id, client_name, entity_type, pan, gstin)
            VALUES ('{CLIENT}', '{FIRM}', 'C1', 'Private Limited', 'AAPFU0939F', '{MAIN}'),
                   ('{OTHER_CLIENT}', '{FIRM}', 'C2', 'Private Limited', 'AAACB1234B', '{OTHERS}');
            INSERT INTO client_gst_registrations (firm_id, client_id, gstin, state_code, deleted_at)
            VALUES ('{FIRM}', '{CLIENT}', '{SECOND}', '29', NULL), ('{FIRM}', '{CLIENT}', '{WITHDRAWN}', '33', now());
            INSERT INTO customers (id, firm_id, client_id, name) VALUES ('{CUSTOMER}', '{FIRM}', '{CLIENT}', 'Buyer');
            INSERT INTO vendors (id, firm_id, client_id, name) VALUES ('{VENDOR}', '{FIRM}', '{CLIENT}', 'Seller');
        """)
        yield d
    finally:
        _psql(admin_dsn, f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE);')


@pytest.mark.parametrize("table", sorted(TABLES))
def test_the_clients_own_registrations_are_accepted_and_none_named_is_the_main_one(dsn, table):
    for gstin in (None, MAIN, SECOND):
        r = _insert(dsn, table, gstin)
        assert r.returncode == 0, (table, gstin, r.stderr)
    assert _val(dsn, f"SELECT count(*) FROM public.{table} WHERE registration_gstin IS NULL") == "1"


@pytest.mark.parametrize("table", sorted(TABLES))
def test_a_registration_that_is_not_the_clients_own_is_refused_in_words(dsn, table):
    for gstin in (OTHERS, NOBODYS, WITHDRAWN):
        r = _insert(dsn, table, gstin)
        assert r.returncode != 0, (table, gstin)
        assert f"The GSTIN {gstin} is not a registration of this client" in r.stderr, r.stderr
    assert _val(dsn, f"SELECT count(*) FROM public.{table}") == "0"


@pytest.mark.parametrize("table", sorted(TABLES))
def test_a_value_that_is_not_a_gstins_shape_is_refused_by_the_column(dsn, table):
    """The trigger refuses a malformed value first (it runs before the CHECK, and nobody holds such a GSTIN), so the CHECK is proved
    with the trigger switched off: it is what still holds if the trigger is ever dropped."""
    for bad in ("27aapfu0939f1zv", "27AAPFU0939F1Z", "", " 27AAPFU0939F1ZV"):
        assert _insert(dsn, table, bad).returncode != 0, (table, bad)
        n = next(_N)
        r = _psql(dsn, f"BEGIN; ALTER TABLE public.{table} DISABLE TRIGGER the_registration_a_document_names_is_its_clients_own; "
                       f"INSERT INTO public.{table} (id, firm_id, client_id, {TABLES[table]}, registration_gstin) "
                       f"VALUES ('{uuid.UUID(int=n)}', '{FIRM}', '{CLIENT}', {_party_values(table, n)}, '{bad}'); COMMIT;")
        assert r.returncode != 0 and f"{table}_registration_gstin_shape" in r.stderr, (table, bad, r.stderr)
    with_trigger_off = _psql(dsn, f"BEGIN; ALTER TABLE public.{table} DISABLE TRIGGER the_registration_a_document_names_is_its_clients_own; "
                                  f"INSERT INTO public.{table} (id, firm_id, client_id, {TABLES[table]}, registration_gstin) "
                                  f"VALUES ('{uuid.UUID(int=next(_N))}', '{FIRM}', '{CLIENT}', {_party_values(table, 0)}, "
                                  f"'{NOBODYS}'); ROLLBACK;")
    assert with_trigger_off.returncode == 0, "the CHECK refused a well-shaped GSTIN, so it is not a shape check"


@pytest.mark.parametrize("table", sorted(TABLES))
def test_a_change_to_another_clients_gstin_is_refused_and_an_old_document_stays_editable(dsn, table):
    assert _insert(dsn, table, MAIN).returncode == 0
    moved = _psql(dsn, f"UPDATE public.{table} SET registration_gstin = '{OTHERS}'")
    assert moved.returncode != 0 and "is not a registration of this client" in moved.stderr, moved.stderr
    # The client corrects its main GSTIN; the document keeps the number it was issued under and stays editable.
    _ok(dsn, f"UPDATE public.clients SET gstin = '27AAPFU0939F2ZU' WHERE id = '{CLIENT}'")
    _ok(dsn, f"UPDATE public.{table} SET registration_gstin = registration_gstin")   # a whole-row save names the column
    _ok(dsn, f"UPDATE public.{table} SET firm_id = firm_id")
    assert _val(dsn, f"SELECT registration_gstin FROM public.{table}") == MAIN


def test_the_migration_runs_twice_and_its_rollback_removes_what_it_added(dsn):
    assert _run_file(dsn, MIGRATION).returncode == 0
    undone = _run_file(dsn, ROLLBACK)
    assert undone.returncode == 0, undone.stderr
    # Counted on the seven tables this migration adds it to: migration 794 gives `gstr2a_records` a column of the same name, which
    # this rollback rightly leaves alone.
    names = ", ".join(f"'{t}'" for t in TABLES)
    assert _val(dsn, "SELECT count(*) FROM information_schema.columns WHERE table_schema = 'public' "
                     f"AND column_name = 'registration_gstin' AND table_name IN ({names})") == "0"
    assert _val(dsn, "SELECT to_regprocedure('public.a_document_names_one_of_its_clients_registrations()') IS NULL") == "t"
    again = _run_file(dsn, MIGRATION)
    assert again.returncode == 0, again.stderr
    assert _val(dsn, "SELECT count(*) FROM pg_trigger WHERE tgname = 'the_registration_a_document_names_is_its_clients_own' "
                     "AND NOT tgisinternal") == str(len(TABLES))

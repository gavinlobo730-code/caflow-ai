"""Migration 876 on real PostgreSQL (POST-B-199, POST-B-202, POST-B-205, POST-B-209): a charge line, documents kept with an invoice, customer groups,
and interest on a debit note.

WHAT IS PROVEN HERE
    * a line of an invoice or of a note against one is an ordinary one or one of four kinds of charge, a note's first save keeps it, and what stood
      before is ordinary;
    * an invoice's documents are a list of at most twenty (that they freeze when it is issued is `test_541`'s, which classifies the column);
    * a group's list and a customer's group are of the same client, names are one per client whatever their case, and deleting a list or a group leaves
      the group or the customer with none;
    * no signed-in session holds a privilege on a group: the API's own client is the one door;
    * an interest claim is on an invoice or a debit note and never on both, and a note deleted leaves the claim naming nothing, which releases it;
    * the migration runs twice, rolls back twice and applies again.

Runs only when HARNESS_PG is set and psql is on PATH, like every *_pg test.
"""
from __future__ import annotations

import json

import pytest

from domain.gst.other_charges import KINDS
from tests.test_591_an_assets_place_and_keeper_have_a_dated_history_pg import (  # noqa: F401  (dsn is the fixture)
    API_ROOT, CLIENT_A, CLIENT_B, FIRM, _ok, _psql, _run, _val, dsn, pytestmark)

MIGRATION = next(p for p in API_ROOT.glob("migrations/876_*.sql") if "rollback" not in p.name)
ROLLBACK = next(API_ROOT.glob("migrations/876_*_rollback.sql"))
CUSTOMER, INVOICE, LINE, NOTE, CLAIM, LIST, GROUP, THEIR_LIST, MADE = (f"87600000-0000-0000-0000-00000000000{n}" for n in range(1, 10))


@pytest.fixture
def sales(dsn):  # noqa: F811
    _ok(dsn, f"""SET session_replication_role = replica;
        INSERT INTO customers (id, firm_id, client_id, name) VALUES ('{CUSTOMER}', '{FIRM}', '{CLIENT_A}', 'Customer 876');
        INSERT INTO client_sales_invoices (id, firm_id, client_id, customer_id, invoice_no, invoice_date, status) VALUES
            ('{INVOICE}', '{FIRM}', '{CLIENT_A}', '{CUSTOMER}', 'S-876', '2026-06-10', 'draft'),
            ('{MADE}', '{FIRM}', '{CLIENT_A}', '{CUSTOMER}', 'S-877', '2026-09-10', 'draft');
        INSERT INTO client_sales_invoice_lines (id, sales_invoice_id, description, quantity, rate_paise) VALUES ('{LINE}', '{INVOICE}', 'Rods', 1, 100);
        INSERT INTO sales_debit_notes (id, firm_id, client_id, customer_id, debit_note_no, debit_note_date, status, sales_invoice_id) VALUES
            ('{NOTE}', '{FIRM}', '{CLIENT_A}', '{CUSTOMER}', 'D-876', '2026-09-10', 'draft', '{INVOICE}');
        INSERT INTO late_interest_charges (id, firm_id, client_id, customer_id, sales_invoice_id, period_from, period_to, days, outstanding_paise,
                                           rate_bps, grace_days, day_count, interest_paise) VALUES
            ('{CLAIM}', '{FIRM}', '{CLIENT_A}', '{CUSTOMER}', '{INVOICE}', '2026-07-10', '2026-09-10', 62, 100, 1800, 0, 'actual/365', 3);
        INSERT INTO price_lists (id, firm_id, client_id, name) VALUES ('{LIST}', '{FIRM}', '{CLIENT_A}', 'Dealer'), ('{THEIR_LIST}', '{FIRM}', '{CLIENT_B}', 'Theirs');""")
    return dsn


def _refused(r, words):
    assert r.returncode != 0 and words in r.stderr, r.stderr or "it was accepted"


def _group(d, name="Wholesale", price_list=f"'{LIST}'", client=CLIENT_A, gid=GROUP):
    return _psql(d, f"INSERT INTO customer_groups (id, firm_id, client_id, name, price_list_id) VALUES ('{gid}', '{FIRM}', '{client}', '{name}', {price_list});")


def test_a_line_is_ordinary_or_one_of_the_codes_four_charges(sales):
    assert _val(sales, f"SELECT charge_kind IS NULL FROM client_sales_invoice_lines WHERE id = '{LINE}'") == "t"
    for kind in KINDS:
        _ok(sales, f"UPDATE client_sales_invoice_lines SET charge_kind = '{kind}' WHERE id = '{LINE}';")
    _refused(_psql(sales, f"UPDATE client_sales_invoice_lines SET charge_kind = 'demurrage' WHERE id = '{LINE}';"), "charge_kind_is_known")


@pytest.mark.parametrize("table, fk, lines", [("credit_notes", "credit_note_id", "credit_note_lines"), ("sales_debit_notes", "debit_note_id", "sales_debit_note_lines")])
def test_a_notes_first_save_keeps_the_charge_beside_the_ledger_of_864(sales, table, fk, lines):
    head = json.dumps({"id": MADE, "firm_id": FIRM, "client_id": CLIENT_A, "customer_id": CUSTOMER, f"{'credit' if table[0] == 'c' else 'debit'}_note_no": "N-876",
                       f"{'credit' if table[0] == 'c' else 'debit'}_note_date": "2026-07-10"})
    body = json.dumps([{"description": "Rods", "quantity": 1, "rate_paise": 100, "charge_kind": None}, {"description": "Freight", "quantity": 1, "rate_paise": 40, "charge_kind": "freight"}])
    _ok(sales, f"SELECT public.numbered_document_atomic__unguarded('{table}', '{head}'::jsonb, '{lines}', '{body}'::jsonb, '{fk}');")
    assert _val(sales, f"SELECT string_agg(description || '=' || coalesce(charge_kind, '-'), ',' ORDER BY rate_paise DESC) FROM {lines} WHERE {fk} = '{MADE}'") == "Rods=-,Freight=freight"
    _refused(_psql(sales, f"UPDATE {lines} SET charge_kind = 'demurrage' WHERE {fk} = '{MADE}';"), "charge_kind_is_known")


def test_an_invoices_documents_are_a_short_list(sales):
    assert _val(sales, f"SELECT attachments FROM client_sales_invoices WHERE id = '{INVOICE}'") == "[]"
    put = lambda value: _psql(sales, f"UPDATE client_sales_invoices SET attachments = {value} WHERE id = '{INVOICE}';")  # noqa: E731
    assert put("'[{\"name\": \"PO\", \"url\": \"https://a.example/po\"}]'").returncode == 0
    for wrong in ("'{}'", "'null'", "(SELECT jsonb_agg(n) FROM generate_series(1, 21) n)"):
        _refused(put(wrong), "attachments_is_a_short_list")


def test_a_group_and_its_list_and_its_customers_are_of_one_client(sales):
    assert _group(sales).returncode == 0
    _refused(_group(sales, name=" WHOLESALE ", gid=MADE), "uq_customer_groups_client_name")
    _refused(_group(sales, name="Other", price_list=f"'{THEIR_LIST}'", gid=MADE), "customer_groups_list_is_this_clients")
    assert _group(sales, name="Wholesale", price_list="NULL", client=CLIENT_B, gid=THEIR_LIST).returncode == 0
    _refused(_psql(sales, f"UPDATE customers SET customer_group_id = '{THEIR_LIST}' WHERE id = '{CUSTOMER}';"), "customers_group_is_this_clients")
    _ok(sales, f"UPDATE customers SET customer_group_id = '{GROUP}' WHERE id = '{CUSTOMER}';")
    _ok(sales, f"DELETE FROM price_lists WHERE id = '{LIST}';")
    assert _val(sales, f"SELECT price_list_id IS NULL AND client_id IS NOT NULL FROM customer_groups WHERE id = '{GROUP}'") == "t"
    _ok(sales, f"DELETE FROM customer_groups WHERE id = '{GROUP}';")
    assert _val(sales, f"SELECT customer_group_id IS NULL AND client_id IS NOT NULL FROM customers WHERE id = '{CUSTOMER}'") == "t"


def test_no_signed_in_session_holds_a_privilege_on_a_group(sales):
    assert _val(sales, """SELECT count(*) FROM information_schema.role_table_grants
                           WHERE table_name = 'customer_groups' AND grantee IN ('anon', 'authenticated', 'PUBLIC')""") == "0"
    assert _val(sales, "SELECT relrowsecurity FROM pg_class WHERE oid = 'public.customer_groups'::regclass") == "t"


def test_a_claim_is_on_one_document_and_a_deleted_note_releases_it(sales):
    _ok(sales, f"UPDATE late_interest_charges SET interest_debit_note_id = '{NOTE}' WHERE id = '{CLAIM}';")
    _refused(_psql(sales, f"UPDATE late_interest_charges SET interest_invoice_id = '{MADE}' WHERE id = '{CLAIM}';"), "is_on_one_document")
    _ok(sales, f"DELETE FROM sales_debit_notes WHERE id = '{NOTE}';")
    assert _val(sales, f"SELECT interest_debit_note_id IS NULL FROM late_interest_charges WHERE id = '{CLAIM}'") == "t"


def test_the_migration_runs_twice_and_the_rollback_leaves_nothing_of_it(sales):
    _run(sales, MIGRATION)
    _run(sales, ROLLBACK)
    _run(sales, ROLLBACK)
    assert _val(sales, """SELECT count(*) FROM information_schema.columns WHERE table_schema = 'public' AND column_name IN
        ('charge_kind', 'customer_group_id', 'interest_debit_note_id') OR (table_name = 'client_sales_invoices' AND column_name = 'attachments')""") == "0"
    assert _val(sales, "SELECT to_regclass('public.customer_groups') IS NULL") == "t"
    _run(sales, MIGRATION)
    assert _group(sales).returncode == 0

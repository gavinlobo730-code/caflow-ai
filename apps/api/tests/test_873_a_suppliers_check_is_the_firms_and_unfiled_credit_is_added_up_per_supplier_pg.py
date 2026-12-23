"""Migration 873 on real PostgreSQL (POST-B-100, POST-B-101, POST-B-105).

WHAT IS PROVEN HERE
    * whether a supplier filed GSTR-3B is one answer a month for the FIRM, for a GSTIN and a month that have those shapes, and no signed-in
      session reads or writes it;
    * a register row names a supplier and a year only where it is a Rule 37A reversal, and then both;
    * a bill is judged by the reconciliation of the registration it was received under, once: a client with two registrations had each bill
      listed twice, and one registration's upload read the other's bills as not filed (616's body, restored by the rollback, shows it);
    * the supplier list adds up the clients in scope and no others, and leaves out what says nothing about a supplier: a month nobody
      reconciled, a bill recorded after its month was, a document the portal blocks, a bill the supplier filed in a later month;
    * a document number folds in SQL exactly as the reconciliation folds it in Python;
    * the migration runs twice, rolls back twice and applies again.

Runs only when HARNESS_PG is set and psql is on PATH, like every *_pg test.
"""
from __future__ import annotations

import json
import uuid

import pytest

from domain.gst.itc_matching import normalise_document_number
from tests.test_591_an_assets_place_and_keeper_have_a_dated_history_pg import (  # noqa: F401  (dsn is the fixture)
    API_ROOT, CLIENT_A, CLIENT_B, FIRM, PEOPLE, _ok, _psql, _refused_as, _run, _val, dsn, pytestmark)

MIGRATION = next(p for p in API_ROOT.glob("migrations/873_*.sql") if "rollback" not in p.name)
ROLLBACK = next(API_ROOT.glob("migrations/873_*_rollback.sql"))
T = "public.supplier_return_checks"
SUPPLIER, OTHER = "29AAAAA1111A1Z5", "27AAPFU0939F1ZV"
MAIN, SECOND = "27AAACA1234A1ZK", "29AAACA1234A1ZG"
VENDOR_A, VENDOR_B, VENDOR_X = (f"87300000-0000-0000-0000-0000000000{n:02d}" for n in (1, 2, 3))
BEFORE, RECONCILED_AT, AFTER = "2025-08-01 09:00:00+00", "2025-08-20 10:00:00+00", "2025-08-25 09:00:00+00"
WINDOW = "'2025-04-01', '2026-03-31'"


def _check(d, gstin=SUPPLIER, period="062025", filed=False, firm=FIRM):
    return _psql(d, f"INSERT INTO {T} (firm_id, supplier_gstin, return_period, gstr3b_filed, checked_on, checked_by) VALUES "
                    f"('{firm}', '{gstin}', '{period}', {str(filed).lower()}, '2026-10-10', '{PEOPLE['partner'][0]}');")


def _raw(d, sql):
    _ok(d, "SET session_replication_role = replica; " + sql)


def _reconcile(d, client, period, gstin=None):
    _raw(d, "INSERT INTO gstr2b_reconciliations (firm_id, client_id, return_period, reconciled_at, gstin) VALUES "
            f"('{FIRM}', '{client}', '{period}', '{RECONCILED_AT}', {repr(gstin) if gstin else 'NULL'});")


def _bill(d, client, vendor, number, day, *, tax=18_000, created=BEFORE, registration=None) -> str:
    bid = str(uuid.uuid4())
    _raw(d, "INSERT INTO purchase_bills (id, firm_id, client_id, vendor_id, bill_no, bill_date, status, taxable_amount_paise, igst_paise, total_paise, "
            f"net_payable_paise, created_at, registration_gstin) VALUES ('{bid}', '{FIRM}', '{client}', '{vendor}', '{number}', '{day}', 'received', 100000, "
            f"{tax}, {100000 + tax}, {100000 + tax}, '{created}', {repr(registration) if registration else 'NULL'});")
    return bid


def _document(d, client, period, number, *, bill=None, tax=18_000, avail="Y", gstin=SUPPLIER, day="2025-06-10"):
    _raw(d, "INSERT INTO gstr2a_records (id, firm_id, client_id, return_period, section, document_type, supplier_gstin, supplier_name, invoice_number, "
            "invoice_date, taxable_value_paise, igst_paise, cgst_paise, sgst_paise, cess_paise, purchase_bill_id, match_status, itc_available) VALUES "
            f"(gen_random_uuid(), '{FIRM}', '{client}', '{period}', 'b2b', 'invoice', '{gstin}', 'Acme', '{number}', '{day}', 100000, {tax}, 0, 0, 0, "
            f"{repr(bill) if bill else 'NULL'}, '{'matched' if bill else 'missing_in_books'}', '{avail}');")


def _view(d, clients=None, limit=50) -> dict:
    scope = "NULL" if clients is None else "ARRAY[" + ",".join(f"'{c}'" for c in clients) + "]::uuid[]"
    return json.loads(_val(d, f"SELECT public.supplier_reliability('{FIRM}', {scope}, {WINDOW}, {limit});"))


@pytest.fixture
def books(dsn):  # noqa: F811
    _raw(dsn, f"""UPDATE clients SET gstin = '{MAIN}' WHERE id = '{CLIENT_A}';
        INSERT INTO vendors (id, firm_id, client_id, name, gstin) VALUES ('{VENDOR_A}', '{FIRM}', '{CLIENT_A}', 'Acme', '{SUPPLIER}'),
            ('{VENDOR_B}', '{FIRM}', '{CLIENT_B}', 'Acme Traders', '{SUPPLIER}'), ('{VENDOR_X}', '{FIRM}', '{CLIENT_A}', 'No number', NULL);""")
    return dsn


# ── what the CA found ────────────────────────────────────────────────────────
def test_a_supplier_has_one_answer_a_month_for_the_firm(books):
    assert (r := _check(books)).returncode == 0, r.stderr
    twice = _check(books, filed=True)
    assert twice.returncode != 0 and "one_answer_a_month" in twice.stderr
    assert _check(books, period="072025").returncode == 0 and _check(books, gstin=OTHER).returncode == 0
    for bad in ({"period": "132025"}, {"period": "2025-06"}, {"gstin": "29AAAAA1111A1Z"}, {"gstin": "29aaaaa1111a1z5"}):
        r = _check(books, **{"period": "082025", **bad})
        assert r.returncode != 0 and "violates check constraint" in r.stderr, bad


def test_no_signed_in_session_reads_or_writes_an_answer(books):
    assert _check(books).returncode == 0
    for who in PEOPLE:
        for statement in (f"SELECT count(*) FROM {T}", f"UPDATE {T} SET gstr3b_filed = true", f"DELETE FROM {T}"):
            assert _refused_as(books, who, statement), (who, statement)


def test_a_register_row_names_a_supplier_only_on_a_rule_37a_reversal(books):
    def _row(ground, supplier, year):
        return _psql(books, "SET session_replication_role = replica; INSERT INTO itc_reversal_register (firm_id, client_id, kind, period, journal_entry_id, "
                            f"reason_code, igst_paise, supplier_gstin, availed_in_fy) VALUES ('{FIRM}', '{CLIENT_A}', 'reversal', '092026', gen_random_uuid(), "
                            f"'{ground}', 100, {supplier}, {year});")
    assert (r := _row("rule_37a", f"'{SUPPLIER}'", "'2025-26'")).returncode == 0, r.stderr
    assert (r := _row("rule_37a", "NULL", "NULL")).returncode == 0, r.stderr       # a row registered by hand, as before
    for ground, supplier, year in (("rule_37", f"'{SUPPLIER}'", "'2025-26'"), ("rule_37a", f"'{SUPPLIER}'", "NULL"), ("rule_37a", "NULL", "'2025-26'")):
        r = _row(ground, supplier, year)
        assert r.returncode != 0 and "supplier_is_rule_37a" in r.stderr, (ground, supplier, year)


# ── the bill's own registration ──────────────────────────────────────────────
def _candidates(d) -> list[dict]:
    return json.loads(_val(d, f"SELECT public.itc_time_bar_candidates('{FIRM}', '{CLIENT_A}', {WINDOW}, ARRAY['062025']);"))


def test_a_bill_is_judged_once_by_the_reconciliation_of_its_own_registration(books):
    _reconcile(books, CLIENT_A, "062025", MAIN)
    _raw(books, f"INSERT INTO client_gst_registrations (id, firm_id, client_id, gstin, state_code) VALUES (gen_random_uuid(), '{FIRM}', '{CLIENT_A}', '{SECOND}', '29');")
    main, unnamed = (_bill(books, CLIENT_A, VENDOR_A, n, "2025-06-05", registration=reg) for n, reg in (("M-1", MAIN), ("U-1", None)))
    second = _bill(books, CLIENT_A, VENDOR_A, "S-1", "2025-06-06", registration=SECOND)
    got = _candidates(books)
    assert sorted(c["id"] for c in got) == sorted([main, unnamed, second]), "a bill is listed more than once, or not at all"
    asked = {c["id"]: c["examined"] for c in got}
    assert asked == {main: True, unnamed: True, second: False}, "a bill of the second registration was judged by the first one's GSTR-2B"
    _reconcile(books, CLIENT_A, "062025", SECOND)
    assert {c["id"]: c["examined"] for c in _candidates(books)} == {main: True, unnamed: True, second: True}
    assert len(_candidates(books)) == 3
    # The negative control: the function as it was, over the same rows.
    _run(books, ROLLBACK)
    assert len(_candidates(books)) == 6


# ── the supplier list ────────────────────────────────────────────────────────
def test_the_list_adds_up_one_supplier_across_the_clients_in_scope(books):
    for client, vendor in ((CLIENT_A, VENDOR_A), (CLIENT_B, VENDOR_B)):
        _reconcile(books, client, "062025")
        _bill(books, client, vendor, "N-1", "2025-06-05", tax=18_000)
    short = _bill(books, CLIENT_A, VENDOR_A, "N-2", "2025-06-06", tax=9_000)
    _document(books, CLIENT_A, "062025", "N-2", bill=short, tax=4_000)
    _bill(books, CLIENT_A, VENDOR_X, "N-3", "2025-06-07", tax=700)

    everyone = _view(books)
    (acme,) = everyone["suppliers"]
    assert (acme["supplier_gstin"], acme["client_count"], acme["unfiled_count"], acme["unfiled_paise"], acme["short_count"], acme["short_paise"]) == (
        SUPPLIER, 2, 2, 36_000, 1, 5_000)
    assert acme["at_risk_paise"] == everyone["at_risk_paise"] == 41_000 and acme["documents_filed"] == 1
    assert [(c["client_id"], c["at_risk_paise"]) for c in acme["clients"]] == [(CLIENT_A, 23_000), (CLIENT_B, 18_000)]
    assert everyone["no_gstin"] == {"bill_count": 1, "credit_paise": 700, "client_count": 1}, "a supplier with no GSTIN was put to somebody, or dropped"
    assert everyone["supplier_count"] == 1 and everyone["clients_reconciled"] == 2

    one = _view(books, [CLIENT_B])
    assert [(s["client_count"], s["at_risk_paise"]) for s in one["suppliers"]] == [(1, 18_000)] and one["clients_in_scope"] == 1
    none = _view(books, [])
    assert none["suppliers"] == [] and none["clients_in_scope"] == 0 and none["at_risk_paise"] == 0, "no client in scope was read as every client"


def test_the_list_stops_where_it_is_told_and_still_counts_everybody(books):
    _reconcile(books, CLIENT_A, "062025")
    _raw(books, f"UPDATE vendors SET gstin = '{OTHER}' WHERE id = '{VENDOR_X}';")
    _bill(books, CLIENT_A, VENDOR_A, "A-1", "2025-06-05", tax=500)
    _bill(books, CLIENT_A, VENDOR_X, "X-1", "2025-06-05", tax=900)
    got = _view(books, limit=1)
    assert [s["supplier_gstin"] for s in got["suppliers"]] == [OTHER], "the largest is not first"
    assert got["supplier_count"] == 2 and got["at_risk_paise"] == 1_400


def test_what_says_nothing_about_a_supplier_is_in_no_figure(books):
    _reconcile(books, CLIENT_A, "062025")
    _bill(books, CLIENT_A, VENDOR_A, "MAY", "2025-05-05")                                # May was never reconciled
    _bill(books, CLIENT_A, VENDOR_A, "LATE", "2025-06-05", created=AFTER)                # recorded after June was
    blocked = _bill(books, CLIENT_A, VENDOR_A, "BLK", "2025-06-06")
    _document(books, CLIENT_A, "062025", "BLK", bill=blocked, avail="N")                 # the portal blocks it, the supplier filed it
    fine = _bill(books, CLIENT_A, VENDOR_A, "OK", "2025-06-07")
    _document(books, CLIENT_A, "062025", "OK", bill=fine)
    assert _view(books)["suppliers"] == []


def test_a_bill_the_supplier_filed_in_a_later_month_is_not_unfiled(books):
    for period in ("062025", "072025"):
        _reconcile(books, CLIENT_A, period)
    _bill(books, CLIENT_A, VENDOR_A, "INV/2025-26/0042", "2025-06-10")
    _bill(books, CLIENT_A, VENDOR_A, "NEVER", "2025-06-11", tax=100)
    _document(books, CLIENT_A, "072025", "INV-2025-26-42")
    (acme,) = _view(books)["suppliers"]
    assert (acme["unfiled_count"], acme["unfiled_paise"], acme["furnished_later_count"]) == (1, 100, 1)


def test_a_month_recorded_as_not_filed_counts_the_credit_that_matched(books):
    _reconcile(books, CLIENT_A, "062025")
    for number, avail in (("P-1", "Y"), ("P-2", "N")):
        _document(books, CLIENT_A, "062025", number, bill=_bill(books, CLIENT_A, VENDOR_A, number, "2025-06-08"), avail=avail)
    assert _view(books)["suppliers"] == []
    assert _check(books, filed=False).returncode == 0
    (acme,) = _view(books)["suppliers"]
    assert (acme["unpaid_months"], acme["unpaid_paise"], acme["at_risk_paise"]) == (1, 18_000, 18_000), "credit the portal refused was counted"
    _ok(books, f"UPDATE {T} SET gstr3b_filed = true;")
    assert _view(books)["suppliers"] == []


def test_the_practices_own_books_and_a_deleted_client_are_in_nobodys_list(books):
    _reconcile(books, CLIENT_B, "062025")
    _bill(books, CLIENT_B, VENDOR_B, "N-1", "2025-06-05")
    assert len(_view(books)["suppliers"]) == 1
    _raw(books, f"UPDATE clients SET is_internal = false WHERE firm_id = '{FIRM}';")       # a firm has one, and the fixture's is another row
    for column, value, back in (("is_internal", "true", "false"), ("deleted_at", "now()", "NULL")):
        _raw(books, f"UPDATE clients SET {column} = {value} WHERE id = '{CLIENT_B}';")
        assert _view(books)["suppliers"] == [], column
        _raw(books, f"UPDATE clients SET {column} = {back} WHERE id = '{CLIENT_B}';")


# ── the number ───────────────────────────────────────────────────────────────
NUMBERS = ["INV/2025-26/0042", "INV-2025-26-42", " inv 2025 26 42 ", "0001", "000", "", "A//B", "A.B-C\\D", "S-0", "0", "007A", "A007", "/7/", "Bill No. 09"]


def test_a_number_folds_as_the_reconciliation_folds_it(dsn):  # noqa: F811
    for n in NUMBERS:
        quoted = n.replace("'", "''")
        assert _val(dsn, f"SELECT public.folded_document_number('{quoted}');") == normalise_document_number(n), n
    assert normalise_document_number("INV/2025-26/0042") == normalise_document_number("INV-2025-26-42")


def test_it_runs_twice_and_rolls_back_twice_and_applies_again(books):
    for step in (MIGRATION, MIGRATION, ROLLBACK, ROLLBACK, MIGRATION):
        _run(books, step)
    assert _check(books).returncode == 0
    assert _view(books)["suppliers"] == []

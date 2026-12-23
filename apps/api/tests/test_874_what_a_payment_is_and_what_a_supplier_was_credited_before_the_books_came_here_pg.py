"""Migration 874 on real PostgreSQL (POST-B-133, POST-B-139): what a payment is, and what a supplier was credited earlier in the year.

WHAT IS PROVEN HERE
    * `vendors.tds_payment_kind` and `tds_deductions.payment_kind` are empty for every row, take the kinds `domain/tds/payment_kind.py` names and
      no other, and are cleared by a NULL;
    * a supplier has one figure for each section and financial year, of its own client, for a day inside that year, with no more tax than was
      credited; and it goes with the supplier;
    * no signed-in session reads or writes the table, and the migration runs twice, rolls back twice and applies again.

Runs only when HARNESS_PG is set and psql is on PATH, like every *_pg test.
"""
from __future__ import annotations

import re

import pytest

from domain.tds import payment_kind
from tests.test_591_an_assets_place_and_keeper_have_a_dated_history_pg import (  # noqa: F401  (dsn is the fixture)
    API_ROOT, CLIENT_A, CLIENT_B, FIRM, PEOPLE, _ok, _psql, _refused_as, _run, _val, dsn, pytestmark)

MIGRATION = next(p for p in API_ROOT.glob("migrations/874_*.sql") if "rollback" not in p.name)
ROLLBACK = next(API_ROOT.glob("migrations/874_*_rollback.sql"))
T = "public.vendor_tds_carried_in"
SUPPLIER, B_SUPPLIER = "87400000-0000-0000-0000-000000000001", "87400000-0000-0000-0000-000000000002"
DEDUCTION = "87400000-0000-0000-0000-000000000011"


@pytest.fixture
def books(dsn):  # noqa: F811
    _ok(dsn, "SET session_replication_role = replica; " + f"""
        INSERT INTO vendors (id, firm_id, client_id, name) VALUES ('{SUPPLIER}', '{FIRM}', '{CLIENT_A}', 'Supplier 874'),
            ('{B_SUPPLIER}', '{FIRM}', '{CLIENT_B}', 'Supplier B 874');
        INSERT INTO tds_deductions (id, firm_id, client_id, deductee_name, section, payment_amount_paise, tds_paise, transaction_date, quarter, financial_year)
            VALUES ('{DEDUCTION}', '{FIRM}', '{CLIENT_A}', 'Payee 874', '194B', 1000000, 300000, '2026-06-01', 'Q1', '2026-27');""")
    return dsn


def _row(d, vendor=SUPPLIER, client=CLIENT_A, section="194C", year="2026-27", credited=9000000, tds=90000, up_to="2026-09-30"):
    return _psql(d, f"INSERT INTO {T} (firm_id, client_id, vendor_id, financial_year, section, credited_paise, tds_paise, up_to, created_by) VALUES "
                    f"('{FIRM}', '{client}', '{vendor}', '{year}', '{section}', {credited}, {tds}, '{up_to}', '{PEOPLE['partner'][0]}');")


def _allowed(d, name):
    return set(re.findall(r"'([a-z_]+)'", _val(d, f"SELECT pg_get_constraintdef(oid) FROM pg_constraint WHERE conname = '{name}'")))


def test_the_database_takes_the_kinds_the_code_names_and_nothing_else(books):
    assert _allowed(books, "tds_deductions_payment_kind_check") == set(payment_kind.ALL_KINDS)
    assert _allowed(books, "vendors_tds_payment_kind_check") == {k.key for k in payment_kind.kinds_of(payment_kind.SUPPLIER_SECTION)}
    assert _val(books, "SELECT count(*) FROM vendors WHERE tds_payment_kind IS NOT NULL") == "0", "nothing is backfilled"
    _ok(books, f"UPDATE vendors SET tds_payment_kind = 'royalty' WHERE id = '{SUPPLIER}';")
    _ok(books, f"UPDATE vendors SET tds_payment_kind = NULL WHERE id = '{SUPPLIER}';")
    _ok(books, f"UPDATE tds_deductions SET payment_kind = 'in_kind' WHERE id = '{DEDUCTION}';")
    for statement in (f"UPDATE vendors SET tds_payment_kind = 'in_money' WHERE id = '{SUPPLIER}';", f"UPDATE tds_deductions SET payment_kind = 'gift' WHERE id = '{DEDUCTION}';"):
        r = _psql(books, statement)
        assert r.returncode != 0 and "payment_kind_check" in r.stderr, r.stderr


def test_a_supplier_has_one_figure_a_section_a_year_and_it_goes_with_the_supplier(books):
    assert (r := _row(books)).returncode == 0, r.stderr
    again = _row(books, credited=1, tds=0)
    assert again.returncode != 0 and "one_a_section_a_year" in again.stderr
    assert _row(books, section="194J").returncode == 0 and _row(books, year="2025-26", up_to="2025-09-30").returncode == 0
    _ok(books, f"SET session_replication_role = origin; DELETE FROM vendors WHERE id = '{SUPPLIER}';")
    assert _val(books, f"SELECT count(*) FROM {T}") == "0"


@pytest.mark.parametrize("kw, words", [
    (dict(vendor=B_SUPPLIER), "client"), (dict(year="2026"), "year_is_a_label"), (dict(credited=0, tds=0), "figures_make_sense"),
    (dict(tds=9000001), "figures_make_sense"), (dict(tds=-1), "figures_make_sense"), (dict(up_to="2026-03-31"), "day_is_in_the_year"),
    (dict(up_to="2027-04-01"), "day_is_in_the_year")])
def test_a_figure_that_makes_no_sense_or_names_another_clients_supplier_is_refused(books, kw, words):
    r = _row(books, **kw)
    assert r.returncode != 0 and words in r.stderr, r.stderr


def test_the_first_and_the_last_day_of_the_year_are_inside_it(books):
    assert _row(books, up_to="2026-04-01").returncode == 0 and _row(books, section="194J", up_to="2027-03-31").returncode == 0


def test_no_signed_in_session_reaches_it(books):
    _row(books)
    for person in ("partner", "manager_a"):
        assert _refused_as(books, person, f"SELECT count(*) FROM {T};")
        assert _refused_as(books, person, f"UPDATE {T} SET credited_paise = 1;")


def test_it_runs_twice_and_rolls_back_twice_and_applies_again(books):
    for path in (MIGRATION, ROLLBACK, ROLLBACK, MIGRATION, MIGRATION):
        _run(books, path)
    assert (r := _row(books)).returncode == 0, r.stderr


def test_the_rollback_refuses_while_it_would_lose_a_recorded_fact(books):
    _row(books)
    r = _psql(books, ROLLBACK.read_text(encoding="utf-8"))
    assert r.returncode != 0 and "Export them first" in r.stderr
    assert _val(books, f"SELECT count(*) FROM {T}") == "1"
    _ok(books, f"DELETE FROM {T}; UPDATE vendors SET tds_payment_kind = 'royalty' WHERE id = '{SUPPLIER}';")
    r = _psql(books, ROLLBACK.read_text(encoding="utf-8"))
    assert r.returncode != 0 and "what some payments are" in r.stderr

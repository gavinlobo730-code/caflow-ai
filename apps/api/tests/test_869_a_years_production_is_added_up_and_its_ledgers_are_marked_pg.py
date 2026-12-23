"""Migration 869 on real PostgreSQL (POST-A-750): the marks a CA makes for Form 3CD clause 40, and a year's production runs in value.

WHAT IS PROVEN HERE
    * `production_year_totals`: what went into runs, less what a reversed run put back and never the goods it took out; the conversion each
      expense ledger had credited, less what a reversal gave back, and never the stock account on the entry's other side; which items runs
      have ever used and made up to the last day; and only the firm, the client and the days asked for;
    * a ledger is one part for a client, a word that is not a part is refused, and so is another client's ledger, another firm's client or
      author, while a ledger the firm shares is taken;
    * no signed-in session reads or writes the marks or runs the function;
    * the business is one of three words or nothing, and the migration runs twice, rolls back twice and applies again.

Runs only when HARNESS_PG is set and psql is on PATH, like every *_pg test.
"""
from __future__ import annotations

import json
import uuid

import pytest

from tests.test_591_an_assets_place_and_keeper_have_a_dated_history_pg import (  # noqa: F401  (dsn is the fixture)
    API_ROOT, CLIENT_A, CLIENT_B, FIRM, FOREIGN, OTHER_FIRM, PEOPLE, _ok, _psql, _refused_as, _run, _val, dsn, pytestmark)

MIGRATION = next(p for p in API_ROOT.glob("migrations/869_*.sql") if "rollback" not in p.name)
ROLLBACK = next(API_ROOT.glob("migrations/869_*_rollback.sql"))
T, FN = "public.manufacturing_ledgers", "public.production_year_totals(uuid, uuid, date, date)"
WAGES, STOCK, SHARED, B_WAGES = (f"91000000-0000-0000-0000-00000000{n}" for n in ("8691", "8692", "8693", "8694"))
YARN, GREY, CLOTH, B_YARN = (f"91000000-0000-0000-0000-00000000{n}" for n in ("869a", "869b", "869c", "869d"))


@pytest.fixture
def books(dsn):  # noqa: F811
    _ok(dsn, f"""
        INSERT INTO chart_of_accounts (id, firm_id, client_id, account_code, account_name, account_type) VALUES
            ('{WAGES}', '{FIRM}', '{CLIENT_A}', 'T1', 'Factory wages 869', 'Expense'), ('{STOCK}', '{FIRM}', '{CLIENT_A}', 'T2', 'Stock 869', 'Asset'),
            ('{SHARED}', '{FIRM}', NULL, 'T3', 'Power 869', 'Expense'), ('{B_WAGES}', '{FIRM}', '{CLIENT_B}', 'T4', 'Wages of B 869', 'Expense');
        INSERT INTO service_catalogue (id, firm_id, client_id, name, kind, unit, hsn_sac) VALUES
            ('{YARN}', '{FIRM}', '{CLIENT_A}', 'Yarn', 'good', 'Kgs', '5205'), ('{GREY}', '{FIRM}', '{CLIENT_A}', 'Grey cloth', 'good', 'Mtr', '5208'),
            ('{CLOTH}', '{FIRM}', '{CLIENT_A}', 'Cloth', 'good', 'Mtr', '5208'), ('{B_YARN}', '{FIRM}', '{CLIENT_B}', 'Yarn', 'good', 'Kgs', '5205');""")
    return dsn


def _held(dsn, sql):  # noqa: F811
    # The rows stand as a year's history would, so the doors' own guards (open period, posting functions) are not what is on trial.
    _ok(dsn, "SET session_replication_role = replica; " + sql)


def _move(dsn, item, day, kind, value, client=CLIENT_A) -> str:  # noqa: F811
    mid = str(uuid.uuid4())
    _held(dsn, "INSERT INTO inventory_stock_ledger (id, firm_id, client_id, service_catalogue_id, movement_date, movement_type, quantity_delta, "
               "unit_cost_paise, value_delta_paise, running_qty_units, running_avg_cost_paise, running_value_paise) "
               f"VALUES ('{mid}', '{FIRM}', '{client}', '{item}', '{day}', '{kind}', {1 if value > 0 else -1}, {abs(value)}, {value}, 0, 0, 0);")
    return mid


def _run_of(dsn, status, day, component, reversal=None) -> None:  # noqa: F811
    run = str(uuid.uuid4())
    said = "'put back'" if status == "reversed" else "NULL"
    movement = f"'{reversal}'" if reversal else "NULL"
    _held(dsn, "INSERT INTO production_vouchers (id, firm_id, client_id, voucher_no, production_date, finished_item_id, quantity_produced, status, posted_at, "
               f"output_value_paise, reversal_reason, reversed_at) VALUES ('{run}', '{FIRM}', '{CLIENT_A}', '{run[:12]}', '{day}', '{CLOTH}', 1, '{status}', "
               f"{'NULL' if status in ('draft', 'posting') else 'now()'}, {'NULL' if status in ('draft', 'posting') else 1}, {said}, "
               f"{'now()' if status == 'reversed' else 'NULL'}); "
               "INSERT INTO production_voucher_components (firm_id, client_id, production_voucher_id, line_no, component_item_id, quantity, reversal_movement_id) "
               f"VALUES ('{FIRM}', '{CLIENT_A}', '{run}', 1, '{component}', 1, {movement});")


def _entry(dsn, day, account, credit, *, source="production_voucher", posted=True) -> None:  # noqa: F811
    e = str(uuid.uuid4())
    dr, cr = (credit, 0) if credit > 0 else (0, -credit)
    _held(dsn, "INSERT INTO journal_entries (id, firm_id, client_id, entry_date, reference_no, narration, entry_type, source_type, is_posted) "
               f"VALUES ('{e}', '{FIRM}', '{CLIENT_A}', '{day}', '{e[:12]}', 'Conversion', 'Journal', '{source}', {str(posted).lower()}); "
               "INSERT INTO journal_lines (journal_entry_id, account_id, debit_paise, credit_paise) "
               f"VALUES ('{e}', '{STOCK}', {dr}, {cr}), ('{e}', '{account}', {cr}, {dr});")


def _totals(dsn, start="2025-04-01", end="2026-03-31", client=CLIENT_A, firm=FIRM) -> dict:  # noqa: F811
    return json.loads(_val(dsn, f"SELECT public.production_year_totals('{firm}', '{client}', '{start}', '{end}')"))


def test_what_runs_used_is_net_of_a_reversal_and_never_of_the_goods_it_took_out(books):
    _move(books, YARN, "2025-06-01", "production_consumption", -500)
    _move(books, YARN, "2025-07-01", "production_consumption", -300)
    back = _move(books, YARN, "2025-08-01", "production_reversal", 300)
    _move(books, CLOTH, "2025-08-01", "production_reversal", -400)
    _move(books, GREY, "2025-09-01", "production_consumption", -70)
    _move(books, GREY, "2024-06-01", "production_output", 90)
    _move(books, CLOTH, "2025-06-01", "production_output", 600)
    _move(books, YARN, "2025-06-02", "purchase", 9_999)
    _move(books, YARN, "2026-04-01", "production_consumption", -11)
    _move(books, B_YARN, "2025-06-01", "production_consumption", -5_000, client=CLIENT_B)
    _run_of(books, "reversed", "2025-07-01", YARN, back)
    _run_of(books, "posting", "2025-12-01", YARN)
    out = _totals(books)
    assert {m["item_id"]: m["value_paise"] for m in out["materials"]} == {YARN: 500, GREY: 70}
    assert out["used_items"] == sorted([YARN, GREY]) and out["made_items"] == sorted([GREY, CLOTH]) and out["runs_in_flight"] == 1
    # The year before had made grey cloth and used nothing yet, and what moved after its last day is no part of it.
    before = _totals(books, "2024-04-01", "2025-03-31")
    assert before["materials"] == [] and before["used_items"] == [] and before["made_items"] == [GREY]


def test_a_material_put_back_in_a_later_year_is_a_minus_in_that_year(books):
    _move(books, YARN, "2025-03-30", "production_consumption", -300)
    _run_of(books, "reversed", "2025-03-30", YARN, _move(books, YARN, "2025-04-02", "production_reversal", 300))
    assert _totals(books)["materials"] == [{"item_id": YARN, "value_paise": -300}]


def test_the_conversion_taken_is_by_expense_ledger_net_of_reversals_and_only_from_posted_runs(books):
    _entry(books, "2025-06-01", WAGES, 800)
    _entry(books, "2025-07-01", WAGES, -300)
    _entry(books, "2025-06-01", SHARED, 50)
    _entry(books, "2025-06-01", WAGES, 7_000, source="manual")
    _entry(books, "2025-06-01", WAGES, 9_000, posted=False)
    _entry(books, "2026-04-01", WAGES, 11_000)
    assert _totals(books)["absorbed"] == [{"account_id": WAGES, "paise": 500}, {"account_id": SHARED, "paise": 50}]


@pytest.mark.parametrize("firm, client", [(OTHER_FIRM, CLIENT_A), (FIRM, CLIENT_B)])
def test_another_firm_or_client_sees_nothing_of_it(books, firm, client):
    _move(books, YARN, "2025-06-01", "production_consumption", -500)
    _entry(books, "2025-06-01", WAGES, 800)
    assert _totals(books, firm=firm, client=client) == {"materials": [], "absorbed": [], "used_items": [], "made_items": [], "runs_in_flight": 0}


def _mark(dsn, account, part="wages", client=CLIENT_A, firm=FIRM, by="partner"):  # noqa: F811
    return _psql(dsn, f"INSERT INTO {T} (firm_id, client_id, account_id, part, created_by) VALUES ('{firm}', '{client}', '{account}', '{part}', '{PEOPLE[by][0]}');")


def test_a_ledger_is_one_part_for_a_client_and_the_client_or_the_firm_holds_it(books):
    assert _mark(books, WAGES).returncode == 0 and _mark(books, SHARED, "other_expenses").returncode == 0
    assert _mark(books, SHARED, "wages", client=CLIENT_B).returncode == 0, "a ledger the firm shares is marked for each client apart"
    for account, kw, words in ((WAGES, {"part": "stores"}, "manufacturing_ledgers_one_part_an_account"), (STOCK, {"part": "sundries"}, "manufacturing_ledgers_part_is_known"),
                               (B_WAGES, {}, "belongs to another client"), (STOCK, {"client": FOREIGN}, "another"), (STOCK, {"by": "other_firm"}, "another firm")):
        said = _mark(books, account, **kw)
        assert said.returncode != 0 and words in said.stderr, (account, kw, said.stderr)


def test_no_signed_in_session_reaches_the_marks_or_the_sum(books):
    _mark(books, WAGES)
    for who in ("partner", "manager_a", "manager_none", "other_firm", "stranger"):
        assert _refused_as(books, who, f"SELECT part FROM {T};") and _refused_as(books, who, f"DELETE FROM {T};"), who
        assert _refused_as(books, who, f"SELECT public.production_year_totals('{FIRM}', '{CLIENT_A}', '2025-04-01', '2026-03-31');"), who
    assert _val(books, f"SELECT has_function_privilege('service_role', '{FN}', 'EXECUTE')") == "t"
    assert _val(books, f"SELECT string_agg(replace(polname, 'manufacturing_ledgers_', ''), ' ' ORDER BY polname) FROM pg_policy "
                       f"WHERE polrelid = '{T}'::regclass AND NOT polpermissive") == "assignment_scope internal_partner_only ro_delete ro_insert ro_update"


def test_the_business_is_one_of_three_words_and_the_migration_goes_both_ways(books):
    for word in ("manufacturing", "trading", "services"):
        _ok(books, f"UPDATE clients SET clause_40_concern = '{word}' WHERE id = '{CLIENT_A}'")
    said = _psql(books, f"UPDATE clients SET clause_40_concern = 'mining' WHERE id = '{CLIENT_A}'")
    assert said.returncode != 0 and "clients_clause_40_concern_is_known" in said.stderr
    _run(books, MIGRATION)
    for _ in range(2):
        _run(books, ROLLBACK)
        assert _val(books, f"SELECT to_regclass('{T}') IS NULL AND to_regprocedure('{FN}') IS NULL") == "t"
    _run(books, MIGRATION)
    assert _mark(books, WAGES).returncode == 0

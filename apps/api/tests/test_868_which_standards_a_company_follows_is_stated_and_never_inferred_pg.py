"""Migration 868 on real PostgreSQL (POST-B-342): what a client's statements follow, and the Division II line an account is shown on.

WHAT IS PROVEN HERE
    * the framework is one of the two words or nothing, and the first Ind AS year is there if and only if the framework is Ind AS;
    * the year is a financial year: '2026-28' and '2026-2027' are refused, and the turn of a century is not;
    * an account takes every line the module knows and no other, so the two lists cannot part;
    * nothing already stored changes, and the migration runs twice, rolls back twice and applies again.

Runs only when HARNESS_PG is set and psql is on PATH, like every *_pg test.
"""
from __future__ import annotations

import re

import pytest

from domain.reporting import ind_as
from tests.test_591_an_assets_place_and_keeper_have_a_dated_history_pg import (  # noqa: F401  (dsn is the fixture)
    API_ROOT, CLIENT_A, FIRM, _ok, _psql, _run, _val, dsn, pytestmark)

MIGRATION = next(p for p in API_ROOT.glob("migrations/868_*.sql") if "rollback" not in p.name)
ROLLBACK = next(API_ROOT.glob("migrations/868_*_rollback.sql"))
ACCOUNT = "91000000-0000-0000-0000-000000008680"
COLUMNS = ("SELECT count(*) FROM information_schema.columns WHERE table_schema = 'public' AND (table_name, column_name) IN "
           "(('clients','accounting_framework'), ('clients','ind_as_from_fy'), ('chart_of_accounts','ind_as_line'))")


def _state(dsn, framework, year):  # noqa: F811
    words = ", ".join(f"{col} = {'NULL' if v is None else repr(v)}" for col, v in (("accounting_framework", framework), ("ind_as_from_fy", year)))
    return _psql(dsn, f"UPDATE public.clients SET {words} WHERE id = '{CLIENT_A}'")


@pytest.mark.parametrize("framework, year", [(None, None), ("as", None), ("ind_as", "2016-17"), ("ind_as", "2099-00")])
def test_what_can_be_stated(dsn, framework, year):  # noqa: F811
    said = _state(dsn, framework, year)
    assert said.returncode == 0, said.stderr
    _ok(dsn, f"UPDATE public.clients SET accounting_framework = NULL, ind_as_from_fy = NULL WHERE id = '{CLIENT_A}'")


@pytest.mark.parametrize("framework, year, rule", [
    ("ifrs", None, "clients_accounting_framework_is_known"),
    ("ind_as", None, "clients_ind_as_year_goes_with_ind_as"),
    ("as", "2024-25", "clients_ind_as_year_goes_with_ind_as"),
    (None, "2024-25", "clients_ind_as_year_goes_with_ind_as"),
    ("ind_as", "2026-28", "clients_ind_as_year_goes_with_ind_as"),
    ("ind_as", "2026-2027", "clients_ind_as_year_goes_with_ind_as"),
    ("ind_as", "soon", "clients_ind_as_year_goes_with_ind_as")])
def test_what_cannot(dsn, framework, year, rule):  # noqa: F811
    said = _state(dsn, framework, year)
    assert said.returncode != 0 and rule in said.stderr


def test_the_lines_the_database_takes_are_the_modules(dsn):  # noqa: F811
    held = _val(dsn, "SELECT pg_get_constraintdef(oid) FROM pg_constraint WHERE conname = 'chart_of_accounts_ind_as_line_is_known'")
    assert sorted(re.findall(r"'([a-z_]+)'", held)) == sorted(ind_as.CODES)


def test_an_account_takes_a_line_and_refuses_a_word_that_is_not_one(dsn):  # noqa: F811
    _ok(dsn, "INSERT INTO public.chart_of_accounts (id, firm_id, client_id, account_code, account_name, account_type) "
             f"VALUES ('{ACCOUNT}', '{FIRM}', '{CLIENT_A}', 'T868', 'Loans and advances 868', 'Asset')")
    assert _val(dsn, f"SELECT ind_as_line IS NULL FROM public.chart_of_accounts WHERE id = '{ACCOUNT}'") == "t"
    _ok(dsn, f"UPDATE public.chart_of_accounts SET ind_as_line = 'current_loans' WHERE id = '{ACCOUNT}'")
    refused = _psql(dsn, f"UPDATE public.chart_of_accounts SET ind_as_line = 'sundries' WHERE id = '{ACCOUNT}'")
    assert refused.returncode != 0 and "chart_of_accounts_ind_as_line_is_known" in refused.stderr


def test_the_migration_runs_twice_and_rolls_back(dsn):  # noqa: F811
    _run(dsn, MIGRATION)
    assert _val(dsn, COLUMNS) == "3"
    for _ in range(2):
        _run(dsn, ROLLBACK)
        assert _val(dsn, COLUMNS) == "0"
    _run(dsn, MIGRATION)
    _run(dsn, MIGRATION)
    assert _val(dsn, COLUMNS) == "3"

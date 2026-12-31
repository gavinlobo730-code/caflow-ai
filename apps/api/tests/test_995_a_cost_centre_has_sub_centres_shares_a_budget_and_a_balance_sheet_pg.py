"""Migration 995 on real PostgreSQL: the two sums by cost centre, whose rows the three tables take, and who may touch them (POST-B-182)."""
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

FIRM, OTHER, CLIENT, SECOND, STRANGER, NORTH, SHOP, THEIRS, SALES, RENT, BANK, NOT_OURS = (
    f"99500000-0000-0000-0000-0000000000{x}" for x in ("f1", "f2", "c1", "c2", "02", "b1", "b2", "b3", "a1", "a2", "a3", "a9"))


def _file(rollback: bool) -> Path:
    return next(p for p in sorted(MIGRATIONS.glob("995_*.sql")) if ("rollback" in p.name) == rollback)


def _psql(dsn: str, sql: str, tuples: bool = False) -> subprocess.CompletedProcess:
    return subprocess.run(["psql", dsn, "-X", "-q", "-v", "ON_ERROR_STOP=1"] + (["-tA"] if tuples else []) + ["-c", sql], capture_output=True, text=True)


def _run(dsn: str, rollback: bool) -> subprocess.CompletedProcess:
    put_the_nine_empty_tables_back(dsn)             # this migration was written while they stood (1013 drops them)
    return subprocess.run(["psql", dsn, "-X", "-q", "-v", "ON_ERROR_STOP=1", "-f", str(_file(rollback))], capture_output=True, text=True)


@pytest.fixture()
def db(pg_template):
    admin = _ADMIN.strip()
    name = f"m995_{uuid.uuid4().hex[:12]}"
    admin_dsn = f"{admin} dbname=postgres"
    if _psql(admin_dsn, f'CREATE DATABASE "{name}" TEMPLATE "{pg_template.name}";').returncode != 0:
        pytest.skip("could not create throwaway db")
    dsn = f"{admin} dbname={name}"
    try:
        assert _file(False).name not in pg_template.failed, "migration 995 did not apply, so everything below would pass vacuously"
        seed = _psql(dsn, f"""
            INSERT INTO firms (id, name, email) VALUES ('{FIRM}', 'F995', 'f995@t.in'), ('{OTHER}', 'G995', 'g995@t.in');
            INSERT INTO users (id, firm_id, email, full_name, role) VALUES ('{STRANGER}', '{OTHER}', 's@g995.in', 'Stranger', 'Partner');
            INSERT INTO clients (id, firm_id, client_name, entity_type, pan) VALUES ('{CLIENT}', '{FIRM}', 'C995', 'Private Limited', 'AAACA1234A');
            INSERT INTO clients (id, firm_id, client_name, entity_type, pan) VALUES ('{SECOND}', '{FIRM}', 'D995', 'Private Limited', 'AAACB1234B');
            INSERT INTO cost_centres (id, firm_id, client_id, code, name) VALUES ('{NORTH}', '{FIRM}', '{CLIENT}', 'N', 'North'), ('{SHOP}', '{FIRM}', '{CLIENT}', 'S', 'Shop'),
              ('{THEIRS}', '{FIRM}', '{SECOND}', 'T', 'Theirs');
            INSERT INTO chart_of_accounts (id, firm_id, client_id, account_code, account_name, account_type) VALUES ('{SALES}', '{FIRM}', '{CLIENT}', '4000', 'Sales', 'Revenue'),
              ('{RENT}', '{FIRM}', '{CLIENT}', '5000', 'Rent', 'Expense'), ('{BANK}', '{FIRM}', '{CLIENT}', '1000', 'Bank', 'Asset'), ('{NOT_OURS}', '{FIRM}', '{SECOND}', '5000', 'Rent', 'Expense');
        """)
        assert seed.returncode == 0, seed.stderr
        yield dsn
    finally:
        _psql(admin_dsn, f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE);')


def _one(dsn: str, sql: str) -> str:
    r = _psql(dsn, sql, tuples=True)
    assert r.returncode == 0, r.stderr
    return r.stdout.strip()


def _entry(dsn: str, day: str, lines: str, posted: bool = True) -> None:
    """One entry: `lines` is (account, centre or NULL, debit, credit) rows."""
    entry = str(uuid.uuid4())
    r = _psql(dsn, f"""
        BEGIN;
        INSERT INTO journal_entries (id, firm_id, client_id, entry_date, entry_type, narration, is_posted) VALUES ('{entry}', '{FIRM}', '{CLIENT}', '{day}', 'Journal', 'n', false);
        INSERT INTO journal_lines (journal_entry_id, account_id, cost_centre_id, debit_paise, credit_paise)
          SELECT '{entry}', a::uuid, c::uuid, d, k FROM (VALUES {lines}) AS v(a, c, d, k);
        UPDATE journal_entries SET is_posted = {str(posted).lower()} WHERE id = '{entry}';
        COMMIT;
    """)
    assert r.returncode == 0, r.stderr


def _ledger(dsn: str) -> None:
    _entry(dsn, "2025-06-10", f"('{BANK}', '{SHOP}', 100000, 0), ('{SALES}', '{SHOP}', 0, 100000)")
    _entry(dsn, "2026-04-20", f"('{BANK}', NULL, 500000, 0), ('{SALES}', '{NORTH}', 0, 500000)")
    _entry(dsn, "2026-04-30", f"('{RENT}', NULL, 90000, 0), ('{BANK}', NULL, 0, 90000)")
    _entry(dsn, "2026-05-31", f"('{RENT}', NULL, 60000, 0), ('{BANK}', NULL, 0, 60000)")
    _entry(dsn, "2026-05-31", f"('{RENT}', '{SHOP}', 7777, 0), ('{BANK}', NULL, 0, 7777)", posted=False)


def _rows(dsn: str, call: str) -> list[dict]:
    return json.loads(_one(dsn, f"SELECT {call};"))


def test_the_years_answer_says_the_month_each_sum_is_of(db):
    """A share that begins in May divides May and leaves April alone, which only a month on each row can say."""
    _ledger(db)
    got = {(r["account_name"], r["cost_centre_id"], r["month"]): (r["debit_paise"], r["credit_paise"])
           for r in _rows(db, f"public.cost_centre_allocation('{FIRM}', '{CLIENT}', '2026-04-01', '2027-03-31')")}
    assert got == {("Sales", NORTH, "2026-04"): (0, 500000), ("Rent", None, "2026-04"): (90000, 0), ("Rent", None, "2026-05"): (60000, 0)}


def test_what_each_centre_stands_at_is_every_posted_line_up_to_the_day(db):
    _ledger(db)
    got = {(r["account_name"], r["cost_centre_id"]): (r["net_paise"], r["earlier_paise"])
           for r in _rows(db, f"public.cost_centre_standings('{FIRM}', '{CLIENT}', '2026-04-30', '2026-04-01')")}
    assert got == {("Bank", SHOP): (100000, 100000), ("Sales", SHOP): (-100000, -100000), ("Sales", NORTH): (-500000, 0), ("Bank", None): (410000, 0), ("Rent", None): (90000, 0)}
    assert sum(net for net, _ in got.values()) == 0
    assert _rows(db, f"public.cost_centre_standings('{OTHER}', '{CLIENT}', '2026-04-30', '2026-04-01')") == []


@pytest.mark.parametrize("sql,said", [
    (f"INSERT INTO cost_centre_parents (firm_id, client_id, cost_centre_id, parent_id) VALUES ('{FIRM}', '{CLIENT}', '{SHOP}', '{THEIRS}')", "parents_own_client"),
    (f"INSERT INTO cost_centre_parents (firm_id, client_id, cost_centre_id, parent_id) VALUES ('{FIRM}', '{CLIENT}', '{SHOP}', '{SHOP}')", "not_itself"),
    (f"INSERT INTO cost_centre_budgets (firm_id, client_id, cost_centre_id, account_id, fy, budget_paise) VALUES ('{FIRM}', '{CLIENT}', '{THEIRS}', '{RENT}', '2026-27', 1)", "budgets_own_client"),
    (f"INSERT INTO cost_centre_budgets (firm_id, client_id, cost_centre_id, account_id, fy, budget_paise) VALUES ('{FIRM}', '{CLIENT}', '{SHOP}', '{NOT_OURS}', '2026-27', 1)", "account"),
    (f"INSERT INTO cost_centre_split_rules (firm_id, client_id, account_id, from_month, basis, shares) VALUES ('{FIRM}', '{CLIENT}', '{NOT_OURS}', '2026-04', 'equal', '{{}}')", "account"),
    (f"INSERT INTO cost_centre_split_rules (firm_id, client_id, account_id, from_month, basis, shares) VALUES ('{FIRM}', '{CLIENT}', '{RENT}', '2026-13', 'equal', '{{}}')", "rules_from"),
    (f"INSERT INTO cost_centre_split_rules (firm_id, client_id, account_id, from_month, basis, shares, updated_by) VALUES ('{FIRM}', '{CLIENT}', '{RENT}', '2026-04', 'equal', '{{}}', '{STRANGER}')", "firm"),
])
def test_a_row_names_the_clients_own_centres_accounts_and_people(db, sql, said):
    r = _psql(db, sql)
    assert r.returncode != 0 and said in r.stderr, r.stderr


def test_an_account_a_rule_or_a_budget_names_is_said_to_be_in_use(db):
    assert _psql(db, f"""INSERT INTO cost_centre_split_rules (firm_id, client_id, account_id, from_month, basis, shares) VALUES ('{FIRM}', '{CLIENT}', '{RENT}', '2026-04', 'equal', '{{}}');
                         INSERT INTO cost_centre_budgets (firm_id, client_id, cost_centre_id, account_id, fy, budget_paise)
                           VALUES ('{FIRM}', '{CLIENT}', '{SHOP}', '{SALES}', '2026-27', 0);""").returncode == 0
    said = _one(db, f"SELECT string_agg(named_by, ',' ORDER BY named_by) FROM accounts_named_elsewhere('{FIRM}', ARRAY['{RENT}','{SALES}']::uuid[]);")
    assert said == "budget,cost_centre_rule"


def test_only_the_server_touches_them(db):
    for table in ("cost_centre_parents", "cost_centre_split_rules", "cost_centre_budgets"):
        for role in ("anon", "authenticated"):
            assert _one(db, f"SELECT bool_or(has_table_privilege('{role}', 'public.{table}', p)) FROM unnest(ARRAY['SELECT','INSERT','UPDATE','DELETE']) p;") == "f", (table, role)
    assert _one(db, "SELECT has_function_privilege('authenticated', 'public.cost_centre_standings(uuid, uuid, date, date)', 'EXECUTE');") == "f"
    assert _one(db, "SELECT has_function_privilege('authenticated', 'public.cost_centre_allocation(uuid, uuid, date, date)', 'EXECUTE');") == "t", "as migration 435 left it"


def test_it_applies_twice_and_comes_off_and_goes_on_again(db):
    for rollback in (False, True, True, False):
        r = _run(db, rollback)
        assert r.returncode == 0, r.stderr
    _ledger(db)
    assert len(_rows(db, f"public.cost_centre_standings('{FIRM}', '{CLIENT}', '2026-04-30', '2026-04-01')")) == 5

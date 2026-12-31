"""Migration 1015: a group's members, what is stated for each year of them, and what is taken out between them, in the database (POST-B-191).

THE RULES UNDER TEST
    * a member may be another client only of the same firm, in rupees, and never the parent itself; the account its investment is on is one of the parent's books;
    * what cannot be so is refused: a branch part held, an operation named for books in rupees, a company left out with no reason, a nil or negative adjustment;
    * a year is stated once for a member, and goes with it; an adjustment that named it stays, shared by nobody;
    * a client deleted takes its group with it, and is let go of by the group it was a member of;
    * the tables are the server's: a signed-in session reaches none;
    * the migration runs twice, and its rollback takes everything back, twice.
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
_STEM = "1015_a_parent_and_its_subsidiaries_are_added_up_as_one_enterprise"
MIGRATION, ROLLBACK = MIGRATIONS / f"{_STEM}.sql", MIGRATIONS / f"{_STEM}_rollback.sql"

_ADMIN = os.environ.get("HARNESS_PG")
pytestmark = pytest.mark.skipif(not _ADMIN or shutil.which("psql") is None, reason="requires HARNESS_PG + psql")

FIRM, OTHER = "10150000-0000-0000-0000-000000000001", "10150000-0000-0000-0000-000000000002"
PARENT, SUB, THEIRS = (f"10150000-1111-0000-0000-00000000000{n}" for n in (1, 2, 3))
PARTNER, AUTH = "10150000-2222-0000-0000-000000000001", "10150000-3333-0000-0000-000000000001"
SHARES, OF_THE_SUB = "10150000-4444-0000-0000-000000000001", "10150000-4444-0000-0000-000000000002"
TABLES = ("consolidation_members", "consolidation_member_years", "consolidation_adjustments")


def _psql(dsn: str, sql: str) -> subprocess.CompletedProcess:
    return subprocess.run(["psql", dsn, "-v", "ON_ERROR_STOP=1", "-X", "-q", "-tA", "-c", sql], capture_output=True, text=True)


def _val(dsn: str, sql: str) -> str:
    r = _psql(dsn, sql)
    assert r.returncode == 0, r.stderr
    return r.stdout.strip()


def _file(dsn: str, path: Path) -> subprocess.CompletedProcess:
    return subprocess.run(["psql", dsn, "-v", "ON_ERROR_STOP=1", "-X", "-q", "-f", str(path)], capture_output=True, text=True)


@pytest.fixture()
def dsn(pg_template):
    admin, name = _ADMIN.strip(), f"e1015_{uuid.uuid4().hex[:12]}"
    if _psql(f"{admin} dbname=postgres", f'CREATE DATABASE "{name}" TEMPLATE "{pg_template.name}";').returncode != 0:
        pytest.skip("could not create throwaway db")
    d = f"{admin} dbname={name}"
    try:
        assert MIGRATION.name not in pg_template.failed
        _val(d, f"""
            INSERT INTO auth.users (id, email) VALUES ('{AUTH}', 'p@m1015.test');
            INSERT INTO firms (id, name, email) VALUES ('{FIRM}', 'F', 'f@m1015.in'), ('{OTHER}', 'G', 'g@m1015.in');
            INSERT INTO users (id, firm_id, auth_user_id, email, full_name, role, is_active) VALUES ('{PARTNER}', '{FIRM}', '{AUTH}', 'p@m1015.test', 'P', 'Partner', true);
            INSERT INTO clients (id, firm_id, client_name, entity_type) VALUES ('{PARENT}', '{FIRM}', 'Mehta', 'Private Limited'), ('{SUB}', '{FIRM}', 'Sharda', 'Private Limited'),
                ('{THEIRS}', '{OTHER}', 'Theirs', 'Private Limited');
            INSERT INTO chart_of_accounts (id, firm_id, client_id, account_code, account_name, account_type) VALUES ('{SHARES}', '{FIRM}', '{PARENT}', '1500', 'Shares', 'Asset'),
                ('{OF_THE_SUB}', '{FIRM}', '{SUB}', '1500', 'Shares', 'Asset');""")
        yield d
    finally:
        _psql(f"{admin} dbname=postgres", f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE);')


def _member(dsn, **over) -> subprocess.CompletedProcess:
    row = {"firm_id": FIRM, "client_id": PARENT, "name": "Sharda", "kind": "subsidiary", "member_client_id": SUB, "holding_bps": 8000, "control_from": "2025-04-01", "updated_by": PARTNER,
           "investment_account_id": SHARES, **over}
    row = {k: v for k, v in row.items() if v is not None}
    return _psql(dsn, f"INSERT INTO consolidation_members ({', '.join(row)}) VALUES ({', '.join(repr(v) for v in row.values())}) RETURNING id")


def _id(r: subprocess.CompletedProcess) -> str:
    assert r.returncode == 0, r.stderr
    return r.stdout.strip()


@pytest.mark.parametrize("over", [
    {"member_client_id": THEIRS}, {"member_client_id": PARENT}, {"currency": "USD"}, {"operation": "integral"}, {"kind": "branch"}, {"holding_bps": 0}, {"holding_bps": 10001},
    {"left_out": "temporary"}, {"left_out_reason": "To be sold"}, {"control_to": "2025-03-31"}, {"investment_account_id": OF_THE_SUB}, {"name": "  "}, {"investment_paise": -1},
    {"client_id": THEIRS, "member_client_id": None, "investment_account_id": None},
], ids=str)
def test_a_member_that_cannot_be_so_is_refused(dsn, over):
    assert _member(dsn, **over).returncode != 0
    assert _val(dsn, "SELECT count(*) FROM consolidation_members") == "0"


def test_a_company_abroad_and_a_branch_are_members_with_no_books_here(dsn):
    _id(_member(dsn, name="Austin", member_client_id=None, currency="USD", operation="non_integral", country="United States", reserves_at_control=-500, rate_at_control="83.12340001"))
    _id(_member(dsn, name="Pune works", kind="branch", member_client_id=None, holding_bps=10000))
    assert _val(dsn, "SELECT rate_at_control, reserves_at_control FROM consolidation_members WHERE name = 'Austin'") == "83.12340001|-500"


def _with_a_year_and_an_adjustment(dsn) -> str:
    member = _id(_member(dsn))
    _val(dsn, f"""INSERT INTO consolidation_member_years (firm_id, client_id, member_id, financial_year, policy_note) VALUES ('{FIRM}', '{PARENT}', '{member}', '2025-26', 'Stock at average');
                  INSERT INTO consolidation_adjustments (firm_id, client_id, financial_year, kind, debit, credit, amount_paise, words, shared_by)
                  VALUES ('{FIRM}', '{PARENT}', '2025-26', 'transaction', 'Revenue from operations', 'Other expenses', 100, 'Rent', '{member}')""")
    return member


def test_a_year_is_stated_once_and_an_adjustment_is_two_lines_and_more_than_nil(dsn):
    member = _with_a_year_and_an_adjustment(dsn)
    again = f"INSERT INTO consolidation_member_years (firm_id, client_id, member_id, financial_year) VALUES ('{FIRM}', '{PARENT}', '{member}', "
    assert "consolidation_member_years_once" in _psql(dsn, again + "'2025-26')").stderr
    assert _psql(dsn, again + "'2025')").returncode != 0 and _psql(dsn, again + "'2026-27')").returncode == 0
    assert _psql(dsn, f"UPDATE consolidation_member_years SET client_id = '{SUB}'").returncode != 0, "a year of a member is on the member's own client"
    for change in ("amount_paise = 0", "credit = debit", "kind = 'guess'", "words = ' '"):
        assert _psql(dsn, f"UPDATE consolidation_adjustments SET {change}").returncode != 0, change


def test_a_member_taken_off_takes_its_years_and_leaves_the_adjustment_shared_by_nobody(dsn):
    member = _with_a_year_and_an_adjustment(dsn)
    _val(dsn, f"DELETE FROM consolidation_members WHERE id = '{member}'")
    assert _val(dsn, "SELECT count(*) FROM consolidation_member_years") == "0"
    assert _val(dsn, "SELECT client_id, coalesce(shared_by::text, 'nobody') FROM consolidation_adjustments") == f"{PARENT}|nobody"


def test_a_client_deleted_is_let_go_of_by_the_group_and_takes_its_own_group_with_it(dsn):
    _with_a_year_and_an_adjustment(dsn)
    _val(dsn, f"DELETE FROM chart_of_accounts WHERE client_id = '{SUB}'; DELETE FROM clients WHERE id = '{SUB}'")
    assert _val(dsn, "SELECT name, member_client_id IS NULL FROM consolidation_members") == "Sharda|t"
    _val(dsn, f"DELETE FROM chart_of_accounts WHERE client_id = '{PARENT}'; DELETE FROM clients WHERE id = '{PARENT}'")
    assert [_val(dsn, f"SELECT count(*) FROM {t}") for t in TABLES] == ["0", "0", "0"]


def test_a_signed_in_session_reaches_none_of_it(dsn):
    _with_a_year_and_an_adjustment(dsn)
    claims = json.dumps({"sub": AUTH, "role": "authenticated"})
    for table in TABLES:
        for sql in (f"SELECT count(*) FROM public.{table}", f"DELETE FROM public.{table}", f"UPDATE public.{table} SET updated_at = now()"):
            r = _psql(dsn, f"SET request.jwt.claims = '{claims}'; SET ROLE authenticated; {sql}")
            assert r.returncode != 0 and "permission denied" in r.stderr, sql
        assert _val(dsn, f"SELECT relrowsecurity FROM pg_class WHERE oid = 'public.{table}'::regclass") == "t"


def test_the_migration_runs_twice_and_its_rollback_takes_everything_back(dsn):
    _with_a_year_and_an_adjustment(dsn)
    assert _file(dsn, MIGRATION).returncode == 0 and _val(dsn, "SELECT count(*) FROM consolidation_members") == "1"
    for _ in range(2):
        r = _file(dsn, ROLLBACK)
        assert r.returncode == 0, r.stderr
    assert _val(dsn, "SELECT count(*) FROM pg_class WHERE relname LIKE 'consolidation%'") == "0"
    assert _val(dsn, "SELECT count(*) FROM pg_constraint WHERE conname = 'clients_id_firm'") == "0"
    assert _file(dsn, MIGRATION).returncode == 0

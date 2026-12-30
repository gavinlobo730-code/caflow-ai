"""Migration 996 on real PostgreSQL: what a client's groups of accounts will not hold, and who may touch them (POST-B-189)."""
from __future__ import annotations

import os
import shutil
import subprocess
import uuid
from pathlib import Path

import pytest

MIGRATIONS = Path(__file__).resolve().parents[1] / "migrations"
_ADMIN = os.environ.get("HARNESS_PG")

pytestmark = pytest.mark.skipif(not _ADMIN or shutil.which("psql") is None, reason="needs HARNESS_PG and psql on PATH")

FIRM, OTHER, CLIENT, SECOND, STRANGER, CASH, FIRMS, NOT_OURS, TOP, BANKS, THEIRS = (
    f"99600000-0000-0000-0000-0000000000{x}" for x in ("f1", "f2", "c1", "c2", "02", "a1", "a2", "a9", "b1", "b2", "b9"))


def _file(rollback: bool) -> Path:
    return next(p for p in sorted(MIGRATIONS.glob("996_*.sql")) if ("rollback" in p.name) == rollback)


def _psql(dsn: str, sql: str, tuples: bool = False) -> subprocess.CompletedProcess:
    return subprocess.run(["psql", dsn, "-X", "-q", "-v", "ON_ERROR_STOP=1"] + (["-tA"] if tuples else []) + ["-c", sql], capture_output=True, text=True)


def _run(dsn: str, rollback: bool) -> subprocess.CompletedProcess:
    return subprocess.run(["psql", dsn, "-X", "-q", "-v", "ON_ERROR_STOP=1", "-f", str(_file(rollback))], capture_output=True, text=True)


@pytest.fixture()
def db(pg_template):
    admin = _ADMIN.strip()
    name = f"m996_{uuid.uuid4().hex[:12]}"
    admin_dsn = f"{admin} dbname=postgres"
    if _psql(admin_dsn, f'CREATE DATABASE "{name}" TEMPLATE "{pg_template.name}";').returncode != 0:
        pytest.skip("could not create throwaway db")
    dsn = f"{admin} dbname={name}"
    try:
        assert _file(False).name not in pg_template.failed, "migration 996 did not apply, so everything below would pass vacuously"
        seed = _psql(dsn, f"""
            INSERT INTO firms (id, name, email) VALUES ('{FIRM}', 'F996', 'f996@t.in'), ('{OTHER}', 'G996', 'g996@t.in');
            INSERT INTO users (id, firm_id, email, full_name, role) VALUES ('{STRANGER}', '{OTHER}', 's@g996.in', 'Stranger', 'Partner');
            INSERT INTO clients (id, firm_id, client_name, entity_type, pan) VALUES ('{CLIENT}', '{FIRM}', 'C996', 'Private Limited', 'AAACA1234A');
            INSERT INTO clients (id, firm_id, client_name, entity_type, pan) VALUES ('{SECOND}', '{FIRM}', 'D996', 'Private Limited', 'AAACB1234B');
            INSERT INTO chart_of_accounts (id, firm_id, client_id, account_code, account_name, account_type) VALUES ('{CASH}', '{FIRM}', '{CLIENT}', '1000', 'Cash', 'Asset'),
              ('{FIRMS}', '{FIRM}', NULL, '1001', 'Bank', 'Asset'), ('{NOT_OURS}', '{FIRM}', '{SECOND}', '1000', 'Cash', 'Asset');
            INSERT INTO chart_groups (id, firm_id, client_id, name, kind, parent_id) VALUES ('{TOP}', '{FIRM}', '{CLIENT}', 'Current Assets', 'Asset', NULL),
              ('{THEIRS}', '{FIRM}', '{SECOND}', 'Current Assets', 'Asset', NULL);
            INSERT INTO chart_groups (id, firm_id, client_id, name, kind, parent_id) VALUES ('{BANKS}', '{FIRM}', '{CLIENT}', 'Banks', 'Asset', '{TOP}');
        """)
        assert seed.returncode == 0, seed.stderr
        yield dsn
    finally:
        _psql(admin_dsn, f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE);')


def _one(dsn: str, sql: str) -> str:
    r = _psql(dsn, sql, tuples=True)
    assert r.returncode == 0, r.stderr
    return r.stdout.strip()


def _group(name: str, kind: str = "Asset", parent: str = "NULL", client: str = CLIENT) -> str:
    return f"INSERT INTO chart_groups (firm_id, client_id, name, kind, parent_id) VALUES ('{FIRM}', '{client}', '{name}', '{kind}', {parent})"


def _in(account: str, group: str, client: str = CLIENT) -> str:
    return f"INSERT INTO chart_group_accounts (firm_id, client_id, account_id, group_id) VALUES ('{FIRM}', '{client}', '{account}', '{group}')"


@pytest.mark.parametrize("sql,said", [
    (_group("Rents", "Expense", f"'{TOP}'"), "under_its_own_kind"),
    (_group("Banks", "Asset", f"'{THEIRS}'"), "under_its_own_kind"),
    (_group(" BANKS ", "Asset", f"'{TOP}'"), "one_name_a_place"),
    (_group("  "), "chart_groups_name"),
    (f"UPDATE chart_groups SET parent_id = id WHERE id = '{TOP}'", "not_under_itself"),
    (_in(CASH, THEIRS), "own_client"),
    (_in(NOT_OURS, TOP), "account"),
    (_in(CASH, TOP) + "; " + _in(CASH, BANKS), "one_group_an_account"),
    (_group("X") .replace("(firm_id, client_id,", "(updated_by, firm_id, client_id,").replace("VALUES (", f"VALUES ('{STRANGER}', "), "firm"),
    (f"DELETE FROM chart_groups WHERE id = '{TOP}'", "under_its_own_kind"),
])
def test_what_the_tables_will_not_hold(db, sql, said):
    r = _psql(db, sql)
    assert r.returncode != 0 and said in r.stderr, r.stderr


def test_a_firms_own_account_is_in_one_clients_group_and_none_of_anothers(db):
    assert _psql(db, _in(FIRMS, BANKS)).returncode == 0
    assert _one(db, "SELECT count(*) FROM chart_group_accounts") == "1"
    assert _psql(db, _group("Banks")).returncode == 0, "the same name in another place"


def test_the_groups_go_with_the_client_and_an_account_leaves_its_group_when_it_goes(db):
    assert _psql(db, _in(CASH, BANKS)).returncode == 0
    assert _psql(db, f"DELETE FROM chart_of_accounts WHERE id = '{CASH}'").returncode == 0
    assert _one(db, "SELECT count(*) FROM chart_group_accounts") == "0"
    r = _psql(db, f"DELETE FROM chart_of_accounts WHERE client_id = '{SECOND}'; DELETE FROM clients WHERE id IN ('{CLIENT}', '{SECOND}')")
    assert r.returncode == 0, r.stderr
    assert _one(db, "SELECT count(*) FROM chart_groups") == "0", "a group under another does not stand in the way"


def test_only_the_server_touches_them(db):
    for table in ("chart_groups", "chart_group_accounts"):
        for role in ("anon", "authenticated"):
            assert _one(db, f"SELECT bool_or(has_table_privilege('{role}', 'public.{table}', p)) FROM unnest(ARRAY['SELECT','INSERT','UPDATE','DELETE']) p;") == "f", (table, role)


def test_it_applies_twice_and_comes_off_and_goes_on_again(db):
    for rollback in (False, True, True, False):
        r = _run(db, rollback)
        assert r.returncode == 0, r.stderr

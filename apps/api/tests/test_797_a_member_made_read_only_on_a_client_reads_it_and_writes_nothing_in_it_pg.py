"""Migration 797: a member a Partner makes read-only on a client reads that client and writes nothing in it (POST-B-345).

THE RULES UNDER TEST, against a database built from every migration
    * an assignment is 'full' unless it says 'read_only', and holds no other value;
    * a member read-only on client B reads B's rows and can insert, change and delete none of them, while the same member writes
      client A, where their assignment is full; a Partner is never read-only, whatever a row says;
    * every table with an assignment-scope policy carries the three read-only policies, keyed on the same column, in the
      once-per-statement shape (an uncorrelated sub-select, never a per-row call);
    * the migration runs twice; its rollback is refused while any assignment is read-only, and otherwise removes what it added.

Runs only when HARNESS_PG is set + psql on PATH; skips in the mock-mode job.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import uuid
from pathlib import Path

import pytest

from tests._signed_in_five_table_access import give_the_five_tables_access_back

API_ROOT = Path(__file__).resolve().parents[1]
_STEM = "797_a_member_made_read_only_on_a_client_reads_it_and_writes_nothing_in_it"
MIGRATION = API_ROOT / "migrations" / f"{_STEM}.sql"
ROLLBACK = API_ROOT / "migrations" / f"{_STEM}_rollback.sql"
#: 1001's view reads the column 797 added, so it comes off before 797 does.
TEAMS_ROLLBACK = API_ROOT / "migrations" / "1001_a_team_has_clients_and_a_manager_gives_only_their_own_rollback.sql"
_ADMIN = os.environ.get("HARNESS_PG")

pytestmark = pytest.mark.skipif(not _ADMIN or shutil.which("psql") is None, reason="requires HARNESS_PG + psql")

FIRM = "79700000-0000-0000-0000-000000000001"
CLIENT_A, CLIENT_B = "79700000-1111-0000-0000-00000000000a", "79700000-1111-0000-0000-00000000000b"
EXEC_USER, EXEC_AUTH = "79700000-2222-0000-0000-000000000001", "79700000-3333-0000-0000-000000000001"
PARTNER_USER, PARTNER_AUTH = "79700000-2222-0000-0000-000000000002", "79700000-3333-0000-0000-000000000002"
#: A client table the signed-in role still holds its grants on, with every column but the keys defaulted.
TABLE = "tax_planning_records"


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


def _as(dsn: str, auth: str, sql: str, tuples: bool = True) -> subprocess.CompletedProcess:
    claims = json.dumps({"sub": auth, "role": "authenticated"})
    return _psql(dsn, f"SET request.jwt.claims = '{claims}'; SET ROLE authenticated; {sql}", tuples=tuples)


def _run_file(dsn: str, path: Path) -> subprocess.CompletedProcess:
    return subprocess.run(["psql", dsn, "-v", "ON_ERROR_STOP=1", "-X", "-q", "-f", str(path)], capture_output=True, text=True)


@pytest.fixture()
def dsn(pg_template):
    admin = _ADMIN.strip()
    name = f"e797_{uuid.uuid4().hex[:12]}"
    admin_dsn = f"{admin} dbname=postgres"
    if _psql(admin_dsn, f'CREATE DATABASE "{name}" TEMPLATE "{pg_template.name}";').returncode != 0:
        pytest.skip("could not create throwaway db")
    d = f"{admin} dbname={name}"
    try:
        assert f"{_STEM}.sql" not in pg_template.failed, "migration 797 did not apply, so everything below would pass vacuously"
        _ok(d, f"""
            INSERT INTO auth.users (id, email) VALUES ('{EXEC_AUTH}', 'e@m797.test'), ('{PARTNER_AUTH}', 'p@m797.test');
            INSERT INTO firms (id, name, email) VALUES ('{FIRM}', 'F', 'f@m797.in');
            INSERT INTO users (id, firm_id, auth_user_id, email, full_name, role, is_active)
                 VALUES ('{EXEC_USER}', '{FIRM}', '{EXEC_AUTH}', 'e@m797.test', 'E', 'Executive', true),
                        ('{PARTNER_USER}', '{FIRM}', '{PARTNER_AUTH}', 'p@m797.test', 'P', 'Partner', true);
            INSERT INTO clients (id, firm_id, client_name, entity_type) VALUES ('{CLIENT_A}', '{FIRM}', 'A', 'Private Limited'),
                                                                             ('{CLIENT_B}', '{FIRM}', 'B', 'Private Limited');
            INSERT INTO user_client_assignments (firm_id, user_id, client_id)
                 VALUES ('{FIRM}', '{EXEC_USER}', '{CLIENT_A}'), ('{FIRM}', '{EXEC_USER}', '{CLIENT_B}');
            INSERT INTO {TABLE} (firm_id, client_id, financial_year, regime) VALUES ('{FIRM}', '{CLIENT_A}', '2025-26', 'new'),
                                                                            ('{FIRM}', '{CLIENT_B}', '2025-26', 'new');
        """)
        # Migration 806 took the signed-in role's privileges on this table (POST-A-605, the first lock); this module measures
        # the policies and triggers behind it (the second), so the privilege is given back in this throwaway database.
        give_the_five_tables_access_back(d)
        yield d
    finally:
        _psql(admin_dsn, f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE);')


def _read_only(dsn: str, client: str, user: str = EXEC_USER) -> None:
    _ok(dsn, f"UPDATE user_client_assignments SET access = 'read_only' WHERE user_id = '{user}' AND client_id = '{client}'")


def test_an_assignment_is_full_unless_it_says_read_only_and_holds_no_other_value(dsn):
    assert _val(dsn, f"SELECT string_agg(DISTINCT access, ',') FROM user_client_assignments WHERE user_id = '{EXEC_USER}'") == "full"
    bad = _psql(dsn, f"UPDATE user_client_assignments SET access = 'write' WHERE user_id = '{EXEC_USER}'")
    assert bad.returncode != 0 and "user_client_assignments_access_check" in bad.stderr


def test_a_full_member_writes_both_clients(dsn):
    for client in (CLIENT_A, CLIENT_B):
        r = _as(dsn, EXEC_AUTH, f"UPDATE {TABLE} SET ppf_paise = 1 WHERE client_id = '{client}' RETURNING id")
        assert r.returncode == 0 and r.stdout.strip(), r.stderr


def test_a_read_only_member_reads_the_client_and_writes_nothing_in_it_but_writes_their_other_client(dsn):
    _read_only(dsn, CLIENT_B)
    assert _as(dsn, EXEC_AUTH, f"SELECT count(*) FROM {TABLE} WHERE client_id = '{CLIENT_B}'").stdout.strip() == "1"
    # an update and a delete reach no row of B; an insert into B is refused outright
    assert _as(dsn, EXEC_AUTH, f"UPDATE {TABLE} SET ppf_paise = 1 WHERE client_id = '{CLIENT_B}' RETURNING id").stdout.strip() == ""
    assert _as(dsn, EXEC_AUTH, f"DELETE FROM {TABLE} WHERE client_id = '{CLIENT_B}' RETURNING id").stdout.strip() == ""
    ins = _as(dsn, EXEC_AUTH, f"INSERT INTO {TABLE} (firm_id, client_id, financial_year, regime) VALUES ('{FIRM}', '{CLIENT_B}', '2024-25', 'new')")
    assert ins.returncode != 0 and "row-level security" in ins.stderr
    # moving a row of A into B is a write into B, and refused
    mv = _as(dsn, EXEC_AUTH, f"UPDATE {TABLE} SET client_id = '{CLIENT_B}' WHERE client_id = '{CLIENT_A}'")
    assert mv.returncode != 0 and "row-level security" in mv.stderr
    assert _val(dsn, f"SELECT ppf_paise FROM {TABLE} WHERE client_id = '{CLIENT_B}'") == "0"
    # client A is untouched by the restriction on B
    ok = _as(dsn, EXEC_AUTH, f"UPDATE {TABLE} SET ppf_paise = 7 WHERE client_id = '{CLIENT_A}' RETURNING ppf_paise")
    assert ok.returncode == 0 and ok.stdout.strip() == "7", ok.stderr


def test_a_partner_is_never_read_only_whatever_a_row_says(dsn):
    _ok(dsn, f"INSERT INTO user_client_assignments (firm_id, user_id, client_id, access) "
             f"VALUES ('{FIRM}', '{PARTNER_USER}', '{CLIENT_B}', 'read_only')")
    r = _as(dsn, PARTNER_AUTH, f"UPDATE {TABLE} SET ppf_paise = 9 WHERE client_id = '{CLIENT_B}' RETURNING ppf_paise")
    assert r.returncode == 0 and r.stdout.strip() == "9", r.stderr
    assert _as(dsn, PARTNER_AUTH, "SELECT count(*) FROM public.my_read_only_client_ids()").stdout.strip() == "0"


def test_every_assignment_scoped_table_carries_the_three_read_only_policies_on_the_same_column(dsn):
    rows = _val(dsn, """
        SELECT c.relname || '|' || p.polname || '|' || p.polcmd::text || '|' || p.polpermissive::text || '|'
               || coalesce(pg_get_expr(p.polqual, p.polrelid), '') || '|' || coalesce(pg_get_expr(p.polwithcheck, p.polrelid), '')
          FROM pg_policy p JOIN pg_class c ON c.oid = p.polrelid JOIN pg_namespace n ON n.oid = c.relnamespace
         WHERE n.nspname = 'public' AND (p.polname LIKE '%\\_assignment\\_scope' OR p.polname ~ '_ro_(insert|update|delete)$')
    """).splitlines()
    scope = {r.split("|")[0]: r for r in rows if "_assignment_scope|" in r}
    ro = [r.split("|") for r in rows if "_assignment_scope|" not in r]
    assert len(scope) >= 180, f"only {len(scope)} assignment-scoped tables: the catalogue read is broken"
    by_table: dict[str, set[str]] = {}
    for tbl, name, cmd, permissive, qual, check in ro:
        by_table.setdefault(tbl, set()).add(cmd)
        assert permissive == "false", f"{name} is not RESTRICTIVE"
        expr = qual or check
        # Postgres deparses `x NOT IN (SELECT ...)` as `NOT (x IN (SELECT ...))`: an uncorrelated sub-select, planned once per
        # statement, never a per-row call of the function.
        assert "(NOT ((" in expr and "::text IN ( SELECT my_read_only_client_ids()" in expr, \
            f"{name} is not the once-per-statement shape: {expr}"
        column = scope[tbl].split("|")[4].split(")::text IS NULL")[0].rsplit("(", 1)[1]
        assert f"(({column})::text IS NULL)" in expr, f"{name} keys on another column than {tbl}'s assignment scope ({column})"
    assert set(by_table) == set(scope), f"tables missing the rule: {sorted(set(scope) - set(by_table))}"
    assert all(cmds == {"a", "w", "d"} for cmds in by_table.values()), "each table carries one insert, update and delete rule"


def test_the_migration_runs_twice_and_its_rollback_is_refused_while_an_assignment_is_read_only(dsn):
    assert _run_file(dsn, MIGRATION).returncode == 0
    taken_off = _run_file(dsn, TEAMS_ROLLBACK)
    assert taken_off.returncode == 0, taken_off.stderr
    _read_only(dsn, CLIENT_B)
    refused = _run_file(dsn, ROLLBACK)
    assert refused.returncode != 0 and "rollback of 797 refused" in refused.stderr
    _ok(dsn, f"UPDATE user_client_assignments SET access = 'full' WHERE user_id = '{EXEC_USER}'")
    done = _run_file(dsn, ROLLBACK)
    assert done.returncode == 0, done.stderr
    assert _val(dsn, "SELECT count(*) FROM pg_policy WHERE polname ~ '_ro_(insert|update|delete)$'") == "0"
    assert _val(dsn, "SELECT count(*) FROM information_schema.columns WHERE table_name = 'user_client_assignments' "
                     "AND column_name = 'access'") == "0"
    assert _run_file(dsn, MIGRATION).returncode == 0

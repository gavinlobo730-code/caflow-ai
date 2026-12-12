"""Migration 823 — a signed-in session writes none of the six tables the browser used to write (ledger POST-A-619).

THE RULE
    `clients`, `customers`, `chart_of_accounts`, `client_timeline_events`, `gstr1_returns` and `gstr3b_returns` were written by
    the browser over PostgREST until 12-12-2026, where `rbac()` and the server's rules never ran. Every screen now writes them
    through a server door, and the API writes them with its privileged client carrying the person. Migration 823 revokes
    INSERT, UPDATE, DELETE and TRUNCATE from `authenticated`, `anon` and PUBLIC on the six; reading stays, and the row policies
    stay as the second lock. (Migrations 499, 513 and 549 did the same for other tables.)

WHAT IS HELD
    * (no database) the migration names the six tables and this test agrees; no screen writes any of them;
    * (database) a signed-in role effectively holds NO write privilege (table level, column level or through PUBLIC) on any
      of them, `service_role` keeps INSERT, UPDATE and DELETE on all of them, and `authenticated` still READS all of them;
    * (database) a Manager of the firm is refused INSERT, UPDATE and DELETE on each table by the PRIVILEGE ("permission denied
      for table <the table>"), whatever the row;
    * (database) the policies are untouched, the migration is idempotent, and its own rollback puts back the verbs a database
      built from the migrations held before it (the negative control: each statement is refused by something else, or
      accepted, once the privilege is back, so each refusal above was the privilege and not a malformed statement).

Runs only when HARNESS_PG is set + psql on PATH (the source scans run always).
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import uuid
from pathlib import Path

import pytest

API_ROOT = Path(__file__).resolve().parents[1]
RUNNER = API_ROOT / "scripts" / "db" / "apply_migrations.py"
MIGRATIONS = API_ROOT / "migrations"
_STEM = "823_a_signed_in_session_writes_none_of_the_six_tables_the_browser_used_to_write"
MIGRATION = MIGRATIONS / f"{_STEM}.sql"
ROLLBACK = MIGRATIONS / f"{_STEM}_rollback.sql"
_ADMIN = os.environ.get("HARNESS_PG")

SIX = ("clients", "customers", "chart_of_accounts", "client_timeline_events", "gstr1_returns", "gstr3b_returns")
#: What a database built from the migrations held for `authenticated` before 823 (read from one on 12-12-2026), so the rollback
#: has something to restore and the test something to check it against. `client_timeline_events` held only the column-level
#: UPDATE of `is_pinned` (migration 494), and `clients` no DELETE (nothing hard-deletes a client).
BEFORE = {
    "chart_of_accounts": ("INSERT", "UPDATE", "DELETE"), "customers": ("INSERT", "UPDATE", "DELETE"),
    "gstr1_returns": ("INSERT", "UPDATE", "DELETE"), "gstr3b_returns": ("INSERT", "UPDATE", "DELETE"),
    "clients": ("INSERT", "UPDATE"),
}

_NEEDS_PG = pytest.mark.skipif(
    not _ADMIN or shutil.which("psql") is None or not RUNNER.exists(),
    reason="the write-privilege proofs require HARNESS_PG + psql",
)


# ── no database ────────────────────────────────────────────────────────────────────────────────────────────────────────
def test_the_browser_writes_none_of_the_six_tables():
    import sys
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from test_direct_write_tables_are_role_guarded import _direct_write_tables
    # A web TEST that fakes a PostgREST write to `clients` (lib/supabase/plainRestFetch.test.ts drives a stubbed fetch) is not a
    # screen: only files the app ships count.
    found = {t: {f for f in files if ".test." not in f} for t, files in _direct_write_tables().items() if t in SIX}
    found = {t: files for t, files in found.items() if files}
    assert found == {}, f"a screen writes one of the six tables directly: {found}"


def test_the_migration_names_the_six_tables_and_the_test_agrees():
    sql = MIGRATION.read_text(encoding="utf-8")
    block = sql.split("tables text[] := ARRAY[", 1)[1].split("]", 1)[0]
    assert tuple(re.findall(r"'([a-z0-9_]+)'", block)) == SIX
    rollback = ROLLBACK.read_text(encoding="utf-8")
    for table in BEFORE:
        assert table in rollback, table
    assert "UPDATE (is_pinned) ON public.client_timeline_events" in rollback


# ── the database ───────────────────────────────────────────────────────────────────────────────────────────────────────
FIRM = "aaaaaaaa-0000-0000-0000-000000000823"
MANAGER_AUTH = "11111111-1111-1111-1111-000000000823"
MANAGER_USER = "bbbbbbbb-1111-1111-1111-000000000823"


def _psql(dsn: str, sql: str, tuples: bool = True) -> subprocess.CompletedProcess:
    args = ["psql", dsn, "-v", "ON_ERROR_STOP=1", "-X", "-q"] + (["-tA"] if tuples else []) + ["-f", "-"]
    return subprocess.run(args, input=sql, capture_output=True, text=True)


def _ok(dsn: str, sql: str) -> str:
    r = _psql(dsn, sql)
    assert r.returncode == 0, r.stderr
    return r.stdout.strip()


def _present(dsn: str) -> set[str]:
    have = set(_ok(dsn, "SELECT relname FROM pg_class WHERE relnamespace = 'public'::regnamespace "
                        "AND relkind = 'r';").splitlines())
    return {t for t in SIX if t in have}


def _as_manager(dsn: str, sql: str) -> subprocess.CompletedProcess:
    claims = json.dumps({"sub": MANAGER_AUTH, "role": "authenticated"})
    return _psql(dsn, f"SET request.jwt.claims = '{claims}'; SET ROLE authenticated; {sql}")


@pytest.fixture()
def db(pg_template):
    admin = _ADMIN.strip()
    dbname = f"sixwrite_m823_{uuid.uuid4().hex[:8]}"
    admin_dsn = f"{admin} dbname=postgres"
    if _psql(admin_dsn, f'CREATE DATABASE "{dbname}" TEMPLATE "{pg_template.name}";').returncode != 0:
        pytest.skip("could not create throwaway db")
    dsn = f"{admin} dbname={dbname}"
    try:
        seed = _psql(dsn, f"""
            INSERT INTO auth.users (id, email) VALUES ('{MANAGER_AUTH}', 'manager@m823.test');
            INSERT INTO firms (id, name, email) VALUES ('{FIRM}','M823 Firm','m823@test.in');
            INSERT INTO users (id, firm_id, auth_user_id, email, full_name, role, is_active)
                 VALUES ('{MANAGER_USER}', '{FIRM}', '{MANAGER_AUTH}', 'manager@m823.test', 'M', 'Manager', true);
        """)
        assert seed.returncode == 0, seed.stderr
        yield dsn
    finally:
        _psql(admin_dsn, f'DROP DATABASE IF EXISTS "{dbname}" WITH (FORCE);')


def _writable_by_a_signed_in_role(dsn: str) -> set[str]:
    rows = _ok(dsn, """
        SELECT c.relname
          FROM pg_class c
          CROSS JOIN (VALUES ('authenticated'), ('anon')) AS r(name)
         WHERE c.relnamespace = 'public'::regnamespace AND c.relkind = 'r'
           AND (has_table_privilege(r.name, c.oid, 'INSERT') OR has_table_privilege(r.name, c.oid, 'UPDATE')
                OR has_table_privilege(r.name, c.oid, 'DELETE') OR has_table_privilege(r.name, c.oid, 'TRUNCATE')
                OR has_any_column_privilege(r.name, c.oid, 'INSERT') OR has_any_column_privilege(r.name, c.oid, 'UPDATE'))
         GROUP BY c.relname;""").splitlines()
    return {r for r in rows if r in SIX}


@_NEEDS_PG
def test_the_rule_is_not_vacuous_the_six_tables_exist_on_a_scratch_database(db):
    assert _present(db) == set(SIX), sorted(set(SIX) - _present(db))


@_NEEDS_PG
def test_no_signed_in_role_holds_a_write_on_any_of_them(db):
    assert _writable_by_a_signed_in_role(db) == set(), sorted(_writable_by_a_signed_in_role(db))


@_NEEDS_PG
def test_the_api_keeps_its_write_privileges_on_every_one_of_them(db):
    lacking = [f"{t}:{v}" for t in sorted(_present(db)) for v in ("INSERT", "UPDATE", "DELETE")
               if _ok(db, f"SELECT has_table_privilege('service_role', 'public.{t}', '{v}');") != "t"]
    assert not lacking, f"service_role lacks a write privilege the API needs: {lacking}"


@_NEEDS_PG
def test_a_signed_in_member_can_still_read_the_tables(db):
    for t in sorted(_present(db)):
        assert _ok(db, f"SELECT has_table_privilege('authenticated', 'public.{t}', 'SELECT');") == "t", t


VERBS = {
    "INSERT": "INSERT INTO {t} DEFAULT VALUES;",
    "UPDATE": "UPDATE {t} SET {c} = {c} WHERE false;",
    "DELETE": "DELETE FROM {t} WHERE false;",
}


def _probe(dsn: str, verb: str, t: str) -> str:
    """The statement for one verb. An UPDATE needs a column that exists (a missing column is reported before a missing
    privilege), and `invoice_sequences` has no `id`."""
    column = _ok(dsn, f"SELECT column_name FROM information_schema.columns WHERE table_schema='public' "
                      f"AND table_name='{t}' ORDER BY ordinal_position LIMIT 1;")
    return VERBS[verb].format(t=t, c=column)


@_NEEDS_PG
@pytest.mark.parametrize("verb", sorted(VERBS))
def test_a_manager_of_the_firm_is_refused_by_the_privilege_on_every_table(db, verb):
    wrong = []
    for t in sorted(_present(db)):
        r = _as_manager(db, _probe(db, verb, t))
        if r.returncode == 0 or f"permission denied for table {t}" not in r.stderr:
            wrong.append((t, (r.stderr or "it succeeded").strip().splitlines()[-1][:120]))
    assert not wrong, f"{verb} was not refused by the privilege on: {wrong}"


@_NEEDS_PG
def test_the_rollback_gives_back_what_the_migrations_held_so_each_refusal_above_was_the_privilege(db):
    assert _psql(db, ROLLBACK.read_text(encoding="utf-8")).returncode == 0
    assert _ok(db, "SELECT has_column_privilege('authenticated', 'public.client_timeline_events', 'is_pinned', 'UPDATE');") == "t"
    for t, verbs in BEFORE.items():
        for v in verbs:
            assert _ok(db, f"SELECT has_table_privilege('authenticated', 'public.{t}', '{v}');") == "t", (t, v)
            r = _as_manager(db, _probe(db, v, t))
            assert f"permission denied for table {t}" not in r.stderr, (
                f"{t} {v}: still refused by the privilege after the rollback: {r.stderr.strip()[:160]}")
    assert _psql(db, MIGRATION.read_text(encoding="utf-8")).returncode == 0
    assert _writable_by_a_signed_in_role(db) == set(), "the migration did not revoke again after the rollback"


@_NEEDS_PG
def test_the_migration_is_idempotent_and_leaves_the_policies_alone(db):
    def policies() -> str:
        names = ", ".join(f"'{t}'" for t in SIX)
        return _ok(db, "SELECT string_agg(tablename || ':' || policyname || ':' || cmd || ':' || permissive, ',' "
                       f"ORDER BY tablename, policyname) FROM pg_policies WHERE schemaname='public' AND tablename IN ({names});")
    before = policies()
    assert before, "no policy to compare: the check would be vacuous"
    assert _psql(db, MIGRATION.read_text(encoding="utf-8")).returncode == 0
    assert policies() == before
    assert _writable_by_a_signed_in_role(db) == set()

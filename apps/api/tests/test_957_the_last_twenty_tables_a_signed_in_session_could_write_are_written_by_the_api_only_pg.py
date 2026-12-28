"""Migration 957: the last twenty tables a signed-in session could write, and no reviewed file observed, are written by the API only
(ledger POST-A-008, part 2 of 2 of its last tranche). The API's writers moved onto the privileged client first
(`test_the_last_twenty_tables_a_signed_in_session_could_write_are_written_with_the_privileged_client.py`).

WHAT THIS HOLDS (real Postgres), for each of the twenty
    * a signed-in role effectively holds no INSERT, UPDATE, DELETE or TRUNCATE (table level, column level, or through PUBLIC), still SELECTs,
      and the service role keeps its writes and runs the statements a member is refused;
    * an assigned Manager and a portal contact are refused BY THE PRIVILEGE: the statements match no row, so nothing else can refuse them;
    * a database that granted everything to PUBLIC, anon and authenticated and then applied the migration holds none of it after, a grant the
      owner cannot take back fails the migration in its own words, and running it twice changes nothing;
    * its rollback gives the three verbs back and the refusals stop (the negative control).

One throwaway database for the module: every test that changes a grant puts the migration back. Runs only when HARNESS_PG is set + psql on PATH.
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
MIGRATIONS = API_ROOT / "migrations"
_ADMIN = os.environ.get("HARNESS_PG")
_STEM = "957_the_last_twenty_tables_a_signed_in_session_could_write_are_written_by_the_api_only"
MIGRATION = (MIGRATIONS / f"{_STEM}.sql").read_text(encoding="utf-8")
ROLLBACK = (MIGRATIONS / f"{_STEM}_rollback.sql").read_text(encoding="utf-8")

TABLES = (
    "client_lifecycle_events",
    "client_period_metrics",
    "dtaa_treaty_rates",
    "engagement_events",
    "engagements",
    "entity_roles",
    "health_overrides",
    "knowledge_article_versions",
    "notifications",
    "onboarding_checklist_steps",
    "onboarding_checklists",
    "onboarding_tasks",
    "portal_messages",
    "properties",
    "proposals",
    "related_party_loans",
    "tally_migration_items",
    "tally_migration_jobs",
    "task_recurring_configs",
    "year_end_checklist_items",
)
VERBS = ("INSERT", "UPDATE", "DELETE")
MEMBER = "95700000-1111-0000-0000-000000000001"

needs_pg = pytest.mark.skipif(not _ADMIN or shutil.which("psql") is None, reason="the privilege proof requires HARNESS_PG + psql")


def _psql(dsn: str, sql: str) -> subprocess.CompletedProcess:
    return subprocess.run(["psql", dsn, "-v", "ON_ERROR_STOP=1", "-X", "-q", "-tA", "-f", "-"], input=sql, capture_output=True, text=True)


def _ok(dsn: str, sql: str) -> str:
    r = _psql(dsn, sql)
    assert r.returncode == 0, r.stderr
    return r.stdout.strip()


@pytest.fixture(scope="module")
def db(pg_template):
    admin, name = _ADMIN.strip(), f"m957_{uuid.uuid4().hex[:10]}"
    _ok(f"{admin} dbname=postgres", f'CREATE DATABASE "{name}" TEMPLATE "{pg_template.name}";')
    dsn = f"{admin} dbname={name}"
    try:
        _ok(dsn, f"""
            INSERT INTO auth.users (id, email) VALUES ('{MEMBER}', 'manager@m957.test');
            WITH f AS (INSERT INTO firms (name, email) VALUES ('M957', 'm957@test.in') RETURNING id)
            INSERT INTO users (firm_id, auth_user_id, email, full_name, role, is_active)
            SELECT id, '{MEMBER}', 'manager@m957.test', 'M', 'Manager', true FROM f;""")
        yield dsn
    finally:
        _psql(f"{admin} dbname=postgres", f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE);')


def _first_column(dsn: str, table: str) -> str:
    return _ok(dsn, f"SELECT attname FROM pg_attribute WHERE attrelid = 'public.{table}'::regclass AND attnum > 0 AND NOT attisdropped ORDER BY attnum LIMIT 1;")


def _statement(dsn: str, table: str, verb: str) -> str:
    """Names the table and matches NO row: the privilege is asked before a row is looked at, so a refusal can only be the privilege."""
    col = _first_column(dsn, table)
    return {"INSERT": f"INSERT INTO public.{table} ({col}) SELECT {col} FROM public.{table} WHERE false;",
            "UPDATE": f"UPDATE public.{table} SET {col} = {col} WHERE false;",
            "DELETE": f"DELETE FROM public.{table} WHERE false;"}[verb]


def _as(dsn: str, role: str, sql: str) -> subprocess.CompletedProcess:
    claims = f"SET request.jwt.claims = '{json.dumps({'sub': MEMBER, 'role': role})}'; " if role == "authenticated" else ""
    return _psql(dsn, f"{claims}SET ROLE {role}; {sql}")


def _held(dsn: str) -> set[str]:
    """`role:table:verb` for every write a signed-in role EFFECTIVELY holds: at table level, at column level, or through PUBLIC."""
    names = ", ".join(f"('{t}')" for t in TABLES)
    return set(_ok(dsn, f"""
        SELECT r.name || ':' || t.name || ':' || v.verb
          FROM (VALUES ('authenticated'), ('anon')) AS r(name) CROSS JOIN (VALUES {names}) AS t(name)
          CROSS JOIN (VALUES ('INSERT'), ('UPDATE'), ('DELETE'), ('TRUNCATE')) AS v(verb)
         WHERE has_table_privilege(r.name, 'public.' || t.name, v.verb)
            OR (v.verb IN ('INSERT', 'UPDATE') AND has_any_column_privilege(r.name, 'public.' || t.name, v.verb));""").splitlines())


# ── no database: the file ───────────────────────────────────────────────────
def test_the_migration_names_the_twenty_and_the_rollback_gives_back_what_production_held():
    assert len(TABLES) == 20
    for text in (MIGRATION, ROLLBACK):
        assert tuple(re.findall(r"'([a-z_0-9]+)'", re.search(r"ARRAY\[([^\]]+)\] LOOP", text).group(1))) == TABLES
    for table in TABLES:
        assert f"REVOKE INSERT, UPDATE, DELETE, TRUNCATE ON public.{table} FROM PUBLIC, authenticated, anon;" in MIGRATION, table
    assert "GRANT INSERT, UPDATE, DELETE ON public.%I TO authenticated" in ROLLBACK


def test_the_comparison_with_productions_grants_reads_the_twenty_as_in_flight():
    from tests.test_the_grants_match_production_pg import in_flight
    assert set(TABLES) <= in_flight(956), sorted(set(TABLES) - in_flight(956))


def test_they_are_the_tables_the_writer_rule_and_the_closed_list_name():
    from tests import test_the_last_twenty_tables_a_signed_in_session_could_write_are_written_with_the_privileged_client as part_1
    assert set(TABLES) == set(part_1.TABLES)
    closed = (API_ROOT / "tests" / "fixtures" / "tables_the_signed_in_role_cannot_write.txt").read_text(encoding="utf-8").splitlines()
    assert set(TABLES) <= set(closed)


# ── the privileges ──────────────────────────────────────────────────────────
@needs_pg
def test_a_signed_in_role_holds_no_write_on_any_of_them_and_still_reads(db):
    assert _held(db) == set()
    for table in TABLES:
        assert _as(db, "authenticated", f"SELECT count(*) FROM public.{table};").returncode == 0, table


@needs_pg
@pytest.mark.parametrize("verb", VERBS)
def test_a_member_is_refused_by_the_privilege_and_the_server_runs_the_same_statement(db, verb):
    for table in TABLES:
        said = _as(db, "authenticated", _statement(db, table, verb))
        assert said.returncode != 0 and f"permission denied for table {table}" in said.stderr, (table, said.stderr or "it went through")
        server = _as(db, "service_role", _statement(db, table, verb))
        assert server.returncode == 0, (table, server.stderr)


@needs_pg
def test_its_rollback_gives_the_verbs_back_and_the_refusals_stop(db):
    _ok(db, ROLLBACK)
    try:
        assert _held(db) == {f"authenticated:{t}:{v}" for t in TABLES for v in VERBS}
        for table in TABLES:
            for verb in VERBS:
                again = _as(db, "authenticated", _statement(db, table, verb))
                assert again.returncode == 0, (table, verb, again.stderr)
    finally:
        _ok(db, MIGRATION)
    assert _held(db) == set()


@needs_pg
def test_what_the_platform_grants_and_what_reaches_a_role_another_way_is_removed(db):
    """The throwaway database has none of the platform's default privileges: TRUNCATE, `anon`, PUBLIC and a column grant are given first."""
    for table in TABLES:
        _ok(db, f"GRANT ALL ON public.{table} TO authenticated, anon; GRANT INSERT ON public.{table} TO PUBLIC; "
                f"GRANT UPDATE ({_first_column(db, table)}) ON public.{table} TO authenticated;")
    assert len(_held(db)) == 20 * 2 * 4
    for _ in range(2):                  # twice: it is idempotent
        _ok(db, MIGRATION)
        assert _held(db) == set()


@needs_pg
def test_a_grant_the_owner_cannot_take_back_fails_the_migration_in_its_own_words(db):
    grantor = f"m957_g_{uuid.uuid4().hex[:8]}"
    _ok(db, f"CREATE ROLE {grantor} NOLOGIN; GRANT INSERT ON public.engagements TO {grantor} WITH GRANT OPTION; SET ROLE {grantor}; "
            "GRANT INSERT ON public.engagements TO authenticated; RESET ROLE;")
    try:
        said = _psql(db, MIGRATION)
        assert said.returncode != 0 and "migration 957: authenticated still holds INSERT on engagements" in said.stderr, said.stderr
    finally:
        _psql(db, f"DROP OWNED BY {grantor}; DROP ROLE IF EXISTS {grantor};")

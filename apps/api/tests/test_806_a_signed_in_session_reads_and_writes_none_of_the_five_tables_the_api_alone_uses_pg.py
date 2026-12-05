"""Migration 806: a signed-in session reads and writes none of the five tables the API alone uses (POST-A-605).

THE RULES UNDER TEST, against a database built from every migration
    * neither `authenticated` nor `anon` holds any privilege, at table or column level, on `scheduled_reports`, `tax_audits`,
      `loans`, `fixed_deposits` or `tax_planning_records`, and a PostgREST-shaped call as a signed-in member is refused on every
      verb; the service role keeps SELECT, INSERT, UPDATE and DELETE;
    * the migration revokes what it names and its rollback gives back exactly that, so the two lists are one;
    * the migration's own check refuses in words when a column-level grant is left (the negative control for that check), and a
      second run passes;
    * the row policies are left in place, as the lock behind this one.
The role-by-table matrix holds the same five, every actor, and measures their policies with this rollback applied.

Runs only when HARNESS_PG is set + psql on PATH; skips in the mock-mode job, except the file checks, which always run.
"""
from __future__ import annotations

import os
import re
import shutil
import subprocess
import uuid
from pathlib import Path

import pytest

API = Path(__file__).resolve().parents[1]
_STEM = "806_a_signed_in_session_reads_and_writes_none_of_the_five_tables_the_api_alone_uses"
MIGRATION = API / "migrations" / f"{_STEM}.sql"
ROLLBACK = API / "migrations" / f"{_STEM}_rollback.sql"
FIVE = {"scheduled_reports", "tax_audits", "loans", "fixed_deposits", "tax_planning_records"}
VERBS = ("SELECT", "INSERT", "UPDATE", "DELETE", "TRUNCATE")
_ADMIN = os.environ.get("HARNESS_PG")
_NEEDS_PG = pytest.mark.skipif(not _ADMIN or shutil.which("psql") is None, reason="requires HARNESS_PG + psql")


def test_the_migration_revokes_exactly_the_five_and_the_rollback_restores_exactly_them():
    named = set(re.findall(r"'([a-z_]+)'", MIGRATION.read_text().split("tables text[] := ARRAY[", 1)[1].split("]", 1)[0]))
    assert named == FIVE
    grant = re.search(r"GRANT SELECT, INSERT, UPDATE, DELETE ON (.*?) TO authenticated;", ROLLBACK.read_text(), re.S)
    assert set(re.findall(r"public\.([a-z_]+)", grant.group(1))) == FIVE


def _psql(dsn: str, sql: str) -> subprocess.CompletedProcess:
    return subprocess.run(["psql", dsn, "-v", "ON_ERROR_STOP=1", "-X", "-q", "-tA", "-c", sql], capture_output=True, text=True)


def _file(dsn: str, path: Path) -> subprocess.CompletedProcess:
    return subprocess.run(["psql", dsn, "-v", "ON_ERROR_STOP=1", "-X", "-q", "-f", str(path)], capture_output=True, text=True)


def _held(dsn: str, role: str) -> dict[str, list[str]]:
    out = {}
    for t in sorted(FIVE):
        verbs = [v for v in VERBS
                 if _psql(dsn, f"SELECT has_table_privilege('{role}', 'public.{t}', '{v}');").stdout.strip() == "t"]
        cols = _psql(dsn, f"SELECT has_any_column_privilege('{role}', 'public.{t}', 'SELECT') "
                          f"OR has_any_column_privilege('{role}', 'public.{t}', 'INSERT') "
                          f"OR has_any_column_privilege('{role}', 'public.{t}', 'UPDATE');").stdout.strip()
        if verbs or cols == "t":
            out[t] = verbs + (["column"] if cols == "t" else [])
    return out


@pytest.fixture()
def dsn(pg_template):
    admin = _ADMIN.strip()
    name = f"e806_{uuid.uuid4().hex[:12]}"
    admin_dsn = f"{admin} dbname=postgres"
    if subprocess.run(["psql", admin_dsn, "-X", "-q", "-c", f'CREATE DATABASE "{name}" TEMPLATE "{pg_template.name}";'],
                      capture_output=True, text=True).returncode != 0:
        pytest.skip("could not create throwaway db")
    try:
        assert f"{_STEM}.sql" not in pg_template.failed, "migration 806 did not apply, so everything below would pass vacuously"
        yield f"{admin} dbname={name}"
    finally:
        subprocess.run(["psql", admin_dsn, "-X", "-q", "-c", f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE);'],
                       capture_output=True, text=True)


@_NEEDS_PG
@pytest.mark.parametrize("role", ["authenticated", "anon"])
def test_no_signed_in_role_holds_any_privilege_on_the_five(dsn, role):
    assert _held(dsn, role) == {}


@_NEEDS_PG
def test_the_service_role_keeps_what_the_api_needs(dsn):
    held = _held(dsn, "service_role")
    assert set(held) == FIVE and all({"SELECT", "INSERT", "UPDATE", "DELETE"} <= set(v) for v in held.values()), held


@_NEEDS_PG
@pytest.mark.parametrize("table", sorted(FIVE))
def test_a_postgrest_shaped_call_as_a_signed_in_member_is_refused(dsn, table):
    for sql in (f"SELECT count(*) FROM public.{table}", f"DELETE FROM public.{table} WHERE false",
                f"UPDATE public.{table} SET firm_id = firm_id WHERE false"):
        r = _psql(dsn, f"SET ROLE authenticated; {sql};")
        assert r.returncode != 0 and "permission denied" in r.stderr, (sql, r.stderr)


@_NEEDS_PG
def test_the_policies_are_left_as_the_second_lock(dsn):
    for t in sorted(FIVE):
        n = _psql(dsn, f"SELECT count(*) FROM pg_policy WHERE polrelid = 'public.{t}'::regclass;").stdout.strip()
        assert int(n) > 0, f"{t} has no row policy left"
        assert _psql(dsn, f"SELECT relrowsecurity FROM pg_class WHERE oid = 'public.{t}'::regclass;").stdout.strip() == "t", t


@_NEEDS_PG
def test_the_rollback_gives_back_exactly_what_was_held_and_the_migration_takes_it_again(dsn):
    r = _file(dsn, ROLLBACK)
    assert r.returncode == 0, r.stderr
    assert _held(dsn, "authenticated") == {t: ["SELECT", "INSERT", "UPDATE", "DELETE"] + ["column"] for t in FIVE}
    for _ in range(2):
        r = _file(dsn, MIGRATION)
        assert r.returncode == 0, r.stderr
        assert _held(dsn, "authenticated") == {}


@_NEEDS_PG
def test_the_migrations_own_check_refuses_in_words_when_a_privilege_is_left(dsn):
    """Negative control for the check at the migration's end: over a database that holds the grants (its rollback applied), the
    migration run WITHOUT its REVOKE line must stop in its own words and change nothing. (No grant can be made to survive the
    REVOKE from outside here: a column grant goes with the table one, and the signed-in role does not inherit from another.)"""
    assert _file(dsn, ROLLBACK).returncode == 0
    without_revoke = "\n".join(line for line in MIGRATION.read_text().splitlines() if "EXECUTE format('REVOKE" not in line)
    assert without_revoke != MIGRATION.read_text()
    r = subprocess.run(["psql", dsn, "-v", "ON_ERROR_STOP=1", "-X", "-q", "-c", without_revoke], capture_output=True, text=True)
    assert r.returncode != 0 and "migration 806: authenticated still holds SELECT on scheduled_reports" in r.stderr, r.stderr
    assert set(_held(dsn, "authenticated")) == FIVE, "a refused run changed something"

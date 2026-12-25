"""Migration 910 — the practice's fee billing is a Partner's in the database too (ledger POST-A-879, part 2 of 2).

WHAT WAS WRONG
    The owner's rule of 21-11-2026 is that the practice's own records and its fee billing are a Partner's by the role, whatever the grid
    says. `public.my_permission` still honoured a stored grant on `practice` or `billing`, and `billing_schedules` still gave the
    signed-in role INSERT, UPDATE, DELETE and TRUNCATE (read from production on 26-12-2026; no such grant was stored).

WHAT THIS HOLDS (real Postgres)
    * A GRANT on either resource opens nothing for a Manager, a BLOCK still takes it from a Partner, and every other pair is answered as
      before; the two resources in the SQL are the ones in `core.permission_words.PARTNERS_ALONE`.
    * THE FUNCTION is migration 530's with one branch added, and keeps its owner rights, its search path and who may run it.
    * A SIGNED-IN SESSION, a Partner's included, writes no `billing_schedules` row and still reads them; the service role writes.
    * IDEMPOTENT; the closing check fails when a write cannot be taken; the rollback puts both back (the negative control).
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

from core.permission_words import PARTNERS_ALONE

API_ROOT = Path(__file__).resolve().parents[1]
MIGRATIONS = API_ROOT / "migrations"
RUNNER = API_ROOT / "scripts" / "db" / "apply_migrations.py"
_ADMIN = os.environ.get("HARNESS_PG")
_STEM = "910_the_practices_fee_billing_is_a_partners_in_the_database_too"
MIGRATION, ROLLBACK = MIGRATIONS / f"{_STEM}.sql", MIGRATIONS / f"{_STEM}_rollback.sql"

FIRM, CLIENT = "91000000-0000-0000-0000-000000000001", "91000000-0000-0000-0000-0000000000a1"
PARTNER, MANAGER = "91000000-0000-0000-0000-00000000000a", "91000000-0000-0000-0000-00000000000b"
AUTH = {PARTNER: "91000000-1111-0000-0000-00000000000a", MANAGER: "91000000-1111-0000-0000-00000000000b"}

needs_pg = pytest.mark.skipif(not _ADMIN or shutil.which("psql") is None or not RUNNER.exists(),
                              reason="the partner-only billing proof requires HARNESS_PG + psql")


def _function(sql: str) -> str:
    return re.search(r"CREATE OR REPLACE FUNCTION public\.my_permission\(.*?\n\$\$;", sql, re.S).group(0)


def _ancestor() -> str:
    """The last migration before 910 that defines the function, found by scanning, so this cannot be pointed at a stale one."""
    found = [p for p in sorted(MIGRATIONS.glob("[0-9]*.sql")) if not p.stem.endswith("_rollback") and int(p.name[:3]) < 910
             and "CREATE OR REPLACE FUNCTION public.my_permission(" in p.read_text(encoding="utf-8")]
    return _function(found[-1].read_text(encoding="utf-8"))


# ── the files ─────────────────────────────────────────────────────────────────
def test_the_function_is_its_ancestors_with_one_branch_added_and_the_rollback_is_the_ancestor():
    new, old = _function(MIGRATION.read_text(encoding="utf-8")), _ancestor()
    branch = re.search(r"  IF v_granted IS TRUE AND my_permission\.resource IN \(.*?\n  END IF;\n\n", new, re.S).group(0)
    assert new.replace(branch, "") == old
    assert _function(ROLLBACK.read_text(encoding="utf-8")) == old


def test_the_sql_names_the_resources_the_api_names():
    named = re.search(r"my_permission\.resource IN \(([^)]*)\) THEN", _function(MIGRATION.read_text(encoding="utf-8"))).group(1)
    assert set(re.findall(r"'([a-z_]+)'", named)) == set(PARTNERS_ALONE)


def test_production_and_the_migrations_are_compared_as_a_table_in_flight():
    from tests.test_the_grants_match_production_pg import in_flight
    assert "billing_schedules" in in_flight(909)


# ── the database ──────────────────────────────────────────────────────────────
def _psql(dsn: str, sql: str) -> subprocess.CompletedProcess:
    return subprocess.run(["psql", dsn, "-v", "ON_ERROR_STOP=1", "-X", "-q", "-tA", "-f", "-"], input=sql, capture_output=True, text=True)


def _ok(dsn: str, sql: str) -> str:
    r = _psql(dsn, sql)
    assert r.returncode == 0, r.stderr
    return r.stdout.strip()


def _as(user: str, sql: str, dsn: str) -> subprocess.CompletedProcess:
    claims = json.dumps({"sub": AUTH[user], "role": "authenticated"})
    return _psql(dsn, f"SET request.jwt.claims = '{claims}'; SET ROLE authenticated; {sql}")


def _may(dsn: str, user: str, resource: str, action: str) -> bool:
    r = _as(user, f"SELECT public.my_permission('{resource}', '{action}', 'Partner');", dsn)
    assert r.returncode == 0, r.stderr
    return r.stdout.strip() == "t"


def _tick(dsn: str, user: str, resource: str, action: str, granted: bool) -> None:
    _ok(dsn, f"""INSERT INTO user_permissions (firm_id, user_id, resource, action, granted)
                 VALUES ('{FIRM}', '{user}', '{resource}', '{action}', {str(granted).lower()})
                 ON CONFLICT (user_id, resource, action) DO UPDATE SET granted = EXCLUDED.granted;""")


_STATEMENTS = {
    "INSERT": "INSERT INTO public.billing_schedules (id) SELECT id FROM public.billing_schedules WHERE false;",
    "UPDATE": "UPDATE public.billing_schedules SET id = id WHERE false;",
    "DELETE": "DELETE FROM public.billing_schedules WHERE false;",
}


@pytest.fixture()
def db(pg_template):
    admin = _ADMIN.strip()
    name = f"m910_{uuid.uuid4().hex[:10]}"
    admin_dsn = f"{admin} dbname=postgres"
    if _psql(admin_dsn, f'CREATE DATABASE "{name}" TEMPLATE "{pg_template.name}";').returncode != 0:
        pytest.skip("could not create throwaway db")
    dsn = f"{admin} dbname={name}"
    try:
        _ok(dsn, f"""
            INSERT INTO auth.users (id, email) VALUES ('{AUTH[PARTNER]}', 'p@m910.test'), ('{AUTH[MANAGER]}', 'm@m910.test');
            INSERT INTO firms (id, name, email) VALUES ('{FIRM}', 'M910 Firm', 'm910@test.in');
            INSERT INTO users (id, firm_id, auth_user_id, email, full_name, role, is_active) VALUES
                 ('{PARTNER}', '{FIRM}', '{AUTH[PARTNER]}', 'p@m910.test', 'P', 'Partner', true),
                 ('{MANAGER}', '{FIRM}', '{AUTH[MANAGER]}', 'm@m910.test', 'M', 'Manager', true);
            INSERT INTO clients (id, firm_id, client_name, entity_type) VALUES ('{CLIENT}', '{FIRM}', 'Client A', 'Private Limited');
            INSERT INTO user_client_assignments (firm_id, user_id, client_id) VALUES ('{FIRM}', '{MANAGER}', '{CLIENT}');
        """)
        yield dsn
    finally:
        _psql(admin_dsn, f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE);')


@needs_pg
@pytest.mark.parametrize("resource, action", [("billing", "read"), ("billing", "write"), ("practice", "read"), ("practice", "write")])
def test_a_grant_opens_nothing_and_a_block_is_honoured(db, resource, action):
    _tick(db, MANAGER, resource, action, True)
    assert _may(db, MANAGER, resource, action) is False
    assert _may(db, PARTNER, resource, action) is True
    _tick(db, PARTNER, resource, action, True)
    assert _may(db, PARTNER, resource, action) is True
    _tick(db, PARTNER, resource, action, False)
    assert _may(db, PARTNER, resource, action) is False


@needs_pg
def test_every_other_pair_is_answered_as_before(db):
    _tick(db, MANAGER, "assignment", "write", True)
    assert _may(db, MANAGER, "assignment", "write") is True and _may(db, MANAGER, "firm", "write") is False
    _tick(db, PARTNER, "team", "write", False)
    assert _may(db, PARTNER, "team", "write") is True, "a Partner keeps the four pairs that reach the access screen"


@needs_pg
def test_the_function_keeps_its_rights_and_who_may_run_it(db):
    asked = """SELECT prosecdef::text || '|' || provolatile::text || '|' || array_to_string(proconfig, ',') || '|' || coalesce(proacl::text, '')
                 FROM pg_proc WHERE oid = 'public.my_permission(text,text,text)'::regprocedure;"""
    _ok(db, ROLLBACK.read_text(encoding="utf-8"))
    before = _ok(db, asked)
    assert before.startswith("true|s|search_path=public, pg_catalog|") and "authenticated=X" in before
    _ok(db, MIGRATION.read_text(encoding="utf-8"))
    assert _ok(db, asked) == before


@needs_pg
@pytest.mark.parametrize("verb", sorted(_STATEMENTS))
def test_nobody_signed_in_writes_a_schedule_and_the_service_role_does(db, verb):
    for who in (PARTNER, MANAGER):
        r = _as(who, _STATEMENTS[verb], db)
        assert r.returncode != 0 and "permission denied for table billing_schedules" in r.stderr, r.stderr
    assert _as(PARTNER, "SELECT count(*) FROM public.billing_schedules;", db).returncode == 0, "reading is unchanged"
    assert _psql(db, "SET ROLE service_role; " + _STATEMENTS[verb]).returncode == 0


@needs_pg
def test_it_takes_every_grant_away_is_idempotent_and_fails_when_it_cannot(db):
    _ok(db, "GRANT ALL ON public.billing_schedules TO PUBLIC, anon, authenticated; GRANT INSERT (id) ON public.billing_schedules TO anon;")
    for _ in range(2):
        r = _psql(db, MIGRATION.read_text(encoding="utf-8"))
        assert r.returncode == 0, r.stderr
    held = "SELECT has_table_privilege('authenticated','public.billing_schedules','UPDATE') OR has_any_column_privilege('anon','public.billing_schedules','INSERT');"
    assert _ok(db, held) == "f"
    grantor = f"m910_g_{uuid.uuid4().hex[:8]}"
    _ok(db, f"CREATE ROLE {grantor} NOLOGIN; GRANT INSERT ON public.billing_schedules TO {grantor} WITH GRANT OPTION; "
            f"SET ROLE {grantor}; GRANT INSERT ON public.billing_schedules TO authenticated; RESET ROLE;")
    try:
        r = _psql(db, MIGRATION.read_text(encoding="utf-8"))
        assert r.returncode != 0 and "migration 910: authenticated still holds INSERT on billing_schedules" in r.stderr, r.stderr
    finally:
        _psql(db, f"DROP OWNED BY {grantor}; DROP ROLE IF EXISTS {grantor};")


@needs_pg
def test_its_rollback_brings_both_back(db):
    """The negative control: without the migration the grant counts and the statements refused above go through."""
    _tick(db, MANAGER, "billing", "read", True)
    r = _psql(db, ROLLBACK.read_text(encoding="utf-8"))
    assert r.returncode == 0, r.stderr
    assert _may(db, MANAGER, "billing", "read") is True
    for verb, sql in _STATEMENTS.items():
        assert _as(PARTNER, sql, db).returncode == 0, verb

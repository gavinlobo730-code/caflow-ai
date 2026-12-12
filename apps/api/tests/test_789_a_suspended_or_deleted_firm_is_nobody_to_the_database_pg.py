"""Migration 789 — a suspended or soft-deleted firm is nobody to the database, as it already is to the API (ledger POST-B-011).

WHAT IS HELD, on a database built from every migration, signed in as each person
    * A member of an open firm reads their firm's client and adds a customer, as before.
    * A member of a firm the platform administrator SUSPENDED (firms.is_active = false) or SOFT-DELETED (firms.deleted_at set) is
      nobody: the three helpers answer NULL, no client row is read, and a write is refused. Their sessions were NOT revoked here, so
      what refuses them is the firm and nothing else.
    * Reopening the firm gives the member their access back (the suspension is undone by the service role, which is unaffected).
    * public.firm_is_open answers TRUE or FALSE and never NULL, FALSE for a firm that does not exist; it is not SECURITY DEFINER and
      nobody signed in may call it directly (the helpers, which are, ask it as their owner).
    * The rollback gives the suspended member their reach back and the migration applies again (idempotent).

Runs only when HARNESS_PG is set + psql on PATH; skips in the mock-mode CI job.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import uuid
from pathlib import Path

import pytest

from tests._signed_in_writes_handed_back import hand_back

API_ROOT = Path(__file__).resolve().parents[1]
RUNNER = API_ROOT / "scripts" / "db" / "apply_migrations.py"
_STEM = "789_a_suspended_or_deleted_firm_is_nobody_to_the_database"
MIGRATION = API_ROOT / "migrations" / f"{_STEM}.sql"
ROLLBACK = API_ROOT / "migrations" / f"{_STEM}_rollback.sql"
_ADMIN = os.environ.get("HARNESS_PG")

_NEEDS_PG = pytest.mark.skipif(
    not _ADMIN or shutil.which("psql") is None or not RUNNER.exists(),
    reason="the row-security proofs require HARNESS_PG + psql",
)

FIRMS = {"open": "78900000-0000-0000-0000-00000000000a", "suspended": "78900000-0000-0000-0000-00000000000b",
         "deleted": "78900000-0000-0000-0000-00000000000c"}
CLIENTS = {k: f"78900000-0000-0000-0000-0000000000c{i}" for i, k in enumerate(FIRMS, 1)}
PEOPLE = {k: (f"78900000-0000-0000-0000-0000000000a{i}", f"78900000-1111-0000-0000-0000000000a{i}") for i, k in enumerate(FIRMS, 1)}


def _psql(dsn: str, sql: str) -> subprocess.CompletedProcess:
    return subprocess.run(["psql", dsn, "-v", "ON_ERROR_STOP=1", "-X", "-q", "-tA", "-f", "-"], input=sql, capture_output=True, text=True)


def _ok(dsn: str, sql: str) -> str:
    r = _psql(dsn, sql)
    assert r.returncode == 0, r.stderr
    return r.stdout.strip()


def _as(dsn: str, firm: str, sql: str) -> subprocess.CompletedProcess:
    claims = json.dumps({"sub": PEOPLE[firm][1], "role": "authenticated"})
    return _psql(dsn, f"SET request.jwt.claims = '{claims}'; SET ROLE authenticated; {sql}")


def _last(r: subprocess.CompletedProcess) -> str:
    assert r.returncode == 0, r.stderr
    lines = r.stdout.strip().splitlines()
    return lines[-1] if lines else ""


@pytest.fixture()
def db(pg_template):
    admin = _ADMIN.strip()
    dbname = f"firm_m789_{uuid.uuid4().hex[:8]}"
    admin_dsn = f"{admin} dbname=postgres"
    if _psql(admin_dsn, f'CREATE DATABASE "{dbname}" TEMPLATE "{pg_template.name}";').returncode != 0:
        pytest.skip("could not create throwaway db")
    dsn = f"{admin} dbname={dbname}"
    # Migration 823 (POST-A-619) took the signed-in role's writes on customers: this file measures the policies and
    # triggers behind that privilege (the second lock), so the writes are handed back in this throwaway copy.
    assert hand_back(dsn, ["customers"]) == sorted(["customers"])
    try:
        assert f"{_STEM}.sql" not in pg_template.failed, "migration 789 did not apply, so everything below would pass vacuously"
        seed = "".join(
            f"INSERT INTO firms (id, name, email) VALUES ('{fid}', 'Firm {k}', '{k}@m789.in');"
            f"INSERT INTO auth.users (id, email) VALUES ('{PEOPLE[k][1]}', '{k}@m789.test');"
            f"INSERT INTO users (id, firm_id, auth_user_id, email, full_name, role, is_active)"
            f"  VALUES ('{PEOPLE[k][0]}', '{fid}', '{PEOPLE[k][1]}', '{k}@m789.test', '{k}', 'Partner', true);"
            f"INSERT INTO clients (id, firm_id, client_name, entity_type) VALUES ('{CLIENTS[k]}', '{fid}', 'Client {k}', 'Private Limited');"
            for k, fid in FIRMS.items()
        )
        seed += (f"UPDATE firms SET is_active = false WHERE id = '{FIRMS['suspended']}';"
                 f"UPDATE firms SET deleted_at = now(), is_active = false WHERE id = '{FIRMS['deleted']}';")
        r = _psql(dsn, seed)
        assert r.returncode == 0, r.stderr
        yield dsn
    finally:
        _psql(admin_dsn, f'DROP DATABASE IF EXISTS "{dbname}" WITH (FORCE);')


def _reach(dsn: str, firm: str) -> tuple[str, str]:
    """(get_my_firm_id, clients the member reads) as that firm's Partner."""
    firm_id = _last(_as(dsn, firm, "SELECT coalesce(public.get_my_firm_id()::text, 'none');"))
    seen = _last(_as(dsn, firm, "SELECT count(*) FROM clients;"))
    return firm_id, seen


@_NEEDS_PG
def test_a_member_of_an_open_firm_reads_and_writes_as_before(db):
    assert _reach(db, "open") == (FIRMS["open"], "1")
    r = _as(db, "open", f"INSERT INTO customers (firm_id, client_id, name) VALUES ('{FIRMS['open']}', '{CLIENTS['open']}', 'Open Co') RETURNING name;")
    assert r.returncode == 0 and "Open Co" in r.stdout, r.stderr


@_NEEDS_PG
@pytest.mark.parametrize("firm", ["suspended", "deleted"])
def test_a_member_of_a_suspended_or_deleted_firm_is_nobody(db, firm):
    assert _reach(db, firm) == ("none", "0")
    assert _last(_as(db, firm, "SELECT coalesce(public.get_my_role(), 'none') || '/' || coalesce(public.get_my_user_id()::text, 'none');")) == "none/none"
    r = _as(db, firm, f"INSERT INTO customers (firm_id, client_id, name) VALUES ('{FIRMS[firm]}', '{CLIENTS[firm]}', 'Closed Co');")
    assert r.returncode != 0, "a member of a closed firm wrote a customer"
    # the person's own session was never revoked: what refuses them is the firm
    assert _ok(db, f"SELECT sessions_revoked_at IS NULL AND is_active FROM users WHERE id = '{PEOPLE[firm][0]}';") == "t"


@_NEEDS_PG
def test_reopening_the_firm_gives_the_access_back(db):
    assert _reach(db, "suspended") == ("none", "0")
    _ok(db, f"UPDATE firms SET is_active = true WHERE id = '{FIRMS['suspended']}';")
    assert _reach(db, "suspended") == (FIRMS["suspended"], "1")


@_NEEDS_PG
def test_firm_is_open_is_never_null_and_nobody_signed_in_may_ask_it_directly(db):
    assert _ok(db, f"SELECT public.firm_is_open('{FIRMS['open']}');") == "t"
    assert _ok(db, f"SELECT public.firm_is_open('{FIRMS['suspended']}');") == "f"
    assert _ok(db, f"SELECT public.firm_is_open('{FIRMS['deleted']}');") == "f"
    assert _ok(db, "SELECT public.firm_is_open('78900000-0000-0000-0000-0000000000ff');") == "f", "a firm that does not exist is not open"
    assert _ok(db, "SELECT public.firm_is_open(NULL) IS NOT NULL;") == "t"
    for role in ("authenticated", "anon"):
        assert _ok(db, f"SELECT has_function_privilege('{role}', 'public.firm_is_open(uuid)', 'EXECUTE');") == "f", role
    assert _ok(db, "SELECT prosecdef FROM pg_proc WHERE proname = 'firm_is_open';") == "f"


@_NEEDS_PG
def test_the_rollback_gives_the_reach_back_and_the_migration_applies_again(db):
    _ok(db, ROLLBACK.read_text(encoding="utf-8"))
    assert _reach(db, "suspended") == (FIRMS["suspended"], "1"), "after the rollback the database no longer asks the firm"
    assert _ok(db, "SELECT count(*) FROM pg_proc WHERE proname = 'firm_is_open';") == "0"
    _ok(db, MIGRATION.read_text(encoding="utf-8"))
    _ok(db, MIGRATION.read_text(encoding="utf-8"))
    assert _reach(db, "suspended") == ("none", "0")
    assert _reach(db, "open") == (FIRMS["open"], "1")

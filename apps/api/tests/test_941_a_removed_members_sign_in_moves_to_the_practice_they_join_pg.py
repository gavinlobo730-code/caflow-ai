"""Migration 941 on real PostgreSQL: a removed member's sign-in moves to the practice they join, whole or not at all (POST-A-939).

WHAT IS PROVEN HERE: the move links the invited row, uses the invitation up, carries the marks that ended the person's earlier sessions, leaves the
old row its name and the sign-in it had, and writes one line in the old practice's audit log that says nothing of where they went; a sign-in whose
owner was not removed is refused, and so is an invitation that is shut, with NOTHING changed either way; without an invitation it only lets go; no
signed-in session may call it; and the row they left makes them nobody in that practice to every row rule.

Runs only when HARNESS_PG is set and psql is on PATH, like every *_pg test.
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
_ADMIN = os.environ.get("HARNESS_PG")

pytestmark = pytest.mark.skipif(not _ADMIN or shutil.which("psql") is None, reason="needs HARNESS_PG and psql on PATH")

A, B = "94100000-0000-0000-0000-0000000000fa", "94100000-0000-0000-0000-0000000000fb"
OLD, NEW = "94100000-0000-0000-0000-0000000000a1", "94100000-0000-0000-0000-0000000000b1"
SIGN_IN = "94100000-0000-0000-0000-00000000aaaa"
MOVE = f"SELECT public.move_a_removed_members_sign_in('{SIGN_IN}', '{NEW}', '{B}')"


def _file(rollback: bool) -> Path:
    return next(p for p in sorted(MIGRATIONS.glob("941_*.sql")) if ("rollback" in p.name) == rollback)


def _psql(dsn: str, sql: str, tuples: bool = False) -> subprocess.CompletedProcess:
    args = ["psql", dsn, "-X", "-q", "-v", "ON_ERROR_STOP=1", "-v", "VERBOSITY=verbose"] + (["-tA"] if tuples else [])
    return subprocess.run(args + ["-c", sql], capture_output=True, text=True)


@pytest.fixture()
def db(pg_template):
    admin = _ADMIN.strip()
    name = f"m941_{uuid.uuid4().hex[:12]}"
    admin_dsn = f"{admin} dbname=postgres"
    if _psql(admin_dsn, f'CREATE DATABASE "{name}" TEMPLATE "{pg_template.name}";').returncode != 0:
        pytest.skip("could not create throwaway db")
    dsn = f"{admin} dbname={name}"
    try:
        assert _file(False).name not in pg_template.failed, "migration 941 did not apply, so everything below would pass vacuously"
        seed = _psql(dsn, f"""
            INSERT INTO auth.users (id, email) VALUES ('{SIGN_IN}', 'joy@t.in');
            INSERT INTO firms (id, name, email) VALUES ('{A}', 'FA', 'a@t.in'), ('{B}', 'FB', 'b@t.in');
            INSERT INTO users (id, firm_id, full_name, email, role, auth_user_id, is_active, deleted_at, sessions_revoked_at)
              VALUES ('{OLD}', '{A}', 'Joy', 'joy@t.in', 'Executive', '{SIGN_IN}', FALSE, now(), '2026-12-01T00:00:00Z');
            INSERT INTO users (id, firm_id, full_name, email, role, status, invite_token, invite_expires_at)
              VALUES ('{NEW}', '{B}', 'Joy', 'joy@t.in', 'Manager', 'invited', 'hash', now() + interval '3 days');
        """)
        assert seed.returncode == 0, seed.stderr
        yield dsn
    finally:
        _psql(admin_dsn, f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE);')


def _one(dsn: str, sql: str) -> str:
    out = _psql(dsn, sql, tuples=True)
    assert out.returncode == 0, out.stderr
    return out.stdout.strip()


def _row(dsn: str, who: str) -> dict:
    return json.loads(_one(dsn, f"SELECT to_jsonb(u) FROM users u WHERE id = '{who}'"))


def _refused(dsn: str, sql: str, state: str) -> None:
    before = (_row(dsn, OLD), _row(dsn, NEW))
    out = _psql(dsn, sql)
    assert out.returncode != 0 and state in out.stderr, out.stderr
    assert (_row(dsn, OLD), _row(dsn, NEW)) == before, "a refusal changed something"


def test_the_sign_in_moves_and_the_old_row_keeps_the_name(db):
    _one(db, MOVE)
    old, new = _row(db, OLD), _row(db, NEW)
    assert (old["auth_user_id"], old["former_auth_user_id"], old["full_name"]) == (None, SIGN_IN, "Joy") and old["deleted_at"]
    assert (new["auth_user_id"], new["status"], new["invite_token"], new["invite_expires_at"]) == (SIGN_IN, "active", None, None)
    assert new["sessions_revoked_at"] == old["sessions_revoked_at"] and new["former_auth_user_id"] is None
    log = json.loads(_one(db, f"SELECT jsonb_agg(to_jsonb(a)) FROM audit_log a WHERE firm_id = '{A}' AND action = 'sign_in_unlinked'"))
    assert len(log) == 1 and (log[0]["actor_id"], log[0]["entity_id"]) == (SIGN_IN, OLD)
    assert B not in json.dumps(log) and NEW not in json.dumps(log), "the practice they left is not told where they went"


@pytest.mark.parametrize("still", ["deleted_at = NULL", "deleted_at = NULL, is_active = TRUE"])
def test_a_member_who_was_not_removed_keeps_their_sign_in(db, still):
    assert _psql(db, f"UPDATE users SET {still} WHERE id = '{OLD}'").returncode == 0
    _refused(db, MOVE, "SI001")
    _refused(db, f"SELECT public.move_a_removed_members_sign_in('{SIGN_IN}')", "SI001")


@pytest.mark.parametrize("shut", ["is_active = FALSE", "deleted_at = now()", "invite_token = NULL", f"firm_id = '{A}', email = 'x@t.in'"])
def test_an_invitation_that_is_shut_or_of_another_practice_moves_nothing(db, shut):
    assert _psql(db, f"UPDATE users SET {shut} WHERE id = '{NEW}'").returncode == 0
    _refused(db, MOVE, "SI002")
    assert _one(db, "SELECT count(*) FROM audit_log WHERE action = 'sign_in_unlinked'") == "0"


def test_without_an_invitation_it_only_lets_the_sign_in_go(db):
    got = json.loads(_one(db, f"SELECT public.move_a_removed_members_sign_in('{SIGN_IN}')"))
    assert got["joined"] is None and got["sessions_revoked_at"].startswith("2026-12-01") and _row(db, OLD)["auth_user_id"] is None
    assert _row(db, NEW)["status"] == "invited"


def test_they_can_go_back_and_the_mark_of_the_first_time_is_cleared(db):
    _one(db, MOVE)
    assert _psql(db, f"UPDATE users SET deleted_at = NULL, is_active = TRUE, status = 'invited', invite_token = 'again' WHERE id = '{OLD}';"
                     f"UPDATE users SET deleted_at = now(), is_active = FALSE WHERE id = '{NEW}'").returncode == 0
    _one(db, f"SELECT public.move_a_removed_members_sign_in('{SIGN_IN}', '{OLD}', '{A}')")
    assert (_row(db, OLD)["auth_user_id"], _row(db, OLD)["former_auth_user_id"], _row(db, NEW)["former_auth_user_id"]) == (SIGN_IN, None, SIGN_IN)


def test_only_the_server_may_call_it_and_the_row_they_left_is_nobody(db):
    for role in ("anon", "authenticated"):
        assert _one(db, f"SELECT has_function_privilege('{role}', 'public.move_a_removed_members_sign_in(uuid, uuid, uuid)', 'EXECUTE')") == "f"
    assert _one(db, "SELECT has_function_privilege('service_role', 'public.move_a_removed_members_sign_in(uuid, uuid, uuid)', 'EXECUTE')") == "t"
    _one(db, f"SELECT public.move_a_removed_members_sign_in('{SIGN_IN}')")
    claims = json.dumps({"sub": SIGN_IN, "role": "authenticated", "iat": 4102444800})
    assert _one(db, f"SELECT set_config('request.jwt.claims', '{claims}', false); SELECT coalesce(public.get_my_firm_id()::text, 'nobody')").splitlines()[-1] == "nobody"


def test_it_runs_twice_and_its_rollback_takes_the_column_and_the_function_away(db):
    sql = _file(False).read_text(encoding="utf-8")
    assert _psql(db, sql).returncode == 0
    assert _psql(db, _file(True).read_text(encoding="utf-8")).returncode == 0
    assert _one(db, "SELECT count(*) FROM information_schema.columns WHERE table_name = 'users' AND column_name = 'former_auth_user_id'") == "0"
    assert _psql(db, MOVE).returncode != 0, "the negative control: without the migration nothing can move a sign-in"

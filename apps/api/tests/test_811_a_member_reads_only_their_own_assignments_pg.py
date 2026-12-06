"""Migration 811: a member reads only their own client assignments, and whoever may change assignments reads the firm's (POST-B-041).

WHAT IS HELD, against a database built from every migration and signed in as each member
    * an Executive, a Reviewer and a Manager read their own assignment rows and nobody else's;
    * a Partner reads every row of the firm, and a member the access grid gave `assignment:write` reads them too (their write's
      RETURNING needs the read); a Partner the grid denied it reads their own rows only;
    * nobody reads another firm's rows, and a member with no users row (signed in, not a member) reads none;
    * the policy asks each helper once per statement, and is the one SELECT policy on the table;
    * the migration runs twice, and its rollback puts the firm-wide read back (the negative control).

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

API_ROOT = Path(__file__).resolve().parents[1]
_STEM = "811_a_member_reads_only_their_own_assignments"
MIGRATION = API_ROOT / "migrations" / f"{_STEM}.sql"
ROLLBACK = API_ROOT / "migrations" / f"{_STEM}_rollback.sql"
_ADMIN = os.environ.get("HARNESS_PG")

pytestmark = pytest.mark.skipif(not _ADMIN or shutil.which("psql") is None, reason="requires HARNESS_PG + psql")

FIRM, OTHER_FIRM = "81100000-0000-0000-0000-000000000001", "81100000-0000-0000-0000-000000000002"
CLIENT_A, CLIENT_B, CLIENT_X = ("81100000-1111-0000-0000-00000000000a", "81100000-1111-0000-0000-00000000000b",
                                "81100000-1111-0000-0000-00000000000c")
#: role -> (internal user id, auth id, firm)
MEMBERS = {
    "partner": ("81100000-2222-0000-0000-000000000001", "81100000-3333-0000-0000-000000000001", FIRM, "Partner"),
    "manager": ("81100000-2222-0000-0000-000000000002", "81100000-3333-0000-0000-000000000002", FIRM, "Manager"),
    "exec": ("81100000-2222-0000-0000-000000000003", "81100000-3333-0000-0000-000000000003", FIRM, "Executive"),
    "reviewer": ("81100000-2222-0000-0000-000000000004", "81100000-3333-0000-0000-000000000004", FIRM, "Reviewer"),
    "other": ("81100000-2222-0000-0000-000000000005", "81100000-3333-0000-0000-000000000005", OTHER_FIRM, "Partner"),
}
NOBODY_AUTH = "81100000-3333-0000-0000-000000000009"


def _psql(dsn: str, sql: str, tuples: bool = True) -> subprocess.CompletedProcess:
    args = ["psql", dsn, "-v", "ON_ERROR_STOP=1", "-X", "-q"] + (["-tA"] if tuples else [])
    return subprocess.run(args + ["-c", sql], capture_output=True, text=True)


def _ok(dsn: str, sql: str) -> str:
    r = _psql(dsn, sql)
    assert r.returncode == 0, r.stderr
    return r.stdout.strip()


def _as(dsn: str, auth: str, sql: str) -> str:
    claims = json.dumps({"sub": auth, "role": "authenticated"})
    return _ok(dsn, f"SET request.jwt.claims = '{claims}'; SET ROLE authenticated; {sql}")


def _seen(dsn: str, member: str) -> set[tuple[str, str]]:
    """(member, client) pairs the member reads, by role name."""
    names = {uid: name for name, (uid, *_rest) in MEMBERS.items()}
    out = _as(dsn, MEMBERS[member][1] if member in MEMBERS else NOBODY_AUTH,
              "SELECT user_id || '|' || client_id FROM user_client_assignments ORDER BY 1;")
    letters = {CLIENT_A: "A", CLIENT_B: "B", CLIENT_X: "X"}
    return {(names[u], letters[c]) for u, c in (line.split("|") for line in out.splitlines() if line)}


@pytest.fixture()
def dsn(pg_template):
    admin = _ADMIN.strip()
    name = f"e811_{uuid.uuid4().hex[:12]}"
    admin_dsn = f"{admin} dbname=postgres"
    if _psql(admin_dsn, f'CREATE DATABASE "{name}" TEMPLATE "{pg_template.name}";').returncode != 0:
        pytest.skip("could not create throwaway db")
    d = f"{admin} dbname={name}"
    try:
        assert f"{_STEM}.sql" not in pg_template.failed, "migration 811 did not apply, so everything below would pass vacuously"
        users = ", ".join(f"('{auth}', '{n}@m811.test')" for n, (_u, auth, _f, _r) in MEMBERS.items())
        members = ", ".join(f"('{uid}', '{firm}', '{auth}', '{n}@m811.test', '{n}', '{role}', true)"
                            for n, (uid, auth, firm, role) in MEMBERS.items())
        _ok(d, f"""
            INSERT INTO auth.users (id, email) VALUES {users}, ('{NOBODY_AUTH}', 'nobody@m811.test');
            INSERT INTO firms (id, name, email) VALUES ('{FIRM}', 'F', 'f@m811.in'), ('{OTHER_FIRM}', 'G', 'g@m811.in');
            INSERT INTO users (id, firm_id, auth_user_id, email, full_name, role, is_active) VALUES {members};
            INSERT INTO clients (id, firm_id, client_name, entity_type) VALUES
                ('{CLIENT_A}', '{FIRM}', 'A', 'Private Limited'), ('{CLIENT_B}', '{FIRM}', 'B', 'Private Limited'),
                ('{CLIENT_X}', '{OTHER_FIRM}', 'X', 'Private Limited');
            INSERT INTO user_client_assignments (firm_id, user_id, client_id) VALUES
                ('{FIRM}', '{MEMBERS['manager'][0]}', '{CLIENT_A}'),
                ('{FIRM}', '{MEMBERS['exec'][0]}', '{CLIENT_A}'), ('{FIRM}', '{MEMBERS['exec'][0]}', '{CLIENT_B}'),
                ('{FIRM}', '{MEMBERS['reviewer'][0]}', '{CLIENT_B}');
        """)
        yield d
    finally:
        _psql(admin_dsn, f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE);')


EVERY_ROW = {("manager", "A"), ("exec", "A"), ("exec", "B"), ("reviewer", "B")}


def _grant(dsn: str, member: str, allowed: bool) -> None:
    uid = MEMBERS[member][0]
    _ok(dsn, f"INSERT INTO user_permissions (firm_id, user_id, resource, action, granted) "
             f"VALUES ('{FIRM}', '{uid}', 'assignment', 'write', {str(allowed).lower()}) "
             f"ON CONFLICT (user_id, resource, action) DO UPDATE SET granted = EXCLUDED.granted;")


@pytest.mark.parametrize("member", ["exec", "reviewer", "manager"])
def test_a_member_reads_their_own_assignments_and_nobody_elses(dsn, member):
    assert _seen(dsn, member) == {pair for pair in EVERY_ROW if pair[0] == member}


def test_a_partner_reads_every_assignment_of_the_firm_and_none_of_another(dsn):
    assert _seen(dsn, "partner") == EVERY_ROW
    assert _seen(dsn, "other") == set()


def test_the_grid_decides_who_reads_the_firms_as_it_decides_who_writes(dsn):
    _grant(dsn, "manager", True)
    assert _seen(dsn, "manager") == EVERY_ROW
    _grant(dsn, "partner", False)
    assert _seen(dsn, "partner") == set()  # a Partner the grid denied the write has no assignment of their own here


def test_a_signed_in_person_who_is_not_a_member_reads_nothing(dsn):
    assert _seen(dsn, "nobody") == set()


def test_the_policy_is_the_one_select_policy_and_asks_each_helper_once(dsn):
    rows = _ok(dsn, "SELECT policyname || '|' || cmd FROM pg_policies WHERE tablename = 'user_client_assignments' "
                    "AND cmd = 'SELECT';")
    assert rows == "members_see_own_assignments|SELECT"
    qual = _ok(dsn, "SELECT qual FROM pg_policies WHERE policyname = 'members_see_own_assignments';")
    for helper in ("get_my_firm_id()", "get_my_user_id()", "my_permission('assignment'::text, 'write'::text, 'Partner'::text)"):
        assert f"SELECT {helper}" in qual, (helper, qual)


def test_811_is_idempotent_and_its_rollback_puts_the_firm_wide_read_back(dsn):
    for _ in range(2):
        r = _psql(dsn, MIGRATION.read_text())
        assert r.returncode == 0, r.stderr
    r = _psql(dsn, ROLLBACK.read_text())
    assert r.returncode == 0, r.stderr
    assert _seen(dsn, "reviewer") == EVERY_ROW, "with 811 rolled back every member reads the firm's assignments"
    assert _psql(dsn, MIGRATION.read_text()).returncode == 0
    assert _seen(dsn, "reviewer") == {("reviewer", "B")}

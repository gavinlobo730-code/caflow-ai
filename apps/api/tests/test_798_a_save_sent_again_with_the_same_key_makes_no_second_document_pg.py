"""Migration 798: the table that remembers a save's key (POST-B-279).

THE RULES UNDER TEST, against a database built from every migration
    * a key is claimed once per firm and member: a second claim of the same key fails on the unique key, and the same key for
      another member is a different claim;
    * a key has the server's shape (8 to 100 letters, digits, hyphens or underscores), and a row is 'done' only with its answer, its
      status and its time, never in part;
    * the row names a member of its own firm (migration 566's guard), and goes with its member;
    * the signed-in and anonymous roles hold no privilege on it, and the API's service role reads and writes it;
    * the migration runs twice, and its rollback removes the table.

Runs only when HARNESS_PG is set + psql on PATH; skips in the mock-mode job.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import uuid
from pathlib import Path

import pytest

API_ROOT = Path(__file__).resolve().parents[1]
_STEM = "798_a_save_sent_again_with_the_same_key_makes_no_second_document"
MIGRATION = API_ROOT / "migrations" / f"{_STEM}.sql"
ROLLBACK = API_ROOT / "migrations" / f"{_STEM}_rollback.sql"
_ADMIN = os.environ.get("HARNESS_PG")

pytestmark = pytest.mark.skipif(not _ADMIN or shutil.which("psql") is None, reason="requires HARNESS_PG + psql")

FIRM, OTHER_FIRM = "79800000-0000-0000-0000-000000000001", "79800000-0000-0000-0000-000000000002"
ME, YOU, STRANGER = ("79800000-2222-0000-0000-000000000001", "79800000-2222-0000-0000-000000000002",
                     "79800000-2222-0000-0000-000000000003")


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


def _run_file(dsn: str, path: Path) -> subprocess.CompletedProcess:
    return subprocess.run(["psql", dsn, "-v", "ON_ERROR_STOP=1", "-X", "-q", "-f", str(path)], capture_output=True, text=True)


@pytest.fixture()
def dsn(pg_template):
    admin = _ADMIN.strip()
    name = f"e798_{uuid.uuid4().hex[:12]}"
    admin_dsn = f"{admin} dbname=postgres"
    if _psql(admin_dsn, f'CREATE DATABASE "{name}" TEMPLATE "{pg_template.name}";').returncode != 0:
        pytest.skip("could not create throwaway db")
    d = f"{admin} dbname={name}"
    try:
        assert f"{_STEM}.sql" not in pg_template.failed, "migration 798 did not apply, so everything below would pass vacuously"
        _ok(d, f"""
            INSERT INTO firms (id, name, email) VALUES ('{FIRM}', 'F', 'f@m798.in'), ('{OTHER_FIRM}', 'G', 'g@m798.in');
            INSERT INTO users (id, firm_id, email, full_name, role) VALUES ('{ME}', '{FIRM}', 'me@m798.in', 'Me', 'Executive'),
                                                                           ('{YOU}', '{FIRM}', 'you@m798.in', 'You', 'Executive'),
                                                                           ('{STRANGER}', '{OTHER_FIRM}', 's@m798.in', 'S', 'Partner');
        """)
        yield d
    finally:
        _psql(admin_dsn, f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE);')


def _claim(dsn: str, user: str, key: str = "save-0001-abcdef", firm: str = FIRM) -> subprocess.CompletedProcess:
    return _psql(dsn, f"INSERT INTO idempotent_requests (firm_id, user_id, key, operation, fingerprint) "
                      f"VALUES ('{firm}', '{user}', '{key}', 'receipt.create', 'abc')")


def test_a_key_is_claimed_once_per_member_and_another_members_is_another_claim(dsn):
    assert _claim(dsn, ME).returncode == 0
    again = _claim(dsn, ME)
    assert again.returncode != 0 and "uq_idempotent_requests_firm_member_key" in again.stderr
    assert _claim(dsn, YOU).returncode == 0


@pytest.mark.parametrize("key", ["short", "has space-1234", "x" * 101, "semi;colon-key"])
def test_a_key_of_another_shape_is_refused(dsn, key):
    r = _claim(dsn, ME, key=key)
    assert r.returncode != 0 and "idempotent_requests_key_shape" in r.stderr


def test_a_row_is_done_only_with_its_answer_status_and_time(dsn):
    _claim(dsn, ME)
    part = _psql(dsn, "UPDATE idempotent_requests SET state = 'done'")
    assert part.returncode != 0 and "idempotent_requests_done_is_whole" in part.stderr
    _ok(dsn, "UPDATE idempotent_requests SET state = 'done', status_code = 200, response = '{}'::jsonb, completed_at = now()")


def test_a_row_names_a_member_of_its_own_firm_and_goes_with_its_member(dsn):
    r = _claim(dsn, STRANGER)
    assert r.returncode != 0, "a member of another firm was recorded on this firm's key"
    _claim(dsn, ME)
    _claim(dsn, YOU)
    _ok(dsn, f"DELETE FROM users WHERE id = '{ME}'")
    assert _val(dsn, "SELECT string_agg(user_id::text, ',') FROM idempotent_requests") == YOU


def test_only_the_api_reaches_it(dsn):
    for role in ("authenticated", "anon"):
        assert _val(dsn, f"SELECT has_table_privilege('{role}', 'public.idempotent_requests', "
                         "'SELECT, INSERT, UPDATE, DELETE, TRUNCATE, REFERENCES, TRIGGER')") == "f", role
    for verb in ("SELECT", "INSERT", "UPDATE", "DELETE"):
        assert _val(dsn, f"SELECT has_table_privilege('service_role', 'public.idempotent_requests', '{verb}')") == "t", verb
    assert _val(dsn, "SELECT relrowsecurity FROM pg_class WHERE oid = 'public.idempotent_requests'::regclass") == "t"


def test_the_migration_runs_twice_and_its_rollback_removes_the_table(dsn):
    assert _run_file(dsn, MIGRATION).returncode == 0
    assert _run_file(dsn, ROLLBACK).returncode == 0
    assert _val(dsn, "SELECT to_regclass('public.idempotent_requests') IS NULL") == "t"
    assert _run_file(dsn, MIGRATION).returncode == 0

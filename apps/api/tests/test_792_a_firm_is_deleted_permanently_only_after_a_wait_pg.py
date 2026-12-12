"""Migration 792: a request to delete a firm permanently waits a day, is kept after the purge it records, and nobody signed in can
reach it (POST-B-350).

THE RULES UNDER TEST, against a database built from every migration
    * the wait is the schema's: a request whose `wipe_after` is less than 24 hours after it was made is refused, and so is a
      confirmation dated before the wait ends;
    * one request waits for a firm at a time; a cancelled or carried-out one does not block the next;
    * a cancelled request names who cancelled it and when, and a carried-out one who confirmed it and when (the CHECKs refuse half);
    * the request carries no `firm_id` or `client_id`, so `platform_purge_firm` does not sweep it away: a request survives the purge
      of its own firm;
    * the signed-in role and anon hold no privilege on it; the service role reads, writes and updates it;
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
_STEM = "792_a_firm_is_deleted_permanently_only_after_a_wait_and_a_second_confirmation"
MIGRATION = API_ROOT / "migrations" / f"{_STEM}.sql"
ROLLBACK = API_ROOT / "migrations" / f"{_STEM}_rollback.sql"
# Migration 822 (POST-A-700) widened the one-at-a-time index to every open request and hangs two tables from this one, so its
# rollback runs before 792's.
STEPS_ROLLBACK = API_ROOT / "migrations" / "822_a_firm_purge_runs_in_steps_that_each_finish_inside_the_limit_rollback.sql"
_ADMIN = os.environ.get("HARNESS_PG")

pytestmark = pytest.mark.skipif(not _ADMIN or shutil.which("psql") is None, reason="requires HARNESS_PG + psql")

T = "public.platform_purge_requests"
FIRM, OTHER_FIRM = "79200000-0000-0000-0000-000000000001", "79200000-0000-0000-0000-000000000002"
ADMIN, OTHER_ADMIN = "79200000-1111-0000-0000-000000000001", "79200000-1111-0000-0000-000000000002"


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


def _request(dsn: str, *, firm: str = FIRM, wait: str = "interval '24 hours'", status: str = "'waiting'",
             extra_cols: str = "", extra_vals: str = "") -> subprocess.CompletedProcess:
    return _psql(dsn, f"INSERT INTO {T} (target_firm_id, firm_name, requested_by_auth_id, requested_at, wipe_after, status"
                      f"{extra_cols}) VALUES ('{firm}', 'F', '{ADMIN}', now(), now() + {wait}, {status}{extra_vals});")


@pytest.fixture()
def dsn(pg_template):
    admin = _ADMIN.strip()
    name = f"e792_{uuid.uuid4().hex[:12]}"
    admin_dsn = f"{admin} dbname=postgres"
    if _psql(admin_dsn, f'CREATE DATABASE "{name}" TEMPLATE "{pg_template.name}";').returncode != 0:
        pytest.skip("could not create throwaway db")
    d = f"{admin} dbname={name}"
    try:
        assert f"{_STEM}.sql" not in pg_template.failed, "migration 792 did not apply, so everything below would pass vacuously"
        _ok(d, f"INSERT INTO firms (id, name, email) VALUES ('{FIRM}', 'F', 'f@t.in'), ('{OTHER_FIRM}', 'G', 'g@t.in');")
        yield d
    finally:
        _psql(admin_dsn, f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE);')


def test_a_request_waits_a_day_and_a_shorter_wait_is_refused(dsn):
    assert _request(dsn).returncode == 0
    refused = _request(dsn, firm=OTHER_FIRM, wait="interval '23 hours 59 minutes'")
    assert refused.returncode != 0 and "platform_purge_requests_waits_a_day" in refused.stderr


def test_one_request_waits_for_a_firm_at_a_time_and_a_finished_one_does_not_block_the_next(dsn):
    assert _request(dsn).returncode == 0
    second = _request(dsn)
    assert second.returncode != 0 and "uq_platform_purge_requests_one_open_per_firm" in second.stderr   # 822's name for it
    _ok(dsn, f"UPDATE {T} SET status = 'cancelled', cancelled_at = now(), cancelled_by_auth_id = '{OTHER_ADMIN}' "
             f"WHERE target_firm_id = '{FIRM}';")
    assert _request(dsn).returncode == 0, "a cancelled request blocked the next one"


def test_a_cancel_or_a_confirmation_names_who_and_when_and_a_confirmation_comes_after_the_wait(dsn):
    assert _request(dsn).returncode == 0
    half = _psql(dsn, f"UPDATE {T} SET status = 'cancelled', cancelled_at = now() WHERE target_firm_id = '{FIRM}';")
    assert half.returncode != 0 and "platform_purge_requests_cancel_is_whole" in half.stderr
    early = _psql(dsn, f"UPDATE {T} SET status = 'wiped', confirmed_at = now(), confirmed_by_auth_id = '{ADMIN}' "
                       f"WHERE target_firm_id = '{FIRM}';")
    assert early.returncode != 0 and "platform_purge_requests_confirmed_after_the_wait" in early.stderr
    _ok(dsn, f"UPDATE {T} SET requested_at = now() - interval '25 hours', wipe_after = now() - interval '1 hour' "
             f"WHERE target_firm_id = '{FIRM}';")
    _ok(dsn, f"UPDATE {T} SET status = 'wiped', confirmed_at = now(), confirmed_by_auth_id = '{ADMIN}' "
             f"WHERE target_firm_id = '{FIRM}';")
    bad_status = _request(dsn, firm=OTHER_FIRM, status="'gone'")
    assert bad_status.returncode != 0 and "platform_purge_requests_status_check" in bad_status.stderr


def test_the_request_survives_the_purge_of_its_own_firm(dsn):
    assert _request(dsn).returncode == 0
    cols = _val(dsn, "SELECT string_agg(column_name, ',') FROM information_schema.columns "
                     "WHERE table_schema = 'public' AND table_name = 'platform_purge_requests' "
                     "AND column_name IN ('firm_id', 'client_id')")
    assert cols == "", cols
    # The function asks `auth.role()`: the backend calls it as the service role (the router gates it on a platform admin).
    claims = '{"role": "service_role"}'
    _ok(dsn, f"SET request.jwt.claims = '{claims}'; SELECT public.platform_purge_firm('{FIRM}');")
    assert _val(dsn, f"SELECT count(*) FROM firms WHERE id = '{FIRM}'") == "0", "the purge did not run, so this proves nothing"
    assert _val(dsn, f"SELECT count(*) FROM {T} WHERE target_firm_id = '{FIRM}'") == "1"


def test_nobody_signed_in_reaches_it_and_the_service_role_does(dsn):
    for role in ("authenticated", "anon"):
        for verb in ("SELECT", "INSERT", "UPDATE", "DELETE"):
            assert _val(dsn, f"SELECT has_table_privilege('{role}', '{T}', '{verb}')") == "f", (role, verb)
    for verb in ("SELECT", "INSERT", "UPDATE"):
        assert _val(dsn, f"SELECT has_table_privilege('service_role', '{T}', '{verb}')") == "t", verb
    assert _val(dsn, "SELECT relrowsecurity FROM pg_class WHERE oid = 'public.platform_purge_requests'::regclass") == "t"


def test_the_migration_runs_twice_and_its_rollback_removes_the_table(dsn):
    assert _run_file(dsn, MIGRATION).returncode == 0
    assert _run_file(dsn, STEPS_ROLLBACK).returncode == 0
    assert _run_file(dsn, ROLLBACK).returncode == 0
    assert _val(dsn, "SELECT to_regclass('public.platform_purge_requests') IS NULL") == "t"
    again = _run_file(dsn, MIGRATION)
    assert again.returncode == 0, again.stderr
    assert _val(dsn, "SELECT to_regclass('public.platform_purge_requests') IS NOT NULL") == "t"

"""Migration 824 — a confirmed permanent delete waits thirty minutes and can be cancelled in them (POST-A-701).

WHAT IS HELD (a database built from every migration)
    * a `scheduled` request must say when it is erased (`erase_after`), and that is at least thirty minutes after its confirmation;
    * a scheduled request may be cancelled, keeping its confirmation on the record; a waiting request never carries a confirmation;
    * a confirmed request (scheduled, running, wiped, failed) names who confirmed it;
    * one open request a firm at a time counts a scheduled one;
    * the migration applies twice to the same result, and its rollback returns a scheduled request to waiting, unconfirmed, and
      restores 822's rules (a scheduled status is refused again).
Runs only when HARNESS_PG is set + psql on PATH.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import uuid
from pathlib import Path

import pytest

API_ROOT = Path(__file__).resolve().parents[1]
MIGRATIONS = API_ROOT / "migrations"
STEM = "824_a_confirmed_permanent_delete_waits_thirty_minutes_and_can_be_cancelled_in_them"
_ADMIN = os.environ.get("HARNESS_PG")
FIRM = "82400000-0000-0000-0000-000000000001"
OTHER = "82400000-0000-0000-0000-000000000002"
ADMIN = "82400000-0000-0000-0000-0000000000aa"

pytestmark = pytest.mark.skipif(not _ADMIN or shutil.which("psql") is None, reason="needs HARNESS_PG + psql")


def _psql(dsn: str, sql: str) -> subprocess.CompletedProcess:
    return subprocess.run(["psql", dsn, "-v", "ON_ERROR_STOP=1", "-X", "-q", "-tA", "-f", "-"], input=sql, capture_output=True, text=True)


@pytest.fixture()
def db(pg_template):
    admin = _ADMIN.strip()
    name = f"m824_{uuid.uuid4().hex[:10]}"
    admin_dsn = f"{admin} dbname=postgres"
    if _psql(admin_dsn, f'CREATE DATABASE "{name}" TEMPLATE "{pg_template.name}";').returncode != 0:
        pytest.skip("could not create throwaway db")
    try:
        yield f"{admin} dbname={name}"
    finally:
        _psql(admin_dsn, f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE);')


def _insert(dsn: str, *, firm=FIRM, status="waiting", confirmed=False, erase_after_sql="NULL") -> subprocess.CompletedProcess:
    confirm = f"now() - interval '1 hour', '{ADMIN}'" if confirmed else "NULL, NULL"
    return _psql(dsn, f"""
        INSERT INTO platform_purge_requests (target_firm_id, firm_name, requested_by_auth_id, requested_at, wipe_after, status,
                                             confirmed_at, confirmed_by_auth_id, erase_after)
             VALUES ('{firm}', 'F', '{ADMIN}', now() - interval '3 days', now() - interval '2 days', '{status}', {confirm},
                     {erase_after_sql});""")


def test_a_scheduled_request_says_when_and_waits_at_least_thirty_minutes(db):
    assert _insert(db, status="scheduled", confirmed=True).returncode != 0, "a scheduled request with no erase time was taken"
    short = _insert(db, status="scheduled", confirmed=True, erase_after_sql="now() - interval '1 hour' + interval '29 minutes'")
    assert short.returncode != 0 and "waits_thirty_minutes" in short.stderr, short.stderr
    ok = _insert(db, status="scheduled", confirmed=True, erase_after_sql="now() - interval '1 hour' + interval '30 minutes'")
    assert ok.returncode == 0, ok.stderr


def test_a_scheduled_request_names_who_confirmed_it_and_a_waiting_one_does_not(db):
    assert _insert(db, status="scheduled", confirmed=False, erase_after_sql="now()").returncode != 0
    assert _insert(db, status="waiting", confirmed=True).returncode != 0, "a waiting request carried a confirmation"


def test_a_scheduled_request_is_cancelled_with_its_confirmation_kept(db):
    assert _insert(db, status="scheduled", confirmed=True, erase_after_sql="now()").returncode == 0
    r = _psql(db, f"UPDATE platform_purge_requests SET status = 'cancelled', cancelled_at = now(), cancelled_by_auth_id = '{ADMIN}' "
                  f"WHERE target_firm_id = '{FIRM}' RETURNING confirmed_by_auth_id;")
    assert r.returncode == 0 and r.stdout.strip().splitlines()[0] == ADMIN, r.stderr


def test_one_open_request_a_firm_counts_a_scheduled_one(db):
    assert _insert(db, status="scheduled", confirmed=True, erase_after_sql="now()").returncode == 0
    second = _insert(db, status="waiting")
    assert second.returncode != 0 and "uq_platform_purge_requests_one_open_per_firm" in second.stderr, second.stderr
    assert _insert(db, firm=OTHER, status="waiting").returncode == 0


def test_the_migration_is_idempotent_and_its_rollback_restores_822(db):
    migration = (MIGRATIONS / f"{STEM}.sql").read_text(encoding="utf-8")
    rollback = (MIGRATIONS / f"{STEM}_rollback.sql").read_text(encoding="utf-8")
    assert _psql(db, migration).returncode == 0
    assert _insert(db, status="scheduled", confirmed=True, erase_after_sql="now()").returncode == 0
    done = _psql(db, rollback)
    assert done.returncode == 0, done.stderr
    back = _psql(db, f"SELECT status, confirmed_at IS NULL FROM platform_purge_requests WHERE target_firm_id = '{FIRM}';")
    assert back.stdout.strip() == "waiting|t", back.stdout
    assert _insert(db, firm=OTHER, status="scheduled", confirmed=True).returncode != 0, "822's rules refuse a scheduled status"
    assert _psql(db, migration).returncode == 0, "the migration applies again after its rollback"

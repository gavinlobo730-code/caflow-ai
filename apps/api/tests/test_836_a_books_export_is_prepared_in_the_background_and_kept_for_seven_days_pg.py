"""Migration 836 on a real database: a books export prepared in the background and kept for seven days (POST-A-205, slice 5).

WHAT ONLY POSTGRES CAN PROVE: the private bucket exists, a firm has one export queued or running at a time while another firm is
not held up, the status is one of five words, a finished export carries its file, fingerprint, expiry and finishing time, a client of
another firm is refused, the signed-in role holds no privilege on the jobs, and the migration runs twice and its rollback removes the
table.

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
MIGRATION = next(p for p in API_ROOT.glob("migrations/836_*.sql") if not p.name.endswith("_rollback.sql"))
ROLLBACK = next(API_ROOT.glob("migrations/836_*_rollback.sql"))
_ADMIN = os.environ.get("HARNESS_PG")

pytestmark = pytest.mark.skipif(not _ADMIN or shutil.which("psql") is None, reason="requires HARNESS_PG + psql")

FIRM = "83600000-0000-0000-0000-000000000001"
CLIENT = "83600000-0000-0000-0000-0000000000c1"
OTHER_FIRM = "83600000-0000-0000-0000-000000000002"
THEIR_CLIENT = "83600000-0000-0000-0000-0000000000c2"
PARTNER, PARTNER_AUTH = "83000000-0000-0000-0000-00000000000a", "83000000-1111-0000-0000-000000000001"
ASHA, ASHA_AUTH = "83000000-0000-0000-0000-00000000000b", "83000000-1111-0000-0000-000000000002"


def _psql(dsn: str, sql: str, tuples: bool = False) -> subprocess.CompletedProcess:
    args = ["psql", dsn, "-v", "ON_ERROR_STOP=1", "-X", "-q"] + (["-tA"] if tuples else [])
    return subprocess.run(args + ["-c", sql], capture_output=True, text=True)


def _run(dsn: str, path: Path) -> None:
    r = subprocess.run(["psql", dsn, "-v", "ON_ERROR_STOP=1", "-X", "-q", "-f", str(path)], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr


@pytest.fixture()
def dsn(pg_template):
    admin = _ADMIN.strip()
    name = f"e836_{uuid.uuid4().hex[:12]}"
    admin_dsn = f"{admin} dbname=postgres"
    if _psql(admin_dsn, f'CREATE DATABASE "{name}" TEMPLATE "{pg_template.name}";').returncode != 0:
        pytest.skip("could not create throwaway db")
    d = f"{admin} dbname={name}"
    try:
        r = _psql(d, f"""
            INSERT INTO auth.users (id, email) VALUES ('{PARTNER_AUTH}', 'p@t.in'), ('{ASHA_AUTH}', 'a@t.in');
            INSERT INTO firms (id, name, email) VALUES ('{FIRM}', 'F', 'f@t.in');
            INSERT INTO users (id, firm_id, auth_user_id, email, full_name, role, is_active)
                 VALUES ('{PARTNER}', '{FIRM}', '{PARTNER_AUTH}', 'p@t.in', 'P', 'Partner', true),
                        ('{ASHA}', '{FIRM}', '{ASHA_AUTH}', 'a@t.in', 'Asha', 'Executive', true);
            INSERT INTO firms (id, name, email) VALUES ('{OTHER_FIRM}', 'G', 'g@t.in');
            INSERT INTO clients (id, firm_id, client_name, entity_type) VALUES ('{CLIENT}', '{FIRM}', 'Client', 'Private Limited'),
                        ('{THEIR_CLIENT}', '{OTHER_FIRM}', 'Theirs', 'Private Limited');
        """)
        assert r.returncode == 0, r.stderr
        yield d
    finally:
        _psql(admin_dsn, f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE);')


def _job(dsn: str, *, firm: str = FIRM, client: str = "NULL", status: str = "'queued'", extra_cols: str = "", extra_vals: str = ""):
    return _psql(dsn, "INSERT INTO data_export_jobs (firm_id, client_id, status, readable_tiers" + extra_cols + ") "
                      f"VALUES ('{firm}', {client}, {status}, ARRAY['accounting']" + extra_vals + ");")


def test_the_private_bucket_exists(dsn):
    r = _psql(dsn, "SELECT public FROM storage.buckets WHERE id = 'data-exports';", tuples=True)
    assert r.returncode == 0 and r.stdout.strip() == "f"


def test_a_firm_has_one_export_in_hand_and_another_firm_is_not_held_up(dsn):
    assert _job(dsn).returncode == 0
    r = _job(dsn, client=f"'{CLIENT}'")
    assert r.returncode != 0 and "uq_data_export_jobs_one_active_per_firm" in r.stderr
    assert _job(dsn, firm=OTHER_FIRM).returncode == 0
    assert _psql(dsn, "UPDATE data_export_jobs SET status = 'failed' WHERE firm_id = '" + FIRM + "';").returncode == 0
    assert _job(dsn).returncode == 0                       # a failed export frees the slot


def test_the_status_is_one_of_five_words_and_a_finished_export_carries_its_file(dsn):
    r = _job(dsn, status="'ready'")
    assert r.returncode != 0 and "data_export_jobs_status_check" in r.stderr
    r = _job(dsn, status="'done'")
    assert r.returncode != 0 and "data_export_jobs_done_has_its_file" in r.stderr
    ok = _job(dsn, status="'done'", extra_cols=", file_path, file_sha256, expires_at, finished_at",
              extra_vals=f", '{FIRM}/exports/x.zip', '{'a' * 64}', now() + interval '7 days', now()")
    assert ok.returncode == 0, ok.stderr
    r = _job(dsn, status="'done'", extra_cols=", file_path, file_sha256, expires_at, finished_at",
             extra_vals=", 'p', 'not-a-hash', now(), now()")
    assert r.returncode != 0 and "data_export_jobs_sha256_check" in r.stderr


def test_a_client_of_another_firm_is_refused(dsn):
    r = _job(dsn, client=f"'{THEIR_CLIENT}'")
    assert r.returncode != 0


def test_the_signed_in_role_holds_no_privilege_on_the_jobs(dsn):
    r = _psql(dsn, "SELECT count(*) FROM information_schema.role_table_grants WHERE table_name = 'data_export_jobs' "
                   "AND grantee IN ('authenticated', 'anon');", tuples=True)
    assert r.returncode == 0 and r.stdout.strip() == "0"


def test_it_runs_twice_and_its_rollback_removes_the_table(dsn):
    _run(dsn, MIGRATION)
    _run(dsn, ROLLBACK)
    r = _psql(dsn, "SELECT to_regclass('public.data_export_jobs') IS NULL;", tuples=True)
    assert r.stdout.strip() == "t"
    _run(dsn, MIGRATION)
    assert _job(dsn).returncode == 0



def test_the_table_keeps_an_edit_log(dsn):
    """A books export job is audited row by row: the audit trigger is on the table, and a signed-in write leaves an audit row naming it."""
    trig = _psql(dsn, "SELECT count(*) FROM pg_trigger WHERE tgrelid = 'public.data_export_jobs'::regclass "
                      "AND tgname = 'trg_audit_capture' AND NOT tgisinternal;", tuples=True)
    assert trig.returncode == 0, trig.stderr
    assert trig.stdout.strip() == "1"
    write = _psql(dsn, f"""SET request.jwt.claims = '{{"sub":"{PARTNER_AUTH}"}}';
        INSERT INTO data_export_jobs (firm_id, readable_tiers, requested_by) VALUES ('{FIRM}', ARRAY['accounting'], '{PARTNER}');""")
    assert write.returncode == 0, write.stderr
    logged = _psql(dsn, "SELECT count(*) FROM audit_log WHERE metadata->>'table' = 'data_export_jobs';", tuples=True)
    assert logged.returncode == 0, logged.stderr
    assert int(logged.stdout.strip()) == 1

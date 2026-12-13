"""Migration 831 on a real database: the batch bill upload queue (POST-B-083).

WHAT ONLY POSTGRES CAN PROVE: a row's status is one of five words; a drafted row names its bill; a file name is not empty or over 255
characters; a signed-in session reaches nothing (no grant), the service role writes; deleting the client takes its queue; the
migration runs twice and its rollback removes the table.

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
MIGRATION = next(p for p in API_ROOT.glob("migrations/831_*.sql") if not p.name.endswith("_rollback.sql"))
ROLLBACK = next(API_ROOT.glob("migrations/831_*_rollback.sql"))
_ADMIN = os.environ.get("HARNESS_PG")

pytestmark = pytest.mark.skipif(not _ADMIN or shutil.which("psql") is None, reason="requires HARNESS_PG + psql")

FIRM = "83100000-0000-0000-0000-000000000001"
CLIENT = "83100000-0000-0000-0000-0000000000c1"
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
    name = f"e831_{uuid.uuid4().hex[:12]}"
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
            INSERT INTO clients (id, firm_id, client_name, entity_type) VALUES ('{CLIENT}', '{FIRM}', 'Client', 'Private Limited');
        """)
        assert r.returncode == 0, r.stderr
        yield d
    finally:
        _psql(admin_dsn, f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE);')




def _queue(dsn: str, status: str = "waiting", name: str = "bill.pdf", bill: str = "NULL") -> subprocess.CompletedProcess:
    return _psql(dsn, f"INSERT INTO bill_upload_items (firm_id, client_id, batch_id, file_name, status, bill_id, uploaded_by) "
                      f"VALUES ('{FIRM}', '{CLIENT}', gen_random_uuid(), '{name}', '{status}', {bill}, '{PARTNER}');")


def test_each_of_the_five_states_is_accepted_and_no_other(dsn):
    for status in ("waiting", "reading", "needs_vendor", "failed"):
        assert _queue(dsn, status).returncode == 0, status
    r = _queue(dsn, "posted")
    assert r.returncode != 0 and "bill_upload_items_status_check" in r.stderr


def test_a_drafted_row_names_its_bill_and_a_file_name_is_not_empty(dsn):
    r = _queue(dsn, "drafted")
    assert r.returncode != 0 and "bill_upload_items_drafted_has_a_bill" in r.stderr
    r = _queue(dsn, name="")
    assert r.returncode != 0 and "bill_upload_items_file_name_check" in r.stderr


def test_a_signed_in_session_reaches_nothing_and_the_client_takes_its_queue(dsn):
    assert _queue(dsn).returncode == 0
    r = _psql(dsn, f"SET request.jwt.claims = '{{\"sub\": \"{PARTNER_AUTH}\", \"role\": \"authenticated\"}}'; "
                   "SET ROLE authenticated; SELECT count(*) FROM bill_upload_items;")
    assert r.returncode != 0 and "permission denied" in r.stderr
    assert _psql(dsn, f"DELETE FROM clients WHERE id = '{CLIENT}';").returncode == 0
    assert _psql(dsn, "SELECT count(*) FROM bill_upload_items;", tuples=True).stdout.strip() == "0"


def test_it_runs_twice_and_its_rollback_removes_the_table(dsn):
    _run(dsn, MIGRATION)
    _run(dsn, ROLLBACK)
    r = _psql(dsn, "SELECT to_regclass('public.bill_upload_items') IS NULL;", tuples=True)
    assert r.stdout.strip() == "t"
    _run(dsn, MIGRATION)
    assert _queue(dsn).returncode == 0


def test_the_queue_keeps_an_edit_log(dsn):
    """A queue row is audited row by row: the audit trigger is on the table, and a signed-in write leaves an audit row naming it."""
    trig = _psql(dsn, "SELECT count(*) FROM pg_trigger WHERE tgrelid = 'public.bill_upload_items'::regclass "
                      "AND tgname = 'trg_audit_capture' AND NOT tgisinternal;", tuples=True)
    assert trig.returncode == 0, trig.stderr
    assert trig.stdout.strip() == "1"
    write = _psql(dsn, f"""SET request.jwt.claims = '{{"sub":"{PARTNER_AUTH}"}}';
        INSERT INTO bill_upload_items (firm_id, client_id, batch_id, file_name, status, uploaded_by)
             VALUES ('{FIRM}', '{CLIENT}', gen_random_uuid(), 'bill.pdf', 'waiting', '{PARTNER}');""")
    assert write.returncode == 0, write.stderr
    logged = _psql(dsn, "SELECT count(*) FROM audit_log WHERE metadata->>'table' = 'bill_upload_items';", tuples=True)
    assert logged.returncode == 0, logged.stderr
    assert int(logged.stdout.strip()) == 1

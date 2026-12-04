"""Migration 799: the log of who opened a person's payroll, bank or document record, or exported it (POST-B-008).

THE RULES UNDER TEST, against a database built from every migration
    * a row is appended and read back; a row can be neither changed nor deleted, by the API's service role or anyone else;
    * a row says what kind of record it was, what was opened and the route's template, never a path as typed with a query;
    * the signed-in and anonymous roles hold no privilege on it; the service role holds the API's four, and the triggers refuse
      its change and its deletion (as on the change log), so a later run of the grant-everything migrations widens nothing;
    * a row outlives the member it names (no key on the member), and a purged firm's log goes with the firm;
    * the migration runs twice, and its rollback is refused while the log holds a row.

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
_STEM = "799_who_opened_a_persons_payroll_bank_or_document_record_is_kept"
MIGRATION = API_ROOT / "migrations" / f"{_STEM}.sql"
ROLLBACK = API_ROOT / "migrations" / f"{_STEM}_rollback.sql"
_ADMIN = os.environ.get("HARNESS_PG")

pytestmark = pytest.mark.skipif(not _ADMIN or shutil.which("psql") is None, reason="requires HARNESS_PG + psql")

FIRM = "79900000-0000-0000-0000-000000000001"
CLIENT = "79900000-1111-0000-0000-000000000001"
ME = "79900000-2222-0000-0000-000000000001"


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
    name = f"e799_{uuid.uuid4().hex[:12]}"
    admin_dsn = f"{admin} dbname=postgres"
    if _psql(admin_dsn, f'CREATE DATABASE "{name}" TEMPLATE "{pg_template.name}";').returncode != 0:
        pytest.skip("could not create throwaway db")
    d = f"{admin} dbname={name}"
    try:
        assert f"{_STEM}.sql" not in pg_template.failed, "migration 799 did not apply, so everything below would pass vacuously"
        _ok(d, f"""
            INSERT INTO firms (id, name, email) VALUES ('{FIRM}', 'F', 'f@m799.in');
            INSERT INTO users (id, firm_id, email, full_name, role) VALUES ('{ME}', '{FIRM}', 'me@m799.in', 'Me', 'Partner');
        """)
        yield d
    finally:
        _psql(admin_dsn, f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE);')


def _append(dsn: str, *, kind: str = "payroll", route: str = "/api/payroll/salary-slips/{slip_id}/pdf",
            what: str = "a salary slip (PDF)") -> subprocess.CompletedProcess:
    return _psql(dsn, "SET ROLE service_role; INSERT INTO personal_data_access_log "
                      "(firm_id, client_id, read_by, reader_email, reader_role, kind, what, route, record_type, record_id) "
                      f"VALUES ('{FIRM}', '{CLIENT}', '{ME}', 'me@m799.in', 'Partner', '{kind}', '{what}', '{route}', "
                      "'salary_slip', 'slip-1')")


def test_a_row_is_appended_and_read_back_and_never_changed_or_deleted(dsn):
    r = _append(dsn)
    assert r.returncode == 0, r.stderr
    assert _val(dsn, "SET ROLE service_role; SELECT kind || '|' || what FROM personal_data_access_log") == "payroll|a salary slip (PDF)"
    for sql in ("UPDATE personal_data_access_log SET what = 'nothing'", "DELETE FROM personal_data_access_log"):
        for role in ("", "SET ROLE service_role; "):
            refused = _psql(dsn, role + sql)
            assert refused.returncode != 0, f"{role or 'the owner'}: {sql} went through"
    assert _val(dsn, "SELECT count(*) FROM personal_data_access_log") == "1"


@pytest.mark.parametrize("kind, route, what, constraint", [
    ("salary", "/api/payroll/slips", "slips", "personal_data_access_log_kind_check"),
    ("payroll", "/api/payroll/slips?employee_id=1", "slips", "personal_data_access_log_route_is_a_template"),
    ("payroll", "api/payroll/slips", "slips", "personal_data_access_log_route_is_a_template"),
    ("payroll", "/api/payroll/slips", " ", "personal_data_access_log_what_said"),
])
def test_a_row_says_what_kind_of_record_what_was_opened_and_the_routes_template(dsn, kind, route, what, constraint):
    r = _append(dsn, kind=kind, route=route, what=what)
    assert r.returncode != 0 and constraint in r.stderr


def test_only_the_api_reaches_it_and_the_triggers_hold_even_the_api_to_appending(dsn):
    for role in ("authenticated", "anon"):
        assert _val(dsn, f"SELECT has_table_privilege('{role}', 'public.personal_data_access_log', "
                         "'SELECT, INSERT, UPDATE, DELETE, TRUNCATE, REFERENCES, TRIGGER')") == "f", role
    for verb in ("SELECT", "INSERT", "UPDATE", "DELETE"):
        assert _val(dsn, f"SELECT has_table_privilege('service_role', 'public.personal_data_access_log', '{verb}')") == "t", verb
    _append(dsn)
    for sql in ("UPDATE personal_data_access_log SET what = 'x'", "DELETE FROM personal_data_access_log"):
        refused = _psql(dsn, "SET ROLE service_role; " + sql)
        assert refused.returncode != 0 and "append-only" in refused.stderr, sql
    assert _val(dsn, "SELECT relrowsecurity FROM pg_class WHERE oid = 'public.personal_data_access_log'::regclass") == "t"


def test_a_row_outlives_its_member_and_a_purged_firm_takes_its_log(dsn):
    _append(dsn)
    _ok(dsn, f"DELETE FROM users WHERE id = '{ME}'")
    assert _val(dsn, "SELECT reader_email FROM personal_data_access_log") == "me@m799.in"
    # The purge's own way: every table with a firm column, triggers off (migration 141).
    _ok(dsn, f"BEGIN; SET LOCAL session_replication_role = 'replica'; "
             f"DELETE FROM personal_data_access_log WHERE firm_id = '{FIRM}'; COMMIT;")
    assert _val(dsn, "SELECT count(*) FROM personal_data_access_log") == "0"


def test_the_migration_runs_twice_and_its_rollback_is_refused_while_the_log_holds_a_row(dsn):
    assert _run_file(dsn, MIGRATION).returncode == 0
    _append(dsn)
    refused = _run_file(dsn, ROLLBACK)
    assert refused.returncode != 0 and "holds rows" in refused.stderr
    _ok(dsn, "BEGIN; SET LOCAL session_replication_role = 'replica'; DELETE FROM personal_data_access_log; COMMIT;")
    assert _run_file(dsn, ROLLBACK).returncode == 0
    assert _val(dsn, "SELECT to_regclass('public.personal_data_access_log') IS NULL") == "t"
    assert _run_file(dsn, MIGRATION).returncode == 0

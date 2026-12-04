"""Migration 800: the register of people's requests about their data and the breach register (POST-B-009).

THE RULES UNDER TEST, against a database built from every migration
    * a request is open with no outcome and no closing day, or closed with a day; an answer or a refusal says what it was;
    * a request's dates follow its receipt, and its kind and status are words the register knows;
    * a breach is told to someone no earlier than it was discovered, and is closed with a day or open without one;
    * a row names a client and a member of its own firm;
    * the signed-in and anonymous roles hold no privilege; the service role holds its four;
    * every policy a client table carries is on both, the three read-only rules among them;
    * the migration runs twice, and its rollback is refused while a register holds a row.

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
_STEM = "800_a_persons_request_about_their_data_and_a_breach_are_kept_in_registers"
MIGRATION = API_ROOT / "migrations" / f"{_STEM}.sql"
ROLLBACK = API_ROOT / "migrations" / f"{_STEM}_rollback.sql"
_ADMIN = os.environ.get("HARNESS_PG")

pytestmark = pytest.mark.skipif(not _ADMIN or shutil.which("psql") is None, reason="requires HARNESS_PG + psql")

FIRM, OTHER_FIRM = "80000000-0000-0000-0000-000000000001", "80000000-0000-0000-0000-000000000002"
CLIENT, THEIR_CLIENT = "80000000-1111-0000-0000-000000000001", "80000000-1111-0000-0000-000000000002"
ME, STRANGER = "80000000-2222-0000-0000-000000000001", "80000000-2222-0000-0000-000000000002"
TABLES = ("data_principal_requests", "personal_data_breaches")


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
    name = f"e800_{uuid.uuid4().hex[:12]}"
    admin_dsn = f"{admin} dbname=postgres"
    if _psql(admin_dsn, f'CREATE DATABASE "{name}" TEMPLATE "{pg_template.name}";').returncode != 0:
        pytest.skip("could not create throwaway db")
    d = f"{admin} dbname={name}"
    try:
        assert f"{_STEM}.sql" not in pg_template.failed, "migration 800 did not apply, so everything below would pass vacuously"
        _ok(d, f"""
            INSERT INTO firms (id, name, email) VALUES ('{FIRM}', 'F', 'f@m800.in'), ('{OTHER_FIRM}', 'G', 'g@m800.in');
            INSERT INTO clients (id, firm_id, client_name, entity_type) VALUES ('{CLIENT}', '{FIRM}', 'C', 'Private Limited'), ('{THEIR_CLIENT}', '{OTHER_FIRM}', 'T', 'Private Limited');
            INSERT INTO users (id, firm_id, email, full_name, role) VALUES ('{ME}', '{FIRM}', 'me@m800.in', 'Me', 'Partner'),
                                                                           ('{STRANGER}', '{OTHER_FIRM}', 's@m800.in', 'S', 'Partner');
        """)
        yield d
    finally:
        _psql(admin_dsn, f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE);')


def _request(dsn: str, *, client: str = CLIENT, status: str = "open", outcome: str | None = None, closed: str | None = None,
             received: str = "2026-12-01", respond_by: str | None = None, kind: str = "access",
             by: str = ME) -> subprocess.CompletedProcess:
    q = lambda v: "NULL" if v is None else f"'{v}'"  # noqa: E731
    return _psql(dsn, "INSERT INTO data_principal_requests (firm_id, client_id, kind, requester_name, about, received_on, respond_by, "
                      "status, outcome, closed_on, created_by) "
                      f"VALUES ('{FIRM}', '{client}', '{kind}', 'R. Person', 'their payslips', '{received}', {q(respond_by)}, "
                      f"'{status}', {q(outcome)}, {q(closed)}, '{by}')")


def test_a_request_is_open_with_nothing_said_or_closed_with_a_day_and_an_answer_says_what_it_was(dsn):
    assert _request(dsn).returncode == 0
    assert _request(dsn, status="answered", outcome="sent a copy of the slips", closed="2026-12-03").returncode == 0
    assert _request(dsn, status="withdrawn", closed="2026-12-02").returncode == 0
    for bad in (dict(status="open", closed="2026-12-03"), dict(status="answered", closed="2026-12-03"),
                dict(status="refused", outcome="kept by law"), dict(status="open", outcome="something")):
        r = _request(dsn, **bad)
        assert r.returncode != 0 and "data_principal_requests_closed_is_whole" in r.stderr, bad


@pytest.mark.parametrize("bad, constraint", [
    (dict(kind="deletion"), "data_principal_requests_kind_check"),
    (dict(status="closed", closed="2026-12-03"), "data_principal_requests_status_check"),
    (dict(respond_by="2026-11-30"), "data_principal_requests_respond_by_after_receipt"),
    (dict(status="withdrawn", closed="2026-11-30"), "data_principal_requests_closed_after_receipt"),
])
def test_a_request_speaks_the_registers_words_and_its_dates_follow_its_receipt(dsn, bad, constraint):
    r = _request(dsn, **bad)
    assert r.returncode != 0 and constraint in r.stderr


def test_a_breach_is_told_no_earlier_than_it_was_discovered_and_is_closed_with_a_day(dsn):
    base = ("INSERT INTO personal_data_breaches (firm_id, client_id, discovered_at, what_happened, board_intimated_at, status, "
            "closed_on) VALUES ('" + FIRM + "', '" + CLIENT + "', '2026-12-01 10:00+05:30', 'a laptop was lost', {told}, '{status}', {closed})")
    assert _psql(dsn, base.format(told="'2026-12-01 18:00+05:30'", status="open", closed="NULL")).returncode == 0
    early = _psql(dsn, base.format(told="'2026-11-30 18:00+05:30'", status="open", closed="NULL"))
    assert early.returncode != 0 and "personal_data_breaches_told_after_discovery" in early.stderr
    half = _psql(dsn, base.format(told="NULL", status="closed", closed="NULL"))
    assert half.returncode != 0 and "personal_data_breaches_closed_is_whole" in half.stderr


def test_a_row_names_a_client_and_a_member_of_its_own_firm(dsn):
    assert _request(dsn, client=THEIR_CLIENT).returncode != 0, "another firm's client was named"
    assert _request(dsn, by=STRANGER).returncode != 0, "a member of another firm was recorded"


def test_only_the_api_reaches_them_and_every_client_table_policy_is_on_both(dsn):
    for t in TABLES:
        for role in ("authenticated", "anon"):
            assert _val(dsn, f"SELECT has_table_privilege('{role}', 'public.{t}', "
                             "'SELECT, INSERT, UPDATE, DELETE, TRUNCATE, REFERENCES, TRIGGER')") == "f", (t, role)
        for verb in ("SELECT", "INSERT", "UPDATE", "DELETE"):
            assert _val(dsn, f"SELECT has_table_privilege('service_role', 'public.{t}', '{verb}')") == "t", (t, verb)
        names = _val(dsn, f"SELECT string_agg(polname, ',' ORDER BY polname) FROM pg_policy WHERE polrelid = 'public.{t}'::regclass")
        for suffix in ("assignment_scope", "firm_isolation", "internal_partner_only", "ro_delete", "ro_insert", "ro_update"):
            assert f"{t}_{suffix}" in names.split(","), (t, suffix)


def test_the_migration_runs_twice_and_its_rollback_is_refused_while_a_register_holds_a_row(dsn):
    assert _run_file(dsn, MIGRATION).returncode == 0
    _request(dsn)
    refused = _run_file(dsn, ROLLBACK)
    assert refused.returncode != 0 and "holds rows" in refused.stderr
    _ok(dsn, "DELETE FROM data_principal_requests")
    assert _run_file(dsn, ROLLBACK).returncode == 0
    assert _val(dsn, "SELECT to_regclass('public.data_principal_requests') IS NULL") == "t"
    assert _run_file(dsn, MIGRATION).returncode == 0

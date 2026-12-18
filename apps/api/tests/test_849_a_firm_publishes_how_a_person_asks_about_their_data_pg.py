"""Migration 849: what a firm publishes about a person's data rights, and the door a request came through (POST-B-261).

THE RULES UNDER TEST, against a database built from every migration
    * a firm holds one notice, with the means, the contact and a grievance period of one to ninety days (DPDP Rules 2025, rule 14(3):
      "not exceeding ninety days"); the particulars are optional;
    * the notice names a member of its own firm as the person who last changed it;
    * the signed-in and anonymous roles hold no privilege on it; the service role holds its four;
    * every request already recorded reads as recorded by the firm, and a request names only a door the register knows;
    * the migration runs twice, and its rollback is refused while a notice is held or a request came through a portal.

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
_STEM = "849_a_firm_publishes_how_a_person_asks_about_their_data_and_the_period_it_answers_a_grievance_in"
MIGRATION = API_ROOT / "migrations" / f"{_STEM}.sql"
ROLLBACK = API_ROOT / "migrations" / f"{_STEM}_rollback.sql"
_ADMIN = os.environ.get("HARNESS_PG")

pytestmark = pytest.mark.skipif(not _ADMIN or shutil.which("psql") is None, reason="requires HARNESS_PG + psql")

FIRM, OTHER_FIRM = "84900000-0000-0000-0000-000000000001", "84900000-0000-0000-0000-000000000002"
CLIENT = "84900000-1111-0000-0000-000000000001"
ME, STRANGER = "84900000-2222-0000-0000-000000000001", "84900000-2222-0000-0000-000000000002"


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
    name = f"e849_{uuid.uuid4().hex[:12]}"
    admin_dsn = f"{admin} dbname=postgres"
    if _psql(admin_dsn, f'CREATE DATABASE "{name}" TEMPLATE "{pg_template.name}";').returncode != 0:
        pytest.skip("could not create throwaway db")
    d = f"{admin} dbname={name}"
    try:
        assert f"{_STEM}.sql" not in pg_template.failed, "migration 849 did not apply, so everything below would pass vacuously"
        _ok(d, f"""
            INSERT INTO firms (id, name, email) VALUES ('{FIRM}', 'F', 'f@m849.in'), ('{OTHER_FIRM}', 'G', 'g@m849.in');
            INSERT INTO clients (id, firm_id, client_name, entity_type) VALUES ('{CLIENT}', '{FIRM}', 'C', 'Private Limited');
            INSERT INTO users (id, firm_id, email, full_name, role) VALUES ('{ME}', '{FIRM}', 'me@m849.in', 'Me', 'Partner'),
                                                                           ('{STRANGER}', '{OTHER_FIRM}', 's@m849.in', 'S', 'Partner');
        """)
        yield d
    finally:
        _psql(admin_dsn, f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE);')


def _notice(dsn: str, *, days: int = 30, means: str = "Write to privacy@firm.in", contact: str = "A. Partner, privacy@firm.in",
            particulars: str | None = "Your registered email", by: str = ME) -> subprocess.CompletedProcess:
    q = lambda v: "NULL" if v is None else f"'{v}'"  # noqa: E731
    return _psql(dsn, "INSERT INTO data_rights_notices (firm_id, request_means, identifying_particulars, questions_contact, "
                      f"grievance_days, updated_by) VALUES ('{FIRM}', {q(means)}, {q(particulars)}, {q(contact)}, {days}, '{by}')")


def test_a_firm_holds_one_notice_and_its_grievance_period_is_one_to_ninety_days(dsn):
    assert _notice(dsn, days=90).returncode == 0
    again = _notice(dsn, days=30)
    assert again.returncode != 0 and "data_rights_notices_pkey" in again.stderr
    _ok(dsn, "DELETE FROM data_rights_notices")
    for days in (0, 91):
        r = _notice(dsn, days=days)
        assert r.returncode != 0 and "data_rights_notices_grievance_days_in_range" in r.stderr, days
    assert _notice(dsn, days=1, particulars=None).returncode == 0


@pytest.mark.parametrize("bad, constraint", [
    (dict(means="  "), "data_rights_notices_means_said"),
    (dict(contact=" "), "data_rights_notices_contact_said"),
    (dict(particulars=" "), "data_rights_notices_particulars_size"),
])
def test_a_notice_says_its_means_and_its_contact(dsn, bad, constraint):
    r = _notice(dsn, **bad)
    assert r.returncode != 0 and constraint in r.stderr


def test_the_notice_names_a_member_of_its_own_firm(dsn):
    assert _notice(dsn, by=STRANGER).returncode != 0, "a member of another firm was recorded"


def test_only_the_api_reaches_the_notice(dsn):
    for role in ("authenticated", "anon"):
        assert _val(dsn, f"SELECT has_table_privilege('{role}', 'public.data_rights_notices', "
                         "'SELECT, INSERT, UPDATE, DELETE, TRUNCATE, REFERENCES, TRIGGER')") == "f", role
    for verb in ("SELECT", "INSERT", "UPDATE", "DELETE"):
        assert _val(dsn, f"SELECT has_table_privilege('service_role', 'public.data_rights_notices', '{verb}')") == "t", verb
    assert _val(dsn, "SELECT relrowsecurity FROM pg_class WHERE oid = 'public.data_rights_notices'::regclass") == "t"


def _request(dsn: str, door: str | None) -> subprocess.CompletedProcess:
    cols, vals = ("", "") if door is None else (", raised_through", f", '{door}'")
    return _psql(dsn, f"INSERT INTO data_principal_requests (firm_id, client_id, kind, requester_name, about, received_on{cols}) "
                      f"VALUES ('{FIRM}', '{CLIENT}', 'access', 'R. Person', 'my data', '2026-12-01'{vals})")


def test_a_request_records_the_door_it_came_through_and_an_old_one_was_the_firms(dsn):
    assert _request(dsn, None).returncode == 0
    assert _val(dsn, "SELECT raised_through FROM data_principal_requests") == "firm"
    for door in ("client_portal", "employee_portal"):
        assert _request(dsn, door).returncode == 0, door
    bad = _request(dsn, "email")
    assert bad.returncode != 0 and "data_principal_requests_raised_through_check" in bad.stderr


def test_the_migration_runs_twice_and_its_rollback_is_refused_while_it_would_lose_something(dsn):
    assert _run_file(dsn, MIGRATION).returncode == 0
    assert _notice(dsn).returncode == 0
    refused = _run_file(dsn, ROLLBACK)
    assert refused.returncode != 0 and "published notice is held" in refused.stderr
    _ok(dsn, "DELETE FROM data_rights_notices")
    assert _request(dsn, "client_portal").returncode == 0
    refused = _run_file(dsn, ROLLBACK)
    assert refused.returncode != 0 and "made through a portal" in refused.stderr
    _ok(dsn, "DELETE FROM data_principal_requests")
    assert _run_file(dsn, ROLLBACK).returncode == 0
    assert _val(dsn, "SELECT to_regclass('public.data_rights_notices') IS NULL") == "t"
    assert _val(dsn, "SELECT count(*) FROM information_schema.columns WHERE table_name = 'data_principal_requests' "
                     "AND column_name = 'raised_through'") == "0"
    assert _run_file(dsn, MIGRATION).returncode == 0

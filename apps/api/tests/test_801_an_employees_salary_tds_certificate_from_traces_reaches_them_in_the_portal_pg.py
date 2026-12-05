"""Migration 801: an employee's salary TDS certificate from TRACES, held until a member shows it in the portal (POST-B-147).

THE RULES UNDER TEST, against a database built from every migration
    * a certificate is held with neither moment, shown with the moment it was shown, withdrawn with the moment it was withdrawn;
    * the form, the year and the PAN its name carries are in the shapes the table knows, and a file is one row;
    * at most one certificate is shown per employee and year; a held, a withdrawn and another year's are not counted;
    * a row names a client and a member of its own firm;
    * when the employee row goes, the certificate keeps its row and loses the link;
    * the signed-in and anonymous roles hold no privilege; the service role holds its four; every client-table policy is on it;
    * the migration runs twice, and its rollback is refused while the table holds a row.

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
_STEM = "801_an_employees_salary_tds_certificate_from_traces_reaches_them_in_the_portal"
MIGRATION = API_ROOT / "migrations" / f"{_STEM}.sql"
ROLLBACK = API_ROOT / "migrations" / f"{_STEM}_rollback.sql"
_ADMIN = os.environ.get("HARNESS_PG")

pytestmark = pytest.mark.skipif(not _ADMIN or shutil.which("psql") is None, reason="requires HARNESS_PG + psql")

FIRM, OTHER_FIRM = "81000000-0000-0000-0000-000000000001", "81000000-0000-0000-0000-000000000002"
CLIENT, THEIR_CLIENT = "81000000-1111-0000-0000-000000000001", "81000000-1111-0000-0000-000000000002"
ME, STRANGER = "81000000-2222-0000-0000-000000000001", "81000000-2222-0000-0000-000000000002"
EMP, EMP2 = "81000000-3333-0000-0000-000000000001", "81000000-3333-0000-0000-000000000002"
TABLE = "employee_tax_certificates"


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
    name = f"e801_{uuid.uuid4().hex[:12]}"
    admin_dsn = f"{admin} dbname=postgres"
    if _psql(admin_dsn, f'CREATE DATABASE "{name}" TEMPLATE "{pg_template.name}";').returncode != 0:
        pytest.skip("could not create throwaway db")
    d = f"{admin} dbname={name}"
    try:
        assert f"{_STEM}.sql" not in pg_template.failed, "migration 801 did not apply, so everything below would pass vacuously"
        _ok(d, f"""
            INSERT INTO firms (id, name, email) VALUES ('{FIRM}', 'F', 'f@m801.in'), ('{OTHER_FIRM}', 'G', 'g@m801.in');
            INSERT INTO clients (id, firm_id, client_name, entity_type) VALUES ('{CLIENT}', '{FIRM}', 'C', 'Private Limited'),
                                                                               ('{THEIR_CLIENT}', '{OTHER_FIRM}', 'T', 'Private Limited');
            INSERT INTO users (id, firm_id, email, full_name, role) VALUES ('{ME}', '{FIRM}', 'me@m801.in', 'Me', 'Partner'),
                                                                           ('{STRANGER}', '{OTHER_FIRM}', 's@m801.in', 'S', 'Partner');
            INSERT INTO payroll_employees (id, firm_id, client_id, name) VALUES ('{EMP}', '{FIRM}', '{CLIENT}', 'E One'),
                                                                                ('{EMP2}', '{FIRM}', '{CLIENT}', 'E Two');
        """)
        yield d
    finally:
        _psql(admin_dsn, f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE);')


def _cert(dsn: str, *, client: str = CLIENT, employee: str | None = EMP, status: str = "held", shown: str | None = None,
          withdrawn: str | None = None, fy: str = "2025-26", form: str = "16", pan: str | None = "ABCDE1234F",
          path: str | None = None, by: str = ME) -> subprocess.CompletedProcess:
    q = lambda v: "NULL" if v is None else f"'{v}'"  # noqa: E731
    path = path or f"{FIRM}/{client}/form16/{uuid.uuid4().hex}.pdf"
    return _psql(dsn, f"INSERT INTO {TABLE} (firm_id, client_id, employee_id, financial_year, form, file_name, storage_path, "
                      "file_size_bytes, pan_in_name, status, shown_at, withdrawn_at, uploaded_by) "
                      f"VALUES ('{FIRM}', '{client}', {q(employee)}, '{fy}', '{form}', 'ABCDE1234F_2026-27.pdf', '{path}', 1024, "
                      f"{q(pan)}, '{status}', {q(shown)}, {q(withdrawn)}, '{by}')")


def test_a_certificate_is_held_shown_or_withdrawn_with_the_moments_that_say_so(dsn):
    assert _cert(dsn).returncode == 0
    assert _cert(dsn, status="shown", shown="2026-12-05 10:00+05:30").returncode == 0
    assert _cert(dsn, employee=EMP2, status="withdrawn", shown="2026-12-05 10:00+05:30",
                 withdrawn="2026-12-05 11:00+05:30").returncode == 0
    for bad in (dict(status="held", shown="2026-12-05 10:00+05:30"), dict(status="shown"),
                dict(status="shown", shown="2026-12-05 10:00+05:30", withdrawn="2026-12-05 11:00+05:30", employee=EMP2),
                dict(status="withdrawn")):
        r = _cert(dsn, **bad)
        assert r.returncode != 0 and f"{TABLE}_moments_follow_status" in r.stderr, bad


@pytest.mark.parametrize("bad, constraint", [
    (dict(form="16A"), f"{TABLE}_form_check"),
    (dict(fy="2025-2026"), f"{TABLE}_year_shape"),
    (dict(pan="abcde1234f"), f"{TABLE}_pan_shape"),
    (dict(status="issued"), f"{TABLE}_status_check"),
])
def test_the_form_the_year_the_pan_and_the_status_are_in_the_tables_shapes(dsn, bad, constraint):
    r = _cert(dsn, **bad)
    assert r.returncode != 0 and constraint in r.stderr


def test_a_stored_file_is_one_row(dsn):
    path = f"{FIRM}/{CLIENT}/form16/one.pdf"
    assert _cert(dsn, path=path).returncode == 0
    r = _cert(dsn, path=path)
    assert r.returncode != 0 and f"{TABLE}_one_file_one_row" in r.stderr


def test_at_most_one_certificate_is_shown_per_employee_and_year(dsn):
    shown = "2026-12-05 10:00+05:30"
    assert _cert(dsn, status="shown", shown=shown).returncode == 0
    again = _cert(dsn, status="shown", shown=shown)
    assert again.returncode != 0 and "uq_employee_tax_certificates_one_shown" in again.stderr
    assert _cert(dsn, status="held").returncode == 0, "a held certificate is not counted"
    assert _cert(dsn, status="shown", shown=shown, fy="2026-27", form="130").returncode == 0, "another year is not counted"
    assert _cert(dsn, employee=EMP2, status="shown", shown=shown).returncode == 0, "another employee is not counted"


def test_a_row_names_a_client_and_a_member_of_its_own_firm(dsn):
    assert _cert(dsn, client=THEIR_CLIENT, employee=None).returncode != 0, "another firm's client was named"
    assert _cert(dsn, by=STRANGER).returncode != 0, "a member of another firm was recorded"


def test_when_the_employee_row_goes_the_certificate_keeps_its_row_and_loses_the_link(dsn):
    assert _cert(dsn, employee=EMP2).returncode == 0
    _ok(dsn, f"DELETE FROM payroll_employees WHERE id = '{EMP2}'")
    assert _val(dsn, f"SELECT count(*) FROM {TABLE} WHERE employee_id IS NULL") == "1"


def test_only_the_api_reaches_it_and_every_client_table_policy_is_on_it(dsn):
    for role in ("authenticated", "anon"):
        assert _val(dsn, f"SELECT has_table_privilege('{role}', 'public.{TABLE}', "
                         "'SELECT, INSERT, UPDATE, DELETE, TRUNCATE, REFERENCES, TRIGGER')") == "f", role
    for verb in ("SELECT", "INSERT", "UPDATE", "DELETE"):
        assert _val(dsn, f"SELECT has_table_privilege('service_role', 'public.{TABLE}', '{verb}')") == "t", verb
    names = _val(dsn, f"SELECT string_agg(polname, ',' ORDER BY polname) FROM pg_policy WHERE polrelid = 'public.{TABLE}'::regclass")
    for suffix in ("assignment_scope", "firm_isolation", "internal_partner_only", "ro_delete", "ro_insert", "ro_update"):
        assert f"{TABLE}_{suffix}" in names.split(","), suffix


def test_the_migration_runs_twice_and_its_rollback_is_refused_while_the_table_holds_a_row(dsn):
    assert _run_file(dsn, MIGRATION).returncode == 0
    _cert(dsn)
    refused = _run_file(dsn, ROLLBACK)
    assert refused.returncode != 0 and "holds certificates" in refused.stderr
    _ok(dsn, f"DELETE FROM {TABLE}")
    assert _run_file(dsn, ROLLBACK).returncode == 0
    assert _val(dsn, f"SELECT to_regclass('public.{TABLE}') IS NULL") == "t"
    assert _run_file(dsn, MIGRATION).returncode == 0

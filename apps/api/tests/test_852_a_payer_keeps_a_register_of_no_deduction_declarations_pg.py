"""Migration 852: a payer keeps a register of the no-deduction declarations it receives (POST-A-724, POST-A-726 (1)).

Against the database the tests build from every migration: a declaration needs a well-formed PAN, one of the three forms, a
manner and a year; its number is unique within a client's year; the regime is old, new or not recorded; the row names a client
of its own firm and a member of its own firm; only the API's role reaches the table; the migration runs twice; and its rollback
is refused while a declaration is held. Runs only when HARNESS_PG is set + psql on PATH.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import uuid
from pathlib import Path

import pytest

API_ROOT = Path(__file__).resolve().parents[1]
_STEM = "852_a_payer_keeps_a_register_of_no_deduction_declarations"
MIGRATION = API_ROOT / "migrations" / f"{_STEM}.sql"
ROLLBACK = API_ROOT / "migrations" / f"{_STEM}_rollback.sql"
_ADMIN = os.environ.get("HARNESS_PG")
pytestmark = pytest.mark.skipif(not _ADMIN or shutil.which("psql") is None, reason="requires HARNESS_PG + psql")

FIRM, OTHER_FIRM = "00000000-0000-0000-0000-00000000f852", "00000000-0000-0000-0000-00000000f853"
CLIENT, OTHER_CLIENT = "00000000-0000-0000-0000-00000000c852", "00000000-0000-0000-0000-00000000c853"
ME, STRANGER = "00000000-0000-0000-0000-00000000a852", "00000000-0000-0000-0000-00000000a853"


def _psql(dsn: str, sql: str) -> subprocess.CompletedProcess:
    return subprocess.run(["psql", dsn, "-v", "ON_ERROR_STOP=1", "-X", "-q", "-tA", "-c", sql], capture_output=True, text=True)


def _ok(dsn: str, sql: str) -> None:
    r = _psql(dsn, sql)
    assert r.returncode == 0, r.stderr


def _val(dsn: str, sql: str) -> str:
    r = _psql(dsn, sql)
    assert r.returncode == 0, r.stderr
    return r.stdout.strip()


def _run_file(dsn: str, path: Path) -> subprocess.CompletedProcess:
    return subprocess.run(["psql", dsn, "-v", "ON_ERROR_STOP=1", "-X", "-q", "-f", str(path)], capture_output=True, text=True)


@pytest.fixture()
def dsn(pg_template):
    admin = _ADMIN.strip()
    name = f"e852_{uuid.uuid4().hex[:12]}"
    admin_dsn = f"{admin} dbname=postgres"
    if _psql(admin_dsn, f'CREATE DATABASE "{name}" TEMPLATE "{pg_template.name}";').returncode != 0:
        pytest.skip("could not create throwaway db")
    d = f"{admin} dbname={name}"
    try:
        assert f"{_STEM}.sql" not in pg_template.failed, "migration 852 did not apply, so everything below would pass vacuously"
        _ok(d, f"""
            INSERT INTO firms (id, name, email) VALUES ('{FIRM}', 'F', 'f@m852.in'), ('{OTHER_FIRM}', 'G', 'g@m852.in');
            INSERT INTO clients (id, firm_id, client_name, entity_type) VALUES ('{CLIENT}', '{FIRM}', 'C', 'Private Limited'),
                                                                               ('{OTHER_CLIENT}', '{OTHER_FIRM}', 'D', 'Private Limited');
            INSERT INTO users (id, firm_id, email, full_name, role) VALUES ('{ME}', '{FIRM}', 'me@m852.in', 'Me', 'Partner'),
                                                                           ('{STRANGER}', '{OTHER_FIRM}', 's@m852.in', 'S', 'Partner');
        """)
        yield d
    finally:
        _psql(admin_dsn, f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE);')


def _declare(dsn: str, *, client: str = CLIENT, pan: str = "ABCDE1234F", form: str = "15G", year: str = "2025-26",
             manner: str = "paper", number: str | None = "G000000001", regime: str | None = None,
             by: str = ME) -> subprocess.CompletedProcess:
    q = lambda v: "NULL" if v is None else f"'{v}'"  # noqa: E731
    return _psql(dsn, "INSERT INTO no_deduction_declarations (firm_id, client_id, declarant_name, declarant_pan, form, "
                      "financial_year, received_on, manner, identification_number, exemption_regime, created_by) VALUES "
                      f"('{FIRM}', '{client}', 'A Depositor', '{pan}', '{form}', '{year}', '2025-06-10', '{manner}', {q(number)}, "
                      f"{q(regime)}, '{by}')")


def test_a_declaration_is_recorded_with_its_number(dsn):
    assert _declare(dsn).returncode == 0
    assert _declare(dsn, form="121", year="2026-27", number=None, regime="new", manner="electronic").returncode == 0
    assert _val(dsn, "SELECT count(*) FROM no_deduction_declarations") == "2"


@pytest.mark.parametrize("bad, constraint", [
    (dict(pan="ABCDE1234"), "no_deduction_declarations_pan_check"),
    (dict(pan="abcde1234f"), "no_deduction_declarations_pan_check"),
    (dict(form="15J"), "no_deduction_declarations_form_check"),
    (dict(manner="email"), "no_deduction_declarations_manner_check"),
    (dict(year="2025"), "no_deduction_declarations_year_check"),
    (dict(regime="both"), "no_deduction_declarations_regime_check"),
])
def test_a_declaration_the_rules_cannot_hold_is_refused(dsn, bad, constraint):
    r = _declare(dsn, **bad)
    assert r.returncode != 0 and constraint in r.stderr, r.stderr


def test_a_number_names_one_declaration_of_a_clients_year(dsn):
    assert _declare(dsn).returncode == 0
    again = _declare(dsn, pan="PQRSX6789K")
    assert again.returncode != 0 and "uq_no_deduction_declarations_number" in again.stderr
    assert _declare(dsn, pan="PQRSX6789K", year="2024-25").returncode == 0, "the same number in another year"


def test_the_row_names_a_client_and_a_member_of_its_own_firm(dsn):
    assert _declare(dsn, client=OTHER_CLIENT).returncode != 0, "another firm's client was recorded"
    assert _declare(dsn, by=STRANGER).returncode != 0, "another firm's member was recorded"


def test_only_the_api_reaches_the_register(dsn):
    for role in ("authenticated", "anon"):
        assert _val(dsn, f"SELECT has_table_privilege('{role}', 'public.no_deduction_declarations', "
                         "'SELECT, INSERT, UPDATE, DELETE, TRUNCATE, REFERENCES, TRIGGER')") == "f", role
    for verb in ("SELECT", "INSERT", "UPDATE", "DELETE"):
        assert _val(dsn, f"SELECT has_table_privilege('service_role', 'public.no_deduction_declarations', '{verb}')") == "t", verb
    assert _val(dsn, "SELECT relrowsecurity FROM pg_class WHERE oid = 'public.no_deduction_declarations'::regclass") == "t"
    assert _val(dsn, "SELECT count(*) FROM pg_trigger WHERE tgrelid = 'public.no_deduction_declarations'::regclass "
                     "AND tgname = 'trg_audit_capture'") == "1"


def test_the_migration_runs_twice_and_its_rollback_is_refused_while_a_declaration_is_held(dsn):
    assert _run_file(dsn, MIGRATION).returncode == 0
    assert _declare(dsn).returncode == 0
    refused = _run_file(dsn, ROLLBACK)
    assert refused.returncode != 0 and "keep it for seven years" in refused.stderr
    _ok(dsn, "DELETE FROM no_deduction_declarations")
    assert _run_file(dsn, ROLLBACK).returncode == 0
    assert _val(dsn, "SELECT to_regclass('public.no_deduction_declarations') IS NULL") == "t"
    assert _run_file(dsn, MIGRATION).returncode == 0

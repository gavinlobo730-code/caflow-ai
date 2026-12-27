"""Migration 934: the register of no-deduction declarations takes a transporter's declaration (POST-A-940).

Against the database the tests build from every migration: a transporter's declaration is held with no number and refused with one, the forms held before
are held still and any other word is refused, the table's privileges are untouched, the migration runs twice, and its rollback fails while one is on the
register. Runs only when HARNESS_PG is set + psql on PATH.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import uuid
from pathlib import Path

import pytest

API_ROOT = Path(__file__).resolve().parents[1]
_STEM = "934_the_register_of_declarations_takes_a_transporters"
MIGRATION, ROLLBACK = API_ROOT / "migrations" / f"{_STEM}.sql", API_ROOT / "migrations" / f"{_STEM}_rollback.sql"
_ADMIN = os.environ.get("HARNESS_PG")
pytestmark = pytest.mark.skipif(not _ADMIN or shutil.which("psql") is None, reason="requires HARNESS_PG + psql")

FIRM, CLIENT = "00000000-0000-0000-0000-00000000f934", "00000000-0000-0000-0000-00000000c934"


def _psql(dsn: str, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(["psql", dsn, "-v", "ON_ERROR_STOP=1", "-X", "-q", "-tA", *args], capture_output=True, text=True)


@pytest.fixture()
def dsn(pg_template):
    admin = _ADMIN.strip()
    name = f"e934_{uuid.uuid4().hex[:12]}"
    if _psql(f"{admin} dbname=postgres", "-c", f'CREATE DATABASE "{name}" TEMPLATE "{pg_template.name}";').returncode != 0:
        pytest.skip("could not create throwaway db")
    d = f"{admin} dbname={name}"
    try:
        assert f"{_STEM}.sql" not in pg_template.failed, "migration 934 did not apply, so everything below would pass vacuously"
        made = _psql(d, "-c", f"INSERT INTO firms (id, name, email) VALUES ('{FIRM}', 'F', 'f@m934.in'); "
                              f"INSERT INTO clients (id, firm_id, client_name, entity_type) VALUES ('{CLIENT}', '{FIRM}', 'C', 'Private Limited');")
        assert made.returncode == 0, made.stderr
        yield d
    finally:
        _psql(f"{admin} dbname=postgres", "-c", f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE);')


def _declare(dsn: str, form: str, number: str = "NULL") -> subprocess.CompletedProcess:
    return _psql(dsn, "-c", "INSERT INTO no_deduction_declarations (firm_id, client_id, declarant_name, declarant_pan, form, financial_year, "
                            "received_on, manner, identification_number) VALUES "
                            f"('{FIRM}', '{CLIENT}', 'A Payee', 'ABCDE1234F', '{form}', '2025-26', '2025-04-05', 'paper', {number})")


def test_a_transporters_declaration_is_held_without_a_number_only(dsn):
    assert _declare(dsn, "TRANSPORTER").returncode == 0
    r = _declare(dsn, "TRANSPORTER", "'X1'")
    assert r.returncode != 0 and "no_deduction_declarations_transporter_check" in r.stderr


@pytest.mark.parametrize("form,held", [("15G", True), ("15H", True), ("121", True), ("60", False), ("transporter", False)])
def test_the_other_forms_are_what_they_were(dsn, form, held):
    assert (_declare(dsn, form, "'N1'").returncode == 0) is held


def test_nobody_signed_in_can_reach_the_table_and_it_runs_twice(dsn):
    grants = "SELECT count(*) FROM information_schema.role_table_grants WHERE table_name = 'no_deduction_declarations' AND grantee IN ('anon', 'authenticated')"
    assert _psql(dsn, "-c", grants).stdout.strip() == "0"
    again = _psql(dsn, "-f", str(MIGRATION))
    assert again.returncode == 0, again.stderr
    assert _psql(dsn, "-c", grants).stdout.strip() == "0" and _declare(dsn, "TRANSPORTER").returncode == 0


def test_the_rollback_fails_while_one_is_held_and_works_when_none_is(dsn):
    assert _declare(dsn, "TRANSPORTER").returncode == 0
    refused = _psql(dsn, "-f", str(ROLLBACK))
    assert refused.returncode != 0 and _psql(dsn, "-c", "SELECT count(*) FROM no_deduction_declarations").stdout.strip() == "1"
    assert _psql(dsn, "-c", "DELETE FROM no_deduction_declarations").returncode == 0
    assert _psql(dsn, "-f", str(ROLLBACK)).returncode == 0 and _declare(dsn, "TRANSPORTER").returncode != 0

"""Migration 932: a no-deduction declaration records all the income the person has declared for in the year (POST-A-936).

Against the database the tests build from every migration: the total may be left out, is never below nil and never below the declaration's own
income; the table's privileges are untouched; the migration runs twice; and its rollback is refused while a total is held. Runs only when
HARNESS_PG is set + psql on PATH.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import uuid
from pathlib import Path

import pytest

API_ROOT = Path(__file__).resolve().parents[1]
_STEM = "932_a_no_deduction_declaration_records_the_years_total"
MIGRATION, ROLLBACK = API_ROOT / "migrations" / f"{_STEM}.sql", API_ROOT / "migrations" / f"{_STEM}_rollback.sql"
_ADMIN = os.environ.get("HARNESS_PG")
pytestmark = pytest.mark.skipif(not _ADMIN or shutil.which("psql") is None, reason="requires HARNESS_PG + psql")

FIRM, CLIENT = "00000000-0000-0000-0000-00000000f932", "00000000-0000-0000-0000-00000000c932"


def _psql(dsn: str, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(["psql", dsn, "-v", "ON_ERROR_STOP=1", "-X", "-q", "-tA", *args], capture_output=True, text=True)


@pytest.fixture()
def dsn(pg_template):
    admin = _ADMIN.strip()
    name = f"e932_{uuid.uuid4().hex[:12]}"
    if _psql(f"{admin} dbname=postgres", "-c", f'CREATE DATABASE "{name}" TEMPLATE "{pg_template.name}";').returncode != 0:
        pytest.skip("could not create throwaway db")
    d = f"{admin} dbname={name}"
    try:
        assert f"{_STEM}.sql" not in pg_template.failed, "migration 932 did not apply, so everything below would pass vacuously"
        made = _psql(d, "-c", f"INSERT INTO firms (id, name, email) VALUES ('{FIRM}', 'F', 'f@m932.in'); "
                              f"INSERT INTO clients (id, firm_id, client_name, entity_type) VALUES ('{CLIENT}', '{FIRM}', 'C', 'Private Limited');")
        assert made.returncode == 0, made.stderr
        yield d
    finally:
        _psql(f"{admin} dbname=postgres", "-c", f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE);')


def _declare(dsn: str, declared: str, total: str) -> subprocess.CompletedProcess:
    return _psql(dsn, "-c", "INSERT INTO no_deduction_declarations (firm_id, client_id, declarant_name, declarant_pan, form, financial_year, "
                            "received_on, manner, declared_amount_paise, aggregate_income_paise) VALUES "
                            f"('{FIRM}', '{CLIENT}', 'A Depositor', 'ABCDE1234F', '121', '2026-27', '2026-06-10', 'paper', {declared}, {total})")


@pytest.mark.parametrize("declared, total", [("100", "NULL"), ("NULL", "0"), ("100", "100"), ("100", "250"), ("NULL", "NULL")])
def test_a_total_that_can_be_right_is_held(dsn, declared, total):
    assert _declare(dsn, declared, total).returncode == 0


@pytest.mark.parametrize("declared, total", [("NULL", "-1"), ("100", "99")])
def test_a_total_that_cannot_be_is_refused(dsn, declared, total):
    r = _declare(dsn, declared, total)
    assert r.returncode != 0 and "no_deduction_declarations_aggregate_check" in r.stderr, r.stderr


def test_the_new_column_gives_nobody_signed_in_a_way_in(dsn):
    for role in ("authenticated", "anon"):
        for verb in ("SELECT", "INSERT", "UPDATE"):
            out = _psql(dsn, "-c", f"SELECT has_column_privilege('{role}', 'public.no_deduction_declarations', 'aggregate_income_paise', '{verb}')")
            assert out.stdout.strip() == "f", (role, verb)


def test_it_runs_twice_and_its_rollback_is_refused_while_a_total_is_held(dsn):
    assert _psql(dsn, "-f", str(MIGRATION)).returncode == 0
    assert _declare(dsn, "100", "250").returncode == 0
    refused = _psql(dsn, "-f", str(ROLLBACK))
    assert refused.returncode != 0 and "the total its declarant stated" in refused.stderr
    assert _psql(dsn, "-c", "UPDATE no_deduction_declarations SET aggregate_income_paise = NULL").returncode == 0
    assert _psql(dsn, "-f", str(ROLLBACK)).returncode == 0
    assert _psql(dsn, "-f", str(ROLLBACK)).returncode == 0, "and the rollback runs twice"
    assert _psql(dsn, "-f", str(MIGRATION)).returncode == 0

"""Migration 807 — an income-tax return recorded as filed carries its acknowledgement number and its filing date (POST-B-340).

WHAT IS HELD
    * A row cannot be written, inserted or updated, as `filed` without both; every other status may have neither.
    * The API's own path (status, number and date in one update) still works.
    * The rule holds for a signed-in Partner writing the table directly, which is the hole it closes.
    * The rollback removes the rule and the migration applies again.

Runs only when HARNESS_PG is set + psql on PATH; skips in the mock-mode CI job.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import uuid
from pathlib import Path

import pytest

API_ROOT = Path(__file__).resolve().parents[1]
RUNNER = API_ROOT / "scripts" / "db" / "apply_migrations.py"
_STEM = "807_a_return_recorded_as_filed_carries_its_acknowledgement_and_date"
MIGRATION = API_ROOT / "migrations" / f"{_STEM}.sql"
ROLLBACK = API_ROOT / "migrations" / f"{_STEM}_rollback.sql"
_ADMIN = os.environ.get("HARNESS_PG")

_NEEDS_PG = pytest.mark.skipif(
    not _ADMIN or shutil.which("psql") is None or not RUNNER.exists(),
    reason="the constraint proofs require HARNESS_PG + psql",
)

FIRM, CLIENT = "80700000-0000-0000-0000-00000000000a", "80700000-0000-0000-0000-0000000000c1"
USER, AUTH = "80700000-0000-0000-0000-0000000000a1", "80700000-1111-0000-0000-0000000000a1"
CONSTRAINT = "itr_filings_filed_has_its_acknowledgement"


def _psql(dsn: str, sql: str) -> subprocess.CompletedProcess:
    return subprocess.run(["psql", dsn, "-v", "ON_ERROR_STOP=1", "-X", "-q", "-tA", "-f", "-"], input=sql, capture_output=True, text=True)


def _ok(dsn: str, sql: str) -> str:
    r = _psql(dsn, sql)
    assert r.returncode == 0, r.stderr
    return r.stdout.strip()


def _refused(dsn: str, sql: str) -> None:
    r = _psql(dsn, sql)
    assert r.returncode != 0, f"expected a refusal: {sql}"
    assert CONSTRAINT in r.stderr, r.stderr


def _insert(fy: str, status: str, ack: str | None, day: str | None) -> str:
    a = "NULL" if ack is None else f"'{ack}'"
    d = "NULL" if day is None else f"'{day}'"
    return (f"INSERT INTO itr_filings (firm_id, client_id, financial_year, assessment_year, itr_form, status, "
            f"acknowledgement_number, filing_date, created_by) "
            f"VALUES ('{FIRM}', '{CLIENT}', '{fy}', '{fy}', 'ITR-6', '{status}', {a}, {d}, '{USER}');")


@pytest.fixture()
def db(pg_template):
    admin = _ADMIN.strip()
    dbname = f"itr_m807_{uuid.uuid4().hex[:8]}"
    admin_dsn = f"{admin} dbname=postgres"
    if _psql(admin_dsn, f'CREATE DATABASE "{dbname}" TEMPLATE "{pg_template.name}";').returncode != 0:
        pytest.skip("could not create throwaway db")
    dsn = f"{admin} dbname={dbname}"
    try:
        assert f"{_STEM}.sql" not in pg_template.failed, "migration 807 did not apply, so everything below would pass vacuously"
        _ok(dsn, f"""
            INSERT INTO auth.users (id, email) VALUES ('{AUTH}', 'p@m807.test');
            INSERT INTO firms (id, name, email) VALUES ('{FIRM}', 'Firm', 'f@m807.in');
            INSERT INTO users (id, firm_id, auth_user_id, email, full_name, role, is_active)
              VALUES ('{USER}', '{FIRM}', '{AUTH}', 'p@m807.test', 'P', 'Partner', true);
            INSERT INTO clients (id, firm_id, client_name, entity_type) VALUES ('{CLIENT}', '{FIRM}', 'Client', 'Private Limited');
        """)
        yield dsn
    finally:
        _psql(admin_dsn, f'DROP DATABASE IF EXISTS "{dbname}" WITH (FORCE);')


@_NEEDS_PG
def test_a_filed_row_needs_both_and_every_other_status_needs_neither(db):
    for status in ("draft", "review", "partner_review", "ready_for_filing"):
        _ok(db, f"BEGIN; {_insert('2025-26', status, None, None)} ROLLBACK;")
    _refused(db, _insert("2025-26", "filed", None, None))
    _refused(db, _insert("2025-26", "filed", "123456789012345", None))
    _refused(db, _insert("2025-26", "filed", None, "2026-07-20"))
    _ok(db, _insert("2025-26", "filed", "123456789012345", "2026-07-20"))


@_NEEDS_PG
def test_the_apis_one_update_still_works_and_a_bare_status_change_does_not(db):
    _ok(db, _insert("2024-25", "ready_for_filing", None, None))
    _refused(db, "UPDATE itr_filings SET status = 'filed' WHERE financial_year = '2024-25';")
    _ok(db, "UPDATE itr_filings SET status = 'filed', acknowledgement_number = '987654321098765', filing_date = '2025-07-30' "
            "WHERE financial_year = '2024-25';")
    _refused(db, "UPDATE itr_filings SET filing_date = NULL WHERE financial_year = '2024-25';")


@_NEEDS_PG
def test_a_signed_in_partner_writing_the_table_is_held_too(db):
    _ok(db, _insert("2023-24", "ready_for_filing", None, None))
    claims = json.dumps({"sub": AUTH, "role": "authenticated"})
    r = _psql(db, f"SET request.jwt.claims = '{claims}'; SET ROLE authenticated; "
                  "UPDATE itr_filings SET status = 'filed' WHERE financial_year = '2023-24';")
    # Either row security hides the row (no update) or the rule refuses it; it is never recorded filed without the proof.
    assert _ok(db, "SELECT status FROM itr_filings WHERE financial_year = '2023-24';") == "ready_for_filing", r.stderr


@_NEEDS_PG
def test_the_rollback_removes_it_and_the_migration_applies_again(db):
    _ok(db, ROLLBACK.read_text(encoding="utf-8"))
    assert _ok(db, f"SELECT count(*) FROM pg_constraint WHERE conname = '{CONSTRAINT}';") == "0"
    _ok(db, MIGRATION.read_text(encoding="utf-8"))
    _ok(db, MIGRATION.read_text(encoding="utf-8"))
    assert _ok(db, f"SELECT count(*) FROM pg_constraint WHERE conname = '{CONSTRAINT}';") == "1"


@_NEEDS_PG
def test_it_refuses_to_add_the_rule_over_a_row_that_breaks_it(db):
    _ok(db, ROLLBACK.read_text(encoding="utf-8"))
    _ok(db, _insert("2022-23", "filed", None, None))
    r = _psql(db, MIGRATION.read_text(encoding="utf-8"))
    assert r.returncode != 0 and "recorded as filed with no acknowledgement" in r.stderr, r.stderr

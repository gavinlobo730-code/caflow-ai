"""Migrations 808 and 809 — the three scratch tables of the July 2026 round-off fix are dropped (POST-B-297), and twelve format
rules that bound only new rows now bind every row (POST-B-312).

WHAT IS HELD
    808 * On a database built from the migrations the tables do not exist and the migration is a no-op.
        * Where they exist holding only the test client's rows, all three are dropped.
        * Where the invoice copy holds a row of any other client, it refuses and drops nothing.
    809 * Each of the twelve rules is validated (binds every row) and still refuses a bad new row.
        * A violating row already present refuses the migration, naming the rule, and nothing changes.
        * The rollback puts them back NOT VALID, and the migration applies again.

Runs only when HARNESS_PG is set + psql on PATH; skips in the mock-mode CI job.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import uuid
from pathlib import Path

import pytest

API_ROOT = Path(__file__).resolve().parents[1]
RUNNER = API_ROOT / "scripts" / "db" / "apply_migrations.py"
M808 = API_ROOT / "migrations" / "808_the_three_scratch_tables_of_the_2026_07_round_off_fix_are_dropped.sql"
M809 = API_ROOT / "migrations" / "809_twelve_format_rules_that_bound_only_new_rows_now_bind_every_row.sql"
R809 = API_ROOT / "migrations" / "809_twelve_format_rules_that_bound_only_new_rows_now_bind_every_row_rollback.sql"
_ADMIN = os.environ.get("HARNESS_PG")

_NEEDS_PG = pytest.mark.skipif(
    not _ADMIN or shutil.which("psql") is None or not RUNNER.exists(),
    reason="the drop and validation proofs require HARNESS_PG + psql",
)

TEST_CLIENT = "eac1c949-54c4-4963-b623-ef41015be8fa"
OTHER_CLIENT = "80800000-0000-0000-0000-0000000000c9"
TWELVE = {
    "customers_gstin_format", "customers_pan_format", "fee_invoices_invoice_no_length", "firms_gstin_format",
    "firms_pan_format", "firms_pincode_format", "gstr1_returns_gstin_format", "payroll_employees_pan_format",
    "tds_certificates_pan_format", "tds_challans_bsr_code_format", "vendors_gstin_format", "vendors_pan_format",
}
SCRATCH = ("_backup_247_invoices", "_backup_247_journal_lines", "_mig247_targets")


def _psql(dsn: str, sql: str) -> subprocess.CompletedProcess:
    return subprocess.run(["psql", dsn, "-v", "ON_ERROR_STOP=1", "-X", "-q", "-tA", "-f", "-"], input=sql, capture_output=True, text=True)


def _ok(dsn: str, sql: str) -> str:
    r = _psql(dsn, sql)
    assert r.returncode == 0, r.stderr
    return r.stdout.strip()


@pytest.fixture()
def db(pg_template):
    admin = _ADMIN.strip()
    dbname = f"m808_{uuid.uuid4().hex[:8]}"
    admin_dsn = f"{admin} dbname=postgres"
    if _psql(admin_dsn, f'CREATE DATABASE "{dbname}" TEMPLATE "{pg_template.name}";').returncode != 0:
        pytest.skip("could not create throwaway db")
    dsn = f"{admin} dbname={dbname}"
    try:
        for m in (M808, M809):
            assert m.name not in pg_template.failed, f"{m.name} did not apply, so everything below would pass vacuously"
        yield dsn
    finally:
        _psql(admin_dsn, f'DROP DATABASE IF EXISTS "{dbname}" WITH (FORCE);')


def _scratch(dsn: str, *clients: str) -> None:
    _ok(dsn, "CREATE TABLE public._backup_247_invoices (id uuid, invoice_no text, client_id uuid, firm_id uuid);"
             "CREATE TABLE public._backup_247_journal_lines (id uuid, journal_entry_id uuid);"
             "CREATE TABLE public._mig247_targets (invoice_id uuid, invoice_no text);"
             + "".join(f"INSERT INTO public._backup_247_invoices VALUES (gen_random_uuid(), 'X', '{c}', NULL);" for c in clients))


def _tables(dsn: str) -> int:
    names = ", ".join(f"'{t}'" for t in SCRATCH)
    return int(_ok(dsn, f"SELECT count(*) FROM pg_tables WHERE schemaname = 'public' AND tablename IN ({names});"))


# ── 808 ──────────────────────────────────────────────────────────────────────

@_NEEDS_PG
def test_808_is_a_no_op_where_the_tables_never_existed(db):
    assert _tables(db) == 0
    _ok(db, M808.read_text(encoding="utf-8"))
    assert _tables(db) == 0


@_NEEDS_PG
def test_808_drops_all_three_when_they_hold_only_the_test_client(db):
    _scratch(db, TEST_CLIENT, TEST_CLIENT)
    assert _tables(db) == 3
    _ok(db, M808.read_text(encoding="utf-8"))
    assert _tables(db) == 0


@_NEEDS_PG
def test_808_refuses_and_drops_nothing_over_another_clients_row(db):
    _scratch(db, TEST_CLIENT, OTHER_CLIENT)
    r = _psql(db, M808.read_text(encoding="utf-8"))
    assert r.returncode != 0 and "a client other than the test client" in r.stderr, r.stderr
    assert _tables(db) == 3


# ── 809 ──────────────────────────────────────────────────────────────────────

def _validated(dsn: str) -> dict:
    out = _ok(dsn, "SELECT conname || '|' || CASE WHEN convalidated THEN 't' ELSE 'f' END FROM pg_constraint WHERE connamespace = 'public'::regnamespace "
                   "AND conname IN (" + ", ".join(f"'{c}'" for c in sorted(TWELVE)) + ");")
    return dict(line.split("|") for line in out.splitlines())


@_NEEDS_PG
def test_809_every_rule_binds_every_row_and_still_refuses_a_bad_new_one(db):
    assert _validated(db) == {c: "t" for c in TWELVE}
    r = _psql(db, "INSERT INTO firms (id, name, email, pincode) VALUES (gen_random_uuid(), 'F', 'f@m809.in', '012345');")
    assert r.returncode != 0 and "firms_pincode_format" in r.stderr, r.stderr


@_NEEDS_PG
def test_809_refuses_over_a_row_already_breaking_a_rule_and_changes_nothing(db):
    _ok(db, R809.read_text(encoding="utf-8"))
    assert set(_validated(db).values()) == {"f"}
    _ok(db, "ALTER TABLE firms DROP CONSTRAINT firms_pincode_format;"
            "INSERT INTO firms (id, name, email, pincode) VALUES (gen_random_uuid(), 'F', 'f@m809.in', '012345');"
            "ALTER TABLE firms ADD CONSTRAINT firms_pincode_format CHECK (pincode IS NULL OR pincode ~ '^[1-9][0-9]{5}$') NOT VALID;")
    r = _psql(db, M809.read_text(encoding="utf-8"))
    assert r.returncode != 0 and "firms_pincode_format" in r.stderr and "1 row(s)" in r.stderr, r.stderr
    assert set(_validated(db).values()) == {"f"}, "a refused migration changed nothing"


@_NEEDS_PG
def test_809_rollback_and_reapply(db):
    _ok(db, R809.read_text(encoding="utf-8"))
    assert set(_validated(db).values()) == {"f"}
    _ok(db, M809.read_text(encoding="utf-8"))
    _ok(db, M809.read_text(encoding="utf-8"))
    assert _validated(db) == {c: "t" for c in TWELVE}

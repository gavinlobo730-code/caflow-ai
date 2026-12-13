"""Migration 837 on a real database: GSTR-9C Table 17's facts on the year's reconciliation (POST-A-600).

WHAT ONLY POSTGRES CAN PROVE: the five columns exist and start NULL ("not stated", "not recorded", never a nil payment); a negative
late fee paid under any head is refused; a GSTR-9C cannot be furnished inside the year it reconciles; the migration runs twice; its
rollback removes the columns, after which the migration applies again.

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
MIGRATION = next(p for p in API_ROOT.glob("migrations/837_*.sql") if not p.name.endswith("_rollback.sql"))
ROLLBACK = next(API_ROOT.glob("migrations/837_*_rollback.sql"))
_ADMIN = os.environ.get("HARNESS_PG")

pytestmark = pytest.mark.skipif(not _ADMIN or shutil.which("psql") is None, reason="requires HARNESS_PG + psql")

FIRM, CLIENT, RECON = ("83700000-0000-0000-0000-000000000001", "83700000-0000-0000-0000-0000000000c1",
                       "83700000-0000-0000-0000-0000000000a1")


def _psql(dsn: str, sql: str, tuples: bool = False) -> subprocess.CompletedProcess:
    args = ["psql", dsn, "-v", "ON_ERROR_STOP=1", "-X", "-q"] + (["-tA"] if tuples else [])
    return subprocess.run(args + ["-c", sql], capture_output=True, text=True)


def _run(dsn: str, path: Path) -> None:
    r = subprocess.run(["psql", dsn, "-v", "ON_ERROR_STOP=1", "-X", "-q", "-f", str(path)], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr


@pytest.fixture()
def dsn(pg_template):
    admin = _ADMIN.strip()
    name = f"e837_{uuid.uuid4().hex[:12]}"
    admin_dsn = f"{admin} dbname=postgres"
    if _psql(admin_dsn, f'CREATE DATABASE "{name}" TEMPLATE "{pg_template.name}";').returncode != 0:
        pytest.skip("could not create throwaway db")
    d = f"{admin} dbname={name}"
    try:
        r = _psql(d, f"""
            INSERT INTO firms (id, name, email) VALUES ('{FIRM}', 'F', 'f@t.in');
            INSERT INTO clients (id, firm_id, client_name, entity_type) VALUES ('{CLIENT}', '{FIRM}', 'C', 'Private Limited');
            INSERT INTO gstr9c_reconciliations (id, firm_id, client_id, gstin, financial_year)
                 VALUES ('{RECON}', '{FIRM}', '{CLIENT}', '27AABCU9603R1ZM', '2024-25');
        """)
        assert r.returncode == 0, r.stderr
        yield d
    finally:
        _psql(admin_dsn, f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE);')


def _set(dsn: str, sql: str) -> subprocess.CompletedProcess:
    return _psql(dsn, f"UPDATE gstr9c_reconciliations SET {sql} WHERE id = '{RECON}';")


def test_the_columns_start_as_not_stated_and_take_real_figures(dsn):
    r = _psql(dsn, f"SELECT gstr9c_required IS NULL, gstr9c_furnished_on IS NULL, late_fee_paid_igst_paise IS NULL, "
                   f"late_fee_paid_cgst_paise IS NULL, late_fee_paid_sgst_paise IS NULL "
                   f"FROM gstr9c_reconciliations WHERE id = '{RECON}';", tuples=True)
    assert r.stdout.strip() == "t|t|t|t|t"
    ok = _set(dsn, "gstr9c_required = true, gstr9c_furnished_on = '2026-01-15', late_fee_paid_igst_paise = 0, "
                   "late_fee_paid_cgst_paise = 75000, late_fee_paid_sgst_paise = 75000")
    assert ok.returncode == 0, ok.stderr


@pytest.mark.parametrize("bad", ["late_fee_paid_igst_paise = -1", "late_fee_paid_cgst_paise = -100",
                                 "late_fee_paid_sgst_paise = -5000",
                                 # FY 2024-25 ends on 31 March 2025: a 9C cannot be furnished on or before it.
                                 "gstr9c_furnished_on = '2025-03-31'", "gstr9c_furnished_on = '2024-10-01'"])
def test_a_negative_fee_or_a_9c_furnished_inside_its_own_year_is_refused(dsn, bad):
    r = _set(dsn, bad)
    assert r.returncode != 0 and "check" in r.stderr


def test_the_first_day_after_the_year_is_accepted(dsn):
    assert _set(dsn, "gstr9c_furnished_on = '2025-04-01'").returncode == 0


def test_it_runs_twice_and_its_rollback_takes_the_columns_away(dsn):
    _run(dsn, MIGRATION)
    _run(dsn, ROLLBACK)
    r = _psql(dsn, "SELECT count(*) FROM information_schema.columns WHERE table_name = 'gstr9c_reconciliations' "
                   "AND (column_name LIKE 'late_fee_paid_%' OR column_name IN ('gstr9c_required', 'gstr9c_furnished_on'));",
              tuples=True)
    assert r.stdout.strip() == "0"
    _run(dsn, MIGRATION)
    assert _set(dsn, "late_fee_paid_cgst_paise = 1").returncode == 0

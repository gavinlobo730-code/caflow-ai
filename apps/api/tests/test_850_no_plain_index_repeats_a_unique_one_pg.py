"""Migration 850: no plain index repeats a unique index's columns (POST-A-740).

THE RULE UNDER TEST, against the database the tests build from every migration, widening migration 843's rule (identical twins):
    * no plain index has the same key columns as a unique index of its table, with the same predicate, sort direction aside (a
      unique btree serves a descending scan of its own columns by reading backwards);
    * the unique index kept beside each is still there;
    * the migration runs twice, and its rollback puts the plain indexes back, which the rule then sees.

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
_STEM = "850_no_plain_index_repeats_a_unique_one"
MIGRATION = API_ROOT / "migrations" / f"{_STEM}.sql"
ROLLBACK = API_ROOT / "migrations" / f"{_STEM}_rollback.sql"
_ADMIN = os.environ.get("HARNESS_PG")
pytestmark = pytest.mark.skipif(not _ADMIN or shutil.which("psql") is None, reason="requires HARNESS_PG + psql")

KEPT = ("bonus_declarations_firm_id_client_id_accounting_year_key", "client_gst_turnover_client_id_financial_year_key",
        "client_year_locks_firm_id_client_id_financial_year_key", "dtaa_treaty_rates_firm_id_country_code_nature_key",
        "firm_profiles_firm_id_key", "uq_gstr9c_reconciliation", "uq_itc_reversal_register_journal",
        "itr_filing_versions_itr_filing_id_version_key", "tax_computation_snapshots_firm_id_client_id_financial_year__key")

#: A plain index whose definition, with its name and every DESC taken out, is a unique index's.
COVERED = r"""
    SELECT p.tablename || ': ' || p.indexname || ' <= ' || u.indexname
    FROM pg_indexes p JOIN pg_indexes u
      ON p.schemaname = u.schemaname AND p.tablename = u.tablename AND p.indexname <> u.indexname
     AND u.indexdef LIKE 'CREATE UNIQUE INDEX %' AND p.indexdef LIKE 'CREATE INDEX %'
     AND replace(regexp_replace(p.indexdef, '^CREATE INDEX \S+ ON', 'X'), ' DESC', '')
       = replace(regexp_replace(u.indexdef, '^CREATE UNIQUE INDEX \S+ ON', 'X'), ' DESC', '')
    WHERE p.schemaname = 'public' ORDER BY 1
"""


def _psql(dsn: str, sql: str) -> subprocess.CompletedProcess:
    return subprocess.run(["psql", dsn, "-v", "ON_ERROR_STOP=1", "-X", "-q", "-tA", "-c", sql], capture_output=True, text=True)


def _rows(dsn: str, sql: str) -> list[str]:
    r = _psql(dsn, sql)
    assert r.returncode == 0, r.stderr
    return [ln for ln in r.stdout.strip().splitlines() if ln]


def _run_file(dsn: str, path: Path) -> subprocess.CompletedProcess:
    return subprocess.run(["psql", dsn, "-v", "ON_ERROR_STOP=1", "-X", "-q", "-f", str(path)], capture_output=True, text=True)


@pytest.fixture()
def dsn(pg_template):
    admin = _ADMIN.strip()
    name = f"e850_{uuid.uuid4().hex[:12]}"
    admin_dsn = f"{admin} dbname=postgres"
    if _psql(admin_dsn, f'CREATE DATABASE "{name}" TEMPLATE "{pg_template.name}";').returncode != 0:
        pytest.skip("could not create throwaway db")
    try:
        assert f"{_STEM}.sql" not in pg_template.failed, "migration 850 did not apply, so everything below would pass vacuously"
        yield f"{admin} dbname={name}"
    finally:
        _psql(admin_dsn, f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE);')


def test_no_plain_index_repeats_a_unique_one(dsn):
    assert _rows(dsn, COVERED) == []


def test_the_unique_index_kept_beside_each_is_there(dsn):
    present = set(_rows(dsn, "SELECT indexname FROM pg_indexes WHERE schemaname = 'public'"))
    assert set(KEPT) <= present, sorted(set(KEPT) - present)


def test_the_rule_would_see_them_and_the_rollback_puts_them_back(dsn):
    r = _run_file(dsn, ROLLBACK)
    assert r.returncode == 0, r.stderr
    covered = _rows(dsn, COVERED)
    for name in ("idx_bonus_declarations_client_year", "idx_tax_snapshots_firm_client_fy", "idx_gstr9c_reconciliations_fy"):
        assert any(name in c for c in covered), (name, covered)
    r = _run_file(dsn, MIGRATION)
    assert r.returncode == 0, r.stderr
    r = _run_file(dsn, MIGRATION)
    assert r.returncode == 0, "the migration runs twice: " + r.stderr
    assert _rows(dsn, COVERED) == []

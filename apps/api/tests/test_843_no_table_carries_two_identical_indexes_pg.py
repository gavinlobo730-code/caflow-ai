"""Migration 843: no table carries two identical indexes (POST-A-738).

THE RULE UNDER TEST, against the database the tests build from every migration
    * no two indexes on one table have the same definition (an index's name is the only part allowed to differ), so a later
      migration that adds a twin of an existing index fails here instead of doubling every write on that table;
    * the index 843 keeps for each key is still there (it is the one production and the migrations share);
    * the migration runs twice, and its rollback puts the twins back.

Runs only when HARNESS_PG is set + psql on PATH; skips in the mock-mode job.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import uuid
from pathlib import Path

import pytest

from tests._tables_before_879 import put_the_nine_empty_tables_back

API_ROOT = Path(__file__).resolve().parents[1]
_STEM = "843_no_table_carries_two_identical_indexes"
MIGRATION = API_ROOT / "migrations" / f"{_STEM}.sql"
ROLLBACK = API_ROOT / "migrations" / f"{_STEM}_rollback.sql"
_ADMIN = os.environ.get("HARNESS_PG")

pytestmark = pytest.mark.skipif(not _ADMIN or shutil.which("psql") is None, reason="requires HARNESS_PG + psql")

#: The index 843 keeps for each key, the one production and the migrations share.
KEPT = ("idx_audit_log_firm_created", "idx_einvoice_records_firm_client", "idx_eway_bill_records_firm_client",
        "idx_form_26as_recons_firm_client", "idx_form_26as_records_upload", "idx_gst_portal_snapshots_firm_client",
        "idx_gst_sync_jobs_firm_client", "idx_itr_filings_firm_client", "idx_tally_migration_jobs_firm",
        "idx_tax_deduction_claims_firm_client_fy", "idx_tax_disallowances_firm_client_fy", "idx_wf_schedules_next",
        "idx_xbrl_packages_firm_client_fy", "idx_bank_txn_statement", "idx_client_timeline_events_entity",
        "idx_journal_lines_journal_entry_id", "idx_notifications_firm", "idx_user_capacity_firm")

TWINS = """
    SELECT a.tablename || ': ' || a.indexname || ' = ' || b.indexname
    FROM pg_indexes a JOIN pg_indexes b
      ON a.schemaname = b.schemaname AND a.tablename = b.tablename AND a.indexname < b.indexname
     AND regexp_replace(a.indexdef, 'INDEX \\S+ ON', 'INDEX x ON') = regexp_replace(b.indexdef, 'INDEX \\S+ ON', 'INDEX x ON')
    WHERE a.schemaname = 'public' ORDER BY 1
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
    name = f"e843_{uuid.uuid4().hex[:12]}"
    admin_dsn = f"{admin} dbname=postgres"
    if _psql(admin_dsn, f'CREATE DATABASE "{name}" TEMPLATE "{pg_template.name}";').returncode != 0:
        pytest.skip("could not create throwaway db")
    try:
        assert f"{_STEM}.sql" not in pg_template.failed, "migration 843 did not apply, so everything below would pass vacuously"
        put_the_nine_empty_tables_back(f"{admin} dbname={name}")          # two of the indexes it kept are on tables 1013 dropped since
        yield f"{admin} dbname={name}"
    finally:
        _psql(admin_dsn, f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE);')


def test_no_table_carries_two_identical_indexes(dsn):
    assert _rows(dsn, TWINS) == []


def test_the_index_kept_for_each_key_is_there(dsn):
    present = set(_rows(dsn, "SELECT indexname FROM pg_indexes WHERE schemaname = 'public'"))
    assert set(KEPT) <= present, sorted(set(KEPT) - present)


def test_the_rule_would_see_a_twin_and_the_rollback_puts_the_twins_back(dsn):
    r = _run_file(dsn, ROLLBACK)
    assert r.returncode == 0, r.stderr
    twins = _rows(dsn, TWINS)
    assert any("idx_journal_lines_entry" in t for t in twins), twins
    r = _run_file(dsn, MIGRATION)
    assert r.returncode == 0, r.stderr
    r = _run_file(dsn, MIGRATION)
    assert r.returncode == 0, "the migration runs twice: " + r.stderr
    assert _rows(dsn, TWINS) == []

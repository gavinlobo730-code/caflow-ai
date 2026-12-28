"""Migration 952 on a real database: which files are a client's, whose a change in the edit log is, and that nothing is left out of an export unsaid (POST-A-205).

WHAT ONLY POSTGRES CAN PROVE
    * the stored files of one client are named, never another client's or another firm's, and never an export made before;
    * a change that names no client is given to one where the log or the record says whose it is, and to nobody where nothing does;
    * the log comes back in the order it was written, page after page, with no row twice and none missed;
    * a signed-in session can call neither function; a job is of one of five kinds; the migration runs twice and its rollback leaves the table it found;
    * EVERY TABLE THAT NAMES A CLIENT OR A FIRM is copied by an export or is on the list below with the reason it is not. A table added later fails here until somebody
      says which.

Runs only when HARNESS_PG is set + psql on PATH; skips in the mock-mode job.
"""
from __future__ import annotations

import inspect
import json
import os
import re
import shutil
import subprocess
import uuid
from pathlib import Path

import pytest

from services import export_sections

API_ROOT = Path(__file__).resolve().parents[1]
MIGRATION = next(p for p in API_ROOT.glob("migrations/952_*.sql") if not p.name.endswith("_rollback.sql"))
ROLLBACK = next(API_ROOT.glob("migrations/952_*_rollback.sql"))
_ADMIN = os.environ.get("HARNESS_PG")
pytestmark = pytest.mark.skipif(not _ADMIN or shutil.which("psql") is None, reason="requires HARNESS_PG + psql")

FIRM, OTHER = "95200000-0000-0000-0000-000000000001", "95200000-0000-0000-0000-000000000002"
A, B, THEIRS = (f"95200000-0000-0000-0000-0000000000c{n}" for n in "123")
ENTRY, INVOICE = "95200000-0000-0000-0000-0000000000e1", "95200000-0000-0000-0000-0000000000f1"

_DERIVED = "worked out again from the records that are here"
_OURS = "the product's own working, not a record anybody kept"
_AI = "what the assistant was asked, said or counted: not the firm's books or records"
_LOG = "what the product kept of its own running, or of who signed in and looked"
_KEYS = "an invitation, a grant or a lock the product checks a person by"
#: Why a table that names a client or a firm is in no export. Never "not yet".
NOT_COPIED: dict[str, str] = {
    **dict.fromkeys(("account_period_balances", "client_period_metrics", "health_scores", "health_score_history", "health_dimension_scores", "health_alerts",
                     "nightly_exception_results", "reconciliation_runs", "reconciliation_findings", "pattern_anomalies", "auto_journal_suggestions", "ai_signals"), _DERIVED),
    **dict.fromkeys(("ai_actions", "ai_context_windows", "ai_conversations", "ai_evidence", "ai_feedback", "ai_firm_budgets", "ai_insights", "ai_memory_triggers", "ai_messages",
                     "ai_recommendations", "ai_summaries", "ai_trigger_registry", "ai_usage_events", "ai_usage_limits"), _AI),
    **dict.fromkeys(("activity_logs", "client_portal_sessions", "login_events", "login_sessions", "personal_data_access_log", "email_outbox",
                     "notifications", "scheduler_claims", "scheduler_runs", "idempotent_requests", "automation_executions", "workflow_executions", "workflow_failures",
                     "workflow_instances", "workflow_approvals", "workflow_schedules", "scheduled_report_runs",                      "customer_payment_events"), _LOG),
    **dict.fromkeys(("pending_invites", "permission_grants", "firm_lock_pins"), _KEYS),
    **dict.fromkeys(("tally_migration_jobs", "tally_migration_items", "bill_upload_items", "gstr2b_bulk_drops", "gstr2b_bulk_drop_files", "bank_statement_column_mappings",
                     "data_export_jobs", "client_firm_customer_links", "year_end_exports", "year_end_reports", "supplier_return_checks", "cross_client_matches"), _OURS),
    **dict.fromkeys(("client_reminder_settings", "reminder_settings", "user_notification_preferences", "data_rights_notices", "proposal_billing_terms"),
                    "a choice made on one screen and made again in another product, not a record of the work (one row, no history)"),
    **dict.fromkeys(("retainer_clients", "client_health_overrides", "tax_notices", "team_members", "workflows",
                    "lead_contacts", "lead_activities", "entity_addresses", "entity_documents"), "nothing in the product reads or writes it any more"),
    "audit_log": "the edit log, which is an export of its own (services/edit_log_export_service)",
}


#: On the list for production, where they stand from before the migrations could build a database; one built from the migrations has none of them.
_ONLY_IN_PRODUCTION = {"ai_memory_triggers", "pattern_anomalies", "year_end_reports"}


def _psql(dsn: str, sql: str, tuples: bool = False) -> subprocess.CompletedProcess:
    return subprocess.run(["psql", dsn, "-v", "ON_ERROR_STOP=1", "-X", "-q", *(["-tA"] if tuples else []), "-c", sql], capture_output=True, text=True)


def _run(dsn: str, path: Path) -> None:
    r = subprocess.run(["psql", dsn, "-v", "ON_ERROR_STOP=1", "-X", "-q", "-f", str(path)], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr


def _json(dsn: str, sql: str):
    r = _psql(dsn, sql, tuples=True)
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout)


SEED = f"""
SET session_replication_role = replica;
INSERT INTO firms (id, name, email) VALUES ('{FIRM}', 'F', 'f@t.in'), ('{OTHER}', 'G', 'g@t.in');
INSERT INTO clients (id, firm_id, client_name, entity_type) VALUES ('{A}', '{FIRM}', 'A', 'Proprietorship'), ('{B}', '{FIRM}', 'B', 'Proprietorship'),
       ('{THEIRS}', '{OTHER}', 'T', 'Proprietorship');
INSERT INTO journal_entries (id, firm_id, client_id, entry_date, narration, entry_type) VALUES ('{ENTRY}', '{FIRM}', '{B}', '2026-10-01', 'a', 'Journal');
INSERT INTO client_sales_invoices (id, firm_id, client_id, customer_id, invoice_no, invoice_date) VALUES ('{INVOICE}', '{FIRM}', '{A}', gen_random_uuid(), 'I1', '2026-10-01');
INSERT INTO storage.buckets (id, name) VALUES ('Documents', 'Documents'), ('firm-assets', 'firm-assets') ON CONFLICT (id) DO NOTHING;
INSERT INTO storage.objects (bucket_id, name) VALUES ('Documents', '{FIRM}/{A}/a.pdf'), ('Documents', '{FIRM}/{B}/b.pdf'), ('Documents', '{OTHER}/{THEIRS}/t.pdf'),
       ('Documents', 'shared_reports/{A}/r.pdf'), ('firm-assets', 'logos/{FIRM}/logo.png'), ('data-exports', '{FIRM}/{A}/old.zip');
DELETE FROM audit_log;
INSERT INTO audit_log (firm_id, entity_type, entity_id, action, old_data, new_data, metadata, created_at) VALUES
  ('{FIRM}', 'journal_line', 'l1', 'create', NULL, jsonb_build_object('journal_entry_id', '{ENTRY}'), '{{}}', '2026-10-01 01:00+00'),
  ('{FIRM}', 'sales_invoice', '{INVOICE}', 'send', NULL, '{{"status": "issued"}}', '{{}}', '2026-10-01 02:00+00'),
  ('{FIRM}', 'customer', 'gone', 'create', NULL, jsonb_build_object('client_id', '{A}'), '{{}}', '2026-10-01 03:00+00'),
  ('{FIRM}', 'customer', 'gone', 'delete_permanent', NULL, NULL, '{{}}', '2026-10-01 04:00+00'),
  ('{FIRM}', 'client', '{B}', 'update', NULL, '{{}}', '{{}}', '2026-10-01 05:00+00'),
  ('{FIRM}', 'firm', '{FIRM}', 'update', NULL, '{{}}', '{{}}', '2026-10-01 06:00+00'),
  ('{FIRM}', 'sales_invoice', 'not-an-id', 'send', NULL, '{{}}', '{{}}', '2026-10-01 07:00+00'),
  ('{OTHER}', 'client', '{THEIRS}', 'update', NULL, '{{}}', '{{}}', '2026-10-01 08:00+00');
SET session_replication_role = DEFAULT;
"""


@pytest.fixture(scope="module")
def dsn(pg_template):
    admin = _ADMIN.strip()
    name = f"e952_{uuid.uuid4().hex[:12]}"
    admin_dsn = f"{admin} dbname=postgres"
    if _psql(admin_dsn, f'CREATE DATABASE "{name}" TEMPLATE "{pg_template.name}";').returncode != 0:
        pytest.skip("could not create throwaway db")
    d = f"{admin} dbname={name}"
    try:
        seeded = _psql(d, SEED)
        assert seeded.returncode == 0, seeded.stderr
        yield d
    finally:
        _psql(admin_dsn, f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE);')


def _files(dsn, firm, client, *more):
    args = ", ".join([f"'{firm}'", f"'{client}'" if client else "NULL", *more])
    return [f["name"] for f in _json(dsn, f"SELECT public.firm_stored_files({args})")]


def test_a_clients_files_are_named_and_nobody_elses(dsn):
    assert _files(dsn, FIRM, A) == [f"{FIRM}/{A}/a.pdf", f"shared_reports/{A}/r.pdf"]
    assert _files(dsn, FIRM, None) == [f"logos/{FIRM}/logo.png"]
    assert _files(dsn, FIRM, THEIRS) == [] and _files(dsn, OTHER, A) == []


def test_the_files_come_in_pages(dsn):
    [first] = _json(dsn, f"SELECT public.firm_stored_files('{FIRM}', '{A}', NULL, 1)")
    assert _files(dsn, FIRM, A, f"'{first['key']}'", "1") == [f"shared_reports/{A}/r.pdf"]


def test_a_table_is_empty_for_a_client_only_when_no_row_is_theirs_or_the_firms_own(dsn):
    def empty(client):
        return set(_json(dsn, f"SELECT public.tables_empty_for_client('{FIRM}', '{client}')"))
    held = [r for r in _json(dsn, f"SELECT jsonb_agg(DISTINCT client_id) FROM journal_entries WHERE firm_id = '{FIRM}'") if r]
    for client in (A, B):
        assert ("journal_entries" in empty(client)) == (client not in held)
    before = empty(A)
    assert "customers" in before and "audit_log" not in before and "journal_lines" not in before
    # A row of the firm's own, with no client, is one a client's file may carry.
    after = _psql(dsn, f"BEGIN; SET LOCAL session_replication_role = replica; INSERT INTO chart_of_accounts (firm_id, account_name, account_code, account_type, account_subtype) "
                       f"VALUES ('{FIRM}', 'Cash', '1', 'Asset', 'Cash'); SELECT public.tables_empty_for_client('{FIRM}', '{A}'); ROLLBACK;", tuples=True)
    assert after.returncode == 0 and "chart_of_accounts" in before and '"chart_of_accounts"' not in after.stdout, after.stderr


def test_each_change_is_given_to_the_client_it_is_about_and_to_nobody_where_nothing_says(dsn):
    rows = _json(dsn, f"SELECT public.firm_edit_log('{FIRM}')")
    assert [(r["entity_type"], r["action"], r["client_id"]) for r in rows] == [
        ("journal_line", "create", B), ("sales_invoice", "send", A), ("customer", "create", A), ("customer", "delete_permanent", A), ("client", "update", B),
        ("firm", "update", None), ("sales_invoice", "send", None)]


def test_the_log_is_read_a_page_at_a_time_with_none_twice_and_none_missed(dsn):
    whole = [r["id"] for r in _json(dsn, f"SELECT public.firm_edit_log('{FIRM}')")]
    got, after = [], "NULL, NULL"
    while page := _json(dsn, f"SELECT public.firm_edit_log('{FIRM}', {after}, 2)"):
        got += [r["id"] for r in page]
        after = f"'{page[-1]['created_at']}', '{page[-1]['id']}'"
    assert got == whole and len(set(got)) == 7


@pytest.mark.parametrize("call", ["public.firm_stored_files(%s)", "public.firm_edit_log(%s)", f"public.tables_empty_for_client(%s, '{A}')"])
def test_a_signed_in_session_can_call_none_of_them(dsn, call):
    r = _psql(dsn, f"SET ROLE authenticated; SELECT {call % repr(FIRM)};")
    assert r.returncode != 0 and "permission denied for function" in r.stderr


def test_a_job_is_of_one_of_five_kinds_and_an_old_one_is_the_books(dsn):
    insert = f"INSERT INTO data_export_jobs (firm_id, status, readable_tiers%s) VALUES ('{FIRM}', 'failed', ARRAY['x']%s) RETURNING kind;"
    assert _psql(dsn, insert % ("", ""), tuples=True).stdout.strip() == "books"
    for kind in ("statements", "payroll", "documents", "edit_log"):
        assert _psql(dsn, insert % (", kind", f", '{kind}'"), tuples=True).stdout.strip() == kind
    refused = _psql(dsn, insert % (", kind", ", 'everything'"))
    assert refused.returncode != 0 and "data_export_jobs_kind_check" in refused.stderr


def test_every_table_that_names_a_client_or_a_firm_is_copied_or_says_why(dsn):
    source = inspect.getsource(export_sections)
    copied = set(re.findall(r'\.table\("(\w+)"\)', source))
    named = set(_json(dsn, """SELECT jsonb_agg(DISTINCT c.relname) FROM pg_class c JOIN pg_attribute a ON a.attrelid = c.oid AND a.attname IN ('client_id', 'firm_id')
                               AND NOT a.attisdropped WHERE c.relnamespace = 'public'::regnamespace AND c.relkind = 'r'"""))
    unsaid = named - copied - set(NOT_COPIED)
    assert not unsaid, f"copied by no export and not on NOT_COPIED with a reason: {sorted(unsaid)}"
    assert not copied & set(NOT_COPIED), f"copied, so not to be listed as left out: {sorted(copied & set(NOT_COPIED))}"
    gone = set(NOT_COPIED) - named - _ONLY_IN_PRODUCTION
    assert not gone, f"listed and not a table any more: {sorted(gone)}"


def test_every_copied_table_has_the_columns_its_read_asks_for_and_no_secret_leaves(dsn):
    columns = _json(dsn, """SELECT jsonb_object_agg(t, cols) FROM (SELECT table_name t, jsonb_agg(column_name) cols FROM information_schema.columns WHERE table_schema = 'public' GROUP BY 1) x""")
    for name in ("BOOKS", "PRACTICE", "FIRM", "PAYROLL"):
        for section in getattr(export_sections, name):
            for read in (*section.reads, *(c.read for c in section.children)):
                text = inspect.getsource(read)
                for table, asked in re.findall(r'\.table\("(\w+)"\)\.select\("\*"[^)]*\)((?:\.eq\("\w+", \w+\))*)', text):
                    assert "id" in columns[table], table
                    assert set(re.findall(r'\.eq\("(\w+)"', asked)) <= set(columns[table]), (table, asked)
                table = re.search(r'\.table\("(\w+)"\)', text).group(1)
                secret = {c for c in columns[table] if re.search(r"(^|_)(token|secret|password)(_hash)?$", c)}
                assert secret <= set(section.drop), (section.file, table, secret - set(section.drop))


def test_the_migration_runs_twice_and_its_rollback_leaves_the_table_it_found(dsn):
    _run(dsn, MIGRATION)
    _run(dsn, ROLLBACK)
    left = _json(dsn, "SELECT jsonb_agg(column_name) FROM information_schema.columns WHERE table_name = 'data_export_jobs'")
    assert "kind" not in left and "parts" not in left and "file_path" in left
    assert _json(dsn, "SELECT count(*) FROM pg_proc WHERE proname IN ('firm_edit_log', 'firm_stored_files', 'tables_empty_for_client')") == 0
    _run(dsn, MIGRATION)

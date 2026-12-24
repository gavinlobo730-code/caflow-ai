"""Migration 879 (POST-B-304): eight retired tables are dropped, and only while each is empty.

What is held, on real Postgres:
    * a database built from every migration has none of the eight, and nothing (a foreign key, a view, a function) names one;
    * the rollback brings all eight back, empty, in the shape production's snapshot records, with row security on and no signed-in
      privilege; and the migration drops them again;
    * ONE ROW in any of the eight stops the whole migration, and nothing is dropped: the premise the drop rests on is asked of the
      database itself and not only of a reading taken the day it was written.
And, without a database, that no code in the API or in the browser queries one of the names.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import uuid
from pathlib import Path

import pytest

from tests._tables_before_879 import DROPPED, put_the_dropped_tables_back

API_ROOT = Path(__file__).resolve().parents[1]
WEB_ROOT = API_ROOT.parent / "web"
MIGRATION = next(p for p in (API_ROOT / "migrations").glob("879_*.sql") if "rollback" not in p.name)
#: The eight as production held them, kept when the snapshot moved past the migration (24-12-2026).
HELD = API_ROOT / "tests" / "fixtures" / "tables_dropped_by_879.json"
_ADMIN = os.environ.get("HARNESS_PG")
_NEEDS_PG = pytest.mark.skipif(not _ADMIN or shutil.which("psql") is None, reason="requires HARNESS_PG + psql")
FIRM, CLIENT = "87900000-0000-0000-0000-0000000000f1", "87900000-0000-0000-0000-0000000000c1"


def _psql(dsn: str, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(["psql", dsn, "-v", "ON_ERROR_STOP=1", "-X", "-q", "-tA", *args], capture_output=True, text=True)


def _lines(dsn: str, sql: str) -> list[str]:
    r = _psql(dsn, "-c", sql)
    assert r.returncode == 0, r.stderr
    return [line for line in r.stdout.splitlines() if line.strip()]


def _present(dsn: str) -> set[str]:
    return set(_lines(dsn, f"SELECT t FROM unnest(ARRAY{list(DROPPED)}) AS t WHERE to_regclass('public.' || t) IS NOT NULL"))


@pytest.fixture()
def dsn(pg_template):
    name, admin = f"e879_{uuid.uuid4().hex[:12]}", f"{_ADMIN.strip()} dbname=postgres"
    if _psql(admin, "-c", f'CREATE DATABASE "{name}" TEMPLATE "{pg_template.name}"').returncode != 0:
        pytest.skip("could not create throwaway db")
    d = f"{_ADMIN.strip()} dbname={name}"
    try:
        _lines(d, f"INSERT INTO firms (id, name, email) VALUES ('{FIRM}', 'F', 'f@t.in'); "
                  f"INSERT INTO clients (id, firm_id, client_name, entity_type) VALUES ('{CLIENT}', '{FIRM}', 'C', 'Proprietorship')")
        yield d
    finally:
        _psql(admin, "-c", f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)')


@_NEEDS_PG
def test_a_migrated_database_holds_none_of_them_and_no_function_or_view_names_one(dsn):
    assert _present(dsn) == set()
    # `documents` and `reminders` are ordinary words, so a function is read for the name standing where a table stands.
    names = "|".join(DROPPED)
    # `supplier_reliability` reads a `documents` of its own, a WITH list and no table, so a name the function defines is not one.
    pattern = rf"(from|join|into|update|table|only)\s+(only\s+)?(public\.)?({names})\y"
    readers = _lines(dsn, "SELECT p.proname FROM pg_proc p WHERE p.pronamespace = 'public'::regnamespace AND p.prokind = 'f' "
                          rf"AND pg_get_functiondef(p.oid) ~* '{pattern}' AND NOT pg_get_functiondef(p.oid) ~* '({names})\s+as\s+\('")
    assert readers == [], readers
    assert _lines(dsn, f"SELECT viewname FROM pg_views WHERE schemaname = 'public' AND definition ~* '{pattern}'") == []


@_NEEDS_PG
def test_the_rollback_brings_them_back_empty_and_closed_and_the_migration_drops_them_again(dsn):
    put_the_dropped_tables_back(dsn)
    assert _present(dsn) == set(DROPPED)
    put_the_dropped_tables_back(dsn)                     # a second run changes nothing
    recorded = json.loads(HELD.read_text(encoding="utf-8"))
    for table in DROPPED:
        assert _lines(dsn, f"SELECT count(*) FROM {table}") == ["0"]
        assert _lines(dsn, f"SELECT relrowsecurity FROM pg_class WHERE oid = 'public.{table}'::regclass") == ["t"], table
        for role in ("anon", "authenticated"):
            for verb in ("SELECT", "INSERT", "UPDATE", "DELETE"):
                assert _lines(dsn, f"SELECT has_table_privilege('{role}', 'public.{table}', '{verb}')") == ["f"], (table, role, verb)
        have = {c.split("|")[0]: c.split("|")[1:] for c in _lines(
            dsn, "SELECT column_name, data_type, is_nullable FROM information_schema.columns "
                 f"WHERE table_schema = 'public' AND table_name = '{table}'")}
        assert have == {c: [d["type"], d["nullable"]] for c, d in recorded[table].items()}, table
    done = _psql(dsn, "-f", str(MIGRATION))
    assert done.returncode == 0, done.stderr
    assert _present(dsn) == set()


#: One valid row for each table; a row of the two that hang from `documents` needs its document, so `documents` holds one too then.
_DOCUMENT = (f"INSERT INTO documents (id, client_id, document_type, file_name, file_path) "
             f"VALUES ('{CLIENT}', '{CLIENT}', 'OTHER', 'a.pdf', '/a.pdf')")
ONE_ROW = {
    "sales_invoices": f"INSERT INTO sales_invoices (firm_id, client_id, invoice_no) VALUES ('{FIRM}', '{CLIENT}', 'S-1')",
    "client_health_scores": "INSERT INTO client_health_scores (client_id, firm_id, financial_year, overall_score, snapshot_period) "
                            f"VALUES ('{CLIENT}', '{FIRM}', '2025-26', 80, '2025-06')",
    "ledger_balances": "INSERT INTO chart_of_accounts (id, firm_id, account_code, account_name, account_type) "
                       f"VALUES ('{CLIENT}', '{FIRM}', '9999', 'A', 'Asset'); "
                       f"INSERT INTO ledger_balances (firm_id, client_id, account_id, as_of_date) VALUES ('{FIRM}', '{CLIENT}', '{CLIENT}', '2026-03-31')",
    "documents": _DOCUMENT,
    "document_extractions": f"{_DOCUMENT}; INSERT INTO document_extractions (document_id) VALUES ('{CLIENT}')",
    "document_risks": f"{_DOCUMENT}; INSERT INTO document_risks (document_id, client_id, severity, category, title, description) "
                      f"VALUES ('{CLIENT}', '{CLIENT}', 'low', 'OTHER', 't', 'd')",
    "demo_filings": f"INSERT INTO demo_filings (firm_id, compliance_type, demo_reference) VALUES ('{FIRM}', 'GSTR-3B', 'SIM-1')",
    "reminders": "INSERT INTO reminders (reminder_type, scheduled_for) VALUES ('email', '2026-11-01 10:00+00')",
}


@_NEEDS_PG
@pytest.mark.parametrize("table", DROPPED)
def test_one_row_in_any_of_them_stops_the_migration_and_nothing_is_dropped(dsn, table):
    put_the_dropped_tables_back(dsn)
    _lines(dsn, ONE_ROW[table])
    refused = _psql(dsn, "-f", str(MIGRATION))
    assert refused.returncode != 0 and "holds a row, so it is not dropped" in refused.stderr, refused.stderr
    assert _present(dsn) == set(DROPPED), "a refused migration dropped a table"


def test_no_code_queries_one_of_the_names():
    names = "|".join(DROPPED)
    query = re.compile(rf"""\.(?:table|from)\(\s*["'`](?:{names})["'`]""")
    hits = [str(p.relative_to(API_ROOT)) for top in ("core", "domain", "jobs", "middleware", "repositories", "routers", "scripts", "services")
            for p in (API_ROOT / top).rglob("*.py") if query.search(p.read_text(encoding="utf-8"))]
    hits += [str(p.relative_to(WEB_ROOT)) for top in ("app", "components", "lib") for p in (WEB_ROOT / top).rglob("*.ts*")
             if query.search(p.read_text(encoding="utf-8"))]
    assert hits == [], hits
    assert query.search('db.table("documents").select("*")') and not query.search('db.table("client_documents")'), "the pattern reads nothing"

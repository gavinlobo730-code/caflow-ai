"""Migration 859 on a database built from every migration (POST-A-059, POST-A-063, POST-A-061).

WHAT ONLY POSTGRES CAN PROVE
    * a bill's line, and a standing bill's, takes one of the four reasons or none, and only where it charges no GST;
    * `replace_gstr2b_reconciliation` keeps the nine figures the API sends, leaves them NULL for a caller that sends none, and still
      keeps each registration's month apart (794);
    * the function's body is 794's with the header's INSERT widened and nothing else changed;
    * the State turnover starts NULL and is never negative;
    * no signed-in session may run the unguarded function; the migration runs twice, and after its rollback it applies again.

Runs only when HARNESS_PG is set + psql on PATH; skips in the mock-mode job.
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

API_ROOT = Path(__file__).resolve().parents[1]
MIGRATIONS = API_ROOT / "migrations"
MIGRATION = next(p for p in MIGRATIONS.glob("859_*.sql") if not p.name.endswith("_rollback.sql"))
ROLLBACK = next(MIGRATIONS.glob("859_*_rollback.sql"))
_ADMIN = os.environ.get("HARNESS_PG")
needs_pg = pytest.mark.skipif(not _ADMIN or shutil.which("psql") is None, reason="requires HARNESS_PG + psql")

FIRM, CLIENT, PERIOD = "85900000-0000-0000-0000-000000000001", "85900000-1111-0000-0000-000000000001", "062026"
VENDOR, BILL, TEMPLATE = "85900000-2222-0000-0000-000000000001", "85900000-3333-0000-0000-000000000001", "85900000-4444-0000-0000-000000000001"
MAIN, KA = "27AAPFU0939F1ZV", "29AAPFU0939F1ZR"
TOTALS = {"credit_igst_paise": 500, "credit_cgst_paise": 40, "credit_sgst_paise": 41, "credit_cess_paise": 3, "credit_note_igst_paise": 7,
          "credit_note_cgst_paise": 1, "credit_note_sgst_paise": 2, "credit_note_cess_paise": 0, "credit_documents_left_out": 4}


def _psql(dsn: str, sql: str, tuples: bool = False) -> subprocess.CompletedProcess:
    args = ["psql", dsn, "-v", "ON_ERROR_STOP=1", "-X", "-q"] + (["-tA"] if tuples else [])
    return subprocess.run(args + ["-c", sql], capture_output=True, text=True)


def _val(dsn: str, sql: str) -> str:
    r = _psql(dsn, sql, tuples=True)
    assert r.returncode == 0, r.stderr
    return r.stdout.strip()


def _run(dsn: str, path: Path) -> None:
    r = subprocess.run(["psql", dsn, "-v", "ON_ERROR_STOP=1", "-X", "-q", "-f", str(path)], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr


def _function(path: Path) -> str:
    text = path.read_text()
    start = text.index("CREATE OR REPLACE FUNCTION public.replace_gstr2b_reconciliation__unguarded(")
    return text[start:text.index("$$;", start) + 3]


def test_the_function_is_the_last_definition_with_nine_columns_added_and_nothing_taken_out():
    """Found by NUMBER, never by name: a later migration that restates it makes this fail and be pointed at the new one."""
    defining = sorted(p for p in MIGRATIONS.glob("*.sql") if not p.name.endswith("_rollback.sql")
                      and "FUNCTION public.replace_gstr2b_reconciliation__unguarded(" in p.read_text())
    assert defining[-1] == MIGRATION and defining[-2].name.startswith("794_")
    was, now = _function(defining[-2]), _function(MIGRATION)
    assert _function(ROLLBACK) == was
    added = [l for l in now.splitlines() if l not in was.splitlines()]
    dropped = [l.strip() for l in was.splitlines() if l not in now.splitlines()]
    assert dropped == ["parsed_ok, problems, reconciled_at, updated_at)", "now(), now());"]
    assert sum(len(re.findall(r"p_header->>'credit_\w+'", l)) for l in added) == 9


@pytest.fixture()
def dsn(pg_template):
    admin = _ADMIN.strip()
    name = f"e859_{uuid.uuid4().hex[:12]}"
    admin_dsn = f"{admin} dbname=postgres"
    if _psql(admin_dsn, f'CREATE DATABASE "{name}" TEMPLATE "{pg_template.name}";').returncode != 0:
        pytest.skip("could not create throwaway db")
    d = f"{admin} dbname={name}"
    try:
        assert MIGRATION.name not in pg_template.failed, "migration 859 did not apply, so everything below would pass vacuously"
        r = _psql(d, f"""
            INSERT INTO firms (id, name, email) VALUES ('{FIRM}', 'F', 'f@t.in');
            INSERT INTO clients (id, firm_id, client_name, entity_type, pan, gstin)
                 VALUES ('{CLIENT}', '{FIRM}', 'C', 'Private Limited', 'AAPFU0939F', '{MAIN}');
            INSERT INTO client_gst_registrations (firm_id, client_id, gstin, state_code) VALUES ('{FIRM}', '{CLIENT}', '{KA}', '29');
            INSERT INTO vendors (id, firm_id, client_id, name) VALUES ('{VENDOR}', '{FIRM}', '{CLIENT}', 'V');
            INSERT INTO purchase_bills (id, firm_id, client_id, vendor_id, bill_date, status)
                 VALUES ('{BILL}', '{FIRM}', '{CLIENT}', '{VENDOR}', '2026-06-10', 'draft');
            INSERT INTO recurring_purchase_bill_templates (id, firm_id, client_id, vendor_id, title, frequency, start_date, next_run_date)
                 VALUES ('{TEMPLATE}', '{FIRM}', '{CLIENT}', '{VENDOR}', 'Rent', 'monthly', '2026-06-01', '2026-07-01');""")
        assert r.returncode == 0, r.stderr
        yield d
    finally:
        _psql(admin_dsn, f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE);')


_LINES = (("purchase_bill_lines", "bill_id", BILL), ("recurring_purchase_bill_template_lines", "template_id", TEMPLATE))


@needs_pg
@pytest.mark.parametrize("table, fk, parent", _LINES)
def test_a_line_takes_one_of_the_four_reasons_and_only_at_nil(dsn, table, fk, parent):
    def insert(kind, rate):
        return _psql(dsn, f"INSERT INTO {table} ({fk}, description, quantity, rate_paise, gst_rate_bps, untaxed_kind) "
                          f"VALUES ('{parent}', 'x', 1, 100, {rate}, {kind});")
    for kind in ("NULL", "'composition'", "'exempt'", "'nil_rated'", "'non_gst'"):
        ok = insert(kind, 0)
        assert ok.returncode == 0, ok.stderr
    assert insert("NULL", 1800).returncode == 0
    for kind, rate in (("'exempt'", 1800), ("'free'", 0), ("''", 0)):
        refused = insert(kind, rate)
        assert refused.returncode != 0 and "untaxed_kind_check" in refused.stderr


def _replace(dsn: str, gstin: str, extra: dict) -> None:
    header = {"gstin": gstin, "file_return_period": PERIOD, "generated_on": "14-07-2026", "sections_seen": ["b2b"], "document_count": 0,
              "book_bill_count": 0, "parsed_ok": True, "problems": [], **extra}
    r = _psql(dsn, f"SELECT public.replace_gstr2b_reconciliation('{FIRM}'::uuid, '{CLIENT}'::uuid, '{PERIOD}', '[]'::jsonb, "
                   f"$h${json.dumps(header)}$h$::jsonb);")
    assert r.returncode == 0, r.stderr


def _kept(dsn: str, gstin: str) -> str:
    return _val(dsn, f"SELECT {', '.join(TOTALS)} FROM gstr2b_reconciliations WHERE client_id = '{CLIENT}' AND gstin = '{gstin}'")


@needs_pg
def test_the_month_keeps_its_totals_per_registration_and_an_older_caller_leaves_them_unknown(dsn):
    _replace(dsn, MAIN, TOTALS)
    _replace(dsn, KA, {})
    assert _kept(dsn, MAIN) == "|".join(str(v) for v in TOTALS.values())
    assert _kept(dsn, KA) == "|" * (len(TOTALS) - 1), "not sent is NULL, never nil"
    _replace(dsn, MAIN, {**TOTALS, "credit_igst_paise": 0})
    assert _kept(dsn, MAIN).startswith("0|") and _val(dsn, "SELECT count(*) FROM gstr2b_reconciliations") == "2"


@needs_pg
def test_the_state_turnover_starts_unknown_and_is_never_negative(dsn):
    made = _psql(dsn, f"INSERT INTO gstr9c_reconciliations (firm_id, client_id, gstin, financial_year) VALUES ('{FIRM}', '{CLIENT}', '{MAIN}', '2025-26');")
    assert made.returncode == 0, made.stderr
    assert _val(dsn, "SELECT turnover_in_state_paise IS NULL FROM gstr9c_reconciliations") == "t"
    assert _psql(dsn, "UPDATE gstr9c_reconciliations SET turnover_in_state_paise = 0").returncode == 0
    assert _psql(dsn, "UPDATE gstr9c_reconciliations SET turnover_in_state_paise = -1").returncode != 0


@needs_pg
def test_only_the_server_may_run_it_and_the_migration_can_be_run_undone_and_run_again(dsn):
    signature = "public.replace_gstr2b_reconciliation__unguarded(uuid, uuid, text, jsonb, jsonb)"
    may = f"SELECT has_function_privilege('authenticated', '{signature}', 'EXECUTE')::text || has_function_privilege('anon', '{signature}', 'EXECUTE')::text"
    assert _val(dsn, may) == "falsefalse"
    _run(dsn, MIGRATION)
    _replace(dsn, MAIN, TOTALS)
    _run(dsn, ROLLBACK)
    assert _val(dsn, "SELECT count(*) FROM information_schema.columns WHERE column_name = 'untaxed_kind' OR column_name LIKE 'credit\\_note\\_%\\_paise' "
                     "AND table_name = 'gstr2b_reconciliations' OR column_name = 'turnover_in_state_paise'") == "0"
    _replace(dsn, MAIN, TOTALS)
    assert _val(dsn, may) == "falsefalse"
    _run(dsn, MIGRATION)
    _replace(dsn, MAIN, TOTALS)
    assert _kept(dsn, MAIN) == "|".join(str(v) for v in TOTALS.values())

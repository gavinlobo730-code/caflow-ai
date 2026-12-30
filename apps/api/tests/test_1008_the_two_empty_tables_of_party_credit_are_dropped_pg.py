"""Migration 1008 (POST-A-972): the two tables of the old store of party credit are dropped, and only while each is empty.

What is held, on real Postgres:
    * a database built from every migration has neither, and no function or view names one;
    * the rollback brings both back, empty, in the shape production's snapshot records, with row security on, read by the signed-in role and written by
      the service role alone, and the migration drops them again;
    * ONE ROW in either stops the whole migration and nothing is changed: the premise the drop rests on is asked of the database itself;
    * `trade_payables_by_supplier_class` is migration 1007's, less the one read of the ledger table.
And, without a database, that no code in the API or in the browser queries either name.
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

from tests._tables_before_879 import put_the_party_credit_tables_back

API_ROOT = Path(__file__).resolve().parents[1]
WEB_ROOT = API_ROOT.parent / "web"
MIGRATION = next(p for p in (API_ROOT / "migrations").glob("1008_*.sql") if "rollback" not in p.name)
BEFORE = next(p for p in (API_ROOT / "migrations").glob("1007_*.sql") if "rollback" not in p.name)
#: The two as production held them, kept for the day the snapshot moves past the migration.
HELD = API_ROOT / "tests" / "fixtures" / "tables_dropped_by_1008.json"
DROPPED = ("party_credit_balances", "party_credit_ledger")
_ADMIN = os.environ.get("HARNESS_PG")
_NEEDS_PG = pytest.mark.skipif(not _ADMIN or shutil.which("psql") is None, reason="requires HARNESS_PG + psql")
FIRM, CLIENT, PARTY = "10080000-0000-0000-0000-0000000000f1", "10080000-0000-0000-0000-0000000000c1", "10080000-0000-0000-0000-0000000000a1"
ONE_ROW = {
    "party_credit_balances": f"INSERT INTO party_credit_balances (firm_id, client_id, party_type, party_id, balance_paise) VALUES ('{FIRM}', '{CLIENT}', 'customer', '{PARTY}', 0)",
    "party_credit_ledger": f"INSERT INTO party_credit_ledger (firm_id, client_id, party_type, party_id, amount_paise, kind) VALUES ('{FIRM}', '{CLIENT}', 'customer', '{PARTY}', 1, 'grant')",
}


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
    name, admin = f"e1008_{uuid.uuid4().hex[:12]}", f"{_ADMIN.strip()} dbname=postgres"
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
def test_a_migrated_database_holds_neither_and_no_function_or_view_names_one(dsn):
    assert _present(dsn) == set()
    names = "|".join(DROPPED)
    assert _lines(dsn, "SELECT p.proname FROM pg_proc p WHERE p.pronamespace = 'public'::regnamespace AND p.prokind = 'f' "
                       rf"AND pg_get_functiondef(p.oid) ~* '\y({names})\y'") == []
    assert _lines(dsn, rf"SELECT viewname FROM pg_views WHERE schemaname = 'public' AND definition ~* '\y({names})\y'") == []


@_NEEDS_PG
def test_the_rollback_brings_both_back_as_production_held_them_and_the_migration_drops_them_again(dsn):
    put_the_party_credit_tables_back(dsn)
    held = json.loads(HELD.read_text(encoding="utf-8"))
    for table in DROPPED:
        columns = dict(line.split("|", 1) for line in _lines(dsn, f"""
            SELECT column_name || '|' || data_type FROM information_schema.columns WHERE table_schema = 'public' AND table_name = '{table}'"""))
        assert columns == held[table], table
        assert _lines(dsn, f"SELECT relrowsecurity, (SELECT count(*) FROM public.{table}) FROM pg_class WHERE oid = 'public.{table}'::regclass") == ["t|0"]
        may = _lines(dsn, "SELECT r || ':' || p FROM unnest(ARRAY['anon','authenticated','service_role']) r, "
                          f"unnest(ARRAY['SELECT','INSERT','UPDATE','DELETE']) p WHERE has_table_privilege(r, 'public.{table}', p) ORDER BY 1")
        assert may == ["authenticated:SELECT", "service_role:DELETE", "service_role:INSERT", "service_role:SELECT", "service_role:UPDATE"], table
    assert _psql(dsn, "-f", str(MIGRATION)).returncode == 0
    assert _present(dsn) == set()


@_NEEDS_PG
@pytest.mark.parametrize("table", DROPPED)
def test_one_row_in_either_stops_the_migration_and_nothing_is_changed(dsn, table):
    put_the_party_credit_tables_back(dsn)
    _lines(dsn, ONE_ROW[table])
    refused = _psql(dsn, "-f", str(MIGRATION))
    assert refused.returncode != 0 and f"public.{table} holds a row, so it is not dropped" in refused.stderr
    assert _present(dsn) == set(DROPPED)
    assert "party_credit_ledger" in "\n".join(_lines(dsn, "SELECT pg_get_functiondef('public.trade_payables_by_supplier_class'::regproc)"))


def _body(path: Path) -> list[str]:
    text = path.read_text(encoding="utf-8")
    start = text.index("CREATE OR REPLACE FUNCTION public.trade_payables_by_supplier_class")
    inner = text[text.index("WITH days AS", start):]
    inner = inner[:re.search(r"\n\$\w*\$;", inner).start()]
    return [re.sub(r"\s+", " ", line).strip() for line in inner.splitlines() if line.strip()]


def test_what_suppliers_were_owed_is_the_earlier_function_less_the_one_read():
    before, after = _body(BEFORE), _body(MIGRATION)
    i = next(n for n, line in enumerate(before) if line.startswith("SELECT l.applied_to_id"))
    read = before[i:i + 5]
    assert read[1] == "FROM public.party_credit_ledger l" and read[4] == "UNION ALL", read
    assert before[:i] + before[i + 5:] == after


def test_nothing_in_the_api_or_the_browser_queries_either_name():
    pattern = re.compile(r"""\.(?:table|from_|from)\(\s*["'`](?:%s)["'`]""" % "|".join(DROPPED))
    hits = [str(p.relative_to(API_ROOT.parent)) for root, kinds in ((API_ROOT, {".py"}), (WEB_ROOT, {".ts", ".tsx"})) for p in root.rglob("*")
            if p.suffix in kinds and not {"node_modules", ".next", "tests", "out"} & set(p.parts) and pattern.search(p.read_text(encoding="utf-8", errors="ignore"))]
    assert hits == []

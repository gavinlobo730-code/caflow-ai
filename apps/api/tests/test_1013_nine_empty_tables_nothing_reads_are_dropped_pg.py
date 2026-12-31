"""Migration 1013 (POST-A-978): nine empty tables nothing reads or writes are dropped, and only while each is empty.

What is held, on real Postgres:
    * a database built from every migration has none of the nine, and no function or view names one;
    * the rollback brings all nine back, empty, in the shape production's snapshot records, with row security on, read by nobody signed in and written by
      the service role alone, and the migration drops them again;
    * ONE ROW in any of the nine stops the whole migration and nothing is changed;
    * `accounts_named_elsewhere` is migration 995's, less the one question about `account_group_mappings`.
And, without a database, that no code in the API or in the browser queries any of the names, and that no file of a firm's export is made from one.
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

from services import export_sections
from tests._tables_before_879 import put_the_nine_empty_tables_back

API_ROOT = Path(__file__).resolve().parents[1]
WEB_ROOT = API_ROOT.parent / "web"
MIGRATION = next(p for p in (API_ROOT / "migrations").glob("1013_*.sql") if "rollback" not in p.name)
BEFORE = next(p for p in (API_ROOT / "migrations").glob("995_*.sql") if "rollback" not in p.name)
#: The nine as production held them, kept for the day the snapshot moves past the migration.
HELD = API_ROOT / "tests" / "fixtures" / "tables_dropped_by_1013.json"
DROPPED = ("account_group_mappings", "assignment_rules", "automation_executions", "automation_rules", "escalation_rules", "gst_portal_snapshots",
           "gst_sync_jobs", "reminder_settings", "task_escalations")
_ADMIN = os.environ.get("HARNESS_PG")
_NEEDS_PG = pytest.mark.skipif(not _ADMIN or shutil.which("psql") is None, reason="requires HARNESS_PG + psql")


def _psql(dsn: str, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(["psql", dsn, "-v", "ON_ERROR_STOP=1", "-X", "-q", "-tA", *args], capture_output=True, text=True)


def _lines(dsn: str, sql: str) -> list[str]:
    r = _psql(dsn, "-c", sql)
    assert r.returncode == 0, r.stderr
    return [line for line in r.stdout.splitlines() if line.strip()]


def _present(dsn: str) -> set[str]:
    return set(_lines(dsn, f"SELECT t FROM unnest(ARRAY{list(DROPPED)}) AS t WHERE to_regclass('public.' || t) IS NOT NULL"))


def _function(dsn: str) -> str:
    return "\n".join(_lines(dsn, "SELECT pg_get_functiondef('public.accounts_named_elsewhere'::regproc)"))


@pytest.fixture()
def dsn(pg_template):
    name, admin = f"n1013_{uuid.uuid4().hex[:12]}", f"{_ADMIN.strip()} dbname=postgres"
    if _psql(admin, "-c", f'CREATE DATABASE "{name}" TEMPLATE "{pg_template.name}"').returncode != 0:
        pytest.skip("could not create throwaway db")
    try:
        yield f"{_ADMIN.strip()} dbname={name}"
    finally:
        _psql(admin, "-c", f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)')


@_NEEDS_PG
def test_a_migrated_database_holds_none_of_them_and_no_function_or_view_names_one(dsn):
    assert _present(dsn) == set()
    names = "|".join(DROPPED)
    assert _lines(dsn, "SELECT p.proname FROM pg_proc p WHERE p.pronamespace = 'public'::regnamespace AND p.prokind = 'f' "
                       rf"AND pg_get_functiondef(p.oid) ~* '\y({names})\y'") == []
    assert _lines(dsn, rf"SELECT viewname FROM pg_views WHERE schemaname = 'public' AND definition ~* '\y({names})\y'") == []


@_NEEDS_PG
def test_the_rollback_brings_the_nine_back_as_production_held_them_and_the_migration_drops_them_again(dsn):
    put_the_nine_empty_tables_back(dsn)
    held = json.loads(HELD.read_text(encoding="utf-8"))
    assert set(held) == set(DROPPED)
    for table in DROPPED:
        columns = dict(line.split("|", 1) for line in _lines(dsn, f"""
            SELECT column_name || '|' || data_type FROM information_schema.columns WHERE table_schema = 'public' AND table_name = '{table}'"""))
        assert columns == held[table], table
        assert _lines(dsn, f"SELECT relrowsecurity, (SELECT count(*) FROM public.{table}) FROM pg_class WHERE oid = 'public.{table}'::regclass") == ["t|0"]
        may = _lines(dsn, "SELECT r || ':' || p FROM unnest(ARRAY['anon','authenticated','service_role']) r, "
                          f"unnest(ARRAY['SELECT','INSERT','UPDATE','DELETE']) p WHERE has_table_privilege(r, 'public.{table}', p) ORDER BY 1")
        assert may == ["service_role:DELETE", "service_role:INSERT", "service_role:SELECT", "service_role:UPDATE"], table
    assert "account_group_mappings" in _function(dsn)
    assert _psql(dsn, "-f", str(MIGRATION)).returncode == 0
    assert _present(dsn) == set() and "account_group_mappings" not in _function(dsn)


@_NEEDS_PG
def test_one_row_in_any_of_them_stops_the_migration_and_nothing_is_changed(dsn):
    put_the_nine_empty_tables_back(dsn)
    for table in DROPPED:
        # What a row says does not matter here, only that there is one: the rules of its columns, its keys and its triggers are set aside for it.
        _lines(dsn, f"""
            SET session_replication_role = replica;
            DO $$ DECLARE c record; BEGIN
                FOR c IN SELECT conname FROM pg_constraint WHERE conrelid = 'public.{table}'::regclass AND contype = 'c' LOOP
                    EXECUTE format('ALTER TABLE public.{table} DROP CONSTRAINT %I', c.conname); END LOOP;
                FOR c IN SELECT attname FROM pg_attribute WHERE attrelid = 'public.{table}'::regclass AND attnum > 0 AND attnotnull AND attname <> 'id' LOOP
                    BEGIN EXECUTE format('ALTER TABLE public.{table} ALTER COLUMN %I DROP NOT NULL', c.attname);
                    EXCEPTION WHEN invalid_table_definition THEN NULL; END; END LOOP; END $$;""")
        keyed = _lines(dsn, "SELECT a.attname FROM pg_index i JOIN pg_attribute a ON a.attrelid = i.indrelid AND a.attnum = ANY (i.indkey) "
                            f"WHERE i.indrelid = 'public.{table}'::regclass AND i.indisprimary")
        assert len(keyed) == 1, table
        _lines(dsn, f"SET session_replication_role = replica; INSERT INTO public.{table} ({keyed[0]}) VALUES (gen_random_uuid());")
        refused = _psql(dsn, "-f", str(MIGRATION))
        assert refused.returncode != 0 and f"public.{table} holds a row, so it is not dropped" in refused.stderr, (table, refused.stderr)
        assert _present(dsn) == set(DROPPED) and "account_group_mappings" in _function(dsn)
        _lines(dsn, f"SET session_replication_role = replica; DELETE FROM public.{table};")


def _body(path: Path) -> list[str]:
    text = path.read_text(encoding="utf-8")
    start = text.index("CREATE OR REPLACE FUNCTION public.accounts_named_elsewhere")
    return [re.sub(r"\s+", " ", line).strip() for line in text[start:text.index("\n$$;", start)].splitlines() if line.strip()]


def test_what_names_an_account_is_the_earlier_function_less_the_one_question():
    before, after = _body(BEFORE), _body(MIGRATION)
    gone = "UNION ALL SELECT a.id, 'year_end' FROM a JOIN public.account_group_mappings x ON x.account_id = a.id"
    assert before.count(gone) == 1
    assert [line for line in before if line != gone] == after


def test_nothing_in_the_api_or_the_browser_queries_any_of_the_names():
    pattern = re.compile(r"""\.(?:table|from_|from)\(\s*["'`](?:%s)["'`]""" % "|".join(DROPPED))
    hits = [str(p.relative_to(API_ROOT.parent)) for root, kinds in ((API_ROOT, {".py"}), (WEB_ROOT, {".ts", ".tsx"})) for p in root.rglob("*")
            if p.suffix in kinds and not {"node_modules", ".next", "tests", "out"} & set(p.parts) and pattern.search(p.read_text(encoding="utf-8", errors="ignore"))]
    assert hits == []


def test_no_file_of_an_export_is_made_from_one_and_none_is_named_as_left_out():
    source = Path(export_sections.__file__).read_text(encoding="utf-8")
    assert [t for t in DROPPED if re.search(rf"\b{t}\b", source)] == []

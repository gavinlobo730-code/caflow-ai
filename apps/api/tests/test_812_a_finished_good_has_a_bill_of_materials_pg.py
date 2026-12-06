"""Migration 812: a finished good has a bill of materials (POST-B-217, the first slice of manufacturing).

THE RULES UNDER TEST, against a database built from every migration
    * `save_bill_of_materials` makes a recipe and its components in the order given, and an edit replaces the components and keeps
      what the recipe makes; it refuses an archived recipe, another client's, and a change of the item, and a save that fails on
      one component leaves nothing behind;
    * every item a recipe names is its own client's goods (the trigger), a component is never the item the recipe makes, and a
      component row's client is its recipe's (the composite key);
    * one live recipe of a name per item, without regard to case or spacing, and an archived one frees its name;
    * quantities are positive; an item a recipe names cannot be deleted from under it;
    * the signed-in and anonymous roles hold no privilege on either table and cannot run the save; the service role holds its
      four and the save; every client-table policy is on both tables, and so is the change-log trigger;
    * the three comments migrations 394, 398 and 408 wrote are restated with the paragraphs AS 2 gives (POST-A-640);
    * the migration runs twice, and its rollback is refused while a recipe exists and puts the comments back when it runs.

Runs only when HARNESS_PG is set + psql on PATH; skips in the mock-mode job.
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
_STEM = "812_a_finished_good_has_a_bill_of_materials"
MIGRATION = API_ROOT / "migrations" / f"{_STEM}.sql"
ROLLBACK = API_ROOT / "migrations" / f"{_STEM}_rollback.sql"
_ADMIN = os.environ.get("HARNESS_PG")

pytestmark = pytest.mark.skipif(not _ADMIN or shutil.which("psql") is None, reason="requires HARNESS_PG + psql")

FIRM, OTHER_FIRM = "81200000-0000-0000-0000-000000000001", "81200000-0000-0000-0000-000000000002"
CLIENT, SIBLING = "81200000-1111-0000-0000-000000000001", "81200000-1111-0000-0000-000000000002"
ME = "81200000-2222-0000-0000-000000000001"
TABLE_, TOP, LEG, GLUE = (f"81200000-3333-0000-0000-00000000000{n}" for n in (1, 2, 3, 4))
LABOUR, THEIR_LEG = "81200000-3333-0000-0000-000000000005", "81200000-3333-0000-0000-000000000006"
TABLES = ("bills_of_materials", "bill_of_materials_components")
SAVE = "public.save_bill_of_materials(uuid, uuid, uuid, uuid, text, numeric, text, jsonb, uuid)"


def _psql(dsn: str, sql: str, tuples: bool = False) -> subprocess.CompletedProcess:
    args = ["psql", dsn, "-v", "ON_ERROR_STOP=1", "-X", "-q"] + (["-tA"] if tuples else [])
    return subprocess.run(args + ["-c", sql], capture_output=True, text=True)


def _ok(dsn: str, sql: str) -> None:
    r = _psql(dsn, sql)
    assert r.returncode == 0, r.stderr


def _val(dsn: str, sql: str) -> str:
    r = _psql(dsn, sql, tuples=True)
    assert r.returncode == 0, r.stderr
    return r.stdout.strip()


def _run_file(dsn: str, path: Path) -> subprocess.CompletedProcess:
    return subprocess.run(["psql", dsn, "-v", "ON_ERROR_STOP=1", "-X", "-q", "-f", str(path)], capture_output=True, text=True)


@pytest.fixture()
def dsn(pg_template):
    admin = _ADMIN.strip()
    name = f"e812_{uuid.uuid4().hex[:12]}"
    admin_dsn = f"{admin} dbname=postgres"
    if _psql(admin_dsn, f'CREATE DATABASE "{name}" TEMPLATE "{pg_template.name}";').returncode != 0:
        pytest.skip("could not create throwaway db")
    d = f"{admin} dbname={name}"
    try:
        assert f"{_STEM}.sql" not in pg_template.failed, "migration 812 did not apply, so everything below would pass vacuously"
        _ok(d, f"""
            INSERT INTO firms (id, name, email) VALUES ('{FIRM}', 'F', 'f@m812.in'), ('{OTHER_FIRM}', 'G', 'g@m812.in');
            INSERT INTO clients (id, firm_id, client_name, entity_type) VALUES ('{CLIENT}', '{FIRM}', 'C', 'Private Limited'),
                                                                               ('{SIBLING}', '{FIRM}', 'S', 'Private Limited');
            INSERT INTO users (id, firm_id, email, full_name, role) VALUES ('{ME}', '{FIRM}', 'me@m812.in', 'Me', 'Partner');
            INSERT INTO service_catalogue (id, firm_id, client_id, name, kind, unit) VALUES
                ('{TABLE_}', '{FIRM}', '{CLIENT}', 'Dining table', 'good', 'NOS'),
                ('{TOP}', '{FIRM}', '{CLIENT}', 'Table top', 'good', 'NOS'),
                ('{LEG}', '{FIRM}', '{CLIENT}', 'Table leg', 'good', 'NOS'),
                ('{GLUE}', '{FIRM}', '{CLIENT}', 'Wood glue', 'good', 'LTR'),
                ('{LABOUR}', '{FIRM}', '{CLIENT}', 'Polishing labour', 'service', 'HRS'),
                ('{THEIR_LEG}', '{FIRM}', '{SIBLING}', 'Sibling leg', 'good', 'NOS');
        """)
        yield d
    finally:
        _psql(admin_dsn, f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE);')


def _components(*pairs) -> str:
    return json.dumps([{"component_item_id": i, "quantity": q} for i, q in pairs]).replace("'", "''")


def _save(dsn: str, *, recipe="NULL", item=TABLE_, name="Standard", qty="1", parts=((TOP, "1"), (LEG, "4"))):
    rid = recipe if recipe == "NULL" else f"'{recipe}'"
    return _psql(dsn, f"SELECT public.save_bill_of_materials('{FIRM}', '{CLIENT}', {rid}, '{item}', '{name}', {qty}, NULL, "
                      f"'{_components(*parts)}'::jsonb, '{ME}')", tuples=True)


def _saved(dsn: str, **kw) -> str:
    r = _save(dsn, **kw)
    assert r.returncode == 0, r.stderr
    return r.stdout.strip()


def _lines(dsn: str, recipe: str) -> str:
    return _val(dsn, f"SELECT string_agg(line_no || ':' || component_item_id || ':' || quantity, ',' ORDER BY line_no) "
                     f"FROM bill_of_materials_components WHERE bill_of_materials_id = '{recipe}'")


def test_a_recipe_is_saved_with_its_components_in_order_and_an_edit_replaces_them(dsn):
    rid = _saved(dsn, parts=((TOP, "1"), (LEG, "4"), (GLUE, "0.25")))
    assert _lines(dsn, rid) == f"1:{TOP}:1.000,2:{LEG}:4.000,3:{GLUE}:0.250"
    assert _val(dsn, f"SELECT created_by || ',' || updated_by FROM bills_of_materials WHERE id = '{rid}'") == f"{ME},{ME}"
    assert _saved(dsn, recipe=rid, name="Standard v2", qty="2", parts=((LEG, "8"),)) == rid
    assert _lines(dsn, rid) == f"1:{LEG}:8.000"
    assert _val(dsn, f"SELECT name || '|' || output_quantity FROM bills_of_materials WHERE id = '{rid}'") == "Standard v2|2.000"


def test_the_save_refuses_an_archived_recipe_another_clients_and_a_change_of_item(dsn):
    rid = _saved(dsn)
    changed = _save(dsn, recipe=rid, item=TOP, parts=((LEG, "1"),))
    assert changed.returncode != 0 and "recipe_makes_another_item" in changed.stderr
    theirs = _psql(dsn, f"SELECT public.save_bill_of_materials('{FIRM}', '{SIBLING}', '{rid}', '{TABLE_}', 'X', 1, NULL, "
                        f"'{_components((TOP, '1'))}'::jsonb, '{ME}')")
    assert theirs.returncode != 0 and "recipe_not_found" in theirs.stderr
    _ok(dsn, f"UPDATE bills_of_materials SET archived_at = now(), archived_by = '{ME}' WHERE id = '{rid}'")
    archived = _save(dsn, recipe=rid)
    assert archived.returncode != 0 and "recipe_not_found" in archived.stderr
    empty = _save(dsn, parts=())
    assert empty.returncode != 0 and "recipe_needs_a_component" in empty.stderr


def test_a_save_that_fails_on_one_component_leaves_nothing_behind(dsn):
    bad = _save(dsn, parts=((TOP, "1"), (THEIR_LEG, "4")))
    assert bad.returncode != 0 and "own client" in bad.stderr
    assert _val(dsn, "SELECT count(*) FROM bills_of_materials") == "0"
    rid = _saved(dsn)
    again = _save(dsn, recipe=rid, parts=((LEG, "2"), (LABOUR, "1")))
    assert again.returncode != 0
    assert _lines(dsn, rid) == f"1:{TOP}:1.000,2:{LEG}:4.000", "a failed edit keeps the components it had"


@pytest.mark.parametrize("item", [THEIR_LEG, LABOUR, "81200000-9999-0000-0000-000000000000"])
def test_a_recipe_names_only_its_own_clients_goods(dsn, item):
    r = _save(dsn, item=item, parts=((TOP, "1"),))
    assert r.returncode != 0 and "goods in its own client" in r.stderr
    r = _save(dsn, parts=((item, "1"),))
    assert r.returncode != 0 and ("goods in its own client" in r.stderr or "foreign key" in r.stderr)


def test_a_component_is_never_the_item_the_recipe_makes(dsn):
    r = _save(dsn, parts=((TABLE_, "1"),))
    assert r.returncode != 0 and "cannot be the item the recipe makes" in r.stderr


def test_a_component_row_belongs_to_its_recipes_client(dsn):
    rid = _saved(dsn)
    r = _psql(dsn, f"INSERT INTO bill_of_materials_components (firm_id, client_id, bill_of_materials_id, line_no, "
                   f"component_item_id, quantity) VALUES ('{FIRM}', '{SIBLING}', '{rid}', 9, '{THEIR_LEG}', 1)")
    assert r.returncode != 0 and "bill_of_materials_components_recipe_fk" in r.stderr


def test_one_live_recipe_of_a_name_per_item_and_an_archived_one_frees_it(dsn):
    rid = _saved(dsn)
    dup = _save(dsn, name="  STANDARD ")
    assert dup.returncode != 0 and "uq_bills_of_materials_live_name" in dup.stderr
    assert _saved(dsn, name="Export pack")
    _ok(dsn, f"UPDATE bills_of_materials SET archived_at = now() WHERE id = '{rid}'")
    assert _saved(dsn, name="Standard")


@pytest.mark.parametrize("sql,constraint", [
    ("UPDATE bills_of_materials SET output_quantity = 0", "bills_of_materials_output_positive"),
    ("UPDATE bills_of_materials SET name = '   '", "bills_of_materials_name_present"),
    ("UPDATE bill_of_materials_components SET quantity = -1", "bill_of_materials_components_quantity_positive"),
    ("UPDATE bills_of_materials SET archived_by = '81200000-2222-0000-0000-000000000001'", "bills_of_materials_archive_says_when"),
])
def test_the_tables_shapes_hold(dsn, sql, constraint):
    _saved(dsn)
    r = _psql(dsn, sql)
    assert r.returncode != 0 and constraint in r.stderr


def test_an_item_a_recipe_names_cannot_be_deleted_from_under_it(dsn):
    _saved(dsn)
    for item in (TABLE_, LEG):
        r = _psql(dsn, f"DELETE FROM service_catalogue WHERE id = '{item}'")
        assert r.returncode != 0 and "violates foreign key" in r.stderr, item


def test_only_the_api_reaches_the_tables_and_the_save(dsn):
    for t in TABLES:
        for role in ("authenticated", "anon"):
            assert _val(dsn, f"SELECT has_table_privilege('{role}', 'public.{t}', "
                             "'SELECT, INSERT, UPDATE, DELETE, TRUNCATE, REFERENCES, TRIGGER')") == "f", (t, role)
        for verb in ("SELECT", "INSERT", "UPDATE", "DELETE"):
            assert _val(dsn, f"SELECT has_table_privilege('service_role', 'public.{t}', '{verb}')") == "t", (t, verb)
        names = _val(dsn, f"SELECT string_agg(polname, ',' ORDER BY polname) FROM pg_policy WHERE polrelid = 'public.{t}'::regclass")
        for suffix in ("assignment_scope", "firm_isolation", "internal_partner_only", "ro_delete", "ro_insert", "ro_update"):
            assert f"{t}_{suffix}" in names.split(","), (t, suffix)
        assert _val(dsn, f"SELECT count(*) FROM pg_trigger WHERE tgrelid = 'public.{t}'::regclass "
                         "AND tgname = 'trg_audit_capture'") == "1", t
        assert _val(dsn, f"SELECT relrowsecurity FROM pg_class WHERE oid = 'public.{t}'::regclass") == "t", t
    for role in ("authenticated", "anon"):
        assert _val(dsn, f"SELECT has_function_privilege('{role}', '{SAVE}', 'EXECUTE')") == "f", role
    assert _val(dsn, f"SELECT has_function_privilege('service_role', '{SAVE}', 'EXECUTE')") == "t"


def test_the_three_comments_cite_the_paragraphs_as_2_gives(dsn):
    costing = _val(dsn, "SELECT col_description('public.clients'::regclass, "
                        "(SELECT attnum FROM pg_attribute WHERE attrelid = 'public.clients'::regclass "
                        "AND attname = 'inventory_costing_method'))")
    assert costing.startswith("AS-2 paragraph 16's cost formula") and "AS-1 paragraph 10(b)" in costing
    assert "similar nature and use" not in costing, "the Ind AS 2 sentence is not quoted as AS 2's"
    batch = _val(dsn, "SELECT col_description('public.inventory_stock_ledger'::regclass, "
                      "(SELECT attnum FROM pg_attribute WHERE attrelid = 'public.inventory_stock_ledger'::regclass "
                      "AND attname = 'batch_id'))")
    assert "AS-2 paragraph 14's specific identification" in batch
    ageing = _val(dsn, "SELECT obj_description('public.stock_ageing_as_at(uuid, uuid, date, uuid)'::regprocedure, 'pg_proc')")
    assert "AS-2 paragraph 16 cost formula" in ageing


def test_the_migration_runs_twice_and_its_rollback_is_refused_while_a_recipe_exists(dsn):
    assert _run_file(dsn, MIGRATION).returncode == 0
    _saved(dsn)
    refused = _run_file(dsn, ROLLBACK)
    assert refused.returncode != 0 and "holds recipes" in refused.stderr
    _ok(dsn, "DELETE FROM bills_of_materials")
    # Migration 813's production runs name a recipe, so the migrations built on it are rolled back first, newest first, as a
    # rollback runs.
    for stem in ("814_a_production_run_records_its_by_products_scrap_and_joint_products",
                 "813_a_production_run_makes_goods_from_their_components"):
        later = API_ROOT / "migrations" / f"{stem}_rollback.sql"
        if later.exists():
            assert _run_file(dsn, later).returncode == 0, stem
    assert _run_file(dsn, ROLLBACK).returncode == 0
    for t in TABLES:
        assert _val(dsn, f"SELECT to_regclass('public.{t}') IS NULL") == "t", t
    batch = _val(dsn, "SELECT col_description('public.inventory_stock_ledger'::regclass, "
                      "(SELECT attnum FROM pg_attribute WHERE attrelid = 'public.inventory_stock_ledger'::regclass "
                      "AND attname = 'batch_id'))")
    assert "AS-2 paragraph 13's" in batch, "the rollback puts back what 398 wrote"
    assert _run_file(dsn, MIGRATION).returncode == 0

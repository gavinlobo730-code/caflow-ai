"""Migration 813: a production run makes goods from their components (POST-B-217, the third slice of manufacturing).

THE RULES UNDER TEST, against a database built from every migration
    * a run that is being reversed or is reversed says why, and a reversed one says when;
    * `save_production_voucher` saves a draft with its components and costs in the order given and the conversion as their sum;
      an edit replaces them; a run that is not a draft is not edited; a run with no component is refused;
    * every item a run names is its own client's goods, a component is never the finished item, a cost is credited to an account
      of the client or the firm, a line's client is its run's, and a run's recipe is its own client's;
    * one number per firm and client; the shapes (positive quantities and amounts, a known state, a posted run says when and
      what it made);
    * the stock ledger takes the two new movement kinds and still refuses an unknown one;
    * the signed-in and anonymous roles hold no privilege on the three tables and cannot run the save; the service role can;
      every client-table policy and the change-log trigger are on all three;
    * the migration runs twice; its rollback is refused while a run or a production movement exists, and puts the old list of
      movement kinds back when it runs.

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
_STEM = "813_a_production_run_makes_goods_from_their_components"
MIGRATION = API_ROOT / "migrations" / f"{_STEM}.sql"
ROLLBACK = API_ROOT / "migrations" / f"{_STEM}_rollback.sql"
_ADMIN = os.environ.get("HARNESS_PG")

pytestmark = pytest.mark.skipif(not _ADMIN or shutil.which("psql") is None, reason="requires HARNESS_PG + psql")

FIRM, OTHER_FIRM = "81300000-0000-0000-0000-000000000001", "81300000-0000-0000-0000-000000000002"
CLIENT, SIBLING = "81300000-1111-0000-0000-000000000001", "81300000-1111-0000-0000-000000000002"
ME = "81300000-2222-0000-0000-000000000001"
TABLE_, TOP, LEG, LABOUR, THEIR_LEG = (f"81300000-3333-0000-0000-00000000000{n}" for n in (1, 2, 3, 4, 5))
WAGES, THEIR_WAGES, FIRM_POWER = (f"81300000-4444-0000-0000-00000000000{n}" for n in (1, 2, 3))
TABLES = ("production_vouchers", "production_voucher_components", "production_voucher_costs")
SAVE = "public.save_production_voucher(uuid, uuid, uuid, text, date, uuid, uuid, numeric, text, jsonb, jsonb, uuid)"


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
    name = f"e813_{uuid.uuid4().hex[:12]}"
    admin_dsn = f"{admin} dbname=postgres"
    if _psql(admin_dsn, f'CREATE DATABASE "{name}" TEMPLATE "{pg_template.name}";').returncode != 0:
        pytest.skip("could not create throwaway db")
    d = f"{admin} dbname={name}"
    try:
        assert f"{_STEM}.sql" not in pg_template.failed, "migration 813 did not apply, so everything below would pass vacuously"
        _ok(d, f"""
            INSERT INTO firms (id, name, email) VALUES ('{FIRM}', 'F', 'f@m813.in'), ('{OTHER_FIRM}', 'G', 'g@m813.in');
            INSERT INTO clients (id, firm_id, client_name, entity_type) VALUES ('{CLIENT}', '{FIRM}', 'C', 'Private Limited'),
                                                                               ('{SIBLING}', '{FIRM}', 'S', 'Private Limited');
            INSERT INTO users (id, firm_id, email, full_name, role) VALUES ('{ME}', '{FIRM}', 'me@m813.in', 'Me', 'Partner');
            INSERT INTO service_catalogue (id, firm_id, client_id, name, kind, unit) VALUES
                ('{TABLE_}', '{FIRM}', '{CLIENT}', 'Dining table', 'good', 'NOS'),
                ('{TOP}', '{FIRM}', '{CLIENT}', 'Table top', 'good', 'NOS'),
                ('{LEG}', '{FIRM}', '{CLIENT}', 'Table leg', 'good', 'NOS'),
                ('{LABOUR}', '{FIRM}', '{CLIENT}', 'Polishing labour', 'service', 'HRS'),
                ('{THEIR_LEG}', '{FIRM}', '{SIBLING}', 'Sibling leg', 'good', 'NOS');
            INSERT INTO chart_of_accounts (id, firm_id, client_id, account_name, account_type, account_code) VALUES
                ('{WAGES}', '{FIRM}', '{CLIENT}', 'Factory wages', 'Expense', 'X813A'),
                ('{THEIR_WAGES}', '{FIRM}', '{SIBLING}', 'Their wages', 'Expense', 'X813B'),
                ('{FIRM_POWER}', '{FIRM}', NULL, 'Power and fuel', 'Expense', 'X813C');
        """)
        yield d
    finally:
        _psql(admin_dsn, f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE);')


def _json(rows) -> str:
    return json.dumps(rows).replace("'", "''")


def _save(dsn: str, *, run="NULL", number="PRD-0001", client=CLIENT, item=TABLE_, qty="2", recipe="NULL",
          parts=((TOP, "2"), (LEG, "8")), costs=((WAGES, "Direct labour", 40000),)):
    rid = run if run == "NULL" else f"'{run}'"
    comps = _json([{"component_item_id": i, "quantity": q} for i, q in parts])
    cost_rows = _json([{"account_id": a, "description": d, "amount_paise": n} for a, d, n in costs])
    return _psql(dsn, f"SELECT public.save_production_voucher('{FIRM}', '{client}', {rid}, '{number}', DATE '2026-06-15', "
                      f"{recipe}, '{item}', {qty}, NULL, '{comps}'::jsonb, '{cost_rows}'::jsonb, '{ME}')", tuples=True)


def _saved(dsn: str, **kw) -> str:
    r = _save(dsn, **kw)
    assert r.returncode == 0, r.stderr
    return r.stdout.strip()


def test_a_draft_is_saved_with_its_lines_in_order_and_the_conversion_as_their_sum(dsn):
    rid = _saved(dsn, costs=((WAGES, "Direct labour", 40000), (FIRM_POWER, "Power", 10000)))
    assert _val(dsn, f"SELECT status || '|' || conversion_paise || '|' || voucher_no FROM production_vouchers WHERE id = '{rid}'") \
        == "draft|50000|PRD-0001"
    assert _val(dsn, f"SELECT string_agg(line_no || ':' || component_item_id || ':' || quantity, ',' ORDER BY line_no) "
                     f"FROM production_voucher_components WHERE production_voucher_id = '{rid}'") == f"1:{TOP}:2.000,2:{LEG}:8.000"
    assert _saved(dsn, run=rid, number="", qty="1", parts=((LEG, "4"),), costs=()) == rid
    assert _val(dsn, f"SELECT count(*) || '|' || (SELECT conversion_paise FROM production_vouchers WHERE id = '{rid}') "
                     f"FROM production_voucher_costs WHERE production_voucher_id = '{rid}'") == "0|0"


def test_a_run_that_is_not_a_draft_is_not_edited_and_one_with_no_component_is_refused(dsn):
    rid = _saved(dsn)
    _ok(dsn, f"UPDATE production_vouchers SET status = 'posting' WHERE id = '{rid}'")
    r = _save(dsn, run=rid, number="")
    assert r.returncode != 0 and "run_not_a_draft" in r.stderr
    r = _save(dsn, number="PRD-0002", parts=())
    assert r.returncode != 0 and "run_needs_a_component" in r.stderr


@pytest.mark.parametrize("kw,words", [
    ({"item": LABOUR}, "goods in its own client"),
    ({"parts": ((TOP, "1"), (THEIR_LEG, "1"))}, "goods in its own client"),
    ({"parts": ((TABLE_, "1"),)}, "cannot be the item the run makes"),
    ({"costs": ((THEIR_WAGES, "Labour", 100),)}, "another client or firm"),
])
def test_a_run_names_only_its_own_clients_goods_and_accounts(dsn, kw, words):
    r = _save(dsn, **kw)
    assert r.returncode != 0 and words in r.stderr
    assert _val(dsn, "SELECT count(*) FROM production_vouchers") == "0", "the save is one transaction"


def test_a_firm_level_account_may_carry_a_cost(dsn):
    assert _saved(dsn, costs=((FIRM_POWER, "Power", 500),))


def test_a_line_belongs_to_its_runs_client_and_a_runs_recipe_to_its_own(dsn):
    rid = _saved(dsn)
    r = _psql(dsn, f"INSERT INTO production_voucher_components (firm_id, client_id, production_voucher_id, line_no, "
                   f"component_item_id, quantity) VALUES ('{FIRM}', '{SIBLING}', '{rid}', 9, '{THEIR_LEG}', 1)")
    assert r.returncode != 0 and "production_voucher_components_voucher_fk" in r.stderr
    # A recipe of the run's client and this id does not exist, so the composite key refuses it (a sibling's recipe has the
    # sibling's client in the key, and is refused the same way).
    r = _psql(dsn, f"UPDATE production_vouchers SET bill_of_materials_id = '{uuid.uuid4()}' WHERE id = '{rid}'")
    assert r.returncode != 0 and "production_vouchers_recipe_fk" in r.stderr


def test_one_number_per_firm_and_client(dsn):
    _saved(dsn)
    r = _save(dsn)
    assert r.returncode != 0 and "production_vouchers_number_per_client" in r.stderr


@pytest.mark.parametrize("sql,constraint", [
    ("UPDATE production_vouchers SET quantity_produced = 0", "production_vouchers_quantity_positive"),
    ("UPDATE production_vouchers SET status = 'finished'", "production_vouchers_status_known"),
    ("UPDATE production_vouchers SET status = 'posted'", "production_vouchers_posted_says_when"),
    ("UPDATE production_vouchers SET status = 'reversing', posted_at = now(), output_value_paise = 1",
     "production_vouchers_reversal_says_why"),
    ("UPDATE production_vouchers SET status = 'reversed', posted_at = now(), output_value_paise = 1, reversal_reason = 'x'",
     "production_vouchers_reversed_says_when"),
    ("UPDATE production_voucher_components SET quantity = -1", "production_voucher_components_quantity_positive"),
    ("UPDATE production_voucher_costs SET amount_paise = 0", "production_voucher_costs_amount_positive"),
])
def test_the_tables_shapes_hold(dsn, sql, constraint):
    _saved(dsn)
    r = _psql(dsn, sql)
    assert r.returncode != 0 and constraint in r.stderr


def _movement(dsn, kind):
    return _psql(dsn, f"INSERT INTO inventory_stock_ledger (firm_id, client_id, service_catalogue_id, movement_date, movement_type, "
                      f"quantity_delta, unit_cost_paise, value_delta_paise, running_qty_units, running_avg_cost_paise, "
                      f"running_value_paise) VALUES ('{FIRM}', '{CLIENT}', '{TOP}', DATE '2026-06-15', '{kind}', 1, 100, 100, 1, "
                      f"100, 100)")


def test_the_stock_ledger_takes_the_two_new_kinds_and_refuses_an_unknown_one(dsn):
    for kind in ("production_consumption", "production_output", "production_reversal"):
        r = _movement(dsn, kind)
        assert r.returncode == 0, (kind, r.stderr)
    r = _movement(dsn, "manufacture")
    assert r.returncode != 0 and "inventory_stock_ledger_movement_type_check" in r.stderr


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
    # The save as the database now holds it: 813's, or a later migration's restatement of it (814 added the outputs), one version.
    assert _val(dsn, "SELECT count(*) FROM pg_proc WHERE proname = 'save_production_voucher'") == "1"
    save = "(SELECT oid FROM pg_proc WHERE proname = 'save_production_voucher')"
    for role in ("authenticated", "anon"):
        assert _val(dsn, f"SELECT has_function_privilege('{role}', {save}, 'EXECUTE')") == "f", role
    assert _val(dsn, f"SELECT has_function_privilege('service_role', {save}, 'EXECUTE')") == "t"


#: Migrations after 813 that build on it, rolled back first (newest first) and applied again after, as the runner would.
LATER = [API_ROOT / "migrations" / "814_a_production_run_records_its_by_products_scrap_and_joint_products"]


def test_the_migration_runs_twice_and_its_rollback_is_refused_while_a_run_or_a_production_movement_exists(dsn):
    for later in reversed([m for m in LATER if m.with_name(m.name + "_rollback.sql").exists()]):
        assert _run_file(dsn, later.with_name(later.name + "_rollback.sql")).returncode == 0, later.name
    assert _run_file(dsn, MIGRATION).returncode == 0
    _saved(dsn)
    refused = _run_file(dsn, ROLLBACK)
    assert refused.returncode != 0 and "holds runs" in refused.stderr
    _ok(dsn, "DELETE FROM production_vouchers")
    assert _movement(dsn, "production_output").returncode == 0
    refused = _run_file(dsn, ROLLBACK)
    assert refused.returncode != 0 and "production movements" in refused.stderr
    _ok(dsn, "DELETE FROM inventory_stock_ledger WHERE movement_type LIKE 'production_%'")
    assert _run_file(dsn, ROLLBACK).returncode == 0
    for t in TABLES:
        assert _val(dsn, f"SELECT to_regclass('public.{t}') IS NULL") == "t", t
    assert _movement(dsn, "production_output").returncode != 0, "the old list of kinds is back"
    assert _run_file(dsn, MIGRATION).returncode == 0
    for later in LATER:
        if later.with_name(later.name + ".sql").exists():
            assert _run_file(dsn, later.with_name(later.name + ".sql")).returncode == 0, later.name

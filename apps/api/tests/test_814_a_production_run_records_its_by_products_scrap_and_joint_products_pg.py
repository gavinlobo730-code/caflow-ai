"""Migration 814: a production run records its by-products, scrap and joint products (POST-B-217).

THE RULES UNDER TEST, against a database built from every migration
    * the save takes other outputs and replaces them with the rest of a draft; 813's arguments still work (the outputs default
      to none), and only the one version of the function exists;
    * an output is its own client's goods, never the finished item and never a component, and a component is never an output;
    * the shapes: a known kind, a positive quantity, a value not below nil, a basis, once per item;
    * the signed-in and anonymous roles hold no privilege on the table; the service role does; the policies and the change-log
      trigger are on it;
    * the migration runs twice; its rollback is refused while an output exists, and puts 813's save back when it runs.

Runs only when HARNESS_PG is set + psql on PATH; skips in the mock-mode job.
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from tests.test_813_a_production_run_makes_goods_from_their_components_pg import (  # noqa: F401 - the fixture is used by name
    CLIENT, FIRM, LABOUR, LEG, ME, TABLE_, THEIR_LEG, TOP, WAGES, _ok, _psql, _run_file, _val, dsn, pytestmark)


@pytest.fixture()
def db(dsn):  # noqa: F811 - 813's fixture, a database built from every migration with its firm, clients and goods seeded
    return dsn

API_ROOT = Path(__file__).resolve().parents[1]
_STEM = "814_a_production_run_records_its_by_products_scrap_and_joint_products"
MIGRATION = API_ROOT / "migrations" / f"{_STEM}.sql"
ROLLBACK = API_ROOT / "migrations" / f"{_STEM}_rollback.sql"
TABLE = "production_voucher_outputs"


def _save(db, *, outputs=((TOP, "scrap", "1", 500, "NRV"),), parts=((LEG, "8"),), with_outputs=True, run="NULL", number="PRD-0001"):
    comps = json.dumps([{"component_item_id": i, "quantity": q} for i, q in parts])
    outs = json.dumps([{"output_item_id": i, "kind": k, "quantity": q, "value_paise": v, "basis": b} for i, k, q, v, b in outputs])
    costs = json.dumps([{"account_id": WAGES, "description": "Labour", "amount_paise": 100}])
    rid = run if run == "NULL" else f"'{run}'"
    tail = f", '{outs}'::jsonb" if with_outputs else ""
    return _psql(db, f"SELECT public.save_production_voucher('{FIRM}', '{CLIENT}', {rid}, '{number}', DATE '2026-06-15', NULL, "
                      f"'{TABLE_}', 2, NULL, '{comps}'::jsonb, '{costs}'::jsonb, '{ME}'{tail})", tuples=True)


def test_the_save_takes_outputs_and_813s_arguments_still_work(db):
    r = _save(db)
    assert r.returncode == 0, r.stderr
    rid = r.stdout.strip()
    assert _val(db, f"SELECT kind || '|' || quantity || '|' || value_paise || '|' || basis FROM {TABLE} "
                     f"WHERE production_voucher_id = '{rid}'") == "scrap|1.000|500|NRV"
    r = _save(db, run=rid, number="", outputs=())
    assert r.returncode == 0, r.stderr
    assert _val(db, f"SELECT count(*) FROM {TABLE} WHERE production_voucher_id = '{rid}'") == "0", "an edit replaces the outputs"
    r = _save(db, with_outputs=False, number="PRD-0002")
    assert r.returncode == 0, r.stderr
    assert _val(db, "SELECT count(*) FROM pg_proc WHERE proname = 'save_production_voucher'") == "1"


@pytest.mark.parametrize("kw,words", [
    ({"outputs": ((TABLE_, "scrap", "1", 1, "x"),)}, "cannot be the item the run makes"),
    ({"outputs": ((LEG, "scrap", "1", 1, "x"),)}, "cannot be one of its components"),
    ({"outputs": ((LABOUR, "scrap", "1", 1, "x"),)}, "goods in its own client"),
    ({"outputs": ((THEIR_LEG, "scrap", "1", 1, "x"),)}, "goods in its own client"),
    ({"outputs": ((TOP, "waste", "1", 1, "x"),)}, "production_voucher_outputs_kind_known"),
    ({"outputs": ((TOP, "scrap", "0", 1, "x"),)}, "production_voucher_outputs_quantity_positive"),
    ({"outputs": ((TOP, "scrap", "1", -1, "x"),)}, "production_voucher_outputs_value_not_negative"),
    ({"outputs": ((TOP, "scrap", "1", 1, "  "),)}, "production_voucher_outputs_basis_present"),
])
def test_an_output_is_the_clients_goods_used_or_made_not_both_and_in_its_shape(db, kw, words):
    r = _save(db, **kw)
    assert r.returncode != 0 and words in r.stderr
    assert _val(db, "SELECT count(*) FROM production_vouchers") == "0", "the save is one transaction"


def test_a_component_added_later_is_never_an_output(db):
    rid = _save(db).stdout.strip()
    r = _psql(db, f"INSERT INTO production_voucher_components (firm_id, client_id, production_voucher_id, line_no, component_item_id, "
                   f"quantity) VALUES ('{FIRM}', '{CLIENT}', '{rid}', 9, '{TOP}', 1)")
    assert r.returncode != 0 and "cannot be one of its other outputs" in r.stderr


def test_only_the_api_reaches_the_table(db):
    for role in ("authenticated", "anon"):
        assert _val(db, f"SELECT has_table_privilege('{role}', 'public.{TABLE}', "
                         "'SELECT, INSERT, UPDATE, DELETE, TRUNCATE, REFERENCES, TRIGGER')") == "f", role
    for verb in ("SELECT", "INSERT", "UPDATE", "DELETE"):
        assert _val(db, f"SELECT has_table_privilege('service_role', 'public.{TABLE}', '{verb}')") == "t", verb
    names = _val(db, f"SELECT string_agg(polname, ',' ORDER BY polname) FROM pg_policy WHERE polrelid = 'public.{TABLE}'::regclass")
    for suffix in ("assignment_scope", "firm_isolation", "internal_partner_only", "ro_delete", "ro_insert", "ro_update"):
        assert f"{TABLE}_{suffix}" in names.split(","), suffix
    assert _val(db, f"SELECT count(*) FROM pg_trigger WHERE tgrelid = 'public.{TABLE}'::regclass AND tgname = 'trg_audit_capture'") == "1"
    sig = "public.save_production_voucher(uuid, uuid, uuid, text, date, uuid, uuid, numeric, text, jsonb, jsonb, uuid, jsonb)"
    assert _val(db, f"SELECT has_function_privilege('authenticated', '{sig}', 'EXECUTE')") == "f"


def test_the_migration_runs_twice_and_its_rollback_is_refused_while_an_output_exists(db):
    assert _run_file(db, MIGRATION).returncode == 0
    _save(db)
    refused = _run_file(db, ROLLBACK)
    assert refused.returncode != 0 and "holds outputs" in refused.stderr
    _ok(db, f"DELETE FROM {TABLE}")
    assert _run_file(db, ROLLBACK).returncode == 0
    assert _val(db, f"SELECT to_regclass('public.{TABLE}') IS NULL") == "t"
    assert _val(db, "SELECT pg_get_function_identity_arguments('public.save_production_voucher'::regproc)").count("jsonb") == 2, \
        "813's save, with two jsonb arguments, is back"
    assert _run_file(db, MIGRATION).returncode == 0

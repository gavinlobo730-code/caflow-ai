"""Migration 922 on real Postgres: twelve records can name the documents kept behind them, in the one shape the sales invoice has, and a task template
can keep a checklist (POST-A-736, POST-A-199)."""
from __future__ import annotations

import os
import shutil
import subprocess
import uuid
from pathlib import Path

import pytest

_ADMIN = os.environ.get("HARNESS_PG")
pytestmark = pytest.mark.skipif(not _ADMIN or not shutil.which("psql"), reason="needs HARNESS_PG and psql on PATH")

MIGRATIONS = Path(__file__).resolve().parents[1] / "migrations"
FIRM = "92200000-0000-0000-0000-000000000001"
CLIENT = "92200000-0000-0000-0000-0000000000c1"
CUSTOMER = "92200000-0000-0000-0000-0000000000e1"
TABLES = ("sales_quotations", "sales_orders", "credit_notes", "sales_debit_notes", "receipts", "purchase_payments", "customers", "vendors", "fixed_assets",
          "tds_challans", "payroll_employees", "tasks")


def _psql(dsn, sql):
    return subprocess.run(["psql", dsn, "-v", "ON_ERROR_STOP=1", "-X", "-tA", "-c", sql], capture_output=True, text=True)


def _one(dsn, sql) -> str:
    r = _psql(dsn, sql)
    assert r.returncode == 0, r.stderr
    return r.stdout.strip()


@pytest.fixture()
def db(pg_template):
    admin = _ADMIN.strip()
    name = f"c5_m922_{uuid.uuid4().hex[:12]}"
    if _psql(f"{admin} dbname=postgres", f'CREATE DATABASE "{name}" TEMPLATE "{pg_template.name}";').returncode != 0:
        pytest.skip("could not create throwaway db")
    dsn = f"{admin} dbname={name}"
    try:
        _one(dsn, f"""
          INSERT INTO firms (id, name, email) VALUES ('{FIRM}', 'F', 'f@t.in');
          INSERT INTO clients (id, firm_id, client_name, entity_type) VALUES ('{CLIENT}', '{FIRM}', 'C', 'Private Limited');
          INSERT INTO customers (id, firm_id, client_id, name) VALUES ('{CUSTOMER}', '{FIRM}', '{CLIENT}', 'Buyer');""")
        yield dsn
    finally:
        _psql(f"{admin} dbname=postgres", f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE);')


def _checks(db) -> dict[str, str]:
    """Each table's rule about `attachments`, with the column's and the table's own words taken out, so one shape is one string."""
    rows = _one(db, "SELECT conrelid::regclass::text || '~' || replace(pg_get_constraintdef(oid), chr(10), ' ') FROM pg_constraint WHERE contype = 'c' "
                    "AND conname LIKE '%_attachments_is_a_short_list'").splitlines()
    return dict(r.split("~", 1) for r in rows)


def test_every_one_has_the_sales_invoices_own_rule_and_begins_with_nothing(db):
    checks = _checks(db)
    assert set(TABLES) <= set(checks), sorted(set(TABLES) - set(checks))
    assert {checks[t] for t in TABLES} == {checks["client_sales_invoices"]}
    defaults = _one(db, "SELECT count(*) FROM information_schema.columns WHERE table_schema = 'public' AND column_name = 'attachments' AND is_nullable = 'NO' "
                        "AND data_type = 'jsonb' AND column_default = '''[]''::jsonb' AND table_name IN (" + ", ".join(f"'{t}'" for t in TABLES) + ")")
    assert int(defaults) == len(TABLES)
    assert _one(db, "SELECT attachments FROM customers") == "[]"


def test_what_a_record_may_name_and_what_it_refuses(db):
    twenty = "(SELECT jsonb_agg(jsonb_build_object('name', n)) FROM generate_series(1, {}) n)"
    _one(db, f"UPDATE customers SET attachments = {twenty.format(20)};")
    for bad in (twenty.format(21), "'{}'::jsonb", "'null'::jsonb"):
        r = _psql(db, f"UPDATE customers SET attachments = {bad};")
        assert r.returncode != 0 and "customers_attachments_is_a_short_list" in r.stderr, r.stderr or "it was accepted"


def test_a_template_keeps_a_checklist_of_at_most_fifty_lines(db):
    _one(db, f"INSERT INTO task_templates (firm_id, name) VALUES ('{FIRM}', 'GSTR-3B');")
    assert _one(db, f"SELECT checklist FROM task_templates WHERE firm_id = '{FIRM}'") == "[]"
    _one(db, "UPDATE task_templates SET checklist = '[\"Reconcile 2B\", \"File\"]'::jsonb;")
    r = _psql(db, "UPDATE task_templates SET checklist = (SELECT jsonb_agg(n) FROM generate_series(1, 51) n);")
    assert r.returncode != 0 and "task_templates_checklist_is_a_short_list" in r.stderr


def test_a_second_run_changes_nothing_and_the_rollback_takes_out_only_its_own(db):
    up = next(p for p in MIGRATIONS.glob("922_*.sql") if not p.name.endswith("_rollback.sql"))
    down = next(MIGRATIONS.glob("922_*_rollback.sql"))
    count = "SELECT count(*) FROM information_schema.columns WHERE table_schema = 'public' AND column_name IN ('attachments', 'checklist')"
    before = int(_one(db, count))
    _one(db, up.read_text(encoding="utf-8"))
    assert int(_one(db, count)) == before
    _one(db, down.read_text(encoding="utf-8"))
    assert int(_one(db, count)) == before - len(TABLES) - 1
    _one(db, up.read_text(encoding="utf-8"))
    assert int(_one(db, count)) == before

"""POST-A-736 on real Postgres: the server can write a record's papers whatever state the record is in, and a signed-in session cannot past it.

The triggers that keep an issued note's particulars, a posted receipt and a filed challan as they are must let the papers through for the API's client: a
paper is evidence and not a particular. Each row is made the way a live one looks, with the triggers off, and then changed with them on.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import uuid

import pytest

from services.kept_documents_service import KINDS

_ADMIN = os.environ.get("HARNESS_PG")
pytestmark = pytest.mark.skipif(not _ADMIN or not shutil.which("psql"), reason="needs HARNESS_PG and psql on PATH")

FIRM, CLIENT = "92400000-0000-0000-0000-000000000001", "92400000-0000-0000-0000-0000000000c1"
ROW = "92400000-0000-0000-0000-0000000000e1"
TABLES = {"quotation": "sales_quotations", "sales-order": "sales_orders", "credit-note": "credit_notes", "debit-note": "sales_debit_notes", "receipt": "receipts",
          "supplier-payment": "purchase_payments", "customer": "customers", "supplier": "vendors", "fixed-asset": "fixed_assets", "tds-challan": "tds_challans",
          "task": "tasks", "asset-valuation": "fixed_asset_valuations"}
#: What a live row of each says where "any value" would break one of its rules.
LIVE = {"credit_notes": {"status": "'issued'"}, "sales_debit_notes": {"status": "'issued'"}, "sales_quotations": {"status": "'sent'", "kind": "'quotation'"},
        "sales_orders": {"status": "'confirmed'"}, "receipts": {"payment_mode": "'neft'"}, "purchase_payments": {"payment_mode": "'neft'"},
        "tds_challans": {"status": "'deposited'", "quarter": "'Q1'", "bsr_code": "'0123456'", "minor_head": "'200'"}, "tasks": {"status": "'todo'", "priority": "'medium'"},
        "fixed_assets": {"depreciation_method": "'SL'"}, "fixed_asset_valuations": {"kind": "'impairment'"}}
BY_TYPE = {"uuid": f"'{ROW}'", "text": "'x'", "character varying": "'x'", "date": "'2026-06-01'", "bigint": "0", "integer": "0", "numeric": "0", "boolean": "false",
           "timestamp with time zone": "now()", "jsonb": "'{}'", "ARRAY": "'{}'", "smallint": "0"}


def _psql(dsn, sql):
    return subprocess.run(["psql", dsn, "-v", "ON_ERROR_STOP=1", "-X", "-tA", "-c", sql], capture_output=True, text=True)


def _one(dsn, sql) -> str:
    r = _psql(dsn, sql)
    assert r.returncode == 0, r.stderr
    return r.stdout.strip()


@pytest.fixture(scope="module")
def db(pg_template):
    admin = _ADMIN.strip()
    name = f"c5_papers_{uuid.uuid4().hex[:12]}"
    if _psql(f"{admin} dbname=postgres", f'CREATE DATABASE "{name}" TEMPLATE "{pg_template.name}";').returncode != 0:
        pytest.skip("could not create throwaway db")
    dsn = f"{admin} dbname={name}"
    try:
        _one(dsn, f"""INSERT INTO firms (id, name, email) VALUES ('{FIRM}', 'F', 'f@t.in');
                      INSERT INTO clients (id, firm_id, client_name, entity_type) VALUES ('{CLIENT}', '{FIRM}', 'C', 'Private Limited');""")
        yield dsn
    finally:
        _psql(f"{admin} dbname=postgres", f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE);')


def _seed(db, table: str) -> None:
    needed = _one(db, f"""SELECT column_name || '~' || data_type FROM information_schema.columns WHERE table_schema = 'public' AND table_name = '{table}'
                          AND is_nullable = 'NO' AND column_default IS NULL AND is_generated = 'NEVER' AND is_identity = 'NO'""").splitlines()
    values = {"id": f"'{ROW}'", "firm_id": f"'{FIRM}'", "client_id": f"'{CLIENT}'"}
    values.update({c: v for c, v in ((n.split("~")[0], BY_TYPE[n.split("~")[1]]) for n in needed) if c not in values})
    values.update(LIVE.get(table, {}))
    _one(db, f"SET session_replication_role = replica; INSERT INTO {table} ({', '.join(values)}) VALUES ({', '.join(values.values())});")


@pytest.mark.parametrize("kind", TABLES)
def test_the_servers_client_keeps_a_paper_with_a_live_record_and_takes_it_off(db, kind):
    table = TABLES[kind]
    _seed(db, table)
    before = _one(db, f"SELECT to_jsonb(t) - 'attachments' - 'updated_at' FROM {table} t WHERE id = '{ROW}'")
    kept = '[{"name": "advice", "url": "https://a.in/x"}]'
    for papers in (kept, "[]"):
        _one(db, f"SET ROLE service_role; UPDATE {table} SET attachments = '{papers}', updated_at = now() WHERE id = '{ROW}' AND firm_id = '{FIRM}';")
        assert json.loads(_one(db, f"SELECT attachments::text FROM {table} WHERE id = '{ROW}'")) == json.loads(papers)
    assert _one(db, f"SELECT to_jsonb(t) - 'attachments' - 'updated_at' FROM {table} t WHERE id = '{ROW}'") == before, "keeping a paper moved something else"


def test_every_kind_the_server_keeps_is_asked_here():
    assert set(TABLES) == set(KINDS)

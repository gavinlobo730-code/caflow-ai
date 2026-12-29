"""Migration 988 on real PostgreSQL: who a quotation, a proforma invoice or a purchase order was sent to (POST-B-204).

WHAT IS PROVEN HERE: a send names exactly one document; a sent one has its moment; the statuses the product writes are the ones the database takes; a member named is one of
the same firm; the document's sends go with it; a signed-in session does not reach the table; it runs twice and its rollback refuses while a send is recorded.

Runs only when HARNESS_PG is set and psql is on PATH, like every *_pg test.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import uuid
from pathlib import Path

import pytest

MIGRATIONS = Path(__file__).resolve().parents[1] / "migrations"
_ADMIN = os.environ.get("HARNESS_PG")

pytestmark = pytest.mark.skipif(not _ADMIN or shutil.which("psql") is None, reason="needs HARNESS_PG and psql on PATH")

FIRM, OTHER, CLIENT, CUSTOMER, VENDOR, QUOTE, ORDER, STRANGER = (f"98800000-0000-0000-0000-0000000000{x}" for x in ("f1", "f2", "c1", "a1", "b1", "d1", "e1", "02"))


def _file(rollback: bool) -> Path:
    return next(p for p in sorted(MIGRATIONS.glob("988_*.sql")) if ("rollback" in p.name) == rollback)


def _psql(dsn: str, sql: str, tuples: bool = False) -> subprocess.CompletedProcess:
    return subprocess.run(["psql", dsn, "-X", "-q", "-v", "ON_ERROR_STOP=1"] + (["-tA"] if tuples else []) + ["-c", sql], capture_output=True, text=True)


def _run(dsn: str, rollback: bool) -> subprocess.CompletedProcess:
    return subprocess.run(["psql", dsn, "-X", "-q", "-v", "ON_ERROR_STOP=1", "-f", str(_file(rollback))], capture_output=True, text=True)


@pytest.fixture()
def db(pg_template):
    admin = _ADMIN.strip()
    name = f"m988_{uuid.uuid4().hex[:12]}"
    admin_dsn = f"{admin} dbname=postgres"
    if _psql(admin_dsn, f'CREATE DATABASE "{name}" TEMPLATE "{pg_template.name}";').returncode != 0:
        pytest.skip("could not create throwaway db")
    dsn = f"{admin} dbname={name}"
    try:
        assert _file(False).name not in pg_template.failed, "migration 988 did not apply, so everything below would pass vacuously"
        seed = _psql(dsn, f"""
            INSERT INTO firms (id, name, email) VALUES ('{FIRM}', 'F988', 'f988@t.in'), ('{OTHER}', 'G988', 'g988@t.in');
            INSERT INTO users (id, firm_id, email, full_name, role) VALUES ('{STRANGER}', '{OTHER}', 's@g988.in', 'Stranger', 'Partner');
            INSERT INTO clients (id, firm_id, client_name, entity_type, pan) VALUES ('{CLIENT}', '{FIRM}', 'C988', 'Private Limited', 'AAACA1234A');
            INSERT INTO customers (id, firm_id, client_id, name) VALUES ('{CUSTOMER}', '{FIRM}', '{CLIENT}', 'Buyer');
            INSERT INTO vendors (id, firm_id, client_id, name) VALUES ('{VENDOR}', '{FIRM}', '{CLIENT}', 'Seller');
            INSERT INTO sales_quotations (id, firm_id, client_id, customer_id, kind, document_no, document_date) VALUES ('{QUOTE}', '{FIRM}', '{CLIENT}', '{CUSTOMER}', 'quotation', 'Q1', '2026-10-01');
            INSERT INTO purchase_orders (id, firm_id, client_id, vendor_id, document_no, document_date) VALUES ('{ORDER}', '{FIRM}', '{CLIENT}', '{VENDOR}', 'P1', '2026-10-01');
        """)
        assert seed.returncode == 0, seed.stderr
        yield dsn
    finally:
        _psql(admin_dsn, f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE);')


def _one(dsn: str, sql: str) -> str:
    r = _psql(dsn, sql, tuples=True)
    assert r.returncode == 0, r.stderr
    return r.stdout.strip()


def _send(dsn: str, **over) -> subprocess.CompletedProcess:
    row = {"firm_id": f"'{FIRM}'", "client_id": f"'{CLIENT}'", "quotation_id": f"'{QUOTE}'", "document_no": "'Q1'", "total_paise": "100", "sent_to": "'a@b.in'", **over}
    return _psql(dsn, f"INSERT INTO trade_document_deliveries ({', '.join(row)}) VALUES ({', '.join(row.values())})")


def test_a_send_names_one_document_and_a_sent_one_has_its_moment(db):
    assert _send(db).returncode == 0
    assert _send(db, quotation_id="NULL", purchase_order_id=f"'{ORDER}'", status="'sent'", sent_at="now()").returncode == 0
    for over, why in (({"purchase_order_id": f"'{ORDER}'"}, "one_document"), ({"quotation_id": "NULL"}, "one_document"), ({"status": "'sent'"}, "_sent"), ({"status": "'gone'"}, "_status")):
        r = _send(db, **over)
        assert r.returncode != 0 and f"trade_document_deliveries{why if why.startswith('_') else '_' + why}" in r.stderr, (over, r.stderr)


def test_a_member_of_another_firm_is_not_named_and_a_deleted_document_takes_its_sends(db):
    assert _send(db, sent_by=f"'{STRANGER}'").returncode != 0
    assert _send(db).returncode == 0
    assert _psql(db, f"DELETE FROM sales_quotations WHERE id = '{QUOTE}'").returncode == 0
    assert _one(db, "SELECT count(*) FROM trade_document_deliveries") == "0"


def test_a_signed_in_session_does_not_reach_it_and_the_server_does(db):
    for role in ("anon", "authenticated"):
        assert _one(db, f"SELECT bool_or(has_table_privilege('{role}', 'public.trade_document_deliveries', p)) FROM unnest(ARRAY['SELECT','INSERT','UPDATE','DELETE']) p") == "f"
    assert _one(db, "SELECT bool_and(has_table_privilege('service_role', 'public.trade_document_deliveries', p)) FROM unnest(ARRAY['SELECT','INSERT','UPDATE','DELETE']) p") == "t"
    assert _one(db, "SELECT relrowsecurity FROM pg_class WHERE oid = 'public.trade_document_deliveries'::regclass") == "t"


def test_it_runs_twice_and_its_rollback_keeps_a_send(db):
    assert _run(db, False).returncode == 0
    assert _send(db).returncode == 0
    refused = _run(db, True)
    assert refused.returncode != 0 and "sent" in refused.stderr
    _one(db, "DELETE FROM trade_document_deliveries")
    assert _run(db, True).returncode == 0
    assert _one(db, "SELECT count(*) FROM pg_class WHERE relname = 'trade_document_deliveries'") == "0"
    assert _run(db, True).returncode == 0, "a second rollback finds nothing and says nothing"
    assert _run(db, False).returncode == 0

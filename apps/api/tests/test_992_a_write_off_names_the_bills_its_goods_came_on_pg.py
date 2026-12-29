"""Migration 992 on real PostgreSQL: the bills a write-off's goods came on (POST-B-223).

WHAT IS PROVEN HERE: a write-off names a bill once, with units and with no negative credit; the client and the member named are the firm's own; a signed-in session does not reach
the table; it runs twice and its rollback refuses while one is recorded.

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

FIRM, OTHER, CLIENT, ITEM, STRANGER = (f"99200000-0000-0000-0000-0000000000{x}" for x in ("f1", "f2", "c1", "a1", "02"))
VENDOR, BILL, MOVE = "e2230000-0000-0000-0000-000000000001", "b2230000-0000-0000-0000-000000000001", "d2230000-0000-0000-0000-000000000001"


def _file(rollback: bool) -> Path:
    return next(p for p in sorted(MIGRATIONS.glob("992_*.sql")) if ("rollback" in p.name) == rollback)


def _psql(dsn: str, sql: str, tuples: bool = False) -> subprocess.CompletedProcess:
    return subprocess.run(["psql", dsn, "-X", "-q", "-v", "ON_ERROR_STOP=1"] + (["-tA"] if tuples else []) + ["-c", sql], capture_output=True, text=True)


def _run(dsn: str, rollback: bool) -> subprocess.CompletedProcess:
    return subprocess.run(["psql", dsn, "-X", "-q", "-v", "ON_ERROR_STOP=1", "-f", str(_file(rollback))], capture_output=True, text=True)


@pytest.fixture()
def db(pg_template):
    admin = _ADMIN.strip()
    name = f"m992_{uuid.uuid4().hex[:12]}"
    admin_dsn = f"{admin} dbname=postgres"
    if _psql(admin_dsn, f'CREATE DATABASE "{name}" TEMPLATE "{pg_template.name}";').returncode != 0:
        pytest.skip("could not create throwaway db")
    dsn = f"{admin} dbname={name}"
    try:
        assert _file(False).name not in pg_template.failed, "migration 992 did not apply, so everything below would pass vacuously"
        seed = _psql(dsn, f"""
            INSERT INTO firms (id, name, email) VALUES ('{FIRM}', 'F992', 'f992@t.in'), ('{OTHER}', 'G992', 'g992@t.in');
            INSERT INTO users (id, firm_id, email, full_name, role) VALUES ('{STRANGER}', '{OTHER}', 's@g992.in', 'Stranger', 'Partner');
            INSERT INTO clients (id, firm_id, client_name, entity_type, pan) VALUES ('{CLIENT}', '{FIRM}', 'C992', 'Private Limited', 'AAACA1234A');
            INSERT INTO service_catalogue (id, firm_id, client_id, name, kind) VALUES ('{ITEM}', '{FIRM}', '{CLIENT}', 'Steel rod', 'good');
            INSERT INTO vendors (id, firm_id, client_id, name) VALUES ('{VENDOR}', '{FIRM}', '{CLIENT}', 'Supplier');
            INSERT INTO purchase_bills (id, firm_id, client_id, vendor_id, bill_no, bill_date, status) VALUES ('{BILL}', '{FIRM}', '{CLIENT}', '{VENDOR}', 'A-1', '2026-05-01', 'draft');
            INSERT INTO inventory_stock_ledger (id, firm_id, client_id, service_catalogue_id, movement_date, movement_type, quantity_delta, unit_cost_paise, value_delta_paise,
              running_qty_units, running_avg_cost_paise, running_value_paise)
              VALUES ('{MOVE}', '{FIRM}', '{CLIENT}', '{ITEM}', '2026-06-01', 'adjustment', -2, 100, -200, 8, 100, 800);
        """)
        assert seed.returncode == 0, seed.stderr
        yield dsn
    finally:
        _psql(admin_dsn, f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE);')


def _one(dsn: str, sql: str) -> str:
    r = _psql(dsn, sql, tuples=True)
    assert r.returncode == 0, r.stderr
    return r.stdout.strip()


def _put(dsn: str, **over) -> subprocess.CompletedProcess:
    row = {"firm_id": f"'{FIRM}'", "client_id": f"'{CLIENT}'", "service_catalogue_id": f"'{ITEM}'", "stock_ledger_id": f"'{MOVE}'", "purchase_bill_id": f"'{BILL}'", "quantity": "2",
           "igst_paise": "56", **over}
    return _psql(dsn, f"INSERT INTO stock_write_off_credits ({', '.join(row)}) VALUES ({', '.join(row.values())})")


def test_a_write_off_names_a_bill_once_with_units_and_no_negative_credit(db):
    assert "_units" in _put(db, quantity="0").stderr
    assert "not_negative" in _put(db, cgst_paise="-1").stderr
    assert _put(db).returncode == 0
    assert "one_a_bill" in _put(db).stderr


def test_the_client_and_the_member_are_the_firms_own(db):
    assert _put(db, firm_id=f"'{OTHER}'").returncode != 0
    assert _put(db, created_by=f"'{STRANGER}'").returncode != 0


def test_a_signed_in_session_does_not_reach_it_and_the_server_does(db):
    for role in ("anon", "authenticated"):
        assert _one(db, f"SELECT bool_or(has_table_privilege('{role}', 'public.stock_write_off_credits', p)) FROM unnest(ARRAY['SELECT','INSERT','UPDATE','DELETE']) p") == "f"
    assert _one(db, "SELECT bool_and(has_table_privilege('service_role', 'public.stock_write_off_credits', p)) FROM unnest(ARRAY['SELECT','INSERT','UPDATE','DELETE']) p") == "t"


def test_it_runs_twice_and_its_rollback_keeps_what_was_recorded(db):
    assert _run(db, False).returncode == 0
    assert _put(db).returncode == 0
    assert "names the bills" in _run(db, True).stderr
    _one(db, "DELETE FROM stock_write_off_credits")
    assert _run(db, True).returncode == 0
    assert _one(db, "SELECT count(*) FROM pg_class WHERE relname = 'stock_write_off_credits'") == "0"
    assert _run(db, True).returncode == 0
    assert _run(db, False).returncode == 0

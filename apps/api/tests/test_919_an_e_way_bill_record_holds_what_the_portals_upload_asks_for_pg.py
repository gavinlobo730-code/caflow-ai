"""Migration 919 on real Postgres: what an e-way bill record may hold of a movement for the portal's upload file, and what the database
refuses (POST-B-116)."""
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
FIRM = "91900000-0000-0000-0000-000000000001"
CLIENT = "91900000-0000-0000-0000-0000000000c1"
RECORD = "91900000-0000-0000-0000-0000000000e1"
USER = "91900000-0000-0000-0000-0000000000d1"


def _psql(dsn, sql):
    return subprocess.run(["psql", dsn, "-v", "ON_ERROR_STOP=1", "-X", "-tA", "-c", sql], capture_output=True, text=True)


def _one(dsn, sql) -> str:
    r = _psql(dsn, sql)
    assert r.returncode == 0, r.stderr
    return r.stdout.strip()


@pytest.fixture()
def db(pg_template):
    admin = _ADMIN.strip()
    name = f"c5_m919_{uuid.uuid4().hex[:12]}"
    if _psql(f"{admin} dbname=postgres", f'CREATE DATABASE "{name}" TEMPLATE "{pg_template.name}";').returncode != 0:
        pytest.skip("could not create throwaway db")
    dsn = f"{admin} dbname={name}"
    try:
        _one(dsn, f"""
          INSERT INTO firms (id, name, email) VALUES ('{FIRM}', 'F', 'f@t.in');
          INSERT INTO clients (id, firm_id, client_name, entity_type) VALUES ('{CLIENT}', '{FIRM}', 'C', 'Private Limited');
          INSERT INTO users (id, firm_id, email, full_name, role) VALUES ('{USER}', '{FIRM}', 'p@t.in', 'P', 'Partner');
          INSERT INTO eway_bill_records (id, firm_id, client_id, invoice_number, created_by) VALUES ('{RECORD}', '{FIRM}', '{CLIENT}', 'INV/1', '{USER}');""")
        yield dsn
    finally:
        _psql(f"{admin} dbname=postgres", f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE);')


def _set(**columns) -> str:
    return f"UPDATE eway_bill_records SET {', '.join(f'{k} = {v}' for k, v in columns.items())} WHERE id = '{RECORD}';"


def test_a_record_made_before_holds_nothing_new(db):
    assert _one(db, "SELECT num_nonnulls(transport_doc_no, transport_doc_date, sub_supply_type, sub_supply_desc, dispatch_address, dispatch_place, "
                    "dispatch_pincode, ship_to_address, ship_to_place, ship_to_pincode) FROM eway_bill_records") == "0"


@pytest.mark.parametrize("sql", [
    _set(transport_doc_no="'RR 4411'", transport_doc_date="'2027-01-05'"),
    *(_set(sub_supply_type=n) for n in (1, 3, 4, 5, 9, 10, 11, 12)),
    _set(sub_supply_type=8, sub_supply_desc="'Sent on approval'"),
    _set(dispatch_address="'Plot 9'", dispatch_place="'Nagpur'", dispatch_pincode="'440001'"),
    _set(ship_to_address="'JNPT'", ship_to_place="'Uran'", ship_to_pincode="'400707'"),
])
def test_what_it_may_hold(db, sql):
    _one(db, sql)


@pytest.mark.parametrize("sql, constraint", [
    (_set(sub_supply_type=2), "eway_bill_records_sub_supply_type_is_the_portals"),
    (_set(sub_supply_type=6), "eway_bill_records_sub_supply_type_is_the_portals"),
    (_set(sub_supply_type=13), "eway_bill_records_sub_supply_type_is_the_portals"),
    (_set(dispatch_pincode="'044001'"), "eway_bill_records_pincodes_are_six_digits"),
    (_set(dispatch_pincode="'44001'"), "eway_bill_records_pincodes_are_six_digits"),
    (_set(ship_to_pincode="'4400011'"), "eway_bill_records_pincodes_are_six_digits"),
    (_set(ship_to_pincode="''"), "eway_bill_records_pincodes_are_six_digits"),
])
def test_what_it_refuses(db, sql, constraint):
    r = _psql(db, sql)
    assert r.returncode != 0 and constraint in r.stderr, r.stderr or "it was accepted"


def test_a_signed_in_session_still_writes_none_of_it(db):
    assert _one(db, "SELECT has_column_privilege('authenticated', 'public.eway_bill_records', 'transport_doc_no', 'UPDATE')") == "f"


def test_a_second_run_changes_nothing_and_the_rollback_puts_the_table_back(db):
    up = next(p for p in MIGRATIONS.glob("919_*.sql") if not p.name.endswith("_rollback.sql"))
    down = next(MIGRATIONS.glob("919_*_rollback.sql"))
    columns = "SELECT count(*) FROM information_schema.columns WHERE table_schema = 'public' AND table_name = 'eway_bill_records'"
    before = int(_one(db, columns))
    _one(db, up.read_text(encoding="utf-8"))
    assert int(_one(db, columns)) == before
    _one(db, down.read_text(encoding="utf-8"))
    assert int(_one(db, columns)) == before - 10
    _one(db, up.read_text(encoding="utf-8"))
    assert int(_one(db, columns)) == before

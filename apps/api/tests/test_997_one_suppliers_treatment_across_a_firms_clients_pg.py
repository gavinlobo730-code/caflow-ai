"""Migration 997 on real PostgreSQL: one supplier across a firm's clients, and never a client the person may not see (POST-B-183)."""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import uuid
from pathlib import Path

import pytest

MIGRATIONS = Path(__file__).resolve().parents[1] / "migrations"
_ADMIN = os.environ.get("HARNESS_PG")

pytestmark = pytest.mark.skipif(not _ADMIN or shutil.which("psql") is None, reason="needs HARNESS_PG and psql on PATH")

FIRM, OTHER, CLIENT, SECOND, THIRD, OWN, STRANGER, REPAIRS = (f"99700000-0000-0000-0000-0000000000{x}" for x in ("f1", "f2", "c1", "c2", "c3", "c9", "02", "a1"))
GSTIN = "27AAPFU0939F1ZV"


def _file(rollback: bool) -> Path:
    return next(p for p in sorted(MIGRATIONS.glob("997_*.sql")) if ("rollback" in p.name) == rollback)


def _psql(dsn: str, sql: str, tuples: bool = False) -> subprocess.CompletedProcess:
    return subprocess.run(["psql", dsn, "-X", "-q", "-v", "ON_ERROR_STOP=1"] + (["-tA"] if tuples else []) + ["-c", sql], capture_output=True, text=True)


def _run(dsn: str, rollback: bool) -> subprocess.CompletedProcess:
    return subprocess.run(["psql", dsn, "-X", "-q", "-v", "ON_ERROR_STOP=1", "-f", str(_file(rollback))], capture_output=True, text=True)


@pytest.fixture()
def db(pg_template):
    admin = _ADMIN.strip()
    name = f"m997_{uuid.uuid4().hex[:12]}"
    admin_dsn = f"{admin} dbname=postgres"
    if _psql(admin_dsn, f'CREATE DATABASE "{name}" TEMPLATE "{pg_template.name}";').returncode != 0:
        pytest.skip("could not create throwaway db")
    dsn = f"{admin} dbname={name}"
    try:
        assert _file(False).name not in pg_template.failed, "migration 997 did not apply, so everything below would pass vacuously"
        seed = _psql(dsn, f"""
            INSERT INTO firms (id, name, email) VALUES ('{FIRM}', 'F997', 'f997@t.in'), ('{OTHER}', 'G997', 'g997@t.in');
            INSERT INTO users (id, firm_id, email, full_name, role) VALUES ('{STRANGER}', '{OTHER}', 's@g997.in', 'Stranger', 'Partner');
            INSERT INTO clients (id, firm_id, client_name, entity_type, pan) VALUES ('{CLIENT}', '{FIRM}', 'C997', 'Private Limited', 'AAACA1234A');
            INSERT INTO clients (id, firm_id, client_name, entity_type, pan, is_internal) VALUES ('{SECOND}', '{FIRM}', 'D997', 'Private Limited', 'AAACB1234B', false),
              ('{THIRD}', '{FIRM}', 'E997', 'Private Limited', 'AAACC1234C', false), ('{OWN}', '{FIRM}', 'The practice', 'Partnership', 'AAAFD1234D', true);
            INSERT INTO chart_of_accounts (id, firm_id, client_id, account_code, account_name, account_type) VALUES ('{REPAIRS}', '{FIRM}', '{CLIENT}', '5000', 'Repairs', 'Expense');
        """)
        assert seed.returncode == 0, seed.stderr
        yield dsn
    finally:
        _psql(admin_dsn, f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE);')


def _one(dsn: str, sql: str) -> str:
    r = _psql(dsn, sql, tuples=True)
    assert r.returncode == 0, r.stderr
    return r.stdout.strip()


def _bill(dsn: str, client: str, gstin: str | None = GSTIN, day: str = "2026-05-01", status: str = "received", tds: int = 0, account: str | None = None, more: str = "false") -> None:
    vendor, bill = str(uuid.uuid4()), str(uuid.uuid4())
    said = f"'{gstin}'" if gstin else "NULL"
    held = f"'{account}'" if account else "NULL"
    r = _psql(dsn, f"""
        INSERT INTO vendors (id, firm_id, client_id, name, gstin, tds_applicable, tds_section) VALUES ('{vendor}', '{FIRM}', '{client}', 'Volt', {said}, {str(tds > 0).lower()}, {"'194C'" if tds else "NULL"});
        INSERT INTO purchase_bills (id, firm_id, client_id, vendor_id, bill_no, bill_date, taxable_amount_paise, total_paise, net_payable_paise, tds_paise, tds_section, tds_rate_bps, status, is_opening)
          VALUES ('{bill}', '{FIRM}', '{client}', '{vendor}', 'B-{bill[:6]}', '{day}', 100000, 118000, {118000 - tds}, {tds}, {"'194C'" if tds else "NULL"}, {200 if tds else 0}, '{status}', {more});
        INSERT INTO purchase_bill_lines (bill_id, description, hsn_sac, expense_account_id, quantity, rate_paise, taxable_amount_paise, gst_rate_bps, cgst_paise, sgst_paise, line_total_paise)
          VALUES ('{bill}', 'work', '9987', {held}, 1, 100000, 100000, 1800, 9000, 9000, 118000);
    """)
    assert r.returncode == 0, r.stderr


def _ask(dsn: str, clients: str = "NULL", firm: str = FIRM) -> dict:
    return json.loads(_one(dsn, f"SELECT public.supplier_treatment_by_client('{firm}', {clients}, '2026-04-01', '2027-03-31');"))


def test_two_clients_of_one_supplier_are_added_up_with_their_bills(db):
    _bill(db, CLIENT, tds=2000, account=REPAIRS)
    _bill(db, CLIENT, tds=2000, account=REPAIRS)
    _bill(db, SECOND)
    got = _ask(db)
    assert got["clients"] == {CLIENT: "C997", SECOND: "D997"}
    mine = next(b for b in got["bills"] if b["client_id"] == CLIENT)
    assert (mine["gstin"], mine["withheld"], mine["tds_section"], mine["tds_rate_bps"], mine["bills"], mine["taxable_paise"], mine["tds_paise"], len(mine["examples"])) == (
        GSTIN, True, "194C", 200, 2, 200000, 4000, 2)
    lines = {ln["client_id"]: (ln["booked_to"], ln["hsn"], ln["gst_paise"], ln["credit"]) for ln in got["lines"]}
    assert lines == {CLIENT: ("Repairs", "9987", 36000, True), SECOND: (None, "9987", 18000, True)}


def test_a_client_the_person_may_not_see_is_neither_named_nor_counted(db):
    _bill(db, CLIENT)
    _bill(db, SECOND)
    _bill(db, THIRD)
    two = _ask(db, f"ARRAY['{CLIENT}', '{THIRD}']::uuid[]")
    assert set(two["clients"]) == {CLIENT, THIRD} and SECOND not in json.dumps(two) and "D997" not in json.dumps(two)
    assert _ask(db, f"ARRAY['{CLIENT}']::uuid[]")["bills"] == [], "one client alone shares a supplier with nobody"
    assert _ask(db, "ARRAY[]::uuid[]")["clients"] == {}
    assert _ask(db, firm=OTHER)["clients"] == {}


@pytest.mark.parametrize("bad", [{"gstin": None}, {"day": "2026-03-31"}, {"status": "draft"}, {"status": "cancelled"}, {"more": "true"}])
def test_what_is_not_a_bill_of_the_year_from_a_registered_supplier_is_left_out(db, bad):
    _bill(db, CLIENT)
    _bill(db, SECOND, **bad)
    assert _ask(db)["bills"] == []


def test_the_practices_own_record_is_not_one_of_its_clients(db):
    _bill(db, CLIENT)
    _bill(db, OWN)
    assert _ask(db)["clients"] == {}


def test_the_server_alone_runs_it_and_it_applies_twice(db):
    for role, may in (("anon", "f"), ("authenticated", "f"), ("service_role", "t")):
        assert _one(db, f"SELECT has_function_privilege('{role}', 'public.supplier_treatment_by_client(uuid, uuid[], date, date)', 'EXECUTE');") == may
    for rollback in (False, True, True, False):
        r = _run(db, rollback)
        assert r.returncode == 0, r.stderr

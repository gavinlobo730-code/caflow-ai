"""Migration 968 on real PostgreSQL: the three new one-time kinds, the two new ways of leaving, and a payment made after somebody has left (POST-B-166).

Runs only when HARNESS_PG is set and psql is on PATH, like every *_pg test.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import uuid
from pathlib import Path

import pytest

from domain.payroll.one_time_earnings import KINDS
from services.payroll.leaver_settlement import LEFT_STATUSES

MIGRATIONS = Path(__file__).resolve().parents[1] / "migrations"
_ADMIN = os.environ.get("HARNESS_PG")

pytestmark = pytest.mark.skipif(not _ADMIN or shutil.which("psql") is None, reason="needs HARNESS_PG and psql on PATH")

FIRM, CLIENT, EMP = (f"96800000-0000-0000-0000-0000000000{x}" for x in ("f1", "c1", "e1"))


def _file(rollback: bool) -> Path:
    return next(p for p in sorted(MIGRATIONS.glob("968_*.sql")) if ("rollback" in p.name) == rollback)


def _psql(dsn: str, sql: str, tuples: bool = False) -> subprocess.CompletedProcess:
    args = ["psql", dsn, "-X", "-q", "-v", "ON_ERROR_STOP=1"] + (["-tA"] if tuples else [])
    return subprocess.run(args + ["-c", sql], capture_output=True, text=True)


def _run(dsn: str, rollback: bool) -> subprocess.CompletedProcess:
    return subprocess.run(["psql", dsn, "-X", "-q", "-v", "ON_ERROR_STOP=1", "-f", str(_file(rollback))], capture_output=True, text=True)


@pytest.fixture()
def db(pg_template):
    admin = _ADMIN.strip()
    name = f"m968_{uuid.uuid4().hex[:12]}"
    admin_dsn = f"{admin} dbname=postgres"
    if _psql(admin_dsn, f'CREATE DATABASE "{name}" TEMPLATE "{pg_template.name}";').returncode != 0:
        pytest.skip("could not create throwaway db")
    dsn = f"{admin} dbname={name}"
    try:
        assert _file(False).name not in pg_template.failed, "migration 968 did not apply, so everything below would pass vacuously"
        seed = _psql(dsn, f"""
            INSERT INTO firms (id, name, email) VALUES ('{FIRM}', 'F968', 'f968@t.in');
            INSERT INTO clients (id, firm_id, client_name, legal_name, entity_type, financial_year_start) VALUES
              ('{CLIENT}', '{FIRM}', 'C', 'C', 'Private Limited', '2026-04-01');
            INSERT INTO payroll_employees (id, firm_id, client_id, name) VALUES ('{EMP}', '{FIRM}', '{CLIENT}', 'Asha');
        """)
        assert seed.returncode == 0, seed.stderr
        yield dsn
    finally:
        _psql(admin_dsn, f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE);')


def _settled(dsn: str, left: str = "2026-09-30", later: str | None = None) -> subprocess.CompletedProcess:
    later_text = f"'{later}'" if later else "NULL"
    return _psql(dsn, "INSERT INTO payroll_settlements (firm_id, client_id, employee_id, fy, leaving_date, later_payment_on) VALUES "
                      f"('{FIRM}', '{CLIENT}', '{EMP}', '2026-27', '{left}', {later_text});")


def test_every_kind_the_server_offers_is_taken_and_another_is_not(db):
    def add(kind):
        return _psql(db, "INSERT INTO payroll_one_time_earnings (firm_id, client_id, employee_id, month, kind, amount_paise, pf_wages, esi_wages, taxable) VALUES "
                         f"('{FIRM}', '{CLIENT}', '{EMP}', '2026-10-01', '{kind}', 100, false, false, true);")
    for kind in KINDS:
        assert add(kind).returncode == 0, kind
    assert "payroll_one_time_earning_kind_is_known" in add("gift").stderr


def test_every_way_of_leaving_the_server_takes_is_stored_and_another_is_not(db):
    for how in (*LEFT_STATUSES, "active"):
        assert _psql(db, f"UPDATE payroll_employees SET status = '{how}' WHERE id = '{EMP}';").returncode == 0, how
    assert "payroll_employees_status_check" in _psql(db, f"UPDATE payroll_employees SET status = 'on holiday' WHERE id = '{EMP}';").stderr


def test_one_settlement_a_departure_and_one_later_payment_a_day(db):
    assert _settled(db).returncode == 0
    assert "payroll_settlements_one_for_each_departure" in _settled(db).stderr
    assert _settled(db, later="2026-12-15").returncode == 0, "a payment after leaving names the same departure"
    assert _settled(db, later="2027-01-15").returncode == 0
    assert "payroll_settlements_one_later_payment_a_day" in _settled(db, later="2026-12-15").stderr
    assert "payroll_settlements_later_payment_is_after_leaving" in _settled(db, later="2026-09-30").stderr


def test_it_runs_twice_and_the_rollback_stops_while_a_record_needs_it(db):
    assert _run(db, rollback=False).returncode == 0
    assert _settled(db, later="2026-12-15").returncode == 0
    refused = _run(db, rollback=True)
    assert refused.returncode != 0 and "cannot be rolled back" in refused.stderr
    _psql(db, "DELETE FROM payroll_settlements;")
    done = _run(db, rollback=True)
    assert done.returncode == 0, done.stderr
    assert _psql(db, "SELECT count(*) FROM information_schema.columns WHERE column_name IN ('later_payment_on', 'one_time_in_lieu_paise');", tuples=True).stdout.strip() == "0"
    assert _run(db, rollback=False).returncode == 0

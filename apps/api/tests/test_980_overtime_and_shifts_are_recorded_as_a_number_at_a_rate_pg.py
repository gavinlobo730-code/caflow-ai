"""Migration 980 on real PostgreSQL: overtime and shifts as a number at a rate (POST-B-148).

WHAT IS PROVEN HERE: the amount beside a number and a rate is exactly the one times the other, by the rule `domain/payroll/overtime` works it with; only overtime and
shifts carry them; an amount alone still stands; an existing slip has no lines; the migration runs twice; the rollback refuses once hours are recorded.

Runs only when HARNESS_PG is set and psql is on PATH, like every *_pg test.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import uuid
from pathlib import Path

import pytest

from domain.payroll import one_time_earnings, overtime

MIGRATIONS = Path(__file__).resolve().parents[1] / "migrations"
_ADMIN = os.environ.get("HARNESS_PG")

pytestmark = pytest.mark.skipif(not _ADMIN or shutil.which("psql") is None, reason="needs HARNESS_PG and psql on PATH")

FIRM, CLIENT, EMP, RUN = (f"98000000-0000-0000-0000-0000000000{x}" for x in ("f1", "c1", "e1", "a1"))


def _file(rollback: bool) -> Path:
    return next(p for p in sorted(MIGRATIONS.glob("980_*.sql")) if ("rollback" in p.name) == rollback)


def _psql(dsn: str, sql: str, tuples: bool = False) -> subprocess.CompletedProcess:
    args = ["psql", dsn, "-X", "-q", "-v", "ON_ERROR_STOP=1"] + (["-tA"] if tuples else [])
    return subprocess.run(args + ["-c", sql], capture_output=True, text=True)


def _run(dsn: str, rollback: bool) -> subprocess.CompletedProcess:
    return subprocess.run(["psql", dsn, "-X", "-q", "-v", "ON_ERROR_STOP=1", "-f", str(_file(rollback))], capture_output=True, text=True)


@pytest.fixture()
def db(pg_template):
    admin = _ADMIN.strip()
    name = f"m980_{uuid.uuid4().hex[:12]}"
    admin_dsn = f"{admin} dbname=postgres"
    if _psql(admin_dsn, f'CREATE DATABASE "{name}" TEMPLATE "{pg_template.name}";').returncode != 0:
        pytest.skip("could not create throwaway db")
    dsn = f"{admin} dbname={name}"
    try:
        assert _file(False).name not in pg_template.failed, "migration 980 did not apply, so everything below would pass vacuously"
        seed = _psql(dsn, f"""
            INSERT INTO firms (id, name, email) VALUES ('{FIRM}', 'F980', 'f980@t.in');
            INSERT INTO clients (id, firm_id, client_name, entity_type, pan) VALUES ('{CLIENT}', '{FIRM}', 'C980', 'Private Limited', 'AAACA1234A');
            INSERT INTO payroll_employees (id, firm_id, client_id, name, basic_paise) VALUES ('{EMP}', '{FIRM}', '{CLIENT}', 'A', 2000000);
            INSERT INTO payroll_runs (id, firm_id, client_id, month, status) VALUES ('{RUN}', '{FIRM}', '{CLIENT}', '2026-11', 'draft');
            INSERT INTO payroll_slips (run_id, employee_id, gross_paise, net_paise) VALUES ('{RUN}', '{EMP}', 2000000, 2000000);
        """)
        assert seed.returncode == 0, seed.stderr
        yield dsn
    finally:
        _psql(admin_dsn, f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE);')


def _one(dsn: str, sql: str) -> str:
    r = _psql(dsn, sql, tuples=True)
    assert r.returncode == 0, r.stderr
    return r.stdout.strip()


def _paid(db, kind: str, amount: int, quantity: str = "NULL", rate: str = "NULL") -> bool:
    return _psql(db, "INSERT INTO payroll_one_time_earnings (firm_id, client_id, employee_id, month, kind, amount_paise, quantity, rate_paise, pf_wages, esi_wages, taxable) "
                     f"VALUES ('{FIRM}', '{CLIENT}', '{EMP}', '2026-11-01', '{kind}', {amount}, {quantity}, {rate}, false, false, true)").returncode == 0


@pytest.mark.parametrize("quantity, rate", [("12.5", 25000), ("0.5", 101), ("7.75", 14424), ("0.25", 102)])
def test_the_amount_is_the_one_the_product_works_out(db, quantity, rate):
    amount = overtime.amount_paise(quantity, rate)
    assert _paid(db, "overtime", amount, quantity, str(rate)) and not _paid(db, "overtime", amount + 1, quantity, str(rate))


def test_only_overtime_and_shifts_are_a_number_at_a_rate_and_within_a_month(db):
    assert _paid(db, "shift", 300000, "10", "30000") and _paid(db, "overtime", 500000) and _paid(db, "bonus", -100000)
    for wrong in (("bonus", 200, "2", "100"), ("overtime", 200, "2"), ("overtime", 200, "NULL", "100"), ("overtime", 74500, "745", "100"), ("shift", 6300, "63", "100"),
                  ("overtime", -200, "-2", "100"), ("overtime", 0, "0", "100"), ("piece", 100)):
        assert not _paid(db, *wrong), wrong
    kinds = _one(db, "SELECT pg_get_constraintdef(oid) FROM pg_constraint WHERE conname = 'payroll_one_time_earning_kind_is_known'")
    assert all(f"'{k}'" in kinds for k in one_time_earnings.KINDS) and kinds.count("::text") == len(one_time_earnings.KINDS)


def test_an_existing_slip_has_no_lines_and_the_migration_runs_twice(db):
    assert _one(db, "SELECT one_time_lines FROM payroll_slips") == "[]" and _psql(db, "UPDATE payroll_slips SET one_time_lines = '{}'").returncode != 0
    assert _run(db, False).returncode == 0


def test_the_rollback_keeps_hours_somebody_recorded(db):
    assert _paid(db, "overtime", 200, "2", "100")
    refused = _run(db, True)
    assert refused.returncode != 0 and "cannot be rolled back" in refused.stderr
    assert _psql(db, "DELETE FROM payroll_one_time_earnings").returncode == 0
    done = _run(db, True)
    assert done.returncode == 0, done.stderr
    assert _one(db, "SELECT count(*) FROM information_schema.columns WHERE table_schema = 'public' AND column_name = 'one_time_lines'") == "0"
    assert "'shift'" not in _one(db, "SELECT pg_get_constraintdef(oid) FROM pg_constraint WHERE conname = 'payroll_one_time_earning_kind_is_known'")

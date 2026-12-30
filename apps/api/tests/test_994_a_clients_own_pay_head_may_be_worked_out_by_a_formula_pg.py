"""Migration 994 on real PostgreSQL: a client's own pay head may be worked out by a formula (POST-B-153).

WHAT IS PROVEN HERE: a head has one formula from a month; the client and the member named are the firm's own; a signed-in session does not reach the table; an amount may be NULL ("by the
formula") and never nil; it runs twice and its rollback refuses while somebody is paid by a formula.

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

FIRM, OTHER, CLIENT, EMP, STRANGER, HEAD = (f"99400000-0000-0000-0000-0000000000{x}" for x in ("f1", "f2", "c1", "a1", "02", "b1"))


def _file(rollback: bool) -> Path:
    return next(p for p in sorted(MIGRATIONS.glob("994_*.sql")) if ("rollback" in p.name) == rollback)


def _psql(dsn: str, sql: str, tuples: bool = False) -> subprocess.CompletedProcess:
    return subprocess.run(["psql", dsn, "-X", "-q", "-v", "ON_ERROR_STOP=1"] + (["-tA"] if tuples else []) + ["-c", sql], capture_output=True, text=True)


def _run(dsn: str, rollback: bool) -> subprocess.CompletedProcess:
    return subprocess.run(["psql", dsn, "-X", "-q", "-v", "ON_ERROR_STOP=1", "-f", str(_file(rollback))], capture_output=True, text=True)


@pytest.fixture()
def db(pg_template):
    admin = _ADMIN.strip()
    name = f"m994_{uuid.uuid4().hex[:12]}"
    admin_dsn = f"{admin} dbname=postgres"
    if _psql(admin_dsn, f'CREATE DATABASE "{name}" TEMPLATE "{pg_template.name}";').returncode != 0:
        pytest.skip("could not create throwaway db")
    dsn = f"{admin} dbname={name}"
    try:
        assert _file(False).name not in pg_template.failed, "migration 994 did not apply, so everything below would pass vacuously"
        seed = _psql(dsn, f"""
            INSERT INTO firms (id, name, email) VALUES ('{FIRM}', 'F994', 'f994@t.in'), ('{OTHER}', 'G994', 'g994@t.in');
            INSERT INTO users (id, firm_id, email, full_name, role) VALUES ('{STRANGER}', '{OTHER}', 's@g994.in', 'Stranger', 'Partner');
            INSERT INTO clients (id, firm_id, client_name, entity_type, pan) VALUES ('{CLIENT}', '{FIRM}', 'C994', 'Private Limited', 'AAACA1234A');
            INSERT INTO payroll_employees (id, firm_id, client_id, name, basic_paise, joining_date) VALUES ('{EMP}', '{FIRM}', '{CLIENT}', 'Asha', 9000000, '2020-04-01');
            INSERT INTO payroll_pay_heads (id, firm_id, client_id, name, side, nature) VALUES ('{HEAD}', '{FIRM}', '{CLIENT}', 'Shift', 'earning', 'regular');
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
    row = {"firm_id": f"'{FIRM}'", "client_id": f"'{CLIENT}'", "head_id": f"'{HEAD}'", "from_month": "'2026-10'", "formula": "'5% of basic'", **over}
    return _psql(dsn, f"INSERT INTO payroll_pay_head_formulas ({', '.join(row)}) VALUES ({', '.join(row.values())})")


def _give(dsn: str, amount: str) -> subprocess.CompletedProcess:
    return _psql(dsn, f"INSERT INTO payroll_employee_pay_heads (firm_id, client_id, employee_id, head_id, amount_paise, from_month) "
                      f"VALUES ('{FIRM}', '{CLIENT}', '{EMP}', '{HEAD}', {amount}, '2026-10')")


def test_a_head_has_one_formula_from_a_month(db):
    assert "_from" in _put(db, from_month="'2026-13'").stderr and "_text" in _put(db, formula="''").stderr
    assert _put(db).returncode == 0 and _put(db, from_month="'2027-01'").returncode == 0
    assert "one_from_a_month" in _put(db).stderr


def test_the_client_and_the_member_are_the_firms_own(db):
    assert _put(db, firm_id=f"'{OTHER}'", from_month="'2027-02'").returncode != 0
    assert _put(db, updated_by=f"'{STRANGER}'", from_month="'2027-02'").returncode != 0


def test_a_signed_in_session_does_not_reach_it_and_the_server_does(db):
    for role in ("anon", "authenticated"):
        assert _one(db, f"SELECT bool_or(has_table_privilege('{role}', 'public.payroll_pay_head_formulas', p)) FROM unnest(ARRAY['SELECT','INSERT','UPDATE','DELETE']) p") == "f"
    assert _one(db, "SELECT bool_and(has_table_privilege('service_role', 'public.payroll_pay_head_formulas', p)) FROM unnest(ARRAY['SELECT','INSERT','UPDATE','DELETE']) p") == "t"


def test_an_amount_may_be_the_formulas_and_never_nil_and_the_rollback_keeps_whoever_is_paid_by_one(db):
    assert "_amount" in _give(db, "0").stderr
    assert _give(db, "NULL").returncode == 0
    assert _run(db, False).returncode == 0
    assert "worked out by its formula" in _run(db, True).stderr
    _one(db, "UPDATE payroll_employee_pay_heads SET amount_paise = 100")
    assert _run(db, True).returncode == 0
    assert _one(db, "SELECT count(*) FROM pg_class WHERE relname = 'payroll_pay_head_formulas'") == "0"
    assert "null value" in _psql(db, "UPDATE payroll_employee_pay_heads SET amount_paise = NULL").stderr
    assert _run(db, True).returncode == 0 and _run(db, False).returncode == 0

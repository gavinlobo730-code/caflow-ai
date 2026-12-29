"""Migration 993 on real PostgreSQL: the further terms of a joint option for provident fund (POST-B-161).

WHAT IS PROVEN HERE: one row an employee; an agreed wage is more than nothing; pension on higher wages needs its first month and EPFO's reference together; the client and the member
named are the firm's own; a signed-in session does not reach the table; it runs twice and its rollback refuses while a term is recorded.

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

FIRM, OTHER, CLIENT, EMP, STRANGER = (f"99300000-0000-0000-0000-0000000000{x}" for x in ("f1", "f2", "c1", "a1", "02"))


def _file(rollback: bool) -> Path:
    return next(p for p in sorted(MIGRATIONS.glob("993_*.sql")) if ("rollback" in p.name) == rollback)


def _psql(dsn: str, sql: str, tuples: bool = False) -> subprocess.CompletedProcess:
    return subprocess.run(["psql", dsn, "-X", "-q", "-v", "ON_ERROR_STOP=1"] + (["-tA"] if tuples else []) + ["-c", sql], capture_output=True, text=True)


def _run(dsn: str, rollback: bool) -> subprocess.CompletedProcess:
    return subprocess.run(["psql", dsn, "-X", "-q", "-v", "ON_ERROR_STOP=1", "-f", str(_file(rollback))], capture_output=True, text=True)


@pytest.fixture()
def db(pg_template):
    admin = _ADMIN.strip()
    name = f"m993_{uuid.uuid4().hex[:12]}"
    admin_dsn = f"{admin} dbname=postgres"
    if _psql(admin_dsn, f'CREATE DATABASE "{name}" TEMPLATE "{pg_template.name}";').returncode != 0:
        pytest.skip("could not create throwaway db")
    dsn = f"{admin} dbname={name}"
    try:
        assert _file(False).name not in pg_template.failed, "migration 993 did not apply, so everything below would pass vacuously"
        seed = _psql(dsn, f"""
            INSERT INTO firms (id, name, email) VALUES ('{FIRM}', 'F993', 'f993@t.in'), ('{OTHER}', 'G993', 'g993@t.in');
            INSERT INTO users (id, firm_id, email, full_name, role) VALUES ('{STRANGER}', '{OTHER}', 's@g993.in', 'Stranger', 'Partner');
            INSERT INTO clients (id, firm_id, client_name, entity_type, pan) VALUES ('{CLIENT}', '{FIRM}', 'C993', 'Private Limited', 'AAACA1234A');
            INSERT INTO payroll_employees (id, firm_id, client_id, name, basic_paise, joining_date) VALUES ('{EMP}', '{FIRM}', '{CLIENT}', 'Asha', 9000000, '2020-04-01');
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
    row = {"firm_id": f"'{FIRM}'", "client_id": f"'{CLIENT}'", "employee_id": f"'{EMP}'", "agreed_wage_paise": "4000000", **over}
    return _psql(dsn, f"INSERT INTO payroll_pf_terms ({', '.join(row)}) VALUES ({', '.join(row.values())})")


def test_an_employee_has_one_row_and_the_pension_needs_its_month_and_its_reference(db):
    assert "_agreed" in _put(db, agreed_wage_paise="0").stderr
    for over in ({"higher_pension_from": "'2026-10-01'"}, {"higher_pension_reference": "'x'"}, {"higher_pension_from": "'2026-10-05'", "higher_pension_reference": "'x'"},
                 {"higher_pension_from": "'2014-08-01'", "higher_pension_reference": "'x'"}):
        assert "_pension" in _put(db, **over).stderr, over
    assert _put(db, higher_pension_from="'2026-10-01'", higher_pension_reference="'PRN/1'").returncode == 0
    assert "one_an_employee" in _put(db).stderr


def test_the_client_and_the_member_are_the_firms_own(db):
    assert _put(db, firm_id=f"'{OTHER}'").returncode != 0
    assert _put(db, updated_by=f"'{STRANGER}'").returncode != 0


def test_a_signed_in_session_does_not_reach_it_and_the_server_does(db):
    for role in ("anon", "authenticated"):
        assert _one(db, f"SELECT bool_or(has_table_privilege('{role}', 'public.payroll_pf_terms', p)) FROM unnest(ARRAY['SELECT','INSERT','UPDATE','DELETE']) p") == "f"
    assert _one(db, "SELECT bool_and(has_table_privilege('service_role', 'public.payroll_pf_terms', p)) FROM unnest(ARRAY['SELECT','INSERT','UPDATE','DELETE']) p") == "t"


def test_it_runs_twice_and_its_rollback_keeps_what_was_recorded(db):
    assert _run(db, False).returncode == 0
    assert _put(db).returncode == 0
    assert "joint option" in _run(db, True).stderr
    _one(db, "UPDATE payroll_pf_terms SET agreed_wage_paise = NULL")
    assert _run(db, True).returncode == 0
    assert _one(db, "SELECT count(*) FROM pg_class WHERE relname = 'payroll_pf_terms'") == "0"
    assert _run(db, True).returncode == 0
    assert _run(db, False).returncode == 0

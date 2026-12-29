"""Migration 978 on real PostgreSQL: an employer's National Pension System contribution is an item of pay (POST-B-155).

WHAT IS PROVEN HERE: a contribution is a rate or an amount, on whole months, once a starting month; another firm's name on the client is refused; a signed-in session
reaches none of it; nothing on an existing slip or run changes; every chart gets the ledger once, on a code that is free; the migration runs twice; the rollback refuses
once a payslip holds a contribution, and otherwise takes everything away but the ledger.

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

FIRM, OTHER = "97800000-0000-0000-0000-0000000000f1", "97800000-0000-0000-0000-0000000000f2"
CLIENT = "97800000-0000-0000-0000-0000000000c1"
EMP, RUN, SLIP = "97800000-0000-0000-0000-0000000000e1", "97800000-0000-0000-0000-0000000000a1", "97800000-0000-0000-0000-0000000000b1"


def _file(rollback: bool) -> Path:
    return next(p for p in sorted(MIGRATIONS.glob("978_*.sql")) if ("rollback" in p.name) == rollback)


def _psql(dsn: str, sql: str, tuples: bool = False) -> subprocess.CompletedProcess:
    args = ["psql", dsn, "-X", "-q", "-v", "ON_ERROR_STOP=1"] + (["-tA"] if tuples else [])
    return subprocess.run(args + ["-c", sql], capture_output=True, text=True)


def _run(dsn: str, rollback: bool) -> subprocess.CompletedProcess:
    return subprocess.run(["psql", dsn, "-X", "-q", "-v", "ON_ERROR_STOP=1", "-f", str(_file(rollback))], capture_output=True, text=True)


@pytest.fixture()
def db(pg_template):
    admin = _ADMIN.strip()
    name = f"m978_{uuid.uuid4().hex[:12]}"
    admin_dsn = f"{admin} dbname=postgres"
    if _psql(admin_dsn, f'CREATE DATABASE "{name}" TEMPLATE "{pg_template.name}";').returncode != 0:
        pytest.skip("could not create throwaway db")
    dsn = f"{admin} dbname={name}"
    try:
        assert _file(False).name not in pg_template.failed, "migration 978 did not apply, so everything below would pass vacuously"
        seed = _psql(dsn, f"""
            INSERT INTO firms (id, name, email) VALUES ('{FIRM}', 'F978', 'f978@t.in'), ('{OTHER}', 'G978', 'g978@t.in');
            INSERT INTO clients (id, firm_id, client_name, entity_type, pan)
              VALUES ('{CLIENT}', '{FIRM}', 'C978', 'Private Limited', 'AAACA1234A');
            INSERT INTO payroll_employees (id, firm_id, client_id, name, basic_paise) VALUES ('{EMP}', '{FIRM}', '{CLIENT}', 'A', 2000000);
            INSERT INTO payroll_runs (id, firm_id, client_id, month, status) VALUES ('{RUN}', '{FIRM}', '{CLIENT}', '2026-06', 'draft');
            INSERT INTO payroll_slips (id, run_id, employee_id, gross_paise, net_paise) VALUES ('{SLIP}', '{RUN}', '{EMP}', 2000000, 2000000);
        """)
        assert seed.returncode == 0, seed.stderr
        yield dsn
    finally:
        _psql(admin_dsn, f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE);')


def _one(dsn: str, sql: str) -> str:
    r = _psql(dsn, sql, tuples=True)
    assert r.returncode == 0, r.stderr
    return r.stdout.strip()


def _nps(db, *, firm=FIRM, first="'2026-10-01'", last="NULL", rate="1000", amount="NULL") -> bool:
    return _psql(db, "INSERT INTO payroll_employer_nps (firm_id, client_id, employee_id, first_month, last_month, rate_bps, amount_paise) "
                     f"VALUES ('{firm}', '{CLIENT}', '{EMP}', {first}, {last}, {rate}, {amount})").returncode == 0


def test_a_contribution_is_a_rate_or_an_amount_on_whole_months_once_a_start(db):
    assert _nps(db) and _nps(db, first="'2026-12-01'", last="'2027-03-01'", rate="NULL", amount="500000")
    assert not _nps(db), "a second one from the same month"
    for wrong in (dict(amount="500000"), dict(rate="NULL"), dict(rate="0"), dict(rate="10001"), dict(rate="NULL", amount="0"), dict(first="'2027-01-15'"),
                  dict(last="'2026-12-01'"), dict(firm=OTHER)):
        assert not _nps(db, **{"first": "'2027-01-01'", **wrong}), wrong


def test_a_signed_in_session_reaches_none_of_it(db):
    assert _one(db, "SELECT bool_or(has_table_privilege(r, 'public.payroll_employer_nps', p)) FROM unnest(ARRAY['authenticated', 'anon']) r, "
                    "unnest(ARRAY['SELECT', 'INSERT', 'UPDATE', 'DELETE']) p") == "f"
    assert _one(db, "SELECT relrowsecurity FROM pg_class WHERE oid = 'public.payroll_employer_nps'::regclass") == "t"


def test_an_existing_slip_and_run_carry_nil(db):
    assert _one(db, "SELECT nps_employer_paise FROM payroll_slips") == "0" and _one(db, "SELECT total_nps_paise FROM payroll_runs") == "0"
    assert _psql(db, "UPDATE payroll_slips SET nps_employer_paise = -1").returncode != 0


def test_every_chart_gets_the_ledger_once_and_on_a_free_code(db):
    accounts = "INSERT INTO chart_of_accounts (firm_id, client_id, account_code, account_name, account_type) VALUES "
    assert _psql(db, f"DELETE FROM chart_of_accounts; {accounts} ('{FIRM}', NULL, '2010', 'PF Payable', 'Liability'), "
                     f"('{OTHER}', NULL, '2013', 'Deposits', 'Liability')").returncode == 0
    for _ in range(2):
        assert _run(db, False).returncode == 0
    held = _one(db, "SELECT string_agg(firm_id::text || ' ' || account_code, ',' ORDER BY firm_id) FROM chart_of_accounts WHERE system_account_key = 'payroll_nps_payable'")
    assert held == f"{FIRM} 2013,{OTHER} 2013-NPS"


def test_the_rollback_keeps_a_contribution_somebody_was_given(db):
    assert _psql(db, "UPDATE payroll_slips SET nps_employer_paise = 2500").returncode == 0
    refused = _run(db, True)
    assert refused.returncode != 0 and "cannot be rolled back" in refused.stderr
    assert _psql(db, "UPDATE payroll_slips SET nps_employer_paise = 0").returncode == 0
    done = _run(db, True)
    assert done.returncode == 0, done.stderr
    assert _one(db, "SELECT count(*) FROM information_schema.columns WHERE column_name LIKE '%nps%' AND table_schema = 'public' AND table_name LIKE 'payroll%'") == "0"

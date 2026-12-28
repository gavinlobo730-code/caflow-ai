"""Migration 947 on real PostgreSQL: the Labour Welfare Fund of Maharashtra and Karnataka (POST-A-934).

WHAT IS PROVEN HERE: one answer for a client in a State, and a client that is not reached carries no "since"; a signed-in session reaches none of it; an employee
is left out only for a reason one of the Acts gives; nothing on an existing slip or run changes; every chart gets the fund's ledger once, on a code that is free;
a payment to a Board names its State and is recorded as paid; the migration runs twice; the rollback refuses once a payslip or a payment holds an amount, and
otherwise takes everything away but the ledger.

Runs only when HARNESS_PG is set and psql is on PATH, like every *_pg test.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import uuid
from pathlib import Path

import pytest

from domain.payroll import lwf

MIGRATIONS = Path(__file__).resolve().parents[1] / "migrations"
_ADMIN = os.environ.get("HARNESS_PG")

pytestmark = pytest.mark.skipif(not _ADMIN or shutil.which("psql") is None, reason="needs HARNESS_PG and psql on PATH")

FIRM, OTHER = "94700000-0000-0000-0000-0000000000f1", "94700000-0000-0000-0000-0000000000f2"
CLIENT = "94700000-0000-0000-0000-0000000000c1"
EMP, RUN, SLIP = "94700000-0000-0000-0000-0000000000e1", "94700000-0000-0000-0000-0000000000a1", "94700000-0000-0000-0000-0000000000b1"


def _file(rollback: bool) -> Path:
    return next(p for p in sorted(MIGRATIONS.glob("947_*.sql")) if ("rollback" in p.name) == rollback)


def _psql(dsn: str, sql: str, tuples: bool = False) -> subprocess.CompletedProcess:
    args = ["psql", dsn, "-X", "-q", "-v", "ON_ERROR_STOP=1"] + (["-tA"] if tuples else [])
    return subprocess.run(args + ["-c", sql], capture_output=True, text=True)


def _run(dsn: str, rollback: bool) -> subprocess.CompletedProcess:
    return subprocess.run(["psql", dsn, "-X", "-q", "-v", "ON_ERROR_STOP=1", "-f", str(_file(rollback))], capture_output=True, text=True)


@pytest.fixture()
def db(pg_template):
    admin = _ADMIN.strip()
    name = f"m947_{uuid.uuid4().hex[:12]}"
    admin_dsn = f"{admin} dbname=postgres"
    if _psql(admin_dsn, f'CREATE DATABASE "{name}" TEMPLATE "{pg_template.name}";').returncode != 0:
        pytest.skip("could not create throwaway db")
    dsn = f"{admin} dbname={name}"
    try:
        assert _file(False).name not in pg_template.failed, "migration 947 did not apply, so everything below would pass vacuously"
        seed = _psql(dsn, f"""
            INSERT INTO firms (id, name, email) VALUES ('{FIRM}', 'F947', 'f947@t.in'), ('{OTHER}', 'G947', 'g947@t.in');
            INSERT INTO clients (id, firm_id, client_name, entity_type, pan)
              VALUES ('{CLIENT}', '{FIRM}', 'C947', 'Private Limited', 'AAACA1234A');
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


def _answer(db, *, firm=FIRM, state="'MH'", reached="true", since="NULL", number="NULL") -> bool:
    return _psql(db, "INSERT INTO client_lwf_registrations (firm_id, client_id, state, is_reached, reached_since, board_number) "
                     f"VALUES ('{firm}', '{CLIENT}', {state}, {reached}, {since}, {number})").returncode == 0


def test_a_client_has_one_answer_in_a_state(db):
    assert _answer(db, since="'2026-04-01'", number="'MUM/1'") and _answer(db, state="'KA'", reached="false")
    assert not _answer(db), "a second answer for Maharashtra"
    assert not _answer(db, state="'GJ'", reached="false", since="'2026-04-01'"), "not reached, and since a day"
    assert not _answer(db, state="'mh'") and not _answer(db, state="'GJ'", reached="NULL") and not _answer(db, state="'GJ'", number="repeat('9', 61)")
    assert not _answer(db, firm=OTHER, state="'GJ'"), "another firm's name on this client"


def test_a_signed_in_session_reaches_none_of_it(db):
    assert _one(db, "SELECT bool_or(has_table_privilege(r, 'public.client_lwf_registrations', p)) FROM unnest(ARRAY['authenticated', 'anon']) r, "
                    "unnest(ARRAY['SELECT', 'INSERT', 'UPDATE', 'DELETE']) p") == "f"
    assert _one(db, "SELECT relrowsecurity FROM pg_class WHERE oid = 'public.client_lwf_registrations'::regclass") == "t"


def test_an_employee_is_left_out_only_for_a_reason_an_act_gives(db):
    def left_out(value):
        return _psql(db, f"UPDATE payroll_employees SET lwf_left_out_as = {value} WHERE id = '{EMP}'").returncode == 0
    assert _one(db, "SELECT lwf_left_out_as IS NULL FROM payroll_employees") == "t"
    assert all(left_out(f"'{value}'") for value in lwf.LEFT_OUT_AS) and left_out("NULL") and not left_out("'director'")


def test_an_existing_slip_and_run_carry_nil(db):
    assert _one(db, "SELECT lwf_employee_paise, lwf_employer_paise FROM payroll_slips") == "0|0"
    assert _one(db, "SELECT total_lwf_paise FROM payroll_runs") == "0"
    assert _psql(db, "UPDATE payroll_slips SET lwf_employee_paise = -1").returncode != 0


def test_every_chart_gets_the_ledger_once_and_on_a_free_code(db):
    accounts = "INSERT INTO chart_of_accounts (firm_id, client_id, account_code, account_name, account_type) VALUES "
    assert _psql(db, f"DELETE FROM chart_of_accounts; {accounts} ('{FIRM}', NULL, '2010', 'PF Payable', 'Liability'), "
                     f"('{OTHER}', NULL, '2011', 'Deposits', 'Liability')").returncode == 0
    for _ in range(2):
        assert _run(db, False).returncode == 0
    held = _one(db, "SELECT string_agg(firm_id::text || ' ' || account_code, ',' ORDER BY firm_id) FROM chart_of_accounts WHERE system_account_key = 'payroll_lwf_payable'")
    assert held == f"{FIRM} 2011,{OTHER} 2011-LWF"


def _paid(db, scheme="'lwf'", state="'MH'", status="'paid'") -> bool:
    return _psql(db, "INSERT INTO statutory_remittances (firm_id, client_id, scheme, wage_month, state, status, submitted_on, paid_on, amount_paise) VALUES "
                     f"('{FIRM}', '{CLIENT}', {scheme}, '2026-06', {state}, {status}, '2026-07-10', "
                     f"CASE WHEN {status} = 'paid' THEN DATE '2026-07-10' END, 10000)").returncode == 0


def test_a_payment_to_a_board_names_its_state_and_is_paid(db):
    assert not _paid(db, state="NULL") and not _paid(db, status="'submitted'")
    assert _paid(db) and _paid(db, state="'KA'"), "one for each State in the month"
    assert _paid(db, "'esic'", "NULL") and _paid(db, "'professional_tax'", "'MH'") and not _paid(db, "'esic'", "'MH'"), "the others are as they were"


def test_the_rollback_keeps_an_amount_somebody_was_paid_by(db):
    assert _psql(db, "UPDATE payroll_slips SET lwf_employee_paise = 2500, lwf_employer_paise = 7500").returncode == 0
    refused = _run(db, True)
    assert refused.returncode != 0 and "cannot be rolled back" in refused.stderr
    assert _psql(db, "UPDATE payroll_slips SET lwf_employee_paise = 0, lwf_employer_paise = 0").returncode == 0 and _paid(db)
    assert _run(db, True).returncode != 0, "a payment"
    assert _psql(db, "DELETE FROM statutory_remittances").returncode == 0
    done = _run(db, True)
    assert done.returncode == 0, done.stderr
    assert _one(db, "SELECT count(*) FROM information_schema.columns WHERE column_name LIKE '%lwf%' AND table_schema = 'public'") == "0"
    assert not _paid(db) and _paid(db, "'professional_tax'", "'MH'")

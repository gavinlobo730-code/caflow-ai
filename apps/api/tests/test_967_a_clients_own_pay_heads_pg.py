"""Migration 967 on real PostgreSQL: a client's own pay heads, what a person has of them, and what a payslip keeps (POST-A-086).

WHAT IS PROVEN HERE: a head is one of the kinds the law names for its side and a deduction is never a wage; one name a client; a person's amount is above nil, from a
real month, and once a month a head; a head of another firm's client is refused; a signed-in session reaches neither table; every chart gets the ledger once; the
migration runs twice, and the rollback refuses while a payslip holds an amount.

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

FIRM, OTHER = "96700000-0000-0000-0000-0000000000f1", "96700000-0000-0000-0000-0000000000f2"
CLIENT, THEIRS = "96700000-0000-0000-0000-0000000000c1", "96700000-0000-0000-0000-0000000000c2"
EMP, HEAD, RUN = "96700000-0000-0000-0000-0000000000e1", "96700000-0000-0000-0000-0000000000a1", "96700000-0000-0000-0000-0000000000b1"


def _file(rollback: bool) -> Path:
    return next(p for p in sorted(MIGRATIONS.glob("967_*.sql")) if ("rollback" in p.name) == rollback)


def _psql(dsn: str, sql: str, tuples: bool = False) -> subprocess.CompletedProcess:
    args = ["psql", dsn, "-X", "-q", "-v", "ON_ERROR_STOP=1"] + (["-tA"] if tuples else [])
    return subprocess.run(args + ["-c", sql], capture_output=True, text=True)


def _run(dsn: str, rollback: bool) -> subprocess.CompletedProcess:
    return subprocess.run(["psql", dsn, "-X", "-q", "-v", "ON_ERROR_STOP=1", "-f", str(_file(rollback))], capture_output=True, text=True)


@pytest.fixture()
def db(pg_template):
    admin = _ADMIN.strip()
    name = f"m967_{uuid.uuid4().hex[:12]}"
    admin_dsn = f"{admin} dbname=postgres"
    if _psql(admin_dsn, f'CREATE DATABASE "{name}" TEMPLATE "{pg_template.name}";').returncode != 0:
        pytest.skip("could not create throwaway db")
    dsn = f"{admin} dbname={name}"
    try:
        assert _file(False).name not in pg_template.failed, "migration 967 did not apply, so everything below would pass vacuously"
        seed = _psql(dsn, f"""
            INSERT INTO firms (id, name, email) VALUES ('{FIRM}', 'F967', 'f967@t.in'), ('{OTHER}', 'G967', 'g967@t.in');
            INSERT INTO clients (id, firm_id, client_name, legal_name, entity_type, financial_year_start) VALUES
              ('{CLIENT}', '{FIRM}', 'C', 'C', 'Private Limited', '2026-04-01'), ('{THEIRS}', '{OTHER}', 'D', 'D', 'Private Limited', '2026-04-01');
            INSERT INTO payroll_employees (id, firm_id, client_id, name) VALUES ('{EMP}', '{FIRM}', '{CLIENT}', 'Asha');
            INSERT INTO payroll_runs (id, firm_id, client_id, month, status) VALUES ('{RUN}', '{FIRM}', '{CLIENT}', '2026-10', 'draft');
            INSERT INTO chart_of_accounts (firm_id, client_id, account_code, account_name, account_type) VALUES
              ('{FIRM}', NULL, '2012', 'Something else', 'Liability'), ('{OTHER}', NULL, '2001', 'Trade Payables', 'Liability');
        """)
        assert seed.returncode == 0, seed.stderr
        yield dsn
    finally:
        _psql(admin_dsn, f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE);')


def _one(dsn: str, sql: str) -> str:
    r = _psql(dsn, sql, tuples=True)
    assert r.returncode == 0, r.stderr
    return r.stdout.strip()


def _insert(dsn: str, table: str, row: dict) -> subprocess.CompletedProcess:
    return _psql(dsn, f"INSERT INTO public.{table} ({', '.join(row)}) VALUES ({', '.join(row.values())});")


def _head(dsn: str, **over: str) -> subprocess.CompletedProcess:
    return _insert(dsn, "payroll_pay_heads", {"id": f"'{HEAD}'", "firm_id": f"'{FIRM}'", "client_id": f"'{CLIENT}'", "name": "'Shift allowance'", "side": "'earning'",
                                              "nature": "'regular'", "esi_wages": "true", **over})


def _amount(dsn: str, **over: str) -> subprocess.CompletedProcess:
    return _insert(dsn, "payroll_employee_pay_heads", {"firm_id": f"'{FIRM}'", "client_id": f"'{CLIENT}'", "employee_id": f"'{EMP}'", "head_id": f"'{HEAD}'",
                                                       "amount_paise": "500000", "from_month": "'2026-10'", **over})


@pytest.mark.parametrize("over, named", [
    ({"nature": "'amenity'"}, "payroll_pay_heads_nature"), ({"side": "'deduction'", "nature": "'regular'", "esi_wages": "false"}, "payroll_pay_heads_nature"),
    ({"side": "'deduction'", "nature": "'amenity'"}, "payroll_pay_heads_a_deduction_is_not_wages"), ({"taxable": "false"}, "payroll_pay_heads_what_is_not_salary"),
    ({"name": "'x'"}, "payroll_pay_heads_name"), ({"client_id": f"'{THEIRS}'"}, "")])
def test_a_head_that_cannot_be_is_not_stored(db, over, named):
    refused = _head(db, **over)
    assert refused.returncode != 0 and named in refused.stderr


def test_the_natures_the_database_takes_are_the_ones_the_product_offers(db):
    from domain.payroll import pay_heads
    for side, natures in pay_heads.NATURES.items():
        for i, key in enumerate(natures):
            r = _head(db, id="gen_random_uuid()", name=f"'{side} {i}'", side=f"'{side}'", nature=f"'{key}'", esi_wages="false")
            assert r.returncode == 0, (side, key, r.stderr)


def test_one_name_a_client_whatever_its_capitals(db):
    assert _head(db).returncode == 0
    assert "uq_payroll_pay_heads_name" in _head(db, id="gen_random_uuid()", name="'SHIFT allowance'").stderr


@pytest.mark.parametrize("over, named", [
    ({"amount_paise": "0"}, "payroll_employee_pay_heads_amount"), ({"from_month": "'2026-13'"}, "payroll_employee_pay_heads_from"),
    ({"last_month": "'2026-09'"}, "payroll_employee_pay_heads_last"), ({"client_id": f"'{THEIRS}'"}, "")])
def test_an_amount_that_cannot_be_is_not_stored(db, over, named):
    assert _head(db).returncode == 0
    refused = _amount(db, **over)
    assert refused.returncode != 0 and named in refused.stderr


def test_a_person_has_one_amount_of_a_head_from_a_month(db):
    assert _head(db).returncode == 0 and _amount(db).returncode == 0
    assert "payroll_employee_pay_heads_one_from_a_month" in _amount(db, amount_paise="1").stderr
    assert _amount(db, from_month="'2026-11'").returncode == 0


def test_a_signed_in_session_reaches_neither_table(db):
    for table in ("payroll_pay_heads", "payroll_employee_pay_heads"):
        for verb in ("SELECT", "INSERT", "UPDATE", "DELETE"):
            assert _one(db, f"SELECT has_table_privilege('authenticated', 'public.{table}', '{verb}')") == "f"
            assert _one(db, f"SELECT has_table_privilege('service_role', 'public.{table}', '{verb}')") == "t"
        assert _one(db, f"SELECT relrowsecurity FROM pg_class WHERE oid = 'public.{table}'::regclass") == "t"


def test_every_chart_gets_the_ledger_once_and_a_taken_code_is_left_alone(db):
    for _ in range(2):
        r = _run(db, rollback=False)
        assert r.returncode == 0, r.stderr
    assert _one(db, f"SELECT string_agg(firm_id::text || ' ' || account_code, ',' ORDER BY firm_id) FROM chart_of_accounts "
                    f"WHERE system_account_key = 'payroll_own_deductions_payable' AND firm_id IN ('{FIRM}', '{OTHER}')") == f"{FIRM} 2012-DED,{OTHER} 2012"


def test_the_rollback_refuses_while_a_payslip_holds_an_amount(db):
    slip = _insert(db, "payroll_slips", {"run_id": f"'{RUN}'", "employee_id": f"'{EMP}'", "gross_paise": "100", "net_paise": "50", "own_deductions_paise": "50",
                                         "own_heads": """'[{"name": "Canteen"}]'"""})
    assert slip.returncode == 0, slip.stderr
    assert "cannot be rolled back" in _run(db, rollback=True).stderr
    assert _psql(db, "UPDATE public.payroll_slips SET own_taxable_paise = 1").returncode != 0, "more taxable than was earned"
    assert _psql(db, "DELETE FROM public.payroll_slips").returncode == 0
    # A head's formula hangs from the head (POST-B-153), so its own migration comes off first.
    formula = _psql(db, (MIGRATIONS / "994_a_clients_own_pay_head_may_be_worked_out_by_a_formula_rollback.sql").read_text(encoding="utf-8"))
    assert formula.returncode == 0, formula.stderr
    for _ in range(2):
        r = _run(db, rollback=True)
        assert r.returncode == 0 or "does not exist" in r.stderr, r.stderr
    assert _one(db, "SELECT to_regclass('public.payroll_pay_heads') IS NULL AND to_regclass('public.payroll_employee_pay_heads') IS NULL") == "t"

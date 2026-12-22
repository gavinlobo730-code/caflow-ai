"""Migration 861 on real PostgreSQL (POST-A-666, POST-A-768, POST-B-165).

WHAT IS PROVEN HERE
    * a dismissal for sexual harassment is a ground from 21-11-2025 and not a day before; a law is recorded for 2025-26 and no other year;
    * a payslip's other wage needs the reading it is the other of, and an overtime payment can be recorded;
    * a declared wage month has no run and no members; one still pending has no dates, and a return prepared here is never pending;
    * the migration runs twice, its rollback refuses while a row needs it and otherwise puts the earlier checks back (the negative control).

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

P = "86100000-0000-0000-0000-0000000000"
FIRM, CLIENT, EMPLOYEE, RUN, USER_ID, USER_AUTH = f"{P}f1", f"{P}c1", f"{P}e1", f"{P}a1", f"{P}b1", f"{P}b2"


def _file(rollback: bool) -> Path:
    return next(p for p in sorted(MIGRATIONS.glob("861_*.sql")) if ("rollback" in p.name) == rollback)


def _psql(dsn: str, sql: str, tuples: bool = False) -> subprocess.CompletedProcess:
    args = ["psql", dsn, "-X", "-q", "-v", "ON_ERROR_STOP=1"] + (["-tA"] if tuples else [])
    return subprocess.run(args + ["-c", sql], capture_output=True, text=True)


def _run_file(dsn: str, path: Path) -> subprocess.CompletedProcess:
    return subprocess.run(["psql", dsn, "-X", "-q", "-v", "ON_ERROR_STOP=1", "-f", str(path)], capture_output=True, text=True)


@pytest.fixture()
def db(pg_template):
    admin = _ADMIN.strip()
    name = f"m861_{uuid.uuid4().hex[:12]}"
    if _psql(f"{admin} dbname=postgres", f'CREATE DATABASE "{name}" TEMPLATE "{pg_template.name}";').returncode != 0:
        pytest.skip("could not create throwaway db")
    dsn = f"{admin} dbname={name}"
    try:
        assert _file(False).name not in pg_template.failed, "migration 861 did not apply, so everything below would pass vacuously"
        seed = _psql(dsn, f"""
            INSERT INTO auth.users (id, email) VALUES ('{USER_AUTH}', 'p861@t.in');
            INSERT INTO firms (id, name, email) VALUES ('{FIRM}', 'F861', 'f861@t.in');
            INSERT INTO users (id, firm_id, auth_user_id, email, full_name, role, is_active)
              VALUES ('{USER_ID}', '{FIRM}', '{USER_AUTH}', 'p861@t.in', 'Partner', 'Partner', true);
            INSERT INTO clients (id, firm_id, client_name, entity_type, pan) VALUES ('{CLIENT}', '{FIRM}', 'C861', 'Private Limited', 'AAACA1234A');
            INSERT INTO client_payroll_settings (firm_id, client_id) VALUES ('{FIRM}', '{CLIENT}');
            INSERT INTO payroll_employees (id, firm_id, client_id, name, basic_paise) VALUES ('{EMPLOYEE}', '{FIRM}', '{CLIENT}', 'Asha', 1500000);
            INSERT INTO payroll_runs (id, firm_id, client_id, month) VALUES ('{RUN}', '{FIRM}', '{CLIENT}', '2026-08');
        """)
        assert seed.returncode == 0, seed.stderr
        yield dsn
    finally:
        _psql(f"{admin} dbname=postgres", f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE);')


def _insert(dsn: str, table: str, **values) -> subprocess.CompletedProcess:
    row = {"firm_id": FIRM, "client_id": CLIENT, **values}
    return _psql(dsn, f"INSERT INTO {table} ({', '.join(row)}) VALUES ({', '.join('NULL' if v is None else chr(39) + str(v) + chr(39) for v in row.values())});")


def _ok(r: subprocess.CompletedProcess) -> None:
    assert r.returncode == 0, r.stderr


def _refused(r: subprocess.CompletedProcess, by: str) -> None:
    assert r.returncode != 0 and by in r.stderr, r.stderr or "the row was accepted"


def _dismissal(db, on: str, year: str = "2025-26"):
    return _insert(db, "bonus_disqualifications", employee_id=EMPLOYEE, accounting_year=year, ground="conviction_for_sexual_harassment", dismissed_on=on)


def test_the_fourth_ground_is_recorded_from_the_day_the_code_commenced(db):
    _refused(_dismissal(db, "2025-11-20"), "bonus_disqualifications_ground_check")
    _ok(_dismissal(db, "2025-11-21"))


def test_a_law_is_recorded_for_the_one_year_that_has_two(db):
    _refused(_insert(db, "bonus_declarations", accounting_year="2026-27", governing_law="code_on_wages_2019"), "bonus_declarations_governing_law_check")
    _refused(_insert(db, "bonus_declarations", accounting_year="2025-26", governing_law="another"), "bonus_declarations_governing_law_check")
    _ok(_insert(db, "bonus_declarations", accounting_year="2025-26", governing_law="payment_of_bonus_act_1965"))
    _ok(_insert(db, "bonus_declarations", accounting_year="2026-27"))


def test_the_other_wage_on_a_payslip_needs_the_reading_it_is_the_other_of(db):
    def slip(**v):
        cols, vals = ", ".join(v), ", ".join(str(x) for x in v.values())
        return _psql(db, f"INSERT INTO payroll_slips (run_id, employee_id, gross_paise, net_paise, {cols}) VALUES ('{RUN}', '{EMPLOYEE}', 1, 1, {vals});")
    _refused(slip(pf_wages_other_reading_paise=100), "payroll_slips_pf_wages_other_reading_check")
    _refused(slip(pf_wages_employer_pf_counted="false", pf_wages_other_reading_paise=-1), "payroll_slips_pf_wages_other_reading_check")
    _ok(slip(pf_wages_employer_pf_counted="false", pf_wages_other_reading_paise=1590000))


def _month(db, **over):
    values = {"wage_month": "2026-05", "return_type": "regular", "status": "approved", "submitted_on": "2026-06-12", "approved_on": "2026-06-12",
              "members": "[]", "declared_kind": "run_elsewhere"}
    return _insert(db, "epfo_ecr_filings", **{**values, **over})


@pytest.mark.parametrize("over, by", [
    ({"run_id": RUN}, "epfo_ecr_filings_declared_kind_check"),
    ({"members": '[{"uan": "1"}]'}, "epfo_ecr_filings_declared_kind_check"),
    ({"return_type": "revised"}, "epfo_ecr_filings_declared_kind_check"),
    ({"status": "submitted"}, "epfo_ecr_filings_declared_kind_check"),
    ({"declared_kind": "holiday"}, "epfo_ecr_filings_declared_kind_check"),
    ({"status": "pending"}, "epfo_ecr_filings_pending_is_declared"),
    ({"status": "pending", "submitted_on": None, "approved_on": None, "declared_kind": None}, "epfo_ecr_filings_pending_is_declared"),
    ({"submitted_on": None, "approved_on": None}, "epfo_ecr_filings"),
])
def test_what_a_declared_month_may_not_be(db, over, by):
    _refused(_month(db, **over), by)


def test_a_declared_month_is_done_or_pending(db):
    _ok(_month(db))
    _ok(_month(db, wage_month="2026-06", status="pending", submitted_on=None, approved_on=None, declared_kind="no_employees"))


def test_it_runs_twice_refuses_its_rollback_while_in_use_and_otherwise_puts_the_earlier_checks_back(db):
    _ok(_run_file(db, _file(False)))
    _ok(_month(db))
    _refused(_run_file(db, _file(True)), "migration 861 is in use")
    _ok(_psql(db, "DELETE FROM epfo_ecr_filings;"))
    _ok(_run_file(db, _file(True)))
    left = _psql(db, "SELECT count(*) FROM information_schema.columns WHERE table_schema = 'public' AND column_name IN "
                     "('governing_law', 'employer_pf_in_half_test', 'pf_wages_employer_pf_counted', 'pf_wages_other_reading_paise', 'declared_kind') "
                     "AND table_name IN ('bonus_declarations', 'client_payroll_settings', 'payroll_slips', 'epfo_ecr_filings');", tuples=True)
    assert left.stdout.strip() == "0"
    _refused(_dismissal(db, "2025-12-01"), "bonus_disqualifications_ground_check")
    _refused(_insert(db, "payroll_one_time_earnings", employee_id=EMPLOYEE, month="2026-08-01", kind="overtime", amount_paise=100, pf_wages=False, esi_wages=False, taxable=True), "payroll_one_time_earning_kind_is_known")
    _ok(_run_file(db, _file(False)))
    _ok(_insert(db, "payroll_one_time_earnings", employee_id=EMPLOYEE, month="2026-08-01", kind="overtime", amount_paise=100, pf_wages=False, esi_wages=False, taxable=True))

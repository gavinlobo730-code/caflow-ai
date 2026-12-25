"""Migration 901 on real Postgres: the other-employer salary table holds what the API validates, several employers per employee and
year, no privilege for a signed-in session, and the slip keeps what its tax was computed with (POST-A-084)."""
from __future__ import annotations

import os
import shutil
import subprocess
import uuid

import pytest

_ADMIN = os.environ.get("HARNESS_PG")
pytestmark = pytest.mark.skipif(not _ADMIN or not shutil.which("psql"), reason="needs HARNESS_PG and psql on PATH")

FIRM = "90100000-0000-0000-0000-000000000001"
CLIENT = "90100000-0000-0000-0000-0000000000c1"
EMP = "90100000-0000-0000-0000-0000000000e1"
T = "public.payroll_other_employer_salary"


def _psql(dsn, sql):
    return subprocess.run(["psql", dsn, "-v", "ON_ERROR_STOP=1", "-X", "-tA", "-c", sql], capture_output=True, text=True)


@pytest.fixture()
def db(pg_template):
    admin = _ADMIN.strip()
    name = f"c5_oe901_{uuid.uuid4().hex[:12]}"
    if _psql(f"{admin} dbname=postgres", f'CREATE DATABASE "{name}" TEMPLATE "{pg_template.name}";').returncode != 0:
        pytest.skip("could not create throwaway db")
    dsn = f"{admin} dbname={name}"
    try:
        seed = _psql(dsn, f"""
          INSERT INTO firms (id, name, email) VALUES ('{FIRM}', 'F', 'f@t.in');
          INSERT INTO clients (id, firm_id, client_name, entity_type) VALUES ('{CLIENT}', '{FIRM}', 'C', 'Proprietorship');
          INSERT INTO payroll_employees (id, firm_id, client_id, name, status) VALUES ('{EMP}', '{FIRM}', '{CLIENT}', 'Asha', 'active');""")
        assert seed.returncode == 0, seed.stderr
        yield dsn
    finally:
        _psql(f"{admin} dbname=postgres", f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE);')


def _row(**o):
    v = dict(fy="2026-27", name="Old Co", tan="NULL", begun="2026-04-01", ended="2026-09-30", salary=6000000, tds=120000, pt=120000,
             furnished="2026-10-05", proofs="'[]'")
    v.update(o)
    tan = v["tan"] if v["tan"] == "NULL" else f"'{v['tan']}'"
    return (f"INSERT INTO {T} (firm_id, client_id, employee_id, financial_year, employer_name, employer_tan, period_from, period_to, "
            f"salary_paise, tds_paise, professional_tax_paise, furnished_on, proof_attachments) VALUES ('{FIRM}','{CLIENT}','{EMP}',"
            f"'{v['fy']}','{v['name']}',{tan},'{v['begun']}','{v['ended']}',{v['salary']},{v['tds']},{v['pt']},'{v['furnished']}',"
            f"{v['proofs']}::jsonb);")


def test_an_employee_may_report_more_than_one_other_employer_in_a_year(db):
    assert _psql(db, _row()).returncode == 0
    assert _psql(db, _row(name="Older Co", begun="2026-04-01", ended="2026-06-30")).returncode == 0
    assert _psql(db, _row(tan="MUMA12345B")).returncode == 0
    assert _psql(db, f"SELECT count(*) FROM {T}").stdout.strip() == "3"


@pytest.mark.parametrize("bad,constraint", [
    (dict(fy="2026"), "payroll_other_employer_salary_fy_label"),
    (dict(name="  "), "payroll_other_employer_salary_name"),
    (dict(tan="MUMA1234"), "payroll_other_employer_salary_tan"),
    (dict(begun="2026-09-30", ended="2026-04-01"), "payroll_other_employer_salary_period"),
    (dict(begun="2026-03-01"), "payroll_other_employer_salary_in_the_year"),
    (dict(ended="2027-04-01"), "payroll_other_employer_salary_in_the_year"),
    (dict(furnished="2027-04-01"), "payroll_other_employer_salary_in_the_year"),
    (dict(salary=0, tds=0, pt=0), "payroll_other_employer_salary_amounts"),
    (dict(tds=-1), "payroll_other_employer_salary_amounts"),
    (dict(tds=5900000, pt=200000), "payroll_other_employer_salary_amounts"),
    (dict(proofs="'{}'"), "payroll_other_employer_salary_proofs"),
])
def test_what_the_table_cannot_hold(db, bad, constraint):
    r = _psql(db, _row(**bad))
    assert r.returncode != 0 and constraint in r.stderr


def test_a_signed_in_session_holds_no_privilege_and_the_service_role_all_four(db):
    for role in ("authenticated", "anon"):
        for verb in ("SELECT", "INSERT", "UPDATE", "DELETE"):
            assert _psql(db, f"SELECT has_table_privilege('{role}', '{T}', '{verb}')").stdout.strip() == "f"
    for verb in ("SELECT", "INSERT", "UPDATE", "DELETE"):
        assert _psql(db, f"SELECT has_table_privilege('service_role', '{T}', '{verb}')").stdout.strip() == "t"


def test_row_security_is_on_with_the_policies_every_client_table_carries(db):
    assert _psql(db, f"SELECT relrowsecurity FROM pg_class WHERE oid = '{T}'::regclass").stdout.strip() == "t"
    names = _psql(db, f"SELECT string_agg(polname, ',' ORDER BY polname) FROM pg_policy WHERE polrelid = '{T}'::regclass").stdout.strip()
    assert names == ("payroll_other_employer_salary_assignment_scope,payroll_other_employer_salary_firm_isolation,"
                     "payroll_other_employer_salary_internal_partner_only,payroll_other_employer_salary_ro_delete,"
                     "payroll_other_employer_salary_ro_insert,payroll_other_employer_salary_ro_update")


def test_deleting_the_employee_takes_the_record_with_it(db):
    assert _psql(db, _row()).returncode == 0
    assert _psql(db, f"DELETE FROM payroll_employees WHERE id = '{EMP}'").returncode == 0
    assert _psql(db, f"SELECT count(*) FROM {T}").stdout.strip() == "0"


def test_a_client_of_another_firm_is_refused(db):
    other = "90100000-0000-0000-0000-000000000002"
    assert _psql(db, f"INSERT INTO firms (id, name, email) VALUES ('{other}', 'G', 'g@t.in');").returncode == 0
    r = _psql(db, _row().replace(f"'{FIRM}','{CLIENT}'", f"'{other}','{CLIENT}'"))
    assert r.returncode != 0, "a row may not name a client of another firm (guard_client_firm)"


def test_the_slip_keeps_what_its_tax_was_computed_with(db):
    cols = _psql(db, """SELECT string_agg(column_name || ':' || is_nullable || ':' || coalesce(column_default, '-'), ',' ORDER BY column_name)
                        FROM information_schema.columns WHERE table_schema = 'public' AND table_name = 'payroll_slips'
                        AND column_name IN ('other_employer_salary_in_tds_estimate_paise', 'other_employer_tds_credited_paise',
                                            'tds_with_other_employer_paise', 'tds_on_own_salary_alone_paise')""").stdout.strip()
    assert cols == ("other_employer_salary_in_tds_estimate_paise:NO:0,other_employer_tds_credited_paise:NO:0,"
                    "tds_on_own_salary_alone_paise:YES:-,tds_with_other_employer_paise:YES:-")
    con = _psql(db, "SELECT convalidated FROM pg_constraint WHERE conname = 'payroll_slips_other_employer_figures_check'").stdout.strip()
    assert con == "t"

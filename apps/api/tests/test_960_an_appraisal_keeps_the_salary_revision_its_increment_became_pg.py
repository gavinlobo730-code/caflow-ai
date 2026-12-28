"""Migration 960 on a real database: which salary revision an appraisal's increment became (POST-A-589).

WHAT ONLY POSTGRES CAN PROVE: the column names a real revision; one revision is one appraisal's; deleting the revision (or its employee) leaves the appraisal
uncarried and keeps it; the table is still closed to a signed-in session; the migration runs twice and its rollback removes the column.

Runs only when HARNESS_PG is set + psql on PATH; skips in the mock-mode job.
"""
from __future__ import annotations

import os
import shutil
import uuid
from pathlib import Path

import pytest

from tests.test_830_a_team_member_has_one_appraisal_a_year_pg import ASHA, FIRM, PARTNER, _psql, _run, dsn  # noqa: F401 - the seeded database

API_ROOT = Path(__file__).resolve().parents[1]
MIGRATION = next(p for p in API_ROOT.glob("migrations/960_*.sql") if not p.name.endswith("_rollback.sql"))
ROLLBACK = next(API_ROOT.glob("migrations/960_*_rollback.sql"))
pytestmark = pytest.mark.skipif(not os.environ.get("HARNESS_PG") or shutil.which("psql") is None, reason="requires HARNESS_PG + psql")

PRACTICE, EMPLOYEE, REVISION = (f"96000000-0000-0000-0000-00000000000{n}" for n in "123")


def _one(db: str, sql: str) -> str:
    r = _psql(db, sql, tuples=True)
    assert r.returncode == 0, r.stderr
    return r.stdout.strip()


@pytest.fixture()
def carried(dsn):  # noqa: F811
    r = _psql(dsn, f"""
        INSERT INTO clients (id, firm_id, client_name, entity_type, is_internal) VALUES ('{PRACTICE}', '{FIRM}', 'Our practice', 'Partnership', true);
        UPDATE firms SET internal_client_id = '{PRACTICE}' WHERE id = '{FIRM}';
        INSERT INTO payroll_employees (id, firm_id, client_id, name, basic_paise, staff_user_id)
             VALUES ('{EMPLOYEE}', '{FIRM}', '{PRACTICE}', 'Asha', 4000000, '{ASHA}');
        INSERT INTO payroll_salary_revisions (id, firm_id, client_id, employee_id, effective_from, basic_paise)
             VALUES ('{REVISION}', '{FIRM}', '{PRACTICE}', '{EMPLOYEE}', '2027-04-01', 4400000);
        INSERT INTO team_appraisals (firm_id, member_id, financial_year, rating, decided_by, increment_monthly_paise, increment_effective_from, salary_revision_id)
             VALUES ('{FIRM}', '{ASHA}', '2026-27', 4, '{PARTNER}', 400000, '2027-04-01', '{REVISION}');""")
    assert r.returncode == 0, r.stderr
    return dsn


def test_a_revision_is_one_appraisals_and_must_exist(carried):
    twice = _psql(carried, f"INSERT INTO team_appraisals (firm_id, member_id, financial_year, rating, decided_by, salary_revision_id) "
                           f"VALUES ('{FIRM}', '{ASHA}', '2027-28', 4, '{PARTNER}', '{REVISION}');")
    assert twice.returncode != 0 and "uq_team_appraisals_salary_revision" in twice.stderr
    nowhere = _psql(carried, f"UPDATE team_appraisals SET salary_revision_id = '{uuid.uuid4()}';")
    assert nowhere.returncode != 0 and "foreign key" in nowhere.stderr


@pytest.mark.parametrize("gone", [f"DELETE FROM payroll_salary_revisions WHERE id = '{REVISION}'", f"DELETE FROM payroll_employees WHERE id = '{EMPLOYEE}'"])
def test_a_revision_deleted_leaves_the_appraisal_and_uncarried(carried, gone):
    assert _psql(carried, gone + ";").returncode == 0
    assert _one(carried, "SELECT rating, salary_revision_id IS NULL FROM team_appraisals") == "4|t"


def test_one_employee_has_one_revision_a_day(carried):
    """What stops two clicks from adding the increment twice is this key, which the service turns into a sentence."""
    again = _psql(carried, f"INSERT INTO payroll_salary_revisions (firm_id, client_id, employee_id, effective_from, basic_paise) "
                           f"VALUES ('{FIRM}', '{PRACTICE}', '{EMPLOYEE}', '2027-04-01', 1);")
    assert again.returncode != 0 and "duplicate key" in again.stderr


def test_the_table_is_still_the_apis_alone_and_the_migration_runs_twice_and_back(carried):
    _run(carried, MIGRATION)
    for verb in ("SELECT", "INSERT", "UPDATE", "DELETE"):
        assert _one(carried, f"SELECT has_table_privilege('authenticated', 'public.team_appraisals', '{verb}')") == "f"
    _run(carried, ROLLBACK)
    _run(carried, ROLLBACK)
    assert _one(carried, "SELECT count(*) FROM information_schema.columns WHERE table_name = 'team_appraisals' AND column_name = 'salary_revision_id'") == "0"
    assert _one(carried, "SELECT count(*) FROM payroll_salary_revisions") == "1"
    _run(carried, MIGRATION)

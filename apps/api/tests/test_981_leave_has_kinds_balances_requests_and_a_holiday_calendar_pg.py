"""Migration 981 on real PostgreSQL: a client's kinds of leave, balances, requests and holidays, and half days on the attendance sheet (POST-B-154).

WHAT IS PROVEN HERE: the kinds, days and decisions the product writes are the ones the database takes; two live requests of one person never cover the same half day,
also when both are asked for at once; the sheet still adds up with half days and the new column; a signed-in session reaches none of the five tables; it runs twice and
the rollback refuses while leave is recorded and otherwise puts whole days back.

Runs only when HARNESS_PG is set and psql is on PATH, like every *_pg test.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import threading
import uuid
from pathlib import Path

import pytest

from domain.payroll import attendance, leave
from tests.pg_race import wait_until_a_session_sleeps

MIGRATIONS = Path(__file__).resolve().parents[1] / "migrations"
_ADMIN = os.environ.get("HARNESS_PG")

pytestmark = pytest.mark.skipif(not _ADMIN or shutil.which("psql") is None, reason="needs HARNESS_PG and psql on PATH")

FIRM, CLIENT, EMP, EMP2, KIND, RUN = (f"98100000-0000-0000-0000-0000000000{x}" for x in ("f1", "c1", "e1", "e2", "a1", "b1"))
TABLES = ("payroll_leave_settings", "payroll_leave_kinds", "payroll_leave_holidays", "payroll_leave_openings", "payroll_leave_requests")


def _file(rollback: bool) -> Path:
    return next(p for p in sorted(MIGRATIONS.glob("981_*.sql")) if ("rollback" in p.name) == rollback)


def _psql(dsn: str, sql: str, tuples: bool = False) -> subprocess.CompletedProcess:
    return subprocess.run(["psql", dsn, "-X", "-q", "-v", "ON_ERROR_STOP=1"] + (["-tA"] if tuples else []) + ["-c", sql], capture_output=True, text=True)


def _run(dsn: str, rollback: bool) -> subprocess.CompletedProcess:
    return subprocess.run(["psql", dsn, "-X", "-q", "-v", "ON_ERROR_STOP=1", "-f", str(_file(rollback))], capture_output=True, text=True)


@pytest.fixture()
def db(pg_template):
    admin = _ADMIN.strip()
    name = f"m981_{uuid.uuid4().hex[:12]}"
    admin_dsn = f"{admin} dbname=postgres"
    if _psql(admin_dsn, f'CREATE DATABASE "{name}" TEMPLATE "{pg_template.name}";').returncode != 0:
        pytest.skip("could not create throwaway db")
    dsn = f"{admin} dbname={name}"
    try:
        assert _file(False).name not in pg_template.failed, "migration 981 did not apply, so everything below would pass vacuously"
        seed = _psql(dsn, f"""
            INSERT INTO firms (id, name, email) VALUES ('{FIRM}', 'F981', 'f981@t.in');
            INSERT INTO clients (id, firm_id, client_name, entity_type, pan) VALUES ('{CLIENT}', '{FIRM}', 'C981', 'Private Limited', 'AAACA1234A');
            INSERT INTO payroll_employees (id, firm_id, client_id, name, basic_paise) VALUES ('{EMP}', '{FIRM}', '{CLIENT}', 'A', 2000000), ('{EMP2}', '{FIRM}', '{CLIENT}', 'B', 2000000);
        """)
        assert seed.returncode == 0, seed.stderr
        yield dsn
    finally:
        _psql(admin_dsn, f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE);')


def _one(dsn: str, sql: str) -> str:
    r = _psql(dsn, sql, tuples=True)
    assert r.returncode == 0, r.stderr
    return r.stdout.strip()


def _insert(table: str, row: dict) -> str:
    row = {"firm_id": f"'{FIRM}'", "client_id": f"'{CLIENT}'", **row}
    return f"INSERT INTO {table} ({', '.join(row)}) VALUES ({', '.join(str(v) for v in row.values())})"


def _kind(db, **over) -> subprocess.CompletedProcess:
    return _psql(db, _insert("payroll_leave_kinds", {"id": f"'{KIND}'", "name": "'Casual leave'", "counts_as": "'casual'", "gives": "'year'", "days": "8", "from_year": "2026", **over}))


def _asked(first: str, last: str, *, who: str = EMP, status: str = "asked", from_midday: bool = False, until_midday: bool = False, days: str = "1", **over) -> str:
    decided = {} if status == "asked" else {"decided_at": "now()", "by_day": """'[["2026-11-02", 1, 0]]'"""}
    return _insert("payroll_leave_requests", {"employee_id": f"'{who}'", "kind_id": f"'{KIND}'", "first_day": f"'{first}'", "last_day": f"'{last}'", "from_midday": from_midday,
                                              "until_midday": until_midday, "days": days, "status": f"'{status}'", **decided, **over})


def test_the_product_and_the_database_offer_the_same_choices(db):
    counts = _one(db, "SELECT pg_get_constraintdef(oid) FROM pg_constraint WHERE conname = 'payroll_leave_kinds_counts_as'")
    assert all(f"'{k}'" in counts for k in attendance.COUNTS_AS) and counts.count("::text") == len(attendance.COUNTS_AS)
    given = {"none": {"days": "NULL"}, "year": {}, "month": {"days": "1.25"}, "work": {"days": "NULL", "work_days": "20", "needs_days": "180"}}
    assert set(given) == set(leave.GIVES)
    for n, (how, columns) in enumerate(given.items()):
        assert _kind(db, id="gen_random_uuid()", name=f"'Kind {n}'", gives=f"'{how}'", **columns).returncode == 0, how


@pytest.mark.parametrize("over", [{"gives": "'work'", "days": "NULL"}, {"gives": "'year'", "days": "NULL"}, {"counts_as": "'unpaid'"}, {"carry_most": "30"}, {"carries": "true", "carry_most": "2.3"},
                                  {"name": "'x'"}, {"gives": "'none'"}, {"from_year": "26"}])
def test_a_kind_that_cannot_be_is_not_stored(db, over):
    assert _kind(db, **over).returncode != 0


def test_one_name_a_client_whatever_its_capitals(db):
    assert _kind(db).returncode == 0 and "uq_payroll_leave_kinds_name" in _kind(db, id="gen_random_uuid()", name="'CASUAL leave'").stderr


def test_two_live_leaves_of_one_person_never_cover_the_same_half_day(db):
    assert _kind(db).returncode == 0
    assert _psql(db, _asked("2026-11-02", "2026-11-04", until_midday=True, days="2.5")).returncode == 0
    for first, last, halves in (("2026-11-03", "2026-11-03", {}), ("2026-11-04", "2026-11-06", {}), ("2026-10-30", "2026-11-02", {}), ("2026-11-01", "2026-11-30", {})):
        assert "LEAVE_OVERLAPS" in _psql(db, _asked(first, last, **halves)).stderr, first
    assert _psql(db, _asked("2026-11-04", "2026-11-05", from_midday=True)).returncode == 0          # the other half of the 4th
    assert _psql(db, _asked("2026-11-03", "2026-11-03", who=EMP2)).returncode == 0                  # another person
    assert _psql(db, _asked("2026-11-03", "2026-11-03", status="refused")).returncode == 0          # one that is over takes no day
    assert "LEAVE_OVERLAPS" in _psql(db, "UPDATE payroll_leave_requests SET status = 'asked' WHERE status = 'refused'").stderr


def test_two_requests_for_one_day_at_the_same_instant_leave_one(db):
    assert _kind(db).returncode == 0
    said: dict[str, subprocess.CompletedProcess] = {}

    def first():
        said["first"] = _psql(db, f"BEGIN; {_asked('2026-11-10', '2026-11-10')}; SELECT pg_sleep(4); COMMIT;")

    slow = threading.Thread(target=first)
    slow.start()
    wait_until_a_session_sleeps(db)
    said["second"] = _psql(db, _asked("2026-11-10", "2026-11-11", days="2"))
    slow.join()
    assert said["first"].returncode == 0 and "LEAVE_OVERLAPS" in said["second"].stderr
    assert _one(db, "SELECT count(*) FROM payroll_leave_requests") == "1"


@pytest.mark.parametrize("over", [{"days": "0"}, {"days": "1.3"}, {"unpaid_days": "2"}, {"status": "approved", "by_day": "'[]'"}, {"status": "approved", "decided_at": "NULL"}, {"status": "maybe"}])
def test_a_request_that_cannot_be_is_not_stored(db, over):
    assert _kind(db).returncode == 0 and _psql(db, _asked("2026-11-02", "2026-11-02", **over)).returncode != 0
    assert _psql(db, _asked("2026-12-31", "2027-01-01")).returncode != 0 and _psql(db, _asked("2026-11-02", "2026-11-02", from_midday=True, until_midday=True)).returncode != 0


def _sheet(db, **over) -> subprocess.CompletedProcess:
    row = {"firm_id": f"'{FIRM}'", "employee_id": f"'{EMP}'", "month": "11", "year": "2026", "working_days": "25", "days_present": "22.5", "casual_leaves": "1.5", "other_leaves": "1", **over}
    return _psql(db, f"INSERT INTO attendance ({', '.join(row)}) VALUES ({', '.join(row.values())})")


def test_the_sheet_takes_half_days_and_still_adds_up(db):
    assert _sheet(db, days_present="23").returncode != 0 and _sheet(db, days_present="22.3", casual_leaves="1.7").returncode != 0 and _sheet(db).returncode == 0
    assert _one(db, "SELECT days_present || ' ' || casual_leaves || ' ' || other_leaves FROM attendance") == "22.5 1.5 1.0"


def test_nobody_reports_to_themself_and_a_colleague_who_goes_leaves_nobody_deciding(db):
    assert "does_not_report_to_themself" in _psql(db, f"UPDATE payroll_employees SET reports_to_employee_id = id WHERE id = '{EMP}'").stderr
    assert _psql(db, f"UPDATE payroll_employees SET reports_to_employee_id = '{EMP2}' WHERE id = '{EMP}'").returncode == 0
    assert _psql(db, f"DELETE FROM payroll_employees WHERE id = '{EMP2}'").returncode == 0
    assert _one(db, f"SELECT reports_to_employee_id IS NULL FROM payroll_employees WHERE id = '{EMP}'") == "t"


def test_a_signed_in_session_reaches_none_of_the_tables(db):
    for table in TABLES:
        for verb in ("SELECT", "INSERT", "UPDATE", "DELETE"):
            assert _one(db, f"SELECT has_table_privilege('authenticated', 'public.{table}', '{verb}') OR has_table_privilege('anon', 'public.{table}', '{verb}')") == "f", (table, verb)
            assert _one(db, f"SELECT has_table_privilege('service_role', 'public.{table}', '{verb}')") == "t", (table, verb)


def test_it_runs_twice_and_the_rollback_keeps_what_somebody_recorded(db):
    assert _run(db, False).returncode == 0 and _sheet(db).returncode == 0
    assert "cannot be rolled back" in _run(db, True).stderr
    assert _psql(db, "UPDATE attendance SET days_present = 23, casual_leaves = 2, other_leaves = 0").returncode == 0
    done = _run(db, True)
    assert done.returncode == 0, done.stderr
    assert _one(db, "SELECT to_regclass('public.payroll_leave_requests') IS NULL AND (SELECT data_type = 'integer' FROM information_schema.columns "
                    "WHERE table_schema = 'public' AND table_name = 'attendance' AND column_name = 'days_present')") == "t"

"""Migration 802: each team member's work for a period, counted in the database (POST-B-344).

THE RULES UNDER TEST, against a database built from every migration
    * a task due in the period is on time, late (the day it was done read in India), done with no moment recorded, overdue on the
      day given, or open; a task outside the period or deleted is not counted; `assignee_id` wins over `assigned_to`;
    * an obligation the member prepares is filed on time, late, filed with no date, not required, overdue (moved there by hand or
      due before the day given) or open;
    * the median days an obligation waited with the member is measured where both moments are recorded, and the rest are counted;
    * minutes logged, clients carried, and late or overdue filings on the member's assigned clients;
    * a list of clients narrows every figure; the signed-in and anonymous roles cannot call it.

Runs only when HARNESS_PG is set + psql on PATH; skips in the mock-mode job.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import uuid
from pathlib import Path

import pytest

API_ROOT = Path(__file__).resolve().parents[1]
_STEM = "802_each_team_members_work_is_counted_in_the_database"
_ADMIN = os.environ.get("HARNESS_PG")

pytestmark = pytest.mark.skipif(not _ADMIN or shutil.which("psql") is None, reason="requires HARNESS_PG + psql")

FIRM = "82000000-0000-0000-0000-000000000001"
CLIENT, OTHER = "82000000-1111-0000-0000-000000000001", "82000000-1111-0000-0000-000000000002"
ME, ASHA, RAVI = ("82000000-2222-0000-0000-000000000001", "82000000-2222-0000-0000-000000000002",
                  "82000000-2222-0000-0000-000000000003")
FROM, TO, TODAY = "2026-10-01", "2026-11-30", "2026-11-15"


def _psql(dsn: str, sql: str, tuples: bool = False) -> subprocess.CompletedProcess:
    args = ["psql", dsn, "-v", "ON_ERROR_STOP=1", "-X", "-q"] + (["-tA"] if tuples else [])
    return subprocess.run(args + ["-c", sql], capture_output=True, text=True)


def _ok(dsn: str, sql: str) -> None:
    r = _psql(dsn, sql)
    assert r.returncode == 0, r.stderr


def _val(dsn: str, sql: str) -> str:
    r = _psql(dsn, sql, tuples=True)
    assert r.returncode == 0, r.stderr
    return r.stdout.strip()


def _task(title, due, *, to=ASHA, assignee=None, status="todo", done=None, deleted=False, client=CLIENT) -> str:
    q = lambda v: "NULL" if v is None else f"'{v}'"  # noqa: E731
    return (f"INSERT INTO tasks (firm_id, client_id, title, assigned_to, assignee_id, due_date, status, completed_at, deleted_at) "
            f"VALUES ('{FIRM}', '{client}', '{title}', {q(to)}, {q(assignee)}, '{due}', '{status}', {q(done)}, "
            f"{'now()' if deleted else 'NULL'});")


def _ob(kind, start, due, status, *, preparer=ASHA, assigned=None, filed=None, assigned_at=None, completed_at=None,
        client=CLIENT) -> str:
    q = lambda v: "NULL" if v is None else f"'{v}'"  # noqa: E731
    return (f"INSERT INTO compliance_records (firm_id, client_id, compliance_type, obligation_type, period_label, period_start, "
            f"period_end, due_date, status, preparer_id, assigned_to, filed_date, assigned_at, completed_at) VALUES "
            f"('{FIRM}', '{client}', 'GST', '{kind}', '{start}', '{start}', '{start}', '{due}', '{status}', {q(preparer)}, "
            f"{q(assigned)}, {q(filed)}, {q(assigned_at)}, {q(completed_at)});")


@pytest.fixture()
def dsn(pg_template):
    admin = _ADMIN.strip()
    name = f"e802_{uuid.uuid4().hex[:12]}"
    admin_dsn = f"{admin} dbname=postgres"
    if _psql(admin_dsn, f'CREATE DATABASE "{name}" TEMPLATE "{pg_template.name}";').returncode != 0:
        pytest.skip("could not create throwaway db")
    d = f"{admin} dbname={name}"
    try:
        assert f"{_STEM}.sql" not in pg_template.failed, "migration 802 did not apply, so everything below would pass vacuously"
        _ok(d, f"""
            INSERT INTO firms (id, name, email) VALUES ('{FIRM}', 'F', 'f@m802.in');
            INSERT INTO clients (id, firm_id, client_name, entity_type) VALUES ('{CLIENT}', '{FIRM}', 'C', 'Private Limited'),
                                                                               ('{OTHER}', '{FIRM}', 'O', 'Private Limited');
            INSERT INTO users (id, firm_id, email, full_name, role) VALUES ('{ME}', '{FIRM}', 'me@m802.in', 'Me', 'Partner'),
                ('{ASHA}', '{FIRM}', 'asha@m802.in', 'Asha', 'Executive'), ('{RAVI}', '{FIRM}', 'ravi@m802.in', 'Ravi', 'Executive');
            INSERT INTO user_client_assignments (firm_id, user_id, client_id) VALUES ('{FIRM}', '{ASHA}', '{CLIENT}'),
                                                                                      ('{FIRM}', '{RAVI}', '{OTHER}');
        """ + "".join([
            _task("on time", "2026-10-10", status="completed", done="2026-10-09 10:00+05:30"),
            # 20:00 UTC on the 10th is 01:30 on the 11th in India: done late, though the UTC date is the due day.
            _task("late in India", "2026-10-10", status="completed", done="2026-10-10 20:00+00"),
            _task("done, moment unrecorded", "2026-10-20", status="completed"),
            _task("overdue", "2026-11-01"),
            _task("open", "2026-11-20", status="in_progress"),
            _task("after the period", "2026-12-05"),
            _task("deleted", "2026-10-15", deleted=True),
            _task("assignee wins", "2026-10-15", assignee=RAVI),
            _ob("GSTR1", "2026-09-01", "2026-10-11", "Filed", filed="2026-10-11"),
            _ob("GSTR3B", "2026-09-01", "2026-10-20", "Filed", filed="2026-10-25"),
            _ob("GSTR1", "2026-09-02", "2026-10-20", "Completed"),
            _ob("GSTR1", "2026-10-01", "2026-11-07", "In Progress"),
            _ob("GSTR3B", "2026-10-01", "2026-11-20", "Overdue"),
            _ob("GSTR9", "2026-10-01", "2026-11-25", "Not Started"),
            _ob("CMP08", "2026-10-01", "2026-11-10", "Not Required"),
            _ob("TDS1", "2026-08-01", "2026-12-20", "Filed", preparer=RAVI, assigned=RAVI, client=OTHER,
                assigned_at="2026-10-01 00:00+05:30", completed_at="2026-10-05 00:00+05:30", filed="2026-10-05"),
            _ob("TDS2", "2026-08-01", "2026-12-20", "Filed", preparer=RAVI, assigned=RAVI, client=OTHER,
                assigned_at="2026-10-01 00:00+05:30", completed_at="2026-10-03 00:00+05:30", filed="2026-10-03"),
            _ob("TDS3", "2026-08-01", "2026-12-20", "Filed", preparer=RAVI, assigned=RAVI, client=OTHER,
                completed_at="2026-10-04 00:00+05:30", filed="2026-10-04"),
            f"INSERT INTO time_entries (firm_id, user_id, client_id, description, started_at, duration_minutes) VALUES "
            f"('{FIRM}', '{ASHA}', '{CLIENT}', 'a', '2026-10-02 10:00+05:30', 60), "
            f"('{FIRM}', '{ASHA}', '{CLIENT}', 'b', '2026-11-30 23:00+05:30', 30), "
            f"('{FIRM}', '{ASHA}', '{CLIENT}', 'outside', '2026-12-01 00:30+05:30', 45);",
        ]))
        yield d
    finally:
        _psql(admin_dsn, f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE);')


def _figures(dsn: str, clients: str = "NULL") -> dict[str, dict]:
    out = _val(dsn, f"SELECT public.team_performance('{FIRM}', '{FROM}', '{TO}', '{TODAY}', {clients})")
    return {r["user_id"]: r for r in json.loads(out)}


def test_a_members_tasks_are_on_time_late_unrecorded_overdue_or_open(dsn):
    asha = _figures(dsn)[ASHA]
    assert (asha["tasks_due"], asha["tasks_on_time"], asha["tasks_late"], asha["tasks_done_when_unrecorded"],
            asha["tasks_overdue"], asha["tasks_open"]) == (5, 1, 1, 1, 1, 1)
    assert _figures(dsn)[RAVI]["tasks_due"] == 1, "the assignee column wins over assigned_to"


def test_a_members_filings_are_on_time_late_undated_not_required_overdue_or_open(dsn):
    asha = _figures(dsn)[ASHA]
    assert (asha["filings_due"], asha["filings_on_time"], asha["filings_late"], asha["filings_filed_undated"],
            asha["filings_not_required"], asha["filings_overdue"], asha["filings_open"]) == (7, 1, 1, 1, 1, 2, 1)


def test_how_long_work_waited_is_the_median_where_both_moments_are_recorded(dsn):
    ravi = _figures(dsn)[RAVI]
    assert (ravi["wait_measured"], ravi["wait_unmeasured"], float(ravi["wait_median_days"])) == (2, 1, 3.0)
    assert _figures(dsn)[ASHA]["wait_median_days"] is None, "nothing measured is no figure, never zero days"


def test_minutes_clients_and_late_filings_on_a_members_clients(dsn):
    f = _figures(dsn)
    assert f[ASHA]["minutes_logged"] == 90, "the entry started on 1 December in India is outside the period"
    assert (f[ASHA]["clients_carried"], f[RAVI]["clients_carried"], f[ME]["clients_carried"]) == (1, 1, 0)
    assert (f[ASHA]["client_filings_late"], f[ASHA]["client_filings_overdue"]) == (1, 2)
    assert set(f) == {ME, ASHA, RAVI} and f[ME]["tasks_due"] == 0


def test_a_list_of_clients_narrows_every_figure_and_an_empty_list_is_no_client(dsn):
    other_only = _figures(dsn, f"ARRAY['{OTHER}']::uuid[]")
    assert other_only[ASHA]["tasks_due"] == 0 and other_only[ASHA]["minutes_logged"] == 0
    assert other_only[ASHA]["clients_carried"] == 0 and other_only[RAVI]["wait_measured"] == 2
    nothing = _figures(dsn, "ARRAY[]::uuid[]")
    assert all(r["tasks_due"] == 0 and r["filings_due"] == 0 and r["minutes_logged"] == 0 for r in nothing.values())


def test_only_the_service_role_may_call_it(dsn):
    sig = "public.team_performance(uuid, date, date, date, uuid[])"
    for role in ("authenticated", "anon"):
        assert _val(dsn, f"SELECT has_function_privilege('{role}', '{sig}', 'EXECUTE')") == "f", role
    assert _val(dsn, f"SELECT has_function_privilege('service_role', '{sig}', 'EXECUTE')") == "t"

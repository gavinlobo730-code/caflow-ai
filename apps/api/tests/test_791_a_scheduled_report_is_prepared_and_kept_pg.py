"""Migration 791 on a real database: a schedule can name a report the server makes, it counts its due dates from when it was last
switched on or changed, and each prepared report is kept on a run row the API alone reads and writes (PRE-B-002).

WHAT ONLY POSTGRES CAN PROVE
    * the vocabulary: the report names the CHECK allows are exactly `report_schedule.REPORT_KINDS`, in its order, so a kind the rule
      offers can be stored and nothing else can;
    * the clock: `counting_since` is set on insert, moves when the schedule is switched on or what it runs changes, and does not move
      for anything else, whatever an update sends for it;
    * the run's shape: one per (schedule, period); a prepared or sent run has its files, a run with no report says why, a sent run says
      to whom and when; the statuses are a fixed list;
    * the tenancy: a run names a schedule of its own firm (the composite key), a client of its own firm and members of its own firm;
    * the privileges: nothing signed in holds any privilege on the run table, and the service role writes it;
    * the migration runs twice, and its rollback refuses while a schedule holds a name 791 added, then removes what 791 made.

Runs only when HARNESS_PG is set + psql on PATH; skips in the mock-mode job.
"""
from __future__ import annotations

import os
import re
import shutil
import subprocess
import uuid
from pathlib import Path

import pytest

from domain.reporting import report_schedule as rs

API_ROOT = Path(__file__).resolve().parents[1]
_STEM = "791_a_scheduled_report_is_prepared_and_kept_until_a_person_sends_it"
MIGRATION = API_ROOT / "migrations" / f"{_STEM}.sql"
ROLLBACK = API_ROOT / "migrations" / f"{_STEM}_rollback.sql"
_ADMIN = os.environ.get("HARNESS_PG")

pytestmark = pytest.mark.skipif(not _ADMIN or shutil.which("psql") is None, reason="requires HARNESS_PG + psql")

RUNS = "public.scheduled_report_runs"
FIRM, OTHER_FIRM = "79100000-0000-0000-0000-000000000001", "79100000-0000-0000-0000-000000000002"
CLIENT, FOREIGN_CLIENT = "79100000-0000-0000-0000-0000000000a1", "79100000-0000-0000-0000-0000000000b1"
SCHEDULE, FOREIGN_SCHEDULE = "79100000-0000-0000-0000-0000000000c1", "79100000-0000-0000-0000-0000000000c2"
PEOPLE = {            # name: (users.id, auth id, role, firm)
    "partner": ("79100000-0000-0000-0000-00000000000a", "79100000-1111-0000-0000-000000000001", "Partner", FIRM),
    "other_firm": ("79100000-0000-0000-0000-000000000010", "79100000-1111-0000-0000-000000000006", "Partner", OTHER_FIRM),
}
ME = PEOPLE["partner"][0]
FILES = "'[{\"format\": \"pdf\", \"path\": \"p\", \"filename\": \"tb.pdf\", \"media_type\": \"application/pdf\", \"bytes\": 10}]'"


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


def _run_file(dsn: str, path: Path) -> subprocess.CompletedProcess:
    return subprocess.run(["psql", dsn, "-v", "ON_ERROR_STOP=1", "-X", "-q", "-f", str(path)], capture_output=True, text=True)


def _run(dsn: str, *, status: str = "prepared", files: str = FILES, prepared_at: str = "now()", problem: str = "NULL",
         period: str = "2026-10", schedule: str = SCHEDULE, client: str = CLIENT, firm: str = FIRM, sent_to: str = "'{}'",
         sent_at: str = "NULL", sent_by: str = "NULL", dismissed_at: str = "NULL",
         send_started_at: str = "NULL") -> subprocess.CompletedProcess:
    return _psql(dsn, f"INSERT INTO {RUNS} (firm_id, schedule_id, client_id, report_type, period_key, period_label, period_start, "
                      f"period_end, due_on, status, problem, files, prepared_at, sent_to, sent_at, sent_by, dismissed_at, send_started_at) VALUES "
                      f"('{firm}', '{schedule}', '{client}', 'trial_balance', '{period}', 'October 2026', '2026-10-01', '2026-10-31', "
                      f"'2026-11-05', '{status}', {problem}, {files}, {prepared_at}, {sent_to}, {sent_at}, {sent_by}, {dismissed_at}, "
                      f"{send_started_at});")


@pytest.fixture()
def dsn(pg_template):
    admin = _ADMIN.strip()
    name = f"e791_{uuid.uuid4().hex[:12]}"
    admin_dsn = f"{admin} dbname=postgres"
    if _psql(admin_dsn, f'CREATE DATABASE "{name}" TEMPLATE "{pg_template.name}";').returncode != 0:
        pytest.skip("could not create throwaway db")
    d = f"{admin} dbname={name}"
    try:
        assert f"{_STEM}.sql" not in pg_template.failed, "migration 791 did not apply, so everything below would pass vacuously"
        auth = ", ".join(f"('{a}', '{n}@t.in')" for n, (_i, a, _r, _f) in PEOPLE.items())
        members = ", ".join(f"('{i}', '{f}', '{a}', '{n}@t.in', '{n}', '{r}', true)" for n, (i, a, r, f) in PEOPLE.items())
        _ok(d, f"""
            INSERT INTO auth.users (id, email) VALUES {auth};
            INSERT INTO firms (id, name, email) VALUES ('{FIRM}', 'F', 'f@t.in'), ('{OTHER_FIRM}', 'G', 'g@t.in');
            INSERT INTO clients (id, firm_id, client_name, entity_type) VALUES
                ('{CLIENT}', '{FIRM}', 'A', 'Proprietorship'), ('{FOREIGN_CLIENT}', '{OTHER_FIRM}', 'X', 'Proprietorship');
            INSERT INTO users (id, firm_id, auth_user_id, email, full_name, role, is_active) VALUES {members};
            INSERT INTO scheduled_reports (id, firm_id, client_id, report_type, frequency, day_of_month) VALUES
                ('{SCHEDULE}', '{FIRM}', '{CLIENT}', 'trial_balance', 'monthly', 5),
                ('{FOREIGN_SCHEDULE}', '{OTHER_FIRM}', '{FOREIGN_CLIENT}', 'cash_flow', 'quarterly', 10);
        """)
        yield d
    finally:
        _psql(admin_dsn, f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE);')


def test_the_report_names_a_schedule_may_hold_are_the_rules_kinds(dsn):
    defn = _val(dsn, "SELECT pg_get_constraintdef(oid) FROM pg_constraint WHERE conname = 'scheduled_reports_report_type_check'")
    assert tuple(re.findall(r"'([a-z_]+)'::text", defn)) == tuple(k.id for k in rs.REPORT_KINDS)
    r = _psql(dsn, f"INSERT INTO scheduled_reports (firm_id, client_id, report_type, frequency) VALUES ('{FIRM}', '{CLIENT}', 'ledger', 'monthly');")
    assert r.returncode != 0 and "scheduled_reports_report_type_check" in r.stderr, r.stderr


def test_a_schedule_counts_from_when_it_was_switched_on_or_changed(dsn):
    def since() -> str:
        return _val(dsn, f"SELECT counting_since FROM scheduled_reports WHERE id = '{SCHEDULE}'")

    _ok(dsn, f"UPDATE scheduled_reports SET counting_since = '2020-01-01' WHERE id = '{SCHEDULE}';")
    first = since()
    assert not first.startswith("2020"), "an update cannot set the moment by hand"

    def moved_by(sql: str) -> bool:
        # The trigger refuses a hand-set moment, so step it back to 2020 with the trigger off, then see whether `sql` moves it.
        _ok(dsn, "ALTER TABLE scheduled_reports DISABLE TRIGGER scheduled_reports_counting_since;")
        _ok(dsn, f"UPDATE scheduled_reports SET counting_since = '2020-01-01' WHERE id = '{SCHEDULE}';")
        _ok(dsn, "ALTER TABLE scheduled_reports ENABLE TRIGGER scheduled_reports_counting_since;")
        _ok(dsn, sql)
        return not since().startswith("2020")

    assert not moved_by(f"UPDATE scheduled_reports SET recipients = ARRAY['a@t.in'] WHERE id = '{SCHEDULE}';")
    assert not moved_by(f"UPDATE scheduled_reports SET is_active = false WHERE id = '{SCHEDULE}';")
    assert moved_by(f"UPDATE scheduled_reports SET is_active = true WHERE id = '{SCHEDULE}';"), "switched back on"
    assert not moved_by(f"UPDATE scheduled_reports SET is_active = true WHERE id = '{SCHEDULE}';"), "already on"
    assert moved_by(f"UPDATE scheduled_reports SET day_of_month = 6 WHERE id = '{SCHEDULE}';")
    assert moved_by(f"UPDATE scheduled_reports SET frequency = 'quarterly' WHERE id = '{SCHEDULE}';")
    assert moved_by(f"UPDATE scheduled_reports SET report_type = 'cash_flow' WHERE id = '{SCHEDULE}';")


def test_a_run_says_what_it_is(dsn):
    assert _run(dsn).returncode == 0
    assert _run(dsn).returncode != 0, "a second run for the same period"
    assert _run(dsn, period="2026-11", status="missed", files="'[]'", prepared_at="NULL",
                problem="'The instance was asleep on the 5th.'").returncode == 0
    assert _run(dsn, period="2026-12", status="missed", files="'[]'", prepared_at="NULL").returncode != 0      # missed, no reason
    assert _run(dsn, period="2026-12", files="'[]'").returncode != 0                                          # prepared, no file
    assert _run(dsn, period="2026-12", prepared_at="NULL").returncode != 0                                    # prepared, no moment
    assert _run(dsn, period="2026-12", status="prepare_failed", problem="'x'").returncode != 0               # failed, with files
    assert _run(dsn, period="2026-12", status="sent").returncode != 0                                         # sent to nobody
    assert _run(dsn, period="2026-12", status="dismissed").returncode != 0                                    # dismissed, no moment
    assert _run(dsn, period="2026-12", status="sending").returncode != 0                                      # sending, since when?
    assert _run(dsn, period="2026-12", status="sending", files="'[]'", send_started_at="now()").returncode != 0  # nothing to send
    assert _run(dsn, period="2026-12", status="maybe").returncode != 0
    assert _run(dsn, period="2026-12", files="'{}'").returncode != 0
    assert _run(dsn, period="2026-12", status="sent", sent_to="ARRAY['a@t.in']", sent_at="now()",
                sent_by=f"'{ME}'").returncode == 0
    assert _run(dsn, period="2027-01", status="sending", send_started_at="now()", sent_by=f"'{ME}'").returncode == 0


def test_a_run_names_a_schedule_client_and_member_of_its_own_firm(dsn):
    r = _run(dsn, schedule=FOREIGN_SCHEDULE)
    assert r.returncode != 0 and "scheduled_report_runs_schedule_of_its_firm" in r.stderr, r.stderr
    r = _run(dsn, client=FOREIGN_CLIENT)
    assert r.returncode != 0 and "belong to another firm" in r.stderr, r.stderr
    r = _run(dsn, status="sent", sent_to="ARRAY['a@t.in']", sent_at="now()", sent_by=f"'{PEOPLE['other_firm'][0]}'")
    assert r.returncode != 0, "a run naming another firm's member was stored"


def test_a_schedule_that_has_prepared_a_report_is_kept_and_its_client_takes_both_with_it(dsn):
    assert _run(dsn).returncode == 0
    r = _psql(dsn, f"DELETE FROM scheduled_reports WHERE id = '{SCHEDULE}';")
    assert r.returncode != 0 and "scheduled_report_runs_schedule_of_its_firm" in r.stderr, \
        "deleting a schedule took the record of what it prepared and sent with it"
    _ok(dsn, f"UPDATE scheduled_reports SET is_active = false WHERE id = '{SCHEDULE}';")
    _ok(dsn, f"DELETE FROM clients WHERE id = '{CLIENT}';")
    assert _val(dsn, f"SELECT count(*) FROM {RUNS}") == "0"
    assert _val(dsn, f"SELECT count(*) FROM scheduled_reports WHERE id = '{SCHEDULE}'") == "0"


def test_nothing_signed_in_reaches_the_run_table_and_the_service_role_writes(dsn):
    for role in ("authenticated", "anon"):
        for verb in ("SELECT", "INSERT", "UPDATE", "DELETE", "TRUNCATE", "REFERENCES", "TRIGGER"):
            assert _val(dsn, f"SELECT has_table_privilege('{role}', '{RUNS}', '{verb}')") == "f", (role, verb)
        for verb in ("SELECT", "INSERT", "UPDATE"):
            assert _val(dsn, f"SELECT has_any_column_privilege('{role}', '{RUNS}', '{verb}')") == "f", (role, verb)
    for verb in ("SELECT", "INSERT", "UPDATE", "DELETE"):
        assert _val(dsn, f"SELECT has_table_privilege('service_role', '{RUNS}', '{verb}')") == "t", verb
    assert _val(dsn, f"SELECT relrowsecurity FROM pg_class WHERE oid = '{RUNS}'::regclass") == "t"


def test_a_second_run_changes_nothing_and_the_rollback_says_what_blocks_it(dsn):
    assert _run(dsn).returncode == 0
    r = _run_file(dsn, MIGRATION)
    assert r.returncode == 0, r.stderr
    assert _val(dsn, f"SELECT count(*) FROM {RUNS}") == "1"
    r = _run_file(dsn, ROLLBACK)
    assert r.returncode != 0 and "change or delete it first" in r.stderr, r.stderr
    _ok(dsn, f"DELETE FROM {RUNS}; "
             "DELETE FROM scheduled_reports WHERE report_type IN ('trial_balance', 'cash_flow', 'ar_ageing', 'ap_ageing');")
    r = _run_file(dsn, ROLLBACK)
    assert r.returncode == 0, r.stderr
    assert _val(dsn, "SELECT to_regclass('public.scheduled_report_runs') IS NULL") == "t"
    assert _val(dsn, "SELECT count(*) FROM information_schema.columns WHERE table_name = 'scheduled_reports' "
                     "AND column_name = 'counting_since'") == "0"
    r = _run_file(dsn, MIGRATION)
    assert r.returncode == 0, r.stderr

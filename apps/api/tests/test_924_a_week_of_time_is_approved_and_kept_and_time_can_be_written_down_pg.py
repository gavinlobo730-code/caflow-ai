"""Migration 924 on real Postgres: a week of time that is submitted or approved keeps its entries, and a write-down says what it was and why (POST-B-325)."""
from __future__ import annotations

import os
import shutil
import subprocess
import uuid
from pathlib import Path

import pytest

_ADMIN = os.environ.get("HARNESS_PG")
pytestmark = pytest.mark.skipif(not _ADMIN or not shutil.which("psql"), reason="needs HARNESS_PG and psql on PATH")

NAME = "924_a_week_of_time_is_approved_and_kept_and_time_can_be_written_down_when_it_is_billed"
MIGRATIONS = Path(__file__).resolve().parents[1] / "migrations"
FIRM, OTHER = "92400000-0000-0000-0000-000000000001", "92400000-0000-0000-0000-000000000002"
CLIENT, CUSTOMER, INVOICE = "92400000-0000-0000-0000-0000000000c1", "92400000-0000-0000-0000-0000000000d1", "92400000-0000-0000-0000-0000000000b1"
ANU, STRANGER = "92400000-0000-0000-0000-0000000000a1", "92400000-0000-0000-0000-0000000000a2"
ENTRY, UNPRICED = "92400000-0000-0000-0000-0000000000e1", "92400000-0000-0000-0000-0000000000e2"
#: Monday 7 December 2026 to Sunday 13 December 2026, Indian days.
WEEK = "2026-12-07"


def _psql(dsn, sql):
    return subprocess.run(["psql", dsn, "-v", "ON_ERROR_STOP=1", "-X", "-q", "-tA", "-c", sql], capture_output=True, text=True)


def _one(dsn, sql) -> str:
    r = _psql(dsn, sql)
    assert r.returncode == 0, r.stderr
    return r.stdout.strip()


def _refused(dsn, sql, words) -> None:
    r = _psql(dsn, sql)
    assert r.returncode != 0 and words in r.stderr, r.stderr or "it was accepted"


@pytest.fixture()
def db(pg_template):
    admin = _ADMIN.strip()
    name = f"c5_m924_{uuid.uuid4().hex[:12]}"
    if _psql(f"{admin} dbname=postgres", f'CREATE DATABASE "{name}" TEMPLATE "{pg_template.name}";').returncode != 0:
        pytest.skip("could not create throwaway db")
    dsn = f"{admin} dbname={name}"
    try:
        _one(dsn, f"""
          INSERT INTO firms (id, name, email) VALUES ('{FIRM}', 'F', 'f@t.in'), ('{OTHER}', 'G', 'g@t.in');
          INSERT INTO users (id, firm_id, email, full_name, role) VALUES ('{ANU}', '{FIRM}', 'a@t.in', 'Anu', 'Executive'), ('{STRANGER}', '{OTHER}', 's@t.in', 'S', 'Partner');
          INSERT INTO clients (id, firm_id, client_name, entity_type) VALUES ('{CLIENT}', '{FIRM}', 'C', 'Private Limited');
          INSERT INTO customers (id, firm_id, client_id, name) VALUES ('{CUSTOMER}', '{FIRM}', '{CLIENT}', 'Buyer');
          INSERT INTO client_sales_invoices (id, firm_id, client_id, customer_id, invoice_no, invoice_date) VALUES ('{INVOICE}', '{FIRM}', '{CLIENT}', '{CUSTOMER}', 'T-1', '2026-12-14');
          INSERT INTO time_entries (id, firm_id, user_id, client_id, started_at, ended_at, duration_minutes, billable_rate_paise) VALUES
            ('{ENTRY}', '{FIRM}', '{ANU}', '{CLIENT}', '2026-12-09 04:30+00', '2026-12-09 06:30+00', 120, 150000),
            ('{UNPRICED}', '{FIRM}', '{ANU}', '{CLIENT}', '2026-12-10 04:30+00', '2026-12-10 05:30+00', 60, NULL);""")
        yield dsn
    finally:
        _psql(f"{admin} dbname=postgres", f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE);')


def _week(status: str, start: str = WEEK, user: str = ANU, more: str = "") -> str:
    says = {"submitted": "submitted_at = now()", "approved": "decided_at = now(), minutes = 180, billable_minutes = 180",
            "returned": "note = 'The Tuesday hours are missing'", "open": "note = NULL"}[status]
    return (f"INSERT INTO timesheet_weeks (firm_id, user_id, week_start, status, submitted_at, decided_at, note, minutes, billable_minutes) "
            f"VALUES ('{FIRM}', '{user}', '{start}', '{status}', now(), now(), 'why', 180, 180) "
            f"ON CONFLICT (firm_id, user_id, week_start) DO UPDATE SET status = '{status}', {says};{more}")


ADD = (f"INSERT INTO time_entries (firm_id, user_id, client_id, started_at, duration_minutes) VALUES ('{FIRM}', '{ANU}', '{CLIENT}', '{{}}', 30);")


@pytest.mark.parametrize("status", ["submitted", "approved"])
@pytest.mark.parametrize("sql", [
    ADD.format("2026-12-08 04:30+00"),
    f"UPDATE time_entries SET duration_minutes = 121 WHERE id = '{ENTRY}'",
    f"UPDATE time_entries SET started_at = '2026-12-20 04:30+00' WHERE id = '{ENTRY}'",
    f"UPDATE time_entries SET description = 'x' WHERE id = '{ENTRY}'",
    f"UPDATE time_entries SET is_billable = false WHERE id = '{ENTRY}'",
    f"UPDATE time_entries SET client_id = NULL WHERE id = '{ENTRY}'",
    f"UPDATE time_entries SET billable_rate_paise = 1 WHERE id = '{ENTRY}'",
    f"DELETE FROM time_entries WHERE id = '{ENTRY}'",
])
def test_a_kept_week_keeps_its_time(db, status, sql):
    _one(db, _week(status))
    _refused(db, f"SET ROLE service_role; {sql}", "sent for approval or approved")


@pytest.mark.parametrize("status", ["open", "returned"])
def test_a_week_taken_back_or_sent_back_is_changed_freely(db, status):
    _one(db, _week(status))
    _one(db, f"SET ROLE service_role; {ADD.format('2026-12-08 04:30+00')} UPDATE time_entries SET duration_minutes = 121 WHERE id = '{ENTRY}'; DELETE FROM time_entries WHERE id = '{ENTRY}';")


def test_the_week_is_an_indian_week_and_another_persons_week_is_theirs(db):
    _one(db, _week("approved"))
    # 18:29 UTC on Sunday the 6th is still Sunday in India; 18:30 is Monday the 7th. The same at the other end.
    for day in ("2026-12-06 18:29+00", "2026-12-13 18:30+00"):
        _one(db, ADD.format(day))
    for day in ("2026-12-06 18:30+00", "2026-12-13 18:29+00"):
        _refused(db, ADD.format(day), "sent for approval or approved")
    _one(db, ADD.format("2026-12-08 04:30+00").replace(ANU, "92400000-0000-0000-0000-0000000000a9"))


def test_an_approved_hour_can_still_be_billed_and_an_unpriced_one_be_priced_once(db):
    _one(db, _week("approved"))
    _one(db, f"SET ROLE service_role; UPDATE time_entries SET billed_invoice_id = '{INVOICE}', updated_at = now() WHERE id = '{ENTRY}';")
    _one(db, f"SET ROLE service_role; UPDATE time_entries SET billable_rate_paise = 200000 WHERE id = '{UNPRICED}';")
    _refused(db, f"SET ROLE service_role; UPDATE time_entries SET billable_rate_paise = 1 WHERE id = '{UNPRICED}';", "sent for approval or approved")
    _one(db, f"DELETE FROM client_sales_invoices WHERE id = '{INVOICE}';")
    assert _one(db, f"SELECT billed_invoice_id IS NULL FROM time_entries WHERE id = '{ENTRY}'") == "t", "deleting the draft must still release the hour"


@pytest.mark.parametrize("sql, words", [
    (_week("submitted", start="2026-12-08"), "timesheet_weeks_starts_on_a_monday"),
    (f"INSERT INTO timesheet_weeks (firm_id, user_id, week_start, status) VALUES ('{FIRM}', '{ANU}', '{WEEK}', 'returned')", "timesheet_weeks_returned_says_why"),
    (f"INSERT INTO timesheet_weeks (firm_id, user_id, week_start, status) VALUES ('{FIRM}', '{ANU}', '{WEEK}', 'approved')", "timesheet_weeks_approved_says_what"),
    (f"INSERT INTO timesheet_weeks (firm_id, user_id, week_start, status) VALUES ('{FIRM}', '{ANU}', '{WEEK}', 'submitted')", "timesheet_weeks_submitted_says_when"),
    (f"INSERT INTO timesheet_weeks (firm_id, user_id, week_start, status) VALUES ('{FIRM}', '{ANU}', '{WEEK}', 'done')", "timesheet_weeks_status_check"),
    (_week("submitted", user=STRANGER), "firm"),
])
def test_what_a_week_refuses(db, sql, words):
    _refused(db, sql, words)


def _down(worth, reason="'Fixed fee agreed'") -> str:
    return (f"INSERT INTO time_write_downs (firm_id, client_id, invoice_id, worth_paise, reason) "
            f"VALUES ('{FIRM}', '{CLIENT}', '{INVOICE}', {worth}, {reason});")


def test_a_write_down_says_why_and_goes_with_the_draft(db):
    _refused(db, _down(0), "time_write_downs_worth_check")
    _refused(db, _down(100, "'  '"), "time_write_downs_reason_check")
    _one(db, _down(3_00_000))
    _refused(db, _down(3_00_000), "time_write_downs_one_an_invoice")
    _one(db, f"DELETE FROM client_sales_invoices WHERE id = '{INVOICE}';")
    assert _one(db, "SELECT count(*) FROM time_write_downs") == "0"


def test_nobody_signed_in_reaches_either_table(db):
    assert _one(db, """SELECT bool_or(has_table_privilege(r, 'public.' || t, v)) FROM unnest(ARRAY['authenticated','anon']) r,
                       unnest(ARRAY['timesheet_weeks','time_write_downs']) t, unnest(ARRAY['SELECT','INSERT','UPDATE','DELETE']) v""") == "f"


def test_the_two_new_kinds_of_bell_and_every_one_before_them_are_accepted(db):
    for kind in ("timesheet", "engagement_budget", "ai_allowance", "task_mention"):
        _one(db, f"INSERT INTO notifications (firm_id, user_id, type, title, body) VALUES ('{FIRM}', '{ANU}', '{kind}', 't', 'b')")


def test_a_second_run_changes_nothing_and_the_rollback_leaves_the_time_and_opens_the_week(db):
    _one(db, _week("approved"))
    for suffix in ("", "_rollback"):
        r = subprocess.run(["psql", db, "-v", "ON_ERROR_STOP=1", "-X", "-q", "-f", str(MIGRATIONS / f"{NAME}{suffix}.sql")], capture_output=True, text=True)
        assert r.returncode == 0, r.stderr
        if not suffix:
            assert _one(db, "SELECT count(*) FROM timesheet_weeks") == "1"
    assert _one(db, "SELECT to_regclass('public.timesheet_weeks') IS NULL AND to_regclass('public.time_write_downs') IS NULL") == "t"
    _one(db, f"UPDATE time_entries SET duration_minutes = 121 WHERE id = '{ENTRY}'")
    assert _one(db, "SELECT count(*) FROM time_entries") == "2"

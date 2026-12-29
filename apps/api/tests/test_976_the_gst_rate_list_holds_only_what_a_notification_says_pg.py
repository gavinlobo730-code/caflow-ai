"""Migration 976 on real PostgreSQL: the GST rate list (POST-B-107).

WHAT IS PROVEN HERE: the 1,195 entries of Notification 9/2025 are there, unchecked; the database refuses a row with no notification, a tick with nobody's name and a tick
beside an open point; changing what a checked entry says takes its tick off and giving it a last day does not; no signed-in session reaches the table; running the
migration again changes nothing; and the rollback removes it.

Runs only when HARNESS_PG is set and psql is on PATH, like every *_pg test.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import uuid
from pathlib import Path

import pytest

_ADMIN = os.environ.get("HARNESS_PG")
pytestmark = pytest.mark.skipif(not _ADMIN or shutil.which("psql") is None, reason="needs HARNESS_PG and psql on PATH")

MIGRATIONS = Path(__file__).resolve().parents[1] / "migrations"
NAME = "976_a_list_of_gst_rates_that_only_a_checked_row_speaks_from"


def _psql(dsn: str, sql: str, *flags: str) -> subprocess.CompletedProcess:
    return subprocess.run(["psql", dsn, "-X", "-q", "-v", "ON_ERROR_STOP=1", *flags, "-c", sql], capture_output=True, text=True)


def _one(dsn: str, sql: str) -> str:
    r = _psql(dsn, sql, "-tA")
    assert r.returncode == 0, r.stderr
    return r.stdout.strip()


@pytest.fixture()
def db(pg_template):
    admin = _ADMIN.strip()
    name = f"m976_{uuid.uuid4().hex[:12]}"
    admin_dsn = f"{admin} dbname=postgres"
    if _psql(admin_dsn, f'CREATE DATABASE "{name}" TEMPLATE "{pg_template.name}";').returncode != 0:
        pytest.skip("could not create throwaway db")
    assert not [f for f in pg_template.failed if f.startswith("976_")]
    try:
        yield f"{admin} dbname={name}"
    finally:
        _psql(admin_dsn, f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE);')


def test_the_notifications_entries_are_there_and_none_is_checked(db):
    assert _one(db, "SELECT count(*), count(checked_at), count(*) FILTER (WHERE any_chapter), count(open_point) FROM gst_rate_list") == "1195|0|16|31"
    assert _one(db, "SELECT rate_bps, codes_as_printed, code_prefixes, lookup_keys, effective_from, open_point IS NULL FROM gst_rate_list WHERE schedule='IV' AND serial_no='10'") \
        == "300|7113|{7113}|{71}|2025-09-22|t"
    assert _one(db, "SELECT lookup_keys FROM gst_rate_list WHERE schedule='II' AND serial_no='639'") == "{any}"
    assert _one(db, "SELECT count(*) FROM gst_rate_list WHERE schedule='VII' AND open_point LIKE 'Notification 19/2025%'") == "6"


_ROW = ("INSERT INTO gst_rate_list (notification_no, notification_date, schedule, serial_no, codes_as_printed, code_prefixes, lookup_keys, description, rate_bps, effective_from"
        "{more}) VALUES ({no}, '2025-12-31', 'III', '14', '2106 90 20', '{{21069020}}', '{{21}}', 'Pan masala', 4000, '2026-02-01'{values})")


@pytest.mark.parametrize("constraint, sql", [
    ("gst_rate_list_names_its_notification", _ROW.format(no="'a circular'", more="", values="")),
    ("gst_rate_list_check_names_a_person", _ROW.format(no="'19/2025-Central Tax (Rate)'", more=", checked_at", values=", now()")),
    ("gst_rate_list_an_open_point_is_not_checked",
     _ROW.format(no="'19/2025-Central Tax (Rate)'", more=", open_point, checked_at, checked_by_email", values=", 'not read', now(), 'x@y.test'")),
    ("gst_rate_list_one_row_an_entry", _ROW.format(no="'19/2025-Central Tax (Rate)'", more="", values="") + ";" + _ROW.format(no="'19/2025-Central Tax (Rate)'", more="", values="")),
    ("gst_rate_list_ends_after_it_begins", "UPDATE gst_rate_list SET effective_to = '2025-09-21' WHERE schedule = 'IV'"),
])
def test_the_database_refuses_what_the_list_may_not_hold(db, constraint, sql):
    r = _psql(db, sql)
    assert r.returncode != 0 and constraint in r.stderr, r.stderr


def test_changing_what_an_entry_says_takes_its_tick_off_and_its_last_day_does_not(db):
    where = "WHERE schedule='IV' AND serial_no='10'"
    _one(db, f"UPDATE gst_rate_list SET checked_at = now(), checked_by_email = 'x@y.test' {where}")
    _one(db, f"UPDATE gst_rate_list SET effective_to = '2026-01-31' {where}")
    assert _one(db, f"SELECT checked_by_email FROM gst_rate_list {where}") == "x@y.test"
    _one(db, f"UPDATE gst_rate_list SET rate_bps = 500 {where}")
    assert _one(db, f"SELECT checked_at IS NULL AND checked_by_email IS NULL FROM gst_rate_list {where}") == "t"


@pytest.mark.parametrize("role", ["authenticated", "anon"])
def test_no_signed_in_session_reaches_the_list(db, role):
    for privilege in ("SELECT", "INSERT", "UPDATE", "DELETE"):
        assert _one(db, f"SELECT has_table_privilege('{role}', 'public.gst_rate_list', '{privilege}')") == "f"
    assert _one(db, "SELECT relrowsecurity FROM pg_class WHERE oid = 'public.gst_rate_list'::regclass") == "t"
    assert _one(db, "SELECT has_table_privilege('service_role', 'public.gst_rate_list', 'SELECT, INSERT, UPDATE, DELETE')") == "t"


def test_a_second_run_changes_nothing_and_the_rollback_removes_it(db):
    _one(db, "UPDATE gst_rate_list SET checked_at = now(), checked_by_email = 'x@y.test' WHERE schedule='IV'")
    again = subprocess.run(["psql", db, "-X", "-q", "-v", "ON_ERROR_STOP=1", "--single-transaction", "-f", str(MIGRATIONS / f"{NAME}.sql")], capture_output=True, text=True)
    assert again.returncode == 0, again.stderr
    assert _one(db, "SELECT count(*), count(checked_at) FROM gst_rate_list") == "1195|15"
    back = subprocess.run(["psql", db, "-X", "-q", "-v", "ON_ERROR_STOP=1", "-f", str(MIGRATIONS / f"{NAME}_rollback.sql")], capture_output=True, text=True)
    assert back.returncode == 0, back.stderr
    assert _one(db, "SELECT to_regclass('public.gst_rate_list') IS NULL") == "t"

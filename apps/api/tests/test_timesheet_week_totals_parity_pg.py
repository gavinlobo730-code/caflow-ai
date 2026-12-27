"""POST-B-325: the week the database adds up for an approver is the week `domain/practice/timesheet.totals` adds up, one row a member."""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import uuid
from datetime import date

import pytest

from core.ist_clock import ist_day_window
from domain.practice import timesheet as rules

_ADMIN = os.environ.get("HARNESS_PG")
pytestmark = pytest.mark.skipif(not _ADMIN or not shutil.which("psql"), reason="needs HARNESS_PG and psql on PATH")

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


def _text(value) -> str:
    return f"'{value}'" if value else "NULL"


@pytest.fixture()
def db(pg_template):
    admin = _ADMIN.strip()
    name = f"c5_weeks_{uuid.uuid4().hex[:12]}"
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


def test_the_week_the_database_adds_up_is_the_week_the_python_twin_adds_up(db):
    """One rule in two places (CLAUDE.md, reporting performance), over the edges of an Indian week, a running timer, time with no client and time with no rate."""
    second = CLIENT.replace("c1", "c2")
    _one(db, f"INSERT INTO clients (id, firm_id, client_name, entity_type) VALUES ('{second}', '{FIRM}', 'D', 'Private Limited');")
    rows = [("2026-12-06 18:29+00", 5, True, 100, True, CLIENT), ("2026-12-06 18:30+00", 7, True, None, True, second), ("2026-12-13 18:29+00", 11, False, None, True, None),
            ("2026-12-13 18:30+00", 13, True, 100, True, CLIENT), ("2026-12-09 05:00+00", None, True, 100, False, CLIENT), ("2026-12-09 05:00+00", None, True, 100, True, CLIENT)]
    for at, minutes, billable, rate, ended, client in rows:
        _one(db, f"INSERT INTO time_entries (firm_id, user_id, client_id, started_at, ended_at, duration_minutes, is_billable, billable_rate_paise) VALUES ('{FIRM}', '{ANU}', "
                 f"{_text(client)}, '{at}', {'now()' if ended else 'NULL'}, {minutes if minutes is not None else 'NULL'}, {billable}, {rate if rate is not None else 'NULL'});")
    first, end = ist_day_window(WEEK, "2026-12-13")
    sql = json.loads(_one(db, f"SELECT jsonb_agg(to_jsonb(t)) FROM timesheet_week_totals('{FIRM}', '{first}', '{end}') t"))
    entries = json.loads(_one(db, "SELECT jsonb_agg(to_jsonb(e)) FROM time_entries e"))
    twin = rules.totals(entries, date(2026, 12, 7), date(2026, 12, 13))
    assert {r["user_id"]: r for r in sql} == twin and twin[ANU]["minutes"] == 120 + 60 + 7 + 11 and twin[ANU]["unpriced"] == 2

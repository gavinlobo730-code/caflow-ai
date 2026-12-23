"""Migration 862 on real PostgreSQL (POST-A-769, POST-B-158).

WHAT IS PROVEN HERE
    * Rule 8(3) of the DPDP Rules 2025: nothing is erased before 13-05-2027 whatever its age; from that day a log row goes once its
      INDIAN day is more than a year before today, and the row of exactly a year ago stays.
    * The count is given first and nothing is erased unless asked; another firm's rows and the edit log are untouched; the sign-in that
      belongs to no firm goes too; an AI call keeps its count and loses only the member's id.
    * The access log still refuses every change, and every deletion of a row inside its year, the service role included.
    * The functions are the server's alone. A payslip-email choice carries the time it was made; a mail to an employee can be recorded.
    * The migration runs twice; its rollback refuses while a row needs it and otherwise puts 799's rule back (the negative control).

The database's clock cannot be moved, so the day the rule is in force from is moved instead (`access_log_erasure_from`, the one place).

Runs only when HARNESS_PG is set and psql is on PATH, like every *_pg test.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import uuid
from pathlib import Path

import pytest

from domain.dpdp import log_erasure

MIGRATIONS = Path(__file__).resolve().parents[1] / "migrations"
_ADMIN = os.environ.get("HARNESS_PG")

pytestmark = pytest.mark.skipif(not _ADMIN or shutil.which("psql") is None, reason="needs HARNESS_PG and psql on PATH")

P = "86200000-0000-0000-0000-0000000000"
FIRM, OTHER, CLIENT, OTHER_CLIENT = f"{P}f1", f"{P}f2", f"{P}c1", f"{P}c2"
USER_ID, USER_AUTH, OTHER_USER, OTHER_AUTH, EMPLOYEE = f"{P}b1", f"{P}b2", f"{P}b3", f"{P}b4", f"{P}e1"
#: Instants by the Indian day: `OVER` is a year and a day ago, `EXACT` a year ago to the day, `NEW` now.
_IST_DAY = "(now() AT TIME ZONE 'Asia/Kolkata')::date"
OVER = f"((({_IST_DAY} - INTERVAL '1 year')::date - 1)::timestamp + INTERVAL '12 hours') AT TIME ZONE 'Asia/Kolkata'"
EXACT = f"((({_IST_DAY} - INTERVAL '1 year')::date)::timestamp + INTERVAL '1 minute') AT TIME ZONE 'Asia/Kolkata'"
NEW = "now()"


def _file(rollback: bool) -> Path:
    return next(p for p in sorted(MIGRATIONS.glob("862_*.sql")) if ("rollback" in p.name) == rollback)


def _psql(dsn: str, sql: str, tuples: bool = False) -> subprocess.CompletedProcess:
    args = ["psql", dsn, "-X", "-q", "-v", "ON_ERROR_STOP=1"] + (["-tA"] if tuples else [])
    return subprocess.run(args + ["-c", sql], capture_output=True, text=True)


def _run_file(dsn: str, path: Path) -> subprocess.CompletedProcess:
    return subprocess.run(["psql", dsn, "-X", "-q", "-v", "ON_ERROR_STOP=1", "-f", str(path)], capture_output=True, text=True)


def _seed_logs(at: str, firm: str, client: str, user: str, tag: str) -> str:
    return f"""
      INSERT INTO personal_data_access_log (firm_id, client_id, read_by, kind, what, route, created_at)
        VALUES ('{firm}', '{client}', '{user}', 'payroll', '{tag}', '/api/payroll/slips', {at});
      INSERT INTO login_events (firm_id, user_id, event, ip, created_at) VALUES ('{firm}', '{user}', 'login', '{tag}', {at});
      INSERT INTO login_sessions (firm_id, user_id, session_id, started_at, last_seen_at) VALUES ('{firm}', '{user}', '{tag}', {at}, {at});
      INSERT INTO client_portal_sessions (firm_id, client_id, email, created_at) VALUES ('{firm}', '{client}', '{tag}', {at});
      INSERT INTO practice_email_log (firm_id, event_type, recipient_email, sent_for_date, status, detail, created_at)
        VALUES ('{firm}', 'task_assigned', 'a@b.in', '2026-01-01', 'sent', '{tag}', {at});
      INSERT INTO ai_usage_events (firm_id, user_id, feature, provider, model, call_id, attempt, outcome, latency_ms, created_at)
        VALUES ('{firm}', '{user}', 'chat', 'groq', '{tag}', 'c', 1, 'ok', 5, {at});"""


@pytest.fixture()
def db(pg_template):
    admin = _ADMIN.strip()
    name = f"m862_{uuid.uuid4().hex[:12]}"
    if _psql(f"{admin} dbname=postgres", f'CREATE DATABASE "{name}" TEMPLATE "{pg_template.name}";').returncode != 0:
        pytest.skip("could not create throwaway db")
    dsn = f"{admin} dbname={name}"
    try:
        assert _file(False).name not in pg_template.failed, "migration 862 did not apply, so everything below would pass vacuously"
        seed = _psql(dsn, f"""
            INSERT INTO auth.users (id, email) VALUES ('{USER_AUTH}', 'p862@t.in'), ('{OTHER_AUTH}', 'q862@t.in');
            INSERT INTO firms (id, name, email) VALUES ('{FIRM}', 'F862', 'f862@t.in'), ('{OTHER}', 'G862', 'g862@t.in');
            INSERT INTO users (id, firm_id, auth_user_id, email, full_name, role, is_active) VALUES
              ('{USER_ID}', '{FIRM}', '{USER_AUTH}', 'p862@t.in', 'Partner', 'Partner', true),
              ('{OTHER_USER}', '{OTHER}', '{OTHER_AUTH}', 'q862@t.in', 'Partner', 'Partner', true);
            INSERT INTO clients (id, firm_id, client_name, entity_type, pan) VALUES
              ('{CLIENT}', '{FIRM}', 'C862', 'Private Limited', 'AAACA1234A'), ('{OTHER_CLIENT}', '{OTHER}', 'D862', 'Private Limited', 'AAACA1234B');
            INSERT INTO payroll_employees (id, firm_id, client_id, name, basic_paise) VALUES ('{EMPLOYEE}', '{FIRM}', '{CLIENT}', 'Asha', 1500000);
            {_seed_logs(OVER, FIRM, CLIENT, USER_ID, 'over')}
            {_seed_logs(EXACT, FIRM, CLIENT, USER_ID, 'exact')}
            {_seed_logs(NEW, FIRM, CLIENT, USER_ID, 'new')}
            {_seed_logs(OVER, OTHER, OTHER_CLIENT, OTHER_USER, 'theirs')}
            INSERT INTO login_events (event, email, ip, created_at) VALUES ('failed_login', 'nobody@t.in', 'nofirm', {OVER});""")
        assert seed.returncode == 0, seed.stderr
        yield dsn
    finally:
        _psql(f"{admin} dbname=postgres", f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE);')


def _in_force(dsn: str) -> None:
    done = _psql(dsn, "CREATE OR REPLACE FUNCTION public.access_log_erasure_from() RETURNS date LANGUAGE sql IMMUTABLE AS $$ SELECT DATE '2020-01-01' $$;")
    assert done.returncode == 0, done.stderr


def _sweep(dsn: str, apply: bool, firm: str = FIRM, most: int = 5000) -> dict:
    out = _psql(dsn, f"SET ROLE service_role; SELECT erase_expired_access_logs('{firm}', {str(apply).lower()}, {most});", tuples=True)
    assert out.returncode == 0, out.stderr
    return json.loads(out.stdout.strip())


def _one(dsn: str, sql: str) -> str:
    out = _psql(dsn, sql, tuples=True)
    assert out.returncode == 0, out.stderr
    return out.stdout.strip()


def test_before_the_rule_is_in_force_nothing_is_due_and_nothing_goes(db):
    got = _sweep(db, True)
    assert got["in_force"] is False and got["in_force_from"] == log_erasure.IN_FORCE_FROM.isoformat()
    assert set(got["due"]) == set(log_erasure.TABLES), "the screen's list of logs and the database's are one list"
    assert not any(got["due"].values()) and not any(got["erased"].values())
    refused = _psql(db, "DELETE FROM personal_data_access_log WHERE what = 'over';")
    assert refused.returncode != 0 and "append-only" in refused.stderr


def test_a_row_goes_once_its_year_is_over_by_the_indian_day_and_not_before(db):
    _in_force(db)
    counted = _sweep(db, False)
    assert counted["due"] == {**{t: 1 for t in log_erasure.TABLES}, "login_events": 2} and counted["erased"] == {}
    assert _one(db, f"SELECT count(*) FROM login_events WHERE firm_id = '{FIRM}'") == "3", "counting erased something"
    erased = _sweep(db, True)
    assert erased["erased"] == counted["due"]
    for table, column in (("personal_data_access_log", "what"), ("login_events", "ip"), ("login_sessions", "session_id"),
                          ("client_portal_sessions", "email"), ("practice_email_log", "detail")):
        left = _one(db, f"SELECT string_agg({column}, ',' ORDER BY {column}) FROM {table}")
        assert left == "exact,new,theirs", f"{table}: {left}"
    assert _one(db, "SELECT string_agg(model || ':' || (user_id IS NOT NULL), ',' ORDER BY model) FROM ai_usage_events") == (
        "exact:true,new:true,over:false,theirs:true"), "the count stays and only the member's id goes"
    assert not any(_sweep(db, True)["due"].values())


def test_one_run_erases_no_more_than_it_is_told_to(db):
    _in_force(db)
    first = _sweep(db, True, most=1)
    assert first["due"]["login_events"] == 2 and first["erased"]["login_events"] == 1
    assert _sweep(db, True, most=1)["erased"]["login_events"] == 1


def test_the_access_log_still_refuses_every_change_and_a_deletion_inside_the_year(db):
    _in_force(db)
    for sql in ("UPDATE personal_data_access_log SET what = 'x' WHERE what = 'over'",
                "DELETE FROM personal_data_access_log WHERE what = 'exact'", "DELETE FROM personal_data_access_log WHERE what = 'new'"):
        out = _psql(db, f"SET ROLE service_role; {sql};")
        assert out.returncode != 0 and "append-only" in out.stderr, sql


def test_the_edit_log_is_kept_whatever_its_age(db):
    _in_force(db)
    seeded = _psql(db, f"INSERT INTO audit_log (firm_id, entity_type, entity_id, action, created_at) VALUES ('{FIRM}', 'x862', 'e', 'update', {OVER});")
    assert seeded.returncode == 0, seeded.stderr
    assert "audit_log" not in _sweep(db, True)["due"] and set(log_erasure.KEPT) == {"audit_log"}
    assert _one(db, "SELECT count(*) FROM audit_log WHERE entity_type = 'x862'") == "1"
    refused = _psql(db, "SET ROLE service_role; DELETE FROM audit_log WHERE entity_type = 'x862';")
    assert refused.returncode != 0 and "append-only" in refused.stderr


def test_the_functions_are_the_servers_alone_and_a_firm_is_required(db):
    for role in ("anon", "authenticated"):
        for call in (f"erase_expired_access_logs('{FIRM}', false)", "access_log_may_be_erased(now())", "access_log_erasure_from()"):
            out = _psql(db, f"SET ROLE {role}; SELECT {call};")
            assert out.returncode != 0 and "permission denied" in out.stderr, (role, call)
    assert "a firm is required" in _psql(db, "SELECT erase_expired_access_logs(NULL, true);").stderr


def test_a_choice_about_the_payslip_email_says_when_and_a_mail_to_an_employee_is_recorded(db):
    bare = _psql(db, f"UPDATE payroll_employees SET payslip_email_enabled = false WHERE id = '{EMPLOYEE}';")
    assert bare.returncode != 0 and "payslip_email_choice_is_dated" in bare.stderr
    assert _psql(db, f"UPDATE payroll_employees SET payslip_email_enabled = false, payslip_email_chosen_at = now() WHERE id = '{EMPLOYEE}';").returncode == 0
    for table, extra, value in (("practice_email_log", "recipient_email, sent_for_date, status", "'e@t.in', '2026-12-01', 'sent'"),
                                ("email_outbox", "to_address, origin", "'e@t.in', 'practice_notice'")):
        ok = _psql(db, f"INSERT INTO {table} (firm_id, event_type, recipient_kind, {extra}) VALUES ('{FIRM}', 'payslip_ready', 'employee', {value});")
        assert ok.returncode == 0, ok.stderr
        bad = _psql(db, f"INSERT INTO {table} (firm_id, event_type, recipient_kind, {extra}) VALUES ('{FIRM}', 'payslip_ready', 'customer', {value});")
        assert bad.returncode != 0 and "recipient_kind_check" in bad.stderr
    blocked = _run_file(db, _file(True))
    assert blocked.returncode != 0 and "in use" in blocked.stderr


def test_the_migration_runs_twice_and_its_rollback_puts_the_earlier_rule_back(db):
    assert _run_file(db, _file(False)).returncode == 0
    back = _run_file(db, _file(True))
    assert back.returncode == 0, back.stderr
    gone = _psql(db, "DELETE FROM personal_data_access_log WHERE what = 'over';")
    assert gone.returncode != 0 and "append-only" in gone.stderr
    narrowed = _psql(db, f"INSERT INTO practice_email_log (firm_id, event_type, recipient_kind, recipient_email, sent_for_date, status) "
                         f"VALUES ('{FIRM}', 'payslip_ready', 'employee', 'e@t.in', '2026-12-01', 'sent');")
    assert narrowed.returncode != 0
    assert _run_file(db, _file(False)).returncode == 0

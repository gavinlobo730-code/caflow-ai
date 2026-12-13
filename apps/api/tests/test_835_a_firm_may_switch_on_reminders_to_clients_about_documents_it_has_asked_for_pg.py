"""Migration 835 on a real database: a firm's rule for automatic reminders to its clients (POST-B-322).

WHAT ONLY POSTGRES CAN PROVE: a firm has one rule and it is OFF unless set, the cadence and the count are bounded, the firm's words
are bounded, the person who saved it is a member of the rule's own firm, the signed-in role holds no privilege on it, and the
migration runs twice and its rollback removes it.

Runs only when HARNESS_PG is set + psql on PATH; skips in the mock-mode job.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import uuid
from pathlib import Path

import pytest

API_ROOT = Path(__file__).resolve().parents[1]
MIGRATION = next(p for p in API_ROOT.glob("migrations/835_*.sql") if not p.name.endswith("_rollback.sql"))
ROLLBACK = next(API_ROOT.glob("migrations/835_*_rollback.sql"))
_ADMIN = os.environ.get("HARNESS_PG")

pytestmark = pytest.mark.skipif(not _ADMIN or shutil.which("psql") is None, reason="requires HARNESS_PG + psql")

FIRM = "83500000-0000-0000-0000-000000000001"
OTHER_FIRM = "83500000-0000-0000-0000-000000000002"
PARTNER, PARTNER_AUTH = "83000000-0000-0000-0000-00000000000a", "83000000-1111-0000-0000-000000000001"
ASHA, ASHA_AUTH = "83000000-0000-0000-0000-00000000000b", "83000000-1111-0000-0000-000000000002"


def _psql(dsn: str, sql: str, tuples: bool = False) -> subprocess.CompletedProcess:
    args = ["psql", dsn, "-v", "ON_ERROR_STOP=1", "-X", "-q"] + (["-tA"] if tuples else [])
    return subprocess.run(args + ["-c", sql], capture_output=True, text=True)


def _run(dsn: str, path: Path) -> None:
    r = subprocess.run(["psql", dsn, "-v", "ON_ERROR_STOP=1", "-X", "-q", "-f", str(path)], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr


@pytest.fixture()
def dsn(pg_template):
    admin = _ADMIN.strip()
    name = f"e835_{uuid.uuid4().hex[:12]}"
    admin_dsn = f"{admin} dbname=postgres"
    if _psql(admin_dsn, f'CREATE DATABASE "{name}" TEMPLATE "{pg_template.name}";').returncode != 0:
        pytest.skip("could not create throwaway db")
    d = f"{admin} dbname={name}"
    try:
        r = _psql(d, f"""
            INSERT INTO auth.users (id, email) VALUES ('{PARTNER_AUTH}', 'p@t.in'), ('{ASHA_AUTH}', 'a@t.in');
            INSERT INTO firms (id, name, email) VALUES ('{FIRM}', 'F', 'f@t.in');
            INSERT INTO users (id, firm_id, auth_user_id, email, full_name, role, is_active)
                 VALUES ('{PARTNER}', '{FIRM}', '{PARTNER_AUTH}', 'p@t.in', 'P', 'Partner', true),
                        ('{ASHA}', '{FIRM}', '{ASHA_AUTH}', 'a@t.in', 'Asha', 'Executive', true);
            INSERT INTO firms (id, name, email) VALUES ('{OTHER_FIRM}', 'G', 'g@t.in');
        """)
        assert r.returncode == 0, r.stderr
        yield d
    finally:
        _psql(admin_dsn, f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE);')


def _rule(dsn: str, cols: str = "", vals: str = "", firm: str = FIRM) -> subprocess.CompletedProcess:
    return _psql(dsn, f"INSERT INTO client_reminder_settings (firm_id{cols}) VALUES ('{firm}'{vals});")


def test_a_firm_has_one_rule_and_it_is_off_unless_set(dsn):
    assert _rule(dsn).returncode == 0
    r = _psql(dsn, f"SELECT automatic_on, chase_every_days, chase_at_most FROM client_reminder_settings WHERE firm_id = '{FIRM}';",
              tuples=True)
    assert r.stdout.strip() == "f|7|3"
    r = _rule(dsn)
    assert r.returncode != 0 and "client_reminder_settings_pkey" in r.stderr


@pytest.mark.parametrize("cols, vals, constraint", [
    (", chase_every_days", ", 0", "client_reminder_settings_every_check"),
    (", chase_every_days", ", 61", "client_reminder_settings_every_check"),
    (", chase_at_most", ", 0", "client_reminder_settings_at_most_check"),
    (", chase_at_most", ", 11", "client_reminder_settings_at_most_check"),
    (", message", ", ''", "client_reminder_settings_message_check"),
    (", message", ", repeat('x', 1001)", "client_reminder_settings_message_check"),
])
def test_the_cadence_the_count_and_the_words_are_bounded(dsn, cols, vals, constraint):
    r = _rule(dsn, cols, vals)
    assert r.returncode != 0 and constraint in r.stderr


def test_the_person_who_saved_it_is_a_member_of_the_rules_own_firm(dsn):
    assert _rule(dsn, ", updated_by", f", '{ASHA}'").returncode == 0
    assert _rule(dsn, ", updated_by", f", '{ASHA}'", firm=OTHER_FIRM).returncode != 0


def test_the_signed_in_role_holds_no_privilege_on_the_rule(dsn):
    r = _psql(dsn, "SELECT count(*) FROM information_schema.role_table_grants WHERE table_name = 'client_reminder_settings' "
                   "AND grantee IN ('authenticated', 'anon');", tuples=True)
    assert r.returncode == 0 and r.stdout.strip() == "0"


def test_it_runs_twice_and_its_rollback_removes_it(dsn):
    _run(dsn, MIGRATION)
    _run(dsn, ROLLBACK)
    r = _psql(dsn, "SELECT to_regclass('public.client_reminder_settings') IS NULL;", tuples=True)
    assert r.stdout.strip() == "t"
    _run(dsn, MIGRATION)
    assert _rule(dsn).returncode == 0

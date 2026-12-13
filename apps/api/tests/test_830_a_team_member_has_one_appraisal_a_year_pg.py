"""Migration 830 on a real database: a team member's yearly appraisal (POST-A-589).

WHAT ONLY POSTGRES CAN PROVE: one appraisal per member per year; a rating outside 1 to 5, a malformed year, an increment below
nothing and an increment without its date are refused by their checks; a signed-in session reaches nothing (no grant), the service
role writes; deleting the member takes their appraisals; the migration runs twice and its rollback removes the table.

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
MIGRATION = next(p for p in API_ROOT.glob("migrations/830_*.sql") if not p.name.endswith("_rollback.sql"))
ROLLBACK = next(API_ROOT.glob("migrations/830_*_rollback.sql"))
_ADMIN = os.environ.get("HARNESS_PG")

pytestmark = pytest.mark.skipif(not _ADMIN or shutil.which("psql") is None, reason="requires HARNESS_PG + psql")

FIRM = "83000000-0000-0000-0000-000000000001"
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
    name = f"e830_{uuid.uuid4().hex[:12]}"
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
        """)
        assert r.returncode == 0, r.stderr
        yield d
    finally:
        _psql(admin_dsn, f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE);')


def _appraise(dsn: str, extra: str = "", year: str = "2026-27", rating: int = 4) -> subprocess.CompletedProcess:
    cols, vals = "", ""
    if extra:
        k, v = extra.split("=", 1)
        cols, vals = f", {k.strip()}", f", {v.strip()}"
    return _psql(dsn, f"INSERT INTO team_appraisals (firm_id, member_id, financial_year, rating, decided_by{cols}) "
                      f"VALUES ('{FIRM}', '{ASHA}', '{year}', {rating}, '{PARTNER}'{vals});")


def test_one_appraisal_a_member_a_year(dsn):
    assert _appraise(dsn).returncode == 0
    second = _appraise(dsn, rating=5)
    assert second.returncode != 0 and "team_appraisals_one_a_year" in second.stderr
    assert _appraise(dsn, year="2025-26").returncode == 0


@pytest.mark.parametrize("rating,year,extra", [
    (0, "2026-27", ""), (6, "2026-27", ""), (4, "2026", ""),
    (4, "2026-27", "increment_monthly_paise = -1"), (4, "2026-27", "increment_monthly_paise = 500000"),
])
def test_what_cannot_be_an_appraisal_is_refused(dsn, rating, year, extra):
    r = _appraise(dsn, extra, year=year, rating=rating)
    assert r.returncode != 0 and "check" in r.stderr.lower(), r.stderr


def test_a_signed_in_session_reaches_nothing_and_the_member_takes_their_appraisals(dsn):
    assert _appraise(dsn).returncode == 0
    r = _psql(dsn, f"SET request.jwt.claims = '{{\"sub\": \"{PARTNER_AUTH}\", \"role\": \"authenticated\"}}'; "
                   "SET ROLE authenticated; SELECT count(*) FROM team_appraisals;")
    assert r.returncode != 0 and "permission denied" in r.stderr
    assert _psql(dsn, f"DELETE FROM users WHERE id = '{ASHA}';").returncode == 0
    assert _psql(dsn, "SELECT count(*) FROM team_appraisals;", tuples=True).stdout.strip() == "0"


def test_it_runs_twice_and_its_rollback_removes_the_table(dsn):
    _run(dsn, MIGRATION)
    _run(dsn, ROLLBACK)
    r = _psql(dsn, "SELECT to_regclass('public.team_appraisals') IS NULL;", tuples=True)
    assert r.stdout.strip() == "t"
    _run(dsn, MIGRATION)
    assert _appraise(dsn).returncode == 0


def test_a_member_of_another_firm_is_refused(dsn):
    """`guard_member_firm` makes the database refuse an appraisal naming a member, or a decider, of another firm."""
    other_firm, other, other_auth = "83000000-0000-0000-0000-000000000002", "83000000-0000-0000-0000-00000000000c", "83000000-1111-0000-0000-000000000003"
    r = _psql(dsn, f"""
        INSERT INTO auth.users (id, email) VALUES ('{other_auth}', 'o@t.in');
        INSERT INTO firms (id, name, email) VALUES ('{other_firm}', 'G', 'g@t.in');
        INSERT INTO users (id, firm_id, auth_user_id, email, full_name, role, is_active)
             VALUES ('{other}', '{other_firm}', '{other_auth}', 'o@t.in', 'O', 'Executive', true);
    """)
    assert r.returncode == 0, r.stderr
    as_member = _psql(dsn, f"INSERT INTO team_appraisals (firm_id, member_id, financial_year, rating, decided_by) "
                           f"VALUES ('{FIRM}', '{other}', '2026-27', 4, '{PARTNER}');")
    assert as_member.returncode != 0
    as_decider = _psql(dsn, f"INSERT INTO team_appraisals (firm_id, member_id, financial_year, rating, decided_by) "
                            f"VALUES ('{FIRM}', '{ASHA}', '2026-27', 4, '{other}');")
    assert as_decider.returncode != 0


def test_the_table_keeps_an_edit_log(dsn):
    """A personnel decision is audited row by row: the audit trigger is on the table, and a change leaves an audit row."""
    trig = _psql(dsn, "SELECT count(*) FROM pg_trigger WHERE tgrelid = 'public.team_appraisals'::regclass "
                      "AND tgname = 'trg_audit_capture' AND NOT tgisinternal;", tuples=True)
    assert trig.returncode == 0, trig.stderr
    assert trig.stdout.strip() == "1"
    # The trigger records a write that names who made it (a signed-in caller, or the person the API carries); the Partner here.
    write = _psql(dsn, f"""SET request.jwt.claims = '{{"sub":"{PARTNER_AUTH}"}}';
        INSERT INTO team_appraisals (firm_id, member_id, financial_year, rating, decided_by)
             VALUES ('{FIRM}', '{ASHA}', '2026-27', 4, '{PARTNER}');""")
    assert write.returncode == 0, write.stderr
    logged = _psql(dsn, "SELECT count(*) FROM audit_log WHERE metadata->>'table' = 'team_appraisals';", tuples=True)
    assert logged.returncode == 0, logged.stderr
    assert int(logged.stdout.strip()) == 1

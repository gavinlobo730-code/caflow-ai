"""Migration 923 on real Postgres: `it_notices` is gone with whatever it held moved into the register, and no signed-in session writes the register (POST-A-917)."""
from __future__ import annotations

import os
import shutil
import subprocess
import uuid
from pathlib import Path

import pytest

_ADMIN = os.environ.get("HARNESS_PG")
pytestmark = pytest.mark.skipif(not _ADMIN or not shutil.which("psql"), reason="needs HARNESS_PG and psql on PATH")

NAME = "923_the_income_tax_notices_old_table_is_dropped_and_the_register_is_written_by_the_api_only"
MIGRATIONS = Path(__file__).resolve().parents[1] / "migrations"
FIRM, CLIENT = "92300000-0000-0000-0000-000000000001", "92300000-0000-0000-0000-0000000000c1"
TYPED, EMPTY = "92300000-0000-0000-0000-0000000000e1", "92300000-0000-0000-0000-0000000000e2"


def _psql(dsn, sql):
    return subprocess.run(["psql", dsn, "-v", "ON_ERROR_STOP=1", "-X", "-tA", "-c", sql], capture_output=True, text=True)


def _one(dsn, sql) -> str:
    r = _psql(dsn, sql)
    assert r.returncode == 0, r.stderr
    return r.stdout.strip()


def _run(dsn, suffix=""):
    return subprocess.run(["psql", dsn, "-v", "ON_ERROR_STOP=1", "-X", "-q", "-f", str(MIGRATIONS / f"{NAME}{suffix}.sql")], capture_output=True, text=True)


@pytest.fixture()
def db(pg_template):
    admin = _ADMIN.strip()
    name = f"c5_m923_{uuid.uuid4().hex[:12]}"
    if _psql(f"{admin} dbname=postgres", f'CREATE DATABASE "{name}" TEMPLATE "{pg_template.name}";').returncode != 0:
        pytest.skip("could not create throwaway db")
    dsn = f"{admin} dbname={name}"
    try:
        _one(dsn, f"""INSERT INTO firms (id, name, email) VALUES ('{FIRM}', 'F', 'f@t.in');
                      INSERT INTO clients (id, firm_id, client_name, entity_type) VALUES ('{CLIENT}', '{FIRM}', 'C', 'Private Limited');""")
        yield dsn
    finally:
        _psql(f"{admin} dbname=postgres", f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE);')


def test_the_old_table_is_gone_and_a_signed_in_session_only_reads_the_register(db):
    assert _one(db, "SELECT to_regclass('public.it_notices') IS NULL") == "t"
    held = _one(db, """SELECT string_agg(r.rolname || ' ' || v, ', ' ORDER BY r.rolname, v) FROM pg_roles r, unnest(ARRAY['SELECT','INSERT','UPDATE','DELETE','TRUNCATE']) v
                       WHERE r.rolname IN ('authenticated','anon') AND has_table_privilege(r.rolname, 'public.government_notices', v)""")
    assert held == "authenticated SELECT"
    r = _psql(db, f"SET ROLE authenticated; INSERT INTO government_notices (firm_id, client_id, notice_type, authority) VALUES ('{FIRM}', '{CLIENT}', 'other', 'x');")
    assert r.returncode != 0 and "permission denied for table government_notices" in r.stderr
    _one(db, f"SET ROLE service_role; INSERT INTO government_notices (firm_id, client_id, notice_type, authority) VALUES ('{FIRM}', '{CLIENT}', 'other', 'x');")


def test_a_row_typed_on_the_old_screen_is_moved_as_the_screen_would_have_recorded_it(db):
    assert _run(db, "_rollback").returncode == 0
    _one(db, f"""INSERT INTO it_notices (id, firm_id, client_id, notice_type, assessment_year, date_received, amount_demanded_paise, response_due_date, status, notice_storage_path, notes)
                 VALUES ('{TYPED}', '{FIRM}', '{CLIENT}', '143(2)', '2025-26', '2026-09-20', 1234500, '2026-10-20', 'pending', 'f/c/notices/n/a.pdf', 'Scrutiny'),
                        ('{EMPTY}', '{FIRM}', '{CLIENT}', '156', '2024-25', '2026-09-21', 0, NULL, 'appeal', NULL, NULL)""")
    done = _run(db)
    assert done.returncode == 0, done.stderr
    assert _one(db, "SELECT to_regclass('public.it_notices') IS NULL") == "t"
    rows = _one(db, """SELECT notice_type, section, assessment_year, received_on, amount_demanded_paise, response_due_date, status, notice_storage_path, description, ca_approved
                       FROM government_notices ORDER BY section""").splitlines()
    assert rows == ["income_tax_notice|143(2)|2025-26|2026-09-20|1234500|2026-10-20|open|f/c/notices/n/a.pdf|Scrutiny|t",
                    "income_tax_notice|156|2024-25|2026-09-21|||appeal|||t"], "a nil the old screen saved for an empty box is not recorded, never nil"


def test_a_second_run_changes_nothing_and_the_rollback_opens_no_door_on_the_old_table(db):
    assert _run(db).returncode == 0
    assert _run(db, "_rollback").returncode == 0
    assert _one(db, "SELECT has_table_privilege('authenticated', 'public.government_notices', 'INSERT')") == "t"
    assert _one(db, "SELECT bool_or(has_table_privilege(r, 'public.it_notices', v)) FROM unnest(ARRAY['authenticated','anon']) r, unnest(ARRAY['SELECT','INSERT','UPDATE','DELETE']) v") == "f"

"""Migration 925 on real Postgres: a save of an employee's papers is held to the stamp the list was read under (POST-A-736)."""
from __future__ import annotations

import os
import shutil
import subprocess
import uuid
from pathlib import Path

import pytest

_ADMIN = os.environ.get("HARNESS_PG")
pytestmark = pytest.mark.skipif(not _ADMIN or not shutil.which("psql"), reason="needs HARNESS_PG and psql on PATH")

NAME = "925_an_employees_papers_say_when_they_last_changed"
MIGRATIONS = Path(__file__).resolve().parents[1] / "migrations"
FIRM, CLIENT, EMPLOYEE = (f"92500000-0000-0000-0000-0000000000{n}" for n in ("01", "c1", "e1"))


def _psql(dsn, *args):
    return subprocess.run(["psql", dsn, "-v", "ON_ERROR_STOP=1", "-X", "-q", "-tA", *args], capture_output=True, text=True)


def _one(dsn, sql) -> str:
    r = _psql(dsn, "-c", sql)
    assert r.returncode == 0, r.stderr
    return r.stdout.strip()


@pytest.fixture()
def db(pg_template):
    admin = _ADMIN.strip()
    name = f"c5_m925_{uuid.uuid4().hex[:12]}"
    if _psql(f"{admin} dbname=postgres", "-c", f'CREATE DATABASE "{name}" TEMPLATE "{pg_template.name}";').returncode != 0:
        pytest.skip("could not create throwaway db")
    dsn = f"{admin} dbname={name}"
    try:
        _one(dsn, f"""INSERT INTO firms (id, name, email) VALUES ('{FIRM}', 'F', 'f@t.in');
                      INSERT INTO clients (id, firm_id, client_name, entity_type) VALUES ('{CLIENT}', '{FIRM}', 'C', 'Private Limited');
                      INSERT INTO payroll_employees (id, firm_id, client_id, name) VALUES ('{EMPLOYEE}', '{FIRM}', '{CLIENT}', 'Ravi');""")
        yield dsn
    finally:
        _psql(f"{admin} dbname=postgres", "-c", f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE);')


def _save(dsn, stamp: str, held_to: str) -> str:
    return _one(dsn, f"""WITH done AS (UPDATE payroll_employees SET attachments = attachments || '[{{"id": "{stamp}"}}]'::jsonb, attachments_changed_at = '{stamp}'
                         WHERE id = '{EMPLOYEE}' AND attachments_changed_at {held_to} RETURNING 1) SELECT count(*) FROM done;""")


def test_two_saves_of_one_reading_keep_one_and_refuse_the_other(db):
    first, second = "2026-12-27 01:00:00.123456+00", "2026-12-27 01:00:01+00"
    assert _save(db, first, "IS NULL") == "1"
    assert _save(db, second, "IS NULL") == "0", "the second save wrote over the first one's paper"
    assert _save(db, second, f"= '{first}'") == "1"
    assert _one(db, f"SELECT jsonb_array_length(attachments) FROM payroll_employees WHERE id = '{EMPLOYEE}';") == "2"


def test_nobody_signed_in_reads_the_employees_and_a_second_run_changes_nothing(db):
    assert _one(db, "SELECT has_table_privilege('authenticated', 'public.payroll_employees', 'SELECT');") == "f"
    assert _psql(db, "-f", str(MIGRATIONS / f"{NAME}.sql")).returncode == 0
    assert _one(db, f"SELECT attachments_changed_at IS NULL FROM payroll_employees WHERE id = '{EMPLOYEE}';") == "t"


def test_the_rollback_takes_the_stamp_and_leaves_the_papers(db):
    _save(db, "2026-12-27 01:00:00+00", "IS NULL")
    assert _psql(db, "-f", str(MIGRATIONS / f"{NAME}_rollback.sql")).returncode == 0
    assert _one(db, "SELECT count(*) FROM information_schema.columns WHERE table_name = 'payroll_employees' AND column_name = 'attachments_changed_at';") == "0"
    assert _one(db, f"SELECT jsonb_array_length(attachments) FROM payroll_employees WHERE id = '{EMPLOYEE}';") == "1"

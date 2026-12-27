"""Migration 929 (POST-A-068) on real Postgres: one row a client a year says when the income-tax papers were in hand; nobody signed in reaches it, and it
may name only a client and a member of its own firm."""
from __future__ import annotations

import os
import shutil
import subprocess
import uuid
from pathlib import Path

import pytest

_ADMIN = os.environ.get("HARNESS_PG")
pytestmark = pytest.mark.skipif(not _ADMIN or not shutil.which("psql"), reason="needs HARNESS_PG and psql on PATH")

MIGRATIONS = Path(__file__).resolve().parents[1] / "migrations"
STEM = "929_the_day_a_clients_income_tax_papers_came_in_is_recorded"
FIRM, OTHER_FIRM, CLIENT, THEIRS, ASHA, STRANGER = (f"92900000-0000-0000-0000-0000000000{n}" for n in ("01", "02", "c1", "c2", "a1", "a2"))


def _psql(dsn, *args):
    return subprocess.run(["psql", dsn, "-v", "ON_ERROR_STOP=1", "-X", "-q", "-tA", *args], capture_output=True, text=True)


def _one(dsn, sql) -> str:
    r = _psql(dsn, "-c", sql)
    assert r.returncode == 0, r.stderr
    return r.stdout.strip()


def _refused(dsn, sql) -> str:
    r = _psql(dsn, "-c", sql)
    assert r.returncode != 0, sql
    return r.stderr


@pytest.fixture()
def db(pg_template):
    admin = _ADMIN.strip()
    name = f"c5_m929_{uuid.uuid4().hex[:12]}"
    if _psql(f"{admin} dbname=postgres", "-c", f'CREATE DATABASE "{name}" TEMPLATE "{pg_template.name}";').returncode != 0:
        pytest.skip("could not create throwaway db")
    dsn = f"{admin} dbname={name}"
    try:
        assert f"{STEM}.sql" not in pg_template.failed, "929 did not apply, so everything below would pass vacuously"
        _one(dsn, f"""
            INSERT INTO firms (id, name, email) VALUES ('{FIRM}', 'F', 'f@t.in'), ('{OTHER_FIRM}', 'G', 'g@t.in');
            INSERT INTO clients (id, firm_id, client_name, entity_type) VALUES ('{CLIENT}', '{FIRM}', 'C', 'Private Limited'), ('{THEIRS}', '{OTHER_FIRM}', 'D', 'Private Limited');
            INSERT INTO users (id, firm_id, email, full_name, role) VALUES ('{ASHA}', '{FIRM}', 'a@t.in', 'Asha', 'Executive'), ('{STRANGER}', '{OTHER_FIRM}', 's@t.in', 'S', 'Partner');""")
        yield dsn
    finally:
        _psql(f"{admin} dbname=postgres", "-c", f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE);')


def _row(client=CLIENT, year="2025-26", note="NULL", who=ASHA) -> str:
    return (f"INSERT INTO itr_papers_received (firm_id, client_id, financial_year, received_on, note, recorded_by) "
            f"VALUES ('{FIRM}', '{client}', '{year}', '2026-07-12', {note}, '{who}');")


def test_one_row_a_client_a_year_of_its_own_firm_and_its_change_is_logged(db):
    _one(db, _row())
    assert "itr_papers_received_one_a_client_a_year" in _refused(db, _row())
    _one(db, _row(year="2026-27", note="'Form 16 and the bank interest certificates'"))
    assert "itr_papers_received_year_check" in _refused(db, _row(year="2026"))
    assert "itr_papers_received_note_check" in _refused(db, _row(year="2024-25", note="'  '"))
    _refused(db, _row(client=THEIRS, year="2024-25"))
    _refused(db, _row(year="2024-25", who=STRANGER))
    assert _one(db, "SELECT count(*) FROM audit_log WHERE metadata->>'table' = 'itr_papers_received';") == "0", "a statement with no signed-in person is not logged as somebody's"


def test_nobody_signed_in_reaches_it_and_the_policies_stand_behind(db):
    for role in ("authenticated", "anon"):
        assert _one(db, f"SELECT has_table_privilege('{role}', 'public.itr_papers_received', 'SELECT, INSERT, UPDATE, DELETE, TRUNCATE');") == "f"
    assert _one(db, "SELECT relrowsecurity FROM pg_class WHERE oid = 'public.itr_papers_received'::regclass;") == "t"
    assert _one(db, "SELECT count(*) FROM pg_policy WHERE polrelid = 'public.itr_papers_received'::regclass;") == "6"


def test_it_runs_twice_and_rolls_back(db):
    assert _psql(db, "-f", str(MIGRATIONS / f"{STEM}.sql")).returncode == 0
    r = _psql(db, "-f", str(MIGRATIONS / f"{STEM}_rollback.sql"))
    assert r.returncode == 0, r.stderr
    assert _one(db, "SELECT to_regclass('public.itr_papers_received') IS NULL;") == "t"

"""Migration 921 on real Postgres: what a government notice may hold of an income-tax notice, and what the database refuses (POST-B-123)."""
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
FIRM = "92100000-0000-0000-0000-000000000001"
CLIENT = "92100000-0000-0000-0000-0000000000c1"
NOTICE = "92100000-0000-0000-0000-0000000000e1"
NEW = ("section", "assessment_year", "received_on", "amount_demanded_paise", "notice_storage_path", "response_storage_path")


def _psql(dsn, sql):
    return subprocess.run(["psql", dsn, "-v", "ON_ERROR_STOP=1", "-X", "-tA", "-c", sql], capture_output=True, text=True)


def _one(dsn, sql) -> str:
    r = _psql(dsn, sql)
    assert r.returncode == 0, r.stderr
    return r.stdout.strip()


@pytest.fixture()
def db(pg_template):
    admin = _ADMIN.strip()
    name = f"c5_m921_{uuid.uuid4().hex[:12]}"
    if _psql(f"{admin} dbname=postgres", f'CREATE DATABASE "{name}" TEMPLATE "{pg_template.name}";').returncode != 0:
        pytest.skip("could not create throwaway db")
    dsn = f"{admin} dbname={name}"
    try:
        _one(dsn, f"""
          INSERT INTO firms (id, name, email) VALUES ('{FIRM}', 'F', 'f@t.in');
          INSERT INTO clients (id, firm_id, client_name, entity_type) VALUES ('{CLIENT}', '{FIRM}', 'C', 'Private Limited');
          INSERT INTO government_notices (id, firm_id, client_id, notice_type, authority) VALUES ('{NOTICE}', '{FIRM}', '{CLIENT}', 'other', 'GSTN');""")
        yield dsn
    finally:
        _psql(f"{admin} dbname=postgres", f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE);')


def _set(**columns) -> str:
    return f"UPDATE government_notices SET {', '.join(f'{k} = {v}' for k, v in columns.items())} WHERE id = '{NOTICE}';"


def test_a_notice_made_before_holds_nothing_new_and_is_open(db):
    assert _one(db, f"SELECT num_nonnulls({', '.join(NEW)}), status FROM government_notices") == "0|open"


@pytest.mark.parametrize("sql", [
    _set(section="'143(1)'", assessment_year="'2025-26'", received_on="'2026-12-01'", amount_demanded_paise=0),
    _set(amount_demanded_paise=9_00_00_00_000_00),
    _set(notice_storage_path="'f/c/notices/n/a.pdf'", response_storage_path="'f/c/notices/n/b.pdf'"),
    *(_set(status=f"'{word}'") for word in ("open", "in_progress", "responded", "closed", "appeal")),
])
def test_what_it_may_hold(db, sql):
    _one(db, sql)


@pytest.mark.parametrize("sql, constraint", [
    (_set(amount_demanded_paise=-1), "government_notices_amount_demanded_is_not_negative"),
    (_set(status="'pending'"), "government_notices_status_check"),
    (_set(status="''"), "government_notices_status_check"),
])
def test_what_it_refuses(db, sql, constraint):
    r = _psql(db, sql)
    assert r.returncode != 0 and constraint in r.stderr, r.stderr or "it was accepted"


def test_a_second_run_changes_nothing_and_the_rollback_puts_the_table_back(db):
    up = next(p for p in MIGRATIONS.glob("921_*.sql") if not p.name.endswith("_rollback.sql"))
    down = next(MIGRATIONS.glob("921_*_rollback.sql"))
    columns = "SELECT count(*) FROM information_schema.columns WHERE table_schema = 'public' AND table_name = 'government_notices'"
    before = int(_one(db, columns))
    _one(db, up.read_text(encoding="utf-8"))
    assert int(_one(db, columns)) == before
    _one(db, down.read_text(encoding="utf-8"))
    assert int(_one(db, columns)) == before - len(NEW)
    _one(db, _set(status="'pending'"))
    _one(db, _set(status="'open'"))
    _one(db, up.read_text(encoding="utf-8"))
    assert int(_one(db, columns)) == before

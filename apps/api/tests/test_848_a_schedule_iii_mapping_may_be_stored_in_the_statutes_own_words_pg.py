"""Migration 848 on real PostgreSQL: a Schedule III mapping may be stored in the statute's own words (POST-A-595).

WHAT IS PROVEN HERE: every caption the engine presents, now in Schedule III's own spelling, is accepted, and so is every older
spelling (an existing account keeps its mapping); a value that is no caption is still refused; the migration runs twice; the
rollback narrows the check again, so a statute spelling is refused (the negative control).

Runs only when HARNESS_PG is set and psql is on PATH, like every *_pg test.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import uuid
from pathlib import Path

import pytest

from domain.reporting import schedule_iii

MIGRATIONS = Path(__file__).resolve().parents[1] / "migrations"
_ADMIN = os.environ.get("HARNESS_PG")

pytestmark = pytest.mark.skipif(not _ADMIN or shutil.which("psql") is None, reason="needs HARNESS_PG and psql on PATH")

FIRM = "84800000-0000-0000-0000-0000000000f1"
CLIENT = "84800000-0000-0000-0000-0000000000c1"
ACCOUNT = "84800000-0000-0000-0000-0000000000a1"


def _file(rollback: bool) -> Path:
    return next(p for p in sorted(MIGRATIONS.glob("848_*.sql")) if ("rollback" in p.name) == rollback)


def _psql(dsn: str, sql: str) -> subprocess.CompletedProcess:
    return subprocess.run(["psql", dsn, "-X", "-q", "-v", "ON_ERROR_STOP=1", "-c", sql], capture_output=True, text=True)


@pytest.fixture()
def db(pg_template):
    admin = _ADMIN.strip()
    name = f"m848_{uuid.uuid4().hex[:12]}"
    admin_dsn = f"{admin} dbname=postgres"
    if _psql(admin_dsn, f'CREATE DATABASE "{name}" TEMPLATE "{pg_template.name}";').returncode != 0:
        pytest.skip("could not create throwaway db")
    dsn = f"{admin} dbname={name}"
    try:
        assert _file(False).name not in pg_template.failed, "migration 848 did not apply, so everything below would pass vacuously"
        seed = _psql(dsn, f"""
            INSERT INTO firms (id, name, email) VALUES ('{FIRM}', 'F848', 'f848@t.in');
            INSERT INTO clients (id, firm_id, client_name, entity_type, pan)
              VALUES ('{CLIENT}', '{FIRM}', 'C848', 'Private Limited', 'AAACA1234A');
            INSERT INTO chart_of_accounts (id, firm_id, client_id, account_code, account_name, account_type)
              VALUES ('{ACCOUNT}', '{FIRM}', '{CLIENT}', '1201', 'Debtors', 'Asset');
        """)
        assert seed.returncode == 0, seed.stderr
        yield dsn
    finally:
        _psql(admin_dsn, f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE);')


def _map(dsn: str, value: str) -> int:
    quoted = "'" + value.replace("'", "''") + "'"
    return _psql(dsn, f"UPDATE chart_of_accounts SET schedule_iii_mapping = {quoted} WHERE id = '{ACCOUNT}'").returncode


def test_every_statute_caption_and_every_older_spelling_is_accepted(db):
    for caption in sorted(schedule_iii.CAPTIONS):
        assert _map(db, caption) == 0, caption
    for older in sorted(schedule_iii.CAPTION_ALIASES):
        assert _map(db, older) == 0, older
    assert "Property, Plant and Equipment" in schedule_iii.CAPTIONS and "Trade receivables" in schedule_iii.CAPTIONS


def test_a_value_that_is_no_caption_is_still_refused(db):
    assert _map(db, "Miscellaneous") != 0
    assert _map(db, "trade receivables") != 0


def test_the_migration_runs_twice_and_its_rollback_refuses_the_statutes_spelling_again(db):
    assert subprocess.run(["psql", db, "-X", "-q", "-v", "ON_ERROR_STOP=1", "-f", str(_file(False))], capture_output=True).returncode == 0
    assert subprocess.run(["psql", db, "-X", "-q", "-v", "ON_ERROR_STOP=1", "-f", str(_file(True))], capture_output=True).returncode == 0
    assert _map(db, "Property, Plant and Equipment") != 0
    assert _map(db, "Tangible Fixed Assets") == 0

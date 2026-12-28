"""Migration 953 on a real database: the head is a key and nothing else, the migration runs twice, and its rollback takes everything away (POST-A-343).

Runs only when HARNESS_PG is set + psql on PATH; skips in the mock-mode job.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import uuid
from pathlib import Path

import pytest

from domain.income_tax import itr_heads

API_ROOT = Path(__file__).resolve().parents[1]
MIGRATION = next(p for p in API_ROOT.glob("migrations/953_*.sql") if not p.name.endswith("_rollback.sql"))
ROLLBACK = next(API_ROOT.glob("migrations/953_*_rollback.sql"))
_ADMIN = os.environ.get("HARNESS_PG")

pytestmark = pytest.mark.skipif(not _ADMIN or shutil.which("psql") is None, reason="requires HARNESS_PG + psql")

FIRM, ACCOUNT = "95300000-0000-0000-0000-000000000001", "95300000-0000-0000-0000-0000000000a1"
HAS = "SELECT count(*) FROM information_schema.columns WHERE table_name='chart_of_accounts' AND column_name='itr_head'"


def _psql(dsn: str, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(["psql", dsn, "-v", "ON_ERROR_STOP=1", "-X", "-q", "-tA", *args], capture_output=True, text=True)


@pytest.fixture()
def dsn(pg_template):
    name, admin = f"e953_{uuid.uuid4().hex[:12]}", f"{_ADMIN.strip()} dbname=postgres"
    if _psql(admin, "-c", f'CREATE DATABASE "{name}" TEMPLATE "{pg_template.name}";').returncode != 0:
        pytest.skip("could not create throwaway db")
    d = f"{_ADMIN.strip()} dbname={name}"
    try:
        r = _psql(d, "-c", f"""INSERT INTO firms (id, name, email) VALUES ('{FIRM}', 'F', 'f@t.in');
                               INSERT INTO chart_of_accounts (id, firm_id, account_code, account_name, account_type) VALUES ('{ACCOUNT}', '{FIRM}', 'X953', 'Rent', 'Expense');""")
        assert r.returncode == 0, r.stderr
        yield d
    finally:
        _psql(admin, "-c", f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE);')


def _set(dsn: str, value: str) -> subprocess.CompletedProcess:
    return _psql(dsn, "-c", f"UPDATE chart_of_accounts SET itr_head = {value} WHERE id = '{ACCOUNT}' RETURNING itr_head")


def test_every_head_the_code_knows_fits_and_a_sentence_does_not(dsn):
    for key in itr_heads.KEYS:
        assert _set(dsn, f"'{key}'").stdout.strip() == key
    assert _set(dsn, "NULL").returncode == 0
    for wrong in ("''", "'Rents'", "'rents and rates'", "repeat('a', 61)"):
        assert "chart_of_accounts_itr_head_is_a_key" in _set(dsn, wrong).stderr


def test_it_runs_twice_and_its_rollback_takes_it_away(dsn):
    assert _set(dsn, "'rents'").returncode == 0
    assert _psql(dsn, "-f", str(MIGRATION)).returncode == 0
    assert _psql(dsn, "-c", f"SELECT itr_head FROM chart_of_accounts WHERE id = '{ACCOUNT}'").stdout.strip() == "rents"
    assert _psql(dsn, "-f", str(ROLLBACK)).returncode == 0 and _psql(dsn, "-c", HAS).stdout.strip() == "0"
    assert _psql(dsn, "-f", str(MIGRATION)).returncode == 0 and _psql(dsn, "-c", HAS).stdout.strip() == "1"

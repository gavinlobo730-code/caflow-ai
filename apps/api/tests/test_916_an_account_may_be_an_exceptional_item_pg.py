"""Migration 916 on real Postgres (POST-C-151): "Exceptional items" is a caption an account may be mapped to, its misspelling is not, and the rollback
clears the mapping it can no longer hold rather than failing over it."""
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
FIRM = "91600000-0000-0000-0000-000000000001"
CLIENT = "91600000-0000-0000-0000-0000000000c1"
ACCOUNT = ("INSERT INTO chart_of_accounts (firm_id, client_id, account_code, account_name, account_type, schedule_iii_mapping) "
           f"VALUES ('{FIRM}', '{CLIENT}', '{{code}}', 'Account {{code}}', 'Expense', '{{caption}}');")


def _psql(dsn, *args):
    return subprocess.run(["psql", dsn, "-v", "ON_ERROR_STOP=1", "-X", "-tA", *args], capture_output=True, text=True)


def _one(dsn, *args) -> str:
    r = _psql(dsn, *args)
    assert r.returncode == 0, r.stderr
    return r.stdout.strip()


@pytest.fixture()
def db(pg_template):
    admin = _ADMIN.strip()
    name = f"c5_m916_{uuid.uuid4().hex[:12]}"
    if _psql(f"{admin} dbname=postgres", "-c", f'CREATE DATABASE "{name}" TEMPLATE "{pg_template.name}";').returncode != 0:
        pytest.skip("could not create throwaway db")
    dsn = f"{admin} dbname={name}"
    try:
        _one(dsn, "-c", f"""INSERT INTO firms (id, name, email) VALUES ('{FIRM}', 'F', 'f@t.in');
          INSERT INTO clients (id, firm_id, client_name, entity_type) VALUES ('{CLIENT}', '{FIRM}', 'C', 'Private Limited');""")
        yield dsn
    finally:
        _psql(f"{admin} dbname=postgres", "-c", f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE);')


def test_an_account_may_be_an_exceptional_item_and_nothing_else_new(db):
    _one(db, "-c", ACCOUNT.format(code="9901", caption="Exceptional items"))
    _one(db, "-c", ACCOUNT.format(code="9902", caption="Other expenses"))
    r = _psql(db, "-c", ACCOUNT.format(code="9903", caption="Exceptional Item"))
    assert r.returncode != 0 and "chart_of_accounts_schedule_iii_mapping_check" in r.stderr


def test_the_rollback_clears_the_mapping_and_the_migration_applies_again(db):
    _one(db, "-c", ACCOUNT.format(code="9901", caption="Exceptional items") + ACCOUNT.format(code="9902", caption="Other expenses"))
    up = next(MIGRATIONS.glob("916_*_item.sql"))
    _one(db, "-q", "-f", str(up.with_name(up.stem + "_rollback.sql")))
    assert _one(db, "-c", "SELECT string_agg(coalesce(schedule_iii_mapping, '-'), ',' ORDER BY account_code) FROM chart_of_accounts "
                          f"WHERE client_id = '{CLIENT}'") == "-,Other expenses"
    assert _psql(db, "-c", ACCOUNT.format(code="9904", caption="Exceptional items")).returncode != 0
    _one(db, "-q", "-f", str(up))
    _one(db, "-c", ACCOUNT.format(code="9904", caption="Exceptional items"))

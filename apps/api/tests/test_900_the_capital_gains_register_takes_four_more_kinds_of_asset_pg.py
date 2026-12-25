"""Migration 900 on real PostgreSQL: the capital gains register takes a debt fund, an unlisted share, a crypto asset and gold
(POST-A-864).

WHAT IS PROVEN HERE: every word the engine lists is accepted; a word it does not list is still refused; the migration runs twice; the
rollback refuses a new entry of an added kind (the negative control), keeps the one already recorded, and still takes the older words.

Runs only when HARNESS_PG is set and psql is on PATH, like every *_pg test.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import uuid
from pathlib import Path

import pytest

from domain.income_tax.capital_gains_engine import REGISTER_ASSET_TYPES

MIGRATIONS = Path(__file__).resolve().parents[1] / "migrations"
_ADMIN = os.environ.get("HARNESS_PG")

pytestmark = pytest.mark.skipif(not _ADMIN or shutil.which("psql") is None, reason="needs HARNESS_PG and psql on PATH")

FIRM = "90000000-0000-0000-0000-0000000000f1"
CLIENT = "90000000-0000-0000-0000-0000000000c1"


def _file(rollback: bool) -> Path:
    return next(p for p in sorted(MIGRATIONS.glob("900_*.sql")) if ("rollback" in p.name) == rollback)


def _psql(dsn: str, sql: str) -> subprocess.CompletedProcess:
    return subprocess.run(["psql", dsn, "-X", "-q", "-A", "-t", "-v", "ON_ERROR_STOP=1", "-c", sql], capture_output=True, text=True)


def _run(dsn: str, path: Path) -> int:
    return subprocess.run(["psql", dsn, "-X", "-q", "-v", "ON_ERROR_STOP=1", "-f", str(path)], capture_output=True).returncode


@pytest.fixture()
def db(pg_template):
    admin = _ADMIN.strip()
    name = f"m900_{uuid.uuid4().hex[:12]}"
    admin_dsn = f"{admin} dbname=postgres"
    if _psql(admin_dsn, f'CREATE DATABASE "{name}" TEMPLATE "{pg_template.name}";').returncode != 0:
        pytest.skip("could not create throwaway db")
    dsn = f"{admin} dbname={name}"
    try:
        assert _file(False).name not in pg_template.failed, "migration 900 did not apply, so everything below would pass vacuously"
        seed = _psql(dsn, f"""
            INSERT INTO firms (id, name, email) VALUES ('{FIRM}', 'F900', 'f900@t.in');
            INSERT INTO clients (id, firm_id, client_name, entity_type, pan)
              VALUES ('{CLIENT}', '{FIRM}', 'C900', 'Proprietorship', 'AAAPA1234A');
        """)
        assert seed.returncode == 0, seed.stderr
        yield dsn
    finally:
        _psql(admin_dsn, f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE);')


def _insert(dsn: str, asset_type: str) -> subprocess.CompletedProcess:
    return _psql(dsn, f"""
        INSERT INTO capital_gains (firm_id, client_id, asset_description, asset_type, purchase_date, sale_date,
                                   purchase_cost_paise, sale_value_paise)
        VALUES ('{FIRM}', '{CLIENT}', '{asset_type}', '{asset_type}', '2023-06-01', '2025-09-01', 100, 200)""")


def test_the_register_takes_every_kind_the_engine_lists_and_nothing_else(db):
    for asset_type in REGISTER_ASSET_TYPES:
        done = _insert(db, asset_type)
        assert done.returncode == 0, (asset_type, done.stderr)
    for asset_type in ("equity", "crypto", "VDA"):
        refused = _insert(db, asset_type)
        assert refused.returncode != 0 and "capital_gains_asset_type_check" in refused.stderr, asset_type


def test_the_migration_runs_twice_and_its_rollback_refuses_a_new_entry_and_keeps_the_old_one(db):
    assert _run(db, _file(False)) == 0
    assert _insert(db, "vda").returncode == 0
    assert _run(db, _file(True)) == 0
    assert _insert(db, "gold").returncode != 0
    assert _insert(db, "bonds").returncode == 0
    assert _psql(db, "SELECT count(*) FROM capital_gains WHERE asset_type = 'vda'").stdout.strip() == "1"

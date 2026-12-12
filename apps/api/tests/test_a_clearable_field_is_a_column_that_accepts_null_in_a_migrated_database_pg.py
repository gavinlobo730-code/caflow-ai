"""A field an edit may clear is a column that accepts NULL in a database built from the migrations (POST-A-399).

`tests/test_an_emptied_box_on_an_edit_clears_the_stored_value.py` holds every `CLEARABLE` name to a NULL-able column of the production schema
snapshot of 3 September 2026. That snapshot goes stale by design (docs/schema-drift.md), so a migration that made one of these columns NOT NULL
after it would pass there, and the clear would answer 500 in production. This file asks the same question of a database built from every
migration, so it is current on every run. Runs only when HARNESS_PG is set + psql on PATH.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import uuid
from pathlib import Path

import pytest

from tests.test_an_emptied_box_on_an_edit_clears_the_stored_value import (
    CLEARABLE_MODELS, MASTER_MODELS, SETTING_MODELS, _COLUMN_OF,
)

API_ROOT = Path(__file__).resolve().parents[1]
RUNNER = API_ROOT / "scripts" / "db" / "apply_migrations.py"
_ADMIN = os.environ.get("HARNESS_PG")
ALL = CLEARABLE_MODELS + MASTER_MODELS + SETTING_MODELS

pytestmark = pytest.mark.skipif(not _ADMIN or shutil.which("psql") is None or not RUNNER.exists(),
                                reason="needs HARNESS_PG + psql")


def _psql(dsn: str, sql: str) -> subprocess.CompletedProcess:
    return subprocess.run(["psql", dsn, "-v", "ON_ERROR_STOP=1", "-X", "-q", "-tA", "-f", "-"], input=sql, capture_output=True, text=True)


@pytest.fixture(scope="module")
def nullable(pg_template):
    admin = _ADMIN.strip()
    name = f"clearable_{uuid.uuid4().hex[:8]}"
    admin_dsn = f"{admin} dbname=postgres"
    if _psql(admin_dsn, f'CREATE DATABASE "{name}" TEMPLATE "{pg_template.name}";').returncode != 0:
        pytest.skip("could not create throwaway db")
    try:
        tables = ", ".join(f"'{t}'" for _, t in ALL)
        r = _psql(f"{admin} dbname={name}", "SELECT table_name || '.' || column_name || '=' || is_nullable FROM information_schema.columns "
                                            f"WHERE table_schema = 'public' AND table_name IN ({tables});")
        assert r.returncode == 0, r.stderr
        yield dict(line.split("=", 1) for line in r.stdout.split())
    finally:
        _psql(admin_dsn, f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE);')


def test_the_check_is_not_vacuous(nullable):
    assert len({k.split(".")[0] for k in nullable}) == len({t for _, t in ALL}), "a table the clearable models write is missing from the database"


@pytest.mark.parametrize("model,table", ALL, ids=[t for _, t in ALL])
def test_every_clearable_name_is_a_column_that_accepts_null(nullable, model, table):
    for name in sorted(getattr(model, "CLEARABLE", frozenset())):
        column = f"{table}.{_COLUMN_OF.get((table, name), name)}"
        assert column in nullable, f"{column} does not exist in a database built from the migrations"
        assert nullable[column] == "YES", f"{column} is NOT NULL in a database built from the migrations: clearing it would be a 500"

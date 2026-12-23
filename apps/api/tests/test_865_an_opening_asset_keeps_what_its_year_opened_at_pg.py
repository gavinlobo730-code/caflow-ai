"""Migration 865 on real PostgreSQL (POST-B-219).

WHAT IS PROVEN HERE
    * What an asset had accumulated when its position's year opened is a nullable paise column with no default, held only beside an opening
      position and never below nil: an asset acquired here cannot carry one, and removing the position does not leave one behind.
    * The migration runs twice, its rollback takes the column away and leaves the row as it was, and the browser gains no write.

Runs only when HARNESS_PG is set and psql is on PATH, like every *_pg test.
"""
from __future__ import annotations

import subprocess

import pytest

from tests.test_an_asset_can_arrive_with_its_depreciation_pg import (  # noqa: F401  (db is the fixture)
    API_ROOT, CLIENT, _opening_asset, _ordinary_asset, _psql, _rows, db, pytestmark)

COLUMN = "opening_year_accumulated_paise"


def _run(dsn: str, rollback: bool = False) -> None:
    path = next(p for p in sorted((API_ROOT / "migrations").glob("865_*.sql")) if ("rollback" in p.name) == rollback)
    out = subprocess.run(["psql", dsn, "-v", "ON_ERROR_STOP=1", "-X", "-q", "-f", str(path)], capture_output=True, text=True)
    assert out.returncode == 0, out.stderr


def _set(dsn: str, code: str, value: str):
    return _psql(dsn, f"UPDATE fixed_assets SET {COLUMN} = {value} WHERE client_id = '{CLIENT}' AND asset_code = '{code}';")


def _held(dsn: str, code: str) -> list[str]:
    return _rows(dsn, f"SELECT coalesce({COLUMN}::text, 'null') FROM fixed_assets WHERE client_id = '{CLIENT}' AND asset_code = '{code}';")


def test_the_column_is_nullable_paise_with_no_default(db):  # noqa: F811
    assert _rows(db, f"""SELECT data_type || '|' || is_nullable || '|' || coalesce(column_default, '') FROM information_schema.columns
                          WHERE table_schema = 'public' AND table_name = 'fixed_assets' AND column_name = '{COLUMN}';""") == ["bigint|YES|"]


def test_it_belongs_to_an_opening_position_and_is_never_negative(db):  # noqa: F811
    assert _ordinary_asset(db).returncode == 0 and _opening_asset(db, position="2026-09-30").returncode == 0
    assert _held(db, "TAG-1") == _held(db, "TAG-2") == ["null"]
    assert _set(db, "TAG-2", "3300000").returncode == 0 and _set(db, "TAG-2", "0").returncode == 0
    for code, value in (("TAG-1", "0"), ("TAG-2", "-1")):
        refused = _set(db, code, value)
        assert refused.returncode != 0 and "opening_year_accumulated_belongs_to_a_position" in refused.stderr
    gone = _psql(db, "UPDATE fixed_assets SET opening_position_date = NULL WHERE asset_code = 'TAG-2';")
    assert gone.returncode != 0, "the figure would be left with no position to belong to"


def test_it_runs_twice_and_its_rollback_puts_the_table_back(db):  # noqa: F811
    assert _opening_asset(db, position="2026-09-30").returncode == 0 and _set(db, "TAG-2", "3300000").returncode == 0
    _run(db)
    _run(db)
    assert _held(db, "TAG-2") == ["3300000"]
    _run(db, rollback=True)
    assert _rows(db, f"SELECT count(*)::text FROM information_schema.columns WHERE table_name = 'fixed_assets' AND column_name = '{COLUMN}';") == ["0"]
    assert _rows(db, "SELECT opening_position_date::text || '|' || accumulated_depreciation_paise FROM fixed_assets;") == ["2026-09-30|4000000"]
    _run(db)
    assert _held(db, "TAG-2") == ["null"]


@pytest.mark.parametrize("privilege", ["INSERT", "UPDATE"])
def test_the_browser_gains_no_write(db, privilege):  # noqa: F811
    assert _rows(db, f"SELECT has_column_privilege('authenticated', 'public.fixed_assets', '{COLUMN}', '{privilege}')::text;") == ["false"]

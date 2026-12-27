"""Migration 949 on a real database: a recorded asset is split into the whole and a part of it, in one transaction, and put together again (POST-B-214).

WHAT ONLY POSTGRES CAN PROVE
    * both rows are written, everything not sent is the asset's own (its entry, its place, its tax facts) and the bill stays with the whole;
    * two rows that do not add up to the asset are refused and nothing is changed, and so is an asset that moved since it was read;
    * the register's version moves with the cost, so a month being posted on the figure from before the split misses, and still with what 866 added;
    * a part put back gives everything back, to the paisa, and is refused once either was charged;
    * a signed-in session may call neither function; the rollback puts 866's trigger function back.

Runs only when HARNESS_PG is set + psql on PATH; skips in the mock-mode job.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import uuid
from pathlib import Path

import pytest

from domain.fixed_assets import split

API_ROOT = Path(__file__).resolve().parents[1]
MIGRATION = next(p for p in API_ROOT.glob("migrations/949_*.sql") if not p.name.endswith("_rollback.sql"))
ROLLBACK = next(API_ROOT.glob("migrations/949_*_rollback.sql"))
_ADMIN = os.environ.get("HARNESS_PG")

pytestmark = pytest.mark.skipif(not _ADMIN or shutil.which("psql") is None, reason="requires HARNESS_PG + psql")

FIRM, CLIENT, OTHER = "94900000-0000-0000-0000-000000000001", "94900000-0000-0000-0000-0000000000a1", "94900000-0000-0000-0000-0000000000b2"
PLANT, BILL, ENTRY = "94900000-2222-0000-0000-000000000001", "94900000-3333-0000-0000-000000000001", "94900000-4444-0000-0000-000000000001"
FIGURES = "purchase_cost_paise, accumulated_depreciation_paise, current_wdv_paise, salvage_value_paise, igst_paise, depreciation_fy_start_accum_paise, estimate_accumulated_paise"


def _psql(dsn: str, sql: str, tuples: bool = False) -> subprocess.CompletedProcess:
    args = ["psql", dsn, "-v", "ON_ERROR_STOP=1", "-X", "-q"] + (["-tA"] if tuples else [])
    return subprocess.run(args + ["-c", sql], capture_output=True, text=True)


def _ok(dsn: str, sql: str) -> None:
    r = _psql(dsn, sql)
    assert r.returncode == 0, r.stderr


def _val(dsn: str, sql: str) -> str:
    r = _psql(dsn, sql, tuples=True)
    assert r.returncode == 0, r.stderr
    return r.stdout.strip()


def _refused(dsn: str, sql: str, words: str) -> None:
    r = _psql(dsn, sql)
    assert r.returncode != 0, f"accepted: {sql}"
    assert words in r.stderr, r.stderr


@pytest.fixture(scope="module")
def dsn(pg_template):
    admin, name = _ADMIN.strip(), f"e949_{uuid.uuid4().hex[:12]}"
    if _psql(f"{admin} dbname=postgres", f'CREATE DATABASE "{name}" TEMPLATE "{pg_template.name}";').returncode != 0:
        pytest.skip("could not create throwaway db")
    d = f"{admin} dbname={name}"
    try:
        _ok(d, f"""
            INSERT INTO firms (id, name, email) VALUES ('{FIRM}', 'F', 'f@t.in');
            INSERT INTO clients (id, firm_id, client_name, entity_type) VALUES ('{CLIENT}', '{FIRM}', 'A', 'Proprietorship'), ('{OTHER}', '{FIRM}', 'B', 'Proprietorship');
            INSERT INTO journal_entries (id, firm_id, client_id, entry_date, reference_no, narration, entry_type, is_posted, source_type)
                VALUES ('{ENTRY}', '{FIRM}', '{CLIENT}', '2020-04-01', 'FA-ACQ-FA-0001', 'Bought', 'Journal', false, 'fixed_asset');
        """)
        yield d
    finally:
        _psql(f"{admin} dbname=postgres", f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE);')


@pytest.fixture()
def plant(dsn):
    _ok(dsn, f"""
        DELETE FROM fixed_assets WHERE component_of IS NOT NULL; DELETE FROM fixed_assets;
        INSERT INTO fixed_assets (id, firm_id, client_id, asset_code, asset_name, asset_category, purchase_date, purchase_cost_paise, salvage_value_paise,
            useful_life_years, depreciation_method, wdv_rate_percent, accumulated_depreciation_paise, current_wdv_paise, depreciation_posted_through, depreciation_fy,
            depreciation_fy_start_accum_paise, igst_paise, location, journal_entry_id, estimate_from, estimate_accumulated_paise)
        VALUES ('{PLANT}', '{FIRM}', '{CLIENT}', 'FA-0001', 'Boiler', 'Plant & Machinery', '2020-04-01', 10000000, 500001, 15, 'WDV', 18.10, 5500000, 4500000,
            '2024-11-30', '2024-25', 4800000, 1800001, 'Works', '{ENTRY}', '2023-04-01', 3700003);
        INSERT INTO fixed_asset_shift_days (firm_id, client_id, asset_id, month_start, double_days) VALUES
            ('{FIRM}', '{CLIENT}', '{PLANT}', '2024-11-01', 3), ('{FIRM}', '{CLIENT}', '{PLANT}', '2024-12-01', 4);
    """)
    return json.loads(_val(dsn, f"SELECT to_jsonb(a) FROM fixed_assets a WHERE id = '{PLANT}'"))


def _call(asset: dict, code: str = "FA-0002", cost: int = 3_000_033, version=None, whole=None) -> str:
    plan = split.plan(asset, split.PartAsked("Burner", cost, 8, asset_code=code), year_of_through="2024-25", at="2026-12-28T00:00:00+00:00", by=None)
    v = asset["register_version"] if version is None else version
    return (f"SELECT split_fixed_asset('{FIRM}', '{asset['client_id']}', '{asset['id']}', {v}, "
            f"$j${json.dumps({**plan.whole, **(whole or {})})}$j$, $j${json.dumps(plan.part)}$j$)")


def _figures(dsn, asset_id: str) -> str:
    return _val(dsn, f"SELECT {FIGURES} FROM fixed_assets WHERE id = '{asset_id}'")


def test_both_rows_are_written_and_the_part_is_the_asset_in_everything_else(dsn, plant):
    part = _val(dsn, _call(plant))
    sums = _val(dsn, f"SELECT sum(purchase_cost_paise), sum(accumulated_depreciation_paise), sum(current_wdv_paise), sum(igst_paise) FROM fixed_assets WHERE id IN ('{PLANT}', '{part}')")
    assert sums == "10000000|5500000|4500000|1800001"
    assert _val(dsn, f"""SELECT component_of, journal_entry_id, purchase_bill_id IS NULL, location, asset_name, useful_life_years, estimate_from, purchase_date, register_version
                           FROM fixed_assets WHERE id = '{part}'""") == f"{PLANT}|{ENTRY}|t|Works|Burner|8|2024-12-01|2020-04-01|0"
    assert _val(dsn, f"SELECT month_start, double_days FROM fixed_asset_shift_days WHERE asset_id = '{part}'") == "2024-12-01|4", "days of months charged already stay where they were charged"
    assert _val(dsn, f"SELECT register_version FROM fixed_assets WHERE id = '{PLANT}'") == str(plant["register_version"] + 1)


def test_two_that_do_not_add_up_and_an_asset_that_moved_change_nothing(dsn, plant):
    was = _figures(dsn, PLANT)
    _refused(dsn, _call(plant, whole={"accumulated_depreciation_paise": 1}), "do not add up to the asset (accumulated_depreciation_paise")
    _refused(dsn, _call(plant, version=plant["register_version"] + 1), "changed while it was being split")
    _refused(dsn, _call({**plant, "client_id": OTHER}), "Asset not found")
    assert _figures(dsn, PLANT) == was and _val(dsn, "SELECT count(*) FROM fixed_assets") == "1"
    _ok(dsn, f"UPDATE fixed_assets SET is_disposed = true WHERE id = '{PLANT}'")
    _refused(dsn, _call(plant, version=plant["register_version"] + 1), "Only a whole asset still in use")


def test_a_part_put_back_gives_everything_back_and_one_charged_since_does_not(dsn, plant):
    was = _figures(dsn, PLANT)
    first = _val(dsn, _call(plant))
    now = json.loads(_val(dsn, f"SELECT to_jsonb(a) FROM fixed_assets a WHERE id = '{PLANT}'"))
    second = _val(dsn, _call(now, code="FA-0003", cost=1_111_111))
    back = lambda part: f"SELECT take_back_fixed_asset_split('{FIRM}', '{CLIENT}', '{part}', NULL)"  # noqa: E731
    _ok(dsn, f"UPDATE fixed_assets SET depreciation_posted_through = '2024-12-31' WHERE id = '{first}'")
    _refused(dsn, back(first), "Depreciation has been charged since the asset was split")
    _ok(dsn, f"UPDATE fixed_assets SET depreciation_posted_through = '2024-11-30' WHERE id = '{first}'")
    # In either order: the first part out goes back first, and the months before stay under one entry while the second is still out.
    assert _val(dsn, back(first)) == PLANT
    assert _val(dsn, f"SELECT split_through, deleted_at IS NOT NULL FROM fixed_assets WHERE id = '{PLANT}'") == "2024-11-30|f"
    _ok(dsn, back(second))
    assert _figures(dsn, PLANT) == was
    assert _val(dsn, f"SELECT split_through IS NULL, split_year_opening_paise IS NULL, estimate_from FROM fixed_assets WHERE id = '{PLANT}'") == "t|t|2023-04-01"
    assert _val(dsn, "SELECT count(*) FROM fixed_assets WHERE deleted_at IS NOT NULL") == "2"
    _refused(dsn, back(first), "Asset not found")


def test_a_component_recorded_on_its_own_or_with_papers_is_not_put_back(dsn, plant):
    own = "94900000-2222-0000-0000-000000000009"
    _ok(dsn, f"""INSERT INTO fixed_assets (id, firm_id, client_id, asset_code, asset_name, asset_category, purchase_date, purchase_cost_paise, component_of)
                 VALUES ('{own}', '{FIRM}', '{CLIENT}', 'FA-0009', 'Pump', 'Plant & Machinery', '2024-04-01', 100, '{PLANT}')""")
    _refused(dsn, f"SELECT take_back_fixed_asset_split('{FIRM}', '{CLIENT}', '{own}', NULL)", "was recorded on its own")
    part = _val(dsn, _call(plant))
    _ok(dsn, f"UPDATE fixed_assets SET attachments = '[{{\"path\": \"x\"}}]' WHERE id = '{part}'")
    _refused(dsn, f"SELECT take_back_fixed_asset_split('{FIRM}', '{CLIENT}', '{part}', NULL)", "Papers are kept with FA-0002")
    _refused(dsn, f"UPDATE fixed_assets SET component_of = NULL WHERE id = '{part}'", "fixed_assets_a_part_stays_a_component")


def test_the_register_version_moves_with_the_cost_and_with_what_it_moved_with_before(dsn, plant):
    version = lambda: int(_val(dsn, f"SELECT register_version FROM fixed_assets WHERE id = '{PLANT}'"))  # noqa: E731
    at = version()
    for change in ("purchase_cost_paise = 10000001", "extra_shift_class = 'plant_general'", "shift_days_changed_at = now()", "estimate_from = '2023-05-01'"):
        _ok(dsn, f"UPDATE fixed_assets SET {change} WHERE id = '{PLANT}'")
        assert version() == at + 1, change
        at += 1
    _ok(dsn, f"UPDATE fixed_assets SET notes = 'x' WHERE id = '{PLANT}'")
    assert version() == at


def test_no_signed_in_session_may_call_either_and_the_rollback_is_whole(dsn):
    for fn in ("split_fixed_asset(uuid, uuid, uuid, bigint, jsonb, jsonb)", "take_back_fixed_asset_split(uuid, uuid, uuid, uuid)"):
        assert _val(dsn, f"SELECT has_function_privilege('authenticated', 'public.{fn}', 'EXECUTE'), has_function_privilege('service_role', 'public.{fn}', 'EXECUTE')") == "f|t"
    for path in (ROLLBACK, MIGRATION, MIGRATION):
        r = subprocess.run(["psql", dsn, "-v", "ON_ERROR_STOP=1", "-X", "-q", "-f", str(path)], capture_output=True, text=True)
        assert r.returncode == 0, r.stderr
        body = _val(dsn, "SELECT prosrc FROM pg_proc WHERE proname = 'fixed_assets_bump_register_version'")
        assert "shift_days_changed_at" in body and ("purchase_cost_paise" in body) is (path is MIGRATION)

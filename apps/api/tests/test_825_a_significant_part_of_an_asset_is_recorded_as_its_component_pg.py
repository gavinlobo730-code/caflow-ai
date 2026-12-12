"""Migration 825 on a real database: a significant part of an asset is recorded as its component (POST-B-214, Schedule II para 4(a)).

WHAT ONLY POSTGRES CAN PROVE
    * a component names an asset of the same firm and client, and is refused one of another client or another firm;
    * one level only: a component of a component is refused, and an asset that has components is not made a component;
    * an asset is not a component of itself (the CHECK), and a parent with components does not move to another client;
    * a parent with a component cannot be hard-deleted (the foreign key restricts);
    * the migration runs twice and its rollback removes the column, the trigger and the function, after which it applies again.

Runs only when HARNESS_PG is set + psql on PATH; skips in the mock-mode job.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import uuid
from pathlib import Path

import pytest

API_ROOT = Path(__file__).resolve().parents[1]
MIGRATION = next(API_ROOT.glob("migrations/825_a_significant_part_of_an_asset_is_recorded_as_its_component.sql"))
ROLLBACK = next(API_ROOT.glob("migrations/825_*_rollback.sql"))
_ADMIN = os.environ.get("HARNESS_PG")

pytestmark = pytest.mark.skipif(not _ADMIN or shutil.which("psql") is None, reason="requires HARNESS_PG + psql")

FIRM, OTHER_FIRM = "92500000-0000-0000-0000-000000000001", "92500000-0000-0000-0000-000000000002"
CLIENT_A, CLIENT_B, FOREIGN = ("92500000-0000-0000-0000-0000000000a1", "92500000-0000-0000-0000-0000000000b2",
                               "92500000-0000-0000-0000-0000000000d4")
PLANE, ENGINE, SEATS, VAN, DESK = (f"92500000-2222-0000-0000-00000000000{i}" for i in range(1, 6))


def _psql(dsn: str, sql: str, tuples: bool = False) -> subprocess.CompletedProcess:
    args = ["psql", dsn, "-v", "ON_ERROR_STOP=1", "-X", "-q"] + (["-tA"] if tuples else [])
    return subprocess.run(args + ["-c", sql], capture_output=True, text=True)


def _ok(dsn: str, sql: str) -> None:
    r = _psql(dsn, sql)
    assert r.returncode == 0, r.stderr


def _refused(dsn: str, sql: str, words: str) -> None:
    r = _psql(dsn, sql)
    assert r.returncode != 0, f"accepted: {sql}"
    assert words in r.stderr, r.stderr


def _val(dsn: str, sql: str) -> str:
    r = _psql(dsn, sql, tuples=True)
    assert r.returncode == 0, r.stderr
    return r.stdout.strip()


def _run(dsn: str, path: Path) -> None:
    r = subprocess.run(["psql", dsn, "-v", "ON_ERROR_STOP=1", "-X", "-q", "-f", str(path)], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr


@pytest.fixture()
def dsn(pg_template):
    admin = _ADMIN.strip()
    name = f"e825_{uuid.uuid4().hex[:12]}"
    admin_dsn = f"{admin} dbname=postgres"
    if _psql(admin_dsn, f'CREATE DATABASE "{name}" TEMPLATE "{pg_template.name}";').returncode != 0:
        pytest.skip("could not create throwaway db")
    d = f"{admin} dbname={name}"
    try:
        _ok(d, f"""
            INSERT INTO firms (id, name, email) VALUES ('{FIRM}', 'F', 'f@t.in'), ('{OTHER_FIRM}', 'G', 'g@t.in');
            INSERT INTO clients (id, firm_id, client_name, entity_type) VALUES
                ('{CLIENT_A}', '{FIRM}', 'A', 'Proprietorship'), ('{CLIENT_B}', '{FIRM}', 'B', 'Proprietorship'),
                ('{FOREIGN}', '{OTHER_FIRM}', 'X', 'Proprietorship');
            INSERT INTO fixed_assets (id, firm_id, client_id, asset_name, asset_category, purchase_date, purchase_cost_paise) VALUES
                ('{PLANE}', '{FIRM}', '{CLIENT_A}', 'Aircraft', 'Plant & Machinery', '2025-04-10', 500000000),
                ('{ENGINE}', '{FIRM}', '{CLIENT_A}', 'Engine', 'Plant & Machinery', '2025-04-10', 200000000),
                ('{SEATS}', '{FIRM}', '{CLIENT_A}', 'Seats', 'Plant & Machinery', '2025-04-10', 10000000),
                ('{VAN}', '{FIRM}', '{CLIENT_B}', 'Van', 'Vehicle', '2025-04-10', 10000000),
                ('{DESK}', '{OTHER_FIRM}', '{FOREIGN}', 'Desk', 'Furniture', '2025-04-10', 10000000);
        """)
        yield d
    finally:
        _psql(admin_dsn, f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE);')


def test_a_part_is_recorded_against_an_asset_of_the_same_client(dsn):
    _ok(dsn, f"UPDATE fixed_assets SET component_of = '{PLANE}' WHERE id = '{ENGINE}'")
    assert _val(dsn, f"SELECT component_of FROM fixed_assets WHERE id = '{ENGINE}'") == PLANE
    _refused(dsn, f"UPDATE fixed_assets SET component_of = '{PLANE}' WHERE id = '{VAN}'", "same client")
    _refused(dsn, f"UPDATE fixed_assets SET component_of = '{DESK}' WHERE id = '{SEATS}'", "same client")


def test_one_level_only_and_never_itself(dsn):
    _ok(dsn, f"UPDATE fixed_assets SET component_of = '{PLANE}' WHERE id = '{ENGINE}'")
    _refused(dsn, f"UPDATE fixed_assets SET component_of = '{ENGINE}' WHERE id = '{SEATS}'", "is itself a component")
    _refused(dsn, f"UPDATE fixed_assets SET component_of = '{SEATS}' WHERE id = '{PLANE}'", "has components of its own")
    _refused(dsn, f"UPDATE fixed_assets SET component_of = id WHERE id = '{SEATS}'", "fixed_assets_not_a_component_of_itself")


def test_a_parent_keeps_its_client_and_is_not_hard_deleted_from_under_its_components(dsn):
    _ok(dsn, f"UPDATE fixed_assets SET component_of = '{PLANE}' WHERE id = '{ENGINE}'")
    _refused(dsn, f"UPDATE fixed_assets SET client_id = '{CLIENT_B}' WHERE id = '{PLANE}'", "belong to the same client")
    _refused(dsn, f"DELETE FROM fixed_assets WHERE id = '{PLANE}'", "violates foreign key constraint")
    # A whole asset again: the link clears and the parent may then go.
    _ok(dsn, f"UPDATE fixed_assets SET component_of = NULL WHERE id = '{ENGINE}'")
    _ok(dsn, f"DELETE FROM fixed_assets WHERE id = '{PLANE}'")


def test_a_component_inserted_with_its_link_is_held_to_the_same_rules(dsn):
    new_id = str(uuid.uuid4())
    _refused(dsn, f"""INSERT INTO fixed_assets (id, firm_id, client_id, asset_name, asset_category, purchase_date, purchase_cost_paise,
                       component_of) VALUES ('{new_id}', '{FIRM}', '{CLIENT_B}', 'Wheel', 'Vehicle', '2025-04-10', 100, '{PLANE}')""",
             "same client")
    _ok(dsn, f"""INSERT INTO fixed_assets (id, firm_id, client_id, asset_name, asset_category, purchase_date, purchase_cost_paise,
                 component_of) VALUES ('{new_id}', '{FIRM}', '{CLIENT_A}', 'Avionics', 'Plant & Machinery', '2025-04-10', 100, '{PLANE}')""")


def test_the_migration_runs_twice_and_its_rollback_removes_what_it_added(dsn):
    _run(dsn, MIGRATION)
    _run(dsn, ROLLBACK)
    assert _val(dsn, "SELECT count(*) FROM information_schema.columns WHERE table_name = 'fixed_assets' AND column_name = 'component_of'") == "0"
    assert _val(dsn, "SELECT count(*) FROM pg_proc WHERE proname = 'fixed_asset_component_shape'") == "0"
    _run(dsn, MIGRATION)
    assert _val(dsn, "SELECT count(*) FROM pg_trigger WHERE tgname = 'fixed_asset_component_shape'") == "1"

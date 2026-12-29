"""Migration 991 on real PostgreSQL: an item's weight and volume, and the two new ways to share freight (POST-B-224).

WHAT IS PROVEN HERE: one row an item, each figure more than nothing; the client and the member named are the firm's own; a client may be shared by weight or by volume and by
nothing else; a signed-in session does not reach the table; it runs twice and its rollback refuses while a figure or a choice would be lost.

Runs only when HARNESS_PG is set and psql is on PATH, like every *_pg test.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import uuid
from pathlib import Path

import pytest

MIGRATIONS = Path(__file__).resolve().parents[1] / "migrations"
_ADMIN = os.environ.get("HARNESS_PG")

pytestmark = pytest.mark.skipif(not _ADMIN or shutil.which("psql") is None, reason="needs HARNESS_PG and psql on PATH")

FIRM, OTHER, CLIENT, ITEM, STRANGER = (f"99100000-0000-0000-0000-0000000000{x}" for x in ("f1", "f2", "c1", "a1", "02"))


def _file(rollback: bool) -> Path:
    return next(p for p in sorted(MIGRATIONS.glob("991_*.sql")) if ("rollback" in p.name) == rollback)


def _psql(dsn: str, sql: str, tuples: bool = False) -> subprocess.CompletedProcess:
    return subprocess.run(["psql", dsn, "-X", "-q", "-v", "ON_ERROR_STOP=1"] + (["-tA"] if tuples else []) + ["-c", sql], capture_output=True, text=True)


def _run(dsn: str, rollback: bool) -> subprocess.CompletedProcess:
    return subprocess.run(["psql", dsn, "-X", "-q", "-v", "ON_ERROR_STOP=1", "-f", str(_file(rollback))], capture_output=True, text=True)


@pytest.fixture()
def db(pg_template):
    admin = _ADMIN.strip()
    name = f"m991_{uuid.uuid4().hex[:12]}"
    admin_dsn = f"{admin} dbname=postgres"
    if _psql(admin_dsn, f'CREATE DATABASE "{name}" TEMPLATE "{pg_template.name}";').returncode != 0:
        pytest.skip("could not create throwaway db")
    dsn = f"{admin} dbname={name}"
    try:
        assert _file(False).name not in pg_template.failed, "migration 991 did not apply, so everything below would pass vacuously"
        seed = _psql(dsn, f"""
            INSERT INTO firms (id, name, email) VALUES ('{FIRM}', 'F991', 'f991@t.in'), ('{OTHER}', 'G991', 'g991@t.in');
            INSERT INTO users (id, firm_id, email, full_name, role) VALUES ('{STRANGER}', '{OTHER}', 's@g991.in', 'Stranger', 'Partner');
            INSERT INTO clients (id, firm_id, client_name, entity_type, pan) VALUES ('{CLIENT}', '{FIRM}', 'C991', 'Private Limited', 'AAACA1234A');
            INSERT INTO service_catalogue (id, firm_id, client_id, name, kind) VALUES ('{ITEM}', '{FIRM}', '{CLIENT}', 'Steel rod', 'good');
        """)
        assert seed.returncode == 0, seed.stderr
        yield dsn
    finally:
        _psql(admin_dsn, f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE);')


def _one(dsn: str, sql: str) -> str:
    r = _psql(dsn, sql, tuples=True)
    assert r.returncode == 0, r.stderr
    return r.stdout.strip()


def _put(dsn: str, **over) -> subprocess.CompletedProcess:
    row = {"firm_id": f"'{FIRM}'", "client_id": f"'{CLIENT}'", "service_catalogue_id": f"'{ITEM}'", "weight_kg": "12.5", **over}
    return _psql(dsn, f"INSERT INTO item_freight_measures ({', '.join(row)}) VALUES ({', '.join(row.values())})")


def test_an_item_has_one_row_of_figures_more_than_nothing(db):
    for over in ({"weight_kg": "0"}, {"weight_kg": "NULL", "volume_cbm": "-1"}):
        assert "more_than_nothing" in _put(db, **over).stderr, over
    assert _put(db, volume_cbm="0.002").returncode == 0
    assert "one_an_item" in _put(db).stderr
    _one(db, f"DELETE FROM service_catalogue WHERE id = '{ITEM}'")
    assert _one(db, "SELECT count(*) FROM item_freight_measures") == "0"


def test_the_client_and_the_member_are_the_firms_own(db):
    assert _put(db, firm_id=f"'{OTHER}'").returncode != 0
    assert _put(db, updated_by=f"'{STRANGER}'").returncode != 0


def test_the_new_bases_are_taken_and_no_other(db):
    for basis in ("weight", "volume", "value", "quantity"):
        _one(db, f"UPDATE clients SET landed_cost_basis = '{basis}' WHERE id = '{CLIENT}'")
    assert "landed_cost_basis_check" in _psql(db, f"UPDATE clients SET landed_cost_basis = 'colour' WHERE id = '{CLIENT}'").stderr


def test_a_signed_in_session_does_not_reach_it_and_the_server_does(db):
    for role in ("anon", "authenticated"):
        assert _one(db, f"SELECT bool_or(has_table_privilege('{role}', 'public.item_freight_measures', p)) FROM unnest(ARRAY['SELECT','INSERT','UPDATE','DELETE']) p") == "f"
    assert _one(db, "SELECT bool_and(has_table_privilege('service_role', 'public.item_freight_measures', p)) FROM unnest(ARRAY['SELECT','INSERT','UPDATE','DELETE']) p") == "t"


def test_it_runs_twice_and_its_rollback_keeps_what_was_typed_or_chosen(db):
    assert _run(db, False).returncode == 0
    assert _put(db).returncode == 0
    assert "weight or volume is recorded" in _run(db, True).stderr
    _one(db, "DELETE FROM item_freight_measures")
    _one(db, f"UPDATE clients SET landed_cost_basis = 'weight' WHERE id = '{CLIENT}'")
    assert "shared by weight" in _run(db, True).stderr
    _one(db, "UPDATE clients SET landed_cost_basis = 'value'")
    assert _run(db, True).returncode == 0
    assert _one(db, "SELECT count(*) FROM pg_class WHERE relname = 'item_freight_measures'") == "0"
    assert _run(db, True).returncode == 0
    assert _run(db, False).returncode == 0

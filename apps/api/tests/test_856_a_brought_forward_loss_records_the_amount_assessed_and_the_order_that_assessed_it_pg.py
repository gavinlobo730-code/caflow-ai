"""Migration 856: a brought-forward loss records the amount assessed and the order that assessed it (POST-A-367 item (1)).

Against the database the tests build from every migration: a loss starts with no assessment; an amount and its order are held
together; an amount without an order, an order without an amount, a blank order and a negative amount are refused; the migration
runs twice; and its rollback is refused while a loss carries an assessment. Runs only when HARNESS_PG is set + psql on PATH.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import uuid
from pathlib import Path

import pytest

API_ROOT = Path(__file__).resolve().parents[1]
_STEM = "856_a_brought_forward_loss_records_the_amount_assessed_and_the_order_that_assessed_it"
MIGRATION = API_ROOT / "migrations" / f"{_STEM}.sql"
ROLLBACK = API_ROOT / "migrations" / f"{_STEM}_rollback.sql"
_ADMIN = os.environ.get("HARNESS_PG")
pytestmark = pytest.mark.skipif(not _ADMIN or shutil.which("psql") is None, reason="requires HARNESS_PG + psql")

FIRM = "00000000-0000-0000-0000-00000000f956"
CLIENT = "00000000-0000-0000-0000-00000000c956"
LOSS = "00000000-0000-0000-0000-00000000a956"
USER = "00000000-0000-0000-0000-00000000b956"


def _psql(dsn: str, sql: str) -> subprocess.CompletedProcess:
    return subprocess.run(["psql", dsn, "-v", "ON_ERROR_STOP=1", "-X", "-q", "-tA", "-c", sql], capture_output=True, text=True)


def _ok(dsn: str, sql: str) -> None:
    r = _psql(dsn, sql)
    assert r.returncode == 0, r.stderr


def _val(dsn: str, sql: str) -> str:
    r = _psql(dsn, sql)
    assert r.returncode == 0, r.stderr
    return r.stdout.strip()


def _run_file(dsn: str, path: Path) -> subprocess.CompletedProcess:
    return subprocess.run(["psql", dsn, "-v", "ON_ERROR_STOP=1", "-X", "-q", "-f", str(path)], capture_output=True, text=True)


@pytest.fixture()
def dsn(pg_template):
    admin = _ADMIN.strip()
    name = f"e856_{uuid.uuid4().hex[:12]}"
    admin_dsn = f"{admin} dbname=postgres"
    if _psql(admin_dsn, f'CREATE DATABASE "{name}" TEMPLATE "{pg_template.name}";').returncode != 0:
        pytest.skip("could not create throwaway db")
    d = f"{admin} dbname={name}"
    try:
        assert f"{_STEM}.sql" not in pg_template.failed, "migration 856 did not apply, so everything below would pass vacuously"
        _ok(d, f"""
            INSERT INTO firms (id, name, email) VALUES ('{FIRM}', 'F', 'f@m856.in');
            INSERT INTO clients (id, firm_id, client_name, entity_type) VALUES ('{CLIENT}', '{FIRM}', 'C', 'Private Limited');
            INSERT INTO auth.users (id, email) VALUES ('{USER}', 'u856@t.in');
            INSERT INTO users (id, firm_id, auth_user_id, full_name, email, role) VALUES ('{USER}', '{FIRM}', '{USER}', 'U', 'u856@t.in', 'Partner');
            INSERT INTO brought_forward_losses (id, firm_id, client_id, assessment_year, loss_type, original_amount_paise,
                                                remaining_amount_paise, expiry_assessment_year, created_by)
              VALUES ('{LOSS}', '{FIRM}', '{CLIENT}', '2024-25', 'business', 1000000, 1000000, '2032-33', '{USER}');
        """)
        yield d
    finally:
        _psql(admin_dsn, f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE);')


def _set(dsn: str, amount: str, order: str) -> subprocess.CompletedProcess:
    return _psql(dsn, f"UPDATE brought_forward_losses SET assessed_amount_paise = {amount}, assessment_order_reference = {order} "
                      f"WHERE id = '{LOSS}'")


def test_a_loss_starts_with_no_assessment(dsn):
    assert _val(dsn, f"SELECT assessed_amount_paise IS NULL AND assessment_order_reference IS NULL FROM brought_forward_losses "
                     f"WHERE id = '{LOSS}'") == "t"


@pytest.mark.parametrize("amount", ["0", "800000", "1000000"])
def test_an_amount_and_its_order_are_held_together(dsn, amount):
    assert _set(dsn, amount, "'s.143(3) order dated 12-03-2026, DIN ITBA/AST/S/143(3)/2025-26/1'").returncode == 0
    assert _val(dsn, f"SELECT assessed_amount_paise FROM brought_forward_losses WHERE id = '{LOSS}'") == amount


@pytest.mark.parametrize("amount, order, constraint", [
    ("800000", "NULL", "brought_forward_losses_assessment_order_check"),
    ("NULL", "'s.143(3) order'", "brought_forward_losses_assessment_order_check"),
    ("800000", "'   '", "brought_forward_losses_assessment_order_check"),
    ("-1", "'s.143(3) order'", "brought_forward_losses_assessed_amount_check"),
])
def test_an_amount_without_its_order_and_the_reverse_are_refused(dsn, amount, order, constraint):
    r = _set(dsn, amount, order)
    assert r.returncode != 0 and constraint in r.stderr, r.stderr


def test_the_migration_runs_twice_and_its_rollback_is_refused_while_a_loss_carries_an_assessment(dsn):
    assert _run_file(dsn, MIGRATION).returncode == 0
    assert _set(dsn, "800000", "'s.143(3) order'").returncode == 0
    refused = _run_file(dsn, ROLLBACK)
    assert refused.returncode != 0 and "assessed amount is held" in refused.stderr
    _ok(dsn, "UPDATE brought_forward_losses SET assessed_amount_paise = NULL, assessment_order_reference = NULL")
    assert _run_file(dsn, ROLLBACK).returncode == 0
    assert _val(dsn, "SELECT count(*) FROM information_schema.columns WHERE table_name = 'brought_forward_losses' "
                     "AND column_name IN ('assessed_amount_paise', 'assessment_order_reference')") == "0"
    assert _run_file(dsn, MIGRATION).returncode == 0

"""Migration 935: the register of statutory payments takes the month's provident fund payment (POST-A-267).

Against the database the tests build from every migration: an EPF row is held as a payment with no state and refused as a return or with a state, one
is live for a month, the other schemes are what they were, the migration runs twice, and its rollback fails while such a row is held. Runs only when
HARNESS_PG is set + psql on PATH.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import uuid
from pathlib import Path

import pytest

_ADMIN = os.environ.get("HARNESS_PG", "")
pytestmark = pytest.mark.skipif(not _ADMIN or not shutil.which("psql"), reason="needs HARNESS_PG and psql")

NAME = "935_a_months_pf_payment_can_be_recorded"
HERE = Path(__file__).resolve().parents[1] / "migrations"
FIRM, CLIENT = "f0000000-0000-0000-0000-000000000935", "c0000000-0000-0000-0000-000000000935"


def _psql(dsn: str, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(["psql", dsn, "-v", "ON_ERROR_STOP=1", "-X", "-q", "-tA", *args], capture_output=True, text=True)


@pytest.fixture()
def db(pg_template):
    admin_dsn, name = f"{_ADMIN.strip()} dbname=postgres", f"m935_{uuid.uuid4().hex[:12]}"
    if _psql(admin_dsn, "-c", f'CREATE DATABASE "{name}" TEMPLATE "{pg_template.name}"').returncode != 0:
        pytest.skip("could not create throwaway db")
    dsn = f"{_ADMIN.strip()} dbname={name}"
    try:
        assert f"{NAME}.sql" not in pg_template.failed, "migration 935 did not apply"
        for sql in (f"INSERT INTO firms (id, name, email) VALUES ('{FIRM}', 'F935', 'f935@t.in')",
                    f"INSERT INTO clients (id, firm_id, client_name, entity_type) VALUES ('{CLIENT}', '{FIRM}', 'C935', 'Private Limited')"):
            assert _psql(dsn, "-c", sql).returncode == 0
        yield dsn
    finally:
        _psql(admin_dsn, "-c", f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)')


def _insert(dsn: str, scheme: str, *, status: str = "paid", state: str = "NULL", month: str = "2026-06") -> subprocess.CompletedProcess:
    return _psql(dsn, "-c", "INSERT INTO statutory_remittances (firm_id, client_id, scheme, wage_month, status, state, submitted_on, paid_on, amount_paise) "
                            f"VALUES ('{FIRM}', '{CLIENT}', '{scheme}', '{month}', '{status}', {state}, '2026-07-10', '2026-07-10', 785100)")


def test_an_epf_row_is_a_payment_with_no_state_and_one_is_live_for_a_month(db):
    assert _insert(db, "epf").returncode == 0
    assert "uq_statutory_remittance_live" in _insert(db, "epf").stderr
    assert "statutory_remittance_epf_is_a_payment" in _insert(db, "epf", status="submitted", month="2026-07").stderr
    assert "statutory_remittance_state_belongs_to_pt" in _insert(db, "epf", state="'MH'", month="2026-07").stderr


def test_the_other_schemes_are_what_they_were(db):
    assert _insert(db, "esic", status="submitted").returncode == 0 and _insert(db, "professional_tax", state="'MH'").returncode == 0
    assert _insert(db, "professional_tax", month="2026-07").returncode != 0 and _insert(db, "lwf").returncode != 0


def test_it_runs_twice_and_the_rollback_fails_while_a_payment_is_held(db):
    assert _psql(db, "-f", str(HERE / f"{NAME}.sql")).returncode == 0
    assert _insert(db, "epf").returncode == 0
    back = str(HERE / f"{NAME}_rollback.sql")
    assert _psql(db, "-f", back).returncode != 0 and _psql(db, "-c", "SELECT count(*) FROM statutory_remittances").stdout.strip() == "1"
    assert _psql(db, "-c", "DELETE FROM statutory_remittances").returncode == 0
    assert _psql(db, "-f", back).returncode == 0 and _insert(db, "epf").returncode != 0 and _insert(db, "esic").returncode == 0

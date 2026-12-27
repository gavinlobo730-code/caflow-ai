"""Migration 940 on real PostgreSQL: a client recorded as paying provident fund at ten per cent. (POST-A-933).

WHAT IS PROVEN HERE: an existing client has nothing recorded; the kind is one of the notification's six and comes with its first month, a first of a month
from December 2025; a last month is not before it and never stands alone; a signed-in session still reaches none of it; the migration runs twice; the
rollback removes the columns (the negative control).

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

FIRM = "94000000-0000-0000-0000-0000000000f1"
CLIENT = "94000000-0000-0000-0000-0000000000c1"


def _file(rollback: bool) -> Path:
    return next(p for p in sorted(MIGRATIONS.glob("940_*.sql")) if ("rollback" in p.name) == rollback)


def _psql(dsn: str, sql: str, tuples: bool = False) -> subprocess.CompletedProcess:
    args = ["psql", dsn, "-X", "-q", "-v", "ON_ERROR_STOP=1"] + (["-tA"] if tuples else [])
    return subprocess.run(args + ["-c", sql], capture_output=True, text=True)


@pytest.fixture()
def db(pg_template):
    admin = _ADMIN.strip()
    name = f"m940_{uuid.uuid4().hex[:12]}"
    admin_dsn = f"{admin} dbname=postgres"
    if _psql(admin_dsn, f'CREATE DATABASE "{name}" TEMPLATE "{pg_template.name}";').returncode != 0:
        pytest.skip("could not create throwaway db")
    dsn = f"{admin} dbname={name}"
    try:
        assert _file(False).name not in pg_template.failed, "migration 940 did not apply, so everything below would pass vacuously"
        seed = _psql(dsn, f"""
            INSERT INTO firms (id, name, email) VALUES ('{FIRM}', 'F940', 'f940@t.in');
            INSERT INTO clients (id, firm_id, client_name, entity_type, pan)
              VALUES ('{CLIENT}', '{FIRM}', 'C940', 'Private Limited', 'AAACA1234A');
            INSERT INTO client_payroll_settings (firm_id, client_id) VALUES ('{FIRM}', '{CLIENT}');
        """)
        assert seed.returncode == 0, seed.stderr
        yield dsn
    finally:
        _psql(admin_dsn, f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE);')


def _one(dsn: str, sql: str) -> str:
    r = _psql(dsn, sql, tuples=True)
    assert r.returncode == 0, r.stderr
    return r.stdout.strip()


def _set(db, kind: str, first: str, last: str = "NULL") -> bool:
    return _psql(db, f"UPDATE client_payroll_settings SET pf_reduced_class = {kind}, pf_reduced_from = {first}, pf_reduced_to = {last} "
                     f"WHERE client_id = '{CLIENT}'").returncode == 0


def test_an_existing_client_has_nothing_recorded(db):
    assert _one(db, "SELECT pf_reduced_class IS NULL AND pf_reduced_from IS NULL AND pf_reduced_to IS NULL FROM client_payroll_settings") == "t"


@pytest.mark.parametrize("kind", ["approved_plan", "jute", "beedi", "brick", "coir", "guar_gum"])
def test_each_kind_the_rule_knows_is_taken_and_no_other(db, kind):
    from domain.payroll.contribution_rate import CLASSES
    assert kind in CLASSES and len(CLASSES) == 6
    assert _set(db, f"'{kind}'", "'2025-12-01'") and not _set(db, "'bakery'", "'2025-12-01'")


def test_the_months_are_whole_months_in_order_and_come_with_the_kind(db):
    assert _set(db, "'jute'", "'2026-04-01'", "'2026-04-01'") and _set(db, "'jute'", "'2026-04-01'", "'2026-09-01'")
    for kind, first, last in (("'jute'", "NULL", "NULL"), ("'jute'", "'2025-11-01'", "NULL"), ("'jute'", "'2026-04-15'", "NULL"),
                              ("'jute'", "'2026-04-01'", "'2026-03-01'"), ("'jute'", "'2026-04-01'", "'2026-05-31'"),
                              ("NULL", "'2026-04-01'", "NULL"), ("NULL", "NULL", "'2026-04-01'")):
        assert not _set(db, kind, first, last), (kind, first, last)
    assert _set(db, "NULL", "NULL")


def test_a_signed_in_session_still_reaches_none_of_it(db):
    assert _one(db, "SELECT bool_or(has_column_privilege('authenticated', 'public.client_payroll_settings', c, p)) FROM "
                    "unnest(ARRAY['pf_reduced_class', 'pf_reduced_from', 'pf_reduced_to']) c, unnest(ARRAY['SELECT', 'INSERT', 'UPDATE']) p") == "f"


def test_the_migration_runs_twice_and_its_rollback_removes_the_columns(db):
    for rollback in (False, True):
        assert subprocess.run(["psql", db, "-X", "-q", "-v", "ON_ERROR_STOP=1", "-f", str(_file(rollback))], capture_output=True).returncode == 0
    assert _one(db, "SELECT count(*) FROM information_schema.columns WHERE table_name = 'client_payroll_settings' AND column_name LIKE 'pf_reduced%'") == "0"

"""Migration 936, proved against real PostgreSQL: the declaration holds the tax reported from elsewhere and the function files it (POST-A-929).

WHAT THIS HOLDS
    * the function is migration 783's with the two amounts added in its three places and nothing else (the two texts are compared), the rollback
      puts 783's body back and drops the columns, and both files run twice;
    * a filing that carries the amounts stores them, a second filing replaces them, and a request from before the change files nil;
    * a negative amount is refused by the table; the security mode, the search path and the grants are untouched.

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

API_ROOT = Path(__file__).resolve().parents[1]
MIGRATIONS = API_ROOT / "migrations"
RUNNER = API_ROOT / "scripts" / "db" / "apply_migrations.py"
_ADMIN = os.environ.get("HARNESS_PG")

F783 = MIGRATIONS / "783_the_declaration_function_gives_up_with_a_state_the_gateway_does_not_re_run.sql"
_S936 = "936_an_employee_reports_tax_already_deducted_or_collected_elsewhere"
F936, R936 = MIGRATIONS / f"{_S936}.sql", MIGRATIONS / f"{_S936}_rollback.sql"
FIRM, CLIENT, EMPLOYEE = (f"93600000-0000-0000-0000-00000000000{n}" for n in (1, 2, 3))
FUNCTION = "public.file_it_declaration(jsonb, jsonb, boolean)"

pytestmark = pytest.mark.skipif(
    not _ADMIN or shutil.which("psql") is None or not RUNNER.exists(),
    reason="the declaration-function proof requires HARNESS_PG + psql",
)


def _run(dsn: str, sql: str, *, scalar: bool = False) -> subprocess.CompletedProcess:
    args = ["psql", dsn, "-v", "ON_ERROR_STOP=1", "-X", "-q"] + (["-tA"] if scalar else []) + ["-c", sql]
    return subprocess.run(args, capture_output=True, text=True)


def _scalar(dsn: str, sql: str) -> str:
    r = _run(dsn, sql, scalar=True)
    assert r.returncode == 0, r.stderr
    return r.stdout.strip()


def _file(dsn: str, path: Path) -> subprocess.CompletedProcess:
    return subprocess.run(["psql", dsn, "-v", "ON_ERROR_STOP=1", "-X", "-q", "-f", str(path)], capture_output=True, text=True,
                          env={**os.environ, "PGOPTIONS": "-c client_min_messages=warning"})


def _body(dsn: str) -> str:
    return _scalar(dsn, f"SELECT prosrc FROM pg_proc WHERE oid = '{FUNCTION}'::regprocedure;")


@pytest.fixture()
def db(pg_template):
    admin = _ADMIN.strip()
    name = f"t936_{uuid.uuid4().hex[:12]}"
    admin_dsn = f"{admin} dbname=postgres"
    if _run(admin_dsn, f'CREATE DATABASE "{name}" TEMPLATE "{pg_template.name}";').returncode != 0:
        pytest.skip("could not create throwaway db")
    dsn = f"{admin} dbname={name}"
    try:
        assert not any(f.startswith("936_") for f in pg_template.failed), pg_template.failed
        yield dsn
    finally:
        _run(admin_dsn, f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE);')


LINES = ("other_tds_declared_paise", "other_tcs_declared_paise")


def _columns(dsn: str) -> str:
    return _scalar(dsn, "SELECT count(*) FROM information_schema.columns WHERE table_name = 'payroll_it_declarations' AND column_name IN ('other_tds_declared_paise', 'other_tcs_declared_paise');")


def test_the_function_is_migration_783s_with_the_two_amounts_added(db):
    with_936 = _body(db)
    assert _file(db, R936).returncode == 0
    with_783 = _body(db)
    assert _columns(db) == "0"
    added = [line for line in with_936.splitlines() if any(name in line for name in LINES)]
    assert len(added) == 5, added          # one line naming both columns, two values, two assignments
    kept = "\n".join(line for line in with_936.splitlines() if line not in added)
    assert kept == "\n".join(with_783.splitlines()), "something besides the two amounts moved"
    assert _file(db, F783).returncode == 0 and _body(db) == with_783, "the rollback is not the body migration 783 defines"
    for _ in range(2):
        assert _file(db, F936).returncode == 0 and _body(db) == with_936 and _columns(db) == "2"
    for _ in range(2):
        assert _file(db, R936).returncode == 0 and _body(db) == with_783 and _columns(db) == "0"


def _seed(dsn: str) -> None:
    r = _run(dsn, f"""INSERT INTO firms (id, name, email) VALUES ('{FIRM}', 'F', 'f@example.test');
        INSERT INTO clients (id, firm_id, client_name, legal_name, entity_type) VALUES ('{CLIENT}', '{FIRM}', 'C', 'C', 'Proprietorship');
        INSERT INTO payroll_employees (id, firm_id, client_id, name) VALUES ('{EMPLOYEE}', '{FIRM}', '{CLIENT}', 'E');""")
    assert r.returncode == 0, r.stderr


def _file_one(dsn: str, **figures) -> str:
    declaration = json.dumps({"firm_id": FIRM, "client_id": CLIENT, "employee_id": EMPLOYEE, "fy": "2026-27", "regime": "new", **figures})
    r = _run(dsn, f"SELECT public.file_it_declaration('{declaration}'::jsonb, '[]'::jsonb, false);", scalar=True)
    return r.stdout.strip() if r.returncode == 0 else r.stderr


def _stored(dsn: str) -> str:
    return _scalar(dsn, "SELECT other_tds_declared_paise || ',' || other_tcs_declared_paise FROM payroll_it_declarations;")


def test_the_amounts_are_stored_replaced_and_nil_where_a_request_does_not_carry_them(db):
    _seed(db)
    first = _file_one(db, other_tds_declared_paise=1000, other_tcs_declared_paise=250)
    assert _stored(db) == "1000,250"
    assert _file_one(db, other_tds_declared_paise=700) == first and _stored(db) == "700,0", "a second filing states the whole year again"
    assert _file_one(db) == first and _stored(db) == "0,0", "an API from before the change files nil and is not refused"
    assert "other_tax_not_negative" in _file_one(db, other_tcs_declared_paise=-1) and _stored(db) == "0,0"


def test_the_function_keeps_its_security_mode_its_search_path_and_its_grants(db):
    row = json.loads(_scalar(db, f"""SELECT json_build_object('definer', p.prosecdef, 'config', p.proconfig,
        'auth', has_function_privilege('authenticated', p.oid, 'EXECUTE'), 'anon', has_function_privilege('anon', p.oid, 'EXECUTE'),
        'service', has_function_privilege('service_role', p.oid, 'EXECUTE'))::text FROM pg_proc p WHERE p.oid = '{FUNCTION}'::regprocedure;"""))
    assert row == {"definer": False, "config": ["search_path=public, pg_temp"], "auth": False, "anon": False, "service": True}

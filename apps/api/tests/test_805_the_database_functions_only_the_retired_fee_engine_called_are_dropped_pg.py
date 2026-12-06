"""Migration 805: the database functions only the retired fee engine called are dropped (POST-A-607).

THE RULES UNDER TEST, against a database built from every migration
    * `record_fee_receipt_atomic`, its renamed original `record_fee_receipt_atomic__unguarded` and `next_invoice_number` are gone,
      in every overload, and a signed-in member can no longer reach a fee-receipt door;
    * the counter table they advanced is left (the branding route no longer writes it; POST-A-625 drops it);
    * the migration runs again and changes nothing, and its rollback runs and restores nothing;
    * nothing in apps/api or apps/web calls any of the three (the source half of "nothing depends on them").

Runs only when HARNESS_PG is set + psql on PATH; skips in the mock-mode job, except the source check, which always runs.
"""
from __future__ import annotations

import os
import re
import shutil
import subprocess
import uuid
from pathlib import Path

import pytest

API_ROOT = Path(__file__).resolve().parents[1]
REPO = API_ROOT.parents[1]
_STEM = "805_the_database_functions_only_the_retired_fee_engine_called_are_dropped"
MIGRATION = API_ROOT / "migrations" / f"{_STEM}.sql"
ROLLBACK = API_ROOT / "migrations" / f"{_STEM}_rollback.sql"
_ADMIN = os.environ.get("HARNESS_PG")
GONE = ("record_fee_receipt_atomic", "record_fee_receipt_atomic__unguarded", "next_invoice_number")

needs_pg = pytest.mark.skipif(not _ADMIN or shutil.which("psql") is None, reason="requires HARNESS_PG + psql")


def _psql(dsn: str, sql: str, tuples: bool = False) -> subprocess.CompletedProcess:
    args = ["psql", dsn, "-v", "ON_ERROR_STOP=1", "-X", "-q"] + (["-tA"] if tuples else [])
    return subprocess.run(args + ["-c", sql], capture_output=True, text=True)


def _val(dsn: str, sql: str) -> str:
    r = _psql(dsn, sql, tuples=True)
    assert r.returncode == 0, r.stderr
    return r.stdout.strip()


@pytest.fixture()
def dsn(pg_template):
    admin = _ADMIN.strip()
    name = f"e805_{uuid.uuid4().hex[:12]}"
    admin_dsn = f"{admin} dbname=postgres"
    if _psql(admin_dsn, f'CREATE DATABASE "{name}" TEMPLATE "{pg_template.name}";').returncode != 0:
        pytest.skip("could not create throwaway db")
    try:
        assert f"{_STEM}.sql" not in pg_template.failed, "migration 805 did not apply, so everything below would pass vacuously"
        yield f"{admin} dbname={name}"
    finally:
        _psql(admin_dsn, f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE);')


def _left(dsn: str) -> str:
    names = ", ".join(f"'{n}'" for n in GONE)
    return _val(dsn, f"SELECT count(*) FROM pg_proc p JOIN pg_namespace n ON n.oid = p.pronamespace "
                     f"WHERE n.nspname = 'public' AND p.proname IN ({names});")


@needs_pg
def test_the_three_functions_are_gone_and_the_counter_table_with_them(dsn):
    assert _left(dsn) == "0"
    # 805 left the counter; migration 810 dropped it once nothing wrote it (POST-A-625).
    assert _val(dsn, "SELECT to_regclass('public.invoice_sequences') IS NULL;") == "t"
    # The fee-receipt door a signed-in member could reach before is not there to reach.
    r = _psql(dsn, "SET ROLE authenticated; SELECT public.record_fee_receipt_atomic("
                   "gen_random_uuid(), gen_random_uuid(), '2026-04-01', 100, 'cash', NULL, NULL);")
    assert r.returncode != 0 and "does not exist" in r.stderr, r.stderr


@needs_pg
def test_the_migration_runs_again_and_its_rollback_restores_nothing(dsn):
    for path in (MIGRATION, ROLLBACK, MIGRATION):
        r = subprocess.run(["psql", dsn, "-v", "ON_ERROR_STOP=1", "-X", "-q", "-f", str(path)], capture_output=True, text=True)
        assert r.returncode == 0, f"{path.name}: {r.stderr}"
        assert _left(dsn) == "0", path.name


@needs_pg
def test_the_migration_refuses_while_another_overload_is_left(dsn):
    """Negative control for the check at its end: an overload the drops do not name stops the migration in words."""
    r = _psql(dsn, "CREATE FUNCTION public.next_invoice_number(p_firm_id uuid, p_extra int) RETURNS int "
                   "LANGUAGE sql AS 'SELECT 1';")
    assert r.returncode == 0, r.stderr
    r = subprocess.run(["psql", dsn, "-v", "ON_ERROR_STOP=1", "-X", "-q", "-f", str(MIGRATION)], capture_output=True, text=True)
    assert r.returncode != 0 and "migration 805" in r.stderr, r.stderr


def test_nothing_in_the_product_calls_the_three_functions():
    """The source half: no Python or TypeScript in the product names one of them as a database call."""
    call = re.compile(r"""(rpc\(\s*["']|SELECT\s+(public\.)?)(%s)\b""" % "|".join(GONE), re.I)
    found = []
    for root in (REPO / "apps" / "api", REPO / "apps" / "web"):
        for here, dirs, files in os.walk(root):
            dirs[:] = [d for d in dirs if d not in ("node_modules", ".next", "out", "tests", "migrations", "__pycache__")]
            for name in files:
                path = Path(here) / name
                if path.suffix in (".py", ".ts", ".tsx") and call.search(path.read_text(encoding="utf-8", errors="ignore")):
                    found.append(str(path.relative_to(REPO)))
    assert not found, f"these still call a dropped function: {found}"

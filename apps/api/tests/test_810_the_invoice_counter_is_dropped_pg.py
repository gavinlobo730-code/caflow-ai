"""Migration 810 — the invoice counter only the dropped number function advanced is dropped (POST-A-625).

WHAT IS HELD
    * On a database built from every migration the table is gone.
    * The rollback brings it back as it stood (row security on, the one firm policy, SELECT for a signed-in session and no write),
      and the migration drops it again: it is idempotent.
    * A row in the table makes the migration refuse, naming the count, and drop nothing.
    * Nothing in the API or the browser names the table any more.

Runs only when HARNESS_PG is set + psql on PATH; skips in the mock-mode CI job, except the source check.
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
REPO_ROOT = API_ROOT.parents[1]
RUNNER = API_ROOT / "scripts" / "db" / "apply_migrations.py"
_STEM = "810_the_invoice_counter_only_the_dropped_number_function_advanced_is_dropped"
MIGRATION = API_ROOT / "migrations" / f"{_STEM}.sql"
ROLLBACK = API_ROOT / "migrations" / f"{_STEM}_rollback.sql"
_ADMIN = os.environ.get("HARNESS_PG")

_NEEDS_PG = pytest.mark.skipif(
    not _ADMIN or shutil.which("psql") is None or not RUNNER.exists(),
    reason="the drop proofs require HARNESS_PG + psql",
)

FIRM = "81000000-0000-0000-0000-00000000000a"


def _psql(dsn: str, sql: str) -> subprocess.CompletedProcess:
    return subprocess.run(["psql", dsn, "-v", "ON_ERROR_STOP=1", "-X", "-q", "-tA", "-f", "-"], input=sql, capture_output=True, text=True)


def _ok(dsn: str, sql: str) -> str:
    r = _psql(dsn, sql)
    assert r.returncode == 0, r.stderr
    return r.stdout.strip()


def _exists(dsn: str) -> bool:
    return _ok(dsn, "SELECT to_regclass('public.invoice_sequences') IS NOT NULL;") == "t"


@pytest.fixture()
def db(pg_template):
    admin = _ADMIN.strip()
    dbname = f"counter_m810_{uuid.uuid4().hex[:8]}"
    admin_dsn = f"{admin} dbname=postgres"
    if _psql(admin_dsn, f'CREATE DATABASE "{dbname}" TEMPLATE "{pg_template.name}";').returncode != 0:
        pytest.skip("could not create throwaway db")
    dsn = f"{admin} dbname={dbname}"
    try:
        assert f"{_STEM}.sql" not in pg_template.failed, "migration 810 did not apply, so everything below would pass vacuously"
        _ok(dsn, f"INSERT INTO firms (id, name, email) VALUES ('{FIRM}', 'Firm', 'f@m810.in');")
        yield dsn
    finally:
        _psql(admin_dsn, f'DROP DATABASE IF EXISTS "{dbname}" WITH (FORCE);')


def test_nothing_in_the_api_or_the_browser_names_the_table():
    named = []
    for root in (API_ROOT, REPO_ROOT / "apps" / "web"):
        for path in root.rglob("*"):
            if path.suffix not in {".py", ".ts", ".tsx"} or any(p in path.parts for p in ("node_modules", "tests", ".next", "scripts")):
                continue
            text = path.read_text(encoding="utf-8", errors="replace")
            for m in re.finditer(r"""(?:table|from)\(\s*["']invoice_sequences["']""", text):
                named.append(f"{path.relative_to(REPO_ROOT)}:{text[:m.start()].count(chr(10)) + 1}")
    assert not named, f"a reader or writer of the dropped counter: {named}"


@_NEEDS_PG
def test_the_table_is_gone(db):
    assert not _exists(db)


@_NEEDS_PG
def test_the_rollback_brings_it_back_as_it_was_and_the_migration_drops_it_again(db):
    _ok(db, ROLLBACK.read_text(encoding="utf-8"))
    assert _exists(db)
    assert _ok(db, "SELECT relrowsecurity FROM pg_class WHERE oid = 'public.invoice_sequences'::regclass;") == "t"
    assert _ok(db, "SELECT string_agg(policyname, ',') FROM pg_policies WHERE tablename = 'invoice_sequences';") == "invoice_sequences_own_firm"
    for verb, held in (("SELECT", "t"), ("INSERT", "f"), ("UPDATE", "f"), ("DELETE", "f")):
        assert _ok(db, f"SELECT has_table_privilege('authenticated', 'public.invoice_sequences', '{verb}');") == held, verb
    _ok(db, MIGRATION.read_text(encoding="utf-8"))
    assert not _exists(db)
    _ok(db, MIGRATION.read_text(encoding="utf-8"))  # a second run finds nothing to drop


@_NEEDS_PG
def test_a_row_makes_it_refuse_and_drop_nothing(db):
    _ok(db, ROLLBACK.read_text(encoding="utf-8"))
    _ok(db, f"INSERT INTO invoice_sequences (firm_id, last_number) VALUES ('{FIRM}', 7);")
    r = _psql(db, MIGRATION.read_text(encoding="utf-8"))
    assert r.returncode != 0 and "invoice_sequences holds 1 row(s)" in r.stderr, r.stderr
    assert _exists(db)

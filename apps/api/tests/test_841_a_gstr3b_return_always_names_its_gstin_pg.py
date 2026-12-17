"""Migration 841: a GSTR-3B return always names the GSTIN it is filed under (POST-B-314).

THE RULES UNDER TEST, against a database built from every migration
    * the column is NOT NULL, as gstr1_returns.gstin has been since migration 036;
    * a return saved with no GSTIN is refused, and one with a GSTIN is accepted;
    * the key of migration 390 still allows a second registration's return for the same client and month, and still refuses a second
      return for the same registration;
    * run again on a database where a row has lost its GSTIN, the migration fills it from the client's, and refuses in words where
      the client records none (so a deploy that would fail says why);
    * the rollback lets a blank GSTIN in again, and the migration runs twice.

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
_STEM = "841_a_gstr3b_return_always_names_its_gstin"
MIGRATION = API_ROOT / "migrations" / f"{_STEM}.sql"
ROLLBACK = API_ROOT / "migrations" / f"{_STEM}_rollback.sql"
_ADMIN = os.environ.get("HARNESS_PG")

pytestmark = pytest.mark.skipif(not _ADMIN or shutil.which("psql") is None, reason="requires HARNESS_PG + psql")

FIRM = "84100000-0000-0000-0000-000000000001"
CLIENT, BARE_CLIENT = "84100000-1111-0000-0000-000000000001", "84100000-1111-0000-0000-000000000002"
MAIN = "27AAPFU0939F1ZV"
SECOND = "29AAPFU0939F1ZR"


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


def _run_file(dsn: str, path: Path) -> subprocess.CompletedProcess:
    return subprocess.run(["psql", dsn, "-v", "ON_ERROR_STOP=1", "-X", "-q", "-f", str(path)], capture_output=True, text=True)


def _insert(dsn: str, gstin: str | None, *, client: str = CLIENT, period: str = "112026") -> subprocess.CompletedProcess:
    value = "NULL" if gstin is None else f"'{gstin}'"
    return _psql(dsn, "INSERT INTO public.gstr3b_returns (id, firm_id, client_id, period, gstin) "
                      f"VALUES ('{uuid.uuid4()}', '{FIRM}', '{client}', '{period}', {value});")


@pytest.fixture()
def dsn(pg_template):
    admin = _ADMIN.strip()
    name = f"e841_{uuid.uuid4().hex[:12]}"
    admin_dsn = f"{admin} dbname=postgres"
    if _psql(admin_dsn, f'CREATE DATABASE "{name}" TEMPLATE "{pg_template.name}";').returncode != 0:
        pytest.skip("could not create throwaway db")
    d = f"{admin} dbname={name}"
    try:
        assert f"{_STEM}.sql" not in pg_template.failed, "migration 841 did not apply, so everything below would pass vacuously"
        _ok(d, f"""
            INSERT INTO firms (id, name, email) VALUES ('{FIRM}', 'F', 'f@t.in');
            INSERT INTO clients (id, firm_id, client_name, entity_type, pan, gstin)
            VALUES ('{CLIENT}', '{FIRM}', 'C1', 'Private Limited', 'AAPFU0939F', '{MAIN}'),
                   ('{BARE_CLIENT}', '{FIRM}', 'C2', 'Proprietorship', 'AAACB1234B', NULL);
            INSERT INTO client_gst_registrations (firm_id, client_id, gstin, state_code)
            VALUES ('{FIRM}', '{CLIENT}', '{SECOND}', '29');
        """)
        yield d
    finally:
        _psql(admin_dsn, f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE);')


def test_the_column_is_not_null_like_the_gstr1_one(dsn):
    q = ("SELECT is_nullable FROM information_schema.columns WHERE table_schema='public' "
         "AND table_name='{t}' AND column_name='gstin'")
    assert _val(dsn, q.format(t="gstr3b_returns")) == "NO"
    assert _val(dsn, q.format(t="gstr1_returns")) == "NO"


def test_a_return_with_no_gstin_is_refused_and_one_with_a_gstin_is_accepted(dsn):
    refused = _insert(dsn, None)
    assert refused.returncode != 0 and "gstin" in refused.stderr, refused.stderr
    assert _insert(dsn, MAIN).returncode == 0
    assert _val(dsn, "SELECT count(*) FROM public.gstr3b_returns") == "1"


def test_the_key_still_tells_two_registrations_apart_and_refuses_a_second_return_for_one(dsn):
    assert _insert(dsn, MAIN).returncode == 0
    assert _insert(dsn, SECOND).returncode == 0, "a second registration files its own return for the same month"
    assert _insert(dsn, MAIN).returncode != 0, "a second return for one registration and one month"


def test_run_again_it_fills_a_blank_from_the_client_and_refuses_in_words_where_it_cannot(dsn):
    _ok(dsn, "ALTER TABLE public.gstr3b_returns ALTER COLUMN gstin DROP NOT NULL;")
    assert _insert(dsn, None).returncode == 0
    r = _run_file(dsn, MIGRATION)
    assert r.returncode == 0, r.stderr
    assert _val(dsn, "SELECT gstin FROM public.gstr3b_returns") == MAIN, "filled from clients.gstin"

    _ok(dsn, "ALTER TABLE public.gstr3b_returns ALTER COLUMN gstin DROP NOT NULL;")
    assert _insert(dsn, None, client=BARE_CLIENT).returncode == 0
    r = _run_file(dsn, MIGRATION)
    assert r.returncode != 0
    assert "migration 841 refused: 1 GSTR-3B return(s) name no GSTIN" in r.stderr, r.stderr
    assert _val(dsn, "SELECT is_nullable FROM information_schema.columns WHERE table_schema='public' "
                     "AND table_name='gstr3b_returns' AND column_name='gstin'") == "YES", "the refusal changed nothing"


def test_the_rollback_lets_a_blank_in_and_the_migration_runs_twice(dsn):
    r = _run_file(dsn, ROLLBACK)
    assert r.returncode == 0, r.stderr
    assert _insert(dsn, MAIN).returncode == 0
    r = _run_file(dsn, MIGRATION)
    assert r.returncode == 0, r.stderr
    r = _run_file(dsn, MIGRATION)
    assert r.returncode == 0, "the migration runs twice: " + r.stderr
    assert _insert(dsn, None).returncode != 0

"""Migration 790 — an engagement letter's signing link is kept as a hash, never as the secret itself (ledger POST-B-021).

WHAT IS HELD, on a real Postgres
    * A token stored before the migration is rewritten into `sha256:<hex>`, and it is the SAME value the API computes for that token
      (`domain/engagement/sign_token.stored_form`), so a link already sent keeps opening its letter.
    * After it, the column holds a hash or nothing: storing a token in the clear is refused by the CHECK, whoever writes.
    * A second run changes nothing, and the rollback drops the CHECK (a hash cannot be turned back into its token).

Runs only when HARNESS_PG is set + psql on PATH; skips in the mock-mode CI job.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import uuid
from pathlib import Path

import pytest

from domain.engagement import sign_token as sign_token_form

API_ROOT = Path(__file__).resolve().parents[1]
RUNNER = API_ROOT / "scripts" / "db" / "apply_migrations.py"
_STEM = "790_an_engagement_signing_link_is_kept_as_a_hash"
MIGRATION = API_ROOT / "migrations" / f"{_STEM}.sql"
ROLLBACK = API_ROOT / "migrations" / f"{_STEM}_rollback.sql"
_ADMIN = os.environ.get("HARNESS_PG")

_NEEDS_PG = pytest.mark.skipif(
    not _ADMIN or shutil.which("psql") is None or not RUNNER.exists(),
    reason="the column proofs require HARNESS_PG + psql",
)

FIRM = "79000000-0000-0000-0000-00000000000a"
OLD_TOKEN = "OldLinkToken_abcdefghijklmnopqrstuvwxyz0123456"   # the shape secrets.token_urlsafe(32) produces


def _psql(dsn: str, sql: str) -> subprocess.CompletedProcess:
    return subprocess.run(["psql", dsn, "-v", "ON_ERROR_STOP=1", "-X", "-q", "-tA", "-f", "-"], input=sql, capture_output=True, text=True)


def _ok(dsn: str, sql: str) -> str:
    r = _psql(dsn, sql)
    assert r.returncode == 0, r.stderr
    return r.stdout.strip()


@pytest.fixture()
def db(pg_template):
    admin = _ADMIN.strip()
    dbname = f"sign_m790_{uuid.uuid4().hex[:8]}"
    admin_dsn = f"{admin} dbname=postgres"
    if _psql(admin_dsn, f'CREATE DATABASE "{dbname}" TEMPLATE "{pg_template.name}";').returncode != 0:
        pytest.skip("could not create throwaway db")
    dsn = f"{admin} dbname={dbname}"
    try:
        assert f"{_STEM}.sql" not in pg_template.failed, "migration 790 did not apply, so everything below would pass vacuously"
        _ok(dsn, f"INSERT INTO firms (id, name, email) VALUES ('{FIRM}', 'Firm 790', 'f@m790.in');")
        yield dsn
    finally:
        _psql(admin_dsn, f'DROP DATABASE IF EXISTS "{dbname}" WITH (FORCE);')


def _letter(number: str, token_sql: str) -> str:
    return (f"INSERT INTO engagements (firm_id, engagement_number, title, status, sign_token) "
            f"VALUES ('{FIRM}', '{number}', 'Letter {number}', 'Sent', {token_sql});")


@_NEEDS_PG
def test_a_token_stored_before_is_rewritten_to_the_hash_the_api_computes(db):
    # Put the database back to before 790 (no CHECK), store a token as the old code did, and run 790 over it.
    _ok(db, ROLLBACK.read_text(encoding="utf-8"))
    _ok(db, _letter("EL-790-1", f"'{OLD_TOKEN}'") + _letter("EL-790-2", "NULL"))
    _ok(db, MIGRATION.read_text(encoding="utf-8"))
    assert _ok(db, "SELECT sign_token FROM engagements WHERE engagement_number = 'EL-790-1';") == sign_token_form.stored_form(OLD_TOKEN)
    assert _ok(db, "SELECT coalesce(sign_token, 'none') FROM engagements WHERE engagement_number = 'EL-790-2';") == "none"
    assert _ok(db, f"SELECT count(*) FROM engagements WHERE sign_token = '{OLD_TOKEN}';") == "0", "the token is stored nowhere"


@_NEEDS_PG
def test_a_token_in_the_clear_is_refused_and_a_hash_is_kept(db):
    refused = _psql(db, _letter("EL-790-3", f"'{OLD_TOKEN}'"))
    assert refused.returncode != 0 and "engagements_sign_token_is_a_hash" in refused.stderr, refused.stderr
    _ok(db, _letter("EL-790-4", f"'{sign_token_form.stored_form(OLD_TOKEN)}'"))
    refused = _psql(db, "UPDATE engagements SET sign_token = 'sha256:not-hex' WHERE engagement_number = 'EL-790-4';")
    assert refused.returncode != 0, "a value that only starts like a hash is not one"


@_NEEDS_PG
def test_a_second_run_changes_nothing_and_the_rollback_drops_only_the_check(db):
    _ok(db, _letter("EL-790-5", f"'{sign_token_form.stored_form(OLD_TOKEN)}'"))
    _ok(db, MIGRATION.read_text(encoding="utf-8"))
    assert _ok(db, "SELECT sign_token FROM engagements WHERE engagement_number = 'EL-790-5';") == sign_token_form.stored_form(OLD_TOKEN)
    _ok(db, ROLLBACK.read_text(encoding="utf-8"))
    assert _ok(db, "SELECT count(*) FROM pg_constraint WHERE conname = 'engagements_sign_token_is_a_hash';") == "0"
    assert _ok(db, "SELECT sign_token FROM engagements WHERE engagement_number = 'EL-790-5';") == sign_token_form.stored_form(OLD_TOKEN)

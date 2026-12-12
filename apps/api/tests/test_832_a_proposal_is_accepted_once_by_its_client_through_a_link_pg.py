"""Migration 832 on a real database: a proposal accepted once by its client through a link (POST-A-201).

WHAT ONLY POSTGRES CAN PROVE: the link column holds only a hash (`sha256:`), two proposals cannot share one, the acceptance texts are
bounded, a proposal with no link is untouched, and the migration runs twice and its rollback removes the columns.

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
MIGRATION = next(p for p in API_ROOT.glob("migrations/832_*.sql") if not p.name.endswith("_rollback.sql"))
ROLLBACK = next(API_ROOT.glob("migrations/832_*_rollback.sql"))
_ADMIN = os.environ.get("HARNESS_PG")

pytestmark = pytest.mark.skipif(not _ADMIN or shutil.which("psql") is None, reason="requires HARNESS_PG + psql")

FIRM = "83200000-0000-0000-0000-000000000001"
CLIENT = "83200000-0000-0000-0000-0000000000c1"
PARTNER, PARTNER_AUTH = "83000000-0000-0000-0000-00000000000a", "83000000-1111-0000-0000-000000000001"
ASHA, ASHA_AUTH = "83000000-0000-0000-0000-00000000000b", "83000000-1111-0000-0000-000000000002"


def _psql(dsn: str, sql: str, tuples: bool = False) -> subprocess.CompletedProcess:
    args = ["psql", dsn, "-v", "ON_ERROR_STOP=1", "-X", "-q"] + (["-tA"] if tuples else [])
    return subprocess.run(args + ["-c", sql], capture_output=True, text=True)


def _run(dsn: str, path: Path) -> None:
    r = subprocess.run(["psql", dsn, "-v", "ON_ERROR_STOP=1", "-X", "-q", "-f", str(path)], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr


@pytest.fixture()
def dsn(pg_template):
    admin = _ADMIN.strip()
    name = f"e832_{uuid.uuid4().hex[:12]}"
    admin_dsn = f"{admin} dbname=postgres"
    if _psql(admin_dsn, f'CREATE DATABASE "{name}" TEMPLATE "{pg_template.name}";').returncode != 0:
        pytest.skip("could not create throwaway db")
    d = f"{admin} dbname={name}"
    try:
        r = _psql(d, f"""
            INSERT INTO auth.users (id, email) VALUES ('{PARTNER_AUTH}', 'p@t.in'), ('{ASHA_AUTH}', 'a@t.in');
            INSERT INTO firms (id, name, email) VALUES ('{FIRM}', 'F', 'f@t.in');
            INSERT INTO users (id, firm_id, auth_user_id, email, full_name, role, is_active)
                 VALUES ('{PARTNER}', '{FIRM}', '{PARTNER_AUTH}', 'p@t.in', 'P', 'Partner', true),
                        ('{ASHA}', '{FIRM}', '{ASHA_AUTH}', 'a@t.in', 'Asha', 'Executive', true);
            INSERT INTO clients (id, firm_id, client_name, entity_type) VALUES ('{CLIENT}', '{FIRM}', 'Client', 'Private Limited');
        """)
        assert r.returncode == 0, r.stderr
        yield d
    finally:
        _psql(admin_dsn, f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE);')






def _proposal(dsn: str, token: str = "NULL", name: str = "NULL") -> subprocess.CompletedProcess:
    return _psql(dsn, f"INSERT INTO proposals (firm_id, client_id, proposal_no, title, sign_token, accepted_by_name) "
                      f"VALUES ('{FIRM}', '{CLIENT}', 'PROP-' || substr(md5(random()::text), 1, 6), 'Audit', {token}, {name});")


def test_the_link_column_holds_only_a_hash_and_two_proposals_cannot_share_one(dsn):
    assert _proposal(dsn).returncode == 0
    assert _proposal(dsn, "'sha256:abc'").returncode == 0
    r = _proposal(dsn, "'plain-token'")
    assert r.returncode != 0 and "proposals_sign_token_is_a_hash" in r.stderr
    r = _proposal(dsn, "'sha256:abc'")
    assert r.returncode != 0 and "uq_proposals_sign_token" in r.stderr


def test_the_acceptance_texts_are_bounded(dsn):
    r = _proposal(dsn, name="'" + "x" * 201 + "'")
    assert r.returncode != 0 and "proposals_acceptance_texts_check" in r.stderr
    assert _proposal(dsn, name="'Meera Shah'").returncode == 0


def test_it_runs_twice_and_its_rollback_removes_the_columns(dsn):
    _run(dsn, MIGRATION)
    _run(dsn, ROLLBACK)
    r = _psql(dsn, "SELECT count(*) FROM information_schema.columns WHERE table_name = 'proposals' AND column_name = 'sign_token';", tuples=True)
    assert r.stdout.strip() == "0"
    _run(dsn, MIGRATION)
    assert _proposal(dsn, "'sha256:def'").returncode == 0

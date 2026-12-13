"""Migration 833 on a real database: a client accepts any stored document once through a link (POST-A-202).

WHAT ONLY POSTGRES CAN PROVE: the link is held only as a hash (`sha256:`) and two requests cannot share one, the status is one of four
words, an acceptance cannot be recorded without its name, time and signed copy, the document must be the request's own client's, the
signed-in role holds no privilege on the table, and the migration runs twice and its rollback removes the table.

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
MIGRATION = next(p for p in API_ROOT.glob("migrations/833_*.sql") if not p.name.endswith("_rollback.sql"))
ROLLBACK = next(API_ROOT.glob("migrations/833_*_rollback.sql"))
_ADMIN = os.environ.get("HARNESS_PG")

pytestmark = pytest.mark.skipif(not _ADMIN or shutil.which("psql") is None, reason="requires HARNESS_PG + psql")

FIRM = "83300000-0000-0000-0000-000000000001"
CLIENT = "83300000-0000-0000-0000-0000000000c1"
OTHER = "83300000-0000-0000-0000-0000000000c2"
DOC = "83300000-0000-0000-0000-0000000000d1"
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
    name = f"e833_{uuid.uuid4().hex[:12]}"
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
            INSERT INTO clients (id, firm_id, client_name, entity_type) VALUES ('{CLIENT}', '{FIRM}', 'Client', 'Private Limited'),
                        ('{OTHER}', '{FIRM}', 'Other', 'Private Limited');
            INSERT INTO client_documents (id, firm_id, client_id, file_name, file_path)
                 VALUES ('{DOC}', '{FIRM}', '{CLIENT}', 'letter.pdf', 'f/c/letter.pdf');
        """)
        assert r.returncode == 0, r.stderr
        yield d
    finally:
        _psql(admin_dsn, f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE);')


def _ask(dsn: str, token: str = "'sha256:abc'", status: str = "'sent'", client: str = CLIENT, extra: str = "") -> subprocess.CompletedProcess:
    cols, vals = "", ""
    if extra:
        cols, vals = (", " + extra.split("=", 1)[0]), (", " + extra.split("=", 1)[1])
    return _psql(dsn, "INSERT INTO document_acceptance_requests (firm_id, client_id, document_id, token_hash, status, recipient_name, "
                      f"expires_on, document_sha256{cols}) VALUES ('{FIRM}', '{client}', '{DOC}', {token}, {status}, 'Meera Shah', "
                      f"current_date + 14, 'sha256:{'0' * 64}'{vals});")


def test_the_link_is_held_only_as_a_hash_and_two_requests_cannot_share_one(dsn):
    assert _ask(dsn).returncode == 0
    r = _ask(dsn, "'plain-token'")
    assert r.returncode != 0 and "document_acceptance_token_is_a_hash" in r.stderr
    r = _ask(dsn, "'sha256:abc'")
    assert r.returncode != 0 and "uq_document_acceptance_token" in r.stderr


def test_the_status_is_one_of_four_words(dsn):
    r = _ask(dsn, status="'signed'")
    assert r.returncode != 0 and "document_acceptance_status_check" in r.stderr
    assert _ask(dsn, "'sha256:w'", status="'withdrawn'").returncode == 0


def test_an_acceptance_is_not_recorded_without_its_name_time_and_signed_copy(dsn):
    r = _ask(dsn, status="'accepted'")
    assert r.returncode != 0 and "document_acceptance_accepted_has_its_copy" in r.stderr
    ok = _ask(dsn, status="'accepted'",
              extra="accepted_at, accepted_by_name, signed_copy_path=now(), 'Meera Shah', 'f/c/accepted/x.pdf'")
    assert ok.returncode == 0, ok.stderr


def test_the_document_must_be_the_requests_own_clients(dsn):
    r = _ask(dsn, client=OTHER)
    assert r.returncode != 0 and "is not a document of client" in r.stderr
    assert _psql(dsn, f"UPDATE document_acceptance_requests SET client_id = '{OTHER}';").returncode == 0  # nothing to update yet
    assert _ask(dsn).returncode == 0
    r = _psql(dsn, f"UPDATE document_acceptance_requests SET client_id = '{OTHER}';")
    assert r.returncode != 0 and "is not a document of client" in r.stderr


def test_the_signed_in_role_holds_no_privilege_on_the_table(dsn):
    r = _psql(dsn, "SELECT count(*) FROM information_schema.role_table_grants WHERE table_name = 'document_acceptance_requests' "
                   "AND grantee IN ('authenticated', 'anon');", tuples=True)
    assert r.returncode == 0 and r.stdout.strip() == "0"


def test_it_runs_twice_and_its_rollback_removes_the_table(dsn):
    _run(dsn, MIGRATION)
    _run(dsn, ROLLBACK)
    r = _psql(dsn, "SELECT to_regclass('public.document_acceptance_requests') IS NULL "
                   "AND to_regprocedure('public.assert_acceptance_names_a_document_of_its_client()') IS NULL;", tuples=True)
    assert r.stdout.strip() == "t"
    _run(dsn, MIGRATION)
    assert _ask(dsn, "'sha256:def'").returncode == 0



def test_the_table_keeps_an_edit_log(dsn):
    """A request to accept a document is audited row by row: the audit trigger is on the table, and a signed-in write leaves an audit row naming it."""
    trig = _psql(dsn, "SELECT count(*) FROM pg_trigger WHERE tgrelid = 'public.document_acceptance_requests'::regclass "
                      "AND tgname = 'trg_audit_capture' AND NOT tgisinternal;", tuples=True)
    assert trig.returncode == 0, trig.stderr
    assert trig.stdout.strip() == "1"
    write = _psql(dsn, f"""SET request.jwt.claims = '{{"sub":"{PARTNER_AUTH}"}}';
        INSERT INTO document_acceptance_requests (firm_id, client_id, document_id, token_hash, recipient_name, expires_on, document_sha256) VALUES ('{FIRM}', '{CLIENT}', '{DOC}', 'sha256:edit-log', 'Ravi', current_date + 7, repeat('a', 64));""")
    assert write.returncode == 0, write.stderr
    logged = _psql(dsn, "SELECT count(*) FROM audit_log WHERE metadata->>'table' = 'document_acceptance_requests';", tuples=True)
    assert logged.returncode == 0, logged.stderr
    assert int(logged.stdout.strip()) == 1

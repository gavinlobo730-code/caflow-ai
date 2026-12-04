"""Migration 796: a deleted client document is kept, with who deleted it and when (POST-B-017).

THE RULES UNDER TEST, against a database built from every migration
    * a document written before 796 is live (both columns NULL) and nothing else about it changes;
    * a document can be marked deleted by a member, and restored by clearing both columns;
    * a member is never recorded on a live document (the CHECK), and `deleted_by` names a row of `users`;
    * a member who leaves does not take a deleted document with them, nor bring it back (ON DELETE SET NULL);
    * the migration runs twice; its rollback is refused while any document is deleted, and otherwise removes what it added.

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
_STEM = "796_a_deleted_client_document_is_kept_and_a_partner_can_restore_it"
MIGRATION = API_ROOT / "migrations" / f"{_STEM}.sql"
ROLLBACK = API_ROOT / "migrations" / f"{_STEM}_rollback.sql"
_ADMIN = os.environ.get("HARNESS_PG")

pytestmark = pytest.mark.skipif(not _ADMIN or shutil.which("psql") is None, reason="requires HARNESS_PG + psql")

FIRM = "79600000-0000-0000-0000-000000000001"
CLIENT = "79600000-1111-0000-0000-000000000001"
PARTNER, LEAVER = "79600000-2222-0000-0000-000000000001", "79600000-2222-0000-0000-000000000002"
DOC = "79600000-3333-0000-0000-000000000001"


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


@pytest.fixture()
def dsn(pg_template):
    admin = _ADMIN.strip()
    name = f"e796_{uuid.uuid4().hex[:12]}"
    admin_dsn = f"{admin} dbname=postgres"
    if _psql(admin_dsn, f'CREATE DATABASE "{name}" TEMPLATE "{pg_template.name}";').returncode != 0:
        pytest.skip("could not create throwaway db")
    d = f"{admin} dbname={name}"
    try:
        assert f"{_STEM}.sql" not in pg_template.failed, "migration 796 did not apply, so everything below would pass vacuously"
        _ok(d, f"""
            INSERT INTO firms (id, name, email) VALUES ('{FIRM}', 'F', 'f@t.in');
            INSERT INTO clients (id, firm_id, client_name, entity_type, pan) VALUES ('{CLIENT}', '{FIRM}', 'C1', 'Private Limited', 'AAPFU0939F');
            INSERT INTO users (id, firm_id, email, full_name, role) VALUES ('{PARTNER}', '{FIRM}', 'p@t.in', 'P', 'Partner'),
                                                                           ('{LEAVER}', '{FIRM}', 'l@t.in', 'L', 'Partner');
            INSERT INTO client_documents (id, firm_id, client_id, file_name, file_path)
            VALUES ('{DOC}', '{FIRM}', '{CLIENT}', 'pan.pdf', '{FIRM}/{CLIENT}/x_pan.pdf');
        """)
        yield d
    finally:
        _psql(admin_dsn, f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE);')


def test_a_document_is_live_until_it_is_deleted_and_comes_back_when_restored(dsn):
    assert _val(dsn, f"SELECT deleted_at IS NULL AND deleted_by IS NULL FROM client_documents WHERE id = '{DOC}'") == "t"
    _ok(dsn, f"UPDATE client_documents SET deleted_at = now(), deleted_by = '{PARTNER}' WHERE id = '{DOC}'")
    assert _val(dsn, f"SELECT deleted_by FROM client_documents WHERE id = '{DOC}'") == PARTNER
    _ok(dsn, f"UPDATE client_documents SET deleted_at = NULL, deleted_by = NULL WHERE id = '{DOC}'")
    assert _val(dsn, f"SELECT deleted_at IS NULL FROM client_documents WHERE id = '{DOC}'") == "t"


def test_a_live_document_names_nobody_as_having_deleted_it_and_the_member_must_exist(dsn):
    live = _psql(dsn, f"UPDATE client_documents SET deleted_by = '{PARTNER}' WHERE id = '{DOC}'")
    assert live.returncode != 0 and "client_documents_deleted_by_only_when_deleted" in live.stderr
    nobody = _psql(dsn, f"UPDATE client_documents SET deleted_at = now(), deleted_by = '{uuid.uuid4()}' WHERE id = '{DOC}'")
    assert nobody.returncode != 0 and "client_documents_deleted_by_fkey" in nobody.stderr


def test_a_member_who_leaves_leaves_the_deleted_document_deleted(dsn):
    _ok(dsn, f"UPDATE client_documents SET deleted_at = now(), deleted_by = '{LEAVER}' WHERE id = '{DOC}'")
    _ok(dsn, f"DELETE FROM users WHERE id = '{LEAVER}'")
    assert _val(dsn, f"SELECT deleted_at IS NOT NULL AND deleted_by IS NULL FROM client_documents WHERE id = '{DOC}'") == "t"


def test_the_deleter_must_be_a_member_of_the_rows_own_firm(dsn):
    """Migration 566's guard asks `deleted_by` beside `uploaded_by`: a member of another firm is refused, in the guard's words."""
    other_firm, outsider = "79600000-0000-0000-0000-000000000002", "79600000-2222-0000-0000-000000000009"
    _ok(dsn, f"INSERT INTO firms (id, name, email) VALUES ('{other_firm}', 'G', 'g@t.in');"
             f"INSERT INTO users (id, firm_id, email, full_name, role) VALUES ('{outsider}', '{other_firm}', 'o@t.in', 'O', 'Partner');")
    refused = _psql(dsn, f"UPDATE client_documents SET deleted_at = now(), deleted_by = '{outsider}' WHERE id = '{DOC}'")
    assert refused.returncode != 0 and "deleted_by" in refused.stderr, refused.stderr
    assert _val(dsn, "SELECT count(*) FROM pg_trigger WHERE tgrelid = 'public.client_documents'::regclass "
                     "AND tgname IN ('row_member_in_firm_ins', 'row_member_in_firm_upd')") == "2"


def test_the_migration_runs_twice_and_its_rollback_refuses_while_a_document_is_deleted(dsn):
    again = _run_file(dsn, MIGRATION)
    assert again.returncode == 0, again.stderr
    _ok(dsn, f"UPDATE client_documents SET deleted_at = now(), deleted_by = '{PARTNER}' WHERE id = '{DOC}'")
    refused = _run_file(dsn, ROLLBACK)
    assert refused.returncode != 0 and "Rollback of 796 refused: 1 client document(s) are deleted" in refused.stderr
    assert _val(dsn, "SELECT count(*) FROM information_schema.columns WHERE table_name = 'client_documents' "
                     "AND column_name IN ('deleted_at', 'deleted_by')") == "2"
    _ok(dsn, f"UPDATE client_documents SET deleted_at = NULL, deleted_by = NULL WHERE id = '{DOC}'")
    undone = _run_file(dsn, ROLLBACK)
    assert undone.returncode == 0, undone.stderr
    assert _val(dsn, "SELECT count(*) FROM information_schema.columns WHERE table_name = 'client_documents' "
                     "AND column_name IN ('deleted_at', 'deleted_by')") == "0"
    assert _val(dsn, "SELECT to_regclass('public.idx_client_documents_deleted') IS NULL") == "t"
    # the member guard is put back for the member column that remains
    assert _val(dsn, "SELECT count(*) FROM pg_trigger WHERE tgrelid = 'public.client_documents'::regclass "
                     "AND tgname IN ('row_member_in_firm_ins', 'row_member_in_firm_upd')") == "2"
    assert _run_file(dsn, MIGRATION).returncode == 0

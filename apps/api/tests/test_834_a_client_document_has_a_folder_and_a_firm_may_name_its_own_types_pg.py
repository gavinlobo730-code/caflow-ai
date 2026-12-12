"""Migration 834 on a real database: a client document's folder, and the document types a firm adds (POST-A-203).

WHAT ONLY POSTGRES CAN PROVE: a stored folder is a path the screen can draw (no empty level, no leading or trailing slash, no more
than six levels, no space at a level's edge), a firm cannot add the same type twice in different case while two firms each may,
the type's creator is a member of the type's own firm, the signed-in role holds no privilege on the types, and the migration runs
twice and its rollback removes both.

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
MIGRATION = next(p for p in API_ROOT.glob("migrations/834_*.sql") if not p.name.endswith("_rollback.sql"))
ROLLBACK = next(API_ROOT.glob("migrations/834_*_rollback.sql"))
_ADMIN = os.environ.get("HARNESS_PG")

pytestmark = pytest.mark.skipif(not _ADMIN or shutil.which("psql") is None, reason="requires HARNESS_PG + psql")

FIRM = "83400000-0000-0000-0000-000000000001"
CLIENT = "83400000-0000-0000-0000-0000000000c1"
OTHER_FIRM = "83400000-0000-0000-0000-000000000002"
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
    name = f"e834_{uuid.uuid4().hex[:12]}"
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
            INSERT INTO firms (id, name, email) VALUES ('{OTHER_FIRM}', 'G', 'g@t.in');
            INSERT INTO clients (id, firm_id, client_name, entity_type) VALUES ('{CLIENT}', '{FIRM}', 'Client', 'Private Limited');
        """)
        assert r.returncode == 0, r.stderr
        yield d
    finally:
        _psql(admin_dsn, f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE);')


def _doc(dsn: str, folder: str) -> subprocess.CompletedProcess:
    return _psql(dsn, "INSERT INTO client_documents (firm_id, client_id, file_name, file_path, folder) "
                      f"VALUES ('{FIRM}', '{CLIENT}', 'a.pdf', '{FIRM}/{CLIENT}/a.pdf', {folder});")


def _type(dsn: str, name: str, firm: str = FIRM, by: str = "NULL") -> subprocess.CompletedProcess:
    return _psql(dsn, f"INSERT INTO client_document_types (firm_id, name, created_by) VALUES ('{firm}', {name}, {by});")


@pytest.mark.parametrize("folder", ["NULL", "'Audit'", "'Audit 2025-26/Bank'", "'a/b/c/d/e/f'"])
def test_a_folder_the_screen_can_draw_is_stored(dsn, folder):
    r = _doc(dsn, folder)
    assert r.returncode == 0, r.stderr


@pytest.mark.parametrize("folder", ["''", "'/Audit'", "'Audit/'", "'Audit//Bank'", "' Audit'", "'Audit /Bank'", "'a/b/c/d/e/f/g'",
                                    "'" + "x" * 201 + "'"])
def test_a_folder_that_is_not_a_path_is_refused(dsn, folder):
    r = _doc(dsn, folder)
    assert r.returncode != 0 and "client_documents_folder_is_a_path" in r.stderr


def test_a_firm_names_a_type_once_without_case_and_two_firms_may_share_a_name(dsn):
    assert _type(dsn, "'Sale deed'").returncode == 0
    r = _type(dsn, "'SALE DEED'")
    assert r.returncode != 0 and "uq_client_document_types_firm_name" in r.stderr
    assert _type(dsn, "'Sale deed'", firm=OTHER_FIRM).returncode == 0
    for bad in ("''", "' padded'", "'" + "x" * 61 + "'"):
        r = _type(dsn, bad)
        assert r.returncode != 0 and "client_document_types_name_check" in r.stderr


def test_the_types_creator_is_a_member_of_the_types_own_firm(dsn):
    assert _type(dsn, "'Board resolution'", by=f"'{ASHA}'").returncode == 0
    r = _type(dsn, "'Gift deed'", firm=OTHER_FIRM, by=f"'{ASHA}'")
    assert r.returncode != 0


def test_the_signed_in_role_holds_no_privilege_on_the_types(dsn):
    r = _psql(dsn, "SELECT count(*) FROM information_schema.role_table_grants WHERE table_name = 'client_document_types' "
                   "AND grantee IN ('authenticated', 'anon');", tuples=True)
    assert r.returncode == 0 and r.stdout.strip() == "0"


def test_it_runs_twice_and_its_rollback_removes_both(dsn):
    _run(dsn, MIGRATION)
    _run(dsn, ROLLBACK)
    r = _psql(dsn, "SELECT to_regclass('public.client_document_types') IS NULL AND NOT EXISTS (SELECT 1 FROM information_schema.columns "
                   "WHERE table_name = 'client_documents' AND column_name = 'folder');", tuples=True)
    assert r.stdout.strip() == "t"
    _run(dsn, MIGRATION)
    assert _doc(dsn, "'Audit'").returncode == 0



def test_the_table_keeps_an_edit_log(dsn):
    """A firm's own document type is audited row by row: the audit trigger is on the table, and a signed-in write leaves an audit row naming it."""
    trig = _psql(dsn, "SELECT count(*) FROM pg_trigger WHERE tgrelid = 'public.client_document_types'::regclass "
                      "AND tgname = 'trg_audit_capture' AND NOT tgisinternal;", tuples=True)
    assert trig.returncode == 0, trig.stderr
    assert trig.stdout.strip() == "1"
    write = _psql(dsn, f"""SET request.jwt.claims = '{{"sub":"{PARTNER_AUTH}"}}';
        INSERT INTO client_document_types (firm_id, name, created_by) VALUES ('{FIRM}', 'Board resolutions', '{PARTNER}');""")
    assert write.returncode == 0, write.stderr
    logged = _psql(dsn, "SELECT count(*) FROM audit_log WHERE metadata->>'table' = 'client_document_types';", tuples=True)
    assert logged.returncode == 0, logged.stderr
    assert int(logged.stdout.strip()) == 1

"""Migration 956 on a real database: an LLP's partners and what was said for its two yearly forms (POST-A-614).

WHAT ONLY POSTGRES CAN PROVE: a partner that cannot be is refused by the table too, what was said is one row a form a year (which is what the service's upsert rests on), a
row names a client and a member of its own firm, nobody signed in reads or writes either table, and the migration runs twice and its rollback takes everything away.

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
MIGRATION = next(p for p in API_ROOT.glob("migrations/956_*.sql") if not p.name.endswith("_rollback.sql"))
ROLLBACK = next(API_ROOT.glob("migrations/956_*_rollback.sql"))
_ADMIN = os.environ.get("HARNESS_PG")

pytestmark = pytest.mark.skipif(not _ADMIN or shutil.which("psql") is None, reason="requires HARNESS_PG + psql")

FIRM, OTHER_FIRM = "95600000-0000-0000-0000-000000000001", "95600000-0000-0000-0000-000000000002"
CLIENT, OTHER_CLIENT = "95600000-0000-0000-0000-0000000000c1", "95600000-0000-0000-0000-0000000000c2"
PARTNER, PARTNER_AUTH = "95600000-0000-0000-0000-00000000000a", "95600000-1111-0000-0000-000000000001"
STRANGER, STRANGER_AUTH = "95600000-0000-0000-0000-00000000000b", "95600000-1111-0000-0000-000000000002"


def _psql(dsn: str, sql: str, tuples: bool = False) -> subprocess.CompletedProcess:
    args = ["psql", dsn, "-v", "ON_ERROR_STOP=1", "-X", "-q"] + (["-tA"] if tuples else [])
    return subprocess.run(args + ["-c", sql], capture_output=True, text=True)


def _run(dsn: str, path: Path) -> None:
    r = subprocess.run(["psql", dsn, "-v", "ON_ERROR_STOP=1", "-X", "-q", "-f", str(path)], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr


@pytest.fixture()
def dsn(pg_template):
    admin = _ADMIN.strip()
    name = f"e956_{uuid.uuid4().hex[:12]}"
    admin_dsn = f"{admin} dbname=postgres"
    if _psql(admin_dsn, f'CREATE DATABASE "{name}" TEMPLATE "{pg_template.name}";').returncode != 0:
        pytest.skip("could not create throwaway db")
    d = f"{admin} dbname={name}"
    try:
        r = _psql(d, f"""
            INSERT INTO auth.users (id, email) VALUES ('{PARTNER_AUTH}', 'p@t.in'), ('{STRANGER_AUTH}', 's@t.in');
            INSERT INTO firms (id, name, email) VALUES ('{FIRM}', 'F', 'f@t.in'), ('{OTHER_FIRM}', 'G', 'g@t.in');
            INSERT INTO users (id, firm_id, auth_user_id, email, full_name, role, is_active)
                 VALUES ('{PARTNER}', '{FIRM}', '{PARTNER_AUTH}', 'p@t.in', 'P', 'Partner', true),
                        ('{STRANGER}', '{OTHER_FIRM}', '{STRANGER_AUTH}', 's@t.in', 'S', 'Partner', true);
            INSERT INTO clients (id, firm_id, client_name, entity_type) VALUES ('{CLIENT}', '{FIRM}', 'Alpha LLP', 'LLP'), ('{OTHER_CLIENT}', '{OTHER_FIRM}', 'Beta LLP', 'LLP');
        """)
        assert r.returncode == 0, r.stderr
        yield d
    finally:
        _psql(admin_dsn, f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE);')


def _refused(dsn: str, sql: str, why: str) -> None:
    r = _psql(dsn, sql)
    assert r.returncode != 0 and why in r.stderr, r.stderr or "it was accepted"


def _done(dsn: str, sql: str) -> str:
    r = _psql(dsn, sql, tuples=True)
    assert r.returncode == 0, r.stderr
    return r.stdout.strip()


def _partner(columns: str = "", values: str = "", *, kind: str = "individual", client: str = CLIENT) -> str:
    return f"INSERT INTO llp_partners (firm_id, client_id, kind, name{columns}) VALUES ('{FIRM}', '{client}', '{kind}', 'Asha'{values});"


def _papers(year: str = "2025-26", form: str = "form_8", answers: str = "{}") -> str:
    return f"INSERT INTO llp_form_papers (firm_id, client_id, financial_year, form, answers) VALUES ('{FIRM}', '{CLIENT}', '{year}', '{form}', '{answers}'::jsonb)"


def test_a_partner_is_kept_with_what_is_not_known_left_unknown(dsn):
    _done(dsn, _partner() + _partner(", body_type, identifier_kind, identifier, obligation_paise", ", 'company', 'CIN', 'U1', 500", kind="body_corporate"))
    assert _done(dsn, "SELECT count(*) FROM llp_partners WHERE received_paise IS NULL AND resident_in_india IS NULL;") == "2"


@pytest.mark.parametrize("sql, why", [
    (_partner(kind="body_corporate"), "llp_partners_body"), (_partner(", body_type", ", 'company'"), "llp_partners_body"), (_partner(", identifier", ", '1'"), "llp_partners_identifier"),
    (_partner(", appointed_on, ceased_on", ", '2026-02-01', '2026-01-01'"), "llp_partners_days"), (_partner(", received_paise", ", -1"), "llp_partners_money"),
    (_partner(client=OTHER_CLIENT), "client"), (_partner(", created_by", f", '{STRANGER}'"), "member"),
    (_papers(year="2025"), "llp_form_papers_year"), (_papers(form="form_3"), "llp_form_papers_form"), (_papers(answers="[]"), "llp_form_papers_answers")])
def test_what_cannot_be_is_refused_by_the_table_too(dsn, sql, why):
    _refused(dsn, sql, why)


def test_what_was_said_is_one_row_a_form_a_year(dsn):
    again = " ON CONFLICT (client_id, financial_year, form) DO UPDATE SET answers = EXCLUDED.answers;"
    _done(dsn, _papers() + again + _papers(answers='{"able_to_pay": true}') + again + _papers(form="form_11") + again + _papers(year="2024-25") + again)
    assert _done(dsn, "SELECT count(*) || ' ' || count(*) FILTER (WHERE answers ? 'able_to_pay') FROM llp_form_papers;") == "3 1"
    _done(dsn, f"INSERT INTO client_statutory_identity (firm_id, client_id, llpin) VALUES ('{FIRM}', '{CLIENT}', 'AAA-1234') ON CONFLICT (firm_id, client_id) DO UPDATE SET llpin = EXCLUDED.llpin;")
    _refused(dsn, "UPDATE client_statutory_identity SET llpin = ' ';", "client_statutory_identity_llpin_check")


@pytest.mark.parametrize("table", ["llp_partners", "llp_form_papers"])
def test_nobody_signed_in_reads_or_writes_them(dsn, table):
    _done(dsn, _partner() + _papers() + ";")
    signed_in = f"SET ROLE authenticated; SELECT set_config('request.jwt.claims', '{{\"sub\": \"{PARTNER_AUTH}\", \"role\": \"authenticated\"}}', false);"
    for sql in (f"SELECT * FROM {table};", f"UPDATE {table} SET updated_at = now();", f"DELETE FROM {table};", f"INSERT INTO {table} DEFAULT VALUES;"):
        _refused(dsn, signed_in + sql, "permission denied")


def test_it_runs_twice_and_its_rollback_takes_everything_away(dsn):
    _run(dsn, MIGRATION)
    _run(dsn, ROLLBACK)
    assert _done(dsn, "SELECT count(*) FROM information_schema.columns WHERE table_name IN ('llp_partners', 'llp_form_papers') OR (table_name = 'client_statutory_identity' AND column_name = 'llpin');") == "0"
    _run(dsn, MIGRATION)

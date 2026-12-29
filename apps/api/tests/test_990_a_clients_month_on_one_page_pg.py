"""Migration 990 on real PostgreSQL: a client's month on one page, and what was sent (POST-B-181).

WHAT IS PROVEN HERE: one set of words a month, three points at most; one send of a month at a time; the client and the member named are the firm's own; a signed-in session
reaches neither table; the portal takes the new kind of report; it runs twice and its rollback refuses while a page was sent.

Runs only when HARNESS_PG is set and psql is on PATH, like every *_pg test.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import uuid
from pathlib import Path

import pytest

MIGRATIONS = Path(__file__).resolve().parents[1] / "migrations"
_ADMIN = os.environ.get("HARNESS_PG")

pytestmark = pytest.mark.skipif(not _ADMIN or shutil.which("psql") is None, reason="needs HARNESS_PG and psql on PATH")

FIRM, OTHER, CLIENT, STRANGER = (f"99000000-0000-0000-0000-0000000000{x}" for x in ("f1", "f2", "c1", "02"))


def _file(rollback: bool) -> Path:
    return next(p for p in sorted(MIGRATIONS.glob("990_*.sql")) if ("rollback" in p.name) == rollback)


def _psql(dsn: str, sql: str, tuples: bool = False) -> subprocess.CompletedProcess:
    return subprocess.run(["psql", dsn, "-X", "-q", "-v", "ON_ERROR_STOP=1"] + (["-tA"] if tuples else []) + ["-c", sql], capture_output=True, text=True)


def _run(dsn: str, rollback: bool) -> subprocess.CompletedProcess:
    return subprocess.run(["psql", dsn, "-X", "-q", "-v", "ON_ERROR_STOP=1", "-f", str(_file(rollback))], capture_output=True, text=True)


@pytest.fixture()
def db(pg_template):
    admin = _ADMIN.strip()
    name = f"m990_{uuid.uuid4().hex[:12]}"
    admin_dsn = f"{admin} dbname=postgres"
    if _psql(admin_dsn, f'CREATE DATABASE "{name}" TEMPLATE "{pg_template.name}";').returncode != 0:
        pytest.skip("could not create throwaway db")
    dsn = f"{admin} dbname={name}"
    try:
        assert _file(False).name not in pg_template.failed, "migration 990 did not apply, so everything below would pass vacuously"
        seed = _psql(dsn, f"""
            INSERT INTO firms (id, name, email) VALUES ('{FIRM}', 'F990', 'f990@t.in'), ('{OTHER}', 'G990', 'g990@t.in');
            INSERT INTO users (id, firm_id, email, full_name, role) VALUES ('{STRANGER}', '{OTHER}', 's@g990.in', 'Stranger', 'Partner');
            INSERT INTO clients (id, firm_id, client_name, entity_type, pan) VALUES ('{CLIENT}', '{FIRM}', 'C990', 'Private Limited', 'AAACA1234A');
        """)
        assert seed.returncode == 0, seed.stderr
        yield dsn
    finally:
        _psql(admin_dsn, f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE);')


def _one(dsn: str, sql: str) -> str:
    r = _psql(dsn, sql, tuples=True)
    assert r.returncode == 0, r.stderr
    return r.stdout.strip()


def _put(dsn: str, table: str, **over) -> subprocess.CompletedProcess:
    row = {"firm_id": f"'{FIRM}'", "client_id": f"'{CLIENT}'", "month_start": "'2026-12-01'", **({"page": "'{}'"} if table == SENDS else {}), **over}
    return _psql(dsn, f"INSERT INTO {table} ({', '.join(row)}) VALUES ({', '.join(row.values())})")


SENDS, WORDS = "client_month_summary_sends", "client_month_summaries"


def test_a_month_is_its_first_day_and_has_one_set_of_words(db):
    assert "first_day" in _put(db, WORDS, month_start="'2026-12-15'").stderr
    assert "_points" in _put(db, WORDS, points="'[1,2,3,4]'").stderr
    assert "_points" in _put(db, WORDS, points="'{}'").stderr
    assert "_note" in _put(db, WORDS, note="repeat('x', 501)").stderr
    assert _put(db, WORDS, points="'[\"Send the rent agreement\"]'").returncode == 0
    assert "one_a_month" in _put(db, WORDS).stderr


def test_one_send_of_a_month_runs_at_a_time(db):
    assert _put(db, SENDS).returncode == 0
    assert "one_at_a_time" in _put(db, SENDS).stderr
    assert _put(db, SENDS, month_start="'2026-11-01'").returncode == 0, "another month is another page"
    _one(db, f"UPDATE {SENDS} SET status = 'sent'")
    assert _put(db, SENDS).returncode == 0
    assert "_status" in _put(db, SENDS, status="'gone'").stderr


def test_both_name_a_client_and_a_member_of_their_own_firm(db):
    for table, who in ((WORDS, "updated_by"), (SENDS, "sent_by")):
        assert _put(db, table, firm_id=f"'{OTHER}'").returncode != 0
        assert _put(db, table, **{who: f"'{STRANGER}'"}).returncode != 0


def test_a_signed_in_session_reaches_neither_and_the_server_both(db):
    for table in (WORDS, SENDS):
        for role in ("anon", "authenticated"):
            assert _one(db, f"SELECT bool_or(has_table_privilege('{role}', 'public.{table}', p)) FROM unnest(ARRAY['SELECT','INSERT','UPDATE','DELETE']) p") == "f"
        assert _one(db, f"SELECT bool_and(has_table_privilege('service_role', 'public.{table}', p)) FROM unnest(ARRAY['SELECT','INSERT','UPDATE','DELETE']) p") == "t"


def test_the_portal_takes_a_months_page_and_no_other_new_kind(db):
    def share(kind: str) -> subprocess.CompletedProcess:
        return _psql(db, f"INSERT INTO shared_reports (firm_id, client_id, report_type, report_label, financial_year, storage_path, file_name) "
                         f"VALUES ('{FIRM}', '{CLIENT}', '{kind}', 'December 2026', '2026-27', 'x', 'x.pdf')")
    assert share("month_summary").returncode == 0 and share("trial_balance").returncode == 0
    assert "report_type_check" in share("anything").stderr


def test_it_runs_twice_and_its_rollback_keeps_what_was_sent(db):
    assert _run(db, False).returncode == 0
    assert _put(db, SENDS).returncode == 0
    refused = _run(db, True)
    assert refused.returncode != 0 and "monthly page" in refused.stderr
    _one(db, f"DELETE FROM {SENDS}")
    assert _run(db, True).returncode == 0
    assert _one(db, "SELECT count(*) FROM pg_class WHERE relname LIKE 'client_month_summar%' AND relkind = 'r'") == "0"
    assert _run(db, True).returncode == 0
    assert _run(db, False).returncode == 0

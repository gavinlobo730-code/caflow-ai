"""Migration 989 on real PostgreSQL: how a client's own invoices look (POST-B-207).

WHAT IS PROVEN HERE: one row a client, a colour that is one, and texts no longer than the page allows; the client and the member named are the firm's own; a bank account that
is removed is no longer named; a signed-in session does not reach the table; it runs twice and its rollback refuses while a look is recorded.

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

FIRM, OTHER, CLIENT, ACCOUNT, STRANGER = (f"98900000-0000-0000-0000-0000000000{x}" for x in ("f1", "f2", "c1", "a1", "02"))


def _file(rollback: bool) -> Path:
    return next(p for p in sorted(MIGRATIONS.glob("989_*.sql")) if ("rollback" in p.name) == rollback)


def _psql(dsn: str, sql: str, tuples: bool = False) -> subprocess.CompletedProcess:
    return subprocess.run(["psql", dsn, "-X", "-q", "-v", "ON_ERROR_STOP=1"] + (["-tA"] if tuples else []) + ["-c", sql], capture_output=True, text=True)


def _run(dsn: str, rollback: bool) -> subprocess.CompletedProcess:
    return subprocess.run(["psql", dsn, "-X", "-q", "-v", "ON_ERROR_STOP=1", "-f", str(_file(rollback))], capture_output=True, text=True)


@pytest.fixture()
def db(pg_template):
    admin = _ADMIN.strip()
    name = f"m989_{uuid.uuid4().hex[:12]}"
    admin_dsn = f"{admin} dbname=postgres"
    if _psql(admin_dsn, f'CREATE DATABASE "{name}" TEMPLATE "{pg_template.name}";').returncode != 0:
        pytest.skip("could not create throwaway db")
    dsn = f"{admin} dbname={name}"
    try:
        assert _file(False).name not in pg_template.failed, "migration 989 did not apply, so everything below would pass vacuously"
        seed = _psql(dsn, f"""
            INSERT INTO firms (id, name, email) VALUES ('{FIRM}', 'F989', 'f989@t.in'), ('{OTHER}', 'G989', 'g989@t.in');
            INSERT INTO users (id, firm_id, email, full_name, role) VALUES ('{STRANGER}', '{OTHER}', 's@g989.in', 'Stranger', 'Partner');
            INSERT INTO clients (id, firm_id, client_name, entity_type, pan) VALUES ('{CLIENT}', '{FIRM}', 'C989', 'Private Limited', 'AAACA1234A');
            INSERT INTO bank_accounts (id, firm_id, client_id, bank_name, account_no) VALUES ('{ACCOUNT}', '{FIRM}', '{CLIENT}', 'HDFC Bank', '123456789');
        """)
        assert seed.returncode == 0, seed.stderr
        yield dsn
    finally:
        _psql(admin_dsn, f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE);')


def _one(dsn: str, sql: str) -> str:
    r = _psql(dsn, sql, tuples=True)
    assert r.returncode == 0, r.stderr
    return r.stdout.strip()


def _look(dsn: str, **over) -> subprocess.CompletedProcess:
    row = {"firm_id": f"'{FIRM}'", "client_id": f"'{CLIENT}'", "bank_account_id": f"'{ACCOUNT}'", "accent_colour": "'#1F4E79'", **over}
    return _psql(dsn, f"INSERT INTO client_invoice_looks ({', '.join(row)}) VALUES ({', '.join(row.values())})")


def test_a_client_has_one_look_and_it_is_in_shape(db):
    for over, why in (({"accent_colour": "'blue'"}, "colour"), ({"footer_text": "repeat('x', 401)"}, "lengths"), ({"mail_opening": "repeat('x', 2001)"}, "lengths")):
        r = _look(db, **over)
        assert r.returncode != 0 and f"client_invoice_looks_{why}" in r.stderr, (over, r.stderr)
    assert _look(db).returncode == 0
    again = _look(db)
    assert again.returncode != 0 and "client_invoice_looks_one_a_client" in again.stderr


def test_a_member_of_another_firm_is_not_named_and_a_removed_account_is_no_longer_named(db):
    assert _look(db, updated_by=f"'{STRANGER}'").returncode != 0
    assert _look(db, firm_id=f"'{OTHER}'").returncode != 0, "a look was kept for a client of another firm"
    assert _look(db).returncode == 0
    assert _psql(db, f"DELETE FROM bank_accounts WHERE id = '{ACCOUNT}'").returncode == 0
    assert _one(db, "SELECT count(*) FROM client_invoice_looks WHERE bank_account_id IS NULL") == "1"


def test_a_signed_in_session_does_not_reach_it_and_the_server_does(db):
    for role in ("anon", "authenticated"):
        assert _one(db, f"SELECT bool_or(has_table_privilege('{role}', 'public.client_invoice_looks', p)) FROM unnest(ARRAY['SELECT','INSERT','UPDATE','DELETE']) p") == "f"
    assert _one(db, "SELECT bool_and(has_table_privilege('service_role', 'public.client_invoice_looks', p)) FROM unnest(ARRAY['SELECT','INSERT','UPDATE','DELETE']) p") == "t"
    assert _one(db, "SELECT relrowsecurity FROM pg_class WHERE oid = 'public.client_invoice_looks'::regclass") == "t"


def test_it_runs_twice_and_its_rollback_keeps_a_look(db):
    assert _run(db, False).returncode == 0
    assert _look(db).returncode == 0
    refused = _run(db, True)
    assert refused.returncode != 0 and "look" in refused.stderr
    _one(db, "DELETE FROM client_invoice_looks")
    assert _run(db, True).returncode == 0
    assert _one(db, "SELECT count(*) FROM pg_class WHERE relname = 'client_invoice_looks'") == "0"
    assert _run(db, True).returncode == 0
    assert _run(db, False).returncode == 0

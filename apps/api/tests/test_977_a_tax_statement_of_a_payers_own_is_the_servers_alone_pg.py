"""Migration 977 on real PostgreSQL: a payer's own tax statement, the people paid, and the function that keeps both in one transaction (POST-A-592).

WHAT IS PROVEN HERE: the function writes a statement with its people whole, replaces them whole, and touches neither a filed one nor another client's; the server writes
both tables and a signed-in session reads and writes neither and cannot call the function; a filed statement carries what the portal gave; a person with no PAN is said to
have none; and another firm's client is refused.

Runs only when HARNESS_PG is set and psql is on PATH, like every *_pg test.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import uuid

import pytest

_ADMIN = os.environ.get("HARNESS_PG")
pytestmark = pytest.mark.skipif(not _ADMIN or shutil.which("psql") is None, reason="needs HARNESS_PG and psql on PATH")


def _id(n: str) -> str:
    return f"97700000-0000-0000-0000-0000000000{n}"


FIRM, OTHER, CLIENT, SECOND, THEIRS, MEMBER, SAID = (_id(x) for x in ("f1", "f2", "c1", "c2", "c3", "b1", "a1"))
TABLES = ("tds_challan_statements", "tds_challan_statement_payees")


def _psql(dsn: str, sql: str, tuples: bool = False) -> subprocess.CompletedProcess:
    return subprocess.run(["psql", dsn, "-X", "-q", "-v", "ON_ERROR_STOP=1", *(["-tA"] if tuples else []), "-c", sql], capture_output=True, text=True)


def _one(dsn: str, sql: str) -> str:
    r = _psql(dsn, sql, tuples=True)
    assert r.returncode == 0, r.stderr
    return r.stdout.strip()


@pytest.fixture()
def db(pg_template):
    admin = _ADMIN.strip()
    name = f"m977_{uuid.uuid4().hex[:12]}"
    admin_dsn = f"{admin} dbname=postgres"
    if _psql(admin_dsn, f'CREATE DATABASE "{name}" TEMPLATE "{pg_template.name}";').returncode != 0:
        pytest.skip("could not create throwaway db")
    dsn = f"{admin} dbname={name}"
    try:
        assert not [f for f in pg_template.failed if f.startswith("977_")], "migration 977 did not apply, so everything below would pass vacuously"
        seed = _psql(dsn, f"""
            INSERT INTO firms (id, name, email) VALUES ('{FIRM}', 'F977', 'f977@t.in'), ('{OTHER}', 'G977', 'g977@t.in');
            INSERT INTO users (id, firm_id, email, full_name, role) VALUES ('{MEMBER}', '{FIRM}', 'm977@t.in', 'M', 'Partner');
            INSERT INTO clients (id, firm_id, client_name, legal_name, entity_type, financial_year_start) VALUES
              ('{CLIENT}', '{FIRM}', 'C', 'C', 'Individual', '2026-04-01'), ('{SECOND}', '{FIRM}', 'E', 'E', 'Individual', '2026-04-01'),
              ('{THEIRS}', '{OTHER}', 'D', 'D', 'Individual', '2026-04-01');""")
        assert seed.returncode == 0, seed.stderr
        yield dsn
    finally:
        _psql(admin_dsn, f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE);')


def _save(dsn, *people, new=True, client=CLIENT, firm=FIRM, role="service_role", **statement):
    said = json.dumps({"kind": "property", "event_on": "2026-12-05", "deducted_on": "2026-12-05", "facts": {"mode": "lumpsum"}, **statement})
    paid = json.dumps([{"name": n, "pan": None, "pan_state": "missing", "share_bps": 10000 // len(people), "particulars": {"paid_paise": 5}} for n in people])
    return _psql(dsn, f"SET ROLE {role}; SELECT save_tds_challan_statement('{firm}', '{client}', '{SAID}', {str(new).lower()}, '{said}'::jsonb, '{paid}'::jsonb, '{MEMBER}');", tuples=True)


def _people(dsn) -> str:
    return _one(dsn, "SELECT string_agg(position || ':' || name, ',' ORDER BY position) FROM tds_challan_statement_payees")


def test_a_statement_is_kept_whole_with_its_people_and_replaced_whole(db):
    made = _save(db, "Asha", "Ravi")
    assert made.returncode == 0 and made.stdout.strip() == SAID, made.stderr
    assert _people(db) == "1:Asha,2:Ravi" and _one(db, "SELECT facts->>'mode' FROM tds_challan_statements") == "lumpsum"
    assert _save(db, "Meera", new=False, event_on="2026-11-02", deducted_on=None).returncode == 0
    assert _people(db) == "1:Meera" and _one(db, "SELECT event_on || '|' || coalesce(deducted_on::text, 'none') FROM tds_challan_statements") == "2026-11-02|none"


def test_a_person_who_cannot_be_kept_leaves_the_draft_as_it_was(db):
    _save(db, "Asha")
    assert _save(db, "Ravi", " ", new=False).returncode != 0
    assert _people(db) == "1:Asha"


def test_a_filed_one_and_another_clients_are_not_touched(db):
    _save(db, "Asha")
    assert _save(db, "Ravi", new=False, client=SECOND).stdout.strip() == ""
    done = _psql(db, "UPDATE tds_challan_statements SET status = 'filed', acknowledgement_no = 'AK1', filed_on = '2026-12-20', paid_on = '2026-12-20', figures = '{}'")
    assert done.returncode == 0, done.stderr
    assert _save(db, "Ravi", new=False).stdout.strip() == "" and _people(db) == "1:Asha"


def test_a_filed_statement_says_what_the_portal_gave(db):
    _save(db, "Asha")
    assert "tds_challan_statements_filed" in _psql(db, "UPDATE tds_challan_statements SET status = 'filed', filed_on = '2026-12-20'").stderr


def test_the_days_are_in_order_and_no_pan_is_said(db):
    assert "tds_challan_statements_days" in _save(db, "Asha", deducted_on="2026-12-04").stderr
    _save(db, "Asha")
    assert "tds_challan_statement_payees_pan" in _psql(db, "UPDATE tds_challan_statement_payees SET pan_state = 'valid'").stderr


def test_a_client_of_another_firm_is_refused(db):
    assert _save(db, "Asha", client=THEIRS).returncode != 0
    assert _one(db, "SELECT count(*) FROM tds_challan_statements") == "0"


@pytest.mark.parametrize("role", ["authenticated", "anon"])
def test_a_signed_in_session_reaches_none_of_it(db, role):
    assert "permission denied" in _save(db, "Asha", role=role).stderr
    for table in TABLES:
        assert _one(db, f"SELECT has_table_privilege('{role}', 'public.{table}', 'SELECT, INSERT, UPDATE, DELETE')") == "f"


def test_removing_a_draft_removes_its_people(db):
    _save(db, "Asha")
    assert _psql(db, "SET ROLE service_role; DELETE FROM tds_challan_statements").returncode == 0
    assert _one(db, "SELECT count(*) FROM tds_challan_statement_payees") == "0"

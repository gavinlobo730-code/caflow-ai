"""Migration 972 on real PostgreSQL: the log of what was decided about each GSTR-2B difference (POST-B-096).

WHAT IS PROVEN HERE: the server adds a row and reads it and can neither change nor remove one; a signed-in session does none of the three; a row carries a decision the
product knows, a reason where one is asked for and something it is about; another firm's client or member is refused; and removing a bill leaves the decision standing.

Runs only when HARNESS_PG is set and psql is on PATH, like every *_pg test.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import uuid

import pytest

_ADMIN = os.environ.get("HARNESS_PG")
pytestmark = pytest.mark.skipif(not _ADMIN or shutil.which("psql") is None, reason="needs HARNESS_PG and psql on PATH")


def _id(n: str) -> str:
    return f"97200000-0000-0000-0000-0000000000{n}"


FIRM, OTHER, CLIENT, THEIRS, MEMBER, STRANGER, VENDOR, BILL = (_id(x) for x in ("f1", "f2", "c1", "c2", "b1", "b2", "d1", "e1"))


def _psql(dsn: str, sql: str, tuples: bool = False) -> subprocess.CompletedProcess:
    return subprocess.run(["psql", dsn, "-X", "-q", "-v", "ON_ERROR_STOP=1", *(["-tA"] if tuples else []), "-c", sql], capture_output=True, text=True)


def _one(dsn: str, sql: str) -> str:
    r = _psql(dsn, sql, tuples=True)
    assert r.returncode == 0, r.stderr
    return r.stdout.strip()


@pytest.fixture()
def db(pg_template):
    admin = _ADMIN.strip()
    name = f"m972_{uuid.uuid4().hex[:12]}"
    admin_dsn = f"{admin} dbname=postgres"
    if _psql(admin_dsn, f'CREATE DATABASE "{name}" TEMPLATE "{pg_template.name}";').returncode != 0:
        pytest.skip("could not create throwaway db")
    dsn = f"{admin} dbname={name}"
    try:
        assert not [f for f in pg_template.failed if f.startswith("972_")], "migration 972 did not apply, so everything below would pass vacuously"
        seed = _psql(dsn, f"""
            INSERT INTO firms (id, name, email) VALUES ('{FIRM}', 'F972', 'f972@t.in'), ('{OTHER}', 'G972', 'g972@t.in');
            INSERT INTO users (id, firm_id, email, full_name, role) VALUES ('{MEMBER}', '{FIRM}', 'm972@t.in', 'M', 'Partner'), ('{STRANGER}', '{OTHER}', 's972@t.in', 'S', 'Partner');
            INSERT INTO clients (id, firm_id, client_name, legal_name, entity_type, financial_year_start) VALUES
              ('{CLIENT}', '{FIRM}', 'C', 'C', 'Private Limited', '2025-04-01'), ('{THEIRS}', '{OTHER}', 'D', 'D', 'Private Limited', '2025-04-01');
            INSERT INTO vendors (id, firm_id, client_id, name) VALUES ('{VENDOR}', '{FIRM}', '{CLIENT}', 'V');
            INSERT INTO purchase_bills (id, firm_id, client_id, vendor_id, bill_no, bill_date, status) VALUES ('{BILL}', '{FIRM}', '{CLIENT}', '{VENDOR}', 'B-1', '2025-06-10', 'draft');""")
        assert seed.returncode == 0, seed.stderr
        yield dsn
    finally:
        _psql(admin_dsn, f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE);')


def _add(dsn: str, role: str = "service_role", **over) -> subprocess.CompletedProcess:
    row = {"firm_id": FIRM, "client_id": CLIENT, "return_period": "062025", "registration_gstin": "27AAAAA0000A1Z2", "match_status": "missing_in_2b", "purchase_bill_id": BILL,
           "bill_no": "B-1", "decision": "with_supplier", "decided_by": MEMBER, **over}
    row = {k: v for k, v in row.items() if v is not None}
    values = ", ".join("'" + str(v).replace("'", "''") + "'" for v in row.values())
    return _psql(dsn, f"SET ROLE {role}; INSERT INTO gstr2b_variance_reviews ({', '.join(row)}) VALUES ({values});")


def test_the_server_adds_a_row_and_cannot_change_or_remove_one(db):
    assert _add(db).returncode == 0
    assert _one(db, "SET ROLE service_role; SELECT count(*) FROM gstr2b_variance_reviews;") == "1"
    for sql in ("UPDATE gstr2b_variance_reviews SET note = 'x'", "DELETE FROM gstr2b_variance_reviews", "TRUNCATE gstr2b_variance_reviews"):
        r = _psql(db, f"SET ROLE service_role; {sql};")
        assert r.returncode != 0 and "permission denied" in r.stderr, sql


def test_a_signed_in_session_reads_and_writes_none_of_it(db):
    assert _add(db).returncode == 0
    for role in ("authenticated", "anon"):
        assert "permission denied" in _add(db, role=role).stderr
        assert "permission denied" in _psql(db, f"SET ROLE {role}; SELECT * FROM gstr2b_variance_reviews;").stderr


@pytest.mark.parametrize("over, said", [
    ({"decision": "ignored"}, "_decision"),
    ({"decision": "accepted"}, "_reason"),
    ({"decision": "note", "note": "   "}, "_reason"),
    ({"match_status": "matched"}, "_status"),
    ({"return_period": "2025-06"}, "_period"),
    ({"bill_no": None}, "_names_something"),
    ({"note": "x" * 1001}, "_note"),
])
def test_a_row_the_product_would_never_write_is_refused(db, over, said):
    r = _add(db, **over)
    assert r.returncode != 0 and f"gstr2b_variance_reviews{said}" in r.stderr, r.stderr


def test_another_firms_client_or_member_is_refused(db):
    assert _add(db, client_id=THEIRS).returncode != 0
    assert _add(db, decided_by=STRANGER).returncode != 0


def test_a_bill_removed_later_leaves_the_decision_and_its_number(db):
    assert _add(db, decision="accepted", note="Paid in cash, no credit taken").returncode == 0
    assert _psql(db, f"DELETE FROM purchase_bills WHERE id = '{BILL}';").returncode == 0
    assert _one(db, "SELECT coalesce(purchase_bill_id::text, 'none') || ' ' || bill_no || ' ' || decision FROM gstr2b_variance_reviews;") == "none B-1 accepted"

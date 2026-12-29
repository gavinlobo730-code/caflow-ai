"""Migration 974 on real PostgreSQL: a month opened for a GSTR-1A, and the GSTR-1A once filed (POST-B-097).

WHAT IS PROVEN HERE: the server opens a month, files it and closes it; one registration's period holds one open or filed row and never two; a filed row is whole and no other
carries a number; the day is not before the form existed; a signed-in session reads and writes none of it; and another firm's client or member is refused.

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
    return f"97400000-0000-0000-0000-0000000000{n}"


FIRM, OTHER, CLIENT, THEIRS, MEMBER, STRANGER = (_id(x) for x in ("f1", "f2", "c1", "c2", "b1", "b2"))


def _psql(dsn: str, sql: str, tuples: bool = False) -> subprocess.CompletedProcess:
    return subprocess.run(["psql", dsn, "-X", "-q", "-v", "ON_ERROR_STOP=1", *(["-tA"] if tuples else []), "-c", sql], capture_output=True, text=True)


def _one(dsn: str, sql: str) -> str:
    r = _psql(dsn, sql, tuples=True)
    assert r.returncode == 0, r.stderr
    return r.stdout.strip()


@pytest.fixture()
def db(pg_template):
    admin = _ADMIN.strip()
    name = f"m974_{uuid.uuid4().hex[:12]}"
    admin_dsn = f"{admin} dbname=postgres"
    if _psql(admin_dsn, f'CREATE DATABASE "{name}" TEMPLATE "{pg_template.name}";').returncode != 0:
        pytest.skip("could not create throwaway db")
    dsn = f"{admin} dbname={name}"
    try:
        assert not [f for f in pg_template.failed if f.startswith("974_")], "migration 974 did not apply, so everything below would pass vacuously"
        seed = _psql(dsn, f"""
            INSERT INTO firms (id, name, email) VALUES ('{FIRM}', 'F974', 'f974@t.in'), ('{OTHER}', 'G974', 'g974@t.in');
            INSERT INTO users (id, firm_id, email, full_name, role) VALUES ('{MEMBER}', '{FIRM}', 'm974@t.in', 'M', 'Partner'), ('{STRANGER}', '{OTHER}', 's974@t.in', 'S', 'Partner');
            INSERT INTO clients (id, firm_id, client_name, legal_name, entity_type, financial_year_start) VALUES
              ('{CLIENT}', '{FIRM}', 'C', 'C', 'Private Limited', '2025-04-01'), ('{THEIRS}', '{OTHER}', 'D', 'D', 'Private Limited', '2025-04-01');""")
        assert seed.returncode == 0, seed.stderr
        yield dsn
    finally:
        _psql(admin_dsn, f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE);')


def _add(dsn: str, role: str = "service_role", **over) -> subprocess.CompletedProcess:
    row = {"firm_id": FIRM, "client_id": CLIENT, "period": "062025", "period_start": "2025-06-01", "period_end": "2025-06-30", "gstin": "27AAAAA0000A1Z2", "status": "open",
           "opened_by": MEMBER, **over}
    row = {k: v for k, v in row.items() if v is not None}
    values = ", ".join("'" + str(v).replace("'", "''") + "'" for v in row.values())
    return _psql(dsn, f"SET ROLE {role}; INSERT INTO gstr1a_statements ({', '.join(row)}) VALUES ({values});")


FILED = {"status": "filed", "arn": "AC1", "filed_on": "2025-07-15", "entries": "[]", "as_amended": "{}"}


def test_the_server_opens_a_month_and_files_it_and_keeps_the_row(db):
    assert _add(db).returncode == 0
    done = _psql(db, "SET ROLE service_role; UPDATE gstr1a_statements SET status = 'filed', arn = 'AC1', filed_on = '2025-07-15', entries = '[]', as_amended = '{}';")
    assert done.returncode == 0, done.stderr
    assert _one(db, "SELECT status || ' ' || filed_on FROM gstr1a_statements;") == "filed 2025-07-15"
    r = _psql(db, "SET ROLE service_role; DELETE FROM gstr1a_statements;")
    assert r.returncode != 0 and "permission denied" in r.stderr


def test_a_period_holds_one_open_or_filed_row_and_may_be_opened_again_once_closed(db):
    assert _add(db).returncode == 0
    for again in ({}, FILED):
        assert "uq_gstr1a_statements_one_a_period" in _add(db, **again).stderr
    assert _add(db, period="072025", period_start="2025-07-01", period_end="2025-07-31").returncode == 0
    assert _add(db, gstin="29AAAAA0000A1ZY").returncode == 0, "another registration has its own"
    assert _psql(db, "UPDATE gstr1a_statements SET status = 'closed' WHERE period = '062025';").returncode == 0
    assert _add(db).returncode == 0


@pytest.mark.parametrize("over, said", [
    ({"status": "sent"}, "_status"),
    ({"period": "2025-06"}, "_period"),
    ({"period_end": "2025-05-31"}, "_period"),
    ({**FILED, "arn": None}, "_filed_is_whole"),
    ({**FILED, "as_amended": None}, "_filed_is_whole"),
    ({"arn": "AC1"}, "_only_filed_has_a_number"),
    ({**FILED, "filed_on": "2024-07-09"}, "_in_force"),
])
def test_a_row_the_product_would_never_write_is_refused(db, over, said):
    r = _add(db, **over)
    assert r.returncode != 0 and f"gstr1a_statements{said}" in r.stderr, r.stderr


def test_a_signed_in_session_reads_and_writes_none_of_it(db):
    assert _add(db).returncode == 0
    for role in ("authenticated", "anon"):
        assert "permission denied" in _add(db, role=role, period="082025").stderr
        assert "permission denied" in _psql(db, f"SET ROLE {role}; SELECT * FROM gstr1a_statements;").stderr


def test_another_firms_client_or_member_is_refused(db):
    assert _add(db, client_id=THEIRS).returncode != 0
    assert _add(db, opened_by=STRANGER).returncode != 0

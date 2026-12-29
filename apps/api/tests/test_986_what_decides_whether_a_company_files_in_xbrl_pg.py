"""Migration 986 on real PostgreSQL: what the CA says of a company, for deciding whether it files in XBRL (POST-B-256).

WHAT IS PROVEN HERE: a client and year hold one row, and a second answer replaces it; a business outside the rule's list and a malformed year are refused; the server
writes the table and a signed-in session reads and writes none of it; a row naming another firm's client is refused; and the rollback takes it back and it applies again.

Runs only when HARNESS_PG is set and psql is on PATH, like every *_pg test.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import uuid
from pathlib import Path

import pytest

_ADMIN = os.environ.get("HARNESS_PG")
pytestmark = pytest.mark.skipif(not _ADMIN or shutil.which("psql") is None, reason="needs HARNESS_PG and psql on PATH")
MIGRATIONS = Path(__file__).resolve().parents[1] / "migrations"
FIRM, OTHER, CLIENT, THEIRS, MEMBER = (f"98600000-0000-0000-0000-0000000000{x}" for x in ("f1", "f2", "c1", "c3", "b1"))


def _psql(dsn: str, *args: str, tuples: bool = False) -> subprocess.CompletedProcess:
    return subprocess.run(["psql", dsn, "-X", "-q", "-v", "ON_ERROR_STOP=1", *(["-tA"] if tuples else []), *args], capture_output=True, text=True)


@pytest.fixture()
def db(pg_template):
    admin = _ADMIN.strip()
    name = f"m986_{uuid.uuid4().hex[:12]}"
    if _psql(f"{admin} dbname=postgres", "-c", f'CREATE DATABASE "{name}" TEMPLATE "{pg_template.name}";').returncode != 0:
        pytest.skip("could not create throwaway db")
    dsn = f"{admin} dbname={name}"
    try:
        assert not [f for f in pg_template.failed if f.startswith("986_")], "migration 986 did not apply, so everything below would pass vacuously"
        seed = _psql(dsn, "-c", f"""
            INSERT INTO firms (id, name, email) VALUES ('{FIRM}', 'F986', 'f986@t.in'), ('{OTHER}', 'G986', 'g986@t.in');
            INSERT INTO users (id, firm_id, email, full_name, role) VALUES ('{MEMBER}', '{FIRM}', 'm986@t.in', 'M', 'Partner');
            INSERT INTO clients (id, firm_id, client_name, legal_name, entity_type, financial_year_start) VALUES
              ('{CLIENT}', '{FIRM}', 'C', 'C', 'Private Limited', '2026-04-01'), ('{THEIRS}', '{OTHER}', 'D', 'D', 'Private Limited', '2026-04-01');""")
        assert seed.returncode == 0, seed.stderr
        yield dsn
    finally:
        _psql(f"{admin} dbname=postgres", "-c", f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE);')


def _say(dsn, *, client=CLIENT, year="2025-26", business="'none'", role="service_role", more=""):
    return _psql(dsn, "-c", f"SET ROLE {role}; INSERT INTO xbrl_filing_classes (firm_id, client_id, financial_year, business, recorded_by) "
                            f"VALUES ('{FIRM}', '{client}', '{year}', {business}, '{MEMBER}') {more};")


def test_a_year_holds_one_row_and_a_second_answer_replaces_it(db):
    assert _say(db).returncode == 0
    assert "xbrl_filing_classes_one_a_year" in _say(db, business="'nbfc'").stderr
    replaced = _say(db, business="'nbfc'", more="ON CONFLICT (client_id, financial_year) DO UPDATE SET business = EXCLUDED.business")
    assert replaced.returncode == 0, replaced.stderr
    assert _psql(db, "-c", "SELECT count(*) || min(business) FROM xbrl_filing_classes", tuples=True).stdout.strip() == "1nbfc"


@pytest.mark.parametrize("over, words", [({"business": "'power'"}, "xbrl_filing_classes_business"), ({"year": "2025-2026"}, "xbrl_filing_classes_year"),
                                         ({"client": THEIRS}, "firm")])
def test_what_the_rule_does_not_name_and_another_firms_client_are_refused(db, over, words):
    refused = _say(db, **over)
    assert refused.returncode != 0 and words in refused.stderr


def test_a_signed_in_session_reads_and_writes_none_of_it(db):
    assert "permission denied" in _say(db, role="authenticated").stderr
    assert "permission denied" in _psql(db, "-c", "SET ROLE authenticated; SELECT * FROM xbrl_filing_classes;").stderr


def test_it_is_taken_back_and_applies_again(db):
    [up] = [p for p in MIGRATIONS.glob("986_*.sql") if "rollback" not in p.name]
    [down] = MIGRATIONS.glob("986_*_rollback.sql")
    for path in (down, down, up, up):
        ran = _psql(db, "-f", str(path))
        assert ran.returncode == 0, ran.stderr
    assert _say(db).returncode == 0

"""Migration 998 on a real database: a firm's lists of questions, what was sent to a client, and each version of the answers (POST-A-207)."""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import uuid
from pathlib import Path

import pytest

MIGRATIONS = Path(__file__).resolve().parents[1] / "migrations"
_ADMIN = os.environ.get("HARNESS_PG")

pytestmark = pytest.mark.skipif(not _ADMIN or shutil.which("psql") is None, reason="needs HARNESS_PG and psql on PATH")

FIRM, OTHER, CLIENT, STRANGER, SENT = (f"99800000-0000-0000-0000-0000000000{x}" for x in ("f1", "f2", "c1", "02", "a1"))
LISTS, ASKED, ANSWERS = "public.questionnaire_lists", "public.client_questionnaires", "public.client_questionnaire_answers"
ONE_QUESTION = json.dumps([{"key": "a", "kind": "words", "words": "A?"}])


def _file(rollback: bool) -> Path:
    return next(p for p in sorted(MIGRATIONS.glob("998_*.sql")) if ("rollback" in p.name) == rollback)


def _psql(dsn: str, sql: str, tuples: bool = False) -> subprocess.CompletedProcess:
    return subprocess.run(["psql", dsn, "-X", "-q", "-v", "ON_ERROR_STOP=1"] + (["-tA"] if tuples else []) + ["-c", sql], capture_output=True, text=True)


def _run(dsn: str, rollback: bool) -> subprocess.CompletedProcess:
    return subprocess.run(["psql", dsn, "-X", "-q", "-v", "ON_ERROR_STOP=1", "-f", str(_file(rollback))], capture_output=True, text=True)


@pytest.fixture()
def db(pg_template):
    admin = _ADMIN.strip()
    name = f"m998_{uuid.uuid4().hex[:12]}"
    admin_dsn = f"{admin} dbname=postgres"
    if _psql(admin_dsn, f'CREATE DATABASE "{name}" TEMPLATE "{pg_template.name}";').returncode != 0:
        pytest.skip("could not create throwaway db")
    dsn = f"{admin} dbname={name}"
    try:
        assert _file(False).name not in pg_template.failed, "migration 998 did not apply, so everything below would pass vacuously"
        seed = _psql(dsn, f"""
            INSERT INTO firms (id, name, email) VALUES ('{FIRM}', 'F998', 'f998@t.in'), ('{OTHER}', 'G998', 'g998@t.in');
            INSERT INTO users (id, firm_id, email, full_name, role) VALUES ('{STRANGER}', '{OTHER}', 's@g998.in', 'Stranger', 'Partner');
            INSERT INTO clients (id, firm_id, client_name, entity_type, pan) VALUES ('{CLIENT}', '{FIRM}', 'C998', 'Private Limited', 'AAACA1234A');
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
    base = {LISTS: {"firm_id": FIRM, "name": "Ours", "questions": ONE_QUESTION},
            ASKED: {"firm_id": FIRM, "client_id": CLIENT, "title": "Your year", "questions": ONE_QUESTION},
            ANSWERS: {"firm_id": FIRM, "client_id": CLIENT, "questionnaire_id": SENT, "version": 1, "answers": '{"a": "x"}'}}[table]
    row = {**base, **over}
    return _psql(dsn, f"INSERT INTO {table} ({', '.join(row)}) VALUES ({', '.join('NULL' if v is None else chr(39) + str(v) + chr(39) for v in row.values())})")


@pytest.mark.parametrize("table, over, says", [
    (LISTS, {"name": " "}, "_name"), (LISTS, {"purpose": "law"}, "_purpose"), (LISTS, {"questions": "[]"}, "_questions"), (LISTS, {"questions": "{}"}, "_questions"),
    (ASKED, {"period": "2026"}, "_period"), (ASKED, {"questions": json.dumps([{"key": f"q{i}"} for i in range(81)])}, "_questions"), (ASKED, {"work_done": "[]"}, "_work_done"),
    (ANSWERS, {"version": 0}, "_version"), (ANSWERS, {"answers": "[]"}, "_answers")])
def test_what_a_row_may_not_be(db, table, over, says):
    if table == ANSWERS:
        assert _put(db, ASKED, id=SENT).returncode == 0
    refused = _put(db, table, **over)
    assert refused.returncode != 0 and says in refused.stderr, refused.stderr
    assert _put(db, table).returncode == 0


def test_two_sendings_at_once_are_two_versions_or_one_refusal_and_a_version_is_never_changed(db):
    assert _put(db, ASKED, id=SENT).returncode == 0 and _put(db, ANSWERS).returncode == 0
    assert "one_a_version" in _put(db, ANSWERS).stderr
    assert _put(db, ANSWERS, version=2).returncode == 0
    assert _one(db, f"SELECT has_table_privilege('service_role', '{ANSWERS}', 'UPDATE')") == "f", "what a client sent could be written over"


def test_each_names_a_client_and_a_member_of_its_own_firm(db):
    assert _put(db, ASKED, id=SENT).returncode == 0
    assert _put(db, LISTS, created_by=STRANGER).returncode != 0
    for who in ("sent_by", "assigned_to", "closed_by"):
        assert _put(db, ASKED, **{who: STRANGER}).returncode != 0, who
    for table in (ASKED, ANSWERS):
        assert _put(db, table, firm_id=OTHER).returncode != 0, table


def test_a_signed_in_session_reaches_none_and_the_server_what_it_uses(db):
    for table in (LISTS, ASKED, ANSWERS):
        for role in ("anon", "authenticated"):
            assert _one(db, f"SELECT bool_or(has_table_privilege('{role}', '{table}', p)) FROM unnest(ARRAY['SELECT','INSERT','UPDATE','DELETE']) p") == "f"
        assert _one(db, f"SELECT bool_and(has_table_privilege('service_role', '{table}', p)) FROM unnest(ARRAY['SELECT','INSERT']) p") == "t"


def test_it_runs_twice_and_its_rollback_keeps_what_a_client_was_asked(db):
    assert _run(db, False).returncode == 0
    assert _put(db, ASKED, id=SENT).returncode == 0
    refused = _run(db, True)
    assert refused.returncode != 0 and "are recorded" in refused.stderr
    _one(db, f"DELETE FROM {ASKED}")
    for rollback in (True, True, False):
        r = _run(db, rollback)
        assert r.returncode == 0, r.stderr

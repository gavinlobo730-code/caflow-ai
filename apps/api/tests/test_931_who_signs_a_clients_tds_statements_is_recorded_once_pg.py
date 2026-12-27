"""Migration 931 (POST-B-132) on real Postgres: one row a client says who signs its TDS statements; nobody signed in reaches it, and it may name only a
client and a member of its own firm."""
from __future__ import annotations

import os
import shutil
import subprocess
import uuid
from pathlib import Path

import pytest

_ADMIN = os.environ.get("HARNESS_PG")
pytestmark = pytest.mark.skipif(not _ADMIN or not shutil.which("psql"), reason="needs HARNESS_PG and psql on PATH")

MIGRATIONS = Path(__file__).resolve().parents[1] / "migrations"
STEM = "931_who_signs_a_clients_tds_statements_is_recorded_once"
FIRM, OTHER_FIRM, CLIENT, THEIRS, ASHA, STRANGER = (f"93100000-0000-0000-0000-0000000000{n}" for n in ("01", "02", "c1", "c2", "a1", "a2"))


def _psql(dsn, *args):
    return subprocess.run(["psql", dsn, "-v", "ON_ERROR_STOP=1", "-X", "-q", "-tA", *args], capture_output=True, text=True)


def _one(dsn, sql) -> str:
    r = _psql(dsn, "-c", sql)
    assert r.returncode == 0, r.stderr
    return r.stdout.strip()


def _refused(dsn, sql) -> str:
    r = _psql(dsn, "-c", sql)
    assert r.returncode != 0, sql
    return r.stderr


@pytest.fixture()
def db(pg_template):
    admin = _ADMIN.strip()
    name = f"c5_m931_{uuid.uuid4().hex[:12]}"
    if _psql(f"{admin} dbname=postgres", "-c", f'CREATE DATABASE "{name}" TEMPLATE "{pg_template.name}";').returncode != 0:
        pytest.skip("could not create throwaway db")
    dsn = f"{admin} dbname={name}"
    try:
        assert f"{STEM}.sql" not in pg_template.failed, "931 did not apply, so everything below would pass vacuously"
        _one(dsn, f"""
            INSERT INTO firms (id, name, email) VALUES ('{FIRM}', 'F', 'f@t.in'), ('{OTHER_FIRM}', 'G', 'g@t.in');
            INSERT INTO clients (id, firm_id, client_name, entity_type) VALUES ('{CLIENT}', '{FIRM}', 'C', 'Private Limited'), ('{THEIRS}', '{OTHER_FIRM}', 'D', 'Private Limited');
            INSERT INTO users (id, firm_id, email, full_name, role) VALUES ('{ASHA}', '{FIRM}', 'a@t.in', 'Asha', 'Executive'), ('{STRANGER}', '{OTHER_FIRM}', 's@t.in', 'S', 'Partner');""")
        yield dsn
    finally:
        _psql(f"{admin} dbname=postgres", "-c", f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE);')


def _row(client=CLIENT, who=ASHA, **k) -> str:
    v = dict(name="Asha Test", designation="Partner", pan="ABCPT1234F", address="4 Lake View", city="Pune", state="Maharashtra", pincode="411004",
             email="asha@example.com", mobile="9876543211", deductor_category="F") | k
    said = ", ".join("NULL" if x is None else f"'{x}'" for x in v.values())
    return (f"INSERT INTO client_tds_signatories (firm_id, client_id, updated_by, {', '.join(v)}) VALUES ('{FIRM}', '{client}', '{who}', {said});")


def test_one_row_a_client_of_its_own_firm(db):
    for column, wrong in (("name", " "), ("designation", "x" * 21), ("pan", "ABCP1234F"), ("pincode", "011004"), ("mobile", "98765"), ("category", "A")):
        said = _refused(db, _row(**{"deductor_category" if column == "category" else column: wrong}))
        assert f"client_tds_signatories_{column}_check" in said
    _refused(db, _row(client=THEIRS))
    _refused(db, _row(who=STRANGER))
    _one(db, _row(deductor_category=None))
    assert "client_tds_signatories_one_a_client" in _refused(db, _row())


def test_nobody_signed_in_reaches_it_and_the_policies_stand_behind(db):
    for role in ("authenticated", "anon"):
        assert _one(db, f"SELECT has_table_privilege('{role}', 'public.client_tds_signatories', 'SELECT, INSERT, UPDATE, DELETE, TRUNCATE');") == "f"
    assert _one(db, "SELECT relrowsecurity FROM pg_class WHERE oid = 'public.client_tds_signatories'::regclass;") == "t"
    assert _one(db, "SELECT count(*) FROM pg_policy WHERE polrelid = 'public.client_tds_signatories'::regclass;") == "6"


def test_it_runs_twice_and_rolls_back(db):
    assert _psql(db, "-f", str(MIGRATIONS / f"{STEM}.sql")).returncode == 0
    r = _psql(db, "-f", str(MIGRATIONS / f"{STEM}_rollback.sql"))
    assert r.returncode == 0, r.stderr
    assert _one(db, "SELECT to_regclass('public.client_tds_signatories') IS NULL;") == "t"

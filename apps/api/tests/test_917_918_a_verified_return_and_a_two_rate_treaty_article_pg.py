"""Migrations 917 and 918 on real Postgres: what a filed return's verification and a two-rate treaty reading may hold, and what the
database refuses (POST-A-908, POST-C-119)."""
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
FIRM = "91700000-0000-0000-0000-000000000001"
CLIENT = "91700000-0000-0000-0000-0000000000c1"
USER = "91700000-0000-0000-0000-0000000000d1"
RETURN = "91700000-0000-0000-0000-0000000000a1"
VENDOR = "91700000-0000-0000-0000-0000000000f1"


def _psql(dsn, sql):
    return subprocess.run(["psql", dsn, "-v", "ON_ERROR_STOP=1", "-X", "-tA", "-c", sql], capture_output=True, text=True)


def _one(dsn, sql) -> str:
    r = _psql(dsn, sql)
    assert r.returncode == 0, r.stderr
    return r.stdout.strip()


@pytest.fixture()
def db(pg_template):
    admin = _ADMIN.strip()
    name = f"c5_m917_{uuid.uuid4().hex[:12]}"
    if _psql(f"{admin} dbname=postgres", f'CREATE DATABASE "{name}" TEMPLATE "{pg_template.name}";').returncode != 0:
        pytest.skip("could not create throwaway db")
    dsn = f"{admin} dbname={name}"
    try:
        _one(dsn, f"""
          INSERT INTO firms (id, name, email) VALUES ('{FIRM}', 'F', 'f@t.in');
          INSERT INTO clients (id, firm_id, client_name, entity_type) VALUES ('{CLIENT}', '{FIRM}', 'C', 'Private Limited');
          INSERT INTO users (id, firm_id, email, full_name, role) VALUES ('{USER}', '{FIRM}', 'p@t.in', 'P', 'Partner');
          INSERT INTO vendors (id, firm_id, client_id, name) VALUES ('{VENDOR}', '{FIRM}', '{CLIENT}', 'Acme Pte');
          INSERT INTO itr_filings (id, firm_id, client_id, financial_year, assessment_year, itr_form, status, created_by,
                                   acknowledgement_number, filing_date)
            VALUES ('{RETURN}', '{FIRM}', '{CLIENT}', '2025-26', '2026-27', 'ITR-6', 'filed', '{USER}', '123456789012345', '2026-07-20');""")
        yield dsn
    finally:
        _psql(f"{admin} dbname=postgres", f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE);')


def verified(how, on) -> str:
    return f"UPDATE itr_filings SET verified_how = {how}, verified_on = {on} WHERE id = '{RETURN}';"


def reading(**o) -> str:
    v = {"firm_id": f"'{FIRM}'", "country_code": "'SG'", "nature": "'dividend'", "rate_bps": 1000, **o}
    return f"INSERT INTO dtaa_treaty_rates ({', '.join(v)}) VALUES ({', '.join(str(x) for x in v.values())});"


TWO = {"rate_condition": "'owns 25%'", "second_rate_bps": 1500, "second_rate_condition": "'otherwise'"}

GOOD = [
    verified("'electronic'", "'2026-07-20'"),
    verified("'itr_v'", "'2026-09-30'"),
    verified("'digital_signature'", "'2026-07-20'"),
    verified("'electronic'", "'2026-07-25'") + verified("NULL", "NULL"),
    reading(), reading(**TWO), reading(rate_bps="NULL", no_article="true"),
    f"UPDATE vendors SET treaty_rate_condition = 'otherwise' WHERE id = '{VENDOR}';",
]


@pytest.mark.parametrize("sql", GOOD, ids=range(len(GOOD)))
def test_what_each_may_hold(db, sql):
    _one(db, sql)


BAD = [
    (verified("'electronic'", "NULL"), "itr_filings_verification_is_whole"),
    (verified("NULL", "'2026-07-25'"), "itr_filings_verification_is_whole"),
    (verified("'by_post'", "'2026-07-25'"), "itr_filings_verification_is_whole"),
    (verified("'electronic'", "'2026-07-19'"), "itr_filings_verification_is_whole"),
    (verified("'digital_signature'", "'2026-07-21'"), "itr_filings_verification_is_whole"),
    (f"UPDATE itr_filings SET status = 'draft', acknowledgement_number = NULL, filing_date = NULL WHERE id = '{RETURN}';"
     + verified("'electronic'", "'2026-07-25'"), "itr_filings_verification_is_whole"),
    (reading(second_rate_bps=1500), "dtaa_treaty_rates_two_rates_are_told_apart"),
    (reading(rate_condition="'owns 25%'"), "dtaa_treaty_rates_two_rates_are_told_apart"),
    (reading(**{**TWO, "second_rate_bps": 1000}), "dtaa_treaty_rates_two_rates_are_told_apart"),
    (reading(**{**TWO, "second_rate_condition": "'  '"}), "dtaa_treaty_rates_two_rates_are_told_apart"),
    (reading(**{**TWO, "second_rate_condition": "'OWNS 25% '"}), "dtaa_treaty_rates_two_rates_are_told_apart"),
    (reading(**{**TWO, "second_rate_bps": 10001}), "dtaa_treaty_rates_two_rates_are_told_apart"),
    (reading(**TWO, no_article="true") .replace("1000,", "NULL,", 1), "dtaa_treaty_rates_two_rates_are_told_apart"),
    (f"UPDATE vendors SET treaty_rate_condition = ' ' WHERE id = '{VENDOR}';", "vendors_treaty_rate_condition_is_words"),
]


@pytest.mark.parametrize("sql,constraint", BAD, ids=range(len(BAD)))
def test_what_each_refuses(db, sql, constraint):
    r = _psql(db, sql)
    assert r.returncode != 0 and constraint in r.stderr, r.stderr or "it was accepted"


def test_a_second_run_changes_nothing_and_each_rollback_puts_the_table_back(db):
    for n in ("917", "918"):
        up = next(p for p in MIGRATIONS.glob(f"{n}_*.sql") if not p.name.endswith("_rollback.sql"))
        down = next(MIGRATIONS.glob(f"{n}_*_rollback.sql"))
        columns = ("SELECT string_agg(table_name || '.' || column_name, ',' ORDER BY table_name, column_name) FROM information_schema.columns "
                   "WHERE table_schema = 'public' AND table_name IN ('itr_filings', 'dtaa_treaty_rates', 'vendors')")
        before = _one(db, columns)
        _one(db, up.read_text(encoding="utf-8"))
        assert _one(db, columns) == before
        _one(db, down.read_text(encoding="utf-8"))
        assert _one(db, columns) != before
        _one(db, up.read_text(encoding="utf-8"))
        assert _one(db, columns) == before

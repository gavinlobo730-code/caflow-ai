"""Migration 971 on real PostgreSQL: a capital good's dated change of use, and what leaves the exempt turnover (POST-B-111).

WHAT IS PROVEN HERE: the row and the register change together or not at all; a stale form, an impossible day and a change out of order are refused in words; the latest change
can be taken back and only that one; the constraints hold the rows a caller writes past the function; and no signed-in session reads, writes or calls any of it.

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
    return f"97100000-0000-0000-0000-0000000000{n}"


FIRM, OTHER, CLIENT, ASSET, MEMBER = _id("f1"), _id("f2"), _id("c1"), _id("a1"), _id("b1")
TABLES = ("fixed_asset_gst_uses", "gst_exempt_turnover_exclusions")
RECORD = "public.record_fixed_asset_gst_use(uuid, uuid, uuid, date, text, text, boolean, text, uuid)"
WITHDRAW = "public.withdraw_fixed_asset_gst_use(uuid, uuid, uuid, uuid)"


def _psql(dsn: str, sql: str, tuples: bool = False) -> subprocess.CompletedProcess:
    return subprocess.run(["psql", dsn, "-X", "-q", "-v", "ON_ERROR_STOP=1", *(["-tA"] if tuples else []), "-c", sql], capture_output=True, text=True)


def _one(dsn: str, sql: str) -> str:
    r = _psql(dsn, sql, tuples=True)
    assert r.returncode == 0, r.stderr
    return r.stdout.strip()


@pytest.fixture()
def db(pg_template):
    admin = _ADMIN.strip()
    name = f"m971_{uuid.uuid4().hex[:12]}"
    admin_dsn = f"{admin} dbname=postgres"
    if _psql(admin_dsn, f'CREATE DATABASE "{name}" TEMPLATE "{pg_template.name}";').returncode != 0:
        pytest.skip("could not create throwaway db")
    dsn = f"{admin} dbname={name}"
    try:
        assert not [f for f in pg_template.failed if f.startswith("971_")], "migration 971 did not apply, so everything below would pass vacuously"
        seed = _psql(dsn, f"""
            INSERT INTO firms (id, name, email) VALUES ('{FIRM}', 'F971', 'f971@t.in'), ('{OTHER}', 'G971', 'g971@t.in');
            INSERT INTO users (id, firm_id, email, full_name, role) VALUES ('{MEMBER}', '{FIRM}', 'm971@t.in', 'M', 'Partner');
            INSERT INTO clients (id, firm_id, client_name, legal_name, entity_type, financial_year_start) VALUES ('{CLIENT}', '{FIRM}', 'C', 'C', 'Private Limited', '2025-04-01');
            INSERT INTO fixed_assets (id, firm_id, client_id, asset_name, asset_code, asset_category, purchase_date, purchase_cost_paise, useful_life_years, depreciation_method)
              VALUES ('{ASSET}', '{FIRM}', '{CLIENT}', 'Lathe', 'A1', 'Plant & Machinery', '2025-04-10', 100000, 15, 'WDV');""")
        assert seed.returncode == 0, seed.stderr
        yield dsn
    finally:
        _psql(admin_dsn, f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE);')


def _record(dsn: str, day: str, was: str, now: str, claimed: str = "NULL", firm: str = FIRM) -> subprocess.CompletedProcess:
    return _psql(dsn, f"SELECT (public.record_fixed_asset_gst_use('{firm}', '{CLIENT}', '{ASSET}', '{day}', '{was}', '{now}', {claimed}, ' because ', '{MEMBER}')).id", tuples=True)


def _use(dsn: str) -> str:
    return _one(dsn, f"SELECT coalesce(rule_43_use, 'none') || '|' || (SELECT count(*) FROM fixed_asset_gst_uses) FROM fixed_assets WHERE id = '{ASSET}'")


def test_the_change_and_the_register_are_written_together_and_the_latest_is_taken_back(db):
    first = _record(db, "2025-06-01", "exclusively_taxable", "common")
    assert first.returncode == 0, first.stderr
    second = _record(db, "2025-07-01", "common", "exclusively_exempt")
    assert second.returncode == 0 and _use(db) == "exclusively_exempt|2"
    assert _one(db, "SELECT note FROM fixed_asset_gst_uses LIMIT 1") == "because"

    def withdraw(change: str) -> subprocess.CompletedProcess:
        return _psql(db, f"SELECT (public.withdraw_fixed_asset_gst_use('{FIRM}', '{CLIENT}', '{ASSET}', '{change}')).id")
    refused = withdraw(first.stdout.strip())
    assert "Only the latest change can be taken back, and that one is dated 01 Jul 2025" in refused.stderr and _use(db) == "exclusively_exempt|2"
    assert withdraw(second.stdout.strip()).returncode == 0 and _use(db) == "common|1"
    assert withdraw(first.stdout.strip()).returncode == 0 and _use(db) == "exclusively_taxable|0"
    assert "has no recorded change of use" in withdraw(first.stdout.strip()).stderr


@pytest.mark.parametrize("day, was, now, claimed, words", [
    ("2025-06-01", "common", "common", "NULL", "already recorded under this one"),
    ("2999-06-01", "common", "exclusively_taxable", "NULL", "has not come yet"),
    ("2025-04-10", "common", "exclusively_taxable", "NULL", "put right by correcting the asset"),
    ("2025-06-01", "exclusively_exempt", "common", "NULL", "fixed_asset_gst_uses_claim"),
    ("2025-06-01", "exclusively_taxable", "common", "TRUE", "fixed_asset_gst_uses_claim")])
def test_what_cannot_be_a_change_is_refused_and_nothing_is_written(db, day, was, now, claimed, words):
    r = _record(db, day, was, now, claimed)
    assert r.returncode != 0 and words in r.stderr and _use(db) == "none|0"


def test_a_stale_form_a_change_out_of_order_and_another_firm_are_refused(db):
    assert _record(db, "2025-06-01", "exclusively_exempt", "common", "TRUE").returncode == 0
    assert "has changed since this was opened" in _record(db, "2025-07-01", "exclusively_exempt", "common", "TRUE").stderr
    assert "latest change is dated 01 Jun 2025" in _record(db, "2025-06-01", "common", "exclusively_taxable").stderr
    assert "Asset not found" in _record(db, "2025-07-01", "common", "exclusively_taxable", firm=OTHER).stderr
    _psql(db, f"UPDATE fixed_assets SET is_disposed = TRUE, disposal_date = '2025-08-01' WHERE id = '{ASSET}'")
    assert "disposed of on 01 Aug 2025" in _record(db, "2025-08-02", "common", "exclusively_taxable").stderr
    assert _record(db, "2025-07-31", "common", "exclusively_taxable").returncode == 0


def test_an_amount_is_kept_once_for_a_kind_and_a_month(db):
    def put(period: str, kind: str, amount: int) -> str:
        return _psql(db, f"INSERT INTO gst_exempt_turnover_exclusions (firm_id, client_id, period, kind, amount_paise) VALUES ('{FIRM}', '{CLIENT}', '{period}', '{kind}', {amount})").stderr
    assert put("072025", "duty_or_tax", 5) == ""
    assert "exclusions_once" in put("072025", "duty_or_tax", 6) and "exclusions_period" in put("132025", "duty_or_tax", 6)
    assert "exclusions_kind" in put("082025", "other", 6) and "exclusions_amount" in put("082025", "duty_or_tax", 0)


def test_no_signed_in_session_reads_writes_or_calls_any_of_it(db):
    for role in ("anon", "authenticated"):
        for table in TABLES:
            assert _one(db, f"SELECT has_table_privilege('{role}', 'public.{table}', 'SELECT, INSERT, UPDATE, DELETE')") == "f"
        for fn in (RECORD, WITHDRAW):
            assert _one(db, f"SELECT has_function_privilege('{role}', '{fn}', 'EXECUTE')") == "f"
    assert _one(db, f"SELECT has_function_privilege('service_role', '{RECORD}', 'EXECUTE')") == "t"

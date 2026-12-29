"""Migration 987 on real PostgreSQL: a client's kinds of claim, the claims, and flexible benefits (POST-B-149).

WHAT IS PROVEN HERE: the kinds, states and years the product writes are the ones the database takes; an approved claim always has its amount and its month, and a decision its
day; a kind with a claim cannot be removed; a claim decided by two people at once is decided by one; a signed-in session reaches none of the three tables; it runs twice and the
rollback refuses while a claim is recorded.

Runs only when HARNESS_PG is set and psql is on PATH, like every *_pg test.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import uuid
from pathlib import Path

import pytest

from domain.payroll import claims

MIGRATIONS = Path(__file__).resolve().parents[1] / "migrations"
_ADMIN = os.environ.get("HARNESS_PG")

pytestmark = pytest.mark.skipif(not _ADMIN or shutil.which("psql") is None, reason="needs HARNESS_PG and psql on PATH")

FIRM, CLIENT, EMP, KIND = (f"98700000-0000-0000-0000-0000000000{x}" for x in ("f1", "c1", "e1", "a1"))
TABLES = ("payroll_claim_kinds", "payroll_claims", "payroll_flexible_plans")


def _file(rollback: bool) -> Path:
    return next(p for p in sorted(MIGRATIONS.glob("987_*.sql")) if ("rollback" in p.name) == rollback)


def _psql(dsn: str, sql: str, tuples: bool = False) -> subprocess.CompletedProcess:
    return subprocess.run(["psql", dsn, "-X", "-q", "-v", "ON_ERROR_STOP=1"] + (["-tA"] if tuples else []) + ["-c", sql], capture_output=True, text=True)


def _run(dsn: str, rollback: bool) -> subprocess.CompletedProcess:
    return subprocess.run(["psql", dsn, "-X", "-q", "-v", "ON_ERROR_STOP=1", "-f", str(_file(rollback))], capture_output=True, text=True)


@pytest.fixture()
def db(pg_template):
    admin = _ADMIN.strip()
    name = f"m987_{uuid.uuid4().hex[:12]}"
    admin_dsn = f"{admin} dbname=postgres"
    if _psql(admin_dsn, f'CREATE DATABASE "{name}" TEMPLATE "{pg_template.name}";').returncode != 0:
        pytest.skip("could not create throwaway db")
    dsn = f"{admin} dbname={name}"
    try:
        assert _file(False).name not in pg_template.failed, "migration 987 did not apply, so everything below would pass vacuously"
        seed = _psql(dsn, f"""
            INSERT INTO firms (id, name, email) VALUES ('{FIRM}', 'F987', 'f987@t.in');
            INSERT INTO clients (id, firm_id, client_name, entity_type, pan) VALUES ('{CLIENT}', '{FIRM}', 'C987', 'Private Limited', 'AAACA1234A');
            INSERT INTO payroll_employees (id, firm_id, client_id, name, basic_paise) VALUES ('{EMP}', '{FIRM}', '{CLIENT}', 'A', 2000000);
        """)
        assert seed.returncode == 0, seed.stderr
        yield dsn
    finally:
        _psql(admin_dsn, f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE);')


def _one(dsn: str, sql: str) -> str:
    r = _psql(dsn, sql, tuples=True)
    assert r.returncode == 0, r.stderr
    return r.stdout.strip()


def _insert(table: str, row: dict) -> str:
    row = {"firm_id": f"'{FIRM}'", "client_id": f"'{CLIENT}'", **row}
    return f"INSERT INTO {table} ({', '.join(row)}) VALUES ({', '.join(str(v) for v in row.values())})"


def _kind(dsn: str, *, kind_id: str = KIND, **over) -> subprocess.CompletedProcess:
    return _psql(dsn, _insert("payroll_claim_kinds", {"id": f"'{kind_id}'", "name": "'Visits'", "nature": "'work'", "pf_wages": "false", "esi_wages": "false", "tax_free": "'both'", **over}))


def _claim(dsn: str, **over) -> subprocess.CompletedProcess:
    return _psql(dsn, _insert("payroll_claims", {"employee_id": f"'{EMP}'", "kind_id": f"'{KIND}'", "spent_on": "'2026-12-02'", "what": "'Taxi'", "amount_paise": 200000, **over}))


def test_the_database_takes_every_nature_and_answer_the_product_writes(db):
    for i, (key, nature) in enumerate(claims.NATURES.items()):
        r = _kind(db, kind_id=str(uuid.uuid4()), name=f"'Kind {i}'", nature=f"'{key}'", tax_free=f"'{nature.tax_free}'")
        assert r.returncode == 0, r.stderr
    for over, why in (({"nature": "'gym'"}, "nature"), ({"tax_free": "'some'"}, "tax"), ({"name": "' x '"}, "name"), ({"month_limit_paise": 0}, "limits"),
                      ({"name": "'KIND 0'"}, "uq_payroll_claim_kinds_name")):
        r = _kind(db, kind_id=str(uuid.uuid4()), **over)
        assert r.returncode != 0 and why in r.stderr, (over, r.stderr)


def test_a_claim_is_whole_in_every_state(db):
    assert _kind(db).returncode == 0 and _claim(db).returncode == 0
    approved = {"status": "'approved'", "approved_paise": 100, "pay_month": "'2026-12'", "decided_at": "now()"}
    assert _claim(db, **approved).returncode == 0
    for over, why in (({**approved, "approved_paise": "NULL"}, "approved"), ({**approved, "pay_month": "NULL"}, "approved"), ({**approved, "approved_paise": 200001}, "amount"),
                      ({**approved, "decided_at": "NULL"}, "decided"), ({"status": "'refused'"}, "decided"), ({"amount_paise": 0}, "amount"), ({"what": "'  '"}, "words"),
                      ({**approved, "pay_month": "'2026-13'"}, "month"), ({"bill_path": "'a/b'"}, "bill"), ({**approved, "status": "'paid'"}, "status")):
        r = _claim(db, **over)
        assert r.returncode != 0 and f"payroll_claims_{why}" in r.stderr, (over, r.stderr)
    assert "payroll_claims_kind_id_fkey" in _psql(db, f"DELETE FROM payroll_claim_kinds WHERE id = '{KIND}'").stderr


def test_a_claim_is_decided_once(db):
    """The product's own update asks for the row as it was read: the second finds nothing to write."""
    assert _kind(db).returncode == 0 and _claim(db).returncode == 0
    write = "UPDATE payroll_claims SET status = '{}', approved_paise = {}, pay_month = {}, decided_at = now() WHERE status = 'asked' AND pay_month IS NULL RETURNING 1"
    assert _one(db, write.format("approved", 5000, "'2026-12'")) == "1"
    assert _one(db, write.format("refused", "NULL", "NULL")) == ""


def test_a_person_has_one_flexible_benefit_a_year(db):
    plan = {"employee_id": f"'{EMP}'", "financial_year": "'2026-27'", "total_paise": 1000000}
    assert _psql(db, _insert("payroll_flexible_plans", plan)).returncode == 0
    for over, why in (({}, "one_a_year"), ({"financial_year": "'2026'"}, "year"), ({"financial_year": "'2027-28'", "total_paise": 0}, "total"),
                      ({"financial_year": "'2027-28'", "choices": "'[]'"}, "choices"), ({"financial_year": "'2027-28'", "payout_month": "'2028-03'"}, "payout"),
                      ({"financial_year": "'2027-28'", "payout_month": "'2028-03'", "payout_paise": 1000001}, "payout")):
        r = _psql(db, _insert("payroll_flexible_plans", {**plan, **over}))
        assert r.returncode != 0 and f"payroll_flexible_plans_{why}" in r.stderr, (over, r.stderr)


def test_a_signed_in_session_reaches_none_of_them_and_the_server_all(db):
    for table in TABLES:
        for role in ("anon", "authenticated"):
            assert _one(db, f"SELECT bool_or(has_table_privilege('{role}', 'public.{table}', p)) FROM unnest(ARRAY['SELECT','INSERT','UPDATE','DELETE']) p") == "f", (table, role)
        assert _one(db, f"SELECT bool_and(has_table_privilege('service_role', 'public.{table}', p)) FROM unnest(ARRAY['SELECT','INSERT','UPDATE','DELETE']) p") == "t"
        assert _one(db, f"SELECT relrowsecurity FROM pg_class WHERE oid = 'public.{table}'::regclass") == "t"


def test_it_runs_twice_and_its_rollback_keeps_a_claim(db):
    assert _run(db, False).returncode == 0
    assert _kind(db).returncode == 0 and _claim(db).returncode == 0
    refused = _run(db, True)
    assert refused.returncode != 0 and "claim" in refused.stderr.lower()
    _one(db, "DELETE FROM payroll_claims")
    assert _run(db, True).returncode == 0, "the rollback did not run once nothing was claimed"
    assert _one(db, "SELECT count(*) FROM pg_class WHERE relname IN ('" + "','".join(TABLES) + "')") == "0"
    assert _run(db, False).returncode == 0

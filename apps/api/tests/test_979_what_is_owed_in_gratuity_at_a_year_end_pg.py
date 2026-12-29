"""Migration 979 on real PostgreSQL: one answer a client a year on the gratuity owed to its staff (POST-B-163).

WHAT IS PROVEN HERE: a figure comes with what the ledger held and an entry that is exactly the difference, an actuary's with who and when, and none with a reason; a
client answers once a year; another firm's name on the client is refused; a signed-in session reaches none of it; every chart gets the two ledgers once, on codes that
are free, and a ledger the firm already keeps is left as it is; the migration runs twice; the rollback refuses once an answer is recorded.

Runs only when HARNESS_PG is set and psql is on PATH, like every *_pg test.
"""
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

FIRM, OTHER = "97900000-0000-0000-0000-0000000000f1", "97900000-0000-0000-0000-0000000000f2"
CLIENT = "97900000-0000-0000-0000-0000000000c1"


def _file(rollback: bool) -> Path:
    return next(p for p in sorted(MIGRATIONS.glob("979_*.sql")) if ("rollback" in p.name) == rollback)


def _psql(dsn: str, sql: str, tuples: bool = False) -> subprocess.CompletedProcess:
    args = ["psql", dsn, "-X", "-q", "-v", "ON_ERROR_STOP=1"] + (["-tA"] if tuples else [])
    return subprocess.run(args + ["-c", sql], capture_output=True, text=True)


def _run(dsn: str, rollback: bool) -> subprocess.CompletedProcess:
    return subprocess.run(["psql", dsn, "-X", "-q", "-v", "ON_ERROR_STOP=1", "-f", str(_file(rollback))], capture_output=True, text=True)


@pytest.fixture()
def db(pg_template):
    admin = _ADMIN.strip()
    name = f"m979_{uuid.uuid4().hex[:12]}"
    admin_dsn = f"{admin} dbname=postgres"
    if _psql(admin_dsn, f'CREATE DATABASE "{name}" TEMPLATE "{pg_template.name}";').returncode != 0:
        pytest.skip("could not create throwaway db")
    dsn = f"{admin} dbname={name}"
    try:
        assert _file(False).name not in pg_template.failed, "migration 979 did not apply, so everything below would pass vacuously"
        seed = _psql(dsn, f"""
            INSERT INTO firms (id, name, email) VALUES ('{FIRM}', 'F979', 'f979@t.in'), ('{OTHER}', 'G979', 'g979@t.in');
            INSERT INTO clients (id, firm_id, client_name, entity_type, pan) VALUES ('{CLIENT}', '{FIRM}', 'C979', 'Private Limited', 'AAACA1234A');
        """)
        assert seed.returncode == 0, seed.stderr
        yield dsn
    finally:
        _psql(admin_dsn, f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE);')


def _one(dsn: str, sql: str) -> str:
    r = _psql(dsn, sql, tuples=True)
    assert r.returncode == 0, r.stderr
    return r.stdout.strip()


def _answer(db, year: str, **values) -> bool:
    row = {"basis": "'formula'", "obligation_paise": "50000000", "fund_paise": "0", "ledger_paise": "20000000", "entry_paise": "30000000", **values}
    firm = row.pop("firm", FIRM)
    return _psql(db, f"INSERT INTO gratuity_provisions (firm_id, client_id, financial_year, {', '.join(row)}) "
                     f"VALUES ('{firm}', '{CLIENT}', '{year}', {', '.join(row.values())})").returncode == 0


NONE = {"basis": "'not_provided'", "obligation_paise": "NULL", "ledger_paise": "NULL", "entry_paise": "NULL"}


def test_a_figure_comes_with_the_entry_that_is_the_difference_and_none_with_a_reason(db):
    assert _answer(db, "2024-25")
    assert _answer(db, "2025-26", fund_paise="60000000", entry_paise="-20000000"), "a fund that holds more than is owed leaves nil to carry, so what was provided comes back"
    assert _answer(db, "2026-27", basis="'actuary'", valued_by="'A Rao, FIAI'", valued_on="'2027-03-31'")
    assert _answer(db, "2027-28", **NONE, reason="'Everybody is covered by an insurer'")
    for wrong in (dict(entry_paise="50000000"), dict(ledger_paise="NULL"), dict(basis="'actuary'"), dict(basis="'actuary'", valued_by="' '", valued_on="'2029-03-31'"),
                  dict(basis="'guess'"), NONE, dict(**NONE, reason="' '"), dict(NONE, entry_paise="0", reason="'x'"), dict(fund_paise="-1", entry_paise="30000001"),
                  dict(firm=OTHER)):
        assert not _answer(db, "2028-29", **wrong), wrong
    assert _answer(db, "2028-29"), "the year itself is one the table takes"


def test_a_client_answers_once_a_year(db):
    assert _answer(db, "2025-26") and not _answer(db, "2025-26") and not _answer(db, "2025-2026")


def test_a_signed_in_session_reaches_none_of_it(db):
    assert _one(db, "SELECT bool_or(has_table_privilege(r, 'public.gratuity_provisions', p)) FROM unnest(ARRAY['authenticated', 'anon']) r, "
                    "unnest(ARRAY['SELECT', 'INSERT', 'UPDATE', 'DELETE']) p") == "f"
    assert _one(db, "SELECT relrowsecurity FROM pg_class WHERE oid = 'public.gratuity_provisions'::regclass") == "t"


def test_every_chart_gets_the_two_ledgers_once_and_keeps_its_own(db):
    accounts = "INSERT INTO chart_of_accounts (firm_id, client_id, account_code, account_name, account_type) VALUES "
    assert _psql(db, f"DELETE FROM chart_of_accounts; {accounts} ('{FIRM}', NULL, '2010', 'PF Payable', 'Liability'), "
                     f"('{OTHER}', NULL, '2014', 'Deposits', 'Liability'), ('{OTHER}', NULL, '5099', 'Gratuity expense (staff)', 'Expense')").returncode == 0
    for _ in range(2):
        assert _run(db, False).returncode == 0
    held = _one(db, "SELECT string_agg(firm_id::text || ' ' || account_code || ' ' || account_name, ',' ORDER BY firm_id, account_code) FROM chart_of_accounts "
                    "WHERE system_account_key IN ('payroll_gratuity_provision', 'payroll_gratuity_expense')")
    assert held == f"{FIRM} 2014 Provision for Gratuity,{FIRM} 5017 Gratuity Expense,{OTHER} 2014-GRAT Provision for Gratuity"


def test_who_had_staff_at_the_year_end_is_the_python_rules_answer(db):
    """`services/gratuity_provision_service._staff_twin` over the same rows. C2 was taken on in June 2026: its year was kept somewhere else."""
    from services import gratuity_provision_service as service
    from tests.e2e_harness import FakeDB
    c2, twin = CLIENT[:-1] + "2", FakeDB()
    assert _psql(db, f"INSERT INTO clients (id, firm_id, client_name, entity_type, pan) VALUES ('{c2}', '{FIRM}', 'D979', 'Private Limited', 'AAACB1234A')").returncode == 0
    people = [("1", "2020-04-01", "active", None), ("2", "2026-04-01", "active", None), ("3", "2020-04-01", "resigned", "2026-03-31"),
              ("4", "2020-04-01", "resigned", "2026-04-05"), ("5", "2020-04-01", "resigned", None), ("6", None, "active", None)]
    for client in (CLIENT, c2):
        for n, joined, status, left in people:
            emp = f"97900000-0000-0000-000{client[-1]}-0000000000e{n}"
            row = {"id": emp, "firm_id": FIRM, "client_id": client, "name": n, "joining_date": joined, "status": status}
            twin.seed("payroll_employees", row)
            when = f"'{joined}'" if joined else "NULL"
            made = _psql(db, f"INSERT INTO payroll_employees (id, firm_id, client_id, name, joining_date, status) VALUES ('{emp}', '{FIRM}', '{client}', '{n}', {when}, '{status}')")
            assert made.returncode == 0, made.stderr
            if left:
                twin.seed("payroll_settlements", {"id": f"s{emp}", "firm_id": FIRM, "client_id": client, "employee_id": emp, "leaving_date": left, "later_payment_on": None})
                made = _psql(db, f"INSERT INTO payroll_settlements (firm_id, client_id, employee_id, fy, leaving_date) VALUES ('{FIRM}', '{client}', '{emp}', '2025-26', '{left}')")
                assert made.returncode == 0, made.stderr
    for client, month in ((CLIENT, "2026-03"), (c2, "2026-06")):
        twin.seed("payroll_runs", {"id": f"r{client}", "firm_id": FIRM, "client_id": client, "month": month})
        assert _psql(db, f"INSERT INTO payroll_runs (firm_id, client_id, month, status) VALUES ('{FIRM}', '{client}', '{month}', 'draft')").returncode == 0, month

    def both(year: str, only=None) -> dict:
        ids = "NULL" if only is None else "ARRAY[" + ", ".join(f"'{c}'" for c in only) + "]::uuid[]"
        said = _one(db, f"SELECT coalesce(json_object_agg(client_id, people), '{{}}') FROM clients_with_staff_at_a_year_end('{FIRM}', '{year}', {ids})")
        assert json.loads(said) == service._staff_twin(twin, FIRM, year, only), year
        return json.loads(said)
    assert both("2025-26") == {CLIENT: 3} and both("2026-27") == {c2: 3}
    assert both("2025-26", [c2]) == {} and both("2024-25") == {}
    twin.seed("year_end_engagements", {"id": "y", "firm_id": FIRM, "client_id": c2, "financial_year": "2025-26"})
    assert _psql(db, f"INSERT INTO year_end_engagements (firm_id, client_id, financial_year, fy_start, fy_end, created_by) VALUES ('{FIRM}', '{c2}', '2025-26', '2025-04-01', '2026-03-31', '{c2}')").returncode == 0
    assert both("2025-26") == {CLIENT: 3, c2: 3}
    assert _one(db, "SELECT bool_or(has_function_privilege(r, 'public.clients_with_staff_at_a_year_end(uuid, text, uuid[])', 'EXECUTE')) "
                    "FROM unnest(ARRAY['authenticated', 'anon']) r") == "f"


def test_the_rollback_keeps_an_answer_somebody_recorded(db):
    assert _answer(db, "2025-26")
    refused = _run(db, True)
    assert refused.returncode != 0 and "cannot be rolled back" in refused.stderr
    assert _psql(db, "DELETE FROM gratuity_provisions").returncode == 0
    done = _run(db, True)
    assert done.returncode == 0, done.stderr
    assert _one(db, "SELECT to_regclass('public.gratuity_provisions') IS NULL") == "t"

"""Migrations 907, 908 and 909 on real PostgreSQL: how often an employer files its professional tax return (POST-A-883), corporate social
responsibility spending as a bank line's blocked credit (POST-A-886), and the tax deducted and the relief kept with the advance-tax register
(POST-A-869).

WHAT IS PROVEN HERE: what each accepts and refuses; that a row written before it stays; that each runs twice; that each rollback refuses while
a row holds what it would lose, and succeeds once it is cleared.

Runs only when HARNESS_PG is set and psql is on PATH, like every *_pg test.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import uuid
from pathlib import Path

import pytest

MIGRATIONS = Path(__file__).resolve().parents[1] / "migrations"
_ADMIN = os.environ.get("HARNESS_PG")

pytestmark = pytest.mark.skipif(not _ADMIN or shutil.which("psql") is None, reason="needs HARNESS_PG and psql on PATH")

FIRM = "90700000-0000-0000-0000-0000000000f1"
CLIENT = "90700000-0000-0000-0000-0000000000c1"


def _file(number: int, rollback: bool = False) -> Path:
    return next(p for p in sorted(MIGRATIONS.glob(f"{number}_*.sql")) if ("rollback" in p.name) == rollback)


def _psql(dsn: str, sql: str) -> subprocess.CompletedProcess:
    return subprocess.run(["psql", dsn, "-X", "-q", "-A", "-t", "-v", "ON_ERROR_STOP=1", "-c", sql], capture_output=True, text=True)


def _ok(dsn: str, sql: str) -> str:
    r = _psql(dsn, sql)
    assert r.returncode == 0, r.stderr
    return r.stdout.strip()


def _run(dsn: str, path: Path) -> subprocess.CompletedProcess:
    return subprocess.run(["psql", dsn, "-X", "-q", "-v", "ON_ERROR_STOP=1", "-f", str(path)], capture_output=True, text=True)


@pytest.fixture()
def db(pg_template):
    admin = _ADMIN.strip()
    name = f"m907_{uuid.uuid4().hex[:12]}"
    admin_dsn = f"{admin} dbname=postgres"
    if _psql(admin_dsn, f'CREATE DATABASE "{name}" TEMPLATE "{pg_template.name}";').returncode != 0:
        pytest.skip("could not create throwaway db")
    dsn = f"{admin} dbname={name}"
    try:
        for n in (907, 908, 909):
            assert _file(n).name not in pg_template.failed, f"migration {n} did not apply, so everything below would pass vacuously"
        _ok(dsn, f"""
            INSERT INTO firms (id, name, email) VALUES ('{FIRM}', 'F907', 'f907@t.in');
            INSERT INTO clients (id, firm_id, client_name, entity_type, pan) VALUES ('{CLIENT}', '{FIRM}', 'C907', 'Proprietorship', 'AAAPA1234A');
        """)
        yield dsn
    finally:
        _psql(admin_dsn, f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE);')


# ── 907 ──────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────

def _registration(db: str, extra: str = "") -> str:
    cols, vals = (", return_frequency, return_frequency_fy", f", {extra}") if extra else ("", "")
    return f"INSERT INTO client_pt_registrations (firm_id, client_id, state{cols}) VALUES ('{FIRM}', '{CLIENT}', 'MH'{vals});"


def test_907_a_registration_says_nothing_or_says_both(db):
    _ok(db, _registration(db))
    _ok(db, "UPDATE client_pt_registrations SET return_frequency = 'annual', return_frequency_fy = '2026-27';")
    _ok(db, "UPDATE client_pt_registrations SET return_frequency = 'monthly';")
    for bad in ("return_frequency_fy = NULL", "return_frequency = NULL", "return_frequency = 'quarterly'", "return_frequency_fy = '2026'"):
        assert _psql(db, f"UPDATE client_pt_registrations SET {bad};").returncode != 0, bad
    _ok(db, "UPDATE client_pt_registrations SET return_frequency = NULL, return_frequency_fy = NULL;")


def test_907_runs_twice_and_its_rollback_refuses_to_lose_an_answer(db):
    _ok(db, _registration(db, "'annual', '2026-27'"))
    assert _run(db, _file(907)).returncode == 0
    r = _run(db, _file(907, rollback=True))
    assert r.returncode != 0 and "how often the employer files" in r.stderr
    _ok(db, "UPDATE client_pt_registrations SET return_frequency = NULL, return_frequency_fy = NULL;")
    assert _run(db, _file(907, rollback=True)).returncode == 0
    assert _ok(db, "SELECT count(*) FROM client_pt_registrations") == "1"
    assert _run(db, _file(907)).returncode == 0


# ── 908 ──────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────

def _line(db: str, clause: str, *, debit: int = 118_00, rate: int = 1800) -> str:
    stmt = str(uuid.uuid4())
    _ok(db, f"INSERT INTO bank_statements (id, firm_id, client_id, bank_name, statement_from, statement_to) VALUES ('{stmt}', '{FIRM}', '{CLIENT}', 'HDFC', '2026-06-01', '2026-06-30');")
    return f"""INSERT INTO bank_transactions (statement_id, firm_id, client_id, transaction_date, description, debit_paise, credit_paise,
                   gst_rate_bps, gst_credit_blocked_clause)
               VALUES ('{stmt}', '{FIRM}', '{CLIENT}', '2026-06-10', 'school', {debit}, {0 if debit else 118_00}, {rate}, '{clause}')
               RETURNING id;"""


def test_908_a_payment_names_csr_and_the_other_conditions_stand(db):
    txn = _ok(db, _line(db, "fa"))
    assert txn
    assert _psql(db, _line(db, "fb")).returncode != 0, "a clause the section does not have"
    assert _psql(db, _line(db, "fa", rate=0)).returncode != 0, "no GST rate, no credit to block"
    assert _psql(db, _line(db, "fa", debit=0)).returncode != 0, "money received claims no credit"


def test_908_runs_twice_and_its_rollback_refuses_while_a_line_names_it(db):
    txn = _ok(db, _line(db, "fa"))
    assert _run(db, _file(908)).returncode == 0
    r = _run(db, _file(908, rollback=True))
    assert r.returncode != 0 and "clause (fa)" in r.stderr
    _ok(db, f"UPDATE bank_transactions SET gst_credit_blocked_clause = 'g' WHERE id = '{txn}';")
    assert _run(db, _file(908, rollback=True)).returncode == 0
    assert _psql(db, f"UPDATE bank_transactions SET gst_credit_blocked_clause = 'fa' WHERE id = '{txn}';").returncode != 0
    assert _run(db, _file(908)).returncode == 0
    _ok(db, f"UPDATE bank_transactions SET gst_credit_blocked_clause = 'fa' WHERE id = '{txn}';")


# ── 909 ──────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────

def _instalment(extra_cols: str = "", extra_vals: str = "") -> str:
    return f"""INSERT INTO advance_tax_payments (firm_id, client_id, financial_year, installment_number, due_date, required_percent,
                   estimated_tax_paise{extra_cols}) VALUES ('{FIRM}', '{CLIENT}', '2026-27', 1, '2026-06-15', 15, 10000000{extra_vals});"""


def test_909_the_register_keeps_both_and_an_older_row_says_not_recorded(db):
    _ok(db, _instalment())
    assert _ok(db, "SELECT coalesce(tds_tcs_paise::text, 'null') || coalesce(relief_paise::text, 'null') FROM advance_tax_payments") == "nullnull"
    _ok(db, "UPDATE advance_tax_payments SET tds_tcs_paise = 2500000, relief_paise = 0;")
    assert _psql(db, "UPDATE advance_tax_payments SET tds_tcs_paise = -1;").returncode != 0
    assert _psql(db, "UPDATE advance_tax_payments SET relief_paise = -1;").returncode != 0


def test_909_runs_twice_and_its_rollback_refuses_to_lose_a_figure(db):
    _ok(db, _instalment(", tds_tcs_paise, relief_paise", ", 2500000, 0"))
    assert _run(db, _file(909)).returncode == 0
    r = _run(db, _file(909, rollback=True))
    assert r.returncode != 0 and "export and clear them first" in r.stderr
    _ok(db, "UPDATE advance_tax_payments SET tds_tcs_paise = NULL, relief_paise = NULL;")
    assert _run(db, _file(909, rollback=True)).returncode == 0
    assert _run(db, _file(909)).returncode == 0

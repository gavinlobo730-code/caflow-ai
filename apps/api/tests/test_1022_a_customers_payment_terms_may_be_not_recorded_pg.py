"""Migration 1022 on a real database: no payment terms is its own answer, and the ageing note then counts from the invoice (POST-A-998).

Runs only when HARNESS_PG is set + psql on PATH; skips in the mock-mode job.
"""
from __future__ import annotations

from pathlib import Path

from tests import test_schedule_iii_ageing_parity_pg as ageing
from tests.test_schedule_iii_ageing_parity_pg import db, pytestmark  # noqa: F401  (the fixture, and when it runs)

MIGRATIONS = Path(__file__).resolve().parents[1] / "migrations"
MIGRATION = MIGRATIONS / "1022_a_customers_payment_terms_may_be_not_recorded.sql"
ROLLBACK = MIGRATIONS / "1022_a_customers_payment_terms_may_be_not_recorded_rollback.sql"
TERMS = f"SELECT coalesce(credit_days::text, 'not recorded') FROM customers WHERE id = '{ageing.CUSTOMER}'"


def _said(db):  # noqa: F811
    return ageing._psql(db, TERMS, tuples=True).stdout.strip()


def test_a_customer_saved_with_no_terms_has_none_and_due_on_receipt_is_not_the_same(db):  # noqa: F811
    assert ageing._psql(db, ageing._seed_sql([], [])).returncode == 0
    assert _said(db) == "not recorded"
    assert ageing._psql(db, f"UPDATE customers SET credit_days = 0 WHERE id = '{ageing.CUSTOMER}'").returncode == 0
    assert _said(db) == "0"


def test_an_invoice_with_no_due_date_ages_from_its_own_date_in_the_statutory_note(db):  # noqa: F811
    """Six months to the day before the reporting date: thirty days nobody agreed would have put it in the younger column."""
    dated = ageing.Inv("R-no-terms", 100_00, "2025-09-15")
    assert ageing._psql(db, ageing._seed_sql([dated], [])).returncode == 0
    note = ageing._sql_schedule(db)
    assert note == ageing._python_schedule([dated], [], ageing.AS_OF, ageing._db_today(db))
    row = next(r for r in note["receivables"]["rows"] if r["total_paise"])
    assert row["amounts"]["m6_y1"] == 100_00, row


def test_it_runs_twice_and_its_rollback_puts_the_old_rule_back(db):  # noqa: F811
    assert ageing._psql(db, ageing._seed_sql([], [])).returncode == 0
    for _again in range(2):
        done = ageing._psql(db, MIGRATION.read_text(encoding="utf-8"))
        assert done.returncode == 0, done.stderr
        assert _said(db) == "not recorded", "a customer with none recorded was given some"
    back = ageing._psql(db, ROLLBACK.read_text(encoding="utf-8"))
    assert back.returncode == 0, back.stderr
    assert _said(db) == "30"

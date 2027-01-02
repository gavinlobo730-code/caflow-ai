"""Migration 1024 on a real database: what selling a capital asset cost is kept on the register of gains and on a block of assets (POST-A-998).

Runs only when HARNESS_PG is set + psql on PATH; skips in the mock-mode job.
"""
from __future__ import annotations

from pathlib import Path

import pytest

from tests import test_a_stock_count_session_exists_pg as base
from tests.test_a_stock_count_session_exists_pg import db, pytestmark  # noqa: F401  (the fixture, and when it runs)

FILE = next(p for p in (Path(__file__).resolve().parents[1] / "migrations").glob("1024_*.sql") if "rollback" not in p.name)
ROWS = {
    "capital_gains": ("(firm_id, client_id, asset_description, asset_type, purchase_date, sale_date, purchase_cost_paise, sale_value_paise{column}) "
                      "SELECT firm_id, id, 'Plot', 'property', '2015-06-01', '2025-06-02', 100, 200{value} FROM clients LIMIT 1"),
    "income_tax_asset_blocks": ("(firm_id, client_id, financial_year, block_key, rate_percent, opening_wdv_paise{column}) "
                                "SELECT firm_id, id, '2025-26', 'P&M 15%', 15, 100{value} FROM clients LIMIT 1"),
}


def _add(db, table: str, value=None):  # noqa: F811
    said = value is not None
    return base._psql(db, f"INSERT INTO {table} " + ROWS[table].format(column=", transfer_expense_paise" if said else "", value=f", {value}" if said else ""))


@pytest.mark.parametrize("table", list(ROWS))
def test_nothing_is_said_until_somebody_does_and_a_nil_is_an_answer(db, table):  # noqa: F811
    assert _add(db, table).returncode == 0
    assert base._rows(db, f"SELECT transfer_expense_paise IS NULL FROM {table}") == ["t"]
    assert base._psql(db, f"UPDATE {table} SET transfer_expense_paise = 0").returncode == 0
    assert base._rows(db, f"SELECT transfer_expense_paise FROM {table}") == ["0"]
    assert f"{table}_transfer_expense_paise_check" in base._psql(db, f"UPDATE {table} SET transfer_expense_paise = -1").stderr


def test_it_runs_again_and_comes_off_again(db):  # noqa: F811
    for table in ROWS:
        assert _add(db, table, 500).returncode == 0
    again = base._psql(db, FILE.read_text(encoding="utf-8"))
    assert again.returncode == 0, again.stderr
    assert [base._rows(db, f"SELECT transfer_expense_paise FROM {t}") for t in ROWS] == [["500"], ["500"]]
    off = base._psql(db, FILE.with_name(FILE.stem + "_rollback.sql").read_text(encoding="utf-8"))
    assert off.returncode == 0, off.stderr
    assert base._rows(db, "SELECT count(*) FROM information_schema.columns WHERE table_schema = 'public' AND column_name = 'transfer_expense_paise'") == ["0"]

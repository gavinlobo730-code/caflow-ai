"""Migration 1021 on a real database: a capital gains entry keeps who sold and the year of each improvement (POST-A-998).

Runs only when HARNESS_PG is set + psql on PATH; skips in the mock-mode job.
"""
from __future__ import annotations

from pathlib import Path

from tests import test_a_stock_count_session_exists_pg as base
from tests.test_a_stock_count_session_exists_pg import db, pytestmark  # noqa: F401  (the fixture, and when it runs)

FILE = next(p for p in (Path(__file__).resolve().parents[1] / "migrations").glob("1021_*.sql") if "rollback" not in p.name)
INSERT = ("INSERT INTO capital_gains (firm_id, client_id, asset_description, asset_type, purchase_date, sale_date, purchase_cost_paise, sale_value_paise{columns}) "
          "SELECT firm_id, id, 'Plot', 'property', '2015-06-01', '2025-06-02', 100, 200{values} FROM clients LIMIT 1")


def _sale(db, **given):  # noqa: F811
    return base._psql(db, INSERT.format(columns="".join(f", {c}" for c in given), values="".join(f", {v}" for v in given.values())))


def test_a_row_says_nothing_until_somebody_does(db):  # noqa: F811
    assert _sale(db).returncode == 0
    assert base._rows(db, "SELECT assessee_type IS NULL AND improvements IS NULL FROM capital_gains") == ["t"]


def test_the_two_facts_are_kept_and_a_word_nobody_defined_is_refused(db):  # noqa: F811
    kept = _sale(db, assessee_type="'resident_individual_huf'", improvements="""'[{"cost_paise": 50, "financial_year": "2018-19"}]'::jsonb""")
    assert kept.returncode == 0, kept.stderr
    assert base._rows(db, "SELECT improvements->0->>'financial_year' FROM capital_gains WHERE assessee_type = 'resident_individual_huf'") == ["2018-19"]
    assert "capital_gains_assessee_type_check" in _sale(db, assessee_type="'unspecified'").stderr
    assert "capital_gains_improvements_check" in _sale(db, improvements="""'{"cost_paise": 50}'::jsonb""").stderr


def test_it_runs_again_and_comes_off_again(db):  # noqa: F811
    assert _sale(db, assessee_type="'other'").returncode == 0
    again = base._psql(db, FILE.read_text(encoding="utf-8"))
    assert again.returncode == 0, again.stderr
    assert base._rows(db, "SELECT assessee_type FROM capital_gains") == ["other"]
    off = base._psql(db, FILE.with_name(FILE.stem + "_rollback.sql").read_text(encoding="utf-8"))
    assert off.returncode == 0, off.stderr
    assert base._rows(db, "SELECT count(*) FROM information_schema.columns WHERE table_name = 'capital_gains' AND column_name IN ('assessee_type', 'improvements')") == ["0"]

"""Migration 1023 on a real database: a fact nobody stated is stored as not recorded, or refused, and never answered by the column (POST-A-998).

Runs only when HARNESS_PG is set + psql on PATH; skips in the mock-mode job.
"""
from __future__ import annotations

from pathlib import Path

from tests import production_types as production
from tests import test_schedule_iii_ageing_parity_pg as ageing
from tests.test_schedule_iii_ageing_parity_pg import db, pytestmark  # noqa: F401  (the fixture, and when it runs)

MIGRATIONS = Path(__file__).resolve().parents[1] / "migrations"
MIGRATION = MIGRATIONS / "1023_a_fact_nobody_stated_is_not_filled_in_by_the_database.sql"
ROLLBACK = MIGRATIONS / "1023_a_fact_nobody_stated_is_not_filled_in_by_the_database_rollback.sql"
TYPE = f"SELECT coalesce(gst_registration_type, 'not recorded') FROM clients WHERE id = '{ageing.CLIENT}'"


def _one(db, sql):  # noqa: F811
    done = ageing._psql(db, sql, tuples=True)
    assert done.returncode == 0, done.stderr
    return done.stdout.strip()


def _with_a_default(db):  # noqa: F811
    wanted = ", ".join(f"('{table}', '{column}')" for table, columns in production._NO_DEFAULT_SINCE_1023.items() for column in columns)
    return _one(db, "SELECT string_agg(table_name || '.' || column_name, ', ') FROM information_schema.columns "
                    f"WHERE table_schema = 'public' AND column_default IS NOT NULL AND (table_name, column_name) IN ({wanted})")


def test_a_client_nobody_was_asked_about_has_no_registration_type(db):  # noqa: F811
    assert ageing._psql(db, ageing._seed_sql([], [])).returncode == 0
    assert _one(db, TYPE) == "not recorded"


def test_no_column_it_names_answers_any_more(db):  # noqa: F811
    assert _with_a_default(db) == ""


def test_it_runs_twice_and_its_rollback_puts_the_old_answers_back(db):  # noqa: F811
    assert ageing._psql(db, ageing._seed_sql([], [])).returncode == 0
    for _again in range(2):
        done = ageing._psql(db, MIGRATION.read_text(encoding="utf-8"))
        assert done.returncode == 0, done.stderr
        assert _one(db, TYPE) == "not recorded", "a client with none recorded was given one"
    back = ageing._psql(db, ROLLBACK.read_text(encoding="utf-8"))
    assert back.returncode == 0, back.stderr
    assert _one(db, TYPE) == "regular"
    assert len(_with_a_default(db).split(", ")) == sum(map(len, production._NO_DEFAULT_SINCE_1023.values()))


def _said(db):  # noqa: F811
    return _one(db, "SELECT string_agg(name || ' ' || coalesce(person_with_disability::text, 'not recorded'), ', ' ORDER BY name) FROM payroll_employees")


def test_an_unticked_disability_was_never_a_no_and_a_no_recorded_since_is_kept(db):  # noqa: F811
    """Migration 883 stored "not recorded" as false. Those are read back as not recorded, once: a second run does not take away an answer given after the first."""
    assert ageing._psql(db, ageing._seed_sql([], [])).returncode == 0
    assert ageing._psql(db, ROLLBACK.read_text(encoding="utf-8")).returncode == 0
    firm = f"(SELECT firm_id FROM clients WHERE id = '{ageing.CLIENT}')"
    add = lambda name, said: _one(db, "INSERT INTO payroll_employees (firm_id, client_id, name, basic_paise, person_with_disability) "
                                      f"VALUES ({firm}, '{ageing.CLIENT}', '{name}', 2300000, {said}) RETURNING 1")
    add("Asha", "true")
    add("Ravi", "false")
    assert ageing._psql(db, MIGRATION.read_text(encoding="utf-8")).returncode == 0
    assert _said(db) == "Asha true, Ravi not recorded"
    add("Zoya", "false")
    assert ageing._psql(db, MIGRATION.read_text(encoding="utf-8")).returncode == 0
    assert _said(db) == "Asha true, Ravi not recorded, Zoya false"
    assert ageing._psql(db, ROLLBACK.read_text(encoding="utf-8")).returncode == 0
    assert _said(db) == "Asha true, Ravi false, Zoya false"

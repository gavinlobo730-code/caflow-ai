"""Migrations 926, 927 and 928 on real Postgres.

926 (POST-B-344): a member's figures count the filings sent back from review and the hours spent on engagements that have an hour budget, and
    every figure migration 802 gave is what it was. An engagement is over its budget on ALL its time; a member's hours on it are the period's.
927 (POST-A-206): a firm's own stages for a kind of obligation hold the shape the API writes, and nobody signed in reaches them.
928 (POST-B-083): a file of a bill upload may wait as a bill that looks entered, or be set aside.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import uuid
from pathlib import Path

import pytest

_ADMIN = os.environ.get("HARNESS_PG")
pytestmark = pytest.mark.skipif(not _ADMIN or not shutil.which("psql"), reason="needs HARNESS_PG and psql on PATH")

MIGRATIONS = Path(__file__).resolve().parents[1] / "migrations"
N926 = "926_a_members_figures_count_work_sent_back_and_hours_against_a_budget"
N927 = "927_a_firm_edits_an_obligations_stages_and_may_have_its_task_made_by_itself"
N928 = "928_an_uploaded_bill_that_looks_like_one_already_entered_waits_for_a_person"
FIRM, CLIENT, OTHER, ASHA, RAVI, SMALL, BIG, NONE = (f"92600000-0000-0000-0000-0000000000{n}" for n in ("01", "c1", "c2", "a1", "a2", "e1", "e2", "e3"))
FROM, TO, TODAY = "2026-10-01", "2026-11-30", "2026-11-15"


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
    name = f"c5_m926_{uuid.uuid4().hex[:12]}"
    if _psql(f"{admin} dbname=postgres", "-c", f'CREATE DATABASE "{name}" TEMPLATE "{pg_template.name}";').returncode != 0:
        pytest.skip("could not create throwaway db")
    dsn = f"{admin} dbname={name}"
    try:
        for stem in (N926, N927, N928):
            assert f"{stem}.sql" not in pg_template.failed, f"{stem} did not apply, so everything below would pass vacuously"
        _one(dsn, f"""
            INSERT INTO firms (id, name, email) VALUES ('{FIRM}', 'F', 'f@t.in');
            INSERT INTO clients (id, firm_id, client_name, entity_type) VALUES ('{CLIENT}', '{FIRM}', 'C', 'Private Limited'), ('{OTHER}', '{FIRM}', 'O', 'Private Limited');
            INSERT INTO users (id, firm_id, email, full_name, role) VALUES ('{ASHA}', '{FIRM}', 'a@t.in', 'Asha', 'Executive'), ('{RAVI}', '{FIRM}', 'r@t.in', 'Ravi', 'Executive');
            INSERT INTO fee_engagements (id, firm_id, client_id, service_type, budget_minutes)
                VALUES ('{SMALL}', '{FIRM}', '{CLIENT}', 'gst', 100), ('{BIG}', '{FIRM}', '{OTHER}', 'gst', 6000), ('{NONE}', '{FIRM}', '{CLIENT}', 'audit', NULL);
            INSERT INTO time_entries (firm_id, user_id, client_id, engagement_id, description, started_at, duration_minutes) VALUES
                ('{FIRM}', '{ASHA}', '{CLIENT}', '{SMALL}', 'in', '2026-10-05 10:00+05:30', 60),
                ('{FIRM}', '{ASHA}', '{OTHER}', '{BIG}', 'in', '2026-10-06 10:00+05:30', 120),
                ('{FIRM}', '{ASHA}', '{CLIENT}', '{NONE}', 'no budget', '2026-10-07 10:00+05:30', 500),
                ('{FIRM}', '{ASHA}', '{CLIENT}', NULL, 'no engagement', '2026-10-08 10:00+05:30', 40),
                ('{FIRM}', '{RAVI}', '{CLIENT}', '{SMALL}', 'before the period', '2026-04-05 10:00+05:30', 41);
            INSERT INTO compliance_records (firm_id, client_id, compliance_type, obligation_type, period_label, period_start, period_end, due_date, status, preparer_id, review_returns) VALUES
                ('{FIRM}', '{CLIENT}', 'GST', 'GSTR1', 'a', '2026-09-01', '2026-09-30', '2026-10-11', 'In Progress', '{ASHA}', 2),
                ('{FIRM}', '{CLIENT}', 'GST', 'GSTR3B', 'b', '2026-09-01', '2026-09-30', '2026-10-20', 'Filed', '{ASHA}', 1),
                ('{FIRM}', '{CLIENT}', 'GST', 'GSTR1', 'c', '2026-10-01', '2026-10-31', '2026-11-11', 'In Progress', '{ASHA}', 0),
                ('{FIRM}', '{CLIENT}', 'GST', 'GSTR1', 'd', '2026-12-01', '2026-12-31', '2027-01-11', 'In Progress', '{ASHA}', 5);""")
        yield dsn
    finally:
        _psql(f"{admin} dbname=postgres", "-c", f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE);')


def _figures(dsn, clients="NULL") -> dict:
    return {r["user_id"]: r for r in json.loads(_one(dsn, f"SELECT public.team_performance('{FIRM}', '{FROM}', '{TO}', '{TODAY}', {clients})"))}


def test_hours_on_budgets_are_the_periods_and_over_is_measured_on_all_the_engagements_time(db):
    asha, ravi = (_figures(db)[u] for u in (ASHA, RAVI))
    # 60 of Asha's minutes are on an engagement of 100; Ravi's 41 in April take its whole time to 101, so it is over.
    assert (asha["minutes_logged"], asha["minutes_on_budgets"], asha["budgets_worked"], asha["budgets_over"]) == (720, 180, 2, 1)
    assert (ravi["minutes_on_budgets"], ravi["budgets_worked"], ravi["budgets_over"]) == (0, 0, 0), "his time on it is outside the period"
    _one(db, f"UPDATE fee_engagements SET budget_minutes = 101 WHERE id = '{SMALL}';")
    assert _figures(db)[ASHA]["budgets_over"] == 0, "exactly the budget is not over it"


def test_filings_sent_back_are_counted_for_the_obligations_due_in_the_period(db):
    asha = _figures(db)[ASHA]
    assert (asha["filings_due"], asha["filings_sent_back"], asha["times_sent_back"]) == (3, 2, 3)
    assert "compliance_records_review_returns_check" in _refused(db, "UPDATE compliance_records SET review_returns = -1;")


def test_the_new_figures_are_narrowed_to_the_callers_clients(db):
    only = _figures(db, f"ARRAY['{OTHER}']::uuid[]")[ASHA]
    assert (only["minutes_on_budgets"], only["budgets_worked"], only["budgets_over"], only["filings_sent_back"]) == (120, 1, 0, 0)


def test_every_figure_802_gave_is_still_given_the_same_way():
    """The restatement carries every line of 802's body, in order: only additions."""
    bodies = [re.search(r"AS \$\$(.*?)\$\$;", (MIGRATIONS / f"{n}.sql").read_text(encoding="utf-8"), re.S).group(1)
              for n in ("802_each_team_members_work_is_counted_in_the_database", N926)]
    keys = [re.findall(r"'([a-z_]+)', (?:COALESCE|m\.|CASE)", b) for b in bodies]
    assert [k for k in keys[1] if k in keys[0]] == keys[0] and set(keys[1]) - set(keys[0]) == {
        "filings_sent_back", "times_sent_back", "minutes_on_budgets", "budgets_worked", "budgets_over"}
    ctes = [dict(re.findall(r"\n  (\w+) AS \(\n(.*?)\n  \)", b, re.S)) for b in bodies]
    assert {n for n in ctes[0] if ctes[0][n] != ctes[1][n]} == {"c", "filings_by"} and set(ctes[1]) - set(ctes[0]) == {"budgets", "budgeted"}


def test_a_firms_stages_hold_their_shape_and_nobody_signed_in_reaches_them(db):
    def add(kind="GSTR3B", stages="'[\"Collect\", \"Prepare\"]'", days="7", who="NULL"):
        return f"INSERT INTO obligation_stage_lists (firm_id, obligation_type, stages, make_task_days_before, updated_by) VALUES ('{FIRM}', '{kind}', {stages}, {days}, {who});"
    _one(db, add())
    assert "obligation_stage_lists_one_a_kind" in _refused(db, add())
    assert "obligation_stage_lists_stages_check" in _refused(db, add("A", "'[]'"))
    assert "obligation_stage_lists_stages_check" in _refused(db, add("A", "'{}'"))
    assert "obligation_stage_lists_days_check" in _refused(db, add("A", days="0"))
    assert "obligation_stage_lists_says_something" in _refused(db, add("A", "NULL", "NULL"))
    assert "obligation_stage_lists_kind_check" in _refused(db, add("gstr 3b"))
    _one(db, add("GENERAL", "NULL", "3"))
    for role in ("authenticated", "anon"):
        assert _one(db, f"SELECT has_table_privilege('{role}', 'public.obligation_stage_lists', 'SELECT, INSERT, UPDATE, DELETE');") == "f"
    assert _one(db, "SELECT relrowsecurity FROM pg_class WHERE oid = 'public.obligation_stage_lists'::regclass;") == "t"


def test_an_uploaded_bill_may_wait_as_one_that_looks_entered_or_be_set_aside(db):
    for state in ("looks_entered", "set_aside", "waiting"):
        _one(db, f"INSERT INTO bill_upload_items (firm_id, client_id, batch_id, file_name, status) VALUES ('{FIRM}', '{CLIENT}', gen_random_uuid(), 'a.pdf', '{state}');")
    assert "bill_upload_items_status_check" in _refused(
        db, f"INSERT INTO bill_upload_items (firm_id, client_id, batch_id, file_name, status) VALUES ('{FIRM}', '{CLIENT}', gen_random_uuid(), 'a.pdf', 'duplicate');")
    assert _one(db, "SELECT count(*) FROM bill_upload_items WHERE resumed_at IS NOT NULL;") == "0"
    assert "WHERE (status = ANY" in _one(db, "SELECT indexdef FROM pg_indexes WHERE indexname = 'idx_bill_upload_items_unread';")


def test_each_runs_twice_and_rolls_back(db):
    for stem in (N926, N927, N928):
        assert _psql(db, "-f", str(MIGRATIONS / f"{stem}.sql")).returncode == 0
    _one(db, f"INSERT INTO bill_upload_items (firm_id, client_id, batch_id, file_name, status) VALUES ('{FIRM}', '{CLIENT}', gen_random_uuid(), 'a.pdf', 'set_aside');")
    for stem in (N928, N927, N926):
        r = _psql(db, "-f", str(MIGRATIONS / f"{stem}_rollback.sql"))
        assert r.returncode == 0, r.stderr
    assert _one(db, "SELECT status FROM bill_upload_items;") == "failed"
    assert _one(db, "SELECT count(*) FROM information_schema.columns WHERE table_name = 'bill_upload_items' AND column_name = 'resumed_at';") == "0"
    assert _one(db, "SELECT to_regclass('public.obligation_stage_lists') IS NULL;") == "t"
    assert "minutes_on_budgets" not in _figures(db)[ASHA] and _figures(db)[ASHA]["minutes_logged"] == 720

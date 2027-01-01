"""Migration 1019: associates, jointly controlled companies, steps in a holding and a group's cash, in the database (POST-A-982).

THE RULES UNDER TEST
    * an associate and a jointly controlled company are members, and may be left out with a reason; a branch still may not, and is still whole;
    * steps are a list, of a subsidiary or an associate whose books are in rupees, and nobody else;
    * only a subsidiary has outside owners who bear its losses;
    * a price is stated with its part in cash, which is not more than it; cash between two companies is a kind of adjustment;
    * a row of before is as it was; the migration runs twice; its rollback is refused while anything it brought is used, and takes it all back when nothing is.
"""
from __future__ import annotations

import json
import os
import shutil
from pathlib import Path

import pytest

from tests.test_1015_a_parent_and_its_subsidiaries_are_added_up_as_one_enterprise_pg import (  # noqa: F401 (the fixture is used by name)
    FIRM, PARENT, _file, _id, _member, _psql, _val, _with_a_year_and_an_adjustment, dsn,
)

MIGRATIONS = Path(__file__).resolve().parents[1] / "migrations"
_STEM = "1019_a_group_has_its_associates_its_joint_ventures_and_its_cash_flows"
MIGRATION, ROLLBACK = MIGRATIONS / f"{_STEM}.sql", MIGRATIONS / f"{_STEM}_rollback.sql"
pytestmark = pytest.mark.skipif(not os.environ.get("HARNESS_PG") or shutil.which("psql") is None, reason="requires HARNESS_PG + psql")

STEP = json.dumps([{"changed_on": "2025-10-01", "bps": 500, "equity": None, "profit_before": None}])
ABROAD = {"member_client_id": None, "currency": "USD", "operation": "non_integral", "rate_at_control": "80"}


@pytest.mark.parametrize("over", [
    {"kind": "associate", "holding_bps": 3000}, {"kind": "joint_venture", "holding_bps": 5000}, {"kind": "associate", "holding_bps": 3000, "holding_changes": STEP}, {"holding_changes": STEP},
    {"kind": "associate", "holding_bps": 3000, "left_out": "temporary", "left_out_reason": "To be sold"}, {"kind": "joint_venture", "holding_bps": 5000, **ABROAD}], ids=str)
def test_each_new_kind_of_member_and_its_steps_are_kept(dsn, over):  # noqa: F811
    _id(_member(dsn, **over))
    assert _val(dsn, "SELECT kind, jsonb_array_length(holding_changes) FROM consolidation_members") == f"{over.get('kind', 'subsidiary')}|{1 if 'holding_changes' in over else 0}"


@pytest.mark.parametrize("over", [
    {"kind": "joint_venture", "holding_bps": 5000, "holding_changes": STEP}, {"kind": "branch", "holding_bps": 10000, "holding_changes": STEP}, {**ABROAD, "holding_changes": STEP},
    {"holding_changes": "{}"}, {"kind": "associate", "holding_bps": 3000, "minority_bears_losses": "t"}, {"kind": "branch", "holding_bps": 9999}, {"kind": "partner"},
    {"kind": "branch", "holding_bps": 10000, "left_out": "temporary", "left_out_reason": "To be sold"}, {"kind": "associate", "holding_bps": 3000, "left_out": "temporary"}], ids=str)
def test_what_cannot_be_so_is_refused(dsn, over):  # noqa: F811
    r = _member(dsn, **over)
    assert r.returncode != 0 and "violates check constraint" in r.stderr, r.stderr


def test_a_price_is_whole_and_in_cash_and_the_cash_is_an_object(dsn):  # noqa: F811
    _with_a_year_and_an_adjustment(dsn)
    assert _val(dsn, "SELECT coalesce(cash_flow::text, 'none'), coalesce(consideration_paise::text, 'none') FROM consolidation_member_years") == "none|none", "a year of before says nothing of cash"
    for change in ("consideration_paise = 1", "consideration_cash_paise = 1", "consideration_paise = 1, consideration_cash_paise = 2", "consideration_paise = 1, consideration_cash_paise = -1", "cash_flow = '[]'"):
        assert _psql(dsn, f"UPDATE consolidation_member_years SET {change}").returncode != 0, change
    _val(dsn, "UPDATE consolidation_member_years SET consideration_paise = 5, consideration_cash_paise = 0, cash_flow = '{\"operating\": 1}'")


def test_cash_between_two_companies_is_an_adjustment(dsn):  # noqa: F811
    _with_a_year_and_an_adjustment(dsn)
    _val(dsn, "UPDATE consolidation_adjustments SET kind = 'cash'")
    assert _psql(dsn, "UPDATE consolidation_adjustments SET kind = 'money'").returncode != 0


@pytest.mark.parametrize("use", ["UPDATE consolidation_members SET kind = 'associate'", f"UPDATE consolidation_members SET holding_changes = '{STEP}'",
                                 "UPDATE consolidation_member_years SET cash_flow = '{}'", "UPDATE consolidation_member_years SET consideration_paise = 0, consideration_cash_paise = 0",
                                 "UPDATE consolidation_adjustments SET kind = 'cash'"])
def test_the_rollback_is_refused_while_anything_of_it_is_used(dsn, use):  # noqa: F811
    _with_a_year_and_an_adjustment(dsn)
    _val(dsn, use)
    r = _file(dsn, ROLLBACK)
    assert r.returncode != 0 and "migration 1015 has no place for it" in r.stderr
    assert _val(dsn, "SELECT count(*) FROM information_schema.columns WHERE table_schema = 'public' AND column_name IN ('holding_changes', 'consideration_paise')") == "2"


def test_the_migration_runs_twice_and_its_rollback_leaves_1015s_rules(dsn):  # noqa: F811
    _with_a_year_and_an_adjustment(dsn)
    assert _file(dsn, MIGRATION).returncode == 0
    for again in (False, True):
        if again:                                                          # a second rollback has no column to ask about, so the migration is put back first
            assert _file(dsn, MIGRATION).returncode == 0
        r = _file(dsn, ROLLBACK)
        assert r.returncode == 0, r.stderr
    assert _member(dsn, name="Pune", kind="associate", holding_bps=3000, member_client_id=None).returncode != 0
    assert _val(dsn, "SELECT kind, holding_bps, firm_id, client_id FROM consolidation_members") == f"subsidiary|8000|{FIRM}|{PARENT}"
    assert _file(dsn, MIGRATION).returncode == 0

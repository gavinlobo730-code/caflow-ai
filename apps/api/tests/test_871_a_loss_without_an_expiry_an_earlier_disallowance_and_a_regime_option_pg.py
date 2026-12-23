"""Migration 871 on real PostgreSQL (POST-A-074, POST-B-124, POST-B-130).

WHAT IS PROVEN HERE
    * a loss carries a last year unless it is one of the two the Act carries forward with no limit of time, and those two carry none;
    * the types the CHECK takes are the engine's own list, no more and no fewer;
    * only a carried-over bill can state an earlier disallowance, of nothing up to what is owed on it;
    * a client has one regime row a year, of three kinds, of its own firm, and no signed-in session reads or writes it;
    * the rollback refuses while a loss of either new type stands, and otherwise goes both ways twice.

Runs only when HARNESS_PG is set and psql is on PATH, like every *_pg test.
"""
from __future__ import annotations

import re

import pytest

from domain.income_tax.loss_carry_forward import never_expires
from domain.income_tax.loss_set_off import KNOWN_LOSS_TYPES
from domain.income_tax.regime_election import ACTION_WORDS
from tests.test_591_an_assets_place_and_keeper_have_a_dated_history_pg import (  # noqa: F401  (dsn is the fixture)
    API_ROOT, CLIENT_A, CLIENT_B, FIRM, FOREIGN, PEOPLE, _ok, _psql, _refused_as, _run, _val, dsn, pytestmark)

MIGRATION = next(p for p in API_ROOT.glob("migrations/871_*.sql") if "rollback" not in p.name)
ROLLBACK = next(API_ROOT.glob("migrations/871_*_rollback.sql"))
T = "public.regime_elections"
VENDOR = "92000000-0000-0000-0000-000000008711"


def _loss(dsn, kind, expiry):  # noqa: F811
    held = "NULL" if expiry is None else f"'{expiry}'"
    return _psql(dsn, "INSERT INTO brought_forward_losses (firm_id, client_id, assessment_year, loss_type, original_amount_paise, remaining_amount_paise, "
                      f"expiry_assessment_year, created_by) VALUES ('{FIRM}', '{CLIENT_A}', '2024-25', '{kind}', 100, 100, {held}, '{PEOPLE['partner'][0]}');")


@pytest.mark.parametrize("kind", sorted(KNOWN_LOSS_TYPES))
def test_a_loss_has_a_last_year_unless_the_act_gives_it_none(dsn, kind):  # noqa: F811
    with_year, without = _loss(dsn, kind, "2032-33"), _loss(dsn, kind, None)
    right, wrong = (without, with_year) if never_expires(kind) else (with_year, without)
    assert right.returncode == 0, right.stderr
    assert wrong.returncode != 0 and "a_last_year_unless_there_is_none" in wrong.stderr


def test_the_types_are_the_engines_own(dsn):  # noqa: F811
    held = _val(dsn, "SELECT pg_get_constraintdef(oid) FROM pg_constraint WHERE conname = 'brought_forward_losses_loss_type_check'")
    assert set(re.findall(r"'(\w+)'", held)) == set(KNOWN_LOSS_TYPES)


def _bill(dsn, no, opening, disallowed):  # noqa: F811
    return _psql(dsn, "SET session_replication_role = replica; INSERT INTO purchase_bills (firm_id, client_id, vendor_id, bill_no, bill_date, total_paise, "
                      f"is_opening, disallowed_43b_h_paise) VALUES ('{FIRM}', '{CLIENT_A}', '{VENDOR}', '{no}', '2025-01-10', 1000, {opening}, {disallowed});")


def test_only_a_carried_over_bill_states_an_earlier_disallowance_and_never_more_than_is_owed(dsn):  # noqa: F811
    for no, amount in (("a", "NULL"), ("b", "0"), ("c", "1000")):
        assert (r := _bill(dsn, no, "true", amount)).returncode == 0, r.stderr
    assert _bill(dsn, "d", "false", "NULL").returncode == 0
    for no, opening, amount in (("e", "true", "1001"), ("f", "true", "-1"), ("g", "false", "0"), ("h", "false", "5")):
        r = _bill(dsn, no, opening, amount)
        assert r.returncode != 0 and "an_earlier_43b_h_disallowance_is_whole" in r.stderr, no


def _option(dsn, fy="2024-25", action="opted_out", client=CLIENT_A, by="partner", ack="'123'"):  # noqa: F811
    return _psql(dsn, f"INSERT INTO {T} (firm_id, client_id, financial_year, action, form_10iea_filed_on, form_10iea_acknowledgement, created_by) "
                      f"VALUES ('{FIRM}', '{client}', '{fy}', '{action}', '2025-07-01', {ack}, '{PEOPLE[by][0]}');")


def test_a_client_has_one_row_a_year_of_a_known_kind_and_of_its_own_firm(dsn):  # noqa: F811
    for i, action in enumerate(ACTION_WORDS):
        assert (r := _option(dsn, f"202{3 + i}-2{4 + i}", action)).returncode == 0, r.stderr
    assert _option(dsn, "2023-24", client=CLIENT_B).returncode == 0
    for kw, words in (({"fy": "2023-24"}, "regime_elections_one_a_year"), ({"fy": "2026"}, "year_is_a_label"), ({"fy": "2026-27", "action": "stayed"}, "action_is_known"),
                      ({"fy": "2026-27", "ack": "''"}, "acknowledgement_is_short"), ({"fy": "2026-27", "client": FOREIGN}, "another"),
                      ({"fy": "2026-27", "by": "other_firm"}, "another firm")):
        r = _option(dsn, **kw)
        assert r.returncode != 0 and words in r.stderr, (kw, r.stderr)


def test_no_signed_in_session_reaches_the_record(dsn):  # noqa: F811
    _option(dsn)
    for who in ("partner", "manager_a", "manager_none", "other_firm", "stranger"):
        assert _refused_as(dsn, who, f"SELECT action FROM {T};") and _refused_as(dsn, who, f"DELETE FROM {T};"), who
    assert _val(dsn, f"SELECT string_agg(replace(polname, 'regime_elections_', ''), ' ' ORDER BY polname) FROM pg_policy "
                     f"WHERE polrelid = '{T}'::regclass AND NOT polpermissive") == "assignment_scope internal_partner_only ro_delete ro_insert ro_update"


def test_the_migration_goes_both_ways_and_the_rollback_will_not_lose_a_loss(dsn):  # noqa: F811
    _run(dsn, MIGRATION)
    assert _loss(dsn, "unabsorbed_depreciation", None).returncode == 0
    refused = _psql(dsn, ROLLBACK.read_text(encoding="utf-8"))
    assert refused.returncode != 0 and "Remove those rows first" in refused.stderr
    assert _val(dsn, f"SELECT to_regclass('{T}') IS NOT NULL") == "t", "a refused rollback changes nothing"
    _ok(dsn, "DELETE FROM brought_forward_losses")
    for _ in range(2):
        _run(dsn, ROLLBACK)
        assert _val(dsn, f"SELECT to_regclass('{T}') IS NULL") == "t"
        assert _loss(dsn, "business", None).returncode != 0
    _run(dsn, MIGRATION)
    assert _loss(dsn, "specified_business", None).returncode == 0

"""POST-B-111: a capital good that changes use, and what comes out of the exempt turnover (CGST Rule 43(1)(c), (d) and (g); Rule 42(1)(i)).

The database half (one row and the register together, the refusals, the taking back) is `test_971_..._pg.py`.
"""
from __future__ import annotations

from datetime import date

import pytest
from fastapi import HTTPException

from domain.gst import exempt_turnover as et
from domain.gst import rule_43
from domain.gst.rule_43 import USE_COMMON, USE_EXCLUSIVELY_EXEMPT, USE_EXCLUSIVELY_TAXABLE, CapitalGood, Turnover, UseChange, compute
from services import fixed_asset_gst_uses, gst_exempt_turnover_service, gst_rule_43_service

HALF = Turnover(exempt_paise=50_00_000, total_paise=1_00_00_000)
BOUGHT = date(2025, 4, 10)


def _good(*changes, use=None, eligible=True, cgst=60_000, **kw):
    return CapitalGood("lathe", "Lathe", BOUGHT, cgst_paise=cgst, sgst_paise=cgst, itc_eligible=eligible, use=use or (changes[-1].to_use if changes else None), changes=changes, **kw)


def _month(good, year, month, turnover=HALF):
    return compute([good], period=f"{month:02d}{year}", period_start=date(year, month, 1), turnover=turnover)


EXEMPT_TO_COMMON = UseChange(date(2025, 11, 20), USE_EXCLUSIVELY_EXEMPT, USE_COMMON, credit_claimed=True)


# ── from exempt use to common use ─────────────────────────────────────────────

def test_the_period_of_the_change_claims_the_credit_and_gives_back_five_points_a_quarter():
    """Bought 10 April, common from 20 November: two quarters and part of a third, so 15% of 600.00 a head goes back, and the asset is common for the whole of November."""
    r = _month(_good(EXEMPT_TO_COMMON, eligible=False), 2025, 11)
    assert r.tie_paise == {"igst": 0, "cgst": 9_000, "sgst": 9_000} and r.came_in[0].quarters == 3 and r.came_in[0].credit_paise["cgst"] == 60_000
    assert r.te_paise["cgst"] == 500, "600.00 over sixty, half of it exempt"
    d = r.to_dict()
    assert d["tie_total_paise"] == 18_000 and d["to_give_back_paise"] == {"igst": 0, "cgst": 9_500, "sgst": 9_500}
    assert d["came_into_common_use"][0]["changed_on"] == "2025-11-20" and r.gaps == ()


def test_before_the_change_it_had_no_credit_and_after_it_the_sixtieths_run():
    good = _good(EXEMPT_TO_COMMON, eligible=False)
    before, after = _month(good, 2025, 10), _month(good, 2025, 12)
    assert before.te_paise["cgst"] == 0 and "43(1)(a)" in before.lines[0].reason and before.came_in == ()
    assert after.te_paise["cgst"] == 500 and after.came_in == () and after.lines[0].period_index == 9, "the life runs from the invoice"
    assert _month(good, 2030, 3).te_paise["cgst"] == 500 and _month(good, 2030, 4).te_paise["cgst"] == 0


@pytest.mark.parametrize("changed_on, quarters", [
    (date(2025, 4, 11), 1), (date(2025, 7, 10), 1), (date(2025, 7, 11), 2), (date(2026, 4, 10), 4), (date(2030, 4, 9), 20), (date(2031, 1, 1), 20)])
def test_quarters_run_from_the_invoice_and_stop_at_the_whole_credit(changed_on, quarters):
    count, tie = rule_43.tie_of({"igst": 0, "cgst": 60_000, "sgst": 0}, BOUGHT, changed_on)
    assert count == quarters and tie["cgst"] == 3_000 * quarters


def test_tie_is_rounded_up_because_it_is_added_to_tax():
    assert rule_43.tie_of({"igst": 101, "cgst": 0, "sgst": 0}, BOUGHT, date(2025, 5, 1))[1]["igst"] == 6


def test_tie_stands_though_the_period_has_no_turnover():
    r = _month(_good(EXEMPT_TO_COMMON, eligible=False), 2025, 11, turnover=None)
    assert r.refused and r.tie_paise["cgst"] == 9_000


def test_a_credit_not_claimed_on_the_change_is_not_apportioned():
    r = _month(_good(UseChange(date(2025, 11, 20), USE_EXCLUSIVELY_EXEMPT, USE_COMMON, credit_claimed=False), eligible=False), 2025, 11)
    assert r.came_in == () and r.te_paise["cgst"] == 0 and "not claimed" in r.lines[0].reason and r.gaps == ()


def test_a_credit_already_taken_when_it_was_bought_is_settled_first():
    r = _month(_good(EXEMPT_TO_COMMON, eligible=True), 2025, 11)
    assert r.came_in == () and "Settle that credit first" in r.gaps[0] and r.te_paise["cgst"] == 500


def test_a_claim_after_section_16_4_closed_is_said_and_not_refused():
    late = UseChange(date(2027, 1, 5), USE_EXCLUSIVELY_EXEMPT, USE_COMMON, credit_claimed=True)
    r = _month(_good(late, eligible=False), 2027, 1)
    assert r.came_in[0].quarters == 7 and any("section 16(4) closed the credit on its invoice by 30 Nov 2026" in c for c in r.caveats)


# ── from taxable use to common use, and out of common use ─────────────────────

def test_an_asset_used_only_for_taxable_supplies_joins_the_common_credit_whole():
    good = _good(UseChange(date(2026, 1, 15), USE_EXCLUSIVELY_TAXABLE, USE_COMMON))
    assert _month(good, 2025, 12).te_paise["cgst"] == 0
    r = _month(good, 2026, 1)
    assert r.te_paise["cgst"] == 500 and r.tie_paise["cgst"] == 0 and r.gaps == ()


@pytest.mark.parametrize("to", [USE_EXCLUSIVELY_EXEMPT, USE_EXCLUSIVELY_TAXABLE])
def test_an_asset_that_leaves_common_use_is_common_for_that_month_and_the_rule_is_said_to_be_silent(to):
    good = _good(UseChange(date(2026, 1, 15), USE_COMMON, to))
    r = _month(good, 2026, 1)
    assert r.te_paise["cgst"] == 500 and "gives no computation for that change" in r.gaps[0]
    after = _month(good, 2026, 2)
    assert after.te_paise["cgst"] == 0 and after.gaps == (), "said once, in the period it happened"


def test_two_changes_in_one_month_are_both_read():
    good = _good(EXEMPT_TO_COMMON, UseChange(date(2025, 11, 28), USE_COMMON, USE_EXCLUSIVELY_TAXABLE), eligible=False)
    r = _month(good, 2025, 11)
    assert r.tie_paise["cgst"] == 9_000 and r.te_paise["cgst"] == 500 and "gives no computation" in r.gaps[0]


def test_a_second_spell_of_exempt_use_is_not_given_a_figure():
    good = _good(UseChange(date(2025, 6, 1), USE_COMMON, USE_EXCLUSIVELY_EXEMPT), UseChange(date(2025, 11, 20), USE_EXCLUSIVELY_EXEMPT, USE_COMMON, credit_claimed=False))
    r = _month(good, 2025, 11)
    assert r.came_in == () and "after another use before that" in r.gaps[0] and r.te_paise["cgst"] == 500


def test_an_asset_sold_is_still_counted_and_said():
    r = _month(_good(use=USE_COMMON, disposed_on=date(2025, 9, 30)), 2025, 10)
    assert r.te_paise["cgst"] == 500 and any("does not say whether its sixtieths stop" in c for c in r.caveats)
    assert not _month(_good(use=USE_COMMON, disposed_on=date(2025, 9, 30)), 2025, 9).caveats


# ── the history, read ─────────────────────────────────────────────────────────


def test_a_part_split_out_of_an_asset_keeps_the_changes_made_before_the_split(monkeypatch):
    rows = [{"id": "1", "asset_id": "whole", "changed_on": "2025-06-01", "from_use": USE_EXCLUSIVELY_TAXABLE, "to_use": USE_COMMON, "credit_claimed": None, "created_at": "2025-06-02T00:00:00+00:00"},
            {"id": "2", "asset_id": "whole", "changed_on": "2025-12-01", "from_use": USE_COMMON, "to_use": USE_EXCLUSIVELY_TAXABLE, "credit_claimed": None, "created_at": "2025-12-02T00:00:00+00:00"},
            {"id": "3", "asset_id": "part", "changed_on": "2026-01-01", "from_use": USE_COMMON, "to_use": USE_EXCLUSIVELY_EXEMPT, "credit_claimed": None, "created_at": "2026-01-02T00:00:00+00:00"}]
    monkeypatch.setattr(fixed_asset_gst_uses, "fetch_all", lambda _q, **_k: rows)
    got = fixed_asset_gst_uses.of_client(None, "F", "C", [{"id": "whole"}, {"id": "bought"}, {
        "id": "part", "carved_out": True, "component_of": "whole", "created_at": "2025-10-01T00:00:00+00:00"}])
    assert [c.changed_on.isoformat() for c in got["whole"]] == ["2025-06-01", "2025-12-01"] and "bought" not in got
    assert [c.changed_on.isoformat() for c in got["part"]] == ["2025-06-01", "2026-01-01"]


def test_the_use_is_not_typed_over_once_it_has_a_history(monkeypatch):
    asset = {"id": "a", "firm_id": "F", "rule_43_use": USE_COMMON}
    monkeypatch.setattr(fixed_asset_gst_uses, "of_asset", lambda *_a: [{"id": "1"}])
    with pytest.raises(HTTPException) as refused:
        fixed_asset_gst_uses.refuse_a_correction(None, asset, {"rule_43_use": USE_EXCLUSIVELY_TAXABLE})
    assert refused.value.status_code == 422 and "dated history" in refused.value.detail
    fixed_asset_gst_uses.refuse_a_correction(None, asset, {"rule_43_use": USE_COMMON, "notes": "x"})
    monkeypatch.setattr(fixed_asset_gst_uses, "of_asset", lambda *_a: [])
    fixed_asset_gst_uses.refuse_a_correction(None, asset, {"rule_43_use": USE_EXCLUSIVELY_TAXABLE})


@pytest.mark.parametrize("body, words", [
    ({"from_use": USE_EXCLUSIVELY_EXEMPT, "to_use": USE_COMMON}, "Say whether the credit"),
    ({"from_use": USE_EXCLUSIVELY_TAXABLE, "to_use": USE_COMMON, "credit_claimed": True}, "asked only where"),
    ({"from_use": USE_COMMON, "to_use": USE_EXCLUSIVELY_TAXABLE, "changed_on": "2999-01-01"}, "has not come yet")])
def test_the_door_asks_for_what_the_rule_needs(body, words):
    from routers.fixed_asset_gst_uses import GstUseChangeIn
    with pytest.raises(ValueError, match=words):
        GstUseChangeIn(**{"changed_on": "2025-11-20", **body})


# ── what comes out of E and F ─────────────────────────────────────────────────

JULY = date(2025, 7, 1)


def test_duty_and_tax_come_out_of_both_and_interest_out_of_the_exempt_supplies_alone():
    f = et.exclude(exempt_paise=40_00, total_paise=1_00_00, amounts={"duty_or_tax": 10_00, "interest_or_discount": 5_00}, period_start=JULY)
    assert (f.exempt_paise, f.total_paise) == (25_00, 90_00) and "out of the total turnover too" in f.caveats[0]


def test_nothing_recorded_is_said_only_where_there_are_exempt_supplies():
    assert et.exclude(exempt_paise=0, total_paise=1_00, amounts={}, period_start=JULY).caveats == ()
    said = et.exclude(exempt_paise=1, total_paise=1_00, amounts={}, period_start=JULY)
    assert "Nothing is recorded as left out" in said.caveats[0] and (said.exempt_paise, said.total_paise) == (1, 1_00)


@pytest.mark.parametrize("day, offered", [
    (date(2022, 6, 1), ["duty_or_tax", "interest_or_discount", "ocean_freight"]), (date(2022, 7, 1), ["duty_or_tax", "interest_or_discount", "ocean_freight", "duty_credit_scrips"]),
    (date(2023, 8, 1), ["duty_or_tax", "interest_or_discount", "ocean_freight", "duty_credit_scrips"]), (date(2023, 9, 1), ["duty_or_tax", "interest_or_discount", "duty_credit_scrips"])])
def test_each_kind_is_offered_for_the_months_its_text_was_in_force(day, offered):
    assert [k.key for k in et.kinds_for(day)] == offered


@pytest.mark.parametrize("amounts, words", [({"interest_or_discount": 41_00}, "more than the period's exempt supplies"), ({"ocean_freight": 1}, "does not apply to this period")])
def test_an_amount_that_does_not_fit_is_refused(amounts, words):
    with pytest.raises(et.ExclusionProblem, match=words):
        et.exclude(exempt_paise=40_00, total_paise=1_00_00, amounts=amounts, period_start=date(2025, 7, 1))


def test_both_workings_divide_what_is_left(monkeypatch):
    from services import gst_return_service
    monkeypatch.setattr(gst_return_service, "outward_turnover", lambda *_a: {"exempt_paise": 40_00, "total_paise": 1_00_00, "caveats": ["measured"], "breakdown": {"non_gst_paise": 40_00}})
    monkeypatch.setattr(gst_exempt_turnover_service, "recorded", lambda *_a: {"duty_or_tax": 20_00})
    t = gst_exempt_turnover_service.turnover(None, "F", "C", "072025")
    assert (t["exempt_paise"], t["total_paise"]) == (20_00, 80_00) and t["caveats"][0] == "measured" and t["breakdown"]["non_gst_paise"] == 40_00
    monkeypatch.setattr(gst_exempt_turnover_service, "recorded", lambda *_a: {"duty_or_tax": 41_00})
    with pytest.raises(HTTPException) as moved:
        gst_exempt_turnover_service.turnover(None, "F", "C", "072025")
    assert "no longer fits this period" in moved.value.detail


def test_the_working_carries_the_change_the_register_holds(monkeypatch):
    row = {"id": "a", "asset_name": "Lathe", "purchase_date": "2025-04-10", "cgst_paise": 60_000, "sgst_paise": 60_000, "itc_eligible": False, "rule_43_use": USE_COMMON}
    monkeypatch.setattr(gst_rule_43_service, "fetch_all", lambda _q, **_k: [row])
    monkeypatch.setattr(fixed_asset_gst_uses, "of_client", lambda *_a: {"a": (EXEMPT_TO_COMMON,)})
    out = gst_rule_43_service.for_period(None, "F", "C", "112025", turnover={"exempt_paise": 50, "total_paise": 100})
    assert out["tie_total_paise"] == 18_000 and out["to_give_back_paise"]["cgst"] == 9_500 and "Table 4(A)(5)" in out["how_to_declare"]

"""A life, a rate, a method or a salvage revised part way (POST-A-953). AS 10 para 52: the depreciable amount "should be allocated on a systematic basis over its
useful life"; paras 53 and 63 make a revision a change of estimate, and AS 5 para 24 says a change in the useful life "affects the depreciation in the current
period and in each period during the remaining useful life of the asset". A straight-line asset was charged its whole cost over the new life instead: a machine of
1,00,000 on 10 years, revised to 6 after four of them, was charged 16,667 a year until 2028 and not the 60,000 left over the two years left."""
from __future__ import annotations

from datetime import date
from decimal import Decimal
from fractions import Fraction

import pytest
from fastapi import HTTPException

from domain.fixed_assets import estimate as E
from domain.fixed_assets.integrity import schedule_ii_departure
from domain.fixed_assets.schedule_ii import wdv_rate_for_life
from routers import fixed_assets as fa
from models.accounting import DepreciationIn
from tests.test_an_asset_can_be_corrected import CALLER, _create, _patch, _row, _setup

MACHINE = {"id": "a", "asset_code": "FA-0001", "asset_category": "Plant & Machinery", "purchase_date": "2020-04-01", "purchase_cost_paise": 1_00_000_00,
           "salvage_value_paise": 0, "useful_life_years": 10, "depreciation_method": "SL", "wdv_rate_percent": None, "accumulated_depreciation_paise": 40_000_00,
           "depreciation_posted_through": "2024-03-31", "depreciation_fy": "2023-24", "depreciation_fy_start_accum_paise": 30_000_00}


def _revised(asset, **changes):
    return {**asset, **changes, **fa._as_a_change_of_estimate(asset, changes, set(changes))}


def _years(asset, today="2024-04"):
    out = fa.project_remaining_life(asset, today)
    assert out == fa.project_remaining_life(asset, today, _every_month=True), "the projection is the postings' own arithmetic"
    return [(y["financial_year"], y["charge_paise"], y["last_month"]) for y in out["years"]]


def test_a_shorter_life_writes_off_what_is_left_by_the_day_it_ends():
    assert _years(_revised(MACHINE, useful_life_years=6)) == [("2024-25", 30_000_00, "2025-03"), ("2025-26", 30_000_00, "2026-03")]


def test_a_longer_life_that_began_inside_a_month_ends_inside_one():
    bought = {**MACHINE, "purchase_date": "2020-06-16"}
    years = _years(_revised(bought, useful_life_years=13))
    # Bought on 16 June 2020, so 45.5 months of the 156 were gone and 110.5 are left: June 2033 is half a month.
    assert E.months_gone("2020-06-16", "2024-04") == Fraction(91, 2)
    assert (years[0][1], years[-1]) == (60_000_00 * 24 // 221, ("2033-34", 60_000_00 - sum(y[1] for y in years[:-1]), "2033-06"))
    assert sum(y[1] for y in years) == 60_000_00


def test_a_salvage_or_a_method_revised_alone_is_spread_the_same_way():
    assert _years(_revised(MACHINE, salvage_value_paise=6_000_00))[0] == ("2024-25", 9_000_00, "2025-03")
    from_reducing = {**MACHINE, "depreciation_method": "WDV", "wdv_rate_percent": 25.89, "accumulated_depreciation_paise": 70_000_00, "depreciation_fy_start_accum_paise": 60_000_00}
    assert {y[1] for y in _years(_revised(from_reducing, depreciation_method="SL"))} == {5_000_00}, "30,000 left over six years"


def test_an_asset_on_the_estimate_it_was_bought_with_is_charged_as_before():
    assert _years(MACHINE) == [(f"{y}-{(y + 1) % 100}", 10_000_00, f"{y + 1}-03") for y in range(2024, 2030)]
    assert fa._as_a_change_of_estimate({**MACHINE, "accumulated_depreciation_paise": 0, "depreciation_posted_through": None}, {"useful_life_years": 6}, {"useful_life_years"}) == {}
    assert fa._as_a_change_of_estimate(MACHINE, {"notes": "x"}, set()) == {}


def test_a_life_that_is_over_is_refused_with_the_day_it_ended():
    with pytest.raises(HTTPException) as e:
        _revised(MACHINE, useful_life_years=4)
    assert e.value.status_code == 422 and "A life of 4 years from 01 Apr 2020 ended on 31 Mar 2024, before Apr 2024" in e.value.detail


def test_the_rate_that_ends_a_reducing_balance_at_its_residual():
    assert E.reducing_balance_rate(1_00_000_00, 1_00_000_00, 0, Fraction(180)) == wdv_rate_for_life(15), "over a whole life it is Schedule II's own"
    rate = E.reducing_balance_rate(1_00_000_00, 60_000_00, 0, Fraction(24))
    assert rate == Decimal("71.13")                                      # 1 - (5,000 / 60,000) ^ (1/2)
    old = {**MACHINE, "depreciation_method": "WDV", "useful_life_years": 6, "wdv_rate_percent": float(rate), "estimate_from": "2024-04-01", "estimate_accumulated_paise": 40_000_00}
    years = fa.project_remaining_life(old, "2024-04")["years"]
    assert [y["financial_year"] for y in years] == ["2024-25", "2025-26"] and abs(years[-1]["closing_wdv_paise"] - 5_000_00) < 15_00
    assert E.reducing_balance_rate(1_00_000_00, 5_000_00, 0, Fraction(24)) is None and E.reducing_balance_rate(1_00_000_00, 60_000_00, 0, Fraction(0)) is None


def test_the_register_check_knows_the_rate_of_a_revised_life_and_that_a_part_has_no_prescribed_one():
    old = {**MACHINE, "depreciation_method": "WDV", "useful_life_years": 15, "accumulated_depreciation_paise": 40_000_00}
    start = {"estimate_from": "2024-04-01", "estimate_accumulated_paise": 40_000_00}
    rate = float(E.reducing_balance_rate(1_00_000_00, 60_000_00, 0, Fraction(132)))
    assert schedule_ii_departure({**old, "wdv_rate_percent": rate}) is not None
    assert schedule_ii_departure({**old, **start, "wdv_rate_percent": rate}) is None
    assert schedule_ii_departure({**old, **start, "wdv_rate_percent": rate + 1}) is not None
    assert schedule_ii_departure({**old, "wdv_rate_percent": 40.0, "component_of": "whole"}) is None


@pytest.mark.parametrize("bought, life, ends", [("2020-02-29", 1, date(2021, 2, 28)), ("2020-04-01", 10, date(2030, 3, 31)), ("2020-02-29", 4, date(2024, 2, 28))])
def test_the_day_a_life_ends(bought, life, ends):
    assert E.life_ends_on(bought, life) == ends


def test_a_correction_keeps_when_it_began_and_taking_months_back_past_it_moves_it(monkeypatch):
    db = _setup(monkeypatch)
    asset = _create(cost=1_20_000_00, date="2025-04-01", depreciation_method="SL")
    for month in ("2025-04", "2025-05"):
        fa.post_depreciation(asset["id"], DepreciationIn(period=month), current_user=CALLER)
    row = _row(db, asset["id"])
    row.update(depreciation_posted_through="2026-03-31", depreciation_fy="2025-26", accumulated_depreciation_paise=8_000_00)
    _patch(asset["id"], useful_life_years=8)
    assert (row["estimate_from"], row["estimate_accumulated_paise"]) == ("2026-04-01", 8_000_00)
    assert fa._month_charge(row, "2026-04")[0] == 1_12_000_00 // 84
    # March 2026 taken back: charged again it is on the life the register now holds, from March.
    assert fa._estimate_after_taking_back(row, "2026-03", "2026-02-28", 7_333_33) == {"estimate_from": "2026-03-01", "estimate_accumulated_paise": 7_333_33}
    assert fa._estimate_after_taking_back(row, "2026-04", "2026-03-31", 8_000_00) == {}
    assert fa._estimate_after_taking_back(row, "2025-04", None, 0) == {"estimate_from": None, "estimate_accumulated_paise": None}

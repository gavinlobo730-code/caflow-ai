"""POST-B-128: the insides of Schedule HP and Schedule CG on the keying sheet, a row for each house and each sale.

The keying sheet placed the totals of the return and left the rows alone, because the payload held none, so a CA copied each house and each sale from one screen of
this product into the Department's utility by hand. Here every box is asked of the Department's OWN schema for that form and year, and the sub-totals are the ones its
validation rules check (ITR-3, AY 2026-27: rules 210 to 221 for houses, 366 to 408 for gains, 485 to 491 for Schedule 112A, 501 to 503 for crypto).
"""
from __future__ import annotations

from datetime import date
from functools import partial

import pytest

from domain.income_tax import house_property as hp
from domain.income_tax import schedule_cg_rows as cg
from domain.income_tax import schedule_hp_rows
from domain.income_tax.capital_gains_engine import ASSESSEE_RESIDENT_INDIVIDUAL_HUF, compute_capital_gains, compute_register_entry
from domain.income_tax.itr_schema import SCHEMA_FILES_BY_YEAR, resolve
from domain.income_tax.schedule_rows import part_of, rupees

#: Nothing was spent on selling, and it is said (POST-A-998): what these tests are about is the other facts.
compute_capital_gains = partial(compute_capital_gains, transfer_expense_paise=0)

FORMS = ["ITR-1", "ITR-2", "ITR-3", "ITR-4", "ITR-5", "ITR-6", "ITR-7"]
YEARS = sorted(SCHEMA_FILES_BY_YEAR)
WITH_GAINS = ["ITR-2", "ITR-3", "ITR-5", "ITR-6", "ITR-7"]
FY_OF = {"2024-25": "2023-24", "2025-26": "2024-25", "2026-27": "2025-26"}


def sale(name, kind, bought, sold, cost, price, *, selling=0, improvement=0, made_in=None, exempted=(), **facts) -> cg.Sale:
    """Amounts in rupees. Land is a resident individual's unless the test says whose it is."""
    row = {"asset_type": kind, "purchase_date": bought, "sale_date": sold, "purchase_cost_paise": cost * 100, "sale_value_paise": price * 100, "transfer_expense_paise": selling * 100,
           "improvement_cost_paise": improvement * 100, "improvements": [{"cost_paise": improvement * 100, "financial_year": made_in}] if improvement else None,
           "assessee_type": ASSESSEE_RESIDENT_INDIVIDUAL_HUF if kind == "property" else None, **facts}
    return cg.Sale(name, kind, date.fromisoformat(bought), date.fromisoformat(sold), price * 100, cost * 100, improvement * 100, compute_register_entry(row),
                   facts.get("is_listed_security"), facts.get("is_zero_coupon_bond"), facts.get("fmv_31_01_2018_paise"), tuple(exempted))


def every_kind(sold: str) -> list[cg.Sale]:
    """A sale of every kind the form tells apart, all on one day."""
    year = int(sold[:4])
    bonds = cg.Exempted("54EC", 10_00_000_00, "NHAI bonds", 10_00_000_00, date.fromisoformat(sold))
    home = cg.Exempted("54F", 1_00_000_00, "A flat", 2_00_000_00, date.fromisoformat(sold), 50_000_00, date.fromisoformat(sold))
    last = f"{year - 1}{sold[4:]}"
    return [
        sale("Plot", "property", "2010-05-01", sold, 20_00_000, 1_00_00_000, exempted=[bonds]),
        sale("Loss plot", "property", "2012-05-01", sold, 90_00_000, 80_00_000, improvement=1_00_000, made_in="2015-16"),
        sale("Flat", "property", last, sold, 50_00_000, 55_00_000, improvement=1_00_000),
        sale("Old share", "equity_shares", "2015-05-01", sold, 1_00_000, 5_00_000, fmv_31_01_2018_paise=3_00_000_00),
        sale("Old share, no value", "equity_shares", "2015-05-01", sold, 1_00_000, 90_000),     # a loss whatever it was worth, so it is not asked
        sale("New share", "equity_shares", "2019-05-01", sold, 1_00_000, 2_50_000, exempted=[home]),
        sale("Short share", "equity_shares", last, sold, 1_00_000, 90_000),
        sale("Gold", "gold", "2015-05-01", sold, 1_00_000, 2_50_000, exempted=[home]),
        sale("Private share", "unlisted", "2015-05-01", sold, 1_00_000, 2_00_000),
        sale("Listed bond", "bonds", "2015-05-01", sold, 1_00_000, 1_20_000, is_listed_security=True),
        sale("Debt fund", "debt_mf", "2023-05-01", sold, 1_00_000, 1_10_000),
        sale("Coin", "vda", last, sold, 1_00_000, 1_50_000),
        sale("Coin at a loss", "vda", last, sold, 1_00_000, 50_000),
    ]


HOUSES = [
    hp.Property("1", "Let flat", hp.USE_LET_OUT, share_bps=5_000, municipal_value_paise=2_00_000_00, fair_rent_paise=2_40_000_00, rent_receivable_paise=3_60_000_00,
                unrealised_rent_paise=30_000_00, unrealised_rent_rule_4_met=True, municipal_tax_paid_paise=12_345_67, interest_paise=1_80_000_00,
                arrears_of_rent_paise=10_000_00),
    hp.Property("2", "Home", hp.USE_SELF_OCCUPIED, interest_paise=2_60_000_00, completion_fy="2015-16"),
    hp.Property("3", "Second flat", hp.USE_DEEMED_LET_OUT, municipal_value_paise=1_00_000_00, interest_paise=5_000_00),
    hp.Property("4", "Unsold flat", hp.USE_STOCK_IN_TRADE, municipal_value_paise=1_00_000_00, completion_certificate_on=date(2023, 5, 1)),
]


def _boxes(schedules: list[dict]):
    return [(s["title"], b["title"], x) for s in schedules for b in s["blocks"] for x in b["boxes"]]


def _of(schedule: dict, title: str) -> dict:
    """One row's boxes by the last name of their field, plus what it says."""
    (block,) = [b for b in schedule["blocks"] if b["title"].startswith(title)]
    return {x["json_path"].rsplit(".", 1)[-1]: (x["amount_rupees"] if x["text"] is None else x["text"]) for x in block["boxes"]} | {"says": " ".join(block["says"])}


# ── every box is one the Department's schema has ─────────────────────────────

def _is_a_box(form: str, year: str, x: dict) -> None:
    leaf = resolve(form, x["json_path"], year)
    assert leaf is not None, f"{form} {year}: {x['json_path']} is not in the schema"
    if x["text"] is None:
        assert leaf.get("type") in ("integer", "number"), x
        assert isinstance(x["amount_rupees"], int)
        assert leaf.get("minimum") is None or x["amount_rupees"] >= leaf["minimum"], f"{form} {year}: {x} is below what the box takes"
    elif x["text"].endswith(")"):
        code = x["text"].rsplit("(", 1)[1][:-1]
        assert code in (leaf.get("enum") or str(leaf.get("pattern")).split("|")), x


@pytest.mark.parametrize("year", YEARS)
@pytest.mark.parametrize("form", FORMS)
def test_every_house_box_is_in_that_years_schema(form, year):
    for houses in (HOUSES, HOUSES[:1]):
        got = schedule_hp_rows.schedule(form, year, houses, fy=FY_OF[year], use_new_regime=False)
        for _, _, x in _boxes([got]):
            _is_a_box(form, year, x)
    assert len(got["blocks"][0]["boxes"]) >= 7   # one house is placed on every form of every year


@pytest.mark.parametrize("sold", ["2023-06-01", "2024-06-03", "2024-09-02", "2025-06-02"])
@pytest.mark.parametrize("form", WITH_GAINS)
def test_every_gain_box_is_in_that_years_schema_and_no_sale_is_lost(form, sold):
    year = next(y for y, fy in FY_OF.items() if fy == {"2023-06-01": "2023-24", "2025-06-02": "2025-26"}.get(sold, "2024-25"))
    sales = every_kind(sold)
    got = cg.schedules(form, year, sales, individual_or_huf=form in ("ITR-2", "ITR-3"))
    for _, _, x in _boxes(got):
        _is_a_box(form, year, x)
    told = " ".join(b["title"] + " ".join(b["says"]) for s in got for b in s["blocks"]) + " ".join(x for s in got for x in s["says"])
    if form != "ITR-7":   # it has no Schedule 112A, and says so
        assert [s.name for s in sales if s.name not in told] == []


def test_a_row_path_is_not_read_as_a_box_of_the_schedule():
    assert resolve("ITR-2", "ITR.ITR2.ScheduleHP.PropertyDetails[].Rentdetails.IncomeOfHP", "2026-27")["type"] == "integer"
    assert resolve("ITR-2", "ITR.ITR2.ScheduleHP.PropertyDetails.Rentdetails.IncomeOfHP", "2026-27") is None


# ── houses ───────────────────────────────────────────────────────────────────

def _houses(form="ITR-3", year="2026-27", houses=HOUSES, *, new=False, head=None):
    return schedule_hp_rows.schedule(form, year, houses, fy=FY_OF[year], use_new_regime=new, computed_head_paise=head)


def test_a_co_owned_house_is_taken_whole_to_its_annual_value_and_then_at_the_share():
    row = _of(_houses(), "Let flat")
    assert (row["AnnualLetableValue"], row["RentNotRealized"], row["LocalTaxes"], row["TotalUnrealizedAndTax"]) == (3_60_000, 30_000, 12_346, 42_346)
    assert row["BalanceALV"] == 3_60_000 - 42_346                       # rule 218
    assert row["AnnualOfPropOwned"] == row["BalanceALV"] // 2           # rule 212
    assert row["ThirtyPercentOfBalance"] == 47_648                      # rule 210: 30% of 1,58,827
    assert row["TotalDeduct"] == 47_648 + 1_80_000                      # rule 220
    assert row["ArrearsUnrealizedRentRcvd"] == 7_000                    # 10,000 less 30%
    assert row["IncomeOfHP"] == 1_58_827 - 2_27_648 + 7_000             # rule 221
    assert row["AsseseeShareProperty"] == "50%" and row["PropCoOwnedFlg"] == "Yes (YES)" and row["ifLetOut"] == "Let out (L)"


def test_the_rows_add_up_to_the_worksheets_own_figure():
    got = _houses(houses=HOUSES[:3])
    worked = hp.compute(HOUSES[:3], fy="2025-26", use_new_regime=False)
    assert abs(_of(got, "All the houses")["TotalIncomeChargeableUnHP"] - rupees(worked.head_income_paise)) <= 2
    for p, r in zip(HOUSES[:3], worked.properties, strict=True):
        assert abs(_of(got, p.name)["IncomeOfHP"] - rupees(r.income_paise)) <= 1


def test_where_the_expected_rent_settled_the_value_no_rent_is_unrealised():
    house = hp.Property("1", "Flat", hp.USE_LET_OUT, fair_rent_paise=5_00_000_00, rent_receivable_paise=3_60_000_00, unrealised_rent_paise=30_000_00,
                        unrealised_rent_rule_4_met=True)
    row = _of(_houses(houses=[house]), "Flat")
    assert (row["AnnualLetableValue"], row["RentNotRealized"], row["BalanceALV"]) == (5_00_000, 0, 5_00_000)


def test_the_interest_on_the_clients_own_home_is_what_the_regime_allows():
    old, new = _of(_houses(houses=HOUSES[1:2]), "Home"), _of(_houses(houses=HOUSES[1:2], new=True), "Home")
    assert old["BalanceALV"] == 0 and old["IntOnBorwCap"] <= 2_00_000 and "not allowed" in old["says"]   # rule 215
    assert new["IntOnBorwCap"] == 0 and new["IncomeOfHP"] == 0                                             # rule 224


def test_a_form_with_no_line_for_the_share_takes_the_clients_share_throughout():
    row = _of(_houses("ITR-7", houses=HOUSES[:1]), "Let flat")
    assert "AnnualOfPropOwned" not in row and "already at that share" in row["says"]
    assert row["ThirtyPercentOfBalance"] == part_of(row["BalanceALV"], 3_000)      # ITR-7 rule 181
    assert abs(row["IncomeOfHP"] - _of(_houses(houses=HOUSES[:1]), "Let flat")["IncomeOfHP"]) <= 1


def test_the_code_for_let_out_is_the_forms_own():
    assert _of(_houses("ITR-6", houses=HOUSES[:1]), "Let flat")["ifLetOut"] == "Let out (Y)"
    home = _of(_houses("ITR-6", houses=HOUSES[1:2]), "Home")
    assert "ifLetOut" not in home and "Check that it is the client's form" in home["says"]


def test_a_builders_unsold_house_is_given_no_type():
    row = _of(_houses(), "Unsold flat")
    assert "ifLetOut" not in row and "has not been settled" in row["says"]


def test_an_itr_1_of_a_year_with_one_house_places_one_and_refuses_two():
    one = _houses("ITR-1", "2025-26", HOUSES[:1])
    assert _of(one, "Let flat")["TypeOfHP"] == "Let out (L)" and one["to_key"] == []
    two = _houses("ITR-1", "2025-26", HOUSES[:2])
    assert two["blocks"] == [] and "takes one house" in two["says"][0]
    assert len(_houses("ITR-1", "2026-27", HOUSES[:2])["blocks"]) == 3


def test_a_house_whose_income_is_under_another_head_has_no_row_and_is_named():
    shop = hp.Property("5", "Shop", hp.USE_OWN_BUSINESS)
    let = hp.Property("6", "Serviced flat", hp.USE_LET_WITH_FURNITURE, rent_receivable_paise=1_00_000_00)
    got = _houses(houses=[HOUSES[0], shop, let])
    assert [b["title"] for b in got["blocks"]] == ["Let flat", "All the houses"]
    assert any(s.startswith("Shop ") for s in got["says"]) and any(s.startswith("Serviced flat ") for s in got["says"])


def test_a_worksheet_that_does_not_agree_with_the_pinned_computation_is_said():
    worked = hp.compute(HOUSES[2:3], fy="2025-26", use_new_regime=False).head_income_paise
    assert _houses(houses=HOUSES[2:3], head=worked)["says"] == []
    assert "Settle which is right" in _houses(houses=HOUSES[2:3], head=worked + 5_000_00)["says"][0].replace("settle", "Settle")
    # a loss is nil on the computation's head, as on the form's
    assert _houses(houses=HOUSES[1:2], head=0)["says"] == []


def test_what_the_worksheet_does_not_hold_is_listed_only_where_it_applies():
    asked = " ".join(_houses(houses=HOUSES[2:3])["to_key"])
    assert "address" in asked and "loan" in asked and "co-owner" not in asked and "tenant" not in asked
    asked = " ".join(_houses(houses=HOUSES[:1])["to_key"])
    assert "co-owner" in asked and "tenant" in asked
    assert "loan" not in " ".join(_houses(year="2024-25", houses=HOUSES[:1])["to_key"])     # that year's form has no loan table


# ── sales ────────────────────────────────────────────────────────────────────

def _gains(sales, form="ITR-2", year="2026-27", **more):
    return cg.schedules(form, year, sales, **more)


@pytest.mark.parametrize("asset, bought, sold, facts, kind", [
    ("property", "2010-05-01", "2025-06-02", {}, cg.LAND_LONG),
    ("property", "2024-05-01", "2025-06-02", {}, cg.LAND_SHORT),
    ("equity_shares", "2020-05-01", "2025-06-02", {}, cg.EQUITY_LONG),
    ("mutual_funds", "2025-05-01", "2025-06-02", {}, cg.EQUITY_SHORT),
    ("debt_mf", "2023-05-01", "2025-06-02", {}, cg.OTHER_SHORT),                                  # section 50AA: short however long it was held
    ("bonds", "2015-05-01", "2025-06-02", {"is_listed_security": True}, cg.LISTED_LONG),
    ("bonds", "2015-05-01", "2025-06-02", {"is_listed_security": False}, cg.OTHER_SHORT),         # an unlisted bond sold from 23-07-2024 is section 50AA's too
    ("bonds", "2015-05-01", "2024-06-03", {"is_listed_security": False, "is_zero_coupon_bond": False}, cg.OTHER_LONG),
    ("debt_mf", "2015-05-01", "2025-06-02", {"is_listed_security": True}, cg.OTHER_LONG),         # a unit is not a listed security for the proviso
    ("unlisted", "2015-05-01", "2025-06-02", {}, cg.OTHER_LONG),
    ("vda", "2023-05-01", "2025-06-02", {}, cg.CRYPTO),
])
def test_which_part_of_the_form_a_sale_is_in(asset, bought, sold, facts, kind):
    assert cg.kind_of(sale("x", asset, bought, sold, 1_00_000, 2_00_000, **facts)) == kind


def test_a_listed_asset_sold_before_the_change_is_where_its_lower_tax_puts_it():
    """The proviso to section 112(1), FY 2023-24: 10% without indexation or 20% with it."""
    ten = sale("a", "other", "2022-05-02", "2023-06-01", 1_00_000, 5_00_000, is_listed_security=True, is_zero_coupon_bond=False)
    twenty = sale("b", "other", "2004-05-01", "2023-06-01", 1_00_000, 3_50_000, is_listed_security=True, is_zero_coupon_bond=False)
    assert (cg.kind_of(ten), cg.kind_of(twenty)) == (cg.LISTED_LONG, cg.OTHER_LONG)
    assert ten.cost_paise == 1_00_000_00 and twenty.cost_paise > 3_00_000_00      # the second is taken on its indexed cost


def test_land_sold_from_the_change_compares_the_two_taxes_the_engine_compares():
    plot = sale("Plot", "property", "2005-05-01", "2025-06-02", 20_00_000, 1_00_00_000)
    row = _of(_gains([plot], individual_or_huf=True)[0], "Plot")
    engine = compute_capital_gains("property", plot.bought, plot.sold, plot.paid_paise, plot.price_paise, 0, assessee_type=ASSESSEE_RESIDENT_INDIVIDUAL_HUF)
    assert row["LTCGonImmvblPrprty"] == 80_00_000 and row["TaxSec1121aiiB"] == 10_00_000
    assert abs(row["TaxSec1121a"] - rupees(engine.tax_with_indexation_paise)) <= 1
    assert row["ExcessAmtSec1121a"] == row["TaxSec1121aiiB"] - row["TaxSec1121a"] > 0
    assert "TaxSec1121a" not in _of(_gains([plot], individual_or_huf=False)[0], "Plot")       # rule 444: residents who are individuals or HUFs only
    assert "TaxSec1121a" not in _of(_gains([plot], individual_or_huf=None)[0], "Plot")


@pytest.mark.parametrize("form", WITH_GAINS)
@pytest.mark.parametrize("year, sold", [("2024-25", "2023-06-01"), ("2025-26", "2024-06-03"), ("2025-26", "2025-01-10"), ("2026-27", "2025-06-02")])
def test_what_selling_cost_is_in_the_forms_own_box_and_off_the_balance(form, year, sold):
    """S.48(i). The register did not hold it, so every sheet left it to be keyed and its balance was too high by it."""
    plot = _of(_gains([sale("Plot", "property", "2023-05-01", sold, 20_00_000, 30_00_000, selling=40_000)], form, year)[0], "Plot")
    assert plot["ExpOnTrans"] == 40_000 and plot["TotalDedn"] == 20_40_000 and plot["Balance"] == 9_60_000
    gold = _of(_gains([sale("Ring", "gold", "2023-05-01", sold, 1_00_000, 2_00_000, selling=1_500)], form, year)[0], "Other assets")
    assert gold["ExpOnTrans"] == 1_500 and gold["TotalDedn"] == 1_01_500 and gold["BalanceCG"] == 98_500


def test_what_selling_cost_is_off_schedule_112a_and_the_indexed_comparison_and_never_a_crypto_asset():
    shares = [sale("Infy", "equity_shares", "2020-05-01", "2025-06-02", 1_00_000, 2_00_000, selling=700),
              sale("TCS", "equity_shares", "2021-05-01", "2025-06-02", 1_00_000, 2_00_000, selling=300)]
    gains, schedule = _gains(shares)[:2]
    row = _of(schedule, "Consolidated")
    assert row["ExpExclCnctTransfer"] == 1_000 and row["TotalDeductions"] == 2_01_000 and row["Balance"] == 1_99_000
    assert _of(gains, "Listed shares")["BalanceCG"] == 1_99_000
    plot = sale("Plot", "property", "2005-05-01", "2025-06-02", 20_00_000, 1_00_00_000, selling=2_00_000)
    land = _of(_gains([plot], individual_or_huf=True)[0], "Plot")
    assert land["LTCGonImmvblPrprty"] == 78_00_000 and land["TotalDednForEiB"] == land["AquisitCostIndex"] + 2_00_000
    vda = sale("Coin", "vda", "2024-05-01", "2025-06-02", 1_00_000, 2_00_000, selling=5_000)
    coin = _of(next(s for s in _gains([vda]) if "VDA" in s["title"]), "Coin")
    assert coin["IncomeFromVDA"] == 1_00_000 and vda.expense_paise == 0
    assert not any("what each transfer cost" in k for s in _gains([plot]) for k in s["to_key"])


def test_an_improvement_is_indexed_from_its_year_in_the_comparison_and_on_the_forms_own_table():
    """Explanation (iv) to section 48. The register kept no year until POST-A-998, so the comparison was not filled."""
    plot = sale("Plot", "property", "2005-05-01", "2025-06-02", 20_00_000, 1_00_00_000, improvement=5_00_000, made_in="2012-13")
    row = _of(_gains([plot], individual_or_huf=True)[0], "Plot")
    assert row["TotalImprovecost"] == 5_00_000 and row["Balance"] == 75_00_000
    improved, bought = 5_00_000 * 376 / 200, 20_00_000 * 376 / 117                       # the indices of 2012-13, 2005-06 and 2025-26
    assert row["AquisitCostIndex"] == round(bought) and abs(row["TotalDednForEiB"] - (improved + bought)) <= 1
    assert row["ImproveDate"] == "2012-13 (2012-13)" and row["ImproveCost"] == 5_00_000


def test_an_improvement_with_no_year_gets_no_comparison():
    """It is taken only where the year changes no tax: here 12.5% on no gain at all."""
    plot = sale("Plot", "property", "2005-05-01", "2025-06-02", 90_00_000, 80_00_000, improvement=5_00_000)
    row = _of(_gains([plot], individual_or_huf=True)[0], "Plot")
    assert row["TotalImprovecost"] == 5_00_000 and "TaxSec1121a" not in row and "ImproveDate" not in row
    assert "the year each improvement was made" in row["says"]


def test_an_improvement_comes_off_land_sold_before_the_change_with_its_own_index():
    plot = sale("Plot", "property", "2010-05-01", "2024-06-03", 20_00_000, 1_00_00_000, improvement=4_00_000, made_in="2018-19")
    row = _of(_gains([plot], year="2025-26")[0], "Plot")
    assert abs(row["Balance"] - rupees(plot.gain_paise)) <= 1 and plot.gain_paise == 1_00_00_000_00 - plot.working.indexed_cost_paise
    assert row["TotalindexImprovecost"] == round(4_00_000 * 363 / 280)          # the indices of 2018-19 and 2024-25
    assert row["AquisitCostIndex"] + row["TotalindexImprovecost"] == row["TotalDedn"]


def test_land_sold_before_the_change_is_taken_on_its_indexed_cost():
    plot = sale("Plot", "property", "2010-05-01", "2024-06-03", 20_00_000, 1_00_00_000)
    got = _gains([plot, sale("Later", "property", "2010-05-01", "2024-09-02", 20_00_000, 30_00_000)], year="2025-26")[0]
    row = _of(got, "Plot")
    assert row["AquisitCost"] == 20_00_000 and row["AquisitCostIndex"] == rupees(plot.working.indexed_cost_paise)
    assert row["Balance"] == 1_00_00_000 - row["AquisitCostIndex"]                           # rule 483
    total = _of(got, "All land")
    assert (total["TotalLTCGImmblPrprtyBE"], total["TotalLTCGImmblPrprtyAE"]) == (row["LTCGonImmvblPrprty"], 10_00_000)   # rule 485
    assert total["TotalLTCGImmblPrprty"] == row["LTCGonImmvblPrprty"] + 10_00_000            # rule 484


def test_a_deduction_is_on_the_assets_row_and_in_the_table_of_deductions():
    plot = every_kind("2025-06-02")[0]
    got = _gains([plot])[0]
    row = _of(got, "Plot: land")
    assert row["ExemptionSecCode"] == "Section 54EC (54EC)" and row["ExemptionAmount"] == row["ExemptionGrandTotal"] == 10_00_000
    assert row["LTCGonImmvblPrprty"] == 70_00_000
    table = _of(got, "Plot: deduction under section 54EC")
    assert (table["AmtInvested"], table["AmtDeducted"], table["DateofInvestment"]) == (10_00_000, 10_00_000, "02 Jun 2025")


def test_a_deduction_the_forms_box_does_not_take_is_said():
    gold = sale("Gold", "gold", "2015-05-01", "2025-06-02", 1_00_000, 2_50_000, exempted=[cg.Exempted("54F", 50_000_00)])
    assert "does not take a deduction under section 54F" in _of(_gains([gold], "ITR-6")[0], "Other assets")["says"]
    assert _of(_gains([gold])[0], "Other assets")["DeductionUs54F"] == 50_000


def test_sales_of_one_kind_are_added_together_and_named():
    a = sale("Gold bar", "gold", "2015-05-01", "2025-06-02", 1_00_000, 2_50_000)
    b = sale("Private share", "unlisted", "2015-05-01", "2025-07-02", 1_00_000, 2_00_000)
    row = _of(_gains([a, b])[0], "Other assets held long term")
    assert (row["FullValueConsdRecvUnqshr"], row["FullValueConsdOthUnqshr"], row["FullConsideration"]) == (2_00_000, 2_50_000, 4_50_000)   # rule 405
    assert (row["AquisitCost"], row["BalanceCG"]) == (2_00_000, 2_50_000) and "2 sales added together: Gold bar, Private share" in row["says"]
    assert "fair market value of the unquoted shares" in row["says"]


def test_the_year_with_two_rates_fills_the_two_sets():
    before, after = (sale(n, "gold", "2015-05-01", d, 1_00_000, 4_00_000) for n, d in (("Bar", "2024-06-03"), ("Ring", "2024-09-02")))
    got = _gains([before, after], year="2025-26")[0]
    paths = {b["title"]: b["boxes"][0]["json_path"] for b in got["blocks"]}
    assert ".SaleofAssetNA_BE." in paths["Other assets held long term, sold before 23 July 2024"]
    assert ".SaleofAssetNA." in paths["Other assets held long term, sold from 23 July 2024"]
    earlier, later = (_of(got, f"Other assets held long term, sold {w}") for w in ("before", "from"))
    assert earlier["AquisitCost"] > 1_00_000 == later["AquisitCost"]                       # indexed before the change, plain from it


def test_a_listed_bond_of_that_year_sold_before_the_change_is_named_and_not_placed():
    bond = sale("Bond", "bonds", "2015-05-01", "2024-06-03", 1_00_000, 1_20_000, is_listed_security=True)
    got = _gains([bond], year="2025-26")[0]
    (block,) = got["blocks"]
    assert block["boxes"] == [] and block["says"][0].startswith("Not placed.")
    assert _of(_gains([sale("Bond", "bonds", "2015-05-01", "2023-06-01", 1_00_000, 1_20_000, is_listed_security=True)], year="2024-25")[0],
               "Listed securities")["BalanceCG"] == 20_000


def test_an_old_share_takes_the_value_of_31_january_2018_and_the_rest_are_one_row():
    got = _gains(every_kind("2025-06-02")[3:6])
    shares = got[1]
    old = _of({"blocks": [shares["blocks"][0]]}, "Old share")
    assert (old["AcquisitionCost"], old["TotFairMktValueCapAst"], old["LTCGBeforelowerB1B2"]) == (1_00_000, 3_00_000, 3_00_000)    # rule 487
    assert old["CostAcqWithoutIndx"] == 3_00_000 and old["Balance"] == 2_00_000                                                       # rules 486 and 490
    unknown = _of({"blocks": [shares["blocks"][1]]}, "Old share, no value")
    assert unknown["CostAcqWithoutIndx"] == 1_00_000 and "not on the register" in unknown["says"] and "key it in" in unknown["says"]
    assert "TotFairMktValueCapAst" not in unknown, "a value nobody gave was shown as nil"
    rest = _of(shares, "Consolidated")
    assert (rest["TotFairMktValueCapAst"], rest["LTCGBeforelowerB1B2"], rest["Balance"]) == (0, 0, 1_50_000)                         # rule 492
    assert _of(shares, "Totals")["TotalBalance112A"] == 2_00_000 - 10_000 + 1_50_000                                                 # rule 491
    in_cg = _of(got[0], "Listed shares and equity funds held long term")
    assert (in_cg["BalanceCG"], in_cg["DeductionUs54F"], in_cg["CapgainonAssets"]) == (3_40_000, 1_00_000, 2_40_000)                 # rules 393 and 394


def test_a_loss_on_crypto_is_nil_in_its_row_and_not_in_the_total():
    got = _gains(every_kind("2025-06-02")[-2:])
    assert _of({"blocks": [got[1]["blocks"][1]]}, "Coin at a loss")["IncomeFromVDA"] == 0
    assert _of(got[1], "Total")["TotIncCapGain"] == 50_000 == _of(got[0], "Crypto")["IncmFromVDATrnsf"]                              # rules 438 and 503


def test_the_register_and_the_computation_are_compared_and_a_loss_is_nil():
    gold = sale("Gold", "gold", "2015-05-01", "2025-06-02", 1_00_000, 2_50_000)
    assert _gains([gold], heads={"capital_gains_long_term": 1_50_000_00, "capital_gains_short_term": 0})[0]["says"] == []
    assert "long-term gains come to ₹1,50,000" in _gains([gold], heads={"capital_gains_long_term": 9_00_000_00})[0]["says"][0]
    lost = sale("Gold", "gold", "2015-05-01", "2025-06-02", 3_00_000, 2_50_000)
    assert _gains([lost], heads={"capital_gains_long_term": 0})[0]["says"] == []
    # a computation with a gain and an empty register is said too, and a client with neither gets no schedule
    assert "come to ₹0" in _gains([], heads={"capital_gains_short_term": 10_000_00})[0]["says"][0]
    assert _gains([], heads={"capital_gains_short_term": 0}) == []


def test_a_year_whose_layout_is_not_held_is_not_called_a_form_with_no_schedule():
    houses = schedule_hp_rows.schedule("ITR-2", "2027-28", HOUSES[1:2], fy="2026-27", use_new_regime=False)
    (gains,) = _gains(every_kind("2026-06-02"), "ITR-2", "2027-28")
    for got in (houses, gains):
        assert got["blocks"] == [] and "file layout" in got["says"][0] and "client's form" not in got["says"][0]


@pytest.mark.parametrize("form", ["ITR-1", "ITR-4"])
def test_a_form_with_no_capital_gains_schedule_says_so(form):
    (only,) = _gains(every_kind("2025-06-02"), form)
    assert only["blocks"] == [] and "Check that it is the client's form" in only["says"][-1]

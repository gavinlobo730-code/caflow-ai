"""The rate registries' entries for FY 2023-24 and FY 2024-25 are the words of the Acts that charge those years (POST-A-721).

Every lookup falls back to the latest year when a year is missing, so until these entries existed a return for either year was
computed at FY 2026-27's slabs, rebate and capital-gains rates and said nothing. Each figure below is pinned twice: to the line of
the stored text it was read from, and to the constant. The texts are in docs/compliance/sources/income-tax.

  AY 2024-25 (FY 2023-24) ... the Finance (No. 2) Act 2024, s.2(1) and Part I of the First Schedule
  AY 2025-26 (FY 2024-25) ... the Finance Act 2025, s.2(1) and Part I of the First Schedule
  the new regime's tables ... s.115BAC(1A)(i) and (ii) of the Income-tax Act
  the capital-gains rates ... ss.111A, 112 and 112A as the Finance (No. 2) Act 2024 (ss.29 to 31) split them on 23-07-2024
"""
from __future__ import annotations

from datetime import date
from pathlib import Path

import pytest

from domain.income_tax import computable_years, entity_rates, gains_by_rate, minimum_tax, presumptive
from domain.income_tax import statutory_rates as sr
from domain.income_tax.itr_engine import ITREngine, ITRComputeRequest

SOURCES = Path(__file__).resolve().parents[3] / "docs" / "compliance" / "sources" / "income-tax"


def _text(name: str) -> str:
    return " ".join((SOURCES / name).read_text(encoding="utf-8").split())


FA23, FN24, FA25, FA18 = (_text(n) for n in ("finance-act-2023.txt", "finance-no-2-act-2024.txt", "finance-act-2025.txt",
                                              "finance-act-2018-s33-section-112A.txt"))
BAC, S87A, S111A, S112, S112A = (_text(f"ita-1961-{s}.txt") for s in ("s115BAC", "s87A", "s111A", "s112", "s112A"))
PAGES = _text("ita-1961-pages-0401-0500.txt")
R23, R24, R25, R26 = (sr.RATES_BY_FY[y] for y in ("2023-24", "2024-25", "2025-26", "2026-27"))
LAKH = 1_00_000 * 100
CRORE = 100 * LAKH


def _limits(slabs):
    return [(b.upto_paise, b.rate_percent) for b in slabs]


def _part_one(act: str) -> str:
    """Part I of the First Schedule: the rates for the assessment year the Act's s.2(1) names."""
    start = act.index("PART I INCOME-TAX Paragraph A")
    return act[start:act.index("PART II", start)]


# ── Which Act charges which year ─────────────────────────────────────────────────────────────────────────────────────────────

def test_each_act_names_the_assessment_year_its_part_one_charges():
    assert "2. (1) Subject to the provisions of sub-sections (2) and (3), for the assessment year commencing on the 1st day of April, 2024" in FN24
    assert "for the assessment year commencing on the 1st April, 2025" in FA25


# ── The new regime: s.115BAC(1A)(i) and (ii) ─────────────────────────────────────────────────────────────────────────────────

def test_the_new_regime_table_of_fy_2023_24_is_clause_i():
    table = ("assessment year beginning on the 1st day of April, 2024, shall be computed at the rate of tax given in the following "
             "Table, namely:— TABLE Sl. No. Total income Rate of tax (1) (2) (3) 1. Upto Rs. 3,00,000 Nil 2. From Rs. 3,00,001 to "
             "Rs. 6,00,000 5 per cent 3. From Rs. 6,00,001 to Rs. 9,00,000 10 per cent 4. From Rs. 9,00,001 to Rs. 12,00,000 15 per "
             "cent 5. From Rs. 12,00,001 to Rs. 15,00,000 20 per cent 6. Above Rs. 15,00,000 30 per cent")
    assert table in BAC
    assert _limits(R23.new_regime_slabs) == [(3 * LAKH, 0), (6 * LAKH, 5), (9 * LAKH, 10), (12 * LAKH, 15), (15 * LAKH, 20), (None, 30)]


def test_the_new_regime_table_of_fy_2024_25_is_clause_ii():
    table = ("the 1st day of April, 2025, shall be computed at the rate of tax given in the following Table, namely:— TABLE Sl. No. "
             "Total income Rate of tax (1) (2) (3) 1. Upto Rs. 3,00,000 Nil 2. From Rs. 3,00,001 to Rs. 7,00,000 5 per cent 3. From "
             "Rs. 7,00,001 to Rs. 10,00,000 10 per cent 4. From Rs. 10,00,001 to Rs. 12,00,000 15 per cent 5. From Rs. 12,00,001 to "
             "Rs. 15,00,000 20 per cent 6. Above Rs. 15,00,000 30 per cent.")
    assert table in BAC
    assert _limits(R24.new_regime_slabs) == [(3 * LAKH, 0), (7 * LAKH, 5), (10 * LAKH, 10), (12 * LAKH, 15), (15 * LAKH, 20), (None, 30)]


# ── The old regime: Paragraph A of Part I ────────────────────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("act, rates", [(FN24, R23), (FA25, R24)], ids=["fy-2023-24", "fy-2024-25"])
def test_the_old_regime_slabs_are_paragraph_a(act, rates):
    """The Gazette sets each slab and its rate in two columns, so a row's words are interleaved in the text and the two prints
    break them at different places. What is pinned is each item's own words in order: its limits, and the tax "plus" rate of each
    step, which fixes the rate of the step below it (Rs 12,500 is 5 per cent. of Rs 2,50,000 to Rs 5,00,000, and so on)."""
    part = _part_one(act)
    general = part[part.index("(I) In the case of every individual other than"):part.index("(II) In the case of every individual, being a resident")]
    senior = part[part.index("(II) In the case of every individual, being a resident"):part.index("(III) In the case of every individual, being a resident")]
    very_senior = part[part.index("(III) In the case of every individual, being a resident"):part.index("Surcharge on income-tax")]
    for item, words in ((general, ("Rs. 2,50,000", "5 per cent. of the amount by which the", "Rs.12,500 plus 20 per cent. of the",
                                   "Rs. 1,12,500 plus 30 per cent. of the", "exceeds Rs.10,00,000.")),
                        (senior, ("Rs. 3,00,000", "5 per cent. of the amount by which the", "Rs.10,000 plus 20 per cent. of the",
                                  "Rs. 1,10,000 plus 30 per cent. of the", "exceeds Rs.10,00,000.")),
                        (very_senior, ("Rs. 5,00,000", "20 per cent. of the amount by which", "Rs. 1,00,000 plus 30 per cent. of the",
                                       "exceeds Rs. 10,00,000."))):
        at = 0
        for w in words:
            assert w in item[at:], w
            at = item.index(w, at)
    assert "5 per cent." not in very_senior                # the very senior have no 5 per cent. step
    assert _limits(rates.old_regime_slabs_general) == [(int(2.5 * LAKH), 0), (5 * LAKH, 5), (10 * LAKH, 20), (None, 30)]
    assert _limits(rates.old_regime_slabs_senior) == [(3 * LAKH, 0), (5 * LAKH, 5), (10 * LAKH, 20), (None, 30)]
    assert _limits(rates.old_regime_slabs_very_senior) == [(5 * LAKH, 0), (10 * LAKH, 20), (None, 30)]


@pytest.mark.parametrize("act, rates", [(FN24, R23), (FA25, R24)], ids=["fy-2023-24", "fy-2024-25"])
def test_the_surcharge_ladder_is_paragraph_a(act, rates):
    part = _part_one(act)
    for words in ("exceeding fifty lakh rupees but not exceeding one crore rupees, at the rate of ten per cent. of such income-tax",
                  "exceeding one crore rupees, but not exceeding two crore rupees, at the rate of fifteen per cent. of such income-tax",
                  "exceeding two crore rupees but not exceeding five crore rupees, at the rate of twenty-five per cent. of such income-tax",
                  "exceeding five crore rupees, at the rate of thirty-seven per cent. of such income-tax"):
        assert words in part, words
    assert [(b.above_paise, b.rate_percent) for b in rates.surcharge_brackets] == [
        (50 * LAKH, 10), (1 * CRORE, 15), (2 * CRORE, 25), (5 * CRORE, 37)]
    assert rates.capital_gains_surcharge_cap_percent == 15


@pytest.mark.parametrize("act, rates", [(FN24, R23), (FA25, R24)], ids=["fy-2023-24", "fy-2024-25"])
def test_the_new_regime_surcharge_stops_at_twenty_five_per_cent(act, rates):
    """The proviso to s.2(3) for income chargeable under s.115BAC(1A): its top step is 25 per cent., with no 37 per cent. step."""
    start = act.index("Provided also that in respect of income chargeable to tax under sub-section (1A) of section 115BAC")
    proviso = act[start:start + 1600]
    assert "exceeding two crore rupees, at the rate of twenty-five per cent. of such income-tax" in proviso
    assert "thirty-seven" not in proviso
    assert rates.new_regime_surcharge_cap_percent == 25


@pytest.mark.parametrize("act, rates", [(FN24, R23), (FA25, R24)], ids=["fy-2023-24", "fy-2024-25"])
def test_the_cess_is_four_per_cent(act, rates):
    assert "“Health and Education Cess on income-tax”, calculated at the rate of four per cent." in act
    assert rates.cess_percent == 4


# ── s.87A and the standard deduction ─────────────────────────────────────────────────────────────────────────────────────────

def test_the_new_regime_rebate_of_both_years_is_the_finance_act_2023s():
    assert ("44. In section 87A of the Income-tax Act, the following proviso shall be inserted with section 87A. effect from the "
            "1st day of April, 2024") in FA23
    assert "(a) does not exceed seven hundred thousand rupees" in FA23
    assert "one hundred per cent. of such income-tax or an amount of twenty-five thousand rupees, whichever is less" in FA23
    # The Rs 12 lakh and Rs 60,000 that replaced them, and the proviso that limits the rebate to the tax at the s.115BAC(1A) rates,
    # all begin on 1-4-2026 (assessment year 2026-27, FY 2025-26).
    assert '2. Sub. for "seven" by Act No. 7 of 2025, w.e.f. 1-4-2026.' in S87A
    assert "5. Ins. by Act No. 7 of 2025, w.e.f. 1-4-2026." in S87A
    for rates in (R23, R24):
        assert rates.new_regime_rebate == sr.RebateRule(7 * LAKH, 25_000 * 100, marginal_relief=True, capped_at_slab_tax=True,
                                                          slab_tax_cap_is_the_departments=True)   # by the return form, POST-A-871
        assert rates.old_regime_rebate == sr.RebateRule(5 * LAKH, 12_500 * 100, marginal_relief=False)
    for rates in (R25, R26):                                                                        # by the second proviso itself
        assert rates.new_regime_rebate.capped_at_slab_tax and not rates.new_regime_rebate.slab_tax_cap_is_the_departments


def test_the_standard_deduction_is_rs_50_000_until_the_new_regime_gets_rs_75_000():
    # FY 2023-24: the new regime allows s.16(ia), because s.115BAC(2)(i) for sub-section (1A) excludes only clauses (ii) and (iii).
    assert "or clause (ii) or clause (iii) of section 16" in FA23
    assert R23.new_regime_standard_deduction_paise == R23.old_regime_standard_deduction_paise == 50_000 * 100
    # FY 2024-25: the proviso to s.16(ia), from 1-4-2025, for a case computed under clause (ii) of s.115BAC(1A).
    assert ("In section 16 of the Income-tax Act, in clause (ia), the following proviso Amendment of shall be inserted with effect "
            "from the 1st day of April, 2025") in FN24
    assert "for the words “fifty thousand rupees”, the words “seventy-five thousand rupees” had been substituted" in FN24
    assert R24.new_regime_standard_deduction_paise == 75_000 * 100 and R24.old_regime_standard_deduction_paise == 50_000 * 100


# ── Capital gains: one rate for FY 2023-24, two for FY 2024-25 ───────────────────────────────────────────────────────────────

def test_the_capital_gains_rates_of_fy_2023_24():
    # s.112A as the Finance Act 2018 inserted it, and the Finance Act 2023's Part II still reading it so for FY 2023-24.
    assert "calculated on such long-term capital gains exceeding one lakh rupees at the rate of ten per cent." in FA18
    assert "referred to in section 112A exceeding one lakh rupees" in FA23
    assert (R23.stcg_111a_rate_bps, R23.ltcg_112a_rate_bps, R23.ltcg_112a_exemption_paise, R23.ltcg_112_other_rate_bps) == (
        1500, 1000, 1 * LAKH, 2000)
    assert R23.capital_gains_before_split is None


def test_the_capital_gains_rates_of_fy_2024_25_turn_on_23_july_2024():
    s111a = FN24[FN24.index("29. In section 111A of the Income-tax Act"):FN24.index("30. In section 112 of the Income-tax Act")]
    assert "(a) at the rate of fifteen per cent. for any transfer which takes place before the 23rd day of July, 2024; and" in s111a
    assert "(b) at the rate of twenty per cent. for any transfer which takes place on or after the 23rd day of July, 2024" in s111a
    s112 = FN24[FN24.index("30. In section 112 of the Income-tax Act"):FN24.index("31. In section 112A of the Income-tax Act")]
    assert "twenty per cent. for any transfer which takes place before the 23rd day of July, 2024" in s112
    assert "twelve and one-half per cent. for any transfer which takes place on or after the 23rd day of July, 2024" in s112
    s112a = FN24[FN24.index("31. In section 112A of the Income-tax Act"):][:2500]
    assert "exceeding one lakh twenty-five thousand rupees" in s112a
    assert "ten per cent. for any transfer which takes place before the 23rd day of July, 2024" in s112a
    assert "twelve and one-half per cent. for any transfer which takes place on or after the 23rd day of July, 2024" in s112a
    assert R24.capital_gains_before_split == sr.CapitalGainsBeforeSplit(
        transfers_before=date(2024, 7, 23), stcg_111a_rate_bps=1500, ltcg_112a_rate_bps=1000, ltcg_112_other_rate_bps=2000)
    assert (R24.stcg_111a_rate_bps, R24.ltcg_112a_rate_bps, R24.ltcg_112a_exemption_paise, R24.ltcg_112_other_rate_bps) == (
        2000, 1250, 125_000 * 100, 1250)
    # The later years have no split and hold the later rates alone.
    assert R25.capital_gains_before_split is None and R26.capital_gains_before_split is None


def test_the_engine_refuses_a_gain_of_fy_2024_25_that_is_not_split():
    out = ITREngine().compute(ITRComputeRequest(fy="2024-25", gross_salary_paise=12 * LAKH, capital_gains_stcg_paise=2 * LAKH))
    assert any("two rates, by the day of transfer" in e for e in out.validation_errors), out.validation_errors
    assert out.total_tax_paise == 0


def test_a_split_gain_is_charged_at_each_parts_own_rate_and_the_exemption_goes_to_the_dearer_part():
    rows, refusals, notes = gains_by_rate.rows_for(
        R24, gross={"stcg": 4 * LAKH, "ltcg": 5 * LAKH, "ltcg_other": 0}, net={"stcg": 4 * LAKH, "ltcg": 5 * LAKH, "ltcg_other": 0},
        before_split={"stcg": 1 * LAKH, "ltcg": 2 * LAKH, "ltcg_other": 0})
    assert not refusals
    by = {(r.key, r.rate_bps): r for r in rows if r.gross_paise}
    assert by[("stcg", 1500)].base_paise == 1 * LAKH and by[("stcg", 2000)].base_paise == 3 * LAKH
    # The Rs 1,25,000 comes off the 12.5 per cent. part: 3,00,000 - 1,25,000 = 1,75,000; the 10 per cent. part is whole.
    assert by[("ltcg", 1250)].base_paise == 175_000 * 100 and by[("ltcg", 1000)].base_paise == 2 * LAKH
    assert any("higher rate first" in n for n in notes)


def test_a_before_part_larger_than_its_gain_is_refused():
    _, refusals, _ = gains_by_rate.rows_for(R24, gross={"stcg": 1 * LAKH, "ltcg": 0, "ltcg_other": 0},
                                            net={"stcg": 1 * LAKH, "ltcg": 0, "ltcg_other": 0},
                                            before_split={"stcg": 2 * LAKH, "ltcg": 0, "ltcg_other": 0})
    assert refusals


def test_a_year_with_one_rate_gives_the_three_rows_it_always_gave():
    rows, refusals, _ = gains_by_rate.rows_for(R25, gross={"stcg": 1 * LAKH, "ltcg": 3 * LAKH, "ltcg_other": 2 * LAKH},
                                               net={"stcg": 1 * LAKH, "ltcg": 3 * LAKH, "ltcg_other": 2 * LAKH}, before_split=None)
    assert not refusals
    assert [(r.key, r.rate_bps, r.base_paise) for r in rows] == [
        ("stcg", 2000, 1 * LAKH), ("ltcg", 1250, 175_000 * 100), ("ltcg_other", 1250, 2 * LAKH)]


WORKBOOKS = " ".join((SOURCES / "itr2-utilities-rebate-87a-ay-2024-25-and-2025-26.txt").read_text(encoding="utf-8").split())


def test_the_departments_workbooks_take_the_rebate_off_the_slab_tax_alone():
    """What the two years' ITR-2 workbooks do, as stored: the tax less every special-rate tax, and the income less every special-rate income."""
    assert "MAX(0,sheet9.TaxPayableOnTotInc-SI.TotSplRateIncTax)" in WORKBOOKS
    assert "Sheet8b.TotalIncome+DTAA_INCOME_CG-SI.TotSplRateIncome" in WORKBOOKS
    assert "IF((TotalIncome.INCD_New)<=700000,MIN(TotalTaxPayable.INCD_New,25000)" in WORKBOOKS
    assert "available only on the income taxable at normal rates" in WORKBOOKS


@pytest.mark.parametrize("fy, stcg_before, tax_on_gain", [("2023-24", None, 15_000), ("2024-25", 0, 20_000)])
def test_the_rebate_of_both_years_keeps_to_the_slab_tax_and_the_sections_words_are_said(fy, stcg_before, tax_on_gain):
    """Rs 5,00,000 of slab income and a s.111A gain of Rs 1,00,000 under the new regime (POST-A-871). The slab tax (Rs 10,000 in both
    years) is rebated in full; the tax on the gain is payable. Until this change the rebate was set against the gain's tax too and the
    whole tax came out nil or nearly so."""
    salary = 550_000 if fy == "2023-24" else 575_000
    split = {} if stcg_before is None else {"capital_gains_before_split": {"stcg": stcg_before, "ltcg": 0, "ltcg_other": 0}}
    out = ITREngine().compute(ITRComputeRequest(fy=fy, gross_salary_paise=salary * 100, capital_gains_stcg_paise=1 * LAKH,
                                                use_new_regime=True, **split))
    assert not out.validation_errors
    assert out.rebate_87a_paise == 10_000 * 100
    assert out.tax_before_cess_paise == tax_on_gain * 100
    said = [w for w in out.warnings if "applies only from assessment year 2026-27" in w]
    assert len(said) == 1 and "lower the tax by ₹15,000 before cess" in said[0] and "ITR-2 workbook" in said[0]
    assert not any("compares the ₹7,00,000 limit" in w for w in out.warnings), "under the limit either way, so the workbook agrees"


def test_above_seven_lakh_with_the_gains_the_workbooks_own_figure_is_named_and_not_used():
    """Rs 6,00,000 of slab income and Rs 4,00,000 of s.111A gains: total income is over Rs 7,00,000, so the section gives no rebate (the
    tax of Rs 75,000 is less than the Rs 3,00,000 above the limit). The workbook tests the limit on the Rs 6,00,000 and fills in the slab
    tax of Rs 15,000."""
    out = ITREngine().compute(ITRComputeRequest(fy="2023-24", gross_salary_paise=650_000 * 100, capital_gains_stcg_paise=4 * LAKH,
                                                use_new_regime=True))
    assert out.rebate_87a_paise == 0 and out.tax_before_cess_paise == 75_000 * 100
    said = [w for w in out.warnings if "compares the ₹7,00,000 limit with the income without the gains" in w]
    assert len(said) == 1 and "rebate of ₹15,000 here" in said[0]


@pytest.mark.parametrize("regime_new, gain", [(True, 0), (False, 1 * LAKH)], ids=["no gain", "the old regime"])
def test_nothing_is_said_where_the_readings_agree(regime_new, gain):
    out = ITREngine().compute(ITRComputeRequest(fy="2023-24", gross_salary_paise=450_000 * 100, capital_gains_stcg_paise=gain,
                                                use_new_regime=regime_new))
    assert not any("ITR-2 workbook" in w for w in out.warnings)


def test_the_rebate_of_fy_2025_26_keeps_to_the_slab_tax():
    out = ITREngine().compute(ITRComputeRequest(fy="2025-26", gross_salary_paise=875_000 * 100, capital_gains_stcg_paise=1 * LAKH,
                                                use_new_regime=True))
    assert not out.validation_errors
    assert not any("applies only from assessment year 2026-27" in w for w in out.warnings)
    assert out.capital_gains_tax_paise == 20_000 * 100 and out.tax_before_cess_paise >= 20_000 * 100


def test_the_register_offer_charges_each_112a_transfer_the_rate_of_its_own_day():
    """Two listed-equity gains in FY 2024-25: Rs 2,00,000 on 1 May 2024 (10 per cent.) and Rs 3,00,000 on 1 September 2024 (12.5 per
    cent.). The year's tax takes the Rs 1,25,000 off the dearer part: 1,75,000 at 12.5% = 21,875, and 2,00,000 at 10% = 20,000,
    so 41,875 in all. In date order the first gain carries what the tax had reached by then (75,000 at 10% = 7,500) and the
    second the rest."""
    from domain.income_tax.unforeseen_offer import Transfer, offer
    transfers = [Transfer("a", "2024-05-01", "Section 112A", 2 * LAKH, 0), Transfer("b", "2024-09-01", "Section 112A", 3 * LAKH, 0)]
    offers, notes = offer(transfers, "2024-25", None, assessee_kind="individual")
    assert [o.tax_before_surcharge_paise for o in offers] == [7_500 * 100, 34_375 * 100]
    assert any("10% on a transfer before 23 July 2024 and 12.5% from that day" in n for n in notes)
    assert any(n.startswith("The ₹1,25,000 §112A exemption is annual") for n in notes)
    # A year with one rate is worked as it always was, and says its own exemption.
    later = [Transfer("a", "2025-05-01", "Section 112A", 2 * LAKH, 0), Transfer("b", "2025-12-01", "Section 112A", 3 * LAKH, 0)]
    offers, notes = offer(later, "2025-26", None, assessee_kind="individual")
    assert sum(o.tax_before_surcharge_paise for o in offers) == (5 * LAKH - 125_000 * 100) * 1250 // 10_000
    earlier = [Transfer("a", "2023-05-01", "Section 112A", 2 * LAKH, 0)]
    offers, notes = offer(earlier, "2023-24", None, assessee_kind="individual")
    assert [o.tax_before_surcharge_paise for o in offers] == [10_000 * 100]            # (2,00,000 - 1,00,000) at 10%
    assert any(n.startswith("The ₹1,00,000 §112A exemption is annual") for n in notes)


# ── Firms and companies, the presumptive limits and the minimum taxes ────────────────────────────────────────────────────────

@pytest.mark.parametrize("act, fy, turnover_year, foreign", [(FN24, "2023-24", "2021-22", 40), (FA25, "2024-25", "2022-23", 35)])
def test_the_firm_and_company_rates_are_paragraphs_c_and_e(act, fy, turnover_year, foreign):
    part = _part_one(act)
    rates = entity_rates.RATES_BY_FY[fy]
    assert "In the case of every firm,— Rate of income-tax On the whole of the total income 30 per cent." in part
    firm = part[part.index("Paragraph C"):part.index("Paragraph D")]
    assert "in the case of every firm, having a total" in firm and "income exceeding one crore rupees" in firm
    assert "at the rate of twelve per cent. of such income-tax" in firm
    assert [(b.above_paise, b.rate_percent) for b in rates.firm_surcharge] == [(1 * CRORE, 12)]
    company = part[part.index("Paragraph E"):]
    assert f"in the previous year {turnover_year} does" in company and "four hundred crore rupees" in company
    assert "25 per cent. of the total" in company and "30 per cent. of the total income." in company
    balance = company[company.index("(ii) on the balance, if any, of the"):][:70]
    assert f"{foreign} per cent." in balance and "50 per cent.;" in company
    assert "at the rate of seven per cent. of such income-tax" in part and "at the rate of two per cent. of such income-tax" in part
    assert (rates.firm_rate_percent, rates.company_rate_percent, rates.company_concessional_rate_percent) == (30, 30, 25)
    assert rates.company_turnover_limit_paise == 400 * CRORE and entity_rates.turnover_reference_fy(fy) == turnover_year
    assert rates.foreign_company_rate_percent == foreign and rates.foreign_company_legacy_agreement_rate_percent == 50
    assert [(b.above_paise, b.rate_percent) for b in rates.company_surcharge] == [(1 * CRORE, 7), (10 * CRORE, 12)]
    assert [(b.above_paise, b.rate_percent) for b in rates.foreign_company_surcharge] == [(1 * CRORE, 2), (10 * CRORE, 5)]
    assert rates.spv_concessional_surcharge_percent is None       # serial 9A is the Finance Act 2026's, for FY 2026-27 alone
    # ss.115BAA and 115BAB, and the flat ten per cent. surcharge of the proviso to s.2(3).
    assert "computed at the rate of twenty-two per cent, if the conditions contained in sub-section (2) are satisfied" in PAGES
    assert "computed at the rate of fifteen per cent, if the conditions contained in sub-section (2) are satisfied" in PAGES
    assert "chargeable to tax under section 115BAA or section 115BAB" in act
    assert (rates.s115baa_rate_percent, rates.s115bab_rate_percent, rates.concessional_surcharge_percent) == (22, 15, 10)


def test_the_presumptive_limits_of_both_years_are_the_finance_act_2023s_provisos():
    assert "16. In section 44AD of the Income-tax Act" in FA23 and "17. In section 44ADA of the Income-tax Act" in FA23
    assert "inserted with effect from the 1st day of April, 2024" in FA23
    assert 'for the words "two crore rupees", the words "three crore rupees" had been substituted' in FA23
    assert 'for the words "fifty lakh rupees", the words "seventy-five lakh rupees" had been substituted' in FA23
    assert "does not exceed five per cent. of the total turnover or gross receipts of such previous year" in FA23
    for fy in ("2023-24", "2024-25"):
        held = presumptive.LIMITS_BY_FY[fy]
        assert (held.s44ad_turnover_limit_paise, held.s44ad_enhanced_turnover_limit_paise) == (2 * CRORE, 3 * CRORE)
        assert (held.s44ada_receipts_limit_paise, held.s44ada_enhanced_receipts_limit_paise) == (50 * LAKH, 75 * LAKH)
        assert held.enhanced_limit_cash_receipts_percent == 5 and held.fy == fy and held.verified


def test_the_minimum_taxes_of_both_years_are_the_1961_acts():
    assert ('commencing on or after the 1st day of April, 2020, the provisions of this sub-section shall have effect as if for the '
            'words "eighteen and one-half per cent" occurring at both the places, the words "fifteen per cent" had been substituted'
            ) in _text("ita-1961-s115JB.txt")
    assert "liable to pay income-tax on such total income at the rate of eighteen and one-half per cent" in _text("ita-1961-s115JC.txt")
    assert "does not exceed twenty lakh rupees" in PAGES
    for fy in ("2023-24", "2024-25"):
        held = minimum_tax.RATES_BY_FY[fy]
        assert (held.mat_rate_percent, held.amt_rate_percent_x10, held.amt_threshold_paise, held.credit_carry_forward_years) == (
            15, 185, 20 * LAKH, 15)
        assert held.mat_credit_arises and held.mat_cite == "§115JB" and held.fy == fy and held.verified
        assert minimum_tax.year_not_held(fy) is None


# ── The deduction limits the engine holds once, for every year ──────────────────────────────────────────────────────────────

def test_no_act_between_the_two_years_and_fy_2025_26_moved_a_deduction_limit_the_engine_holds():
    """The engine keeps s.80C, s.80CCD(1B), s.80D, s.80TTA, s.80TTB, s.24(b) and s.71(3A) as one figure each, read for FY 2025-26.
    They are FY 2023-24's and FY 2024-25's too because none of the three Acts in between amends those sections."""
    import re
    interim = _text("finance-act-2024-interim.txt")
    amended = {name: set(re.findall(r"\b\d+\. In section ([0-9A-Z-]+) of the Income-tax Act", act))
               for name, act in (("the Finance Act 2024", interim), ("the Finance (No. 2) Act 2024", FN24), ("the Finance Act 2025", FA25))}
    assert all(len(found) >= 5 for found in amended.values()), "the amendment headings are no longer being read"
    assert {"80CCD", "115BAC"} <= amended["the Finance (No. 2) Act 2024"] and {"80CCD", "87A"} <= amended["the Finance Act 2025"]
    for name, found in amended.items():
        assert not found & {"80C", "80D", "80TTA", "80TTB", "24", "71"}, (name, found)
    # s.80CCD's two amendments, neither of which moves the Rs 50,000 of sub-section (1B).
    assert ("25. In section 80CCD of the Income-tax Act, in sub-section (2), the following section 80CCD. proviso shall be inserted "
            "with effect from the 1st day of April, 2025") in FN24
    assert "the aggregate amount of deduction under this sub-section shall not exceed fifty thousand rupees" in FA25
    from domain.income_tax import itr_engine
    assert itr_engine.LIMIT_80CCD1B_PAISE == 50_000 * 100
    assert [itr_engine.section_80ccd2_cap_percent(is_government_employee=False, use_new_regime=True, fy=fy)
            for fy in ("2023-24", "2024-25", "2025-26")] == [10, 14, 14]


# ── The return's field paths are one assessment year's ──────────────────────────────────────────────────────────────────────

def test_an_earlier_years_return_is_placed_on_that_years_own_form_or_on_none():
    from domain.income_tax.itr_json import build_itr_payload, itr_field_placements
    held = build_itr_payload(form="ITR-2", assessment_year="2026-27", total_tax_paise=1_000_00)
    # POST-A-609: the two years before it are held now, each on its own schema; the year before those is held on none.
    for year in ("2025-26", "2024-25"):
        own = build_itr_payload(form="ITR-2", assessment_year=year, total_tax_paise=1_000_00)
        assert own.schema_is_verified and any(p["json_path"] for p in itr_field_placements(own)), year
    earlier = build_itr_payload(form="ITR-2", assessment_year="2023-24", total_tax_paise=1_000_00)
    assert held.schema_is_verified and any(p["json_path"] for p in itr_field_placements(held))
    assert not earlier.schema_is_verified and not earlier.can_emit_file
    assert not any(p["json_path"] for p in itr_field_placements(earlier))
    assert any("2023-24" in n for n in earlier.notes)


# ── What a screen is offered ─────────────────────────────────────────────────────────────────────────────────────────────────

def test_a_year_is_offered_only_when_every_registry_holds_it(monkeypatch):
    assert computable_years.computable_years() == ["2026-27", "2025-26", "2024-25", "2023-24", "2022-23", "2021-22"]
    assert computable_years.capital_gains_split_on("2024-25") == "2024-07-23"
    assert all(computable_years.capital_gains_split_on(y) is None for y in ("2023-24", "2025-26", "2026-27"))
    # A year one registry lacks is not offered, however many of the others hold it.
    monkeypatch.setitem(sr.RATES_BY_FY, "2020-21", R23)
    assert "2020-21" not in computable_years.computable_years()


def test_the_latest_verified_year_has_not_moved():
    assert sr.LATEST_VERIFIED_FY == entity_rates.LATEST_VERIFIED_FY == presumptive.LATEST_VERIFIED_FY \
        == minimum_tax.LATEST_VERIFIED_FY == "2026-27"
    assert R23.verified and R24.verified and R23.fy == "2023-24" and R24.fy == "2024-25"

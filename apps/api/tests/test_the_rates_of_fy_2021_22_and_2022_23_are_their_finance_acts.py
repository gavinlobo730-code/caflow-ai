"""The registries' entries for FY 2021-22 and FY 2022-23 are the words of the Acts that charge those years (POST-A-959).

An updated return can be given for forty-eight months from the end of the assessment year (section 139(8A)), so of FY 2021-22 until 31 March 2027
and of FY 2022-23 until 31 March 2028. Until these entries existed the computation did not offer either year. Each figure is held to the stored text
it was read from (docs/compliance/sources/income-tax) and to the constant; the figures of whole returns below are worked by hand.

  AY 2022-23 (FY 2021-22) ... the Finance Act 2022, s.2 and Part I of the First Schedule
  AY 2023-24 (FY 2022-23) ... the Finance Act 2023, the same
  the Department's own return of both years ... itr-utilities-ay-2022-23-and-2023-24.txt
"""
from __future__ import annotations

import re
from pathlib import Path

import pytest

from domain.income_tax import computable_years, entity_rates, minimum_tax, presumptive, regime_election, trust_income
from domain.income_tax import statutory_rates as sr
from domain.income_tax.itr_engine import ITRComputeRequest, ITREngine
from domain.income_tax.unforeseen_offer import Transfer, offer

SOURCES = Path(__file__).resolve().parents[3] / "docs" / "compliance" / "sources" / "income-tax"
LAKH = 1_00_000 * 100
CRORE = 100 * LAKH
YEARS = ("2021-22", "2022-23")


def _text(name: str) -> str:
    raw = (SOURCES / name).read_text(encoding="utf-8")
    return " ".join(re.sub(r"(?m)^.*THE GAZETTE OF INDIA EXTRAORDINARY.*$", "", raw).split())       # the page headings of the Gazette's own print


FA22, FA23, UTILITIES = _text("finance-act-2022.txt"), _text("finance-act-2023.txt"), _text("itr-utilities-ay-2022-23-and-2023-24.txt")
BAC, S87A = _text("ita-1961-s115BAC.txt"), _text("ita-1961-s87A.txt")
ACT = {"2021-22": FA22, "2022-23": FA23}


def _part_one(act: str) -> str:
    """Part I of the First Schedule: the rates for the assessment year the Act's s.2(1) names."""
    start = act.index("PART I INCOME-TAX Paragraph A")
    return act[start:act.index("PART II RATES FOR DEDUCTION", start)]


def _paragraph(act: str, letter: str, after: str) -> str:
    part = _part_one(act)
    start = part.index(f"Paragraph {letter} ")
    return part[start:part.index(f" Paragraph {after} In the case", start)] if after else part[start:]


def _tax(**asked) -> object:
    return ITREngine().compute(ITRComputeRequest(**asked))


# ── Which Act charges which year ──

def test_each_act_names_the_assessment_year_its_part_one_charges():
    assert "for the assessment year commencing on the 1st day of April, 2022, income-tax shall be charged" in FA22.replace("Income-tax. ", "")
    assert "for the assessment year Income-tax. commencing on the 1st day of April, 2023" in FA23


def test_both_years_are_offered_and_the_old_regime_is_the_one_a_person_is_on():
    assert computable_years.computable_years()[-2:] == ["2022-23", "2021-22"]
    assert [computable_years.default_regime(fy) for fy in computable_years.computable_years()] == ["new"] * 4 + ["old"] * 2
    assert all(computable_years.is_verified(fy) for fy in YEARS)


# ── The slabs, the rebate and the standard deduction ──

@pytest.mark.parametrize("fy", YEARS)
def test_the_old_regime_slabs_are_paragraph_a(fy):
    text = _paragraph(ACT[fy], "A", "B")
    general, senior, very = (text[text.index(a):text.index(b)] for a, b in (("(I) In", "(II) In"), ("(II) In", "(III) In"), ("(III) In", "Surcharge on")))
    r = sr.RATES_BY_FY[fy]
    for words, slabs in ((general, r.old_regime_slabs_general), (senior, r.old_regime_slabs_senior), (very, r.old_regime_slabs_very_senior)):
        assert [int(x) for x in re.findall(r"\b(\d+) per cent\.", words)] == [s.rate_percent for s in slabs[1:]]
        first = {2_50_000: "2,50,000", 3_00_000: "3,00,000", 5_00_000: "5,00,000"}[slabs[0].upto_paise // 100]
        assert f"not Nil; exceed Rs. {first}" in words or f"not exceed Nil; Rs. {first}" in words, words[:400]


@pytest.mark.parametrize("fy", YEARS)
def test_the_new_regime_is_section_115bac_1s_table_at_the_persons_option(fy):
    opening = BAC[:BAC.index("TABLE")]
    assert "being an individual or a Hindu undivided family" in opening and "at the option of such person" in opening
    assert "beginning on or after the 1st day of April, 2021 but before the 1st day of April, 2024" in opening
    table = BAC[BAC.index("TABLE"):BAC.index("Provided that where the person fails")]
    r = sr.RATES_BY_FY[fy]
    assert [int(x) for x in re.findall(r"\b(\d+) per cent", table)] == [s.rate_percent for s in r.new_regime_slabs[1:]]
    limits = [int(x.replace(",", "")) for x in re.findall(r"(?:Upto| to) Rs\. ([\d,]+)", table)]
    assert limits == [s.upto_paise // 100 for s in r.new_regime_slabs[:-1]]
    assert r.new_regime_is_an_option and not sr.RATES_BY_FY["2023-24"].new_regime_is_an_option


@pytest.mark.parametrize("fy", YEARS)
def test_the_rebate_is_the_main_limb_in_both_regimes(fy):
    assert "in section 87a of the income-tax act, the following proviso shall be inserted with" in FA23.replace("section 87A. ", "").lower()
    assert "effect from the 1st day of April, 2024" in FA23
    r = sr.RATES_BY_FY[fy]
    assert r.new_regime_rebate == r.old_regime_rebate == sr.RebateRule(threshold_paise=5 * LAKH, max_rebate_paise=12_500_00, marginal_relief=False)
    assert "five hundred thousand rupees" in S87A
    # A new-regime income just over Rs 5 lakh loses the whole of it: no marginal relief until the proviso.
    assert _tax(other_income_paise=5 * LAKH, fy=fy, use_new_regime=True).total_tax_paise == 0
    assert _tax(other_income_paise=5 * LAKH + 100_00, fy=fy, use_new_regime=True).total_tax_paise == (12_500 + 10) * 104


def test_the_new_regime_gave_up_the_standard_deduction_too():
    assert UTILITIES.count("following allowances cannot be claimed") == 2 and UTILITIES.count("Standard allowance u/s 16(ia)") == 2
    # The Finance Act 2023 wrote "clause (ii) or clause (iii) of section 16" only with effect from 1-4-2024.
    assert "(C) with effect from the 1st day of April, 2024,—" in FA23 and "clause (iii) of section 16" in FA23
    for fy in YEARS:
        assert _tax(gross_salary_paise=12 * LAKH, fy=fy, use_new_regime=True).standard_deduction_paise == 0
        assert _tax(gross_salary_paise=12 * LAKH, fy=fy, use_new_regime=False).standard_deduction_paise == 50_000_00


# ── The surcharge ──

def test_the_ladder_of_fy_2022_23_is_paragraph_a_and_names_section_112():
    text = _paragraph(FA23, "A", "B")
    steps = re.findall(r"exceeding (fifty lakh|one crore|two crore|five crore) rupees.{0,60}?at the rate of (ten|fifteen|twenty-five|thirty-seven) per ?cent", text)
    words = {"ten": 10, "fifteen": 15, "twenty-five": 25, "thirty-seven": 37}
    r = sr.RATES_BY_FY["2022-23"]
    assert [words[p] for _s, p in steps] == [b.rate_percent for b in r.surcharge_brackets]
    assert "dividend or income under the provisions of section 111A, section 112 and section 112A of the Income-tax Act, the rate of surcharge" in text
    assert "consisting of only companies as its members, the rate of surcharge on the amount of income-tax shall not exceed fifteen per cent." in text
    assert r.s112_gains_are_capped and r.aop_of_companies_is_capped and r.surcharge_brackets_as_printed is None


def test_the_limit_of_fy_2021_22_leaves_section_112_out():
    text = _paragraph(FA22, "A", "B")
    assert "by way of dividend or income chargeable under section 111A and section 112A of the Income-tax Act, the rate of surcharge" in text.replace(
        "by way of dividend 58", "by way of dividend")
    assert "section 112 and" not in text and "only companies" not in text
    r = sr.RATES_BY_FY["2021-22"]
    assert not r.s112_gains_are_capped and not r.aop_of_companies_is_capped
    # The Department's workbooks say the same: the s.112 row joins the limited tax only in the later year's.
    first, second = UTILITIES.split("2. THE SAME CELLS")
    assert "Q295 = SI_112A_Tax P296" in first and "Q295 = SI_112A_Tax+'SPI - SI'!I21+" in second


def test_a_section_112_gain_bears_the_whole_surcharge_in_fy_2021_22_and_fifteen_per_cent_after():
    # Rs 1 crore of other income and Rs 3 crore of s.112 gain, old regime: Rs 28,12,500 and Rs 60,00,000 of tax.
    asked = dict(other_income_paise=CRORE, capital_gains_ltcg_other_paise=3 * CRORE, dividend_income_paise=0, use_new_regime=False)
    tax = 28_12_500_00 + 60_00_000_00
    before, after = _tax(fy="2021-22", **asked), _tax(fy="2022-23", **asked)
    assert before.tax_before_cess_paise == after.tax_before_cess_paise == tax
    assert before.surcharge_paise == tax * 25 // 100, "the gain counts towards the Rs 2 crore step, and nothing limits its surcharge"
    assert after.surcharge_paise == tax * 15 // 100, "left out of the step, Rs 1 crore is what is measured, and clause (e) gives 15%"


def test_just_above_a_step_the_sentence_calls_it_capital_gains():
    r = _tax(fy="2021-22", other_income_paise=CRORE, capital_gains_ltcg_other_paise=CRORE + LAKH, dividend_income_paise=0, use_new_regime=False)
    assert any("just above ₹2,00,00,000" in w and "it includes capital gains" in w for w in r.warnings), r.warnings


def test_the_thirty_seven_of_fy_2021_22_is_the_departments_and_the_printed_thirty_five_is_said():
    assert "exceeding five crore rupees, at the rate of thirty-five per cent. of such income-tax" in _paragraph(FA22, "A", "B")
    assert "having a total income exceeding five crore rupees, at the rate of thirty-seven per cent. of such income-tax" in FA22, "s.2(3), of the same persons"
    assert UTILITIES.count("Q281 = IF(B284>50000000,0.37,") == 2
    r = _tax(fy="2021-22", other_income_paise=6 * CRORE, dividend_income_paise=0, use_new_regime=False)
    assert r.surcharge_paise == r.tax_before_cess_paise * 37 // 100
    said = [w for w in r.warnings if "37%" in w]
    assert len(said) == 1 and "35%" in said[0] and "Finance Act 2022" in said[0]
    assert sr.surcharge_printed_otherwise("2021-22", 5 * CRORE) is None, "at Rs 5 crore the two agree"
    assert sr.surcharge_printed_otherwise("2021-22", 6 * CRORE, 2 * CRORE) is None, "the step leaves the dividend and the gains out"
    assert sr.surcharge_printed_otherwise("2022-23", 6 * CRORE) is None


@pytest.mark.parametrize("fy", YEARS)
def test_income_under_section_115bac_bears_paragraph_as_whole_ladder(fy):
    assert ("income is chargeable to tax under section 115BAC of the Income-tax Act, the income-tax computed under this sub-section shall be increased by a "
            "surcharge, for the purposes of the Union, as provided in Paragraph A of Part I of the First Schedule") in ACT[fy]
    r = _tax(other_income_paise=6 * CRORE, dividend_income_paise=0, fy=fy, use_new_regime=True)
    assert r.surcharge_paise == r.tax_before_cess_paise * 37 // 100, "the 25% top belongs to sub-section (1A)"


def test_an_association_that_may_be_of_companies_is_told_of_the_fifteen_per_cent():
    asked = dict(assessee_kind="aop", aop_shares_determinate=True, aop_any_member_over_exemption=False, business_income_paise=3 * CRORE, use_new_regime=False)
    assert any("every member of this association is a company" in w for w in _tax(fy="2022-23", **asked).warnings)
    assert not any("every member of this association" in w for w in _tax(fy="2021-22", **asked).warnings), "the Act of that year has no such limit"


@pytest.mark.parametrize("fy, new, income, tax_rs", [
    # Worked by hand from the tables: (slab tax, surcharge) with 4% on both.
    ("2021-22", False, 12 * LAKH, 1_72_500 * 104 // 100),
    ("2022-23", True, 15 * LAKH, 1_87_500 * 104 // 100),
    ("2022-23", True, 60 * LAKH, (1_87_500 + 13_50_000) * 110 // 100 * 104 // 100),
])
def test_figures_worked_by_hand(fy, new, income, tax_rs):
    assert _tax(other_income_paise=income, fy=fy, use_new_regime=new).total_tax_paise == tax_rs * 100


# ── The capital gains ──

@pytest.mark.parametrize("fy", YEARS)
def test_the_capital_gains_rates_are_the_ones_before_23_july_2024(fy):
    r, later = sr.RATES_BY_FY[fy], sr.RATES_BY_FY["2023-24"]
    assert (r.stcg_111a_rate_bps, r.ltcg_112a_rate_bps, r.ltcg_112_other_rate_bps, r.ltcg_112a_exemption_paise) == (1500, 1000, 2000, LAKH)
    assert (r.stcg_111a_rate_bps, r.ltcg_112a_rate_bps, r.ltcg_112_other_rate_bps, r.ltcg_112a_exemption_paise) == (
        later.stcg_111a_rate_bps, later.ltcg_112a_rate_bps, later.ltcg_112_other_rate_bps, later.ltcg_112a_exemption_paise)
    assert "referred to in section 112A exceeding one lakh rupees" in ACT[fy], "Part II of the same Act names the same limit"


def test_the_register_offer_follows_the_year_on_section_112():
    sold = [Transfer("a", "2021-12-01", "Section 112", 3 * CRORE, 60_00_000_00)]
    (before,), notes = offer(sold, "2021-22", 4 * CRORE, assessee_kind="individual")
    assert before.surcharge_paise == 60_00_000_00 * 25 // 100 and any("§111A and §112A gains" in n for n in notes)
    (after,), notes = offer([Transfer("a", "2022-12-01", "Section 112", 3 * CRORE, 60_00_000_00)], "2022-23", 4 * CRORE, assessee_kind="individual")
    assert after.surcharge_paise == 60_00_000_00 * 15 // 100 and any("§112A and §112 gains" in n for n in notes)


# ── Firms, companies and societies ──

@pytest.mark.parametrize("fy, turnover_year", [("2021-22", "2019-20"), ("2022-23", "2020-21")])
def test_the_firm_and_company_rates_are_paragraphs_c_and_e(fy, turnover_year):
    firm, company = _paragraph(ACT[fy], "C", "D"), _paragraph(ACT[fy], "E", "")
    assert "On the whole of the total income 30 per cent." in firm and "at the rate of twelve per cent. of such income-tax" in firm.replace("THE GAZETTE", "")
    assert f"previous year {turnover_year}" in company.replace("2019- 20", "2019-20") and "25 per cent." in company and "30 per cent." in company and "40 per cent." in company and "50 per cent." in company
    r = entity_rates.RATES_BY_FY[fy]
    assert entity_rates.turnover_reference_fy(fy, r) == turnover_year
    assert (r.firm_rate_percent, r.company_concessional_rate_percent, r.company_rate_percent) == (30, 25, 30)
    assert (r.foreign_company_rate_percent, r.foreign_company_legacy_agreement_rate_percent) == (40, 50)
    assert [(b.above_paise // CRORE, b.rate_percent) for b in r.company_surcharge] == [(1, 7), (10, 12)]
    assert [(b.above_paise // CRORE, b.rate_percent) for b in r.foreign_company_surcharge] == [(1, 2), (10, 5)]


def test_a_societys_surcharge_is_one_step_of_twelve_in_fy_2021_22_and_two_steps_after():
    first, second = _paragraph(FA22, "B", "C"), _paragraph(FA23, "B", "C")
    assert "exceeding one crore rupees, be increased by a surcharge" in first and "twelve per cent. of such income-tax" in first and "seven per cent." not in first
    assert "at the rate of seven per cent. of such income-tax" in second and "at the rate of twelve per cent." in second
    five = dict(assessee_kind="cooperative_society", business_income_paise=5 * CRORE)
    a, b = _tax(fy="2021-22", **five), _tax(fy="2022-23", **five)
    assert a.tax_before_cess_paise == b.tax_before_cess_paise
    assert (a.surcharge_paise, b.surcharge_paise) == (a.tax_before_cess_paise * 12 // 100, a.tax_before_cess_paise * 7 // 100)
    said = {fy: entity_rates.compute_entity_tax(total_income_paise=5 * CRORE, entity="cooperative_society", fy=fy).workings[0] for fy in YEARS}
    assert "surcharge of 12% above ₹1,00,00,000, and" in said["2021-22"] and "surcharge of 7% above ₹1,00,00,000 and 12% above ₹10,00,00,000, and" in said["2022-23"]


@pytest.mark.parametrize("fy", YEARS)
def test_a_society_may_choose_22_and_not_the_15_that_had_not_begun(fy):
    assert _tax(fy=fy, assessee_kind="cooperative_society", society_regime="115BAD", business_income_paise=CRORE).tax_before_cess_paise == 22 * LAKH
    refused = _tax(fy=fy, assessee_kind="cooperative_society", society_regime="115BAE", business_income_paise=CRORE)
    assert refused.total_tax_paise == 0 and "Section 115BAE did not exist" in refused.validation_errors[0]
    assert entity_rates.RATES_BY_FY[fy].s115bae_rate_percent is None
    with pytest.raises(ValueError, match="did not exist"):
        entity_rates.compute_entity_tax(total_income_paise=CRORE, entity="cooperative_society", society_regime="115BAE", fy=fy)


# ── The minimum tax and the presumptive limits ──

def test_a_societys_fifteen_per_cent_minimum_begins_with_fy_2022_23():
    amended = FA22[FA22.index("29. In section 115JC of the Income-tax Act"):]
    assert "with effect from the 1st day of April, 2023" in amended[:260] and "co-operative society, the provisions of sub-section (1)" in amended[:1400]
    asked = dict(adjusted_total_income_paise=10 * LAKH, assessee="cooperative_society", claimed_specified_deduction=True)
    a, b = (minimum_tax.compute_amt(fy=fy, **asked) for fy in YEARS)
    assert (a.minimum_tax_before_surcharge_paise, b.minimum_tax_before_surcharge_paise) == (1_85_000_00, 1_50_000_00)
    assert any("had no lower rate in FY 2021-22" in r for r in a.reasons) and any("own rate" in r for r in b.reasons)


@pytest.mark.parametrize("fy", YEARS)
def test_mat_and_amt_are_the_1961_acts_and_the_chosen_regime_is_out_of_amt(fy):
    r = minimum_tax.RATES_BY_FY[fy]
    assert (r.mat_rate_percent, r.amt_rate_percent_x10, r.amt_threshold_paise, r.credit_carry_forward_years) == (15, 185, 20 * LAKH, 15)
    out = minimum_tax.compute_amt(adjusted_total_income_paise=CRORE, assessee="individual", claimed_specified_deduction=True, regime="new", fy=fy)
    assert not out.applies and "own option in this year" in " ".join(out.reasons) and "DEFAULT" not in " ".join(out.reasons)


@pytest.mark.parametrize("fy", YEARS)
def test_the_presumptive_schemes_have_one_limit_whatever_the_cash(fy):
    assert "44AD of the" not in FA22 and "44ADA of the" not in FA22 and "44AE of the" not in FA22, "the Finance Act 2022 amends none of the three"
    assert "is more than Rs. 2 crores" in UTILITIES and "cannot be more than Rs. 2 crores" in UTILITIES
    over = presumptive.compute_44ad(turnover_paise=2 * CRORE + 100, digital_turnover_paise=2 * CRORE, cash_receipts_paise=0, fy=fy)
    assert not over.eligible and over.turnover_limit_paise == 2 * CRORE and not over.enhanced_limit_applied
    assert presumptive.compute_44ad(turnover_paise=2 * CRORE, cash_receipts_paise=0, fy=fy).eligible
    prof = presumptive.compute_44ada(gross_receipts_paise=50 * LAKH + 100, cash_receipts_paise=0, fy=fy)
    assert not prof.eligible and prof.turnover_limit_paise == 50 * LAKH


# ── What the year did not have, and what its new regime rested on ──

@pytest.mark.parametrize("fy", YEARS)
def test_nobody_but_an_individual_or_a_family_is_put_on_the_new_regime(fy):
    asked = dict(assessee_kind="aop", aop_shares_determinate=True, aop_any_member_over_exemption=False, business_income_paise=20 * LAKH, fy=fy)
    assert "to an individual or a Hindu undivided family and to nobody else" in _tax(use_new_regime=True, **asked).validation_errors[0]
    assert _tax(use_new_regime=False, **asked).total_tax_paise > 0
    huf = _tax(assessee_kind="huf", other_income_paise=20 * LAKH, use_new_regime=True, fy=fy)
    assert huf.total_tax_paise > 0 and any("Form 10-IE" in w for w in huf.warnings)


def test_the_new_regimes_condition_is_said_and_only_for_these_years():
    said = [w for w in _tax(other_income_paise=10 * LAKH, use_new_regime=True, fy="2022-23").warnings if "own choice" in w]
    assert len(said) == 1 and "section 115BAC(5)" in said[0]
    assert "on or before the due date specified under sub-section (1) of section 139" in BAC and "alongwith the return of income to be furnished under sub-section (1)" in BAC
    assert not [w for w in _tax(other_income_paise=10 * LAKH, use_new_regime=False, fy="2022-23").warnings if "own choice" in w]
    assert not [w for w in _tax(other_income_paise=10 * LAKH, use_new_regime=True, fy="2023-24").warnings if "own choice" in w]


def test_the_regime_panel_answers_for_the_option_the_year_had():
    old = regime_election.evaluate_election(wants_old_regime=True, has_business_income=True, financial_year_end=2022)
    assert old.regime == "old" and not old.form_10iea_required and "with nothing filed for it" in old.reasons[0]
    new = regime_election.evaluate_election(wants_old_regime=False, has_business_income=True, financial_year_end=2022)
    assert (new.regime, new.route, new.form_10iea_required) == ("new", "form_10ie", False) and str(new.due_date) == "2022-07-31"
    assert "10-IEA" not in " ".join((*new.reasons, regime_election.headline(new)))
    salaried = regime_election.evaluate_election(wants_old_regime=False, has_business_income=False, financial_year_end=2023)
    assert salaried.due_date is None and "along with the return" in salaried.reasons[0]
    assert "did not exist" in regime_election.evaluate_election(wants_old_regime=False, has_business_income=True, financial_year_end=2020).reasons[0]


@pytest.mark.parametrize("fy", YEARS)
def test_a_charitable_trusts_income_is_refused_for_a_year_whose_rules_are_not_held(fy):
    assert "with effect from the 1st day of April, 2023, namely:—" in FA22[FA22.index("After section 115BBG of the Income-tax Act"):][:260]
    refused = _tax(assessee_kind="trust", trust_nature="charitable", trust_income_paise=10 * LAKH, use_new_regime=False, fy=fy)
    assert refused.total_tax_paise == 0 and "FY 2023-24 and later" in refused.validation_errors[0]
    with pytest.raises(trust_income.WorksheetRefused, match="FY 2023-24 and later"):
        trust_income.compute(trust_income.TrustYear(), fy=fy)


def test_an_employee_who_said_nothing_is_withheld_on_the_years_own_regime():
    from domain.payroll import declarations
    old = declarations._build_request(decl=None, projected_annual_salary_paise=12 * LAKH, fy="2022-23", verified_only=False)
    new = declarations._build_request(decl=None, projected_annual_salary_paise=12 * LAKH, fy="2023-24", verified_only=False)
    assert (old.use_new_regime, new.use_new_regime) == (False, True)
    assert "the employer shall make TDS without considering the provision of section 115BAC" in _text("cbdt-circular-24-2022-salary-tds.txt")

"""The parts of the house-property and salary worksheets that were named as left out are worked (POST-B-127).

WHAT WAS WRONG
    Both worksheets named what they did not do and did nothing about it. Rent received late (§25A) had nowhere to go; a house let with furniture, one used for the
    owner's own business and a builder's unsold house had to be forced into a use they are not; a gratuity, leave encashment, commuted pension, voluntary-retirement
    or retrenchment exemption was taken at whatever was typed, above the section's own ceiling as readily as below it; a Government employee's entertainment
    allowance was not deducted; and a start-up employee whose tax is put off by the Act was told to pay it with the return.

WHAT IS ASSERTED
    Each figure below is worked by hand in rupees from the stored text, and the words each rule turns on are held to that text at the end.

NEGATIVE CONTROL
    Against the previous code the module `retirement_benefits` does not exist, the four new uses are refused and the compute request has no field for tax put off.
"""
from __future__ import annotations

import re
from datetime import date
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from domain.income_tax import house_property as hp
from domain.income_tax import retirement_benefits as rb
from domain.income_tax import schedule_s as ss
from domain.income_tax import startup_esop
from domain.income_tax.itr_engine import ITRComputeRequest, itr_engine
from domain.income_tax.itr_json import build_itr_payload, itr_field_placements

FY = "2025-26"
SOURCES = Path(__file__).resolve().parents[3] / "docs/compliance/sources/income-tax"


def rs(rupees: int) -> int:
    return rupees * 100


def houses(*properties, new=False, fy=FY):
    return hp.compute(list(properties), fy=fy, use_new_regime=new)


def house(use, **over):
    return hp.Property(key="p", name="House", use=use, **over)


# ── House property ───────────────────────────────────────────────────────────

@pytest.mark.parametrize("new", [False, True])
def test_rent_received_late_is_taxed_in_the_year_received_less_thirty_per_cent(new):
    sold = houses(house("no_longer_owned", arrears_of_rent_paise=rs(100_000), unrealised_rent_recovered_paise=rs(20_000)), new=new)
    line = sold.properties[0]
    assert (line.recovered_rent_paise, line.recovered_rent_deduction_paise, sold.head_income_paise) == (rs(120_000), rs(36_000), rs(84_000))
    assert any("§25A" in w for w in line.workings) and any("taxed already" in w for w in line.workings)


def test_rent_received_late_is_added_to_the_house_and_is_not_scaled_by_the_share():
    let = house("let_out", share_bps=5_000, rent_receivable_paise=rs(240_000), fair_rent_paise=rs(240_000))
    late = hp.Property(**{**let.__dict__, "arrears_of_rent_paise": rs(10_000)})
    assert houses(late).head_income_paise - houses(let).head_income_paise == rs(7_000)


def test_a_house_let_with_furniture_is_income_from_other_sources_and_not_of_this_head():
    got = houses(house("let_with_furniture", rent_receivable_paise=rs(600_000), municipal_tax_paid_paise=rs(20_000), letting_repairs_insurance_paise=rs(50_000),
                       letting_depreciation_paise=rs(40_000), letting_other_expenses_paise=rs(10_000), interest_paise=rs(100_000)))
    assert (got.head_income_paise, got.other_sources_income_paise) == (0, rs(380_000))
    assert got.properties[0].standard_deduction_paise == 0


def test_a_co_owners_share_of_that_letting_is_taken_and_a_loss_is_a_loss():
    got = houses(house("let_with_furniture", share_bps=5_000, rent_receivable_paise=rs(200_000), letting_depreciation_paise=rs(100_000), interest_paise=rs(90_000)))
    assert got.other_sources_income_paise == rs(100_000 - 50_000 - 90_000)


def test_the_instalments_of_interest_are_not_given_against_that_letting():
    got = houses(house("let_with_furniture", rent_receivable_paise=rs(100_000), pre_construction_interest_paise=rs(50_000), completion_fy="2024-25"))
    assert got.other_sources_income_paise == rs(100_000) and any("instalment" in g for g in got.gaps)


def test_a_house_used_for_the_owners_own_business_brings_nothing_and_its_interest_is_not_taken_here():
    got = houses(house("own_business", interest_paise=rs(75_000), municipal_value_paise=rs(500_000)))
    assert got.head_income_paise == 0 and got.properties[0].interest_disallowed_paise == rs(75_000)
    assert any("§22" in w for w in got.properties[0].workings) and got.gaps


@pytest.mark.parametrize("fy, income", [("2025-26", -300_000), ("2026-27", 700_000 - 210_000 - 300_000)])
def test_a_builders_unsold_house_is_nil_for_two_years_from_the_end_of_the_year_of_its_certificate(fy, income):
    """Certificate of 10 June 2023: the year ends 31-03-2024 and the two years on 31-03-2026. The interest is not capped, unlike a self-occupied house's."""
    got = houses(house("stock_in_trade", completion_certificate_on=date(2023, 6, 10), fair_rent_paise=rs(700_000), interest_paise=rs(300_000)), fy=fy)
    assert got.head_income_paise == rs(income)
    assert any("31 Mar 2026" in w for w in got.properties[0].workings)


def test_a_certificate_of_march_and_one_of_april_end_a_year_apart():
    def value(day):
        return houses(house("stock_in_trade", completion_certificate_on=day, fair_rent_paise=rs(100_000)), fy="2025-26").properties[0].gross_annual_value_paise
    assert value(date(2023, 3, 31)) == rs(100_000) and value(date(2023, 4, 1)) == 0


def test_an_unsold_house_with_no_certificate_day_takes_the_expected_rent_and_says_so():
    got = houses(house("stock_in_trade", fair_rent_paise=rs(100_000)))
    assert got.head_income_paise == rs(70_000) and any("completion certificate" in g for g in got.gaps)


@pytest.mark.parametrize("use", ["stock_in_trade", "own_business", "no_longer_owned", "deemed_let_out"])
def test_rent_for_the_year_is_refused_against_a_use_that_has_none(use):
    with pytest.raises(hp.WorksheetRefused, match="House: rent"):
        houses(house(use, rent_receivable_paise=rs(1)))


def test_a_house_lived_in_for_part_of_the_year_is_let_out_for_the_whole_of_it():
    facts = dict(fair_rent_paise=rs(240_000), rent_receivable_paise=rs(120_000))
    empty = houses(house("let_out", vacant_part_of_year=True, **facts))
    both = houses(house("let_out", vacant_part_of_year=True, lived_in_part_of_year=True, **facts))
    assert empty.properties[0].gross_annual_value_paise == rs(120_000)
    assert both.properties[0].gross_annual_value_paise == rs(240_000) and any("§23(1)(c)" in g for g in both.gaps)
    assert any("§23(3)(a)" in w for w in both.properties[0].workings)


@pytest.mark.parametrize("fy, said", [("2025-26", False), ("2026-27", True)])
def test_the_new_regimes_words_on_the_instalments_are_shown_from_tax_year_2026_27(fy, said):
    got = houses(house("self_occupied", pre_construction_interest_paise=rs(100_000), completion_fy="2024-25"), new=True, fy=fy)
    assert got.head_income_paise == 0 and any("22(1)(c)" in g for g in got.gaps) is said


# ── What of a retirement benefit is exempt ───────────────────────────────────

def exempt(fy=FY, **facts):
    return rb.work(rb.Benefit(**facts), fy=fy)


def test_a_government_gratuity_is_exempt_whole():
    assert exempt(kind="gratuity", paid_by="government", received_paise=rs(30_00_000)).exempt_paise == rs(30_00_000)


def test_a_gratuity_under_the_gratuity_law_is_exempt_to_its_own_formula():
    """Rs 26,000 a month: fifteen days on a twenty-six day month is Rs 15,000 a year, and twenty years is Rs 3,00,000."""
    got = exempt(kind="gratuity", paid_by="gratuity_law", received_paise=rs(500_000), average_monthly_salary_paise=rs(26_000), years=20, used_before_paise=0)
    assert got.exempt_paise == rs(300_000) and not got.gaps


def test_any_other_gratuity_is_half_a_months_average_for_each_completed_year_within_what_is_left():
    facts = dict(kind="gratuity", paid_by="other", received_paise=rs(600_000), average_monthly_salary_paise=rs(50_000), years=20)
    assert exempt(**facts, used_before_paise=0).exempt_paise == rs(500_000)
    assert exempt(**facts, used_before_paise=rs(17_00_000)).exempt_paise == rs(300_000)
    unsaid = exempt(**facts)
    assert unsaid.exempt_paise == 0 and "lifetime" in unsaid.questions[0], "all of it was taken as left until POST-A-998"


def test_from_tax_year_2026_27_an_earlier_gratuity_takes_nothing_off_one_under_the_gratuity_law():
    facts = dict(kind="gratuity", paid_by="gratuity_law", received_paise=rs(500_000), average_monthly_salary_paise=rs(26_000), years=20, used_before_paise=rs(19_00_000))
    assert exempt(**facts).exempt_paise == rs(100_000)
    assert exempt(fy="2026-27", **facts).exempt_paise == rs(300_000)


def test_leave_encashment_is_payrolls_own_working():
    """Ten years at thirty days is 300 of the 400 days: ten months at Rs 60,000."""
    got = exempt(kind="leave_encashment", paid_by="other", received_paise=rs(800_000), average_monthly_salary_paise=rs(60_000), years=10, leave_days=400,
                 retired_on=date(2025, 6, 30), used_before_paise=0)
    assert got.exempt_paise == rs(600_000) and not got.gaps


@pytest.mark.parametrize("gratuity_too, share", [(True, 400_000), (False, 600_000), (None, 0)])
def test_a_commuted_pension_is_exempt_to_a_third_or_a_half_of_the_whole_pensions_value(gratuity_too, share):
    got = exempt(kind="commuted_pension", paid_by="other", received_paise=rs(900_000), full_commuted_value_paise=rs(12_00_000), gratuity_also_received=gratuity_too)
    assert got.exempt_paise == rs(share) and bool(got.questions) is (gratuity_too is None)
    within_a_third = exempt(kind="commuted_pension", paid_by="other", received_paise=rs(300_000), full_commuted_value_paise=rs(12_00_000), gratuity_also_received=gratuity_too)
    assert within_a_third.exempt_paise == rs(300_000) and not within_a_third.questions, "whole either way, so nothing is asked"


@pytest.mark.parametrize("paid_by", ["government", "fund"])
def test_a_government_or_fund_pension_is_exempt_whole(paid_by):
    assert exempt(kind="commuted_pension", paid_by=paid_by, received_paise=rs(900_000)).exempt_paise == rs(900_000)


def test_voluntary_retirement_is_five_lakh_and_only_where_its_conditions_are_said_to_be_met():
    facts = dict(kind="voluntary_retirement", received_paise=rs(800_000))
    assert exempt(**facts, vrs_conditions_met=True).exempt_paise == rs(500_000)
    no = exempt(**facts, vrs_conditions_met=False)
    assert no.exempt_paise == 0 and "Rule 2BA" in no.gaps[0] and not no.questions
    unsaid = exempt(**facts, vrs_conditions_met=None)
    assert unsaid.exempt_paise == 0 and "Rule 2BA" in unsaid.questions[0] and not unsaid.gaps


def test_retrenchment_is_the_least_of_three_and_whole_under_an_approved_scheme():
    assert exempt(kind="retrenchment", paid_by="other", received_paise=rs(700_000), section_25f_paise=rs(300_000)).exempt_paise == rs(300_000)
    assert exempt(kind="retrenchment", paid_by="other", received_paise=rs(900_000), section_25f_paise=rs(700_000)).exempt_paise == rs(500_000)
    assert len(exempt(kind="retrenchment", received_paise=rs(700_000)).questions) == 2
    assert exempt(kind="retrenchment", received_paise=rs(200_000), section_25f_paise=rs(300_000)).exempt_paise == rs(200_000), "whole either way"
    approved = exempt(kind="retrenchment", paid_by="approved_scheme", received_paise=rs(700_000))
    assert approved.exempt_paise == rs(700_000) and "rule 184" in approved.gaps[0]


@pytest.mark.parametrize("kind", list(rb.KINDS))
def test_a_benefit_with_no_facts_is_a_question_and_nothing_else(kind):
    got = exempt(kind=kind, received_paise=rs(100_000))
    assert got.exempt_paise == 0 and got.questions and not got.gaps and not got.workings
    assert not exempt(kind=kind, received_paise=0).questions, "nothing received, nothing asked"


# ── In Schedule S ────────────────────────────────────────────────────────────

def salary(*employers, new=False, fy=FY):
    return ss.compute(list(employers), fy=fy, use_new_regime=new)


def employer(key="e1", **over):
    return ss.Employer(**{"key": key, "name": f"Employer {key}", "salary_17_1_paise": rs(20_00_000), **over})


@pytest.mark.parametrize("new", [False, True])
def test_the_worked_exemption_comes_off_the_salary_under_either_regime(new):
    vrs = rb.Benefit(kind="voluntary_retirement", received_paise=rs(800_000), vrs_conditions_met=True)
    got = salary(employer(retirement_benefits=(vrs,)), new=new)
    assert got.exemptions_allowed_paise == rs(500_000) and got.engine_inputs["gross_salary_paise"] == rs(15_00_000)


def test_there_is_no_salary_income_while_a_benefit_waits_for_a_fact():
    """Until POST-A-998 the whole of it was taxed for a fact nobody had given, and the figure could be used in the computation."""
    unsaid = rb.Benefit(kind="voluntary_retirement", received_paise=rs(800_000))
    got = salary(employer(retirement_benefits=(unsaid,)), employer("e2"))
    assert got.income_chargeable_paise is None and got.engine_inputs == {} and [e.net_salary_paise for e in got.employers] == [None, None]
    assert got.gross_salary_paise == rs(40_00_000), "what was received is known"
    (asked,) = got.questions
    assert asked.startswith("Employer e1: Voluntary retirement: are the conditions")
    assert got.to_dict()["questions"] == got.questions


def test_a_typed_voluntary_retirement_exemption_is_held_at_five_lakh():
    got = salary(employer(exemptions=(ss.ExemptionLine("vrs_10_10c", rs(800_000)),)))
    assert got.exemptions_allowed_paise == rs(500_000) and any("no more than" in g for g in got.gaps)


def test_a_benefit_entered_both_ways_is_refused():
    with pytest.raises(ss.WorksheetRefused, match="entered twice"):
        salary(employer(exemptions=(ss.ExemptionLine("gratuity_10_10", 1),), retirement_benefits=(rb.Benefit(kind="gratuity", received_paise=1),)))


def test_what_the_portal_refuses_across_employers_is_said():
    gratuity = rb.Benefit(kind="gratuity", paid_by="government", received_paise=rs(1))
    vrs = rb.Benefit(kind="voluntary_retirement", received_paise=rs(1), vrs_conditions_met=True)
    laid_off = rb.Benefit(kind="retrenchment", paid_by="approved_scheme", received_paise=rs(1))
    said = " ".join(salary(employer("a", retirement_benefits=(gratuity, vrs)), employer("b", retirement_benefits=(gratuity, laid_off))).gaps)
    assert "rule 175" in said and "rule 186" in said


@pytest.mark.parametrize("salary_paise, allowed", [(rs(20_000), 4_000), (rs(6_00_000), 5_000), (0, 0)])
def test_a_government_employees_entertainment_allowance_is_the_least_of_three(salary_paise, allowed):
    got = salary(employer(is_government=True, entertainment_allowance_paise=rs(12_000), salary_without_allowances_paise=salary_paise))
    assert got.entertainment_allowance_paise == rs(allowed) and got.engine_inputs["gross_salary_paise"] == rs(20_00_000 - allowed)


def test_the_five_thousand_is_one_for_the_person_and_not_one_for_each_employer():
    facts = dict(is_government=True, entertainment_allowance_paise=rs(12_000), salary_without_allowances_paise=rs(6_00_000))
    assert salary(employer("a", **facts), employer("b", **facts)).entertainment_allowance_paise == rs(5_000)


@pytest.mark.parametrize("over, new, fy", [({}, True, FY), ({}, False, "2026-27"), ({"is_government": False}, False, FY)])
def test_it_is_not_given_in_the_new_regime_or_under_the_2025_act_or_to_anybody_else(over, new, fy):
    facts = {"is_government": True, "entertainment_allowance_paise": rs(12_000), "salary_without_allowances_paise": rs(6_00_000), **over}
    got = salary(employer(**facts), new=new, fy=fy)
    assert got.entertainment_allowance_paise == 0 and any("nothing is deducted" in w for w in got.employers[0].workings)


# ── A start-up's shares ──────────────────────────────────────────────────────

def computed(**over):
    req = ITRComputeRequest(**{"gross_salary_paise": rs(30_00_000), "fy": FY, "use_new_regime": True, "tds_deducted_paise": rs(1_00_000),
                               "startup_esop_perquisite_paise": rs(10_00_000), **over})
    return req, itr_engine.compute(req)


def test_the_tax_is_shown_by_difference_and_at_the_average_rate_and_nothing_is_put_off_by_itself():
    """Rs 30,00,000 of salary is Rs 29,25,000 after the standard deduction, the 30% slab beginning at Rs 24,00,000: tax 3,00,000 + 1,57,500, with cess
    Rs 4,75,800. Without the shares Rs 19,25,000 is taxed 1,85,000 and with cess Rs 1,92,400."""
    req, result = computed()
    assert result.total_tax_paise == rs(4_75_800) and result.startup_esop_tax_deferred_paise == 0
    got = startup_esop.share_of_the_tax(req, result, itr_engine.compute)
    assert got["tax_by_difference_paise"] == rs(4_75_800 - 1_92_400)
    assert got["tax_at_the_average_rate_paise"] == rs(4_75_800) * 10_00_000 // 29_25_000
    assert got["last_day"] == "2031-04-14" and "14 Apr 2031" in got["note"]
    assert startup_esop.share_of_the_tax(*computed(startup_esop_perquisite_paise=0), itr_engine.compute) == {}


def test_forty_eight_months_from_the_assessment_year_is_sixty_from_the_tax_year():
    assert startup_esop.last_day("2026-27") == date(2032, 4, 14)


def test_what_is_put_off_is_not_left_to_pay_and_an_earlier_years_is():
    _req, result = computed(startup_esop_tax_deferred_paise=rs(2_83_400))
    assert result.total_tax_paise == rs(4_75_800) and result.net_payable_paise == rs(4_75_800 - 2_83_400 - 1_00_000)
    _req, later = computed(startup_esop_perquisite_paise=0, startup_esop_tax_due_now_paise=rs(50_000))
    assert later.net_payable_paise == rs(4_75_800 + 50_000 - 1_00_000)


def test_tax_put_off_without_the_shares_or_above_the_years_tax_is_not_taken_as_typed():
    _req, none = computed(startup_esop_perquisite_paise=0, startup_esop_tax_deferred_paise=rs(1_000))
    assert none.startup_esop_tax_deferred_paise == 0 and any("none is put off" in w for w in none.warnings)
    _req, much = computed(startup_esop_tax_deferred_paise=rs(90_00_000))
    assert much.startup_esop_tax_deferred_paise == much.total_tax_paise and much.net_payable_paise == -rs(1_00_000)


@pytest.mark.parametrize("year", ["2024-25", "2025-26", "2026-27"])
@pytest.mark.parametrize("form", ["ITR-2", "ITR-3"])
def test_each_has_its_line_in_the_return(form, year):
    rows = {r["key"]: r for r in itr_field_placements(build_itr_payload(form=form, assessment_year=year, total_tax_paise=rs(5_00_000),
                                                                        tax_deferred_startup_esop_paise=rs(2_00_000), tax_deferred_due_now_paise=rs(30_000)))}
    assert rows["tax_deferred_startup_esop"]["json_path"].endswith("GrossTaxPay.TaxDeferred17")
    assert rows["tax_deferred_due_now"]["json_path"].endswith("GrossTaxPay.TaxDeferredPayableCY")
    assert rows["total_tax"]["amount_rupees"] == 3_30_000


def test_the_door_answers_with_both_figures():
    import main
    from core.auth import get_current_user
    main.app.dependency_overrides[get_current_user] = lambda: {"id": "u1", "firm_id": "f1", "role": "Partner", "is_active": True}
    try:
        got = TestClient(main.app).post("/api/income-tax/compute", json={
            "gross_salary_paise": rs(30_00_000), "fy": FY, "use_new_regime": True, "startup_esop_perquisite_paise": rs(10_00_000),
            "startup_esop_tax_deferred_paise": rs(2_83_400)}).json()["data"]
    finally:
        main.app.dependency_overrides.pop(get_current_user, None)
    assert got["startup_esop"]["tax_by_difference_paise"] == rs(2_83_400)
    assert got["payable"]["startup_esop_tax_deferred_paise"] == rs(2_83_400) and got["payable"]["net_payable_paise"] == rs(1_92_400)


# ── The words each rule turns on, in the stored texts ────────────────────────

@pytest.mark.parametrize("file, words", [
    ("ita-1961-pages-0001-0100.txt", "for the period up to two years from the end of the financial year in which the certificate of completion of construction of the property is obtained"),
    ("ita-1961-pages-0001-0100.txt", "the house or part of the house is actually let during the whole or any part of the previous year"),
    ("ita-1961-pages-0001-0100.txt", "a sum equal to one-fifth of his salary (exclusive of any allowance, benefit or other perquisite) or five thousand rupees, whichever is less"),
    ("ita-1961-pages-0001-0100.txt", "the commuted value of one-third of the pension which he is normally entitled to receive"),
    ("ita-1961-pages-0201-0300.txt", "the letting of the buildings is inseparable from the letting of the said machinery, plant or furniture"),
    ("income-tax-act-2025.txt", "after the expiry of sixty months from the end of the relevant tax year"),
    ("income-tax-act-2025.txt", "section 22(1)(b), in respect of properties referred to in section 21(6)"),
    ("finance-act-2026-part-1.txt", "“sub-section (1)(b) and (c)” shall be substituted"),
    ("cbdt-circular-24-2022-salary-tds.txt", "as specified in Notification No. 10969 dated 25-06-1999"),
    ("efiling-itr-3-validation-rules-v1.0-ay2026-27.txt", "Exemption u/s 10(10) shall not be allowed against more than one Employer"),
    ("efiling-itr-3-validation-rules-v1.0-ay2026-27.txt", "Retrenchment Compensation received in respect of approved scheme can not exceed Rs.5,00,000"),
])
def test_the_stored_text_says_it(file, words):
    assert words in re.sub(r"\s+", " ", (SOURCES / file).read_text(encoding="utf-8"))

"""The deduction for additional employee cost, from s.80JJAA of the 1961 Act and s.146 of the 2025 Act (POST-A-610).

Each test names the words of the section it holds. Where the section leaves a point open, the test holds that the answer gives
both figures and chooses neither (the owner's rule of 14-12-2026).
"""
from __future__ import annotations

from domain.income_tax import section_80jjaa as s

MONTH = 20_000_00   # Rs 20,000: under the Rs 25,000 a month limit
HIGH = 30_000_00    # Rs 30,000: over it


def emp(key, months=12, monthly=MONTH, days=300, **kw):
    defaults = dict(in_recognised_pf=True, government_pays_entire_eps=False, paid_by_permitted_mode=True)
    defaults.update(kw)
    return s.Employee(key=key, name=key.upper(), days_employed=days,
                      monthly_emoluments_paise=[monthly] * months if isinstance(monthly, int) else monthly, **defaults)


def year(fy="2025-26", before=10, after=13, candidates=(), first=False):
    return s.YearFacts(financial_year=fy, employees_on_preceding_year_end=before, employees_on_year_end=after,
                       candidates=list(candidates), first_year_of_new_business=first)


def all_yes(**kw):
    d = dict(audit_section_applies=True, gross_total_income_includes_business_profits=True,
             formed_by_splitting_or_reconstruction=False, acquired_by_transfer_or_reorganisation=False,
             report_furnished_by_specified_date=True)
    d.update(kw)
    return s.BusinessFacts(**d)


def cost(facts, apparel=False):
    return s.additional_employee_cost(facts, apparel_footwear_leather=apparel)


# ── Explanation (i): the cost is the emoluments of the additional employees ─────────────────────────────────────────────

def test_the_cost_is_the_emoluments_of_the_additional_employees_employed_in_the_year():
    a = cost(year(candidates=[emp("a"), emp("b", months=8)]))
    assert a.cost_paise == 12 * MONTH + 8 * MONTH and a.settled
    assert all(line.counted for line in a.lines)


def test_no_increase_in_the_number_of_employees_makes_the_cost_nil_and_says_which_day_was_read():
    a = cost(year(before=10, after=10, candidates=[emp("a")]))
    assert a.cost_paise == 0
    assert any("this year's last day is used" in n for n in a.notes)


def test_a_missing_headcount_is_a_gap_not_a_figure():
    a = cost(year(before=None, candidates=[emp("a")]))
    assert a.cost_paise is None and a.gaps


# ── Explanation (ii): the four exclusions ───────────────────────────────────────────────────────────────────────────────

def test_more_than_25000_a_month_in_every_month_is_not_an_additional_employee():
    a = cost(year(candidates=[emp("a"), emp("b", monthly=HIGH)]))
    assert a.cost_paise == 12 * MONTH
    assert not next(line for line in a.lines if line.key == "b").counted


def test_exactly_25000_a_month_is_not_more_than_25000():
    a = cost(year(candidates=[emp("a", monthly=s.MONTHLY_EMOLUMENTS_LIMIT_PAISE)]))
    assert a.cost_paise == 12 * s.MONTHLY_EMOLUMENTS_LIMIT_PAISE


def test_the_government_paying_the_entire_eps_contribution_excludes_the_employee():
    a = cost(year(candidates=[emp("a"), emp("b", government_pays_entire_eps=True)]))
    assert a.cost_paise == 12 * MONTH


def test_fewer_than_240_days_excludes_the_employee_and_150_days_is_enough_for_apparel_footwear_or_leather():
    facts = year(candidates=[emp("a", days=200)])
    assert cost(facts).cost_paise == 0
    assert cost(facts, apparel=True).cost_paise == 12 * MONTH
    assert "fewer than 240" in cost(facts).lines[0].reason


def test_an_employee_not_in_the_recognised_provident_fund_is_excluded():
    a = cost(year(candidates=[emp("a"), emp("b", in_recognised_pf=False)]))
    assert a.cost_paise == 12 * MONTH


def test_an_unrecorded_fact_about_an_employee_is_a_gap_and_gives_no_figure():
    for missing in ({"in_recognised_pf": None}, {"government_pays_entire_eps": None}):
        a = cost(year(candidates=[emp("a", **missing)]))
        assert a.cost_paise is None and a.gaps, missing


# ── What the text leaves open: both figures, neither chosen ─────────────────────────────────────────────────────────────

def test_above_the_limit_in_some_months_only_gives_the_cost_without_and_with_them():
    a = cost(year(candidates=[emp("a"), emp("b", monthly=[MONTH] * 6 + [HIGH] * 6)]))
    assert a.cost_paise is None
    assert (a.low_paise, a.high_paise) == (12 * MONTH, 12 * MONTH + 6 * MONTH + 6 * HIGH)
    assert any("per month" in r for r in a.readings)


def test_more_qualifying_newcomers_than_the_rise_gives_the_lowest_and_highest_sum_and_chooses_none():
    a = cost(year(before=10, after=11, candidates=[emp("a", months=12), emp("b", months=6)]))
    assert a.cost_paise is None
    assert (a.low_paise, a.high_paise) == (6 * MONTH, 12 * MONTH)
    assert any("does not say which of them increase the number" in r for r in a.readings)


def test_payment_otherwise_than_by_the_prescribed_modes_gives_nil_and_the_cost_without_those_emoluments():
    a = cost(year(candidates=[emp("a"), emp("b", paid_by_permitted_mode=False)]))
    assert a.cost_paise is None
    assert (a.low_paise, a.high_paise) == (0, 12 * MONTH)
    assert any("The CA decides" in r for r in a.readings)


def test_an_unconfirmed_payment_mode_is_a_gap():
    a = cost(year(candidates=[emp("a", paid_by_permitted_mode=None)]))
    assert a.cost_paise is None and any("prescribed electronic mode" in g for g in a.gaps)


def test_the_first_year_of_a_new_business_gives_the_provisos_words_and_the_exclusions_reading():
    facts = year(before=None, after=None, first=True, candidates=[emp("a"), emp("b", monthly=HIGH)])
    a = cost(facts)
    assert (a.low_paise, a.high_paise) == (12 * MONTH, 12 * MONTH + 12 * HIGH)
    assert any("first year of a new business" in r for r in a.readings)


# ── s.80JJAA(1) and (2) / s.146(1), (3) and (4): the business's own facts ───────────────────────────────────────────────

def test_each_bar_in_the_section_refuses_the_deduction_in_words():
    for kw, words in (({"audit_section_applies": False}, "does not apply"),
                      ({"gross_total_income_includes_business_profits": False}, "no profits and gains"),
                      ({"formed_by_splitting_or_reconstruction": True, "revival_saved_by_the_act": False}, "splitting up"),
                      ({"acquired_by_transfer_or_reorganisation": True}, "acquired by transfer"),
                      ({"report_furnished_by_specified_date": False}, "Form No. 10DA")):
        d = s.deduction_for_year("2025-26", all_yes(**kw), {"2025-26": 0, "2024-25": 0, "2023-24": 0})
        assert d.allowed is False and d.deduction_paise == 0 and any(words in b for b in d.bars), kw


def test_a_revival_the_act_saves_is_not_barred():
    d = s.deduction_for_year("2025-26", all_yes(formed_by_splitting_or_reconstruction=True, revival_saved_by_the_act=True),
                             {"2025-26": 0, "2024-25": 0, "2023-24": 0})
    assert d.allowed is True


def test_an_unanswered_business_fact_gives_no_deduction():
    d = s.deduction_for_year("2025-26", s.BusinessFacts(), {"2025-26": 100, "2024-25": 0, "2023-24": 0})
    assert d.allowed is None and d.deduction_paise is None and len(d.gaps) == 5


def test_the_2025_act_names_section_63_and_form_34():
    d = s.deduction_for_year("2026-27", all_yes(audit_section_applies=False, report_furnished_by_specified_date=False), {})
    assert any("Section 63 of the Income-tax Act 2025" in b for b in d.bars) and any("Form No. 34" in b for b in d.bars)
    assert d.provision == "section 146 of the Income-tax Act 2025"


# ── Three years: thirty per cent of each year's cost ────────────────────────────────────────────────────────────────────

def test_the_deduction_is_30_percent_of_this_years_cost_and_of_each_of_the_two_before():
    this = cost(year("2025-26", candidates=[emp("a")]))
    d = s.deduction_for_year("2025-26", all_yes(), {"2025-26": this, "2024-25": 1_00_000_00, "2023-24": 50_000_00})
    assert d.deduction_paise == (12 * MONTH + 1_00_000_00 + 50_000_00) * 30 // 100
    assert [sh.employment_year for sh in d.shares] == ["2025-26", "2024-25", "2023-24"]


def test_a_year_not_given_is_a_named_gap():
    d = s.deduction_for_year("2025-26", all_yes(), {"2025-26": 0})
    assert d.deduction_paise is None and any("2024-25" in g for g in d.gaps)


def test_thirty_percent_drops_a_fraction_of_a_paisa():
    assert s.thirty_percent(1) == 0 and s.thirty_percent(10) == 3 and s.thirty_percent(-5) == 0


def test_a_year_with_two_readings_carries_both_into_the_deduction():
    open_year = cost(year(candidates=[emp("a"), emp("b", paid_by_permitted_mode=False)]))
    d = s.deduction_for_year("2025-26", all_yes(), {"2025-26": open_year, "2024-25": 0, "2023-24": 0})
    assert d.deduction_paise is None and (d.low_paise, d.high_paise) == (0, 12 * MONTH * 30 // 100)


def test_shares_from_a_1961_act_year_in_a_2025_act_tax_year_rest_on_a_reading():
    d = s.deduction_for_year("2026-27", all_yes(), {"2026-27": 10_000_00, "2025-26": 20_000_00, "2024-25": 0})
    assert d.deduction_paise is None
    assert (d.low_paise, d.high_paise) == (3_000_00, 9_000_00)
    assert any("s.536" in r for r in d.readings)
    assert [sh.rests_on_reading for sh in d.shares] == [False, True, True]


def test_from_2028_29_every_share_is_a_2025_act_year_and_no_reading_is_needed():
    d = s.deduction_for_year("2028-29", all_yes(), {"2028-29": 10_00, "2027-28": 10_00, "2026-27": 10_00})
    assert d.deduction_paise == 9_00 and not d.readings

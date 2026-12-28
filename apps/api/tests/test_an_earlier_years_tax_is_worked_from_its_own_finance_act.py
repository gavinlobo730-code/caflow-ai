"""Section 89 relief on arrears of FY 2015-16 to FY 2022-23, each year at its own Finance Act's rates (POST-C-136, POST-C-110).

The rates are held to the STORED TEXT of each Act, not to a second copy typed here; the arithmetic is held to the return engine's own on
a year both can be given.
"""
import re
from pathlib import Path

import pytest

from domain.income_tax import earlier_year_rates as E
from domain.income_tax.itr_engine import ITRComputeRequest, ITREngine
from domain.income_tax.statutory_rates import RATES_BY_FY
from domain.payroll import arrears as A

SOURCES = Path(__file__).resolve().parents[3] / "docs/compliance/sources/income-tax"
INDIVIDUAL = "individual-rates-fy-2015-16-to-2019-20.txt"
RS = 100
LAKH = 100_000 * RS
CRORE = 100 * LAKH


def _words(name: str) -> str:
    return re.sub(r"\s+", " ", (SOURCES / name).read_text(encoding="utf-8")).replace("Rs. ", "Rs.").replace("Rs.", "Rs. ")


def _part(name: str, start: str, end: str) -> str:
    text = _words(name)
    i = text.index(start)
    return text[i:text.index(end, i + len(start))]


#: Each year's own Part I, as (file, first words of the extract, words that end it).
PART_I = {
    "2015-16": (INDIVIDUAL, "Finance Act 2016, First Schedule, Part I,", "Finance Act 2016, First Schedule, Part III,"),
    "2016-17": (INDIVIDUAL, "Finance Act 2017, First Schedule, Part I,", "Finance Act 2017, First Schedule, Part III,"),
    "2017-18": (INDIVIDUAL, "Finance Act 2018, First Schedule, Part I,", "Finance Act 2018, First Schedule, Part III,"),
    "2018-19": (INDIVIDUAL, "Finance (No. 2) Act 2019, First Schedule, Part I,", "Finance (No. 2) Act 2019, First Schedule, Part III,"),
    "2019-20": ("finance-act-2020-first-schedule.txt", "Paragraph A", "Paragraph B"),
    "2020-21": ("finance-act-2021-first-schedule.txt", "Paragraph A", "Paragraph B"),
    "2021-22": ("finance-act-2022-first-schedule.txt", "Paragraph A", "Paragraph B"),
}
_NUMBER = {"twelve": 12, "fifteen": 15, "ten": 10, "twenty-five": 25, "thirty-seven": 37, "thirty-five": 35}
_STEP = {"fifty lakh": 50 * LAKH, "one crore": CRORE, "two crore": 2 * CRORE, "five crore": 5 * CRORE}


@pytest.mark.parametrize("fy", sorted(PART_I))
def test_the_second_slab_and_the_surcharge_are_the_acts_own_words(fy):
    text = _part(*PART_I[fy])
    general = text[:text.index("(II) In the case")]
    rates = [int(r) for r in re.findall(r"\b(5|10|20|30) per ?c ?ent", general)]
    assert rates == [s.rate_percent for s in E.YEARS[fy].old_slabs[1:]], general[-900:]
    assert "Rs. 2,50,000" in general and "Rs. 5,00,000" in general and "Rs. 10,00,000" in general
    ladder = text[text.index("Surcharge on income-tax"):]
    ladder = ladder[:ladder.index("Provided")]
    read = []
    for clause in re.split(r"\([a-e]\) ", ladder):
        m = re.search(r"exceeding (fifty lakh|one crore|two crore|five crore) rupees.*?rate of (\S+) ?per ?cent", clause)
        if m and "not covered" not in clause:
            read.append((_STEP[m.group(1)], _NUMBER[m.group(2)]))
    held = [(b.above_paise, b.rate_percent) for b in E.YEARS[fy].surcharge_brackets]
    if fy == "2021-22":
        assert read[-1] == (5 * CRORE, 35), "the print that disagrees with the year before's Part III"
        read, held = read[:-1], held[:-1]
    assert read == held


def test_fy_2022_23_is_part_i_of_the_finance_act_2023():
    text = _part("finance-act-2023.txt", "PART I INCOME-TAX Paragraph A", "Paragraph B")
    assert "5 per cent. of the amount by which the" in text and "thirty-seven per cent." in text and "Rs. 2,50,000" in text
    assert E.YEARS["2022-23"].old_slabs[1].rate_percent == 5


def test_the_rebate_of_each_year_is_the_amendment_that_set_it():
    words = _words(INDIVIDUAL)
    assert "for the words “two thousand rupees”, the" in words and "“five thousand rupees” shall be substituted with effect from the 1st day of April, 2017" in words
    assert "“three hundred fifty thousand rupees” shall be substituted" in words.replace("the words “three hundred fifty", "“three hundred fifty")
    assert "“two thousand five hundred rupees” shall be substituted" in words
    bill = _words("finance-bill-2019-interim.txt")
    assert "“twelve thousand and five hundred”" in bill and "with effect from the 1st day of April, 2020" in bill
    assert [(E.YEARS[fy].rebate.threshold_paise // RS, E.YEARS[fy].rebate.max_rebate_paise // RS) for fy in sorted(E.YEARS)] == [
        (500_000, 2_000), (500_000, 5_000), (350_000, 2_500), (350_000, 2_500), (500_000, 12_500), (500_000, 12_500),
        (500_000, 12_500), (500_000, 12_500)]
    assert not any(y.rebate.marginal_relief for y in E.YEARS.values()), "the proviso with the relief begins with FY 2023-24"


def test_the_cess_is_three_per_cent_until_fy_2017_18_and_four_after():
    words = _words(INDIVIDUAL)
    assert "“Education Cess on income-tax”, calculated at the rate of two per cent." in words
    assert "“Health and Education Cess on income-tax”, calculated at the rate of four per cent." in words
    assert [E.YEARS[fy].cess_percent for fy in sorted(E.YEARS)] == [3, 3, 3, 4, 4, 4, 4, 4]


def test_the_new_regimes_first_table_is_section_115bac_1():
    words = _words(INDIVIDUAL)
    table = words[words.index("‘115BAC. (1)"):]
    assert [int(r) for r in re.findall(r"(\d+) per cent\.", table[:table.index("Provided")])] == [5, 10, 15, 20, 25, 30]
    assert "beginning on or after the 1st day of April, 2021" in table
    assert [fy for fy in sorted(E.YEARS) if E.YEARS[fy].new_slabs] == ["2020-21", "2021-22", "2022-23"]


@pytest.mark.parametrize("fy, income_rs, new, tax_rs", [
    # Worked by hand from the Act's own table.
    ("2015-16", 480_000, False, 21_630),       # 23,000 less Rs 2,000, and 3%
    ("2015-16", 800_000, False, 87_550),       # 25,000 + 60,000, and 3%
    ("2016-17", 480_000, False, 18_540),       # 23,000 less Rs 5,000, and 3%
    ("2017-18", 340_000, False, 2_060),        # 4,500 less Rs 2,500, and 3%
    ("2017-18", 360_000, False, 5_665),        # 5,500, above the Rs 3.5 lakh limit
    ("2018-19", 800_000, False, 75_400),       # 72,500, and 4%
    ("2019-20", 500_000, False, 0),            # the whole Rs 12,500 rebated
    ("2019-20", 500_010, False, 13_002),       # the cliff: no marginal relief
    ("2020-21", 1_500_000, True, 195_000),     # 12,500 + 25,000 + 37,500 + 50,000 + 62,500, and 4%
    ("2022-23", 1_500_000, False, 273_000),    # 1,12,500 + 1,50,000, and 4%
    ("2016-17", 12_000_000, False, 4_056_912),   # 34,25,000 with 15%, and 3%: 40,56,912.50, below the limit above Rs 1 crore
])
def test_figures_worked_by_hand(fy, income_rs, new, tax_rs):
    assert E.tax_on_total_income(fy, income_rs * RS, new) // RS == tax_rs


def test_just_above_one_crore_the_surcharge_is_limited_to_the_income_above_it():
    at, above = (E.tax_on_total_income("2015-16", x * RS, False) for x in (10_000_000, 10_010_000))
    assert at == 2_825_000 * RS * 103 // 100
    assert above == (2_825_000 + 10_000) * RS * 103 // 100, "tax and surcharge exceed the tax at Rs 1 crore by the extra Rs 10,000 and no more"


def test_the_arithmetic_is_the_engines_own_on_a_year_both_are_given(monkeypatch):
    r = RATES_BY_FY["2023-24"]
    monkeypatch.setitem(E.YEARS, "2023-24", E.EarlierYear(
        "2023-24", r.old_regime_slabs_general, r.new_regime_slabs, r.old_regime_rebate, r.surcharge_brackets, r.cess_percent))
    for income in (3 * LAKH, 5 * LAKH, 5 * LAKH + 7_00, 9_87_654 * RS, 50 * LAKH, 50 * LAKH + 9_990 * RS, 1_02 * LAKH, 2 * CRORE + LAKH, 6 * CRORE):
        engine = ITREngine().compute(ITRComputeRequest(other_income_paise=income, fy="2023-24", use_new_regime=False)).total_tax_paise
        assert E.tax_on_total_income("2023-24", income, False) == engine, income


# ── through the relief itself ───────────────────────────────────────────────

def _relief(fy, amount, income, regime=None, **kw):
    return A.compute_relief(receipt_fy="2026-27", total_income_receipt_year_paise=30 * LAKH, form_10e_acknowledgement="39-1", use_new_regime=False,
                            arrears=[A.ArrearSlice(fy=fy, amount_paise=amount, total_income_that_year_paise=income, use_new_regime=regime)], **kw)


def test_an_arrear_of_fy_2018_19_is_relieved_at_that_years_slabs():
    r = _relief("2018-19", 2 * LAKH, 6 * LAKH)
    assert r.available and not r.gaps
    assert r.per_year[0]["additional_tax_paise"] == 2 * LAKH * 20 // 100 * 104 // 100, "both incomes in the 20% slab"
    assert r.difference_a_paise == 2 * LAKH * 30 // 100 * 104 // 100
    assert r.relief_paise == 2 * LAKH * 10 // 100 * 104 // 100


def test_a_year_with_one_regime_needs_nothing_stated_and_refuses_the_other():
    quiet = A.compute_relief(receipt_fy="2026-27", total_income_receipt_year_paise=30 * LAKH, use_new_regime=True, form_10e_acknowledgement="39-1",
                             arrears=[A.ArrearSlice(fy="2018-19", amount_paise=LAKH, total_income_that_year_paise=6 * LAKH)])
    assert quiet.available and quiet.notes == [] and quiet.per_year[0]["regime"] == "old"
    refused = _relief("2018-19", LAKH, 6 * LAKH, regime=True)
    assert not refused.available and "did not exist" in refused.gaps[0] and "2020-21" in refused.gaps[0]


def test_from_fy_2020_21_an_unstated_regime_is_still_said():
    r = _relief("2021-22", LAKH, 6 * LAKH)
    assert r.available and "was not stated" in r.notes[0]


def test_the_one_surcharge_two_prints_disagree_on_is_refused_and_not_chosen():
    r = _relief("2021-22", LAKH, 5 * CRORE)
    assert not r.available and "35%" in r.gaps[0] and "37%" in r.gaps[0]
    assert _relief("2021-22", LAKH, 5 * CRORE - 2 * LAKH).available, "at or below Rs 5 crore nothing is in doubt"


def test_a_year_before_these_is_still_refused():
    r = _relief("2014-15", LAKH, 6 * LAKH)
    assert not r.available and "2014-15" in r.gaps[0] and "holds no entry" in r.gaps[0]


def test_no_year_here_is_opened_for_a_return():
    from domain.income_tax import computable_years
    assert not set(E.YEARS) & set(RATES_BY_FY)
    assert not set(E.YEARS) & set(computable_years.computable_years())

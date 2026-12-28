"""An individual's income-tax for FY 2015-16 to FY 2022-23, for section 89 relief alone (POST-C-136, POST-C-110).

WHY A STORE OF ITS OWN AND NOT EIGHT MORE ROWS OF `statutory_rates.RATES_BY_FY`. That registry opens a year for a return, and a
return of these years needs what is not held for them: the capital-gains rates of each year, a firm's and a company's rates, the
presumptive limits, the minimum tax. Section 89 needs none of that. It asks one question of an earlier year, "what was the tax on
this total income", twice, and this module answers that one question for the years whose Acts were read.

READ 28-12-2026 (IST), each figure in the Act that charged it. A Finance Act's First Schedule, Part I charges the assessment year
that begins in its April, which is the financial year just ended (docs/compliance/sources/income-tax/):

  FY 2015-16   Finance Act 2016, Part I Paragraph A (individual-rates-fy-2015-16-to-2019-20.txt)
  FY 2016-17   Finance Act 2017, Part I Paragraph A (the same file)
  FY 2017-18   Finance Act 2018, Part I Paragraph A (the same file)
  FY 2018-19   Finance (No. 2) Act 2019, Part I Paragraph A (the same file)
  FY 2019-20   Finance Act 2020, Part I Paragraph A (finance-act-2020-first-schedule.txt)
  FY 2020-21   Finance Act 2021, Part I Paragraph A (finance-act-2021-first-schedule.txt)
  FY 2021-22   Finance Act 2022, Part I Paragraph A (finance-act-2022-first-schedule.txt)
  FY 2022-23   Finance Act 2023, Part I Paragraph A (finance-act-2023.txt)

  THE SLABS    10% on the second slab for FY 2015-16 and FY 2016-17, 5% from FY 2017-18; 20% and 30% above throughout.
  THE NEW REGIME   s.115BAC(1) as the Finance Act 2020 (s.53) inserted it: a person's own option, from the assessment year
               beginning 1-4-2021, so from FY 2020-21. There was no such choice before.
  THE REBATE   s.87A: Rs 2,000 up to Rs 5 lakh for FY 2015-16 (the words the Finance Act 2016 s.46 replaced); Rs 5,000 for FY
               2016-17 (that section, from 1-4-2017); Rs 2,500 up to Rs 3.5 lakh for FY 2017-18 and FY 2018-19 (Finance Act 2017
               s.38, from 1-4-2018); Rs 12,500 up to Rs 5 lakh from FY 2019-20 (clause 8 of the Finance Bill 2019, from 1-4-2020,
               and the section as it is printed today, whose main limb reads so). Its proviso for the new regime begins with FY
               2023-24, so both regimes of these years take the main limb and neither has marginal relief.
  THE SURCHARGE    12% above Rs 1 crore for FY 2015-16, 15% for FY 2016-17; 10% above Rs 50 lakh and 15% above Rs 1 crore for FY
               2017-18 and FY 2018-19; then 25% above Rs 2 crore and 37% above Rs 5 crore, for both regimes.
  THE CESS     2% and 1% on the tax and surcharge to FY 2017-18, 4% from FY 2018-19.

ONE RATE IS NOT SETTLED. For FY 2021-22 and a total income above Rs 5 crore, Part I of the Finance Act 2022 prints "thirty-five per
cent." on the Department's site and in the Bill the Budget site carries, where Part III of the Finance Act 2021, the rates for tax
deducted from that same year's salary, prints "thirty-seven". Nothing held says which was charged, so that income is refused.
"""
from __future__ import annotations

from dataclasses import dataclass

from domain.income_tax.rounding import nearest_ten_rupees
from domain.income_tax.statutory_rates import (
    RebateRule, SlabBracket, SurchargeBracket, apply_rebate_87a, apply_surcharge_with_marginal_relief, slab_tax_paise,
)
from domain.income_tax.statutory_rates import _OLD_REBATE, _OLD_SLABS_GENERAL, _SURCHARGE_PARAGRAPH_A

LAKH = 100_000_00

#: The slabs of a person under sixty before the Finance Act 2017 halved the second one.
_OLD_SLABS_10_PERCENT = (SlabBracket(250_000_00, 0), SlabBracket(500_000_00, 10), SlabBracket(1_000_000_00, 20), SlabBracket(None, 30))

#: s.115BAC(1), the Table: from FY 2020-21 until sub-section (1A) took its place from FY 2023-24.
_NEW_SLABS_115BAC_1 = (
    SlabBracket(250_000_00, 0), SlabBracket(500_000_00, 5), SlabBracket(750_000_00, 10), SlabBracket(1_000_000_00, 15),
    SlabBracket(1_250_000_00, 20), SlabBracket(1_500_000_00, 25), SlabBracket(None, 30))


@dataclass(frozen=True)
class EarlierYear:
    fy: str
    old_slabs: tuple[SlabBracket, ...]
    #: None in a year the new regime did not exist.
    new_slabs: tuple[SlabBracket, ...] | None
    rebate: RebateRule
    surcharge_brackets: tuple[SurchargeBracket, ...]
    cess_percent: int
    #: A total income above this has a rate the held texts disagree on, or None.
    unsettled_above_paise: int | None = None


def _rebate(limit_paise: int, most_paise: int) -> RebateRule:
    return RebateRule(threshold_paise=limit_paise, max_rebate_paise=most_paise, marginal_relief=False)


_ONE_CRORE = 100 * LAKH
_TEN_AND_FIFTEEN = (SurchargeBracket(50 * LAKH, 10), SurchargeBracket(_ONE_CRORE, 15))

YEARS: dict[str, EarlierYear] = {
    "2015-16": EarlierYear("2015-16", _OLD_SLABS_10_PERCENT, None, _rebate(5 * LAKH, 2_000_00), (SurchargeBracket(_ONE_CRORE, 12),), 3),
    "2016-17": EarlierYear("2016-17", _OLD_SLABS_10_PERCENT, None, _rebate(5 * LAKH, 5_000_00), (SurchargeBracket(_ONE_CRORE, 15),), 3),
    "2017-18": EarlierYear("2017-18", _OLD_SLABS_GENERAL, None, _rebate(350_000_00, 2_500_00), _TEN_AND_FIFTEEN, 3),
    "2018-19": EarlierYear("2018-19", _OLD_SLABS_GENERAL, None, _rebate(350_000_00, 2_500_00), _TEN_AND_FIFTEEN, 4),
    "2019-20": EarlierYear("2019-20", _OLD_SLABS_GENERAL, None, _OLD_REBATE, _SURCHARGE_PARAGRAPH_A, 4),
    "2020-21": EarlierYear("2020-21", _OLD_SLABS_GENERAL, _NEW_SLABS_115BAC_1, _OLD_REBATE, _SURCHARGE_PARAGRAPH_A, 4),
    "2021-22": EarlierYear("2021-22", _OLD_SLABS_GENERAL, _NEW_SLABS_115BAC_1, _OLD_REBATE, _SURCHARGE_PARAGRAPH_A, 4,
                           unsettled_above_paise=500 * LAKH),
    "2022-23": EarlierYear("2022-23", _OLD_SLABS_GENERAL, _NEW_SLABS_115BAC_1, _OLD_REBATE, _SURCHARGE_PARAGRAPH_A, 4),
}


def had_a_choice_of_regime(fy: str) -> bool:
    """Whether a person could be on the new regime in this year (held here): from FY 2020-21."""
    year = YEARS.get(fy)
    return year is None or year.new_slabs is not None


def refusal(fy: str, total_income_paise: int, use_new_regime: bool) -> str | None:
    """Why the tax on this income cannot be worked for this year, in words a CA is shown, or None."""
    year = YEARS[fy]
    if use_new_regime and year.new_slabs is None:
        return (f"{fy}: the new regime did not exist. Section 115BAC's first year is 2020-21, so state the old regime for {fy}.")
    if year.unsettled_above_paise is not None and total_income_paise > year.unsettled_above_paise:
        return (f"{fy}: the surcharge on a total income above ₹5 crore is not settled in the texts held. The Finance Act 2022 prints "
                "35% for this year and the Finance Act 2021's rates for tax deducted from the same year's salary print 37%. Work "
                "this year's tax out by hand.")
    return None


def tax_on_total_income(fy: str, total_income_paise: int, use_new_regime: bool) -> int:
    """The tax, surcharge and cess on a total income of a resident individual under sixty, all of it charged at the slabs.

    The engine's own arithmetic at this year's figures (`itr_engine` for a year `statutory_rates` holds); a test holds the two equal
    on a year they can both be given. The caller asks `refusal` first."""
    year = YEARS[fy]
    slabs = year.new_slabs if use_new_regime and year.new_slabs is not None else year.old_slabs
    income = nearest_ten_rupees(max(0, total_income_paise))   # s.288A, as the engine rounds it

    def at(income_paise: int) -> int:
        return apply_rebate_87a(income_paise, slab_tax_paise(income_paise, slabs), year.rebate)

    tax = at(income)
    tax += apply_surcharge_with_marginal_relief(income, tax, year.surcharge_brackets, None, at)
    return tax + tax * year.cess_percent // 100

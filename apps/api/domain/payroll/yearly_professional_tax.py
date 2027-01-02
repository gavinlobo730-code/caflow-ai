"""Professional tax that is charged by the YEAR and taken a month at a time: Jharkhand, Madhya Pradesh and Punjab (POST-A-935), and Manipur (POST-A-1005).

Every other State built in here but Kerala reads one month's pay against a table (`professional_tax.BUILT_IN_SCHEDULES`). These four do not, and reading a month's pay
against them would be wrong in any month that is not a twelfth of the year. Each rule below is read off the State's own text, stored under
docs/compliance/sources/state-professional-tax/ (read 27-12-2026 and again 31-12-2026):

  Jharkhand       Schedule, entry 1 of the 2011 Act: by the year's salary, up to Rs 3,00,000 nil, to 5,00,000 Rs 1,200, to 8,00,000 Rs 1,800, to
                  10,00,000 Rs 2,100, above that Rs 2,500. Section 3(3)(i): no tax from a person whose salary "do not exceeds fifteen thousand a month".
                  Section 6, Explanation: the tax "shall be charged on monthly basis".
  Madhya Pradesh  Schedule, serial 1, as Act 20 of 2018 put it from 1 April 2018: by the year's salary, up to Rs 2,25,000 nil, to 3,00,000 Rs 1,500 (Rs 125 a
                  month), to 4,00,000 Rs 2,000 (Rs 166 for eleven months and Rs 174 for the twelfth), above that Rs 2,500 (Rs 208 and Rs 212). Rule 13(1): the
                  employer deducts every month "an amount equal to 1/12th of the tax payable by each employee for the relevant year".
  Punjab          Schedule of the State Development Tax Act, 2018: Rs 200 a month from a person assessable under Salaries, and section 4: only from one "whose
                  taxable income for the same financial year, before allowing deduction on account of tax levied under this Act, exceeds the maximum amount
                  which is not chargeable to Income Tax by the amount of tax payable by him under this Act for that year"; senior citizens are exempted.
  Manipur         Schedule of the 1981 Act as the Ninth Amendment Act, 2020 (Manipur Act 7 of 2020) put it, serial 1: by the "total gross annual income", up to Rs
                  1,00,000 nil, to 2,00,000 Rs 1,800, above that Rs 2,500. Section 11(1): payable in advance within the year the pay is earned, and "in case of a
                  salaried employee, the tax shall be deducted or paid in equal monthly instalments". A twelfth of Rs 2,500 is not a whole rupee, so eleven months
                  take Rs 208 and March the Rs 212 that is left. The Act leaves its first day to a notification that was not found; the Assembly's own list of Acts
                  gives 5 March 2020, so the first April after it is used.

THE YEAR'S SALARY IS AN ESTIMATE UNTIL THE YEAR ENDS, and it is the one section 192 already makes: what has been paid, and this month's pay for the months
still to come. When a raise or a month without pay moves somebody to another band, the months already taken were taken at the old one. The month's own amount
stays what the State prints, and the difference is put right in March, over the months paid here: rule 13(3) of Madhya Pradesh and rule 15(1)(b) of Jharkhand
hold a government servant's pay back at the end of the year until the year's tax has been taken. Nothing is ever given back through a payslip. Somebody who
leaves before March has paid the amount printed for each month worked, which is Madhya Pradesh's Explanation: the liability "shall be proportionately reduced".

WHAT IS NOT SALARY is in each Act and is held once, in `salary_for_professional_tax`: bonus and gratuity in the first three (section 2(p), section 2(h) and section
2(m)), and in Manipur overtime and the allowances for house rent, travel and medical care. Perquisites count in all four.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import Optional

from domain.payroll.half_yearly_professional_tax import ThisHalf

#: What the year's figure is measured against.
BY_SALARY, BY_TAXABLE_INCOME = "salary", "taxable_income"
_MARCH = 3


@dataclass(frozen=True)
class YearBand:
    """One row of a State's Schedule. `up_to_paise` belongs to its own band; None is the open top. Twelve months are eleven of `each_month_paise` and the rest."""
    up_to_paise: Optional[int]
    year_paise: int
    each_month_paise: int

    @property
    def twelfth_month_paise(self) -> int:
        return self.year_paise - 11 * self.each_month_paise


@dataclass(frozen=True)
class YearSchedule:
    since: date
    bands: tuple[YearBand, ...]
    text: str
    by: str = BY_SALARY
    #: A month's pay up to which nothing is charged for that month.
    nil_month_paise: int = 0
    #: What a State that leaves more than bonus and gratuity out of the salary leaves out, in the words of the form.
    without: str = ""


NIL = YearBand(None, 0, 0)

#: `since` is the first April the stored text is known to have stood for: Jharkhand's S.O. 31 of 19-06-2020 changed two other entries of the Schedule and left
#: entry 1 as the Gazette of 2012 printed it. Madhya Pradesh's Act 20 of 2018 and Punjab's Act (Gazette of 19-04-2018, in force on its publication) say their own.
YEAR_SCHEDULES: dict[str, tuple[YearSchedule, ...]] = {
    "JH": (YearSchedule(date(2021, 4, 1), (YearBand(3_00_000_00, 0, 0), YearBand(5_00_000_00, 1_200_00, 100_00), YearBand(8_00_000_00, 1_800_00, 150_00),
                                           YearBand(10_00_000_00, 2_100_00, 175_00), YearBand(None, 2_500_00, 208_00)),
                        text="jharkhand-pt-act-2011-gazette.txt", nil_month_paise=15_000_00),),
    "MP": (YearSchedule(date(2018, 4, 1), (YearBand(2_25_000_00, 0, 0), YearBand(3_00_000_00, 1_500_00, 125_00), YearBand(4_00_000_00, 2_000_00, 166_00),
                                           YearBand(None, 2_500_00, 208_00)), text="madhya-pradesh-pt-amendment-act-20-of-2018-schedule.txt"),),
    "MN": (YearSchedule(date(2020, 4, 1), (YearBand(1_00_000_00, 0, 0), YearBand(2_00_000_00, 1_800_00, 150_00), YearBand(None, 2_500_00, 208_00)),
                        text="manipur-pt-ninth-amendment-act-2020.txt", without="without overtime and the allowances for house rent, travel and medical care"),),
    "PB": (YearSchedule(date(2018, 5, 1), (YearBand(None, 2_400_00, 200_00),), text="punjab-state-development-tax-act-2018.txt", by=BY_TAXABLE_INCOME),),
}


@dataclass(frozen=True)
class PaidSoFar:
    """What this client's released payslips of the year before this month say of one employee."""
    #: The months whose pay the State charges, and what was taken from them.
    months: int = 0
    paid_paise: int = 0
    #: What the State's Act leaves out of the pay already given this year (`salary_for_professional_tax`).
    not_salary_paise: int = 0
    unread: bool = False
    #: The part of it inside the half-year being paid, for the State that charges by the half-year.
    half: ThisHalf = ThisHalf()


@dataclass(frozen=True)
class YearFacts:
    """What decides one employee's year, as it is estimated in the month being paid."""
    #: The year's salary as the State's Act means it, perquisites in.
    salary_paise: int
    #: Punjab's: the year's taxable income before this tax is deducted, and the income on which no income tax is charged, both under the regime the employer
    #: deducts under. None where the State does not ask.
    taxable_income_paise: Optional[int] = None
    not_chargeable_paise: Optional[int] = None
    senior: bool = False


def schedule_on(state: Optional[str], on: Optional[date]) -> Optional[YearSchedule]:
    held = YEAR_SCHEDULES.get((state or "").strip().upper(), ())
    return next((s for s in reversed(held) if on is None or s.since <= on), None)


def is_yearly(state: Optional[str]) -> bool:
    return (state or "").strip().upper() in YEAR_SCHEDULES


def band_for(schedule: YearSchedule, facts: YearFacts) -> YearBand:
    """The band the year is in, on what is known this month."""
    if schedule.by == BY_TAXABLE_INCOME:
        band = schedule.bands[0]
        if facts.senior or facts.taxable_income_paise is None or facts.not_chargeable_paise is None:
            return NIL
        return band if facts.taxable_income_paise - facts.not_chargeable_paise >= band.year_paise else NIL
    return next(b for b in schedule.bands if b.up_to_paise is None or facts.salary_paise <= b.up_to_paise)


def month_is_charged(schedule: YearSchedule, month_salary_paise: int) -> bool:
    return month_salary_paise > schedule.nil_month_paise


def deducted_in(state: str, *, on: date, month_salary_paise: int, facts: YearFacts, before: PaidSoFar) -> int:
    """What this month's payslip takes: the State's own monthly amount, and in March what is left of the amounts due for the months paid here."""
    schedule = schedule_on(state, on)
    if schedule is None or month_salary_paise <= 0:
        return 0
    band = band_for(schedule, facts)
    charged = month_is_charged(schedule, month_salary_paise)
    this_month = 0 if not charged else band.twelfth_month_paise if on.month == _MARCH else band.each_month_paise
    if on.month != _MARCH or before.unread:
        return this_month
    return max(0, this_month + band.each_month_paise * before.months - before.paid_paise)


def of_the_year(state: str, *, on: date, this_month_paise: int, month_salary_paise: int, facts: YearFacts, before: PaidSoFar, months_left: int) -> int:
    """The year's tax on this employer's pay, for the deduction from salary (section 16(iii)): what was taken, this month's, and the months to come."""
    schedule = schedule_on(state, on)
    if schedule is None:
        return 0
    band, to_come = band_for(schedule, facts), max(0, months_left - 1)
    ahead = 0 if not month_is_charged(schedule, month_salary_paise) else band.each_month_paise * to_come
    if ahead and to_come and on.month != _MARCH and (_months_to_march(on) == to_come):
        ahead += band.twelfth_month_paise - band.each_month_paise
    return before.paid_paise + this_month_paise + ahead


def _months_to_march(on: date) -> int:
    return (_MARCH - on.month) % 12

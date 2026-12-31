"""Professional tax of an employee who works inside the Greater Chennai Corporation's limits (POST-A-885).

WHOSE TAX IT IS. In Tamil Nadu the local body charges it and not the State: "Every person who is engaged actively or otherwise in any profession, trade,
calling or employment within a municipality, shall be liable to pay the half-yearly tax to the municipality at the rates specified in the Table below, till
such time as the next general revision of tax is carried out by the Council" (Tamil Nadu Urban Local Bodies Rules, 2023, rule 275(2), stored). So "Tamil
Nadu" on an employee does not decide it: the record has to say that the place of work is inside the Corporation's limits (a home is one, for somebody who
works from it, rule 274(d)), and an employee anywhere else in the State stays a named gap, because their council may have revised the table.

THREE THINGS IT DOES NOT SHARE WITH A MONTHLY SLAB
    * It is one amount for a HALF-YEAR, taken from the pay of August and of January (rule 277(2)).
    * It is read against LAST YEAR'S income: "the average of the gross income derived by a person during the two half-years of the previous financial
      year" (rule 274(a)). Nothing of the month being paid is in it.
    * Salary there takes in perquisites and leaves out "any form of bonus or gratuity" (rule 274(e)).

WHERE THE INCOME COMES FROM. The figure the CA states for that year, or this client's own released payslips where the employee was employed here for the
whole of it and has all twelve. The Rules do not say what is taken for somebody with no income on record for the year, so that is asked and never
guessed. A payslip holds one-time earnings as one sum, bonus and the rest together, so the tax is worked out both without any of them and with all of
them: where the two agree the bonus does not matter, and where they do not the CA is asked.

THE RATES are the Corporation's own notice of 4 August 2026 (stored): one table from 1 April 2018, revised from the second half of 2024-25. The Rules came
into force on 13 April 2023 (rule 1(3)) and what they replaced has not been read, so no half-year before that one is worked out.

Pure: no database, and it posts nothing.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import Literal, Optional

from domain.money_sentence import rupee_text

STATE = "TN"

#: What the employee record says about where a Tamil Nadu employee works. Nothing recorded is neither.
GREATER_CHENNAI = "greater_chennai"
ELSEWHERE = "elsewhere"
LOCAL_BODIES = (GREATER_CHENNAI, ELSEWHERE)
#: The same two, as the type of the box that asks (a test holds the two together).
LocalBody = Literal["greater_chennai", "elsewhere"]

#: The three columns of the employee record this reads (migration 939).
EMPLOYEE_FIELDS = ("pt_local_body", "pt_half_yearly_income_paise", "pt_half_yearly_income_fy")

RULES = "Tamil Nadu Urban Local Bodies Rules, 2023"
#: The first half-year worked out: the one the Rules came into force in.
FIRST_HALF_YEAR = date(2023, 4, 1)

#: (the highest half-yearly income of the band in rupees, None for no upper end; the half-year's tax in rupees), from the half-year named.
_TABLES: tuple[tuple[date, tuple[tuple[Optional[int], int], ...]], ...] = (
    (FIRST_HALF_YEAR, ((21_000, 0), (30_000, 135), (45_000, 315), (60_000, 690), (75_000, 1_025), (None, 1_250))),
    (date(2024, 10, 1), ((21_000, 0), (30_000, 180), (45_000, 425), (60_000, 930), (75_000, 1_025), (None, 1_250))),
)
#: The month the tax is taken in, of the half-year that begins in the month beside it.
DEDUCTED_IN = {8: 4, 1: 10}

WHERE_NOT_SAID = ("Works in Tamil Nadu, where each city or town charges its own professional tax, so NOTHING has been deducted. Say on the employee whether "
                  "they work inside the Greater Chennai Corporation's limits.")
SOMEWHERE_ELSE = ("Works in Tamil Nadu outside Greater Chennai. Each council there sets its own professional tax and none of theirs is built in, so NOTHING "
                  "has been deducted. Take the amount from that council's notice.")


def is_inside(emp: dict) -> bool:
    """Whether this employee's professional tax is the Corporation's."""
    return bool(emp.get("pt_applicable")) and (emp.get("pt_state") or "").strip().upper() == STATE and emp.get("pt_local_body") == GREATER_CHENNAI


def half_year_of(day: date) -> date:
    """The first day of the half-year (1 April or 1 October) a day falls in."""
    if 4 <= day.month <= 9:
        return date(day.year, 4, 1)
    return date(day.year if day.month >= 10 else day.year - 1, 10, 1)


def deduction_month(half: date) -> date:
    """The first day of the month a half-year's tax is taken in."""
    return date(half.year, 8, 1) if half.month == 4 else date(half.year + 1, 1, 1)


def half_year_label(half: date) -> str:
    return f"April to September {half.year}" if half.month == 4 else f"October {half.year} to March {half.year + 1}"


def tax_for(income_paise: int, half: date) -> Optional[int]:
    """The half-year's tax in paise on an average half-yearly income, or None for a half-year before the first one worked out."""
    table = next((bands for since, bands in reversed(_TABLES) if since <= half), None)
    if table is None:
        return None
    return next(rupees for top, rupees in table if top is None or income_paise <= top * 100) * 100


@dataclass(frozen=True)
class YearPaidHere:
    """What this client's released payslips say of one employee's previous year."""
    months: int
    #: Everything paid, and the part of it that was one-time (bonus among it).
    gross_paise: int
    one_time_paise: int
    #: What the year's perquisites were valued at.
    perquisites_paise: int
    employed_all_year: bool


@dataclass(frozen=True)
class Position:
    """One employee inside the Corporation's limits, for the payroll of one month."""
    #: The previous year, as "2025-26".
    income_year: str
    stated_paise: Optional[int] = None
    paid_here: Optional[YearPaidHere] = None
    #: Last year's payslips could not be read.
    unread: bool = False
    #: No pay was drawn in the month the tax is taken in, and it has not been taken since in this half-year (rule 277(5)).
    owed_from_an_unpaid_month: bool = False

    def _incomes(self) -> tuple[int, ...]:
        """The average half-yearly income, or the two ends it lies between; () where nothing on record gives one."""
        if self.stated_paise is not None:
            return (self.stated_paise,)
        here = self.paid_here
        if here is None or here.months != 12 or not here.employed_all_year:
            return ()
        everything = here.gross_paise + here.perquisites_paise
        return (everything - here.one_time_paise) // 2, everything // 2

    def tax(self, half: date) -> Optional[int]:
        """The half-year's tax, or None where the income is not known well enough to say which band it is in."""
        found = {tax_for(i, half) for i in self._incomes()}
        return found.pop() if len(found) == 1 else None

    def _is_taken_in(self, month_end: date) -> bool:
        return month_end.month in DEDUCTED_IN or self.owed_from_an_unpaid_month

    def deducted_in(self, month_end: date, gross_paise: int) -> int:
        """What this month's payslip takes: the half-year's tax in August and in January, or in the next month with pay where none was drawn then."""
        if gross_paise <= 0 or not self._is_taken_in(month_end):
            return 0
        return self.tax(half_year_of(month_end)) or 0

    def of_the_year(self, on: date, months_employed: int) -> int:
        """What the financial year `on` falls in takes from the pay of somebody employed for its last `months_employed` months."""
        april = date(on.year if on.month >= 4 else on.year - 1, 4, 1)
        halves = [h for h, months_from_it in ((april, 8), (date(april.year, 10, 1), 3)) if months_employed >= months_from_it]
        return sum(self.tax(h) or 0 for h in halves)

    def gap(self, month_end: date) -> str:
        """What the run says where the tax falls to be taken this month and cannot be worked out; "" otherwise."""
        half = half_year_of(month_end)
        if not self._is_taken_in(month_end) or self.tax(half) is not None:
            return ""
        where = f"works inside the Greater Chennai Corporation's limits, whose tax goes by the average half-yearly income of FY {self.income_year}"
        if half < FIRST_HALF_YEAR:
            return ("works inside the Greater Chennai Corporation's limits, and its professional tax is built in from April 2023 (the day its Rules came into "
                    "force), so NOTHING has been deducted.")
        if self.unread:
            return f"{where}. Last year's payslips could not be read, so NOTHING has been deducted. Recompute the run before releasing it."
        if incomes := self._incomes():
            return (f"{where}. That was {rupee_text(incomes[0])} without the year's one-time pay and {rupee_text(incomes[1])} with it, which are different "
                    f"bands, and only a bonus or gratuity is left out (rule 274(e)). NOTHING has been deducted: state the income on the employee.")
        return (f"{where}, and this client's payslips do not cover the whole of that year. NOTHING has been deducted: state the income on the employee, "
                f"which is the year's pay without any bonus or gratuity, divided by two (rule 274). The Rules do not say what is taken for somebody who "
                f"earned nothing that year: ask the Corporation.")


def joined_after_the_deduction(joined: Optional[date], month_end: date) -> str:
    """Said once, in the month somebody joins after their half-year's August or January. The Rules take the tax from the pay of one month and do not say
    who takes it from somebody who changed employers after it."""
    if joined is None or (joined.year, joined.month) != (month_end.year, month_end.month):
        return ""
    taken = deduction_month(half_year_of(month_end))
    if date(month_end.year, month_end.month, 1) <= taken:
        return ""
    return (f"joined after {taken:%B}, the month Greater Chennai's tax for {half_year_label(half_year_of(month_end))} is taken in, so nothing was deducted "
            f"here. Ask whether their last employer took it.")

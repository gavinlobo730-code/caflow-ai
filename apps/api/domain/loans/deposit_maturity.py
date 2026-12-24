"""What a fixed deposit is worth on the day it matures, worked out from the deposit's OWN terms (POST-A-266).

THE RECEIPT IS THE DOCUMENT OF RECORD. The bank prints the maturity amount on it, and an amount typed from the receipt is stored as it stands and
never recomputed. This is for a deposit whose receipt gives the terms and not the amount.

NOTHING IS ASSUMED ABOUT HOW A BANK COMPOUNDS. The register used to raise the whole term to a power of a year, which is no bank's rule: a
cumulative deposit is usually compounded every quarter, a deposit that pays its interest out does not compound at all, and banks differ on the days
left over after the last whole period. None of that is a statutory figure and nothing this repository holds says which a bank uses, so the person
states it off the receipt, and where a term the answer turns on is not stated the answer is refused with a sentence naming it.

    interest_terms      paid_out       the interest is paid to the holder as it falls due; the principal comes back
                        at_maturity    simple interest for the whole term, paid with the principal
                        compounded     the interest is added to the deposit every `compounding_months` (1, 3, 6 or 12)
    days_left           simple_365     simple interest for the days, on a year of 365 days
                        simple_actual  the same on the days the calendar year has, 366 in a leap year
                        none           no interest for them

`days_left` says how days are paid: every day of an `at_maturity` deposit, and the days after the last whole period of a `compounded` one. Exact
decimal arithmetic, rounded half up to the paisa once, at the end. Before any tax the bank deducts under section 194A.
"""
from __future__ import annotations

from calendar import isleap
from dataclasses import dataclass
from datetime import date
from decimal import ROUND_HALF_UP, Decimal, localcontext
from typing import Optional

from domain.recurrence import add_months_clamped

INTEREST_TERMS = ("paid_out", "at_maturity", "compounded")
COMPOUNDING_MONTHS = (1, 3, 6, 12)
DAYS_LEFT = ("simple_365", "simple_actual", "none")

_PERIOD_WORDS = {1: "month", 3: "quarter", 6: "half-year", 12: "year"}
_DAYS_WORDS = {"simple_365": "simple interest on a 365-day year", "simple_actual": "simple interest on the actual days of the year", "none": "no interest"}


class TermNeeded(ValueError):
    """The answer turns on a term nobody has stated, or on two that contradict each other. The message is for the person."""


@dataclass(frozen=True)
class Maturity:
    amount_paise: int
    whole_periods: int
    days_left: int
    worked: str          # how the amount was reached, in words


def _plural(n: int, word: str) -> str:
    return f"{n} {word}" if n == 1 else f"{n} {word}s"


def _year_fraction(start: date, end: date, days_left: Optional[str]) -> Decimal:
    """The part of a year from `start` to `end` as `days_left` counts it."""
    if days_left == "simple_365":
        return Decimal((end - start).days) / Decimal(365)
    total, at = Decimal(0), start
    while at < end:
        upto = min(end, date(at.year + 1, 1, 1))
        total += Decimal((upto - at).days) / Decimal(366 if isleap(at.year) else 365)
        at = upto
    return total


def work_out(principal_paise: int, annual_rate_percent: Decimal, start: date, maturity: date, *, interest_terms: str,
             compounding_months: Optional[int] = None, days_left: Optional[str] = None) -> Maturity:
    """The maturity amount in whole paise, with how it was reached. Raises TermNeeded in words."""
    if principal_paise <= 0:
        raise TermNeeded("Enter a principal amount above nil.")
    rate = Decimal(str(annual_rate_percent)) / Decimal(100)
    if rate <= 0:
        raise TermNeeded("Enter an interest rate above nil.")
    if maturity <= start:
        raise TermNeeded("Maturity date must be after start date.")
    if interest_terms not in INTEREST_TERMS:
        raise TermNeeded("Say how the interest is paid: as it falls due, at maturity, or added to the deposit.")
    if (interest_terms == "compounded") != (compounding_months is not None):
        raise TermNeeded("Say how often the interest is added to the deposit." if interest_terms == "compounded"
                         else "Only interest that is added to the deposit has a compounding period.")
    every = compounding_months or 0
    if compounding_months is not None and compounding_months not in COMPOUNDING_MONTHS:
        raise TermNeeded("Interest is added every month, quarter, half-year or year.")
    if days_left is not None and days_left not in DAYS_LEFT:
        raise TermNeeded("Say how the days are paid.")

    if interest_terms == "paid_out":
        return Maturity(principal_paise, 0, 0, "The interest is paid out as it falls due, so the principal comes back.")

    with localcontext() as ctx:
        ctx.prec = 60
        amount, days = Decimal(principal_paise), (maturity - start).days
        if interest_terms == "at_maturity":
            if days_left in (None, "none"):
                raise TermNeeded("Say what year the days are counted on, 365 days or the actual days of the year.")
            amount *= 1 + rate * _year_fraction(start, maturity, days_left)
            return Maturity(_paise(amount), 0, days, f"{_DAYS_WORDS[days_left][0].upper()}{_DAYS_WORDS[days_left][1:]}, for {_plural(days, 'day')}.")
        periods = 0
        while add_months_clamped(start, every * (periods + 1)) <= maturity:
            periods += 1
        amount *= (1 + rate * Decimal(every) / Decimal(12)) ** periods
        last = add_months_clamped(start, every * periods)
        left, word = (maturity - last).days, _PERIOD_WORDS[every]
        worked = f"Compounded for {_plural(periods, 'whole ' + word)}"
        if left:
            if days_left is None:
                raise TermNeeded(f"The deposit runs {_plural(left, 'day')} past its last whole {word}. Say how the receipt pays them.")
            if days_left != "none":
                amount *= 1 + rate * _year_fraction(last, maturity, days_left)
            worked += f", then {_DAYS_WORDS[days_left]} for {_plural(left, 'day')}"
        return Maturity(_paise(amount), periods, left, worked + ".")


def _paise(amount: Decimal) -> int:
    return int(amount.quantize(Decimal(1), rounding=ROUND_HALF_UP))

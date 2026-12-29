"""What each instalment of a loan repays and what of it is interest (POST-B-240).

THE BANK'S OWN SCHEDULE IS THE DOCUMENT OF RECORD. A lender prints one, instalment by instalment, and where it is uploaded every figure is the bank's and nothing
here is worked out. This module works a schedule out only for a loan whose lender's is not to hand, and says what it assumed.

HOW ONE IS WORKED OUT. Interest for a month is the balance times the yearly rate over twelve, rounded to the paisa; what is left of the instalment repays the loan;
the last instalment is the balance and its own interest, whatever that comes to. The instalment is the one the agreement states (`domain/loans/emi` says why the
formula's figure is a guide). It does not know: interest for a broken first period, a rate that changed, a payment made early, a flat rate, or a lender that counts
days. Each of those is a reason to upload the lender's own, and the screen says so.

WHAT A SCHEDULE MUST BE, whoever made it (`problems`): in date order, every instalment the sum of its two parts, and every balance the one before it less what was
repaid; and it goes to the end of the loan. A file that fails one is refused with the rows named, because a bank line is split on these figures and a year end reads what
falls due after it.

THE YEAR END (`at_year_end`). The balance after the last instalment due by that day; what falls due in the twelve months after it, which Schedule III Division I asks
to be shown apart ("current maturities of Long term borrowings shall be disclosed separately"); the interest inside the instalments due in the year; and the interest
run since the last instalment, taken by days from the next one's, because it is a cost of the year that no instalment has carried yet. All of it is what the schedule
says; what the books say is the caller's to set beside it.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from decimal import ROUND_HALF_UP, Decimal
from typing import Optional, Sequence

from domain.day_text import day_text
from domain.loans.emi import emi_paise
from domain.money_sentence import rupee_text
from domain.recurrence import add_months_clamped

#: A schedule longer than this is not one a client repays monthly (forty years).
MOST_INSTALMENTS = 480
#: How many wrong rows a refusal names.
NAMED_ROWS = 5


@dataclass(frozen=True)
class Instalment:
    no: int
    due_on: date
    instalment_paise: int
    principal_paise: int
    interest_paise: int
    balance_paise: int          # owed after it


class ScheduleRefused(ValueError):
    """A schedule that cannot be kept, in words for a person."""


def work_out(*, principal_paise: int, annual_rate_bps: int, first_due_on: date, instalment_paise: Optional[int] = None, months: Optional[int] = None) -> list[Instalment]:
    """The schedule for a balance repaid in equal monthly instalments. State the instalment, or how many there are, or both; with both, the stated instalment is paid
    every month and the last one clears what is left."""
    if principal_paise <= 0:
        raise ScheduleRefused("Enter the amount still to be repaid.")
    if annual_rate_bps < 0:
        raise ScheduleRefused("The interest rate cannot be below nil.")
    if months is not None and not 1 <= months <= MOST_INSTALMENTS:
        raise ScheduleRefused(f"Enter between 1 and {MOST_INSTALMENTS} instalments.")
    if instalment_paise is None:
        if months is None:
            raise ScheduleRefused("Enter the monthly instalment, or how many instalments are left.")
        instalment_paise = emi_paise(principal_paise, annual_rate_bps, months)
    out: list[Instalment] = []
    balance = principal_paise
    while balance > 0:
        no = len(out) + 1
        if no > MOST_INSTALMENTS:
            raise ScheduleRefused(f"At this instalment the loan is not repaid in {MOST_INSTALMENTS} months. Check the instalment and the rate.")
        interest = int((Decimal(balance) * annual_rate_bps / 10_000 / 12).quantize(Decimal(1), rounding=ROUND_HALF_UP))
        if interest >= instalment_paise and not (months and no == months):
            raise ScheduleRefused(f"The first instalment of {rupee_text(instalment_paise)} does not cover the month's interest of {rupee_text(interest)}, so the loan would never be repaid.")
        paid = balance + interest if (months and no == months) or balance + interest <= instalment_paise else instalment_paise
        balance -= paid - interest
        out.append(Instalment(no, add_months_clamped(first_due_on, no - 1), paid, paid - interest, interest, balance))
    if months and len(out) != months:
        raise ScheduleRefused(f"At {rupee_text(instalment_paise)} a month the loan is repaid in {len(out)} instalments, not {months}. Correct one of the two.")
    return out


def problems(rows: Sequence[Instalment]) -> list[str]:
    """What is wrong with a lender's schedule as it was read, one sentence a row, at most `NAMED_ROWS` of them and how many more there are."""
    if not rows:
        return ["The file has no instalments."]
    if len(rows) > MOST_INSTALMENTS:
        return [f"The file has {len(rows)} instalments. {MOST_INSTALMENTS} is the most a schedule holds."]
    said: list[str] = []
    before: Optional[Instalment] = None
    for r in rows:
        at = f"Instalment {r.no} ({day_text(r.due_on)})"
        if min(r.principal_paise, r.interest_paise, r.balance_paise) < 0 or r.instalment_paise <= 0:
            said.append(f"{at} has an amount below nil, or no instalment.")
        elif r.principal_paise + r.interest_paise != r.instalment_paise:
            said.append(f"{at} is {rupee_text(r.instalment_paise)}, and its principal and interest come to {rupee_text(r.principal_paise + r.interest_paise)}.")
        elif before is not None and r.due_on <= before.due_on:
            said.append(f"{at} is not after the one before it.")
        elif before is not None and before.balance_paise - r.principal_paise != r.balance_paise:
            said.append(f"{at} leaves {rupee_text(r.balance_paise)}, and {rupee_text(before.balance_paise)} less its principal is {rupee_text(before.balance_paise - r.principal_paise)}.")
        before = r
    if not said and rows[-1].balance_paise > rows[-1].instalment_paise:
        return [f"The file ends with {rupee_text(rows[-1].balance_paise)} still owed. Upload the whole schedule, down to the last instalment."]
    if len(said) > NAMED_ROWS:
        return [*said[:NAMED_ROWS], f"And {len(said) - NAMED_ROWS} more."]
    return said


@dataclass(frozen=True)
class YearEnd:
    balance_paise: int
    due_within_twelve_months_paise: int
    due_later_paise: int
    interest_in_the_year_paise: int
    principal_in_the_year_paise: int
    interest_not_yet_due_paise: int
    interest_not_yet_due_days: int


def at_year_end(rows: Sequence[Instalment], year_start: date, year_end: date) -> Optional[YearEnd]:
    """The schedule's figures for one financial year, or None where the loan was not running in it."""
    if not rows or rows[-1].due_on < year_start:
        return None
    paid = [r for r in rows if r.due_on <= year_end]
    later = [r for r in rows if r.due_on > year_end]
    owed = later[0].balance_paise + later[0].principal_paise if later else rows[-1].balance_paise        # a lender's own schedule may end a few rupees over
    horizon = add_months_clamped(year_end, 12)
    soon = sum(r.principal_paise for r in later if r.due_on <= horizon)
    in_year = [r for r in paid if r.due_on >= year_start]
    accrued, days = 0, 0
    if later and paid:
        since, until = paid[-1].due_on, later[0].due_on
        days = (year_end - since).days
        accrued = int((Decimal(later[0].interest_paise) * days / (until - since).days).quantize(Decimal(1), rounding=ROUND_HALF_UP))
    return YearEnd(balance_paise=owed, due_within_twelve_months_paise=soon, due_later_paise=owed - soon, interest_in_the_year_paise=sum(r.interest_paise for r in in_year),
                   principal_in_the_year_paise=sum(r.principal_paise for r in in_year), interest_not_yet_due_paise=accrued, interest_not_yet_due_days=days)

"""Professional tax that is charged by the HALF-YEAR at one table for the whole State: Kerala (POST-A-1005).

WHO CHARGES IT. Kerala's panchayats, municipalities and corporations, each on the people who work there, and the rates are one table for all of them: the
Government's order G.O.(Rt) 1149/2024/LSGD of 27 June 2024, from 1 October 2024 (stored, read off its pages on 2-1-2027). Nothing read gives the table before that
day, so an earlier half-year is not worked out.

THE RULE, in the two Acts (Kerala Municipality Act, 1994, sections 245 to 259; Kerala Panchayat Raj Act, 1994, sections 204 to 205F; both stored as extracts):
    * a person who "holds any appointment, public or private" there "for not less than sixty days in the aggregate" in the half-year pays one amount for it;
    * it goes by the half-year's income, which "shall not include local allowance or allowances for house rent, carriage hire or travelling expenses";
    * "Before the end of August and February every year each head of office and employer shall assess the tax payable by all employees ... and recover the amount
      from them and pay over". So it is taken from the pay of August and of February;
    * somebody who paid another council for the same half-year pays no more than the difference (section 245(3), section 204(4)).

AUGUST AND FEBRUARY ARE BOTH THE FIFTH MONTH OF THEIR HALF, so the half-year's income is partly still to come: what this client's released payslips paid in the
half-year, this month's pay, and the same again for the month left. A month of the half-year with no payslip here is read at this month's pay, and the run says so.

Pure: no database, and it posts nothing.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta
from typing import Mapping, Optional

#: The month the tax is taken in: the first month of the half-year it is for.
DEDUCTED_IN: dict[int, int] = {8: 4, 2: 10}
#: The fewest days of the half-year somebody works there to owe it.
DAYS_TO_OWE_IT = 60
_MONTHS_IN_A_HALF = 6


@dataclass(frozen=True)
class HalfSchedule:
    since: date
    #: (the highest half-yearly income of the band, None for no upper end; the half-year's tax), in paise.
    bands: tuple[tuple[Optional[int], int], ...]
    text: str


HALF_SCHEDULES: dict[str, tuple[HalfSchedule, ...]] = {
    "KL": (HalfSchedule(date(2024, 10, 1), ((12_000_00 - 1, 0), (18_000_00 - 1, 320_00), (30_000_00 - 1, 450_00), (45_000_00 - 1, 600_00), (1_00_000_00 - 1, 750_00),
                                            (1_25_000_00 - 1, 1_000_00), (None, 1_250_00)), text="kerala-go-rt-1149-2024-lsgd-2024-06-27.txt"),),
}


@dataclass(frozen=True)
class ThisHalf:
    """What this client's released payslips of the half-year before this month say of one employee."""
    months: int = 0
    income_paise: int = 0
    taken_paise: int = 0
    unread: bool = False


def is_half_yearly(state: Optional[str]) -> bool:
    return (state or "").strip().upper() in HALF_SCHEDULES


def half_of(day: date) -> date:
    """The first day of the half-year (1 April or 1 October) a day falls in."""
    return date(day.year, 4, 1) if 4 <= day.month <= 9 else date(day.year if day.month >= 10 else day.year - 1, 10, 1)


def end_of(half: date) -> date:
    return date(half.year, 9, 30) if half.month == 4 else date(half.year + 1, 3, 31)


def label(half: date) -> str:
    return f"April to September {half.year}" if half.month == 4 else f"October {half.year} to March {half.year + 1}"


def deduction_month(half: date) -> date:
    return date(half.year, 8, 1) if half.month == 4 else date(half.year + 1, 2, 1)


def schedule_on(state: Optional[str], half: date) -> Optional[HalfSchedule]:
    held = HALF_SCHEDULES.get((state or "").strip().upper(), ())
    return next((s for s in reversed(held) if s.since <= half), None)


def tax_on(state: Optional[str], income_paise: int, half: date) -> int:
    schedule = schedule_on(state, half)
    return 0 if schedule is None else next(tax for top, tax in schedule.bands if top is None or income_paise <= top)


def owes_it(joined: Optional[date], half: date) -> bool:
    """Whether the half-year holds sixty days of this employment, to its end. Nobody recorded as joining inside it worked the whole of it."""
    return (end_of(half) - max(half, joined or half)).days + 1 >= DAYS_TO_OWE_IT


def _months(first: date, last: date) -> int:
    return max(0, (last.year - first.year) * 12 + last.month - first.month + 1)


def months_with_no_payslip(joined: Optional[date], on: date, before: ThisHalf) -> int:
    """How many months of the half-year before this one were worked and have no released payslip here."""
    half = half_of(on)
    return max(0, _months(max(half, joined or half), date(on.year, on.month, 1) - timedelta(days=1)) - before.months)


def income_of_the_half(*, on: date, joined: Optional[date], this_month_paise: int, each_month_paise: int, before: ThisHalf) -> int:
    """What the half-year comes to on what is known this month."""
    to_come = _months(on, end_of(half_of(on))) - 1
    return before.income_paise + this_month_paise + each_month_paise * (to_come + months_with_no_payslip(joined, on, before))


def deducted_in(state: str, *, on: date, joined: Optional[date], this_month_paise: int, each_month_paise: int, before: ThisHalf) -> int:
    """What this month's payslip takes: the half-year's tax in August and in February, less what has been taken for it."""
    half = half_of(on)
    if on.month not in DEDUCTED_IN or this_month_paise <= 0 or not owes_it(joined, half):
        return 0
    income = income_of_the_half(on=on, joined=joined, this_month_paise=this_month_paise, each_month_paise=each_month_paise, before=before)
    return max(0, tax_on(state, income, half) - before.taken_paise)


def still_to_take(state: str, *, on: date, joined: Optional[date], each_month_paise: int) -> int:
    """What the rest of the financial year after this month takes, for the deduction from salary (section 16(iii)), at this month's regular pay."""
    april = date(on.year if on.month >= 4 else on.year - 1, 4, 1)
    halves = (april, date(april.year, 10, 1))
    return sum(tax_on(state, each_month_paise * _months(max(h, joined or h), end_of(h)), h) for h in halves
               if deduction_month(h) > date(on.year, on.month, 1) and owes_it(joined, h))


def gaps(state: str, name: str, *, on: date, joined: Optional[date], gross_paise: int, before: ThisHalf) -> list[str]:
    """What the run of August or February says of one employee; [] in any other month."""
    half = half_of(on)
    if on.month not in DEDUCTED_IN or schedule_on(state, half) is None or not owes_it(joined, half):
        return []
    if gross_paise <= 0:
        return [f"{name}: no pay was drawn in {on:%B}, the month Kerala's professional tax for {label(half)} is taken in, so nothing was deducted. It is still owed to the "
                f"council by the end of {on:%B}."]
    if before.unread:
        return [f"{name}: this half-year's earlier payslips could not be read, so Kerala's professional tax was worked out as if every month of it were paid like this "
                f"one. Recompute the run before releasing it."]
    out = []
    if missing := months_with_no_payslip(joined, on, before):
        out.append(f"{name}: {missing} month{'s' if missing > 1 else ''} of {label(half)} {'have' if missing > 1 else 'has'} no payslip here, and Kerala's professional tax "
                   f"goes by the whole half-year's pay, so {'they were' if missing > 1 else 'it was'} read at this month's pay. Check the amount if the pay was different.")
    if joined is not None and joined > half:
        out.append(f"{name}: joined during {label(half)}. Ask whether an earlier employer took Kerala's professional tax for it: a person who has paid one council for a "
                   f"half-year pays another no more than the difference.")
    return out


def joined_on(row: Mapping) -> Optional[date]:
    """The day somebody joined, or None where it is not recorded or cannot be read."""
    try:
        return date.fromisoformat(str(row.get("joining_date") or "")[:10])
    except ValueError:
        return None

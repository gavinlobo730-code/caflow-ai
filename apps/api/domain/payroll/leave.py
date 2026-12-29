"""Leave: what each kind gives, how many days a request takes, and what is left (POST-B-154).

THE TEXT, read from the stored copy (`docs/compliance/sources/labour-codes/osh-code-2020.txt`). Section 32(1) of the Occupational Safety, Health and Working
Conditions Code, 2020, in force from 21-11-2025: a worker who "has worked one hundred and eighty days or more in such calendar year" is entitled to "one-day leave for
every twenty days of his work"; lay-off, maternity leave and annual leave taken count toward the 180 "but he shall not earn leave for the period so counted"; "any
holidays falling between the leave availed" are left out of it; somebody who joins during the year needs to have worked "one-fourth of the total number of days in the
remainder of the calendar year"; leave not taken is carried to the next year up to thirty days, and leave asked for and refused "without any limit"; and leave due is
paid for on leaving. Its "worker" leaves out managers and a supervisor paid over Rs 18,000 a month, and its "establishment" has ten workers or more.

So the policy is the client's own, one row for each kind of leave, and the Code's rule is one way a kind can give days, offered with its text. A State's shops Act may
give more, and none of those is held: nothing here says that a policy is enough.

A calendar year, as the Code has it. Leave is counted in whole and half days. A request stays inside one calendar year.

UNKNOWN IS NOT NIL. What somebody brought into the first year kept here is "not recorded" until it is typed, and so is what they have left.

Pure: nothing here reads a database or a clock.
"""
from __future__ import annotations

import calendar
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import ROUND_FLOOR, ROUND_HALF_UP, Decimal
from typing import Any, Collection, Iterable, Mapping, Optional

from domain.day_text import day_text
from domain.payroll.attendance import COUNTS_AS, UNPAID, parse_month

HALF, NIL = Decimal("0.5"), Decimal("0")
#: How a kind gives days: nothing is counted; so many on 1 January; so many a month; one for so many days of work.
GIVES = ("none", "year", "month", "work")
THE_CODE = {"name": "Earned leave", "counts_as": "earned", "gives": "work", "days": None, "work_days": 20, "needs_days": 180, "carries": True, "carry_most": 30,
            "half_days": True, "holidays_inside_count": False, "counts_as_worked": True, "paid_on_leaving": True}
THE_CODES_WORDS = (
    "Section 32 of the Occupational Safety, Health and Working Conditions Code, 2020 gives a worker who has worked 180 days in a calendar year one day of leave for every "
    "20 days worked. Up to 30 days not taken are carried to the next year, holidays inside a leave are not counted, and leave due is paid for on leaving. It covers places "
    "with ten or more workers, and not managers or a supervisor paid over ₹18,000 a month. Your State's shops and establishments law may give more: check it.")
MOST_DAYS = Decimal("366")


class LeaveError(ValueError):
    """Something about a leave that cannot be, in words a person can act on."""


@dataclass(frozen=True)
class Kind:
    """One kind of leave of one client."""
    id: str
    name: str
    counts_as: str
    gives: str
    days: Decimal
    work_days: int
    needs_days: int
    carries: bool
    carry_most: Optional[Decimal]
    half_days: bool
    holidays_inside_count: bool
    counts_as_worked: bool
    paid_on_leaving: bool
    from_year: int

    @property
    def is_counted(self) -> bool:
        return self.gives != "none"


def kind_of(row: Mapping[str, Any]) -> Kind:
    most = row.get("carry_most")
    return Kind(id=str(row.get("id") or ""), name=str(row["name"]), counts_as=str(row["counts_as"]), gives=str(row["gives"]), days=Decimal(str(row.get("days") or 0)),
                work_days=int(row.get("work_days") or 0), needs_days=int(row.get("needs_days") or 0), carries=bool(row.get("carries")),
                carry_most=None if most is None else Decimal(str(most)), half_days=bool(row.get("half_days", True)),
                holidays_inside_count=bool(row.get("holidays_inside_count")), counts_as_worked=bool(row.get("counts_as_worked")),
                paid_on_leaving=bool(row.get("paid_on_leaving")), from_year=int(row.get("from_year") or 0))


def in_halves(raw: Any, what: str, most: Decimal = MOST_DAYS) -> Decimal:
    """A number of days somebody typed: whole or a half."""
    try:
        days = Decimal(str(raw))
    except ArithmeticError as cause:
        raise LeaveError(f"{what} is not a number of days.") from cause
    if not days.is_finite() or days % HALF or not NIL <= days <= most:
        raise LeaveError(f"{what} is a number of whole or half days, from nil to {most:f}.")
    return days


def words(days: Decimal) -> str:
    """"3 days", "1 day", "2.5 days"."""
    plain = f"{days.normalize():f}"
    return f"{plain} day" if days == 1 else f"{plain} days"


# ── the policy ───────────────────────────────────────────────────────────────

def problems_of_kind(row: Mapping[str, Any], *, taken_names: Collection[str]) -> list[str]:
    """What stops this kind of leave from being saved. Empty means nothing does."""
    name, gives, counts_as = str(row.get("name") or ""), row.get("gives"), row.get("counts_as")
    out: list[str] = []
    if not 2 <= len(name) <= 60:
        out.append("Give the leave a name of 2 to 60 letters.")
    if name.casefold() in {t.casefold() for t in taken_names}:
        out.append(f"This client already has a leave called {name}.")
    if counts_as not in COUNTS_AS:
        out.append("Say how it counts on the attendance sheet.")
    if gives not in GIVES:
        out.append("Say how the days are given.")
    if counts_as == UNPAID and gives != "none":
        out.append("Leave without pay has no balance to give: choose that no balance is kept.")
    days = row.get("days")
    if gives in ("year", "month") and (days is None or not NIL < Decimal(str(days)) <= (MOST_DAYS if gives == "year" else Decimal(31))):
        out.append("Type how many days it gives." if gives == "year" else "Type how many days a month gives, up to 31.")
    if gives == "work" and not 1 <= int(row.get("work_days") or 0) <= 366:
        out.append("Type how many days of work give one day of leave.")
    if gives == "work" and not 0 <= int(row.get("needs_days") or 0) <= 366:
        out.append("The days somebody must have worked first are at most 366.")
    most = row.get("carry_most")
    if row.get("carries") and most is not None and (Decimal(str(most)) % HALF or not NIL < Decimal(str(most)) <= MOST_DAYS):
        out.append("The most that is carried forward is a number of whole or half days, up to 366. Leave it empty where there is no limit.")
    return out


def short_of_the_code(kind: Kind) -> list[str]:
    """Where a kind counted by days of work gives a worker less than section 32 does. Said and never refused: the Code does not cover everybody."""
    if kind.gives != "work":
        return []
    out = []
    if kind.work_days > int(THE_CODE["work_days"] or 0):
        out.append(f"one day of leave for every {kind.work_days} days worked, where section 32 gives one for every 20")
    if kind.needs_days > int(THE_CODE["needs_days"] or 0):
        out.append(f"{kind.needs_days} days of work first, where section 32 asks for 180")
    if not kind.carries or (kind.carry_most is not None and kind.carry_most < 30):
        out.append(f"{words(kind.carry_most) if kind.carries and kind.carry_most is not None else 'nothing'} carried forward, where section 32 carries up to 30 days")
    if kind.holidays_inside_count:
        out.append("holidays inside a leave counted as leave, where section 32 leaves them out")
    if not kind.paid_on_leaving:
        out.append("nothing paid for it on leaving, where section 32 pays it")
    return out


# ── a request ────────────────────────────────────────────────────────────────

def days_of(first: date, last: date, *, from_midday: bool, until_midday: bool, weekly_off: Collection[int], holidays: Collection[date],
            holidays_inside_count: bool) -> list[tuple[date, Decimal]]:
    """Each day a request takes, with 1 or 0.5. A weekly off or a holiday at either end is never leave; one inside is, only where the client's rule counts it."""
    if last < first:
        raise LeaveError("The last day is before the first.")
    if first.year != last.year:
        raise LeaveError(f"Ask for {first.year} and {last.year} apart: each calendar year's leave is kept by itself.")
    if first == last and from_midday and until_midday:
        raise LeaveError("One day is either its first half or its second half.")
    every = [first + timedelta(days=n) for n in range((last - first).days + 1)]
    worked = [d for d in every if d.weekday() not in weekly_off and d not in holidays]
    if not worked:
        raise LeaveError("Every one of these days is already a weekly off or a holiday.")
    taken = [d for d in every if worked[0] <= d <= worked[-1]] if holidays_inside_count else worked
    halves = ({first} if from_midday else set()) | ({last} if until_midday else set())
    return [(d, HALF if d in halves else Decimal(1)) for d in taken]


def total(days: Iterable[tuple[date, Decimal]]) -> Decimal:
    return sum((n for _d, n in days), NIL)


def paid_and_unpaid(days: Iterable[tuple[date, Decimal]], unpaid: Decimal) -> list[tuple[date, Decimal, Decimal]]:
    """Each day as (day, paid, unpaid). The days without pay are the last ones."""
    out, left = [], unpaid
    for d, n in reversed(list(days)):
        short = min(n, left)
        left -= short
        out.append((d, n - short, short))
    return list(reversed(out))


def slots(first: date, last: date, *, from_midday: bool, until_midday: bool) -> tuple[int, int]:
    """A request as its first and last half-day, for asking whether two overlap. The database asks the same (migration 981)."""
    return 2 * first.toordinal() + int(from_midday), 2 * last.toordinal() + int(not until_midday)


# ── what a year gives ────────────────────────────────────────────────────────

@dataclass(frozen=True)
class Given:
    """What a year has given somebody so far, what of it they may take now, and why the two differ."""
    days: Decimal
    usable: Decimal
    why: Optional[str] = None


def _nearest_half(days: Decimal) -> Decimal:
    return (days * 2).quantize(Decimal(1), ROUND_HALF_UP) / 2


def _months_served(year: int, as_on: date, joined: Optional[date], left: Optional[date]) -> int:
    first = joined.month if joined and joined.year == year else 1
    last = min(as_on, left) if left else as_on
    return max(0, last.month - first + 1) if last.year == year else 0


def given(kind: Kind, year: int, *, as_on: date, joined: Optional[date] = None, left: Optional[date] = None, worked: Decimal = NIL, counted: Decimal = NIL) -> Given:
    """`worked`: the days at work the attendance sheets of the year hold. `counted`: leave taken that counts toward the days needed and earns nothing."""
    if (joined and joined.year > year) or (left and left.year < year) or as_on.year < year:
        return Given(NIL, NIL)
    joined_now = joined if joined and joined.year == year else None
    if kind.gives == "year":
        months = 13 - joined_now.month if joined_now else 12
        days = _nearest_half(kind.days * months / 12)
        return Given(days, days)
    if kind.gives == "month":
        days = _nearest_half(kind.days * _months_served(year, as_on, joined, left))
        return Given(days, days)
    if kind.gives != "work" or not kind.work_days:
        return Given(NIL, NIL)
    days = (worked / kind.work_days).quantize(Decimal(1), ROUND_FLOOR)
    needs = Decimal(kind.needs_days)
    if joined_now and joined_now > date(year, 1, 1):
        needs = min(needs, Decimal((date(year, 12, 31) - joined_now).days + 1) / 4)
    if worked + counted >= needs:
        return Given(days, days)
    return Given(days, NIL, f"{words(worked + counted)} worked so far this year, and leave can be taken after {needs.normalize():f}")


@dataclass(frozen=True)
class Balance:
    """One person's year of one kind. `opening` and `left` are None where what was brought in has not been recorded."""
    year: int
    opening: Optional[Decimal]
    given: Given
    taken: Decimal
    left: Optional[Decimal]

    def carried(self, kind: Kind, refused: Decimal) -> Optional[Decimal]:
        """What goes into the next year: what is left, up to the limit, and beyond it only leave that was asked for and refused (section 32(1)(vii)(b))."""
        if not kind.carries:
            return NIL
        if self.left is None or kind.carry_most is None or self.left <= kind.carry_most:
            return self.left
        return kind.carry_most + min(refused, self.left - kind.carry_most)


def balance(kind: Kind, year: int, *, as_on: date, joined: Optional[date], left: Optional[date], openings: Mapping[int, Decimal], taken: Mapping[int, Decimal],
            refused: Mapping[int, Decimal], worked: Mapping[int, Decimal], counted: Mapping[int, Decimal]) -> Optional[Balance]:
    """The year's balance, walked from the first year kept here (or the year they joined). None for a year before that. A figure recorded for a year outranks the
    one carried into it. The maps are by calendar year."""
    first = max(kind.from_year, joined.year if joined else 0)
    if year < first:
        return None
    new_here = joined is not None and joined.year >= kind.from_year
    carried: Optional[Decimal] = NIL if new_here or not kind.carries else None
    out: Optional[Balance] = None
    for y in range(first, year + 1):
        opening = openings.get(y, carried)
        gave = given(kind, y, as_on=min(as_on, date(y, 12, 31)), joined=joined, left=left, worked=worked.get(y, NIL), counted=counted.get(y, NIL))
        out = Balance(y, opening, gave, taken.get(y, NIL), None if opening is None else opening + gave.usable - taken.get(y, NIL))
        carried = out.carried(kind, refused.get(y, NIL))
    return out


def unpaid_needed(kind: Kind, asked: Decimal, left: Optional[Decimal]) -> Decimal:
    """How much of what is asked for the balance does not cover. Nothing for a kind with no balance, or one that is not known."""
    if kind.counts_as == UNPAID:
        return asked
    if not kind.is_counted or left is None:
        return NIL
    return max(NIL, asked - max(NIL, left))


def not_covered(name: str, kind: Kind, asked: Decimal, left: Decimal, short: Decimal) -> str:
    return (f"{name} has {words(max(NIL, left))} of {kind.name} left and this takes {words(asked)}. Approve it with {words(short)} without pay, or refuse it.")


# ── the month's attendance sheet ─────────────────────────────────────────────

@dataclass(frozen=True)
class SheetLine:
    """One person's month as their approved leave and the client's calendar give it, or the reason it has to be typed by hand."""
    employee_id: str
    days: Optional[dict[str, float]]
    why: Optional[str] = None


def working_days(month: str, *, weekly_off: Collection[int], holidays: Collection[date], fixed: Optional[int]) -> int:
    """The working days of a month: the client's own fixed number, or the days that are neither a weekly off nor a holiday."""
    if fixed:
        return fixed
    year, number = parse_month(month)
    every = (date(year, number, d) for d in range(1, calendar.monthrange(year, number)[1] + 1))
    return sum(1 for d in every if d.weekday() not in weekly_off and d not in holidays)


def sheet_line(employee_id: str, month: str, *, working: int, joined: Optional[date], leave: Mapping[str, Decimal]) -> SheetLine:
    """`leave`: days of the month by how they count (`COUNTS_AS`). Loss of pay is in whole days: the PF and ESI returns take no half."""
    if joined and joined.isoformat()[:7] == month and joined.day > 1:
        return SheetLine(employee_id, None, f"joined on {day_text(joined)}: type this month by hand")
    if joined and joined.isoformat()[:7] > month:
        return SheetLine(employee_id, None, f"joined on {day_text(joined)}, after this month")
    unpaid = leave.get(UNPAID, NIL)
    if unpaid % 1:
        return SheetLine(employee_id, None, f"{words(unpaid)} without pay: the sheet takes loss of pay in whole days, because the PF and ESI returns do. Type this month by hand")
    present = working - sum(leave.values(), NIL)
    if present < 0:
        return SheetLine(employee_id, None, f"more leave than the month's {working} working days. Type this month by hand")
    paid = {f"{k}_leaves": float(leave.get(k, NIL)) for k in COUNTS_AS if k != UNPAID}
    return SheetLine(employee_id, {"working_days": float(working), "days_present": float(present), **paid, "lop_days": float(unpaid)})


def differs_from_the_sheet(entered: Mapping[str, Any], leave: Mapping[str, Decimal]) -> Optional[str]:
    """Where a sheet somebody has saved holds other leave than was approved, in words."""
    out = []
    for k in COUNTS_AS:
        on_sheet = Decimal(str(entered.get("lop_days" if k == UNPAID else f"{k}_leaves") or 0))
        approved = leave.get(k, NIL)
        if on_sheet != approved and not (k == UNPAID and on_sheet > approved):     # more loss of pay than unpaid leave is an ordinary absence
            out.append(f"{COUNTS_AS[k]}: {words(approved)} approved, {words(on_sheet)} on the sheet")
    return "; ".join(out) or None


def for_the_screen() -> dict[str, Any]:
    """The words and the choices a screen shows: none of them is written there."""
    return {
        "counts_as": [{"key": k, "label": v} for k, v in COUNTS_AS.items()],
        "gives": [{"key": "year", "label": "So many days on 1 January"}, {"key": "month", "label": "So many days every month"},
                  {"key": "work", "label": "One day for so many days worked"}, {"key": "none", "label": "No balance is kept"}],
        "how": {"year": "Somebody who joins during the year gets the part for the months left, to the nearest half day.",
                "month": "Given on the first of each month, from the month they join.",
                "work": "Days worked are the days present on the attendance sheets of the calendar year.",
                "none": "Every request is decided by itself."},
        "the_code": THE_CODE, "the_codes_words": THE_CODES_WORDS,
        "weekdays": list(calendar.day_name),
    }

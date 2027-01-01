"""How much of a company is held, and from when: a holding built up, or sold down, in more than one step (POST-A-982).

AS 21, paragraph 15: where two or more investments are made over a period of time, the company's equity at the date of each is taken step by step. The same
standard lets the date of the latest one stand for them all where small investments came first; a client that does that records one holding and no steps.
AS 23, paragraph 10 takes the ideas of AS 21 for an associate.

WHAT A STEP DECIDES
    * Shares bought bring in their part of the company's equity on the day they were bought, so what the company earned before that day is paid for and is
      never the group's. What it earned after is.
    * Shares sold take out the same part of every step before them. The client's own books show the sale at what it got less what those shares cost; the
      group has already counted its share of what the company earned on them, so that much comes off the year's profit. It is the difference AS 21, paragraph
      22 asks for, taken on the part that was sold: the standard words it for a company that was sold and has no words for a sale that leaves control.
    * The year's profit is divided by the holding of each part of the year.

Everything here is in rupees. Amounts are whole paise; a part of an amount is to the nearest paisa.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from decimal import ROUND_HALF_UP, Decimal
from fractions import Fraction
from typing import Iterable

WHOLE = 10_000                                         # a holding of the whole, in hundredths of a per cent.


@dataclass(frozen=True)
class Change:
    """Shares bought (`bps` above nil) or sold (below), and the company on that day."""
    day: str
    bps: int
    #: What belonged to its ordinary owners on that day: capital and reserves, less what its preference shareholders are owed.
    equity_paise: int = 0
    #: Of the year's profit, what had been earned before that day.
    profit_before_paise: int = 0


@dataclass(frozen=True)
class Held:
    bps: int                                           # at the end of the year, or on the day control ended
    share_at_purchase_paise: int                       # the part of the equity on the day of each purchase still held
    periods: tuple[tuple[int, int], ...]               # (the profit of a part of the year, after the preference dividend; what was held in it)
    sold_share_paise: int = 0                          # what the group had counted on the shares sold in the year


def part(amount: int, bps: int) -> int:
    """A holding's part of an amount, to the nearest paisa."""
    return int((Decimal(amount) * bps / WHOLE).quantize(Decimal(1), rounding=ROUND_HALF_UP))


def _whole(amount: Fraction) -> int:
    return int((Decimal(amount.numerator) / Decimal(amount.denominator)).quantize(Decimal(1), rounding=ROUND_HALF_UP))


def bps_on(at_control: int, control_from: str, changes: Iterable[Change], day: str) -> int:
    """What is held at the end of a day. `at_control` is the whole holding on the day control began, the steps before that day in it."""
    return at_control + sum(c.bps for c in changes if control_from < c.day <= day)


def what_is_wrong(at_control: int, control_from: str, changes: Iterable[Change]) -> str:
    """Why the steps cannot be what happened, in words; empty where they can."""
    steps = sorted(changes, key=lambda c: c.day)
    if len({c.day for c in steps}) != len(steps):
        return "Two changes in what is held are on the same day. Put them together as one."
    before = [c for c in steps if c.day < control_from]
    if any(c.day == control_from for c in steps):
        return "What was held on the day control began is the holding itself, and is not a change in it."
    if any(c.bps <= 0 for c in before):
        return "Before control began, record only the shares bought and still held that day."
    if sum(c.bps for c in before) >= at_control:
        return "The shares bought before control began come to the whole holding or more, which leaves none for the day it began."
    now = at_control
    for c in steps:
        if c.day < control_from:
            continue
        now += c.bps
        if now > WHOLE:
            return "The shares bought come to more than the whole."
        if now <= 0:
            return "The shares sold come to the whole holding. Record the day it ended instead."
    return ""


def _preference_parts(whole: int, days: list[date]) -> list[int]:
    """The preference dividend of each part of the year, by its days: it runs from day to day, declared or not (AS 21, paragraph 27)."""
    length = (days[-1] - days[0]).days
    if length <= 0 or len(days) == 2:
        return [whole] + [0] * (len(days) - 2)
    upto = [_whole(Fraction(whole * (d - days[0]).days, length)) for d in days]
    return [b - a for a, b in zip(upto, upto[1:], strict=False)]


def held(*, at_control_bps: int, ordinary_at_control: int, control_from: str, changes: Iterable[Change], first: str, last: str, profit: int,
         preference_dividend: int = 0) -> Held:
    """What is held of a company for the part of a year from `first` to `last` that it was in the group, `profit` being what it earned in it."""
    steps = sorted((c for c in changes if c.day <= last), key=lambda c: c.day)
    before = [c for c in steps if c.day < control_from]
    base = at_control_bps - sum(c.bps for c in before)
    share = sum((Fraction(c.equity_paise * c.bps, WHOLE) for c in before), Fraction(ordinary_at_control * base, WHOLE))
    now, sold = at_control_bps, Fraction(0)
    inside: list[tuple[Change, int]] = []              # (a change in the year, what was held until it)
    for c in (c for c in steps if c.day > control_from):
        if c.day >= first:
            inside.append((c, now))
        if c.bps > 0:
            share += Fraction(c.equity_paise * c.bps, WHOLE)
        else:
            gone = Fraction(-c.bps, now)
            if c.day >= first:
                sold += gone * (Fraction(c.equity_paise * now, WHOLE) - share)
            share -= gone * share
        now += c.bps
    days = [date.fromisoformat(first), *(date.fromisoformat(c.day) for c, _ in inside), date.fromisoformat(last)]
    dividends = _preference_parts(preference_dividend, days)
    earned = [*(c.profit_before_paise for c, _ in inside), profit]
    rates = [*(was for _, was in inside), now]
    periods = tuple((upto - since - dividend, bps) for upto, since, dividend, bps in zip(earned, [0, *earned[:-1]], dividends, rates, strict=True))
    return Held(now, _whole(share), periods, _whole(sold))


__all__ = ["Change", "Held", "WHOLE", "bps_on", "held", "part", "what_is_wrong"]

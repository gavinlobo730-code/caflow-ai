"""A life, a residual or a method revised part way through an asset's life (AS 10 paragraphs 52, 53 and 63 with AS 5 paragraph 24).

AS 10 para 52: "The depreciable amount of an asset should be allocated on a systematic basis over its useful life." Paras 53 and 63 make a change in
the residual, the life or the method a change of estimate under AS 5, whose para 24 says a change in the useful life "affects the depreciation in the
current period and in each period during the remaining useful life of the asset". So what is left to depreciate on the day of the change is spread over
the life that is LEFT, and the asset is written off by the day its revised life ends. The months already charged stay as they were charged.

The register keeps two facts for that: the first month the revised estimate charges (`estimate_from`) and what had accumulated when it began
(`estimate_accumulated_paise`). With neither, the asset is still on the estimate it was bought with, and nothing here applies.

STRAIGHT LINE is worked to the month: up to the end of the n-th month after the change, n / (months left) of what was left has been charged, floored,
and all of it once the life ends. REDUCING BALANCE keeps the CA's own rate, taken on what the asset stood at; this module only says which rate brings it to
the residual by the end of the life, and where that rate leaves it.

An asset is charged from the day it was bought and the month of purchase pro rata by its days (Schedule II Part C Note 2), so the months of a life that
have gone include that fraction of a month, and the arithmetic is exact (Fraction), never a float.
"""
from __future__ import annotations

import calendar
import math
from datetime import date, timedelta
from decimal import Decimal, ROUND_HALF_UP
from fractions import Fraction
from typing import Optional

from domain.fixed_assets.schedule_ii import SCHEDULE_II_RESIDUAL_FRACTION


def revised_from(asset: dict) -> Optional[str]:
    """The first 'YYYY-MM' month the revised estimate charges, or None where the asset is on the estimate it was bought with."""
    if not asset.get("estimate_from") or asset.get("estimate_accumulated_paise") is None:
        return None
    return str(asset["estimate_from"])[:7]


def _index(period: str) -> int:
    return int(period[:4]) * 12 + int(period[5:7])


def months_gone(purchase_date: str, period: str) -> Fraction:
    """How much of the life is behind an asset on the first day of `period`: the whole months since, and the part of its first month it was held."""
    bought = str(purchase_date)[:10]
    between = _index(period) - _index(bought[:7])
    if between <= 0:
        return Fraction(0)
    days = calendar.monthrange(int(bought[:4]), int(bought[5:7]))[1]
    return between - 1 + Fraction(days - int(bought[8:10]) + 1, days)


def months_left(purchase_date: str, life_years: int, period: str) -> Fraction:
    """The months of a life of `life_years` from the purchase still to run on the first day of `period`; nil or less where it is over."""
    return life_years * 12 - months_gone(purchase_date, period)


def life_ends_on(purchase_date: str, life_years: int) -> date:
    """The last day of a life of `life_years` that began on the day of purchase."""
    bought = date.fromisoformat(str(purchase_date)[:10])
    try:
        return bought.replace(year=bought.year + life_years) - timedelta(days=1)
    except ValueError:                                                   # bought on 29 February
        return date(bought.year + life_years, 2, 28)


def straight_line_charged_by(asset: dict, life_years: int, floor_paise: int, period: str) -> int:
    """What the revised estimate has charged by the END of `period` ('YYYY-MM'): that share of what was left when it began, and all of it once the life is over."""
    start = revised_from(asset)
    if start is None or period < start:
        return 0
    left = int(asset["purchase_cost_paise"]) - int(asset["estimate_accumulated_paise"]) - floor_paise
    if left <= 0:
        return 0
    life = months_left(asset["purchase_date"], life_years, start)
    done = _index(period) - _index(start) + 1
    return left if life <= done else math.floor(Fraction(left * done) / life)


def _years_of(start: str, months: Fraction) -> list[Fraction]:
    """The months of a stretch that begins on the first of `start`, split into financial years: the rest of the first, whole years, and what is left over."""
    first = min(months, Fraction(12 - (int(start[5:7]) - 4) % 12))
    out, left = [first], months - first
    while left > 0:
        out.append(min(left, Fraction(12)))
        left -= out[-1]
    return out


def reducing_balance_ends_at(asset: dict, life_years: int, rate: Decimal) -> int:
    """Where the revised rate leaves the asset at the end of its life, by the charge the postings run: each financial year's on what it opened at, or on what
    the asset stood at when the estimate was revised."""
    start = str(revised_from(asset))
    stands = int(asset["purchase_cost_paise"]) - int(asset["estimate_accumulated_paise"])
    left = months_left(asset["purchase_date"], life_years, start)
    if left <= 0 or stands <= 0:
        return max(0, stands)
    for months in _years_of(start, left):
        year = math.floor(Decimal(stands) * rate / Decimal(100))
        stands -= math.floor(year * months / 12)
        if stands <= 0:
            return 0
    return stands


def residual_paise(cost_paise: int, salvage_paise: int) -> int:
    """What a derived rate leaves: five per cent. of the cost (Schedule II Part A para 3(i)), or the salvage recorded where that is more."""
    return max(int(salvage_paise), math.floor(Decimal(cost_paise) * SCHEDULE_II_RESIDUAL_FRACTION))


def reducing_balance_rate(cost_paise: int, stands_at_paise: int, salvage_paise: int, left: Fraction) -> Optional[Decimal]:
    """The yearly rate that takes what an asset stands at to its residual over the months left, to the two decimals the register holds:
    1 - (residual / stands at) ^ (12 / months left), the derivation `schedule_ii.wdv_rate_for_life` uses for a whole life. None where nothing is left to charge."""
    residual = residual_paise(cost_paise, salvage_paise)
    if left <= 0 or stands_at_paise <= residual:
        return None
    if residual <= 0:
        return Decimal("100.00")
    years = Decimal(left.numerator) / Decimal(left.denominator) / 12
    ratio = (Decimal(residual) / Decimal(stands_at_paise)) ** (1 / years)
    return ((1 - ratio) * 100).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)

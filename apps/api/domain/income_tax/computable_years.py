"""Which financial years the income-tax computation is offered for (POST-A-721).

A computation reads FOUR rate registries: the slabs, rebate, surcharge and capital-gains rates (`statutory_rates`), the firm and
company rates (`entity_rates`), the presumptive limits (`presumptive`) and the minimum-tax rates (`minimum_tax`). Each answers
with its latest year's figures for a year it does not hold, so a year held by one and not by another would compute partly at its
own rates and partly at another year's. A year is therefore offered only when ALL FOUR hold it.

The picker used to read the slab registry's keys alone. That was the same list only because the four registries had always been
extended together.
"""
from __future__ import annotations

from typing import Optional

from domain.income_tax import entity_rates, minimum_tax, presumptive, statutory_rates


def computable_years() -> list[str]:
    """The years every registry holds, newest first."""
    held = (set(statutory_rates.RATES_BY_FY) & set(entity_rates.RATES_BY_FY)
            & set(presumptive.LIMITS_BY_FY) & set(minimum_tax.RATES_BY_FY))
    return sorted(held, reverse=True)


def is_verified(fy: str) -> bool:
    """Whether every registry's entry for the year was read against its Finance Act."""
    return bool(statutory_rates.RATES_BY_FY[fy].verified and entity_rates.RATES_BY_FY[fy].verified
                and presumptive.LIMITS_BY_FY[fy].verified and minimum_tax.RATES_BY_FY[fy].verified)


def default_regime(fy: str) -> str:
    """The regime of a person who chose nothing: "new" from FY 2023-24, "old" in the years whose new regime was an option."""
    return "new" if statutory_rates.new_regime_is_the_default(fy) else "old"


def capital_gains_split_on(fy: str) -> Optional[str]:
    """The ISO day inside the year on which its capital-gains rates changed, or None (only FY 2024-25 has one: 2024-07-23)."""
    split = statutory_rates.RATES_BY_FY[fy].capital_gains_before_split
    return split.transfers_before.isoformat() if split else None

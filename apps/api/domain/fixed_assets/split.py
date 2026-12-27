"""One recorded asset split into the whole and a significant part of it (Schedule II Part C Note 4(a); AS 10 paragraphs 45, 46 and 48; POST-B-214).

Note 4(a): the useful life in Part C "is for whole of the asset and where cost of a part of the asset is significant to total cost of the asset and useful life
of that part is different from the useful life of the remaining asset, useful life of that significant part shall be determined separately". AS 10 para 46 has
the enterprise allocate the amount initially recognised to the significant parts and depreciate each separately, and para 48 the remainder too. Which part is
significant, what it cost and how long it lasts are the CA's judgement; this module only shares the register's figures.

THE SHARE IS BY COST. Until the split every rupee of the asset was charged at one rate, so what has accumulated on the part is the part's share of what has
accumulated on the whole. Each share is floored and what is left stays on the whole asset, so the two always add up to what there was. No journal moves: both
rows sit in the same ledgers, as they did as one.

THE PART'S OWN LIFE runs from the day the asset was bought, and what is left of its cost is spread over what is left of that life (`domain/fixed_assets/estimate`).
A part of an asset not yet depreciated has nothing behind it and is charged from its purchase on its own life.
"""
from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from fractions import Fraction
from typing import Optional

from domain.fixed_assets import estimate

#: The figures of the register that are shared in proportion to cost. A figure the whole does not hold (None) is not held by the part either.
SHARED: tuple[str, ...] = (
    "accumulated_depreciation_paise", "salvage_value_paise", "igst_paise", "cgst_paise", "sgst_paise", "depreciation_fy_start_accum_paise",
    "opening_year_accumulated_paise", "estimate_accumulated_paise")


@dataclass(frozen=True)
class Shares:
    """What each row holds after the split, in the register's own column names."""
    whole: dict
    part: dict


def why_not(whole: dict, part_cost_paise: int) -> Optional[str]:
    """Why this asset cannot be split so, in a sentence, or None."""
    code = whole.get("asset_code") or "This asset"
    if whole.get("is_disposed"):
        return f"{code} has been disposed of, so it cannot be split into parts."
    if whole.get("component_of"):
        return f"{code} is itself a component. Split the whole asset it is a part of."
    if (whole.get("asset_category") or "") == "Land":
        return "Land is not depreciated, so there is nothing a part of it would be depreciated separately for."
    if whole.get("depreciation_reversal_month"):
        return f"A month of {code}'s depreciation is being reversed. Finish that first."
    if part_cost_paise <= 0:
        return "Give what the part cost, more than nil."
    if part_cost_paise >= int(whole.get("purchase_cost_paise") or 0):
        return "The part cannot cost as much as the whole asset: what is left is the asset without it."
    return None


def shares(whole: dict, part_cost_paise: int) -> Shares:
    cost = int(whole["purchase_cost_paise"])
    part: dict[str, Optional[int]] = {"purchase_cost_paise": part_cost_paise}
    rest: dict[str, Optional[int]] = {"purchase_cost_paise": cost - part_cost_paise}
    for column in SHARED:
        held = whole.get(column)
        share = None if held is None else int(held) * part_cost_paise // cost
        part[column], rest[column] = share, None if held is None or share is None else int(held) - share
    for row in (part, rest):
        row["current_wdv_paise"] = int(row["purchase_cost_paise"] or 0) - int(row["accumulated_depreciation_paise"] or 0)
    return Shares(whole=rest, part=part)


@dataclass(frozen=True)
class PartAsked:
    """What the CA says of the part: the judgement this product does not make."""
    name: str
    cost_paise: int
    life_years: int
    wdv_rate_percent: Optional[Decimal] = None          # None: the rate that takes it to its residual by the end of its own life
    asset_code: Optional[str] = None
    notes: Optional[str] = None


@dataclass(frozen=True)
class Plan:
    whole: dict                                         # the columns the whole asset takes
    part: dict                                          # the columns the part does not share with it
    rate_worked_out: bool                               # the part's reducing-balance rate is this module's and not the CA's


def next_month(whole: dict) -> Optional[str]:
    """The first 'YYYY-MM' month charged after the split, or None where nothing has been charged and the life runs from the purchase."""
    through = str(whole.get("depreciation_posted_through") or "")[:7]
    if not through:
        return None
    year, month = int(through[:4]), int(through[5:7]) + 1
    return f"{year + 1}-01" if month > 12 else f"{year}-{month:02d}"


def _rate(whole: dict, asked: PartAsked, part: dict, month: Optional[str]) -> tuple[Optional[Decimal], bool]:
    if (whole.get("depreciation_method") or "WDV") != "WDV":
        return None, False
    if asked.wdv_rate_percent is not None:
        return asked.wdv_rate_percent, False
    left = estimate.months_left(whole["purchase_date"], asked.life_years, month) if month else Fraction(asked.life_years * 12)
    worked = estimate.reducing_balance_rate(asked.cost_paise, part["current_wdv_paise"], int(part["salvage_value_paise"] or 0), left)
    own = whole.get("wdv_rate_percent")
    return (worked, True) if worked is not None else (None if own is None else Decimal(str(own)), False)


def plan(whole: dict, asked: PartAsked, *, year_of_through: Optional[str], at: str, by: Optional[str]) -> Plan:
    """The two rows. `year_of_through` is the financial year of the last month charged ('2026-27'); `at` and `by` say when and by whom it was split."""
    shared = shares(whole, asked.cost_paise)
    month, through = next_month(whole), str(whole.get("depreciation_posted_through") or "")[:10] or None
    part, rest = dict(shared.part), dict(shared.whole)
    # The part is given its share of an estimate revised before the split so that it can be put back, and is then on an estimate of its own.
    given = {"through": through, "at": at, "by": by, "salvage_value_paise": part["salvage_value_paise"],
             "estimate_from": str(whole["estimate_from"])[:10] if whole.get("estimate_from") else None,
             "estimate_accumulated_paise": part.pop("estimate_accumulated_paise")}
    same_year = bool(through and whole.get("depreciation_fy") == year_of_through)
    for row in (part, rest):
        row["split_through"] = through
        row["split_year_opening_paise"] = row["depreciation_fy_start_accum_paise"] if same_year else None
    accumulated = int(part["accumulated_depreciation_paise"] or 0)
    revised = bool(month and accumulated > 0)
    rate, worked = _rate(whole, asked, part, month)
    part.update({
        "asset_name": asked.name, "asset_code": asked.asset_code, "notes": asked.notes, "useful_life_years": asked.life_years,
        "wdv_rate_percent": None if rate is None else float(rate),
        "estimate_from": f"{month}-01" if revised else None, "estimate_accumulated_paise": accumulated if revised else None,
        "carved_out": given})
    return Plan(whole=rest, part=part, rate_worked_out=worked)

"""What an asset would have stood at had it not been impaired, or been left at cost (POST-B-222).

AS 28 paragraph 101 lets an impairment be undone only up to "the carrying amount that would have been determined (net of amortisation or depreciation) had no
impairment loss been recognised", and AS 10 paragraph 44 measures the surplus an asset's use realises by "the difference between depreciation based on the revalued
carrying amount of the asset and depreciation based on its original cost". Both ask for a register that was never kept, so it is worked: the row as it stood before
the entry, charged month by month by the rule every posting charges by, to the day.

A CHANGE OF ESTIMATE MADE SINCE IS FOLLOWED. A life, a residual, a rate or a method revised with an entry or after it is a fact about the asset and not about the
entry, so it applies to this register from the same month. The row holds only its latest change, so where the estimate was changed more than once after the last
entry this follows the last of them; the CA may give their own figure instead.
"""
from __future__ import annotations

from typing import Any, Mapping, Optional, Sequence

from domain.fixed_assets import charge, estimate, extra_shift, value

#: What a change of estimate changes.
ESTIMATE = ("useful_life_years", "salvage_value_paise", "wdv_rate_percent", "depreciation_method")
#: What an entry keeps of the row besides the columns it moves, so that the row can be carried on from it.
KEPT = ("depreciation_method", "depreciation_fy", "depreciation_posted_through")


def _month(day: Any) -> Optional[str]:
    return str(day)[:7] if day else None


def _estimates_since(asset: Mapping[str, Any], entries: Sequence[Mapping[str, Any]]) -> list[tuple[str, dict[str, Any]]]:
    """(the month, what the estimate is from then) for each change made with one of `entries` or after the last of them."""
    out: list[tuple[str, dict[str, Any]]] = []
    for entry in entries:
        before, after = entry["before"], entry["after"]
        month = _month(after.get("estimate_from"))
        changed = {k: after[k] for k in ESTIMATE if k in after and after.get(k) != before.get(k)}
        if month and changed:
            out.append((month, changed))
    latest, month = entries[-1]["after"], _month(asset.get("estimate_from"))
    if month and month != _month(latest.get("estimate_from")):
        out.append((month, {k: asset.get(k) for k in ESTIMATE}))
    return out


def stood_at(asset: Mapping[str, Any], entries: Sequence[Mapping[str, Any]], through: str,
             shift_days: Optional[Mapping[str, extra_shift.ShiftDays]] = None) -> int:
    """What `asset` would stand at once `through` ('YYYY-MM') was charged, had the first of `entries` never been made. `entries` are the asset's own from that one on,
    oldest first, each with the row `before` and `after` it and the first month it charged (`charges_from`). Raises ValueError where there is no basis for a charge."""
    first = entries[0]
    row = value.as_charged({**asset, **first["before"]})
    month = _month(first["charges_from"])
    if month is None:                                    # land and the like: nothing is charged on it, so it would stand where it stood
        return value.stands_at(row)
    for changed_from, changed in [*_estimates_since(asset, entries), (charge.next_month(through), {})]:
        if changed_from > month:
            row = charge.carried_through(row, month, min(charge.previous_month(changed_from), through), shift_days)
            month = changed_from
        if changed and changed_from <= through:
            row = {**row, **changed, "estimate_from": f"{changed_from}-01", "estimate_accumulated_paise": int(row.get("accumulated_depreciation_paise") or 0)}
    return value.stands_at(row)


def life_is_over(asset: Mapping[str, Any], month: str) -> bool:
    """Whether the life the asset is charged over has ended before `month`."""
    life = charge.straight_line_life(dict(asset)) if asset.get("depreciation_method", "WDV") == "SL" else asset.get("useful_life_years")
    return bool(life) and estimate.months_left(str(asset["purchase_date"]), int(life or 0), month) <= 0

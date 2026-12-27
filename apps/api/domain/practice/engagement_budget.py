"""How much of an engagement's budget is used, and whether it has reached the level it alerts at (POST-B-325).

An engagement may hold a budget of hours (`fee_engagements.budget_minutes`), of fee (`budget_fee_paise`) and the share of either at
which it is shown as nearing it (`budget_alert_percent`); each is NULL when there is none (migration 829). What is USED is worked
out here from the engagement's own time entries on every read, never stored, so it cannot go stale:

- hours used: the entries' minutes;
- fee used: each entry valued at its own rate by `domain.billing.time_rate.value_paise`, the one valuation the unbilled-work list
  and the time invoice use. An entry with no rate has no value; it is COUNTED and said, and the fee used is then a floor, because a
  figure worked out from nothing is not 0.

A share is in basis points (an integer: 9,000 is 90%), so no float reaches a comparison. The alert is reached when either share is
at or above the level. Nothing here reads a database or decides who may see it.
"""
from __future__ import annotations

from typing import Iterable, Optional

from domain.billing.time_rate import value_paise


def _share_bps(used: int, budget: Optional[int]) -> Optional[int]:
    if not budget or budget <= 0:
        return None
    return (max(used, 0) * 10_000) // budget


def _entry_minutes(raw) -> Optional[int]:
    """A time entry's minutes, or None where what is stored is not a whole number of minutes. An entry with no minutes recorded
    adds none; an entry whose minutes cannot be read is COUNTED by the caller and said, never read as 0."""
    if raw is None:
        return 0
    if isinstance(raw, bool):
        return None
    if isinstance(raw, int):
        return max(raw, 0)
    if isinstance(raw, float):
        return max(int(raw), 0) if raw.is_integer() else None
    text = str(raw).strip()
    return int(text) if text.isdigit() else None


def budget_problem(budget_minutes: Optional[int], budget_fee_paise: Optional[int], alert_percent: Optional[int]) -> Optional[str]:
    """Why a budget cannot be saved, in words, or None. Each part is optional; a part given must be positive, the alert 1 to 100,
    and an alert needs a budget to be a share of."""
    if budget_minutes is not None and budget_minutes <= 0:
        return "Budgeted hours must be more than nothing; clear the box for no hour budget."
    if budget_fee_paise is not None and budget_fee_paise <= 0:
        return "The budgeted fee must be more than nothing; clear the box for no fee budget."
    if alert_percent is not None and not 1 <= alert_percent <= 100:
        return "The alert level is a share of the budget from 1 to 100 per cent."
    if alert_percent is not None and budget_minutes is None and budget_fee_paise is None:
        return "An alert level needs an hour or a fee budget to be a share of."
    return None


#: How far a budget has gone, in order. A bell rings when the step rises and never when it is only still there.
WITHIN, REACHED, OVER = 0, 1, 2


def step(answer: dict) -> int:
    """How far a `burn` answer says the budget has gone."""
    return OVER if answer.get("over_budget") else (REACHED if answer.get("alert_reached") else WITHIN)


def risen(engagement: dict, entries: list[dict], before: Optional[dict], after: Optional[dict]) -> Optional[dict]:
    """The burn now, when THIS change to one entry carried the engagement past its alert level or past its budget; None when it did not. `entries` are the
    engagement's entries as they stand after the change. Nothing is stored: what the entries came to before is these, with the one that changed put back."""
    changed = str((after or before or {}).get("id"))
    earlier = [e for e in entries if str(e.get("id")) != changed]
    if before and str(before.get("engagement_id")) == str(engagement.get("id")):
        earlier.append(before)
    now = burn(engagement, entries)
    return now if step(now) > step(burn(engagement, earlier)) else None


def burn(engagement: dict, entries: Iterable[dict]) -> dict:
    """The engagement's budget, what of it is used, the share of each, and whether the alert level is reached, with the sentence a
    screen shows. `entries` are its time entries, each with `duration_minutes` and `billable_rate_paise`."""
    budget_minutes = engagement.get("budget_minutes")
    budget_fee = engagement.get("budget_fee_paise")
    alert = engagement.get("budget_alert_percent")
    used_minutes = used_fee = unpriced = unreadable = count = 0
    for e in entries:
        count += 1
        minutes = _entry_minutes(e.get("duration_minutes"))
        if minutes is None:
            unreadable += 1
        else:
            used_minutes += minutes
        v = value_paise(e.get("duration_minutes"), e.get("billable_rate_paise"))
        if v is None:
            unpriced += 1
        else:
            used_fee += v
    hours_bps = _share_bps(used_minutes, budget_minutes)
    fee_bps = _share_bps(used_fee, budget_fee)
    level_bps: Optional[int] = alert * 100 if alert else None
    reached = level_bps is not None and any(s is not None and s >= level_bps for s in (hours_bps, fee_bps))
    over = any(s is not None and s > 10_000 for s in (hours_bps, fee_bps))
    has_budget = budget_minutes is not None or budget_fee is not None
    if not has_budget:
        sentence = "No budget is set for this engagement."
    elif over:
        sentence = "Over budget."
    elif reached:
        sentence = f"At or past {alert}% of the budget."
    else:
        sentence = "Within budget."
    if unpriced and budget_fee is not None:
        sentence += (f" {unpriced} time {'entry has' if unpriced == 1 else 'entries have'} no rate, so the fee used is at least "
                     "this and may be more.")
    if unreadable and budget_minutes is not None:
        sentence += (f" {unreadable} time {'entry does' if unreadable == 1 else 'entries do'} not record a readable number of "
                     "minutes, so the hours used are at least this and may be more.")
    return {
        "budget_minutes": budget_minutes,
        "budget_fee_paise": budget_fee,
        "budget_alert_percent": alert,
        "entries": count,
        "used_minutes": used_minutes,
        "used_fee_paise": used_fee,
        "unpriced_entries": unpriced,
        "unreadable_minutes_entries": unreadable,
        "hours_used_bps": hours_bps,
        "fee_used_bps": fee_bps,
        "alert_reached": reached,
        "over_budget": over,
        "sentence": sentence,
    }

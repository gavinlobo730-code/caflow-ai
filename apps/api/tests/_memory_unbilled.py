"""What `public.unbilled_time_summary` (migration 451) answers, over rows in memory.

A model of the SQL for a test with no database: `tests/test_451_a_time_entry_is_priced_pg.py` runs both over the same rows. The product asks the
function and nothing here."""
from __future__ import annotations

from typing import Iterable, Mapping, Optional

from domain.billing import time_rate
from domain.billing.time_rate import entry_rate, value_paise


def entry_group(entry: Mapping) -> Optional[dict]:
    """One raw time entry as a single-entry GROUPED row, or None when it is not
    unbilled billable time at all (the rule `unbilled_time_summary` applies in
    its WHERE clause)."""
    if not entry.get("is_billable") or entry.get("billed_invoice_id"):
        return None
    minutes = int(entry.get("duration_minutes") or 0)
    if minutes <= 0:
        return None
    value = value_paise(minutes, entry_rate(entry))
    return {
        "client_id": entry.get("client_id"),
        "task_id": entry.get("task_id"),
        "priced": value is not None,
        "minutes": minutes,
        "value_paise": value or 0,
        "entries": 1,
    }


def group_unbilled_entries(entries: Iterable[Mapping]) -> list[dict]:
    """Raw entries -> the grouped rows the SQL function returns."""
    merged: dict[tuple, dict] = {}
    for entry in entries:
        g = entry_group(entry)
        if g is None:
            continue
        key = (g["client_id"], g["task_id"], g["priced"])
        slot = merged.setdefault(key, {**g, "minutes": 0, "value_paise": 0, "entries": 0})
        slot["minutes"] += g["minutes"]
        slot["value_paise"] += g["value_paise"]
        slot["entries"] += 1
    return list(merged.values())


def group_unbilled(entries: list[dict]) -> dict:
    """The unbilled-work answer over raw entries: the function's rows folded by the product's own `fold_unbilled`, with the hours that carry no rate listed."""
    answer = time_rate.fold_unbilled(group_unbilled_entries(entries))
    answer["no_rate"]["entries"] = [
        {k: e.get(k) for k in ("id", "user_id", "client_id", "task_id", "description", "started_at", "duration_minutes", "engagement_id")}
        for e in entries if (g := entry_group(e)) is not None and not g["priced"]][:time_rate.NO_RATE_LIST_LIMIT]
    return answer

"""When a recurring task falls due (POST-B-334). Pure, no database.

The day arithmetic is `domain/recurrence.py`, the one the recurring invoices and journals use: every occurrence is measured from the day the
series started on (`anchor_date`, migration 880), so a task on the 31st falls on the last day of a short month and on the 31st again after it.
Stepping from the last due date walked it back to the 28th after one February and left it there.

A LATE SERIES MAKES ONE TASK, NOT ONE A NIGHT. When runs were missed, or a paused task is resumed, the task that is made is the LATEST one that
has fallen due, and the next is the first after today. The older ones are not made: they would arrive one each night, each already late.
"""
from __future__ import annotations

from datetime import date, timedelta
from typing import Optional

from domain import recurrence

#: What `task_recurring_configs.frequency` may hold (the check of migration 880), and the word the shared engine uses for it. "daily" is this
#: table's own and the engine has no such cadence.
FREQUENCIES = ("daily", "weekly", "monthly", "quarterly", "annual")
_CADENCE = {"weekly": "weekly", "monthly": "monthly", "quarterly": "quarterly", "annual": "yearly"}


def _known(frequency: str) -> str:
    if frequency not in FREQUENCIES:
        raise ValueError(f"Unsupported frequency: {frequency}")
    return frequency


def next_after(frequency: str, anchor: date, after: date) -> date:
    """The first due date of the series strictly after `after`."""
    if _known(frequency) == "daily":
        return max(anchor, after + timedelta(days=1))
    return recurrence.next_occurrence(_CADENCE[frequency], anchor, after)


def on_or_after(frequency: str, anchor: date, day: date) -> date:
    """The first due date of the series on or after `day`: what a paused task goes back to when it is resumed."""
    if _known(frequency) == "daily":
        return max(anchor, day)
    return recurrence.occurrence_on_or_after(_CADENCE[frequency], anchor, day)


def due_by(frequency: str, anchor: date, stored_next: date, today: date) -> Optional[date]:
    """The due date of the task to make today, or None when nothing has fallen due. It is the stored next date, or the latest later date of the
    series that has also passed."""
    _known(frequency)
    if stored_next > today:
        return None
    latest = stored_next
    if frequency == "daily":
        return today
    while True:
        following = next_after(frequency, anchor, latest)
        if following > today:
            return latest
        latest = following

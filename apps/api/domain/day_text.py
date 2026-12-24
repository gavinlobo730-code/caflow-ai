"""A day inside a SENTENCE a person reads: `07 May 2025`, the way every screen writes one (`apps/web/lib/dates/format.formatDate`), and never `2025-05-07`, which is how a
day is stored (POST-A-797). The function every such sentence calls, as `domain/money_sentence` is for an amount.
"""
from __future__ import annotations

from datetime import date, datetime

from core.ist_clock import ist_date_of

__all__ = ["day_text"]


def day_text(value: "date | datetime | str | None") -> str:
    """`date(2025, 5, 7)` or `"2025-05-07"` -> `"07 May 2025"`. The year in four digits, so a mistyped 0026 does not read as another century.

    A stored MOMENT is the Indian day it fell on, never the first ten characters of its UTC stamp. What is not a day is written as it came, because the sentence is
    often the one telling the person so; and a day that is not there is said in words, never "None"."""
    if value is None or value == "":
        return "a day not recorded"
    if isinstance(value, date) and not isinstance(value, datetime):
        day = value
    else:
        try:
            read = date.fromisoformat(value) if isinstance(value, str) and len(value) == 10 else ist_date_of(value)
        except ValueError:
            # Ten characters that are no day of the calendar ("31-02-2026"): the line below writes them as they came, never another day.
            read = None
        if read is None:
            return str(value)
        day = read
    return f"{day.day:02d} {day:%b} {day.year:04d}"

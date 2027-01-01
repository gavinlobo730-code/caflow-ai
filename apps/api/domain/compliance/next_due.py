"""What a client has due next in one area, from the compliance calendar's own records (POST-A-688).

The client's GST tab showed the CURRENT month's period and its dates, written as "2027-01-11", where November's GSTR-1, due on
11 December, was the next one; the TDS tab showed four counts and nothing about November's deposit falling due on 7 December.
Both now ask this: for each kind of return or deposit in the area, the earliest obligation on the calendar that is not settled
(filed, completed or recorded as not required), with its period, its due date (the stored one, which a recorded extension has
already moved) and whether it is overdue by `compliance_overdue.is_overdue`, the one rule every reader uses.

An area with no obligation on the calendar is said as such, and so is one whose obligations are all settled: neither is shown
as "nothing due", because the first means the calendar has not been generated for the client's engagements.
"""
from __future__ import annotations

from datetime import date
from typing import Iterable

from domain.compliance_names import name_of
from domain.practice.compliance_overdue import is_overdue, is_settled, obligation_kind

#: The kinds the calendar's generator writes for each area, in the order a screen lists a tie.
AREAS: dict[str, tuple[str, ...]] = {
    "gst": ("GSTR1", "GSTR3B", "PMT06", "GSTR9", "GSTR9C",
            "CMP08", "GSTR4", "GSTR5", "GSTR6", "GSTR7", "GSTR8"),
    "tds": ("TDS_NON_SALARY_DEPOSIT", "TCS_DEPOSIT", "TDS_SALARY_DEPOSIT", "TDS24Q", "TDS26Q", "TDS27Q", "TDS27EQ", "TDS_CHALLAN_STATEMENT"),
}

#: How the area is named in a sentence.
AREA_WORDS = {"gst": "GST", "tds": "TDS"}


def next_due(records: Iterable[dict], area: str, today: date) -> dict:
    """`rows`: one per kind with something open, the earliest open obligation of it, nearest due date first. `state`: "open",
    "all_settled" (the calendar holds the area's obligations and every one is settled) or "none_on_the_calendar"."""
    if area not in AREAS:
        raise ValueError(f"not an area: {area!r}")
    kinds = AREAS[area]
    of_area = [r for r in records if obligation_kind(r) in kinds]
    earliest: dict[str, dict] = {}
    for r in of_area:
        if is_settled(r.get("status")) or not r.get("due_date"):
            continue
        kind = obligation_kind(r)
        due = str(r["due_date"])[:10]
        held = earliest.get(kind)
        if held is None or (due, str(r.get("period_start") or "")) < (str(held["due_date"])[:10], str(held.get("period_start") or "")):
            earliest[kind] = r
    rows = []
    for kind, r in earliest.items():
        due_on = date.fromisoformat(str(r["due_date"])[:10])
        rows.append({"id": r.get("id"), "obligation_type": kind, "name": name_of(kind), "period_label": r.get("period_label"),
                     "period_start": str(r.get("period_start") or "")[:10] or None, "due_date": due_on.isoformat(),
                     "days_left": (due_on - today).days, "overdue": is_overdue(r, today), "status": r.get("status")})
    rows.sort(key=lambda x: (x["due_date"], kinds.index(x["obligation_type"])))
    words = AREA_WORDS[area]
    if rows:
        state, sentence = "open", None
    elif of_area:
        state, sentence = "all_settled", f"Every {words} obligation on this client's calendar is filed or recorded as not required."
    else:
        state, sentence = "none_on_the_calendar", (
            f"No {words} obligation is on this client's calendar. The calendar is made from the client's engagements: add the "
            f"{words} engagement, or generate the calendar from Compliance.")
    return {"area": area, "state": state, "rows": rows, "sentence": sentence, "today": today.isoformat()}

"""A member's week of time, sent for approval and then kept as it is (POST-B-325).

A WEEK is Monday to Sunday, Indian days, and an entry belongs to the day it STARTED on (`domain/time_summary`). A member sends their own week in; while it waits,
and once it is approved, its time is kept: nothing is added to it, taken out of it or changed in it (migration 924's trigger holds the same in the
database). The member may take a waiting week back; an approver sends a week back with a reason, before or after approving it, and it is open again.

WHO DECIDES. Someone holding `time_entry:approve`, for a week of time on clients they can all reach. Nobody approves their own week except a Partner: in a
practice of one there is nobody else to ask, and the practice is theirs.

A firm that sends no week in is unchanged: a week nobody has sent has no row and is open.

This module reads no database and names no HTTP status.
"""
from __future__ import annotations

from datetime import date, timedelta
from typing import Any, Iterable, Mapping, Optional

from core.ist_clock import in_ist_window
from domain.billing.time_rate import entry_rate

OPEN, SUBMITTED, APPROVED, RETURNED = "open", "submitted", "approved", "returned"
#: The weeks whose time is kept as it is.
KEPT = frozenset({SUBMITTED, APPROVED})
#: Every status in the words a screen shows.
WORDS = {OPEN: "Not sent", SUBMITTED: "Waiting for approval", APPROVED: "Approved", RETURNED: "Sent back"}
NOTE_MAX = 500


def week_of(day: date) -> date:
    """The Monday of the week a day is in."""
    return day - timedelta(days=day.weekday())


def last_day(week_start: date) -> date:
    return week_start + timedelta(days=6)


def not_a_week(week_start: date) -> Optional[str]:
    return None if week_start.weekday() == 0 else "A week is named by its Monday."


def totals(entries: Iterable[Mapping[str, Any]], date_from: date, date_to: date) -> dict[str, dict]:
    """Each member's finished time that began in the range, by member: the twin of `public.timesheet_week_totals`."""
    out: dict[str, dict] = {}
    for e in entries:
        if not in_ist_window(e.get("started_at"), date_from, date_to):
            continue
        row = out.setdefault(str(e.get("user_id")), {"user_id": str(e.get("user_id")), "minutes": 0, "billable_minutes": 0, "entries": 0, "running": 0,
                                                     "unpriced": 0, "client_ids": []})
        if e.get("client_id") and str(e["client_id"]) not in row["client_ids"]:
            row["client_ids"].append(str(e["client_id"]))
        if not e.get("ended_at"):
            row["running"] += 1
            continue
        if e.get("duration_minutes") is None:
            continue
        minutes = int(e["duration_minutes"])
        row["entries"] += 1
        row["minutes"] += minutes
        if e.get("is_billable"):
            row["billable_minutes"] += minutes
            if minutes > 0 and entry_rate(e) is None:
                row["unpriced"] += 1
    for row in out.values():
        row["client_ids"].sort()
    return dict(sorted(out.items()))


def kept_sentence(status: Optional[str], own: bool) -> Optional[str]:
    """Why time in a week of this status cannot be changed, for whoever is trying, or None where it can."""
    if status == SUBMITTED:
        return ("You have sent this week for approval, so its time is kept as it is. Take the week back to change it." if own
                else "This week has been sent for approval, so its time is kept as it is. Send the week back to have it changed.")
    if status == APPROVED:
        return ("This week is approved, so its time is kept as it is. Ask for the week to be sent back if something is wrong." if own
                else "This week is approved, so its time is kept as it is. Send the week back to have it changed.")
    return None


def submit_problem(week_start: date, today: date, status: Optional[str], running: int) -> Optional[str]:
    """Why a member's own week cannot be sent, or None."""
    problem = not_a_week(week_start)
    if problem:
        return problem
    if week_start > today:
        return "That week has not begun."
    if status == SUBMITTED:
        return "This week is already waiting for approval."
    if status == APPROVED:
        return "This week is already approved."
    if running:
        return "A timer started in this week is still running. Stop it first, so its time is in what you send."
    return None


def decision_problem(decision: str, status: Optional[str], note: Optional[str], *, own: bool, is_partner: bool, reaches_every_client: bool) -> Optional[str]:
    """Why this person cannot decide this week this way, or None."""
    if decision not in ("approve", "return"):
        return "Approve the week or send it back."
    if own and not is_partner:
        return "Somebody else approves your own week."
    if not reaches_every_client:
        return "This week has time for a client you are not assigned to. A Partner, or somebody assigned to every client in it, decides it."
    if decision == "approve":
        if status == APPROVED:
            return "This week is already approved."
        return None if status == SUBMITTED else "This week has not been sent for approval."
    if status not in KEPT:
        return "This week is not waiting for approval and is not approved, so there is nothing to send back."
    if not (note or "").strip():
        return "Say what is to be corrected, so the member knows."
    if len((note or "").strip()) > NOTE_MAX:
        return f"Keep the reason to {NOTE_MAX} characters."
    return None


def days(entries: Iterable[Mapping[str, Any]], week_start: date) -> list[dict]:
    """The seven days of the week with the finished minutes that began on each."""
    from core.ist_clock import ist_date_of
    minutes = {week_start + timedelta(days=i): [0, 0] for i in range(7)}
    for e in entries:
        day = ist_date_of(e.get("started_at"))
        if day in minutes and e.get("ended_at") and e.get("duration_minutes") is not None:
            minutes[day][0] += int(e["duration_minutes"])
            minutes[day][1] += int(e["duration_minutes"]) if e.get("is_billable") else 0
    return [{"day": d.isoformat(), "minutes": m, "billable_minutes": b} for d, (m, b) in sorted(minutes.items())]

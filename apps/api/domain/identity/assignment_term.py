"""Whether an assignment of a client to a member still counts, and what is said when it is about to end or has ended (POST-B-043).

An assignment may carry a LAST DAY. It is good on that day and gives nothing from the day after, by the Indian calendar, and nobody has to
remember to take it away. `public.assignment_is_live` (migration 1000) is the same rule in SQL, asked by the functions every row policy is written
on; `tests/test_1000_an_assignment_can_have_a_last_day_pg.py` holds the two together.

An ended row is KEPT: it says who had the client and until when, and giving the client again moves or clears the day.
"""
from __future__ import annotations

from datetime import date
from typing import Any, Mapping, Optional

from domain.day_text import day_text

#: How many days before the last one the member is told. A working week: long enough to finish or hand over, short enough to be read.
NOTICE_DAYS = 5

ENDING_NOTIFICATION_TYPE = "assignment_ending"


def last_day(value: Any) -> Optional[date]:
    """The stored last day, or None where there is no end. A `date` column comes back as ten characters."""
    if value is None or value == "":
        return None
    return value if isinstance(value, date) else date.fromisoformat(str(value)[:10])


def is_live(ends_on: Any, today: date) -> bool:
    """Whether an assignment with this last day counts today. The day itself is included."""
    end = last_day(ends_on)
    return end is None or end >= today


def live_rows(rows: list[dict], today: date) -> list[dict]:
    """The rows that still count. A row read without its `ends_on` counts as having no end, which would let an ended one through: the readers name
    the column, and a test holds them to it."""
    return [r for r in rows if is_live(r.get("ends_on"), today)]


def problem_with(ends_on: Optional[str], today: date, *, whose: str = "this member's access", them: str = "them") -> Optional[str]:
    """What is wrong with a last day somebody typed, in words, or None. The day must be today or later: an assignment is ended at once by taking the
    client away, which says so in the record, and not by writing a day that has gone. `whose` and `them` name who has the client: a member or a team."""
    end = last_day(ends_on)
    if end is None or end >= today:
        return None
    return f"The last day cannot be before today ({day_text(today)}). To end {whose} now, take the client away from {them}."


def work_words(tasks: int, deadlines: int) -> str:
    """'3 open tasks and 1 open deadline', or '' where there is none of either."""
    parts = [f"{n} open {word}{'' if n == 1 else 's'}" for n, word in ((tasks, "task"), (deadlines, "deadline")) if n]
    return " and ".join(parts)


def notice(row: Mapping[str, Any], client_name: str, tasks: int, deadlines: int, today: date) -> Optional[dict]:
    """The title and words of what the member is told today about this assignment, or None on a day nothing is said: once `NOTICE_DAYS` before the
    last day (or on the first night an assignment shorter than that is seen), and once after it has ended. `tasks` and `deadlines` are the member's
    open ones for this client."""
    end = last_day(row.get("ends_on"))
    if end is None or (end - today).days > NOTICE_DAYS:
        return None
    left, work = (end - today).days, work_words(tasks, deadlines)
    if left < 0:
        still = f" You still have {work} for this client: ask whoever runs the team to give them to somebody else." if work else ""
        return {"stage": "ended", "title": f"Your access to {client_name} has ended",
                "body": f"{client_name} was given to you until {day_text(end)}, so you no longer see this client.{still}"}
    when = "today" if left == 0 else "tomorrow" if left == 1 else f"on {day_text(end)}"
    finish = f" You have {work} for this client: finish or hand over what you can by then." if work else ""
    return {"stage": "ending", "title": f"Your access to {client_name} ends {when}",
            "body": f"{day_text(end)} is the last day you can open {client_name}.{finish}"}


def left_open_notice(member: str, client_name: str, tasks: int, deadlines: int, ends_on: Any) -> dict:
    """What each Partner is told when an assignment has ended and open work for the client is still in the member's name."""
    work = work_words(tasks, deadlines)
    return {"title": f"{client_name}: {work} left with {member}",
            "body": f"{member} had {client_name} until {day_text(last_day(ends_on))} and can no longer open it, but {work} for it "
                    f"{'is' if tasks + deadlines == 1 else 'are'} still in their name. Give the work to somebody else, or give {member} the client again."}

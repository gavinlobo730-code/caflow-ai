"""When an open document request is due an automatic reminder to the client (POST-B-322, slice 1).

The owner's rule of 9-12-2026 (IST): nothing goes to a client by itself until a firm sets its own rule and switches it on. This
module holds only the arithmetic of the firm's rule, so the daily run and the screen that says when the next reminder will go
answer the same way:

  * a request is first reminded `every_days` after the day it was asked for (the day of the original notice), and then every
    `every_days` after the last reminder;
  * it is reminded at most `at_most` times;
  * a reminder is counted once per Indian day it went, however many contacts it reached (the log has one row per address).

Days are Indian days throughout: the request's day is the day it was asked for in India, and so is each reminder's.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta
from typing import Iterable, Optional

#: The rule a firm has before it writes its own. OFF: a firm with no rule mails nobody.
DEFAULT_EVERY_DAYS = 7
DEFAULT_AT_MOST = 3
MIN_EVERY, MAX_EVERY = 1, 60
MIN_AT_MOST, MAX_AT_MOST = 1, 10


@dataclass(frozen=True)
class ChaseState:
    """Where one open request stands against the firm's rule."""
    reminders_sent: int
    last_reminded_on: Optional[date]
    next_due_on: Optional[date]          # None once the request has had every reminder the rule allows
    due_today: bool


def state(asked_on: date, reminded_on: Iterable[date], today: date, *, every_days: int, at_most: int) -> ChaseState:
    """The request's reminders so far and when the next one is due. `reminded_on` may repeat a day (one row per address)."""
    days = sorted(set(reminded_on))
    sent = len(days)
    last = days[-1] if days else None
    if sent >= at_most:
        return ChaseState(sent, last, None, False)
    next_due = (last or asked_on) + timedelta(days=every_days)
    return ChaseState(sent, last, next_due, next_due <= today)


def check_rule(every_days: object, at_most: object) -> Optional[str]:
    """The sentence that refuses a rule, or None. The database holds the same bounds (migration 835's CHECKs)."""
    if not isinstance(every_days, int) or isinstance(every_days, bool) or not MIN_EVERY <= every_days <= MAX_EVERY:
        return f"Reminders can go every {MIN_EVERY} to {MAX_EVERY} days."
    if not isinstance(at_most, int) or isinstance(at_most, bool) or not MIN_AT_MOST <= at_most <= MAX_AT_MOST:
        return f"A request can be reminded {MIN_AT_MOST} to {MAX_AT_MOST} times."
    return None

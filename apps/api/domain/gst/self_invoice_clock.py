"""How long a client has to issue its own invoice for a reverse-charge purchase from an unregistered supplier (POST-B-109).

THE RULE
    CGST Rule 47A, inserted by Notification 20/2024-Central Tax with effect from 1 November 2024: the registered person "shall issue the said invoice
    within a period of thirty days from the date of receipt of the said supply of goods or services, or both". WHO owes the invoice is section
    31(3)(f), and `rcm_documents.self_invoice_due` is the one place that answers it. The day the supply came in is not counted: section 9 of the
    General Clauses Act 1897 says the word "from" excludes the first day, so a supply received on 1 June is invoiced on or before 1 July.

WHAT HANGS ON IT
    The credit of the tax rests on that invoice (Rule 36(1)(b)), and for services received from 1 November 2024 its date can also be the day the tax
    falls due (section 13(3)(c); `rcm_time_of_supply`). Nothing in Rule 47A says what follows a late one, so a late one is SAID and nothing is worked
    out from it.

THE DAY THE SUPPLY CAME IN
    A receipt note says it, where the bill's purchase order has that one bill. Otherwise nothing recorded says it and the bill's own date stands in,
    which every answer states: a supply that came in before its bill has less time left than is shown.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta
from typing import Optional

from domain.day_text import day_text

#: Notification 20/2024-Central Tax, paragraph 4.
IN_FORCE_FROM = date(2024, 11, 1)
DAYS = 30

RECEIPT_NOTE, BILL_DATE = "receipt_note", "bill_date"
IN_TIME, LAST_DAY, LATE, NO_LIMIT = "in_time", "last_day", "late", "no_limit"

STANDS_IN = "The day it was received is not recorded, so this counts from the bill's date."


@dataclass(frozen=True)
class Clock:
    received_on: date
    basis: str
    state: str
    #: None where the supply came in before the rule did.
    last_day: Optional[date] = None
    #: Days left where there is time, days late where there is none.
    days: int = 0


def last_day(received_on: date) -> Optional[date]:
    return received_on + timedelta(days=DAYS) if received_on >= IN_FORCE_FROM else None


def clock(received_on: date, basis: str, on: date) -> Clock:
    """Where an invoice stands on `on`: today for one not yet issued, its own date for one that was."""
    end = last_day(received_on)
    if end is None:
        return Clock(received_on, basis, NO_LIMIT)
    left = (end - on).days
    return Clock(received_on, basis, LATE if left < 0 else LAST_DAY if left == 0 else IN_TIME, end, abs(left))


def _days(n: int) -> str:
    return "1 day" if n == 1 else f"{n} days"


def said(c: Clock, *, issued: bool) -> str:
    """The clock in one sentence."""
    if c.last_day is None:
        return "Received before 1 November 2024, when CGST Rule 47A set the thirty days, so that rule gives no last day for it."
    by = day_text(c.last_day)
    if issued:
        return f"Issued {_days(c.days)} after the last day, {by} (CGST Rule 47A)." if c.state == LATE else f"Issued within the thirty days, which ended on {by} (CGST Rule 47A)."
    if c.state == LATE:
        return f"It was to be issued by {by}, {_days(c.days)} ago (CGST Rule 47A: thirty days from receipt)."
    left = "today is the last day" if c.state == LAST_DAY else f"{_days(c.days)} left"
    return f"To be issued by {by}, {left} (CGST Rule 47A: thirty days from receipt)."


def as_dict(c: Clock, *, issued: bool) -> dict:
    return {"received_on": c.received_on.isoformat(), "basis": c.basis, "state": c.state, "last_day": c.last_day.isoformat() if c.last_day else None,
            "days": c.days, "says": said(c, issued=issued), "stands_in": STANDS_IN if c.basis == BILL_DATE else None}

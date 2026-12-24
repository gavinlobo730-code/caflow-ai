"""What the robot leaves for the BROWSER robot to do by clicking (POST-A-672).

The owner's request of 7 December 2026 (IST): the robot enters the company's books through the server, so it cannot see a button that does nothing or a step a CA
expects and does not find. `apps/web/scripts/browser-robot.mjs` signs in to the same product as a person and does a share of the same day's work on the same
company through the screens.

ONE DAY'S WORK, DIVIDED, AND NEVER TWO. On the last day of a night the robot leaves the day's last invoice, on a day the week's statement came the first customer
receipt on it, on the last working day of a month the payroll run, and on the day a GST return falls due that return, approved and not yet recorded as filed, and writes down here exactly what it would have sent. The browser robot enters those and
nothing of its own, under the robot's own reference and number. The next night starts from that same day again (`books.last_day_worked`), looks before it writes
as it always does, and finds the work done, or does it itself if the browser robot could not. So the books are whole whichever of the two did it, nothing is
entered twice, and the browser robot needs no company, customer or bank account of its own.

NOTHING IS LEFT THAT THE SAME NIGHT NEEDS. A receipt is not left from a week that holds a month's last day (that month's bank reconciliation is made from it), and
the payroll is not left in March (the year end is prepared from it).
"""
from __future__ import annotations

import json
from datetime import date, timedelta
from pathlib import Path
from typing import Optional


class Share:
    """What is left on one day. `None` for the day means nothing is: every question below answers no."""

    def __init__(self, day: Optional[date] = None):
        self.day = day
        self.left: dict[str, dict] = {}

    def takes_the_sale(self, d: date, n: int, orders: int) -> bool:
        """The last of the day's orders."""
        return d == self.day and n == orders - 1

    def takes_a_receipt(self, start: date, end: date) -> bool:
        """The first customer receipt of a week whose statement came today, unless the week closes a month."""
        months_end = any((start + timedelta(days=i + 1)).day == 1 for i in range((end - start).days + 1))
        return self.day is not None and self.day.weekday() == 0 and end == self.day - timedelta(days=1) and not months_end and "receipt" not in self.left

    def takes_the_payroll(self, d: date) -> bool:
        return d == self.day and d.month != 3

    def takes_the_filing(self, d: date, due: date) -> bool:
        """A return due today: approved by the robot, walked through the portal's screens by the browser robot, and recorded as filed by the
        robot the next night, dated the day it was due. The browser robot never records a filing."""
        return d == self.day and due == d and "gst_return" not in self.left

    def leave(self, what: str, **facts) -> None:
        self.left[what] = facts

    def write(self, path: Path, company_id: str, company: str) -> None:
        path.write_text(json.dumps({"company_id": company_id, "company": company, "day": self.day.isoformat() if self.day else None, **self.left},
                                   indent=1, default=str), encoding="utf-8")

"""Run the robot CA for one night: `cd apps/api && python3 -m scripts.robot_ca [--until YYYY-MM-DD] [--max-days N]`.

It signs in as the account the smoke check uses (the same five secrets), finds or creates its company, and works day by day
from the last day it worked on, up to the earliest of: yesterday in India, `--until`, the number of days `--max-days` allows, and
`WORKS_UP_TO` below. It stops at the first refusal, says what it was doing and exits 1; otherwise it prints what it did and exits 0.
With no credentials it says it was skipped and exits 0, as the smoke check does.
"""
from __future__ import annotations

import argparse
import os
import sys
from datetime import date, timedelta
from pathlib import Path
from typing import Optional

import httpx

from core.ist_clock import ist_today
from scripts import smoke_api
from scripts.robot_ca import world
from scripts.robot_ca.assets import Assets
from scripts.robot_ca.tax import Tax
from scripts.robot_ca.year_end import YearEnd
from scripts.robot_ca.api import Api, Auth, Refused
from scripts.robot_ca.books import Books
from scripts.robot_ca.company import COMPANY_NAME, START
from scripts.robot_ca.gst import Gst
from scripts.robot_ca.payroll import Payroll
from scripts.robot_ca.share import Share

#: THE LAST DAY THE ROBOT MAY WORK ON. It kept to October 2025 while its stages were built, because a month has to be complete
#: in every stage that feeds its returns before its GST is recorded as filed (CLAUDE.md, "Closed is TWO different things").
#: Every stage now exists (the books, GST, payroll and TDS, the fixed assets, advance tax and the year end), so there is no
#: limit but yesterday in India and the nights it takes to catch up.
WORKS_UP_TO: Optional[date] = None

NEEDED = ("SMOKE_BASE_URL", "SUPABASE_URL", "SUPABASE_ANON_KEY", "SMOKE_EMAIL", "SMOKE_PASSWORD")


def _range(last_worked, until: date, max_days: int, works_up_to: Optional[date] = WORKS_UP_TO) -> tuple[date, date]:
    """The days to work tonight: from the last day worked (done again: every step looks before it writes) to the end."""
    first = last_worked or START
    return first, min(until, works_up_to or date.max, first + timedelta(days=max_days - 1))


def run_the_night(books, gst, payroll, assets, until: date, max_days: int, works_up_to: Optional[date] = WORKS_UP_TO,
                  tax=None, year_end=None, leave: Optional[Path] = None) -> None:
    """The stages in the order a day needs them: the books, then payroll and TDS, then the fixed assets, then advance tax, then
    the year end, then GST, whose filing locks a month and so comes after everything that month holds. The engagements are recorded before the GST stage generates
    the calendar. With `leave`, a share of the last day is written there for the browser robot and not done here (share.py)."""
    books.setup()
    payroll.setup(books.ids.client, books.ids.bank_account)
    assets.setup(books.ids.client)
    tax = tax or Tax(books.api, payroll)
    tax.setup(books.ids.client)
    first, last = _range(books.last_day_worked(), until, max_days, works_up_to)
    year_end = year_end or YearEnd(books.api, books, assets, tax)
    year_end.setup(books.ids.client, last)
    books.others = [payroll, assets, tax, year_end]
    gst.setup(books.ids.client, last)
    payroll.read_deadlines()
    tax.read_deadlines(last)
    print(f"robot: {COMPANY_NAME}, working {first} to {last}")
    if leave:
        books.share = payroll.share = gst.share = Share(last)
    books.make_the_bank_agree(first)
    for d in world.days(first, last):
        books.day(d)
        payroll.day(d)
        assets.day(d)
        tax.day(d)
        year_end.day(d)
        gst.day(d)
    year_end.look_back(last)
    if leave:
        books.share.write(leave, books.ids.client, COMPANY_NAME)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="robot_ca")
    parser.add_argument("--until", type=date.fromisoformat, default=None)
    parser.add_argument("--max-days", type=int, default=45)
    parser.add_argument("--leave-for-the-screens", type=Path, default=None, help="leave a share of the last day for the browser robot, written here")
    parser.add_argument("--keep-timings", type=Path, default=None, help="write how long the timed saves took here")
    parser.add_argument("--pause", type=float, default=0.0, help="seconds between requests")
    args = parser.parse_args(argv)

    missing = [k for k in NEEDED if not os.environ.get(k)]
    if missing:
        print(f"robot: skipped, the secrets it signs in with are not set ({', '.join(missing)})")
        return 0
    until = args.until or (ist_today() - timedelta(days=1))
    with httpx.Client(timeout=120) as http:
        awake, waited, detail = smoke_api.wake(http, os.environ["SMOKE_BASE_URL"].rstrip("/"))
        if not awake:
            print(f"robot: the API did not wake ({detail}); nothing was done")
            return 1
        auth = Auth(http, os.environ["SUPABASE_URL"], os.environ["SUPABASE_ANON_KEY"], os.environ["SMOKE_EMAIL"],
                    os.environ["SMOKE_PASSWORD"], os.environ.get("SMOKE_TOTP_SECRET"))
        api = Api(os.environ["SMOKE_BASE_URL"], auth, http, pause_s=args.pause)
        books, gst, payroll = Books(api), Gst(api), Payroll(api)
        assets = Assets(api, books)
        tax = Tax(api, payroll)
        year_end = YearEnd(api, books, assets, tax)
        try:
            try:
                run_the_night(books, gst, payroll, assets, until, args.max_days, tax=tax, year_end=year_end, leave=args.leave_for_the_screens)
            finally:
                # Kept for a night that stopped as well: a save that was refused, or was slow before it, is a reading (POST-B-072).
                if args.keep_timings and api.timings:
                    smoke_api.write_timings(str(args.keep_timings), awake=awake, wake_s=waited, wake_detail=detail, samples=api.timings)
        except Refused as e:
            print(f"robot: STOPPED {e}")
            print(f"robot: done before stopping: {books.done} {gst.done} {payroll.done} {assets.done} {tax.done} {year_end.done}; {api.calls} requests")
            return 1
    print(f"robot: done {books.done} {gst.done} {payroll.done} {assets.done} {tax.done} {year_end.done}; {api.calls} requests, {api.writes} of them writes")
    return 0


if __name__ == "__main__":
    sys.exit(main())

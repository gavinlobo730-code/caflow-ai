"""What a group's year is read from: the books kept here under the caller's reach, and what is recorded about each company of the group."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta
from typing import Any

from core.ist_clock import fy_bounds, ist_fy_label
from domain.consolidation.figures import Figures
from domain.reporting import ReportingService
from domain.reporting.schedule_iii import bucket_amounts


@dataclass(frozen=True)
class Book:
    """What everything is read from, once a request."""
    db: Any
    svc: ReportingService
    firm_id: str
    client_id: str
    caller: dict
    members: tuple[dict, ...]
    years: dict
    minor_units: dict

    def stated(self, row: dict, financial_year: str) -> dict:
        return self.years.get((str(row["id"]), financial_year), {})


def year_before(financial_year: str) -> str:
    return ist_fy_label(date(int(financial_year[:4]) - 1, 4, 1))


def day_before(day: str) -> str:
    return (date.fromisoformat(day) - timedelta(days=1)).isoformat()


def began(row: dict) -> str:
    return str(row["control_from"])[:10]


def ended(row: dict) -> str:
    """The last day it was in the group; empty while it is."""
    return str(row.get("control_to") or "")[:10]


def in_the_group(row: dict, start: str, end: str) -> bool:
    """Whether it was in the group on any day of the year."""
    return began(row) <= end and (not ended(row) or ended(row) >= start)


def its_days(row: dict, financial_year: str) -> tuple[str, str]:
    """The part of a year it was in the group."""
    start, end = fy_bounds(financial_year)
    return max(start, began(row)), min(end, ended(row) or end)


def books_of(book: Book, client_id: str, start: str, end: str) -> tuple[Figures, dict]:
    """A client's two statements by Schedule III's lines, and its balance sheet account by account."""
    sheet = book.svc.balance_sheet(book.firm_id, client_id, end, basis="accrual")
    earned = book.svc.profit_loss(book.firm_id, client_id, start, end, basis="accrual")
    return Figures(*bucket_amounts(earned, sheet)), sheet

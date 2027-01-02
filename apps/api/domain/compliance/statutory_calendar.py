"""The next statutory dates of the firm's year, for the home page (POST-A-635).

The home page's "Upcoming Deadlines" list was built in the browser from hard-coded days: every GSTR-3B on the 20th although a
quarterly filer's is the 22nd or the 24th by state, and an ITR date that had to be renamed to say it was only the 31 July case.
CLAUDE.md puts statutory rules in `apps/api`, so the list is built here, from `domain/compliance/dates_in_force` (the engine's
rule, with a recorded extension applied), and served by `GET /api/compliance/statutory-calendar`.

It names no client: it is the firm's general calendar, the same kind of calculator as `/api/compliance/due-dates/calculate`, and
each client's own dates are on the Deadlines list. So where a date depends on a fact about a client (a GST filer's frequency and
state, which of s.139(1)'s dates an assessee has), the row says which case it shows, in words, and names the others from the engine.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import Optional

from domain.compliance import dates_in_force as D


@dataclass(frozen=True)
class Row:
    name: str
    due_date: date
    one_case: Optional[str] = None    # the case the date is for, where it depends on a fact about a client

    def as_dict(self, today: date) -> dict:
        return {"name": self.name, "due_date": self.due_date.isoformat(), "days_left": (self.due_date - today).days,
                "one_case": self.one_case}


def _date_text(d: date) -> str:
    return f"{d.day} {d:%b %Y}"


def _month_label(year: int, month: int) -> str:
    return f"{date(year, month, 1):%b %Y}"


def _shift(year: int, month: int, by: int) -> tuple[int, int]:
    n = year * 12 + (month - 1) + by
    return n // 12, n % 12 + 1


def rows_for(today: date) -> list[Row]:
    """Every row the calendar could show around `today`, before the past is dropped: the GST returns of the four months from
    last month on, the four advance-tax instalments and the four TDS statements of the current financial year, the ITR whose
    31 July is next, and the GSTR-9 whose 31 December is next."""
    fy_end = today.year + 1 if today.month >= 4 else today.year
    monthly = ("For a monthly filer. A quarterly (QRMP) filer files by the quarter's dates, and the Deadlines list has each "
               "client's own.")
    rows: list[Row] = []
    for by in range(-1, 3):
        y, m = _shift(today.year, today.month, by)
        rows.append(Row(f"GSTR-1 ({_month_label(y, m)})", D.gstr1(y, m), monthly))
        rows.append(Row(f"GSTR-3B ({_month_label(y, m)})", D.gstr3b(y, m), monthly))
    instalments = D.advance_tax_due_dates(fy_end)
    for i, inst in enumerate(instalments):
        which = "Final" if i == len(instalments) - 1 else ("1st", "2nd", "3rd")[i]
        rows.append(Row(f"Advance Tax — {which} ({inst['cumulative_percentage']}%)", date.fromisoformat(inst["due_date"])))
    for q in ("Q1", "Q2", "Q3", "Q4"):
        rows.append(Row(f"TDS Return {q}", D.tds_return(q, fy_end)))
    # The GSTR-9 whose 31 December is next: the FY that ended last March until that date passes.
    gstr9_fy_end = today.year if today <= D.gstr9(today.year) else today.year + 1
    rows.append(Row(f"GSTR-9 Annual Return (FY {gstr9_fy_end - 1}-{str(gstr9_fy_end)[-2:]})", D.gstr9(gstr9_fy_end)))
    # The ITR whose ordinary s.139(1) date is next: last year's until it passes, then this year's.
    itr_fy_end = fy_end - 1 if today <= D.itr(fy_end - 1) else fy_end
    audit = D.itr(itr_fy_end, is_audit=True)
    business = D.itr(itr_fy_end, business_income_not_audited=True)
    other = D.itr(itr_fy_end)
    cases = [f"{_date_text(audit)} for a company or an assessee whose accounts are audited"]
    if business != other:
        cases.insert(0, f"{_date_text(business)} for business or professional income whose accounts are not audited")
    rows.append(Row(f"ITR (FY {itr_fy_end - 1}-{str(itr_fy_end)[-2:]})", other,
                    "For an assessee with no business income and no audit. Under s.139(1) it is " + "; ".join(cases)
                    + ". The Deadlines list has each client's own."))
    return rows


def upcoming(today: date, limit: int = 6) -> list[dict]:
    """The `limit` nearest rows on or after `today`, nearest first (a day's rows in the order they were built)."""
    ahead = [r for r in rows_for(today) if r.due_date >= today]
    ahead.sort(key=lambda r: r.due_date)
    return [r.as_dict(today) for r in ahead[:limit]]


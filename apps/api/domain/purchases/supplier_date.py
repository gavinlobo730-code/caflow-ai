"""The two days of a purchase bill: the day it is in the books, and the day on the supplier's invoice (POST-A-964, migration 975).

WHAT WAS WRONG
    `bill_date` was both. An invoice of 28 June that arrives on 25 July, after June's GSTR-3B was filed, could be entered only under a false date: its own day is inside a
    filed return. CGST Act section 16(4) lets the credit be taken until 30 November after the year, and it is taken in a later GSTR-3B.

THE RULE
    `bill_date` is the day in the books. The journal, the GSTR-3B that claims the credit, the TDS (sections 194C, 194J and their neighbours, and section 393 of the 2025 Act, charge
    the tax at the credit of the sum or its payment, whichever is earlier), the registers, the closing balances and the period locks all read it, as they did.
    `supplier_invoice_date` is the day on the invoice, kept only where it is an EARLIER one. Nothing recorded means the two are the same day. What reads it, through `document_day`,
    is a clock or a comparison that the law or the paper runs from the invoice:
      * the match against GSTR-2B, which carries the supplier's own date and month;
      * section 16(4), "the financial year to which such invoice ... pertains";
      * rule 37 and the second proviso to section 16(2), 180 days "from the date of issue of invoice by the supplier";
      * the 45 days of section 15 of the MSMED Act, where no day of acceptance is recorded;
      * the time of supply on reverse charge, sections 12(3) and 13(3), and the thirty days of rule 47A;
      * the supplier's credit days, so the due date, and the age of a bill with no due date;
      * the search for a second copy of the same invoice.

WHAT IS REFUSED, AND WHAT IS ONLY SAID
    A supplier's date on or after the day in the books is refused: there is nothing late about it. A credit whose time had ended before the day in the books is refused too, because
    section 16(4) bars it and the tax is then part of the cost. A bill booked inside the last month is said and not refused: the return for that month is filed after the month ends.
"""
from __future__ import annotations

import calendar
from datetime import date
from typing import Any, Mapping, Optional

from domain.day_text import day_text
from domain.gst import correction_window

COLUMN = "supplier_invoice_date"


def document_day(bill: Mapping[str, Any]) -> Optional[str]:
    """The day on the supplier's invoice, as stored text: its own column, else the day in the books."""
    day = bill.get(COLUMN) or bill.get("bill_date")
    return str(day)[:10] if day else None


def came_late(bill: Mapping[str, Any]) -> bool:
    """Whether the bill is in the books on a later day than its invoice."""
    return bool(bill.get(COLUMN))


def settled(supplier_day: Any, books_day: Any) -> Optional[str]:
    """What to store: the supplier's day, or None where it is the same day."""
    said, booked = str(supplier_day or "")[:10], str(books_day or "")[:10]
    return said if said and said != booked else None


def problem(supplier_day: Optional[str], books_day: str) -> Optional[str]:
    """Why the pair cannot stand, or None."""
    if supplier_day and supplier_day > str(books_day)[:10]:
        return (f"The supplier's invoice is dated {day_text(supplier_day)}, after the day in the books, {day_text(books_day)}. A bill enters the books on or after the day of its "
                "invoice.")
    return None


def _period(day: str) -> str:
    return f"{day[5:7]}{day[:4]}"


def credit_window(supplier_day: Optional[str], books_day: str, *, annual_returns_filed: Mapping[str, date]) -> Optional[dict]:
    """Section 16(4)'s window for a late bill, judged on the day in the books; None for a bill that is not late."""
    if not supplier_day:
        return None
    period = _period(supplier_day)
    return correction_window.window_for(period, as_of=date.fromisoformat(str(books_day)[:10]),
                                        annual_return_filed_on=annual_returns_filed.get(correction_window.fy_label(period)))


def credit_problem(window: Optional[Mapping[str, Any]], *, credit_paise: int) -> Optional[str]:
    """The refusal where the credit's time ended before the day in the books, and the bill still claims it."""
    if not window or credit_paise <= 0 or window["status"] != correction_window.CLOSED:
        return None
    return (f"The credit on an invoice of {window['financial_year']} could be taken until {day_text(window['closes_on'])} (CGST Act section 16(4)), and this bill enters the books after "
            "that. Mark the tax on its lines as not claimable, so that it becomes part of the cost.")


def late_note(supplier_day: Optional[str], books_day: str, window: Optional[Mapping[str, Any]]) -> Optional[str]:
    """What a CA should know about a late bill as it is saved, or None."""
    if not supplier_day:
        return None
    said = [f"This bill is in the books on {day_text(books_day)} and its invoice is dated {day_text(supplier_day)}. Its credit and any TDS go in the returns of the month it was booked."]
    year, books_year = correction_window.fy_label(_period(supplier_day)), correction_window.fy_label(_period(str(books_day)[:10]))
    if year != books_year:
        said.append(f"The cost falls in {books_year}, though the invoice is of {year}. If {year} is still open, the bill can be booked in it instead.")
    if window and window["status"] != correction_window.CLOSED:
        booked = date.fromisoformat(str(books_day)[:10])
        month_end = date(booked.year, booked.month, calendar.monthrange(booked.year, booked.month)[1])
        closes = date.fromisoformat(window["closes_on"])
        if closes <= month_end:
            said.append(f"The time to take this credit ends on {day_text(window['closes_on'])}, and the GSTR-3B for this month is filed after the month ends. Book it in an earlier month "
                        "whose GSTR-3B is not filed yet.")
    return " ".join(said)

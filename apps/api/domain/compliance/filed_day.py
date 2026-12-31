"""The day a return was filed, as a person types it: a real day, not one still to come, and not before the year it declares had ended."""
from __future__ import annotations

from datetime import date
from typing import Optional
from core.ist_clock import ist_today


def clean_filed_date(v: object, what: str = "The date filed") -> str:
    """YYYY-MM-DD, a real date, and not in the future (IST).

    The shape check keeps a typo out of `filings.filed_date`, which is a DATE
    column — without it a malformed value is a 500 from Postgres rather than a
    422 the CA can act on. The future check is the same reasoning as the value
    itself: a return cannot have been filed tomorrow, and this is the field the
    audit reads to say when it went. IST, because a filing date is an Indian
    calendar date. Raises ValueError with the sentence, so a Pydantic validator
    and the service can both use it — the two doors that take a date.

    THE SENTENCE NAMES THE DATE IN WORDS, NOT A COLUMN (POST-A-392). It said "filed_date cannot be in the future", and the doors that
    reuse it patched the column they take into it ("filing_date", "original_filing_date"). `what` is the date's name as a person reads
    it ("The filing date", "The earlier return's filing date"), and a day after today names both days and says the day is India's, so
    a CA who gets past a screen's own box (or a caller that is not a screen) is told what to correct."""
    try:
        when = date.fromisoformat(str(v or "").strip())
    except ValueError as _cause:
        raise ValueError(f"{what} is not a date: write it as YYYY-MM-DD.") from _cause
    today = ist_today()
    if when > today:
        raise ValueError(f"{what}, {when:%d %b %Y}, is after today's date in India, {today:%d %b %Y}: a return cannot have been "
                         f"filed on a day that has not come.")
    return when.isoformat()


def year_end_not_yet_reached_on(financial_year: Optional[str], filed_on: str) -> Optional[str]:
    """The last day of `financial_year` when `filed_on` is EARLIER than it (so the return cannot have been filed on that date), else None.

    A return for a financial year cannot have been filed before the year ended (the same rule `_filed_date_for` applies to the period
    end of an obligation, and `mark_filed` to the date it is given). This is the rule asked of the date a CA types into a filing
    BEFORE it is stored, by the two screens that store one themselves (the ITR acknowledgement and the MCA filing), so the filing and
    the compliance calendar cannot disagree about it. A label that is not a year is not judged (None): nothing is known to compare."""
    from core.ist_clock import fy_bounds, normalise_fy_label
    try:
        # Normalised first: `fy_bounds` reads the first four characters and ignores the rest, so "2025-99" would be judged as FY 2025-26.
        year_end = fy_bounds(normalise_fy_label(str(financial_year or "")))[1]
    except ValueError:
        # A label that is not a financial year is not judged (docstring): there is nothing to compare the date with.
        return None
    return year_end if str(filed_on)[:10] < year_end else None

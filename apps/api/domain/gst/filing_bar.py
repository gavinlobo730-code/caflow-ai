"""The three-year bar on furnishing a GST return (POST-B-095).

THE TEXT (the Finance Act 2023, ss.142 to 145, stored at docs/compliance/sources/income-tax/finance-act-2023.txt, read 18-12-2026)
    It inserted four sub-sections in the CGST Act, each in the same words:
    * s.37(5): "A registered person shall not be allowed to furnish the details of outward supplies under sub-section (1) for a tax
      period after the expiry of a period of three years from the due date of furnishing the said details" (GSTR-1);
    * s.39(11): "... shall not be allowed to furnish a return for a tax period after the expiry of a period of three years from the
      due date of furnishing the said return" (GSTR-3B, and the other returns under s.39);
    * s.44(2): "... shall not be allowed to furnish an annual return under sub-section (1) for a financial year after the expiry of a
      period of three years from the due date of furnishing the said annual return" (GSTR-9);
    * s.52(15): the operator's TCS statement (GSTR-8), in the same words.
    Each has a proviso letting the Government, on the Council's recommendation, allow a person or a class to furnish after the three
    years "by notification": none such is held, and the answer says so. GSTN's advisories 540 (29-10-2024), 607 (07-06-2025) and 633
    (29-10-2025), all stored, say the change is in force from 01-10-2023 (Notification 28/2023-Central Tax). 607 says the portal
    enforces it "from July 2025 Tax period" and 633, in the same sentence, "from November 2025 Tax period"; neither says the other
    was put off, so SOURCE gives both (POST-A-732, 24-12-2026). GSTN's FAQs on barring and unbarring of returns (stored) describe an
    application to the tax officer, approved, giving 30 days to file.

HOW THE THREE YEARS ARE COUNTED
    "a period of three years from the due date": the period starts the day after the due date (General Clauses Act 1897 s.9, a
    period "from" a day excludes that day), so it ends on the third anniversary of the due date, the last day the return can be
    furnished. From the next day the portal will not take it.

WHICH DUE DATE, WHEN AN EXTENSION IS RECORDED
    The provisions count from "the due date of furnishing". Where the calendar records an extension (an obligation whose due date is
    later than its statutory one), whether the three years run from the extended date or the original is not settled by the text
    read; both last days are given and the state is judged so that neither a period still open is called closed nor a closed one
    open: it is "past" only once the later day has gone, and "within reach" from the earlier one.

WORDING
    The owner's decision of 1-12-2026: "cannot be furnished on the portal", never "time-barred".
"""
from __future__ import annotations

import calendar
from dataclasses import dataclass
from datetime import date
from typing import Optional
from domain.day_text import day_text

#: The returns the calendar holds that the bar reaches, with the provision. PMT-06 is a payment, not a return; GSTR-9C is a
#: reconciliation statement the advisories do not list, so it is not here.
BARRED_RETURNS: dict[str, tuple[str, str]] = {
    "GSTR1": ("GSTR-1", "section 37(5) of the CGST Act"),
    "GSTR3B": ("GSTR-3B", "section 39(11) of the CGST Act"),
    "GSTR9": ("GSTR-9", "section 44(2) of the CGST Act"),
    # The other returns under s.39, and the operator's statement (POST-A-852). GSTN's advisory 607 lists all five by name.
    "GSTR4": ("GSTR-4", "section 39(11) of the CGST Act"),
    "GSTR5": ("GSTR-5", "section 39(11) of the CGST Act"),
    "GSTR6": ("GSTR-6", "section 39(11) of the CGST Act"),
    "GSTR7": ("GSTR-7", "section 39(11) of the CGST Act"),
    "GSTR8": ("GSTR-8", "section 52(15) of the CGST Act"),
}

YEARS = 3
#: How close the last day must be for a period to be listed before it goes. A choice of this product, not of the law: the screen
#: says it.
WITHIN_DAYS = 90

SOURCE = (
    "Sections 37(5), 39(11), 44(2) and 52(15) of the CGST Act, inserted by the Finance Act 2023: a return cannot be furnished after three "
    "years from its due date. GSTN's advisories put it on the portal in 2025 (the July 2025 tax period in its advisory of 7 June "
    "2025, the November 2025 tax period in its advisory of 29 October 2025). Each section lets the Government allow "
    "a later filing by notification; none is held here. GSTN's FAQs describe an application to the tax officer to unbar a return, "
    "which gives 30 days to file once approved.")
EXTENSION_OPEN = (
    "An extension of the due date is recorded. The sections count from \"the due date of furnishing\", and whether that is the "
    "extended date or the original is not settled by the text, so both last days are shown.")


def third_anniversary(day: date) -> date:
    """The same day three years later; a 29 February with no counterpart becomes 28 February."""
    year = day.year + YEARS
    return date(year, day.month, min(day.day, calendar.monthrange(year, day.month)[1]))


@dataclass(frozen=True)
class BarStatus:
    obligation_type: str
    return_name: str
    provision: str
    last_day: date
    #: The later last day, where an extension recorded on the obligation makes the due date ambiguous; None otherwise.
    last_day_if_extended: Optional[date]
    state: str          # "past" | "within_reach"
    days_left: int      # to the later last day; negative once past
    sentence: str


def _day(value) -> Optional[date]:
    if not value:
        return None
    try:
        return date.fromisoformat(str(value)[:10])
    except ValueError:
        # Not a day: nothing can be counted from it.
        return None


def status_of(obligation_type: str, statutory_due: object, due: object, today: date) -> Optional[BarStatus]:
    """Where an unfiled return stands against the three-year bar, or None when the bar does not reach it, its due date cannot be
    read, or its last day is more than `WITHIN_DAYS` away."""
    rule = BARRED_RETURNS.get(str(obligation_type or "").upper())
    if rule is None:
        return None
    first = _day(statutory_due) or _day(due)
    if first is None:
        return None
    extended = _day(due)
    later_due = extended if extended and extended > first else None
    last = third_anniversary(first)
    last_if_extended = third_anniversary(later_due) if later_due else None
    latest = last_if_extended or last
    days_left = (latest - today).days
    name, provision = rule
    if today > latest:
        state = "past"
        sentence = (f"Cannot be furnished on the portal: three years from its due date ran to {day_text(latest)} ({provision}).")
    elif (last - today).days <= WITHIN_DAYS:
        state = "within_reach"
        if last_if_extended and today > last:
            sentence = (f"May no longer be furnished: three years from the original due date ran to {day_text(last)}, and from the "
                        f"extended one run to {day_text(last_if_extended)} ({provision}).")
        else:
            sentence = (f"Can be furnished on the portal until {day_text(latest)}, three years from its due date ({provision}); "
                        "after that it cannot.")
    else:
        return None
    return BarStatus(obligation_type=str(obligation_type).upper(), return_name=name, provision=provision, last_day=last,
                     last_day_if_extended=last_if_extended, state=state, days_left=days_left, sentence=sentence)


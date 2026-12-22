"""Whether a document dated today can still carry GST compensation cess (POST-A-764).

THE RATES, READ IN `docs/compliance/sources/gst-notifications/`
    The Schedule of Notification 1/2017-Compensation Cess (Rate) lists every item the cess reaches, and every notification that has
    amended it from 2017 to 2025 is stored. Two of them end it:

    * 2/2025, in force on 22 September 2025, makes the rate Nil at S. Nos 2 to 4B (aerated and caffeinated drinks, coal), 39 to 42,
      47, 48 and 50 to 55 (motor vehicles, aircraft, yachts and the rest);
    * 3/2025, in force on 1 February 2026, makes it Nil at S. Nos 1 and 1A (pan masala, 2106 90 20) and 5 to 38 (the tobacco of
      headings 2401 to 2404).

    What is left (S. Nos 43 to 46 and 49, the entries added since at Nil, and S. No. 56 for all other goods) never carried a rate. So
    between the two dates only pan masala and Chapter 24 tobacco can carry a cess, and from the second nothing can. A SERVICE follows: Notification 2/2017 charges a
    hire of goods at the rate on the goods and every other service Nil, and the entries for cars leased before July 2017 (6/2017 and
    7/2017) ended on 1 July 2020.

WHY IT WARNS AND DOES NOT REFUSE
    The rate is the one at the TIME OF SUPPLY, which is not always the document's date. For goods it is the invoice or the last day
    s.31(1) allowed for it, whichever is earlier (CGST s.12(2)(a) with Notification 66/2017), so goods sent out before the change and
    invoiced after it keep the old rate. For services s.14(a)(iii) keeps it where the service and the payment both came before the
    change. The product holds neither fact, so it says what the rate is and leaves the CA to say which day the supply was made.

WHAT IT IS NOT ASKED OF
    A credit or debit note. S.34 adjusts the tax of the ORIGINAL supply, so a note raised in March 2026 on a car sold in August 2025
    rightly carries the cess that sale carried; judging it by its own date would warn about a correct note.

It holds no rate. The CA types the cess, as `domain/gst/compensation_cess` records.
"""
from __future__ import annotations

from collections.abc import Iterable
from datetime import date
from typing import Any, Optional

#: 2/2025-Compensation Cess (Rate), paragraph 2: "shall come into force on 22nd day of September, 2025".
MOST_ITEMS_NIL_FROM = date(2025, 9, 22)

#: 3/2025-Compensation Cess (Rate), paragraph 2: in force on 1 February 2026.
EVERYTHING_NIL_FROM = date(2026, 2, 1)

#: What could still carry a cess between the two dates: pan masala (S. No. 1) and the tobacco of Chapter 24 (S. Nos 5 to 38).
_PAN_MASALA = "21069020"
_TOBACCO_CHAPTER = "24"

SALE = "sale"
PURCHASE = "purchase"

_SUPPLY_BEFORE = (
    "It is due only if the supply itself was made before {day}: goods that should have been invoiced by then, or a service "
    "both given and paid for by then (CGST Act sections 12 and 14).")
_IF_NOT = {
    SALE: " If not, take the cess off the line.",
    PURCHASE: " If not, the supplier has charged a cess that is not due, so check with them before taking the credit.",
}


def _day(d: date) -> str:
    return f"{d.day} {d.strftime('%B %Y')}"


def _as_date(value: Any) -> Optional[date]:
    if isinstance(value, date):
        return value
    try:
        return date.fromisoformat(str(value or "")[:10])
    except ValueError:
        return None  # a date that cannot be read is judged by whoever refuses it, not here


def _digits(code: Any) -> str:
    return "".join(ch for ch in str(code or "") if ch.isdigit())


def _still_charged_until_february_2026(code: str) -> bool:
    """Pan masala or tobacco. An invoice may carry only four or six digits (Notification 78/2020), so a short code that is the
    beginning of pan masala's counts as it, and a longer one that names something else under 2106 does not."""
    return code.startswith(_TOBACCO_CHAPTER) or (len(code) >= 4 and _PAN_MASALA.startswith(code[:8]))


def notice(on: Any, codes: Iterable[Any], side: str = SALE) -> Optional[str]:
    """The sentence for a document dated ``on`` whose cess-bearing lines carry ``codes`` (HSN or SAC), or None when there is nothing
    to say: no line carries a cess, the date cannot be read, or the cess was still charged on that day.

    A line with no code is asked about between the two dates, never assumed to be tobacco or not.
    """
    day = _as_date(on)
    asked = [_digits(c) for c in codes]
    if day is None or not asked or day < MOST_ITEMS_NIL_FROM:
        return None

    if day >= EVERYTHING_NIL_FROM:
        return (f"Compensation cess is Nil on everything from {_day(EVERYTHING_NIL_FROM)} (Notifications 2/2025 and "
                "3/2025-Compensation Cess (Rate)), and this document charges it. "
                + _SUPPLY_BEFORE.format(day=_day(EVERYTHING_NIL_FROM)) + _IF_NOT[side])

    nil = [c for c in asked if c and not _still_charged_until_february_2026(c)]
    if nil:
        named = ", ".join(dict.fromkeys(nil))
        return (f"Compensation cess is Nil from {_day(MOST_ITEMS_NIL_FROM)} on everything except pan masala and tobacco "
                f"(Notification 2/2025-Compensation Cess (Rate)), and this document charges it on HSN {named}. "
                + _SUPPLY_BEFORE.format(day=_day(MOST_ITEMS_NIL_FROM)) + _IF_NOT[side])
    if any(not c for c in asked):
        return (f"Compensation cess is Nil from {_day(MOST_ITEMS_NIL_FROM)} on everything except pan masala and tobacco "
                "(Notification 2/2025-Compensation Cess (Rate)). A line here carries cess and no HSN code, so whether it is one "
                "of those cannot be told: add the code.")
    return None


def codes_carrying_cess(lines: Iterable[dict]) -> list[Any]:
    """The HSN/SAC of each stored line that carries a cess, blank where the line has none."""
    return [ln.get("hsn_sac") for ln in lines or [] if int(ln.get("cess_paise") or 0) > 0]


def for_document(on: Any, lines: Iterable[dict], side: str = SALE) -> Optional[str]:
    """``notice`` for a stored document and its stored lines."""
    return notice(on, codes_carrying_cess(lines), side)

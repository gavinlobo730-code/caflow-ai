"""Whether a filed income-tax return has been verified, and how long is left (POST-A-908). Pure: no database, no clock of its own.

THE RULE, read from the two notifications (docs/compliance/sources/income-tax/):

* Notification 5 of 2022 (CBDT, Directorate of Systems, 29-7-2022, from 1-8-2022, under Rule 14 of the Centralised Processing of Returns
  Scheme 2011): a return's data uploaded on or after 1-8-2022 is e-verified, or its ITR-V submitted, within THIRTY DAYS (para 4); one
  uploaded before that day keeps the earlier 120 days (para 5). An ITR-V counted on the day it was dispatched (para 8).
* Notification 2 of 2024 (31-3-2024, from 1-4-2024): verified within the thirty days, the day of upload is the day of furnishing (para
  2(i)); later, the day of verification is, with all the consequences of a late return (2(ii)); an ITR-V counts on the day it is RECEIVED
  at CPC, sent by any mode (paras 3 and 4); never verified, the return is treated as invalid (para 5).

A return uploaded under a digital signature is not one of these: Notification 5/2022 para 1 lists it as its own manner of furnishing (ii),
apart from uploading first and verifying afterwards (iii).

"THIRTY DAYS FROM THE DATE OF UPLOADING" leaves that day out, the way section 9 of the General Clauses Act 1897 reads "from" (stored), so
a return uploaded on 20 July has until 19 August.

A RETURN UNDER THE INCOME-TAX ACT 2025 (Tax Year 2026-27 and after) HAS NO LIMIT HELD. Both notifications were made under a scheme of the
1961 Act for returns under it, and none was found for the new Act (searched 19-12-2026). So for such a return this names no last day and
counts nothing; it still records the verification.

WHAT IT NEVER SAYS. That a return is invalid, or that it was not verified: the product knows only what a person recorded here. `lapsed`
says the days ended with nothing recorded.
"""
from __future__ import annotations

from datetime import date, timedelta
from typing import Any, Optional

from domain.day_text import day_text

ELECTRONIC, ITR_V, DIGITAL_SIGNATURE = "electronic", "itr_v", "digital_signature"
HOW: tuple[str, ...] = (ELECTRONIC, ITR_V, DIGITAL_SIGNATURE)
HOW_LABELS: dict[str, str] = {
    ELECTRONIC: "E-verified",
    ITR_V: "Signed ITR-V received at CPC",
    DIGITAL_SIGNATURE: "Uploaded under a digital signature",
}
#: What the day asked for is, for each way.
DAY_LABELS: dict[str, str] = {
    ELECTRONIC: "The day it was e-verified",
    ITR_V: "The day CPC received the ITR-V",
    DIGITAL_SIGNATURE: "The day it was filed",
}

#: The countdown's line on the compliance calendar, and what its door answers to somebody who ticks it instead of recording the verification.
OBLIGATION_TYPE = "ITR_E_VERIFICATION"
ON_ITS_OWN_SCREEN = "Record how the return was verified on the client's ITR Filing screen: that closes this line."

THIRTY_DAYS_FROM = date(2022, 8, 1)
DAYS_ALLOWED = 30
DAYS_ALLOWED_BEFORE = 120
CITATION = "Notification 5/2022 with Notification 2/2024 of the CBDT's Directorate of Systems"

SIGNED, VERIFIED, VERIFIED_LATE = "signed", "verified", "verified_late"
WAITING, LAPSED, NO_LIMIT_HELD = "waiting", "lapsed", "no_limit_held"
VERIFIED_STATES = frozenset({SIGNED, VERIFIED, VERIFIED_LATE})

NO_LIMIT_NOTE = ("This return is under the Income-tax Act 2025, and no notification giving a time to verify such a return is held, so no days "
                 "are counted here. Verify it at once.")


def _day(value: Any) -> Optional[date]:
    text = str(value or "")[:10]
    try:
        return date.fromisoformat(text) if text else None
    except ValueError:
        # Both columns are DATE, so only a day somebody typed can be unreadable, and `problem_with` answers that in words.
        return None


def is_under_the_2025_act(financial_year: Optional[str]) -> bool:
    from domain.tds import vocabulary
    return vocabulary.act_for_fy(str(financial_year)) == vocabulary.ACT_2025


def last_day(filing: dict) -> Optional[date]:
    """The last of the days allowed, or None where none is held (the 2025 Act) or the filing has no date."""
    filed = _day(filing.get("filing_date"))
    if filed is None or is_under_the_2025_act(filing.get("financial_year")):
        return None
    return filed + timedelta(days=DAYS_ALLOWED if filed >= THIRTY_DAYS_FROM else DAYS_ALLOWED_BEFORE)


def refusal_to_close(record: dict, returns: list[dict]) -> Optional[str]:
    """Why a countdown's calendar line may not be recorded as filed yet, or None. `returns` are the client's return records: the line
    closes once one filed that day carries its verification, because how it was verified decides which day counts and a tick says neither."""
    if record.get("obligation_type") != OBLIGATION_TYPE:
        return None
    filed = str(record.get("period_start") or "")[:10]
    if any(str(r.get("filing_date") or "")[:10] == filed and r.get("verified_on") for r in returns):
        return None
    return ON_ITS_OWN_SCREEN


def problem_with(filing: dict, how: str, on: str) -> Optional[str]:
    """Why this verification cannot be recorded on this return, in words, or None. The day itself is checked at the door."""
    if str(filing.get("status") or "") != "filed" or not _day(filing.get("filing_date")):
        return "A return is verified after it is filed: record its acknowledgement first."
    if how not in HOW:
        return f"Say how the return was verified: {', '.join(HOW_LABELS[h] for h in HOW)}."
    filed, day = _day(filing.get("filing_date")), _day(on)
    if day is None or filed is None:
        return "Enter the day as YYYY-MM-DD."
    if how == DIGITAL_SIGNATURE and day != filed:
        return f"A return uploaded under a digital signature was verified on the day it was filed, {day_text(filed)}."
    if day < filed:
        return f"A return cannot have been verified on {day_text(day)}, before it was filed on {day_text(filed)}."
    if filing.get("verified_on"):
        return (f"This return is already recorded as verified on {day_text(filing['verified_on'])}. Take that back first if it is wrong, "
                "then record it again.")
    return None


def position(filing: dict, today: date) -> Optional[dict[str, Any]]:
    """Where a filed return stands on verification, for a screen; None for a return not recorded as filed."""
    filed = _day(filing.get("filing_date"))
    if str(filing.get("status") or "") != "filed" or filed is None:
        return None
    limit, day, how = last_day(filing), _day(filing.get("verified_on")), str(filing.get("verified_how") or "")
    out: dict[str, Any] = {"last_day": limit.isoformat() if limit else None, "days_left": None, "counts_as_filed_on": None,
                           "how": how or None, "verified_on": day.isoformat() if day else None}
    if day is not None:
        said = HOW_LABELS.get(how, "Verified")
        if how == DIGITAL_SIGNATURE:
            return {**out, "state": SIGNED, "label": said, "counts_as_filed_on": filed.isoformat(),
                    "sentence": f"Uploaded under a digital signature on {day_text(filed)}, so nothing was left to verify."}
        if limit is None:
            return {**out, "state": VERIFIED, "label": f"{said} on {day_text(day)}",
                    "sentence": f"{said} on {day_text(day)}. No time limit for a return under the Income-tax Act 2025 is held, so whether it "
                                "was in time is not judged here."}
        if day <= limit:
            return {**out, "state": VERIFIED, "label": f"{said} on {day_text(day)}", "counts_as_filed_on": filed.isoformat(),
                    "sentence": f"{said} on {day_text(day)}, within the days allowed, so the return counts as filed on {day_text(filed)}."}
        return {**out, "state": VERIFIED_LATE, "label": f"{said} late, on {day_text(day)}", "counts_as_filed_on": day.isoformat(),
                "sentence": f"{said} on {day_text(day)}, after the days allowed ended on {day_text(limit)}. The return counts as filed on "
                            f"{day_text(day)}, with every consequence of a late return if that is after its due date ({CITATION})."}
    if limit is None:
        return {**out, "state": NO_LIMIT_HELD, "label": "Verification not recorded", "sentence": NO_LIMIT_NOTE}
    left = (limit - today).days
    if left >= 0:
        when = "today is the last day" if left == 0 else f"{left} day{'' if left == 1 else 's'} left"
        return {**out, "state": WAITING, "label": f"Not verified yet, {when}", "days_left": left,
                "sentence": f"Verify it by {day_text(limit)} ({when}). Verified later, the return counts as filed on the day it is verified; "
                            f"never verified, it is treated as invalid ({CITATION})."}
    return {**out, "state": LAPSED, "label": "Verification not recorded",
            "sentence": f"No verification is recorded here, and the days allowed ended on {day_text(limit)}. If it was verified, record the "
                        "day. If it was not, it counts as filed on the day it is verified, and it is treated as invalid until then "
                        f"({CITATION})."}

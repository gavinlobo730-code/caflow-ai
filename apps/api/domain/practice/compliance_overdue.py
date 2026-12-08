"""Whether a compliance obligation is OVERDUE: one rule, for every reader of `compliance_records` that counts them.

THE WORD IS NOT WRITTEN. `compliance_records.status` is the stored workflow state, and "Overdue" in it is a transition somebody makes by hand
(`compliance_record_service.VALID_TRANSITIONS`): nothing in `apps/api` sets it when a due date passes. The browser knew this and derives it
(`apps/web/lib/compliance/overdue.ts`: "nothing in apps/api sets it when a due date passes"), so the Deadlines screen counted 220 overdue
obligations on the seeded demo firm. Readers in seven backend modules still asked the stored word, so on the same firm the executive
dashboard said `compliance_failures` 0, the client health score deducted nothing for any of them, the risk engine and the insight generator
raised nothing, and the AI assistant was told "OVERDUE COMPLIANCE FILINGS: 0". The same firm, two answers. (The dashboard's firm health ring
used to read another column, `clients.health_score`, which nothing writes; it reads the health engine's stored score now,
`domain/health/client_scores`.)

THE RULE, the browser's with this table's own settled words. Not settled, and either somebody moved it to "Overdue" by hand or its due date is
strictly BEFORE today: an obligation due today is not late until the day is out. Settled is "Filed" and "Completed" (the terminal step after
Filed) and "Not Required" (POST-A-267: the CA recorded that the client does not owe it; the browser's pair is "filed" and "na", its own
vocabulary), which owe nothing whatever the date; the older readers compared only to
"Filed", so a Completed obligation with a past date counted as late. A missing due date cannot be late (`"" < today` would say it is).
"Today" is the CA's day, a date and not an instant: callers pass `ist_today()` once, so every row of one answer is judged against one day.
`tests/test_one_rule_says_a_compliance_obligation_is_overdue.py` pins this module and scans the backend for any reader that asks the stored
word again.
"""
from __future__ import annotations

from datetime import date
from typing import Iterable, Optional

#: The states that record a FILING (or a deposit made): a filing date and an acknowledgement stand behind them. A reader that asks "was it
#: filed" (a filed count, an on-time ratio, a closer that must not close twice) asks this, never SETTLED.
FILED = ("Filed", "Completed")
#: An obligation the calendar carries that the CA has recorded is not owed by this client (POST-A-267, item 4; migration 670), with a
#: written reason kept on the row and in the audit log. It owes nothing and was not filed: it is neither open nor a filing.
NOT_REQUIRED = "Not Required"
#: Workflow states that owe nothing, however far past the due date. A reader that asks "is it still open" asks this.
SETTLED = FILED + (NOT_REQUIRED,)
#: The only stored state that is itself a claim of lateness (set by hand).
STORED_OVERDUE = "Overdue"


def is_settled(status: Optional[str]) -> bool:
    return status in SETTLED


def is_filed(status: Optional[str]) -> bool:
    return status in FILED


#: The three words a reader that speaks the retired `compliance_calendar` vocabulary keys on (POST-B-326): filed, not applicable ("na",
#: the browser's settled pair with "filed") and pending. The obligation's own workflow state is the fact; these words are derived from it.
CALENDAR_FILED, CALENDAR_NOT_APPLICABLE, CALENDAR_PENDING = "filed", "na", "pending"


def calendar_filing_status(status: Optional[str]) -> str:
    """An obligation's workflow state in the three words the firm-level trackers, the risk register and the capacity forecast key on.

    THE OLD CALENDAR IS RETIRED AND ITS WORDS ARE DERIVED HERE, ONCE (POST-B-326). Those readers used to read `compliance_calendar`,
    a second deadline table whose `filing_status` nothing kept in step with `compliance_records`, so a partner could be told a return
    was filed on one screen and not started on the next. They read the obligation store now and take its state through this function:
    Filed or Completed is "filed", Not Required is "na", and everything else, a hand-set Overdue included, is "pending" (whether a
    pending obligation is late is `is_overdue`'s question, asked of the date)."""
    if is_filed(status):
        return CALENDAR_FILED
    if status == NOT_REQUIRED:
        return CALENDAR_NOT_APPLICABLE
    return CALENDAR_PENDING


def obligation_kind(record: dict) -> str:
    """The kind of return or deposit an obligation is, in the words the generator writes (GSTR1, TDS26Q, ADVANCE_TAX): its
    `obligation_type`, or, for a record a CA created by hand with none, its `compliance_type`."""
    return str(record.get("obligation_type") or record.get("compliance_type") or "")


def as_calendar_entry(record: dict) -> dict:
    """An obligation as the calendar-shaped entry those readers key on: `compliance_type` is its kind and `filing_status` its state in the
    three words (`calendar_filing_status`). The record's own keys are kept, so nothing it carries is lost on the way."""
    return {**record, "compliance_type": obligation_kind(record), "filing_status": calendar_filing_status(record.get("status"))}


def is_overdue(record: dict, today: date) -> bool:
    status = record.get("status")
    if is_settled(status):
        return False
    if status == STORED_OVERDUE:
        return True
    due = str(record.get("due_date") or "")
    # `[:10]` on the day so a datetime handed in by mistake (a subclass of date) is still read as its day: "2026-10-20" sorts BEFORE
    # "2026-10-20T10:00:00", which would call an obligation due today late.
    return due != "" and due < today.isoformat()[:10]


def overdue_records(records: Iterable[dict], today: date) -> list[dict]:
    """The records that are overdue on `today`, in the order given."""
    return [r for r in records if is_overdue(r, today)]


def overdue_filter(today: date) -> str:
    """`is_overdue`'s two limbs as a PostgREST `or`, for a COUNT the database makes (the hub's compliance tile, POST-A-685): moved to
    Overdue by hand, or due strictly before `today`. The caller adds "not settled" (`.in_` over the open states); a missing due
    date matches neither limb, as `is_overdue` reads it. Kept here, beside the rule, so the word is handed to a filter in one place."""
    return f"status.eq.{STORED_OVERDUE},due_date.lt.{today.isoformat()[:10]}"

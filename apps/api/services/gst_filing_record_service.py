"""
What was filed, recorded — on the return row and in `filings`.

WHY THIS EXISTS
    Two things were true before this module:

    1. gstr1_returns/gstr3b_returns carry submitted_at, arn, ca_approved_by and
       ca_approved_at (migration 036). Marking a return submitted wrote ONLY
       `status`. Every other column stayed NULL, so "what did we actually file,
       when, and who approved it" had no answer in the database.

    2. Nothing in the entire codebase had ever written a row to `filings`. The
       only thing that reads it is journal_period_lock_reason (migration 266) —
       the function that refuses to edit a journal in a period whose return has
       been filed. With the table permanently empty, that half of the lock could
       never fire. The guard was correct and unreachable.

    The second is why this is not a reporting nicety. A lock nobody can trip is
    the same as no lock, and it looked like a working feature: the real-Postgres
    tests for 266 seeded `filings` themselves, which proved the SQL was right
    and proved nothing about whether anything fills the table.

WHAT A FILING RECORD IS FOR
    Three different readers, one row:
      * the period lock — "is this date inside something already filed?"
      * the exception report — "do the books still say what the return said?",
        which needs the payload frozen as at filing
      * the CA — "what is our ARN for GSTR-3B, June?"

    It is also the row a GSP integration will later fill in from the portal's
    response rather than from a CA typing it, which is why the shape follows the
    filing (ARN, filed date, period covered) rather than our own workflow.

IMMUTABILITY
    Once a return is submitted its payload is frozen. A GST return cannot be
    revised — corrections are declared in a later period's amendment tables
    (CGST Act §37) — so a stored payload that could still change would make the
    exception report compare books against a moving target.
"""
from __future__ import annotations

import calendar
import logging
from datetime import date
from typing import Any, Callable, Iterable, Optional

from core.exceptions import ValidationError
from core.ist_clock import ist_today
from core.observability import capture_soft_failure
from domain.day_text import day_text
from domain.gst import return_period

_logger = logging.getLogger("caflow.gst_filing")

# The `filings.filing_type` values these returns record under. Read by
# journal_period_lock_reason, and shown to the CA in the lock message, so they
# are the names a CA uses rather than our table names.
FILING_TYPE_GSTR1 = "GSTR-1"
FILING_TYPE_GSTR3B = "GSTR-3B"
FILING_TYPE_GSTR5 = "GSTR-5"

# filings.status is CHECK-constrained to these (migration 001).
_FILED = "filed"

# `domain.gst.registrations.CASUAL`, kept as its value so this module stays free of that import; a test holds the two equal.
_CASUAL = "casual_taxable_person"

# Which obligations close a period when they are recorded as filed, and under
# which `filings.filing_type`. Keyed on the vocabulary BOTH calendars share —
# compliance_calendar.compliance_type and compliance_records.obligation_type
# both say "GSTR1" / "GSTR3B" — so the two doors that record a filing ask ONE
# map rather than keeping a copy each. Deliberately NOT every return: see
# NO_FILING_ROW_REASON. A GSTR-5 is a non-resident's GSTR-1 and GSTR-3B in one
# (CGST s.39(5)): it declares the month's supplies and its credit, so it closes
# the month as those two do (POST-A-966).
FILING_TYPE_FOR_RETURN = {
    "GSTR1":  FILING_TYPE_GSTR1,
    "GSTR3B": FILING_TYPE_GSTR3B,
    "GSTR5":  FILING_TYPE_GSTR5,
}

# Why a type can be marked filed on a calendar and still lock nothing. Said out
# loud, per type, and returned to the caller: a silent no-op here is the same
# defect in a new place — the CA has to be able to see that the tick did not
# close the period.
NO_FILING_ROW_REASON = {
    "GSTR9": ("GSTR-9 is the annual return. Furnishing it closes the CORRECTION "
              "WINDOW under §37(3)/§39(9)/§16(4) — see "
              "compliance_engine.correction_window_closes() — which is a "
              "different rule from the period lock. Recording it here would "
              "freeze a whole financial year's books."),
    "GSTR9C": ("GSTR-9C is the reconciliation statement that goes with the "
               "annual return GSTR-9. It closes no GST period; the correction "
               "window is what GSTR-9 itself closes."),
    "ITR":    "An income-tax return is not a GST period; the GST period lock does not apply.",
    # All the quarterly statements, because the calendar generates all of them
    # (TDS-12 added 24Q) and this map exists to say it PER TYPE — a generic
    # sentence about GST returns is a worse answer than the specific one.
    "TDS24Q": "A TDS return is not a GST period; the GST period lock does not apply.",
    "TDS26Q": "A TDS return is not a GST period; the GST period lock does not apply.",
    "TDS27Q": "A TDS return is not a GST period; the GST period lock does not apply.",
    "TDS27EQ": "A TCS return is not a GST period; the GST period lock does not apply.",
}
NO_FILING_ROW_DEFAULT = (
    "public.filings records GST returns of supplies (GSTR-1, GSTR-3B and GSTR-5). "
    "This obligation is tracked on the calendar but closes no GST period."
)


def not_recorded_reason(obligation_type: str) -> str:
    """Why an obligation of this type recorded no `filings` row."""
    return NO_FILING_ROW_REASON.get(obligation_type, NO_FILING_ROW_DEFAULT)


# The `filings.filing_type` values whose DATE is asked for and never assumed:
# the returns of supplies, the ones that close a period. Derived from
# FILING_TYPE_FOR_RETURN so the set of returns that lock and the set whose date
# is required cannot drift apart.
FILING_TYPES_THAT_LOCK_A_PERIOD = frozenset(FILING_TYPE_FOR_RETURN.values())


def earliest_filing_day(filing_type: str, start: str, end: str, registrations: Iterable = ()) -> str:
    """The first day (YYYY-MM-DD) a GSTR-1 or GSTR-3B for the period `start` to `end` could have been filed on the portal.

    THE RULE AND ITS TWO EXCEPTIONS ARE GSTN'S (read 24-12-2026, POST-A-732)
        GSTR-1 FAQs, question 41: "A taxpayer cannot file Form GSTR-1 before the end of the current tax period. However,
        following are the exceptions to this rule: a. Casual Taxpayers after the closure of their business can file Form
        GSTR-1 before the end of the current tax period b. A taxpayer who has applied for cancellation of registration will
        be allowed to file Form GSTR-1 after confirmation of receipt of the application before the end of the current tax
        period." GSTR-3B FAQs, Cancellation and Revocation Scenarios: a quarterly filer whose registration is cancelled in a
        month of the quarter files "in the same month" and not at the quarter's end ("If your registration gets cancelled
        or suspended during the month of October, you will be required to file Form GSTR-3B for October in November
        itself").

    WHAT WAS WRONG
        Every door refused a date before the period's end outright, so the final GSTR-1 of a registration being cancelled,
        or of a casual taxable person, and the GSTR-3B of a quarterly registration cancelled in the first or second month
        of its quarter (whose period here is the whole quarter), could not be recorded on the day they were filed.

    WHAT IS HELD, AND SO WHAT THIS CAN TELL
        A registration's type and the day it ended (`effective_to`). So: a GSTR-1 of a CASUAL registration, or of one whose
        recorded end falls inside the period, is judged against the period's START (the texts give no later day that could
        be worked out here: the application's date is not held); a GSTR-3B of a registration that ended inside the period is
        judged against the end of the MONTH it ended in, which is the period's own end for a monthly filer. Any other return
        keeps the period's end. No registration given (mock mode, a read that failed) is the ordinary rule, which refuses
        more and never less.
        A GSTR-5 IS DUE WITHIN SEVEN DAYS OF A NON-RESIDENT'S LAST DAY (CGST s.39(5)), which can fall before the month is out, so
        one is judged against the day the registration ended.
    """
    start, end = str(start)[:10], str(end)[:10]
    floor = end
    for r in registrations or ():
        ended = str(getattr(r, "effective_to", None) or "")[:10]
        ended_inside = len(ended) == 10 and start <= ended <= end
        if filing_type == FILING_TYPE_GSTR1:
            if ended_inside or getattr(r, "registration_type", None) == _CASUAL:
                floor = min(floor, start)
        elif filing_type == FILING_TYPE_GSTR3B and ended_inside:
            y, m = int(ended[:4]), int(ended[5:7])
            floor = min(floor, date(y, m, calendar.monthrange(y, m)[1]).isoformat())
        elif filing_type == FILING_TYPE_GSTR5 and ended_inside:
            floor = min(floor, ended)
    return floor


def registrations_of(db, firm_id: str, client_id: str) -> list:
    """The client's GST registrations for `earliest_filing_day`, or [] where they cannot be read (no database, no client,
    a failed read): the ordinary rule then stands. The compliance calendar's obligation is the CLIENT's and names no
    registration, so every one the client holds is handed over, the way its documents are not split by registration."""
    if not db or not firm_id or not client_id:
        return []
    try:
        from services import client_gst_registration_service as regs  # lazy: it imports the routers' HTTP types
        return list(regs.held(db, firm_id, client_id))
    except Exception as e:  # noqa: BLE001 — an unreadable registration list must not stop a filing being recorded; the ordinary rule applies
        _logger.warning("registrations for client %s could not be read to judge a filing date: %s", client_id, e)
        return []


class FiledDateRefused(ValidationError):
    """The date a GSTR-1 or GSTR-3B was filed on is missing, malformed, in the
    future or before the period it declares ended.

    A `ValidationError` on field `filed_date`, so a router that already maps
    that to a 422 (the compliance obligation door) treats this identically;
    `sentence` is the text alone, for a router that answers a refusal in its
    own envelope and does not want the "Validation error on filed_date:"
    prefix in front of a CA."""

    def __init__(self, sentence: str):
        super().__init__("filed_date", sentence)
        self.sentence = sentence


def checked_filed_date(
    filing_type: str, filed_date: Optional[str], *, period: str = "",
    bounds: Optional[tuple[str, str]] = None, frequency: Optional[str] = None,
    registrations: Iterable = (),
) -> str:
    """The date a GSTR-1 or GSTR-3B was filed on, as the CA stated it, or a
    `FiledDateRefused` saying what is wrong with it.

    WHAT WAS WRONG (PRE-A-007)
        `record_filing` did `filed_date = filed_date or ist_today()`, and the
        two GST workspace screens sent none. `filings.filed_date` is what
        `journal_period_lock_reason` quotes in its lock message and what the
        s.37(3)/39(9)/16(4) correction window is measured from, so a return
        filed on the portal on the 11th and recorded here on the 14th was
        stamped the 14th: a date the software made up, because nobody typed
        one, presented as a fact about the portal. The compliance door
        (`domain/compliance_record_service._filed_date_for`, gst-27) has
        required it since; this is the same rule for the workspace doors.

    The date is required, a real YYYY-MM-DD, not in the future (IST) — all
    three through `clean_filed_date`, the one function the other two doors ask —
    and not before the period it declares has ended: a June GSTR-3B cannot have
    been filed in May. The period is the registration's own when `bounds` or
    `frequency` say so, so a QRMP quarter is judged on the QUARTER's end
    (Rule 61A with the proviso to CGST s.39(1)); a period that cannot be read is
    not judged here, and building the row refuses it as it always did. Where
    `registrations` shows one of GSTN's exceptions (a casual taxable person, a
    registration that ended inside the period) the day it is judged against is
    `earliest_filing_day`'s, which says what was read.

    Asked BEFORE any write by every caller: a refusal after the return's status
    has moved leaves it Filed and unlocked, which is the defect this exists to
    stop."""
    from domain.compliance_record_service import clean_filed_date  # lazy: see its imports
    if not str(filed_date or "").strip():
        raise FiledDateRefused(
            f"Say the date this {filing_type} was filed on the portal. Recording it "
            f"closes the period for new entries, and the lock message quotes the "
            f"date — so it is asked for, not assumed.")
    try:
        filed = clean_filed_date(filed_date)
    except ValueError as e:
        raise FiledDateRefused(str(e)) from None
    try:
        _start, end = bounds if bounds else period_bounds(period, frequency)
    except ValueError:
        return filed
    if filed < str(end)[:10] and filed < earliest_filing_day(filing_type, _start, end, registrations):
        raise FiledDateRefused(
            f"A return cannot have been filed on {day_text(filed)}, before the period it "
            f"declares ended on {day_text(end)}.{earlier_only_for(filing_type, str(_start)[:10], str(end)[:10])}")
    return filed


def earlier_only_for(filing_type: str, start: str, end: str) -> str:
    """GSTN's two exceptions, for whoever is refused (POST-A-851): `earliest_filing_day` applies them where the registration is recorded as one, so what
    is missing is the record. A monthly GSTR-3B has neither."""
    if filing_type == FILING_TYPE_GSTR1:
        return (" The portal allows it earlier only for a casual taxable person and for a registration being cancelled. If this is one, record it first: "
                "the registration's type on GST > Registrations, or the day the registration ended.")
    if filing_type == FILING_TYPE_GSTR3B and start and start[5:7] != end[5:7]:
        return (" A registration cancelled inside the quarter files earlier, for the month it ended in. If this is one, record the day the registration "
                "ended first.")
    if filing_type == FILING_TYPE_GSTR5:
        return " A registration that ended inside the month files earlier. If this one did, record the day it ended first."
    return ""


def record_obligation_filing(
    db, *, record: dict, filed_date: str, arn: Optional[str] = None,
) -> Optional[dict]:
    """Record the filing an OBLIGATION stands for, if it is a GST return of
    supplies — and return the `filings` row, or None if this obligation closes
    no period.

    The window is the obligation's OWN `period_start`/`period_end`, never a
    month derived from them: a QRMP client's GSTR-1 obligation covers a quarter
    and locking only its first month would leave two filed months editable
    (GST-11). Both bounds or no row — `compliance_records` has them NOT NULL, so
    a missing one cannot happen against the real schema, but `record_filing`
    would otherwise fall back to `period_bounds("")` and raise ValueError,
    turning a malformed row into a 500 instead of a stated reason.

    The key is `obligation_type` — `compliance_type` on this table is the
    family ("GST"), not the return.
    """
    filing_type = FILING_TYPE_FOR_RETURN.get(str(record.get("obligation_type") or ""))
    start = str(record.get("period_start") or "")[:10]
    end = str(record.get("period_end") or "")[:10]
    if not filing_type or len(start) != 10 or len(end) != 10:
        return None
    return record_filing(
        db, firm_id=record.get("firm_id") or "", client_id=record.get("client_id") or "",
        filing_type=filing_type, period=f"{start[5:7]}{start[0:4]}",
        filed_date=filed_date, arn=arn, bounds=(start, end),
        registrations=registrations_of(db, record.get("firm_id") or "", record.get("client_id") or ""),
    )


def period_bounds(period: str, frequency: Optional[str] = None) -> tuple[str, str]:
    """'MMYYYY' → (first_iso, last_iso) of the period the return covered.

    The lock asks `date BETWEEN period_start AND period_end`, so these are the
    two values that decide which entries a filed return freezes.

    A MONTH unless the registration is on QRMP (Rule 61A with the proviso to
    CGST s.39(1)), in which case it is the QUARTER — the return really did
    cover three months, and locking one of them leaves the other two editable
    after a return declaring them has been filed (GST-11).

    It delegates to `domain/gst/return_period`, which is a leaf domain module
    with no database handle, rather than to `gst_return_service._period_bounds`
    — importing the return ENGINE from a module the router imports would drag
    the ledger reader in with it, which is the reason the duplicate existed in
    the first place. There is no second statement of the rule now, only a
    second door onto it.
    """
    return return_period.bounds(period, frequency)


def build_filings_row(
    *, firm_id: str, client_id: str, filing_type: str, period: str,
    filed_date: str, arn: Optional[str] = None,
    tax_payable_paise: Optional[int] = None, summary: Optional[dict] = None,
    bounds: Optional[tuple[str, str]] = None,
    frequency: Optional[str] = None,
) -> dict:
    """The `filings` row for a submitted return.

    Every field here is load-bearing for journal_period_lock_reason, which
    matches on:

        client_id = p_client
        AND deleted_at IS NULL
        AND filed_date IS NOT NULL
        AND p_date BETWEEN period_start AND period_end

    A row missing filed_date, or with the period bounds wrong, is a row the lock
    silently skips — so this is kept in one place and asserted against that
    predicate in the tests rather than being assembled at each call site.

    filed_by is deliberately left unset: the column references team_members(id)
    (migration 001) and the actor we have is a users.id, which would either
    violate the FK or record the wrong person.
    """
    # TWO WAYS TO SAY THE SAME THING, FOR TWO CALLERS THAT HOLD DIFFERENT
    # FACTS, and `bounds` wins where both are given.
    #
    # `bounds` is a window somebody RECORDED: the compliance calendar stores a
    # QRMP obligation's real start and end, and deriving a month from it would
    # write a filings row covering April when the return filed covered April to
    # June — under-locking two of the three months, silently.
    #
    # `frequency` is the REGISTRATION's, for the workspace path, which holds
    # `gstr1_returns.period` and the GSTIN it was filed under and no window at
    # all. It derives the same quarter through the one authority rather than
    # the router doing the arithmetic (GST-11).
    #
    # `bounds` wins because it is a recorded fact and the frequency is only the
    # rule for deriving one; if a caller has both and they disagree, what the
    # obligation says the return covered is the answer.
    start, end = bounds if bounds else period_bounds(period, frequency)
    row: dict[str, Any] = {
        "firm_id": firm_id,
        "client_id": client_id,
        "filing_type": filing_type,
        "period_start": start,
        "period_end": end,
        "filed_date": filed_date,
        "status": _FILED,
    }
    if arn:
        row["acknowledgement_number"] = arn
    if tax_payable_paise is not None:
        row["tax_payable_paise"] = int(tax_payable_paise)
    if summary is not None:
        row["filing_data"] = summary
    return row


def _filings_db(request_db):
    """The client `filings` is written with: the privileged one where there is one, the caller's own where there is no other
    (mock mode, a test double), and None staying None. The same shape as `year_lock_service._lock_table_db`, for the same
    reason: the table is a lock's evidence, and a signed-in session may not write it."""
    if not request_db:
        return request_db
    from core import db_provider
    return db_provider.service_db_or_none() or request_db


def record_filing(
    db, *, firm_id: str, client_id: str, filing_type: str, period: str,
    filed_date: Optional[str] = None, arn: Optional[str] = None,
    tax_payable_paise: Optional[int] = None, summary: Optional[dict] = None,
    bounds: Optional[tuple[str, str]] = None,
    frequency: Optional[str] = None,
    registrations: Iterable = (),
) -> dict:
    """Write (or refresh) the `filings` row for a submitted return.

    Idempotent on (client_id, filing_type, period): `filings` has no unique
    constraint over those, so marking the same return submitted twice would
    otherwise leave two rows claiming the same period. The lock takes the
    earliest filed_date of whatever it finds, so duplicates are not fatal — but
    two rows for one filing is a lie about the world, and the CA reads this
    table.

    For a GSTR-1 or GSTR-3B `filed_date` is REQUIRED and is never defaulted:
    a missing, malformed, future or pre-period date raises `FiledDateRefused`
    (PRE-A-007). A caller that must not fail after it has moved a status asks
    `checked_filed_date` first. Any other filing type keeps today's behaviour.
    """
    if filing_type in FILING_TYPES_THAT_LOCK_A_PERIOD:
        # CGST s.37(3)/39(9): the date is the CA's statement of when the return
        # reached the portal and is NEVER defaulted to today. See
        # checked_filed_date.
        filed = checked_filed_date(
            filing_type, filed_date, period=period, bounds=bounds,
            frequency=frequency, registrations=registrations)
    else:
        # Any other filing type closes no period and the date is a convenience.
        filed = filed_date or ist_today().isoformat()
    row = build_filings_row(
        firm_id=firm_id, client_id=client_id, filing_type=filing_type,
        period=period, filed_date=filed,
        arn=arn, tax_payable_paise=tax_payable_paise, summary=summary,
        bounds=bounds, frequency=frequency,
    )
    # `filings` IS WRITTEN WITH THE PRIVILEGED CLIENT (ledger POST-A-319; a migration that follows takes the signed-in write away). The period lock reads this table, so
    # a row any assigned member could delete or rewrite was a lock any assigned member could lift: the signed-in role holds no
    # write on it now. The routes that call this (the GST workspace's mark-filed, the obligation path and the compliance
    # record) have already checked the role and the client; the one fact the row policy used to ask on top, that the client is
    # THIS firm's, is asked here when the client is a privileged one (with one client for both there is nothing the row policy
    # supplied that this swap took away, and the statements below name the firm and the client themselves).
    request_db = db
    db = _filings_db(db)
    if db is not request_db:
        owned = (db.table("clients").select("id").eq("id", client_id).eq("firm_id", firm_id).limit(1).execute().data) or []
        if not owned:
            raise ValidationError("client_id", "This client is not one of the firm's, so no filing is recorded for it.")
    # The lookup deliberately does NOT filter on `deleted_at`: until the signed-in write is taken away any assigned member can soft-delete a
    # filing over PostgREST, and `period_lock_reason` reads only live rows, so a soft-deleted row for this return is the lock a
    # member lifted. Recording the return again REVIVES it (`deleted_at` is written back to null) instead of updating a row that
    # stays invisible to the lock while the screen says the period is locked.
    existing = (db.table("filings").select("id, deleted_at")
                .eq("firm_id", firm_id)
                .eq("client_id", client_id)
                .eq("filing_type", filing_type)
                .eq("period_start", row["period_start"])
                .eq("period_end", row["period_end"])
                .limit(50).execute().data) or []
    # A live row first: when a soft-deleted twin and a live row both match (this table has no unique key, see the docstring),
    # refreshing the dead one would leave two live rows claiming the period.
    existing = sorted(existing, key=lambda r: r.get("deleted_at") is not None)
    if existing:
        (db.table("filings").update({**row, "deleted_at": None})
         .eq("id", existing[0]["id"]).eq("firm_id", firm_id).eq("client_id", client_id).execute())
        row["id"] = existing[0]["id"]
    else:
        db.table("filings").insert(row).execute()
    return row


def stated_filed_date(
    db, firm_id: str, client_id: str, filing_type: str, period_first_day: str, *,
    arn: Optional[str] = None,
    client_holds_several: Optional[Callable[[], bool]] = None,
) -> Optional[str]:
    """The date the CA STATED a return reached the portal (`filings.filed_date`), or None.

    A return row's `submitted_at` is the instant somebody pressed the button here,
    which for a return recorded after the fact (every migrated client's first
    months, and any return recorded the next morning) is not the day it was filed.
    The two were shown as one: a screen said "Tied to the filed GSTR-1 (ARN …
    2026-10-19)" about a November 2025 return that was filed on 11 December, and
    the slice of a UTC timestamp is the wrong calendar day for five and a half
    hours of every Indian night besides.

    Read the way the period lock reads it (`period_start <= day <= period_end`, not
    deleted, a date present), so a quarter's single filing answers for each of its
    months, and the EARLIEST date wins as it does there.

    WHICH REGISTRATION'S DATE IT IS. `filings` has no GSTIN: `record_filing` finds
    its row by (client, type, period window) and UPDATES it, so a client with two
    registrations has ONE row per period holding whichever was recorded last, with
    that return's ARN. A date is therefore stated only when it can be tied to THIS
    return: a row carrying the return's own ARN, or else a client that holds one
    registration (`client_holds_several` is asked only then, and only when needed;
    a failure to ask is "several"). Anything else is None, and the caller says
    "recorded" rather than print another registration's date next to this one's ARN.
    None also means no filing row states a date.
    """
    try:
        day = date.fromisoformat(str(period_first_day or "")[:10]).isoformat()
    except ValueError:
        # No readable first day: nothing can be tied to this return, so no date is stated (docstring).
        return None
    try:
        rows = (db.table("filings").select("filed_date, acknowledgement_number")
                .eq("firm_id", firm_id).eq("client_id", client_id)
                .eq("filing_type", filing_type)
                .is_("deleted_at", "null").not_.is_("filed_date", "null")
                .lte("period_start", day).gte("period_end", day)
                .order("filed_date").limit(10).execute().data) or []
    except Exception as exc:                                    # noqa: BLE001
        # A screen that cannot read the stated date still has the recording
        # time to show, labelled as that; it must not lose the whole answer.
        capture_soft_failure(exc, operation="gst_filing.stated_filed_date",
                             firm_id=firm_id, client_id=client_id)
        return None
    rows = [r for r in rows if r.get("filed_date")]
    if not rows:
        return None
    own = [r for r in rows if arn and r.get("acknowledgement_number") == arn]
    if own:
        return str(own[0]["filed_date"])[:10]
    try:
        several = True if client_holds_several is None else bool(client_holds_several())
    except Exception as exc:                                    # noqa: BLE001
        capture_soft_failure(exc, operation="gst_filing.stated_filed_date.registrations",
                             firm_id=firm_id, client_id=client_id)
        several = True
    return None if several else str(rows[0]["filed_date"])[:10]


def return_status_patch(
    status: str, *, actor_id: Optional[str] = None, arn: Optional[str] = None,
    now_iso: str,
) -> dict:
    """The columns a status change should write on the return row itself.

    Before this, a status change wrote `status` and nothing else, leaving the
    timestamps and the approver NULL on every return ever filed. Rule 3(1)-style
    reasoning applies to a tax return too: an approval with no approver and no
    time recorded is not much of an approval.
    """
    patch: dict = {"status": status}
    if status == "validated":
        patch["validated_at"] = now_iso
    elif status == "ca_approved":
        patch["ca_approved_at"] = now_iso
        if actor_id:
            patch["ca_approved_by"] = actor_id
    elif status == "submitted":
        patch["submitted_at"] = now_iso
        # A return can go straight from validated to submitted; the CA who
        # confirmed the submit IS the approver, and leaving the column NULL
        # because the intermediate step was skipped would lose that.
        patch["ca_approved_at"] = now_iso
        if actor_id:
            patch["ca_approved_by"] = actor_id
        if arn:
            patch["arn"] = arn
    return patch

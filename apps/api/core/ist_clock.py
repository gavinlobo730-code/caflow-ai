"""
Single source of truth for "the current date/time in India" (IST, UTC+5:30).

This backend has no server-level timezone pinning — it deploys on a plain
python:3.11-slim container (see Dockerfile), which defaults to UTC. Any
business-relevant "today" resolved via a bare `date.today()` or
`datetime.now(timezone.utc)` silently disagrees with the true IST calendar
date for the ~5.5 hours daily where IST has already crossed into a new day
but UTC has not (IST 00:00-05:29 = UTC 18:30-23:59 the previous day). For
statutory dates (invoice/receipt/journal dates, financial-year boundaries),
that disagreement can misfile a real transaction into the wrong FY.

Use ist_today() / ist_now() anywhere "today" needs to reflect the CA's actual
calendar day, not the server's. Mirrors the IST-aware pattern already used
correctly in jobs/scheduler.py (BackgroundScheduler(timezone="Asia/Kolkata"),
_compute_next_run, _past_scheduled_hour).
"""
import calendar
import re
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

IST = ZoneInfo("Asia/Kolkata")


def ist_now() -> datetime:
    """The current instant, expressed in IST (timezone-aware)."""
    return datetime.now(IST)


def ist_today() -> date:
    """The current calendar date in IST — the safe replacement for a bare
    date.today() / datetime.now(timezone.utc).date() wherever the result
    represents a CA's "today", not a server log timestamp."""
    return ist_now().date()


def fy_bounds(fy_label: str) -> tuple[str, str]:
    """('2026-04-01', '2027-03-31') for '2026-27'.

    Pure: raises ValueError for anything that is not a financial-year label. The
    API layer turns that into a 422 (services/ratio_analysis_service.fy_bounds);
    the domain layer needs the dates without knowing what HTTP is.

    The Indian financial year runs 1 April to 31 March, so both bounds are month
    boundaries — which is what lets a whole year be read from the monthly
    passbook buckets with no partial edge month.
    """
    try:
        start_year = int(str(fy_label).split("-")[0])
    except (ValueError, IndexError, AttributeError) as _cause:
        raise ValueError(f"fy must look like '2026-27', got {fy_label!r}") from _cause
    if not (1900 <= start_year <= 2999):
        raise ValueError(f"fy must look like '2026-27', got {fy_label!r}")
    return f"{start_year}-04-01", f"{start_year + 1}-03-31"


def fy_quarters(fy_label: str) -> list[tuple[str, str, str]]:
    """The four quarters of an Indian financial year as
    (label, start_iso, end_iso), Q1 first.

    Derived from `fy_bounds` rather than restating April, so a change to what a
    financial year IS cannot leave the quarters describing the old one.

    Every bound is a MONTH boundary — 1 Apr / 30 Jun, 1 Jul / 30 Sep, and so on
    — which is the property the callers depend on: a whole-month window can be
    answered exactly from `account_period_balances`, with no partial edge month
    to replay. Do not add a "quarter to date" variant here; that window is not
    month-aligned and needs the reporting engine's edge-month path.
    """
    start_iso, _ = fy_bounds(fy_label)
    y = int(start_iso[:4])
    return [
        ("Q1", f"{y}-04-01", f"{y}-06-30"),
        ("Q2", f"{y}-07-01", f"{y}-09-30"),
        ("Q3", f"{y}-10-01", f"{y}-12-31"),
        ("Q4", f"{y + 1}-01-01", f"{y + 1}-03-31"),
    ]


_FY_LABEL = re.compile(r"^\s*(\d{4})\s*[-/]\s*(\d{2}|\d{4})\s*$")


def normalise_fy_label(fy_label, *, field: str = "financial year") -> str:
    """'2026-27' from anything that unambiguously means that financial year.

    WHY THIS IS STRICTER THAN fy_bounds
        fy_bounds reads the FIRST part and ignores the rest, because the
        second half of the label carries no information the first does not.
        That is right for a domain function whose caller already knows the
        label is a label. It is wrong at an API boundary, where the string
        came off the wire: '2026', '2026-2027', '2026-28' and '2026-99' all
        parse to FY 2026-27 there, and the last two mean the caller and the
        system disagree about which year is being generated. Obligations are
        due dates a CA plans around; generating the wrong year's silently is
        worse than refusing.

    Accepts YYYY-YY and YYYY-YYYY (a CA writes both), canonicalises to
    YYYY-YY, and REFUSES anything else — including a second half that does
    not follow the first, which is the near-miss a bare prefix parse cannot
    see. Raises ValueError; the API layer turns that into a 422.
    """
    match = _FY_LABEL.match(str(fy_label or ""))
    if not match:
        raise ValueError(f"{field} must look like '2026-27', got {fy_label!r}")
    start = int(match.group(1))
    if not (1900 <= start <= 2999):
        raise ValueError(f"{field} must look like '2026-27', got {fy_label!r}")
    tail = match.group(2)
    expected = str(start + 1) if len(tail) == 4 else str(start + 1)[2:]
    if tail != expected:
        raise ValueError(
            f"{field} {fy_label!r} is not a financial year: the Indian FY runs "
            f"1 April to 31 March, so {start} pairs with "
            f"{str(start + 1)[2:]}, not {tail}.")
    return f"{start}-{str(start + 1)[2:]}"

def preceding_fy(fy_label: str) -> str:
    """'2025-26' for '2026-27'."""
    start_year = int(str(fy_label).split("-")[0]) - 1
    return f"{start_year}-{str(start_year + 1)[2:]}"


def assessment_year_for(fy_label) -> "str | None":
    """The assessment year a financial year is assessed in: '2026-27' for FY
    '2025-26'.

    IT Act s.2(9) defines the assessment year as the twelve months starting
    1 April each year, and s.3 makes the previous year the financial year
    immediately preceding it — so AY = FY + 1, always. The two are written the
    same way ('2026-27'), which is exactly why a pair of them can disagree
    without either looking wrong: FY 2025-26 beside AY 2027-28 passes every
    shape check there is, and a return prepared on it is filed for the wrong
    year.

    WHY IT LIVES HERE AND NOT IN THE ITR ENGINE. It began as
    `itr_engine._assessment_year_for`, used only to age brought-forward losses.
    The request models that carry BOTH labels (a filing, a computation
    snapshot) need the same answer to refuse a mismatched pair, and a second
    copy of "+1" at the API boundary is a second place for it to drift — so it
    sits beside `normalise_fy_label`, which is the other half of that boundary.

    Deliberately as lenient as `fy_bounds`: it reads the first four digits and
    ignores the rest, because its callers have already validated the label
    (or, in the engine, want None rather than an exception). A label it cannot
    read at all gives None, never a guess.
    """
    text = str(fy_label or "").strip()
    if len(text) < 4 or not text[:4].isdigit():
        return None
    start = int(text[:4]) + 1
    return f"{start}-{str(start + 1)[2:]}"


def ist_date_of(instant) -> "date | None":
    """The Indian calendar day an INSTANT falls on: a datetime, or an ISO timestamp string such as PostgREST returns
    for a `timestamptz` (`2026-03-31T20:10:00+00:00`, a trailing `Z`, or a naive one, which is read as UTC because that
    is what the database stores). A `date` passes through unchanged (it is already a day). None for anything else, and
    for a stamp too close to the ends of the calendar to convert.

    This is the other half of `ist_today()`: a stored stamp's first ten characters are the UTC day, and between 18:30
    and 24:00 UTC that is the day BEFORE the one in India, so comparing them with `ist_today()` is wrong for those five and
    a half hours. Convert the stamp, never the question.

    NAIVE VALUES ARE READ OPPOSITE WAYS BY THE TWO HELPERS HERE, ON PURPOSE: this one is for STORED INSTANTS, so a naive
    datetime is UTC; `_as_ist_date` is for DOCUMENT dates, where a naive datetime is already the Indian day."""
    if instant is None or instant == "":
        return None
    if isinstance(instant, str):
        try:
            instant = datetime.fromisoformat(instant.strip().replace("Z", "+00:00"))
        except ValueError:
            # Not a timestamp. A timestamptz column always reads back as ISO text, so a stored instant never lands here: this is an absent value or a
            # hand-built one, and None says there is no instant.
            return None
    if not isinstance(instant, datetime):
        return instant if isinstance(instant, date) else None
    if instant.tzinfo is None:
        instant = instant.replace(tzinfo=timezone.utc)
    try:
        return instant.astimezone(IST).date()
    except OverflowError:                                  # 9999-12-31T23:00Z has no Indian day inside the calendar
        return None


def ist_day_iso(stamp, default: str = "") -> str:
    """The Indian calendar day of a stored instant as `YYYY-MM-DD`, or `default` when there is none. For display (a PDF that
    prints the day something was approved) and for an export column: `str(stamp)[:10]` is the UTC day, which between 18:30
    and 24:00 UTC is the day BEFORE the one in India."""
    day = ist_date_of(stamp)
    return day.isoformat() if day else default


def portal_day(value) -> "date | None":
    """The Indian calendar day a PORTAL PRINTED, read from what a person typed or pasted (POST-A-251).

    The e-invoice acknowledgement date and an e-way bill's date and valid-upto are days the IRP and the NIC portal print in Indian
    wall-clock time, and the screens send a bare date. Anything longer is read the way the portal prints it: a value with NO offset is
    already Indian wall-clock and its date part is the day, which is the OPPOSITE of `ist_date_of` (that one reads a naive STORED
    instant as UTC); a value WITH an offset is an instant and is converted to the Indian day. None when nothing readable.

    The doors store this day, as a bare date, so the column holds midnight UTC, whose first ten characters, whose Indian day and whose
    typed day are one and the same, and no reader has to guess which of the two meanings the column carries."""
    if value is None or value == "":
        return None
    if isinstance(value, str):
        try:
            value = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
        except ValueError:
            # Not a timestamp. A timestamptz column always reads back as ISO text, so a stored instant never lands here: this is an absent value or a
            # hand-built one, and None says there is no instant.
            return None
    if isinstance(value, datetime):
        if value.tzinfo is None:
            return value.date()
        try:
            return value.astimezone(IST).date()
        except OverflowError:
            # An instant at the very edge of the calendar cannot be moved to the Indian zone: no day, rather than a wrong one.
            return None
    return value if isinstance(value, date) else None


def stored_portal_day(day: str) -> str:
    """A day `portal_day` read, written out as what its timestamptz column holds for it: midnight UTC of that day. A value that already carries its time
    is kept as it is."""
    return day if "T" in day else f"{day}T00:00:00+00:00"


def ist_day_window(date_from, date_to) -> tuple["str | None", "str | None"]:
    """The instants that bound a range of INDIAN days, as `(start, end)` for `.gte(col, start).lt(col, end)`.

    `start` is midnight IST at the beginning of `date_from`; `end` is midnight IST at the END of `date_to` (the start of the
    day after it) and is EXCLUSIVE. Either is None when its date is. A range of days a person typed means the Indian days: a
    time entry started at 01:40 IST on 1 April is stored as 31 March 20:10 UTC and belongs to April, which
    `started_at >= 'YYYY-MM-01T00:00:00Z'` puts in March (and `<= 'YYYY-MM-30T23:59:59Z'` drops the last second of a day).
    The offset is written out (`+05:30`) so the database does the conversion and no Python clock is read."""
    start = f"{_as_ist_date(date_from).isoformat()}T00:00:00+05:30" if date_from else None
    end = (f"{(_as_ist_date(date_to) + timedelta(days=1)).isoformat()}T00:00:00+05:30" if date_to else None)
    return start, end


def in_ist_window(stamp, date_from, date_to) -> bool:
    """Whether the Indian day of `stamp` lies in `date_from..date_to` inclusive (either end open when None). The in-memory twin
    of `ist_day_window`, for the mock path and for rows already fetched; a stamp with no readable day is outside any range."""
    day = ist_date_of(stamp)
    if day is None:
        return False
    if date_from and day < _as_ist_date(date_from):
        return False
    if date_to and day > _as_ist_date(date_to):
        return False
    return True


def _as_ist_date(d=None) -> date:
    """A date, a datetime, an ISO date string, or None for today in IST.

    Accepting the string is deliberate: every document date in this codebase
    arrives from PostgREST or a request body as `'2026-03-31'`, and a caller
    that has to convert first is a caller that can forget to — which is how the
    financial year came to be read off the clock instead of the document
    (SALES-24).

    A naive datetime is taken to BE the Indian day. For a stored instant, where a naive value is UTC, use `ist_date_of`.

    A STRING WITH A TIME IS READ AS THE MOMENT IT NAMES (POST-A-094): one with a zone (`2026-03-31T20:10:00+00:00`, a trailing `Z`) is
    converted to India before its day is taken, so that stamp is 1 April and FY 2026-27; one with no zone is the Indian day, as a naive
    datetime is. It used to be cut to its first ten characters, the UTC day, which is a day behind India from 00:00 to 05:30 IST. Text
    that is neither a day nor a moment is a ValueError: the first ten characters of `2026-03-31junk` are not a reading of it."""
    if d is None:
        return ist_today()
    if isinstance(d, str):
        text = d.strip()
        if len(text) > 10:
            moment = datetime.fromisoformat(text.replace("Z", "+00:00"))
            return moment.astimezone(IST).date() if moment.tzinfo else moment.date()
        return date.fromisoformat(text)
    if isinstance(d, datetime):
        return d.astimezone(IST).date() if d.tzinfo else d.date()
    return d


def ist_fy_label(d=None) -> str:
    """Indian FY label ('YYYY-YY') for the given date, defaulting to the
    current IST calendar date. FY runs 1 April - 31 March. Consolidates what
    were previously independent, identical implementations in
    services/compliance_obligation_service.py and
    domain/income_tax/statutory_rates.py."""
    d = _as_ist_date(d)
    start = d.year if d.month >= 4 else d.year - 1
    return f"{start}-{str(start + 1)[2:]}"


def fy_code(d=None) -> str:
    """The FOUR-DIGIT financial-year code a document number carries: '2627' for
    FY 2026-27. Accepts a date, a datetime, an ISO date string, or None for
    today in IST.

    WHY IT TAKES A DATE (SALES-24). Six modules had a private `_current_fy()`
    reading `datetime.now(timezone.utc)`, and every one of them was used to
    build a document NUMBER — `RCPT-{fy}-0001`, `CN-{fy}-…`, `SDN-{fy}-…`,
    `PCN-{fy}-…`, `DN-{fy}-…`, `PP-{fy}-…` — while the document's own date sat
    on the line above. Year-end is when a CA keys the most documents: every
    March-dated receipt entered in April was numbered into NEXT year's series
    and sat out of order in the year it belongs to, discovered when the year's
    register was printed and the numbers did not run. The FY-lock and period
    checks used the document date correctly all along; only the number was
    wrong.

    And `timezone.utc` was the second defect in the same line. Between 00:00
    and 05:30 IST on 1 April the server is still on 31 March, so a document
    dated into the new year was numbered into the old one — the exact case
    core.ist_clock exists for.

    DERIVED FROM `ist_fy_label` rather than computed again, so the two
    spellings of one financial year cannot disagree.
    """
    label = ist_fy_label(d)          # '2026-27'
    return f"{label[2:4]}{label[5:7]}"


def month_end_date(period: str) -> str:
    """The last calendar day of a 'YYYY-MM' period, as an ISO date string.

    THE ACCOUNTING DATE OF A MONTHLY POSTING IS A PROPERTY OF THE PERIOD, NOT
    OF THE CLOCK. A payroll accrual for August belongs in August whether it is
    finalised on the 31st or a fortnight later, and `datetime.now(...).date()`
    puts it wherever the button was pressed — which for a UTC server between
    00:00 and 05:30 IST is the day before, and on 1 April is the wrong
    FINANCIAL YEAR.

    Lives here rather than in each caller because there were THREE hand-rolled
    copies of these two lines (fixed assets' depreciation date, the same
    service's own depreciation branch, and the 24Q's representative payment
    date) and payroll would have been a fourth. CLAUDE.md's rule is move it,
    do not copy it.

    Raises ValueError on anything that is not YYYY-MM. A caller that cannot
    name its period has no business choosing an accounting date for it, and
    the alternative — falling back to today — is the bug this replaces.
    """
    m = re.fullmatch(r"(\d{4})-(0[1-9]|1[0-2])", (period or "").strip())
    if not m:
        raise ValueError(f"period must look like '2026-08', got {period!r}")
    year, month = int(m.group(1)), int(m.group(2))
    return f"{year:04d}-{month:02d}-{calendar.monthrange(year, month)[1]:02d}"

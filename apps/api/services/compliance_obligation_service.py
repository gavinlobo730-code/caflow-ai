"""
Compliance Obligation orchestration (Phase 4.4).

The OPERATIONAL compliance layer — generation, assignment, escalation, dashboard,
and calendar projection — built strictly on top of what already exists:
  • Due dates           → services/compliance_engine.py (pure, statutory)
  • Obligation entity    → compliance_records (canonical, Decision 1) via compliance_records_repo
  • Lifecycle/transitions→ services/compliance_record_service.py (Decision 2; +Completed)
  • Engagements          → fee_engagements via engagement_repo (Decision 3)
  • Audit / timeline     → services/audit_service + services/timeline_service (Module H)

NOT a filing engine: it never submits anything, never touches GST/accounting/banking
schemas, and never emails clients (escalations are internal only). All money/date
logic is server-side; the pure helpers here are deterministic and unit-tested.
"""
from domain.entity_type import normalise_entity_type
from domain.day_text import day_text
from domain.practice.compliance_overdue import SETTLED, is_overdue, is_settled
from domain.tds import vocabulary
from domain.gst import registrations as _gst_types
from domain.income_tax import act_2025
import logging
import re
from calendar import month_name
from datetime import date, datetime, timezone, timedelta
from typing import Any, NamedTuple, Optional, Sequence

from fastapi import HTTPException

from core.brand import PRODUCT_NAME
from core.ist_clock import ist_today, ist_fy_label, fy_bounds, preceding_fy
from core.db_paging import fetch_all
from core.observability import capture_soft_failure
from core.ist_clock import fy_quarters as _fy_quarter_windows
from domain.compliance_names import OBLIGATION_NAMES
from domain.payroll import greater_chennai
from services import compliance_engine as ce
from repositories.compliance_records_repository import compliance_records_repo
from repositories.client_repository import client_repo
from repositories.engagement_repository import engagement_repo

_logger = logging.getLogger("caflow.compliance_ops")

# Engagement statuses whose obligations are actively generated/tracked.
# ONE definition, shared with `domain/billing/time_rate` — "the client's active
# engagement" decides which override a recorded hour bills under, and two sets
# would make it mean two things in one product.
from domain.billing.time_rate import ACTIVE_ENGAGEMENT_STATUSES as _ACTIVE_ENGAGEMENT_STATUSES
_OPEN_OBLIGATION = lambda s: not is_settled(s)  # noqa: E731

# GSTR1/GSTR3B/PMT06 are the three obligation types whose PERIOD SHAPE depends
# on the client's own GST filing frequency (Rule 61A) — a monthly and a
# quarterly obligation both start on the 1st of a month, but cover different
# periods. GSTR9 is deliberately excluded: _gst_obligations emits it "the same
# either way", so it never collides across a frequency switch and needs none
# of the reconciliation below.
_GST_FREQUENCY_SENSITIVE_TYPES = frozenset({"GSTR1", "GSTR3B", "PMT06"})
#: The GST returns whose set follows the client's registration type as well as its frequency (POST-B-099): a composition dealer
#: owes CMP-08 and GSTR-4 and none of GSTR-1, GSTR-3B, PMT-06 or GSTR-9 (CGST Rules 62(1) and 80(1)), and GSTR-9C follows the recorded
#: aggregate turnover (Rule 80(3)). A row of one of these that matches no current spec is reconciled the way a frequency switch's is.
_GST_PROFILE_SENSITIVE_TYPES = _GST_FREQUENCY_SENSITIVE_TYPES | frozenset({"GSTR9", "GSTR9C", "CMP08", "GSTR4"}) | frozenset(
    _gst_types.MONTHLY_RETURN_OF.values())

# The obligation types that are RETURNS — a document that declares a period
# and so cannot lawfully be filed before that period has ended. Read by
# services/compliance_record_service.update_record (apex-overview-practice-02):
# nothing checked that a return's own period_end had passed before a
# transition to "Filed" was accepted, so a June GSTR-3B could be marked filed
# in May.
#
# Deliberately EXCLUDES the PAYMENT types this same generator emits — PMT06
# (Rule 61A QRMP challan), the monthly non-salary TDS deposit and payroll's
# own salary deposit, and ADVANCE_TAX (§208's four instalments) — because
# those are lawfully, and routinely, paid *during* the period they belong to
# rather than after it closes. Folding them in here would refuse an ordinary
# 15 June advance-tax payment. ESI_FORM_8B is a return and is left out for the
# same reason: it is furnished "at such intervals as he may choose but at least
# once in every month" (reg. 38(3), POST-A-905), so within the month.
#
# The TDS quarterly statements keep their STABLE 1961-Act obligation_type
# (TDS24Q/TDS26Q/TDS27Q/TDS27EQ) across the 01-04-2026 vocabulary fork —
# domain/tds/vocabulary.py translates the FORM NUMBER (138/140/144/143) only
# at the display/filing boundary and this internal key is never rekeyed (see
# the comment beside `_spec("TDS24Q", ...)` above) — so no separate post-2026
# entries are needed here for the check to keep reaching a post-fork quarter.
RETURN_OBLIGATION_TYPES = frozenset({
    "GSTR1", "GSTR3B", "GSTR9", "GSTR9C", "CMP08", "GSTR4",
    "GSTR5", "GSTR6", "GSTR7", "GSTR8",
    "TDS24Q", "TDS26Q", "TDS27Q", "TDS27EQ",
    "ITR",
    "MCA_ADT1", "MCA_AOC4", "MCA_MGT7", "LLP_FORM_8", "LLP_FORM_11",
    "PT_MH_YEARLY_DEPOSIT", "PT_KA_RETURN", "PT_WB_RETURN", "PT_MP_RETURN", "PT_PB_RETURN", "LABOUR_ANNUAL_RETURN",
})


# ── Pure helpers (deterministic; no I/O) ─────────────────────────────────────

def fy_end_year(financial_year: str) -> int:
    """'2025-26' → 2026 (the calendar year in which 31 Mar falls)."""
    start = int(str(financial_year)[:4])
    return start + 1


def fy_months(financial_year: str) -> list[tuple[int, int]]:
    """The 12 (year, month) pairs of an Indian FY, Apr→Mar."""
    start = int(str(financial_year)[:4])
    out = [(start, m) for m in range(4, 13)] + [(start + 1, m) for m in range(1, 4)]
    return out


def _spec(obligation_type, compliance_type, period_label, period_start, period_end, due) -> dict:
    return {
        "obligation_type": obligation_type,
        "compliance_type": compliance_type,
        "period_label": period_label,
        "period_start": period_start if isinstance(period_start, str) else period_start.isoformat(),
        "period_end": period_end if isinstance(period_end, str) else period_end.isoformat(),
        "due_date": due if isinstance(due, str) else due.isoformat(),
    }


def fy_quarters(financial_year: str) -> list[tuple[int, int, int, int]]:
    """The four GST quarters of an Indian FY as (start_year, start_month,
    end_year, end_month): Apr-Jun, Jul-Sep, Oct-Dec, Jan-Mar.

    DERIVED from `core.ist_clock.fy_quarters`, not restated. This function used
    to carry the four windows as literals — `(start, 4, start, 6)` and so on —
    which is the one thing that module's own docstring says not to do: *derived
    from `fy_bounds` rather than restating April, so a change to what a
    financial year IS cannot leave the quarters describing the old one.* Two
    functions with the SAME NAME computing the same four windows from different
    premises is how they come to disagree, and this codebase already records
    that trap for `parseQuantity` against `quantityFromInput`.

    The SHAPE stays this one's own, which is why the duplicate is not simply
    deleted: `_gst_obligations` wants year and month NUMBERS to hand to
    `compliance_engine`'s due-date functions, and `ist_clock` answers in ISO
    dates because its other callers window a report with them. Converting here
    keeps one definition of WHICH months a quarter is and lets each caller have
    the shape it needs.
    """
    return [
        (int(start[:4]), int(start[5:7]), int(end[:4]), int(end[5:7]))
        for _label, start, end in _fy_quarter_windows(financial_year)
    ]


_QUARTER_LABEL = {4: "Q1 Apr-Jun", 7: "Q2 Jul-Sep", 10: "Q3 Oct-Dec", 1: "Q4 Jan-Mar"}


#: Rule 80(3) (stored, read 18-12-2026): a registered person "whose aggregate turnover during a financial year exceeds five crore
#: rupees, shall also furnish a self-certified reconciliation statement ... in FORM GSTR-9C along with the annual return".
GSTR9C_ABOVE_PAISE = 5_00_00_000_00


def gstr9c_owed(aggregate_turnover_paise: Optional[int]) -> Optional[bool]:
    """Whether GSTR-9C is owed for a year on its recorded aggregate turnover: None where none is recorded (the CA records it on
    GST > Registrations), never a guess."""
    if aggregate_turnover_paise is None:
        return None
    return int(aggregate_turnover_paise) > GSTR9C_ABOVE_PAISE


def _short_lived_until(kind: Optional[str], registered_from: Optional[date]) -> Optional[date]:
    """The last day a casual or a non-resident taxable person's registration can be live, or None for any other kind and where the day it
    took effect is not recorded (CGST s.27(1): ninety days, extendable by ninety)."""
    if kind not in _gst_types.SHORT_LIVED or registered_from is None:
        return None
    return registered_from + timedelta(days=_gst_types.SHORT_LIVED_FOR_AT_MOST_DAYS - 1)


def _other_monthly_returns(financial_year: str, kind: str, live_from: Optional[date] = None,
                           live_to: Optional[date] = None) -> list[dict]:
    """GSTR-5, 6, 7 or 8 for each month of the year the registration was live in (POST-A-852): each section gives a return "for every calendar
    month or part thereof". Nothing for a year before `ce.OTHER_GST_RETURNS_FROM_FY_START_YEAR`, whose dates are not all held."""
    form = _gst_types.MONTHLY_RETURN_OF.get(kind)
    if form is None or fy_end_year(financial_year) - 1 < ce.OTHER_GST_RETURNS_FROM_FY_START_YEAR:
        return []
    shown = OBLIGATION_NAMES[form]
    out = [_spec(form, "GST", f"{shown} {month_name[m]} {y}", date(y, m, 1), ce.last_day_of_month(y, m), ce.other_gst_return_due_date(form, y, m, live_to))
           for (y, m) in fy_months(financial_year)]
    ends = [d for d in (live_to, _short_lived_until(kind, live_from)) if d is not None]
    return [s for s in out if (live_from is None or s["period_end"] >= live_from.isoformat())
            and (not ends or s["period_start"] <= min(ends).isoformat())]


def _with_the_other_registrations(specs: list[dict], financial_year: str, others: Sequence[_gst_types.Registration]) -> list[dict]:
    """`specs`, and the monthly return of each ADDITIONAL registration that files GSTR-5, 6, 7 or 8. A company that distributes credit or
    deducts tax holds that registration beside its ordinary one, so the client's own type never says it. One row a month for each form: the
    calendar is the client's, and keys a row on the form and the month."""
    held = {(s["obligation_type"], s["period_start"]) for s in specs}
    out = list(specs)
    for r in others:
        for s in _other_monthly_returns(financial_year, r.registration_type, _day_or_none(r.effective_from), _day_or_none(r.effective_to)):
            if (s["obligation_type"], s["period_start"]) not in held:
                held.add((s["obligation_type"], s["period_start"]))
                out.append(s)
    return out


def _day_or_none(value) -> Optional[date]:
    try:
        return date.fromisoformat(str(value)[:10]) if value else None
    except ValueError:
        # Not a day: nothing is dropped for it, the way an unrecorded one drops nothing.
        return None


def other_gst_registrations(client_id: str, firm_id: Optional[str]) -> list[_gst_types.Registration]:
    """The client's additional GST registrations that file GSTR-5, 6, 7 or 8. A failed read generates as before, and is reported."""
    if not firm_id:
        return []
    try:
        from core.supabase_client import get_supabase
        from services import client_gst_registration_service as registrations
        return [r for r in registrations.held(get_supabase(), firm_id, client_id)
                if not r.is_primary and r.registration_type in _gst_types.MONTHLY_RETURN_OF]
    except Exception as exc:  # noqa: BLE001 - a missing registration must not stop the rest of the calendar
        capture_soft_failure(exc, operation="compliance.other_gst_registrations_unread", firm_id=firm_id, client_id=client_id)
        return []


def _gst_obligations(financial_year: str,
                     frequency: str = ce.MONTHLY,
                     state_code: Optional[str] = None,
                     registered_from: Optional[date] = None,
                     registration_type: Optional[str] = None,
                     owes_gstr9c: Optional[bool] = None,
                     registered_until: Optional[date] = None) -> list[dict]:
    """The GST obligations one client owes for one FY.

    A QRMP (quarterly) client owes a DIFFERENT SET, not the same set less
    often: four GSTR-1s and four GSTR-3Bs instead of twelve each, plus eight
    PMT-06 challans, because tax is still paid monthly under Rule 61A. Emitting
    twelve monthly returns for a quarterly filer would put eight deadlines in
    their calendar that do not exist, and omit the eight that do.

    IFF is deliberately NOT generated. It is optional — nothing is due if it is
    not used — and an obligation nobody owes, appearing every month, is how a
    compliance calendar stops being read.
    """
    fye = fy_end_year(financial_year)
    out: list[dict] = []

    # A COMPOSITION DEALER (POST-B-099): CGST Rules 62(1)(i) and (ii), a CMP-08 for each quarter and a GSTR-4 for the year; Rule
    # 80(1) leaves a person paying under section 10 out of GSTR-9, and Rules 59 to 61 (GSTR-1 and GSTR-3B) are for others.
    if (registration_type or "").strip().lower() == "composition":
        for (sy, sm, ey, em) in fy_quarters(financial_year):
            out.append(_spec("CMP08", "GST", f"CMP-08 {_QUARTER_LABEL[sm]} {ey}", date(sy, sm, 1), ce.last_day_of_month(ey, em),
                             ce.cmp08_due_date(ey, em)))
        out.append(_spec("GSTR4", "GST", f"GSTR-4 FY {financial_year}", date(fye - 1, 4, 1), date(fye, 3, 31),
                         ce.gstr4_due_date(fye)))
        return _while_registered(out, registered_from, registered_until)

    # A REGISTRATION THAT FILES ANOTHER RETURN OWES NONE OF THESE (POST-A-732, 24-12-2026). CGST s.37(1) and s.39(1) each begin
    # "Every registered person, other than an Input Service Distributor", "a non-resident taxable person" and a person paying
    # under s.10, s.51 or s.52, and s.44 leaves the same persons out of the annual return. Until then a client recorded as one
    # of them was given twelve GSTR-1s, twelve GSTR-3Bs and a GSTR-9 it does not owe. It is given the return it does owe
    # (GSTR-5, 6, 7 or 8) since POST-A-852.
    kind = (registration_type or "").strip().lower()
    if kind in _gst_types.OTHER_RETURN_FORMS:
        return _other_monthly_returns(financial_year, kind, registered_from, registered_until)

    if frequency == ce.QUARTERLY:
        for (sy, sm, ey, em) in fy_quarters(financial_year):
            ps = date(sy, sm, 1)
            pe = ce.last_day_of_month(ey, em)
            lbl = f"{_QUARTER_LABEL[sm]} {ey}"
            out.append(_spec("GSTR1", "GST", f"GSTR-1 {lbl}", ps, pe,
                             ce.gstr1_due_date(sy, sm, ce.QUARTERLY)))
            out.append(_spec("GSTR3B", "GST", f"GSTR-3B {lbl}", ps, pe,
                             ce.gstr3b_due_date(sy, sm, ce.QUARTERLY, state_code)))
        # Rule 61A — months 1 and 2 of each quarter are paid by challan.
        for (y, m) in fy_months(financial_year):
            due = ce.pmt06_due_date(y, m)
            if due is None:
                continue
            out.append(_spec("PMT06", "GST", f"PMT-06 {month_name[m]} {y}",
                             date(y, m, 1), ce.last_day_of_month(y, m), due))
    else:
        for (y, m) in fy_months(financial_year):
            ps = date(y, m, 1)
            pe = ce.last_day_of_month(y, m)
            lbl = f"{month_name[m]} {y}"
            out.append(_spec("GSTR1", "GST", f"GSTR-1 {lbl}", ps, pe,
                             ce.gstr1_due_date(y, m)))
            out.append(_spec("GSTR3B", "GST", f"GSTR-3B {lbl}", ps, pe,
                             ce.gstr3b_due_date(y, m)))

    # Annual GSTR-9, the same either way, except for a CASUAL taxable person: s.44 and rule 80(1) leave one out of the annual
    # return ("other than an Input Service Distributor, a person paying tax under section 51 or section 52, a casual taxable
    # person and a non-resident taxable person"), though it files GSTR-1 and GSTR-3B like anyone else.
    owes_annual = kind not in _gst_types.NO_ANNUAL_RETURN
    if owes_annual:
        out.append(_spec("GSTR9", "GST", f"GSTR-9 FY {financial_year}",
                         date(fye - 1, 4, 1), date(fye, 3, 31), ce.gstr9_due_date(fye)))
    # GSTR-9C "along with the annual return" where the recorded aggregate turnover exceeds Rs 5 crore (Rule 80(3)); not generated
    # where the turnover is not recorded, and the generation says so (`gstr9c_gap`).
    if owes_gstr9c and owes_annual:
        out.append(_spec("GSTR9C", "GST", f"GSTR-9C FY {financial_year}",
                         date(fye - 1, 4, 1), date(fye, 3, 31), ce.gstr9_due_date(fye)))
    # And none after a registration that cannot last: a casual taxable person's (POST-A-852).
    ends = [d for d in (registered_until, _short_lived_until(kind, registered_from)) if d is not None]
    return _while_registered(out, registered_from, min(ends) if ends else None)


def _while_registered(specs: list[dict], live_from: Optional[date], live_to: Optional[date]) -> list[dict]:
    """A registered person owes a return for every month or part of one it is registered in, none before (POST-A-663) and none after (POST-A-851):
    a period that ENDED before the registration took effect is dropped, and so is one that BEGAN after it ended; the months it began and ended in are
    kept. With no day recorded nothing is dropped on that side."""
    return [s for s in specs if (live_from is None or s["period_end"] >= live_from.isoformat())
            and (live_to is None or s["period_start"] <= live_to.isoformat())]


def gst_profile_for(client_id: str, firm_id: Optional[str] = None) -> tuple[str, Optional[str]]:
    """(frequency, state_code) for a client, defaulting to monthly.

    Monthly is the safe default for an unset field: it is what a client above
    the Rs 5 crore turnover threshold must file, and its due dates (11th/20th)
    fall EARLIER than QRMP's, so a client wrongly treated as monthly is chased
    early rather than late. §47 charges Rs 50 a day for late; nothing for early.
    """
    try:
        c = client_repo.find_by_id(client_id, firm_id=firm_id) or {}
    except Exception:  # noqa: BLE001 - a missing client must not stop generation
        _logger.warning("gst_profile_for: could not read client %s", client_id)
        return ce.MONTHLY, None
    freq = (c.get("gst_filing_frequency") or ce.MONTHLY).strip().lower()
    if freq not in (ce.MONTHLY, ce.QUARTERLY):
        freq = ce.MONTHLY
    return freq, c.get("state_code")


#: Said for a client whose primary registration files another return (POST-A-732; the calendar holds that return since POST-A-852).
GST_TYPE_FILES_ANOTHER_RETURN = (
    "GSTR-1, GSTR-3B and GSTR-9 are not on the calendar: {what}, and CGST sections 37(1), 39(1) and 44 leave such a "
    "registration out of all three.")
#: Said after it for a year whose dates of that other return are not held.
OTHER_RETURN_NOT_HELD_FOR_THE_YEAR = (
    "{form} for FY {fy} is not on the calendar either: some of that return's dates before April 2025 were moved by notifications that are not "
    "held here, so track that year yourself.")
#: Said after it for a year that is held: what a row of that return does and does not know.
OTHER_RETURN_NOTES = {
    _gst_types.TCS_COLLECTOR: (
        "Section 52(4) asks for GSTR-8 from an operator who collected tax in the month, so record a month with none as not required. The annual "
        "statement of section 52(5) (FORM GSTR-9B, before 31 December) is not on the calendar: no text held here gives that form."),
    _gst_types.NON_RESIDENT: (
        "GSTR-5 falls due on the 13th, or within seven days after the registration's last day if that comes first (section 39(5)), and that last "
        "day is not recorded. Until it is, months are listed for 180 days from the registration date, the longest section 27(1) allows. Record the "
        "day the registration ended and generate again."),
}
#: Said for a casual taxable person, who files GSTR-1 and GSTR-3B and no annual return.
CASUAL_OWES_NO_ANNUAL_RETURN = (
    "GSTR-9 for FY {fy} is not on the calendar: section 44 of the CGST Act leaves a casual taxable person out of the annual "
    "return.")
#: Said for either short-lived registration whose first day is not recorded, so every month of the year is listed.
SHORT_LIVED_WITH_NO_DATE = (
    "The date this GST registration took effect is not recorded, so every month of the year is listed. Such a registration lasts at most 180 days "
    "(section 27(1)): record its date on the client and generate again.")


def _another_returns_note(kind: str, financial_year: str, dated: bool, ended: bool = False) -> str:
    """What the calendar says for a registration that files GSTR-5, 6, 7 or 8 in place of the ordinary three."""
    said = [GST_TYPE_FILES_ANOTHER_RETURN.format(what=_gst_types.OTHER_RETURN_FORMS[kind])]
    if fy_end_year(financial_year) - 1 < ce.OTHER_GST_RETURNS_FROM_FY_START_YEAR:
        said.append(OTHER_RETURN_NOT_HELD_FOR_THE_YEAR.format(form=OBLIGATION_NAMES[_gst_types.MONTHLY_RETURN_OF[kind]], fy=financial_year))
    else:
        said += [OTHER_RETURN_NOTES[kind]] if kind in OTHER_RETURN_NOTES and not (kind == _gst_types.NON_RESIDENT and ended) else []
        said += [SHORT_LIVED_WITH_NO_DATE] if kind in _gst_types.SHORT_LIVED and not dated else []
    return " ".join(said)


def _what_the_gst_dates_rest_on(client: dict) -> Optional[str]:
    """Said for a client with a GSTIN whose record does not say what kind of registration it is or how often it files (POST-A-998). The monthly dates of an
    ordinary registration are drawn meanwhile, because they come first: an early date costs nothing and a late one costs section 47's fee."""
    if not (client.get("gstin") or "").strip() or client.get("gst_registration_type") == _gst_types.COMPOSITION:
        return None        # a composition dealer's statement is quarterly for every one of them (Rule 62), so there is nothing to ask
    missing = [words for column, words in (("gst_registration_type", "what type of GST registration it has"), ("gst_filing_frequency", "whether it files monthly or quarterly"))
               if not (client.get(column) or "").strip()]
    if not missing:
        return None
    return (f"This client's record does not say {' or '.join(missing)}. Until it does, the dates here are those of a regular registration filing every month, "
            "which come first. Record it on the client's details.")


def gst_return_profile(client_id: str, firm_id: Optional[str], financial_year: str) -> tuple[Optional[str], Optional[bool], Optional[str]]:
    """(the primary registration's type, whether GSTR-9C is owed for the year, the sentence when that cannot be told) (POST-B-099).

    The type is the client's own `gst_registration_type` (migration 420), the primary registration's; None reads as regular, as
    before. A type that files another return (an ISD, a s.51 deductor, a s.52 operator, a non-resident taxable person) or no
    annual return (a casual taxable person) is answered with the sentence saying what is not on the calendar and why. GSTR-9C follows the year's recorded aggregate turnover (Rule 80(3), above Rs 5 crore); with none recorded it is not
    generated, and for a year that has ended the third value says so for the generation's gaps. A failed read generates as before
    and says nothing it cannot back."""
    try:
        c = client_repo.find_by_id(client_id, firm_id=firm_id) or {}
    except Exception:  # noqa: BLE001 - a missing client must not stop generation
        _logger.warning("gst_return_profile: could not read client %s", client_id)
        return None, None, None
    kind = (c.get("gst_registration_type") or "").strip().lower() or None
    if kind in _gst_types.OTHER_RETURN_FORMS and kind != _gst_types.COMPOSITION:
        return kind, None, _another_returns_note(kind, financial_year, bool(c.get("gst_registration_date")), bool(c.get("gst_registration_end_date")))
    if kind == _gst_types.CASUAL:
        note = CASUAL_OWES_NO_ANNUAL_RETURN.format(fy=financial_year)
        return kind, None, note if c.get("gst_registration_date") else f"{note} {SHORT_LIVED_WITH_NO_DATE}"
    said = _what_the_gst_dates_rest_on(c)
    if kind == "composition" or not firm_id:
        return kind, None, said
    try:
        from core.supabase_client import get_supabase
        from services import client_gst_turnover_service as turnover
        owed = gstr9c_owed(turnover.turnover_for_fy(get_supabase(), firm_id, client_id, financial_year))
    except Exception as exc:  # noqa: BLE001 - an unread turnover generates as before, and is said below
        capture_soft_failure(exc, operation="compliance.gstr9c_turnover_unread", firm_id=firm_id, client_id=client_id)
        owed = None
    gap = None
    if owed is None and ist_today() > date.fromisoformat(fy_bounds(financial_year)[1]):
        gap = (f"GSTR-9C for FY {financial_year} is not on the calendar: the client's aggregate turnover for the year is not "
               "recorded (GST > Registrations), and Rule 80(3) asks for GSTR-9C only above Rs 5 crore.")
    return kind, owed, " ".join(filter(None, (said, gap))) or None


def gst_registered_from(client_id: str, firm_id: Optional[str] = None) -> Optional[date]:
    """The day the client's primary GST registration took effect, or None where it is not recorded or cannot be read.

    None generates the whole year, as before: an unreadable date must not drop a deadline the client may owe."""
    return _client_day(client_id, firm_id, "gst_registration_date")


def gst_registered_until(client_id: str, firm_id: Optional[str] = None) -> Optional[date]:
    """The day the client's primary GST registration ended (migration 911), or None where none is recorded or it cannot be read: the year is then
    generated whole, for the same reason."""
    return _client_day(client_id, firm_id, "gst_registration_end_date")


def _client_day(client_id: str, firm_id: Optional[str], column: str) -> Optional[date]:
    try:
        c = client_repo.find_by_id(client_id, firm_id=firm_id) or {}
        raw = c.get(column)
        return date.fromisoformat(str(raw)[:10]) if raw else None
    except Exception:  # noqa: BLE001 - a missing or malformed date must not stop generation
        _logger.warning("%s: could not read client %s", column, client_id)
        return None


def final_gst_return_note(financial_year: str, registered_until: Optional[date]) -> Optional[str]:
    """What the calendar does not hold for a registration that ended: its final return, FORM GSTR-10. CGST s.45 gives it "within three months of the
    date of cancellation or date of order of cancellation, whichever is later" (docs/compliance/sources/gst-acts/), and the order's date is not held."""
    first, last = fy_bounds(financial_year)
    if registered_until is None or not (first <= registered_until.isoformat() <= last):
        return None
    return (f"The client's GST registration is recorded as ended on {day_text(registered_until.isoformat())}. Its final return, FORM GSTR-10, is not on "
            "this calendar: CGST Act s.45 asks for it within three months of that day or of the cancellation order, whichever is later, and the order's "
            "date is not recorded here.")


def client_began_on(client_id: str, firm_id: Optional[str] = None) -> Optional[date]:
    """The day a company client was incorporated, from its MCA company record (`mca_companies.incorp_date`), or None.

    Nothing is owed for a period that ended before a company existed (POST-A-663): no TDS statement or deposit, no payroll
    deposit, no advance-tax instalment, no GST return. None (no MCA record, no date on it, a failed read, or a client that is
    not a company) generates the whole year, as before: an unreadable date must not drop a deadline the client may owe."""
    try:
        from core.supabase_client import get_supabase
        q = get_supabase().table("mca_companies").select("incorp_date").eq("client_id", client_id)
        if firm_id:
            q = q.eq("firm_id", firm_id)
        days = [date.fromisoformat(str(r["incorp_date"])[:10]) for r in (q.execute().data or []) if r.get("incorp_date")]
        return min(days) if days else None
    except Exception:  # noqa: BLE001 - a missing or malformed date must not stop generation
        _logger.warning("client_began_on: could not read the incorporation date of client %s", client_id)
        return None


def owed_since(specs: list[dict], since: Optional[date]) -> list[dict]:
    """The specs whose period did not end before `since`: the period it began in is kept, an earlier one is not owed."""
    return specs if since is None else [s for s in specs if s["period_end"] >= since.isoformat()]


#: The annual filings an AGM dates: AOC-4 thirty days after it, MGT-7 sixty (Companies Act ss.137 and 92; the offsets are
#: compliance_engine's).
_ROC_FORMS = {"MCA_AOC4": "AOC-4", "MCA_MGT7": "MGT-7"}


def financial_year_of_agm(agm: date) -> Optional[str]:
    """The financial year whose accounts an AGM held on `agm` adopts: the year that ended on the 31 March before it, when the
    meeting falls between that 1 April and 31 December (the nine months s.96(1) allows a first AGM, and the six of any
    other). An AGM outside that window adopts no year this can name, and None is answered rather than a guess."""
    if agm.month < 4:
        return None
    return ist_fy_label(date(agm.year - 1, 4, 1))


def agm_date_for(client_id: str, firm_id: Optional[str], financial_year: str) -> Optional[str]:
    """The AGM recorded on the client's MCA company record that adopts `financial_year`'s accounts, or None (POST-A-664).

    mca_companies.last_agm_date has held the day since migration 038 and the generator was never given it, so every AOC-4 and
    MGT-7 was dated from an assumed 30 September. None (no record, no date, another year's AGM, no database, a failed read)
    keeps that fallback, which _roc_obligations names."""
    try:
        from core.supabase_client import get_supabase
        q = get_supabase().table("mca_companies").select("last_agm_date").eq("client_id", client_id)
        if firm_id:
            q = q.eq("firm_id", firm_id)
        for r in q.execute().data or []:
            raw = r.get("last_agm_date")
            if raw and financial_year_of_agm(date.fromisoformat(str(raw)[:10])) == financial_year:
                return str(raw)[:10]
        return None
    except Exception:  # noqa: BLE001 - an unreadable AGM must not stop generation
        _logger.warning("agm_date_for: could not read the AGM date of client %s", client_id)
        return None


def company_kinds_for(client_id: str, firm_id: Optional[str]) -> tuple[bool, bool]:
    """(whether a company of the client is a One Person Company, whether one is any other kind), from the Company Master's category
    (POST-A-734). (False, False) with no database and on a failed read: the AGM's date is then kept, and the failure is logged."""
    try:
        from core.supabase_client import get_supabase
        q = get_supabase().table("mca_companies").select("company_category, is_active").eq("client_id", client_id)
        if firm_id:
            q = q.eq("firm_id", firm_id)
        kinds = {str(r.get("company_category") or "") for r in q.execute().data or [] if r.get("is_active") is not False}
        return "OPC" in kinds, bool(kinds - {"OPC", "LLP"})
    except Exception:  # noqa: BLE001 - an unreadable company record must not stop generation
        _logger.warning("company_kinds_for: could not read the companies of client %s", client_id)
        return False, False


def aoc4_due_date(financial_year: str, agm: date, kinds: tuple[bool, bool]) -> date:
    """When the client's AOC-4 for a year is due: thirty days after the AGM (s.137(1)), or for a One Person Company one hundred
    eighty days after the year closed (its third proviso). A client with both kinds of company has one obligation, dated by the
    earlier of the two, so neither filing is shown late."""
    has_opc, has_other = kinds
    by_agm = ce.mca_due_date(agm, "AOC-4")
    if not has_opc:
        return by_agm
    by_close = ce.opc_financial_statements_due_date(fy_end_year(financial_year))
    return min(by_close, by_agm) if has_other else by_close


def redate_opc_financial_statements(firm_id: str, client_id: str) -> list[dict]:
    """Move the open AOC-4 obligations of a client that has just recorded a One Person Company to the date s.137(1)'s third proviso
    sets, which needs no meeting's date. A filed or not-required one is not moved. Returns what moved."""
    kinds = company_kinds_for(client_id, firm_id)
    if not kinds[0]:
        return []
    moved = []
    for r in compliance_records_repo.find_all(firm_id=firm_id, client_id=client_id):
        if r.get("obligation_type") != "MCA_AOC4" or is_settled(r.get("status")) or not r.get("period_start"):
            continue
        fy = ist_fy_label(ce_date(str(r["period_start"])[:10]))
        agm = agm_date_for(client_id, firm_id, fy)
        due = aoc4_due_date(fy, ce_date(agm) if agm else date(fy_end_year(fy), 9, 30), kinds).isoformat()
        if str(r.get("due_date") or "")[:10] != due:
            compliance_records_repo.update(r["id"], {"due_date": due}, firm_id=firm_id, client_id=client_id)
            moved.append({"id": r["id"], "obligation_type": "MCA_AOC4", "due_date": due})
    return moved


def redate_roc_obligations(firm_id: str, client_id: str, agm: date) -> list[dict]:
    """Move the open AOC-4 and MGT-7 of the year an AGM adopts to the days that AGM sets (POST-A-664), except that a One Person
    Company's AOC-4 is counted from the close of its year and not from its member's resolution (POST-A-734).

    A filed or not-required one is not moved: what was filed was filed against the date it had. Returns what moved."""
    fy = financial_year_of_agm(agm)
    if fy is None:
        return []
    start, _ = fy_bounds(fy)
    kinds = company_kinds_for(client_id, firm_id)
    moved = []
    for r in compliance_records_repo.find_all(firm_id=firm_id, client_id=client_id):
        form = _ROC_FORMS.get(r.get("obligation_type") or "")
        if form is None or str(r.get("period_start") or "")[:10] != start or is_settled(r.get("status")):
            continue
        due = (aoc4_due_date(fy, agm, kinds) if form == "AOC-4" else ce.mca_due_date(agm, form)).isoformat()
        if str(r.get("due_date") or "")[:10] != due:
            compliance_records_repo.update(r["id"], {"due_date": due}, firm_id=firm_id, client_id=client_id)
            moved.append({"id": r["id"], "obligation_type": r["obligation_type"], "due_date": due})
    return moved


def _salary_paid_on_for(service_type: str, client_id: str, firm_id: Optional[str], financial_year: str) -> dict:
    """{wage month: the day its salary was paid} for a payroll engagement's year (POST-A-466), read once per engagement and only
    for an engagement that generates the salary deposit. Empty on any failure, and logged: the wage month's own date is then
    generated, the earliest the law can set, and `redate_salary_deposit_obligation` moves it when the payment is recorded."""
    s = (service_type or "").lower()
    if not firm_id or not ("payroll" in s or "salary" in s):
        return {}
    try:
        from services.salary_paid_on import salary_paid_on_by_month
        return salary_paid_on_by_month(firm_id, client_id, [f"{y}-{m:02d}" for (y, m) in fy_months(financial_year)])
    except Exception:  # noqa: BLE001 - an unreadable payment day must not stop generation
        _logger.warning("_salary_paid_on_for: could not read the salary payment days of client %s", client_id)
        return {}


class PtState(NamedTuple):
    """One state a client's payroll owes professional tax in, and, where the state asks it, how often the employer files there
    (`client_pt_registrations.return_frequency`, migration 907) with the year that was recorded for."""
    state: str
    how_often: Optional[str] = None
    how_often_fy: Optional[str] = None
    #: Tamil Nadu alone: whether anybody works inside the Greater Chennai Corporation's limits, whose tax has dates of its own, and whether that is
    #: everybody. The State has no date, so staff anywhere else there are named as before.
    in_chennai: bool = False
    all_in_chennai: bool = False


#: Said when the registrations or the staff could not be read: the dates are missing for that reason and not because none is owed.
PT_NOT_READ = ("The professional tax registrations of this client could not be read just now, so no professional tax date was added. "
               "Generate again.")


def professional_tax_states_for(service_type: str, client_id: str, firm_id: Optional[str]) -> Optional[list[PtState]]:
    """The states a payroll engagement's client owes professional tax in: where it is registered to deduct (a PTRC), and where an
    active employee is marked for it. Read once per engagement, on the server's own client naming the firm and the client (a
    signed-in session holds nothing on either table). None when they could not be read, which the caller says."""
    s = (service_type or "").lower()
    if not firm_id or not ("payroll" in s or "salary" in s):
        return []
    try:
        from core import db_provider
        db = db_provider.service_db()
        found: dict[str, PtState] = {}
        for e in fetch_all(lambda: db.table("payroll_employees").select("id, pt_state, pt_local_body").eq("firm_id", firm_id)
                           .eq("client_id", client_id).eq("is_active", True).eq("pt_applicable", True),
                           label="professional_tax_states"):
            code = str(e.get("pt_state") or "").strip().upper()
            if code:
                inside = code == greater_chennai.STATE and e.get("pt_local_body") == greater_chennai.GREATER_CHENNAI
                before = found.get(code)
                found[code] = PtState(code, in_chennai=inside or bool(before and before.in_chennai),
                                      all_in_chennai=inside and (before is None or before.all_in_chennai))
        for r in (db.table("client_pt_registrations").select("state, ptrc_number, return_frequency, return_frequency_fy")
                  .eq("firm_id", firm_id).eq("client_id", client_id).execute().data) or []:
            code = str(r.get("state") or "").strip().upper()
            if code and (code in found or (r.get("ptrc_number") or "").strip()):
                found[code] = found.get(code, PtState(code))._replace(how_often=r.get("return_frequency"), how_often_fy=r.get("return_frequency_fy"))
        return [found[c] for c in sorted(found)]
    except Exception as exc:  # noqa: BLE001 - an unreadable registration must not stop the other dates; it is reported and said
        capture_soft_failure(exc, operation="compliance.professional_tax_states", firm_id=firm_id, client_id=client_id)
        return None


#: The keys professional tax is recorded under, held with the dates (`compliance_engine.PT_OBLIGATION_TYPES`).
PT_OBLIGATION_TYPES = ce.PT_OBLIGATION_TYPES

PT_WEST_BENGAL_NOTE = (
    "West Bengal professional tax is dated by the State's page: each month's tax by the 21st of the next month, and one return a year by "
    "30 April. The copy of its rules held here is from 2008 and asks an employer whose tax is more than Rs 30,000 a year for a return "
    "every quarter; the page does not mention that. Check on the portal which return it asks of this client.")


#: Said when whether a client is in ESI could not be read, so no Form 8B date could be decided.
ESI_COVER_NOT_READ = ("Whether this client is in ESI could not be read, so no Form 8B date was added. Generate the calendar again; if this "
                      f"stays, tell {PRODUCT_NAME}.")


def in_esi_for(service_type: str, client_id: str, firm_id: Optional[str]) -> Optional[bool]:
    """Whether a payroll engagement's client is an employer in ESI on what is recorded: it has an ESIC employer code, or an active employee
    marked for ESI. Read once per engagement, on the server's own client naming the firm and the client. None when it could not be read."""
    s = (service_type or "").lower()
    if not firm_id or not ("payroll" in s or "salary" in s):
        return False
    try:
        from core import db_provider
        db = db_provider.service_db()
        code = (db.table("client_statutory_identity").select("esic_employer_code").eq("firm_id", firm_id).eq("client_id", client_id)
                .limit(1).execute().data) or []
        if code and (code[0].get("esic_employer_code") or "").strip():
            return True
        return bool(db.table("payroll_employees").select("id").eq("firm_id", firm_id).eq("client_id", client_id).eq("is_active", True)
                    .eq("esi_applicable", True).limit(1).execute().data)
    except Exception as exc:  # noqa: BLE001 - an unreadable record must not stop the other dates; it is reported and said
        capture_soft_failure(exc, operation="compliance.in_esi", firm_id=firm_id, client_id=client_id)
        return None


def _esi_form_8b_obligations(financial_year: str, in_esi: Optional[bool]) -> tuple[list[dict], list[str]]:
    """(a row for each month of the year that owes ESIC a return in Form 8B, the sentence where whether the client is in ESI is not known).
    Only for an employer in ESI, unlike the monthly deposits, which every payroll engagement gets: a nil return is owed every month, so a
    row for a client outside ESI would never be anything but noise (POST-A-905)."""
    if in_esi is None:
        return [], [ESI_COVER_NOT_READ]
    rows = ce.esi_form_8b_returns(fy_end_year(financial_year)) if in_esi else []
    return [_spec(ce.ESI_FORM_8B_TYPE, "Payroll", f"{r['label']} {month_name[r['period_start'].month]} {r['period_start'].year}",
                  r["period_start"], r["period_end"], r["due_date"]) for r in rows], []


#: Said when the staff or the registrations could not be read, so whether the labour annual return is the Central rules' could not be decided.
LABOUR_RETURN_NOT_READ = ("The staff or the registrations of this client could not be read, so whether it owes the yearly labour return in Form "
                          f"XXIII was not decided. Generate the calendar again; if this stays, tell {PRODUCT_NAME}.")


def _labour_return_reason(financial_year: str, employees: int, places: str) -> str:
    due = (ce.labour_annual_return(fy_end_year(financial_year)) or {})["due_date"]
    return (f"The yearly labour return in Form XXIII was added, due {day_text(due)}: this client has {employees} staff on its payroll and {places}. "
            "The Central rules ask it of an employer with branches in more than one State (Social Security (Central) Rules, 2026, rule 53(5)). If this "
            "client has none, its own State's rules apply, which are not held here: record this one as not required and check the State's.")


def labour_annual_return_for(service_type: str, client_id: str, firm_id: Optional[str]) -> Optional[tuple[int, str]]:
    """(how many active staff, the words for where) when the client's own records show an employer the Central labour rules reach (POST-C-143):
    ten or more active employees, and more than one State among its professional tax and its GST registrations. (0, "") when they do not, and
    None when they could not be read.

    The rules are the Central Government's only for an establishment it is the appropriate Government of, which section 2(3) of the Code on
    Social Security, 2020 makes, for an ordinary business, one "having departments or branches in more than one State"; the Ministry's FAQ of
    16-03-2026 says the State's rules apply to the rest, and no State's rules are held here."""
    s = (service_type or "").lower()
    if not firm_id or not ("payroll" in s or "salary" in s):
        return 0, ""
    try:
        from core import db_provider
        from services import client_gst_registration_service as registrations
        db = db_provider.service_db()
        staff = fetch_all(lambda: db.table("payroll_employees").select("id, pt_state").eq("firm_id", firm_id)
                          .eq("client_id", client_id).eq("is_active", True), label="labour_annual_return.staff")
        if len(staff) < ce.LABOUR_ANNUAL_RETURN_EMPLOYEES:
            return 0, ""
        states = {str(e.get("pt_state") or "").strip().upper() for e in staff} - {""}
        if len(states) > 1:
            return len(staff), f"they work in {_names_of_states(sorted(states))}"
        gst = {r.gstin[:2] for r in registrations.held(db, firm_id, client_id) if r.gstin}
        return (len(staff), f"it is registered for GST in {len(gst)} States") if len(gst) > 1 else (0, "")
    except Exception as exc:  # noqa: BLE001 - an unreadable record must not stop the other dates; it is reported and said
        capture_soft_failure(exc, operation="compliance.labour_annual_return", firm_id=firm_id, client_id=client_id)
        return None


def _labour_annual_return_obligation(financial_year: str, found: Optional[tuple[int, str]]) -> tuple[list[dict], list[str]]:
    """(the year's Form XXIII, the sentence that says why it is there or why it could not be decided)."""
    row = ce.labour_annual_return(fy_end_year(financial_year))
    if row is None or found == (0, ""):
        return [], []
    if found is None:
        return [], [LABOUR_RETURN_NOT_READ]
    return [_spec(ce.LABOUR_ANNUAL_RETURN_TYPE, "Payroll", row["label"], row["period_start"], row["period_end"], row["due_date"])], [
        _labour_return_reason(financial_year, *found)]


#: Said when what is recorded of a client and the Labour Welfare Fund could not be read, so no date could be decided.
LWF_NOT_READ = ("What is recorded for the Labour Welfare Fund could not be read, so no date for it was added. Generate the calendar again; if this stays, "
                f"tell {PRODUCT_NAME}.")


def lwf_answers_for(service_type: str, client_id: str, firm_id: Optional[str]) -> Optional[tuple[dict[str, Any], set[str]]]:
    """(what is recorded of the client for each State's Labour Welfare Fund, the States its active staff work in), for a payroll engagement; ({}, set()) for
    any other, and None when it could not be read."""
    s = (service_type or "").lower()
    if not firm_id or not ("payroll" in s or "salary" in s):
        return {}, set()
    try:
        from core import db_provider
        from services import lwf_service
        db = db_provider.service_db()
        return lwf_service.registrations(db, firm_id, client_id), set(lwf_service.staff_by_state(db, firm_id, client_id))
    except Exception as exc:  # noqa: BLE001 - an unreadable record must not stop the other dates; it is reported and said
        capture_soft_failure(exc, operation="compliance.lwf_answers", firm_id=firm_id, client_id=client_id)
        return None


def _lwf_obligations(financial_year: str, found: Optional[tuple[dict[str, Any], set[str]]]) -> tuple[list[dict], list[str]]:
    """(the Labour Welfare Fund payments of the year, for each State whose Act the client is recorded as within; a sentence for each State its staff work in
    where that was never answered)."""
    from domain.payroll import lwf
    if found is None:
        return [], [LWF_NOT_READ]
    recorded, staffed = found
    specs, gaps, acts = [], [], lwf.acts_for(recorded)
    for state in sorted(set(acts) & (set(recorded) | staffed)):
        rows = lwf.deposits_of_the_year(state, fy_end_year(financial_year), acts)
        if state not in recorded:
            if rows:
                gaps.append(f"No date for {acts[state].name}'s Labour Welfare Fund was added: say under Payroll, Setup, whether this client is an "
                            "establishment the Act reaches.")
            continue
        specs += [_spec(ce.LWF_OBLIGATION_TYPES[state], "Payroll", f"Labour Welfare Fund {acts[state].name}, {d['label']}", d["period_start"], d["period_end"],
                        d["due_date"]) for d in rows if recorded[state].reaches(d["period_end"])]
    return specs, gaps


def _names_of_states(codes: list[str]) -> str:
    from domain.payroll.professional_tax import state_name
    names = [state_name(c) for c in codes]
    return names[0] if len(names) == 1 else f"{', '.join(names[:-1])} and {names[-1]}"


_HOW_OFTEN_WORD = {ce.PT_MONTHLY: "monthly", ce.PT_QUARTERLY: "quarterly", ce.PT_YEARLY: "yearly"}


def _either(state: str) -> str:
    return " or ".join(_HOW_OFTEN_WORD[k] for k in ce.PT_HOW_OFTEN[state])


def _professional_tax_obligations(financial_year: str, states: Optional[list[PtState]]) -> tuple[list[dict], list[str]]:
    """(the dated obligations, the sentences for what has no date). Built-in dates only, for the states whose text has been read
    (`compliance_engine.professional_tax_dates`); every other state is NAMED, because a calendar with no professional tax row
    cannot be told apart from a client that owes none."""
    if states is None:
        return [], [PT_NOT_READ]
    from domain.payroll.professional_tax import UNSETTLED_STATES, levying_states
    charging = {**levying_states(date(fy_end_year(financial_year) - 1, 4, 1)), **UNSETTLED_STATES}
    specs: list[dict] = []
    gaps: list[str] = []
    unread: list[str] = []
    for st in states:
        if st.in_chennai:
            specs += [_spec(ce.GREATER_CHENNAI_PT_TYPE, "Payroll", f"Professional tax Greater Chennai, {d['label']}", d["period_start"], d["period_end"],
                            d["due_date"]) for d in ce.greater_chennai_pt_dates(fy_end_year(financial_year))]
        if st.state not in ce.PT_DATED_STATES:
            if st.state in ce.PT_NOTES:
                gaps.append(ce.PT_NOTES[st.state])      # its text was read, and gives no one day of the month
            elif st.state in charging and not st.all_in_chennai:
                unread.append(st.state)
            continue
        name = ce.PT_DATED_STATES[st.state]
        how_often = st.how_often if st.how_often_fy == financial_year else None
        if st.state in ce.PT_STATES_ASKING_HOW_OFTEN and how_often is None:
            told = (f" What is recorded is for FY {st.how_often_fy}, and it is asked again each year."
                    if st.how_often and st.how_often_fy else "")
            gaps.append(f"No {name} professional tax date was added for FY {financial_year}: say under Payroll, Setup, whether "
                        f"this client files there {_either(st.state)}.{told}")
            continue
        for d in ce.professional_tax_dates(st.state, fy_end_year(financial_year), how_often):
            start, end = d["period_start"], d["period_end"]
            when = {ce.PT_HALF_YEARLY: f"{month_name[start.month]} {start.year} to {month_name[end.month]} {end.year}", ce.PT_MONTHLY: f"{month_name[start.month]} {start.year}", ce.PT_QUARTERLY: f"{month_name[start.month]} to {month_name[end.month]} {end.year}",
                    ce.PT_YEARLY: f"FY {financial_year}"}[d["kind"]]
            specs.append(_spec(PT_OBLIGATION_TYPES[(st.state, d["kind"])], "Payroll",
                               f"Professional tax {name}, {d['label']} {when}", start, end, d["due_date"]))
        if st.state == "WB":
            gaps.append(PT_WEST_BENGAL_NOTE)
        if st.state in ce.PT_NOTES:
            gaps.append(ce.PT_NOTES[st.state])
    if unread:
        gaps.append(f"Professional tax for {_names_of_states(unread)} has no date here: each state fixes its own, and only those of "
                    f"{_names_of_states(sorted(ce.PT_DATED_STATES))}, and Greater Chennai's, have been read. Take the date from the state's own notification.")
    return specs, gaps


def _stale_professional_tax_rows(specs: list[dict], existing: list[dict]) -> tuple[list[dict], list[str]]:
    """A state's rows of the OTHER kind of filer, for the same year, once the CA has said which kind this client is there: (those not
    started, to take off; a sentence for each that has work on it and stays). Only a year whose answer is recorded gets here, because a
    year with none generates no spec at all, so an answer for a later year never touches an earlier one's rows."""
    drop, stay = [], []
    for state, kinds in ce.PT_HOW_OFTEN.items():
        pair = {PT_OBLIGATION_TYPES[(state, k)] for k in kinds}
        mine = [s for s in specs if s["obligation_type"] in pair]
        if not mine:
            continue
        other = pair - {s["obligation_type"] for s in mine}
        first, last = min(s["period_start"] for s in mine), max(s["period_end"] for s in mine)
        for r in existing:
            if r.get("obligation_type") not in other or not first <= str(r.get("period_start") or "")[:10] <= last:
                continue
            if (r.get("status") or "Not Started") == "Not Started":
                drop.append(r)
            else:
                stay.append(f"{r.get('period_label')} is {r.get('status')} and was left on the calendar when the {ce.PT_DATED_STATES[state]} professional tax "
                            f"filing changed between {' and '.join(_HOW_OFTEN_WORD[k] for k in kinds)}. Check whether it is still owed.")
    return drop, stay


def redate_salary_deposit_obligation(firm_id: str, client_id: str, wage_month: str, paid_on: Optional[date]) -> Optional[dict]:
    """Move the open salary TDS deposit obligation of `wage_month` to the date the payment sets (POST-A-466), or back to the wage
    month's own date when `paid_on` is None (the payment was taken back). The shape of `redate_roc_obligations`: a filed or
    not-required obligation is not moved, because what was filed was filed against the date it had.

    An obligation a recorded extension covers keeps the rule's date in `statutory_due_date` (migration 803), so the new rule date is
    written THERE and the database is asked to apply the extensions again: an extension reaches only the date it extends from
    (migration 838), so it puts back an extension that still covers the new date and drops one that does not. Returns what moved."""
    year, mon = int(wage_month[:4]), int(wage_month[5:7])
    start = date(year, mon, 1).isoformat()
    rule = ce.salary_tds_deposit_due_date(year, mon, paid_on).isoformat()
    record = next((r for r in compliance_records_repo.find_all(firm_id=firm_id, client_id=client_id)
                   if r.get("obligation_type") == "TDS_SALARY_DEPOSIT" and str(r.get("period_start") or "")[:10] == start),
                  None)
    if record is None or is_settled(record.get("status")):
        return None
    extended = bool(record.get("statutory_due_date"))
    current_rule = str(record.get("statutory_due_date") or record.get("due_date") or "")[:10]
    if current_rule == rule:
        return None
    compliance_records_repo.update(record["id"], {"statutory_due_date": rule} if extended else {"due_date": rule},
                                   firm_id=firm_id, client_id=client_id)
    from services import due_date_extension_service
    try:
        due_date_extension_service.apply("TDS_SALARY_DEPOSIT", firm_id=firm_id, client_id=client_id)
    except Exception as exc:  # noqa: BLE001 - the rule's date is written; a missed extension is reported, never swallowed
        capture_soft_failure(exc, operation="compliance.redate_salary_deposit.apply_extensions", firm_id=firm_id,
                             client_id=client_id)
    return {"id": record["id"], "obligation_type": "TDS_SALARY_DEPOSIT", "due_date": rule}


def _tds_obligations(financial_year: str,
                     has_non_resident_vendors: bool = False, collects_tax_from: Optional[date] = None) -> list[dict]:
    """The TDS statements one client owes for one FY.

    24Q AND 26Q ALWAYS, and 27Q ONLY IF THE CLIENT PAYS A NON-RESIDENT.
    Rule 31A(1) splits the quarterly statement three ways: 24Q for salary
    (§192), (a) 26Q for non-salary payments to residents, (b) 27Q for payments
    to non-residents. They are separate returns filed separately, on the same
    due dates — Rule 31A(2) sets one date per quarter regardless of form.

    24Q WAS ABSENT, AND A DOCSTRING SAID IT WAS HERE (TDS-12). This function
    emitted 26Q and 27Q only, while `_payroll_obligations` declined to emit the
    salary statement on the ground that "it is already emitted by
    _tds_obligations" — load-bearing misinformation, and the salary return
    Rule 31A puts a quarterly deadline on appeared on no calendar at all. The
    monthly §192 DEPOSIT was there (`TDS_SALARY_DEPOSIT`); the quarterly
    STATEMENT was not, and they are different obligations with different dates
    and different penalties (§234E runs on the statement).

    Unconditional, like 26Q rather than like 27Q. 26Q is emitted for every TDS
    engagement without first asking whether the client has any resident
    deduction, because a TDS engagement IS the statement of that; 24Q is the
    same shape — a business with employees is the ordinary case, not the rare
    one 27Q's condition exists for. Gating it on `payroll_employees` would also
    be the wrong fact: a firm can file 24Q for a client whose payroll it does
    not run.

    Generating 27Q unconditionally would put four deadlines a year in the
    calendar of every client that has never paid a foreign supplier, which is
    most of them. That is the reasoning _gst_obligations already applies to
    IFF: an obligation nobody owes, appearing every quarter, is how a
    compliance calendar stops being read.

    So it is conditional on a fact somebody recorded — a vendor marked
    non-resident (migration 308) — not on a guess. And the condition is worth
    having precisely BECAUSE the software cannot compute the return: s.195's
    rate depends on nature of income, treaty and surcharge band, so a CA
    deducting on a foreign remittance is doing it outside this system. A
    reminder is the most this can offer for 27Q, and it is most valuable for
    exactly the return it cannot prepare.

    TAX COLLECTED FROM BUYERS IS THE SAME SHAPE (POST-A-267, POST-A-590): its statement (27EQ, 143 from FY 2026-27) and its monthly deposit are on the
    calendar only of a client whose own records show that it collects, from the month it began (`collects_tax_from`), and with their own dates up to
    FY 2025-26 (`compliance_engine.tcs_statement_due_date`, `tcs_deposit_due_date`).
    """
    fye = fy_end_year(financial_year)
    quarters = {
        "Q1": (date(fye - 1, 4, 1), date(fye - 1, 6, 30)),
        "Q2": (date(fye - 1, 7, 1), date(fye - 1, 9, 30)),
        "Q3": (date(fye - 1, 10, 1), date(fye - 1, 12, 31)),
        "Q4": (date(fye, 1, 1), date(fye, 3, 31)),
    }
    # THE OBLIGATION'S KIND IS STABLE; ITS TITLE IS NOT. The kind code stays
    # "TDS26Q"/"TDS27Q" because it is an internal key that existing rows and
    # existing tests carry, and rekeying it would orphan every obligation
    # already generated. What the CA READS is the period's own form number —
    # 26Q/27Q up to FY 2025-26, 140/144 from FY 2026-27 — because a reminder
    # naming a form the portal no longer accepts sends them to the wrong place.
    vocab = vocabulary.vocabulary_for(financial_year)
    salary_form = vocab.statement(vocabulary.SALARY)
    resident_form = vocab.statement(vocabulary.RESIDENT_NON_SALARY)
    non_resident_form = vocab.statement(vocabulary.NON_RESIDENT)

    out = []
    for q, (ps, pe) in quarters.items():
        due = ce.tds_return_due_date(q, fye)
        # "TDS24Q" is the stable kind code, like the two below: it is an
        # internal key that generated rows and the (obligation_type,
        # period_start) dedup carry, and 24Q shares its period_start with 26Q,
        # so it HAS to be its own type rather than a second 26Q row.
        out.append(_spec("TDS24Q", "TDS",
                         f"TDS {salary_form} {q} FY {financial_year}",
                         ps, pe, due))
        out.append(_spec("TDS26Q", "TDS",
                         f"TDS {resident_form} {q} FY {financial_year}",
                         ps, pe, due))
        if has_non_resident_vendors:
            out.append(_spec("TDS27Q", "TDS",
                             f"TDS {non_resident_form} {q} FY {financial_year}",
                             ps, pe, due))
        if collects_tax_from and pe >= collects_tax_from:
            out.append(_spec("TDS27EQ", "TDS",
                             f"TCS {vocab.statement(vocabulary.TCS)} {q} FY {financial_year}",
                             ps, pe, ce.tcs_statement_due_date(q, fye)))

    # ── THE MONTHLY DEPOSIT, WHICH IS NOT THE QUARTERLY STATEMENT (TDS-12) ──
    #
    # Rule 30(2) binds every deductor other than an office of the government:
    # tax deducted in a month is paid over by the SEVENTH of the following
    # month, except March, which is 30 April. `compliance_engine
    # .tds_deposit_due_date` has computed that since the payroll module was
    # built and was called from ONE place — `payroll_deposit_due_dates` — so
    # the calendar carried a monthly deposit for SALARY and nothing at all for
    # the §194 series. A TDS engagement whose client pays contractors and
    # professionals owed twelve deposits a year and was reminded of four
    # statements.
    #
    # ITS OWN OBLIGATION TYPE, not a second TDS_SALARY_DEPOSIT row. They are
    # two deposits: different section codes on the challan, different
    # registers behind them, and one is generated for a PAYROLL engagement
    # while this is generated for a TDS one. A client where the firm does both
    # genuinely owes both, and the dedup key is (obligation_type,
    # period_start) — sharing a type would silently drop one.
    #
    # §201(1A)(ii) charges 1.5% for every month or part of a month FROM THE
    # DATE OF DEDUCTION, not from this date, so one day late across a month
    # boundary costs two months. `domain/tds/interest.py` computes it and
    # `GET /api/tds-workspace/deposit-due` shows what is owed.
    for (y, m) in fy_months(financial_year):
        out.append(_spec(
            "TDS_NON_SALARY_DEPOSIT", "TDS",
            f"TDS deposit (non-salary) {month_name[m]} {y}",
            date(y, m, 1), ce.last_day_of_month(y, m),
            ce.tds_deposit_due_date(y, m)))
        if collects_tax_from and ce.last_day_of_month(y, m) >= collects_tax_from:
            out.append(_spec("TCS_DEPOSIT", "TDS", f"TCS deposit {month_name[m]} {y}", date(y, m, 1), ce.last_day_of_month(y, m),
                             ce.tcs_deposit_due_date(y, m)))
    return out


def has_non_resident_vendors(client_id: str, firm_id: Optional[str] = None) -> bool:
    """Whether this client has any vendor recorded as a non-resident payee.

    False on any failure, and logged — the same defensive shape as
    gst_profile_for, but the safe direction is the OPPOSITE one and it is worth
    saying why. There, an unknown filing frequency defaults to monthly because
    monthly due dates fall earlier, so a wrongly-classified client is chased
    early and s.47 charges nothing for early. Here the choice is between a
    missing reminder and a phantom obligation on every client in the firm, and
    a calendar full of deadlines nobody owes is the failure that makes the
    real ones invisible.

    NULL residential_status does NOT count. It means nobody has established the
    vendor's residence, which the register already reports as a statutory gap;
    treating it as non-resident here would generate 27Q for every client whose
    vendor master predates migration 308, which is all of them.
    """
    try:
        from core.supabase_client import get_supabase
        q = (get_supabase().table("vendors").select("id")
             .eq("client_id", client_id)
             .eq("residential_status", "non_resident")
             .limit(1))
        if firm_id:
            q = q.eq("firm_id", firm_id)
        # limit(1): this is an existence question, and the calendar must not
        # read a row per vendor to answer it.
        return bool(q.execute().data)
    except Exception:  # noqa: BLE001 - a vendor read must not stop generation
        _logger.warning(
            "has_non_resident_vendors: could not read vendors for client %s — "
            "no 27Q obligation will be generated this run", client_id)
        return False


def collects_tax_from(client_id: str, firm_id: Optional[str], financial_year: str) -> Optional[date]:
    """The day in this year from which this client's own records show that it collects tax from its buyers (s.206C; s.394 from tax year 2026-27), or None.

    The first of April where it was already collecting: its TDS workspace holds a statement of tax collected for this year or the one before, or an invoice
    of last year collects. Otherwise the day of the first invoice of this year that collects (POST-A-590). A reminder every month to a client that collects
    nothing is how a calendar stops being read, so without either there is no obligation.

    None on a failed read, reported: the safe direction is `has_non_resident_vendors`' own."""
    try:
        if not firm_id:
            return None
        from core.db_provider import privileged_for
        from core.supabase_client import get_supabase
        years = [preceding_fy(financial_year), financial_year]
        db, began = privileged_for(get_supabase()), date(int(financial_year[:4]), 4, 1)
        if db.table("tds_returns").select("id").eq("firm_id", firm_id).eq("client_id", client_id).eq("return_type", "27EQ") \
                .in_("financial_year", years).limit(1).execute().data:
            return began
        from services import tcs_service
        first = tcs_service.first_collection(db, firm_id, client_id, began.replace(year=began.year - 1), began.replace(year=began.year + 1))
        return max(first, began) if first else None
    except Exception as exc:  # noqa: BLE001 - a failed read must not stop the calendar being written
        from core.observability import capture_soft_failure
        capture_soft_failure(exc, operation="compliance.collects_tax_from", firm_id=firm_id, client_id=client_id)
        return None


def has_gstin(client_id: str, firm_id: Optional[str] = None) -> bool:
    """Whether this client has a GST registration recorded at all.

    A GSTIN is only issued to a person registered under CGST Act s.25, and
    only a registered person owes GSTR-1 (s.37), GSTR-3B (s.39) or GSTR-9
    (s.44) — so a client with no GSTIN recorded owes none of them, and
    generating those obligations anyway tells an unregistered client it owes
    GST returns.

    True where the client cannot be read at all — a read failure, or no row
    for this client_id — the SAME direction gst_profile_for already takes for
    an unreadable filing frequency: an engagement's own client_id should
    always resolve to a real client, so a broken read is treated as "cannot
    tell", not as "definitely unregistered", and generation proceeds rather
    than silently dropping a real client's whole year of GST obligations.
    False only where the client WAS found and its `gstin` field is empty —
    which is the actual fact this function exists to answer, and the direction
    that stops an unregistered client being told it owes GST returns.

    Reads the PRIMARY registration only (`clients.gstin`, the same column
    `gst_profile_for` already reads for frequency and state) — not the
    additional `client_gst_registrations` rows GST-20 added. A client holding
    only an additional registration and no primary is not modelled anywhere
    else in this module either.
    """
    try:
        c = client_repo.find_by_id(client_id, firm_id=firm_id)
    except Exception:  # noqa: BLE001 - a client read must not stop generation
        _logger.warning("has_gstin: could not read client %s — GST obligations "
                        "will be generated as though registered", client_id)
        return True
    if c is None:
        return True
    return bool((c.get("gstin") or "").strip())


def names_annual_mca_filings(service_type: Optional[str]) -> bool:
    """Whether an engagement's service generates the company's annual filings (AOC-4 and MGT-7)."""
    s = (service_type or "").lower()
    return _names(s, "roc") or _names(s, "mca")


def _names(service_type: str, abbreviation: str) -> bool:
    """Does this service name MENTION a statutory abbreviation, rather than
    merely contain its letters?

    `"roc" in s` was the test, and "roc" sits inside "p-ROC-essing". So a
    service called "Payroll processing" — or "Invoice processing", or
    "Bookkeeping and processing" — generated AOC-4 and MGT-7 against a client
    that may not be a company at all, silently, for every financial year
    anybody generated. This module's own comments say twice over that a WRONG
    date in a CA's calendar is worse than a missing one, because a missing one
    is a gap somebody notices and a wrong one is trusted; two ROC filings
    conjured out of the word "processing" are exactly that.

    Anchored at the start of a word and NOT at the end, deliberately: "gstr-1
    filing" and "gstr" have to keep matching "gst", and every real false
    positive found by sweeping the four abbreviations against the service
    catalogue's own vocabulary was a mid-word one.

    Only the short abbreviations go through here. "advance tax", "income tax",
    "audit", "payroll" and "salary" are long enough or multi-word enough that
    they do not embed in anything a firm would name a service.
    """
    return re.search(r"\b" + re.escape(abbreviation), service_type) is not None


def _payroll_obligations(financial_year: str, salary_paid_on: Optional[dict] = None) -> list[dict]:
    """The statutory DEPOSITS one client's payroll owes for one FY.

    Running payroll is not a filing service, which is why this module said for
    so long that payroll "implies no filing obligations and returns []". That is
    true of the RETURN and false of the DEPOSIT: every month a payroll is run,
    three separate authorities are owed money on three different dates, and
    missing any of them costs interest that dwarfs the fee.

      EPF   15th of the following month — Employees' Provident Funds Scheme,
            2026, paras 24(2)(ix) and 28(3). A late deposit draws interest and
            damages (sections 127 and 128 of the Code, per para 20(7)); the
            12% a year under §7Q and up to 100% under §14B this used to give
            belong to the repealed 1952 Act and are not held as current.
      ESI   15th of the following month — ESI (General) Regulations 1950,
            reg. 31, and from November 2026 regs. 16 and 19 of those of 2026,
            the month's return and its payment. It was the 21st until the 2017
            amendment, so a date copied from older material is a week late.
            Form 8B has its own row (`_esi_form_8b_obligations`).
      TDS   7th of the following month — IT Act §192 with Rule 30(2) — EXCEPT
            March, which is 30 April. §201(1A)(ii) charges 1.5% a month from
            the date of DEDUCTION rather than the due date, so three weeks late
            on March costs two months of interest, not one.

    Every date comes from compliance_engine.payroll_deposit_due_dates, which has
    computed all three since the payroll module was built and which NOTHING has
    ever called. This is the caller.

    PROFESSIONAL TAX IS NOT HERE because each state fixes its own dates:
    `_professional_tax_obligations` gives them for the states the client has
    staff or a registration in, where the state's own text has been read, and
    names the rest.

    THE 24Q RETURN IS NOT HERE EITHER — it is emitted by `_tds_obligations`,
    quarterly, for a TDS engagement. Emitting it again from the payroll side
    would put the same deadline in the calendar twice for the clients where a
    firm runs both, and the dedup key is (obligation_type, period_start),
    which would not catch it.

    That sentence stood here while `_tds_obligations` emitted 26Q and 27Q and
    nothing else, so the quarterly salary statement was on no calendar at all
    and the docstring was the reason nobody looked (TDS-12). It is true now.
    What IS here is the monthly §192 DEPOSIT, which is a different obligation
    with a different date and a different penalty.
    """
    out: list[dict] = []
    for (y, m) in fy_months(financial_year):
        ps = date(y, m, 1)
        pe = ce.last_day_of_month(y, m)
        lbl = f"{month_name[m]} {y}"
        for dep in ce.payroll_deposit_due_dates(y, m):
            due = dep["due_date"]
            if dep["label"] == "TDS on salary":
                # The tax on salary is deducted when the salary is PAID, so a month whose salary was recorded as paid later is
                # dated from the payment (`ce.salary_tds_deposit_due_date`, POST-A-466); `redate_salary_deposit_obligation`
                # moves an obligation generated before the payment was recorded.
                due = ce.salary_tds_deposit_due_date(y, m, (salary_paid_on or {}).get(f"{y}-{m:02d}"))
            out.append(_spec(_PAYROLL_OBLIGATION_TYPE[dep["label"]], "Payroll",
                             f"{dep['label']} {lbl}", ps, pe, due))
    return out


# The obligation_type each deposit is recorded under. Stable strings, because
# the generator dedups on (obligation_type, period_start) — renaming one would
# make every existing row invisible to the dedup and generate the whole year
# again beside itself.
_PAYROLL_OBLIGATION_TYPE = {
    "EPF contribution": "EPF_DEPOSIT",
    "ESI contribution": "ESI_DEPOSIT",
    "TDS on salary": "TDS_SALARY_DEPOSIT",
}


# ── Explanation 2 to §139(1): WHICH ITR due date, and when we cannot say ─────
#
# ce.itr_due_date has known all three dates since it was written. What nothing
# knew was WHICH ONE APPLIES, so every backend caller passed is_audit=False and
# every client in the product was quoted 31 July. The frontend kept its own
# answer, and it was broken in exactly the place it mattered:
#
#     AUDIT_ENTITY_TYPES = new Set(["private_limited", "public_limited", ...])
#     isAuditCase(t) -> AUDIT_ENTITY_TYPES.has(t?.toLowerCase() ?? "")
#
# clients.entity_type is constrained by migration 001's CHECK to title-case
# spellings WITH SPACES — 'Private Limited', 'Public Limited' — and the client
# form writes exactly those. toLowerCase() yields 'private limited', which is
# not 'private_limited'. So the test failed on precisely the two multi-word
# values, which are precisely the companies; 'LLP', 'Partnership' and 'Trust'
# matched by luck. Four of the seven clients on this deployment are Private
# Limited, and every one of them was told 31 July.
#
# The rule therefore lives here, once, in apps/api — CLAUDE.md, "zero business
# logic in the frontend" — and normalise_entity_type folds underscores as well
# as spaces so this class of mismatch cannot come back through a different
# spelling.
#
# WHAT THE STATUTE ACTUALLY SAYS. Explanation 2 to §139(1) fixes the "due date"
# by the ASSESSEE, not by turnover:
#
#   (a)(i)   a COMPANY .......................................... 31 October
#   (a)(ii)  any other person whose accounts are required to be
#            audited under this Act or under any other law ...... 31 October
#   (a)(iii) a partner of a firm whose accounts are so audited
#            (and the spouse, where §5A applies) ................ 31 October
#   (aa)     a person required to furnish a report under §92E .... 30 November
#   (c)      any other case ..................................... 31 July
#
# ENTITY TYPE ALONE DOES NOT DECIDE IT, and treating it as though it does is
# how the frontend's table came to say a partnership firm is always an audit
# case. Only clause (a)(i) is settled by the entity type: a company is
# 31 October whatever its turnover, and its accounts are audited under
# Companies Act 2013 §139 read with §143 regardless of turnover in any event.
# For everyone else the trigger is a FIGURE nothing here holds:
#
#   * §44AB(a) — business turnover above ₹1 crore, or ₹10 crore where cash
#     receipts AND cash payments are each within 5% (second and third provisos);
#     §44AB(b) — ₹50 lakh of professional gross receipts; §44AB(e) with
#     §44AD(4)/(5);
#   * an LLP — LLP Act 2008 §34(4) with Rule 24(8): turnover above ₹40 lakh or
#     contribution above ₹25 lakh, which is not the §44AB test at all;
#   * a trust — §12A(1)(b), where total income before exemption exceeds the
#     basic exemption limit.
#
# So the answer is COMPUTED where it can be and REFUSED where it cannot, and
# the refusal comes back as a named gap — the house shape (payroll's
# statutory_gaps, the TDS register's, domain/reporting/ageing's unclassified
# vendors). Guessing "audited" for an LLP or a firm is the expensive direction:
# §234A charges 1% a month on the tax outstanding, §234F a fee of up to ₹5,000,
# and §80 forfeits the carry-forward of business and capital losses if the
# return is late. Being told 31 July when 31 October was available costs
# nothing but an early chase, which is the same reasoning gstr3b_due_date
# already applies to an unknown state code.
#
# §92E IS DELIBERATELY NOT A GAP. It is carried as a parameter so a caller that
# knows can say so, but nothing in the product records an international or
# specified domestic transaction, and a transfer-pricing warning attached to
# every client of every firm would be noise of exactly the kind that stops a
# compliance calendar being read — the same refusal _gst_obligations makes
# about IFF.

#: Every value the CHECK constraint on clients.entity_type allows — migration
#: 001's eight and the three migration 453 added (HUF, AOP, BOI).
#: tests/test_compliance_itr_due_date.py reads the CHECK out of the migrations
#: (the last one to define it, found by number) and walks it against this
#: tuple, so a value added to the schema cannot be left unclassified here —
#: which is the failure this whole block exists to make impossible.
CLIENT_ENTITY_TYPES: tuple[str, ...] = (
    "Proprietorship", "Partnership", "LLP", "Private Limited",
    "Public Limited", "Trust", "Society", "Individual",
    "HUF", "AOP", "BOI",
)

# Incorporated under the Companies Act 2013 — the assessees Explanation
# 2(a)(i) gives 31 October unconditionally. 'One Person Company' and
# 'Section 8' are companies in law and are recognised here so that adding
# either to the CHECK cannot silently drop a real company back to 31 July;
# 'opc' is the short code mca_companies.company_type uses, and
# apps/web/lib/entityObligations.ts recognises the identical set for the MCA
# gate — a claim that was TRUE of the sets and FALSE of the normalisations
# until 24-09-2026: that copy folded whitespace alone, so `private_limited` was
# a company here and not there, and this calendar generated AOC-4 and MGT-7 for
# a client whose MCA workspace the product refused to show.
# `shared/entity-type-vectors.json` runs both implementations over the same
# strings now, from
# `tests/test_which_entities_are_companies_act_companies.py`.
_COMPANIES_ACT_COMPANY = frozenset({
    "private limited",
    "public limited",
    "one person company",
    "opc",
    "section 8",
    "section 8 company",
})


def is_companies_act_company(entity_type: Optional[str]) -> bool:
    """Companies Act 2013 company — the only entity type that settles the ITR
    due date on its own (Explanation 2(a)(i) to §139(1))."""
    return normalise_entity_type(entity_type) in _COMPANIES_ACT_COMPANY


#: Entity types whose label is itself the statement that the client carries on
#: a business: a sole proprietorship is an individual's business, with no
#: existence apart from it. Such a client is row 2(ii) or row 3(i) of
#: Explanation 2 as substituted by the Finance Act 2026, never row 4, so its
#: earliest possible date is 31 August, not 31 July.
#:
#: A partnership firm and an LLP are deliberately NOT here, and that is a
#: reading of both Acts (POST-A-636, read on India Code on 06-12-2026, the text
#: in docs/compliance/sources/partnership-and-llp/). Each is FORMED to carry on
#: a business: Partnership Act 1932 s. 4 ("the profits of a business carried on
#: by all or any of them") and LLP Act 2008 s. 11(1)(a) ("associated for
#: carrying on a lawful business with a view to profit"). But row 3(i) asks
#: whether the assessee has "income from profits and gains of business or
#: profession" in the year, a head of income under the Income-tax Act, and
#: neither Act settles that. An LLP is a body corporate with perpetual
#: succession (s. 3) and goes on existing while not carrying on business, which
#: s. 75 provides for by striking it off; and rent from a house a firm owns is
#: charged under "Income from house property", not business (Income-tax Act 2025
#: s. 20(1) and s. 26(4), from tax year 2026-27; the 1961 Act's equivalent was
#: not read here). So row 4, 31 July, is not ruled out for either, and they keep
#: the earliest date of all until the client's business income is recorded.
_CARRIES_ON_BUSINESS = frozenset({"proprietorship", "sole proprietorship"})


def _explanation_2(fye: int, row: str, before_2026: str) -> str:
    """The provision that fixes the ITR due date for the year, as a person cites
    it. Up to FY 2024-25 Explanation 2 to §139(1) had lettered clauses; the
    Finance Act 2026 substituted a numbered table from 01-03-2026 (FY 2025-26);
    from tax year 2026-27 the Income-tax Act 2025's §263(1)(c) carries the same
    table, as substituted by s. 66 of that Act. The 2025 section is read from
    the confirmed map of old to new sections (domain/income_tax/act_2025,
    POST-B-119), not typed here."""
    if fye >= 2027:
        return (f"{act_2025.section_label('139', f'{fye - 1}-{str(fye)[-2:]}')}(1)(c), table row {row} (as "
                f"substituted by the Finance Act 2026)")
    if fye >= ce.UNAUDITED_BUSINESS_31_AUGUST_FROM_FY_END:
        return (f"IT Act §139(1), Explanation 2, table row {row} (as "
                f"substituted by the Finance Act 2026 from 01-03-2026)")
    return f"IT Act §139(1), Explanation 2{before_2026}"


def itr_due_date_for_client(financial_year: str,
                            entity_type: Optional[str] = None,
                            has_tax_audit_engagement: bool = False,
                            has_transfer_pricing_report: bool = False) -> dict:
    """The ITR due date for one client and one FY, and how sure we are.

    Returns
        due_date        ISO date — always a real date, never None. A calendar
                        with a hole in it is not the answer; a date the CA is
                        told is ASSUMED is.
        is_audit        whether the 31 October branch was taken.
        decided         True where the statute settles it on facts held here.
                        False means due_date is the EARLIEST date the facts held
                        do not rule out, taken because early costs nothing and
                        late costs §234A interest, a §234F fee and the §80
                        carry-forward.
        basis           the provision relied on, in words, for display.
        statutory_gaps  named, machine-readable, empty when decided.

    Pure and deterministic: every fact is a parameter, so the FY-boundary
    arithmetic and the statutory branching can be unit-tested without a
    database — the same reason gst_frequency and client_has_non_resident_vendors
    are parameters of obligations_for_service. itr_profile_for() does the
    reading.
    """
    fye = fy_end_year(financial_year)
    # The transfer-pricing report's section, from the confirmed map (POST-B-119): §92E, and §172 of the 2025 Act from tax year 2026-27.
    tp_section = (f"§{act_2025.section_2025('92E')} of the {act_2025.ACT_2025_NAME}" if fye >= 2027 else "§92E")

    if has_transfer_pricing_report:
        # Row 1 (Explanation 2(aa) before 2026), and it outranks the company
        # row: a company with a transfer-pricing report is 30 November.
        return {
            "financial_year": financial_year,
            "due_date": ce.itr_due_date(fye, has_transfer_pricing_report=True).isoformat(),
            "is_audit": True,
            "decided": True,
            "basis": (f"{_explanation_2(fye, '1', '(aa)')} — a report under "
                      f"{tp_section} is required, so the due date is 30 November."),
            "statutory_gaps": [],
        }

    if is_companies_act_company(entity_type):
        return {
            "financial_year": financial_year,
            "due_date": ce.itr_due_date(fye, is_audit=True).isoformat(),
            "is_audit": True,
            "decided": True,
            "basis": (f"{_explanation_2(fye, '2(i)', '(a)(i)')} — a "
                      f"{str(entity_type).strip()} is a company, whose due date "
                      "is 31 October whatever its turnover. Its accounts are "
                      "required to be audited under Companies Act 2013 §139 read "
                      "with §143 in any event."),
            "statutory_gaps": [],
        }

    if has_tax_audit_engagement:
        return {
            "financial_year": financial_year,
            "due_date": ce.itr_due_date(fye, is_audit=True).isoformat(),
            "is_audit": True,
            "decided": True,
            "basis": (f"{_explanation_2(fye, '2(ii)', '(a)(ii)')} — the "
                      "accounts are required to be audited: the firm holds an "
                      "active audit engagement for this client, so FY "
                      f"{financial_year} is 31 October."),
            "statutory_gaps": [],
        }

    new_table = fye >= ce.UNAUDITED_BUSINESS_31_AUGUST_FROM_FY_END
    shown = str(entity_type).strip() if entity_type else ""
    audit_tests = (
        "§44AB turns on the year's turnover or gross receipts (₹1 crore, or "
        "₹10 crore where cash receipts and cash payments are each within 5%; "
        "₹50 lakh for a profession), an LLP's audit on LLP Act 2008 §34(4) with "
        "Rule 24(8), a trust's on §12A(1)(b) — and no turnover, contribution or "
        "total income is held against this client."
    )
    record_audit = (
        f"Record an audit engagement for FY {financial_year} if the accounts "
        "are audited and the date becomes 31 October under "
        f"{_explanation_2(fye, '2(ii)', '(a)(ii)')}."
    )

    if new_table and normalise_entity_type(entity_type) in _CARRIES_ON_BUSINESS:
        # A business, audit unknown: row 3(i) (31 August) or row 2(ii) (31 October).
        return {
            "financial_year": financial_year,
            "due_date": ce.itr_due_date(fye, business_income_not_audited=True).isoformat(),
            "is_audit": False,
            "decided": False,
            "basis": (f"{_explanation_2(fye, '3(i)', '(c)')} — NOT SETTLED. A "
                      f"{shown} carries on a business, so the due date is "
                      "31 August where its accounts are not required to be "
                      "audited and 31 October where they are; the audit "
                      "question could not be settled from the facts held, so "
                      "the earlier date is shown."),
            "statutory_gaps": [
                f"ITR due date not settled for a {shown}: whether the accounts are "
                f"required to be audited is not established. {audit_tests} "
                f"31 August is shown, the earlier of the two dates. {record_audit}"
            ],
        }

    if new_table:
        four = (
            "From FY 2025-26 Explanation 2 has a further date: 31 August for "
            "income from business or profession whose accounts are not required "
            "to be audited. Whether this client has such income is not recorded "
            "either, so 31 July, the earliest date that could apply, is shown."
        )
        basis = (f"{_explanation_2(fye, '4', '(c)')} — NOT SETTLED. Neither the "
                 "audit question nor whether there is income from business or "
                 "profession could be settled from the facts held, so the "
                 "earliest date that could apply is shown.")
    else:
        four = "31 July is shown, the earlier of the two dates."
        basis = ("IT Act §139(1), Explanation 2(c) — NOT SETTLED. The audit "
                 "question could not be settled from the facts held, so the "
                 "earlier of the two dates is shown.")

    if shown:
        gap = (f"ITR due date not settled for a {shown}: whether the accounts are "
               f"required to be audited is not established. {audit_tests} "
               f"{four} {record_audit}")
    else:
        gap = ("ITR due date not settled: this client's entity type is not "
               "recorded, so not even the company test could be applied. "
               f"{_explanation_2(fye, '2(i)', '(a)(i)')} gives a company "
               f"31 October whatever its turnover. {four}")

    return {
        "financial_year": financial_year,
        "due_date": ce.itr_due_date(fye).isoformat(),
        "is_audit": False,
        "decided": False,
        "basis": basis,
        "statutory_gaps": [gap],
    }


def itr_profile_for(client_id: str,
                    firm_id: Optional[str] = None) -> tuple[Optional[str], bool]:
    """(entity_type, whether an ACTIVE audit engagement exists for this client).

    Defensive in the same shape as gst_profile_for and has_non_resident_vendors,
    and here BOTH failures point the same way: an unreadable client or an
    unreadable engagement list yields (None, False), which resolves to 31 July
    WITH A NAMED GAP. That is the honest direction — the earlier date, so the
    client is chased early rather than told a deadline that has passed, and the
    CA is told the question was not settled rather than shown a confident date.

    The substring test is `"audit" in service_type.lower()`, character for
    character the one obligations_for_service already uses to emit the
    TAX_AUDIT obligation. Two different tests would let one engagement produce
    a tax-audit deadline and a 31 July ITR deadline in the same calendar. The
    ACTIVE-status filter on top of it is generate_due's — a lapsed engagement
    is not evidence that this year's accounts are audited.
    """
    entity_type: Optional[str] = None
    try:
        c = client_repo.find_by_id(client_id, firm_id=firm_id) or {}
        entity_type = c.get("entity_type") or None
    except Exception:  # noqa: BLE001 - a missing client must not stop generation
        _logger.warning("itr_profile_for: could not read client %s", client_id)

    has_audit = False
    try:
        has_audit = has_active_audit_engagement(client_id, str(firm_id))
    except Exception:  # noqa: BLE001 - same reason; a read must not stop generation
        _logger.warning(
            "itr_profile_for: could not read engagements for client %s — the ITR "
            "due date will be reported as assumed", client_id)

    return entity_type, has_audit


def has_active_audit_engagement(client_id: str, firm_id: str) -> bool:
    """Whether an ACTIVE engagement of this client is an audit. It raises when the engagements cannot be read, for a caller that must not
    say "no audit" on an outage; `itr_profile_for` above is the one that carries on.

    The engagement's SCOPE, not its fees: asked as the caller, a rule on who reads fees would answer this question for a Partner and "no
    audit engagement" for everybody else (find_scope's docstring)."""
    return any(e.get("status") in _ACTIVE_ENGAGEMENT_STATUSES and "audit" in (e.get("service_type") or "").lower()
               for e in engagement_repo.find_scope(firm_id, client_id))


def has_active_engagement(client_id: str, firm_id: str) -> bool:
    """Whether this client has an engagement in an ACTIVE status (the three generate_due acts on).

    It answers from the engagement's scope and not its fees, so it gives the same answer to every role that may
    read the client's compliance. There is deliberately NO try/except: an engagement list that cannot be read is an
    error the route reports, never a False, because "no engagement is recorded" is a statement the Compliance tab
    prints to a CA and it must not be what an outage looks like.
    """
    return any(e.get("status") in _ACTIVE_ENGAGEMENT_STATUSES
               for e in engagement_repo.find_scope(firm_id, client_id))


def _itr_obligation(financial_year: str, *,
                    entity_type: Optional[str] = None,
                    has_tax_audit_engagement: bool = False,
                    has_transfer_pricing_report: bool = False) -> list[dict]:
    """The one ITR obligation, at the date Explanation 2 to §139(1) actually
    gives it.

    The keyword-only star is deliberate. The parameter this replaced was
    `is_audit: bool = False`, so a positional second argument used to be a
    boolean and is now an entity type — and `_itr_obligation(fy, True)` would
    otherwise quietly classify the client as an entity type named `True`.
    """
    fye = fy_end_year(financial_year)
    resolved = itr_due_date_for_client(
        financial_year, entity_type, has_tax_audit_engagement,
        has_transfer_pricing_report)
    spec = _spec("ITR", "Income Tax", f"ITR FY {financial_year}",
                 date(fye - 1, 4, 1), date(fye, 3, 31), resolved["due_date"])
    # Carried BESIDE the spec rather than inside the record payload: the
    # generator writes a fixed column list to compliance_records, so an extra
    # key here reaches the caller and never the table. A gap that only exists
    # in a log is the failure this shape was invented to fix.
    spec["due_date_basis"] = resolved["basis"]
    if resolved["statutory_gaps"]:
        spec["statutory_gaps"] = resolved["statutory_gaps"]
    return [spec]


def _advance_tax_obligations(financial_year: str) -> list[dict]:
    fye = fy_end_year(financial_year)
    out = []
    for inst in ce.advance_tax_due_dates(fye):
        due = inst["due_date"]
        out.append(_spec("ADVANCE_TAX", "Income Tax",
                         f"Advance Tax {inst['cumulative_percentage']}% (FY {financial_year})",
                         due, due, due))   # period_start = due date → distinct per installment
    return out


def _roc_obligations(financial_year: str, agm_date: Optional[str] = None,
                     company_kinds: tuple[bool, bool] = (False, False)) -> list[dict]:
    """ROC annual filings. AOC-4 within 30 days of AGM, MGT-7 within 60 (Companies Act
    §137/§92). When the AGM date is unknown, fall back to the statutory latest AGM
    (30 Sep following FY end). A One Person Company's AOC-4 is due 180 days from the close of
    the year whatever the date (§137(1), third proviso; `aoc4_due_date`)."""
    fye = fy_end_year(financial_year)
    agm = ce_date(agm_date) if agm_date else date(fye, 9, 30)
    ps, pe = date(fye - 1, 4, 1), date(fye, 3, 31)
    return [
        _spec("MCA_AOC4", "MCA", f"AOC-4 FY {financial_year}", ps, pe,
              aoc4_due_date(financial_year, agm, company_kinds)),
        _spec("MCA_MGT7", "MCA", f"MGT-7 FY {financial_year}", ps, pe, ce.mca_due_date(agm, "MGT-7")),
    ]


def _llp_obligations(financial_year: str) -> list[dict]:
    """An LLP's two yearly filings with the Registrar: Form 11 (LLP Act 2008 s.35(1)) and Form 8 (s.34(3) with rule 24(4))."""
    fye = fy_end_year(financial_year)
    ps, pe = date(fye - 1, 4, 1), date(fye, 3, 31)
    return [
        _spec("LLP_FORM_11", "MCA", f"LLP Form 11 FY {financial_year}", ps, pe, ce.llp_form_11_due_date(fye)),
        _spec("LLP_FORM_8", "MCA", f"LLP Form 8 FY {financial_year}", ps, pe, ce.llp_form_8_due_date(fye)),
    ]


def _registrar_obligations(financial_year: str, entity_type: Optional[str], agm_date: Optional[str], company_kinds: tuple[bool, bool]) -> list[dict]:
    """What the client files with the Registrar in a year, by what it is (POST-A-614). A company files AOC-4 and MGT-7 under the Companies Act and an LLP files Forms 11
    and 8 under its own; an LLP was given the company's two. A client whose kind is not recorded keeps the company's, as before: every caller that has read the client
    has it. A proprietorship, a partnership firm, a trust and the rest file nothing there."""
    kind = normalise_entity_type(entity_type)
    if kind == "llp":
        return _llp_obligations(financial_year)
    if kind and not is_companies_act_company(entity_type):
        return []
    return _roc_obligations(financial_year, agm_date, company_kinds)


def _tax_audit_obligation(financial_year: str) -> list[dict]:
    """The s.44AB audit report — due on the SPECIFIED DATE, not the return's.

    This dated the report at ce.itr_due_date(fye, is_audit=True), i.e. the
    31 October the RETURN is due. Explanation (ii) to s.44AB makes the
    specified date one month prior to that — 30 September — so the calendar
    showed every audit client a deadline a month late, on the obligation whose
    lateness carries s.271B (0.5% of turnover, capped at Rs 1,50,000). It is
    also the wrong sequence: the return's own s.139(1) date assumes the report
    is already on record.

    ce.tax_audit_report_due_date derives it from the return's date rather than
    stating it, so a CBDT extension of one moves the other.

    THE ORDINARY DATE, for every client: nothing in the product records that a
    client needs a s.92E report, whose audit report is due 30 October. The
    ordinary date is a month earlier, so it cannot make that report late; the
    Tax Audit Tracker names both (POST-C-101).
    """
    fye = fy_end_year(financial_year)
    return [_spec("TAX_AUDIT", "Income Tax", f"Tax Audit FY {financial_year}",
                  date(fye - 1, 4, 1), date(fye, 3, 31),
                  ce.tax_audit_report_due_date(fye))]


def ce_date(v) -> date:
    return v if isinstance(v, date) else date.fromisoformat(str(v)[:10])


def _pretty_due_date(v) -> str:
    """"DD Mon YYYY", matching the "%d %b %Y" convention already used for a
    due date shown to a human elsewhere in this codebase (domain/
    ai_insight_service.py, domain/notification_fixtures.py) — apex-overview-
    practice-06's escalation message used to interpolate the raw ISO string
    (`2026-09-20`) instead. Falls back to the raw string rather than raising:
    a malformed due_date must not turn a best-effort notification fatal."""
    try:
        return ce_date(v).strftime("%d %b %Y")
    except (TypeError, ValueError):
        return str(v)


def obligations_for_service(service_type: str, financial_year: str,
                            agm_date: Optional[str] = None,
                            gst_frequency: str = ce.MONTHLY,
                            gst_state_code: Optional[str] = None,
                            client_has_non_resident_vendors: bool = False,
                            client_collects_tax_from: Optional[date] = None,
                            entity_type: Optional[str] = None,
                            client_has_tax_audit_engagement: bool = False,
                            client_has_gstin: bool = True,
                            gst_registered_from: Optional[date] = None,
                            gst_registered_until: Optional[date] = None,
                            salary_paid_on: Optional[dict] = None,
                            gst_registration_type: Optional[str] = None,
                            gst_owes_9c: Optional[bool] = None,
                            company_kinds: tuple[bool, bool] = (False, False),
                            other_gst_registrations: Sequence[_gst_types.Registration] = ()) -> list[dict]:
    """Deterministic, pure: the statutory obligations a service engagement implies for
    one FY. Keyword-matched on service_type. Accounting and bookkeeping imply no
    filing obligations and return [].

    PAYROLL USED TO BE IN THAT SENTENCE and should not have been. It implies no
    RETURN, which is what the sentence meant, but it implies three DEPOSITS
    every month — EPF, ESI and salary TDS — to three authorities on two
    different dates. See _payroll_obligations.

    client_has_non_resident_vendors is passed IN rather than looked up here, so
    this stays pure and unit-testable — the same reason gst_frequency and
    gst_state_code are parameters. has_non_resident_vendors() does the reading.
    Defaults to False, so every existing caller keeps generating exactly the
    obligations it generated before.

    entity_type and client_has_tax_audit_engagement are the same shape and the
    same contract: itr_profile_for() reads them, this stays pure, and the
    defaults reproduce the previous behaviour exactly — an unknown entity type
    is the undecided case, which is 31 July WITH a named gap on the spec rather
    than 31 July stated as fact. See itr_due_date_for_client.

    client_has_tax_audit_engagement is a fact about the CLIENT, not about this
    engagement: a firm commonly holds one engagement for the return and another
    for the audit, and the audit one is what makes the return's due date
    31 October under Explanation 2(a)(ii) to §139(1). Reading it off
    `service_type` alone would give the same client two different answers
    depending on which engagement generation happened to be running.

    client_has_gstin is the same shape again — has_gstin() does the reading —
    but defaults to True rather than False, because generating the GST specs
    is the PRE-EXISTING behaviour: a caller that does not pass it (there was
    only one, before this) keeps generating exactly the obligations it
    generated before. Only a caller that has actually checked and found no
    GSTIN recorded should pass False, since only a registered person owes
    GSTR-1/3B/9 at all.
    """
    s = (service_type or "").lower()
    specs: list[dict] = []
    if _names(s, "gst") and client_has_gstin:
        specs += _with_the_other_registrations(
            _gst_obligations(financial_year, gst_frequency, gst_state_code, gst_registered_from, gst_registration_type, gst_owes_9c,
                             gst_registered_until),
            financial_year, other_gst_registrations)
    if _names(s, "tds"):
        specs += _tds_obligations(financial_year, client_has_non_resident_vendors, client_collects_tax_from)
    if "advance tax" in s:
        specs += _advance_tax_obligations(financial_year)
    elif _names(s, "itr") or "income tax" in s:
        specs += _itr_obligation(
            financial_year,
            entity_type=entity_type,
            # An engagement that names an audit ITSELF establishes the audit,
            # so a single "Income Tax Return and Tax Audit" engagement answers
            # its own question without a second lookup.
            has_tax_audit_engagement=client_has_tax_audit_engagement or "audit" in s)
    if names_annual_mca_filings(s):
        specs += _registrar_obligations(financial_year, entity_type, agm_date, company_kinds)
    if "audit" in s:
        specs += _tax_audit_obligation(financial_year)
    if "payroll" in s or "salary" in s:
        specs += _payroll_obligations(financial_year, salary_paid_on)
    return specs


def escalation_tier(days_to_due: int) -> Optional[str]:
    """Most-urgent applicable escalation tier, or None. (overdue / due tomorrow /
    due in 3 / due in 7)."""
    if days_to_due < 0:
        return "overdue"
    if days_to_due <= 1:
        return "due_1"
    if days_to_due <= 3:
        return "due_3"
    if days_to_due <= 7:
        return "due_7"
    return None


def aggregate_dashboard(records: list[dict], today: Optional[date] = None) -> dict:
    """Pure aggregation for the Practice → Compliance dashboard."""
    today = today or ist_today()
    week_end = (today + timedelta(days=7)).isoformat()
    month_end = ce.last_day_of_month(today.year, today.month).isoformat()
    today_s = today.isoformat()

    def _due(r):
        return str(r.get("due_date", ""))[:10]

    open_recs = [r for r in records if _OPEN_OBLIGATION(r.get("status"))]
    # The one rule (`domain/practice/compliance_overdue`): by its date, or moved to "Overdue" by hand. This asked the date alone, so a
    # hand-set "Overdue" with a date ahead was an open obligation counted nowhere as late, on the tile beside the Deadlines screen.
    overdue = [r for r in open_recs if is_overdue(r, today)]
    due_week = [r for r in open_recs if today_s <= _due(r) <= week_end]
    due_month = [r for r in open_recs if today_s <= _due(r) <= month_end]

    by_staff: dict = {}
    by_client: dict = {}
    for r in open_recs:
        staff = r.get("preparer_id") or r.get("assigned_to") or "unassigned"
        cl = r.get("client_id") or "unknown"
        late = is_overdue(r, today)
        for bucket, key in ((by_staff, staff), (by_client, cl)):
            slot = bucket.setdefault(key, {"key": key, "obligations": 0, "overdue": 0})
            slot["obligations"] += 1
            if late:
                slot["overdue"] += 1

    return {
        "summary": {
            "total_obligations": len(records),
            "open_obligations": len(open_recs),
            "due_this_week": len(due_week),
            "due_this_month": len(due_month),
            "overdue": len(overdue),
        },
        "by_staff": sorted(by_staff.values(), key=lambda x: (-x["overdue"], -x["obligations"])),
        "by_client": sorted(by_client.values(), key=lambda x: (-x["overdue"], -x["obligations"])),
    }


# ── DB-backed operations (reuse mock-aware repos) ────────────────────────────

def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _records_for(firm_id: str, client_id: Optional[str] = None) -> list[dict]:
    from services.compliance_record_service import compliance_record_service
    return compliance_record_service.list_records(firm_id=firm_id, client_id=client_id)


def _this_year_and_still_open(firm_id: str, since: str) -> list[dict]:
    """The firm's obligations due on or after `since`, whatever became of them, and those due before it that are not settled. Two reads the
    database bounds, which cannot return a row twice: `due_date` is NOT NULL and the two ranges do not meet."""
    from services.compliance_record_service import compliance_record_service
    day_before = (date.fromisoformat(since) - timedelta(days=1)).isoformat()
    return (compliance_record_service.list_records(firm_id=firm_id, exclude_statuses=list(SETTLED), due_to=day_before)
            + compliance_record_service.list_records(firm_id=firm_id, due_from=since))


def _audit_timeline_generate(firm_id: str, rec: dict, actor: Optional[dict], source: str = "compliance_generation") -> None:
    actor = actor or {}
    try:
        from services.audit_service import log_event
        log_event(firm_id, "compliance_record", rec.get("id"), "create",
                  actor_id=actor.get("auth_user_id"), actor_email=actor.get("email"),
                  new_data={"obligation_type": rec.get("obligation_type"),
                            "due_date": rec.get("due_date"), "engagement_id": rec.get("engagement_id")},
                  metadata={"source": source})
    except Exception as exc:  # pragma: no cover
        capture_soft_failure(exc, operation="compliance.generated.audit", firm_id=firm_id, record_id=rec.get("id"))
    try:
        from services.timeline_service import timeline_service
        timeline_service.log(rec.get("client_id", ""), "compliance", "Compliance Obligation Created",
                             f"{rec.get('period_label') or str(rec.get('obligation_type') or 'Obligation').replace('_', ' ')} "
                             f"due {day_text(rec.get('due_date'))}", "info",
                             firm_id=firm_id, entity_type="compliance_record", entity_id=rec.get("id"))
    except Exception as exc:  # pragma: no cover
        capture_soft_failure(exc, operation="compliance.generated.timeline", firm_id=firm_id, record_id=rec.get("id"))


#: The returns a person may add to the deadline list by hand from a firm-level tracker (POST-B-326), with the family each is filed under
#: and the name a person reads. Everything else is generated from the client's engagements and registrations.
HAND_ADDED_RETURNS: dict[str, tuple[str, str]] = {
    "GSTR1": ("GST", "GSTR-1"), "GSTR3B": ("GST", "GSTR-3B"), "GSTR9": ("GST", "GSTR-9"), "ITR": ("Income Tax", "ITR"),
}


class AlreadyOnTheList(ValueError):
    """The client already has this return for this period on the deadline list; nothing was added."""


def _hand_added_label(obligation_type: str, period_start: str, period_end: str) -> str:
    """A period label in the generator's own shape: "GSTR-1 April 2026" for one calendar month, "GSTR-9 FY 2026-27" for a return of a
    financial year, and the two days otherwise (a quarter added by hand says its own bounds rather than a name that could be wrong)."""
    shown = HAND_ADDED_RETURNS[obligation_type][1]
    start, end = date.fromisoformat(period_start[:10]), date.fromisoformat(period_end[:10])
    if obligation_type in ("GSTR9", "ITR"):
        return f"{shown} FY {ist_fy_label(start)}"
    if start.day == 1 and end == ce.last_day_of_month(start.year, start.month):
        return f"{shown} {month_name[start.month]} {start.year}"
    return f"{shown} {day_text(start)} to {day_text(end)}"


def add_one(firm_id: str, client_id: str, obligation_type: str, *, period_start: str, period_end: str, due_date: str,
            notes: Optional[str] = None, actor: Optional[dict] = None) -> dict:
    """One return a person adds to the deadline list by hand, NOT STARTED, as an ordinary obligation (POST-B-326).

    The firm-level GST and income-tax trackers used to add a row to `compliance_calendar`, a second deadline table, so a return added
    there was on the tracker and on no other screen. It is an obligation now, keyed the way the generator keys one (firm, client, kind,
    period start; migration 108's index), so the generator never adds it a second time and every screen that reads the list sees it.
    It is never added filed: recording a filing is the obligation's own door, which writes the filing row that locks the period."""
    if obligation_type not in HAND_ADDED_RETURNS:
        raise ValueError(f"{obligation_type} cannot be added by hand here.")
    existing = compliance_records_repo.find_all(firm_id=firm_id, client_id=client_id, include_practice=True)
    if any(r.get("obligation_type") == obligation_type and str(r.get("period_start") or "")[:10] == period_start[:10]
           for r in existing):
        raise AlreadyOnTheList(
            f"This client already has a {HAND_ADDED_RETURNS[obligation_type][1]} on the deadline list for the period starting "
            f"{day_text(period_start[:10])}. Nothing was added.")
    rec = compliance_records_repo.create({
        "firm_id": firm_id, "client_id": client_id, "engagement_id": None,
        "compliance_type": HAND_ADDED_RETURNS[obligation_type][0], "obligation_type": obligation_type,
        "period_label": _hand_added_label(obligation_type, period_start, period_end),
        "period_start": period_start[:10], "period_end": period_end[:10], "due_date": due_date[:10],
        "status": "Not Started", "priority": "medium", "notes": notes,
    })
    _audit_timeline_generate(firm_id, rec, actor, source="added_by_hand")
    return rec


def keep_one_for_a_record(firm_id: str, client_id: str, spec: dict, actor: Optional[dict], source: str) -> dict:
    """The obligation a recorded fact brings (POST-A-592: a payment whose tax goes with a statement of its own), added once for its kind and period and left as it is where
    it stands already. `spec` is the generator's own shape. A live extension of the due date is applied as it is to every other."""
    for row in compliance_records_repo.find_all(firm_id=firm_id, client_id=client_id, include_practice=True):
        if row.get("obligation_type") == spec["obligation_type"] and str(row.get("period_start") or "")[:10] == spec["period_start"]:
            return row
    rec = compliance_records_repo.create({"firm_id": firm_id, "client_id": client_id, "engagement_id": None, "priority": "medium", **spec, "status": "Not Started"})
    _audit_timeline_generate(firm_id, rec, actor, source=source)
    _apply_extensions(firm_id, client_id)
    return rec


def _reconcile_stale_gst_obligations(firm_id: str, client_id: str, financial_year: str,
                                     specs: list[dict], existing: list[dict],
                                     *, owns_the_gst_leg: bool) -> tuple[set, set, list[str]]:
    """A GST filing-frequency switch (Rule 61A) reuses the SAME period_start
    keys the OLD frequency's obligations already occupy — a monthly and a
    quarterly GSTR-1/GSTR-3B/PMT-06 both start on the 1st of a month — so the
    narrow (obligation_type, period_start) dedup key the insert loop used to
    use alone treats a stale MONTHLY row as "already generated" and silently
    skips the correct QUARTERLY one at the same period_start. Confirmed on
    Apex Trading Solutions: monthly obligations generated 04-07-2026, switched
    to quarterly 29-08-2026, and every one of the 8 quarterly GSTR1/GSTR3B
    rows collided with a stale monthly row and was skipped — while PMT-06,
    whose period_start (the 1st of the FIRST TWO months of each quarter) does
    NOT collide with a monthly GSTR1/GSTR3B period_start, generated fine.

    Only GSTR1/GSTR3B/PMT06 are frequency-shaped (see
    _GST_FREQUENCY_SENSITIVE_TYPES); every other obligation type keeps the
    caller's own narrow-key dedup, untouched.

    Scoped to the financial year being generated — a row from an earlier or
    later year cannot collide with this year's period_start values anyway,
    but there is no reason to walk the client's whole compliance history to
    find that out.

    Returns
        seen3        {(obligation_type, period_start, period_end)} already on
                    file and matching a CURRENT spec exactly — the wider key
                    the caller's insert loop dedupes the frequency-sensitive
                    specs on.
        blocked_ps   {(obligation_type, period_start)} of a row that does NOT
                    match a current spec but was left in place because real
                    work is already on it (not "Not Started") — the narrow
                    key at that period_start is still occupied in the
                    database (migrations 108/168's partial unique index), so
                    the caller must not attempt to insert a new spec there.
        gaps         one sentence per row in blocked_ps, for the caller to
                    fold into its own statutory_gaps — the same "named,
                    machine-readable, beside the obligation it is about"
                    shape as every other gap this module reports. A row this
                    function silently reconciles needs no sentence; one it
                    could not touch does.

    Every OTHER row (Not Started, and not matching a current spec) is
    soft-deleted here — the partial unique index only applies WHERE
    deleted_at IS NULL, so this is what frees the period_start for the new,
    differently-shaped spec to be inserted at.

    ONLY AN ENGAGEMENT THAT OWNS THE GST LEG MAY RECONCILE IT.
    ``specs`` is what ONE engagement implies, and "a GST row that matches no
    current spec is stale" is true only of the engagement that was supposed to
    produce GST rows. An engagement for the return, the TDS statements or
    payroll has no GST specs at all, so to it every GST row of the client
    "matched no current spec" and every Not Started one was soft-deleted --
    the GST engagement's rows too. Measured on a client with a GST and an ITR
    engagement: 26 obligations, generate the ITR engagement, 2 left (24 GST
    rows gone); the next sweep (``generate_due``) deleted and recreated them
    on every run, and which rows survived depended on engagement order. The
    caller says whether this is the GST leg (``owns_the_gst_leg``) and, when
    it is not, nothing is read or deleted. No default: a caller must decide.
    """
    if not owns_the_gst_leg:
        return set(), set(), []
    fy_start, fy_end = fy_bounds(financial_year)
    gst_specs = [s for s in specs if s["obligation_type"] in _GST_PROFILE_SENSITIVE_TYPES]
    spec_keys3 = {(s["obligation_type"], s["period_start"], s["period_end"]) for s in gst_specs}

    seen3: set = set()
    blocked_ps: set = set()
    gaps: list[str] = []
    for r in existing:
        otype = r.get("obligation_type")
        if otype not in _GST_PROFILE_SENSITIVE_TYPES:
            continue
        ps = str(r.get("period_start") or "")[:10]
        if not (fy_start <= ps <= fy_end):
            continue
        pe = str(r.get("period_end") or "")[:10]
        key3 = (otype, ps, pe)
        if key3 in spec_keys3:
            seen3.add(key3)
            continue
        if (r.get("status") or "Not Started") != "Not Started":
            label = r.get("period_label") or f"{otype} for the period starting {ps}"
            gaps.append(
                f"{label} is {r.get('status')} and was not replaced when the GST "
                "filing frequency, the registration type or the registration date changed — a CA should reconcile it manually."
            )
            blocked_ps.add((otype, ps))
            continue
        compliance_records_repo.soft_delete(r["id"], firm_id=firm_id, client_id=client_id)
    return seen3, blocked_ps, gaps


#: Said when a newly generated obligation could not be given a recorded extension's date (POST-B-324).
EXTENSION_NOT_APPLIED = ("A due-date extension recorded for these periods could not be applied just now, so the dates shown are the "
                         "rule's. Generate again to apply it.")


def _apply_extensions(firm_id: str, client_id: str) -> Optional[str]:
    """After a client's obligations are generated, give the ones a live extension covers its date (POST-B-324, migration 803).
    A failure leaves the rule's dates and is said, never swallowed."""
    from services import due_date_extension_service
    try:
        due_date_extension_service.apply_for_client(firm_id, client_id)
        return None
    except Exception as exc:  # noqa: BLE001 - the obligations are created; a missed extension is reported and named
        capture_soft_failure(exc, operation="compliance.apply_due_date_extensions", firm_id=firm_id, client_id=client_id)
        return EXTENSION_NOT_APPLIED


def _note_extension_gap(out: dict, gap: Optional[str]) -> None:
    if gap:
        out["statutory_gaps"] = sorted(set(out.get("statutory_gaps", [])) | {gap})


def _owed_under_an_engagement(firm_id: Optional[str], engagement: dict, financial_year: str,
                              agm_date: Optional[str] = None) -> tuple[list[dict], list[dict], set[str]]:
    """What one engagement implies for a year, read and never written: (every obligation, the professional-tax ones among them, the sentences
    saying what could not be decided or is not on the calendar). The generator writes the first; `calendar_notes` shows the last."""
    client_id = engagement["client_id"]
    freq, state_code = gst_profile_for(client_id, firm_id)
    # Read once per engagement, not once per obligation — Rule 31A(1)(b)(i)'s 27Q
    # is generated only for a client that actually pays a non-resident.
    non_resident = has_non_resident_vendors(client_id, firm_id)
    on_tds = _names((engagement.get("service_type") or "").lower(), "tds")
    # The ITR due date is 31 July or 31 October by Explanation 2 to §139(1), and
    # which one is a fact about the CLIENT — its entity type, and whether its
    # accounts are audited — not about this engagement. Read once, here.
    entity_type, tax_audit_engagement = itr_profile_for(client_id, firm_id)
    # Only a registered person owes GSTR-1/3B/9 (CGST Act ss.25, 37, 39, 44),
    # so a GST leg of this engagement is generated only for a client who has
    # a GSTIN recorded — never for the mere fact of a "GST" service type.
    gstin_recorded = has_gstin(client_id, firm_id)
    gst_leg = _names((engagement.get("service_type") or "").lower(), "gst") and gstin_recorded
    reg_type, owes_9c, gstr9c_gap = (gst_return_profile(client_id, firm_id, financial_year) if gst_leg else (None, None, None))
    registered_until = gst_registered_until(client_id, firm_id)
    specs = obligations_for_service(engagement.get("service_type", ""), financial_year,
                                    agm_date or agm_date_for(client_id, firm_id, financial_year),
                                    freq, state_code, non_resident,
                                    client_collects_tax_from=collects_tax_from(client_id, firm_id, financial_year) if on_tds else None,
                                    entity_type=entity_type,
                                    client_has_tax_audit_engagement=tax_audit_engagement,
                                    client_has_gstin=gstin_recorded,
                                    gst_registered_from=gst_registered_from(client_id, firm_id),
                                    gst_registered_until=registered_until,
                                    salary_paid_on=_salary_paid_on_for(engagement.get("service_type", ""), client_id,
                                                                       firm_id, financial_year),
                                    gst_registration_type=reg_type, gst_owes_9c=owes_9c,
                                    other_gst_registrations=other_gst_registrations(client_id, firm_id) if gst_leg else (),
                                    company_kinds=(company_kinds_for(client_id, firm_id)
                                                   if names_annual_mca_filings(engagement.get("service_type")) else (False, False)))
    pt_specs, pt_gaps = _professional_tax_obligations(
        financial_year, professional_tax_states_for(engagement.get("service_type", ""), client_id, firm_id))
    esi_specs, esi_gaps = _esi_form_8b_obligations(
        financial_year, in_esi_for(engagement.get("service_type", ""), client_id, firm_id))
    labour_specs, labour_said = _labour_annual_return_obligation(
        financial_year, labour_annual_return_for(engagement.get("service_type", ""), client_id, firm_id))
    lwf_specs, lwf_gaps = _lwf_obligations(financial_year, lwf_answers_for(engagement.get("service_type", ""), client_id, firm_id))
    specs = owed_since(specs + pt_specs + esi_specs + labour_specs + lwf_specs, client_began_on(client_id, firm_id))
    said = {g for spec in specs for g in spec.get("statutory_gaps", ())} | set(pt_gaps) | set(esi_gaps) | set(labour_said) | set(lwf_gaps) | ({gstr9c_gap} if gstr9c_gap else set())
    final_return = final_gst_return_note(financial_year, registered_until) if gst_leg else None
    return specs, pt_specs, said | ({final_return} if final_return else set())


def generate_for_engagement(firm_id: str, engagement: dict, financial_year: str,
                            actor: Optional[dict] = None, agm_date: Optional[str] = None) -> dict:
    """Idempotently generate obligations for one engagement + FY. One obligation per
    (obligation_type, period_start); re-running creates no duplicates.

    GSTR1/GSTR3B/PMT06 are the exception — see _reconcile_stale_gst_obligations.
    Their dedup key widens to (obligation_type, period_start, period_end)
    because those three change SHAPE with the client's GST filing frequency,
    and a stale row from the old frequency is soft-deleted to make room for
    the new one rather than silently blocking it."""
    client_id = engagement["client_id"]
    specs, pt_specs, said = _owed_under_an_engagement(firm_id, engagement, financial_year, agm_date)
    existing = compliance_records_repo.find_all(firm_id=firm_id, client_id=client_id)
    stale_pt, pt_left = _stale_professional_tax_rows(pt_specs, existing)
    for r in stale_pt:
        compliance_records_repo.soft_delete(r["id"], firm_id=firm_id, client_id=client_id)
    seen = {(r.get("obligation_type"), str(r.get("period_start"))[:10])
            for r in existing if r.get("obligation_type")}
    # GSTR1/GSTR3B/PMT06 reconcile on the WIDER (obligation_type, period_start,
    # period_end) key — see _reconcile_stale_gst_obligations. A stale row a
    # frequency switch left behind is soft-deleted here (freeing its
    # period_start for the correctly-shaped spec below); a row with real work
    # on it is left alone and named in reconciliation_gaps instead.
    # Only an engagement that names GST reconciles the client's GST rows: to an
    # ITR, TDS or payroll engagement they belong to somebody else, not to a
    # frequency it no longer implies.
    seen3, blocked_ps, reconciliation_gaps = _reconcile_stale_gst_obligations(
        firm_id, client_id, financial_year, specs, existing,
        owns_the_gst_leg=_names((engagement.get("service_type") or "").lower(), "gst"))
    generated: list[str] = []
    skipped = 0
    now = _now_iso()
    for s in specs:
        otype = s["obligation_type"]
        if otype in _GST_PROFILE_SENSITIVE_TYPES:
            key3 = (otype, s["period_start"], s["period_end"])
            if key3 in seen3 or (otype, s["period_start"]) in blocked_ps:
                skipped += 1
                continue
        else:
            key = (otype, s["period_start"])
            if key in seen:
                skipped += 1
                continue
        payload = {
            "firm_id": firm_id, "client_id": client_id, "engagement_id": engagement["id"],
            "compliance_type": s["compliance_type"], "obligation_type": s["obligation_type"],
            "period_label": s["period_label"], "period_start": s["period_start"],
            "period_end": s["period_end"], "due_date": s["due_date"],
            "status": "Not Started", "priority": "medium",
            "preparer_id": engagement.get("assigned_to"),
            "reviewer_id": engagement.get("reviewer_id"),
            "approver_id": engagement.get("partner_id"),
            "assigned_to": engagement.get("assigned_to"),
            "assigned_at": now if engagement.get("assigned_to") else None,
        }
        rec = compliance_records_repo.create(payload)
        if otype in _GST_PROFILE_SENSITIVE_TYPES:
            seen3.add((otype, s["period_start"], s["period_end"]))
        else:
            seen.add((otype, s["period_start"]))
        generated.append(rec["id"])
        _audit_timeline_generate(firm_id, rec, actor)
    out = {"generated": len(generated), "skipped": skipped, "generated_ids": generated}
    # Named, machine-readable, and beside the obligation it is about — the same
    # shape payroll's statutory_gaps and the TDS register's use. Reported for
    # every spec that carried one, INCLUDING the ones dedup skipped: an
    # assumed due date already on the row is still assumed on the second run,
    # and a gap that stops being reported the moment it has been written is a
    # gap nobody ever sees. reconciliation_gaps join the same list — a row a
    # frequency switch could not safely replace is exactly that kind of gap.
    gaps = sorted(said | set(reconciliation_gaps) | set(pt_left))
    if gaps:
        out["statutory_gaps"] = gaps
    _note_extension_gap(out, _apply_extensions(firm_id, client_id) if generated else None)
    return out


def _owed_with_no_engagement(firm_id: Optional[str], client_id: str, financial_year: str) -> tuple[list[dict], set[str]]:
    """The GST baseline of a client with a GSTIN and no live engagement, read and never written: (the obligations, the sentences)."""
    freq, state_code = gst_profile_for(client_id, firm_id)
    reg_type, owes_9c, gst_note = gst_return_profile(client_id, firm_id, financial_year)
    registered_until = gst_registered_until(client_id, firm_id)
    specs = _with_the_other_registrations(
        _gst_obligations(financial_year, freq, state_code, gst_registered_from(client_id, firm_id), reg_type, owes_9c, registered_until),
        financial_year, other_gst_registrations(client_id, firm_id))
    return owed_since(specs, client_began_on(client_id, firm_id)), {n for n in (gst_note, final_gst_return_note(financial_year, registered_until)) if n}


def calendar_notes(firm_id: str, client_id: str, financial_year: Optional[str] = None) -> list[str]:
    """What the calendar of one client does not hold for a year, or could not decide, in the words the generation uses (POST-A-852). The
    generator returned these to whoever pressed the button and the nightly run returned them to nobody, so no screen ever showed one. Reads
    only."""
    fy = financial_year or _current_fy()
    live = [e for e in engagement_repo.find_scope(firm_id, client_id) if e.get("status") in _ACTIVE_ENGAGEMENT_STATUSES]
    said: set[str] = set()
    for e in live:
        said |= _owed_under_an_engagement(firm_id, e, fy)[2]
    if not live and has_gstin(client_id, firm_id):
        said |= _owed_with_no_engagement(firm_id, client_id, fy)[1]
    return sorted(said)


def generate_default_for_client(firm_id: str, client_id: str, financial_year: str,
                                actor: Optional[dict] = None) -> dict:
    """No-engagement fallback. A client with zero active fee_engagements rows still
    gets baseline GST obligations (GSTR-1 + GSTR-3B at the client's own filing
    frequency, PMT-06 where quarterly, GSTR-9 annual) generated
    directly against the client, engagement_id left NULL. This matches the
    pre-consolidation behaviour of the frontend's seedComplianceCalendar()/
    generateGSTDeadlines() — which seeded every visited client unconditionally,
    with no engagement concept at all — so client onboarding doesn't regress to
    "silently generates nothing" once the frontend is repointed at this generator.
    ITR/TDS/MCA/tax-audit obligations remain engagement-scoped (a client whose
    engagement genuinely excludes GST should not receive it as a side effect of
    this fallback; see generate_due, which only applies this to clients with no
    ACTIVE engagement at all). Idempotent via the same dedup as generate_for_engagement.

    NO GSTIN RECORDED MEANS NO GST OBLIGATIONS. Only a person registered under
    CGST Act s.25 owes GSTR-1/3B/9, so this fallback — which exists precisely
    to generate GST obligations with no engagement to read a service_type
    from — must not hand every unregistered client a full year of returns it
    does not owe."""
    if not has_gstin(client_id, firm_id):
        return {"generated": 0, "skipped": 0, "generated_ids": []}
    specs, said = _owed_with_no_engagement(firm_id, client_id, financial_year)
    existing = compliance_records_repo.find_all(firm_id=firm_id, client_id=client_id)
    seen = {(r.get("obligation_type"), str(r.get("period_start"))[:10])
            for r in existing if r.get("obligation_type")}
    # GSTR1/GSTR3B/PMT06 reconcile on the WIDER (obligation_type, period_start,
    # period_end) key — see _reconcile_stale_gst_obligations and
    # generate_for_engagement's own use of it, above. This fallback's whole
    # spec set is GST (GSTR9 aside, which never collides across a frequency
    # switch), so nearly every row generated here goes through it.
    seen3, blocked_ps, reconciliation_gaps = _reconcile_stale_gst_obligations(
        firm_id, client_id, financial_year, specs, existing, owns_the_gst_leg=True)
    generated: list[str] = []
    skipped = 0
    for s in specs:
        otype = s["obligation_type"]
        if otype in _GST_PROFILE_SENSITIVE_TYPES:
            key3 = (otype, s["period_start"], s["period_end"])
            if key3 in seen3 or (otype, s["period_start"]) in blocked_ps:
                skipped += 1
                continue
        else:
            key = (otype, s["period_start"])
            if key in seen:
                skipped += 1
                continue
        payload = {
            "firm_id": firm_id, "client_id": client_id, "engagement_id": None,
            "compliance_type": s["compliance_type"], "obligation_type": s["obligation_type"],
            "period_label": s["period_label"], "period_start": s["period_start"],
            "period_end": s["period_end"], "due_date": s["due_date"],
            "status": "Not Started", "priority": "medium",
        }
        rec = compliance_records_repo.create(payload)
        if otype in _GST_PROFILE_SENSITIVE_TYPES:
            seen3.add((otype, s["period_start"], s["period_end"]))
        else:
            seen.add((otype, s["period_start"]))
        generated.append(rec["id"])
        _audit_timeline_generate(firm_id, rec, actor)
    out = {"generated": len(generated), "skipped": skipped, "generated_ids": generated}
    if reconciliation_gaps or said:
        out["statutory_gaps"] = sorted(said | set(reconciliation_gaps))
    _note_extension_gap(out, _apply_extensions(firm_id, client_id) if generated else None)
    return out


def _the_practice_with_staff_on_its_payroll(firm_id: str) -> Optional[str]:
    """The id of the firm's own practice when it has at least one active employee on its own payroll, else None.

    The practice is not a client with an engagement to read a service from, so the fact that says "this practice owes
    payroll deposits" is the roster itself. Read on the server's own client, naming the firm and the practice: a signed-in
    session holds nothing on the payroll tables. No practice: None."""
    from services.internal_client_service import get_internal_client_id
    practice = get_internal_client_id(firm_id)
    if not practice:
        return None
    from core import db_provider
    rows = (db_provider.service_db().table("payroll_employees").select("id")
            .eq("firm_id", firm_id).eq("client_id", str(practice)).eq("is_active", True).limit(1).execute().data) or []
    return str(practice) if rows else None


def generate_for_the_practice(firm_id: str, financial_year: str, actor: Optional[dict] = None) -> dict:
    """The dates the firm's OWN payroll owes for one FY, generated against the practice itself (POST-A-534). Idempotent.

    The firm runs its own staff's payroll on its practice record since POST-A-532, and nothing put that payroll's dates
    on any calendar: obligations come from a client's engagements (the practice has none with itself) or from the
    no-engagement fallback over the firm's clients (which the practice is not, guardrail G2). So a practice paying its own
    staff was reminded of every client's EPF, ESI and salary-TDS deposit and of none of its own.

    WHAT IS GENERATED, and only when the practice has an active employee on its own payroll: the three monthly deposits a
    payroll engagement gets (`_payroll_obligations`: EPF, ESI, TDS on salary) and the quarterly salary statement
    (`TDS24Q`, the same row `_tds_obligations` gives a TDS engagement, with the same date from `compliance_engine`). The
    statement is here because the practice has no TDS engagement to bring it and it is owed by whoever deducts under
    section 192; a practice that deducted nothing in a quarter records the row as not required, as a client would.
    And its professional tax dates, its Form 8B returns to ESIC and its yearly labour return, by the rules a client's follow
    (`_professional_tax_obligations`, `_esi_form_8b_obligations`, `_labour_annual_return_obligation`).
    NOT GENERATED: 26Q and the non-salary deposit (the practice's own payments to contractors are its books' matter and no
    fact held here says it makes any), GST, income tax and ROC dates of the practice (no fact held here says what it is
    registered for).

    THE ROWS ARE THE PRACTICE'S, so no list across the firm's clients carries them (`compliance_records_repo.find_all`
    leaves the practice out when no client is named). They are read by naming the practice, which only a Partner may."""
    practice = _the_practice_with_staff_on_its_payroll(firm_id)
    if not practice:
        return {"generated": 0, "skipped": 0, "generated_ids": []}
    specs = _payroll_obligations(financial_year, _salary_paid_on_for("payroll", practice, firm_id, financial_year)) + [
        s for s in _tds_obligations(financial_year) if s["obligation_type"] == "TDS24Q"]
    pt_specs, pt_gaps = _professional_tax_obligations(financial_year, professional_tax_states_for("payroll", practice, firm_id))
    esi_specs, esi_gaps = _esi_form_8b_obligations(financial_year, in_esi_for("payroll", practice, firm_id))
    labour_specs, labour_said = _labour_annual_return_obligation(financial_year, labour_annual_return_for("payroll", practice, firm_id))
    lwf_specs, lwf_gaps = _lwf_obligations(financial_year, lwf_answers_for("payroll", practice, firm_id))
    specs += pt_specs + esi_specs + labour_specs + lwf_specs
    existing = compliance_records_repo.find_all(firm_id=firm_id, client_id=practice)
    stale_pt, pt_left = _stale_professional_tax_rows(pt_specs, existing)
    for r in stale_pt:
        compliance_records_repo.soft_delete(r["id"], firm_id=firm_id, client_id=practice)
    seen = {(r.get("obligation_type"), str(r.get("period_start"))[:10]) for r in existing if r.get("obligation_type")}
    generated: list[str] = []
    skipped = 0
    for s in specs:
        key = (s["obligation_type"], s["period_start"])
        if key in seen:
            skipped += 1
            continue
        rec = compliance_records_repo.create({
            "firm_id": firm_id, "client_id": practice, "engagement_id": None,
            "compliance_type": s["compliance_type"], "obligation_type": s["obligation_type"],
            "period_label": s["period_label"], "period_start": s["period_start"],
            "period_end": s["period_end"], "due_date": s["due_date"],
            "status": "Not Started", "priority": "medium",
        })
        seen.add(key)
        generated.append(rec["id"])
        _audit_timeline_generate(firm_id, rec, actor)
    out = {"generated": len(generated), "skipped": skipped, "generated_ids": generated}
    gaps = sorted({g for s in specs for g in s.get("statutory_gaps", ())} | set(pt_gaps) | set(pt_left) | set(esi_gaps) | set(labour_said) | set(lwf_gaps))
    if gaps:
        out["statutory_gaps"] = gaps
    _note_extension_gap(out, _apply_extensions(firm_id, practice) if generated else None)
    return out


def generate_due(firm_id: str, client_id: Optional[str] = None, financial_year: Optional[str] = None,
                 actor: Optional[dict] = None, allowed_client_ids: Optional[set] = None) -> dict:
    """Generate obligations for every active engagement (optionally one client) for the
    given FY (defaults to the current Indian FY), then apply the no-engagement
    fallback to any in-scope client that has no ACTIVE engagement at all. Idempotent.

    allowed_client_ids confines a firm-wide run (client_id=None) to a non
    firm-wide caller's assigned clients — mirrors get_firm_summary's F2
    convention. None means unrestricted (firm-wide role, or a single
    client_id already checked by the caller)."""
    fy = financial_year or _current_fy()
    # Scope only (find_scope): which services each client buys and whether the engagement is live. Read as the
    # caller, a Partner-only rule on the fee tables would hand every other role an empty list here, and the loop
    # below would quietly generate the no-engagement GST baseline for every client and nothing else.
    engagements = engagement_repo.find_scope(firm_id, client_id)
    if allowed_client_ids is not None:
        engagements = [e for e in engagements if str(e.get("client_id")) in allowed_client_ids]
    active = [e for e in engagements if e.get("status") in _ACTIVE_ENGAGEMENT_STATUSES]
    total_gen = total_skip = 0
    per_engagement = []
    covered_client_ids = set()
    gaps: set = set()
    for e in active:
        res = generate_for_engagement(firm_id, e, fy, actor=actor)
        total_gen += res["generated"]
        total_skip += res["skipped"]
        gaps.update(res.get("statutory_gaps", ()))
        per_engagement.append({"engagement_id": e["id"], **{k: res[k] for k in ("generated", "skipped")}})
        covered_client_ids.add(e["client_id"])

    if client_id is not None:
        fallback_client_ids = [] if client_id in covered_client_ids else [client_id]
    else:
        from repositories.client_repository import client_repo
        fallback_client_ids = [c["id"] for c in client_repo.find_all(firm_id=firm_id)
                               if c["id"] not in covered_client_ids]
        if allowed_client_ids is not None:
            fallback_client_ids = [c for c in fallback_client_ids if c in allowed_client_ids]
    for cid in fallback_client_ids:
        res = generate_default_for_client(firm_id, cid, fy, actor=actor)
        total_gen += res["generated"]
        total_skip += res["skipped"]
        gaps.update(res.get("statutory_gaps", ()))
        per_engagement.append({"engagement_id": None, "client_id": cid,
                               **{k: res[k] for k in ("generated", "skipped")}})

    # The practice's own payroll (POST-A-534). On a run across the firm by somebody firm-wide (a Partner, or the nightly
    # scheduler: `allowed_client_ids` is None), and on a run that NAMES the practice (the door has already asked whose it
    # is). Never on a run confined to a member's assigned clients: the practice is nobody's assigned client.
    practice_run = None
    if allowed_client_ids is None:
        from services.internal_client_service import is_internal_client
        if client_id is None or is_internal_client(client_id, firm_id):
            practice_run = generate_for_the_practice(firm_id, fy, actor=actor)
            total_gen += practice_run["generated"]
            total_skip += practice_run["skipped"]
            gaps.update(practice_run.get("statutory_gaps", ()))

    out = {"financial_year": fy, "generated": total_gen, "skipped": total_skip,
           "engagements": per_engagement}
    if practice_run is not None and (practice_run["generated"] or practice_run["skipped"]):
        out["practice"] = {k: practice_run[k] for k in ("generated", "skipped")}
    # Every assumed statutory date this run produced, once each. The daily
    # scheduler calls this too; a gap that only reaches a log is the failure
    # this shape exists to fix, so it rides the response the router returns.
    if gaps:
        out["statutory_gaps"] = sorted(gaps)
    return out


def assign(firm_id: str, record_id: str, people: dict, actor: Optional[dict] = None) -> dict:
    """Set, replace or take off the preparer, reviewer and approver of an obligation: `people` holds the ones the caller named, a null being
    nobody. Audited and timelined."""
    rec = compliance_records_repo.find_by_id(record_id, firm_id=firm_id)
    if not rec or (rec.get("firm_id") and rec["firm_id"] != firm_id):
        raise HTTPException(status_code=404, detail="Compliance obligation not found.")
    updates: dict = {column: people[column] or None for column in ("preparer_id", "reviewer_id", "approver_id") if column in people}
    if "preparer_id" in updates:
        updates["assigned_to"] = updates["preparer_id"]
    if not updates:
        raise HTTPException(status_code=422, detail="Say who prepares, reviews or approves it.")
    updates["reassigned_at" if rec.get("assigned_at") else "assigned_at"] = _now_iso()
    updated = compliance_records_repo.update(record_id, updates, firm_id=firm_id, client_id=rec.get("client_id"))

    actor = actor or {}
    try:
        from services.audit_service import log_event
        log_event(firm_id, "compliance_record", record_id, "assignment_change",
                  actor_id=actor.get("auth_user_id"), actor_email=actor.get("email"),
                  old_data={"preparer_id": rec.get("preparer_id"), "reviewer_id": rec.get("reviewer_id"),
                            "approver_id": rec.get("approver_id")},
                  new_data={k: v for k, v in updates.items() if k.endswith("_id")})
    except Exception as exc:  # pragma: no cover
        capture_soft_failure(exc, operation="compliance.reassigned.audit", firm_id=firm_id, record_id=record_id)
    try:
        from services.timeline_service import timeline_service
        timeline_service.log(rec.get("client_id", ""), "compliance", "Compliance Reassigned",
                             f"{rec.get('period_label') or 'An obligation'}: who does it was changed",
                             "info", firm_id=firm_id, entity_type="compliance_record", entity_id=record_id)
    except Exception as exc:  # pragma: no cover
        capture_soft_failure(exc, operation="compliance.reassigned.timeline", firm_id=firm_id, record_id=record_id)
    return updated or {}


def transition(firm_id: str, record_id: str, new_status: str, actor: Optional[dict] = None,
               filed_date: Optional[str] = None,
               acknowledgement_no: Optional[str] = None) -> dict:
    """Move an obligation through its lifecycle. Reuses the canonical transition
    validation + audit/timeline in compliance_record_service (rejects invalid).

    `filed_date` and `acknowledgement_no` are read only on the move to Filed,
    where a GSTR-1 or GSTR-3B REQUIRES the date (it closes the period — see
    compliance_record_service._close_the_period) and the ARN is carried onto
    the filing record. Sent with any other status they are ignored rather than
    written, so a stale field in a request body cannot stamp a filing date on an
    obligation that has not been filed."""
    from services.compliance_record_service import compliance_record_service
    data: dict = {"status": new_status}
    if new_status == "Filed":
        if filed_date:
            data["filed_date"] = filed_date
        if acknowledgement_no:
            data["acknowledgement_no"] = acknowledgement_no
    return compliance_record_service.update_record(record_id, data, firm_id=firm_id, actor=actor)


def _people_who_can_open(firm_id: str, client_id, named: set, cache: Optional[dict] = None) -> set:
    """Of the people an obligation names, the ones who can open its client (POST-A-451): a Partner, or a member assigned to it.

    The reminders name the client, and the assign route now refuses naming somebody who cannot open it; this covers an obligation
    named before that, and a member whose assignment was taken away since. `cache` holds one answer per (person, client) for a sweep,
    so sixty obligations of one client ask about each person once. A person who is not a member of the firm (deleted since) is not
    sent anything either."""
    from core.authz import member_reaches_client
    from repositories.user_repository import user_repo
    cache = {} if cache is None else cache
    reach = set()
    for uid in named:
        key = (str(uid), str(client_id or ""))
        if key not in cache:
            person = user_repo.find_by_id(uid, firm_id=firm_id)
            cache[key] = person is not None and bool(person) and member_reaches_client(person, client_id, firm_id)
        if cache[key]:
            reach.add(uid)
    return reach


def _notify_internal(firm_id: str, rec: dict, tier: str, actor: Optional[dict],
                     reach_cache: Optional[dict] = None) -> set:
    """Internal-only escalation: client timeline + audit, plus a best-effort
    in-app notification to preparer/reviewer/approver. NEVER emails the client.

    Returns the ids of the staff it addressed, so `escalate` can mail the same
    people once per sweep (practice_management-03) rather than once per
    obligation: the mail is the SAME event as the in-app notification and goes
    to exactly the same recipients."""
    severity = "critical" if tier in ("overdue", "due_1") else "warning"
    label = {"overdue": "OVERDUE", "due_1": "due tomorrow",
             "due_3": "due in 3 days", "due_7": "due in 7 days"}.get(tier, tier)
    try:
        from services.timeline_service import timeline_service
        # apex-overview-practice-06: this used to read
        # "GSTR3B GSTR-3B August 2026 ... (due 2026-09-20)" — the
        # obligation_type PREFIX duplicated what period_label already names
        # (a GSTR-3B period is already called "GSTR-3B August 2026"), and the
        # date was the raw ISO string rather than the "%d %b %Y" this
        # codebase shows a human elsewhere. period_label alone is what a CA
        # actually reads as the obligation's name.
        timeline_service.log(rec.get("client_id", ""), "compliance", f"Compliance {label}",
                             f"{rec.get('period_label', '')} "
                             f"is {label} (due {_pretty_due_date(rec.get('due_date'))})", severity,
                             firm_id=firm_id, entity_type="compliance_record", entity_id=rec.get("id"))
    except Exception as exc:  # pragma: no cover
        capture_soft_failure(exc, operation="compliance.escalation.timeline", firm_id=firm_id, record_id=rec.get("id"))
    # The people named, and of them the ones who can open the client (POST-A-451). A person named who cannot is told nothing, and
    # the audit row says who that was, so a reminder that did not go out is on record rather than missing without a word.
    named: set = {r for r in (rec.get("preparer_id"), rec.get("reviewer_id"),
                              rec.get("approver_id"), rec.get("assigned_to")) if r}
    # The reads that say who can open the client are best-effort like every other side effect here: one failed read must not stop
    # the nightly sweep for the whole firm. It FAILS CLOSED: nobody is told this time (and the obligation is escalated again
    # tomorrow), never somebody nobody has checked.
    reach_unreadable = False
    try:
        recipients: set = _people_who_can_open(firm_id, rec.get("client_id"), named, reach_cache)
    except Exception as exc:  # noqa: BLE001
        capture_soft_failure(exc, operation="compliance.escalation_reach", firm_id=firm_id)
        recipients, reach_unreadable = set(), True
    try:
        from services.audit_service import log_event
        log_event(firm_id, "compliance_record", rec.get("id"), "escalation",
                  actor_id=(actor or {}).get("auth_user_id"),
                  new_data={"tier": tier, "due_date": rec.get("due_date")},
                  metadata={"recipients": [rec.get("preparer_id"), rec.get("reviewer_id"),
                                           rec.get("approver_id")],
                            "not_told_cannot_open_the_client": sorted(str(u) for u in named - recipients) if not reach_unreadable else [],
                            "not_told_reach_unreadable": reach_unreadable})
    except Exception as exc:  # pragma: no cover
        capture_soft_failure(exc, operation="compliance.escalation.audit", firm_id=firm_id, record_id=rec.get("id"))
    # Best-effort in-app notifications (internal). Guarded — never fatal.
    try:
        from repositories.notifications_repository import notifications_repo
        for uid in recipients:
            notifications_repo.create({
                # The client, so the notification follows the client's own rule on the recipient's list (POST-A-451).
                "firm_id": firm_id, "user_id": uid, "type": "compliance_due", "client_id": rec.get("client_id"),
                "title": f"Compliance {label}: {rec.get('obligation_type', '')}",
                # Same raw-ISO-date defect in a different spelling, found by
                # the same grep — CLAUDE.md's own bug-fixing rule.
                "body": f"{rec.get('period_label', '')} due {_pretty_due_date(rec.get('due_date'))}",
                "severity": "critical" if tier in ("overdue", "due_1") else "high",
                "metadata": {"compliance_record_id": rec.get("id"), "tier": tier},
            })
    except Exception as exc:  # pragma: no cover - notifications are best-effort
        capture_soft_failure(exc, operation="compliance.escalation.notifications", firm_id=firm_id, record_id=rec.get("id"))
    return recipients


def escalate(firm_id: str, today: Optional[date] = None, actor: Optional[dict] = None,
            allowed_client_ids: Optional[set] = None) -> dict:
    """Escalate open obligations on the 7/3/1-day + overdue cadence to the internal
    team. Idempotent per (record, tier, day) via last_escalated_tier/on. Internal only.

    allowed_client_ids confines the run to a non firm-wide caller's assigned
    clients (F2 convention, as in generate_due/dashboard). None means every
    obligation in the firm — the scheduler's unrestricted nightly run."""
    today = today or ist_today()
    today_s = today.isoformat()
    counts = {"due_7": 0, "due_3": 0, "due_1": 0, "overdue": 0}
    mail_batch: dict[str, list[dict]] = {}
    reach_cache: dict = {}   # one answer per (person, client) for the sweep (POST-A-451)
    # Pushed server-side: escalate() only ever acts on open obligations, so
    # there's no reason to also fetch every Filed/Completed row just to
    # discard it in Python.
    # `include_practice`: the sweep is not a list of clients, it is a reminder to the people NAMED on an obligation, and
    # `_notify_internal` tells only those who can open the row's client, which for the practice is its Partners. A member's
    # own run is confined to their clients below, as before, and the practice is nobody's assigned client.
    for r in compliance_records_repo.find_all(firm_id=firm_id, exclude_statuses=SETTLED, include_practice=True):
        if allowed_client_ids is not None and str(r.get("client_id")) not in allowed_client_ids:
            continue
        due = str(r.get("due_date", ""))[:10]
        if not due:
            continue
        tier = escalation_tier((ce_date(due) - today).days)
        if tier is None:
            continue
        last_tier = r.get("last_escalated_tier")
        last_on = str(r.get("last_escalated_on") or "")[:10]
        if last_on == today_s and last_tier == tier:
            continue  # already escalated at this tier today (anti-spam / idempotent)
        # apex-overview-practice-06: "overdue" is a TERMINAL tier — nothing
        # escalates further from it — so the (tier, day) check above never
        # repeats once due_date has passed: every later day is a DIFFERENT
        # calendar day at the SAME tier, so this fired again every single day
        # an obligation stayed open (one Apex record escalated 41 days
        # running). Once already escalated at "overdue", re-notify at most
        # WEEKLY instead — the same cadence an obligation gets on its way IN
        # to being overdue (due_7 → due_3 → due_1 are each their own tier a
        # week, then 3 days, then a day apart; overdue keeps that rhythm
        # rather than firing daily or never again).
        if tier == "overdue" and last_tier == "overdue" and last_on:
            if (today - ce_date(last_on)).days < 7:
                continue
        for uid in _notify_internal(firm_id, r, tier, actor, reach_cache):
            mail_batch.setdefault(str(uid), []).append({
                "record_id": r.get("id"), "tier": tier,
                "client_id": r.get("client_id"), "due_date": due,
                "label": r.get("period_label") or r.get("obligation_type"),
            })
        compliance_records_repo.update(r["id"], {"last_escalated_tier": tier, "last_escalated_on": today_s},
                                       firm_id=firm_id, client_id=r.get("client_id"))
        counts[tier] += 1
    # ONE mail per recipient for the whole sweep, after the loop. A practice with
    # sixty clients has sixty GSTR-3Bs reach the 7-day tier on the same morning;
    # a mail each is how a deadline reminder earns a filter rule. Never fatal and
    # never part of the answer: the shape returned below is pinned by tests and
    # by the scheduler's run log, and what was mailed is in practice_email_log.
    if mail_batch:
        try:
            from services import practice_mail_service
            practice_mail_service.send_deadline_mails(firm_id, mail_batch, today=today)
        except Exception as exc:  # pragma: no cover - mail is best-effort
            capture_soft_failure(exc, operation="compliance.deadline_mails", firm_id=firm_id)
    return {"escalated": sum(counts.values()), **counts}


def dashboard(firm_id: str, today: Optional[date] = None, allowed_client_ids: Optional[set] = None) -> dict:
    """allowed_client_ids confines the dashboard — including the raw `queue`
    of obligation rows, not just the aggregate counts — to a non firm-wide
    caller's assigned clients. Without this, an Executive assigned to two
    clients saw every client's obligations and named `by_client` figures,
    unlike the aggregate-only dashboards (tasks/lifecycle) this pattern was
    deliberately left unscoped for.

    WHAT IT COUNTS (POST-B-330, the owner's decision of 1-12-2026): every obligation due since 1 April of the current financial year, settled
    or not, and every one still open from before it. "Total" was every obligation the firm had ever had, so it only ever grew, and the read
    grew with it. `since` tells the screen the day it counts from."""
    today = today or ist_today()
    since = fy_bounds(ist_fy_label(today))[0]
    records = _this_year_and_still_open(firm_id, since)
    if allowed_client_ids is not None:
        records = [r for r in records if str(r.get("client_id")) in allowed_client_ids]
    agg = aggregate_dashboard(records, today)

    # NAMES, RESOLVED ONCE, AND ADDITIVE (practice-hub-05). The buckets are keyed
    # on raw ids — `key` stays the id so any consumer grouping on it keeps
    # working — and the screen rendered that key, so "Workload by client" read
    # as a column of UUIDs and the queue had no client at all. Each workload row
    # now carries `label` and each queue row `client_name`, ALWAYS PRESENT and
    # null where the id resolves to nobody: an absent key and a null one read
    # the same to `label ?? key` and are different bugs.
    client_names, staff_names = _dashboard_names(
        firm_id,
        {str(r["client_id"]) for r in records if r.get("client_id")},
        {str(s["key"]) for s in agg["by_staff"] if s["key"] != "unassigned"},
    )
    by_client = [{**s, "label": ("Unknown client" if s["key"] == "unknown"
                                 else client_names.get(str(s["key"])))}
                 for s in agg["by_client"]]
    by_staff = [{**s, "label": ("Unassigned" if s["key"] == "unassigned"
                                else staff_names.get(str(s["key"])))}
                for s in agg["by_staff"]]
    # `overdue` is the server's answer for every row, by the one rule, so the screen filters and colours on it and does not decide
    # lateness from the stored status (which lists only the rows somebody moved to "Overdue" by hand).
    queue = [{**r, "client_name": client_names.get(str(r.get("client_id") or "")), "overdue": is_overdue(r, today)}
             for r in records]
    return {**agg, "by_client": by_client, "by_staff": by_staff, "queue": queue, "since": since}


#: The person columns of an obligation, in the order a person's part in it is named. `assigned_to` is set to the preparer by `assign`,
#: and is the only one keyed to `users` (migration 108); all four hold the INTERNAL user id.
_PERSON_COLUMNS = (("preparer_id", "preparer"), ("reviewer_id", "reviewer"), ("approver_id", "approver"), ("assigned_to", "preparer"))


def my_obligations(firm_id: str, user_id: str, today: Optional[date] = None,
                   allowed_client_ids: Optional[set] = None) -> dict:
    """The open obligations a person is named on, as preparer, reviewer or approver (POST-A-206, first slice): the obligation half of
    "my obligations and my tasks" on My Work.

    Read from the obligation store (`compliance_records`), the list Deadlines shows, never from the filing calendar. A settled obligation
    (Filed, Completed, Not Required) is not work and is left out. Each row says which parts the person holds (`my_roles`), whether it is
    overdue by the one rule every reader asks (`is_overdue`), and the client's name. Confined to the firm and, for a caller who is not
    firm-wide, to their own clients. An obligation nobody is named on is NOT anybody's: it is counted apart (`unassigned_in_scope`), so
    an empty list is not read as "nothing to do" in a practice that has not yet named its preparers."""
    today = today or ist_today()
    uid = str(user_id or "")
    # `include_practice`: this is "the rows that name ME", not a list of clients, and a Partner named on one of the
    # practice's own deposits must find it on My Work. The name it is shown under is resolved below (`_dashboard_names`
    # reads the practice's name too). It is counted in nobody's "unassigned" figure: that figure is about clients' work.
    rows = compliance_records_repo.find_all(firm_id=firm_id, exclude_statuses=list(SETTLED), include_practice=True)
    if allowed_client_ids is not None:
        rows = [r for r in rows if str(r.get("client_id")) in allowed_client_ids]
    from services.internal_client_service import get_internal_client_id
    _practice = str(get_internal_client_id(firm_id) or "")
    mine, unassigned = [], 0
    for r in rows:
        roles: list[str] = []
        for col, role in _PERSON_COLUMNS:
            if uid and str(r.get(col) or "") == uid and role not in roles:
                roles.append(role)
        if not any(r.get(col) for col, _role in _PERSON_COLUMNS) and str(r.get("client_id") or "") != _practice:
            unassigned += 1
        if roles:
            mine.append((r, roles))
    # An obligation the person is working as their OWN open task is on My Work once, as that task (POST-A-206); one worked as
    # somebody else's task stays here and says whose work it is.
    from services.obligation_work_service import linked_open_tasks
    worked = linked_open_tasks(firm_id, [str(r.get("id")) for r, _ in mine])
    as_my_task = [r for r, _ in mine if str((worked.get(str(r.get("id"))) or {}).get("assignee_id") or "") == uid and uid]
    mine = [(r, roles) for r, roles in mine if r not in as_my_task]
    names, _staff = _dashboard_names(firm_id, {str(r.get("client_id")) for r, _ in mine if r.get("client_id")}, set())
    out = [{
        "id": r.get("id"), "client_id": r.get("client_id"), "client_name": names.get(str(r.get("client_id") or "")),
        "obligation_type": r.get("obligation_type"), "compliance_type": r.get("compliance_type"),
        "period_label": r.get("period_label"), "due_date": r.get("due_date"), "status": r.get("status"),
        "my_roles": roles, "overdue": is_overdue(r, today),
        "worked_as_task_id": (worked.get(str(r.get("id"))) or {}).get("id"),
    } for r, roles in mine]
    out.sort(key=lambda x: (str(x.get("due_date") or "9999"), str(x.get("id") or "")))
    return {
        "obligations": out,
        "total": len(out),
        "overdue": sum(1 for x in out if x["overdue"]),
        "unassigned_in_scope": unassigned,
        "shown_as_your_tasks": len(as_my_task),
        "as_at": today.isoformat(),
    }


def with_people_named(firm_id: str, rows: list[dict]) -> list[dict]:
    """Each obligation with `preparer_name` and `reviewer_name` (POST-A-206), so Deadlines can show who prepares and who reviews it and
    filter on it, without the browser reading `users`. The preparer is `preparer_id`, or `assigned_to` where only that is set (`assign`
    writes both). Both keys are ALWAYS present: null where nobody is named, or where the id resolves to nobody in the firm."""
    ids = set()
    for r in rows:
        for col in ("preparer_id", "assigned_to", "reviewer_id"):
            if r.get(col):
                ids.add(str(r[col]))
    _clients, staff = _dashboard_names(firm_id, set(), ids)
    out = []
    for r in rows:
        prep = r.get("preparer_id") or r.get("assigned_to")
        rev = r.get("reviewer_id")
        out.append({**r, "preparer_name": staff.get(str(prep)) if prep else None,
                    "reviewer_name": staff.get(str(rev)) if rev else None})
    return out


def _dashboard_names(firm_id: str, client_ids: set, user_ids: set) -> tuple[dict, dict]:
    """id -> display name for the dashboard's clients and staff, one read each.

    Clients are read over exactly the ids the answer names (`fetch_all_in`, so
    a long list is chunked rather than refused by the gateway), firm-scoped.
    Staff come from `user_repo.find_all`, which reads as the service role and
    is firm-scoped in the query: through the caller's own client the
    `users_own_row_select` policy shows nobody but the caller, so every other
    preparer would stay an id.

    A lookup that fails leaves the names null — the dashboard still answers,
    with ids, exactly as it did before — and is logged rather than swallowed.
    """
    clients: dict = {}
    staff: dict = {}
    if client_ids:
        try:
            from core.db_paging import fetch_all_in
            from core.supabase_client import get_supabase

            def one_page():
                return (get_supabase().table("clients")
                        .select("id, client_name, legal_name")
                        .eq("firm_id", firm_id))

            rows = fetch_all_in(one_page, "id", client_ids,
                                label="compliance.dashboard.clients")
            clients = {str(c["id"]): (c.get("client_name") or c.get("legal_name") or None)
                       for c in rows}
        except Exception:
            _logger.exception("compliance dashboard: client names could not be read")
    if user_ids:
        try:
            from repositories.user_repository import user_repo
            staff = {str(u["id"]): (u.get("full_name") or u.get("name") or u.get("email") or None)
                     for u in user_repo.find_all(firm_id=firm_id, include_removed=True)
                     if str(u.get("id")) in user_ids}
        except Exception:
            _logger.exception("compliance dashboard: staff names could not be read")
    return clients, staff


def client_names(firm_id: str, client_ids: set) -> dict:
    """id -> client name for the ids given, firm-scoped; an id with no name is absent and a failed read is logged and gives {} (the
    same read the dashboard makes, under a name another module may import)."""
    return _dashboard_names(firm_id, set(client_ids), set())[0]


_DONE_STATUSES = SETTLED


def calendar(firm_id: str, client_id: Optional[str] = None, today: Optional[date] = None,
             date_from: Optional[date] = None, date_to: Optional[date] = None) -> dict:
    """Calendar projection over the canonical obligations (compliance_records).
    compliance_calendar remains; this is the read view, not a second source of truth.

    WITH A WINDOW (`date_from`, `date_to`, both inclusive) the read is bounded by
    due date: a month grid asks for a month, so what crosses the wire is the
    answer and not every obligation the firm has ever generated. THE OVERDUE
    BUCKET IS NEVER WINDOWED — an obligation that is overdue is overdue whichever
    month the screen happens to be showing, and hiding the ones outside it would
    make navigating to another month read as "nothing is late", which is the false
    calm this screen exists to prevent. So with a window the overdue bucket is
    read on its own: every unfiled obligation due before today. Upcoming and
    completed are the window's. ONE LIMIT, named: an obligation somebody moved to
    "Overdue" by hand with a due date AHEAD is overdue by the one rule
    (`domain/practice/compliance_overdue`) wherever it is returned, but with a
    window it is returned only when its date is inside the window, because the
    separate read of what is late asks the date and cannot ask the stored word
    (the rule's own module is the only place that may). Without a window every
    such row is returned.
    """
    today = today or ist_today()
    if date_from is None and date_to is None:
        records = _records_for(firm_id, client_id)
    else:
        from services.compliance_record_service import compliance_record_service
        in_window = compliance_record_service.list_records(
            firm_id=firm_id, client_id=client_id,
            due_from=date_from.isoformat() if date_from else None,
            due_to=date_to.isoformat() if date_to else None)
        late = compliance_record_service.list_records(
            firm_id=firm_id, client_id=client_id, exclude_statuses=list(_DONE_STATUSES),
            due_to=(today - timedelta(days=1)).isoformat())
        by_id = {str(r.get("id")): r for r in in_window}
        for r in late:
            by_id.setdefault(str(r.get("id")), r)
        records = list(by_id.values())
    upcoming, overdue, completed = [], [], []
    for r in records:
        if is_settled(r.get("status")):      # filed, or recorded as not required of the client (POST-A-267)
            completed.append(r)
        elif is_overdue(r, today):          # the one rule (POST-A-280): by its date, or moved to "Overdue" by hand, whatever the date
            overdue.append(r)
        else:
            upcoming.append(r)
    upcoming.sort(key=lambda r: str(r.get("due_date", "")))
    overdue.sort(key=lambda r: str(r.get("due_date", "")))
    return {"upcoming": upcoming, "overdue": overdue, "completed": completed}


def _current_fy() -> str:
    return ist_fy_label()


# ── the three-year bar on furnishing a GST return (POST-B-095) ─────────────────────────────────────────────────────────────

def gst_filing_bar(firm_id: str, records: list[dict], today: Optional[date] = None) -> dict:
    """The unfiled GST returns on the calendar whose last day to be furnished, three years from the due date (CGST Act ss.37(5),
    39(11), 44(2); `domain/gst/filing_bar`), has passed or is within `WITHIN_DAYS`. A settled obligation (filed, or marked not
    required) is not listed. Each row names its client; the list is in the order of the last day, the oldest first."""
    from domain.gst import filing_bar
    today = today or ist_today()
    found = []
    for r in records:
        if is_settled(r.get("status")):
            continue
        bar = filing_bar.status_of(r.get("obligation_type") or "", r.get("statutory_due_date"), r.get("due_date"), today)
        if bar is None:
            continue
        found.append((r, bar))
    names, _staff = _dashboard_names(firm_id, {str(r["client_id"]) for r, _b in found if r.get("client_id")}, set())
    rows = [{
        "obligation_id": r.get("id"), "client_id": r.get("client_id"), "client_name": names.get(str(r.get("client_id") or "")),
        "obligation_type": bar.obligation_type, "return_name": bar.return_name, "period_label": r.get("period_label"),
        "period_start": str(r.get("period_start") or "")[:10] or None, "due_date": str(r.get("statutory_due_date") or r.get("due_date") or "")[:10],
        "last_day": bar.last_day.isoformat(),
        "last_day_if_extended": bar.last_day_if_extended.isoformat() if bar.last_day_if_extended else None,
        "state": bar.state, "days_left": bar.days_left, "provision": bar.provision, "sentence": bar.sentence,
    } for r, bar in sorted(found, key=lambda pair: (pair[1].last_day_if_extended or pair[1].last_day, str(pair[0].get("id"))))]
    return {"rows": rows, "within_days": filing_bar.WITHIN_DAYS, "source": filing_bar.SOURCE,
            "extension_note": filing_bar.EXTENSION_OPEN if any(x["last_day_if_extended"] for x in rows) else None}

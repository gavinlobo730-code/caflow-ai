import os

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, field_validator
from domain.day_text import day_text
from models.common import api_response
from core.permissions import rbac
from core.authz import assert_client_access, filter_by_client
from core import db_provider
# itr_due_date is deliberately NOT imported here any more. It answers "which
# date is 31 July and which is 31 October"; it does not answer "which one does
# THIS assessee have", and calling it with is_audit defaulting to False is what
# gave every company client 31 July. Explanation 2 to §139(1) is applied by
# services.compliance_obligation_service.itr_due_date_for_client, which is the
# only thing that reads a client's facts before choosing a branch.
# The calendar calculators below read `domain/compliance/dates_in_force`, the dates in force with a recorded extension applied
# (POST-A-624), and not the engine's rule functions.
from services.compliance_engine import gst_state_category, MONTHLY, QUARTERLY
from services.gst_filing_record_service import (
    FILING_TYPE_FOR_RETURN, NO_FILING_ROW_DEFAULT, NO_FILING_ROW_REASON)
from domain.compliance_record_service import clean_filed_date, compliance_record_service
from domain.practice.compliance_overdue import as_calendar_entry
from core.exceptions import NotFoundError, ValidationError as RecordValidationError
from typing import Annotated, Literal, Optional
from models.fy import FYLabel
from models.iso_date import a_real_date

router = APIRouter(prefix="/api/compliance", tags=["compliance"])

_USE_MOCK = not os.environ.get("SUPABASE_URL")


# ── Recording that something was filed ───────────────────────────────────────
#
# GST-14. The compliance tracker at /gst marked a return filed by writing
# filing_status / filed_date / arn_number straight into compliance_calendar
# over PostgREST — single row and bulk. Three things follow from "straight over
# PostgREST", and each is worse than the last:
#
#   * rbac() never ran, so a Reviewer could mark a client's GSTR-3B filed;
#   * gst_filing_record_service.record_filing never ran, so no row reached
#     public.filings;
#   * public.filings is the ONLY table journal_period_lock_reason (migration
#     266) reads. So a return marked filed from the tracker did NOT lock its
#     period — the books could still move under a return already with the
#     government, which is the entire thing the lock exists to prevent.
#
# Meanwhile the client GST workspace, which records a filing properly, showed
# the same return as a draft. Two screens, one return, opposite answers.
#
# The vocabulary this settles on is public.filings, because that is what the
# lock reads. Both paths write it now.

# compliance_calendar.compliance_type → the filings.filing_type it records
# under, and why a type that is NOT in that map locks nothing. Both live in
# services/gst_filing_record_service now, because the obligation path
# (routers/compliance_ops) records a filing too and two copies of "which returns
# close a period" is how the two doors came to disagree. The old names stay
# importable: a guard pins the salary-statement reasons through them.
_CALENDAR_TYPE_TO_FILING_TYPE = FILING_TYPE_FOR_RETURN
_NO_FILING_ROW_REASON = NO_FILING_ROW_REASON
_NO_FILING_ROW_DEFAULT = NO_FILING_ROW_DEFAULT


class MarkFiledIn(BaseModel):
    filed_date: str
    arn: Optional[str] = None

    @field_validator("filed_date")
    @classmethod
    def a_real_past_date(cls, v: str) -> str:
        """YYYY-MM-DD, and not in the future — the rule lives in
        `compliance_record_service.clean_filed_date`, which the obligation
        path asks too, so the two doors that take a filing date cannot
        disagree about what one is."""
        return clean_filed_date(v)


@router.get("/itr-due-date")
def itr_due_date_for_one_client(
    client_id: str,
    financial_year: Annotated[FYLabel, Query(...)],
    current_user: dict = Depends(rbac("compliance_record", "read")),
):
    """The ITR due date for one client and one financial year, with the clause
    it rests on and any question the facts held do not settle.

    Ref: IT Act 1961 §139(1), Explanation 2 — 31 October for a company or for
    an assessee whose accounts are required to be audited, 30 November where a
    §92E report is required, 31 August (from FY 2025-26, the Finance Act 2026)
    for business or professional income whose accounts are not required to be
    audited, 31 July otherwise.

    THIS EXISTS SO THE BROWSER DOES NOT DECIDE IT. apps/web/app/income-tax
    carried its own table of entity types "that require audit" and matched it
    against `entity_type.toLowerCase()`, which never equals the title-case
    values migration 001's CHECK constraint allows — so 'Private Limited' and
    'Public Limited', the only two multi-word values and the only two that ARE
    companies, both fell through to 31 July. CLAUDE.md: statutory rules live in
    apps/api. The page now reads this.

    `decided` is the honest half of the answer: false means `due_date` is the
    EARLIER of the two dates and `statutory_gaps` names what would settle it.
    """
    assert_client_access(current_user, client_id)
    from services.compliance_obligation_service import (
        itr_profile_for, itr_due_date_for_client)
    from domain.compliance import dates_in_force
    entity_type, tax_audit = itr_profile_for(client_id, current_user.get("firm_id"))
    # The date in force: a recorded extension moves the date the resolver decides (POST-A-624).
    resolved = dates_in_force.itr_resolved(itr_due_date_for_client(financial_year, entity_type, tax_audit),
                                           int(financial_year[:4]) + 1)
    return api_response(True, {**resolved, "client_id": client_id,
                               "entity_type": entity_type})


@router.get("/engagement-status")
def engagement_status_for_one_client(
    client_id: str,
    current_user: dict = Depends(rbac("compliance_record", "read")),
):
    """Whether this client has a live service engagement, for the Compliance tab to explain an empty sub-tab.

    The tab used to read `fee_engagements` from the browser, which returns the caller's own view of a table whose
    rows carry the practice's fees. A rule that keeps those rows from every role below a Partner would have made
    the tab print "No active service engagement is recorded... Add an engagement" to a Manager about a client who
    has one, and a Manager cannot add one. The answer is the same for every role that may read the client, so it is
    served here from the engagement's scope and never its fees (`engagement_repo.find_scope`). It states the
    fact and the status vocabulary; the screen holds neither.
    """
    assert_client_access(current_user, client_id)
    from services.compliance_obligation_service import has_active_engagement
    return api_response(True, {"client_id": client_id,
                               "has_active_engagement": has_active_engagement(client_id, current_user.get("firm_id"))})


@router.get("/tax-audit-due-dates")
def tax_audit_due_dates(
    financial_year: Annotated[FYLabel, Query(
        description="YYYY-YY or YYYY-YYYY, e.g. 2025-26")],
    current_user: dict = Depends(rbac("compliance_record", "read")),
):
    """When the §44AB audit report and the return that follows it are due.

    TWO DATES, AND THEY ARE A MONTH APART. Explanation (ii) to §44AB, as
    substituted by the Finance Act 2020 w.e.f. AY 2020-21, defines the
    "specified date" as the date ONE MONTH PRIOR to the §139(1) due date. So
    the report is due 30 September and the return 31 October, and dating the
    report at the return's date shows every audit client a deadline a month
    late — on the obligation whose lateness carries §271B, 0.5% of turnover
    capped at ₹1,50,000. It is also the wrong sequence: §139(1)'s own date
    assumes the report is already on record.

    THIS EXISTS SO THE BROWSER DOES NOT STATE IT. The Tax Audit Tracker's
    header read "Due: 30 November" as a hardcoded string — wrong by two months
    against the report and by a month against the return, and unfixable by any
    backend change because no backend was involved. CLAUDE.md: statutory rules
    live in apps/api.

    THE PREMISE IS AUDIT. Both dates are computed with is_audit=True, which is
    what puts a client on that page at all — this endpoint answers "for an
    assessee to whom §44AB applies", not "for anyone". Whether it applies is a
    turnover question the app does not hold; GET /api/compliance/itr-due-date
    resolves the return's date for a NAMED client, and says when it cannot.

    Stateless: it names no assessee and reads nothing.
    """
    fy_end = int(financial_year[:4]) + 1
    # Imported here, not at module level, and the comment at the top of this
    # file says why: `itr_due_date` answers "which date is 31 July and which is
    # 31 October", not "which one does THIS assessee have", and calling it with
    # is_audit defaulting to False is what gave every company client 31 July.
    # This caller passes is_audit=True EXPLICITLY and says so in its docstring
    # and in `basis`, which is the one shape that is not that bug.
    # The dates in force, a recorded extension included (POST-A-624).
    from domain.compliance import dates_in_force
    from domain.compliance_engine import TAX_AUDIT_TRANSFER_PRICING_NOTE
    from domain.day_text import day_text
    tp_report = dates_in_force.tax_audit_report(fy_end, has_transfer_pricing_report=True)
    tp_return = dates_in_force.itr(fy_end, has_transfer_pricing_report=True)
    return api_response(True, {
        "financial_year": financial_year,
        "report_due_date": dates_in_force.tax_audit_report(fy_end).isoformat(),
        "return_due_date": dates_in_force.itr(fy_end, is_audit=True).isoformat(),
        "transfer_pricing_report_due_date": tp_report.isoformat(),
        "transfer_pricing_return_due_date": tp_return.isoformat(),
        "transfer_pricing_note": TAX_AUDIT_TRANSFER_PRICING_NOTE.format(ret=day_text(tp_return), report=day_text(tp_report)),
        "basis": ("IT Act §44AB Explanation (ii) — the specified date is one "
                  "month prior to the §139(1) due date. Assumes §44AB applies."),
    })


#: Said beside every payroll deposit calendar (POST-A-466): the TDS on salary date it shows is the one for salary paid within its
#: month, because the calendar is for a period and knows no payment. Section 192(1) (section 392(1) of the 2025 Act) deducts at the
#: time of payment and Rule 30(2) (rule 218(2)) dates the deposit from the month of deduction.
SALARY_PAID_LATER = ("The TDS on salary date is for salary paid within the month it is for. Tax on salary is deducted when the "
                     "salary is paid, so where a month's salary is paid later its deposit is due by the seventh of the month after "
                     "the payment, or by 30 April for a payment made in March. A client's compliance calendar moves the date when "
                     "the run is recorded as paid.")


def _pt_not_in_this_list() -> str:
    """This list is for a month and names no client, and professional tax dates are the client's states' own."""
    from services import compliance_engine as ce
    *first, last = sorted(ce.PT_DATED_STATES.values())
    return ("Professional tax is not in this list, because each state fixes its own dates and this list is for no one client. For "
            f"{', '.join(first)} and {last}, and for the Greater Chennai Corporation, they are on the client's own compliance calendar, once it has a payroll engagement. For any "
            "other state or council, take the date from its own notification.")


_PT_NOT_IN_THIS_LIST = _pt_not_in_this_list()


def _esi_returns(fy_end: int) -> list[dict]:
    """The ESI returns that are not on a month's deposit row, as the two payroll calendars show them: the half-yearly ones and Form 8B
    for each month that owes one, soonest first, each with its own sentence."""
    from services import compliance_engine as ce
    rows = sorted(ce.esi_returns_of_contributions(fy_end) + ce.esi_form_8b_returns(fy_end), key=lambda r: r["due_date"])
    return [{**r, "period_start": r["period_start"].isoformat(), "period_end": r["period_end"].isoformat(),
             "due_date": r["due_date"].isoformat()} for r in rows]


@router.get("/payroll-deposit-due-dates/fy")
def payroll_deposit_due_dates_for_fy(
    financial_year: Annotated[FYLabel, Query(description="e.g. 2026-27")],
    current_user: dict = Depends(rbac("compliance_record", "read")),
):
    """The same answer for all twelve wage months of one financial year.

    The firm-level payroll report is a WHOLE-YEAR statutory calendar, so asking
    the per-month endpoint twelve times would be twelve round trips for
    arithmetic. One call, twelve months, and the four return dates once.

    `financial_year` is an FYLabel, so "2026-28" is refused rather than read as
    2026-27 — see models/fy.py. Written `Annotated[FYLabel, Query(...)]` and not
    `FYLabel = Query(...)`, which validates NOTHING: FastAPI builds the field
    from Query() in the default position and discards the Annotated metadata,
    silently, so the endpoint reads as guarded.
    """
    from services import compliance_engine as ce
    from domain.compliance import dates_in_force  # the dates in force, a recorded extension included (POST-A-624)

    start_year = int(financial_year[:4])
    fy_end = start_year + 1
    months = [(start_year, m) for m in range(4, 13)] + \
             [(fy_end, m) for m in range(1, 4)]
    return api_response(True, {
        "financial_year": financial_year,
        "months": [
            {
                "year": y, "month": m,
                "quarter": ce.tds_quarter_of_month(m),
                "deposits": [
                    {"label": d["label"], "authority": d["authority"],
                     "statute": d["statute"], "due_date": d["due_date"].isoformat()}
                    for d in dates_in_force.payroll_deposit_due_dates(y, m)
                ],
            }
            for y, m in months
        ],
        "returns": [
            {"label": f"TDS return {r['quarter']}", "quarter": r["quarter"],
             "authority": "Income Tax Department",
             "statute": "IT Act Rule 31A(2)",
             "due_date": r["due_date"].isoformat()}
            for r in dates_in_force.tds_return_due_dates_for_fy(fy_end)
        ],
        "esi_returns": _esi_returns(fy_end),
        "gaps": [
            _PT_NOT_IN_THIS_LIST,
            SALARY_PAID_LATER,
        ],
    })


@router.get("/payroll-deposit-due-dates")
def payroll_deposit_due_dates(
    year: int, month: int,
    current_user: dict = Depends(rbac("compliance_record", "read")),
):
    """Every statutory deposit arising from one month's payroll, and the TDS
    return the month falls in.

    WHY THIS ENDPOINT EXISTS (PAY-19). `compliance_engine` has computed these
    since it was written and CLAUDE.md names it "the single source for every
    due date" — but the two payroll calendars in apps/web did not call it or
    anything else. They built their own lists in the browser, and the two
    disagreed with the engine and with each other:

      * both INVENTED a monthly Professional Tax row, dated the last day of the
        month and described as "Maharashtra: Rs 200 if > Rs 10,000", FOR EVERY
        CLIENT. The engine deliberately omits PT — its date is fixed by each
        state, there is no single rule, and this codebase models the slabs for
        four states of twenty-two. A wrong date in a CA's calendar is worse
        than a missing one, which is exactly what payroll_deposit_due_dates'
        own docstring says.
      * both OMITTED the ESI deposit (the 15th, reg. 31) and the monthly salary
        TDS deposit (the 7th, Rule 30(2) — 30 April for March). Those are the
        two that attract interest: s.201(1A)(ii) charges 1.5% a month from the
        date of DEDUCTION, so three weeks late on March costs two months of it.

    NO CLIENT, so no client scoping: this is a calendar calculator for a
    period, the same shape as /due-dates/calculate beside it, and it is listed
    under the same exemption for the same reason.

    PROFESSIONAL TAX IS RETURNED AS A NAMED GAP rather than omitted silently.
    A calendar that simply has no PT row cannot be told apart from one whose
    client has no PT liability, and the CA is the only one who can settle it.
    """
    from services import compliance_engine as ce
    from domain.compliance import dates_in_force  # the dates in force, a recorded extension included (POST-A-624)

    if not 1 <= month <= 12:
        raise HTTPException(status_code=422,
                            detail=f"month must be 1-12 — got {month}.")

    deposits = [
        {"label": d["label"], "authority": d["authority"],
         "statute": d["statute"], "due_date": d["due_date"].isoformat()}
        for d in dates_in_force.payroll_deposit_due_dates(year, month)
    ]

    # ALL FOUR QUARTERS OF THE MONTH'S OWN FINANCIAL YEAR, not "the quarter this
    # month is in". That distinction is a defect the browser had: January is Q4,
    # whose return is not due until 31 May, while the Q3 return is due on
    # 31 JANUARY itself — so a CA opening the calendar in January was shown a
    # deadline five months out and not the one falling that week. Returning all
    # four takes the choice away from the caller.
    #
    # Rule 31A(2) sets one date per quarter whatever the form — 24Q, 26Q, 27Q —
    # and Q4 is the exception: 31 May, not the end of the month following
    # quarter end.
    fy_end = year if month <= 3 else year + 1
    return api_response(True, {
        "period": {"year": year, "month": month,
                   "quarter": ce.tds_quarter_of_month(month),
                   "financial_year_end": fy_end},
        "deposits": deposits,
        "returns": [
            {"label": f"TDS return {r['quarter']}", "quarter": r["quarter"],
             "authority": "Income Tax Department",
             "statute": "IT Act Rule 31A(2)",
             "due_date": r["due_date"].isoformat()}
            for r in dates_in_force.tds_return_due_dates_for_fy(fy_end)
        ],
        "esi_returns": _esi_returns(fy_end),
        "gaps": [
            _PT_NOT_IN_THIS_LIST,
            SALARY_PAID_LATER,
        ],
    })


@router.get("/statutory-calendar")
def statutory_calendar(
    limit: Annotated[int, Query(ge=1, le=20, description="how many rows, nearest first")] = 6,
    current_user: dict = Depends(rbac("compliance_record", "read")),
):
    """The next statutory dates of the firm's year, nearest first, for the home page (POST-A-635).

    The home page built this list in the browser from hard-coded days, so every GSTR-3B was the 20th and the ITR row could only
    ever be the 31 July case. It is `domain/compliance/statutory_calendar` now, built from the dates in force (a recorded
    extension applied), and a row whose date depends on a fact about a client says which case it shows in `assumed`.

    NO CLIENT, so no client scoping: the firm's general calendar, the same shape as /due-dates/calculate below and exempt for
    the same reason. Each client's own dates are on the Deadlines list. "Today" is India's day.
    """
    from core.ist_clock import ist_today
    from domain.compliance import statutory_calendar as calendar
    today = ist_today()
    return api_response(True, {"today": today.isoformat(), "rows": calendar.upcoming(today, limit)})


@router.get("/due-dates/calculate")
def calculate_due_dates(year: int, month: int,
                        frequency: str = MONTHLY,
                        state_code: Optional[str] = None,
                        current_user: dict = Depends(rbac("compliance_record", "read"))):
    """
    Calculate all GST due dates for a given month.
    Ref: CGST Act 2017, Sections 37 and 39; Rule 61A for QRMP.

    `frequency` is monthly or quarterly (QRMP). A quarterly GSTR-3B falls on the
    22nd or the 24th depending on the state of registration, so `state_code` is
    what decides it; `gstr3b_state_category` in the response is null when the
    state is unknown, which means the date returned is the earlier of the two
    and should be presented as assumed rather than known.

    `itr_due_date` had the same shape of problem and no such warning: it was
    itr_due_date(fy_end) with is_audit defaulting to False, so it stated
    31 July as fact. This endpoint NAMES NO ASSESSEE — it is a calendar
    calculator for a period, and that is why it is exempt from client scoping
    (tests/test_router_client_scope.py) — so it cannot resolve Explanation 2 at
    all. It now says so: `itr_due_date_decided` is false and the gap points at
    GET /api/compliance/itr-due-date, which takes a client and answers
    properly. Giving THIS handler a client parameter instead would have made an
    endpoint that deliberately has no assessee acquire one — and would have
    broken the exemption it is listed under.
    """
    fy_end = year if month <= 3 else year + 1
    freq = QUARTERLY if str(frequency).lower() == QUARTERLY else MONTHLY

    from services.compliance_obligation_service import itr_due_date_for_client
    from domain.compliance import dates_in_force  # the dates in force, a recorded extension included (POST-A-624)
    itr = dates_in_force.itr_resolved(itr_due_date_for_client(f"{fy_end - 1}-{str(fy_end)[-2:]}"), fy_end, state_code)

    return api_response(True, {
        "period": f"{year}-{month:02d}",
        "frequency": freq,
        "gstr1_due_date": dates_in_force.gstr1(year, month, freq, state_code).isoformat(),
        "gstr3b_due_date": dates_in_force.gstr3b(year, month, freq, state_code).isoformat(),
        "gstr3b_state_category": gst_state_category(state_code) if freq == QUARTERLY else None,
        "gstr9_due_date": dates_in_force.gstr9(fy_end, state_code).isoformat(),
        "itr_due_date": itr["due_date"],
        "itr_due_date_decided": itr["decided"],
        "itr_due_date_basis": itr["basis"],
        "itr_statutory_gaps": [
            "This endpoint names no assessee, so IT Act §139(1) Explanation 2 "
            "cannot be applied: 31 October is the due date for a company and "
            "for anyone whose accounts are required to be audited, 30 November "
            "where a §92E report is required, and from FY 2025-26 31 August for "
            "business or professional income whose accounts are not required to "
            "be audited. The date above is the earliest, 31 July. GET /api/compliance/itr-due-date resolves "
            "it for a named client and financial year."
        ],
        "advance_tax_schedule": dates_in_force.advance_tax_due_dates(fy_end, state_code),
    })


# ── The firm-level trackers' rows (POST-A-208, POST-B-326) ──────────────────
#
# The firm-level /gst and /income-tax trackers READ `compliance_calendar` and the income-tax one INSERTED into it from the browser, over
# PostgREST (POST-A-208 moved both behind these routes). That table was a second deadline list nothing kept in step with the obligation
# store, so a partner could be told a return was filed on the tracker and not started on Deadlines. The owner decided on 1-12-2026 that
# there is ONE list (POST-B-326): the trackers read, add to and mark filed the obligations in `compliance_records`, through the
# obligation's own door, and the calendar is retired. The routes keep their paths and their answer's shape, so the screens are unchanged
# in what they draw; a row's `filing_status` is derived from the obligation's state by `compliance_overdue.calendar_filing_status`.

#: The return types each tracker lists. Both read one client embed (name, GSTIN, PAN, entity type: the GST screen shows the GSTIN, the
#: income-tax one the PAN and entity type), so the select below is ONE literal that test_backend_columns_exist_pg.py can check against the
#: real schema; a select built by concatenation is an unreadable reference whose columns are never checked.
_TRACKER_FAMILIES = {
    "gst": ("GSTR1", "GSTR3B", "GSTR9"),
    "itr": ("ITR",),
}


def _tracker_row(record: dict) -> dict:
    """An obligation as a tracker row: its kind as `compliance_type`, its state as `filing_status` (filed, na or pending), and its
    acknowledgement as `arn_number`, the names the screens draw from. The obligation's own fields ride along unchanged."""
    return {**as_calendar_entry(record), "arn_number": record.get("acknowledgement_no")}


@router.get("/calendar/tracker")
def calendar_tracker_rows(
    family: Annotated[Literal["gst", "itr"], Query()],
    current_user: dict = Depends(rbac("compliance_record", "read")),
):
    """Every obligation one firm-level tracker lists (`gst`: GSTR-1, GSTR-3B, GSTR-9; `itr`: the income-tax return), oldest due date
    first, each with its client's name (and GSTIN, or PAN and entity type). The deadline list itself, not a copy (POST-B-326).

    FIRM-SCOPED, AND NARROWED TO THE CALLER'S CLIENTS: a Partner reads the firm, anyone else the clients assigned to them (a row of a
    client outside that set is dropped, as the other firm screens do). READ IN PAGES: one row per return per client per period, every year,
    is more than PostgREST returns in one answer, and the screen counts the newest filings, so a cut list would lose exactly those.
    A deleted obligation is not listed. A row's `clients` is None when the client row could not be read; the screen shows no name then,
    and does not guess one."""
    types = _TRACKER_FAMILIES[family]
    firm_id = current_user.get("firm_id") or ""
    if _USE_MOCK:
        from repositories.compliance_records_repository import compliance_records_repo
        rows = sorted((r for r in compliance_records_repo.find_all(firm_id=firm_id) if r.get("obligation_type") in types),
                      key=lambda r: (str(r.get("due_date") or ""), str(r.get("id") or "")))
        return api_response(True, [_tracker_row({**r, "clients": None}) for r in filter_by_client(current_user, rows)])
    from core.db_paging import fetch_all_ordered
    from core.supabase_client import get_supabase
    db = get_supabase()
    rows = fetch_all_ordered(
        lambda: (db.table("compliance_records")
                 .select("id, firm_id, client_id, compliance_type, obligation_type, period_label, period_start, period_end, due_date, "
                         "status, filed_date, acknowledgement_no, notes, created_at, clients(client_name, gstin, pan, entity_type)")
                 .eq("firm_id", firm_id).in_("obligation_type", list(types)).is_("deleted_at", "null")),
        order=[("due_date", False)], label=f"compliance.calendar_tracker.{family}")
    return api_response(True, [_tracker_row(r) for r in filter_by_client(current_user, rows)])


class CalendarEntryIn(BaseModel):
    client_id: str
    compliance_type: Literal["GSTR1", "GSTR3B", "GSTR9", "ITR"]
    period_start: str
    period_end: str
    due_date: str
    #: The ITR form the CA picked: the kind is the bare "ITR" (the generator writes one ITR obligation a year), so the form rides here.
    notes: Optional[str] = None

    @field_validator("period_start", "period_end", "due_date")
    @classmethod
    def _a_day(cls, v, info):
        return a_real_date(v, info.field_name)

    @field_validator("period_end")
    @classmethod
    def _ends_after_it_starts(cls, v, info):
        start = info.data.get("period_start")
        if start and v < start:
            raise ValueError("period_end is before period_start.")
        return v


@router.post("/calendar")
def add_calendar_entry(
    body: CalendarEntryIn,
    current_user: dict = Depends(rbac("compliance_record", "write")),
):
    """Add one return to the deadline list, NOT STARTED, as an ordinary obligation (POST-B-326: this added a row to the retired calendar,
    which no other screen read). It is never created filed: recording a filing is `PATCH /calendar/{id}/filed`, the obligation's own door,
    which writes the filing row that locks the period.

    The client is the caller's (404 otherwise, existence not disclosed). The list holds one obligation per client, return type and period
    start, the generator's key, so a second is answered in a sentence and not as the database's own words."""
    assert_client_access(current_user, body.client_id)
    from services import compliance_obligation_service as obligations
    notes = (body.notes or "").strip() or None
    try:
        row = obligations.add_one(current_user.get("firm_id") or "", body.client_id, body.compliance_type,
                                  period_start=body.period_start, period_end=body.period_end, due_date=body.due_date,
                                  notes=notes, actor=current_user)
    except obligations.AlreadyOnTheList as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from None
    except Exception as exc:                                    # noqa: BLE001
        text = str(exc)
        if "23505" in text or "duplicate key" in text:          # two people adding the same return at once: the index answers
            raise HTTPException(status_code=409, detail=(
                f"This client already has a {body.compliance_type} on the deadline list for the period starting {day_text(body.period_start)}. "
                "Nothing was added.")) from None
        raise
    return api_response(True, _tracker_row(row))


@router.patch("/calendar/{record_id}/filed")
def mark_calendar_entry_filed(
    record_id: str,
    body: MarkFiledIn,
    current_user: dict = Depends(rbac("compliance_record", "write")),
):
    """Record that an obligation on a firm-level tracker was filed — and, for a GST return, close its period.

    # CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT. Nothing here talks to a portal.
    # This records what a human has already filed there, which is exactly the
    # genuine path CLAUDE.md describes: the CA files on gst.gov.in, then tells
    # the software.

    THE OBLIGATION'S OWN DOOR (POST-B-326). This wrote the retired calendar and recorded the filing beside it, so the obligation on
    Deadlines stayed "Not Started" for a return the tracker called filed. It now walks the obligation to Filed through
    `compliance_record_service.mark_filed`, which asks the filing date (not before the period ends, not in the future), records the
    filing row that locks the period for a GSTR-1 or GSTR-3B, and keeps the ARN as the acknowledgement. One door, so the two screens
    cannot disagree.

    Answers what the caller must be able to see:

      * `filing_recorded` — whether a public.filings row was written, which is
        the same as whether the period is now locked;
      * `filing_not_recorded_reason` — if not, WHY. A GSTR-9 tick is a real
        thing to record and still locks nothing;
      * `workspace_return` — a prepared GSTR-1/3B for the same client and
        period that is NOT yet submitted in the client workspace. That is the
        disagreement GST-14 is about, and it is surfaced rather than resolved:
        moving a prepared return to "submitted" needs Manager+ and an explicit
        ca_approved on the workspace endpoint (CGST §37), and marking an
        obligation filed is not that approval.
    """
    firm_id = current_user.get("firm_id") or ""
    try:
        record = compliance_record_service.get_record(record_id, firm_id=firm_id)
    except NotFoundError:
        raise HTTPException(status_code=404, detail="Compliance entry not found") from None
    # The caller may only touch a client they are assigned to (M2). Reading the row firm-scoped is not enough: firm_id alone let one staff
    # member mark another's client filed.
    assert_client_access(current_user, record.get("client_id"), detail="Compliance entry not found")
    arn = (body.arn or "").strip() or None
    try:
        updated = compliance_record_service.mark_filed(
            record_id, firm_id=firm_id, actor=current_user, acknowledgement_no=arn, filed_date=body.filed_date)
    except NotFoundError:
        raise HTTPException(status_code=404, detail="Compliance entry not found") from None
    except RecordValidationError as e:
        raise HTTPException(status_code=422, detail=e.message) from None
    lock = updated.pop("filing_lock", None) or {}
    kind = str(record.get("obligation_type") or record.get("compliance_type") or "")
    start = str(record.get("period_start") or "")[:10]
    return api_response(True, {
        "record": _tracker_row(updated),
        "filing_recorded": bool(lock.get("recorded")),
        "filing_not_recorded_reason": None if lock.get("recorded") else (
            lock.get("reason") or _NO_FILING_ROW_REASON.get(kind, _NO_FILING_ROW_DEFAULT)),
        "period_locked_from": lock.get("locked_from"),
        "period_locked_to": lock.get("locked_to"),
        "workspace_return": None if _USE_MOCK else _unsubmitted_workspace_return(
            _tracker_db(), firm_id, record.get("client_id") or "", kind, start),
    })


#: The database the tracker's look-up of a prepared return reads, the request's own (`core.db_provider`, the one door).
_tracker_db = db_provider.request_db


def _unsubmitted_workspace_return(db, firm_id: str, client_id: str,
                                  compliance_type: str, period_start: str):
    """A prepared GSTR-1/3B for the same client and month that is still not
    submitted in the client workspace.

    Reported, never changed. The tracker saying "filed" and the workspace
    saying "draft" is the contradiction GST-14 names; the honest resolution is
    to show the CA that the prepared return still needs approving there, not to
    approve it from here — the workspace endpoint requires Manager+ and an
    explicit ca_approved for exactly that transition (CGST §37).
    """
    if not (client_id and len(period_start) == 10):
        return None
    period = f"{period_start[5:7]}{period_start[0:4]}"
    # The two tables are named as LITERALS, in two branches, rather than looked
    # up into db.table(variable). A dynamic table name is invisible to
    # test_backend_columns_exist_pg.py — it counts it as an unreadable
    # reference and stops checking the columns entirely — and this query names
    # four of them. Two branches cost three lines and keep them checkable.
    try:
        if compliance_type == "GSTR1":
            table = "gstr1_returns"
            found = (db.table("gstr1_returns").select("id, period, status")
                     .eq("firm_id", firm_id).eq("client_id", client_id)
                     .eq("period", period).limit(1).execute().data) or []
        elif compliance_type == "GSTR3B":
            table = "gstr3b_returns"
            found = (db.table("gstr3b_returns").select("id, period, status")
                     .eq("firm_id", firm_id).eq("client_id", client_id)
                     .eq("period", period).limit(1).execute().data) or []
        else:
            return None
    except Exception:                                            # noqa: BLE001
        return None
    if not found or found[0].get("status") == "submitted":
        return None
    return {"id": found[0].get("id"), "period": period,
            "status": found[0].get("status"), "table": table}

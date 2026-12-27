"""
Compliance Operations router (Phase 4.4) — the operational layer over the
canonical obligation entity (compliance_records): generation, assignment,
lifecycle transitions, the Practice → Compliance dashboard, the calendar
projection, and internal escalations.

Thin surface over services/compliance_obligation_service.py + the existing
compliance_record_service. Distinct paths from routers/compliance.py (which owns
/tasks, /calendar, /seed). Never files anything; escalations are internal only.
"""
from datetime import date, datetime, timedelta, timezone
from typing import Annotated, Optional
from fastapi import APIRouter, Depends, HTTPException, Query, Response
from pydantic import BaseModel, field_validator

from models.common import api_response
from core.permissions import rbac
from core.authz import filter_by_client, assert_client_access, effective_client_ids
from core.exceptions import ValidationError, NotFoundError
from core.ist_clock import ist_today
from domain.practice import ical as ical_file, obligation_csv
from services import compliance_obligation_service as obligations
from services import named_row_ownership
from services.audit_service import audited
from core import db_provider
from domain.compliance_record_service import (
    MAX_REOPEN_REASON_CHARS, NO_TAX_DEDUCTED_OBLIGATION_TYPES, NOT_REQUIRABLE_OBLIGATION_TYPES, REOPEN_AFTERMATH,
    REOPENABLE_OBLIGATION_TYPES, REOPENED_STATUS, REQUIRED_AGAIN_STATUS, clean_filed_date,
    compliance_record_service,
)
from repositories.compliance_records_repository import compliance_records_repo
from services import tds_month_books
from models.fy import OptionalFYLabel

router = APIRouter(prefix="/api/compliance", tags=["compliance_ops"])


def _assert_obligation_scope(current_user: dict, record_id: str) -> dict:
    """Resolve a compliance_records row and 404 unless it belongs to the
    caller's firm and the caller may access its client.

    Sweep finding: assign/transition/mark-filed all called the domain
    service (compliance_record_service.get_record / update_record /
    mark_filed) directly, which only checks firm_id. routers/
    compliance_records.py resolves the SAME table and additionally calls
    assert_client_access at its own call sites before ever touching
    update_record — the identical resource guarded in one caller and not
    the other. This mirrors that call site rather than pushing the check
    into the shared domain service, so compliance_records.py's own
    (independent) checks are untouched."""
    try:
        rec = compliance_record_service.get_record(record_id, firm_id=current_user["firm_id"])
    except NotFoundError as _cause:
        raise HTTPException(status_code=404, detail="Compliance obligation not found.") from _cause
    assert_client_access(current_user, rec.get("client_id"), detail="Compliance obligation not found.")
    return rec


class AssignBody(BaseModel):
    preparer_id: Optional[str] = None
    reviewer_id: Optional[str] = None
    approver_id: Optional[str] = None


def _a_filing_date(v: Optional[str]) -> Optional[str]:
    """A date somebody typed, or nothing. Absent stays absent — whether it is
    REQUIRED depends on the obligation (a GSTR-1/3B closes a period and needs it)
    and only the service knows the obligation."""
    return None if v in (None, "") else clean_filed_date(v)


class TransitionBody(BaseModel):
    status: str
    # Read only on the move to Filed. See compliance_obligation_service.transition.
    filed_date: Optional[str] = None
    acknowledgement_no: Optional[str] = None

    _date = field_validator("filed_date")(lambda cls, v: _a_filing_date(v))


class MarkFiledBody(BaseModel):
    acknowledgement_no: Optional[str] = None
    # REQUIRED (422 from the service) for a GSTR-1 or GSTR-3B, which closes its
    # period; optional for every other obligation, where today is recorded.
    filed_date: Optional[str] = None

    _date = field_validator("filed_date")(lambda cls, v: _a_filing_date(v))


class ReopenBody(BaseModel):
    """Why a recorded filing is being taken back. Required: the reason is kept on the obligation and in the audit log."""
    reason: str


def _filing_fields(updated: dict) -> dict:
    """What the caller must be able to see about whether the period closed.

    The same four keys `PATCH /calendar/{id}/filed` answers, for the same
    reason: a tick that locked nothing has to say so. Popped off the obligation
    because it is a property of the act of filing, not a column of the row."""
    lock = updated.pop("filing_lock", None)
    if lock is None:
        return {}
    return {
        "filing_recorded": lock["recorded"],
        "filing_not_recorded_reason": lock["reason"],
        "period_locked_from": lock["locked_from"],
        "period_locked_to": lock["locked_to"],
    }


class GenerateBody(BaseModel):
    """The same two values /obligations/generate takes as query parameters.

    They were query-only, so a caller that sent them in the JSON body — which
    is the natural shape for a POST, and what the foreign-vendor walkthrough
    sent — had them SILENTLY IGNORED and got the current financial year's
    obligations for the whole firm instead of the year and client it asked
    for. Nothing in the response said so; the response even names the FY it
    used, which read as confirmation.
    """
    client_id: Optional[str] = None
    financial_year: OptionalFYLabel = None


def _one_of(name: str, from_query: Optional[str], from_body: Optional[str]) -> Optional[str]:
    """The value a caller gave, whether they put it in the query or the body.

    Refuses rather than picking when both are present and differ: a caller who
    sent two different financial years has a bug, and choosing one for them
    hides it behind a plausible answer."""
    if from_query is not None and from_body is not None and from_query != from_body:
        raise HTTPException(
            status_code=422,
            detail=(f"{name} was sent twice with different values "
                    f"({from_query!r} in the query, {from_body!r} in the body). "
                    f"Send it once."))
    return from_query if from_query is not None else from_body


@router.get("/obligations")
def list_obligations(client_id: Optional[str] = Query(None),
                     status: Optional[str] = Query(None),
                     compliance_type: Optional[str] = Query(None),
                     current_user: dict = Depends(rbac("compliance", "read"))):
    """List compliance obligations (canonical compliance_records), with risk scores.
    Assignment-scoped: non firm-wide roles see only obligations for their assigned
    clients (M2/M5), mirroring routers/compliance.py."""
    rows = compliance_record_service.list_records(
        firm_id=current_user["firm_id"], client_id=client_id,
        status=status, compliance_type=compliance_type)
    rows = filter_by_client(current_user, rows)   # M2/M5: assignment scope
    rows = obligations.with_people_named(current_user["firm_id"], rows)   # POST-A-206: who prepares and reviews each
    return api_response(True, {"obligations": rows, "total": len(rows)})


@router.get("/obligations/gst-filing-bar")
def gst_filing_bar(client_id: Optional[str] = Query(None), current_user: dict = Depends(rbac("compliance", "read"))):
    """The unfiled GST returns on the calendar that cannot be furnished on the portal any more, or soon cannot: three years from the
    due date (CGST Act ss.37(5), 39(11), 44(2), inserted by the Finance Act 2023; POST-B-095). Assignment-scoped like the list of
    obligations; a named client is asserted."""
    if client_id:
        assert_client_access(current_user, client_id)
    rows = compliance_record_service.list_records(firm_id=current_user["firm_id"], client_id=client_id)
    rows = filter_by_client(current_user, rows)
    return api_response(True, obligations.gst_filing_bar(current_user["firm_id"], rows))


@router.get("/obligations/notes")
def obligation_notes(client_id: str = Query(...), financial_year: Annotated[OptionalFYLabel, Query()] = None,
                     current_user: dict = Depends(rbac("compliance", "read"))):
    """What one client's calendar does not hold for a year, or could not decide, in the generator's own words (POST-A-852): a return no date is
    held for, a turnover nobody recorded, a due date that is an assumption. Reads only; the current year where none is named."""
    assert_client_access(current_user, client_id)
    return api_response(True, {"notes": obligations.calendar_notes(current_user["firm_id"], client_id, financial_year)})


@router.post("/obligations/generate")
def generate_obligations(client_id: Optional[str] = Query(None),
                         financial_year: Annotated[OptionalFYLabel, Query()] = None,
                         body: Optional[GenerateBody] = None,
                         current_user: dict = Depends(rbac("compliance", "write"))):
    """Generate obligations for active engagements (idempotent). Draft obligations
    only — never files. Runs the same logic the daily scheduler uses.

    Sweep finding: a named client_id was never checked against the caller's
    assignment; an omitted client_id ran the WHOLE FIRM'S generation
    (compliance.write is Executive+, not firm-wide-only). A named client is
    asserted directly; an omitted one is confined via allowed_client_ids —
    the same recurring_invoices.py "/run" shape, not a blanket 403, since a
    partial per-caller run is an honest answer here."""
    # Query parameter or JSON body — either is honoured, and the two are only
    # allowed to disagree by one of them being absent. Silently preferring one
    # is how a caller ends up generating a year it did not ask for.
    client_id = _one_of("client_id", client_id, body.client_id if body else None)
    # Both are OptionalFYLabel, so FastAPI has already refused a label that is
    # not a financial year and canonicalised the rest before this runs. That
    # also means '2025-2026' in the query and '2025-26' in the body arrive
    # equal, and are correctly NOT reported as a disagreement.
    financial_year = _one_of("financial_year", financial_year,
                             body.financial_year if body else None)

    if client_id:
        assert_client_access(current_user, client_id)
    return api_response(True, obligations.generate_due(
        current_user["firm_id"], client_id=client_id, financial_year=financial_year, actor=current_user,
        allowed_client_ids=effective_client_ids(current_user)))


@router.post("/obligations/{record_id}/assign")
def assign_obligation(record_id: str, body: AssignBody,
                      current_user: dict = Depends(rbac("compliance", "write"))):
    """Set preparer / reviewer / approver on an obligation (audited + timelined)."""
    rec = _assert_obligation_scope(current_user, record_id)
    # Each person named is a member of the caller's firm. Only `assigned_to` (which this route sets to the preparer) is keyed, to `users`;
    # `preparer_id`, `reviewer_id` and `approver_id` are bare uuids (migration 108), so for them this check is the only one.
    # And each can open the obligation's client (POST-A-451): the nightly run mails all three about it by name, and the work is done
    # inside the client.
    _db = db_provider.request_db_or_none()
    named_row_ownership.member_is_the_firms(_db, current_user["firm_id"], body.preparer_id)
    named_row_ownership.member_is_the_firms(_db, current_user["firm_id"], body.reviewer_id)
    named_row_ownership.member_is_the_firms(_db, current_user["firm_id"], body.approver_id)
    client_id = (rec or {}).get("client_id")
    named_row_ownership.member_reaches_client(_db, current_user["firm_id"], body.preparer_id, client_id)
    named_row_ownership.member_reaches_client(_db, current_user["firm_id"], body.reviewer_id, client_id)
    named_row_ownership.member_reaches_client(_db, current_user["firm_id"], body.approver_id, client_id)
    return api_response(True, obligations.assign(
        current_user["firm_id"], record_id, preparer_id=body.preparer_id,
        reviewer_id=body.reviewer_id, approver_id=body.approver_id, actor=current_user))


class StageListIn(BaseModel):
    """The firm's choice for one kind of obligation. `stages` null keeps the product's own; `make_task_days_before` null makes no task by
    itself; both null forgets the firm's choice."""
    stages: Optional[list[str]] = None
    make_task_days_before: Optional[int] = None


@router.get("/obligation-stages")
def list_obligation_stages(current_user: dict = Depends(rbac("compliance", "read"))):
    """The stages each kind of obligation is worked in at this firm, and when its task is made by itself (POST-A-206)."""
    from services import obligation_stage_lists_service
    return api_response(True, obligation_stage_lists_service.listing(current_user["firm_id"]))


@router.put("/obligation-stages/{obligation_type}")
def save_obligation_stages(obligation_type: str, body: StageListIn, current_user: dict = Depends(rbac("settings", "write"))):
    """Keep the firm's own stages for a kind of obligation (or `GENERAL`), and the days before the due date its task is made. A firm setting,
    so `settings` `write`, a Partner's to start with. Tasks already made keep their checklists."""
    from services import obligation_stage_lists_service
    return api_response(True, obligation_stage_lists_service.save(current_user, obligation_type, body.stages, body.make_task_days_before))


@router.post("/obligations/{record_id}/work")
@audited("compliance_obligation", "work_as_task", id_in=("task.id",))
def work_obligation(record_id: str, current_user: dict = Depends(rbac("task", "write"))):
    """Work an obligation as one task with its stages as a checklist (POST-A-206): made now, or the open one it already has.
    Ticking the last stage sends the obligation for review."""
    rec = _assert_obligation_scope(current_user, record_id)
    if not rec:
        raise HTTPException(status_code=404, detail="Compliance obligation not found.")
    from services import obligation_work_service
    return api_response(True, obligation_work_service.work(current_user, rec))


@router.post("/obligations/{record_id}/transition")
def transition_obligation(record_id: str, body: TransitionBody,
                          current_user: dict = Depends(rbac("compliance", "write"))):
    """Advance an obligation through its lifecycle (validated; invalid transitions rejected)."""
    _assert_obligation_scope(current_user, record_id)
    try:
        updated = obligations.transition(
            current_user["firm_id"], record_id, body.status, actor=current_user,
            filed_date=body.filed_date, acknowledgement_no=body.acknowledgement_no)
    except ValidationError as e:
        # The sentence as written, as the reopen door says it: `str(e)` puts "Validation error on filed_date:" in front of it. (No screen shows this door's
        # refusal in a dialog today: the Mark as Filed prompt asks `mark-filed`, below. It is the same speaker so that the two never disagree.)
        raise HTTPException(status_code=422, detail=e.message) from e
    except NotFoundError as _cause:
        raise HTTPException(status_code=404, detail="Compliance obligation not found.") from _cause
    return api_response(True, {"obligation": updated, **_filing_fields(updated)})


@router.post("/obligations/{record_id}/mark-filed")
def mark_filed_obligation(record_id: str, body: MarkFiledBody,
                          current_user: dict = Depends(rbac("compliance", "write"))):
    """R3.13e — one-click "mark as filed" for callers migrating off the
    simple pending/filed model of compliance_calendar: walks the real
    multi-step workflow's shortest valid path to Filed rather than requiring
    the caller to step through it manually. Optionally records an ARN /
    acknowledgement number in the same call.

    For a GSTR-1 or GSTR-3B this is also what CLOSES THE PERIOD: the filing is
    written to `public.filings`, the only table the period lock reads, so the
    books inside the return's own window stop moving — and `filed_date` is
    required, because the lock message quotes it. The answer says whether a
    period was locked and, where none was, why not."""
    _assert_obligation_scope(current_user, record_id)
    try:
        updated = compliance_record_service.mark_filed(
            record_id, firm_id=current_user["firm_id"], actor=current_user,
            acknowledgement_no=body.acknowledgement_no, filed_date=body.filed_date)
    except NotFoundError as _cause:
        raise HTTPException(status_code=404, detail="Compliance obligation not found.") from _cause
    except ValidationError as e:
        # mark_filed fast-forwards through update_record, which is where
        # apex-overview-practice-02's period-end check lives (a return whose
        # own period has not ended yet cannot be walked to Filed here either).
        # The sentence as written (see the transition door): the prompt shows it inside its dialog.
        raise HTTPException(status_code=422, detail=e.message) from e
    return api_response(True, {"obligation": updated, **_filing_fields(updated)})


@router.post("/obligations/{record_id}/reopen")
def reopen_obligation(record_id: str, body: ReopenBody,
                      current_user: dict = Depends(rbac("compliance", "approve"))):
    """Take back a recorded filing on a statutory DEPOSIT (PF, ESI, tax deducted at source, advance tax), with a written reason.

    A Filed obligation could only go to Completed, so a closure made from a wrong payment record or the wrong month could never be
    corrected. This is `compliance.approve` (Manager and above, or a per-person grant), a step above marking filed, because it
    undoes a statement the calendar made about the client's statutory position. It moves the obligation back to Ready To File,
    clears the filing date and acknowledgement number and keeps the reason on the row and in the audit log. It does NOT retract a
    payment record that closed it (that is retracted where it was recorded, and the answer says so), and it refuses in words an
    obligation that has a filing record behind it. Nothing is filed anywhere by this: CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT."""
    _assert_obligation_scope(current_user, record_id)
    try:
        updated = compliance_record_service.reopen_record(
            record_id, body.reason, firm_id=current_user["firm_id"], actor=current_user)
    except ValidationError as e:
        # The sentence as written: this one is shown to a person as it stands, without the field name in front of it.
        raise HTTPException(status_code=422, detail=e.message) from e
    except NotFoundError as e:
        raise HTTPException(status_code=404, detail="Compliance obligation not found.") from e
    aftermath = REOPEN_AFTERMATH.get(str(updated.get("obligation_type") or ""), "")
    return api_response(True, {
        "obligation": updated,
        "message": f"Reopened. It is back at {REOPENED_STATUS} and can be recorded as filed again. {aftermath}".strip(),
    })


@router.post("/obligations/{record_id}/not-required")
def obligation_not_required(record_id: str, body: ReopenBody,
                            current_user: dict = Depends(rbac("compliance", "approve"))):
    """Record, with a written reason, that an obligation the calendar carries is not owed by this client (POST-A-267, item 4).

    The types in `NOT_REQUIRABLE_OBLIGATION_TYPES`: an advance-tax instalment (the calendar carries all four for every client with
    the engagement, and a §44AD or §44ADA assessee owes only the 15 March one), and a monthly TDS deposit in which no tax was
    deducted (POST-A-674; Rule 30(2) has "all sums deducted" paid, so such a month owes nothing), which the door refuses where the
    books hold tax for the month (`services/tds_month_books`). The CA states why; the product decides nothing. It is
    `compliance.approve`, like the reopen door, because it takes an obligation off every count of what is late. It records
    nothing as filed and locks no period. CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT."""
    _assert_obligation_scope(current_user, record_id)

    def books(record: dict) -> tuple[bool, str]:
        answer = tds_month_books.read(db_provider.request_db_or_none(), firm_id=current_user["firm_id"], record=record)
        return answer.state == tds_month_books.NO_TAX, answer.sentence

    try:
        updated = compliance_record_service.mark_not_required(
            record_id, body.reason, firm_id=current_user["firm_id"], actor=current_user, books=books)
    except ValidationError as e:
        raise HTTPException(status_code=422, detail=e.message) from e
    except NotFoundError as e:
        raise HTTPException(status_code=404, detail="Compliance obligation not found.") from e
    if str(updated.get("obligation_type") or "") in NO_TAX_DEDUCTED_OBLIGATION_TYPES:
        message = ("Recorded: no tax was deducted in this month, with your reason. It no longer counts as open or late anywhere, "
                   f"and no payment was recorded. {tds_month_books.WHAT_IT_DOES_NOT_SAY} If tax was deducted after all, mark it "
                   "required again.")
    else:
        message = ("Recorded as not required of this client, with your reason. It no longer counts as open or late anywhere, and it "
                   "was not recorded as filed. If it is owed after all, mark it required again.")
    return api_response(True, {"obligation": updated, "message": message})


@router.get("/tds-month-books")
def tds_month_books_for_client(client_id: str = Query(...),
                               current_user: dict = Depends(rbac("compliance", "read"))):
    """What the books hold for each of the client's open monthly TDS deposits whose month has ended (POST-A-674), keyed by the
    obligation's id, so the Compliance tab can say on the row whether the books hold any tax deducted in the month. Two reads.
    It records nothing: the "no tax deducted" door reads the books again before it does."""
    assert_client_access(current_user, client_id)
    firm_id = current_user["firm_id"]
    records = [r for r in compliance_records_repo.find_all(firm_id=firm_id, client_id=client_id, include_practice=True)
               if str(r.get("obligation_type") or "") in NO_TAX_DEDUCTED_OBLIGATION_TYPES]
    return api_response(True, {"months": tds_month_books.hints(db_provider.request_db_or_none(), firm_id=firm_id,
                                                                client_id=client_id, records=records),
                               "caution": tds_month_books.WHAT_IT_DOES_NOT_SAY})


@router.post("/obligations/{record_id}/required-again")
def obligation_required_again(record_id: str, body: ReopenBody,
                              current_user: dict = Depends(rbac("compliance", "approve"))):
    """Take back a "not required" record, with a written reason: the obligation goes back to Not Started (POST-A-267, item 4)."""
    _assert_obligation_scope(current_user, record_id)
    try:
        updated = compliance_record_service.mark_required_again(
            record_id, body.reason, firm_id=current_user["firm_id"], actor=current_user)
    except ValidationError as e:
        raise HTTPException(status_code=422, detail=e.message) from e
    except NotFoundError as e:
        raise HTTPException(status_code=404, detail="Compliance obligation not found.") from e
    return api_response(True, {
        "obligation": updated,
        "message": f"Required again. It is back at {REQUIRED_AGAIN_STATUS}, and its due date says whether it is late.",
    })


@router.get("/next-due")
def next_due_for_client(client_id: str = Query(...),
                        area: Annotated[str, Query(pattern="^(gst|tds)$", description="gst or tds")] = "gst",
                        current_user: dict = Depends(rbac("compliance", "read"))):
    """What this client has due next in GST or TDS, from the calendar's own records (POST-A-688): for each kind of return or
    deposit, the earliest obligation not yet settled, with its period, its due date (a recorded extension already applied by the
    database) and whether it is overdue by the one rule every reader uses. An area with nothing on the calendar, and one whose
    obligations are all settled, are said in words rather than shown as nothing due."""
    from domain.compliance import next_due
    assert_client_access(current_user, client_id)
    rows = compliance_record_service.list_records(firm_id=current_user["firm_id"], client_id=client_id)
    return api_response(True, next_due.next_due(rows, area, ist_today()))


@router.get("/obligation-names")
def obligation_names(current_user: dict = Depends(rbac("compliance", "read"))):
    """What each obligation key on the calendar is called on a screen (POST-A-687): `{names: {key: name}}`, one list for every
    screen, so "GSTR3B" is shown as "GSTR-3B" everywhere and a key with no name fails a test, not a CA's eye."""
    from domain.compliance_names import OBLIGATION_NAMES
    return api_response(True, {"names": dict(OBLIGATION_NAMES)})


@router.get("/reopenable-types")
def reopenable_obligation_types(current_user: dict = Depends(rbac("compliance", "read"))):
    """Which obligation types the reopen door accepts, so a screen offers it only on those and holds no list of its own; and which
    ones the not-required door accepts (`not_requirable_types`), for the same reason."""
    return api_response(True, {"obligation_types": sorted(REOPENABLE_OBLIGATION_TYPES),
                               "not_requirable_types": sorted(NOT_REQUIRABLE_OBLIGATION_TYPES),
                               "max_reason_chars": MAX_REOPEN_REASON_CHARS})


@router.get("/obligations/mine")
def my_obligations(current_user: dict = Depends(rbac("compliance", "read"))):
    """The caller's own open obligations, the ones they are named on as preparer, reviewer or approver (POST-A-206), for My Work.
    Firm-scoped and narrowed to the caller's clients like the dashboard."""
    return api_response(True, obligations.my_obligations(
        current_user["firm_id"], current_user.get("id") or "",
        allowed_client_ids=effective_client_ids(current_user)))


@router.get("/dashboard")
def compliance_dashboard(current_user: dict = Depends(rbac("compliance", "read"))):
    """Practice → Compliance dashboard: summary + workload by staff + workload by
    client + the obligation queue.

    Sweep finding: unlike the tasks/lifecycle "aggregate counts only"
    dashboards left deliberately unscoped, this one returns the raw `queue`
    of obligation rows and a named `by_client` breakdown — real per-client
    data, not a cardinality signal. Narrowed via allowed_client_ids."""
    return api_response(True, obligations.dashboard(
        current_user["firm_id"], allowed_client_ids=effective_client_ids(current_user)))


#: The widest window one calendar read may ask for. A month grid needs about 42
#: days; a year is generous, and an unbounded window is the read this parameter
#: exists to avoid (the answer must be proportional to what is on the screen).
MAX_CALENDAR_WINDOW_DAYS = 400


@router.get("/obligations/calendar")
def obligations_calendar(client_id: Optional[str] = Query(None),
                         # Annotated, so a caller that invokes the handler directly (the
                         # existing router-level tests do) gets a real None and not a
                         # `Query` object that fails the comparison below.
                         date_from: Annotated[Optional[date], Query()] = None,
                         date_to: Annotated[Optional[date], Query()] = None,
                         current_user: dict = Depends(rbac("compliance", "read"))):
    """Calendar projection (upcoming / overdue / completed) over the canonical obligations.
    Assignment-scoped per bucket (M2/M5), mirroring routers/compliance.py.

    `date_from` / `date_to` bound upcoming and completed by due date, both
    inclusive; the OVERDUE bucket is never bounded (see `obligations.calendar`).
    Giving one without the other, a window that ends before it starts, or one wider
    than a year is refused rather than answered with something else — a calendar
    that quietly widened or narrowed the window would show a month that is not the
    one asked for."""
    _assert_a_calendar_window(date_from, date_to)
    cal = obligations.calendar(current_user["firm_id"], client_id=client_id,
                               date_from=date_from, date_to=date_to)
    cal = {bucket: filter_by_client(current_user, rows) for bucket, rows in cal.items()}
    return api_response(True, cal)


def _assert_a_calendar_window(date_from: Optional[date], date_to: Optional[date]) -> None:
    """The window rules both calendar reads share: both dates or neither, in order, and no wider than the cap."""
    if (date_from is None) != (date_to is None):
        raise HTTPException(status_code=422,
                            detail="Give both date_from and date_to, or neither.")
    if date_from is not None and date_to is not None:
        if date_to < date_from:
            raise HTTPException(status_code=422, detail="date_to is before date_from.")
        if (date_to - date_from) > timedelta(days=MAX_CALENDAR_WINDOW_DAYS):
            raise HTTPException(
                status_code=422,
                detail=f"A calendar window is at most {MAX_CALENDAR_WINDOW_DAYS} days.")


#: With no window given, the file covers a year ahead of today, because a calendar a person imports is read going forward.
DEFAULT_ICS_DAYS_AHEAD = 365


@router.get("/obligations/calendar.ics")
def obligations_calendar_ics(client_id: Optional[str] = Query(None),
                             date_from: Annotated[Optional[date], Query()] = None,
                             date_to: Annotated[Optional[date], Query()] = None,
                             include_completed: Annotated[bool, Query()] = False,
                             current_user: dict = Depends(rbac("compliance", "read"))):
    """The obligation calendar as an iCalendar file (POST-A-142): one all-day event per obligation, for a calendar application.

    The same rows, the same window rules and the same assignment scope as `obligations/calendar`, so the file never holds an
    obligation the screen would not show this caller. Overdue obligations are always in it (an overdue obligation is overdue
    whichever window is asked for, as on the screen). With no window the file covers today and a year ahead. FILED OBLIGATIONS ARE
    LEFT OUT unless `include_completed` asks for them. An obligation with no due date cannot be placed on a calendar: it is not in
    the file, and the file's own description says how many were left out (the column is NOT NULL, so this is a guard and not
    something the data is expected to do), so a missing event is never read as nothing being due.
    It transmits nothing and files nothing."""
    cal = _calendar_for_file(current_user["firm_id"], client_id, date_from, date_to)
    cal = {bucket: filter_by_client(current_user, rows) for bucket, rows in cal.items()}
    tagged, names = _tag_for_file(current_user["firm_id"], cal, include_completed)
    body = ical_file.from_rows([row for _bucket, row in tagged], names, now=datetime.now(timezone.utc))
    return Response(content=body, media_type="text/calendar; charset=utf-8",
                    headers={"Content-Disposition": 'attachment; filename="compliance-calendar.ics"'})


def _calendar_for_file(firm_id: str, client_id: Optional[str], date_from: Optional[date], date_to: Optional[date]) -> dict:
    """The calendar read a FILE is made from (POST-A-142), NOT YET NARROWED to the caller's clients: each file handler narrows it with
    `filter_by_client` in its own body, so the scope is visible where the route is declared and a handler that forgets it fails the
    router scope test. The screen's own window rules, and with no window today and a year ahead."""
    _assert_a_calendar_window(date_from, date_to)
    if date_from is None:
        today = ist_today()
        date_from, date_to = today, today + timedelta(days=DEFAULT_ICS_DAYS_AHEAD)
    return obligations.calendar(firm_id, client_id=client_id, date_from=date_from, date_to=date_to)


def _tag_for_file(firm_id: str, cal: dict, include_completed: bool) -> tuple[list[tuple[str, dict]], dict]:
    """The rows of an already-narrowed calendar that a file holds, each with the bucket the calendar read put it in, and the client
    names. Overdue is always in, filed ones only when asked for. One selection for every file format, so the iCalendar file and the
    spreadsheet can never disagree about which obligations are in them."""
    buckets = ["overdue", "upcoming"] + (["completed"] if include_completed else [])
    tagged = [(bucket, row) for bucket in buckets for row in cal[bucket]]
    names = obligations.client_names(firm_id, {str(r.get("client_id")) for _b, r in tagged if r.get("client_id")})
    return tagged, names


@router.get("/obligations/calendar.csv")
def obligations_calendar_csv(client_id: Optional[str] = Query(None),
                             date_from: Annotated[Optional[date], Query()] = None,
                             date_to: Annotated[Optional[date], Query()] = None,
                             include_completed: Annotated[bool, Query()] = False,
                             current_user: dict = Depends(rbac("compliance", "read"))):
    """The obligation calendar as a spreadsheet file (POST-A-142): one row per obligation, for a CA who sorts and sends them.

    The same selection as the iCalendar file and the screen (`_calendar_for_file`, `_tag_for_file`): the same window rules and assignment scope,
    overdue always in, filed ones only when `include_completed` asks, and with no window today and a year ahead. The server builds
    the file (`domain/practice/obligation_csv.py`): UTF-8 with a byte-order mark, a cell that a spreadsheet would run as a formula is
    written as text, and a row with no usable due date is kept with an empty date rather than dropped. It transmits nothing and
    files nothing."""
    cal = _calendar_for_file(current_user["firm_id"], client_id, date_from, date_to)
    cal = {bucket: filter_by_client(current_user, rows) for bucket, rows in cal.items()}
    tagged, names = _tag_for_file(current_user["firm_id"], cal, include_completed)
    return Response(content=obligation_csv.from_rows(tagged, names), media_type="text/csv; charset=utf-8",
                    headers={"Content-Disposition": 'attachment; filename="compliance-calendar.csv"'})


@router.post("/run-escalations")
def run_escalations(current_user: dict = Depends(rbac("compliance", "write"))):
    """Manually run compliance escalations now (7/3/1-day + overdue; internal only).
    Same job the daily scheduler runs — works whether the scheduler is on or off.

    Sweep finding: escalate() walked every open obligation in the FIRM with
    no assignment check (compliance.write is Executive+, not firm-wide-only).
    Confined via allowed_client_ids rather than a blanket 403 — escalating
    only one's own assigned clients is a complete, honest partial run, the
    same reasoning as generate_obligations above."""
    return api_response(True, obligations.escalate(
        current_user["firm_id"], actor=current_user,
        allowed_client_ids=effective_client_ids(current_user)))

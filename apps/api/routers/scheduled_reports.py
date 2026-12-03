"""Scheduled reports a person sends: the list of prepared runs, opening a file, Send and put aside (PRE-B-002).

The daily run prepares a scheduled report on its due day (`services/scheduled_report_service.py`); these routes are what a person
does with it next (`services/scheduled_report_send_service.py` says what a Send does and in what order). Nothing here runs by itself.

WHO
    Listing the runs is reading reports (`report:read`). Opening a prepared file and Send take a report out of the product, which is
    an export (`report:export`, a Manager and above, as a download of the same report is). Putting one aside is `report:write`. A run
    is one client's books, so every route that names a run asks whether the caller reaches the run's client, and a run in a client
    they do not reach is answered with the same words as a run that does not exist.
    The schedules themselves are listed with `report:read` and made, switched on or off and deleted with `report:write` (a Manager
    and above, the tier migration 261 gave the browser's writes to this table, which these routes replace); a schedule of a client
    the caller does not reach reads as one that does not exist (`services/scheduled_report_schedule_service.py`).
"""
from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Annotated, Literal, Optional
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from core import db_provider, list_window
from core.authz import assert_client_access, effective_client_ids
from core.permissions import rbac
from domain.reporting import report_schedule as rs
from models.common import api_response
from services import scheduled_report_schedule_service as schedules
from services import scheduled_report_send_service as sender
from services import scheduled_report_service as prep

logger = logging.getLogger("caflow.scheduled_reports_router")

router = APIRouter(prefix="/api/scheduled-reports", tags=["scheduled-reports"])


class ScheduleIn(BaseModel):
    """A new schedule. Every field is judged by `report_schedule`, which says what to correct; the model only bounds the shapes."""
    client_id: UUID
    report_type: str = Field(max_length=64)
    frequency: str = Field(max_length=32)
    day_of_month: int
    recipients: list[str] = Field(max_length=50)


class ScheduleSwitchIn(BaseModel):
    is_active: bool


class SendIn(BaseModel):
    #: The addresses to send to. Absent: the schedule's own list. Either way they are judged again at Send.
    recipients: Optional[list[str]] = Field(default=None, max_length=50)


def _refused(e: sender.SendRefused) -> HTTPException:
    return HTTPException(status_code=e.status_code, detail=e.sentence)


def _run_for(current_user: dict, run_id: UUID) -> dict:
    db = db_provider.service_db()
    try:
        run = sender.get_run(db, current_user["firm_id"], str(run_id))
    except sender.SendRefused as e:
        raise _refused(e) from None
    assert_client_access(current_user, run.get("client_id"), detail=sender.NOT_FOUND)
    return run


def _schedule_refused(e: schedules.ScheduleRefused) -> HTTPException:
    return HTTPException(status_code=e.status_code, detail=e.sentence)


def _schedule_for(current_user: dict, schedule_id: UUID) -> dict:
    """A schedule of the caller's firm that they reach. One with no client is a firm row (row security has always admitted it)."""
    try:
        schedule = schedules.get_schedule(db_provider.service_db(), current_user["firm_id"], str(schedule_id))
    except schedules.ScheduleRefused as e:
        raise _schedule_refused(e) from None
    if schedule.get("client_id"):
        assert_client_access(current_user, str(schedule["client_id"]), detail=schedules.NOT_FOUND)
    return schedule


@router.get("/kinds")
def kinds(current_user: dict = Depends(rbac("report", "read"))):
    """What a schedule may hold and how it works, in the server's words: every report kind (with why one cannot be scheduled),
    the frequencies, the days a report may fall due on, how many recipients a schedule takes, and whether the practice's mail is
    switched on, so the screen says so before anybody presses Send."""
    from services import practice_mail_service
    on = practice_mail_service.mail_enabled()
    return api_response(True, {
        "kinds": [k.as_dict() for k in rs.REPORT_KINDS], "frequencies": list(rs.FREQUENCIES),
        "min_day": rs.MIN_DAY, "max_day": rs.MAX_DAY, "max_recipients": rs.MAX_RECIPIENTS,
        "how_it_works": rs.HOW_IT_WORKS, "mail": {"enabled": on, "sentence": None if on else sender.MAIL_OFF},
    })


@router.get("/recipients")
def recipients(client_id: Annotated[UUID, Query()], current_user: dict = Depends(rbac("report", "read"))):
    """Everyone a report of this client may be mailed to today: the firm's active staff, the client's active portal contacts and
    the client's own email. A Send judges its list against the same people again."""
    assert_client_access(current_user, str(client_id))
    staff, contacts, client_email = sender.people_for(db_provider.service_db(), current_user["firm_id"], str(client_id))
    allowed = rs.allowed_recipients(staff=staff, contacts=contacts, client_email=client_email)
    return api_response(True, {"recipients": [r.as_dict() for r in allowed], "max_recipients": rs.MAX_RECIPIENTS})


@router.get("/runs")
def list_runs(client_id: Optional[UUID] = Query(default=None),
              status: Optional[list[str]] = Query(default=None),
              limit: int = Query(default=list_window.DEFAULT_LIST_LIMIT, ge=1, le=list_window.MAX_LIST_LIMIT),
              current_user: dict = Depends(rbac("report", "read"))):
    """The firm's scheduled-report runs the caller reaches, newest due date first, as a window that says when more exist."""
    unknown = sorted(set(status or ()) - set(prep.RUN_STATUSES))
    if unknown:
        raise HTTPException(status_code=422, detail=f"{', '.join(unknown)} is not a state a scheduled report can be in. "
                                                    f"The states are: {', '.join(prep.RUN_STATUSES)}.")
    if client_id:
        assert_client_access(current_user, str(client_id))
    data = sender.list_runs(db_provider.service_db(), current_user["firm_id"],
                            allowed_client_ids=effective_client_ids(current_user),
                            client_id=str(client_id) if client_id else None,
                            statuses=list(status) if status else None, limit=limit)
    data["max_limit"] = list_window.MAX_LIST_LIMIT
    return api_response(True, data)


@router.get("/runs/{run_id}/files/{fmt}")
def open_file(run_id: UUID, fmt: Literal["pdf", "xlsx"], current_user: dict = Depends(rbac("report", "export"))):
    """A link, valid for five minutes, to one prepared file of a run."""
    run = _run_for(current_user, run_id)
    try:
        return api_response(True, sender.open_file(run, fmt, firm_id=current_user["firm_id"]))
    except sender.SendRefused as e:
        raise _refused(e) from None


@router.post("/runs/{run_id}/send")
def send_run(run_id: UUID, body: SendIn, current_user: dict = Depends(rbac("report", "export"))):
    """Send a prepared run now, to the schedule's recipients or the ones chosen, judged again as they are today."""
    run = _run_for(current_user, run_id)
    try:
        result = sender.send_run(db_provider.service_db(), current_user["firm_id"], run, actor=current_user,
                                 now=datetime.now(timezone.utc), requested=body.recipients)
    except sender.SendRefused as e:
        raise _refused(e) from None
    return api_response(True, result)


@router.post("/runs/{run_id}/dismiss")
def dismiss_run(run_id: UUID, current_user: dict = Depends(rbac("report", "write"))):
    """Put a run aside. It stays on the record with who put it aside and when, and is not offered for sending."""
    run = _run_for(current_user, run_id)
    try:
        return api_response(True, sender.dismiss_run(db_provider.service_db(), current_user["firm_id"], run, actor=current_user,
                                               now=datetime.now(timezone.utc)))
    except sender.SendRefused as e:
        raise _refused(e) from None


# ── the schedules ──────────────────────────────────────────────────────────────────────────────────────────────────────

@router.get("/schedules")
def list_schedules(current_user: dict = Depends(rbac("report", "read"))):
    """Every schedule of the firm the caller reaches, newest first, each saying why the daily run will not prepare it, if it will not."""
    return api_response(True, schedules.list_schedules(db_provider.service_db(), current_user["firm_id"],
                                                       allowed_client_ids=effective_client_ids(current_user)))


@router.post("/schedules")
def create_schedule(body: ScheduleIn, current_user: dict = Depends(rbac("report", "write"))):
    """Make a schedule for one client, switched on. The client, the report, the frequency, the day and every recipient are judged
    first, and any problem refuses the whole schedule in words that say what to correct."""
    assert_client_access(current_user, str(body.client_id))
    try:
        made = schedules.create_schedule(db_provider.service_db(), db_provider.privileged_for(db_provider.service_db()),
                                         current_user["firm_id"], client_id=str(body.client_id), report_type=body.report_type,
                                         frequency=body.frequency, day_of_month=body.day_of_month, recipients=body.recipients)
    except schedules.ScheduleRefused as e:
        raise _schedule_refused(e) from None
    return api_response(True, made)


@router.patch("/schedules/{schedule_id}")
def switch_schedule(schedule_id: UUID, body: ScheduleSwitchIn, current_user: dict = Depends(rbac("report", "write"))):
    """Switch a schedule on or off. It is switched on only where the daily run would prepare it, and the refusal says why not."""
    schedule = _schedule_for(current_user, schedule_id)
    try:
        return api_response(True, schedules.set_active(db_provider.service_db(),
                                                       db_provider.privileged_for(db_provider.service_db()),
                                                       current_user["firm_id"], schedule, on=body.is_active))
    except schedules.ScheduleRefused as e:
        raise _schedule_refused(e) from None


@router.delete("/schedules/{schedule_id}")
def delete_schedule(schedule_id: UUID, current_user: dict = Depends(rbac("report", "write"))):
    """Delete a schedule that has prepared nothing. One that has prepared a report is kept with it; switch it off instead."""
    schedule = _schedule_for(current_user, schedule_id)
    try:
        return api_response(True, schedules.delete_schedule(db_provider.service_db(),
                                                            db_provider.privileged_for(db_provider.service_db()),
                                                            current_user["firm_id"], schedule))
    except schedules.ScheduleRefused as e:
        raise _schedule_refused(e) from None

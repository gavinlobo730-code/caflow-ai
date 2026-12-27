"""Weeks of time: a member sends their own in, an approver approves it or sends it back (POST-B-325).

`/mine` is the caller's own week and nobody else's: it takes no member id. `/team` and the decision ask `time_entry:approve`, and the service asks whether the
approver reaches every client the week has time for. A week is named by any day in it when read and by its Monday when written.
"""
from __future__ import annotations

from datetime import date
from typing import Literal, Optional

from fastapi import APIRouter, Depends
from pydantic import BaseModel, field_validator

from core.permissions import rbac
from core.query_day import query_day
from domain.practice import timesheet as rules
from models.common import api_response
from services import timesheet_service as service

router = APIRouter(prefix="/api/timesheets", tags=["timesheets"])


def _day(value: Optional[str]) -> Optional[date]:
    text = query_day(value, "week")
    return date.fromisoformat(text) if text else None


class WeekIn(BaseModel):
    week_start: date

    @field_validator("week_start")
    @classmethod
    def a_week_is_its_monday(cls, v: date) -> date:
        problem = rules.not_a_week(v)
        if problem:
            raise ValueError(problem)
        return v


class DecisionIn(WeekIn):
    user_id: str
    decision: Literal["approve", "return"]
    #: What is to be corrected, in the approver's words to the member. Needed to send a week back.
    note: Optional[str] = None
    #: The `submitted_at` of the week the approver was looking at.
    submitted_at: Optional[str] = None


@router.get("/mine")
def my_week(week: Optional[str] = None, current_user: dict = Depends(rbac("time_entry", "read"))):
    """The caller's own week: its seven days, its totals, and whether it can be sent."""
    return api_response(True, service.my_week(current_user, _day(week)))


@router.post("/mine/submit")
def submit_my_week(body: WeekIn, current_user: dict = Depends(rbac("time_entry", "write"))):
    """Send the caller's own week for approval. Its time is kept as it is from now on."""
    return api_response(True, service.submit(current_user, body.week_start))


@router.post("/mine/take-back")
def take_my_week_back(body: WeekIn, current_user: dict = Depends(rbac("time_entry", "write"))):
    """Take the caller's own waiting week back, so its time can be changed again."""
    return api_response(True, service.take_back(current_user, body.week_start))


@router.get("/team")
def team_week(week: Optional[str] = None, current_user: dict = Depends(rbac("time_entry", "approve"))):
    """Every member's week, those waiting for approval first, and which other weeks have one waiting."""
    return api_response(True, service.team_week(current_user, _day(week)))


@router.post("/team/decide")
def decide_a_week(body: DecisionIn, current_user: dict = Depends(rbac("time_entry", "approve"))):
    """Approve a member's week, or send it back with what is to be corrected."""
    return api_response(True, service.decide(current_user, body.user_id, body.week_start, body.decision, body.note, body.submitted_at))

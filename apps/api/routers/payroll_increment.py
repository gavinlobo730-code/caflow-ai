"""A team member's increment carried from their appraisal into the firm's own payroll (POST-A-589).

# CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT. Nothing here pays anybody or files anything: the next payroll run reads the salary this records.

TWO PERMISSIONS AND A PARTNER. The appraisal is the team's (`team` `write`), the salary is payroll's, and the firm's own payroll is a Partner's alone
(guardrail G4), so each door asks all three.
"""
from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel

from core import db_provider
from core.permissions import rbac
from models.common import api_response
from models.fy import FYLabel
from services import appraisal_increment_service, personal_data_access
from services.internal_client_service import assert_practice_payroll_is_the_partners, get_internal_client_id
from services.payroll_access_service import assert_payroll_enabled

_db = db_provider.service_db_or_503
router = APIRouter(prefix="/api/payroll/increments", tags=["payroll"])

_WHAT = "Carrying an increment into the payroll"


class CarryIn(BaseModel):
    financial_year: FYLabel


def _shown(answer: dict) -> dict:
    """What the screen is given: the heads a revision is written from and its row stay here."""
    return {k: v for k, v in answer.items() if k not in ("heads", "recorded_id")}


def _the_practice(current_user: dict) -> Any:
    """The firm's own practice, asked of the caller. A firm with none is told by the service, in words."""
    practice = get_internal_client_id(current_user["firm_id"])
    if practice:
        assert_practice_payroll_is_the_partners(practice, current_user)
    return practice


@router.get("/{member_id}")
def preview_increment(member_id: str, financial_year: Annotated[FYLabel, Query(...)], current_user: dict = Depends(rbac("payroll", "read")),
                      _team: dict = Depends(rbac("team", "write"))) -> dict:
    """What the increment would make of the member's salary, head by head, and what to know first; or why it cannot be carried yet."""
    practice = _the_practice(current_user)
    answer = appraisal_increment_service.plan(_db(_WHAT), current_user["firm_id"], member_id, financial_year)
    if answer["employee"]:
        # Who read whose payroll details is kept (POST-B-008): recorded before the answer leaves, or it is not sent.
        personal_data_access.record(current_user, kind="payroll", what="a team member's salary, before and after an increment",
                                    route="/api/payroll/increments/{member_id}", client_id=practice)
    return api_response(True, _shown(answer))


@router.post("/{member_id}")
def carry_increment(member_id: str, body: CarryIn, current_user: dict = Depends(rbac("payroll", "write")), _team: dict = Depends(rbac("team", "write"))) -> dict:
    """Record the salary the increment makes, from its date, and mark the appraisal. A run already released is not touched."""
    practice = _the_practice(current_user)
    db = _db(_WHAT)
    if practice:
        assert_payroll_enabled(db, current_user["firm_id"], practice)
    return api_response(True, appraisal_increment_service.carry(db, current_user["firm_id"], member_id, body.financial_year, current_user=current_user))

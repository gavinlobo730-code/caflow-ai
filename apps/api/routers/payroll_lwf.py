"""Whether a client is an establishment a State's Labour Welfare Fund Act reaches (POST-A-934).

# CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT. Nothing here transmits or posts anything: a payroll run takes the fund in when it is computed.
"""
from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, Depends
from pydantic import BaseModel

from core import db_provider
from core.authz import assert_client_access
from core.ist_clock import ist_today
from core.permissions import rbac
from domain.payroll import lwf
from models.common import api_response
from models.iso_date import OptionalIsoDate
from services import lwf_service
from services.audit_service import audited
from services.internal_client_service import assert_practice_payroll_is_the_partners
from services.payroll_access_service import assert_payroll_enabled

_db = db_provider.service_db_or_none
router = APIRouter(prefix="/api/payroll/labour-welfare-fund", tags=["payroll"])


class LwfRegistrationIn(BaseModel):
    client_id: str
    state: str
    reached: bool
    #: The first day the client was one, when it was not from the start.
    since: OptionalIsoDate = None
    number: Optional[str] = None


def _answer(recorded: dict[str, lwf.Registration], staff: dict[str, int]) -> dict:
    states = []
    for s in lwf.for_the_screen(ist_today()):
        r = recorded.get(s["state"])
        states.append({**s, "staff": staff.get(s["state"], 0), "recorded": None if r is None else {
            "reached": bool(r.reached), "since": r.since.isoformat() if r.since else None, "number": r.number}})
    return {"states": states}


@router.get("")
def read_lwf(client_id: str, current_user: dict = Depends(rbac("payroll", "read"))):
    """Each State held, in words, with how many of the client's staff are there and what was answered for it."""
    assert_client_access(current_user, client_id)
    db = _db()
    if not db:
        return api_response(True, _answer({}, {}))
    assert_practice_payroll_is_the_partners(client_id, current_user)
    firm_id = current_user["firm_id"]
    return api_response(True, _answer(lwf_service.registrations(db, firm_id, client_id), lwf_service.staff_by_state(db, firm_id, client_id)))


@router.put("")
@audited("payroll_settings", "update")
def record_lwf(body: LwfRegistrationIn, current_user: dict = Depends(rbac("payroll", "write"))):
    assert_client_access(current_user, body.client_id)
    db = _db()
    if not db:
        return api_response(True, _answer({}, {}))
    assert_practice_payroll_is_the_partners(body.client_id, current_user)
    firm_id = current_user["firm_id"]
    assert_payroll_enabled(db, firm_id, body.client_id)
    lwf_service.record(db, firm_id=firm_id, client_id=body.client_id, state=body.state, reached=body.reached, since=body.since, number=body.number,
                       user_id=current_user.get("id"))
    return api_response(True, _answer(lwf_service.registrations(db, firm_id, body.client_id), lwf_service.staff_by_state(db, firm_id, body.client_id)))

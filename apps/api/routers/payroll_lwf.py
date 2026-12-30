"""Whether a client is an establishment a State's Labour Welfare Fund Act reaches (POST-A-934), and the amounts a firm recorded for a State whose Act is not held
here (POST-B-159).

# CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT. Nothing here transmits or posts anything: a payroll run takes the fund in when it is computed.
"""
from __future__ import annotations

from datetime import date
from typing import Annotated, Literal, Mapping, Optional

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field

from core import db_provider
from core.authz import assert_client_access
from core.ist_clock import ist_today
from core.permissions import rbac
from domain.payroll import lwf, lwf_recorded
from models.common import api_response
from models.iso_date import IsoDate, OptionalIsoDate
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


def _answer(recorded: Mapping[str, lwf.Registration], staff: dict[str, int]) -> dict:
    states = []
    for s in lwf.for_the_screen(ist_today(), lwf.acts_for(recorded)):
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
    lwf_service.record(db, firm_id=firm_id, client_id=body.client_id, state=body.state, reached=body.reached,
                       since=date.fromisoformat(body.since) if body.since else None, number=body.number, user_id=current_user.get("id"))
    return api_response(True, _answer(lwf_service.registrations(db, firm_id, body.client_id), lwf_service.staff_by_state(db, firm_id, body.client_id)))


# ── a State the firm recorded itself ─────────────────────────────────────────

class LwfAmountsIn(BaseModel):
    """One State's fixed sums from a day, as one notification has them."""
    state: str
    effective_from: IsoDate
    employee_paise: int = Field(ge=0)
    employer_paise: int = Field(ge=0)
    count_months: list[int] = Field(min_length=1, max_length=12)
    pay_by_months: int = Field(ge=0, le=11)
    pay_by_day: int = Field(ge=1, le=31)
    establishment: str = Field(max_length=600)
    from_people: int = Field(default=1, ge=1, le=1000)
    leaves_out: list[Literal[lwf.LEFT_OUT_AS]] = Field(default_factory=list)
    notification_reference: str = Field(max_length=200)
    notification_date: IsoDate
    note: Optional[str] = Field(default=None, max_length=500)


def _firm_answer(rows: list[dict]) -> dict:
    return {"recorded": [lwf_recorded.said(r) for r in rows], "may_be_recorded": lwf_recorded.may_be_recorded(),
            "held_here": [act.name for act in lwf.ACTS.values()], "leaves_out": [{"value": k, "label": v} for k, v in lwf_recorded.LEFT_OUT_WORDS.items()]}


@router.get("/amounts")
def read_recorded_amounts(current_user: dict = Depends(rbac("payroll", "read"))):
    """What the firm recorded for other States, and which it may record."""
    db = _db()
    return api_response(True, _firm_answer(lwf_service.recorded_amounts(db, current_user["firm_id"]) if db else []))


@router.put("/amounts")
@audited("lwf_amounts", "update")
def record_amounts(body: LwfAmountsIn, current_user: dict = Depends(rbac("payroll", "write"))):
    """Record one State's amounts from a day. A change of amounts is a new set from its own day; the same day again replaces what was typed for it."""
    db, firm_id = _db(), current_user["firm_id"]
    if not db:
        return api_response(True, _firm_answer([]))
    row = body.model_dump(mode="json")
    row.update({"state": body.state.strip().upper(), "establishment": body.establishment.strip(), "notification_reference": body.notification_reference.strip(),
                "note": (body.note or "").strip() or None, "count_months": sorted(body.count_months)})
    lwf_service.record_amounts(db, firm_id=firm_id, row=row, user_id=current_user.get("id"))
    return api_response(True, _firm_answer(lwf_service.recorded_amounts(db, firm_id)))


@router.delete("/amounts")
@audited("lwf_amounts", "delete")
def remove_amounts(state: Annotated[str, Query(max_length=2)], effective_from: Annotated[IsoDate, Query()], current_user: dict = Depends(rbac("payroll", "write"))):
    """Take one set away. With none left the State is a named gap on every run again, which is what nobody standing behind a figure should look like."""
    db, firm_id = _db(), current_user["firm_id"]
    if not db:
        return api_response(True, _firm_answer([]))
    lwf_service.remove_amounts(db, firm_id=firm_id, state=state, effective_from=str(effective_from)[:10])
    return api_response(True, _firm_answer(lwf_service.recorded_amounts(db, firm_id)))

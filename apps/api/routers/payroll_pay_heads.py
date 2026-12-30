"""A client's own pay heads, and what each employee has of them (POST-A-086).

# CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT. Nothing here transmits or posts anything: a payroll run takes the heads in when it is computed.
"""
from __future__ import annotations

from typing import Annotated, Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from core import db_provider
from core.authz import assert_client_access
from core.permissions import rbac
from domain.payroll import pay_heads
from models.calendar_month import MonthLabel, OptionalMonthLabel
from models.common import api_response
from services import pay_head_formula_service, pay_head_service, personal_data_access
from services.audit_service import audited
from services.internal_client_service import assert_practice_payroll_is_the_partners
from services.payroll_access_service import assert_payroll_enabled, employee_of_client as _employee_of_client

_db = db_provider.service_db_or_none
router = APIRouter(prefix="/api/payroll/pay-heads", tags=["payroll"])


class PayHeadIn(BaseModel):
    client_id: str
    name: str = Field(max_length=200)
    side: Literal["earning", "deduction"]
    nature: str = Field(max_length=40)
    pf_wages: bool = False
    esi_wages: bool = False
    taxable: bool = True
    follows_attendance: bool = True
    carries_forward: bool = True
    #: Read on a change alone: a head switched off is offered to nobody new, and runs on for whoever has it.
    is_active: bool = True


class GivePayHeadIn(BaseModel):
    client_id: str
    employee_ids: list[str] = Field(min_length=1, max_length=500)
    #: None is "by the pay head's own formula".
    amount_paise: Optional[int] = None
    from_month: MonthLabel
    last_month: OptionalMonthLabel = None


class PayHeadFormulaIn(BaseModel):
    client_id: str
    formula: str = Field(max_length=400)
    from_month: MonthLabel


class EndPayHeadIn(BaseModel):
    client_id: str
    last_month: MonthLabel


def _writable(current_user: dict, client_id: str):
    """The database for a change to this client's payroll, or None in mock mode."""
    assert_client_access(current_user, client_id)
    db = _db()
    if db:
        assert_practice_payroll_is_the_partners(client_id, current_user)
        assert_payroll_enabled(db, current_user["firm_id"], client_id)
    return db


@router.get("")
def list_pay_heads(client_id: str, current_user: dict = Depends(rbac("payroll", "read"))):
    """The client's heads, how many people have each, and what the screen says of each kind."""
    assert_client_access(current_user, client_id)
    db = _db()
    if not db:
        return api_response(True, {"heads": [], **pay_heads.for_the_screen()})
    assert_practice_payroll_is_the_partners(client_id, current_user)
    return api_response(True, {"heads": pay_head_service.for_the_screen(db, current_user["firm_id"], client_id), **pay_heads.for_the_screen()})


@router.post("")
@audited("payroll_pay_heads", "create")
def add_pay_head(body: PayHeadIn, current_user: dict = Depends(rbac("payroll", "write"))):
    db = _writable(current_user, body.client_id)
    if not db:
        return api_response(True, {"saved": 1})
    return api_response(True, pay_head_service.add_head(db, firm_id=current_user["firm_id"], client_id=body.client_id, values=body.model_dump(),
                                                        user_id=current_user.get("id")))


@router.put("/{head_id}")
@audited("payroll_pay_heads", "update")
def change_pay_head(head_id: str, body: PayHeadIn, current_user: dict = Depends(rbac("payroll", "write"))):
    db = _writable(current_user, body.client_id)
    if not db:
        return api_response(True, {"saved": 1})
    return api_response(True, pay_head_service.change_head(db, firm_id=current_user["firm_id"], client_id=body.client_id, head_id=head_id, values=body.model_dump(),
                                                           user_id=current_user.get("id")))


@router.delete("/{head_id}")
@audited("payroll_pay_heads", "delete")
def remove_pay_head(head_id: str, client_id: Annotated[str, Query()], current_user: dict = Depends(rbac("payroll", "write"))):
    db = _writable(current_user, client_id)
    if not db:
        return api_response(True, {"removed": 0})
    pay_head_service.remove_head(db, firm_id=current_user["firm_id"], client_id=client_id, head_id=head_id)
    return api_response(True, {"removed": 1})


@router.post("/{head_id}/formula")
@audited("payroll_pay_head_formulas", "create")
def keep_a_formula(head_id: str, body: PayHeadFormulaIn, current_user: dict = Depends(rbac("payroll", "write"))):
    """The formula that works the head out from a salary month, for everybody who has it with no amount of their own (POST-B-153)."""
    db = _writable(current_user, body.client_id)
    if not db:
        return api_response(True, {"saved": 1})
    return api_response(True, pay_head_formula_service.keep_a_head_formula(db, firm_id=current_user["firm_id"], client_id=body.client_id, head_id=head_id, formula=body.formula,
                                                            from_month=body.from_month, user_id=current_user.get("id")))


@router.delete("/formulas/{formula_id}")
@audited("payroll_pay_head_formulas", "delete")
def take_a_formula_away(formula_id: str, client_id: Annotated[str, Query()], current_user: dict = Depends(rbac("payroll", "write"))):
    db = _writable(current_user, client_id)
    if not db:
        return api_response(True, {"removed": 0})
    pay_head_formula_service.take_a_head_formula_away(db, firm_id=current_user["firm_id"], client_id=client_id, formula_id=formula_id)
    return api_response(True, {"removed": 1})


# ── what a person has ────────────────────────────────────────────────────────

@router.get("/employee/{employee_id}")
def list_an_employees_pay_heads(employee_id: str, client_id: str, current_user: dict = Depends(rbac("payroll", "read"))):
    """One employee's amounts, the earliest first, with the client's heads to choose from."""
    assert_client_access(current_user, client_id)
    db = _db()
    if not db:
        return api_response(True, {"amounts": [], "heads": []})
    assert_practice_payroll_is_the_partners(client_id, current_user)
    _employee_of_client(db, current_user, employee_id, client_id)
    firm_id = current_user["firm_id"]
    answer = {"amounts": pay_head_service.amounts(db, firm_id, client_id, employee_id), "heads": pay_head_service.heads_with_their_formulas(db, firm_id, client_id)}
    # Who read whose payroll details is kept (POST-B-008): recorded before the answer leaves, or it is not sent.
    personal_data_access.record(current_user, kind="payroll", what="an employee's own allowances and deductions",
                                route="/api/payroll/pay-heads/employee/{employee_id}", client_id=client_id)
    return api_response(True, answer)


@router.post("/{head_id}/give")
@audited("payroll_employee_pay_heads", "create")
def give_pay_head(head_id: str, body: GivePayHeadIn, current_user: dict = Depends(rbac("payroll", "write"))):
    """Give a head to one employee or to several at one amount."""
    db = _writable(current_user, body.client_id)
    if not db:
        return api_response(True, {"given": len(body.employee_ids)})
    ids = list(dict.fromkeys(body.employee_ids))
    known = pay_head_service.employees_of_client(db, current_user["firm_id"], body.client_id, ids)
    if len(known) != len(ids):
        raise HTTPException(status_code=404, detail="Employee not found")
    return api_response(True, pay_head_service.give(
        db, firm_id=current_user["firm_id"], client_id=body.client_id, head_id=head_id, employee_ids=ids, amount_paise=body.amount_paise,
        from_month=body.from_month, last_month=body.last_month, user_id=current_user.get("id")))


@router.post("/amounts/{amount_id}/end")
@audited("payroll_employee_pay_heads", "update")
def end_an_amount(amount_id: str, body: EndPayHeadIn, current_user: dict = Depends(rbac("payroll", "write"))):
    db = _writable(current_user, body.client_id)
    if not db:
        return api_response(True, {"saved": 1})
    return api_response(True, pay_head_service.end(db, firm_id=current_user["firm_id"], client_id=body.client_id, amount_id=amount_id, last_month=body.last_month,
                                                   user_id=current_user.get("id")))


@router.delete("/amounts/{amount_id}")
@audited("payroll_employee_pay_heads", "delete")
def take_an_amount_away(amount_id: str, client_id: Annotated[str, Query()], current_user: dict = Depends(rbac("payroll", "write"))):
    db = _writable(current_user, client_id)
    if not db:
        return api_response(True, {"removed": 0})
    pay_head_service.take_away(db, firm_id=current_user["firm_id"], client_id=client_id, amount_id=amount_id)
    return api_response(True, {"removed": 1})

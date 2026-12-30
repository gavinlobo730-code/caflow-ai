"""Gratuity owed at a year end: payroll's figure, an actuary's, or none and why, and the entry it asks for (POST-B-163, migration 979).

The figure is worked here because the functions that decide a person's wages are payroll's (`routers/payroll`); what is kept, and the refusal to finalise a year that is
silent, are `services/gratuity_provision_service`. The working names people and what they earn, so it is behind the payroll permission; where the year stands is not.

# CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT. The entry is a draft year-end adjustment: a person submits, approves and posts it.
"""
from __future__ import annotations

from datetime import date
from typing import Annotated, Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from core.authz import assert_client_access
from core.db_provider import request_db as _db
from core.exceptions import refusal_sentence
from core.permissions import rbac, can_user
from domain.payroll import gratuity
from domain.payroll import gratuity_provision as G
from models.common import api_response
from routers import payroll
from routers.year_end import _assert_engagement_scope, _check_engagement_locked
from services import gratuity_provision_service, personal_data_access
from services.internal_client_service import assert_practice_payroll_is_the_partners

router = APIRouter(prefix="/year-end", tags=["year-end-gratuity"])


class ProvisionIn(BaseModel):
    basis: Literal["actuary", "formula", "not_provided"]
    obligation_paise: Optional[int] = Field(default=None, ge=0)
    fund_paise: int = Field(default=0, ge=0)
    valued_by: Optional[str] = Field(default=None, max_length=200)
    valued_on: Optional[date] = None
    reason: Optional[str] = Field(default=None, max_length=500)


def earned_by_the_staff(db, current_user: dict, client_id: str, financial_year: str) -> G.Working:
    """What everybody on the payroll on the last day of the year has earned in gratuity so far, by the function a leaver's settlement uses."""
    firm_id, year_end = current_user["firm_id"], gratuity_provision_service.year_end_of(financial_year)
    month = year_end.isoformat()[:7]
    employees, left = gratuity_provision_service.employees_and_leavers(db, firm_id, client_id)
    there, unsure = G.on_the_roll(employees, left, year_end)
    said = G.unplaced_sentence(unsure, year_end)
    out = G.Working(gaps=[said] if said else [])
    revisions = payroll._salary_in_force(db, firm_id, client_id, month)
    client_pf = payroll._client_pf(db, firm_id, client_id)
    for emp in payroll._with_the_months_own_items(db, firm_id, client_id, month, there):
        emp = payroll._pay_in_force(emp, revisions)
        joined = emp.get("joining_date")
        name = str(emp.get("name") or "An employee")
        if not joined:
            out.gaps.append(f"{name}: no joining date is recorded, so their service cannot be counted and nothing is included for them.")
            continue
        facts = dict(**payroll._gratuity_wages(emp, year_end, client_pf), joining=date.fromisoformat(str(joined)[:10]), leaving=year_end,
                     covered_by_the_act=bool(emp.get("gratuity_act_covered", True)), **payroll._fixed_term_for_gratuity(emp, year_end))
        # Death or disablement waives the five years, so it is the formula on the service rendered, whatever its length: AS 15 paragraph 70.
        earned, now = gratuity.compute(**facts, on_death_or_disablement=True), gratuity.compute(**facts)
        if earned.wages_paise <= 0:
            out.gaps.append(f"{name}: no pay is recorded for March, so nothing is included for them.")
        out.people.append(G.Person(str(emp["id"]), name, earned.completed_years, earned.wages_paise, earned.payable_paise, now.payable_paise))
    return out


@router.get("/gratuity-provision/open")
def gratuity_still_to_answer(client_id: Annotated[str, Query()], current_user: dict = Depends(rbac("year_end", "read"))):
    """For the client's own pages: whether the year that ended last still asks for its gratuity."""
    assert_client_access(current_user, client_id)
    year, db = gratuity_provision_service.last_ended_year(), _db()
    if not db:
        return api_response(True, {"financial_year": year, "state": G.NOBODY, "said": ""})
    silent = gratuity_provision_service.clients_that_are_silent(db, current_user["firm_id"], year, only=[client_id])
    if not silent:
        return api_response(True, {"financial_year": year, "state": G.SETTLED, "said": ""})
    return api_response(True, {"financial_year": year, "state": silent[0][1].state, "said": silent[0][1].said})


@router.get("/{engagement_id}/gratuity-provision")
def gratuity_of_the_year(engagement_id: str, current_user: dict = Depends(rbac("year_end", "read"))):
    engagement, db = _assert_engagement_scope(current_user, engagement_id), _db()
    notes = {"formula": G.NOT_A_VALUATION, "tax": G.TAX_NOTE, "short_term": G.SHORT_TERM_NOTE}
    if not db:
        return api_response(True, {"state": G.NOBODY, "said": "", "people": 0, "answer": None, "notes": notes, "ledger_paise": None, "ledger_name": None})
    year = str(engagement["financial_year"])
    placed, answer = gratuity_provision_service.where_it_stands(db, engagement["firm_id"], engagement["client_id"], year)
    held, name, unread = None, None, None
    try:
        held, name = gratuity_provision_service.in_the_ledger(db, engagement["firm_id"], engagement["client_id"], year)
    except HTTPException as cannot:
        unread = refusal_sentence(cannot)
    client = (db.table("clients").select("entity_type").eq("id", engagement["client_id"]).eq("firm_id", engagement["firm_id"]).limit(1).execute().data or [{}])[0]
    if "limited" in str(client.get("entity_type") or "").lower():
        notes["company"] = G.COMPANY_RULE
    return api_response(True, {"state": placed.state, "said": placed.said, "people": placed.people, "answer": answer, "notes": notes, "ledger_paise": held,
                               "ledger_name": name, "ledger_gap": unread})


@router.get("/{engagement_id}/gratuity-provision/working")
def gratuity_working(engagement_id: str, current_user: dict = Depends(rbac("payroll", "read"))):
    """Person by person. The figure the "formula" basis records."""
    engagement, db = _assert_engagement_scope(current_user, engagement_id), _db()
    if not db:
        return api_response(True, {"rows": [], "earned_paise": 0, "payable_now_paise": 0, "gaps": [], "changed": None})
    client_id = engagement["client_id"]
    assert_practice_payroll_is_the_partners(client_id, current_user)
    working = earned_by_the_staff(db, current_user, client_id, str(engagement["financial_year"]))
    _placed, answer = gratuity_provision_service.where_it_stands(db, engagement["firm_id"], client_id, str(engagement["financial_year"]))
    changed = G.moved_since(int(answer["obligation_paise"]), working.earned_paise) if answer and answer["basis"] == G.FORMULA else None
    personal_data_access.record(current_user, kind="payroll", what="the gratuity each employee has earned by a year end",
                                route="/year-end/{engagement_id}/gratuity-provision/working", client_id=client_id)
    return api_response(True, {"rows": [vars(p) for p in working.people], "earned_paise": working.earned_paise, "payable_now_paise": working.payable_now_paise,
                               "gaps": working.gaps, "changed": changed})


@router.put("/{engagement_id}/gratuity-provision")
def record_gratuity(engagement_id: str, body: ProvisionIn, current_user: dict = Depends(rbac("year_end", "write"))):
    engagement, db = _assert_engagement_scope(current_user, engagement_id), _db()
    _check_engagement_locked(engagement)
    if not db:
        return api_response(True, {"saved": 1})
    working = None
    if body.basis == G.FORMULA:
        if not can_user(current_user, "payroll", "read"):
            raise HTTPException(status_code=403, detail="Payroll's figure is worked from what each person earns, and your access does not include payroll. Type an actuary's figure, or ask somebody who has payroll.")
        assert_practice_payroll_is_the_partners(engagement["client_id"], current_user)
        working = earned_by_the_staff(db, current_user, engagement["client_id"], str(engagement["financial_year"]))
    return api_response(True, gratuity_provision_service.record_provision(db, engagement, body.model_dump(), current_user, working=working))


@router.delete("/{engagement_id}/gratuity-provision")
def withdraw_gratuity(engagement_id: str, current_user: dict = Depends(rbac("year_end", "write"))):
    engagement, db = _assert_engagement_scope(current_user, engagement_id), _db()
    _check_engagement_locked(engagement)
    if not db:
        return api_response(True, {"withdrawn": 1})
    return api_response(True, gratuity_provision_service.withdraw_provision(db, engagement, current_user))

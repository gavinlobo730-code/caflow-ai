"""A client's saved Section 80 deductions plan, under rbac() (POST-B-014). `services/tax_planning_service.py` says what was wrong.

WHO
    Reading a plan is `income_tax:read` and saving one is `income_tax:write` (Executive and above, migration 261's tier). Both ask
    whether the caller reaches the client; a client they do not reach reads as one that does not exist, and the practice's own
    record is a Partner's alone (guardrail G1).
"""
from __future__ import annotations

from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from core import db_provider
from core.authz import assert_client_access
from core.permissions import rbac
from models.common import api_response
from models.fy import FYLabel
from models.said import fact
from services import tax_planning_service as plans
from services.internal_client_service import assert_partner_for_internal_id

router = APIRouter(prefix="/api/income-tax/tax-planning", tags=["income-tax"])

CLIENT_NOT_FOUND = "Client not found"

Paise = Annotated[int, Field(ge=0)]


class PlanIn(BaseModel):
    client_id: UUID
    financial_year: FYLabel
    gross_income_paise: Paise = 0
    ppf_paise: Paise = 0
    elss_paise: Paise = 0
    lic_paise: Paise = 0
    nsc_paise: Paise = 0
    home_loan_principal_paise: Paise = 0
    tuition_fees_paise: Paise = 0
    other_80c_paise: Paise = 0
    hra_paise: Paise = 0
    nps_80ccd_paise: Paise = 0
    health_insurance_80d_paise: Paise = 0
    home_loan_interest_24b_paise: Paise = 0
    other_deductions_paise: Paise = 0
    regime: Literal["old", "new"] = fact("new")
    tax_paise: Paise = 0


def _reader():
    return db_provider.service_db()


def _of_the_firm(current_user: dict, client_id: str) -> None:
    """The practice's own record is a Partner's (G1), and the client is one of the caller's firm. The caller's client scope is
    asked by each route itself, before this."""
    assert_partner_for_internal_id(client_id, current_user)
    rows = (_reader().table("clients").select("id").eq("firm_id", current_user["firm_id"]).eq("id", client_id).limit(1)
            .execute())
    if not (getattr(rows, "data", None) or []):
        raise HTTPException(status_code=404, detail=CLIENT_NOT_FOUND)


@router.get("")
def get_plan(client_id: Annotated[UUID, Query()], financial_year: Annotated[FYLabel, Query()],
             current_user: dict = Depends(rbac("income_tax", "read"))):
    assert_client_access(current_user, str(client_id), detail=CLIENT_NOT_FOUND)
    _of_the_firm(current_user, str(client_id))
    return api_response(True, {"plan": plans.get_plan(_reader(), current_user["firm_id"], str(client_id), financial_year)})


@router.put("")
def save_plan(body: PlanIn, current_user: dict = Depends(rbac("income_tax", "write"))):
    """Save the client's plan for the year: change the one already saved, or save a new one."""
    assert_client_access(current_user, str(body.client_id), detail=CLIENT_NOT_FOUND)
    _of_the_firm(current_user, str(body.client_id))
    saved = plans.save_plan(_reader(), db_provider.privileged_for(db_provider.service_db()), current_user["firm_id"],
                            client_id=str(body.client_id), financial_year=body.financial_year,
                            fields=body.model_dump(exclude={"client_id", "financial_year"}))
    return api_response(True, {"plan": saved})

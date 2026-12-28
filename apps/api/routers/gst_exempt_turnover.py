"""What comes out of the exempt turnover of a tax period before CGST Rules 42 and 43 use it (POST-B-111). See `services/gst_exempt_turnover_service`."""
from __future__ import annotations

from typing import Annotated, Optional

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field

from core import db_provider
from core.authz import assert_client_access
from core.permissions import rbac
from models.common import api_response
from models.gst_period import PeriodMMYYYY
from services import gst_exempt_turnover_service as service
from services.audit_service import log_event

router = APIRouter(prefix="/api/gst-workspace", tags=["gst_workspace"])

_db = db_provider.request_db
Amount = Optional[Annotated[int, Field(ge=0, le=10**15)]]


class ExemptTurnoverIn(BaseModel):
    """Each amount is one already inside the period's exempt supplies. Left out or nil is nothing recorded."""
    client_id: str
    period: PeriodMMYYYY
    duty_or_tax: Amount = None
    interest_or_discount: Amount = None
    ocean_freight: Amount = None
    duty_credit_scrips: Amount = None

    def amounts(self) -> dict[str, int]:
        return {k: v for k, v in self.model_dump(exclude={"client_id", "period"}).items() if v}


@router.get("/itc/exempt-turnover")
def exempt_turnover(client_id: Annotated[str, Query(...)], period: Annotated[PeriodMMYYYY, Query(...)], current_user: dict = Depends(rbac("gst", "read"))):
    """The kinds that can be recorded for the period, with what is recorded of each."""
    assert_client_access(current_user, client_id)
    return api_response(True, service.of_period(_db(), current_user["firm_id"], client_id, period))


@router.put("/itc/exempt-turnover")
def save_exempt_turnover(body: ExemptTurnoverIn, current_user: dict = Depends(rbac("gst", "compute"))):
    """Record them. They change the Rule 42 and Rule 43 workings of the period and nothing else: no journal is written and no return is filed."""
    assert_client_access(current_user, body.client_id)
    firm_id = current_user["firm_id"]
    out = service.save(_db(), firm_id, body.client_id, body.period, body.amounts(), by=current_user.get("id"))
    log_event(firm_id, "client", body.client_id, "exempt_turnover_exclusions_saved", actor_id=current_user.get("auth_user_id"), actor_email=current_user.get("email"),
              new_data={"period": body.period, **body.amounts()})
    return api_response(True, out)

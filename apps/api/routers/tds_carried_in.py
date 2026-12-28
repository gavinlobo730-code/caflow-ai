"""What a client's suppliers were credited earlier in the year than its books came here (POST-B-139).

  * GET    /api/tds-workspace/earlier-in-the-year        the rows of a financial year, and the sections a row may name
  * PUT    /api/tds-workspace/earlier-in-the-year        record or replace one supplier's figure for a section
  * DELETE /api/tds-workspace/earlier-in-the-year/{id}   take one back

A thin surface: the rule is `services/vendor_tds_carried_in_service`. Nothing here is on a statement or reaches a portal.
"""
from typing import Annotated, Optional

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field

from core import db_provider
from core.authz import assert_client_access
from core.permissions import rbac
from models.common import api_response
from models.fy import FYLabel
from models.iso_date import IsoDate
from services import vendor_tds_carried_in_service as svc
from services.audit_service import log_event

router = APIRouter(prefix="/api/tds-workspace/earlier-in-the-year", tags=["tds_workspace"])


def _db():
    return db_provider.request_db_or_503("This needs the database, and none is configured here.")


class EarlierIn(BaseModel):
    client_id: str
    vendor_id: str = Field(..., min_length=1)
    financial_year: FYLabel
    section: str = Field(..., min_length=3, max_length=12)
    #: The taxable value credited or paid, excluding GST, as on a bill.
    credited_paise: int = Field(..., gt=0, le=10**17)
    tds_paise: int = Field(default=0, ge=0, le=10**17)
    up_to: IsoDate
    note: Optional[str] = Field(default=None, max_length=500)


@router.get("")
def list_earlier(client_id: Annotated[str, Query()], financial_year: Annotated[FYLabel, Query()],
                 current_user: dict = Depends(rbac("tds", "read"))):
    assert_client_access(current_user, client_id)
    return api_response(True, {"rows": svc.rows(_db(), current_user["firm_id"], client_id, financial_year),
                               "sections": svc.sections_that_add_up(financial_year),
                               "old_books": svc.suppliers_of_the_old_books(_db(), current_user["firm_id"], client_id, financial_year)})


@router.put("")
def save_earlier(body: EarlierIn, current_user: dict = Depends(rbac("tds", "compute"))):
    assert_client_access(current_user, body.client_id)
    kept = svc.save(_db(), current_user["firm_id"], body.client_id, vendor_id=body.vendor_id, financial_year=body.financial_year,
                    section=body.section, credited_paise=body.credited_paise, tds_paise=body.tds_paise, up_to=str(body.up_to), note=body.note,
                    actor_id=current_user.get("id"))
    log_event(current_user["firm_id"], "vendor_tds_carried_in", str(kept.get("id") or ""), "save", actor_id=current_user.get("auth_user_id"),
              actor_email=current_user.get("email"),
              new_data={"vendor_id": body.vendor_id, "financial_year": body.financial_year, "section": body.section,
                        "credited_paise": body.credited_paise, "tds_paise": body.tds_paise, "up_to": str(body.up_to)})
    return api_response(True, kept)


@router.delete("/{row_id}")
def remove_earlier(row_id: str, client_id: Annotated[str, Query()], current_user: dict = Depends(rbac("tds", "write"))):
    assert_client_access(current_user, client_id)
    gone = svc.remove(_db(), current_user["firm_id"], client_id, row_id)
    log_event(current_user["firm_id"], "vendor_tds_carried_in", row_id, "delete", actor_id=current_user.get("auth_user_id"),
              actor_email=current_user.get("email"), old_data={k: gone.get(k) for k in ("vendor_id", "financial_year", "section", "credited_paise", "tds_paise")})
    return api_response(True, {"removed": row_id})

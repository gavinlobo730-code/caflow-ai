"""What the portal's two running statements showed as a return's period opened, as a CA records it (POST-C-031).

`domain/gst/portal_statements` is the rule and `services/gst_portal_statement_service` the reads and the write. The figures are served with the
GSTR-3B itself; these two doors only record one and take it back. Kept per registration, for the window the registration files in.

# CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT. A recorded balance is checked against a return; it changes no figure on it and files nothing.
"""
from __future__ import annotations

from typing import Annotated, Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from core import db_provider
from core.authz import assert_client_access
from core.permissions import rbac
from domain.gst import portal_statements as rule
from domain.gst import return_period
from models.common import api_response
from models.gst_period import PeriodMMYYYY
from services import client_gst_registration_service as regs
from services import gst_portal_statement_service as service
from services.audit_service import log_event

router = APIRouter(prefix="/api/gst-workspace/portal-statements", tags=["gst"])

Statement = Literal["credit_reclaim", "reverse_charge"]
#: Rs 1,00,000 crore either way: a slip of a key, never a balance.
_MOST = 10**14


def _window(client_id: str, period: str, gstin: Optional[str], firm_id: str):
    db = db_provider.service_db_or_503("The portal's statement balances are kept in the database and are unavailable without it.")
    registration = regs.resolve(db, firm_id, client_id, gstin)
    try:
        return db, registration, return_period.resolve(period, registration.filing_frequency)
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e)) from e


class StatementOpeningIn(BaseModel):
    client_id: str
    #: Any month of the return window, MMYYYY.
    period: PeriodMMYYYY
    gstin: Optional[str] = None
    statement: Statement
    # Signed: either statement can stand below nil, and that is the case that stops a filing.
    igst_paise: int = Field(ge=-_MOST, le=_MOST, strict=True)
    cgst_paise: int = Field(ge=-_MOST, le=_MOST, strict=True)
    sgst_paise: int = Field(ge=-_MOST, le=_MOST, strict=True)
    cess_paise: int = Field(ge=-_MOST, le=_MOST, strict=True)
    note: Optional[str] = Field(default=None, max_length=500)


@router.put("/opening")
def record_opening(body: StatementOpeningIn, current_user: dict = Depends(rbac("gst", "compute"))):
    """Record what one statement showed as the window opened, replacing any earlier figure for it."""
    assert_client_access(current_user, body.client_id)
    firm_id = current_user["firm_id"]
    db, registration, window = _window(body.client_id, body.period, body.gstin, firm_id)
    figures = {h: getattr(body, f"{h}_paise") for h in rule.HEADS}
    note = (body.note or "").strip() or None
    written = service.record(db, firm_id=firm_id, client_id=body.client_id, gstin=registration.gstin, statement=body.statement,
                             window_start=window.start, figures=figures, note=note, recorded_by=current_user.get("id"))
    log_event(firm_id, "gst_portal_statement_opening", written.get("id") or "", "create" if written["created"] else "update",
              actor_id=current_user.get("auth_user_id"),
              new_data={"client_id": body.client_id, "gstin": registration.gstin, "statement": body.statement, "window_start": window.start,
                        "note": note, **{f"{h}_paise": v for h, v in figures.items()}})
    return api_response(True, {"gstin": registration.gstin, "statement": body.statement, "window": window.as_dict()})


@router.delete("/opening")
def forget_opening(client_id: str = Query(...), *, period: Annotated[PeriodMMYYYY, Query()], statement: Annotated[Statement, Query()],
                   gstin: Optional[str] = Query(None), current_user: dict = Depends(rbac("gst", "compute"))):
    """Take a recorded figure back. It does not mean the statement was nil: record a nil for that."""
    assert_client_access(current_user, client_id)
    firm_id = current_user["firm_id"]
    db, registration, window = _window(client_id, period, gstin, firm_id)
    removed = service.forget(db, firm_id=firm_id, client_id=client_id, gstin=registration.gstin, statement=statement, window_start=window.start)
    if removed:
        log_event(firm_id, "gst_portal_statement_opening", "", "delete", actor_id=current_user.get("auth_user_id"),
                  old_data={"client_id": client_id, "gstin": registration.gstin, "statement": statement, "window_start": window.start})
    return api_response(True, {"removed": removed, "statement": statement, "window": window.as_dict()})

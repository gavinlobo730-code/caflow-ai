"""Input tax credit that rests on a supplier, and giving it back (POST-B-100, POST-B-101, POST-B-105; migration 873).

  * GET  /api/gst-workspace/itc/reversal-entry         the reversal's journal as it would be posted
  * POST /api/gst-workspace/itc/reversal-entry         post it and register it
  * POST /api/gst-workspace/itc/rule37a/supplier-filing what the CA found of a supplier's GSTR-3B, month by month
  * GET  /api/gst-workspace/suppliers/reliability      the credit suppliers put at risk, across the caller's clients

A thin surface: the rules are `domain/gst/itc_reversal_entry` and `domain/gst/rule_37a`, the work is the services'.

# CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT. Posting is the CA's click on an entry they have read. Nothing here reaches any portal.
"""
from datetime import date
from typing import Annotated, Literal, Optional

from fastapi import APIRouter, Depends, Header, Query
from pydantic import BaseModel, Field

from core import db_provider
from core.authz import assert_client_access, effective_client_ids
from core.permissions import rbac
from models.common import api_response
from models.fy import FYLabel, OptionalFYLabel
from models.gst_period import PeriodMMYYYY
from models.iso_date import IsoDate
from services import idempotency, itc_reversal_entry_service, journal_approval_rule, supplier_reliability_service, supplier_return_check_service
from services.audit_service import audited, log_event

router = APIRouter(prefix="/api/gst-workspace", tags=["gst_workspace"])

Ground = Literal["rule_37", "rule_37a", "rule_42", "rule_43"]


def _db():
    return db_provider.request_db_or_503("This needs the database, and none is configured here.")


class ReversalEntryIn(BaseModel):
    client_id: str
    ground: Ground
    period: PeriodMMYYYY = Field(..., description="MMYYYY of the GSTR-3B that declares it")
    entry_date: IsoDate
    debit_account_id: str = Field(..., min_length=1)
    igst_paise: int = Field(default=0, ge=0)
    cgst_paise: int = Field(default=0, ge=0)
    sgst_paise: int = Field(default=0, ge=0)
    cess_paise: int = Field(default=0, ge=0)
    narration: Optional[str] = Field(default=None, max_length=500)
    purchase_bill_id: Optional[str] = None
    supplier_gstin: Optional[str] = Field(default=None, max_length=15)
    financial_year: OptionalFYLabel = None
    in_addition: bool = False


class SupplierFilingIn(BaseModel):
    client_id: str
    supplier_gstin: str = Field(..., min_length=15, max_length=15)
    periods: list[PeriodMMYYYY] = Field(..., min_length=1, max_length=12)
    #: True: found filed. False: looked and found not filed. None: clear what was recorded.
    filed: Optional[bool]


@router.get("/itc/reversal-entry")
def preview_itc_reversal_entry(
    client_id: str = Query(...),
    *,
    ground: Annotated[Ground, Query()],
    period: Annotated[PeriodMMYYYY, Query(description="MMYYYY of the GSTR-3B that declares it")],
    igst_paise: Annotated[int, Query(ge=0)] = 0,
    cgst_paise: Annotated[int, Query(ge=0)] = 0,
    sgst_paise: Annotated[int, Query(ge=0)] = 0,
    cess_paise: Annotated[int, Query(ge=0)] = 0,
    purchase_bill_id: Optional[str] = None,
    supplier_gstin: Optional[str] = None,
    financial_year: OptionalFYLabel = None,
    current_user: dict = Depends(rbac("gst", "read")),
):
    """The journal a reversal would post, with the figure, the ground and the period filled in. The figure of a Rule 37 or 37A reversal is
    worked out here; Rule 42's and Rule 43's is the working's own, as the screen shows it. Writes nothing."""
    assert_client_access(current_user, client_id)
    return api_response(True, itc_reversal_entry_service.prepare_reversal(
        _db(), current_user["firm_id"], client_id, ground=ground, period=period,
        amounts={"igst_paise": igst_paise, "cgst_paise": cgst_paise, "sgst_paise": sgst_paise, "cess_paise": cess_paise},
        purchase_bill_id=purchase_bill_id, supplier_gstin=supplier_gstin, financial_year=financial_year))


@router.post("/itc/reversal-entry")
@audited("itc_reversal", "create", id_in=("register.id",))
def post_itc_reversal_entry(
    body: ReversalEntryIn,
    current_user: dict = Depends(rbac("accounting", "write")),
    _gst: dict = Depends(rbac("gst", "compute")),
    idempotency_key: Annotated[Optional[str], Header(alias=idempotency.HEADER)] = None,
):
    """Post the reversal the CA has checked, and put it in the register the return reads. It asks both permissions the two separate steps
    asked: writing the books and working the return.

    # CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT.
    """
    assert_client_access(current_user, body.client_id)
    journal_approval_rule.assert_may_post(current_user)

    def _post():
        db = _db()
        made = itc_reversal_entry_service.post_reversal(
            db, db_provider.service_db_or_none() or db, current_user, client_id=body.client_id, ground=body.ground, period=body.period,
            entry_date=date.fromisoformat(str(body.entry_date)[:10]), debit_account_id=body.debit_account_id, amounts=body.model_dump(),
            narration=body.narration, purchase_bill_id=body.purchase_bill_id, supplier_gstin=body.supplier_gstin,
            financial_year=body.financial_year, in_addition=body.in_addition)
        log_event(current_user["firm_id"], "journal_entry", made["journal"]["id"], "create", actor_id=current_user.get("auth_user_id"),
                  actor_email=current_user.get("email"), new_data=made["journal"])
        return api_response(True, made)

    return idempotency.run_once(idempotency.store(), key=idempotency_key, current_user=current_user, operation="itc_reversal_entry.post",
                                body=body.model_dump(), make=_post)


@router.post("/itc/rule37a/supplier-filing")
@audited("supplier_return_check", "record")
def record_supplier_filing(body: SupplierFilingIn, current_user: dict = Depends(rbac("gst", "compute"))):
    """Record what the CA found on the portal of a supplier's GSTR-3B, for the months named (CGST Rule 37A). A record and nothing more."""
    assert_client_access(current_user, body.client_id)
    return api_response(True, supplier_return_check_service.record_check(
        _db(), current_user["firm_id"], body.client_id, supplier_gstin=body.supplier_gstin, periods=list(body.periods), filed=body.filed,
        actor_id=current_user.get("id")))


@router.get("/suppliers/reliability")
def supplier_reliability(
    *,
    financial_year: Annotated[FYLabel, Query(description="The year the bills are of, e.g. 2026-27")],
    current_user: dict = Depends(rbac("gst", "read")),
):
    """One row for each supplier who puts credit at risk, with the clients affected: the caller's own clients and no others."""
    return api_response(True, supplier_reliability_service.supplier_view(
        _db(), current_user["firm_id"], scope=effective_client_ids(current_user), financial_year=financial_year))

"""The refund of unused input tax credit, worked for a client from its books and its saved returns (POST-C-039; CGST s.54(3), Rule 89(4) and (5)).

`domain/gst/refund_rule_89` is the rule and `services/gst_refund_service` the reads. Both doors only read: one answers the screen, one makes the file.

# CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT. FORM GST RFD-01 is filed on the portal by the CA. Nothing here is stored, posted or filed.
"""
from __future__ import annotations

from typing import Annotated, Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Response

from core import db_provider
from core.authz import assert_client_access
from core.permissions import rbac
from domain.gst.refund_rule_89 import RefundRefused
from domain.reporting import refund_document
from domain.reporting.export_document import ExportRefused
from models.common import api_response
from models.gst_period import PeriodMMYYYY
from services import client_gst_registration_service as regs
from services import gst_refund_service, report_export_service

router = APIRouter(prefix="/api/gst-workspace/refund", tags=["gst"])

#: Rs 1,00,000 crore: a slip of a key, never a figure of a claim.
_MOST = 10**14
Paise = Annotated[Optional[int], Query(ge=0, le=_MOST)]


class Ask:
    """What a CA asks for. Every figure is optional: one left out is what the books suggest, or nothing to take off."""

    def __init__(self, client_id: Annotated[str, Query()], claim: Annotated[Literal["exports", "sez", "inverted"], Query()],
                 from_month: Annotated[PeriodMMYYYY, Query(description="MMYYYY")], to_month: Annotated[PeriodMMYYYY, Query(description="MMYYYY")],
                 gstin: Annotated[Optional[str], Query(description="Which registration; omit for the main one")] = None,
                 take_off_goods_paise: Paise = None, not_claimed_goods_paise: Paise = None, capital_igst_paise: Paise = None, capital_cgst_paise: Paise = None,
                 capital_sgst_paise: Paise = None, capital_cess_paise: Paise = None,
                 services_igst_paise: Paise = None, services_cgst_paise: Paise = None, services_sgst_paise: Paise = None, services_cess_paise: Paise = None,
                 share_igst_paise: Paise = None, share_cgst_paise: Paise = None, share_sgst_paise: Paise = None,
                 rate_bps: Annotated[Optional[list[int]], Query(description="The rates of sale that are lower than the inputs', in hundredths of a per cent")] = None):
        self.client_id, self.claim, self.from_month, self.to_month, self.gstin = client_id, claim, from_month, to_month, gstin
        self.take_off, self.not_claimed = take_off_goods_paise or 0, not_claimed_goods_paise or 0
        self.capital = _said(capital_igst_paise, capital_cgst_paise, capital_sgst_paise, capital_cess_paise)
        #: The credit on services availed before 1 November 2026, which an inverted claim leaves out, and the capital goods' sixtieths from April 2027.
        self.services = _said(services_igst_paise, services_cgst_paise, services_sgst_paise, services_cess_paise)
        self.share = _said(share_igst_paise, share_cgst_paise, share_sgst_paise, None)
        self.rates = rate_bps or []


def _said(igst: Optional[int], cgst: Optional[int], sgst: Optional[int], cess: Optional[int]) -> Optional[dict]:
    """The four boxes as the CA left them: None where all are blank (the books' figure stands), else a blank one is nothing."""
    boxes = {"igst": igst, "cgst": cgst, "sgst": sgst, "cess": cess}
    return None if all(v is None for v in boxes.values()) else {h: v or 0 for h, v in boxes.items()}


def _working(ask: Ask, firm_id: str) -> tuple[object, dict]:
    db = db_provider.service_db_or_503("A refund is worked from the live books and is unavailable without the database.")
    registration = regs.resolve(db, firm_id, ask.client_id, ask.gstin)
    try:
        return db, gst_refund_service.working(db, firm_id, ask.client_id, claim=ask.claim, from_month=ask.from_month, to_month=ask.to_month, gstin=registration.gstin,
                                              take_off_goods_paise=ask.take_off, not_claimed_goods_paise=ask.not_claimed, capital_goods=ask.capital, services_before_november_2026=ask.services,
                                              capital_goods_share=ask.share, inverted_rates_bps=ask.rates)
    except RefundRefused as e:
        raise HTTPException(status_code=422, detail=str(e)) from e


@router.get("/working")
def refund_working(ask: Annotated[Ask, Depends()], current_user: dict = Depends(rbac("gst", "read"))):
    """The working: the turnover, the credit, the most that can be claimed, by when, and what is left for the CA to check."""
    assert_client_access(current_user, ask.client_id)
    return api_response(True, _working(ask, current_user["firm_id"])[1])


@router.get("/export")
def refund_export(ask: Annotated[Ask, Depends()], format: Annotated[Literal["pdf", "xlsx"], Query()] = "pdf", current_user: dict = Depends(rbac("gst", "read"))):
    """The same working and its list of invoices and payments, as a PDF or a spreadsheet headed by the practice and the client."""
    assert_client_access(current_user, ask.client_id)
    db, working = _working(ask, current_user["firm_id"])
    try:
        out = report_export_service.export_built(refund_document.document(working), format, db=db, firm_id=current_user["firm_id"], client_id=ask.client_id)
    except ExportRefused as e:
        raise HTTPException(status_code=422, detail=str(e)) from e
    return Response(content=out.content, media_type=out.media_type, headers={"Content-Disposition": f'attachment; filename="{out.filename}"'})

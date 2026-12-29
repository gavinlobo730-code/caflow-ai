"""FORM GSTR-1A: prepared from the books, entered by the CA on the portal and recorded here (POST-B-097). See `services/gstr1a_service`."""
from __future__ import annotations

import csv
import io
from datetime import date
from typing import Annotated, Optional

from fastapi import APIRouter, Depends, Query
from fastapi.responses import Response
from pydantic import BaseModel, Field, field_validator

from core import db_provider
from core.authz import assert_client_access
from core.permissions import rbac
from domain.gst.money import paise_to_rupees_2dp
from domain.practice.obligation_csv import safe_cell
from models.common import api_response
from models.gst_period import PeriodMMYYYY
from services import gstr1a_service as service
from services.audit_service import log_event

router = APIRouter(prefix="/api/gst-workspace", tags=["gst_workspace"])

_db = db_provider.request_db


class MonthIn(BaseModel):
    client_id: str
    period: PeriodMMYYYY
    gstin: Optional[str] = Field(None, max_length=15)


class FiledIn(MonthIn):
    #: The acknowledgement number the portal gave.
    arn: Annotated[str, Field(min_length=1, max_length=40)]
    filed_on: date
    #: The keys of the entries the CA made on the portal, as the list gave them.
    entered: Annotated[list[Annotated[str, Field(min_length=1, max_length=200)]], Field(min_length=1, max_length=5000)]

    @field_validator("arn")
    @classmethod
    def _a_number(cls, v: str) -> str:
        said = v.strip().upper()
        if not said:
            raise ValueError("Enter the acknowledgement number (ARN) the portal gave.")
        return said


def _said(current_user: dict, body: MonthIn, what: str, **more) -> None:
    log_event(current_user["firm_id"], "client", body.client_id, what, actor_id=current_user.get("auth_user_id"), actor_email=current_user.get("email"),
              new_data={"period": body.period, "gstin": body.gstin, **more})


@router.get("/gstr1a")
def gstr1a(client_id: Annotated[str, Query(...)], period: Annotated[PeriodMMYYYY, Query(...)],
           gstin: Annotated[Optional[str], Query(description="Which registration's; omit for the main one")] = None, current_user: dict = Depends(rbac("gst", "read"))):
    """What a GSTR-1A for the period would say, by table, and whether one can still be filed."""
    assert_client_access(current_user, client_id)
    return api_response(True, service.prepare(_db(), current_user["firm_id"], client_id, period, gstin))


_COLUMNS = ("Table", "What to do", "Document no", "Document date", "Original no", "Original date", "GSTIN of recipient", "Place of supply", "Type", "Reverse charge", "Shipping bill",
            "About", "HSN or SAC", "Unit", "Quantity", "Rate %", "Taxable value", "IGST", "CGST", "SGST", "Cess", "Why")
_ACTION = {"add": "Add", "amend": "Amend", "ask": "Decide first"}


def _is_an_amount(text: str) -> bool:
    """A figure keeps its minus sign: it is a number, and not text a spreadsheet would run."""
    return text.removeprefix("-").replace(".", "", 1).isdigit()


def _lines(entry: dict):
    rows = entry.get("rows") or [{**{h: entry.get(h) or 0 for h in ("taxable_paise", "igst_paise", "cgst_paise", "sgst_paise", "cess_paise")}, "rate": ""}]
    for r in rows:
        yield (entry["table"], _ACTION[entry["action"]], entry.get("doc_no") or "", entry.get("doc_date") or "", entry.get("original_no") or "", entry.get("original_date") or "",
               entry.get("party") or "", entry.get("place_of_supply") or "", entry.get("supply_type") or entry.get("note_type") or entry.get("export_payment") or "",
               entry.get("reverse_charge") or "", entry.get("shipping_bill") or "",
               entry.get("about") or "; ".join(f"{a['what']} {paise_to_rupees_2dp(a['paise']):.2f}" for a in entry.get("amounts") or []), r.get("code") or "", r.get("uqc") or "",
               r.get("quantity") if r.get("quantity") is not None else "", r.get("rate"), *(f"{paise_to_rupees_2dp(int(r[h])):.2f}" for h in
               ("taxable_paise", "igst_paise", "cgst_paise", "sgst_paise", "cess_paise")), entry["why"])


@router.get("/gstr1a.csv")
def gstr1a_csv(client_id: Annotated[str, Query(...)], period: Annotated[PeriodMMYYYY, Query(...)],
               gstin: Annotated[Optional[str], Query(description="Which registration's; omit for the main one")] = None, current_user: dict = Depends(rbac("gst", "read"))):
    """The same list to type from. It is not a file the portal takes."""
    assert_client_access(current_user, client_id)
    sheet = service.prepare(_db(), current_user["firm_id"], client_id, period, gstin)
    out = io.StringIO()
    writer = csv.writer(out)
    writer.writerow(_COLUMNS)
    for entry in sheet["entries"]:
        writer.writerows([safe_cell(v) if isinstance(v, str) and not _is_an_amount(v) else v for v in line] for line in _lines(entry))
    return Response(content=out.getvalue(), media_type="text/csv; charset=utf-8", headers={"Content-Disposition": f'attachment; filename="gstr-1a-{period}.csv"'})


@router.post("/gstr1a/open")
def open_month(body: MonthIn, current_user: dict = Depends(rbac("gst", "approve"))):
    """Open the month's sales documents again, for a GSTR-1A. It closes when one is recorded, when it is closed, or when the GSTR-3B is filed."""
    assert_client_access(current_user, body.client_id)
    out = service.open_month(_db(), current_user["firm_id"], body.client_id, body.period, body.gstin, by=current_user.get("id"))
    _said(current_user, body, "gstr1a_month_opened")
    return api_response(True, out)


@router.post("/gstr1a/close")
def close_month(body: MonthIn, current_user: dict = Depends(rbac("gst", "approve"))):
    """Close a month opened and not used."""
    assert_client_access(current_user, body.client_id)
    out = service.close_month(_db(), current_user["firm_id"], body.client_id, body.period, body.gstin, by=current_user.get("id"))
    _said(current_user, body, "gstr1a_month_closed")
    return api_response(True, out)


@router.post("/gstr1a/filed")
def record_filed(body: FiledIn, current_user: dict = Depends(rbac("gst", "approve"))):
    """Record the GSTR-1A filed on the portal, with the entries made in it.  # CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT: nothing is sent from here."""
    assert_client_access(current_user, body.client_id)
    out = service.record_filed(_db(), current_user["firm_id"], body.client_id, body.period, body.gstin, arn=body.arn, filed_on=body.filed_on, entered=body.entered,
                               by=current_user.get("id"))
    _said(current_user, body, "gstr1a_recorded_filed", arn=body.arn, filed_on=body.filed_on.isoformat(), entries=len(set(body.entered)))
    return api_response(True, out)

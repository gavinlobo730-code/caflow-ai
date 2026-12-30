"""FORM GSTR-5 of a non-resident taxable person: prepared from the books, keyed by the CA on the portal and recorded here (POST-A-966). See `services/gstr5_service`.

Reading asks `gst.read`; recording the return filed, and taking such a record back, asks `gst.approve`, because it closes the month. Nothing here is sent to any portal.
# CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT.
"""
from __future__ import annotations

import io
from datetime import date
from typing import Annotated, Any, Iterator, Optional

from fastapi import APIRouter, Depends, Query
from fastapi.responses import Response
from pydantic import BaseModel, Field, field_validator

from core import db_provider
from core.authz import assert_client_access
from core.observability import capture_soft_failure
from core.permissions import can_user, rbac
from domain.gst.money import paise_to_rupees_2dp
from domain.spreadsheet_file import safe_writer
from models.answers import a_file, answers
from models.common import api_response
from models.gst_period import PeriodMMYYYY
from models.gstr5_answers import Gstr5Month, Gstr5Recorded, Gstr5TakenBack
from services import gst_return_closes_obligation, gstr5_service as service
from services.audit_service import log_event
from services.obligation_closure import FROM_COMPLIANCE, NOT_CLOSED, answer as closure_answer

router = APIRouter(prefix="/api/gstr5", tags=["gst_workspace"])

_db = db_provider.request_db


class MonthIn(BaseModel):
    client_id: str
    gstin: Annotated[str, Field(min_length=15, max_length=15)]
    period: PeriodMMYYYY


class FiledIn(MonthIn):
    filed_on: date
    #: The acknowledgement number the portal gave.
    arn: Annotated[str, Field(min_length=1, max_length=40)]

    @field_validator("arn")
    @classmethod
    def _a_number(cls, v: str) -> str:
        said = v.strip().upper()
        if not said:
            raise ValueError("Enter the acknowledgement number (ARN) the portal gave.")
        return said


def _said(current_user: dict, client_id: str, what: str, out: dict[str, Any]) -> None:
    log_event(current_user["firm_id"], "client", client_id, what, actor_id=current_user.get("auth_user_id"), actor_email=current_user.get("email"), new_data=dict(out))


@router.get("", responses=answers(Gstr5Month))
def month(client_id: Annotated[str, Query(...)], period: Annotated[PeriodMMYYYY, Query(...)],
          gstin: Annotated[Optional[str], Query(description="Which registration's; omit for the main one")] = None, current_user: dict = Depends(rbac("gst", "read"))):
    """The month's return, table by table: as it was filed where it is recorded as filed, and from the books where it is not."""
    assert_client_access(current_user, client_id)
    return api_response(True, service.month_answer(_db(), current_user["firm_id"], client_id, gstin, period))


_COLUMNS = ("Table", "What", "GSTIN", "Number", "Date", "Original number", "Original date", "Place of supply", "Value", "Rate %", "Taxable value", "Integrated tax", "Central tax", "State or UT tax", "Cess",
            "Credit: integrated tax", "Credit: cess")


def _money(row: dict, *keys: str) -> list[str]:
    return ["" if row.get(k) is None else f"{paise_to_rupees_2dp(int(row[k])):.2f}" for k in keys]


def _sheet(answer: dict) -> Iterator[list[Any]]:
    """The return's own tables, a line for each rate, in the form's order."""
    tax = ("taxable_paise", "igst_paise", "cgst_paise", "sgst_paise", "cess_paise", "itc_igst_paise", "itc_cess_paise")
    documents = [("3", "table_3"), ("5", "table_5"), ("6", "table_6"), ("8A", "table_8a"), ("8B", "table_8b"), ("8C", "table_8c")]
    for name, key in documents:
        for d in answer[key]:
            kind = d.get("kind") or ("Bill of entry" if name == "3" else "Invoice")
            for r in d["rows"]:
                yield [name, kind, d.get("gstin") or "", d["number"], d["dated"], d.get("original_number") or d.get("port_code") or "", d.get("original_dated") or "", d.get("place_of_supply") or "",
                       *_money(d, "value_paise"), "" if r["rate"] is None else r["rate"], *_money(r, *tax)]
    for name, key in (("7A", "table_7a"), ("7B", "table_7b")):
        for r in answer[key]:
            yield [name, "Sales to consumers", "", "", "", "", "", r["place_of_supply"], "", r["rate"], *_money(r, *tax)]
    for d in answer["table_9"]:
        for r in d["rows"]:
            yield ["9B" if d["inter_state"] else "9A", f"Sales to consumers of {d['month'][:2]}/{d['month'][2:]}, corrected", "", "", "", "", "", d["place_of_supply"], "", r["rate"], *_money(r, *tax)]
    for name, key, what in (("10A", "a", "Tax on what was sold"), ("10C", "c", "Tax payable on reverse charge")):
        for r in answer["table_10"][key]:
            yield [name, what, "", "", "", "", "", "", "", "" if r["rate"] is None else r["rate"], *_money(r, *tax)]


@router.get("/csv", responses=a_file("text/csv"))
def month_csv(client_id: Annotated[str, Query(...)], period: Annotated[PeriodMMYYYY, Query(...)],
              gstin: Annotated[Optional[str], Query(description="Which registration's; omit for the main one")] = None, current_user: dict = Depends(rbac("gst", "read"))):
    """The same tables to type from. It is not a file the portal takes."""
    assert_client_access(current_user, client_id)
    answer = service.month_answer(_db(), current_user["firm_id"], client_id, gstin, period)
    out = io.StringIO()
    writer = safe_writer(out)
    writer.writerow(_COLUMNS)
    writer.writerows(_sheet(answer))
    return Response(content=out.getvalue(), media_type="text/csv; charset=utf-8", headers={"Content-Disposition": f'attachment; filename="gstr-5-{answer["gstin"]}-{period}.csv"'})


@router.post("/filed", responses=answers(Gstr5Recorded))
def record_filed(body: FiledIn, current_user: dict = Depends(rbac("gst", "approve"))):
    """Record the GSTR-5 filed on the portal, which closes its month, and close its deadline.  # CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT: nothing is sent from here."""
    assert_client_access(current_user, body.client_id)
    db, firm_id = _db(), current_user["firm_id"]
    out: dict[str, Any] = service.record_filed(db, firm_id, body.client_id, body.gstin, body.period, filed_on=body.filed_on, arn=body.arn, by=current_user.get("id"))
    _said(current_user, body.client_id, "gstr5_recorded_filed", out)
    try:
        out["obligation"] = gst_return_closes_obligation.close_for_filed_return(
            db, firm_id=firm_id, client_id=body.client_id, obligation_type="GSTR5", period=body.period, frequency="monthly", filed_date=out["filed_on"], arn=body.arn, actor=current_user,
            may_write_compliance=can_user(current_user, "compliance", "write"))
    except Exception as exc:  # noqa: BLE001 - the return IS filed, and what stopped its deadline closing is said and not raised
        capture_soft_failure(exc, operation="gstr5.close_obligation", firm_id=firm_id, client_id=body.client_id)
        out["obligation"] = closure_answer(NOT_CLOSED, f"The filing is recorded. Its deadline could not be closed. {FROM_COMPLIANCE}")
    return api_response(True, out)


@router.post("/filed/take-back", responses=answers(Gstr5TakenBack))
def take_back(body: MonthIn, current_user: dict = Depends(rbac("gst", "approve"))):
    """Take off a filing recorded by mistake, and open its month again."""
    assert_client_access(current_user, body.client_id)
    out = service.take_back(_db(), current_user["firm_id"], body.client_id, body.gstin, body.period)
    _said(current_user, body.client_id, "gstr5_record_taken_back", out)
    return api_response(True, out)

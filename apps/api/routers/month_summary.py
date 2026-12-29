"""A client's month on one page: read, worded, printed and sent by one click (POST-B-181).

THE PAGE HOLDS THE CLIENT'S BOOKS, GST AND TDS, so each of the three is asked: the books by the route, and GST and TDS below it, because a Partner may switch either off for one
person on the Team screen. Nothing here is called by a job.
"""
import os

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import Response

from core import db_provider
from core.authz import assert_client_access
from core.permission_words import refused_sentence
from core.permissions import can_user, rbac
from models.common import api_response
from models.month_summary import MonthSummaryIn, SendMonthSummaryIn
from services import month_summary_service as months
from services import personal_data_access

router = APIRouter(prefix="/api/month-summary", tags=["month_summary"])
_db = db_provider.service_db


def _mock() -> bool:
    return not os.environ.get("SUPABASE_URL")


def _reads_all_of_it(current_user: dict) -> None:
    for resource, word in (("gst", "GST"), ("tds", "TDS")):
        if not can_user(current_user, resource, "read"):
            raise HTTPException(status_code=403, detail=f"This page has the client's {word} on it. {refused_sentence(resource, 'read')}")


def _pdf(body: bytes, name: str) -> Response:
    return Response(content=body, media_type="application/pdf", headers={"Content-Disposition": f'attachment; filename="{name}"'})


@router.get("")
def read_month_summary(client_id: str = Query(...), month: str = Query(...), current_user: dict = Depends(rbac("accounting", "read"))):
    """The page as the books stand now, what else could be said on it, who it may go to and who it went to."""
    assert_client_access(current_user, client_id)
    _reads_all_of_it(current_user)
    if _mock():
        return api_response(True, None)
    return api_response(True, months.month_for_the_screen(_db(), current_user, client_id, month))


@router.put("")
def save_month_summary(payload: MonthSummaryIn, client_id: str = Query(...), month: str = Query(...), current_user: dict = Depends(rbac("accounting", "write"))):
    """Keep what the page says needs doing, and the CA's own words on it."""
    assert_client_access(current_user, client_id)
    _reads_all_of_it(current_user)
    if _mock():
        return api_response(True, None)
    return api_response(True, months.keep_month_words(_db(), current_user, client_id, month, payload.points, payload.note))


@router.get("/pdf")
def download_month_summary(client_id: str = Query(...), month: str = Query(...), current_user: dict = Depends(rbac("accounting", "read"))):
    """The page as a PDF. Transmits nothing."""
    assert_client_access(current_user, client_id)
    _reads_all_of_it(current_user)
    if _mock():
        raise HTTPException(status_code=501, detail="PDF not available in mock mode")
    body, name = months.month_pdf(_db(), current_user, client_id, month)
    personal_data_access.record(current_user, kind="export", what="a client's month on one page", route="/api/month-summary/pdf", client_id=client_id)
    return _pdf(body, name)


@router.get("/sends/{send_id}/pdf")
def download_sent_month_summary(send_id: str, client_id: str = Query(...), current_user: dict = Depends(rbac("accounting", "read"))):
    """The page as it was sent, from the figures kept with it."""
    assert_client_access(current_user, client_id)
    _reads_all_of_it(current_user)
    if _mock():
        raise HTTPException(status_code=501, detail="PDF not available in mock mode")
    body, name = months.sent_month_pdf(_db(), current_user, client_id, send_id)
    personal_data_access.record(current_user, kind="export", what="a client's month on one page, as it was sent", route="/api/month-summary/sends/{send_id}/pdf", client_id=client_id)
    return _pdf(body, name)


@router.post("/send")
def send_month_summary(payload: SendMonthSummaryIn, client_id: str = Query(...), month: str = Query(...), current_user: dict = Depends(rbac("accounting", "write"))):
    """Mail the page to the people named, once, by this click, and put it on the client's portal where that is asked."""
    assert_client_access(current_user, client_id)
    _reads_all_of_it(current_user)
    if _mock():
        return api_response(True, {"sent": True, "sent_to": payload.to, "said": None})
    return api_response(True, months.send_month(_db(), current_user, client_id, month, payload.to, payload.on_portal))

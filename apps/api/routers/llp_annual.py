"""
An LLP's partners, and its two yearly filings prepared from them and the books (POST-A-614).
Prefix: /api/llp

    GET    /{client_id}/partners                 every partner recorded, and the LLP's own number
    POST   /{client_id}/partners                 record one
    PUT    /{client_id}/partners/{partner_id}    change one (the day they left among it)
    DELETE /{client_id}/partners/{partner_id}    take out one typed by mistake
    PUT    /{client_id}/llpin                    the LLP's number with the Registrar
    GET    /{client_id}/form-8                   the Statement of Account and Solvency of a year
    PUT    /{client_id}/form-8                   what the books do not say for it
    GET    /{client_id}/form-11                  the annual return of a year
    PUT    /{client_id}/form-11                  what the partners' record does not say for it

The rules live in `services/llp_annual_service.py` and `domain/mca/llp_*.py`.
# CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT. Nothing here files.
"""
import logging
import os
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query

from core import db_provider
from core.authz import assert_client_access
from core.exceptions import document_failure_detail, document_failure_status, log_door_failure
from core.permissions import rbac
from models.common import api_response
from models.fy import FYLabel
from models.llp import LlpForm8AnswersIn, LlpForm11AnswersIn, LlpinIn, LlpPartnerIn
from services import llp_annual_service as llp
from services.audit_service import log_event

_USE_MOCK = not os.environ.get("SUPABASE_URL")
_logger = logging.getLogger("caflow.llp_annual")

router = APIRouter(prefix="/api/llp", tags=["llp"])


def _answered(what: str, make):
    if _USE_MOCK:
        return api_response(True, None)
    try:
        return api_response(True, make())
    except HTTPException:
        raise
    except Exception as e:
        log_door_failure(_logger, e, what)
        raise HTTPException(status_code=document_failure_status(e), detail=document_failure_detail(e, action=what)) from e


_db = db_provider.request_db


def _kept(current_user: dict, what: str, record_id: str, action: str, old=None, new=None) -> None:
    log_event(current_user["firm_id"], what, record_id, action, actor_id=current_user.get("auth_user_id"), old_data=old, new_data=new)


@router.get("/{client_id}/partners")
def read_llp_partners(client_id: str, current_user: dict = Depends(rbac("mca", "read"))):
    """The partners of a client that is an LLP."""
    assert_client_access(current_user, client_id)

    def make():
        db, firm = _db(), current_user["firm_id"]
        llp.the_llp(db, firm, client_id)
        return {"partners": llp.llp_partners(db, firm, client_id), "llpin": llp.llpin(db, firm, client_id)}
    return _answered("read the partners", make)


@router.post("/{client_id}/partners")
def add_llp_partner(client_id: str, body: LlpPartnerIn, current_user: dict = Depends(rbac("mca", "write"))):
    """Record a partner."""
    assert_client_access(current_user, client_id)

    def make():
        db, firm = _db(), current_user["firm_id"]
        llp.the_llp(db, firm, client_id)
        row = llp.add_partner(db, firm, client_id, body.model_dump(), current_user.get("id"))
        _kept(current_user, "llp_partner", row["id"], "create", new=row)
        return row
    return _answered("record this partner", make)


@router.put("/{client_id}/partners/{partner_id}")
def change_llp_partner(client_id: str, partner_id: str, body: LlpPartnerIn, current_user: dict = Depends(rbac("mca", "write"))):
    """Change a partner's particulars. The whole of them is sent, so a box emptied on the screen is emptied here."""
    assert_client_access(current_user, client_id)

    def make():
        before, after = llp.change_partner(_db(), current_user["firm_id"], client_id, partner_id, body.model_dump(), current_user.get("id"))
        _kept(current_user, "llp_partner", partner_id, "update", old=before, new=after)
        return after
    return _answered("change this partner", make)


@router.delete("/{client_id}/partners/{partner_id}")
def remove_llp_partner(client_id: str, partner_id: str, current_user: dict = Depends(rbac("mca", "write"))):
    """Take out a partner recorded by mistake. One who left is changed instead, with the day."""
    assert_client_access(current_user, client_id)

    def make():
        before = llp.remove_partner(_db(), current_user["firm_id"], client_id, partner_id, current_user.get("id"))
        _kept(current_user, "llp_partner", partner_id, "delete", old=before)
        return {"id": partner_id}
    return _answered("take out this partner", make)


@router.put("/{client_id}/llpin")
def record_llpin(client_id: str, body: LlpinIn, current_user: dict = Depends(rbac("mca", "write"))):
    """The LLP's own number with the Registrar."""
    assert_client_access(current_user, client_id)

    def make():
        db, firm = _db(), current_user["firm_id"]
        llp.the_llp(db, firm, client_id)
        before = llp.llpin(db, firm, client_id)
        after = llp.keep_llpin(db, firm, client_id, body.llpin, current_user.get("id"))
        _kept(current_user, "llpin", client_id, "update", old={"llpin": before}, new={"llpin": after})
        return {"llpin": after}
    return _answered("keep the LLPIN", make)


@router.get("/{client_id}/form-8")
def read_llp_form_8(client_id: str, financial_year: Annotated[FYLabel, Query(description="the year the form is for, e.g. 2025-26")], current_user: dict = Depends(rbac("mca", "read"))):
    """The Statement of Account and Solvency of one year, from the year-end statements."""
    assert_client_access(current_user, client_id)
    return _answered("prepare Form 8", lambda: llp.form_8(_db(), current_user["firm_id"], client_id, financial_year))


@router.put("/{client_id}/form-8")
def keep_llp_form_8(client_id: str, financial_year: Annotated[FYLabel, Query(description="the year the form is for, e.g. 2025-26")], body: LlpForm8AnswersIn, current_user: dict = Depends(rbac("mca", "write"))):
    """What the books do not say for Form 8, and the form with it."""
    assert_client_access(current_user, client_id)

    def make():
        db, firm = _db(), current_user["firm_id"]
        llp.the_llp(db, firm, client_id)
        llp.keep_answers(db, firm, client_id, "form_8", financial_year, body.model_dump(), current_user.get("id"))
        _kept(current_user, "llp_form_8", client_id, "update", new={"financial_year": financial_year, **body.model_dump()})
        return llp.form_8(db, firm, client_id, financial_year)
    return _answered("keep what was said for Form 8", make)


@router.get("/{client_id}/form-11")
def read_llp_form_11(client_id: str, financial_year: Annotated[FYLabel, Query(description="the year the form is for, e.g. 2025-26")], current_user: dict = Depends(rbac("mca", "read"))):
    """The annual return of one year, from the partners' record."""
    assert_client_access(current_user, client_id)
    return _answered("prepare Form 11", lambda: llp.form_11(_db(), current_user["firm_id"], client_id, financial_year))


@router.put("/{client_id}/form-11")
def keep_llp_form_11(client_id: str, financial_year: Annotated[FYLabel, Query(description="the year the form is for, e.g. 2025-26")], body: LlpForm11AnswersIn, current_user: dict = Depends(rbac("mca", "write"))):
    """What the partners' record does not say for Form 11, and the form with it."""
    assert_client_access(current_user, client_id)

    def make():
        db, firm = _db(), current_user["firm_id"]
        llp.the_llp(db, firm, client_id)
        llp.keep_answers(db, firm, client_id, "form_11", financial_year, body.model_dump(), current_user.get("id"))
        _kept(current_user, "llp_form_11", client_id, "update", new={"financial_year": financial_year, **body.model_dump()})
        return llp.form_11(db, firm, client_id, financial_year)
    return _answered("keep what was said for Form 11", make)

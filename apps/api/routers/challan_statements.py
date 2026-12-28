"""
Tax a client deducts with a statement of its own: property, rent, a large contract, a virtual digital asset (POST-A-592).
Prefix: /api/tds/challan-statements

    GET    /{client_id}                               every statement, worked out, with the form's boxes
    POST   /{client_id}                               record one
    PUT    /{client_id}/{statement_id}                change a draft
    DELETE /{client_id}/{statement_id}                take out a draft
    POST   /{client_id}/{statement_id}/filed          the payer filed and paid on the portal; record what it gave
    POST   /{client_id}/{statement_id}/reopen         what was recorded is wrong

The rules are `domain/tds/challan_statement.py`. # CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT. Nothing here files or pays.
"""
import logging
import os

from fastapi import APIRouter, Depends, HTTPException

from core import db_provider
from core.authz import assert_client_access
from core.exceptions import document_failure_detail, document_failure_status, log_door_failure
from core.permissions import can_user, rbac
from models.challan_statement import ChallanStatementFiledIn, ChallanStatementIn
from models.common import api_response
from services import challan_statement_service as statements
from services.audit_service import log_event

_USE_MOCK = not os.environ.get("SUPABASE_URL")
_logger = logging.getLogger("caflow.challan_statements")

router = APIRouter(prefix="/api/tds/challan-statements", tags=["tds"])

_db = db_provider.request_db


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


def _kept(current_user: dict, record_id: str, action: str, old=None, new=None) -> None:
    log_event(current_user["firm_id"], "tds_challan_statement", record_id, action, actor_id=current_user.get("auth_user_id"), actor_email=current_user.get("email"),
              old_data=_without_figures(old), new_data=_without_figures(new))


def _without_figures(row):
    return {k: v for k, v in row.items() if k not in ("figures", "prepared", "boxes")} if row else None


@router.get("/{client_id}")
def read_challan_statements(client_id: str, current_user: dict = Depends(rbac("tds", "read"))):
    """Every statement of the client, with the tax, the due date and the form's boxes."""
    assert_client_access(current_user, client_id)
    return _answered("read these statements", lambda: statements.challan_statements(_db(), current_user["firm_id"], client_id))


@router.post("/{client_id}")
def add_challan_statement(client_id: str, body: ChallanStatementIn, current_user: dict = Depends(rbac("tds", "compute"))):
    """Record a payment and work its statement out."""
    assert_client_access(current_user, client_id)

    def make():
        _, after = statements.keep_challan_statement(_db(), current_user["firm_id"], client_id, None, body.statement.model_dump(), current_user)
        _kept(current_user, after["id"], "create", new=after)
        return after
    return _answered("keep this statement", make)


@router.put("/{client_id}/{statement_id}")
def change_challan_statement(client_id: str, statement_id: str, body: ChallanStatementIn, current_user: dict = Depends(rbac("tds", "compute"))):
    """Change a draft. The whole of it is sent, so a box emptied on the screen is emptied here."""
    assert_client_access(current_user, client_id)

    def make():
        before, after = statements.keep_challan_statement(_db(), current_user["firm_id"], client_id, statement_id, body.statement.model_dump(), current_user)
        _kept(current_user, statement_id, "update", old=before, new=after)
        return after
    return _answered("change this statement", make)


@router.delete("/{client_id}/{statement_id}")
def remove_challan_statement(client_id: str, statement_id: str, current_user: dict = Depends(rbac("tds", "compute"))):
    """Take out a draft."""
    assert_client_access(current_user, client_id)

    def make():
        before = statements.remove_challan_statement(_db(), current_user["firm_id"], client_id, statement_id, current_user)
        _kept(current_user, statement_id, "delete", old=before)
        return {"id": statement_id}
    return _answered("take out this statement", make)


@router.post("/{client_id}/{statement_id}/filed")
def record_challan_statement_filed(client_id: str, statement_id: str, body: ChallanStatementFiledIn, current_user: dict = Depends(rbac("tds", "compute"))):
    """The payer filed and paid on the income-tax portal. The figures are kept as filed and the month's obligation closes when every statement of it is filed."""
    assert_client_access(current_user, client_id)

    def make():
        after, closed = statements.record_challan_statement_filed(_db(), current_user["firm_id"], client_id, statement_id, body.model_dump(), current_user,
                                                                  may_write_compliance=can_user(current_user, "compliance", "write"))
        _kept(current_user, statement_id, "filed", new=after)
        return {"statement": after, "calendar": closed}
    return _answered("record this statement as filed", make)


@router.post("/{client_id}/{statement_id}/reopen")
def reopen_challan_statement(client_id: str, statement_id: str, current_user: dict = Depends(rbac("tds", "approve"))):
    """What was recorded as filed is wrong: the statement becomes a draft again, and the calendar's obligation is left as it is."""
    assert_client_access(current_user, client_id)

    def make():
        before, after = statements.reopen_challan_statement(_db(), current_user["firm_id"], client_id, statement_id, current_user)
        _kept(current_user, statement_id, "reopen", old=before, new=after)
        return after
    return _answered("reopen this statement", make)

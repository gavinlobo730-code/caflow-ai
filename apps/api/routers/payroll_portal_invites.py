"""Portal invitations for several of a client's employees at once (POST-B-153). One person's invitation is `POST /api/payroll/employees/{id}/portal-invite`."""
from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field

from core import db_provider
from core.authz import assert_client_access
from core.permissions import rbac
from models.common import api_response
from services import personal_data_access, portal_invites_service
from services.internal_client_service import assert_practice_payroll_is_the_partners
from services.payroll_access_service import assert_payroll_enabled

_db = db_provider.service_db_or_none
router = APIRouter(prefix="/api/payroll/portal-invites", tags=["payroll"])


class PortalInvitesIn(BaseModel):
    client_id: str
    employee_ids: list[str] = Field(min_length=1, max_length=portal_invites_service.MOST_AT_ONCE)


@router.get("")
def list_portal_invites(client_id: str, current_user: dict = Depends(rbac("payroll", "read"))):
    """The client's active employees and where each one's portal access stands."""
    assert_client_access(current_user, client_id)
    db = _db()
    if not db:
        return api_response(True, {"people": [], "most_at_once": portal_invites_service.MOST_AT_ONCE})
    assert_practice_payroll_is_the_partners(client_id, current_user)
    people = portal_invites_service.who_can_be_invited(db, current_user["firm_id"], client_id)
    personal_data_access.record(current_user, kind="payroll", what="who has portal access and their email addresses", route="/api/payroll/portal-invites", client_id=client_id)
    return api_response(True, {"people": people, "most_at_once": portal_invites_service.MOST_AT_ONCE})


@router.post("")
def send_portal_invites(body: PortalInvitesIn, current_user: dict = Depends(rbac("payroll", "write"))):
    """Send each of them the single-use link by email, and say what became of each. The link itself is returned to nobody."""
    assert_client_access(current_user, body.client_id)
    db = _db()
    if not db:
        return api_response(True, {"people": []})
    assert_practice_payroll_is_the_partners(body.client_id, current_user)
    assert_payroll_enabled(db, current_user["firm_id"], body.client_id)
    return api_response(True, {"people": portal_invites_service.invite_several(
        db, firm_id=current_user["firm_id"], client_id=body.client_id, employee_ids=list(dict.fromkeys(body.employee_ids)), actor=current_user)})

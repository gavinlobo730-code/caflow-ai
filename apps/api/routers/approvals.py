"""
Module 9.0 / M4 — Governance approval inbox API (maker-checker).

Makers (Executive+) submit requests; Partners (checker) approve/reject; Manager+
read the inbox. Approving executes the real action via services.approval_service
handlers; every transition is audited.
"""
from typing import Literal, Optional

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel

from models.common import api_response
from models.iso_date import OptionalIsoDate
from core.authz import assert_client_access
from core.permissions import rbac
from core.auth import mfa_guard
import services.approval_service as approvals
import services.access_request_service as access_requests
import services.client_access_request_service as client_requests

router = APIRouter(prefix="/api/approvals", tags=["approvals"])


class RequestBody(BaseModel):
    request_type: str
    payload: dict


class RejectBody(BaseModel):
    reason: Optional[str] = None


class AccessRequestBody(BaseModel):
    resource: str
    action: str
    #: The asker's own words, shown to the Partner as such: the screen they were on, and why they are asking.
    asked_from: Optional[str] = None
    note: Optional[str] = None


class ClientAccessBody(BaseModel):
    """A member of staff asks for a client (POST-B-043). The name is their own words: the answer never says whether the firm has such a client."""
    client_name: str
    access: Literal["full", "read_only"] = "full"
    until: OptionalIsoDate = None
    note: Optional[str] = None


class ApproveBody(BaseModel):
    """What the approver chooses, for a kind of request that asks them to: which client is given, the last day of it (none: for good), and whether
    the member may change things in it or only look. Every other kind of request is approved with no body."""
    client_id: Optional[str] = None
    ends_on: OptionalIsoDate = None
    access: Optional[Literal["full", "read_only"]] = None


# A REQUEST FOR ACCESS HAS ITS OWN DOOR (POST-A-543), declared before the `/{request_id}` routes. The general door below
# asks `approval` `request`, which a Reviewer does not hold, and the person who presses "Request access" is by definition
# somebody who holds less than they need. `identity` `write` is every member of staff's (their own profile); what may be
# asked for, by whom, and that nobody decides their own, is `services/access_request_service`. Not behind the second
# factor, like the general door: asking changes nothing, and deciding is.
@router.post("/access-requests", dependencies=[Depends(mfa_guard)])
def request_access(body: AccessRequestBody, current_user: dict = Depends(rbac("identity", "write"))):
    row = approvals.create_request(current_user["firm_id"], access_requests.REQUEST_TYPE, body.model_dump(), current_user)
    return api_response(True, {"id": row.get("id"), "status": row.get("status"), "asked_at": row.get("created_at")})


@router.get("/access-requests/mine", dependencies=[Depends(mfa_guard)])
def my_access_requests(current_user: dict = Depends(rbac("identity", "read"))):
    """The caller's OWN requests for access and what became of each. The inbox itself is `approval` `read`."""
    return api_response(True, {"requests": access_requests.mine(current_user["firm_id"], current_user)})


# A REQUEST FOR A CLIENT (POST-B-043) has the same kind of door for the same reason: any member of staff may ask, and a Reviewer asks here too.
@router.post("/client-requests", dependencies=[Depends(mfa_guard)])
def request_client(body: ClientAccessBody, current_user: dict = Depends(rbac("identity", "write"))):
    row = approvals.create_request(current_user["firm_id"], client_requests.REQUEST_TYPE, body.model_dump(), current_user)
    return api_response(True, {"id": row.get("id"), "status": row.get("status"), "asked_at": row.get("created_at")})


@router.get("/client-requests/mine", dependencies=[Depends(mfa_guard)])
def my_client_requests(current_user: dict = Depends(rbac("identity", "read"))):
    """The caller's OWN requests for a client and what became of each."""
    return api_response(True, {"requests": client_requests.mine(current_user["firm_id"], current_user)})


@router.get("", dependencies=[Depends(mfa_guard)])
def list_approvals(status: Optional[str] = Query(None), current_user: dict = Depends(rbac("approval", "read"))):
    rows = approvals.list_requests(current_user["firm_id"], status=status)
    return api_response(True, {"requests": client_requests.shown_to(rows, current_user)})


@router.get("/types", dependencies=[Depends(mfa_guard)])
def list_request_types(current_user: dict = Depends(rbac("approval", "read"))):
    return api_response(True, {"request_types": list(approvals.REQUEST_TYPES)})


# `GET /{request_id}` (read one request) was deleted on 21-11-2026 (POST-A-547): no screen opened it. The Approvals screen lists the firm's
# requests whole (`GET ""`) and a person's own requests for access come from `GET /access-requests/mine`.


# NOT behind mfa_guard, on purpose (POST-A-006): a person whose authenticator is lost is at the password level, and asking
# for it to be reset (request_type "mfa_reset", services/mfa_reset_service) is the only thing they can do. Approving and
# rejecting ARE behind it, so a password alone never removes anybody's authenticator. A test holds both halves.
@router.post("")
def create_approval(body: RequestBody, current_user: dict = Depends(rbac("approval", "request"))):
    row = approvals.create_request(current_user["firm_id"], body.request_type, body.payload, current_user)
    return api_response(True, row)


@router.post("/{request_id}/approve")
def approve_request(
    request_id: str,
    body: Optional[ApproveBody] = None,
    current_user: dict = Depends(rbac("approval", "approve")),
    _mfa: dict = Depends(mfa_guard),  # Approve executes the real privileged action — MFA required
):
    if body and body.client_id:
        assert_client_access(current_user, body.client_id, detail="Client not found")
    return api_response(True, approvals.approve(current_user["firm_id"], request_id, current_user, body.model_dump() if body else None))


@router.post("/{request_id}/reject")
def reject_request(
    request_id: str,
    body: RejectBody,
    current_user: dict = Depends(rbac("approval", "approve")),
    _mfa: dict = Depends(mfa_guard),  # Reject is a governance action — MFA required
):
    return api_response(True, approvals.reject(current_user["firm_id"], request_id, current_user, body.reason))


@router.post("/{request_id}/cancel")
def cancel_request(request_id: str, current_user: dict = Depends(rbac("approval", "request"))):
    # The service enforces that only the requester or a Partner may cancel.
    return api_response(True, approvals.cancel(current_user["firm_id"], request_id, current_user))

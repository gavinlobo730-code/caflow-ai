"""A client accepts a stored document from a link (POST-A-202): the staff routes and the public ones.

The staff routes ask for a stored PDF of a client the caller may reach (document read or write, the client's assignment), and
the request's own routes ask the same of the request's client. The public routes are like the engagement letter's signing page: the
token is the credential, each query is the token's one request, and the answer carries nothing internal. See
`services/document_acceptance_service.py` for the design.
"""
from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field

from core.authz import assert_client_access
from core.client_ip import client_ip
from core.observability import capture_soft_failure
from core.permissions import rbac
from middleware.public_rate_limit import public_limit
from models.common import api_response
from services.audit_service import audited

router = APIRouter(prefix="/api/document-acceptance", tags=["document_acceptance"])
public_router = APIRouter(prefix="/api/public/document-acceptance", tags=["document_acceptance_public"],
                          dependencies=[Depends(public_limit("esign"))])


class AskIn(BaseModel):
    recipient_name: str = Field(..., min_length=1, max_length=200)
    days: int = Field(14, ge=1, le=90)


def _document(current_user: dict, document_id: str) -> dict:
    from services.client_document_scope import _own_row
    return _own_row(current_user, document_id)


def _link(token: str) -> Optional[str]:
    import os
    base = os.environ.get("FRONTEND_URL", "").strip().rstrip("/")
    return f"{base}/accept/?t={token}" if base else None


@router.post("/documents/{document_id}")
@audited("document_acceptance", "ask", id_in=("request.id",))
def ask(document_id: str, body: AskIn, current_user: dict = Depends(rbac("document", "write"))):
    """Ask the client to accept one stored PDF. The link is in this answer only."""
    from services import document_acceptance_service as svc
    doc = _document(current_user, document_id)
    assert_client_access(current_user, doc.get("client_id"), detail="Document not found")
    out = svc.ask(current_user, doc, body.recipient_name, body.days)
    link = _link(out["token"])
    return api_response(True, {"request": out["request"], "link": link,
                               "note": ("Copy the link now: it is shown only this once." if link else
                                        "The link could not be made because the app's address is not set on this server (FRONTEND_URL).")})


@router.get("/documents/{document_id}")
def list_for_document(document_id: str, current_user: dict = Depends(rbac("document", "read"))):
    """The acceptance requests for one document, newest first, and what became of each."""
    from services import document_acceptance_service as svc
    doc = _document(current_user, document_id)
    assert_client_access(current_user, doc.get("client_id"), detail="Document not found")
    return api_response(True, {"requests": svc.for_document(current_user["firm_id"], document_id)})


def _request(current_user: dict, request_id: str) -> dict:
    from services import document_acceptance_service as svc
    row = svc.get(current_user["firm_id"], request_id)
    if not row:
        raise HTTPException(status_code=404, detail="Request not found")
    return row


@router.post("/{request_id}/withdraw")
@audited("document_acceptance", "withdraw", id_in=("id",))
def withdraw(request_id: str, current_user: dict = Depends(rbac("document", "write"))):
    """Withdraw a request still waiting for an answer: its link stops working."""
    from services import document_acceptance_service as svc
    row = _request(current_user, request_id)
    assert_client_access(current_user, row.get("client_id"), detail="Request not found")
    return api_response(True, svc.withdraw(current_user, row))


@router.get("/{request_id}/signed-copy")
def signed_copy(request_id: str, current_user: dict = Depends(rbac("document", "read"))):
    """A short-lived link to the signed copy of an accepted document."""
    from services import document_acceptance_service as svc
    row = _request(current_user, request_id)
    assert_client_access(current_user, row.get("client_id"), detail="Request not found")
    if row.get("status") != "accepted":
        raise HTTPException(status_code=409, detail="Only an accepted document has a signed copy.")
    return api_response(True, {"url": svc.signed_copy_link(current_user, row)})


# ── The client, through the link ──────────────────────────────────────────────────────────────────────────────────────────────

class AcceptIn(BaseModel):
    name: str
    consent: bool = False


class DeclineIn(BaseModel):
    reason: Optional[str] = None


def _public_view(row: dict, doc: Optional[dict]) -> dict:
    from services import document_acceptance_service as svc
    from services.document_acceptance_copy import KIND_SENTENCE
    return {
        "document_name": (doc or {}).get("file_name"),
        "recipient_name": row.get("recipient_name"),
        "firm_name": svc.firm_name(row["firm_id"]),
        "status": row.get("status"),
        "expires_on": str(row.get("expires_on") or "")[:10] or None,
        "expired": row.get("status") == "sent" and svc.expired(row),
        "accepted_at": row.get("accepted_at"),
        "accepted_by_name": row.get("accepted_by_name"),
        "declined_at": row.get("declined_at"),
        "kind": KIND_SENTENCE,
    }


def _audit_answer(row: dict, status: str, new_data: dict, ip: Optional[str]) -> None:
    """The client's answer goes into the firm's audit log, as an engagement letter's signing does: nobody signed in made it, so no
    auth id is claimed and the channel and address are kept beside it."""
    try:
        from services.audit_service import log_event
        log_event(row["firm_id"], "document_acceptance", row["id"], "status_change", actor_id=None, actor_email=None,
                  old_data={"status": "sent"}, new_data={"status": status, **new_data},
                  metadata={"channel": "public_link", "ip": ip})
    except Exception as swallowed:                                # noqa: BLE001
        capture_soft_failure(swallowed, operation="document_acceptance.audit", firm_id=row.get("firm_id"),
                             request_id=row.get("id"))


@public_router.get("/{token}")
def view(token: str):
    """The request and a short-lived link to read the document."""
    from services import document_acceptance_service as svc
    row = svc.by_token(token)
    doc = svc.document_of(row)
    svc.note_viewed(row)
    out = _public_view(row, doc)
    out["view_url"] = svc.view_link(row, doc) if row.get("status") == "sent" else None
    return api_response(True, out)


@public_router.post("/{token}/accept")
def accept(token: str, body: AcceptIn, request: Request):
    """Accept the document once; the signed copy is made and kept."""
    from services import document_acceptance_service as svc
    row = svc.by_token(token)
    ip = client_ip(request)
    saved = svc.accept(row, body.name, body.consent, ip, request.headers.get("user-agent"))
    _audit_answer(saved, "accepted", {"accepted_by_name": saved.get("accepted_by_name")}, ip)
    return api_response(True, _public_view(saved, svc.document_of(saved)))


@public_router.post("/{token}/decline")
def decline(token: str, body: DeclineIn, request: Request):
    """Decline once, with an optional reason."""
    from services import document_acceptance_service as svc
    row = svc.by_token(token)
    saved = svc.decline(row, body.reason)
    _audit_answer(saved, "declined", {"declined_reason": saved.get("declined_reason")}, client_ip(request))
    return api_response(True, _public_view(saved, svc.document_of(saved)))

"""A member of staff asks for a CLIENT they cannot see, and an approval gives it to them (POST-B-043, the owner's decision of 1-12-2026).

A member who is not a Partner sees the clients assigned to them and nothing that says there are others. When their work needs one more they had to
find a Partner and say so. This is a request type of the one approval engine (`services/approval_service`), beside the request for a permission
(`services/access_request_service`), and is decided on the same page.

THE ASKER TYPES A NAME AND IS TOLD NOTHING ABOUT IT
    Which clients the firm has is what the assignment keeps from them, so the request holds their own words and the answer to asking is the same
    whether the firm has such a client or not. The Partner picks the client. The one thing said back about a name is that the asker ALREADY has it,
    which they can see for themselves.

THE PARTNER DECIDES WHAT IS GIVEN
    Which client, until which day (or for good), and whether the member may change things in it or only look. What was asked for fills the boxes; what
    is chosen is what is given, and both are kept: the request as it was made, the result as it was given.

IT WRITES WHAT THE TEAM SCREEN WRITES
    The approved act is the assignment the Client Assignments screen makes, by the same repository on the approving Partner's own sign-in, so the
    database's own rule on who may assign a client judges it too, and it leaves the same audit entry with the request's id in it.

WHO SEES A REQUEST: the asker their own, and the Partners. The approvals list is also read by a Manager, who is assigned to some clients only, so a
request that names a client is left out of their list unless it is theirs (`shown_to`).
"""
from __future__ import annotations

import logging
from typing import Any, Mapping, Optional

from fastapi import HTTPException

from core import db_provider
from core.authz import effective_client_ids, is_firmwide, read_only_client_ids
from core.db_paging import fetch_all_in
from core.ist_clock import ist_today
from core.permissions import canonical_role
from domain.day_text import day_text
from domain.identity import assignment_term
from repositories.approval_repository import approval_repo
from repositories.assignment_repository import assignment_repo
from repositories.client_repository import client_repo
from repositories.user_repository import user_repo
from services.access_request_service import _name, _plain
from services.audit_service import log_event

logger = logging.getLogger(__name__)

REQUEST_TYPE = "client_access"

NAME_MIN, NAME_MAX, NOTE_MAX = 2, 200, 300
ACCESS = ("full", "read_only")


def _folded(name: Any) -> str:
    return " ".join(str(name or "").split()).casefold()


def _is_partner(user: Mapping[str, Any]) -> bool:
    return canonical_role(user.get("role")) == "Partner"


def _already_theirs(firm_id: str, asker: dict, name: str, access: str) -> bool:
    """Whether the asker already has a client of exactly this name, as they ask for it. Looked for among THEIR OWN clients and nowhere else."""
    theirs = (effective_client_ids(asker) or set()) - (read_only_client_ids(asker) if access == "full" else set())
    db = db_provider.service_db_or_none()
    if db is None or not theirs:
        return False
    rows = fetch_all_in(lambda: db.table("clients").select("id, client_name").eq("firm_id", firm_id).eq("is_internal", False).is_("deleted_at", "null"),
                        "id", sorted(theirs), label="client_access_request_service.their_clients")
    return any(_folded(r.get("client_name")) == _folded(name) for r in rows)


def prepare(firm_id: str, payload: dict, asker: dict) -> dict:
    """Judge a request when it is made and return what is STORED: who asks, by the server's own record, and what they asked for in their words."""
    if canonical_role(asker.get("role")) not in ("Partner", "Manager", "Executive", "Reviewer"):
        raise HTTPException(403, "Only a member of the firm's staff can ask for a client.")
    if _is_partner(asker):
        raise HTTPException(409, "You are a Partner, so every client of the firm is already open to you.")
    name = _plain(payload.get("client_name"), NAME_MAX)
    if len(name) < NAME_MIN:
        raise HTTPException(422, "Write the client's name.")
    access = payload.get("access") or "full"
    if access not in ACCESS:
        raise HTTPException(422, "Say whether you need to work on the client or only to look at it.")
    until = payload.get("until") or None
    problem = assignment_term.problem_with(until, ist_today())
    if problem:
        raise HTTPException(422, f"The day you need the client until cannot be before today ({day_text(ist_today())}).")
    member = user_repo.find_by_id(asker["id"], firm_id=firm_id) if asker.get("id") else None
    if member is None:
        raise HTTPException(403, "Only a member of the firm's staff can ask for a client.")
    if _already_theirs(firm_id, asker, name, access):
        raise HTTPException(409, f"{name} is already one of your clients. If it is not on your list, reload the page.")
    if any(_folded((r.get("payload") or {}).get("client_name")) == _folded(name)
           for r in approval_repo.pending_with_payload(firm_id, REQUEST_TYPE, "user_id", asker["id"])):
        raise HTTPException(409, "You have already asked for this client, and a Partner has not decided yet.")
    if not _partners(firm_id):
        raise HTTPException(409, "There is no active Partner to decide this request.")
    return {"user_id": asker["id"], "user_name": _name(asker), "user_email": asker.get("email"), "user_role": canonical_role(asker.get("role")),
            "client_name": name, "access": access, "until": until, "note": _plain(payload.get("note"), NOTE_MAX)}


def _partners(firm_id: str) -> list[dict]:
    return [m for m in user_repo.find_all(firm_id=firm_id)
            if canonical_role(m.get("role")) == "Partner" and m.get("is_active") is not False and m.get("id")]


def summary(payload: dict) -> str:
    how_long = f", until {day_text(payload['until'])}" if payload.get("until") else ""
    how = "to look at it only" if payload.get("access") == "read_only" else "to work on it"
    return f"{payload.get('user_name')} asks for the client \"{payload.get('client_name')}\" {how}{how_long}"


def check_decider(firm_id: str, request: dict, decider: dict) -> None:
    """Refuse, before anything is claimed, a decision by somebody who is not a Partner. A Partner has every client, so nobody decides their own."""
    if not _is_partner(decider):
        raise HTTPException(403, "Only a Partner can decide a request for a client.")


def choose(firm_id: str, request: dict, choice: dict, decider: dict) -> dict:
    """What the Partner gives, judged before the request is claimed: a client of the firm that can be assigned, a day that has not gone, and how."""
    if not choice.get("client_id"):
        raise HTTPException(422, "Choose the client to give.")
    client = client_repo.find_by_id(str(choice["client_id"]), firm_id=firm_id)
    if client is None or client.get("deleted_at"):
        raise HTTPException(404, "Client not found")
    if client.get("is_internal"):
        raise HTTPException(400, "The firm's internal practice client cannot be assigned to staff.")
    problem = assignment_term.problem_with(choice.get("ends_on"), ist_today())
    if problem:
        raise HTTPException(422, f"The last day cannot be before today ({day_text(ist_today())}).")
    if choice.get("access") not in ACCESS:
        raise HTTPException(422, "Say whether they may work on the client or only look at it.")
    return {"client_id": str(client["id"]), "client_name": client.get("client_name"), "ends_on": choice.get("ends_on"), "access": choice["access"]}


def execute(firm_id: str, payload: dict, decider: dict) -> dict:
    """The approved act: the assignment, as the Client Assignments screen makes it. A client they have already is given on the new terms."""
    given = payload["given"]
    member = user_repo.find_by_id(str(payload.get("user_id")), firm_id=firm_id)
    if member is None or member.get("is_active") is False:
        raise HTTPException(409, "The person who asked is no longer an active member of this firm, so nothing was given. Reject this request.")
    if _is_partner(member):
        raise HTTPException(409, f"{_name(member)} is a Partner now and has every client, so nothing was given. Reject this request.")
    user_id, client_id = str(member["id"]), given["client_id"]
    by = decider.get("id")
    assignment_repo.create(firm_id, user_id, client_id, given["ends_on"], given_by=by)
    if assignment_repo.set_last_day(firm_id, user_id, client_id, given["ends_on"], given_by=by) is None or \
            assignment_repo.set_access(firm_id, user_id, client_id, given["access"], given_by=by) is None:
        raise HTTPException(409, "The client could not be given, so the request is still waiting. Try again, or give it from Team, under Client Assignments.")
    return {"user_id": user_id, **given}


def audit_extra(request: dict, result: dict, decider: dict) -> dict:
    return {"target_user_id": result.get("user_id"), "client_id": result.get("client_id"), "ends_on": result.get("ends_on"), "access": result.get("access")}


def _notify(firm_id: str, user_id: Any, title: str, body: str, request: dict, *, client_id: Optional[str] = None, to: str = "/approvals") -> None:
    """One in-app notice. It never raises: a notice that could not be written does not undo what it is about."""
    if not user_id:
        return
    try:
        from repositories.notifications_repository import notifications_repo
        notifications_repo.create({
            "firm_id": firm_id, "user_id": user_id, "type": "status_changed", "severity": "info", "title": title, "body": body, "client_id": client_id,
            "action_url": to, "is_read": False, "is_archived": False,
            "metadata": {"approval_request_id": request.get("id"), "request_type": REQUEST_TYPE},
        })
    except Exception:  # noqa: BLE001 - reported, and the request or decision it describes stands
        logger.warning("client access request %s: a notice could not be written", request.get("id"), exc_info=True)


def after_create(firm_id: str, request: dict, asker: dict) -> None:
    """Tell the firm's Partners there is something to decide."""
    payload = request.get("payload") or {}
    note = f" Their note: {payload['note']}" if payload.get("note") else ""
    for partner in _partners(firm_id):
        _notify(firm_id, partner["id"], f"{payload.get('user_name')} asks for a client", f"{request.get('summary')}. Decide it in Approvals.{note}", request)


def _terms(given: Mapping[str, Any]) -> str:
    how_long = f" until {day_text(given['ends_on'])}" if given.get("ends_on") else ""
    return f"{how_long}. You can view it but not change anything in it" if given.get("access") == "read_only" else how_long


def after_approval(firm_id: str, request: dict, result: dict, decider: dict) -> None:
    """The record the Team screen's own save leaves against the client, and a word to the asker."""
    log_event(firm_id, "user_client_assignment", str(result.get("client_id")), "create",
              actor_id=decider.get("auth_user_id"), actor_email=decider.get("email"),
              new_data={"user_id": result.get("user_id"), "client_id": result.get("client_id"), "ends_on": result.get("ends_on"),
                        "access": result.get("access"), "by_client_request": request.get("id")})
    _notify(firm_id, result.get("user_id"), f"You have been given {result.get('client_name')}",
            f"{_name(decider)} gave you {result.get('client_name')}{_terms(result)}.", request, client_id=result.get("client_id"),
            to=f"/clients/{result.get('client_id')}")


def after_rejection(firm_id: str, request: dict, decider: dict, reason: Optional[str]) -> None:
    payload = request.get("payload") or {}
    why = f" Reason given: {_plain(reason, NOTE_MAX)}" if _plain(reason, NOTE_MAX) else ""
    _notify(firm_id, payload.get("user_id"), "Your request for a client was declined",
            f"{_name(decider)} declined your request for \"{payload.get('client_name')}\".{why}", request, to="/clients")


def shown_to(requests: list[dict], viewer: dict) -> list[dict]:
    """The approvals list as this person may read it: a request that names a client is the Partners' and its asker's."""
    if is_firmwide(viewer):
        return requests
    return [r for r in requests if r.get("request_type") != REQUEST_TYPE or r.get("requested_by") == viewer.get("id")]


def mine(firm_id: str, user: dict) -> list[dict]:
    """The caller's own requests for a client, newest first: what they asked, whether it is waiting, and what a Partner decided."""
    out = []
    for r in approval_repo.by_requester(firm_id, REQUEST_TYPE, user.get("id")):
        payload, result, status = r.get("payload") or {}, r.get("result") or {}, r.get("status")
        out.append({
            "id": r.get("id"), "client_name": payload.get("client_name"), "access": payload.get("access"), "until": payload.get("until"),
            "note": payload.get("note"), "status": status, "asked_at": r.get("created_at"), "decided_at": r.get("decided_at"),
            "reason": r.get("reason") if status == "rejected" else None,
            "given": ({k: result.get(k) for k in ("client_id", "client_name", "ends_on", "access")} if status == "approved" and result else None),
        })
    return out

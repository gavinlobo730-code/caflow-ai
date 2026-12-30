"""
Module 9.0 / M3 — client-assignment administration API.

Partner-administered (rbac assignment:write = Partner-only); Manager+ may read.
Creating/removing an assignment changes what the assigned user can discover,
view, search, be notified about, and provide as AI context (enforced by
core.authz). Every mutation is written to the audit_log.
"""
import os

from fastapi import APIRouter, Depends, HTTPException, Query
from typing import Literal

from pydantic import BaseModel

from models.common import api_response
from models.iso_date import OptionalIsoDate
from core.permissions import rbac
from core.authz import assert_client_access, effective_client_ids
from core.ist_clock import ist_today
from domain.identity import assignment_term
from repositories.assignment_repository import assignment_repo
from repositories.client_repository import client_repo
from repositories.user_repository import user_repo
from services import staff_team_service
from services.audit_service import log_event

router = APIRouter(prefix="/api/assignments", tags=["assignments"])

_USE_MOCK = not os.environ.get("SUPABASE_URL")


class AssignmentBody(BaseModel):
    user_id: str
    client_id: str
    #: The last day the member has the client, included; left out or null, there is no end (POST-B-043, migration 1000).
    ends_on: OptionalIsoDate = None


class LastDayBody(BaseModel):
    user_id: str
    client_id: str
    #: The new last day, or null for no end. Named every time: a request that forgot it would clear the end by accident.
    ends_on: OptionalIsoDate


class AccessBody(BaseModel):
    user_id: str
    client_id: str
    #: 'read_only': the member reads the client and changes nothing in it (POST-B-345, migration 797). 'full': as an assignment gives.
    access: Literal["full", "read_only"]


class BulkAssignmentBody(BaseModel):
    user_id: str
    client_ids: list[str]
    ends_on: OptionalIsoDate = None


def _refuse_a_day_that_has_gone(ends_on: "str | None") -> None:
    problem = assignment_term.problem_with(ends_on, ist_today())
    if problem:
        raise HTTPException(status_code=422, detail=problem)


def _validate_user_in_firm(user_id: str, firm_id: str) -> None:
    """User must exist in the caller's firm (real DB only).

    Reads through `user_repo`, which is service-role scoped by firm_id.
    Reading `public.users` on the caller's own JWT instead hits
    `users_own_row_select` (migration 153), which shows a Partner only
    their OWN row — so this 404'd on every staff member but the caller,
    which meant a Partner could never assign a client to anybody else.
    """
    if _USE_MOCK:
        return
    if not user_repo.find_by_id(user_id, firm_id=firm_id):
        raise HTTPException(status_code=404, detail="User not found in firm")


def _validate_client_in_firm(client_id: str, firm_id: str) -> None:
    """Client must exist in the caller's firm and must not be the internal client.

    Deliberately does NOT carry the client-assignment check: it is a validator
    that would still exist with the check stripped out, so putting the guard
    here would let the scope sweep pass on its name alone. The callers below
    assert_client_access themselves."""
    client = client_repo.find_by_id(client_id, firm_id)
    if not client:
        raise HTTPException(status_code=404, detail="Client not found")
    if client.get("is_internal"):
        raise HTTPException(status_code=400,
                            detail="The firm's internal practice client cannot be assigned to staff.")


@router.post("")
def create_assignment(body: AssignmentBody, current_user: dict = Depends(rbac("assignment", "write"))):
    firm_id = current_user.get("firm_id")
    _refuse_a_day_that_has_gone(body.ends_on)
    _validate_user_in_firm(body.user_id, firm_id)
    _validate_client_in_firm(body.client_id, firm_id)
    # assignment:write is Partner-only (core/permissions.py) and the Partner is
    # the sole firm-wide role, so this can never deny a real caller today. It is
    # the fail-closed default for if assignment administration is ever opened to
    # Manager, where granting access to a client outside your own book is the
    # escalation Module 9 exists to prevent. Same convention as billing.py's
    # Partner-only routes and clients.py's delete_client.
    assert_client_access(current_user, body.client_id)
    row = assignment_repo.create(firm_id, body.user_id, body.client_id, body.ends_on, given_by=current_user.get("id"))
    log_event(firm_id, "user_client_assignment", body.client_id, "create",
              actor_id=current_user.get("auth_user_id"), actor_email=current_user.get("email"),
              new_data={"user_id": body.user_id, "client_id": body.client_id, "ends_on": row.get("ends_on")})
    return api_response(True, row)


@router.post("/bulk")
def create_bulk(body: BulkAssignmentBody, current_user: dict = Depends(rbac("assignment", "write"))):
    firm_id = current_user.get("firm_id")
    _refuse_a_day_that_has_gone(body.ends_on)
    _validate_user_in_firm(body.user_id, firm_id)
    created = []
    for cid in body.client_ids:
        _validate_client_in_firm(cid, firm_id)
        assert_client_access(current_user, cid)
        created.append(assignment_repo.create(firm_id, body.user_id, cid, body.ends_on, given_by=current_user.get("id")))
    log_event(firm_id, "user_client_assignment", body.user_id, "create",
              actor_id=current_user.get("auth_user_id"), actor_email=current_user.get("email"),
              new_data={"user_id": body.user_id, "client_ids": body.client_ids, "ends_on": body.ends_on})
    return api_response(True, {"created": created, "count": len(created)})


@router.delete("")
def remove_assignment(
    user_id: str = Query(...),
    client_id: str = Query(...),
    current_user: dict = Depends(rbac("assignment", "write")),
):
    firm_id = current_user.get("firm_id")
    assert_client_access(current_user, client_id)
    removed = assignment_repo.remove(firm_id, user_id, client_id)
    if not removed:
        # A refusal is an error status carrying its sentence (POST-A-033). The Team screen never read `success` on this
        # call, so a 200 refusal showed a removal that had not happened as done.
        raise HTTPException(status_code=404, detail="Assignment not found")
    log_event(firm_id, "user_client_assignment", client_id, "delete",
              actor_id=current_user.get("auth_user_id"), actor_email=current_user.get("email"),
              old_data={"user_id": user_id, "client_id": client_id})
    # The member may still have it through a team, which is changed on the Teams page (POST-B-043).
    through = any(str(t["client_id"]) == client_id for t in assignment_repo.through_teams(firm_id, user_id))
    return api_response(True, {"user_id": user_id, "client_id": client_id, "removed": True, "still_through_a_team": through,
                               "still_have_it": staff_team_service.given_on(firm_id, user_id, client_id)})


@router.patch("/access")
def set_assignment_access(body: AccessBody, current_user: dict = Depends(rbac("assignment", "write"))):
    """Make a member's access to one client read-only, or full again (POST-B-345, the owner's decision of 30-11-2026). A read-only member
    reads the client and changes nothing in it, and works on their other clients as before. Only an existing assignment can be changed,
    and a Partner, who sees every client, is never made read-only."""
    firm_id = current_user.get("firm_id")
    _validate_user_in_firm(body.user_id, firm_id)
    _validate_client_in_firm(body.client_id, firm_id)
    assert_client_access(current_user, body.client_id)
    member = None if _USE_MOCK else user_repo.find_by_id(body.user_id, firm_id=firm_id)
    if member and str(member.get("role") or "") == "Partner":
        raise HTTPException(status_code=422, detail="A Partner sees every client, so a Partner's access cannot be made read-only.")
    was = "read_only" if body.client_id in assignment_repo.read_only_for_user(firm_id, body.user_id) else "full"
    row = assignment_repo.set_access(firm_id, body.user_id, body.client_id, body.access, given_by=current_user.get("id"))
    if row is None:
        raise HTTPException(status_code=404, detail="This member is not assigned to this client. Assign the client to them first; "
                                                    "then their access to it can be made read-only.")
    log_event(firm_id, "user_client_assignment", body.client_id, "access",
              actor_id=current_user.get("auth_user_id"), actor_email=current_user.get("email"),
              old_data={"user_id": body.user_id, "access": was}, new_data={"user_id": body.user_id, "access": body.access})
    return api_response(True, {"user_id": body.user_id, "client_id": body.client_id, "access": body.access,
                               "still_have_it": staff_team_service.given_on(firm_id, body.user_id, body.client_id)})


@router.patch("/last-day")
def set_assignment_last_day(body: LastDayBody, current_user: dict = Depends(rbac("assignment", "write"))):
    """Write, move or clear the last day a member has a client (POST-B-043, the owner's decision of 1-12-2026). The day is included, and from the day
    after the client is not theirs, with nobody having to remember. An assignment that has already ended is given again by a later day or none.
    A Partner sees every client, so there is nothing to end."""
    firm_id = current_user.get("firm_id")
    _refuse_a_day_that_has_gone(body.ends_on)
    _validate_user_in_firm(body.user_id, firm_id)
    _validate_client_in_firm(body.client_id, firm_id)
    assert_client_access(current_user, body.client_id)
    member = None if _USE_MOCK else user_repo.find_by_id(body.user_id, firm_id=firm_id)
    if member and str(member.get("role") or "") == "Partner":
        raise HTTPException(status_code=422, detail="A Partner sees every client, so a Partner's access has no last day.")
    was = next((t.get("ends_on") for t in assignment_repo.terms_for_user(firm_id, body.user_id) if t.get("client_id") == body.client_id), None)
    row = assignment_repo.set_last_day(firm_id, body.user_id, body.client_id, body.ends_on, given_by=current_user.get("id"))
    if row is None:
        raise HTTPException(status_code=404, detail="This member is not assigned to this client. Assign the client to them first; "
                                                    "then a last day can be set.")
    log_event(firm_id, "user_client_assignment", body.client_id, "last_day",
              actor_id=current_user.get("auth_user_id"), actor_email=current_user.get("email"),
              old_data={"user_id": body.user_id, "ends_on": was}, new_data={"user_id": body.user_id, "ends_on": body.ends_on})
    return api_response(True, {"user_id": body.user_id, "client_id": body.client_id, "ends_on": body.ends_on,
                               "still_have_it": staff_team_service.given_on(firm_id, body.user_id, body.client_id)})


@router.get("/clients/{client_id}")
def list_client_assignments(client_id: str, current_user: dict = Depends(rbac("assignment", "read"))):
    """User ids of everybody who has a client, by an assignment of their own or through a team.

    M2: assignment:read is Manager+, and this router mounts the MFA guard
    rather than the client guard, so nothing checked client_id before —
    a Manager could enumerate the staff roster of any client in the firm."""
    firm_id = current_user.get("firm_id")
    assert_client_access(current_user, client_id)
    return api_response(True, {"client_id": client_id, "user_ids": assignment_repo.list_for_client(firm_id, client_id)})


@router.get("/users/{user_id}")
def list_user_assignments(user_id: str, current_user: dict = Depends(rbac("assignment", "read"))):
    """Client ids assigned to a user, narrowed to the caller's own book.

    M2: this endpoint is addressed by a STAFF user_id, so there is no
    client_id for assert_client_access to gate — and assignment:read is
    Manager+ while only the Partner is firm-wide (core.authz's M3 decision).
    Unnarrowed, a Manager could pass any colleague's user_id and read back
    that person's entire client book, which is precisely the "one manager
    cannot see another manager's book" goal Module 9 is built around.
    effective_client_ids returns None for the Partner, who still sees the
    full list."""
    firm_id = current_user.get("firm_id")
    eff = effective_client_ids(current_user)
    terms = [t for t in assignment_repo.terms_for_user(firm_id, user_id) if eff is None or str(t["client_id"]) in eff]
    live = assignment_term.live_rows(terms, ist_today())
    team = [t for t in assignment_repo.through_teams(firm_id, user_id) if eff is None or str(t["client_id"]) in eff]
    ended = sorted((t for t in terms if t not in live), key=lambda t: (str(t["ends_on"]), str(t["client_id"])), reverse=True)
    return api_response(True, {
        "user_id": user_id, "client_ids": [t["client_id"] for t in live],
        "read_only_client_ids": [t["client_id"] for t in live if t.get("access") == "read_only"],
        # The last day of each one that has one, and the ones that have ended, the latest first.
        "last_days": {t["client_id"]: str(t["ends_on"])[:10] for t in live if t.get("ends_on")},
        # Clients they have through a team and not by an assignment of their own (POST-B-043): changed on the Teams page, not here.
        "through_teams": [{"client_id": t["client_id"], "ends_on": str(t["ends_on"])[:10] if t.get("ends_on") else None, "access": t.get("access") or "full"} for t in team],
        "ended": [{"client_id": t["client_id"], "ends_on": str(t["ends_on"])[:10], "access": t.get("access") or "full"} for t in ended],
    })

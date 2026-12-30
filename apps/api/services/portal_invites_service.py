"""Inviting several of a client's employees to the payslip portal at once (POST-B-153; decided 30-11-2026).

An invitation is `employee_portal_service.invite_employee`, one person at a time: a link that works once, sent by the server to the address on the employee's own record and shown to nobody.
This says who can be invited and does it for the ones chosen, and each person's outcome is their own: one address the mail service refuses stops nobody else's.

THE ADDRESS IS THE EMPLOYEE'S OWN RECORD AND IS NOT TYPED HERE. Somebody with none is said, and so is an address two people share: a sign-in opens one person's payslips, so the second to
use the link would take the portal from the first.
"""
from __future__ import annotations

from collections import Counter
from datetime import datetime, timezone
from typing import Any, Optional

from fastapi import HTTPException

from core.db_paging import fetch_all
from core.db_provider import privileged_for
from core.exceptions import refusal_sentence
from core.observability import capture_soft_failure
from services import employee_portal_service

#: As many as one request sends. A mail is a call to the mail service, so a long list is sent in several requests and the screen says how far it is.
MOST_AT_ONCE = 25

HAS_ACCESS, INVITED, LAPSED, NOT_INVITED = "has_access", "invited", "lapsed", "not_invited"
NO_ADDRESS = "There is no email address on the employee's record. Add it there first."
SHARED = "Another active employee has the same email address. Give each person an address of their own: a sign-in opens one person's payslips."
FAILED = "The invitation could not be made. Try this person again."


def _address(row: dict) -> str:
    return str(row.get("email") or "").strip().lower()


def _state(row: dict, now: datetime) -> str:
    if row.get("auth_user_id"):
        return HAS_ACCESS
    if not row.get("portal_invite_token_hash"):
        return NOT_INVITED
    until = row.get("portal_invite_expires_at")
    lapsed = not until or datetime.fromisoformat(str(until).replace("Z", "+00:00")) <= now
    return LAPSED if lapsed else INVITED


def who_can_be_invited(db: Any, firm_id: str, client_id: str) -> list[dict]:
    """The client's active employees, each with where their portal access stands and why they cannot be invited here, if they cannot. The link's stored form is never in it."""
    rows = fetch_all(lambda: privileged_for(db).table("payroll_employees").select(
        "id, name, department, email, auth_user_id, portal_invite_token_hash, portal_invite_expires_at, portal_invited_at")
        .eq("firm_id", firm_id).eq("client_id", client_id).eq("status", "active"), "id", label="portal_invites", strict=True)
    used, now = Counter(_address(r) for r in rows if _address(r)), datetime.now(timezone.utc)
    out = []
    for r in rows:
        state = _state(r, now)
        why = None if state == HAS_ACCESS else NO_ADDRESS if "@" not in _address(r) else SHARED if used[_address(r)] > 1 else None
        out.append({"employee_id": r["id"], "name": r.get("name"), "department": r.get("department"), "email": r.get("email"), "state": state,
                    "invited_at": r.get("portal_invited_at") if state in (INVITED, LAPSED) else None, "can_invite": state != HAS_ACCESS and why is None, "why_not": why})
    return sorted(out, key=lambda r: str(r["name"] or "").lower())


def invite_several(db: Any, *, firm_id: str, client_id: str, employee_ids: list[str], actor: Optional[dict]) -> list[dict]:
    """Invite each of these and say what became of each, in the order asked. An id that is not an active employee of this client is a 404 for the whole request, before any mail goes."""
    known = {str(p["employee_id"]): p for p in who_can_be_invited(db, firm_id, client_id)}
    if any(i not in known for i in employee_ids):
        raise HTTPException(status_code=404, detail="Employee not found")
    return [_invite_one(db, firm_id, known[i], actor) for i in employee_ids]


def _invite_one(db: Any, firm_id: str, person: dict, actor: Optional[dict]) -> dict:
    said = {"employee_id": person["employee_id"], "name": person["name"], "sent": False}
    if person["state"] == HAS_ACCESS:
        return {**said, "problem": "This employee already has portal access."}
    if person["why_not"]:
        return {**said, "problem": person["why_not"]}
    try:
        mail = employee_portal_service.invite_employee(firm_id, str(person["employee_id"]), str(person["email"]), actor=actor, db=db)["mail"]
    except HTTPException as refused:
        return {**said, "problem": refusal_sentence(refused)}
    except Exception as failed:   # one person's failure is said against their name and does not stop the rest
        capture_soft_failure(failed, operation="employee_portal.invite_several", firm_id=firm_id, employee_id=person["employee_id"])
        return {**said, "problem": FAILED}
    return {**said, "sent": bool(mail["sent"]), "problem": mail["problem"]}

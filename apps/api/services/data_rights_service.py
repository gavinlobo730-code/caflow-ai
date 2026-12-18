"""The firm's published data-rights notice, and a request a person makes about their data from a portal (POST-B-261, migration 849).

The register itself is `routers/data_protection`; this module holds what the staff screens and the portals reach: the
firm's notice (DPDP Rules 2025, rules 9 and 14, `domain/dpdp/rights_notice`) and the insert of a request into the register, so that a
portal and the staff screen write a request the same way and the rules a request must meet are asked once.

Both tables are the API's alone (migrations 800 and 849 grant the signed-in role nothing): every read and write below uses the
privileged client and names the firm from the caller's own principal, never from the request.
"""
from __future__ import annotations

from datetime import date, datetime
from typing import Optional
from uuid import uuid4

from fastapi import HTTPException

from core import db_provider
from core.ist_clock import ist_now, ist_today
from domain.dpdp import rights_notice
from services.audit_service import log_event

#: Mock mode's rows (no database), keyed by table. `routers/data_protection._MOCK` is this same dict.
MOCK: dict[str, list[dict]] = {"data_principal_requests": [], "personal_data_breaches": [], "data_rights_notices": []}

def read_notice(firm_id: str) -> Optional[dict]:
    """The firm's published notice, or None when it has published nothing."""
    db = db_provider.service_db_or_none()
    if db is None:
        return next((dict(r) for r in MOCK["data_rights_notices"] if r["firm_id"] == firm_id), None)
    # The columns and the row are written out where the query is, so the schema guard can read each name.
    rows = (db_provider.privileged_for(db).table("data_rights_notices")
            .select("firm_id, request_means, identifying_particulars, questions_contact, grievance_days, updated_by, updated_at")
            .eq("firm_id", firm_id).limit(1).execute().data) or []
    return rows[0] if rows else None


def save_notice(firm_id: str, user_id: Optional[str], *, means: str, particulars: Optional[str], contact: str,
                grievance_days: int) -> dict:
    """Write the firm's notice in place of the one before. The caller has already asked `rights_notice.notice_problem`."""
    row = {"firm_id": firm_id, "request_means": means.strip(), "identifying_particulars": (particulars or "").strip() or None,
           "questions_contact": contact.strip(), "grievance_days": int(grievance_days), "updated_by": user_id,
           "updated_at": ist_now().isoformat()}
    db = db_provider.service_db_or_none()
    if db is None:
        MOCK["data_rights_notices"][:] = [r for r in MOCK["data_rights_notices"] if r["firm_id"] != firm_id] + [dict(row)]
        return dict(row)
    made = (db_provider.privileged_for(db).table("data_rights_notices").upsert({
        "firm_id": row["firm_id"], "request_means": row["request_means"], "identifying_particulars": row["identifying_particulars"],
        "questions_contact": row["questions_contact"], "grievance_days": row["grievance_days"], "updated_by": row["updated_by"],
        "updated_at": row["updated_at"],
    }, on_conflict="firm_id").execute().data) or [row]
    return made[0]


def insert_request(row: dict) -> dict:
    """Insert one request into the firm's register. The caller has already asked the register's rules of the row."""
    db = db_provider.service_db_or_none()
    if db is None:
        MOCK["data_principal_requests"].append(dict(row))
        return dict(row)
    made = db_provider.privileged_for(db).table("data_principal_requests").insert({
        "id": row["id"], "firm_id": row["firm_id"], "client_id": row["client_id"], "kind": row["kind"],
        "requester_name": row["requester_name"], "requester_contact": row["requester_contact"], "about": row["about"],
        "received_on": row["received_on"], "respond_by": row["respond_by"], "status": row["status"],
        "raised_through": row.get("raised_through") or "firm",
        "created_by": row["created_by"], "updated_by": row["updated_by"],
    }).execute().data
    return (made or [row])[0]


def _as_date(value) -> Optional[date]:
    if value is None or isinstance(value, date) and not isinstance(value, datetime):
        return value
    return date.fromisoformat(str(value)[:10])


def request_problem(row: dict) -> Optional[str]:
    """The first thing wrong with a register row, in words, or None: its days, how it ended, and rule 14(3)'s ninety days for a
    grievance received from 13-05-2027. The staff screen and the portals ask the same rules."""
    today = ist_today()
    received = _as_date(row.get("received_on"))
    if received and received > today:
        return "The day the request was received cannot be after today."
    respond_by, closed_on = _as_date(row.get("respond_by")), _as_date(row.get("closed_on"))
    if received and respond_by and respond_by < received:
        return "The day to answer by cannot be before the day the request was received."
    if received and closed_on and closed_on < received:
        return "The day the request was closed cannot be before the day it was received."
    if closed_on and closed_on > today:
        return "The day the request was closed cannot be after today."
    status = row.get("status") or "open"
    outcome = (row.get("outcome") or "").strip()
    if status == "open" and (closed_on or outcome):
        return "An open request has no outcome and no closing day: choose how it ended to close it."
    if status != "open" and not closed_on:
        return "Give the day the request was closed."
    if status in ("answered", "refused") and not outcome:
        return "Say what the answer was, or why it was refused."
    return rights_notice.respond_by_problem(row.get("kind"), received, respond_by)


def new_request(*, firm_id: str, client_id: Optional[str], kind: str, name: str, contact: Optional[str], about: str,
                 received_on: date, respond_by: Optional[date], door: str, by: Optional[str]) -> tuple[dict, Optional[str]]:
    """A register row, with the answer-by day a grievance takes when none is given and the sentence saying where it came from.

    Only a grievance received on or after 13-05-2027 takes a day the firm did not give (rule 14(3)); every other request keeps the
    firm's own day, or none."""
    note = None
    if respond_by is None:
        notice = read_notice(firm_id)
        respond_by, note = rights_notice.default_respond_by(kind, received_on, (notice or {}).get("grievance_days"))
    row = {"id": str(uuid4()), "firm_id": firm_id, "client_id": client_id, "kind": kind, "requester_name": name.strip(),
           "requester_contact": (contact or "").strip() or None, "about": about.strip(), "received_on": received_on.isoformat(),
           "respond_by": respond_by.isoformat() if respond_by else None, "status": "open", "outcome": None, "closed_on": None,
           "raised_through": door, "created_by": by, "updated_by": by, "created_at": ist_now().isoformat(), "updated_at": ist_now().isoformat()}
    return row, note


def record_portal_request(principal: dict, *, door: str, kind: str, about: str) -> dict:
    """A request a person makes about their data on a portal, into the firm's register.

    WHO comes from the principal alone: the firm, the client (the person's company, or the employee's employer), the name and the sign-in
    address the request is answered at. It is received today (the Indian day) and recorded open. The audit log is told the kind and the
    door, never the person's words."""
    row, note = new_request(firm_id=principal["firm_id"], client_id=principal.get("client_id"), kind=kind,
                             name=(principal.get("name") or principal.get("email") or "").strip() or "A portal user",
                             contact=principal.get("email"), about=about, received_on=ist_today(), respond_by=None, door=door,
                             by=None)
    problem = request_problem(row)
    if problem:
        raise HTTPException(status_code=422, detail=problem)
    made = insert_request(row)
    log_event(principal["firm_id"], "data_principal_request", row["id"], "portal_request", actor_id=principal.get("auth_user_id"),
              actor_email=principal.get("email"), new_data={"kind": kind, "door": door, "client_id": row["client_id"]})
    return {"id": made.get("id", row["id"]), "kind": kind, "received_on": row["received_on"], "respond_by": row["respond_by"],
            "respond_by_note": note, "status": "open"}

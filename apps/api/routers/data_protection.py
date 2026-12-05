"""The data-protection registers: a person's requests about their data, breaches of personal data, and the record of processing
(POST-B-009, migration 800).

WHAT THE OWNER DECIDED (1-12-2026)
    A register of people's requests (access, correction, erasure and the rest) with their dates, a breach register, and a
    processing-record export, prepare-only and never claiming legal compliance.

WHAT IS NOT HERE, AND WHY
    No statutory clock. The days a request must be answered in and the hours a breach must be reported in come from the DPDP Rules
    2025, which this product has not read from their text; the owner's list (S2) keeps every clock, deadline and purge out until
    counsel supplies it. So the answer-by day is the firm's own, and a breach's three moments of telling are what the firm records.
    No notice or consent wording either: what a notice must say is a reading of the Act for counsel, not a template to guess.

WHO
    The firm's own `admin` pair (a Partner's to start with), for reading and writing alike: the registers name people who asked
    about their data. A row that names a client also asks the client's assignment. The rows are the API's alone (migration 800 grants
    the signed-in role nothing), written with the privileged client labelled with the person, who is also kept on the row.
"""
from __future__ import annotations

import csv
import io
from datetime import date, datetime
from typing import Literal, Optional
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import Response
from pydantic import BaseModel, Field

from core import db_provider
from core.authz import assert_client_access
from core.ist_clock import ist_now, ist_today
from core.permissions import rbac
from domain.dpdp import retention
from models.common import api_response
from services.audit_service import log_event

router = APIRouter(prefix="/api/data-protection", tags=["data_protection"])

RequestKind = Literal["access", "correction", "erasure", "grievance", "consent_withdrawn", "nomination"]
RequestStatus = Literal["open", "answered", "refused", "withdrawn"]
BreachStatus = Literal["open", "closed"]
MAX_PAGE = 200

#: Mock mode's rows (no database), keyed by table.
_MOCK: dict[str, list[dict]] = {"data_principal_requests": [], "personal_data_breaches": []}

NOT_FOUND_REQUEST = "That request is not in this firm's register."
NOT_FOUND_BREACH = "That breach is not in this firm's register."


class RequestIn(BaseModel):
    kind: RequestKind
    client_id: Optional[str] = None
    requester_name: str = Field(..., min_length=1, max_length=200)
    requester_contact: Optional[str] = Field(None, max_length=200)
    about: str = Field(..., min_length=1, max_length=2000)
    received_on: date
    respond_by: Optional[date] = None


class RequestChange(BaseModel):
    requester_contact: Optional[str] = Field(None, max_length=200)
    about: Optional[str] = Field(None, min_length=1, max_length=2000)
    respond_by: Optional[date] = None
    status: Optional[RequestStatus] = None
    outcome: Optional[str] = Field(None, max_length=2000)
    closed_on: Optional[date] = None


class BreachIn(BaseModel):
    client_id: Optional[str] = None
    discovered_at: datetime
    what_happened: str = Field(..., min_length=1, max_length=4000)
    data_affected: Optional[str] = Field(None, max_length=2000)
    people_affected: Optional[int] = Field(None, ge=0)
    notes: Optional[str] = Field(None, max_length=4000)


class BreachChange(BaseModel):
    what_happened: Optional[str] = Field(None, min_length=1, max_length=4000)
    data_affected: Optional[str] = Field(None, max_length=2000)
    people_affected: Optional[int] = Field(None, ge=0)
    board_intimated_at: Optional[datetime] = None
    people_intimated_at: Optional[datetime] = None
    certin_reported_at: Optional[datetime] = None
    status: Optional[BreachStatus] = None
    closed_on: Optional[date] = None
    notes: Optional[str] = Field(None, max_length=4000)


# ── the rules a row must meet, said in words before the database is asked ──────────────────────────────────────────────

def _request_problem(row: dict) -> Optional[str]:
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
    return None


def _breach_problem(row: dict) -> Optional[str]:
    now = ist_now()
    discovered = _as_moment(row.get("discovered_at"))
    if discovered and discovered > now:
        return "The moment the breach was discovered cannot be in the future."
    for key, words in (("board_intimated_at", "the Data Protection Board was told"), ("people_intimated_at", "the people affected were told"),
                       ("certin_reported_at", "CERT-In was told")):
        moment = _as_moment(row.get(key))
        if moment and discovered and moment < discovered:
            return f"The moment {words} cannot be before the breach was discovered."
        if moment and moment > now:
            return f"The moment {words} cannot be in the future."
    status, closed_on = row.get("status") or "open", _as_date(row.get("closed_on"))
    if status == "open" and closed_on:
        return "An open breach has no closing day: close it to give one."
    if status == "closed" and not closed_on:
        return "Give the day the breach was closed."
    if closed_on and closed_on > ist_today():
        return "The day the breach was closed cannot be after today."
    return None


def _as_date(value) -> Optional[date]:
    if value is None or isinstance(value, date) and not isinstance(value, datetime):
        return value
    return date.fromisoformat(str(value)[:10])


def _as_moment(value) -> Optional[datetime]:
    if value is None:
        return None
    moment = value if isinstance(value, datetime) else datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    return moment if moment.tzinfo else moment.astimezone()


def _jsonable(row: dict) -> dict:
    return {k: (v.isoformat() if isinstance(v, (date, datetime)) else v) for k, v in row.items()}


# ── reading and writing ─────────────────────────────────────────────────────────────────────────────────────────────

def _window(table: str, firm_id: str, *, status: Optional[str], order: str, limit: int, offset: int) -> tuple[list[dict], int]:
    db = db_provider.service_db_or_none()
    if db is None:
        rows = [r for r in _MOCK[table] if r["firm_id"] == firm_id and (status is None or r["status"] == status)]
        rows.sort(key=lambda r: (str(r.get(order) or ""), str(r["id"])), reverse=True)
        return rows[offset:offset + limit], len(rows)
    if table == "data_principal_requests":
        q = (db.table("data_principal_requests")
             .select("id, client_id, kind, requester_name, requester_contact, about, received_on, respond_by, status, outcome, "
                     "closed_on, created_by, updated_by, created_at, updated_at", count="exact")
             .eq("firm_id", firm_id))
    else:
        q = (db.table("personal_data_breaches")
             .select("id, client_id, discovered_at, what_happened, data_affected, people_affected, board_intimated_at, "
                     "people_intimated_at, certin_reported_at, status, closed_on, notes, created_by, updated_by, created_at, "
                     "updated_at", count="exact")
             .eq("firm_id", firm_id))
    if status:
        q = q.eq("status", status)
    # The sort column is written literally per table, so the check that every column the backend names exists can read it.
    q = q.order("received_on", desc=True) if table == "data_principal_requests" else q.order("discovered_at", desc=True)
    res = q.order("id").range(offset, offset + limit - 1).execute()
    return list(res.data or []), int(res.count or 0)


def _one(table: str, firm_id: str, row_id: str) -> Optional[dict]:
    db = db_provider.service_db_or_none()
    if db is None:
        return next((dict(r) for r in _MOCK[table] if r["id"] == row_id and r["firm_id"] == firm_id), None)
    if table == "data_principal_requests":
        rows = (db.table("data_principal_requests")
                .select("id, client_id, kind, received_on, respond_by, status, outcome, closed_on")
                .eq("firm_id", firm_id).eq("id", row_id).limit(1).execute().data) or []
    else:
        rows = (db.table("personal_data_breaches")
                .select("id, client_id, discovered_at, board_intimated_at, people_intimated_at, certin_reported_at, status, closed_on")
                .eq("firm_id", firm_id).eq("id", row_id).limit(1).execute().data) or []
    return rows[0] if rows else None


def _insert(table: str, row: dict) -> dict:
    db = db_provider.service_db_or_none()
    if db is None:
        _MOCK[table].append(dict(row))
        return dict(row)
    writer = db_provider.privileged_for(db)
    if table == "data_principal_requests":
        made = writer.table("data_principal_requests").insert({
            "id": row["id"], "firm_id": row["firm_id"], "client_id": row["client_id"], "kind": row["kind"],
            "requester_name": row["requester_name"], "requester_contact": row["requester_contact"], "about": row["about"],
            "received_on": row["received_on"], "respond_by": row["respond_by"], "status": row["status"],
            "created_by": row["created_by"], "updated_by": row["updated_by"],
        }).execute().data
    else:
        made = writer.table("personal_data_breaches").insert({
            "id": row["id"], "firm_id": row["firm_id"], "client_id": row["client_id"], "discovered_at": row["discovered_at"],
            "what_happened": row["what_happened"], "data_affected": row["data_affected"],
            "people_affected": row["people_affected"], "notes": row["notes"], "status": row["status"],
            "created_by": row["created_by"], "updated_by": row["updated_by"],
        }).execute().data
    return (made or [row])[0]


def _update(table: str, firm_id: str, row_id: str, change: dict) -> dict:
    db = db_provider.service_db_or_none()
    if db is None:
        for r in _MOCK[table]:
            if r["id"] == row_id and r["firm_id"] == firm_id:
                r.update(change)
                return dict(r)
        raise HTTPException(status_code=404, detail=NOT_FOUND_REQUEST if table == "data_principal_requests" else NOT_FOUND_BREACH)
    writer = db_provider.privileged_for(db)
    if table == "data_principal_requests":
        done = (writer.table("data_principal_requests").update(change).eq("firm_id", firm_id).eq("id", row_id).execute().data) or []
    else:
        done = (writer.table("personal_data_breaches").update(change).eq("firm_id", firm_id).eq("id", row_id).execute().data) or []
    if not done:
        raise HTTPException(status_code=404, detail=NOT_FOUND_REQUEST if table == "data_principal_requests" else NOT_FOUND_BREACH)
    return done[0]


def _audit(current_user: dict, entity_type: str, entity_id: str, action: str, facts: dict) -> None:
    """Who changed a register and what kind of change it was, in the firm's audit log. Never the requester's name, contact or what the
    request was about: the audit log is read more widely than the register, and the register keeps those on the row."""
    log_event(current_user["firm_id"], entity_type, entity_id, action, actor_id=current_user.get("auth_user_id"),
              actor_email=current_user.get("email"), new_data=facts)


def _now_iso() -> str:
    return ist_now().isoformat()


# ── the requests ─────────────────────────────────────────────────────────────────────────────────────────────────────

@router.get("/requests")
def list_requests(
    status: Optional[RequestStatus] = Query(None),
    limit: int = Query(50, ge=1, le=MAX_PAGE),
    offset: int = Query(0, ge=0),
    current_user: dict = Depends(rbac("firm", "admin")),
):
    """The firm's register of people's requests about their data, newest received first, as a window with its total."""
    rows, total = _window("data_principal_requests", current_user["firm_id"], status=status, order="received_on",
                          limit=limit, offset=offset)
    return api_response(True, {"rows": rows, "total": total, "returned": len(rows), "offset": offset, "limit": limit})


@router.post("/requests")
def record_request(body: RequestIn, current_user: dict = Depends(rbac("firm", "admin"))):
    """Record a request a person made about their data. The answer-by day is the firm's own; nothing is computed."""
    if body.client_id:
        assert_client_access(current_user, body.client_id)
    row = {"id": str(uuid4()), "firm_id": current_user["firm_id"], "client_id": body.client_id, "kind": body.kind,
           "requester_name": body.requester_name.strip(), "requester_contact": (body.requester_contact or "").strip() or None,
           "about": body.about.strip(), "received_on": body.received_on.isoformat(),
           "respond_by": body.respond_by.isoformat() if body.respond_by else None, "status": "open", "outcome": None,
           "closed_on": None, "created_by": current_user["id"], "updated_by": current_user["id"], "created_at": _now_iso(),
           "updated_at": _now_iso()}
    problem = _request_problem(row)
    if problem:
        raise HTTPException(status_code=422, detail=problem)
    made = _insert("data_principal_requests", row)
    _audit(current_user, "data_principal_request", row["id"], "create", {"kind": row["kind"], "client_id": row["client_id"]})
    return api_response(True, made)


@router.patch("/requests/{request_id}")
def change_request(request_id: str, body: RequestChange, current_user: dict = Depends(rbac("firm", "admin"))):
    """Change a request: its contact, what it is about, the day to answer by, or how it ended."""
    firm_id = current_user["firm_id"]
    found = _one("data_principal_requests", firm_id, request_id)
    if not found:
        raise HTTPException(status_code=404, detail=NOT_FOUND_REQUEST)
    if found.get("client_id"):
        assert_client_access(current_user, found["client_id"], detail=NOT_FOUND_REQUEST)
    change = _jsonable(body.model_dump(exclude_unset=True))
    if "outcome" in change and change["outcome"] is not None:
        change["outcome"] = change["outcome"].strip() or None
    merged = {**found, **change}
    problem = _request_problem(merged)
    if problem:
        raise HTTPException(status_code=422, detail=problem)
    change.update(updated_by=current_user["id"], updated_at=_now_iso())
    done = _update("data_principal_requests", firm_id, request_id, change)
    _audit(current_user, "data_principal_request", request_id, "update", {"status": merged.get("status"), "fields": sorted(change)})
    return api_response(True, done)


# ── the breaches ─────────────────────────────────────────────────────────────────────────────────────────────────────

@router.get("/breaches")
def list_breaches(
    status: Optional[BreachStatus] = Query(None),
    limit: int = Query(50, ge=1, le=MAX_PAGE),
    offset: int = Query(0, ge=0),
    current_user: dict = Depends(rbac("firm", "admin")),
):
    """The firm's breach register, newest discovered first, as a window with its total."""
    rows, total = _window("personal_data_breaches", current_user["firm_id"], status=status, order="discovered_at",
                          limit=limit, offset=offset)
    return api_response(True, {"rows": rows, "total": total, "returned": len(rows), "offset": offset, "limit": limit})


@router.post("/breaches")
def record_breach(body: BreachIn, current_user: dict = Depends(rbac("firm", "admin"))):
    """Record a breach of personal data. The moments of telling the Board, the people and CERT-In are added as they happen."""
    if body.client_id:
        assert_client_access(current_user, body.client_id)
    row = {"id": str(uuid4()), "firm_id": current_user["firm_id"], "client_id": body.client_id,
           "discovered_at": body.discovered_at.isoformat(), "what_happened": body.what_happened.strip(),
           "data_affected": (body.data_affected or "").strip() or None, "people_affected": body.people_affected,
           "board_intimated_at": None, "people_intimated_at": None, "certin_reported_at": None, "status": "open",
           "closed_on": None, "notes": (body.notes or "").strip() or None, "created_by": current_user["id"],
           "updated_by": current_user["id"], "created_at": _now_iso(), "updated_at": _now_iso()}
    problem = _breach_problem(row)
    if problem:
        raise HTTPException(status_code=422, detail=problem)
    made = _insert("personal_data_breaches", row)
    _audit(current_user, "personal_data_breach", row["id"], "create", {"client_id": row["client_id"]})
    return api_response(True, made)


@router.patch("/breaches/{breach_id}")
def change_breach(breach_id: str, body: BreachChange, current_user: dict = Depends(rbac("firm", "admin"))):
    """Change a breach: what happened, whom it affected, when each party was told, or close it."""
    firm_id = current_user["firm_id"]
    found = _one("personal_data_breaches", firm_id, breach_id)
    if not found:
        raise HTTPException(status_code=404, detail=NOT_FOUND_BREACH)
    if found.get("client_id"):
        assert_client_access(current_user, found["client_id"], detail=NOT_FOUND_BREACH)
    change = _jsonable(body.model_dump(exclude_unset=True))
    merged = {**found, **change}
    problem = _breach_problem(merged)
    if problem:
        raise HTTPException(status_code=422, detail=problem)
    change.update(updated_by=current_user["id"], updated_at=_now_iso())
    done = _update("personal_data_breaches", firm_id, breach_id, change)
    _audit(current_user, "personal_data_breach", breach_id, "update", {"status": merged.get("status"), "fields": sorted(change)})
    return api_response(True, done)


# ── the record of processing ─────────────────────────────────────────────────────────────────────────────────────────

@router.get("/processing-record.csv")
def processing_record(current_user: dict = Depends(rbac("firm", "admin"))):
    """What personal data the product holds, under which duty to keep it, and for how long: one line per category and duty, from
    the retention position the erasure refusals already use (`domain/dpdp/retention`). A period this product has not established
    is said so, never filled in."""
    out = io.StringIO()
    w = csv.writer(out)
    w.writerow(["category", "what it holds", "tables", "statute", "provision", "who must keep it", "period",
                "period established", "note"])
    for cat in retention.position():
        rules = cat.get("rules") or [{}]
        for rule in rules:
            w.writerow([cat.get("label"), cat.get("holds"), "; ".join(cat.get("tables") or []), rule.get("statute", ""),
                        rule.get("provision", ""), rule.get("duty_holder", ""), rule.get("period", ""),
                        "yes" if rule.get("period_established") else ("no" if rule else ""), rule.get("note", "")])
    return Response(content=out.getvalue(), media_type="text/csv",
                    headers={"Content-Disposition": f'attachment; filename="processing-record-{ist_today().isoformat()}.csv"'})

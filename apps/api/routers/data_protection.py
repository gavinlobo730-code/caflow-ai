"""The data-protection registers: a person's requests about their data, breaches of personal data, and the record of processing
(POST-B-009, migration 800).

WHAT THE OWNER DECIDED (1-12-2026)
    A register of people's requests (access, correction, erasure and the rest) with their dates, a breach register, and a
    processing-record export, prepare-only and never claiming legal compliance.

THE ONE CLOCK, AND WHAT THE FIRM PUBLISHES (POST-B-261, migration 849)
    The DPDP Rules 2025 were read from their text on 17 and 18-12-2026. They prescribe one period for answering: a GRIEVANCE, "within
    a reasonable period not exceeding ninety days" (rule 14(3)), in force from 13-05-2027 (rule 1(4)). So a grievance received on or
    after that day may not be given an answer-by day later than the ninetieth day after it, and one recorded with no day takes the
    firm's published period (or the ninetieth day, said so). Access, correction, erasure and nomination carry no period in the Act or
    the Rules, and their answer-by day stays the firm's own. The firm's notice (the means of making a request, the details that
    identify the person, the contact who answers questions, its grievance period) is `/notice`, in the firm's own words
    (`domain/dpdp/rights_notice`), and the portals show it; the client portal also takes a request. A breach's moments of telling are still what the firm records. No notice
    or consent wording is supplied: what a notice must say beyond rules 9 and 14 is a reading for counsel, not a template to guess.

WHO
    The firm's own `admin` pair (a Partner's to start with), for reading and writing alike: the registers name people who asked
    about their data. A row that names a client also asks the client's assignment. The rows are the API's alone (migration 800 grants
    the signed-in role nothing), written with the privileged client labelled with the person, who is also kept on the row.
"""
from __future__ import annotations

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
from domain.dpdp import rights_notice
from domain.spreadsheet_file import safe_writer
from models.common import api_response
from services import data_rights_service, person_answer_service
from services.audit_service import log_event

router = APIRouter(prefix="/api/data-protection", tags=["data_protection"])

RequestKind = Literal["access", "correction", "erasure", "grievance", "consent_withdrawn", "nomination"]
RequestStatus = Literal["open", "answered", "refused", "withdrawn"]
BreachStatus = Literal["open", "closed"]
MAX_PAGE = 200

#: Mock mode's rows (no database), keyed by table: the service's own dict, so a portal's request and the staff screen share it.
_MOCK: dict[str, list[dict]] = data_rights_service.MOCK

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


class NoticeIn(BaseModel):
    request_means: str = Field(..., min_length=1, max_length=rights_notice.MEANS_MAX)
    identifying_particulars: Optional[str] = Field(None, max_length=rights_notice.PARTICULARS_MAX)
    questions_contact: str = Field(..., min_length=1, max_length=rights_notice.CONTACT_MAX)
    grievance_days: int = Field(..., ge=1, le=rights_notice.MAX_GRIEVANCE_DAYS)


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
                     "closed_on, raised_through, created_by, updated_by, created_at, updated_at", count="exact")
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
                .select("id, client_id, kind, requester_name, requester_contact, received_on, respond_by, status, outcome, closed_on")
                .eq("firm_id", firm_id).eq("id", row_id).limit(1).execute().data) or []
    else:
        rows = (db.table("personal_data_breaches")
                .select("id, client_id, discovered_at, board_intimated_at, people_intimated_at, certin_reported_at, status, closed_on")
                .eq("firm_id", firm_id).eq("id", row_id).limit(1).execute().data) or []
    return rows[0] if rows else None


def _insert(table: str, row: dict) -> dict:
    if table == "data_principal_requests":
        return data_rights_service.insert_request(row)
    db = db_provider.service_db_or_none()
    if db is None:
        _MOCK[table].append(dict(row))
        return dict(row)
    made = db_provider.privileged_for(db).table("personal_data_breaches").insert({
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
    """Record a request a person made about their data. The answer-by day is the firm's own, except that a grievance received on or
    after 13-05-2027 may not be answered later than the ninetieth day and, given no day, takes the firm's published period."""
    if body.client_id:
        assert_client_access(current_user, body.client_id)
    row, note = data_rights_service.new_request(firm_id=current_user["firm_id"], client_id=body.client_id, kind=body.kind, name=body.requester_name,
                             contact=body.requester_contact, about=body.about, received_on=body.received_on,
                             respond_by=body.respond_by, door="firm", by=current_user["id"])
    problem = data_rights_service.request_problem(row)
    if problem:
        raise HTTPException(status_code=422, detail=problem)
    made = _insert("data_principal_requests", row)
    _audit(current_user, "data_principal_request", row["id"], "create", {"kind": row["kind"], "client_id": row["client_id"]})
    return api_response(True, {**made, "respond_by_note": note})


# ── the answer to "what do you hold about me?" (DPDP Act, section 11(1); POST-A-954) ──────────────────────────────────────
class PersonIn(BaseModel):
    kind: str = Field(min_length=1, max_length=40)
    id: str = Field(min_length=1, max_length=60)


class SharedWithIn(BaseModel):
    who: str = Field(min_length=2, max_length=200)
    what: str = Field(min_length=2, max_length=500)


class AnswerIn(BaseModel):
    """The records the firm says are the person."""
    people: list[PersonIn] = Field(min_length=1, max_length=50)


class AnswerLetterIn(AnswerIn):
    """And who the firm says each was shared with: the lines it ticked, and any it added in its own words."""
    ticked: list[str] = Field(default_factory=list, max_length=200)
    others: list[SharedWithIn] = Field(default_factory=list, max_length=30)


def _the_request(current_user: dict, request_id: str) -> dict:
    row = _one("data_principal_requests", current_user["firm_id"], request_id)
    if row is None:
        raise HTTPException(status_code=404, detail=NOT_FOUND_REQUEST)
    return row


@router.get("/requests/{request_id}/people")
def find_people(request_id: str, name: str = Query("", max_length=200), email: str = Query("", max_length=200), phone: str = Query("", max_length=40), pan: str = Query("", max_length=20),
                current_user: dict = Depends(rbac("firm", "admin"))):
    """The records that may be the person who asked, across every kind the caller may see. Which of them are is the firm's answer."""
    _the_request(current_user, request_id)
    return api_response(True, person_answer_service.people(current_user, {"name": name, "email": email, "phone": phone, "pan": pan},
                                                           route="/api/data-protection/requests/{request_id}/people"))


@router.post("/requests/{request_id}/answer")
def prepare_answer(request_id: str, body: AnswerIn, current_user: dict = Depends(rbac("firm", "admin"))):
    """What is held about the person in the records ticked, what is done with it, and who it may have been shared with, for the firm to confirm. Nothing is sent or stored."""
    row = _the_request(current_user, request_id)
    return api_response(True, person_answer_service.build(current_user, row, [p.model_dump() for p in body.people], route="/api/data-protection/requests/{request_id}/answer"))


@router.post("/requests/{request_id}/answer.pdf")
def answer_letter(request_id: str, body: AnswerLetterIn, current_user: dict = Depends(rbac("firm", "admin"))):
    """The answer as a letter for the firm to read and send. The request stays open until the firm records what it answered."""
    row = _the_request(current_user, request_id)
    pdf, filename = person_answer_service.letter(current_user, row, [p.model_dump() for p in body.people], body.ticked, [o.model_dump() for o in body.others],
                                                 route="/api/data-protection/requests/{request_id}/answer.pdf")
    _audit(current_user, "data_principal_request", request_id, "answer_prepared", {"records": [p.model_dump() for p in body.people]})
    return Response(content=pdf, media_type="application/pdf", headers={"Content-Disposition": f'attachment; filename="{filename}"'})


# ── what the firm publishes (DPDP Rules 2025, rules 9 and 14) ─────────────────────────────────────────────────────────────

def _notice_view(notice: Optional[dict]) -> dict:
    return {"notice": notice, "in_force_from": rights_notice.IN_FORCE_FROM.isoformat(),
            "in_force": ist_today() >= rights_notice.IN_FORCE_FROM, "max_grievance_days": rights_notice.MAX_GRIEVANCE_DAYS,
            "in_force_note": rights_notice.IN_FORCE_NOTE, "periods_note": rights_notice.ONLY_A_GRIEVANCE_HAS_A_PERIOD,
            "employee_portal_note": rights_notice.EMPLOYEE_FIDUCIARY_OPEN, "rule_9_note": rights_notice.RULE_9_IN_EVERY_RESPONSE}


@router.get("/notice")
def read_notice(current_user: dict = Depends(rbac("firm", "admin"))):
    """What the firm publishes about a person's data rights, or that it has published nothing, with what rules 9 and 14 ask."""
    return api_response(True, _notice_view(data_rights_service.read_notice(current_user["firm_id"])))


@router.put("/notice")
def save_notice(body: NoticeIn, current_user: dict = Depends(rbac("firm", "admin"))):
    """Publish the firm's notice in the firm's own words: how to make a request, the details that identify the person, who answers
    questions about the processing, and the days within which a grievance is answered (one to ninety, rule 14(3))."""
    problem = rights_notice.notice_problem(means=body.request_means, particulars=body.identifying_particulars,
                                           contact=body.questions_contact, grievance_days=body.grievance_days)
    if problem:
        raise HTTPException(status_code=422, detail=problem)
    saved = data_rights_service.save_notice(current_user["firm_id"], current_user["id"], means=body.request_means,
                                            particulars=body.identifying_particulars, contact=body.questions_contact,
                                            grievance_days=body.grievance_days)
    _audit(current_user, "data_rights_notice", current_user["firm_id"], "update", {"grievance_days": body.grievance_days})
    return api_response(True, _notice_view(saved))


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
    problem = data_rights_service.request_problem(merged)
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
    w = safe_writer(out)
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

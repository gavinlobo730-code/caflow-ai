"""Public proposal acceptance (client-facing, NO login): POST-A-201, first slice.

A prospect or client receives a link to a proposal and reads it, then accepts or declines it ONCE, without an account. The token in
the link IS the bearer credential; `proposals.sign_token` holds only its hash (`domain/engagement/sign_token`, migration 832), so a
presented token is hashed and looked up, and a stored value read from anywhere opens nothing. Every query is constrained to the one
proposal the token resolves to, and the answer is a client-safe projection (no ids, no token, no address, no internal notes).

The acceptance keeps the name typed, the explicit consent, the moment, the address our own proxy saw and the browser's description,
as an engagement letter's signing does. It is a CLIENT acceptance of a fee proposal; it files nothing anywhere. A proposal may offer
several prices, and the client accepts one of them. What follows: the engagement letter is DRAFTED for the CA to read and send, and
the firm is told (`services/proposal_follow_on_service.py` has the rest of the way, to the billing).

Registered in main.py WITHOUT the staff guard, like the engagement-letter signing page; rate-limited per address on the router.
"""
from __future__ import annotations

import logging
from datetime import date, datetime, timezone
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field

from core import db_provider
from core.authz import of_client
from core.client_ip import client_ip
from core.observability import capture_soft_failure
from core.ist_clock import ist_today
from domain.engagement import sign_token as token_form
from domain.practice import proposal_terms
from middleware.public_rate_limit import public_limit
from models.common import api_response
from routers.engagement_letters import write_letter_from_proposal
from services import proposal_follow_on_service

router = APIRouter(prefix="/api/public/proposals", tags=["proposal_public"], dependencies=[Depends(public_limit("esign"))])
_logger = logging.getLogger("caflow.proposal_public")

#: A proposal may be answered only while it is Sent and not past its validity.
_ACTIONABLE = {"Sent"}
MAX_NAME = 200
MAX_REASON = 2000


class AcceptBody(BaseModel):
    name: str
    consent: bool = False
    #: Which of the options is accepted; needed only where the proposal offers more than one.
    option_id: Optional[str] = Field(default=None, max_length=10)


class DeclineBody(BaseModel):
    reason: Optional[str] = None


def _mock_rows() -> list[dict]:
    from routers.lifecycle import _MOCK_PROPOSALS
    return _MOCK_PROPOSALS


def _load(token: str) -> dict:
    stored = token_form.lookup_value(token) if token and len(token) >= 20 else None
    if stored is None:
        raise HTTPException(status_code=404, detail="This proposal link is invalid or no longer works.")
    db = db_provider.service_db_or_none()
    if db is None:
        row = next((p for p in _mock_rows() if p.get("sign_token") == stored), None)
    else:
        try:
            rows = db.table("proposals").select("*").eq("sign_token", stored).limit(1).execute().data or []
        except Exception as exc:
            _logger.error("proposal token lookup failed: %s", exc)
            raise HTTPException(status_code=503, detail="Proposals cannot be opened just now. Please try again in a moment.") from exc
        row = rows[0] if rows else None
    if not row:
        raise HTTPException(status_code=404, detail="This proposal link is invalid or no longer works.")
    return row


def _expired(row: dict, today: Optional[date] = None) -> bool:
    """Past its valid-until day, reckoned as the Indian day (a proposal valid until 30 June may be accepted all of 30 June)."""
    raw = str(row.get("valid_until") or "")[:10]
    if not raw:
        return False
    try:
        return (today or ist_today()) > date.fromisoformat(raw)
    except ValueError:
        # a validity that cannot be read sets no limit; the proposal stays answerable, as one with no validity does
        return False


def _firm_name(firm_id) -> str:
    db = db_provider.service_db_or_none()
    if db is None or not firm_id:
        return "Your Chartered Accountant"
    rows = db.table("firms").select("name").eq("id", firm_id).limit(1).execute().data or []
    return (rows[0] if rows else {}).get("name") or "Your Chartered Accountant"


def _view(row: dict) -> dict:
    return {
        "proposal_no": row.get("proposal_no"),
        "title": row.get("title"),
        "scope_of_work": row.get("scope_of_work") or row.get("description"),
        "fee_paise": row.get("fee_paise") if row.get("fee_paise") is not None else row.get("total_value_paise"),
        # Each price with how often it is charged, in the words of the letter that follows (POST-A-201).
        "options": [{**o, "fee_words": proposal_terms.fee_words(o["fee_paise"], o["how_often"])} for o in proposal_terms.options_of(row)],
        "accepted_option": (row.get("accepted_option") or {}).get("id"),
        "gst_note": proposal_terms.GST_IS_ADDED,
        "valid_until": str(row.get("valid_until") or "")[:10] or None,
        "status": row.get("status"),
        "firm_name": _firm_name(row.get("firm_id")),
        "accepted_at": row.get("accepted_at"),
        "accepted_by_name": row.get("accepted_by_name"),
        "rejected_at": row.get("rejected_at"),
        "expired": _expired(row),
    }


def _answered_once(res) -> dict:
    """The row an answer was written to, or a refusal: the write asks the proposal is still Sent, so two answers cannot both land."""
    if not res.data:
        raise HTTPException(status_code=409, detail="This proposal has already been answered.")
    return res.data[0]


def _mock_answer(row: dict, values: dict) -> dict:
    if row.get("status") not in _ACTIONABLE:
        raise HTTPException(status_code=409, detail="This proposal has already been answered.")
    row.update(values)
    return row


def _write_acceptance(row: dict, now: str, name: str, ip: Optional[str], user_agent: Optional[str], offer: dict) -> dict:
    """Record the acceptance and what was accepted, only while the proposal is still Sent."""
    db = db_provider.service_db_or_none()
    if db is None:
        return _mock_answer(row, {"status": "Accepted", "accepted_at": now, "accepted_by_name": name, "accepted_ip": ip,
                                  "accepted_user_agent": user_agent, "updated_at": now, "accepted_option": offer, "fee_paise": offer["fee_paise"],
                                  "total_value_paise": offer["fee_paise"]})
    return _answered_once(of_client(db.table("proposals").update({
        "status": "Accepted", "accepted_at": now, "accepted_by_name": name, "accepted_ip": ip,
        "accepted_user_agent": user_agent, "updated_at": now, "accepted_option": offer, "fee_paise": offer["fee_paise"],
        "total_value_paise": offer["fee_paise"],
    }).eq("id", row["id"]).eq("firm_id", row["firm_id"]).eq("status", "Sent"), row.get("client_id")).execute())


def _write_decline(row: dict, now: str, reason: Optional[str]) -> dict:
    """Record the decline, only while the proposal is still Sent."""
    db = db_provider.service_db_or_none()
    if db is None:
        return _mock_answer(row, {"status": "Rejected", "rejected_at": now, "rejected_reason": reason, "updated_at": now})
    return _answered_once(of_client(db.table("proposals").update({
        "status": "Rejected", "rejected_at": now, "rejected_reason": reason, "updated_at": now,
    }).eq("id", row["id"]).eq("firm_id", row["firm_id"]).eq("status", "Sent"), row.get("client_id")).execute())


def _assert_answerable(row: dict) -> None:
    if row.get("status") not in _ACTIONABLE:
        raise HTTPException(status_code=409, detail="This proposal has already been answered.")
    if _expired(row):
        raise HTTPException(status_code=410, detail="This proposal is past the date it was valid until. Ask your CA for a fresh one.")


def _timeline(row: dict, title: str, text: str, severity: str) -> None:
    try:
        from services.timeline_service import timeline_service
        timeline_service.log(row.get("client_id") or "", "lifecycle", title, text, severity,
                             firm_id=row.get("firm_id"), entity_type="proposal", entity_id=row["id"])
    except Exception:                                            # noqa: BLE001
        _logger.exception("proposal %s: the timeline entry could not be written", row.get("id"))


def _audit(row: dict, action_status: str, new_data: dict, ip: Optional[str]) -> None:
    """The client's answer goes into the firm's audit log, as the engagement letter's does: nobody signed in made it, so the actor
    is the proposal's link (no auth id) and the channel and address are kept beside it."""
    try:
        from services.audit_service import log_event
        log_event(row["firm_id"], "proposal", row["id"], "status_change", actor_id=None, actor_email=None,
                  old_data={"status": "Sent"}, new_data={"status": action_status, **new_data},
                  metadata={"channel": "public_link", "ip": ip})
    except Exception as swallowed:                                # noqa: BLE001
        capture_soft_failure(swallowed, operation="proposal_answer.audit", firm_id=row.get("firm_id"), proposal_id=row.get("id"))


def _draft_the_letter(row: dict) -> None:
    """The engagement letter, drafted for the CA to read and send. The acceptance stands whether or not it could be: the Pipeline offers it again."""
    try:
        write_letter_from_proposal(row, {"auth_user_id": None, "email": None})
    except Exception as failed:                                   # noqa: BLE001
        capture_soft_failure(failed, operation="proposal_answer.draft_letter", firm_id=row.get("firm_id"), proposal_id=row.get("id"))


@router.get("/{token}")
def view_proposal(token: str):
    """Read the proposal. The first open is noted."""
    row = _load(token)
    if not row.get("viewed_at") and row.get("status") == "Sent":
        db = db_provider.service_db_or_none()
        now = datetime.now(timezone.utc).isoformat()
        if db is None:
            row["viewed_at"] = now
        else:
            of_client(db.table("proposals").update({"viewed_at": now}).eq("id", row["id"]).eq("firm_id", row["firm_id"]), row.get("client_id")).execute()
    return api_response(True, _view(row))


@router.post("/{token}/accept")
def accept_proposal(token: str, body: AcceptBody, request: Request):
    """Accept the proposal once: the name typed and the explicit consent are required."""
    row = _load(token)
    _assert_answerable(row)
    name = (body.name or "").strip()
    if not name or len(name) > MAX_NAME:
        raise HTTPException(status_code=422, detail="Type your full name to accept (at most 200 characters).")
    if not body.consent:
        raise HTTPException(status_code=422, detail="Tick the box to say you accept this proposal and its fee.")
    try:
        offer = proposal_terms.chosen(row, body.option_id)
    except proposal_terms.NotOffered as why:
        raise HTTPException(status_code=422, detail=str(why)) from why
    now = datetime.now(timezone.utc).isoformat()
    ip = client_ip(request)
    saved = _write_acceptance(row, now, name, ip, (request.headers.get("user-agent") or "")[:500] or None, offer)
    _audit(saved, "Accepted", {"accepted_by_name": name, "accepted_option": offer}, ip)
    _timeline(saved, "Proposal Accepted", f"Proposal {saved.get('proposal_no')} accepted online by {name}", "success")
    _draft_the_letter(saved)
    proposal_follow_on_service.tell_the_firm(saved, accepted=True)
    return api_response(True, _view(saved))


@router.post("/{token}/decline")
def decline_proposal(token: str, body: DeclineBody, request: Request):
    """Decline the proposal once, with an optional reason."""
    row = _load(token)
    _assert_answerable(row)
    reason = (body.reason or "").strip()[:MAX_REASON] or None
    now = datetime.now(timezone.utc).isoformat()
    saved = _write_decline(row, now, reason)
    _audit(saved, "Rejected", {"rejected_reason": reason}, client_ip(request))
    _timeline(saved, "Proposal Declined", f"Proposal {saved.get('proposal_no')} declined online", "warning")
    proposal_follow_on_service.tell_the_firm(saved, accepted=False)
    return api_response(True, _view(saved))

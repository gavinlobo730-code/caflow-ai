"""
Public engagement-letter signing (client-facing, NO login).

A prospect receives a tokenized link in their engagement-letter email and can
review and electronically accept (or decline) the letter without any account.
The unguessable token in the link IS the bearer credential; every endpoint is scoped
strictly to the single letter that token resolves to. The column `sign_token` holds
only its HASH since migration 790 (POST-B-021, `domain/engagement/sign_token`), so a
presented token is hashed and looked up, and a stored value read from anywhere opens
nothing.

Because there is no user JWT, these endpoints use the SERVICE-ROLE DB client
(RLS is bypassed) — so every query/update is constrained to the token's row and
the response exposes only a client-safe projection of the letter (never firm
internals, ids, or the audit trail).

Electronic acceptance (typed name + explicit consent + timestamp + IP) is a
valid contract under the Information Technology Act, 2000, Section 10A.
Engagement letters require no Digital Signature Certificate. This is CLIENT
acceptance only — it is never a government-portal submission, so it is exempt
from the "DO NOT AUTO-SUBMIT to a government portal" rule.

Registered in main.py WITHOUT the staff _CLIENT_GUARD (it is intentionally
public, like the hosted invoice payment link).
"""
import logging
from datetime import datetime, timezone
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel

from core.client_ip import client_ip, forwarded_for_evidence
from middleware.public_rate_limit import public_limit
from models.common import api_response
# Reuse the canonical helpers so the public path shares the same audit-event and
# forward-only lead-advance behaviour as the staff path.
from services.engagement_letter_records import _log_engagement_event, _advance_lead, _revert_lead
from core import db_provider
from core.authz import of_client
from core.db_provider import privileged_for
from domain.engagement import expiry
from domain.engagement import sign_token as sign_token_form
from core.observability import capture_soft_failure
from services import proposal_follow_on_service, workflow_events

# ops-30: every route on this router answers a stranger holding a link, and each is a round trip to
# Postgres. The limit is declared on the ROUTER so a route added here next year is covered by default.
# 120 a minute per address (middleware/public_rate_limit.py says why that is generous for a real signer,
# an office behind one address included, and useless for a loop). The token's 256 bits already make
# guessing impractical; this is about capacity and abuse, not access.
router = APIRouter(
    prefix="/api/public/engagement-letters",
    tags=["engagement_sign_public"],
    dependencies=[Depends(public_limit("esign"))],
)
_logger = logging.getLogger("caflow.engagement_sign_public")

# Statuses from which a recipient may still act on the letter.
_ACTIONABLE = {"Sent", "Viewed"}

# A letter "expiring 30 Jun" stays signable through all of 30 Jun, the Indian day (`domain/engagement/expiry`): comparing against UTC
# would expire it up to 5.5 hours early.


class _LookupError(Exception):
    """A real backend failure while resolving a sign token (NOT a missing token).

    Kept distinct from "token not found" so an infrastructure problem — e.g. the
    service_role missing a table grant, or a transport/DB error — is surfaced
    honestly as a 503 with the true cause logged, instead of being masked as a
    404 "invalid/expired" link. That masking is precisely what hid the original
    missing-grant root cause of this bug.
    """


class SignBody(BaseModel):
    signer_name: str
    consent: bool = False


class RejectBody(BaseModel):
    reason: Optional[str] = None


# Token is the credential; there is no user JWT, so use the service-role
# client and constrain every access to the token's row.
_db = db_provider.service_db


def _public_view(eng: dict, firm_name: str) -> dict:
    """Client-safe projection — only the letter the recipient was sent. Excludes
    firm/lead/client ids, the sign token, IP, and the audit trail."""
    return {
        "engagement_number": eng.get("engagement_number"),
        "title": eng.get("title"),
        "content": eng.get("content"),
        "status": eng.get("status"),
        "recipient_name": eng.get("recipient_name"),
        "firm_name": firm_name,
        "signed_at": eng.get("signed_at"),
        "signed_by_name": eng.get("signed_by_name"),
        "rejected_at": eng.get("rejected_at"),
        "expired": _is_expired(eng),
    }


def _load_by_token(db, token: str) -> Optional[dict]:
    """Resolve a live (non-deleted) engagement by its public sign token.

    Returns None when the token simply matches no live letter (caller → 404).
    Raises _LookupError on an ACTUAL backend failure (permission/transport/DB)
    so the caller can return a distinct 503 instead of a misleading
    "invalid or has expired" — the previous bare `except: return None` is what
    disguised the missing service_role grant as an invalid link.
    """
    # Cheap guard against trivially short/garbage tokens before hitting the DB. A value already in the stored (hashed) form is
    # refused outright: a hash read from anywhere must not be handed back as the token.
    if not token or len(token) < 20:
        return None
    stored = sign_token_form.lookup_value(token)
    if stored is None:
        return None
    try:
        res = (
            db.table("engagements")
            .select("*")
            .eq("sign_token", stored)
            .limit(1)
            .execute()
        )
    except Exception as exc:
        _logger.error("sign-token lookup failed (token_len=%s): %s", len(token or ""), exc)
        raise _LookupError(str(exc)) from exc
    rows = res.data or []
    eng = rows[0] if rows else None
    # A soft-deleted letter's link must not resolve.
    if eng and eng.get("is_deleted"):
        return None
    return eng


def _get_letter_or_http(db, token: str) -> dict:
    """Load the letter for a token or raise the correct HTTPException:
      * backend failure (_LookupError) → 503 (true cause already logged)
      * genuinely no match              → 404 (invalid/expired link)
    """
    try:
        eng = _load_by_token(db, token)
    except _LookupError as exc:
        raise HTTPException(
            status_code=503,
            detail="The signing service is temporarily unavailable. Please try again in a moment.",
        ) from exc
    if not eng:
        raise HTTPException(
            status_code=404,
            detail="This engagement letter link is invalid or has expired.",
        )
    return eng


def _is_expired(eng: dict) -> bool:
    """True when the letter is past its expiry_date (date-only, reckoned in IST).
    Letters with no expiry_date never expire. The rule is `domain/engagement/expiry`, the one the staff list uses."""
    return expiry.is_past_expiry(eng.get("expiry_date"))


def _firm_name(db, firm_id) -> str:
    if not firm_id:
        return "Your Chartered Accountant"
    try:
        r = db.table("firms").select("name").eq("id", firm_id).maybe_single().execute()
        return (r.data or {}).get("name") or "Your Chartered Accountant"
    except Exception:
        return "Your Chartered Accountant"


def _client_ip(request: Request) -> Optional[str]:
    """The address recorded beside the signature, as the last proxy we trust saw it.

    SECURITY-PRIVACY-25. This used to be X-Forwarded-For's first entry, which is
    the one the SIGNER (or anyone holding the link) writes, so the evidence stored
    next to an e-signature was whatever they chose to type. `core.client_ip`
    counts from the right, where our own proxies wrote; the raw chain is kept on
    the signing event as `forwarded_for` (see `sign_letter`) so the real client
    can still be reconstructed if the hop count turns out to be wrong for this
    host.
    """
    return client_ip(request)


def _actor(eng: dict) -> dict:
    """Synthetic actor for the reused staff helpers — the signer has no user id."""
    return {"auth_user_id": None, "email": eng.get("recipient_email")}


def _answer(db, eng: dict, changes: dict) -> None:
    """What the person holding the link did, written to their own letter while its link is still the one they hold."""
    of_client(privileged_for(db).table("engagements").update(changes).eq("id", eng["id"]).eq("firm_id", eng["firm_id"]).eq("sign_token", eng["sign_token"]), eng.get("client_id")).execute()


@router.get("/{token}")
def view_letter(token: str, request: Request):
    """Public: fetch the letter for review. First open advances Sent → Viewed."""
    db = _db()
    eng = _get_letter_or_http(db, token)

    if eng.get("status") == "Sent":
        now = datetime.now(timezone.utc).isoformat()
        try:
            _answer(db, eng, {"status": "Viewed", "viewed_at": now, "updated_at": now})
            eng["status"] = "Viewed"
            eng["viewed_at"] = now
            _log_engagement_event(db, eng["id"], eng["firm_id"], "viewed", None,
                                  {"channel": "public_link", "ip": _client_ip(request)})
        except Exception as e:
            _logger.warning("view_letter could not mark Viewed: %s", e)

    return api_response(True, _public_view(eng, _firm_name(db, eng.get("firm_id"))))


@router.post("/{token}/sign")
def sign_letter(token: str, body: SignBody, request: Request):
    """Public: record the recipient's electronic acceptance (typed name + consent)."""
    if not body.consent:
        raise HTTPException(status_code=422, detail="Please tick the consent box to accept the engagement.")
    if not body.signer_name or not body.signer_name.strip():
        raise HTTPException(status_code=422, detail="Please type your full name to sign.")

    db = _db()
    eng = _get_letter_or_http(db, token)

    status = eng.get("status")
    if status == "Signed":
        # Idempotent — already accepted; return the confirmed state.
        return api_response(True, _public_view(eng, _firm_name(db, eng.get("firm_id"))))
    if status not in _ACTIONABLE:
        raise HTTPException(status_code=409, detail=f"This letter can no longer be signed (current status: {status}).")
    # An expired letter must not be signable, even though it is still "Sent".
    if _is_expired(eng):
        raise HTTPException(status_code=409, detail="This engagement letter has expired. Please contact the firm to request a new copy.")

    now = datetime.now(timezone.utc).isoformat()
    update = {
        "status": "Signed",
        "signed_at": now,
        "updated_at": now,
        "signed_by_name": body.signer_name.strip()[:200],
        "signed_ip": _client_ip(request),
        "signed_user_agent": (request.headers.get("user-agent") or "")[:500],
    }
    try:
        _answer(db, eng, update)
    except HTTPException:
        raise
    except Exception as e:
        _logger.error("sign_letter update failed: %s", e)
        raise HTTPException(status_code=500, detail="Could not record your signature. Please try again.") from e
    eng.update(update)

    # `forwarded_for` is the chain AS RECEIVED and is UNVERIFIED — the left of it
    # is whatever the caller wrote. It is here so a human can reconstruct the real
    # client if TRUSTED_PROXY_HOPS is wrong for this host; `ip` is the decision.
    _log_engagement_event(db, eng["id"], eng["firm_id"], "signed", None,
                          {"signed_by_name": update["signed_by_name"],
                           "ip": update["signed_ip"], "channel": "public_link",
                           "forwarded_for": forwarded_for_evidence(request)})
    # Forward-only lead advance (never raises). The signer is the linked lead.
    _advance_lead(eng.get("lead_id"), eng["firm_id"], "Engagement Signed", _actor(eng))
    try:
        from services.audit_service import log_event
        log_event(eng["firm_id"], "engagement", eng["id"], "status_change",
                  actor_id=None, actor_email=eng.get("recipient_email"),
                  old_data={"status": status},
                  new_data={"status": "Signed", "signed_by_name": update["signed_by_name"]},
                  metadata={"channel": "public_link", "ip": update["signed_ip"]})
    except Exception as swallowed:
        capture_soft_failure(swallowed, operation="engagement_sign.audit", firm_id=eng.get("firm_id"), engagement_id=eng.get("id"))

    # A letter written from an accepted proposal starts what was agreed (POST-A-201). The practice reads what was done; the signer is told nothing of it.
    proposal_follow_on_service.start_work(eng["firm_id"], eng)
    workflow_events.engagement_signed(eng["firm_id"], eng)
    return api_response(True, _public_view(eng, _firm_name(db, eng.get("firm_id"))))


@router.post("/{token}/reject")
def reject_letter(token: str, body: RejectBody, request: Request):
    """Public: let the recipient decline the engagement."""
    db = _db()
    eng = _get_letter_or_http(db, token)

    status = eng.get("status")
    if status == "Rejected":
        return api_response(True, _public_view(eng, _firm_name(db, eng.get("firm_id"))))
    if status not in _ACTIONABLE:
        raise HTTPException(status_code=409, detail=f"This letter can no longer be declined (current status: {status}).")

    now = datetime.now(timezone.utc).isoformat()
    update = {"status": "Rejected", "rejected_at": now, "updated_at": now}
    if body.reason:
        update["rejection_notes"] = body.reason.strip()[:1000]
    try:
        _answer(db, eng, update)
    except HTTPException:
        raise
    except Exception as e:
        _logger.error("reject_letter update failed: %s", e)
        raise HTTPException(status_code=500, detail="Could not record your response. Please try again.") from e
    eng.update(update)

    _log_engagement_event(db, eng["id"], eng["firm_id"], "rejected", None,
                          {"reason": update.get("rejection_notes"),
                           "channel": "public_link", "ip": _client_ip(request)})
    # A declined letter must not orphan the lead — revert it to an active stage.
    _revert_lead(eng.get("lead_id"), eng["firm_id"], _actor(eng))
    return api_response(True, _public_view(eng, _firm_name(db, eng.get("firm_id"))))

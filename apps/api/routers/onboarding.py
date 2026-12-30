"""
Firm onboarding endpoints.
POST /api/onboarding/firm       — create firm + first Partner user (JWT-authenticated)
GET  /api/onboarding/status     — onboarding completeness + the first-run checklist (Partner/Manager only)
POST /api/onboarding/first-run/dismiss — the caller dismisses the first-run checklist for good (Partner/Manager only)
"""
import re
import logging
from datetime import datetime, timezone
from domain.firm import identity as firm_identity
from domain.gst.gstin import problem_with as gstin_problem
from domain.pan import pan_problem
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, EmailStr
from typing import Optional
from middleware.public_rate_limit import public_limit
from models.client import EntityType
from models.common import api_response
from core.supabase_client import get_service_supabase
from core.db_provider import privileged_for
from core.auth import _user_lookup_cache, get_jwt_user
from core.auth import mfa_guard
from core.permissions import rbac
from repositories.user_repository import user_repo

router = APIRouter(prefix="/api/onboarding", tags=["onboarding"])
_logger = logging.getLogger("caflow.onboarding")

# PAN validation (AAAAA9999A) — IT Act format
# GSTIN (CGST Act Section 25)
_GSTIN_RE = re.compile(r"^[0-9]{2}[A-Z]{5}[0-9]{4}[A-Z][1-9A-Z]Z[0-9A-Z]$")


class FirmCreate(BaseModel):
    firm_name: str
    firm_email: EmailStr          # maps to firms.email (NOT NULL)
    # PAN is optional at signup time (the signup form does not collect it). When
    # provided it is validated, de-duplicated, and used to provision the firm's
    # internal practice client. When absent the firm is created without a PAN and
    # the internal client is provisioned later (once PAN is set) via
    # POST /api/practice/provision.
    pan: Optional[str] = None
    gstin: Optional[str] = None
    phone: Optional[str] = None
    address: Optional[str] = None
    city: Optional[str] = None
    state: Optional[str] = None
    partner_name: str
    # The firm's own legal form. The same EntityType every client uses, so a form the database's CHECK would refuse is
    # refused HERE (422) and not swallowed below: a bad value used to make the practice client silently not exist.
    entity_type: Optional[EntityType] = None


@router.post("/firm", dependencies=[Depends(public_limit("signup"))])
def create_firm(
    body: FirmCreate,
    jwt_user: dict = Depends(get_jwt_user),
):
    """
    Create a new firm + first Partner user record.
    Requires a valid Supabase Auth JWT. The authenticated user becomes the Partner.
    Called immediately after Supabase Auth sign-up completes.
    """
    pan: Optional[str] = None
    if body.pan:
        pan = body.pan.upper()
        if pan_wrong := pan_problem(pan):
            raise HTTPException(status_code=400, detail=pan_wrong)

    if body.gstin:
        gstin = body.gstin.upper()
        # Shape AND check digit. A firm's own GSTIN goes on every invoice it
        # raises, so a transposition here is not caught later by anything —
        # it is simply wrong on every document from day one.
        problem = gstin_problem(gstin)
        if problem:
            raise HTTPException(status_code=400, detail=problem)
    else:
        gstin = None

    auth_user_id = jwt_user["auth_user_id"]
    db = get_service_supabase()

    # Prevent duplicate firm creation for same auth user
    existing_user = db.table("users").select("id, firm_id, deleted_at").eq("auth_user_id", auth_user_id).execute()
    if existing_user.data and not existing_user.data[0].get("deleted_at"):
        raise HTTPException(status_code=409, detail="This user already belongs to a firm")

    # Prevent duplicate PAN (only when a PAN was supplied)
    if pan:
        existing_pan = db.table("firms").select("id").eq("pan", pan).execute()
        if existing_pan.data:
            raise HTTPException(status_code=409, detail="A firm with this PAN already exists")

    # Insert firm — column names match live schema (name, email, pan, gstin, address, city, state)
    firm = db.table("firms").insert({
        "name": body.firm_name,          # firms.name (NOT NULL)
        "email": str(body.firm_email),   # firms.email (NOT NULL)
        "pan": pan,
        "gstin": gstin,
        "phone": body.phone,
        "address": body.address,         # firms.address (nullable)
        "city": body.city,
        "state": body.state,
    }).execute().data[0]

    firm_id = firm["id"]

    # Somebody REMOVED from another practice's team may start their own with the sign-in they have (POST-A-939): it leaves that practice's row,
    # which keeps their name, and the marks that ended their earlier sessions go with it.
    ended = user_repo.move_a_removed_members_sign_in(auth_user_id) if existing_user.data else {}

    # Create Partner user record linking auth user to this firm
    db.table("users").insert({
        "firm_id": firm_id,
        "auth_user_id": auth_user_id,
        "full_name": body.partner_name,
        "email": str(body.firm_email),
        "role": "Partner",
        "sessions_revoked_at": ended.get("sessions_revoked_at"),
    }).execute()
    _user_lookup_cache.pop(auth_user_id, None)

    # Batch 3.1: seed the firm-wide master Chart of Accounts (Migration-057
    # architecture; seeded with a NULL client column) so posting can always resolve its accounts.
    # Idempotent + non-fatal (re-runnable); firm creation must still succeed.
    try:
        from services.coa_seed_service import seed_firm_coa
        seed_firm_coa(firm_id)
    except Exception as e:  # pragma: no cover - defensive
        _logger.error("Firm CoA seeding failed for firm %s: %s", firm_id, e)

    # The six starter workflows, PAUSED: nothing starts until the firm switches one on (POST-A-200). Non-fatal, and the Workflows screen's Install puts in
    # whatever is missing later.
    try:
        from services import workflow_starters
        workflow_starters.install(firm_id, auth_user_id)
    except Exception as e:  # pragma: no cover - defensive
        _logger.error("Starter workflows could not be installed for firm %s: %s", firm_id, e)

    # Amendment v1.1: provision the firm-as-internal-client (idempotent). Reuses
    # the firm's own PAN/GSTIN. Non-fatal — firm creation must still succeed even
    # if provisioning is skipped (it can be re-run later via POST /api/practice/provision).
    try:
        from services.internal_client_service import provision as _provision_internal
        _provision_internal(
            firm_id, body.firm_name, pan,
            entity_type=(body.entity_type.value if body.entity_type else "Partnership"), gstin=gstin,
            state=body.state, actor_id=auth_user_id,
        )
    except Exception as e:  # pragma: no cover - defensive
        _logger.error("Internal-client provisioning failed for firm %s: %s", firm_id, e)

    # The sign-up link this practice was made from has done its job (POST-A-485): the mail can no longer sign anybody in. Never raises.
    from services import signup_link_service
    signup_link_service.forget(jwt_user.get("email"))

    return api_response(True, {"firm": firm, "message": "Firm created successfully"})


@router.post("/seed-coa")
def seed_coa(current_user: dict = Depends(rbac("accounting", "write"))):
    """Idempotently seed the firm-wide CANONICAL master CoA for the caller's firm
    (single source of truth: coa_seed_service.STANDARD_COA). Skips if the firm
    already has firm-wide accounts. This is the path the onboarding UI calls
    instead of inserting accounts directly from the browser (Phase 3.3A, Part E)."""
    firm_id = current_user.get("firm_id")
    if not firm_id:
        raise HTTPException(status_code=404, detail="No firm found for the current user.")
    from services.coa_seed_service import seed_firm_coa
    return api_response(True, seed_firm_coa(firm_id))


@router.get("/status", dependencies=[Depends(mfa_guard)])
def onboarding_status(
    current_user: dict = Depends(rbac("firm", "read")),
):
    """Onboarding completeness for the authenticated user's firm, and the FIRST-RUN
    CHECKLIST the dashboard renders (market_and_trust-16).

    `first_run` is `domain/onboarding/first_run.build` over the firm's own rows: a step is
    done when the data says so, nothing is stored, and so every Partner who signs in sees
    the same ticks. `checks`/`score`/`total` are the older summary, kept for any reader and
    now DERIVED FROM THE SAME FACTS as the checklist, so the two cannot disagree about
    whether a client has been added or a colleague invited."""
    firm_id = current_user["firm_id"]
    db = get_service_supabase()

    firm = db.table("firms").select("*").eq("id", firm_id).maybe_single().execute().data
    if not firm:
        raise HTTPException(status_code=404, detail="Firm not found")

    from services import first_run_service
    # The firm's own practice is the Partner's alone (guardrail G1): its steps are read and sent for a Partner only.
    first_run = first_run_service.first_run(firm_id, current_user.get("id"),
                                            for_partner=current_user.get("role") == "Partner")
    done = {s["id"]: s["done"] is True for s in first_run["steps"]}

    checks = {
        "firm_created": True,
        "gstin_configured": bool(firm_identity.gstin_of(firm)),
        "team_members_added": done["invite_colleague"],
        "first_client_added": done["first_client"],
    }
    score = sum(checks.values())
    return api_response(True, {"checks": checks, "score": score, "total": len(checks),
                               "first_run": first_run})


@router.post("/first-run/dismiss", dependencies=[Depends(mfa_guard)])
def dismiss_first_run(
    current_user: dict = Depends(rbac("identity", "write")),
):
    """The caller dismisses the dashboard's first-run checklist for good (POST-A-002, migration 557).

    It is a fact about the PERSON: only the caller's own `users` row is written, a second Partner who has not dismissed the card still
    sees it, and asking twice keeps the first stamp. It is `identity:write`, the permission every staff role holds to write its OWN record
    (the sign-in log is the other user of it), and not `firm:read`: a route that changes data is not satisfied by a read-level permission
    (test_write_requires_write_permission), and the card is shown to Partner and Manager only, so a role that is never shown it has
    nothing to dismiss and writes a flag nobody reads. A caller who is not staff is refused by the permission and nothing is written.
    The write is made by the server for the person, so the row-level edit log names them (`privileged_for`)."""
    firm_id, user_id = current_user["firm_id"], current_user.get("id")
    if not user_id:
        raise HTTPException(status_code=403, detail="Only a signed-in team member can dismiss this.")
    db = privileged_for(get_service_supabase())
    # Only a row that has not been dismissed is written, so the first stamp stays the stamp.
    db.table("users").update({"first_run_dismissed_at": datetime.now(timezone.utc).isoformat()}) \
        .eq("id", user_id).eq("firm_id", firm_id).is_("first_run_dismissed_at", "null").execute()
    rows = (db.table("users").select("first_run_dismissed_at")
            .eq("id", user_id).eq("firm_id", firm_id).limit(1).execute().data) or []
    stamp = rows[0].get("first_run_dismissed_at") if rows else None
    if stamp is None:
        # The write matched nothing and the row has no stamp: nothing was dismissed, and saying it was would be the lie.
        raise HTTPException(status_code=409, detail="Could not dismiss the checklist just now; nothing was changed. Try again.")
    return api_response(True, {"dismissed": True, "dismissed_at": stamp})

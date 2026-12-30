"""
Practice (firm-as-internal-client) router — Amendment v1.1 + Phase 3.3A.

Partner/Owner-only entry point for the firm's own internal client:
  • GET  /api/practice          — provisioning status (+ whether the firm has a PAN)
  • POST /api/practice/provision — idempotent activation (legacy firms included)
  • PATCH /api/practice/identity — Partner-only maintenance of PAN/GSTIN/state and the
                                   firm's own legal form (entity type)

Guardrail G1: every endpoint here is Partner-only (see the "practice" RBAC
resource). The internal client is excluded from all client-population surfaces
by Guardrail G2 (clients_external + repository/router exclusions).
"""
import os
import logging
from typing import Optional
from fastapi import APIRouter, Depends, HTTPException
from domain.firm import identity as firm_identity
from models.common import api_response
from models.client import EntityType, PracticeIdentityUpdate
from core.permissions import rbac
from core.validators import derive_state_code, validate_state_code
from services.internal_client_service import provision, get_internal_client_id
from core import db_provider
from core.observability import capture_soft_failure

router = APIRouter(prefix="/api/practice", tags=["practice"])
_logger = logging.getLogger("caflow.practice")
_USE_MOCK = not os.environ.get("SUPABASE_URL")


_db = db_provider.request_db


@router.get("")
def get_practice(current_user: dict = Depends(rbac("practice", "read"))):
    """Provisioning status for the firm's internal practice client. Surfaces
    whether the firm has a PAN so the UI can show an actionable message when
    provisioning is not yet possible (Part A2)."""
    firm_id = current_user.get("firm_id")
    internal_client_id = get_internal_client_id(firm_id)
    firm_has_pan = False
    # THE IDENTITY IS SERVED, NOT RE-TYPED — `domain/tds/deductor`'s shape.
    # `PATCH /identity` existed from Phase 3.3A and no screen called it, so the
    # practice client's own PAN and GSTIN were frozen at whatever provisioning
    # copied off the firm: a firm that corrected its GSTIN in Settings (which
    # writes `firms`, migration 399) left the client it raises its OWN fee
    # invoices from carrying the old one, and CGST Rule 46(a) puts the
    # supplier's GSTIN on every one of them. Always present, `None` where
    # nothing is provisioned — an absent key and a null key read the same to a
    # screen and are different bugs.
    identity: Optional[dict] = None
    if not _USE_MOCK and firm_id:
        firm = _db().table("firms").select("pan").eq("id", firm_id).maybe_single().execute().data
        firm_has_pan = bool(firm and firm.get("pan"))
        if internal_client_id:
            identity = (_db().table("clients")
                        .select("pan, gstin, state, state_code, entity_type")
                        .eq("id", internal_client_id).eq("firm_id", firm_id)
                        .eq("is_internal", True).maybe_single().execute().data)
    return api_response(True, {
        "internal_client_id": internal_client_id,
        "provisioned": bool(internal_client_id),
        "firm_has_pan": firm_has_pan,
        "can_provision": firm_has_pan and not internal_client_id,
        "identity": identity,
        # The legal forms the practice may be recorded as, in the model's order, so
        # the screen offers what `PATCH /identity` accepts and holds no list of its
        # own (the browser already has five copies of this list, each pinned from
        # Python; a sixth is the thing to avoid).
        "entity_types": [e.value for e in EntityType],
    })


@router.post("/provision")
def provision_practice(current_user: dict = Depends(rbac("practice", "write"))):
    """Idempotently provision the firm-as-internal-client using the firm's own
    PAN/GSTIN/state. The safe activation path for legacy firms created before
    provisioning existed (Part A1). Returns the internal client id and an
    actionable message when it could not be provisioned."""
    firm_id = current_user.get("firm_id")
    if _USE_MOCK:
        return api_response(True, {"internal_client_id": None, "provisioned": False,
                                   "message": "Provisioning is a no-op in mock mode."})
    # `gstin`, or gstin_of answers None — the same trap a narrow projection
    # sets for `is_opening` (see domain/accounting/opening_documents).
    # domain/firm/identity.COLUMNS is the list; it is spelled out here rather
    # than joined so both the schema check and this feature's own
    # narrow-projection guard can read it — see routers/firms.py.
    firm = (_db().table("firms")
            .select("name, pan, state, gstin")
            .eq("id", firm_id).maybe_single().execute().data)
    if not firm:
        raise HTTPException(status_code=404, detail="Firm not found")
    internal_client_id = provision(
        firm_id, firm.get("name") or "Practice", firm.get("pan"),
        gstin=firm_identity.gstin_of(firm), state=firm.get("state"),
        actor_id=current_user.get("auth_user_id"),
    )
    return api_response(True, {
        "internal_client_id": internal_client_id,
        "provisioned": bool(internal_client_id),
        "message": None if internal_client_id else
        "Could not provision — the firm has no valid PAN. Set the firm PAN (Settings) and retry.",
    })


@router.patch("/identity")
def update_practice_identity(
    body: PracticeIdentityUpdate,
    current_user: dict = Depends(rbac("practice", "write")),
):
    """Partner-only maintenance of the internal practice client's tax identity
    (PAN / GSTIN / state / state_code) and its legal form (entity_type) — the
    controlled path missing from the generic client update (Part B). Validation is
    enforced by the model; state_code is derived when omitted; the change is
    audit-logged.

    The legal form is here and not on the client screens because the practice client
    is left out of every client list (guardrail G2), so none of them can reach it.
    Provisioning records a Partnership, the commonest form for a CA firm, because
    sign-up does not ask; a firm that is something else says so here (POST-A-210)."""
    firm_id = current_user.get("firm_id")
    internal_client_id = get_internal_client_id(firm_id)
    if not internal_client_id:
        raise HTTPException(status_code=409, detail="No practice client provisioned yet. Provision it first.")
    if _USE_MOCK:
        return api_response(True, {"internal_client_id": internal_client_id, "updated": False,
                                   "message": "Identity update is a no-op in mock mode."})

    update: dict = {}
    if body.pan is not None:
        update["pan"] = body.pan
    if body.gstin is not None:
        update["gstin"] = body.gstin
    if body.state is not None:
        update["state"] = body.state
    if body.entity_type is not None:
        update["entity_type"] = body.entity_type.value
    # state_code: explicit (validated) → else derive from explicit/state/gstin.
    if body.state_code is not None:
        err = validate_state_code(body.state_code)
        if err:
            raise HTTPException(status_code=422, detail=err)
        update["state_code"] = body.state_code
    elif body.state is not None or body.gstin is not None:
        derived = derive_state_code(None, body.state, body.gstin)
        if derived:
            update["state_code"] = derived
    if not update:
        raise HTTPException(status_code=422, detail="No identity fields supplied.")

    db = _db()
    before = (db.table("clients").select("pan, gstin, state, state_code, entity_type")
              .eq("id", internal_client_id).eq("firm_id", firm_id)
              .eq("is_internal", True).maybe_single().execute().data)
    if not before:
        raise HTTPException(status_code=404, detail="Practice client not found.")

    db_provider.privileged_for(db).table("clients").update(update).eq("id", internal_client_id).eq("firm_id", firm_id).eq("is_internal", True).execute()

    try:
        from services.audit_service import log_event
        log_event(
            firm_id, "client", internal_client_id, "update",
            actor_id=current_user.get("auth_user_id"),
            old_data=before, new_data=update,
            metadata={"source": "practice_identity_update"},
        )
    except Exception as swallowed:
        capture_soft_failure(swallowed, operation="practice.identity_audit", firm_id=firm_id, client_id=internal_client_id)

    return api_response(True, {"internal_client_id": internal_client_id, "updated": True,
                               "fields": list(update.keys())})

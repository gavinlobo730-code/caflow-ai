from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from typing import Optional
from models.common import api_response
from core.permissions import rbac
from core.authz import filter_by_client, assert_client_access, can_access_client
from repositories.engagement_repository import engagement_repo
from repositories.client_repository import client_repo
from models.fy import OptionalFYLabel
from core import db_provider
from services import engagement_letter_link_service, named_row_ownership
from services.audit_service import audited
from models.iso_date import IsoDate, OptionalIsoDate, PatchIsoDate

router = APIRouter(prefix="/api/engagements", tags=["engagements"])


# ── WHICH PERMISSION GOVERNS A FEE ENGAGEMENT (G2) ────────────────────────────
#
# This router writes `fee_engagements`, whose rows carry `fee_paise` — what the
# practice charges that client. Two authorities answered differently and a whole
# tier apart:
#
#   core/permissions.py   billing:write     Partner only  ("exposes fee economics")
#   core/permissions.py   engagement:write  Manager+
#   migration 260         RLS on the table  Partner, and its comment cites billing
#   this router (before)  rbac("engagement", …)           Manager+
#
# It is `billing`. The row carries the fee and the matrix is Partner *because
# of* that; migration 260 read it the same way. The other reading would have
# meant loosening the database so a Manager may set fee economics, which is a
# widening nobody asked for.
#
# THIS REMOVES NOTHING ANYBODY CAN DO TODAY, which is what made it decidable
# rather than an owner question. Measured 24-09-2026: `apps/web` mentions
# `/api/engagements` NOWHERE — `lib/api/index.ts` had no `engagements`
# namespace, so all seven endpoints were unreachable from the browser — and the
# billing screen's own PostgREST insert was already refused for a Manager by
# migration 260's RESTRICTIVE policy (`USE_USER_JWT` is true in production, so
# RLS applies on both paths). No journey existed in which a Manager created a
# fee engagement.
#
# AND THE PER-PERSON GRID IS WHY THE TIER IS NOT THE LAST WORD. `rbac()`
# resolves migration 403's overrides, so a Partner who wants one Manager on
# billing grants that person `billing:write` on the Team screen. That is the
# control, and pointing this router at `engagement` was pointing the grid at
# the wrong checkbox for this row.
#
# `generate-obligations` keeps `compliance:write`: it writes compliance
# records, not fee economics.


# ── Client-assignment scope (M2) ──────────────────────────────────────────────
# The "guards the body, not the record" shape again: the list was narrowed and
# create checked its body, but every ROW-addressed endpoint checked only the
# firm — so any member could read, edit, soft-delete or transition any client's
# fee engagement, and generate statutory obligations into their compliance
# records. fee_engagements.client_id is NOT NULL (migration 014), and every
# handler already loads the row, so the guard reads what is in hand.

def _assert_engagement_scope(current_user: dict, engagement) -> dict:
    """Firm check + client check, one 404. Takes whatever find_by_id returned."""
    if not engagement or engagement.get("firm_id") != current_user.get("firm_id"):
        raise HTTPException(status_code=404, detail="Engagement not found")
    # Same detail as the branch above, not assert_client_access's generic
    # "Not found" — a distinct message would be an oracle for which ids exist.
    if not can_access_client(current_user, engagement.get("client_id")):
        raise HTTPException(status_code=404, detail="Engagement not found")
    return engagement


class EngagementCreate(BaseModel):
    client_id: str
    service_type: str
    fee_paise: int = Field(gt=0)
    billing_cycle: str
    start_date: IsoDate
    status: str = "Active"
    notes: Optional[str] = None
    # Phase 4.4 (Module A) — assignment chain + deadline (all optional, additive)
    assigned_to: Optional[str] = None
    reviewer_id: Optional[str] = None
    partner_id: Optional[str] = None
    due_date: OptionalIsoDate = None


class EngagementUpdate(BaseModel):
    client_id: Optional[str] = None
    service_type: Optional[str] = None
    fee_paise: Optional[int] = None
    billing_cycle: Optional[str] = None
    start_date: PatchIsoDate = None
    end_date: PatchIsoDate = None
    status: Optional[str] = None
    notes: Optional[str] = None
    assigned_to: Optional[str] = None
    reviewer_id: Optional[str] = None
    partner_id: Optional[str] = None
    due_date: PatchIsoDate = None


@router.get("")
def list_engagements(
    client_id: Optional[str] = None,
    status: Optional[str] = None,
    current_user: dict = Depends(rbac("billing", "read")),
):
    firm_id = current_user.get("firm_id")
    engagements = engagement_repo.find_all(
        firm_id=firm_id,
        client_id=client_id,
        status=status,
    )
    engagements = filter_by_client(current_user, engagements)  # M2/M5: assignment scope
    # Each with the signed letter it was made from and, in words, whether its fee has come to differ from the signed one (POST-B-332).
    engagements = engagement_letter_link_service.with_letters(firm_id, engagements, "fee_paise", "billing_cycle")
    return api_response(True, {"engagements": engagements, "total": len(engagements)})


@router.get("/budgets")
def list_engagement_budgets(
    client_id: Optional[str] = None,
    current_user: dict = Depends(rbac("billing", "read")),
):
    """Every engagement the caller can see with its budget, what of it is used and whether it has reached its alert level
    (domain/practice/engagement_budget.py). Use is worked out from the time entries on this read, never stored."""
    if client_id:
        assert_client_access(current_user, client_id)
    engagements = filter_by_client(current_user, engagement_repo.find_all(firm_id=current_user.get("firm_id"), client_id=client_id))
    from services import engagement_budget_service
    rows = engagement_budget_service.burns(current_user["firm_id"], engagements)
    return api_response(True, {"budgets": rows, "total": len(rows)})


@router.get("/{engagement_id}")
def get_engagement(
    engagement_id: str,
    current_user: dict = Depends(rbac("billing", "read")),
):
    engagement = _assert_engagement_scope(
        current_user, engagement_repo.find_by_id(engagement_id, firm_id=current_user["firm_id"]))
    return api_response(True, {"engagement": engagement})


@router.post("")
def create_engagement(
    body: EngagementCreate,
    current_user: dict = Depends(rbac("billing", "write")),
):
    from core.authz import assert_client_access
    assert_client_access(current_user, body.client_id)  # M6 #7: body client_id guard
    client = client_repo.find_by_id(body.client_id, current_user.get("firm_id"))
    if not client:
        raise HTTPException(status_code=404, detail="Client not found")

    firm_id = current_user.get("firm_id")
    if client.get("firm_id") != firm_id:
        raise HTTPException(status_code=404, detail="Client not found")
    # `assigned_to`, `reviewer_id` and `partner_id` are all bare uuids on `fee_engagements` (migration 108: the production guard snapshot holds
    # no key on any of them, only on the client and the firm), so nothing in the database asks about them and this check is the only one:
    # each named person is asked about here, before the row is written.
    # And each can open the client the engagement is for (POST-A-451): they do its work inside the client.
    _db = db_provider.request_db_or_none()
    named_row_ownership.member_is_the_firms(_db, firm_id, body.assigned_to)
    named_row_ownership.member_is_the_firms(_db, firm_id, body.reviewer_id)
    named_row_ownership.member_is_the_firms(_db, firm_id, body.partner_id)
    named_row_ownership.member_reaches_client(_db, firm_id, body.assigned_to, body.client_id)
    named_row_ownership.member_reaches_client(_db, firm_id, body.reviewer_id, body.client_id)
    named_row_ownership.member_reaches_client(_db, firm_id, body.partner_id, body.client_id)

    engagement = engagement_repo.create({
        **body.model_dump(),
        "firm_id": firm_id,
    })
    return api_response(True, {"engagement": engagement})


@router.patch("/{engagement_id}")
def update_engagement(
    engagement_id: str,
    body: EngagementUpdate,
    current_user: dict = Depends(rbac("billing", "write")),
):
    firm_id = current_user.get("firm_id")
    engagement = _assert_engagement_scope(
        current_user, engagement_repo.find_by_id(engagement_id, firm_id=current_user["firm_id"]))

    updates = {k: v for k, v in body.model_dump().items() if v is not None}

    if "fee_paise" in updates and updates["fee_paise"] <= 0:
        raise HTTPException(status_code=400, detail="fee_paise must be greater than 0")

    if "client_id" in updates:
        # Both ends: _assert_engagement_scope above checked the engagement
        # being edited; this checks the client it is being MOVED to. The old
        # firm-membership test let an assigned-scope caller push an engagement
        # into any client's book in the firm.
        assert_client_access(current_user, updates["client_id"])
        client = client_repo.find_by_id(updates["client_id"])
        if not client or client.get("firm_id") != firm_id:
            raise HTTPException(status_code=404, detail="Client not found")
        if updates["client_id"] != (engagement or {}).get("client_id"):
            # The letter it came from is the other client's: the link goes with the move, or the database refuses the edit (migration 880).
            updates["engagement_letter_id"] = None

    _db = db_provider.request_db_or_none()
    # POST-A-451: each person the engagement will name can open the client it will be for. A person carried over to a client moved in
    # is asked too, and a person newly named on the same client.
    named_row_ownership.member_is_the_firms(_db, firm_id, updates.get("assigned_to"))
    named_row_ownership.member_is_the_firms(_db, firm_id, updates.get("reviewer_id"))
    named_row_ownership.member_is_the_firms(_db, firm_id, updates.get("partner_id"))
    after_client = updates.get("client_id", (engagement or {}).get("client_id"))
    for column in ("assigned_to", "reviewer_id", "partner_id"):
        if column in updates or "client_id" in updates:
            named_row_ownership.member_reaches_client(
                _db, firm_id, updates.get(column, (engagement or {}).get(column)), after_client)

    updated = engagement_repo.update(engagement_id, updates, firm_id=current_user["firm_id"])
    return api_response(True, {"engagement": updated})


class EngagementBillableRateIn(BaseModel):
    # Whole paise; None CLEARS the override. 0 is a stated rate and NULL is not.
    billable_rate_paise: Optional[int] = None


@router.put("/{engagement_id}/billable-rate")
def set_engagement_billable_rate(
    engagement_id: str,
    body: EngagementBillableRateIn,
    current_user: dict = Depends(rbac("billing", "write")),
):
    """The billing-rate OVERRIDE for time recorded against this engagement
    (practice_management-11). Its own door rather than a field on PATCH because
    PATCH drops every null (`if v is not None`), so an override set once could
    never be taken off again."""
    engagement = _assert_engagement_scope(
        current_user, engagement_repo.find_by_id(engagement_id, firm_id=current_user["firm_id"]))
    from services import time_rates_service
    result = time_rates_service.set_engagement_rate(
        current_user["firm_id"], engagement["id"], body.billable_rate_paise)
    return api_response(True, result)


class EngagementBudgetIn(BaseModel):
    """POST-B-325. Each part is optional and None CLEARS it (its own door for the reason the billable rate has one: PATCH drops
    every null). Hours are sent as minutes and the fee in paise, both whole."""
    budget_minutes: Optional[int] = None
    budget_fee_paise: Optional[int] = None
    budget_alert_percent: Optional[int] = None


@router.put("/{engagement_id}/budget")
@audited("engagement", "set_budget")
def set_engagement_budget(
    engagement_id: str,
    body: EngagementBudgetIn,
    current_user: dict = Depends(rbac("billing", "write")),
):
    """Set or clear an engagement's hour budget, fee budget and alert level (POST-B-325)."""
    engagement = _assert_engagement_scope(current_user, engagement_repo.find_by_id(engagement_id, firm_id=current_user["firm_id"]))
    from services import engagement_budget_service
    result = engagement_budget_service.set_budget(
        current_user["firm_id"], engagement["id"], body.budget_minutes, body.budget_fee_paise, body.budget_alert_percent)
    return api_response(True, result)


@router.delete("/{engagement_id}")
def delete_engagement(
    engagement_id: str,
    current_user: dict = Depends(rbac("billing", "write")),
):
    _assert_engagement_scope(
        current_user, engagement_repo.find_by_id(engagement_id, firm_id=current_user["firm_id"]))

    updated = engagement_repo.update(engagement_id, {"status": "Inactive"}, firm_id=current_user["firm_id"])
    return api_response(True, {"engagement": updated})


@router.post("/{engagement_id}/generate-obligations")
def generate_engagement_obligations(
    engagement_id: str,
    financial_year: OptionalFYLabel = None,
    current_user: dict = Depends(rbac("compliance", "write")),
):
    """Generate the statutory compliance obligations this engagement implies for the
    given FY (idempotent; draft obligations only — no filing)."""
    firm_id = current_user.get("firm_id")
    # The engagement's scope (service and status), not its fees: this route is compliance:write, and the fee
    # columns are a Partner's (engagement_repo.find_scope says why this read is not the caller's own).
    engagement = _assert_engagement_scope(
        current_user, engagement_repo.find_scope_by_id(engagement_id, firm_id))
    from services import compliance_obligation_service as obligations
    fy = financial_year or obligations._current_fy()
    result = obligations.generate_for_engagement(firm_id, engagement, fy, actor=current_user)
    return api_response(True, {"financial_year": fy, **result})

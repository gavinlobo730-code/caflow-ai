"""
Health router — Client health scoring, overrides, alerts, and dashboard.

Phase 7: Unified Intelligence Layer — PracticeSync
Updated: Product Bible Chapter 16 — 7-dimension weighted health model.

Score dimensions and weights (Product Bible Chapter 16):
  compliance_health    25%  — Overdue returns (-25 each), late filings (-8), pending notices (-20)
  accounting_quality   20%  — Bank reconciliation age, unclosed periods, suspense balance
  work_progress        15%  — Overdue work items (by age), at-risk items
  document_health      15%  — Outstanding requests, missing required docs
  ai_risk_signals      10%  — Open critical insights (-20), open warnings (-10)
  open_notices         10%  — Per notice: -15 to -40 based on age and deadline proximity
  client_responsiveness 5%  — Portal login recency, average upload delay vs. baseline

Score bands (Product Bible):
  80–100  Healthy
  65–79   Good
  50–64   Needs Attention
  35–49   At Risk
  0–34    Critical

Hard overrides force Critical regardless of computed score (Product Bible Chapter 16):
  - Government notice with response deadline missed
  - Advance tax missed 2+ consecutive instalments
  - GSTR-3B overdue > 2 months
  - Income tax return overdue > 6 months
  - Bank reconciliation not done > 6 months
  - Open critical AI insight unacknowledged > 14 days

Integer arithmetic only — no float. Scores stored as integers 0–100.
Weighted contributions use integer paise-style scaling: score * weight_bp // 10000
  where weight_bp is the weight in basis points (e.g. 25% = 2500 bp).

CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT
"""
from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from typing import Optional
from datetime import datetime, timezone, date, timedelta
import uuid

from models.common import api_response
from core.permissions import rbac
from services.audit_service import audited
from core.authz import filter_by_client, assert_client_access, can_access_client, effective_client_ids
from services.timeline_service import timeline_service
from core.ist_clock import ist_today
from domain.health.scoring import DIMENSION_WEIGHTS_BP, DIMENSIONS
from domain.health.overrides import apply_overrides
from domain.practice.compliance_overdue import SETTLED, overdue_records
from core import db_provider
from core.db_provider import privileged_for
from domain.day_text import day_text
from domain import notices as notices_domain
from services.client_health_scoring import (
    capture_soft_failure, _ScoreIncomplete, _NothingToScore,
    _forget_a_score_made_of_nothing, _calculate_scores_or_say_a_read_was_lost, _bank_gap_db, _WARNING_SEVERITY, _columns_only, _expire_what_was_cached_from_the_scores, _trend_against_an_earlier_day, clients_to_score,
    recalculate_clients)

router = APIRouter(prefix="/api/health", tags=["health"])


# ─── In-memory mock stores ────────────────────────────────────────────────────

_db = db_provider.request_db


# ─── Pydantic Models ──────────────────────────────────────────────────────────

class OverrideIn(BaseModel):
    dimension: Optional[str] = None       # e.g. "compliance_health" or None for overall
    override_score: int                   # integer 0–100
    reason: str
    expires_at: Optional[str] = None


class AlertResolveIn(BaseModel):
    resolution_notes: Optional[str] = None


# ─── Hard override detection ─────────────────────────────────────────────────


# ─── Dimension score helpers ──────────────────────────────────────────────────


# ─── Manual overrides: fetch, and what must never reach a write ──────────────


# ─── Score calculation ────────────────────────────────────────────────────────


# ─── Dimension detail factors ─────────────────────────────────────────────────

def _dimension_detail_db(db, client_id: str, firm_id: str, dimension: str) -> list[dict]:
    """
    Real dimension detail factors from DB.
    Returns list of {label, impact, action_label, action_url}.
    """
    today = ist_today()
    factors: list[dict] = []

    if dimension == "compliance_health":
        # R3.13d: reads compliance_records (System A) — see _dim_compliance_health_db.
        try:
            # The one rule (POST-A-280), not the date alone: the unsettled obligations are read and `overdue_records` judges them.
            overdue = overdue_records((db.table("compliance_records").select("id, status, period_label, compliance_type, due_date")
                                       .eq("firm_id", firm_id).eq("client_id", client_id).is_("deleted_at", "null")
                                       .not_.in_("status", list(SETTLED)).execute().data or []), today)
            for t in overdue[:5]:
                label = t.get("period_label") or t.get("compliance_type") or "Return"
                factors.append({
                    # a hand-set Overdue may have no date, and then the label does not claim one
                    "label": f"{label} overdue" + (f" since {day_text(t['due_date'])}" if t.get("due_date") else ""),
                    "impact": -25,
                    "action_label": "File Now",
                    "action_url": f"/clients/{client_id}/compliance",
                })
        except Exception as exc:
            capture_soft_failure(exc, operation="health.dimension_detail_db.1", firm_id=firm_id, client_id=client_id)

        try:
            notices = db.table("government_notices").select("id, notice_type, section, issue_date").eq("firm_id", firm_id).eq("client_id", client_id).in_("status", ["open", "in_progress"]).execute().data or []
            for n in notices[:5]:
                factors.append({
                    "label": f"Waiting for a reply: {notices_domain.label(n)}",
                    "impact": -20,
                    "action_label": "Respond",
                    "action_url": f"/clients/{client_id}/compliance",
                })
        except Exception as exc:
            capture_soft_failure(exc, operation="health.dimension_detail_db.2", firm_id=firm_id, client_id=client_id)

    elif dimension == "accounting_quality":
        try:
            gap = _bank_gap_db(db, client_id, firm_id, today - timedelta(days=30))
            if gap:
                factors.append({
                    "label": f"Unreconciled bank transactions > 30 days old: {gap.sentence()}",
                    "impact": -30,
                    "action_label": "Reconcile",
                    "action_url": f"/clients/{client_id}/accounting",
                })
        except Exception as exc:
            capture_soft_failure(exc, operation="health.dimension_detail_db.3", firm_id=firm_id, client_id=client_id)

    elif dimension == "work_progress":
        try:
            overdue = db.table("tasks").select("id, title, due_date").eq("firm_id", firm_id).eq("client_id", client_id).eq("status", "in_progress").lt("due_date", today.isoformat()).execute().data or []
            for w in overdue[:5]:
                factors.append({
                    "label": f"{w.get('title', 'Work item')} overdue since {day_text(w.get('due_date'))}",
                    "impact": -15,
                    "action_label": "Update Status",
                    "action_url": f"/clients/{client_id}/tasks",
                })
        except Exception as exc:
            capture_soft_failure(exc, operation="health.dimension_detail_db.4", firm_id=firm_id, client_id=client_id)

    elif dimension == "document_health":
        try:
            # Two bugs on one line. `document_name` is not a column — the real
            # one is `title` — and the status filter was "Pending" while the
            # CHECK constraint only permits lowercase ('pending','fulfilled'),
            # so even with the column fixed this matched nothing.
            outstanding = privileged_for(db).table("document_requests").select("id, title, created_at").eq("firm_id", firm_id).eq("client_id", client_id).eq("status", "pending").execute().data or []
            for d in outstanding[:5]:
                factors.append({
                    "label": f"Outstanding request: {d.get('title', 'Document')}",
                    "impact": -15,
                    "action_label": "Send Reminder",
                    "action_url": f"/clients/{client_id}/documents",
                })
        except Exception as exc:
            capture_soft_failure(exc, operation="health.dimension_detail_db.5", firm_id=firm_id, client_id=client_id)

    elif dimension == "ai_risk_signals":
        try:
            critical = db.table("ai_insights").select("id, title, created_at").eq("firm_id", firm_id).eq("client_id", client_id).eq("severity", "critical").eq("status", "open").execute().data or []
            for i in critical[:5]:
                factors.append({
                    "label": i.get("title", "Critical AI insight"),
                    "impact": -20,
                    "action_label": "Acknowledge",
                    "action_url": f"/clients/{client_id}/ai-insights",
                })
        except Exception as exc:
            capture_soft_failure(exc, operation="health.dimension_detail_db.6", firm_id=firm_id, client_id=client_id)

        try:
            warnings = db.table("ai_insights").select("id, title").eq("firm_id", firm_id).eq("client_id", client_id).eq("severity", _WARNING_SEVERITY).eq("status", "open").execute().data or []
            for i in warnings[:5]:
                factors.append({
                    "label": i.get("title", "AI warning"),
                    "impact": -10,
                    "action_label": "Review",
                    "action_url": f"/clients/{client_id}/ai-insights",
                })
        except Exception as exc:
            capture_soft_failure(exc, operation="health.dimension_detail_db.7", firm_id=firm_id, client_id=client_id)

    elif dimension == "open_notices":
        try:
            notices = db.table("government_notices").select("id, notice_type, section, response_due_date").eq("firm_id", firm_id).eq("client_id", client_id).in_("status", ["open", "in_progress"]).execute().data or []
            for n in notices[:5]:
                deadline_str = n.get("response_due_date")
                if deadline_str:
                    try:
                        deadline = date.fromisoformat(deadline_str[:10])
                        days_left = (deadline - today).days
                        impact = -40 if days_left < 7 else (-25 if days_left <= 30 else -15)
                        label = f"{notices_domain.label(n)}: reply {'was due' if days_left < 0 else 'due'} {day_text(deadline)}"
                    except Exception:
                        impact = -15
                        label = notices_domain.label(n)
                else:
                    impact = -15
                    label = f"{notices_domain.label(n)}: no reply date recorded"
                factors.append({
                    "label": label,
                    "impact": impact,
                    "action_label": "Respond",
                    "action_url": f"/clients/{client_id}/compliance",
                })
        except Exception as exc:
            capture_soft_failure(exc, operation="health.dimension_detail_db.8", firm_id=firm_id, client_id=client_id)

    elif dimension == "client_responsiveness":
        try:
            cutoff_30 = (today - timedelta(days=30)).isoformat()
            login = db.table("client_portal_sessions").select("id").eq("firm_id", firm_id).eq("client_id", client_id).gte("created_at", cutoff_30).limit(1).execute().data or []
            if not login:
                factors.append({
                    "label": "No portal login in 30+ days",
                    "impact": -30,
                    "action_label": "Send Access Link",
                    "action_url": f"/clients/{client_id}/portal",
                })
        except Exception as exc:
            capture_soft_failure(exc, operation="health.dimension_detail_db.9", firm_id=firm_id, client_id=client_id)

        try:
            stale_cutoff = (today - timedelta(days=7)).isoformat()
            # The same two bugs the outstanding-requests query above carried,
            # a second time: `document_name` is not a column (it is `title`)
            # and the CHECK permits only lowercase 'pending'/'fulfilled', so
            # "Pending" matched nothing even once the name was right. Fixed
            # there and missed here because a one-off sweep found one and
            # stopped — which is why the check now runs in CI.
            stale = privileged_for(db).table("document_requests").select("id, title").eq("firm_id", firm_id).eq("client_id", client_id).eq("status", "pending").lt("created_at", stale_cutoff).execute().data or []
            for d in stale[:5]:
                factors.append({
                    "label": f"Document pending > 7 days: {d.get('title', 'Document')}",
                    "impact": -10,
                    "action_label": "Follow Up",
                    "action_url": f"/clients/{client_id}/documents",
                })
        except Exception as exc:
            capture_soft_failure(exc, operation="health.dimension_detail_db.10", firm_id=firm_id, client_id=client_id)

    return factors


# ─── Client health endpoints (Product Bible Chapter 16 API shape) ─────────────

@router.get("/clients/{client_id}")
def get_client_health(
    client_id: str,
    current_user: dict = Depends(rbac("client", "read")),
):
    """
    GET /api/health/clients/{client_id}
    Returns Product Bible Chapter 16 health shape with 7 dimensions and hard override.
    """
    assert_client_access(current_user, client_id)
    db = _db()
    # firm scope always comes from the authenticated caller — never a query
    # param (a caller-supplied firm_id here would let any authenticated user
    # read another firm's client health data; the scope must never be
    # client-controllable).
    effective_firm = current_user.get("firm_id", "")

    raw = db.table("health_scores").select("*").eq("client_id", client_id).eq("firm_id", effective_firm).limit(1).execute().data or []
    if not raw:
        # No score YET is not the same as no such client — assert_client_access
        # above already 404s a client this caller cannot see. A client that
        # exists but has never been calculated (every brand-new client, and the
        # internal practice client, which Guardrail G2 refuses to score at all)
        # answers 200 with data: null, so ClientTopBar's health-badge fetch on
        # every single client-workspace page load is not a 404 by construction
        # (sweep-accounting-hub-1-03, sweep-tds-mca-11).
        return api_response(True, None)
    row = raw[0]

    # Reconstruct dimension dict if not stored (backward compat)
    dimensions = row.get("dimensions") or {}
    if not dimensions:
        for k in DIMENSION_WEIGHTS_BP:
            legacy = row.get(f"{k}_score", 100)
            dimensions[k] = {
                "score":    legacy,
                "weight":   DIMENSION_WEIGHTS_BP[k],
                "weighted": (legacy * DIMENSION_WEIGHTS_BP[k]) // 10000,
            }

    return api_response(True, {
        "client_id":     client_id,
        "client_name":   row.get("client_name", "—"),
        "overall_score": row.get("overall_score", 0),
        "grade":         row.get("grade") or row.get("health_grade", "Critical"),
        "trend":         row.get("trend", "+0"),
        "dimensions":    dimensions,
        "hard_override": row.get("hard_override"),
        "hard_override_reason": row.get("hard_override_reason"),
        "is_critical":   bool(row.get("is_critical", False)),
        "is_at_risk":    bool(row.get("is_at_risk", False)),
        "last_calculated_at": row.get("last_calculated_at"),
    })


@router.get("/clients/{client_id}/dimension-detail")
def get_dimension_detail(
    client_id: str,
    dimension: str = Query(..., description="One of the 7 Product Bible dimensions"),
    current_user: dict = Depends(rbac("client", "read")),
):
    """
    GET /api/health/clients/{client_id}/dimension-detail?dimension=
    Returns list of factors dragging the given dimension down.
    Each factor: { label, impact, action_label, action_url }
    Powers the 'click to see detail' UI per Product Bible Chapter 16.
    """
    assert_client_access(current_user, client_id)
    valid_dims = set(DIMENSION_WEIGHTS_BP.keys())
    if dimension not in valid_dims:
        raise HTTPException(
            status_code=422,
            detail=f"dimension must be one of: {', '.join(sorted(valid_dims))}",
        )

    db = _db()
    # firm scope always comes from the authenticated caller — see get_client_health.
    effective_firm = current_user.get("firm_id", "")

    factors = _dimension_detail_db(db, client_id, effective_firm, dimension)
    return api_response(True, {
        "client_id": client_id,
        "dimension": dimension,
        "factors":   factors,
    })


# ─── Scores ───────────────────────────────────────────────────────────────────

@router.get("/scores")
def list_scores(
    is_critical: Optional[bool] = Query(None),
    is_at_risk: Optional[bool] = Query(None),
    current_user: dict = Depends(rbac("client", "read")),
):
    db = _db()

    q = db.table("health_scores").select("*").eq("firm_id", current_user["firm_id"])
    if is_critical is not None:
        q = q.eq("is_critical", is_critical)
    if is_at_risk is not None:
        q = q.eq("is_at_risk", is_at_risk)
    res = q.order("overall_score").execute()  # worst first (ascending)
    return api_response(True, filter_by_client(current_user, res.data or []))


@router.post("/scores/{client_id}/calculate")
def calculate_score(
    client_id: str,
    current_user: dict = Depends(rbac("client", "write")),
):
    """
    Calculate (or recalculate) health score for a client.
    Saves to health_scores (upsert) and inserts a health_score_history row.
    Logs timeline event if score changed.
    """
    # M2 audit finding: row-addressed by client_id with no guard at all — any
    # member of the firm could trigger a real write (health_scores upsert +
    # health_score_history insert + a timeline event) for a client they
    # aren't assigned to.
    assert_client_access(current_user, client_id)
    db = _db()
    firm_id = current_user["firm_id"]
    now = datetime.now(timezone.utc).isoformat()

    client = db.table("clients").select("id, client_name, is_internal").eq("id", client_id).eq("firm_id", firm_id).maybe_single().execute().data
    if not client:
        raise HTTPException(status_code=404, detail="Client not found")
    # Guardrail G2: Health scoring is not applicable to the internal practice client.
    if client.get("is_internal"):
        raise HTTPException(status_code=400, detail="Health scoring does not apply to the internal practice client.")

    try:
        scores = _calculate_scores_or_say_a_read_was_lost(db, client_id, firm_id)
    except _ScoreIncomplete as incomplete:
        # 503, not a stored score: part of what this client's score is made of could not be read just now, and a score computed
        # without it would be shown as a finding. The last stored score (if any) is untouched, and each lost read was reported.
        raise HTTPException(
            status_code=503,
            detail="This client's score could not be calculated just now because part of the data behind it could not be read. "
                   "The last score, if there is one, is unchanged. Try again in a moment.") from incomplete
    except _NothingToScore as nothing:
        # 409, not a stored score: there is nothing recorded for this client for a score to be made of, and the engine would have
        # called it healthy. A score it already had, made of nothing, is removed so that the screens stop showing it.
        removed = False
        try:
            removed = _forget_a_score_made_of_nothing(db, firm_id, client_id)
            if removed:
                _expire_what_was_cached_from_the_scores(firm_id)
        except Exception as exc:
            capture_soft_failure(exc, operation="health.forget_score_made_of_nothing", firm_id=firm_id, client_id=client_id)
        raise HTTPException(
            status_code=409,
            detail="This client has nothing recorded that the health score reads (returns or obligations, GSTR-3B or advance-tax "
                   "records, tasks, document requests, notices, bank lines, insights, overrides or portal visits), so there is "
                   "nothing to score yet. A score is calculated once something is recorded."
                   + (" The score it had, which was made of nothing, has been removed." if removed else "")) from nothing

    old_row = (db.table("health_scores").select("overall_score, id, last_calculated_at")
               .eq("client_id", client_id).eq("firm_id", firm_id).limit(1).execute().data)
    old_overall = (old_row[0]["overall_score"] if old_row else None)
    trend = _trend_against_an_earlier_day(db, firm_id, client_id, scores["overall_score"], old=old_row)
    if trend is not None:
        scores["trend"] = trend

    score_id = str(uuid.uuid4())
    upsert_payload = {
        "id":                 score_id,
        "client_id":          client_id,
        "firm_id":            firm_id,
        "last_calculated_at": now,
        "client_name":        client.get("client_name", ""),
        # `_columns_only` — the computed score now carries the override
        # working, which `health_scores` has no column for. See _NOT_COLUMNS.
        **_columns_only(scores),
    }

    # A plain upsert on the (firm_id, client_id) unique key is sufficient — the
    # insert/update fallback chain this used to have was silently swallowing
    # every exception and, on the update branch, returning the unpersisted
    # upsert_payload as if it had saved when zero rows matched (the very first
    # calculation for a client). A genuine write failure should surface, not lie.
    res = db.table("health_scores").upsert(upsert_payload, on_conflict="client_id,firm_id").execute()
    saved = (res.data or [upsert_payload])[0]

    # Insert history row
    try:
        db.table("health_score_history").insert({
            "id":           str(uuid.uuid4()),
            "firm_id":      firm_id,
            "client_id":    client_id,
            "overall_score": scores["overall_score"],
            "health_grade":  scores["health_grade"],
            "recorded_at":   now,
            "snapshot_data": {k: v for k, v in _columns_only(scores).items()
                              if not isinstance(v, dict)},
        }).execute()
    except Exception as exc:
        capture_soft_failure(exc, operation="health.calculate_score", client_id=client_id)

    if old_overall is not None and old_overall != scores["overall_score"]:
        timeline_service.log(
            client_id, "lifecycle", "Health Score Changed",
            f"Health score changed from {old_overall} to {scores['overall_score']} ({scores['grade']})",
            "warning" if scores["is_at_risk"] else "info",
            firm_id=firm_id,
            entity_type="health_score", entity_id=score_id,
            actor_id=current_user.get("auth_user_id"),
        )

    _expire_what_was_cached_from_the_scores(firm_id)
    return api_response(True, saved)


# ─── History ──────────────────────────────────────────────────────────────────


# ─── Overrides ────────────────────────────────────────────────────────────────

def _assert_override_scope(current_user: dict, override_id: str) -> dict:
    """Resolve a health_overrides row and 404 unless it belongs to the
    caller's firm and the caller may access its client.
    health_overrides.client_id is NOT NULL (migration 059)."""
    db = _db()
    firm_id = current_user["firm_id"]
    rows = db.table("health_overrides").select("*").eq("id", override_id).limit(1).execute().data
    row = rows[0] if rows else None
    if (not row or row.get("firm_id") != firm_id
            or not can_access_client(current_user, row.get("client_id"))):
        raise HTTPException(status_code=404, detail="Override not found")
    return row


def _annotate_overrides(rows: list[dict], dimension_scores: dict[str, int]) -> list[dict]:
    """Say, per recorded override, whether it is in force and if not why.

    THE SCREEN MUST NOT WORK THIS OUT. Until 25-09-2026 both health screens
    read `health_overrides` straight over PostgREST and rendered every
    `is_active` row under "Active overrides" — so one that lapsed in March was
    still presented as in force in September, and one naming a dimension the
    model does not have looked identical to one that was replacing a score.
    Whether an override applies is the same rule the calculation uses, and
    there is one of it.
    """
    outcome = apply_overrides(dimension_scores, rows, as_at=ist_today())
    applied = {a.override_id: a for a in outcome.applied}
    ignored = {i.override_id: i for i in outcome.ignored}
    out: list[dict] = []
    for row in rows:
        oid = row.get("id")
        hit = applied.get(oid)
        miss = ignored.get(oid)
        out.append({
            **row,
            "in_force": hit is not None,
            # Always present, null where the override IS in force — an absent
            # key and a null key read the same to a screen and are different
            # bugs (`domain/accounting/journal_source`'s discipline).
            "not_in_force_because": None if hit else (miss.why if miss else None),
            "explanation": None if hit else (miss.explanation if miss else None),
            "computed_score": hit.computed_score if hit else None,
        })
    return out


@router.get("/overrides")
def list_overrides(
    client_id: str = Query(...),
    current_user: dict = Depends(rbac("client", "read")),
):
    """The client's recorded overrides, each saying whether it is in force.

    `is_active` still filters at the query, because a WITHDRAWN override is
    history and the CA already saw it go; what this adds is the lapsed, the
    unscored and the dimension this model does not have, all of which are
    `is_active` and none of which is replacing anything.
    """
    assert_client_access(current_user, client_id)
    db = _db()

    firm_id = current_user["firm_id"]
    res = (db.table("health_overrides").select("*")
           .eq("firm_id", firm_id).eq("client_id", client_id)
           .eq("is_active", True).order("created_at", desc=True).execute())
    rows = res.data or []

    # The stored dimension scores, so the screen can show "48 → 90" rather than
    # a bare override figure. One keyed read; absent (no score calculated yet)
    # falls back to the same 100 `weighted_score` uses for a missing dimension.
    dims = {k: 100 for k in DIMENSIONS}
    try:
        # Written out rather than joined from DIMENSIONS, although the join
        # would be shorter: `tests/test_backend_columns_exist_pg.py` reads
        # every `.select()` as a STRING, so a projection reached through a
        # name is invisible to it — the trap `domain/firm/identity` records,
        # and its budget for unreadable projections is exact with no headroom.
        scored = (db.table("health_scores")
                  .select("compliance_health_score, accounting_quality_score, "
                          "work_progress_score, document_health_score, "
                          "ai_risk_signals_score, open_notices_score, "
                          "client_responsiveness_score")
                  .eq("firm_id", firm_id).eq("client_id", client_id)
                  .limit(1).execute().data or [])
        if scored:
            dims = {k: int(scored[0].get(f"{k}_score") or 100) for k in DIMENSIONS}
    except Exception as exc:
        capture_soft_failure(exc, operation="health.list_overrides.scores",
                             firm_id=firm_id, client_id=client_id)

    return api_response(True, _annotate_overrides(rows, dims))


@router.post("/recalculate-all")
def recalculate_all(
    current_user: dict = Depends(rbac("client", "write")),
):
    """Recalculate health scores for all clients in the firm — or, for an
    assignment-scoped caller (rbac("client","write") admits Manager, who is
    assignment-scoped under M3, not just Partner), every client they are
    actually assigned to. M2 audit finding: this write previously touched
    every client in the firm regardless of the caller's own assignment."""
    db = _db()
    firm_id = current_user["firm_id"]

    clients = clients_to_score(db, firm_id)
    eff = effective_client_ids(current_user)
    if eff is not None:
        clients = [c for c in clients if str(c["id"]) in eff]
    return api_response(True, recalculate_clients(db, firm_id, clients))


@router.post("/scores/{client_id}/override")
@audited("health_override", "create")
def create_override(
    client_id: str,
    data: OverrideIn,
    current_user: dict = Depends(rbac("client", "write")),
):
    # M2 audit finding: row-addressed by client_id with no guard at all — an
    # override can force a client's grade to anything (including masking a
    # real Critical status), and nothing checked the caller was assigned to
    # this client.
    assert_client_access(current_user, client_id)
    db = _db()
    firm_id = current_user["firm_id"]

    row = {
        "id":             str(uuid.uuid4()),
        "firm_id":        firm_id,
        "client_id":      client_id,
        "dimension":      data.dimension,
        "override_score": data.override_score,
        "reason":         data.reason,
        "expires_at":     data.expires_at,
        "is_active":      True,
        "override_by":    current_user.get("auth_user_id"),
    }

    db_row = {k: v for k, v in row.items() if k != "id"}
    res = privileged_for(db).table("health_overrides").insert(db_row).execute()
    return api_response(True, (res.data or [row])[0])


@router.delete("/overrides/{override_id}")
@audited("health_override", "delete")
def deactivate_override(
    override_id: str,
    current_user: dict = Depends(rbac("client", "write")),
):
    # M2 audit finding: row-addressed by override_id and firm-scoped only:
    # health_overrides.client_id
    # was never checked before deactivating.
    held = _assert_override_scope(current_user, override_id)
    db = _db()
    firm_id = current_user["firm_id"]

    privileged_for(db).table("health_overrides").update({
        "is_active": False,
    }).eq("id", override_id).eq("firm_id", firm_id).eq("client_id", held["client_id"]).execute()

    return api_response(True, {"override_id": override_id, "is_active": False})


# ─── Alerts ───────────────────────────────────────────────────────────────────

def _assert_alert_scope(current_user: dict, alert_id: str) -> dict:
    """Resolve a health_alerts row and 404 unless it belongs to the caller's
    firm and the caller may access its client.
    health_alerts.client_id is NOT NULL (migration 059)."""
    db = _db()
    firm_id = current_user["firm_id"]
    rows = db.table("health_alerts").select("*").eq("id", alert_id).limit(1).execute().data
    row = rows[0] if rows else None
    if (not row or row.get("firm_id") != firm_id
            or not can_access_client(current_user, row.get("client_id"))):
        raise HTTPException(status_code=404, detail="Alert not found")
    return row


@router.get("/alerts")
def list_alerts(
    client_id: Optional[str] = Query(None),
    severity: Optional[str] = Query(None),
    current_user: dict = Depends(rbac("client", "read")),
):
    if client_id:
        assert_client_access(current_user, client_id)
    db = _db()

    q = db.table("health_alerts").select("*").eq("firm_id", current_user["firm_id"]).eq("is_resolved", False)
    if client_id:
        q = q.eq("client_id", client_id)
    if severity:
        q = q.eq("severity", severity)
    res = q.order("created_at", desc=True).execute()
    return api_response(True, filter_by_client(current_user, res.data or []))


@router.post("/alerts/{alert_id}/resolve")
def resolve_alert(
    alert_id: str,
    data: AlertResolveIn,
    current_user: dict = Depends(rbac("client", "write")),
):
    # M2 audit finding: row-addressed by alert_id and firm-scoped only:
    # health_alerts.client_id was
    # never checked before resolving.
    _assert_alert_scope(current_user, alert_id)
    db = _db()
    firm_id = current_user["firm_id"]
    now = datetime.now(timezone.utc).isoformat()

    update = {
        "is_resolved":  True,
        "resolved_at":  now,
        "resolved_by":  current_user.get("auth_user_id"),
    }

    res = db.table("health_alerts").update(update).eq("id", alert_id).eq("firm_id", firm_id).execute()
    return api_response(True, (res.data or [{}])[0])


# ─── Dashboard ────────────────────────────────────────────────────────────────

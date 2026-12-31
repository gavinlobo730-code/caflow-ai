"""
Year End Engagements router — CRUD for year-end engagements with status transitions.
Status flow: draft → in_review → approved → locked
"""
import uuid
from datetime import datetime, timezone
from typing import Annotated, Any, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel

from models.common import api_response
from core.permissions import rbac
from core.authz import assert_client_access, filter_by_client
from models.fy import FYLabel, OptionalFYLabel
from services.year_end_scope import _assert_engagement_scope


router = APIRouter(prefix="/year-end", tags=["year-end"])


# ── Helpers ───────────────────────────────────────────────────────────────────

def _parse_financial_year(financial_year: str) -> tuple[str, str]:
    """
    Parse financial year string like "2024-25" into fy_start and fy_end ISO dates.
    Indian FY: April 1 to March 31.
    """
    try:
        start_year = int(financial_year.split("-")[0])
    except (ValueError, IndexError) as _cause:
        raise HTTPException(status_code=422, detail="financial_year must be in 'YYYY-YY' format e.g. '2024-25'") from _cause
    fy_start = f"{start_year}-04-01"
    fy_end = f"{start_year + 1}-03-31"
    return fy_start, fy_end


# ── Mock store (in-memory, for dev/test) ─────────────────────────────────────


# ── Request models ────────────────────────────────────────────────────────────

class EngagementCreateIn(BaseModel):
    client_id: str
    financial_year: FYLabel   # e.g. "2024-25"
    engagement_name: Optional[str] = None


# ── Endpoints ─────────────────────────────────────────────────────────────────

@router.post("/engagements")
def create_engagement(
    data: EngagementCreateIn,
    current_user: dict = Depends(rbac("year_end", "write")),
):
    # M2 audit finding: client_id was caller-supplied and never checked.
    assert_client_access(current_user, data.client_id)
    firm_id = current_user["firm_id"]
    fy_start, fy_end = _parse_financial_year(data.financial_year)
    now = datetime.now(timezone.utc).isoformat()

    from core.supabase_client import get_supabase
    db: Any = get_supabase()
    row = db.table("year_end_engagements").insert({
        "id": str(uuid.uuid4()),
        "firm_id": firm_id,
        "client_id": data.client_id,
        "financial_year": data.financial_year,
        "fy_start": fy_start,
        "fy_end": fy_end,
        "engagement_name": data.engagement_name or f"Year End {data.financial_year}",
        "status": "draft",
        "created_at": now,
        "updated_at": now,
        "created_by": current_user.get("auth_user_id"),
    }).execute().data[0]
    return api_response(True, row)


@router.get("/engagements")
def list_engagements(
    client_id: Optional[str] = Query(None),
    financial_year: Annotated[OptionalFYLabel, Query()] = None,
    current_user: dict = Depends(rbac("year_end", "read")),
):
    # M2 audit finding: client_id, when supplied, was never checked; when
    # omitted, the list was firm-wide with no per-row narrowing at all — an
    # Executive assigned to one client could list every client's engagements.
    if client_id:
        assert_client_access(current_user, client_id)
    firm_id = current_user["firm_id"]

    from core.supabase_client import get_supabase
    db: Any = get_supabase()
    q = db.table("year_end_engagements").select("*").eq("firm_id", firm_id)
    if client_id:
        q = q.eq("client_id", client_id)
    if financial_year:
        q = q.eq("financial_year", financial_year)
    rows = q.order("created_at", desc=True).execute().data
    rows = filter_by_client(current_user, rows)
    return api_response(True, rows)


@router.get("/engagements/{engagement_id}")
def get_engagement(
    engagement_id: str,
    current_user: dict = Depends(rbac("year_end", "read")),
):
    # M2 audit finding: row-addressed by engagement_id, resolved by firm_id
    # alone with no check that the caller is assigned to its client.
    row = _assert_engagement_scope(current_user, engagement_id)

    from core.supabase_client import get_supabase
    db: Any = get_supabase()

    # Checklist completion %
    checklist_rows = (
        db.table("year_end_checklist_items")
        .select("id, status")
        .eq("engagement_id", engagement_id)
        .execute()
        .data
    )
    total = len(checklist_rows)
    completed = sum(1 for r in checklist_rows if r.get("status") == "complete")
    completion_pct = int((completed / total) * 100) if total else 0

    # Adjustment count
    adj_count = (
        db.table("year_end_adjustments")
        .select("id", count="exact")
        .eq("engagement_id", engagement_id)
        .execute()
        .count
        or 0
    )

    return api_response(True, {
        **row,
        "checklist_completion_pct": completion_pct,
        "adjustment_count": adj_count,
    })


class EngagementUdinIn(BaseModel):
    """The UDIN the signing member obtained from ICAI's portal.

    None clears a number recorded in error — a wrong UDIN on an issued
    document is worse than none, so removing one must be possible.
    """
    udin: Optional[str] = None


@router.patch("/engagements/{engagement_id}/udin")
def record_engagement_udin(
    engagement_id: str,
    data: EngagementUdinIn,
    current_user: dict = Depends(rbac("year_end", "write")),
):
    """Record the UDIN for this year-end set. RECORDED, NEVER GENERATED.

    A UDIN is issued by ICAI's UDIN portal to the member in practice who signs
    the document, against their own membership credentials. Nothing here may
    produce one: a number minted by this software would be a fabricated
    attestation reference on a document asserting that a CA signed it, which is
    exactly what the number exists to prevent.

    So this endpoint takes what the member obtained and checks only that its
    SHAPE could be a UDIN. It cannot and does not confirm the number was issued,
    is still live, or belongs to this document — only ICAI's portal can, and the
    pack says so where it prints the number.
    """
    from domain.udin import describe_udin_format, is_valid_udin, normalise_udin

    udin = normalise_udin(data.udin)
    if udin is not None and not is_valid_udin(udin):
        raise HTTPException(status_code=422, detail=describe_udin_format())

    eng = _assert_engagement_scope(current_user, engagement_id)
    # Deliberately NOT gated on _check_engagement_locked: the UDIN is obtained
    # AFTER the statements are signed, which is after the year is locked. A
    # lock that prevented recording it would make the field unreachable in the
    # only state it is ever used in.
    now = datetime.now(timezone.utc).isoformat()
    recorded_at = now if udin else None
    recorded_by = current_user.get("id") if udin else None
    patch = {
        "udin": udin,
        "udin_recorded_at": recorded_at,
        "udin_recorded_by": recorded_by,
    }

    from core.supabase_client import get_supabase
    db: Any = get_supabase()
    # The column names are written out rather than spread from `patch`, so
    # tests/test_backend_columns_exist_pg can read them and check them against
    # the real schema — the same reason the accounting-policies reads are
    # spelled out. A spread dict is invisible to that checker, and these three
    # columns are new in migration 290.
    updated = (db.table("year_end_engagements")
               .update({"udin": udin,
                        "udin_recorded_at": recorded_at,
                        "udin_recorded_by": recorded_by,
                        "updated_at": now})
               .eq("id", engagement_id).eq("firm_id", current_user["firm_id"])
               .execute().data or [])
    return api_response(True, updated[0] if updated else {**eng, **patch})



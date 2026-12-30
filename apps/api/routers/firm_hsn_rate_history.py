"""Firm HSN/SAC Rate History (Decision D).

GST rates change by GST Council decision / CBIC notification, so a single
flat rate goes silently stale. This router lets a CA record that history
per code, per effective-date range — WITHOUT Caflow becoming a tax
determination engine:

  - Every row is CA-entered. Caflow ships no seed data here and asserts no
    Caflow-authoritative rate for any code.
  - `GET /resolve` is a HINT shown on the invoice line (POST-B-200): the
    CA clicks to use it, and the line keeps its own gst_rate_bps exactly as
    before, unaffected by this table.
  - No slab/cess/RCM branching logic. Overlapping or ambiguous ranges are
    the CA's judgement call (recorded via `notes`); this router does not
    try to compute which one applies to a given transaction.
"""
import os
import uuid
import logging
from datetime import date, datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Query
from models.common import api_response
from models.firm_hsn_rate_history import FirmHsnRateHistoryIn
from core.permissions import rbac
from services.audit_service import audited
from core.db_provider import privileged_for

_USE_MOCK = not os.environ.get("SUPABASE_URL")
_logger = logging.getLogger("caflow.firm_hsn_rate_history")

router = APIRouter(prefix="/api/firm-hsn-rate-history", tags=["firm_hsn_rate_history"])

# Mock store (used when SUPABASE_URL is not configured).
MOCK_RATE_HISTORY: list[dict] = []


def rates_on(rows: list[dict], as_of: date) -> list[dict]:
    """The versions in force on `as_of`: those that cover the day, and of them the ones that began most recently. Usually one. Two recorded from the
    same day (a code taxed by its sale price) are both the answer, because which of them a supply takes is the CA's to say."""
    day = as_of.isoformat()
    covering = [r for r in rows if str(r.get("effective_from", "")) <= day and (r.get("effective_to") is None or day <= str(r["effective_to"]))]
    latest = max((str(r["effective_from"]) for r in covering), default=None)
    return sorted((r for r in covering if str(r["effective_from"]) == latest), key=lambda r: float(r.get("gst_rate_pct") or 0))


def _mock_library(firm_id: str) -> list[dict]:
    """The firm's codes in mock mode, which the library's own router holds."""
    from routers.firm_hsn_library import MOCK_LIBRARY
    return [r for r in MOCK_LIBRARY if r.get("firm_id") == firm_id]


@router.get("/")
def list_history(
    firm_hsn_library_id: str = Query(...),
    current_user: dict = Depends(rbac("accounting", "read")),
):
    """All recorded rate versions for one library code, newest first."""
    try:
        firm_id = current_user.get("firm_id")
        if _USE_MOCK:
            rows = [r for r in MOCK_RATE_HISTORY
                    if r.get("firm_id") == firm_id and r.get("firm_hsn_library_id") == firm_hsn_library_id]
            rows = sorted(rows, key=lambda r: r.get("effective_from") or "", reverse=True)
            return api_response(True, rows)

        from core.supabase_client import get_supabase
        db = get_supabase()
        rows = (
            db.table("firm_hsn_rate_history").select("*")
            .eq("firm_id", firm_id).eq("firm_hsn_library_id", firm_hsn_library_id)
            .order("effective_from", desc=True)
            .execute().data or []
        )
        return api_response(True, rows)
    except HTTPException:
        raise
    except Exception as e:
        _logger.error("list_history: %s", e)
        raise HTTPException(status_code=500, detail="Unable to load rate history. Please try again.") from e


#: More codes than one invoice carries.
MAX_CODES = 100


@router.get("/resolve")
def resolve(
    codes: str = Query(..., description="HSN or SAC codes, separated by commas"),
    as_of: date = Query(..., description="The date of the supply"),
    current_user: dict = Depends(rbac("accounting", "read")),
):
    """What the firm has recorded for each of these codes on a date (POST-B-200). A HINT: the invoice line shows it beside the rate typed and the CA
    chooses; it never writes and no calculation reads it. A code with nothing recorded for the day is left out, never answered with a rate."""
    firm_id = current_user.get("firm_id")
    wanted = sorted({c.strip() for c in codes.split(",") if c.strip()})[:MAX_CODES]
    if not wanted:
        return api_response(True, {"codes": []})
    try:
        if _USE_MOCK:
            library = [r for r in _mock_library(firm_id) if r.get("hsn_code") in wanted]
            rows = [r for r in MOCK_RATE_HISTORY if r.get("firm_id") == firm_id]
        else:
            from core.supabase_client import get_supabase
            db = get_supabase()
            library = (db.table("firm_hsn_library").select("id, hsn_code").eq("firm_id", firm_id).in_("hsn_code", wanted).execute().data or [])
            rows = (db.table("firm_hsn_rate_history").select("*").eq("firm_id", firm_id)
                    .in_("firm_hsn_library_id", [r["id"] for r in library]).execute().data or []) if library else []
    except HTTPException:
        raise
    except Exception as e:
        _logger.error("resolve: %s", e)
        raise HTTPException(status_code=500, detail="The recorded rates could not be read. Please try again.") from e
    by_code = [(r["hsn_code"], rates_on([h for h in rows if h.get("firm_hsn_library_id") == r["id"]], as_of)) for r in library]
    return api_response(True, {"codes": [{"hsn_code": code, "rates": rates} for code, rates in sorted(by_code) if rates]})


@router.post("/")
@audited("hsn_rate_version", "create")
def add_rate_version(
    data: FirmHsnRateHistoryIn,
    current_user: dict = Depends(rbac("accounting", "write")),
):
    """Record a new CA-entered rate version for a library code."""
    try:
        firm_id = current_user.get("firm_id")
        payload = data.model_dump(mode="json")
        payload["firm_id"] = firm_id
        now = datetime.now(timezone.utc).isoformat()

        if _USE_MOCK:
            owned_code = any(r for r in _mock_library(firm_id) if r.get("id") == payload["firm_hsn_library_id"])
            if not owned_code:
                raise HTTPException(status_code=404, detail="That code is not in your library.")
            payload["id"] = str(uuid.uuid4())
            payload["created_at"] = now
            MOCK_RATE_HISTORY.append(payload)
            return api_response(True, payload)

        from core.supabase_client import get_supabase
        db = get_supabase()
        owned_code = (
            db.table("firm_hsn_library").select("id")
            .eq("id", payload["firm_hsn_library_id"]).eq("firm_id", firm_id)
            .execute().data or []
        )
        if not owned_code:
            raise HTTPException(status_code=404, detail="That code is not in your library.")
        payload["created_at"] = now
        resp = privileged_for(db).table("firm_hsn_rate_history").insert(payload).execute()
        return api_response(True, resp.data[0] if resp.data else payload)
    except HTTPException:
        raise
    except Exception as e:
        _logger.error("add_rate_version: %s", e)
        raise HTTPException(status_code=500, detail="Unable to record the rate version. Please try again.") from e


@router.delete("/{rate_history_id}")
@audited("hsn_rate_version", "delete")
def delete_rate_version(
    rate_history_id: str,
    current_user: dict = Depends(rbac("accounting", "write")),
):
    """Remove a mistakenly entered rate version. Hard delete is safe here:
    nothing downstream references rate-history rows (invoice lines snapshot
    their own gst_rate_bps and never join this table)."""
    try:
        firm_id = current_user.get("firm_id")
        if _USE_MOCK:
            before = len(MOCK_RATE_HISTORY)
            MOCK_RATE_HISTORY[:] = [
                r for r in MOCK_RATE_HISTORY
                if not (r.get("id") == rate_history_id and r.get("firm_id") == firm_id)
            ]
            if len(MOCK_RATE_HISTORY) == before:
                raise HTTPException(status_code=404, detail="Rate version not found.")
            return api_response(True, {"id": rate_history_id})

        from core.supabase_client import get_supabase
        db = get_supabase()
        owned = (db.table("firm_hsn_rate_history").select("id")
                 .eq("id", rate_history_id).eq("firm_id", firm_id).execute().data or [])
        if not owned:
            raise HTTPException(status_code=404, detail="Rate version not found.")
        privileged_for(db).table("firm_hsn_rate_history").delete().eq("id", rate_history_id).eq("firm_id", firm_id).execute()
        return api_response(True, {"id": rate_history_id})
    except HTTPException:
        raise
    except Exception as e:
        _logger.error("delete_rate_version: %s", e)
        raise HTTPException(status_code=500, detail="Unable to delete the rate version. Please try again.") from e

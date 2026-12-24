"""
Year End Exports router — Phase 6.
Generates PDFs and stores them in Supabase Storage, with signed download URLs.

Storage path: year-end-exports/{firm_id}/{client_id}/{financial_year}/
All monetary values: integer paise (BIGINT). Never float.
"""
import os
import uuid
from datetime import datetime, timezone
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from models.common import api_response
from core.permissions import rbac
from services.audit_service import log_event
# M2 audit finding: every endpoint below resolved its engagement by firm_id
# alone (_get_engagement, live mode) or not checked its client at all
# (_mock_engagement, mock mode); list_exports and get_download_url didn't
# resolve the engagement at all, applying only an inline firm_id filter in
# live mode and no tenancy check whatsoever in mock mode. get_download_url
# is the sharpest one — it hands back a live, signed download URL to the
# export PDF (a client's complete financial-statements pack), so an
# unassigned caller reaching it was a real exfiltration path, not just a
# metadata leak. Delegates to year_end.py's own _assert_engagement_scope
# rather than a sixth copy of the same check.
from routers.year_end import _assert_engagement_scope
from core.ist_clock import ist_now
from core.storage_door import StoragePathRefused, storage_folder
from services import ind_as_service, personal_data_access, trade_payables_split_service

_USE_MOCK = not os.environ.get("SUPABASE_URL")

_STORAGE_BUCKET = "year-end-exports"

router = APIRouter(prefix="/year-end", tags=["year-end-exports"])

# ── Mock store ────────────────────────────────────────────────────────────────
# engagement_id → list of export records
_MOCK_EXPORTS: dict[str, list[dict]] = {}


def _with_firm_name(eng: dict) -> dict:
    """The engagement plus the names its documents print: the practice's, the client's, and those of the people who submitted and approved it.

    AN ENGAGEMENT HOLDS IDS. The cover of every signed pack printed the client's id beside "Client:", and its approval history an id under
    who approved, until 24-12-2026 (POST-A-799), because only the practice's name was ever fetched. A name that cannot be read is said to be
    not available on the page, never replaced by the id.

    THE PDF SERVICE IS GIVEN AN ENGAGEMENT AND AN ENGAGEMENT HAS NO NAME —
    `year_end_engagements` carries `firm_id` — which is why the cover said
    "PracticeSync AI" for as long as it did. The name is fetched once here and
    all three exports go through it, so it cannot be threaded into two of them
    and forgotten in the third.

    A FAILED FETCH IS NOT A FAILED EXPORT. `domain/firm/letterhead` answers
    "The practice" where no name is known, which is vague and true; refusing to
    produce a CA's year-end pack because a name lookup timed out would be the
    wrong trade, and falling back to the product's name is the defect this
    closes.
    """
    from domain.firm.letterhead import firm_name_of

    firm_id = eng.get("firm_id")
    if not firm_id:
        return eng
    try:
        from core.supabase_client import get_supabase
        row = (get_supabase().table("firms").select("name")
               .eq("id", firm_id).limit(1).execute().data or [None])[0]
    except Exception:
        row = None
    return {**eng, "firm_name": firm_name_of(row), "client_name": _client_name(firm_id, eng.get("client_id")), **_who_acted(firm_id, eng)}


def _client_name(firm_id: str, client_id: Optional[str]) -> Optional[str]:
    """The client's registered name, or the name the practice calls it by."""
    try:
        from core.supabase_client import get_supabase
        row = (get_supabase().table("clients").select("legal_name, client_name")
               .eq("id", client_id).eq("firm_id", firm_id).limit(1).execute().data or [{}])[0]
    except Exception:
        row = {}  # The document is still made; its cover says the name is not available.
    return row.get("legal_name") or row.get("client_name")


_ACTS = ("submitted_by", "approved_by", "final_approved_by")


def _who_acted(firm_id: str, eng: dict) -> dict:
    """`submitted_by_name` and its two fellows. The three columns hold `users.id`, the internal id."""
    ids = {eng[act] for act in _ACTS if eng.get(act)}
    names: dict = {}
    if ids:
        try:
            from core.supabase_client import get_supabase
            names = {u["id"]: u.get("full_name") for u in get_supabase().table("users").select("id, full_name")
                     .eq("firm_id", firm_id).in_("id", sorted(ids)).execute().data or []}
        except Exception:
            names = {}  # As above: the approval history says a name is not available, and the rest of the pack is right.
    return {f"{act}_name": names.get(eng.get(act)) for act in _ACTS}


def _storage_path(firm_id: str, client_id: str, financial_year: str, filename: str) -> str:
    """Build Supabase Storage path for year-end exports."""
    return f"{firm_id}/{client_id}/{financial_year}/{filename}"


# ── Request models ────────────────────────────────────────────────────────────

class ExportRequestIn(BaseModel):
    notes: Optional[str] = None


# ── Internal export helpers ───────────────────────────────────────────────────

def _create_export_record(
    engagement_id: str,
    firm_id: str,
    client_id: str,
    financial_year: str,
    export_type: str,
    storage_path: str,
    file_size_bytes: int,
    actor_id: Optional[str],
    notes: Optional[str],
) -> dict:
    now = datetime.now(timezone.utc).isoformat()
    return {
        "id":               str(uuid.uuid4()),
        "engagement_id":    engagement_id,
        "firm_id":          firm_id,
        "client_id":        client_id,
        "financial_year":   financial_year,
        "export_type":      export_type,
        "storage_path":     storage_path,
        "file_size_bytes":  file_size_bytes,
        "notes":            notes,
        "created_by":       actor_id,
        "created_at":       now,
    }


def _get_statements_data(db, eng: dict) -> dict:
    from services.year_end_financial_service import generate_financial_statements
    statements = trade_payables_split_service.on_year_end(generate_financial_statements(
        db,
        client_id=eng["client_id"],
        firm_id=eng["firm_id"],
        fy_start=eng["fy_start"],
        fy_end=eng["fy_end"],
    ), eng["firm_id"], eng["client_id"])
    return ind_as_service.on_year_end(statements, eng["firm_id"], eng["client_id"])


def _get_notes_data(db, engagement_id: str, firm_id: str) -> list:
    if db is None:
        return []
    rows = (
        db.table("year_end_notes")
        .select("*")
        .eq("engagement_id", engagement_id)
        .eq("firm_id", firm_id)
        .order("sequence_no")
        .execute()
        .data
    )
    return rows or []


def _get_adjustments_data(db, engagement_id: str, firm_id: str) -> list:
    if db is None:
        return []
    rows = (
        db.table("year_end_adjustments")
        .select("*")
        .eq("engagement_id", engagement_id)
        .eq("firm_id", firm_id)
        .execute()
        .data
    )
    return rows or []


def _upload_and_record(
    db,
    eng: dict,
    export_type: str,
    pdf_bytes: bytes,
    filename: str,
    actor_id: Optional[str],
    actor_email: Optional[str],
    notes: Optional[str],
) -> dict:
    """Upload PDF to Supabase Storage and insert export record."""
    firm_id        = eng["firm_id"]
    client_id      = eng["client_id"]
    financial_year = eng["financial_year"]
    engagement_id  = eng["id"]

    path = _storage_path(firm_id, client_id, financial_year, filename)

    # Upload to Supabase Storage, through the server's client bound to this engagement's own folder
    # `{firm}/{client}/{financial year}/` (core/storage_door, POST-A-339): the route has asked whether the caller may touch the
    # engagement, and the door will not store a key outside it.
    try:
        storage_folder(_STORAGE_BUCKET, firm_id, client_id, financial_year).upload(path, pdf_bytes, "application/pdf")
    except Exception as e:
        # Storage upload is non-critical in dev mode — log and continue
        if os.environ.get("APP_ENV") == "development":
            pass
        else:
            raise HTTPException(status_code=500, detail=f"Storage upload failed: {e}") from e

    record = _create_export_record(
        engagement_id=engagement_id,
        firm_id=firm_id,
        client_id=client_id,
        financial_year=financial_year,
        export_type=export_type,
        storage_path=path,
        file_size_bytes=len(pdf_bytes),
        actor_id=actor_id,
        notes=notes,
    )
    inserted = db.table("year_end_exports").insert(record).execute().data[0]

    log_event(
        firm_id, "year_end_export", inserted["id"], "create",
        actor_id=actor_id, actor_email=actor_email,
        new_data={"export_type": export_type, "path": path},
    )
    return inserted


# ── Endpoints ─────────────────────────────────────────────────────────────────

@router.post("/{engagement_id}/exports/financial-statements")
def export_financial_statements(
    engagement_id: str,
    data: ExportRequestIn = ExportRequestIn(),
    current_user: dict = Depends(rbac("year_end", "write")),
):
    """Generate financial statements PDF, upload to storage, record export."""
    from services.year_end_pdf_service import generate_financial_statements_pdf
    from services.year_end_financial_service import generate_financial_statements

    # M2 audit finding: engagement resolved by firm_id alone (live) or not
    # checked at all (mock) — never checked the caller's assignment to its
    # client.
    eng = _assert_engagement_scope(current_user, engagement_id)

    if _USE_MOCK:
        statements = generate_financial_statements(None, eng["client_id"], eng["firm_id"],
                                                    eng["fy_start"], eng["fy_end"])
        pdf_bytes = generate_financial_statements_pdf(_with_firm_name(eng), statements)
        record = _create_export_record(
            engagement_id=engagement_id,
            firm_id=eng["firm_id"],
            client_id=eng["client_id"],
            financial_year=eng["financial_year"],
            export_type="financial_statements",
            storage_path=_storage_path(eng["firm_id"], eng["client_id"],
                                        eng["financial_year"], f"financial_statements_{engagement_id[:8]}.pdf"),
            file_size_bytes=len(pdf_bytes),
            actor_id=current_user.get("auth_user_id"),
            notes=data.notes,
        )
        _MOCK_EXPORTS.setdefault(engagement_id, []).append(record)
        return api_response(True, record)

    from core.supabase_client import get_supabase
    db = get_supabase()

    try:
        statements = _get_statements_data(db, eng)
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e)) from e

    pdf_bytes = generate_financial_statements_pdf(_with_firm_name(eng), statements)
    filename  = f"financial_statements_{engagement_id[:8]}_{ist_now().strftime('%Y%m%d_%H%M%S')}.pdf"

    record = _upload_and_record(
        db, eng, "financial_statements", pdf_bytes, filename,
        current_user.get("auth_user_id"), current_user.get("email"), data.notes,
    )
    return api_response(True, record)


@router.post("/{engagement_id}/exports/notes")
def export_notes(
    engagement_id: str,
    data: ExportRequestIn = ExportRequestIn(),
    current_user: dict = Depends(rbac("year_end", "write")),
):
    """Generate notes PDF, upload to storage, record export."""
    from services.year_end_pdf_service import generate_notes_pdf

    # M2 audit finding: engagement resolved by firm_id alone (live) or not
    # checked at all (mock) — never checked the caller's assignment to its
    # client.
    eng = _assert_engagement_scope(current_user, engagement_id)

    if _USE_MOCK:
        from routers.year_end_notes import _MOCK_NOTES
        notes = _MOCK_NOTES.get(engagement_id, [])
        pdf_bytes = generate_notes_pdf(_with_firm_name(eng), notes)
        record = _create_export_record(
            engagement_id=engagement_id,
            firm_id=eng["firm_id"],
            client_id=eng["client_id"],
            financial_year=eng["financial_year"],
            export_type="notes",
            storage_path=_storage_path(eng["firm_id"], eng["client_id"],
                                        eng["financial_year"], f"notes_{engagement_id[:8]}.pdf"),
            file_size_bytes=len(pdf_bytes),
            actor_id=current_user.get("auth_user_id"),
            notes=data.notes,
        )
        _MOCK_EXPORTS.setdefault(engagement_id, []).append(record)
        return api_response(True, record)

    from core.supabase_client import get_supabase
    db = get_supabase()
    notes = _get_notes_data(db, engagement_id, current_user["firm_id"])
    pdf_bytes = generate_notes_pdf(_with_firm_name(eng), notes)
    filename  = f"notes_{engagement_id[:8]}_{ist_now().strftime('%Y%m%d_%H%M%S')}.pdf"

    record = _upload_and_record(
        db, eng, "notes", pdf_bytes, filename,
        current_user.get("auth_user_id"), current_user.get("email"), data.notes,
    )
    return api_response(True, record)


@router.post("/{engagement_id}/exports/complete-pack")
def export_complete_pack(
    engagement_id: str,
    data: ExportRequestIn = ExportRequestIn(),
    current_user: dict = Depends(rbac("year_end", "write")),
):
    """Generate complete year-end pack PDF (Cover + BS + P&L + Notes + Adjustments + Approvals)."""
    from services.year_end_pdf_service import generate_complete_pack_pdf
    from services.year_end_financial_service import generate_financial_statements

    # M2 audit finding: engagement resolved by firm_id alone (live) or not
    # checked at all (mock) — never checked the caller's assignment to its
    # client.
    eng = _assert_engagement_scope(current_user, engagement_id)

    if _USE_MOCK:
        statements = generate_financial_statements(None, eng["client_id"], eng["firm_id"],
                                                    eng["fy_start"], eng["fy_end"])
        from routers.year_end_notes import _MOCK_NOTES
        from routers.year_end_adjustments import _MOCK_ADJUSTMENTS
        notes       = _MOCK_NOTES.get(engagement_id, [])
        adjustments = _MOCK_ADJUSTMENTS.get(engagement_id, [])
        pdf_bytes   = generate_complete_pack_pdf(_with_firm_name(eng), statements, notes, adjustments)
        record = _create_export_record(
            engagement_id=engagement_id,
            firm_id=eng["firm_id"],
            client_id=eng["client_id"],
            financial_year=eng["financial_year"],
            export_type="complete_pack",
            storage_path=_storage_path(eng["firm_id"], eng["client_id"],
                                        eng["financial_year"], f"complete_pack_{engagement_id[:8]}.pdf"),
            file_size_bytes=len(pdf_bytes),
            actor_id=current_user.get("auth_user_id"),
            notes=data.notes,
        )
        _MOCK_EXPORTS.setdefault(engagement_id, []).append(record)
        return api_response(True, record)

    from core.supabase_client import get_supabase
    db = get_supabase()

    try:
        statements = _get_statements_data(db, eng)
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e)) from e

    notes       = _get_notes_data(db, engagement_id, current_user["firm_id"])
    adjustments = _get_adjustments_data(db, engagement_id, current_user["firm_id"])
    pdf_bytes   = generate_complete_pack_pdf(_with_firm_name(eng), statements, notes, adjustments)
    filename    = f"complete_pack_{engagement_id[:8]}_{ist_now().strftime('%Y%m%d_%H%M%S')}.pdf"

    record = _upload_and_record(
        db, eng, "complete_pack", pdf_bytes, filename,
        current_user.get("auth_user_id"), current_user.get("email"), data.notes,
    )
    return api_response(True, record)


@router.get("/{engagement_id}/exports")
def list_exports(
    engagement_id: str,
    current_user: dict = Depends(rbac("year_end", "read")),
):
    # M2 audit finding: never resolved the engagement at all — live mode
    # applied only an inline firm_id filter on year_end_exports, mock mode
    # had no tenancy check whatsoever.
    _assert_engagement_scope(current_user, engagement_id)

    if _USE_MOCK:
        return api_response(True, _MOCK_EXPORTS.get(engagement_id, []))

    from core.supabase_client import get_supabase
    db = get_supabase()
    rows = (
        db.table("year_end_exports")
        .select("*")
        .eq("engagement_id", engagement_id)
        .eq("firm_id", current_user["firm_id"])
        .order("created_at", desc=True)
        .execute()
        .data
    )
    return api_response(True, rows)


@router.get("/{engagement_id}/exports/{export_id}/download")
def get_download_url(
    engagement_id: str,
    export_id: str,
    current_user: dict = Depends(rbac("year_end", "read")),
):
    """Return a signed download URL with 1-hour expiry."""
    # M2 audit finding: never resolved the engagement at all — a signed,
    # live download URL to another client's export PDF was reachable by
    # any same-firm caller, not just those assigned to that client.
    eng = _assert_engagement_scope(current_user, engagement_id)

    if _USE_MOCK:
        exports = _MOCK_EXPORTS.get(engagement_id, [])
        export  = next((e for e in exports if e["id"] == export_id), None)
        if not export:
            raise HTTPException(status_code=404, detail="Export not found")
        return api_response(True, {
            "export_id":   export_id,
            "download_url":"https://mock-storage.caflow.ai/mock-signed-url",
            "expires_in_seconds": 3600,
        })

    from core.supabase_client import get_supabase
    db = get_supabase()

    try:
        export = (
            db.table("year_end_exports")
            .select("*")
            .eq("id", export_id)
            .eq("engagement_id", engagement_id)
            .eq("firm_id", current_user["firm_id"])
            .single()
            .execute()
            .data
        )
    except Exception:
        # Supabase's real .single() raises (PGRST116) rather than returning
        # None on zero rows — without this a missing export_id crashes to
        # 500 instead of the 404 below. Found while touching this endpoint
        # for the M2 fix above; same shape already fixed elsewhere in this
        # sweep.
        export = None
    if not export:
        raise HTTPException(status_code=404, detail="Export not found")

    # Generate signed URL with 1-hour (3600 seconds) expiry. The key is a column of the row, so it is signed only if it sits under
    # the ENGAGEMENT's own firm, client and year folder, the one the scope check above proved the caller may touch and not what
    # the export row says about itself: a row that names somebody else's object is the same fixed 404 as a missing one.
    try:
        signed = storage_folder(_STORAGE_BUCKET, current_user["firm_id"], eng["client_id"],
                                eng["financial_year"]).create_signed_url(export["storage_path"], 3600)
        download_url = signed.get("signedURL") or signed.get("signed_url") or ""
    except StoragePathRefused as refused:
        raise HTTPException(status_code=404, detail="Export not found") from refused
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Could not generate signed URL: {e}") from e

    if download_url:
        # Who downloaded which export is kept (POST-B-008): recorded before the link leaves, or the link is not given.
        personal_data_access.record(current_user, kind="export", what=f"the year-end export of {eng.get('financial_year')}",
                                    route="/year-end/{engagement_id}/exports/{export_id}/download",
                                    client_id=eng["client_id"], record_type="year_end_export", record_id=export_id)
    return api_response(True, {
        "export_id":          export_id,
        "download_url":       download_url,
        "expires_in_seconds": 3600,
        "storage_path":       export["storage_path"],
    })

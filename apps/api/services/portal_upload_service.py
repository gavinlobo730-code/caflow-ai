"""A client sends a file through the portal against something their accountant asked for (POST-B-327).

WHAT WAS MISSING
    A portal client could see the firm's document requests and could not answer one: the screen said "Uploading here is not
    available yet", and the papers went by mail or by hand while the request sat open. The owner decided on 29-11-2026 that a
    client may upload through the portal with limits: PDF, image and Excel files only, a size cap per file, and every upload logged
    in the client's folder.

THE SHAPE
    * The file goes through the API, never straight into storage: a portal principal has no `users` row and the storage policies
      admit none, so the server stores it through `core/storage_door`, bound to this client's own folder, after the portal sign-in
      has proved whose client it is.
    * The route reads it with `core/uploads.accept_upload` (`ACCEPT`), after `open_request` has found the request: the size first (a refusal that protects memory), then the extension against the
      allowed list, then the BYTES (a renamed file is refused), and the content type stored is ours, never the browser's.
    * It lands in the client's document folder (`client_documents`), as a staff upload does, named as sent through the portal for
      the request, tagged with the request (`request:<id>`) so the firm can see which files answered what, and the request records
      the latest file and becomes fulfilled. Nothing in the client's books moves.
    * Every upload leaves an audit row naming the portal contact, and the staff assigned to the client get an in-app notice.

THE LIMITS, AND WHAT IS NOT DONE
    * PDF, the image kinds a phone or scanner saves, and Excel (`.xlsx`, `.xls`); nothing else, not even a CSV.
    * 10 MB a file (a phone photo is a few MB, a scanned statement rarely more), and at most twenty files against one request, so a
      request cannot be used to fill the firm's storage. There is no quota across requests.
    * NOT SCANNED FOR VIRUSES. Whether to pay for a scanning service is the owner's (a cost); until then the file is stored as
      sent, checked only for being what its name says, and the screen does not claim otherwise.
"""
from __future__ import annotations

import logging
import uuid
from typing import Any, Optional

from fastapi import HTTPException

from core import db_provider
from core.db_paging import fetch_all
from core.ist_clock import ist_now
from core.storage_door import storage_folder
from core.uploads import MB
from services import workflow_events
from services.client_document_store import fingerprint

_logger = logging.getLogger("caflow.portal_upload")

#: What a client may send: PDF, the image kinds a phone or a scanner saves, and Excel. The owner's list (29-11-2026).
PORTAL_UPLOAD_TYPES: tuple[str, ...] = ("pdf", "png", "jpg", "jpeg", "gif", "webp", "tif", "tiff", "heic", "heif", "xlsx", "xls")
#: The cap on one file.
PORTAL_MAX_BYTES = 10 * MB
#: The most files one request takes.
FILES_PER_REQUEST = 20
#: The bucket the client's folder is in, the vault's.
BUCKET = "Documents"


def policy() -> dict:
    """The limits, served to the portal so the screen states the server's own and keeps no copy."""
    return {
        "accepted": list(PORTAL_UPLOAD_TYPES),
        "max_bytes": PORTAL_MAX_BYTES,
        "files_per_request": FILES_PER_REQUEST,
        "scanned_for_viruses": False,
        "sentence": (f"You can send a PDF, a photo or an Excel file against each request, up to {PORTAL_MAX_BYTES // MB} MB each "
                     f"and {FILES_PER_REQUEST} files a request. The file goes into your folder with your accountant, who is told "
                     "it has arrived."),
    }


def _db():
    db = db_provider.service_db_or_none()
    if db is None:
        raise HTTPException(status_code=503, detail="Sending a file needs the database, which is not connected here.")
    return db


def _request(db, firm_id: str, client_id: str, request_id: str) -> dict:
    rows = (db_provider.privileged_for(db).table("document_requests")
            .select("id, firm_id, client_id, title, status, fulfilled_at")
            .eq("firm_id", firm_id).eq("client_id", client_id).eq("id", request_id)
            .limit(1).execute().data) or []
    if not rows:
        raise HTTPException(status_code=404, detail="Document request not found.")
    return rows[0]


def _tag(request_id: str) -> str:
    return f"request:{request_id}"


def files_sent(db, firm_id: str, client_id: str, request_id: str) -> int:
    """How many live documents in the client's folder answer this request."""
    rows = fetch_all(
        lambda: db_provider.privileged_for(db).table("client_documents").select("id")
        .eq("firm_id", firm_id).eq("client_id", client_id).contains("tags", [_tag(request_id)]).is_("deleted_at", "null"),
        label="portal_upload.files_sent")
    return len(rows)


def _store(firm_id: str, client_id: str, path: str, content: bytes, content_type: str) -> None:
    stored = storage_folder(BUCKET, firm_id, client_id).upload(path, content, content_type)
    if getattr(stored, "error", None):
        raise HTTPException(status_code=502, detail="The file could not be stored. Nothing was saved; please try again.")


def _unstore(firm_id: str, client_id: str, path: str) -> None:
    try:
        storage_folder(BUCKET, firm_id, client_id).remove([path])
    except Exception as exc:                                    # noqa: BLE001
        from core.observability import capture_soft_failure
        capture_soft_failure(exc, operation="portal_upload.cleanup", firm_id=firm_id, client_id=client_id)


def open_request(portal: dict, request_id: str) -> dict:
    """The caller's own request, with room for another file, or a refusal in words. Asked BEFORE the file is read, so a request that
    is not theirs costs no read of the bytes."""
    firm_id, client_id = str(portal["firm_id"]), str(portal["client_id"])
    db = _db()
    req = _request(db, firm_id, client_id, request_id)
    if files_sent(db, firm_id, client_id, request_id) >= FILES_PER_REQUEST:
        raise HTTPException(status_code=409, detail=(
            f"This request already has {FILES_PER_REQUEST} files, the most one request takes. Send anything more under Messages, "
            "or ask your accountant to raise a new request."))
    return req


#: How the route reads the file (`core/uploads.accept_upload`): the cap, the allowed kinds and the sentence for a file too large.
ACCEPT: dict[str, Any] = {"max_bytes": PORTAL_MAX_BYTES, "allowed": PORTAL_UPLOAD_TYPES,
          "message": f"That file is larger than {PORTAL_MAX_BYTES // MB} MB. Send a smaller copy, or split it into parts."}


def store_document(portal: dict, accepted, *, description: str, tags: list[str]) -> dict:
    """Store one file a portal client sent (read by `accept_upload`) in their own folder with the practice, and record it. The one way in for a file against a
    document request and for a file that answers a question (POST-A-207)."""
    firm_id, client_id = str(portal["firm_id"]), str(portal["client_id"])
    path = f"{firm_id}/{client_id}/{uuid.uuid4()}_{accepted.storage_name}"
    _store(firm_id, client_id, path, accepted.content, accepted.content_type)
    try:
        written = db_provider.privileged_for(_db()).table("client_documents").insert({
            "firm_id": firm_id,
            "client_id": client_id,
            "file_name": accepted.display_name,
            "description": description,
            "doc_type": "Other",
            "file_path": path,
            "file_size": len(accepted.content),
            "mime_type": accepted.content_type,
            "version": 1,
            # A portal contact is not a member of staff, so no `users` row names them; the audit row does.
            "uploaded_by": None,
            "tags": tags,
            "content_sha256": fingerprint(accepted.content),
        }).execute().data or []
    except Exception:
        _unstore(firm_id, client_id, path)
        raise
    return written[0] if written else {"file_name": accepted.display_name, "file_path": path}


def receive(portal: dict, req: dict, accepted) -> dict:
    """Store one file a portal client sent against one of their own requests (`open_request`), read by `accept_upload`, and record it."""
    firm_id, client_id = str(portal["firm_id"]), str(portal["client_id"])
    request_id = str(req["id"])
    db = _db()
    title = str(req.get("title") or "").strip() or "a document request"
    doc = store_document(portal, accepted, description=f"Sent through the portal for: {title}", tags=["portal", _tag(request_id)])
    now = ist_now().isoformat()
    fulfilled_at = req.get("fulfilled_at") or now
    db_provider.privileged_for(db).table("document_requests").update({
        "status": "fulfilled", "fulfilled_at": fulfilled_at, "storage_path": doc["file_path"], "file_name": accepted.display_name,
    }).eq("firm_id", firm_id).eq("client_id", client_id).eq("id", request_id).execute()
    _audit(portal, doc.get("id"), request_id, accepted.display_name)
    _notify(firm_id, client_id, req, doc, portal.get("name"))
    workflow_events.client_sent_document(firm_id, client_id, req, doc)
    return {
        "document": {"id": doc.get("id"), "file_name": accepted.display_name, "file_size": len(accepted.content),
                     "created_at": doc.get("created_at")},
        "request": {"id": request_id, "status": "fulfilled", "fulfilled_at": fulfilled_at},
        "files_sent": files_sent(db, firm_id, client_id, request_id),
    }


def _audit(portal: dict, doc_id: Optional[str], request_id: str, file_name: str) -> None:
    """The upload in the edit log, naming the portal contact (by email and contact id: a portal contact has no staff sign-in id the
    log's actor column takes). `log_event` never raises."""
    from services.audit_service import log_event
    log_event(str(portal["firm_id"]), "client_document", doc_id or "", "portal_upload",
              actor_email=portal.get("email"),
              new_data={"file_name": file_name, "client_id": str(portal["client_id"]), "document_request_id": request_id},
              metadata={"source": "client_portal", "portal_contact_id": portal.get("portal_contact_id")})


def _notify(firm_id: str, client_id: str, req: dict, doc: dict, sender_name: Optional[str]) -> None:
    """The staff assigned to the client are told in the app. Never raises: the file is already stored and recorded."""
    try:
        from services import portal_notice_service
        portal_notice_service.client_sent_document(firm_id, client_id, req, doc, sender_name)
    except Exception:                                           # noqa: BLE001
        _logger.warning("caflow.portal_upload: the notice for a portal upload failed", exc_info=True)

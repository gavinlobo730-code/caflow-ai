import os
import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, UploadFile, File, Form, HTTPException

from fastapi.responses import JSONResponse
from models.common import api_response
from repositories.document_repository import document_repo
from services import workflow_events
from services.activity_service import log_activity
from services.audit_service import log_event
from core.exceptions import NotFoundError
from core.permissions import rbac
from core.observability import capture_soft_failure
from core.storage_door import StoragePathRefused, storage_folder
from core.uploads import accept_upload, safe_path_segment
from core.authz import assert_client_access, can_access_client, effective_client_ids, filter_by_client
from models.fy import OptionalFYLabel
from services.internal_client_service import assert_partner_for_internal_id
from services import personal_data_access


def _scope_client(client_id, current_user):
    """Explicit client-scope check for multipart writes (the central JSON guard
    cannot see form-data client_id). Internal-client G1 + assignment (M2)."""
    if client_id:
        assert_partner_for_internal_id(client_id, current_user)
        assert_client_access(current_user, client_id)


def _take_out_again(firm_id: str, client_id: str, storage_path: str) -> None:
    """Remove a file this request stored and whose record could not be written. Through the door to the caller's own firm and
    client folder (`core/storage_door`: the server's client, bound to a folder), which is the only way Storage is reached now:
    migration 469's policy let only a Partner delete from the bucket and Storage answers a denied removal with an empty list
    and no error, so a clean-up through the caller's own token would have left an Executive's file in place without a word.
    The key was built by this module, under the caller's own firm and client, a moment ago. Reports, and does not raise, if it
    cannot: the caller is already failing with the real reason."""
    try:
        gone = storage_folder(BUCKET, firm_id, client_id).remove([storage_path])
        if not gone:
            raise RuntimeError(f"the file {storage_path} was not removed")
    except Exception as cleanup_failure:  # noqa: BLE001 - the original failure is the one to report
        capture_soft_failure(cleanup_failure, operation="documents.upload_cleanup")


def _assert_document_scope(doc_id: str, current_user: dict) -> dict:
    """Resolve doc_id to its row inside the caller's firm AND assigned book.

    documents.client_id is NOT NULL (migration 001). Both row-addressed routes
    below previously checked firm_id alone, so any member of the firm could
    mint a signed download URL for — or soft-delete — a document belonging to
    another staff member's client. ONE fixed message covers missing,
    wrong-firm and unassigned alike, so the response is not an existence
    oracle."""
    try:
        doc = document_repo.get_or_raise(doc_id, firm_id=current_user["firm_id"])
    except NotFoundError as exc:
        # A missing, already-deleted or hidden id is the same fixed 404 as the other two refusals below. It used to escape as
        # an unhandled NotFoundError, which the global handler answers as a 500 with a logged traceback: a second tab pressing
        # Download on a document the first tab deleted, and an answer that told a missing id from another firm's.
        raise HTTPException(status_code=404, detail="Document not found") from exc
    # Hard reject: missing firm_id is also a denial — do not allow NULL bypass
    if doc.get("firm_id") != current_user["firm_id"]:
        raise HTTPException(status_code=404, detail="Document not found")
    if not can_access_client(current_user, doc.get("client_id")):
        raise HTTPException(status_code=404, detail="Document not found")
    return doc

router = APIRouter(prefix="/api/documents", tags=["documents"])

_USE_MOCK = not os.environ.get("SUPABASE_URL")

BUCKET = "Documents"

#: `documents.uploaded_by` (and `reviewed_by`) reference `public.users(id)` since
#: migration 479 -- the INTERNAL user id (`current_user["id"]`), like every other
#: created_by / posted_by column, never the Supabase auth id. Until 479 they
#: referenced `team_members`, which holds no rows, so no upload ever succeeded.
#: The audit log below is the opposite case and keeps the AUTH id: `audit_log.
#: actor_id` has no foreign key and takes the auth id (CLAUDE.md, "the audit log
#: names one kind of actor"). `deleted_by` has no foreign key and takes the INTERNAL id like the row's `uploaded_by` and `reviewed_by`
#: (POST-A-377: it held no rows on 14-11-2026, so nothing stored is mixed by the change).

#: What `documents.document_type` accepts — `documents_document_type_check`, from
#: migration 001 and still in the production snapshot. It is the route's own
#: vocabulary because `document_type` is interpolated into the storage key as a
#: FOLDER, so a free string there is a caller choosing part of a key (SECURITY-
#: PRIVACY-20). A value the database would refuse is refused here first, as a 422
#: with the list, instead of after the file has already been uploaded.
#: `tests/test_an_upload_is_read_bounded_typed_and_named_once.py` pins this to the
#: migration.
DOCUMENT_TYPES = frozenset({
    "FORM16", "GST_INVOICE", "BANK_STATEMENT", "AIS", "FORM26AS",
    "TDS_CERTIFICATE", "RENTAL_AGREEMENT", "CAPITAL_GAINS_STATEMENT", "OTHER",
})


@router.get("")
def list_documents(
    client_id: str | None = None,
    current_user: dict = Depends(rbac("document", "read")),
):
    # M2: with client_id omitted — the default — this returned every document
    # in the firm. filter_by_client covers that; the explicit check covers the
    # named case without relying on the mount-level guard.
    if client_id:
        assert_client_access(current_user, client_id)
    docs = document_repo.find_all(firm_id=current_user["firm_id"], client_id=client_id,
                                  allowed_client_ids=None if client_id else effective_client_ids(current_user))
    docs = filter_by_client(current_user, docs)
    return api_response(True, {"documents": docs, "total": len(docs)})


@router.post("/upload")
def upload_document(
    file: UploadFile = File(...),
    document_type: str = Form(...),
    client_id: str = Form(...),
    # The financial year the document belongs to, which the Documents page asks for and lists. Written
    # `Annotated[..., Form()] = None` and not `= Form(None)`: the label is validated and canonicalised by the type
    # (models/fy.py), and a Form() in the default position would drop that validator.
    financial_year: Annotated[OptionalFYLabel, Form()] = None,
    current_user: dict = Depends(rbac("document", "write")),
):
    """
    Upload a document to Supabase Storage and persist metadata.
    Returns a signed download URL valid for 1 hour.
    """
    _scope_client(client_id, current_user)  # block upload to an unassigned client
    if document_type not in DOCUMENT_TYPES:
        raise HTTPException(
            status_code=422,
            detail=f"document_type must be one of: {', '.join(sorted(DOCUMENT_TYPES))}.")
    # Bounded read, extension allowlist, bytes-match-name, and two names (one to
    # show, one ASCII for the key) — core/uploads.py is the one place that decides.
    accepted = accept_upload(file)
    content = accepted.content
    firm_id = current_user["firm_id"]
    file_id = str(uuid.uuid4())
    safe_name = accepted.display_name
    storage_path = (f"{firm_id}/{safe_path_segment(client_id, field='client_id')}/"
                    f"{document_type}/{file_id}_{accepted.storage_name}")

    if _USE_MOCK:
        # In mock mode just store metadata — no real upload
        doc = document_repo.create({
            "client_id": client_id,
            "firm_id": firm_id,
            "document_type": document_type,
            "file_name": safe_name,
            "file_path": storage_path,
            "storage_path": storage_path,
            "mime_type": accepted.content_type,
            "file_size_bytes": len(content),
            "review_status": "pending_review",
            "uploaded_by": current_user.get("id"),
            **({"financial_year": financial_year} if financial_year else {}),
        })
        # H10: immutable audit_log record for the upload (mock path).
        try:
            log_event(
                firm_id, "document", doc.get("id"), "upload",
                actor_id=current_user.get("auth_user_id"),
                actor_email=current_user.get("email"),
                new_data={"file_name": safe_name, "document_type": document_type,
                          "client_id": client_id},
            )
        except Exception as swallowed:
            capture_soft_failure(swallowed, operation="documents.upload_audit_local", firm_id=firm_id, document_id=doc.get("id"))
        # POST-A-204: the firm's "when a document is uploaded" workflows start, once per document; never undoes the upload.
        workflow_events.document_uploaded(firm_id, client_id, doc, document_type)
        return api_response(True, {"document": doc, "download_url": None})

    # The server's client, bound to this firm's and this client's folder (POST-A-339): the route has asked who the caller is and
    # whether they may touch this client (`rbac()`, `_scope_client`), and the door will not store, sign or remove a key outside
    # `{firm}/{client}/`. Nothing here is the caller's own token any more.
    store = storage_folder(BUCKET, firm_id, client_id)

    upload_result = store.upload(
        storage_path,
        content,
        # OUR content type, from the validated extension — never the caller's header.
        accepted.content_type,
    )

    if hasattr(upload_result, "error") and upload_result.error:
        raise HTTPException(status_code=500, detail=f"Storage upload failed: {upload_result.error}")

    try:
        doc = document_repo.create({
            "client_id": client_id,
            "firm_id": firm_id,
            "document_type": document_type,
            "file_name": safe_name,
            "file_path": storage_path,
            "storage_path": storage_path,
            "storage_bucket": BUCKET,
            "mime_type": accepted.content_type,
            "file_size_bytes": len(content),
            "review_status": "pending_review",
            "uploaded_by": current_user.get("id"),
            **({"financial_year": financial_year} if financial_year else {}),
        })
    except Exception:
        # The file is already stored. A record that could not be written must not leave it behind with nothing
        # pointing at it (the browser handler this replaced removed it for the same reason), and the failure still
        # reaches the caller as the failure it is.
        _take_out_again(firm_id, client_id, storage_path)
        raise

    # The link is a courtesy in the answer (the Documents page opens a file by asking for one when it is pressed). The
    # upload has succeeded by now, so a failure to sign must not turn it into a 500 and invite a second upload.
    try:
        signed = store.create_signed_url(storage_path, 3600)
        download_url = signed.get("signedURL") if isinstance(signed, dict) else None
    except Exception as sign_failure:  # noqa: BLE001
        capture_soft_failure(sign_failure, operation="documents.upload_link")
        download_url = None

    log_activity(
        action="document_uploaded",
        description=f"{document_type} uploaded: {safe_name}",
        client_id=client_id,
        entity_type="document",
    )
    # H10: immutable audit_log record for the upload (DB path).
    try:
        log_event(
            firm_id, "document", doc.get("id"), "upload",
            actor_id=current_user.get("auth_user_id"),
            actor_email=current_user.get("email"),
            new_data={"file_name": safe_name, "document_type": document_type,
                      "client_id": client_id},
        )
    except Exception as swallowed:
        capture_soft_failure(swallowed, operation="documents.upload_audit", firm_id=firm_id, document_id=doc.get("id"))

    # POST-A-204: the firm's "when a document is uploaded" workflows start, once per document; never undoes the upload.
    workflow_events.document_uploaded(firm_id, client_id, doc, document_type)
    return api_response(True, {"document": doc, "download_url": download_url})


@router.get("/{doc_id}/download-url")
def get_download_url(
    doc_id: str,
    current_user: dict = Depends(rbac("document", "read")),
):
    """Generate a fresh signed download URL for a document."""
    doc = _assert_document_scope(doc_id, current_user)

    if _USE_MOCK or not doc.get("storage_path"):
        return api_response(True, {"download_url": None})

    # The key is a column of the row, and the column is writable over PostgREST by an Executive, so it is signed only if it sits
    # under the row's own firm and client (`_assert_document_scope` has just proved both are the caller's): a row that names
    # somebody else's object gets the same fixed 404 as a missing one.
    try:
        signed = storage_folder(BUCKET, doc["firm_id"], doc["client_id"]).create_signed_url(doc["storage_path"], 3600)
    except StoragePathRefused as refused:
        raise HTTPException(status_code=404, detail="Document not found") from refused
    download_url = signed.get("signedURL") if isinstance(signed, dict) else None
    if download_url:
        # Who opened which document is kept (POST-B-008): recorded before the link leaves, or the link is not given.
        personal_data_access.record(current_user, kind="document", what=f"document: {doc.get('file_name') or doc_id}",
                                    route="/api/documents/{doc_id}/download-url", client_id=doc.get("client_id"),
                                    record_type="document", record_id=doc_id)
    return api_response(True, {"download_url": download_url})


@router.delete("/{doc_id}")
def delete_document(
    doc_id: str,
    current_user: dict = Depends(rbac("document", "write")),
):
    """Soft-delete a document by setting deleted_at and deleted_by. The row is
    kept for audit purposes — no hard deletes on document records."""
    doc = _assert_document_scope(doc_id, current_user)

    document_repo.soft_delete(doc_id, deleted_by=current_user.get("id"), firm_id=current_user["firm_id"])

    log_activity(
        action="document_deleted",
        description=f"Document deleted: {doc.get('file_name', doc_id)}",
        client_id=doc.get("client_id"),
        entity_type="document",
    )
    # H10: immutable audit_log record for the delete.
    try:
        log_event(
            current_user["firm_id"], "document", doc_id, "delete",
            actor_id=current_user.get("auth_user_id"),
            actor_email=current_user.get("email"),
            old_data={"file_name": doc.get("file_name"),
                      "client_id": doc.get("client_id")},
        )
    except Exception as swallowed:
        capture_soft_failure(swallowed, operation="documents.delete_audit", firm_id=current_user.get("firm_id"), document_id=doc_id)

    return api_response(True, {"deleted": True})


@router.post("/parse")
def parse_document(
    file: UploadFile = File(...),
    document_type: str = Form(...),
    client_id: str = Form(None),
    current_user: dict = Depends(rbac("document", "write")),
):
    """
    R2.8/F19: this endpoint used to return hardcoded, unconditionally
    fabricated Form16/GST-invoice fields (with a fake confidence_score of
    0.94) for every request — no AI call was ever made. That silently
    fabricated data has been removed rather than left live. Real AI-backed
    extraction lives at /api/document-intelligence-v1/extract-invoice
    (invoices) and /api/document-intelligence-v2/notices/extract (government
    notices); this route now fails honestly instead of inventing content.
    """
    allowed = {"form16": "FORM16", "gst_invoice": "GST_INVOICE",
               "FORM16": "FORM16", "GST_INVOICE": "GST_INVOICE"}
    if document_type not in allowed:
        raise HTTPException(status_code=400, detail=f"Unsupported document_type: {document_type}")

    _scope_client(client_id, current_user)  # block parsing against an unassigned client

    return JSONResponse(
        status_code=501,
        content=api_response(
            False, None,
            "Document parsing is not implemented on this endpoint. Use "
            "/api/document-intelligence-v1/extract-invoice for invoices or "
            "/api/document-intelligence-v2/notices/extract for government notices.",
        ),
    )

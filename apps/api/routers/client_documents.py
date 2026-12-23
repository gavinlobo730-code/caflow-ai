"""A client's documents (the vault, the Documents tab and the files shared with the client's portal), under rbac().

POST-A-010. Three screens read `client_documents` straight from PostgREST, put the file in Storage from the browser
and inserted or deleted the row themselves: the firm-wide Document Vault, a client's Documents tab, and the Client
Portal management page. The only control on that path was the database's row security, and the rules the API
applies everywhere else (the Documents permission a Partner sets on the Team screen, the bounds on an upload, the name
the file is stored under) were not asked at all: the browser chose the storage key from the file's own name and sent
whatever bytes it was given.

The practice's own Documents page and a bank line's files joined them on 24-12-2026 (POST-B-303): they had kept a second store, `documents`, whose files
no client's tab showed. `GET /all` is that page's list, across the clients the caller reaches.

All four things those screens did are routes here: list, upload, a signed link, and delete; and two more since the delete was
made soft: the deleted documents, and restoring one.

WHAT EACH ROUTE ASKS
  * list and link: `document:read`, the client's assignment, and the firm. The rows are read in keyset pages of the
    server's own (`core.db_paging`), because PostgREST cuts a response at about a thousand rows without a word and
    the lists are newest first, so the cut took the oldest documents from the only list they can be opened from.
  * upload: `document:write` (Executive and above, the tier migration 261 gives the table), the same bounded,
    typed and renamed read every other upload goes through (`core.uploads.accept_upload`), a storage key the SERVER
    builds under the firm and the client, and a record that is written or the file is taken out again.
  * delete: `document:delete`, which is Partner only (migrations 261 and 469 ask `my_role_at_least('Partner')` of the
    row and of the file, and the two have to agree). It is a SOFT delete (POST-B-017, the owner's decision of 1-12-2026,
    migration 796): the record is marked deleted with who did it and when, and the file is KEPT, so a Partner can list the
    deleted documents and restore one. Every read of the table here and in the portal (`services/portal_data_service`) and
    the ownership check (`services/named_row_ownership`) asks for live documents only, and a guard holds that rule
    (`tests/test_a_deleted_client_document_is_kept_and_a_partner_can_restore_it.py`). The server still FIRST asks whether
    anything live points at the record (a later version, a tax claim's evidence, a Form 26AS upload). Nothing removes a
    deleted document's file: the window after which it goes follows the keeping period for books of account, which is on
    the owner's list for counsel (S3).

THE ROWS ARE READ AND WRITTEN WITH THE API'S PRIVILEGED CLIENT (POST-A-339), the firm and the client having been proved above
and being on every statement, and every statement carries the person (`privileged_for`), so the audit trigger names them; row
security is not a second lock on them. Storage is still touched through the request's client
(`core.supabase_client.get_supabase`), as every other upload route does (`routers/documents.py`): under `USE_USER_JWT`
that is the caller's own token, so migration 469's Storage policies (the client's assignment, the write permission and
Partner-only delete) are asked of the file as well as the checks above.
"""
from __future__ import annotations

import logging
import os
import uuid
from datetime import date
from typing import Annotated, Optional

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile
from pydantic import BaseModel

from core import db_provider
from core.authz import assert_client_access, can_access_client, effective_client_ids
from core.db_paging import fetch_all
from core.ist_clock import ist_now
from core.observability import capture_soft_failure
from core.permissions import rbac
from core.storage_door import storage_folder
from core.uploads import MB, accept_upload, safe_path_segment
from models.common import api_response
from models.fy import OptionalFYLabel
from domain.documents import folders as doc_folders
from services import client_document_store as store_reads
from services import client_document_types as doc_types
from services import workflow_events
from services.audit_service import log_event
from services.internal_client_service import assert_partner_for_internal_id, get_internal_client_id
from core.db_provider import privileged_for
from services import personal_data_access

router = APIRouter(prefix="/api/client-documents", tags=["documents"])
_logger = logging.getLogger("caflow.client_documents")

_USE_MOCK = not os.environ.get("SUPABASE_URL")

BUCKET = "Documents"

#: What a client document may weigh. Over the 10 MB every attachment shares, because a scanned set of accounts is
#: often larger, and under the 32 MB the request body is capped at (`middleware/body_limit.py`). The screens said 50 MB
#: in the browser and nothing enforced it.
MAX_BYTES = 25 * MB

#: The six categories the vault has always filed a document under. `client_documents.doc_type` has no constraint of its own, so the
#: route is the vocabulary: these six plus the types the firm added (`services/client_document_types`, POST-A-203).
CATEGORIES = doc_types.BUILT_IN

#: How long a signed link lives. One document opened now, and a whole list of links minted for a page that stays open.
LINK_SECONDS = 300
LIST_LINK_SECONDS = 3600

def _references(db, firm_id: str, doc_id: str):
    """What still points at a client document, as (what to call it, the query that finds one). A record something
    points at cannot be deleted (a foreign key refuses it), and the browser found that out after the file was gone.
    Each query is written out, with the firm on it, so the firm-scope guard can read every one of them."""
    return (
        ("a later version of it", privileged_for(db).table("client_documents").select("id")
         .eq("firm_id", firm_id).eq("parent_document_id", doc_id).is_("deleted_at", "null").limit(1)),
        ("a Form 26AS upload", db.table("form_26as_uploads").select("id")
         .eq("firm_id", firm_id).eq("document_id", doc_id).limit(1)),
        ("a tax deduction claim", db.table("tax_deduction_claims").select("id")
         .eq("firm_id", firm_id).eq("evidence_document_id", doc_id).limit(1)),
        ("a tax disallowance", db.table("tax_disallowances").select("id")
         .eq("firm_id", firm_id).eq("evidence_document_id", doc_id).limit(1)),
    )

_MOCK_ROWS: list[dict] = store_reads.MOCK_ROWS


def _db():
    return None if _USE_MOCK else db_provider.request_db()


def _storage(firm_id: str, client_id: str):
    """The bucket as the SERVER, bound to this firm's and this client's folder (`core/storage_door`, POST-A-339). Every verb on
    a file goes through it: the route has asked who the caller is and whether they may touch the client, and the door will not
    store, sign or remove a key outside `{firm}/{client}/`. It is also what removes a file this request just stored when its
    record could not be written, which migration 469's policy let only a Partner do from the caller's own token."""
    return storage_folder(BUCKET, firm_id, client_id)


def _take_out_again(firm_id: str, client_id: str, path: str, *, operation: str) -> None:
    """Remove a file this request stored and whose record could not be written. Reports, and does not raise, if it
    cannot: the caller is already failing with the real reason."""
    try:
        gone = _storage(firm_id, client_id).remove([path])
    except Exception as exc:  # noqa: BLE001 - the original failure is the one to report
        capture_soft_failure(exc, operation=operation)
        return
    if not gone:
        capture_soft_failure(RuntimeError(f"the file {path} was not removed"), operation=operation)


def _owns_path(firm_id: str, client_id: str, path: object) -> bool:
    """Whether a stored key sits under this firm and client. Every upload route builds `{firm}/{client}/...`, and the columns
    that hold a key are writable by an Executive over PostgREST, so a row can be made to name somebody else's object; a key
    outside the row's own firm and client is never signed and never removed from here."""
    return isinstance(path, str) and path.startswith(f"{firm_id}/{client_id}/") and ".." not in path


def _own_row(current_user: dict, doc_id: str) -> dict:
    """The record, if it is in the caller's firm and the caller is assigned to its client.

    One fixed 404 covers a missing id, another firm's and an unassigned client's, so the answer is not an existence
    oracle (`routers/documents._assert_document_scope` says the same)."""
    db = _db()
    if db is None:
        row = next((r for r in _MOCK_ROWS if r["id"] == doc_id and not r.get("deleted_at")), None)
    else:
        # The columns a screen is given, plus the firm to check. They are spelled out in each query and not held in a
        # constant, so the column-existence guard can read every one of them against the real schema. A deleted document
        # (POST-B-017) is not found here: it is not opened, versioned or deleted again, only restored.
        res = (privileged_for(db).table("client_documents").select(
            "id, client_id, firm_id, file_name, description, doc_type, file_path, file_size, mime_type, expiry_date, "
            "financial_year, uploaded_by, version, parent_document_id, folder, created_at")
            .eq("id", doc_id).eq("firm_id", current_user["firm_id"]).is_("deleted_at", "null").execute())
        row = (res.data or [None])[0]
    if not row or row.get("firm_id") != current_user["firm_id"] or not can_access_client(current_user, row.get("client_id")):
        raise HTTPException(status_code=404, detail="Document not found")
    return row


#: How many links one request to Storage asks for. A client can hold thousands of documents; the request body and the cost of
#: the per-object fallback below both stay bounded this way.
SIGN_BATCH = 200


def _sign_many(firm_id: str, client_id: str, paths: list[str], seconds: int) -> dict[str, str]:
    """path -> signed link, in batches. A path that could not be signed is simply absent."""
    if not paths or _USE_MOCK:
        return {}
    store = _storage(firm_id, client_id)
    links: dict[str, str] = {}
    for start in range(0, len(paths), SIGN_BATCH):
        batch = paths[start:start + SIGN_BATCH]
        try:
            out = store.create_signed_urls(batch, seconds)
        except Exception as exc:  # noqa: BLE001
            # The batch call raises for the WHOLE batch when Storage answers one path with a null link (an object that is
            # gone, or one the caller may not read), which would blank every other document's button. Sign that batch one at
            # a time, so the one that cannot be signed is the only one without a link.
            capture_soft_failure(exc, operation="client_documents.sign_many")
            links.update(_sign_each(store, batch, seconds))
            continue
        for item in out or []:
            path = item.get("path")
            url = item.get("signedURL") or item.get("signedUrl")
            if path and url:
                links[path] = url
    return links


def _sign_each(store, paths: list[str], seconds: int) -> dict[str, str]:
    links: dict[str, str] = {}
    for path in paths:
        try:
            signed = store.create_signed_url(path, expires_in=seconds)
        except Exception:  # noqa: BLE001 - this one has no link, which the answer counts
            continue
        url = signed.get("signedURL") if isinstance(signed, dict) else None
        if url:
            links[path] = url
    return links


@router.get("")
def list_client_documents(
    client_id: str = Query(...),
    with_links: bool = False,
    current_user: dict = Depends(rbac("document", "read")),
):
    """Every document of one client, newest first.

    `with_links` mints a signed link for each in one request (the vault shows them all at once); without it a link is
    asked for when somebody opens a document. A document whose link could not be minted has `download_url: null` and
    the answer says how many, so a page of dead buttons is not shown as a page of working ones."""
    assert_client_access(current_user, client_id)
    db = _db()
    if db is None:
        rows = [dict(r) for r in _MOCK_ROWS if r["client_id"] == client_id and r["firm_id"] == current_user["firm_id"]
                and not r.get("deleted_at")]
    else:
        firm_id = current_user["firm_id"]
        rows = fetch_all(
            lambda: privileged_for(db).table("client_documents").select(
                "id, client_id, file_name, description, doc_type, file_path, file_size, mime_type, expiry_date, "
                "financial_year, uploaded_by, version, parent_document_id, folder, created_at")
            .eq("firm_id", firm_id).eq("client_id", client_id).is_("deleted_at", "null"),
            "id", label="client_documents")
    rows = [_public(r) for r in rows]
    rows.sort(key=lambda r: str(r.get("id") or ""))
    rows.sort(key=lambda r: str(r.get("created_at") or ""), reverse=True)
    unlinked = 0
    if with_links:
        firm = current_user["firm_id"]
        links = _sign_many(firm, client_id, [r["file_path"] for r in rows if _owns_path(firm, client_id, r.get("file_path"))],
                           LIST_LINK_SECONDS)
        for r in rows:
            r["download_url"] = links.get(r.get("file_path"))
        unlinked = sum(1 for r in rows if not r["download_url"])
        if len(rows) > unlinked:
            # A link opens the file without asking the API again, so handing out the links is the read (POST-B-008).
            personal_data_access.record(current_user, kind="document", what=f"links to {len(rows) - unlinked} documents of the vault",
                                        route="/api/client-documents", client_id=client_id, record_type="client_documents")
    firm_types = doc_types.firm_types(db, current_user["firm_id"])
    return api_response(True, {"documents": rows, "returned": len(rows), "without_link": unlinked,
                               # The six built in, then the firm's own types (POST-A-203); the vault draws a tab for each.
                               "categories": list(CATEGORIES) + [t["name"] for t in firm_types if t["name"] not in CATEGORIES],
                               "built_in_categories": list(CATEGORIES),
                               "firm_types": firm_types,
                               # Every folder in use with its parent levels, so the tab draws the tree from the answer alone.
                               "folders": doc_folders.in_use([r.get("folder") for r in rows]),
                               # Served so the upload form states the real bound and the browser carries no copy of it.
                               "max_upload_bytes": MAX_BYTES})


@router.get("/all")
def list_firm_documents(current_user: dict = Depends(rbac("document", "read"))):
    """Every document of every client the caller reaches, newest first: the practice's Documents page (POST-B-303). Narrowed in the statement to the
    caller's own clients, and the practice's own documents are not in it. A link is asked for when somebody opens one."""
    db, firm_id = _db(), current_user["firm_id"]
    rows = store_reads.for_clients(db, firm_id, effective_client_ids(current_user), without=get_internal_client_id(firm_id), mock_rows=_MOCK_ROWS)
    return api_response(True, {"documents": [_public(r) for r in rows], "returned": len(rows),
                               "categories": doc_types.vocabulary(db, firm_id), "max_upload_bytes": MAX_BYTES})


@router.post("/upload")
def upload_client_document(
    file: UploadFile = File(...),
    client_id: str = Form(...),
    # The name the person gives it ("PAN card"). Required by the screens that list by it; the file's own name is the fallback.
    description: Annotated[Optional[str], Form()] = None,
    # Left out, a new version takes its parent's category (so it stays in the same vault tab) and anything else is "Other".
    doc_type: Annotated[Optional[str], Form()] = None,
    expiry_date: Annotated[Optional[str], Form()] = None,
    financial_year: Annotated[OptionalFYLabel, Form()] = None,
    parent_document_id: Annotated[Optional[str], Form()] = None,
    # The folder within the client ("Audit 2025-26/Bank"), POST-A-203. Left out, a new version takes its parent's.
    folder: Annotated[Optional[str], Form()] = None,
    current_user: dict = Depends(rbac("document", "write")),
):
    """Store one file against one client and write its record, or neither.

    A new version names `parent_document_id`: the server reads the parent (it must be this client's) and numbers the
    version itself, so the number is not whatever the browser counted."""
    assert_partner_for_internal_id(client_id, current_user)
    assert_client_access(current_user, client_id)
    doc_type = doc_types.resolve(_db(), current_user["firm_id"], doc_type)
    filed_in = _folder(folder)
    expiry = _expiry(expiry_date)
    label = (description or "").strip() or None
    firm_id = current_user["firm_id"]

    version, parent_id = 1, None
    if parent_document_id:
        parent = _own_row(current_user, parent_document_id)
        if parent.get("client_id") != client_id:
            raise HTTPException(status_code=422, detail="That earlier version belongs to a different client.")
        version, parent_id = int(parent.get("version") or 1) + 1, parent["id"]
        # A parent whose stored type is not one of the firm's (a stray legacy word) falls back to Other, never to that word.
        if doc_type is None and parent.get("doc_type") in doc_types.vocabulary(_db(), firm_id):
            doc_type = parent["doc_type"]
        if folder is None:
            filed_in = parent.get("folder")
    doc_type = doc_type or "Other"

    accepted = accept_upload(file, max_bytes=MAX_BYTES)
    storage_path = (f"{firm_id}/{safe_path_segment(client_id, field='client_id')}/"
                    f"{uuid.uuid4()}_{accepted.storage_name}")
    digest = store_reads.fingerprint(accepted.content)
    db = _db()
    if db is None:
        # The mock branch's row, and the shape the live INSERT below writes. They are deliberately two literals, as in
        # routers/shared_reports.py: `tests/test_backend_columns_exist_pg.py` reads the source for the columns it names, an
        # insert whose payload is a NAME is invisible to it, and `test_the_two_payload_literals_do_not_drift` holds them
        # in step.
        row = {
            "id": str(uuid.uuid4()), "created_at": ist_now().isoformat(),
            "firm_id": firm_id, "client_id": client_id, "file_name": accepted.display_name, "description": label,
            "doc_type": doc_type, "file_path": storage_path, "file_size": len(accepted.content),
            "mime_type": accepted.content_type, "expiry_date": expiry, "version": version,
            "parent_document_id": parent_id, "uploaded_by": current_user.get("id"),
            "financial_year": financial_year or None,
            "folder": filed_in,
            "content_sha256": digest,
        }
        _MOCK_ROWS.append(row)
        # POST-A-204: the firm's "when a document is uploaded" workflows start, once per document; never undoes the upload.
        workflow_events.document_uploaded(firm_id, client_id, row, doc_type)
        return api_response(True, {"document": _public(row), "same_file_as": _same_file(None, firm_id, client_id, digest, row["id"])})

    store = _storage(firm_id, client_id)
    stored = store.upload(
        storage_path, accepted.content,
        # OUR content type, from the validated extension: never the caller's header.
        accepted.content_type)
    if getattr(stored, "error", None):
        raise HTTPException(status_code=500, detail=f"Storage upload failed: {stored.error}")
    try:
        written = privileged_for(db).table("client_documents").insert({
            "firm_id": firm_id,
            "client_id": client_id,
            "file_name": accepted.display_name,
            "description": label,
            "doc_type": doc_type,
            "file_path": storage_path,
            "file_size": len(accepted.content),
            "mime_type": accepted.content_type,
            "expiry_date": expiry,
            "version": version,
            "parent_document_id": parent_id,
            # The INTERNAL id (public.users), never the sign-in id: the column is a foreign key to users.
            "uploaded_by": current_user.get("id"),
            "financial_year": financial_year or None,
            "folder": filed_in,
            "content_sha256": digest,
        }).execute()
    except Exception:
        # The file is stored and the record is not: take the file out again, so nothing is left in the bucket that
        # nothing points at, and let the failure reach the caller as the failure it is.
        _take_out_again(firm_id, client_id, storage_path, operation="client_documents.upload_cleanup")
        raise
    row = (written.data or [{}])[0]
    _audit(current_user, row.get("id"), "upload", new={"file_name": accepted.display_name, "client_id": client_id,
                                                         "doc_type": doc_type, "version": version})
    # POST-A-204: the firm's "when a document is uploaded" workflows start, once per document; never undoes the upload.
    workflow_events.document_uploaded(firm_id, client_id, row, doc_type)
    return api_response(True, {"document": _public(row), "same_file_as": _same_file(db, firm_id, client_id, digest, row.get("id"))})


@router.get("/{doc_id}/download-url")
def client_document_link(
    doc_id: str,
    current_user: dict = Depends(rbac("document", "read")),
):
    """A signed link to one document, minted now. Stored links expire, so nothing keeps one."""
    row = _own_row(current_user, doc_id)
    if _USE_MOCK:
        return api_response(True, {"download_url": None})
    if not _owns_path(current_user["firm_id"], row["client_id"], row.get("file_path")):
        raise HTTPException(status_code=502, detail="The link to this document could not be made. Please try again.")
    links = _sign_many(current_user["firm_id"], row["client_id"], [row["file_path"]], LINK_SECONDS)
    url = links.get(row["file_path"])
    if not url:
        raise HTTPException(status_code=502, detail="The link to this document could not be made. Please try again.")
    personal_data_access.record(current_user, kind="document", what=f"document: {row.get('file_name') or doc_id}",
                                route="/api/client-documents/{doc_id}/download-url", client_id=row["client_id"],
                                record_type="client_document", record_id=doc_id)
    return api_response(True, {"download_url": url, "expires_in_seconds": LINK_SECONDS})


@router.delete("/{doc_id}")
def delete_client_document(
    doc_id: str,
    current_user: dict = Depends(rbac("document", "delete")),
):
    """Delete a document: the record is marked deleted, with who and when, and the file is KEPT (POST-B-017, migration 796), so
    a Partner can restore it. Partner only.

    Refused with the reason when something live still points at the record. Nothing is removed from storage here; the file
    of a deleted document goes only after the keeping window, which waits on the owner's list (S3)."""
    row = _own_row(current_user, doc_id)
    db = _db()
    if db is None:
        for r in _MOCK_ROWS:
            if r["id"] == doc_id:
                r["deleted_at"], r["deleted_by"] = _now_instant(), current_user.get("id")
        return api_response(True, {"deleted": True, "restorable": True})

    for what, query in _references(db, current_user["firm_id"], doc_id):
        try:
            held = query.execute().data or []
        except Exception as exc:  # noqa: BLE001
            # A check that cannot be made is not a check that passed: refuse, say why, and let them retry.
            capture_soft_failure(exc, operation="client_documents.reference_check")
            raise HTTPException(
                status_code=503,
                detail="This document was not deleted because the check that nothing still points at it could not be "
                       "made. Please try again.") from exc
        if held:
            raise HTTPException(
                status_code=409,
                detail=f"This document cannot be deleted because {what} still points at it. Remove that first.")

    try:
        gone = (privileged_for(db).table("client_documents")
                .update({"deleted_at": _now_instant(), "deleted_by": current_user.get("id")})
                .eq("id", doc_id).eq("firm_id", current_user["firm_id"]).is_("deleted_at", "null").execute())
    except Exception as exc:  # noqa: BLE001 - nothing was deleted; the database's words go to the log
        capture_soft_failure(exc, operation="client_documents.delete_record")
        raise HTTPException(status_code=409, detail="This document was not deleted. Reload to see what is there now.") from exc
    if not (gone.data or []):
        raise HTTPException(
            status_code=409,
            detail="This document was not deleted: it may already have been deleted by someone else. Reload to see what is there now.")
    _audit(current_user, doc_id, "delete", old={"file_name": row.get("file_name"), "client_id": row.get("client_id")})
    return api_response(True, {"deleted": True, "restorable": True})


class DocumentDetailsIn(BaseModel):
    """What may be changed on a stored document after it was uploaded (POST-A-203). Only the fields sent are changed; a folder
    sent as null moves the document to the client's top level."""
    description: Optional[str] = None
    folder: Optional[str] = None
    doc_type: Optional[str] = None
    financial_year: OptionalFYLabel = None


@router.patch("/{doc_id}")
def update_client_document(
    doc_id: str,
    body: DocumentDetailsIn,
    current_user: dict = Depends(rbac("document", "write")),
):
    """Rename a document, move it to a folder, change its type or its financial year. The change is made to every live version
    of it, so the history stays one document; the file itself and where it is stored do not change."""
    row = _own_row(current_user, doc_id)
    assert_partner_for_internal_id(row["client_id"], current_user)
    assert_client_access(current_user, row["client_id"])
    sent = body.model_fields_set
    changes: dict = {}
    if "description" in sent:
        label = " ".join(str(body.description or "").split())
        if not label:
            raise HTTPException(status_code=422, detail="Give the document a name.")
        if len(label) > 200:
            raise HTTPException(status_code=422, detail="A document's name can be at most 200 characters.")
        changes["description"] = label
    if "folder" in sent:
        changes["folder"] = _folder(body.folder)
    if "doc_type" in sent:
        changes["doc_type"] = doc_types.resolve(_db(), current_user["firm_id"], body.doc_type) or "Other"
    if "financial_year" in sent:
        changes["financial_year"] = body.financial_year or None
    if not changes:
        raise HTTPException(status_code=422, detail="Nothing to change was sent.")
    ids = _versions_of(current_user, row)
    db = _db()
    if db is None:
        for r in _MOCK_ROWS:
            if str(r["id"]) in ids and r["firm_id"] == current_user["firm_id"]:
                r.update(changes)
    else:
        (privileged_for(db).table("client_documents").update(changes)
         .in_("id", ids).eq("firm_id", current_user["firm_id"]).eq("client_id", row["client_id"])
         .is_("deleted_at", "null").execute())
    _audit(current_user, doc_id, "update",
           old={k: row.get(k) for k in changes}, new={**changes, "versions_changed": len(ids)})
    return api_response(True, {"document": _public({**row, **changes}), "versions_changed": len(ids)})


class DocumentTypeIn(BaseModel):
    name: str


@router.get("/types")
def list_document_types(current_user: dict = Depends(rbac("document", "read"))):
    """The six built-in types and the firm's own (POST-A-203)."""
    return api_response(True, {"built_in": list(CATEGORIES), "firm_types": doc_types.firm_types(_db(), current_user["firm_id"])})


@router.post("/types")
def add_document_type(body: DocumentTypeIn, current_user: dict = Depends(rbac("document", "write"))):
    """Add a document type to the firm. A name that is already a type, without case, is refused."""
    added = doc_types.add(_db(), current_user, body.name)
    log_event(current_user["firm_id"], "client_document_type", added.get("id"), "create",
              actor_id=current_user.get("auth_user_id"), actor_email=current_user.get("email"), new_data={"name": added.get("name")})
    return api_response(True, {"type": added})


@router.delete("/types/{type_id}")
def remove_document_type(type_id: str, current_user: dict = Depends(rbac("document", "write"))):
    """Remove one of the firm's own types; a type documents are filed under is refused with how many."""
    gone = doc_types.remove(_db(), current_user, type_id, _MOCK_ROWS)
    log_event(current_user["firm_id"], "client_document_type", type_id, "delete",
              actor_id=current_user.get("auth_user_id"), actor_email=current_user.get("email"), old_data={"name": gone.get("name")})
    return api_response(True, {"removed": gone})


@router.get("/deleted")
def list_deleted_client_documents(
    client_id: str = Query(...),
    current_user: dict = Depends(rbac("document", "delete")),
):
    """The client's deleted documents, most recently deleted first, with who deleted each and when: what a Partner may restore.
    Asks the permission a delete asks (`document:delete`), because restoring undoes one."""
    assert_client_access(current_user, client_id)
    db = _db()
    if db is None:
        rows = [dict(r) for r in _MOCK_ROWS if r["client_id"] == client_id and r["firm_id"] == current_user["firm_id"]
                and r.get("deleted_at")]
    else:
        firm_id = current_user["firm_id"]
        rows = fetch_all(
            lambda: privileged_for(db).table("client_documents").select(
                "id, client_id, file_name, description, doc_type, file_size, mime_type, financial_year, version, created_at, "
                "deleted_at, deleted_by")
            .eq("firm_id", firm_id).eq("client_id", client_id).not_.is_("deleted_at", "null"),
            "id", label="client_documents.deleted")
    names = _member_names(db, current_user["firm_id"], {r.get("deleted_by") for r in rows})
    out = []
    for r in rows:
        shown = {k: v for k, v in _public(r).items() if k not in ("file_path", "deleted_by")}
        shown["deleted_by_name"] = names.get(r.get("deleted_by"))
        out.append(shown)
    out.sort(key=lambda r: str(r.get("id") or ""))
    out.sort(key=lambda r: str(r.get("deleted_at") or ""), reverse=True)
    return api_response(True, {"documents": out, "returned": len(out)})


@router.post("/{doc_id}/restore")
def restore_client_document(
    doc_id: str,
    current_user: dict = Depends(rbac("document", "delete")),
):
    """Restore a deleted document: it is live again, in every list and (where it was shared) in the client's portal. Partner only,
    the permission a delete asks. One fixed 404 covers a missing id, a live document, another firm's and an unassigned client's."""
    db = _db()
    if db is None:
        row = next((r for r in _MOCK_ROWS if r["id"] == doc_id and r["firm_id"] == current_user["firm_id"] and r.get("deleted_at")),
                   None)
        if not row or not can_access_client(current_user, row.get("client_id")):
            raise HTTPException(status_code=404, detail="Deleted document not found")
        row["deleted_at"], row["deleted_by"] = None, None
        return api_response(True, {"restored": True})
    found = (privileged_for(db).table("client_documents").select("id, client_id, file_name")
             .eq("id", doc_id).eq("firm_id", current_user["firm_id"]).not_.is_("deleted_at", "null").limit(1).execute().data) or []
    if not found or not can_access_client(current_user, found[0].get("client_id")):
        raise HTTPException(status_code=404, detail="Deleted document not found")
    back = (privileged_for(db).table("client_documents").update({"deleted_at": None, "deleted_by": None})
            .eq("id", doc_id).eq("firm_id", current_user["firm_id"]).not_.is_("deleted_at", "null").execute())
    if not (back.data or []):
        raise HTTPException(status_code=409,
                            detail="This document was not restored: it may already have been restored. Reload to see what is there now.")
    _audit(current_user, doc_id, "restore", new={"file_name": found[0].get("file_name"), "client_id": found[0].get("client_id")})
    return api_response(True, {"restored": True})


def _member_names(db, firm_id: str, ids: set) -> dict:
    """{users.id: full name} for the members who deleted the documents listed, in one query. A member no longer on the books is
    absent, and the screen says the name is not recorded."""
    wanted = sorted(i for i in ids if i)
    if db is None or not wanted:
        return {}
    rows = (db.table("users").select("id, full_name").eq("firm_id", firm_id).in_("id", wanted).execute().data) or []
    return {r["id"]: r.get("full_name") for r in rows}


def _now_instant() -> str:
    """The instant of a delete, as the database stores it (UTC, aware): an instant, not a calendar day."""
    from datetime import datetime, timezone
    return datetime.now(timezone.utc).isoformat()


# ── small helpers ────────────────────────────────────────────────────────────

def _folder(value: Optional[str]) -> Optional[str]:
    """The folder to store for what the request named (`domain/documents/folders`), or a 422 in its own words."""
    try:
        return doc_folders.normalise(value)
    except doc_folders.FolderRefused as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


def _versions_of(current_user: dict, row: dict) -> list[str]:
    """The ids of every live version of this document: the chain `parent_document_id` links, read both ways from this one row,
    within its own client. A rename, a move or a new type applies to all of them, so the history stays one document."""
    db = _db()
    firm_id, client_id = current_user["firm_id"], row["client_id"]
    if db is None:
        rows = [r for r in _MOCK_ROWS if r["firm_id"] == firm_id and r["client_id"] == client_id and not r.get("deleted_at")]
    else:
        rows = fetch_all(
            lambda: privileged_for(db).table("client_documents").select("id, parent_document_id")
            .eq("firm_id", firm_id).eq("client_id", client_id).is_("deleted_at", "null"),
            "id", label="client_documents.versions")
    linked: dict[str, set[str]] = {}
    for r in rows:
        rid, parent = str(r.get("id")), r.get("parent_document_id")
        linked.setdefault(rid, set())
        if parent:
            linked[rid].add(str(parent))
            linked.setdefault(str(parent), set()).add(rid)
    seen, todo = set(), [str(row["id"])]
    while todo:
        rid = todo.pop()
        if rid in seen:
            continue
        seen.add(rid)
        todo.extend(linked.get(rid, ()))
    return sorted(seen & {str(r.get("id")) for r in rows})


def _expiry(value: Optional[str]) -> Optional[str]:
    """An expiry date as the calendar date it names, or None for none; a value that is not one is a 422."""
    if value is None or not str(value).strip():
        return None
    try:
        return date.fromisoformat(str(value).strip()).isoformat()
    except ValueError as exc:
        raise HTTPException(status_code=422, detail="expiry_date must be a calendar date (YYYY-MM-DD).") from exc


def _public(row: dict) -> dict:
    return {k: v for k, v in row.items() if k not in ("firm_id", "content_sha256")}


def _same_file(db, firm_id: str, client_id: str, digest: str, doc_id) -> list[dict]:
    """The client's other live documents holding this very file (POST-B-329). The upload has succeeded by now, so a read that fails is reported and
    answers with none."""
    try:
        return store_reads.same_content(db, firm_id, client_id, digest, but_not=doc_id, mock_rows=_MOCK_ROWS)
    except Exception as exc:  # noqa: BLE001 - a warning that could not be worked out must not look like a failed upload
        capture_soft_failure(exc, operation="client_documents.same_file")
        return []


def _audit(current_user: dict, doc_id, action: str, *, new: dict | None = None, old: dict | None = None) -> None:
    """The edit log, naming the person by their AUTH id (`audit_log.actor_id` takes that one). `log_event` never raises:
    the record is already written, and a failure to log it is reported by the logger and does not fail the request."""
    log_event(current_user["firm_id"], "client_document", doc_id, action,
              actor_id=current_user.get("auth_user_id"), actor_email=current_user.get("email"),
              new_data=new, old_data=old)

"""A client's document, found for a person who may see the client, or not found."""
from __future__ import annotations

from fastapi import HTTPException
from core import db_provider
from core.authz import can_access_client
from core.db_provider import privileged_for

def _db():
    return db_provider.request_db()


def _own_row(current_user: dict, doc_id: str) -> dict:
    """The record, if it is in the caller's firm and the caller is assigned to its client.

    One fixed 404 covers a missing id, another firm's and an unassigned client's, so the answer is not an existence
    oracle (`routers/documents._assert_document_scope` says the same)."""
    db = _db()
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

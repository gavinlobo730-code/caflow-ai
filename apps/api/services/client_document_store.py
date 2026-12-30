"""Reads of the one document store (`client_documents`) that are wider or narrower than one client's own list (POST-B-303, POST-B-329).

There were two stores. The practice's Documents page and a bank line's file box wrote a table of their own (`documents`), so a file kept there was in
neither the client's Documents tab nor the vault, and one kept there was not on the page. Everything is `client_documents` now; the routes that store,
open, delete and restore one are `routers/client_documents`.

Every statement names the firm and reads live documents only. In mock mode the rows are `MOCK_ROWS`, the list the routes write.
"""
from __future__ import annotations

import hashlib
from typing import Iterable, Optional

from core.db_paging import fetch_all
from core.db_provider import privileged_for

#: The storage bucket every client's document is kept in, under `{firm}/{client}/`.
BUCKET = "Documents"

#: The mock-mode store.
MOCK_ROWS: list[dict] = []


def fingerprint(content: bytes) -> str:
    """SHA-256 of a file's bytes: two files are the same file when these are equal, whatever they are called."""
    return hashlib.sha256(content).hexdigest()


def _live(rows: Iterable[dict], firm_id: Optional[str]) -> list[dict]:
    return [r for r in rows if r.get("firm_id") == firm_id and not r.get("deleted_at")]


def for_clients(db, firm_id: str, allowed: Optional[set], *, without: Optional[str] = None, mock_rows: Iterable[dict] = MOCK_ROWS) -> list[dict]:
    """Every live document of the firm's clients in `allowed` (None is all of them), newest first. `without` is the practice's own client, which is in
    no list across the firm's clients (guardrail G2); its documents are on My practice."""
    if db is None:
        rows = [dict(r) for r in _live(mock_rows, firm_id) if (allowed is None or r.get("client_id") in allowed) and r.get("client_id") != without]
    elif allowed is not None and not allowed:
        return []
    else:
        def query():
            q = (privileged_for(db).table("client_documents").select(
                "id, client_id, file_name, description, doc_type, file_size, mime_type, expiry_date, financial_year, uploaded_by, version, folder, "
                "created_at").eq("firm_id", firm_id).is_("deleted_at", "null"))
            if allowed is not None:
                q = q.in_("client_id", sorted(allowed))
            return q.neq("client_id", without) if without else q
        rows = fetch_all(query, "id", label="client_documents.firm")
    rows.sort(key=lambda r: str(r.get("id") or ""))
    rows.sort(key=lambda r: str(r.get("created_at") or ""), reverse=True)
    return rows


def a_live_document(db, firm_id: str, client_id: str, document_id: str, *, mock_rows: Iterable[dict] = MOCK_ROWS) -> Optional[dict]:
    """One document of this client that has not been deleted, or None: what a workflow the document started is given to read (POST-A-051)."""
    if db is None:
        return next((dict(r) for r in _live(mock_rows, firm_id) if r.get("client_id") == client_id and str(r.get("id")) == document_id), None)
    if not document_id:
        return None
    rows = (privileged_for(db).table("client_documents").select("id, client_id, file_name, file_path, mime_type, doc_type")
            .eq("id", document_id).eq("firm_id", firm_id).eq("client_id", client_id).is_("deleted_at", "null").limit(1).execute().data or [])
    return rows[0] if rows else None


def live_count(db, firm_id: str, client_id: str, *, mock_rows: Iterable[dict] = MOCK_ROWS) -> int:
    """How many live documents a client has."""
    if db is None:
        return sum(1 for r in _live(mock_rows, firm_id) if r.get("client_id") == client_id)
    res = (privileged_for(db).table("client_documents").select("id", count="exact")
           .eq("firm_id", firm_id).eq("client_id", client_id).is_("deleted_at", "null").limit(1).execute())
    count = getattr(res, "count", None)
    return int(count) if count is not None else len(res.data or [])


def same_content(db, firm_id: str, client_id: str, digest: str, *, but_not: Optional[str] = None, mock_rows: Iterable[dict] = MOCK_ROWS) -> list[dict]:
    """The client's live documents that hold exactly this file, newest first: what an upload is warned about, never refused for. A document stored before
    fingerprints were kept has none, so it is never named; a deleted one is not kept, so it is not named either."""
    if db is None:
        rows = [r for r in _live(mock_rows, firm_id) if r.get("client_id") == client_id and r.get("content_sha256") == digest]
        rows.sort(key=lambda r: str(r.get("created_at") or ""), reverse=True)
    else:
        rows = (privileged_for(db).table("client_documents").select("id, file_name, description, created_at")
                .eq("firm_id", firm_id).eq("client_id", client_id).eq("content_sha256", digest).is_("deleted_at", "null")
                .order("created_at", desc=True).order("id").limit(6).execute().data or [])
    return [{"id": r["id"], "file_name": r.get("file_name"), "description": r.get("description"), "created_at": r.get("created_at")}
            for r in rows if r.get("id") != but_not][:5]

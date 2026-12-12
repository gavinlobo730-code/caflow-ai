"""A client accepts a stored document from a link (POST-A-202, first slice).

A member of staff asks a client to accept one of the client's stored PDFs (a representation letter, an authorisation, a declaration).
The request records who it is for, until when the link works (the Indian day), the hash of the link's token (never the token, which is
shown once) and the SHA-256 of the document's bytes at that moment. The client opens the link, reads the document through a short-lived
file link, and accepts once (the name typed and the explicit consent) or declines with a reason. On acceptance the document's bytes are
read again and must still have the same fingerprint, so what was accepted is exactly what was asked; the signed copy (the document plus
an audit page, `services/document_acceptance_copy`) is stored in the client's own folder and named on the request.

Rows live in `document_acceptance_requests` (migration 833), read and written by the API's privileged client with the firm named.
"""
from __future__ import annotations

import logging
import os
import uuid
from datetime import date, datetime, timedelta, timezone
from typing import Optional

from fastapi import HTTPException

from core.ist_clock import ist_today
from domain.engagement import sign_token as token_form

_logger = logging.getLogger("caflow.document_acceptance")
_USE_MOCK = not os.environ.get("SUPABASE_URL")
_MOCK_ROWS: list[dict] = []
_MOCK_FILES: dict[str, bytes] = {}

BUCKET = "Documents"
MAX_DAYS = 90
VIEW_SECONDS = 600
def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _db():
    from core import db_provider
    return db_provider.service_db()


def _storage(firm_id: str, client_id: str):
    from core.storage_door import storage_folder
    return storage_folder(BUCKET, firm_id, client_id)


def _read_bytes(firm_id: str, client_id: str, path: str) -> bytes:
    if _USE_MOCK:
        if path not in _MOCK_FILES:
            raise LookupError("no such stored file")
        return _MOCK_FILES[path]
    return _storage(firm_id, client_id).download(path)


def _store_bytes(firm_id: str, client_id: str, path: str, content: bytes) -> None:
    if _USE_MOCK:
        _MOCK_FILES[path] = content
        return
    _storage(firm_id, client_id).upload(path, content, "application/pdf")


def _is_pdf(doc: dict) -> bool:
    return str(doc.get("mime_type") or "").lower() == "application/pdf" or str(doc.get("file_name") or "").lower().endswith(".pdf")


def expired(row: dict, today: Optional[date] = None) -> bool:
    try:
        return (today or ist_today()) > date.fromisoformat(str(row.get("expires_on"))[:10])
    except ValueError:
        # a request whose last day cannot be read is treated as past it: a link must not work for ever by accident
        return True


# ── Staff ─────────────────────────────────────────────────────────────────────────────────────────────────────────────────────

def ask(current_user: dict, doc: dict, recipient_name: str, days: int) -> dict:
    """Make the request for a stored PDF and answer it with the link's token (to be shown once)."""
    if not _is_pdf(doc):
        raise HTTPException(status_code=422, detail="Only a PDF can be sent for acceptance, because the signed copy adds a page to it.")
    name = (recipient_name or "").strip()
    if not name or len(name) > 200:
        raise HTTPException(status_code=422, detail="Name the person who is to accept it (at most 200 characters).")
    if not 1 <= int(days) <= MAX_DAYS:
        raise HTTPException(status_code=422, detail=f"The link may work for 1 to {MAX_DAYS} days.")
    firm_id, client_id = current_user["firm_id"], doc["client_id"]
    try:
        content = _read_bytes(firm_id, client_id, doc["file_path"])
    except Exception as exc:                                     # noqa: BLE001
        raise HTTPException(status_code=502, detail="The document could not be read from storage, so no link was made.") from exc
    from services.document_acceptance_copy import fingerprint
    token, stored = token_form.new_token()
    row = {"id": str(uuid.uuid4()), "firm_id": firm_id, "client_id": client_id, "document_id": doc["id"], "token_hash": stored,
           "status": "sent", "recipient_name": name, "expires_on": (ist_today() + timedelta(days=int(days))).isoformat(),
           "document_sha256": fingerprint(content), "created_by": current_user.get("id")}
    if _USE_MOCK:
        _MOCK_ROWS.append({**row, "created_at": _now(), "updated_at": _now()})
    else:
        _db().table("document_acceptance_requests").insert({
            "id": row["id"], "firm_id": firm_id, "client_id": client_id, "document_id": doc["id"], "token_hash": stored,
            "status": "sent", "recipient_name": name, "expires_on": row["expires_on"],
            "document_sha256": row["document_sha256"], "created_by": current_user.get("id"),
        }).execute()
    return {"request": _shown(row), "token": token}


def _shown(row: dict) -> dict:
    return {k: v for k, v in row.items() if k != "token_hash"}


def for_document(firm_id: str, document_id: str) -> list[dict]:
    if _USE_MOCK:
        rows = [dict(r) for r in _MOCK_ROWS if r["firm_id"] == firm_id and r["document_id"] == document_id]
    else:
        rows = (_db().table("document_acceptance_requests").select(
                "id, firm_id, client_id, document_id, status, recipient_name, expires_on, document_sha256, viewed_at, "
                "accepted_by_name, accepted_at, declined_at, declined_reason, signed_copy_path, created_by, created_at, updated_at")
                .eq("firm_id", firm_id).eq("document_id", document_id).order("created_at", desc=True).limit(50).execute().data) or []
    out = []
    for r in rows:
        r = _shown(r)
        r["expired"] = r.get("status") == "sent" and expired(r)
        out.append(r)
    return sorted(out, key=lambda r: str(r.get("created_at") or ""), reverse=True)


def get(firm_id: str, request_id: str) -> Optional[dict]:
    if _USE_MOCK:
        return next((dict(r) for r in _MOCK_ROWS if r["id"] == request_id and r["firm_id"] == firm_id), None)
    rows = (_db().table("document_acceptance_requests").select(
                "id, firm_id, client_id, document_id, status, recipient_name, expires_on, document_sha256, viewed_at, "
                "accepted_by_name, accepted_at, declined_at, declined_reason, signed_copy_path, created_by, created_at, updated_at")
            .eq("firm_id", firm_id).eq("id", request_id).limit(1).execute().data) or []
    return rows[0] if rows else None


def _update_while_sent(firm_id: str, request_id: str, changes: dict) -> Optional[dict]:
    """Write a change only while the request is still sent, so two answers at once cannot both land."""
    changes = {**changes, "updated_at": _now()}
    if _USE_MOCK:
        for r in _MOCK_ROWS:
            if r["id"] == request_id and r["firm_id"] == firm_id and r["status"] == "sent":
                r.update(changes)
                return dict(r)
        return None
    res = (_db().table("document_acceptance_requests").update(changes)
           .eq("id", request_id).eq("firm_id", firm_id).eq("status", "sent").execute())
    return (res.data or [None])[0]


def withdraw(current_user: dict, row: dict) -> dict:
    out = _update_while_sent(current_user["firm_id"], row["id"], {"status": "withdrawn"})
    if not out:
        raise HTTPException(status_code=409, detail="This request has already been answered or withdrawn.")
    return _shown(out)


def signed_copy_link(current_user: dict, row: dict) -> Optional[str]:
    path = row.get("signed_copy_path")
    if not path or _USE_MOCK:
        return None
    out = _storage(current_user["firm_id"], row["client_id"]).create_signed_url(path, 300)
    return (out or {}).get("signedURL") or (out or {}).get("signedUrl")


# ── The client, through the link ──────────────────────────────────────────────────────────────────────────────────────────────

def by_token(token: str) -> dict:
    stored = token_form.lookup_value(token) if token and len(token) >= 20 else None
    if stored is None:
        raise HTTPException(status_code=404, detail="This link is invalid or no longer works.")
    if _USE_MOCK:
        row = next((dict(r) for r in _MOCK_ROWS if r.get("token_hash") == stored), None)
    else:
        rows = (_db().table("document_acceptance_requests").select(
                "id, firm_id, client_id, document_id, status, recipient_name, expires_on, document_sha256, viewed_at, "
                "accepted_by_name, accepted_at, declined_at, declined_reason, signed_copy_path, created_by, created_at, updated_at, "
                "token_hash")
                .eq("token_hash", stored).limit(1).execute().data) or []
        row = rows[0] if rows else None
    if not row:
        raise HTTPException(status_code=404, detail="This link is invalid or no longer works.")
    return row


def document_of(row: dict) -> dict:
    """The stored document a request names, read by firm and client."""
    if _USE_MOCK:
        from routers.client_documents import _MOCK_ROWS as DOCS
        doc = next((d for d in DOCS if d["id"] == row["document_id"]), None)
    else:
        docs = (_db().table("client_documents").select("id, client_id, firm_id, file_name, file_path, mime_type")
                .eq("firm_id", row["firm_id"]).eq("client_id", row["client_id"]).eq("id", row["document_id"])
                .is_("deleted_at", "null").limit(1).execute().data) or []
        doc = docs[0] if docs else None
    if not doc:
        raise HTTPException(status_code=410, detail="The document this link was for is no longer kept. Ask your CA.")
    return doc


def firm_name(firm_id: str) -> str:
    if _USE_MOCK:
        return "Your Chartered Accountant"
    rows = _db().table("firms").select("name").eq("id", firm_id).limit(1).execute().data or []
    return (rows[0] if rows else {}).get("name") or "Your Chartered Accountant"


def note_viewed(row: dict) -> None:
    if row.get("viewed_at") or row.get("status") != "sent":
        return
    _update_while_sent(row["firm_id"], row["id"], {"viewed_at": _now()})


def view_link(row: dict, doc: dict) -> Optional[str]:
    if _USE_MOCK:
        return None
    out = _storage(row["firm_id"], row["client_id"]).create_signed_url(doc["file_path"], VIEW_SECONDS)
    return (out or {}).get("signedURL") or (out or {}).get("signedUrl")


def _assert_answerable(row: dict) -> None:
    if row.get("status") != "sent":
        raise HTTPException(status_code=409, detail="This request has already been answered or withdrawn.")
    if expired(row):
        raise HTTPException(status_code=410, detail="This link has passed its last day. Ask your CA for a new one.")


def accept(row: dict, name: str, consent: bool, ip: Optional[str], user_agent: Optional[str]) -> dict:
    from services import document_acceptance_copy as copy
    _assert_answerable(row)
    name = (name or "").strip()
    if not name or len(name) > 200:
        raise HTTPException(status_code=422, detail="Type your full name to accept (at most 200 characters).")
    if not consent:
        raise HTTPException(status_code=422, detail="Tick the box to say you accept this document.")
    doc = document_of(row)
    try:
        content = _read_bytes(row["firm_id"], row["client_id"], doc["file_path"])
    except Exception as exc:                                     # noqa: BLE001
        raise HTTPException(status_code=503, detail="The document cannot be read just now. Please try again in a moment.") from exc
    if copy.fingerprint(content) != row.get("document_sha256"):
        raise HTTPException(status_code=409, detail="The document has changed since this link was made, so it cannot be accepted. "
                                                    "Ask your CA for a new link.")
    accepted_at = _now()
    page = copy.audit_page(firm_name=firm_name(row["firm_id"]), document_name=str(doc.get("file_name") or "document"),
                           document_sha256=row["document_sha256"], accepted_by=name, accepted_at=accepted_at,
                           ip=ip, user_agent=user_agent, request_id=row["id"])
    path = f"{row['firm_id']}/{row['client_id']}/accepted/{row['id']}.pdf"
    _store_bytes(row["firm_id"], row["client_id"], path, copy.signed_copy(content, page))
    out = _update_while_sent(row["firm_id"], row["id"], {
        "status": "accepted", "accepted_by_name": name, "accepted_at": accepted_at, "accepted_ip": ip,
        "accepted_user_agent": (user_agent or "")[:500] or None, "signed_copy_path": path})
    if not out:
        raise HTTPException(status_code=409, detail="This request has already been answered or withdrawn.")
    return out


def decline(row: dict, reason: Optional[str]) -> dict:
    _assert_answerable(row)
    out = _update_while_sent(row["firm_id"], row["id"], {"status": "declined", "declined_at": _now(),
                                                         "declined_reason": (reason or "").strip()[:2000] or None})
    if not out:
        raise HTTPException(status_code=409, detail="This request has already been answered or withdrawn.")
    return out

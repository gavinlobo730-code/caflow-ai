"""The document types a firm files its clients' documents under (POST-A-203, migration 834).

Six are built in and were, until this slice, the only ones (`BUILT_IN`, the vault's tabs). A firm may add its own ("Sale deed",
"Board resolution") in `client_document_types`; the vocabulary a route accepts is the six plus the firm's. A firm's type is a
word stored in `client_documents.doc_type`, which has no constraint of its own, so a type in use is not removed: removing it
would leave documents filed under a word the screens no longer offer.

The table is the API's alone (row security on, no policy, no grant to the signed-in role), so every statement here goes through
the privileged client and names the firm.
"""
from __future__ import annotations

import uuid
from typing import Optional

from fastapi import HTTPException

from core.db_provider import privileged_for
from core.ist_clock import ist_now

#: The six categories the vault has always filed under, in the order its tabs show them.
BUILT_IN: tuple[str, ...] = ("Identity", "GST", "Income Tax", "MCA", "Financials", "Other")

MAX_NAME = 60

#: Mock mode's rows: (firm_id, row).
_MOCK: list[dict] = []


def clean_name(name: object) -> str:
    """The type's name as stored: trimmed, inner spaces folded, 1 to 60 characters, refused with a sentence otherwise."""
    text = " ".join(str(name or "").split())
    if not text:
        raise HTTPException(status_code=422, detail="Give the document type a name.")
    if len(text) > MAX_NAME:
        raise HTTPException(status_code=422, detail=f"A document type's name can be at most {MAX_NAME} characters.")
    return text


def firm_types(db, firm_id: str) -> list[dict]:
    """The firm's own types, as {id, name}, sorted by name without case."""
    if db is None:
        rows = [{"id": r["id"], "name": r["name"]} for r in _MOCK if r["firm_id"] == firm_id]
    else:
        rows = [{"id": r.get("id"), "name": r.get("name")} for r in
                (privileged_for(db).table("client_document_types").select("id, name")
                 .eq("firm_id", firm_id).limit(500).execute().data or [])]
    return sorted(rows, key=lambda r: (str(r.get("name") or "").lower(), str(r.get("id"))))


def vocabulary(db, firm_id: str) -> list[str]:
    """Every type a document of this firm may be filed under: the six built in, then the firm's own."""
    return list(BUILT_IN) + [r["name"] for r in firm_types(db, firm_id) if r.get("name") not in BUILT_IN]


def resolve(db, firm_id: str, doc_type: Optional[str]) -> Optional[str]:
    """The stored spelling of a type a request named, or a 422 that lists what may be named. None stays None."""
    if doc_type is None:
        return None
    wanted = " ".join(str(doc_type).split()).lower()
    for name in vocabulary(db, firm_id):
        if name.lower() == wanted:
            return name
    raise HTTPException(status_code=422, detail="That document type is not one of this firm's. Add it under Manage types first.")


def add(db, current_user: dict, name: object) -> dict:
    """Add a type to the firm. A name that is already a type, built in or the firm's, without case, is refused."""
    firm_id = current_user["firm_id"]
    text = clean_name(name)
    if any(text.lower() == existing.lower() for existing in vocabulary(db, firm_id)):
        raise HTTPException(status_code=409, detail=f"“{text}” is already a document type.")
    if db is None:
        row = {"id": str(uuid.uuid4()), "firm_id": firm_id, "name": text, "created_by": current_user.get("id"),
               "created_at": ist_now().isoformat()}
        _MOCK.append(row)
        return {"id": row["id"], "name": text}
    try:
        written = (privileged_for(db).table("client_document_types")
                   .insert({"firm_id": firm_id, "name": text, "created_by": current_user.get("id")}).execute())
    except Exception as exc:  # noqa: BLE001 - two people adding the same name at once: the unique index answers the second
        if "uq_client_document_types_firm_name" in str(exc):
            raise HTTPException(status_code=409, detail=f"“{text}” is already a document type.") from exc
        raise
    row = (written.data or [{}])[0]
    return {"id": row.get("id"), "name": row.get("name", text)}


def documents_filed_under(db, firm_id: str, name: str, mock_rows=()) -> int:
    """How many live documents of the firm are filed under this type. Mock mode counts the rows the caller hands over."""
    if db is None:
        return sum(1 for r in mock_rows if r["firm_id"] == firm_id and r.get("doc_type") == name and not r.get("deleted_at"))
    res = (privileged_for(db).table("client_documents").select("id", count="exact")
           .eq("firm_id", firm_id).eq("doc_type", name).is_("deleted_at", "null").limit(1).execute())
    count = getattr(res, "count", None)
    # A count the database did not give is the rows that came back, never nought: a type in use must not read as unused.
    return int(count) if count is not None else len(res.data or [])


def remove(db, current_user: dict, type_id: str, mock_rows=()) -> dict:
    """Remove one of the firm's own types. A built-in one cannot be removed, and a type documents are filed under is refused with
    how many, so nothing is left under a word the screens no longer offer."""
    firm_id = current_user["firm_id"]
    found = next((r for r in firm_types(db, firm_id) if r.get("id") == type_id), None)
    if not found:
        raise HTTPException(status_code=404, detail="Document type not found")
    filed = documents_filed_under(db, firm_id, found["name"], mock_rows)
    if filed:
        raise HTTPException(status_code=409, detail=(
            f"“{found['name']}” is the type of {filed} document{'s' if filed != 1 else ''}. "
            "Change their type first, then remove it."))
    if db is None:
        _MOCK[:] = [r for r in _MOCK if not (r["id"] == type_id and r["firm_id"] == firm_id)]
    else:
        (privileged_for(db).table("client_document_types").delete()
         .eq("id", type_id).eq("firm_id", firm_id).execute())
    return found

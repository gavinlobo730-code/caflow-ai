"""The catalogue item a prepared line names when what it bills is not taken out of stock.

Every document line names an item of the client's catalogue, and issuing a line that names a product takes that product out of stock. Two prepared
drafts bill something that has no stock to take: interest on a late payment, and goods that already moved between two of the client's own
registrations. Each names an item of its own, kept as one that is never stocked, found by its name or added the first time.
"""
from __future__ import annotations

from fastapi import HTTPException


def _said_alike(name) -> str:
    return " ".join(str(name or "").split()).lower()


def find_or_add(db, *, firm_id: str, client_id: str, name: str, notes: str, subject: str) -> str:
    """The id of this client's active item called `name`. A stocked product of that name is refused: `subject` could not go on it."""
    rows = (db.table("service_catalogue").select("id, name, kind, is_active").eq("firm_id", firm_id).eq("client_id", client_id)
            .eq("is_active", True).execute().data) or []
    held = next((r for r in rows if _said_alike(r.get("name")) == _said_alike(name)), None)
    if held:
        if (held.get("kind") or "service") != "service":
            raise HTTPException(status_code=422, detail=(
                f"This client already has a stocked product called '{name}'. {subject} cannot be put on a stock item: rename that product, then "
                "try again."))
        return held["id"]
    made = (db.table("service_catalogue").insert({
        "firm_id": firm_id, "client_id": client_id, "name": name, "kind": "service", "default_rate_paise": 0, "is_active": True,
        "notes": notes}).execute().data) or []
    if not made:
        raise HTTPException(status_code=500, detail=f"The '{name}' item could not be created.")
    return made[0]["id"]

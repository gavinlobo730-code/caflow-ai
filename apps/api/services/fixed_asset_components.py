"""A significant part of an asset, recorded as its component (POST-B-214, migration 825).

Schedule II to the Companies Act 2013, paragraph 4(a): the useful life in Part C is for the whole asset, and where the cost of a part is
significant to the asset's total cost and its useful life differs from the rest, that part's useful life is determined separately
(mandatory for financial years from 1 April 2015, paragraph 4(b)). Which part is significant is the CA's judgement about a specific
asset; this module only keeps the link between a component and its asset true.

A component is an ordinary register row with its own cost, life and depreciation, and `component_of` names the asset it is part of. The
database holds the shape (same client, one level, not itself); these doors add what the database does not know: the parent must be a live,
undisposed asset, and an asset is not disposed of or deleted while a component of it is still in the register, because the component would
be left as a part of nothing.
"""
from __future__ import annotations

from typing import Optional

from fastapi import HTTPException


def _rows(res) -> list:
    data = getattr(res, "data", None)
    return data if isinstance(data, list) else ([data] if data else [])


def parent_problem(db, firm_id: str, client_id: str, parent_id: Optional[str], *, asset_id: Optional[str] = None) -> Optional[str]:
    """Why `parent_id` cannot be the asset this one is a component of, in a sentence, or None. Read by firm AND client, so a sibling
    client's asset is "not found" in the same words as a missing one."""
    if not parent_id:
        return None
    if asset_id and parent_id == asset_id:
        return "An asset cannot be a component of itself."
    parent = _rows(db.table("fixed_assets").select("id, asset_code, asset_name, component_of, is_disposed")
                   .eq("id", parent_id).eq("firm_id", firm_id).eq("client_id", client_id)
                   .is_("deleted_at", "null").limit(1).execute())
    if not parent:
        return "The asset this is recorded as a component of was not found in this client's register."
    p = parent[0]
    if p.get("component_of"):
        return (f"{p.get('asset_code') or ''} {p.get('asset_name') or ''} is itself a component; record the part against the whole "
                "asset instead.").strip()
    if p.get("is_disposed"):
        return f"{p.get('asset_code') or 'That asset'} has been disposed of, so a part cannot be recorded against it."
    if asset_id and live_components(db, firm_id, client_id, asset_id):
        return "This asset has components of its own, so it cannot be recorded as a component of another asset."
    return None


def assert_parent(db, firm_id: str, client_id: str, parent_id: Optional[str], *, asset_id: Optional[str] = None) -> None:
    problem = parent_problem(db, firm_id, client_id, parent_id, asset_id=asset_id)
    if problem:
        raise HTTPException(status_code=422, detail=problem)


def live_components(db, firm_id: str, client_id: str, asset_id: str, *, undisposed_only: bool = False) -> list[dict]:
    """The components of `asset_id` still in the register (not deleted), oldest first; with `undisposed_only`, those not disposed of."""
    q = (db.table("fixed_assets").select("id, asset_code, asset_name, is_disposed")
         .eq("firm_id", firm_id).eq("client_id", client_id).eq("component_of", asset_id).is_("deleted_at", "null"))
    rows = _rows(q.execute())
    if undisposed_only:
        rows = [r for r in rows if not r.get("is_disposed")]
    return sorted(rows, key=lambda r: str(r.get("asset_code") or ""))


def _named(rows: list[dict]) -> str:
    return ", ".join(f"{r.get('asset_code') or ''} {r.get('asset_name') or ''}".strip() for r in rows)


def refuse_disposal_with_live_components(db, firm_id: str, client_id: str, asset_id: str) -> None:
    """An asset is disposed of after its components: each is a register row with its own carrying amount, and a component left in the
    register after its asset has gone would be depreciated as a part of nothing."""
    left = live_components(db, firm_id, client_id, asset_id, undisposed_only=True)
    if left:
        raise HTTPException(status_code=422, detail=(
            f"This asset has components still in use: {_named(left)}. Dispose of each component first (on the same day if they leave "
            "together), then the asset."))


def refuse_deletion_with_live_components(db, firm_id: str, client_id: str, asset_id: str) -> None:
    left = live_components(db, firm_id, client_id, asset_id)
    if left:
        raise HTTPException(status_code=422, detail=(
            f"This asset has components in the register: {_named(left)}. Delete them, or record them as whole assets, before deleting "
            "the asset."))

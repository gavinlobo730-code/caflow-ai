"""Customer groups that share a price list (POST-B-205, migration 876).

A group is a name and a price list, owned by one client. It exists so one list can be given to many customers at once; it is a pre-fill source and
nothing else, exactly as a price list is (`domain/sales/price_list.py`): no tax, no posting and no invoice already made changes.

A CUSTOMER'S OWN LIST COMES FIRST (`price_list.list_that_applies`). DELETING A GROUP deletes no customer: its members are then in none.

`db` is the privileged client the route opened after asking whether the person may see the client (`routers/price_lists._db`), and every read and
write names the firm and the client. Every write leaves an audit row, because the table has no audit trigger.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Optional

from fastapi import HTTPException

from core.db_paging import fetch_all
from domain.sales import price_list as D
from services.audit_service import log_event

NOT_FOUND = "That customer group was not found."


def _audit(firm_id: str, entity: str, entity_id: str, action: str, actor: Optional[dict], new_data: dict) -> None:
    """The edit log. `audit_log.actor_id` takes the AUTH id."""
    log_event(firm_id, entity, entity_id, action, actor_id=(actor or {}).get("auth_user_id"), actor_email=(actor or {}).get("email"),
              new_data=new_data)


def _get(db, firm_id: str, client_id: str, group_id: str) -> dict:
    rows = (db.table("customer_groups").select("id, name, price_list_id").eq("id", group_id).eq("firm_id", firm_id)
            .eq("client_id", client_id).limit(1).execute().data) or []
    if not rows:
        raise HTTPException(status_code=404, detail=NOT_FOUND)
    return rows[0]


def _name(db, firm_id: str, client_id: str, raw: str, *, other_than: Optional[str] = None) -> str:
    """The name as it is kept, or a refusal: blank, too long, or already a group of this client's."""
    problem = D.name_problem(raw)
    if problem:
        raise HTTPException(status_code=422, detail=problem.replace("price list", "customer group"))
    name = D.normalise_name(raw)
    if any(g["name"].lower() == name.lower() and g["id"] != other_than for g in list_groups(db, firm_id, client_id)):
        raise HTTPException(status_code=409, detail=f"This client already has a customer group called {name}.")
    return name


def _list_to_use(db, firm_id: str, client_id: str, price_list_id: Optional[str]) -> Optional[str]:
    """An active list of this client's, or none."""
    if not price_list_id:
        return None
    rows = (db.table("price_lists").select("id, is_active").eq("id", price_list_id).eq("firm_id", firm_id).eq("client_id", client_id)
            .limit(1).execute().data) or []
    if not rows:
        raise HTTPException(status_code=404, detail="Price list not found.")
    if not rows[0].get("is_active"):
        raise HTTPException(status_code=409, detail="That price list is archived. Restore it, or choose another.")
    return rows[0]["id"]


def list_groups(db, firm_id: str, client_id: str) -> list[dict]:
    rows = fetch_all(lambda: db.table("customer_groups").select("id, name, price_list_id").eq("firm_id", firm_id).eq("client_id", client_id),
                     key="id", label="customer_groups.list")
    return sorted(rows, key=lambda g: str(g.get("name") or "").lower())


def group_of(db, firm_id: str, client_id: str, customer: dict) -> Optional[dict]:
    """The group a customer row is in. None for a customer in none, and nothing is read for one."""
    if not customer.get("customer_group_id"):
        return None
    rows = (db.table("customer_groups").select("id, name, price_list_id").eq("id", customer["customer_group_id"]).eq("firm_id", firm_id)
            .eq("client_id", client_id).limit(1).execute().data) or []
    return rows[0] if rows else None


def create(db, firm_id: str, client_id: str, name: str, price_list_id: Optional[str], *, actor: dict) -> dict:
    row = (db.table("customer_groups").insert({
        "firm_id": firm_id, "client_id": client_id, "name": _name(db, firm_id, client_id, name),
        "price_list_id": _list_to_use(db, firm_id, client_id, price_list_id), "created_by": actor.get("id")}).execute().data or [{}])[0]
    _audit(firm_id, "customer_group", row.get("id") or "", "create", actor, {"client_id": client_id, "name": row.get("name"),
                                                                            "price_list_id": row.get("price_list_id")})
    return row


def update(db, firm_id: str, client_id: str, group_id: str, changes: dict, *, actor: dict) -> dict:
    """Rename a group or change its list. `price_list_id` sent as null takes the list away."""
    held = _get(db, firm_id, client_id, group_id)
    name = _name(db, firm_id, client_id, changes["name"], other_than=group_id) if changes.get("name") is not None else held["name"]
    price_list_id = _list_to_use(db, firm_id, client_id, changes["price_list_id"]) if "price_list_id" in changes else held.get("price_list_id")
    (db.table("customer_groups").update({"name": name, "price_list_id": price_list_id, "updated_at": datetime.now(timezone.utc).isoformat()})
     .eq("id", group_id).eq("firm_id", firm_id).eq("client_id", client_id).execute())
    _audit(firm_id, "customer_group", group_id, "update", actor, {"name": name, "price_list_id": price_list_id, "was": held})
    return {"id": group_id, "name": name, "price_list_id": price_list_id}


def delete(db, firm_id: str, client_id: str, group_id: str, *, actor: dict) -> dict:
    """Delete a group. Its customers stay and are in none (the key sets their link to null)."""
    held = _get(db, firm_id, client_id, group_id)
    db.table("customer_groups").delete().eq("id", group_id).eq("firm_id", firm_id).eq("client_id", client_id).execute()
    _audit(firm_id, "customer_group", group_id, "delete", actor, {"was": held})
    return {"id": group_id, "deleted": True}


def put_customer_in(db, firm_id: str, client_id: str, customer_id: str, group_id: Optional[str], *, actor: dict) -> dict:
    """Put a customer in a group, or (with None) take it out of the one it is in."""
    found = (db.table("customers").select("id, name").eq("id", customer_id).eq("firm_id", firm_id).eq("client_id", client_id)
             .limit(1).execute().data) or []
    if not found:
        raise HTTPException(status_code=404, detail="Customer not found.")
    group = _get(db, firm_id, client_id, group_id) if group_id else None
    (db.table("customers").update({"customer_group_id": group["id"] if group else None})
     .eq("id", customer_id).eq("firm_id", firm_id).eq("client_id", client_id).execute())
    _audit(firm_id, "customer", customer_id, "customer_group_set", actor, {"customer_group_id": group["id"] if group else None})
    return {"customer_id": customer_id, "customer_name": found[0].get("name"), "customer_group_id": group["id"] if group else None,
            "customer_group_name": group["name"] if group else None}

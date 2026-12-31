"""Bills of materials: keeping a client's recipes (POST-B-217, migration 812).

The rule is `domain/inventory/bill_of_materials.py`; read its header first. This module reads the catalogue and the other recipes
the rule needs, says every refusal in words BEFORE anything is written, and saves a recipe through `save_bill_of_materials`, the one
database function that writes a header and its lines in one transaction.

Every read and write carries `firm_id` and `client_id`: a recipe is one client's, because a catalogue item is (migration 182). The
database refuses an item of another client, or a service, as the second lock (812's trigger); here the same facts come back as a
sentence naming the line. A recipe of another client, or one that does not exist, or an id that is not an id at all, is "not found"
in the same words.

`db` is the API's privileged client labelled with the person of the request (`core.db_provider.privileged_for`), so the change-log
trigger on both tables records who changed a recipe (migration 547).
"""
from __future__ import annotations

import logging
from decimal import Decimal
from typing import Optional

from fastapi import HTTPException

from core.db_paging import fetch_all, fetch_all_in, fetch_window
from core.list_window import MAX_LIST_LIMIT, probe, split
from domain.inventory import bill_of_materials as D
from services.named_row_ownership import rows_of

_logger = logging.getLogger("caflow.bill_of_materials")

RECIPE_LIST_MAX = MAX_LIST_LIMIT

_NOT_FOUND = "That recipe was not found for this client."


def _not_found() -> HTTPException:
    return HTTPException(status_code=404, detail=_NOT_FOUND)


def _quantity(value) -> Optional[str]:
    """A NUMERIC as the API sends a quantity: a string of the decimal, so 2.5 is never 2.4999999."""
    return format(Decimal(str(value)).normalize(), "f") if value is not None else None


def _items(db, firm_id: str, client_id: str, ids) -> dict[str, dict]:
    """The catalogue rows of these ids that are this firm's and this client's, by lower-case id."""
    wanted = sorted({str(i).strip() for i in ids if i and str(i).strip()})
    if not wanted:
        return {}
    rows = fetch_all_in(
        lambda: (db.table("service_catalogue").select("id, name, unit, kind, is_active")
                 .eq("firm_id", firm_id).eq("client_id", client_id)),
        "id", wanted, label="bill_of_materials.items")
    return {str(r["id"]).lower(): r for r in rows}


def _goods_refusals(items: dict[str, dict], finished_item_id: str, components: list[dict]) -> list[str]:
    """Why an item the recipe names cannot be in it: not this client's (or not an item at all), or a service."""
    out: list[str] = []
    finished = items.get(str(finished_item_id).strip().lower())
    if finished is None:
        out.append("The item this recipe makes is not in this client's catalogue.")
    elif finished.get("kind") != "good":
        out.append(f"{finished.get('name') or 'The item this recipe makes'} is a service. A recipe makes goods the client keeps "
                   "in stock.")
    for n, line in enumerate(components, 1):
        row = items.get(str(line.get("component_item_id") or "").strip().lower())
        if row is None:
            out.append(f"Line {n} names an item that is not in this client's catalogue.")
        elif row.get("kind") != "good":
            out.append(f"Line {n} names {row.get('name') or 'an item'}, which is a service. A recipe's components are goods the "
                       "client keeps in stock.")
    return out


def _live_headers(db, firm_id: str, client_id: str) -> list[dict]:
    return fetch_all(lambda: (db.table("bills_of_materials").select("id, finished_item_id, name")
                              .eq("firm_id", firm_id).eq("client_id", client_id).is_("archived_at", "null")),
                     label="bill_of_materials.live")


def _components_of(db, firm_id: str, client_id: str, recipe_ids) -> list[dict]:
    ids = sorted({str(i) for i in recipe_ids})
    if not ids:
        return []
    return fetch_all_in(
        lambda: (db.table("bill_of_materials_components")
                 .select("id, bill_of_materials_id, line_no, component_item_id, quantity, notes")
                 .eq("firm_id", firm_id).eq("client_id", client_id)),
        "bill_of_materials_id", ids, label="bill_of_materials.components")


def _made_of(db, firm_id: str, client_id: str, headers: list[dict], skip_recipe: Optional[str]) -> dict[str, set[str]]:
    """Each item with a live recipe (the one being saved left out) to the components across its live recipes."""
    live = [h for h in headers if str(h["id"]) != str(skip_recipe or "")]
    finished_of = {str(h["id"]): str(h["finished_item_id"]) for h in live}
    out: dict[str, set[str]] = {}
    for c in _components_of(db, firm_id, client_id, finished_of):
        item = finished_of.get(str(c["bill_of_materials_id"]))
        if item:
            out.setdefault(item, set()).add(str(c["component_item_id"]))
    return out


def _header(db, firm_id: str, client_id: str, recipe_id: str) -> dict:
    rows = rows_of(db.table("bills_of_materials").select(
                    "id, client_id, finished_item_id, name, output_quantity, notes, archived_at, archived_by, created_by, created_at, "
                    "updated_by, updated_at")
                   .eq("id", recipe_id).eq("firm_id", firm_id).eq("client_id", client_id).limit(1))
    if not rows:
        raise _not_found()
    return rows[0]


def _shape(header: dict, items: dict[str, dict], components: Optional[list[dict]] = None, *,
           component_count: Optional[int] = None) -> dict:
    finished = items.get(str(header["finished_item_id"]).lower()) or {}
    out = {
        "id": header["id"], "client_id": header["client_id"], "name": header["name"],
        "finished_item_id": header["finished_item_id"], "finished_item_name": finished.get("name"),
        "finished_item_unit": finished.get("unit"), "output_quantity": _quantity(header["output_quantity"]),
        "notes": header.get("notes"), "archived_at": header.get("archived_at"),
        "created_at": header.get("created_at"), "updated_at": header.get("updated_at"),
    }
    if components is not None:
        out["components"] = [{
            "line_no": c["line_no"], "component_item_id": c["component_item_id"],
            "component_item_name": (items.get(str(c["component_item_id"]).lower()) or {}).get("name"),
            "component_item_unit": (items.get(str(c["component_item_id"]).lower()) or {}).get("unit"),
            "quantity": _quantity(c["quantity"]), "notes": c.get("notes"),
        } for c in sorted(components, key=lambda c: int(c["line_no"]))]
        out["component_count"] = len(out["components"])
    else:
        out["component_count"] = component_count
    return out


# ── Reads ────────────────────────────────────────────────────────────────────

def list_recipes(db, firm_id: str, client_id: str, *, finished_item_id: Optional[str] = None,
                 include_archived: bool = False, limit: int, offset: int = 0) -> dict:
    """A window of the client's recipes in name order (then id, so two requests neither repeat nor skip one), each with its
    finished item and how many components it has, and whether more recipes exist beyond the window."""
    def base():
        q = (db.table("bills_of_materials").select(
                    "id, client_id, finished_item_id, name, output_quantity, notes, archived_at, archived_by, created_by, created_at, "
                    "updated_by, updated_at")
             .eq("firm_id", firm_id).eq("client_id", client_id))
        if finished_item_id:
            q = q.eq("finished_item_id", finished_item_id)
        return q if include_archived else q.is_("archived_at", "null")
    try:
        rows, has_more = split(fetch_window(base, "name", count=probe(limit), start=offset, desc=False), limit)
    except Exception as exc:
        if finished_item_id and "22P02" in str(exc):   # an item id that is not an id names no recipe
            rows, has_more = [], False
        else:
            raise
    counts: dict[str, int] = {}
    for c in _components_of(db, firm_id, client_id, [r["id"] for r in rows]):
        counts[str(c["bill_of_materials_id"])] = counts.get(str(c["bill_of_materials_id"]), 0) + 1
    items = _items(db, firm_id, client_id, [r["finished_item_id"] for r in rows])
    return {"recipes": [_shape(r, items, component_count=counts.get(str(r["id"]), 0)) for r in rows],
            "has_more": has_more, "limit": limit, "max_limit": RECIPE_LIST_MAX}


def get_recipe(db, firm_id: str, client_id: str, recipe_id: str) -> dict:
    """One recipe with its components in the order written, each named and with its unit."""
    header = _header(db, firm_id, client_id, recipe_id)
    components = _components_of(db, firm_id, client_id, [header["id"]])
    items = _items(db, firm_id, client_id, [header["finished_item_id"]] + [c["component_item_id"] for c in components])
    return _shape(header, items, components)


# ── Writes ───────────────────────────────────────────────────────────────────

def _refuse(sentences: list[str]) -> None:
    if sentences:
        raise HTTPException(status_code=422, detail=" ".join(sentences))


def save_recipe(db, firm_id: str, client_id: str, payload: dict, actor: dict, recipe_id: Optional[str] = None) -> dict:
    """Create a recipe, or replace a live one's name, quantity, notes and components. Every refusal is said before anything is
    written: the rule's own (`problems`), the catalogue's (the client's goods), the name (one live recipe of a name per item), what
    an existing recipe makes (it cannot change), and a loop through other recipes."""
    components = [dict(c) for c in (payload.get("components") or [])]
    finished_item_id = str(payload.get("finished_item_id") or "").strip()
    _refuse(D.problems(name=payload.get("name"), finished_item_id=finished_item_id,
                       output_quantity=payload.get("output_quantity"), notes=payload.get("notes"), components=components))

    existing = _header(db, firm_id, client_id, recipe_id) if recipe_id else None
    if existing is not None:
        if existing.get("archived_at"):
            raise HTTPException(status_code=409, detail="This recipe is archived, and an archived recipe is not edited. Make a "
                                                        "new recipe instead.")
        if str(existing["finished_item_id"]).lower() != finished_item_id.lower():
            raise HTTPException(status_code=422, detail="A recipe's item cannot be changed. Make a new recipe for the other item.")

    items = _items(db, firm_id, client_id, [finished_item_id] + [c.get("component_item_id") for c in components])
    _refuse(_goods_refusals(items, finished_item_id, components))

    headers = _live_headers(db, firm_id, client_id)
    name = str(payload.get("name")).strip()
    if any(str(h["finished_item_id"]).lower() == finished_item_id.lower() and str(h["id"]) != str(recipe_id or "")
           and str(h.get("name") or "").strip().lower() == name.lower() for h in headers):
        raise HTTPException(status_code=409, detail=f"This item already has a recipe called {name}. Choose another name, or "
                                                    "edit that recipe.")

    chain = D.cycle_through(finished_item_id, [c["component_item_id"] for c in components],
                            _made_of(db, firm_id, client_id, headers, recipe_id))
    if chain:
        names = {k: v.get("name") for k, v in _items(db, firm_id, client_id, chain).items()}
        raise HTTPException(status_code=422, detail=D.cycle_sentence(chain, names))

    try:
        saved = db.rpc("save_bill_of_materials", {
            "p_firm_id": firm_id, "p_client_id": client_id, "p_recipe_id": recipe_id,
            "p_finished_item_id": finished_item_id, "p_name": name,
            "p_output_quantity": str(payload.get("output_quantity")), "p_notes": payload.get("notes"),
            "p_components": [{"component_item_id": c["component_item_id"], "quantity": str(c["quantity"]),
                              "notes": c.get("notes")} for c in components],
            "p_actor": (actor or {}).get("id"),
        }).execute().data
    except Exception as exc:
        text = str(exc)
        if "recipe_not_found" in text:
            raise _not_found() from exc
        if "23505" in text or "duplicate key" in text:
            raise HTTPException(status_code=409, detail=f"This item already has a recipe called {name}. Choose another name, "
                                                        "or edit that recipe.") from exc
        _logger.error("save_bill_of_materials failed for client %s: %s", client_id, exc)
        raise HTTPException(status_code=500, detail="The recipe could not be saved. Nothing was changed; please try again.") from exc
    new_id = saved if isinstance(saved, str) else (recipe_id or (saved[0] if isinstance(saved, list) and saved else None))
    return get_recipe(db, firm_id, client_id, str(new_id))


def archive_recipe(db, firm_id: str, client_id: str, recipe_id: str, actor: dict, now_iso: str) -> dict:
    """Archive a live recipe: it is offered for nothing new and stays readable. A recipe is never deleted."""
    header = _header(db, firm_id, client_id, recipe_id)
    if header.get("archived_at"):
        return _shape(header, _items(db, firm_id, client_id, [header["finished_item_id"]]), component_count=None)
    rows = (db.table("bills_of_materials").update({"archived_at": now_iso, "archived_by": (actor or {}).get("id"),
                                                   "updated_by": (actor or {}).get("id"), "updated_at": now_iso})
            .eq("id", recipe_id).eq("firm_id", firm_id).eq("client_id", client_id).is_("archived_at", "null")
            .execute().data) or []
    if not rows:
        raise _not_found()
    return get_recipe(db, firm_id, client_id, recipe_id)


def recipes_naming_item(db, firm_id: str, client_id: str, item_id: str) -> int:
    """How many live recipes name this item, as what they make or as a component. The catalogue's "is this item still used?"
    check asks it."""
    headers = _live_headers(db, firm_id, client_id)
    live = {str(h["id"]) for h in headers}
    making = sum(1 for h in headers if str(h["finished_item_id"]).lower() == str(item_id).lower())
    using = {str(c["bill_of_materials_id"]) for c in _components_of(db, firm_id, client_id, live)
             if str(c["component_item_id"]).lower() == str(item_id).lower()}
    return making + len(using)

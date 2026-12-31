"""Production runs: keeping and posting them (POST-B-217, migration 813).

The rule is `domain/inventory/production.py`; read its header first. This module keeps a run as a draft, scales a recipe into a
run's components, and POSTS a run: each component out of stock on the client's own cost formula, the finished good in at their
value plus the conversion recorded, and one journal for the conversion (Dr Inventory, Cr each expense account it was booked to).

POSTING IS RESUMABLE AND MOVES NOTHING TWICE. A run is claimed (draft -> posting) before its first movement, and each step records
what it did on the run's own rows: a component line keeps its movement's id and value, the run keeps the output movement and the
journal. A posting that stops (a refused ledger row, a dropped connection) leaves the run in `posting` with the sentence a person
reads, and posting it again finishes it: a line that already has its movement is skipped, and a line whose movement was written but
whose id was not recorded (the request died between the two) is found in the stock ledger by the run and the item and adopted,
never written again. The journal is posted under a number the kernel dedupes, so a second attempt finds the first.

EVERY REFUSAL COMES BEFORE THE FIRST MOVEMENT: the run's own rules, the catalogue (the client's goods), the accounts (the client's or
the firm's, and expense accounts), the period (the firm's locked year and the client's closed year-end; a run feeds no return, so a
filed return does not lock it), and the stock (a component the run would take more of than is held at its date or today).

Every read and write carries `firm_id` and `client_id`. `db` is the API's privileged client labelled with the person of the request
(`core.db_provider.privileged_for`), so the change-log triggers name who saved and who posted.
"""
from __future__ import annotations

import logging
from datetime import datetime, timezone
from decimal import Decimal
from typing import Optional

from fastapi import HTTPException

from core.db_paging import fetch_all, fetch_all_in, fetch_window
from core.ist_clock import ist_today
from core.list_window import MAX_LIST_LIMIT, probe, split
from core.observability import capture_posting_failure
from domain.accounting import journal_source as JS
from domain.day_text import day_text
from domain.inventory import production as D
from services.audit_service import log_event
from services.named_row_ownership import rows_of

_logger = logging.getLogger("caflow.production")

RUN_LIST_MAX = MAX_LIST_LIMIT
NUMBER_PREFIX = "PRD-"
SOURCE_TYPE = JS.PRODUCTION_VOUCHER
CONSUMPTION, OUTPUT, REVERSAL = "production_consumption", "production_output", "production_reversal"
_NOT_FOUND = "That production run was not found for this client."


def _not_found() -> HTTPException:
    return HTTPException(status_code=404, detail=_NOT_FOUND)


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _quantity(value) -> Optional[str]:
    return format(Decimal(str(value)).normalize(), "f") if value is not None else None


def _refuse(sentences: list[str]) -> None:
    if sentences:
        raise HTTPException(status_code=422, detail=" ".join(sentences))


# ── Reads ────────────────────────────────────────────────────────────────────

def _header(db, firm_id: str, client_id: str, run_id: str) -> dict:
    rows = rows_of(db.table("production_vouchers").select(
        "id, client_id, voucher_no, production_date, bill_of_materials_id, finished_item_id, quantity_produced, status, "
        "components_value_paise, conversion_paise, output_value_paise, output_movement_id, journal_entry_id, posting_stopped, "
        "notes, created_at, updated_at, posted_at, reversal_reason, reversal_output_movement_id, reversal_journal_entry_id, "
        "reversed_at, other_outputs_value_paise")
        .eq("id", run_id).eq("firm_id", firm_id).eq("client_id", client_id).limit(1))
    if not rows:
        raise _not_found()
    return rows[0]


def _components(db, firm_id: str, client_id: str, run_ids) -> list[dict]:
    ids = sorted({str(i) for i in run_ids})
    if not ids:
        return []
    return fetch_all_in(
        lambda: (db.table("production_voucher_components")
                 .select("id, production_voucher_id, line_no, component_item_id, quantity, value_paise, movement_id, "
                         "reversal_movement_id")
                 .eq("firm_id", firm_id).eq("client_id", client_id)),
        "production_voucher_id", ids, label="production.components")


def _outputs(db, firm_id: str, client_id: str, run_id: str) -> list[dict]:
    return fetch_all(lambda: (db.table("production_voucher_outputs")
                              .select("id, production_voucher_id, line_no, output_item_id, kind, quantity, value_paise, basis, "
                                      "movement_id, reversal_movement_id")
                              .eq("firm_id", firm_id).eq("client_id", client_id).eq("production_voucher_id", run_id)),
                     label="production.outputs")


def _costs(db, firm_id: str, client_id: str, run_id: str) -> list[dict]:
    return fetch_all(lambda: (db.table("production_voucher_costs")
                              .select("id, production_voucher_id, line_no, account_id, description, amount_paise")
                              .eq("firm_id", firm_id).eq("client_id", client_id).eq("production_voucher_id", run_id)),
                     label="production.costs")


def _items(db, firm_id: str, client_id: str, ids) -> dict[str, dict]:
    wanted = sorted({str(i).strip() for i in ids if i and str(i).strip()})
    if not wanted:
        return {}
    rows = fetch_all_in(
        lambda: (db.table("service_catalogue").select("id, name, unit, kind, is_active")
                 .eq("firm_id", firm_id).eq("client_id", client_id)),
        "id", wanted, label="production.items")
    return {str(r["id"]).lower(): r for r in rows}


def _accounts(db, firm_id: str, client_id: str, ids) -> dict[str, dict]:
    """The accounts of these ids that are this firm's and either this client's or firm-level."""
    wanted = sorted({str(i).strip() for i in ids if i and str(i).strip()})
    if not wanted:
        return {}
    rows = fetch_all_in(
        lambda: (db.table("chart_of_accounts").select("id, account_name, account_type, client_id, is_active")
                 .eq("firm_id", firm_id)),
        "id", wanted, label="production.accounts")
    return {str(r["id"]).lower(): r for r in rows if r.get("client_id") in (None, client_id)}


def _shape(header: dict, items: dict, components: Optional[list] = None, costs: Optional[list] = None,
           accounts: Optional[dict] = None, outputs: Optional[list] = None) -> dict:
    finished = items.get(str(header["finished_item_id"]).lower()) or {}
    out = {
        "id": header["id"], "client_id": header["client_id"], "voucher_no": header["voucher_no"],
        "production_date": header["production_date"], "bill_of_materials_id": header.get("bill_of_materials_id"),
        "finished_item_id": header["finished_item_id"], "finished_item_name": finished.get("name"),
        "finished_item_unit": finished.get("unit"), "quantity_produced": _quantity(header["quantity_produced"]),
        "status": header["status"], "components_value_paise": header.get("components_value_paise"),
        "conversion_paise": int(header.get("conversion_paise") or 0), "output_value_paise": header.get("output_value_paise"),
        "unit_cost_paise": (D.unit_cost_paise(header["output_value_paise"], header["quantity_produced"])
                            if header.get("output_value_paise") is not None else None),
        "journal_entry_id": header.get("journal_entry_id"), "posting_stopped": header.get("posting_stopped"),
        "notes": header.get("notes"), "created_at": header.get("created_at"), "posted_at": header.get("posted_at"),
        "reversal_reason": header.get("reversal_reason"), "reversal_journal_entry_id": header.get("reversal_journal_entry_id"),
        "reversed_at": header.get("reversed_at"), "other_outputs_value_paise": header.get("other_outputs_value_paise"),
    }
    if components is not None:
        out["components"] = [{
            "line_no": c["line_no"], "component_item_id": c["component_item_id"],
            "component_item_name": (items.get(str(c["component_item_id"]).lower()) or {}).get("name"),
            "component_item_unit": (items.get(str(c["component_item_id"]).lower()) or {}).get("unit"),
            "quantity": _quantity(c["quantity"]), "value_paise": c.get("value_paise"),
        } for c in sorted(components, key=lambda c: int(c["line_no"]))]
    if outputs is not None:
        out["outputs"] = [{
            "line_no": o["line_no"], "output_item_id": o["output_item_id"], "kind": o["kind"],
            "output_item_name": (items.get(str(o["output_item_id"]).lower()) or {}).get("name"),
            "output_item_unit": (items.get(str(o["output_item_id"]).lower()) or {}).get("unit"),
            "quantity": _quantity(o["quantity"]), "value_paise": int(o["value_paise"]), "basis": o["basis"],
        } for o in sorted(outputs, key=lambda o: int(o["line_no"]))]
    if costs is not None:
        out["costs"] = [{
            "line_no": c["line_no"], "account_id": c["account_id"],
            "account_name": ((accounts or {}).get(str(c["account_id"]).lower()) or {}).get("account_name"),
            "description": c["description"], "amount_paise": int(c["amount_paise"]),
        } for c in sorted(costs, key=lambda c: int(c["line_no"]))]
    return out


def list_runs(db, firm_id: str, client_id: str, *, limit: int, offset: int = 0) -> dict:
    """A window of the client's runs, latest date first (then id, so two requests neither repeat nor skip one)."""
    rows, has_more = split(fetch_window(
        lambda: (db.table("production_vouchers").select(
            "id, client_id, voucher_no, production_date, bill_of_materials_id, finished_item_id, quantity_produced, status, "
            "components_value_paise, conversion_paise, output_value_paise, output_movement_id, journal_entry_id, "
            "posting_stopped, notes, created_at, updated_at, posted_at")
                 .eq("firm_id", firm_id).eq("client_id", client_id)),
        "production_date", count=probe(limit), start=offset, desc=True, id_desc=True), limit)
    items = _items(db, firm_id, client_id, [r["finished_item_id"] for r in rows])
    return {"runs": [_shape(r, items) for r in rows], "has_more": has_more, "limit": limit, "max_limit": RUN_LIST_MAX}


def get_run(db, firm_id: str, client_id: str, run_id: str) -> dict:
    header = _header(db, firm_id, client_id, run_id)
    components = _components(db, firm_id, client_id, [header["id"]])
    costs = _costs(db, firm_id, client_id, header["id"])
    outputs = _outputs(db, firm_id, client_id, header["id"])
    items = _items(db, firm_id, client_id, [header["finished_item_id"]] + [c["component_item_id"] for c in components]
                   + [o["output_item_id"] for o in outputs])
    accounts = _accounts(db, firm_id, client_id, [c["account_id"] for c in costs])
    return _shape(header, items, components, costs, accounts, outputs)


def recipe_lines(db, firm_id: str, client_id: str, recipe_id: str, quantity_produced: str) -> dict:
    """A recipe's components scaled to a run that makes `quantity_produced`, for the form to fill in. Reads only."""
    from services import bill_of_materials_service as boms
    recipe = boms.get_recipe(db, firm_id, client_id, recipe_id)
    problem = D.quantity_problem(quantity_produced, "The quantity made")
    if problem:
        raise HTTPException(status_code=422, detail=problem)
    scaled = D.scaled_components(recipe["output_quantity"], recipe["components"], quantity_produced)
    names = {c["component_item_id"]: (c["component_item_name"], c["component_item_unit"]) for c in recipe["components"]}
    return {"bill_of_materials_id": recipe["id"], "finished_item_id": recipe["finished_item_id"],
            "quantity_produced": quantity_produced,
            "components": [{**s, "component_item_name": names[s["component_item_id"]][0],
                            "component_item_unit": names[s["component_item_id"]][1]} for s in scaled],
            "rounded_note": ("A quantity marked rounded was kept to three decimals, the stock ledger's own; change it before "
                             "saving if the run used a different figure.") if any(s["rounded"] for s in scaled) else None}


# ── Drafts ───────────────────────────────────────────────────────────────────

def _check_draft(db, firm_id: str, client_id: str, payload: dict) -> tuple[dict, dict]:
    """Every refusal a draft can meet, in words, before it is written. Returns the items and accounts it read."""
    components = [dict(c) for c in (payload.get("components") or [])]
    costs = [dict(c) for c in (payload.get("costs") or [])]
    outputs = [dict(o) for o in (payload.get("outputs") or [])]
    finished = str(payload.get("finished_item_id") or "").strip()
    _refuse(D.problems(production_date=payload.get("production_date"), finished_item_id=finished,
                       quantity_produced=payload.get("quantity_produced"), notes=payload.get("notes"),
                       components=components, costs=costs, outputs=outputs))
    items = _items(db, firm_id, client_id, [finished] + [c.get("component_item_id") for c in components]
                   + [o.get("output_item_id") for o in outputs])
    refusals: list[str] = []
    day = str(payload.get("production_date"))[:10]
    if day > ist_today().isoformat():
        refusals.append(f"A run is recorded once the goods are made, and {day_text(day)} has not come yet.")
    row = items.get(finished.lower())
    if row is None:
        refusals.append("The item this run makes is not in this client's catalogue.")
    elif row.get("kind") != "good":
        refusals.append(f"{row.get('name') or 'The item this run makes'} is a service. A run makes goods the client keeps in stock.")
    for n, c in enumerate(components, 1):
        row = items.get(str(c.get("component_item_id") or "").strip().lower())
        if row is None:
            refusals.append(f"Component line {n} names an item that is not in this client's catalogue.")
        elif row.get("kind") != "good":
            refusals.append(f"Component line {n} names {row.get('name') or 'an item'}, which is a service. Record what a "
                            "service cost as a conversion cost instead.")
    for n, o in enumerate(outputs, 1):
        row = items.get(str(o.get("output_item_id") or "").strip().lower())
        if row is None:
            refusals.append(f"Other output {n} names an item that is not in this client's catalogue.")
        elif row.get("kind") != "good":
            refusals.append(f"Other output {n} names {row.get('name') or 'an item'}, which is a service. A run's outputs are "
                            "goods the client keeps in stock.")
    accounts = _accounts(db, firm_id, client_id, [c.get("account_id") for c in costs])
    for n, c in enumerate(costs, 1):
        acct = accounts.get(str(c.get("account_id") or "").strip().lower())
        if acct is None:
            refusals.append(f"Conversion cost {n} names an account that is not this client's or the firm's.")
        elif str(acct.get("account_type") or "") != "Expense":
            refusals.append(f"Conversion cost {n} names {acct.get('account_name') or 'an account'}, which is not an expense "
                            "account. A conversion cost is credited to the expense account it was first booked to.")
    _refuse(refusals)
    recipe_id = payload.get("bill_of_materials_id")
    if recipe_id:
        from services import bill_of_materials_service as boms
        recipe = boms.get_recipe(db, firm_id, client_id, str(recipe_id))   # another client's recipe is "not found"
        if str(recipe["finished_item_id"]).lower() != finished.lower():
            raise HTTPException(status_code=422, detail="The recipe named makes another item. Choose a recipe for the item "
                                                        "this run makes, or none.")
    return items, accounts


def _next_number(db, firm_id: str, client_id: str) -> str:
    from services.numbering import next_sequence
    return f"{NUMBER_PREFIX}{next_sequence(db, 'production_vouchers', NUMBER_PREFIX, firm_id=firm_id, client_id=client_id):04d}"


def save_draft(db, firm_id: str, client_id: str, payload: dict, actor: dict, run_id: Optional[str] = None) -> dict:
    """Create a draft run, or replace a draft's date, item, quantity, recipe, notes, components and costs. A run that began
    posting is not edited. A new run takes the next number of the client's PRD- series."""
    _check_draft(db, firm_id, client_id, payload)
    if run_id:
        existing = _header(db, firm_id, client_id, run_id)
        if existing["status"] != "draft":
            raise HTTPException(status_code=409, detail="This run has been posted, or posting it began, so it is no longer "
                                                        "edited.")
    params = {
        "p_firm_id": firm_id, "p_client_id": client_id, "p_voucher_id": run_id,
        "p_production_date": str(payload["production_date"]), "p_bill_of_materials_id": payload.get("bill_of_materials_id"),
        "p_finished_item_id": str(payload["finished_item_id"]).strip(),
        "p_quantity_produced": str(payload["quantity_produced"]), "p_notes": payload.get("notes"),
        "p_components": [{"component_item_id": c["component_item_id"], "quantity": str(c["quantity"])}
                         for c in payload["components"]],
        "p_costs": [{"account_id": c["account_id"], "description": str(c["description"]).strip(),
                     "amount_paise": int(c["amount_paise"])} for c in (payload.get("costs") or [])],
        "p_outputs": [{"output_item_id": o["output_item_id"], "kind": o["kind"], "quantity": str(o["quantity"]),
                       "value_paise": int(o["value_paise"]), "basis": str(o["basis"]).strip()}
                      for o in (payload.get("outputs") or [])],
        "p_actor": (actor or {}).get("id"),
    }
    last: Optional[Exception] = None
    for _attempt in range(6):
        if not run_id:
            params["p_voucher_no"] = _next_number(db, firm_id, client_id)
        else:
            params["p_voucher_no"] = ""          # an update keeps its number; the function does not read this
        try:
            saved = db.rpc("save_production_voucher", params).execute().data
            new_id = saved if isinstance(saved, str) else (saved[0] if isinstance(saved, list) and saved else run_id)
            return get_run(db, firm_id, client_id, str(new_id))
        except Exception as exc:
            text = str(exc)
            if "run_not_a_draft" in text:
                raise HTTPException(status_code=409, detail="This run has been posted, or posting it began, so it is no "
                                                            "longer edited.") from exc
            if not run_id and ("23505" in text or "duplicate key" in text):
                last = exc                      # another run took the number first: read the series again
                continue
            _logger.error("save_production_voucher failed for client %s: %s", client_id, exc)
            raise HTTPException(status_code=500, detail="The run could not be saved. Nothing was changed; please try "
                                                        "again.") from exc
    _logger.error("save_production_voucher could not take a number for client %s: %s", client_id, last)
    raise HTTPException(status_code=409, detail="Another run took the next number at the same moment. Save again.")


def delete_draft(db, firm_id: str, client_id: str, run_id: str) -> dict:
    """Delete a draft. A run that began posting is never deleted: its stock movements name it."""
    header = _header(db, firm_id, client_id, run_id)
    if header["status"] != "draft":
        raise HTTPException(status_code=409, detail="Only a draft run can be deleted; this one has been posted, or posting it "
                                                    "began.")
    rows = (db.table("production_vouchers").delete()
            .eq("id", run_id).eq("firm_id", firm_id).eq("client_id", client_id).eq("status", "draft")
            .execute().data) or []
    if not rows:
        raise HTTPException(status_code=409, detail="The run changed while it was being deleted. Open it again.")
    return {"id": run_id, "deleted": True}


# ── Posting ──────────────────────────────────────────────────────────────────

def _on_hand(db, firm_id: str, client_id: str, as_of: str, item_ids) -> dict[str, Decimal]:
    """What each of these items held at the end of `as_of`, from the ledger's own deltas (`stock_position_as_at`): one question
    for the client's whole position, answered one row per item, and never the cached figure on the catalogue."""
    from services import stock_position_service
    wanted = {str(i) for i in item_ids}
    if not wanted:
        return {}
    pos = stock_position_service.position(db, firm_id, client_id, as_of)
    return {str(row.get("service_catalogue_id")): Decimal(str(row.get("qty_units") or "0"))
            for row in (pos.get("items") or []) if str(row.get("service_catalogue_id")) in wanted}


def _adopt_movement(db, firm_id: str, client_id: str, run_id: str, item_id: str, movement_type: str) -> Optional[dict]:
    """The stock row an earlier attempt wrote for this run and item, if one exists: one per item and kind, because a run names an
    item once among its components and its finished item is never one of them."""
    rows = (db.table("inventory_stock_ledger").select("id, value_delta_paise, quantity_delta, journal_entry_id")
            .eq("firm_id", firm_id).eq("client_id", client_id).eq("source_type", SOURCE_TYPE).eq("source_id", run_id)
            .eq("service_catalogue_id", item_id).eq("movement_type", movement_type).limit(1).execute().data) or []
    return rows[0] if rows else None


def _check_and_claim_post(db, firm_id: str, client_id: str, run_id: str, components: list, items: dict, day: str, others: int,
                          conversion: int, actor: dict) -> None:
    """A draft's last refusals before its first movement, then the claim (draft -> posting) that makes it this request's: a
    component short in stock at the run's date or today, and other outputs valued above what the run will cost."""
    from services import inventory_service as inv
    today = ist_today().isoformat()
    ids = [c["component_item_id"] for c in components]
    names = {k: v.get("name") for k, v in items.items()}
    _refuse(D.shortfalls(components, _on_hand(db, firm_id, client_id, day, ids),
                         _on_hand(db, firm_id, client_id, today, ids) if today != day else {},
                         names, day, today))
    if others:
        # What the components would cost if issued now, on the client's own formula, read without recording anything, so outputs
        # valued above the run's whole cost are refused while nothing has moved (AS-2 paragraph 10).
        policy_now = inv.resolve_costing_policy(db, client_id)
        preview = sum(inv.preview_issue_value(db, c["component_item_id"], c["quantity"], policy_now) for c in components)
        too_much = D.outputs_exceed_cost(others, preview, conversion)
        if too_much:
            raise HTTPException(status_code=422, detail=too_much)
    claimed = (db.table("production_vouchers").update({"status": "posting", "posting_stopped": None,
                                                        "updated_by": (actor or {}).get("id"), "updated_at": _now()})
               .eq("id", run_id).eq("firm_id", firm_id).eq("client_id", client_id).eq("status", "draft")
               .execute().data) or []
    if not claimed:
        raise HTTPException(status_code=409, detail="This run is already being posted. Open it again in a moment.")


def post_run(db, firm_id: str, client_id: str, run_id: str, actor: dict) -> dict:
    """Post a draft run, or finish one whose posting stopped. Answers the run as it then stands."""
    from services import inventory_service as inv
    from services import period_lock_service
    from services.period_validation_service import period_validation_service

    header = _header(db, firm_id, client_id, run_id)
    if header["status"] in ("posted", "reversing", "reversed"):
        return get_run(db, firm_id, client_id, run_id)
    components = sorted(_components(db, firm_id, client_id, [run_id]), key=lambda c: int(c["line_no"]))
    costs = sorted(_costs(db, firm_id, client_id, run_id), key=lambda c: int(c["line_no"]))
    outputs = sorted(_outputs(db, firm_id, client_id, run_id), key=lambda o: int(o["line_no"]))
    payload = {"production_date": header["production_date"], "finished_item_id": header["finished_item_id"],
               "quantity_produced": header["quantity_produced"], "notes": header.get("notes"),
               "bill_of_materials_id": header.get("bill_of_materials_id"),
               "components": [{"component_item_id": c["component_item_id"], "quantity": c["quantity"]} for c in components],
               "costs": [{"account_id": c["account_id"], "description": c["description"],
                          "amount_paise": int(c["amount_paise"])} for c in costs],
               "outputs": [{"output_item_id": o["output_item_id"], "kind": o["kind"], "quantity": o["quantity"],
                            "value_paise": int(o["value_paise"]), "basis": o["basis"]} for o in outputs]}
    others = sum(int(o["value_paise"]) for o in outputs)
    conversion = sum(int(c["amount_paise"]) for c in costs)
    items, _accounts_read = _check_draft(db, firm_id, client_id, payload)
    day = str(header["production_date"])[:10]
    period_validation_service.validate_posting_date(firm_id, day)
    period_lock_service.assert_not_closed(db, firm_id, client_id, day)

    if header["status"] == "draft":
        _check_and_claim_post(db, firm_id, client_id, run_id, components, items, day, others, conversion, actor)

    actor_id = (actor or {}).get("id")
    voucher_no = header["voucher_no"]
    step = "the first component"
    try:
        policy = inv.resolve_costing_policy(db, client_id)
        components_value = 0
        for c in components:
            step = f"component line {c['line_no']}"
            if c.get("movement_id") and c.get("value_paise") is not None:
                components_value += int(c["value_paise"])
                continue
            movement = _adopt_movement(db, firm_id, client_id, run_id, c["component_item_id"], CONSUMPTION) or inv.record_stock_out(
                db, firm_id=firm_id, client_id=client_id, service_catalogue_id=c["component_item_id"], movement_date=day,
                quantity=c["quantity"], movement_type=CONSUMPTION, source_type=SOURCE_TYPE, source_id=run_id,
                reference_no=voucher_no, created_by=actor_id, policy=policy)
            value = abs(int(movement["value_delta_paise"]))
            (db.table("production_voucher_components").update({"value_paise": value, "movement_id": movement["id"]})
             .eq("id", c["id"]).eq("firm_id", firm_id).eq("client_id", client_id).execute())
            components_value += value

        total = D.output_value(components_value, conversion)
        if others > total:
            # Only if the stock moved between the check above and these movements: said, and the run waits to be posted again.
            raise RuntimeError("the other outputs are valued above the run's cost as it was finally priced")
        for o in outputs:
            step = f"other output {o['line_no']}"
            if o.get("movement_id"):
                continue
            movement = _adopt_movement(db, firm_id, client_id, run_id, o["output_item_id"], OUTPUT) or inv.record_stock_in(
                db, firm_id=firm_id, client_id=client_id, service_catalogue_id=o["output_item_id"], movement_date=day,
                quantity=o["quantity"], total_cost_paise=int(o["value_paise"]), movement_type=OUTPUT, source_type=SOURCE_TYPE,
                source_id=run_id, reference_no=voucher_no, created_by=actor_id, policy=policy)
            (db.table("production_voucher_outputs").update({"movement_id": movement["id"]})
             .eq("id", o["id"]).eq("firm_id", firm_id).eq("client_id", client_id).execute())
        main = total - others
        step = "the finished goods"
        output_id = header.get("output_movement_id")
        if not output_id:
            movement = _adopt_movement(db, firm_id, client_id, run_id, header["finished_item_id"], OUTPUT) or inv.record_stock_in(
                db, firm_id=firm_id, client_id=client_id, service_catalogue_id=header["finished_item_id"], movement_date=day,
                quantity=header["quantity_produced"], total_cost_paise=main, movement_type=OUTPUT, source_type=SOURCE_TYPE,
                source_id=run_id, reference_no=voucher_no, created_by=actor_id, policy=policy)
            output_id = movement["id"]
            db.table("production_vouchers").update({
                "output_movement_id": output_id, "components_value_paise": components_value, "conversion_paise": conversion,
                "output_value_paise": main, "other_outputs_value_paise": others,
            }).eq("id", run_id).eq("firm_id", firm_id).eq("client_id", client_id).execute()

        journal_id = header.get("journal_entry_id")
        if conversion > 0 and not journal_id:
            step = "the conversion journal"
            journal_id = _post_conversion_journal(db, firm_id, client_id, run_id, voucher_no, day, costs, conversion, actor_id,
                                                  items.get(str(header["finished_item_id"]).lower(), {}).get("name"))
            (db.table("production_vouchers").update({"journal_entry_id": journal_id})
             .eq("id", run_id).eq("firm_id", firm_id).eq("client_id", client_id).execute())
            inv._set_ledger_journal_entry_id(db, output_id, journal_id)

        db.table("production_vouchers").update({
            "status": "posted", "posted_by": actor_id, "posted_at": _now(), "posting_stopped": None, "updated_by": actor_id,
            "updated_at": _now()}).eq("id", run_id).eq("firm_id", firm_id).eq("client_id", client_id).execute()
        # The stock ledger and the journal lines carry no change-log trigger of their own, so the post is recorded here as the person
        # who posted it (`audit_log.actor_id` takes the AUTH id). The run's own row is in the change log through its trigger.
        log_event(firm_id, "production_voucher", run_id, "post", actor_id=(actor or {}).get("auth_user_id"),
                  new_data={"voucher_no": voucher_no, "production_date": day, "components_value_paise": components_value,
                            "conversion_paise": conversion, "output_value_paise": main, "other_outputs_value_paise": others,
                            "journal_entry_id": journal_id},
                  metadata={"source": "production_runs", "client_id": client_id})
    except HTTPException:
        raise
    except Exception as exc:
        sentence = (f"Posting stopped at {step}. What was recorded before it stays recorded and is not recorded again: post the "
                    "run again to finish it.")
        try:
            (db.table("production_vouchers").update({"posting_stopped": sentence, "updated_at": _now()})
             .eq("id", run_id).eq("firm_id", firm_id).eq("client_id", client_id).execute())
        except Exception:                                                 # noqa: BLE001 - the answer below says it anyway
            _logger.error("could not record where posting stopped for run %s", run_id)
        capture_posting_failure(exc, operation="production_post_run", firm_id=firm_id, client_id=client_id,
                                source_id=run_id, reference_no=voucher_no)
        raise HTTPException(status_code=500, detail=sentence) from exc
    return get_run(db, firm_id, client_id, run_id)


def _post_conversion_journal(db, firm_id: str, client_id: str, run_id: str, voucher_no: str, day: str, costs: list,
                             conversion: int, actor_id: Optional[str], item_name: Optional[str]) -> str:
    """Dr Inventory for the conversion the finished goods absorbed, Cr each expense account it was booked to (AS-2 paragraphs 8
    and 9). Through the posting kernel, under a number it dedupes (the kernel's default), so a second attempt finds the first."""
    from services.phase2_journal_service import phase2_journal_service as kernel
    inventory_id = kernel._find_account(db, firm_id, client_id, "%Inventor%", system_key="inventory")
    made = item_name or "finished goods"
    lines = [{"account_id": inventory_id, "debit_paise": conversion, "credit_paise": 0,
              "narration": f"Conversion absorbed into {made} — {voucher_no}"}]
    for c in costs:
        lines.append({"account_id": c["account_id"], "debit_paise": 0, "credit_paise": int(c["amount_paise"]),
                      "narration": f"{c['description']} absorbed into {made} — {voucher_no}"})
    return kernel._create_journal(
        db=db, firm_id=firm_id, client_id=client_id, entry_date=day, reference_no=f"{voucher_no}-CONV",
        narration=f"Production run {voucher_no}: conversion costs absorbed into {made}", entry_type="Journal",
        source_type=JS.PRODUCTION_VOUCHER, source_id=run_id, created_by=actor_id, lines=lines)


# ── Reversing ────────────────────────────────────────────────────────────────

def _check_and_claim_reversal(db, firm_id: str, client_id: str, run_id: str, header: dict, outputs: list, day: str, why: str,
                              actor_id: Optional[str]) -> None:
    """A posted run's last refusal before its reversal's first movement (the goods it made must still be held, at its date and
    today), then the claim (posted -> reversing) that makes the reversal this request's."""
    today = ist_today().isoformat()
    made = [(header["finished_item_id"], header["quantity_produced"])] + [(o["output_item_id"], o["quantity"]) for o in outputs]
    names = _items(db, firm_id, client_id, [i for i, _q in made])
    held_then = _on_hand(db, firm_id, client_id, day, [i for i, _q in made])
    held_now = _on_hand(db, firm_id, client_id, today, [i for i, _q in made]) if today != day else held_then
    short = [s for s in (D.reversal_shortfall((names.get(str(i).lower()) or {}).get("name") or "An item the run made", q,
                                              held_then.get(str(i), Decimal("0")), held_now.get(str(i), Decimal("0")),
                                              day, today) for i, q in made) if s]
    if short:
        raise HTTPException(status_code=422, detail=" ".join(short))
    claimed = (db.table("production_vouchers").update({"status": "reversing", "reversal_reason": why, "posting_stopped": None,
                                                        "updated_by": actor_id, "updated_at": _now()})
               .eq("id", run_id).eq("firm_id", firm_id).eq("client_id", client_id).eq("status", "posted")
               .execute().data) or []
    if not claimed:
        raise HTTPException(status_code=409, detail="This run is already being reversed. Open it again in a moment.")


def reverse_run(db, firm_id: str, client_id: str, run_id: str, reason: Optional[str], actor: dict) -> dict:
    """Undo a posted run, on the run's own date: the finished goods out at exactly the value they came in at, each component
    back at exactly the value it went out at, and the conversion journal reversed through the kernel. The run and its reversal
    then net to nothing in the stock ledger and in the general ledger. A reversal that stops is finished by asking again and
    moves nothing twice. Answers the run as it then stands."""
    from services import inventory_service as inv
    from services import period_lock_service
    from services.period_validation_service import period_validation_service

    header = _header(db, firm_id, client_id, run_id)
    if header["status"] == "reversed":
        return get_run(db, firm_id, client_id, run_id)
    if header["status"] not in ("posted", "reversing"):
        raise HTTPException(status_code=409, detail="Only a posted run is reversed. A draft is deleted, and a run whose posting "
                                                    "stopped is posted again to finish it first.")
    why = (reason or "").strip() or (header.get("reversal_reason") or "").strip()
    if not why:
        raise HTTPException(status_code=422, detail="Say why the run is being reversed; the reason is kept with it.")
    if len(why) > D.NOTES_LIMIT:
        raise HTTPException(status_code=422, detail=f"The reason is longer than {D.NOTES_LIMIT} characters.")
    day = str(header["production_date"])[:10]
    period_validation_service.validate_posting_date(firm_id, day)
    period_lock_service.assert_not_closed(db, firm_id, client_id, day)
    components = sorted(_components(db, firm_id, client_id, [run_id]), key=lambda c: int(c["line_no"]))
    outputs = sorted(_outputs(db, firm_id, client_id, run_id), key=lambda o: int(o["line_no"]))
    actor_id = (actor or {}).get("id")
    voucher_no = header["voucher_no"]
    finished = header["finished_item_id"]

    if header["status"] == "posted":
        _check_and_claim_reversal(db, firm_id, client_id, run_id, header, outputs, day, why, actor_id)

    step = "the finished goods"
    reference = f"{voucher_no}-REV"
    try:
        policy = inv.resolve_costing_policy(db, client_id)
        back_out = header.get("reversal_output_movement_id")
        if not back_out:
            movement = _adopt_movement(db, firm_id, client_id, run_id, finished, REVERSAL) or inv.record_stock_out_at_value(
                db, firm_id=firm_id, client_id=client_id, service_catalogue_id=finished, movement_date=day,
                quantity=header["quantity_produced"], value_paise=int(header["output_value_paise"]), movement_type=REVERSAL,
                source_type=SOURCE_TYPE, source_id=run_id, reference_no=reference, created_by=actor_id, policy=policy)
            back_out = movement["id"]
            (db.table("production_vouchers").update({"reversal_output_movement_id": back_out})
             .eq("id", run_id).eq("firm_id", firm_id).eq("client_id", client_id).execute())
        for o in outputs:
            step = f"other output {o['line_no']}"
            if o.get("reversal_movement_id") or not o.get("movement_id"):
                continue
            movement = _adopt_movement(db, firm_id, client_id, run_id, o["output_item_id"], REVERSAL) or inv.record_stock_out_at_value(
                db, firm_id=firm_id, client_id=client_id, service_catalogue_id=o["output_item_id"], movement_date=day,
                quantity=o["quantity"], value_paise=int(o["value_paise"]), movement_type=REVERSAL, source_type=SOURCE_TYPE,
                source_id=run_id, reference_no=reference, created_by=actor_id, policy=policy)
            (db.table("production_voucher_outputs").update({"reversal_movement_id": movement["id"]})
             .eq("id", o["id"]).eq("firm_id", firm_id).eq("client_id", client_id).execute())
        for c in components:
            step = f"component line {c['line_no']}"
            if c.get("reversal_movement_id"):
                continue
            movement = _adopt_movement(db, firm_id, client_id, run_id, c["component_item_id"], REVERSAL) or inv.record_stock_in(
                db, firm_id=firm_id, client_id=client_id, service_catalogue_id=c["component_item_id"], movement_date=day,
                quantity=c["quantity"], total_cost_paise=int(c.get("value_paise") or 0), movement_type=REVERSAL,
                source_type=SOURCE_TYPE, source_id=run_id, reference_no=reference, created_by=actor_id, policy=policy)
            (db.table("production_voucher_components").update({"reversal_movement_id": movement["id"]})
             .eq("id", c["id"]).eq("firm_id", firm_id).eq("client_id", client_id).execute())

        reversal_journal = header.get("reversal_journal_entry_id")
        if header.get("journal_entry_id") and not reversal_journal:
            step = "the conversion journal"
            from services.phase2_journal_service import phase2_journal_service as kernel
            done = (db.table("journal_entries").select("id").eq("firm_id", firm_id)
                    .eq("reversal_of", header["journal_entry_id"]).limit(1).execute().data) or []
            reversal_journal = done[0]["id"] if done else kernel.reverse_entry(
                db, firm_id, header["journal_entry_id"], day,
                narration=f"Reversal of production run {voucher_no}: {why}", created_by=actor_id)
            (db.table("production_vouchers").update({"reversal_journal_entry_id": reversal_journal})
             .eq("id", run_id).eq("firm_id", firm_id).eq("client_id", client_id).execute())
            inv._set_ledger_journal_entry_id(db, back_out, reversal_journal)

        (db.table("production_vouchers").update({
            "status": "reversed", "reversed_by": actor_id, "reversed_at": _now(), "posting_stopped": None, "updated_by": actor_id,
            "updated_at": _now()}).eq("id", run_id).eq("firm_id", firm_id).eq("client_id", client_id).execute())
        log_event(firm_id, "production_voucher", run_id, "reverse", actor_id=(actor or {}).get("auth_user_id"),
                  new_data={"voucher_no": voucher_no, "production_date": day, "reason": why,
                            "reversal_journal_entry_id": reversal_journal},
                  metadata={"source": "production_runs", "client_id": client_id})
    except HTTPException:
        raise
    except Exception as exc:
        sentence = (f"Reversing stopped at {step}. What was undone before it stays undone and is not undone again: reverse the "
                    "run again to finish it.")
        try:
            (db.table("production_vouchers").update({"posting_stopped": sentence, "updated_at": _now()})
             .eq("id", run_id).eq("firm_id", firm_id).eq("client_id", client_id).execute())
        except Exception:                                                 # noqa: BLE001 - the answer below says it anyway
            _logger.error("could not record where reversing stopped for run %s", run_id)
        capture_posting_failure(exc, operation="production_reverse_run", firm_id=firm_id, client_id=client_id,
                                source_id=run_id, reference_no=reference)
        raise HTTPException(status_code=500, detail=sentence) from exc
    return get_run(db, firm_id, client_id, run_id)

"""Stock moved between two GST registrations of one client: the list of transfers that owe a tax invoice, and its draft (POST-B-221).

CGST Act s.25(4) makes two registrations of one entity distinct persons, and Schedule I paragraph 2 makes goods sent from one to the other a
supply without consideration. `domain/inventory/location` decides that when stock is moved; `record` keeps it (migration 870), so the
transfer stays on a list until an invoice answers for it.

THE VALUE IS RULE 28's AND THE CHOICE IS THE CA's (`domain/gst/rule_28`): this reads what the choice needs (the cost the stock moved at) and
keeps which way was taken beside the invoice.

THE DRAFT IS AN ORDINARY DRAFT SALES INVOICE of the sending registration to the client itself as its other registration, made by the sales
engine, so the return, the HSN summary, the IRN and the e-way bill read it as they read any invoice. Three things are particular to it:
    * its line names a catalogue item kept for these and never stocked, because issuing a product's line takes stock out and books its cost, and
      this stock moved already. The receiving registration's bill names the same item, or the goods would come into stock a second time;
    * the place of supply is the receiving registration's State, where the movement ends (IGST Act s.10(1)(a));
    * it is dated the day the goods left, by which s.31(1) wants a tax invoice for goods, unless the CA states a later day (a transfer found
      after its month's return was filed cannot be invoiced back into it).
Nothing is posted, issued or numbered: the CA types the number and issues it.

# CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT
"""
from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Optional

from fastapi import HTTPException

from core.db_paging import fetch_all, fetch_all_in
from core.db_provider import privileged_for
from core.observability import capture_posting_failure
from domain.gst import rule_28
from domain.money_sentence import rupee_text
from services import unstocked_item

ITEM_NAME = "Goods sent to own registration"
WHAT_ISSUING_DOES = (
    "Issuing the invoice charges GST under the sending registration and posts a sale and a debtor, the client's own other registration, as any "
    "invoice does. It moves no stock, because the stock moved with the transfer. The receiving registration takes its credit from a purchase "
    f"bill for the same amount, on the same item, '{ITEM_NAME}': a bill that names the product itself would bring the goods into stock a second "
    "time. Name one ledger kept for these on both, so that the two cancel and the client's sales are not overstated, and set the debtor off "
    "against the creditor.")
NOT_LISTED = "Transfers made before this list existed are not on it."
NOT_KEPT = ("The stock was moved, but the note that this transfer owes a tax invoice could not be kept. Raise the invoice from Sales, and tell "
            "us, because it will not be on the list of transfers that owe one.")


def record(db, *, firm_id: str, client_id: str, movement_id: Optional[str], item_id: str, source, destination, movement_date: str,
           quantity: str, cost_paise: int, actor_id: Optional[str]) -> Optional[str]:
    """Keep that a transfer is a supply. The stock has already moved, so a failure is answered in words and never undoes it."""
    try:
        privileged_for(db).table("stock_transfer_supplies").insert({
            "firm_id": firm_id, "client_id": client_id, "movement_id": movement_id, "service_catalogue_id": item_id,
            "from_godown_id": source.godown_id, "to_godown_id": destination.godown_id,
            "from_gstin": source.gstin.strip().upper(), "to_gstin": destination.gstin.strip().upper(),
            "movement_date": movement_date, "quantity": quantity, "cost_paise": cost_paise, "created_by": actor_id}).execute()
    except Exception as exc:
        capture_posting_failure(exc, operation="stock_transfer_supply.record", firm_id=firm_id, client_id=client_id, movement_id=movement_id)
        return NOT_KEPT
    return None


def _names(db, firm_id: str, client_id: str, rows: list[dict]) -> tuple[dict, dict]:
    godowns = {str(r["id"]): r["name"] for r in fetch_all(
        lambda: db.table("godowns").select("id, name").eq("firm_id", firm_id).eq("client_id", client_id), label="transfer_supplies.godowns")}
    items = {str(r["id"]): r for r in fetch_all_in(
        lambda: (db.table("service_catalogue").select("id, name, hsn_sac, gst_rate_bps, unit")
                 .eq("firm_id", firm_id).eq("client_id", client_id)),
        "id", sorted({str(r["service_catalogue_id"]) for r in rows}), key="id", label="transfer_supplies.items")}
    return godowns, items


def _live_invoices(db, firm_id: str, client_id: str, rows: list[dict]) -> dict[str, dict]:
    ids = sorted({str(r["sales_invoice_id"]) for r in rows if r.get("sales_invoice_id")})
    found = fetch_all_in(
        lambda: (db.table("client_sales_invoices").select("id, invoice_no, status, taxable_amount_paise, total_paise, deleted_at")
                 .eq("firm_id", firm_id).eq("client_id", client_id)), "id", ids, key="id", label="transfer_supplies.invoices") if ids else []
    return {str(i["id"]): i for i in found if not i.get("deleted_at") and i.get("status") != "cancelled"}


def _supplies(db, firm_id: str, client_id: str) -> list[dict]:
    return fetch_all(lambda: (privileged_for(db).table("stock_transfer_supplies")
                              .select("id, movement_id, service_catalogue_id, from_godown_id, to_godown_id, from_gstin, to_gstin, movement_date, "
                                      "quantity, cost_paise, sales_invoice_id, value_basis, stated_per_unit_paise")
                              .eq("firm_id", firm_id).eq("client_id", client_id)), label="transfer_supplies.rows")


def nothing_listed() -> dict:
    return {"rows": [], "owing": 0, "what_issuing_does": WHAT_ISSUING_DOES, "not_listed": NOT_LISTED,
            "bases": [{"code": b.code, "label": b.label, "asks": b.asks, "condition": b.condition, "citation": b.citation} for b in rule_28.BASES]}


def listing(db, firm_id: str, client_id: str) -> dict:
    """Every transfer that is a supply, the ones that owe an invoice first, with the ways Rule 28 gives of reaching its value."""
    rows = _supplies(db, firm_id, client_id)
    godowns, items = _names(db, firm_id, client_id, rows)
    invoices = _live_invoices(db, firm_id, client_id, rows)
    out = []
    for r in rows:
        item, invoice = items.get(str(r["service_catalogue_id"])) or {}, invoices.get(str(r.get("sales_invoice_id") or ""))
        out.append({
            "id": r["id"], "movement_date": r["movement_date"], "item_name": item.get("name") or "An item no longer on the catalogue",
            "quantity": str(r["quantity"]), "unit": item.get("unit"), "cost_paise": int(r["cost_paise"]),
            "from_godown": godowns.get(str(r["from_godown_id"])), "to_godown": godowns.get(str(r["to_godown_id"])),
            "from_gstin": r["from_gstin"], "to_gstin": r["to_gstin"], "hsn_sac": item.get("hsn_sac"), "gst_rate_bps": item.get("gst_rate_bps"),
            # A draft that was deleted or cancelled answers for nothing, so the transfer owes one again.
            "invoice": None if invoice is None else {"id": invoice["id"], "invoice_no": invoice["invoice_no"], "status": invoice["status"],
                                                     "taxable_amount_paise": int(invoice["taxable_amount_paise"] or 0),
                                                     "value_basis": r["value_basis"]}})
    out.sort(key=lambda r: (r["invoice"] is not None, r["movement_date"], r["id"]))
    return {**nothing_listed(), "rows": out, "owing": sum(r["invoice"] is None for r in out)}


def _receiving_registration(db, firm_id: str, client_id: str, gstin: str, actor: dict) -> str:
    """The customer that is this client under its other registration, found by the GSTIN or added with it."""
    from models.parties import CustomerIn
    from routers.customers import create_customer
    held = (db.table("customers").select("id, gstin, is_active").eq("firm_id", firm_id).eq("client_id", client_id).eq("gstin", gstin)
            .eq("is_active", True).limit(1).execute().data) or []
    if held:
        return held[0]["id"]
    client = (db.table("clients").select("id, legal_name, client_name").eq("firm_id", firm_id).eq("id", client_id).limit(1).execute().data or [{}])[0]
    name = client.get("legal_name") or client.get("client_name") or "This client"
    made = create_customer(CustomerIn(client_id=client_id, name=f"{name} (registration {gstin})", gstin=gstin, state_code=gstin[:2]), actor)
    if not made.get("success") or not (made.get("data") or {}).get("id"):
        raise HTTPException(status_code=422, detail=made.get("error") or "The receiving registration could not be added as a customer.")
    return made["data"]["id"]


def prepare_invoice(db, *, actor: dict, client_id: str, supply_id: str, basis: str, stated_paise: Optional[int], confirmed: bool,
                    gst_rate_bps: Optional[int], income_account_id: Optional[str], invoice_date: Optional[str] = None) -> dict:
    """The draft tax invoice for one transfer, at the value the way chosen gives. A transfer that has one is refused."""
    from models.invoices import SalesInvoiceIn, SalesInvoiceLineIn
    from routers.sales_invoices import create_invoice
    from services.late_interest_service import _delete_draft
    from services.numbering import draft_placeholder_invoice_no

    firm_id = actor["firm_id"]
    supply = next((r for r in _supplies(db, firm_id, client_id) if str(r["id"]) == str(supply_id)), None)
    if supply is None:
        raise HTTPException(status_code=404, detail="That transfer was not found for this client.")
    standing = _live_invoices(db, firm_id, client_id, [supply])
    if standing:
        raise HTTPException(status_code=409, detail=f"This transfer already has an invoice: {next(iter(standing.values()))['invoice_no']}.")
    _godowns, items = _names(db, firm_id, client_id, [supply])
    item = items.get(str(supply["service_catalogue_id"]))
    if not item:
        raise HTTPException(status_code=422, detail="The item moved is no longer on this client's catalogue, so its HSN code and rate are not known here.")
    rate_bps = gst_rate_bps if gst_rate_bps is not None else item.get("gst_rate_bps")
    if rate_bps is None:
        raise HTTPException(status_code=422, detail=f"{item['name']} has no GST rate on the catalogue. Enter the rate these goods bear.")
    moved_on = str(supply["movement_date"])[:10]
    if invoice_date and invoice_date < moved_on:
        raise HTTPException(status_code=422, detail=f"The goods moved on {date.fromisoformat(moved_on).strftime('%d %b %Y')}. The invoice for them cannot be dated before that.")
    quantity = Decimal(str(supply["quantity"]))
    try:
        a_unit = rule_28.rate_a_unit(basis, stated_paise=stated_paise, cost_paise=int(supply["cost_paise"]), quantity=quantity, confirmed=confirmed)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    line_item = unstocked_item.find_or_add(
        db, firm_id=firm_id, client_id=client_id, name=ITEM_NAME, subject="A transfer between registrations",
        notes="Created for tax invoices between this client's own GST registrations (CGST Act s.25(4)). The line on each names the goods; this item is never stocked.")
    said = rule_28.working(basis, stated_text=rupee_text(int(stated_paise or 0)), rate_text=rupee_text(a_unit))
    invoice = create_invoice(SalesInvoiceIn(
        client_id=client_id, customer_id=_receiving_registration(db, firm_id, client_id, supply["to_gstin"], actor),
        invoice_no=draft_placeholder_invoice_no(), invoice_date=invoice_date or moved_on, registration_gstin=supply["from_gstin"],
        supply_state_code=supply["to_gstin"][:2], is_inter_state=False,
        notes=f"Goods sent to this client's own registration {supply['to_gstin']} (CGST Act s.25(4) and Schedule I paragraph 2). {said}",
        lines=[SalesInvoiceLineIn(service_catalogue_id=line_item, description=item["name"], hsn_sac=item.get("hsn_sac") or "", quantity=quantity, unit=item.get("unit"),
                                  rate_paise=a_unit, gst_rate_percent=int(rate_bps) / 100.0, is_service=False, income_account_id=income_account_id)],
    ), actor)
    if not invoice.get("success"):
        raise HTTPException(status_code=422, detail=invoice.get("error") or "The draft invoice could not be prepared.")
    draft = invoice["data"]
    try:
        # Conditional on the invoice this request read, so two clicks leave one draft: the second finds the row moved and takes its own back.
        claim = (privileged_for(db).table("stock_transfer_supplies").update({"sales_invoice_id": draft["id"], "value_basis": basis,
                                                                             "stated_per_unit_paise": stated_paise or None})
                 .eq("firm_id", firm_id).eq("client_id", client_id).eq("id", supply_id))
        held = supply.get("sales_invoice_id")
        kept = (claim.eq("sales_invoice_id", held) if held else claim.is_("sales_invoice_id", "null")).execute().data
    except Exception:
        _delete_draft(db, firm_id, client_id, draft["id"])
        raise
    if not kept:
        _delete_draft(db, firm_id, client_id, draft["id"])
        raise HTTPException(status_code=409, detail="An invoice was just prepared for this transfer. Reload the list.")
    return {"invoice_id": draft["id"], "invoice_no": draft.get("invoice_no"), "taxable_amount_paise": draft.get("taxable_amount_paise"),
            "total_paise": draft.get("total_paise"), "value_a_unit_paise": a_unit, "working": said}

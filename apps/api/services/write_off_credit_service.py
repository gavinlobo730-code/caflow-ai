"""The credit that goes back when stock is written off, read from the bills the goods came on (POST-B-223, CGST Act s.17(5)(h)). `domain/inventory/write_off_credit.py` decides."""
from __future__ import annotations

from decimal import Decimal
from typing import Mapping, Optional

from core.db_paging import fetch_all_in
from core.db_provider import privileged_for
from services import inventory_service
from domain.currency.lines_in_rupees import in_rupees
from domain.gst import customs_deferral
from domain.inventory import costing
from domain.inventory import write_off_credit as woc

IN_THE_BOOKS = ("received", "partially_paid", "paid")
#: Bills offered beside the ones on hand, newest first: a damaged consignment is a recent one.
OTHER_BILLS = 25


class CreditRefused(ValueError):
    """What was said about the bills cannot be. The message is for the person."""


def credit_to_give_back(db, *, firm_id: str, client_id: str, service_catalogue_id: str, quantity: Decimal, policy=None, named: Optional[Mapping[str, Decimal]] = None,
                        is_interstate: Optional[bool] = None) -> dict:
    """{credit, said, bills, on_hand, named}: the credit on `quantity` units of this item, from the bills named, or from the oldest units on hand where nobody has named any."""
    found = (privileged_for(db).table("service_catalogue").select("id, gst_rate_bps").eq("id", service_catalogue_id).eq("firm_id", firm_id).eq("client_id", client_id)
             .limit(1).execute()).data
    if not found:
        raise CreditRefused("Stock item not found.")
    item, item_id = found[0], str(found[0]["id"])
    on_hand = _on_hand(db, firm_id, client_id, item_id)
    held: dict[str, Decimal] = {}
    for bill, units in on_hand:
        if bill:
            held[bill] = held.get(bill, Decimal(0)) + units
    bills, unsaid = _bills(db, firm_id, client_id, item_id, {*held, *(named or {}), *_recent_bills(db, firm_id, client_id, item_id)})
    if named is not None:
        problem = woc.problem_with(named, bills, quantity)
        if problem:
            raise CreditRefused(problem)
    # A bill that is not in the books any more has no credit to give back: its units are worked at the rate.
    taken = dict(named) if named is not None else {b: q for b, q in woc.proposed(on_hand, quantity).items() if b in bills}
    value = inventory_service.preview_issue_value(db, item_id, quantity, policy or _policy(db, firm_id, client_id))
    credit = woc.worked(taken, bills, quantity=quantity, value_paise=value, rate_bps=int(item.get("gst_rate_bps") or 0), is_interstate=is_interstate)
    return {"credit": credit, "said": woc.said(credit, is_interstate=is_interstate) + [unsaid[b] for b in taken if b in unsaid], "bills": bills, "on_hand": held, "named": taken}


def _policy(db, firm_id: str, client_id: str) -> costing.CostingPolicy:
    rows = (privileged_for(db).table("clients").select("id, inventory_costing_method").eq("id", client_id).eq("firm_id", firm_id).limit(1).execute()).data or [{}]
    return costing.policy_for(client_id, rows[0].get("inventory_costing_method"))


def for_the_screen(answer: dict) -> dict:
    credit: woc.WriteOffCredit = answer["credit"]
    shares = {b.bill_id: sum(h.values()) for b, _q, h in credit.portions}
    here = sorted((b for b in answer["bills"].values() if b.bill_id in answer["on_hand"]), key=lambda b: (b.bill_date, b.bill_no))
    others = sorted((b for b in answer["bills"].values() if b.bill_id not in answer["on_hand"]), key=lambda b: (b.bill_date, b.bill_no), reverse=True)
    return {
        "bills": [{"bill_id": b.bill_id, "bill_no": b.bill_no, "bill_date": b.bill_date, "on_hand": _text(answer["on_hand"].get(b.bill_id)), "quantity": _text(answer["named"].get(b.bill_id)),
                   "credit_paise": shares.get(b.bill_id, 0)} for b in [*here, *others]],
        "at_a_rate": None if credit.rate_quantity <= 0 else {"quantity": _text(credit.rate_quantity), "credit_paise": sum(credit.rate_heads.values()), "unsaid_paise": credit.unsaid_paise},
        **credit.heads, "total_paise": credit.total_paise, "said": answer["said"],
    }


def keep_the_bills(db, *, firm_id: str, client_id: str, item_id: str, movement_id: str, credit: woc.WriteOffCredit, actor_id: Optional[str]) -> None:
    """Which bills the units of this write-off came on, so the next one does not count them again."""
    if credit.portions:
        privileged_for(db).table("stock_write_off_credits").insert([{
            "firm_id": firm_id, "client_id": client_id, "service_catalogue_id": item_id, "stock_ledger_id": movement_id, "purchase_bill_id": bill.bill_id, "quantity": str(units),
            "cgst_paise": heads["cgst_paise"], "sgst_paise": heads["sgst_paise"], "igst_paise": heads["igst_paise"], "cess_paise": heads["cess_paise"], "created_by": actor_id,
        } for bill, units, heads in credit.portions]).execute()


def _on_hand(db, firm_id: str, client_id: str, item_id: str) -> list[tuple[Optional[str], Decimal]]:
    movements, short = inventory_service.movements_still_in_play(privileged_for(db), item_id)
    returned = sorted({str(m["source_id"]) for m in movements if m.get("source_type") == "debit_note" and m.get("source_id")})
    of_note = {str(r["id"]): r.get("purchase_bill_id") for r in fetch_all_in(
        lambda: privileged_for(db).table("debit_notes").select("id, purchase_bill_id").eq("firm_id", firm_id).eq("client_id", client_id), "id", returned, label="write_off.returns")} if returned else {}
    named: dict[str, dict[str, Decimal]] = {}
    for r in _earlier(db, firm_id, client_id, item_id):
        named.setdefault(str(r["stock_ledger_id"]), {})[str(r["purchase_bill_id"])] = Decimal(str(r["quantity"]))
    return woc.units_by_bill([{**m, "of_bill": _bill_of(m, of_note)} for m in movements], opening_deficit=short, named=named)


def _bill_of(movement: Mapping, of_note: Mapping) -> Optional[str]:
    source = str(movement.get("source_id") or "")
    bill = source if movement.get("source_type") == "purchase_bill" else of_note.get(source) if movement.get("source_type") == "debit_note" else None
    return str(bill) if bill else None


def _earlier(db, firm_id: str, client_id: str, item_id: str) -> list[dict]:
    return fetch_all_in(lambda: privileged_for(db).table("stock_write_off_credits").select("id, service_catalogue_id, stock_ledger_id, purchase_bill_id, quantity").eq("firm_id", firm_id)
                        .eq("client_id", client_id), "service_catalogue_id", [item_id], label="write_off.earlier")


def _recent_bills(db, firm_id: str, client_id: str, item_id: str) -> set[str]:
    rows = (privileged_for(db).table("inventory_stock_ledger").select("source_id").eq("firm_id", firm_id).eq("client_id", client_id).eq("service_catalogue_id", item_id)
            .eq("source_type", "purchase_bill").eq("movement_type", "purchase").order("created_at", desc=True).limit(OTHER_BILLS).execute()).data or []
    return {str(r["source_id"]) for r in rows if r.get("source_id")}


def _bills(db, firm_id: str, client_id: str, item_id: str, ids: set[str]) -> tuple[dict[str, woc.ItemOnBill], dict[str, str]]:
    """Each of these bills that is in this client's books and brought the item, with the credit taken on it; and what an import's bill cannot say."""
    if not ids:
        return {}, {}
    wanted = sorted(ids)
    heads = {str(b["id"]): b for b in fetch_all_in(
        lambda: privileged_for(db).table("purchase_bills").select(
            "id, bill_no, our_reference, bill_date, status, txn_currency, txn_taxable, taxable_amount_paise, cgst_paise, sgst_paise, igst_paise, cess_paise")
        .eq("firm_id", firm_id).eq("client_id", client_id).in_("status", list(IN_THE_BOOKS)), "id", wanted, label="write_off.bills")}
    by_bill: dict[str, list[dict]] = {}
    for line in fetch_all_in(lambda: privileged_for(db).table("purchase_bill_lines").select(
            "id, bill_id, service_catalogue_id, quantity, taxable_amount_paise, itc_eligible, cgst_paise, sgst_paise, igst_paise, cess_paise"), "bill_id", sorted(heads), label="write_off.lines"):
        by_bill.setdefault(str(line["bill_id"]), []).append(line)
    imported, unsaid = _on_the_bill_of_entry(db, firm_id, client_id, heads)
    written: dict[str, Decimal] = {}
    for r in _earlier(db, firm_id, client_id, item_id):
        written[str(r["purchase_bill_id"])] = written.get(str(r["purchase_bill_id"]), Decimal(0)) + Decimal(str(r["quantity"]))
    out = {}
    for bill_id, bill in heads.items():
        mine = [ln for ln in in_rupees(bill, by_bill.get(bill_id, [])) if str(ln.get("service_catalogue_id") or "") == item_id]
        if mine:
            out[bill_id] = woc.ItemOnBill(
                bill_id, str(bill.get("bill_no") or bill.get("our_reference") or "with no number"), str(bill.get("bill_date") or ""), sum((Decimal(str(ln.get("quantity") or 0)) for ln in mine), Decimal(0)),
                {h: sum(int(ln.get(h) or 0) for ln in mine if ln.get("itc_eligible") is not False) + sum(imported.get(str(ln["id"]), {}).get(h, 0) for ln in mine) for h in woc.HEADS},
                written.get(bill_id, Decimal(0)))
    return out, {b: words.format(number=out[b].bill_no) for b, words in unsaid.items() if b in out}


_NOT_BY_ITEM = "Bill {number} is an import, and its Bill of Entry does not say how much integrated tax was on this item. Add that share by hand."
_NOT_CREDIT_YET = "Bill {number} is an import whose duty is deferred and not paid, so its integrated tax is not credit yet and nothing is given back for it."


def _on_the_bill_of_entry(db, firm_id: str, client_id: str, bills: Mapping) -> tuple[dict[str, dict[str, int]], dict[str, str]]:
    """An import's tax is on its Bill of Entry and not on the supplier's bill: {bill line id: its credit}, and the bills whose entry cannot say."""
    entries = {str(e["id"]): e for e in fetch_all_in(
        lambda: privileged_for(db).table("bills_of_entry").select("id, purchase_bill_id, status, is_deferred, duty_paid_on, igst_paise").eq("firm_id", firm_id).eq("client_id", client_id)
        .eq("status", "posted").is_("deleted_at", "null"), "purchase_bill_id", sorted(bills), label="write_off.entries")} if bills else {}
    lines = fetch_all_in(lambda: privileged_for(db).table("bill_of_entry_lines").select("id, bill_of_entry_id, purchase_bill_line_id, igst_paise, cess_paise, ineligible_igst_paise, ineligible_cess_paise")
                         .eq("firm_id", firm_id).eq("client_id", client_id), "bill_of_entry_id", sorted(entries), label="write_off.entry_lines") if entries else []
    credit: dict[str, dict[str, int]] = {}
    unsaid: dict[str, str] = {}
    for entry_id, entry in entries.items():
        bill_id = str(entry["purchase_bill_id"])
        if customs_deferral.is_deferred(entry) and not entry.get("duty_paid_on"):
            unsaid[bill_id] = _NOT_CREDIT_YET
            continue
        own = [ln for ln in lines if str(ln["bill_of_entry_id"]) == entry_id and ln.get("purchase_bill_line_id")]
        if not own and int(entry.get("igst_paise") or 0) > 0:
            unsaid[bill_id] = _NOT_BY_ITEM
        for ln in own:
            into = credit.setdefault(str(ln["purchase_bill_line_id"]), {"igst_paise": 0, "cess_paise": 0})
            into["igst_paise"] += int(ln.get("igst_paise") or 0) - int(ln.get("ineligible_igst_paise") or 0)
            into["cess_paise"] += int(ln.get("cess_paise") or 0) - int(ln.get("ineligible_cess_paise") or 0)
    return credit, unsaid


def _text(quantity: Optional[Decimal]) -> Optional[str]:
    return woc.units_text(quantity) if quantity else None

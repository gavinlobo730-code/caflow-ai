"""A supplier's bill and the purchase order it bills (POST-B-210).

WHAT WAS WRONG. `purchase_bill_lines.purchase_order_line_id` has been there since migration 393 and nothing ever wrote it. So every order said nothing had been
billed against it, the three-way match had no order to match a bill with, and what had been received and not billed could not be known.

WHAT THIS DOES. A bill's line names the order line it bills. The names are checked before anything is written: each order line is this client's, on an order that is not
cancelled and is the same supplier's, and where both name an item it is the same one. The bill's header names the order where its lines bill one; a bill for two orders
names neither there, and every reader that asks the header then falls back as it does for a bill with no order.

NOTHING IS REFUSED FOR BILLING TOO MUCH. A supplier who billed more than was ordered or delivered has still sent a bill, and it has to be booked; the match says so
(`domain/purchases/three_way_match.py`). The sales side refuses, because there the client is the one raising the invoice.
"""
from __future__ import annotations

from decimal import Decimal
from typing import Any, Iterable, Optional

from fastapi import HTTPException

from core.db_paging import fetch_all_in
from core.db_provider import privileged_for
from domain.purchases import order_cycle as oc
from services import purchase_cycle_service as cycle

ORDER_LINE = "purchase_order_line_id"


def named_order_lines(lines: Optional[Iterable[dict]]) -> list[str]:
    return sorted({str(ln.get(ORDER_LINE)) for ln in lines or [] if ln.get(ORDER_LINE)})


def order_a_bill_is_for(db: Any, firm_id: str, client_id: str, vendor_id: Optional[str], lines: list[dict]) -> Optional[str]:
    """The one order these lines bill, or None where they bill none or more than one. Refuses, in words, a line that names an order line it may not.

    Read on the server's client, naming the firm and the client: a bill is also made by the nightly run of the recurring bills, which nobody is signed in for."""
    wanted = named_order_lines(lines)
    if not wanted:
        return None
    found = {str(r["id"]): r for r in fetch_all_in(
        lambda: privileged_for(db).table("purchase_order_lines").select("id, order_id, description, service_catalogue_id").eq("firm_id", firm_id).eq("client_id", client_id),
        "id", wanted, label="purchase_order_billing.lines")}
    if len(found) < len(wanted):
        raise HTTPException(status_code=422, detail="A line of this bill names an order line that is not on one of this client's purchase orders.")
    orders = {str(o["id"]): o for o in fetch_all_in(
        lambda: privileged_for(db).table("purchase_orders").select("id, status, vendor_id, document_no").eq("firm_id", firm_id).eq("client_id", client_id),
        "id", sorted({str(r["order_id"]) for r in found.values()}), label="purchase_order_billing.orders")}
    problems = []
    for order in orders.values():
        number = order.get("document_no") or "(no number)"
        if str(order.get("status")) == "cancelled":
            problems.append(f"Purchase order {number} is cancelled, so a bill cannot be booked against it.")
        elif vendor_id and str(order.get("vendor_id")) != str(vendor_id):
            problems.append(f"Purchase order {number} was given to another supplier.")
    for ln in lines:
        theirs = found.get(str(ln.get(ORDER_LINE) or ""))
        if theirs and theirs.get("service_catalogue_id") and ln.get("service_catalogue_id") and str(theirs["service_catalogue_id"]) != str(ln["service_catalogue_id"]):
            problems.append(f"The line billing \"{theirs.get('description') or ''}\" names a different product or service from the order's.")
    if problems:
        raise HTTPException(status_code=422, detail=" ".join(problems))
    return next(iter(orders)) if len(orders) == 1 else None


def _seed_line(ln: dict, quantity: Decimal) -> dict:
    percent = ln.get("gst_rate_percent")
    return {
        "description": str(ln.get("description") or ""), "hsn_sac": ln.get("hsn_sac"), "quantity": cycle.quantity_text(quantity), "unit": ln.get("unit"),
        "rate_paise": int(ln.get("rate_paise") or 0),
        "gst_rate_bps": int((oc.to_decimal(percent) * 100).to_integral_value()) if percent is not None else None,
        "is_service": bool(ln.get("is_service")), "service_catalogue_id": ln.get("service_catalogue_id"), "expense_account_id": ln.get("expense_account_id"),
        "itc_eligible": ln.get("itc_eligible", True), "blocked_credit_reason": ln.get("blocked_credit_reason"),
        "cess_rate_bps": ln.get("cess_rate_bps"), "cess_specific_paise_per_unit": ln.get("cess_specific_paise_per_unit"), ORDER_LINE: str(ln["id"]),
    }


def bill_from_an_order(db: Any, firm_id: str, order_id: str) -> dict:
    """What a new bill for this order starts with. Nothing is written: the CA opens it in the bill's own form and corrects it to what the supplier sent.

    Where anything has arrived against the order, a line starts at what has arrived and is not billed, because that is what a supplier bills; where nothing has, at what
    is ordered and not billed. Each difference between the two is said."""
    order = cycle.order_by_id(db, firm_id, order_id)
    if str(order.get("status")) == "cancelled":
        raise HTTPException(status_code=409, detail="A cancelled purchase order cannot be billed.")
    position = {str(ln["order_line_id"]): ln for ln in cycle.order_open_position(db, firm_id, order_id)["lines"]}
    arrived = any(oc.to_decimal(p["received_qty"]) > 0 for p in position.values())
    lines, notes = [], []
    for ln in cycle.order_lines(db, firm_id, order_id):
        at = position[str(ln["id"])]
        ordered, received, billed = (oc.to_decimal(at[k]) for k in ("ordered_qty", "received_qty", "billed_qty"))
        basis = received if arrived and not ln.get("is_service") else ordered
        if basis > billed:
            lines.append(_seed_line(ln, basis - billed))
        still = ordered - max(basis, billed)
        if arrived and still > 0 and not ln.get("is_service"):
            notes.append(f"{ln.get('description') or 'A line'}: {cycle.quantity_text(still)} more was ordered and has not arrived, so it is not on this bill.")
    if not lines:
        raise HTTPException(status_code=409, detail="Everything that has arrived against this order is on a bill already." if arrived else
                            "Everything on this order is on a bill already.")
    if not arrived:
        notes.append("No goods receipt is recorded against this order. The input tax credit needs the goods to have been received (CGST Act s.16(2)(b)).")
    return {"order": {"id": order_id, "document_no": order.get("document_no"), "currency": order.get("currency") or "INR"},
            "seed": {"vendor_id": order.get("vendor_id"), "lines": lines}, "notes": notes}

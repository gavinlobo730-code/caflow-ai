"""What happens to the robot's company on a given day, decided the same way every time it is asked (POST-A-648).

TWO SIDES, KEPT APART. The WORLD is everything outside the company's books: what the factory makes, what customers order, when
a customer pays and when the company pays a supplier. The CA is the robot acting on the product: it records what the world did,
from the documents and the bank statement. This module is only the world. It decides nothing about tax (the product computes
every figure of tax and the robot sends only quantities and prices) and it reads nothing from the product.

DETERMINISTIC ON PURPOSE. Each day's plan comes from a hash of the date and a label, never from a clock or a random seed, so a
night that stops halfway and runs again tomorrow asks for exactly the same documents, which is what lets every step check
whether it is already done before it writes. Every figure is an integer: a quantity in the item's own unit (a material's
kilograms are whole numbers here, and the two quantities with a decimal are recipe figures the product scales), a price in paise.
"""
from __future__ import annotations

import hashlib
import math
from dataclasses import dataclass, field
from datetime import date, timedelta

from scripts.robot_ca.company import ITEM, RECIPES, START, SUPPLIER_OF, SUPPLIERS, CUSTOMERS

SUNDAY = 6


def h(*parts) -> int:
    """A stable number from the parts: the same parts give the same number on every machine and every night."""
    return int.from_bytes(hashlib.sha256(":".join(str(p) for p in parts).encode()).digest()[:8], "big")


def working(d: date) -> bool:
    """The factory works Monday to Saturday."""
    return d >= START and d.weekday() != SUNDAY


def next_working(d: date) -> date:
    while not working(d):
        d += timedelta(days=1)
    return d


def days(start: date, end: date):
    d = start
    while d <= end:
        yield d
        d += timedelta(days=1)


def production(d: date) -> dict[str, int]:
    """What the factory sets out to make on a working day: truss sets, and brackets in whole batches of a hundred."""
    if not working(d):
        return {}
    return {"truss": 2 + h(d, "truss") % 3, "bracket": 100 * (h(d, "bracket") % 3)}


def material_need(plan: dict[str, int]) -> dict[str, float]:
    """The materials a day's production takes, from the recipes."""
    need: dict[str, float] = {}
    for product, qty in plan.items():
        recipe = RECIPES[product]
        batches = qty / recipe["output"]
        for material, per_batch in recipe["components"].items():
            need[material] = need.get(material, 0) + per_batch * batches
    return need


#: Raw materials are bought twice a week, Monday and Thursday, and on the first day. Each purchase brings the material on hand
#: up to what the next COVER_DAYS working days of production take, a tenth more, rounded up to the supplier's lot: the gap to the
#: next buying day is at most three working days, so the factory never waits for stock and the store never fills up.
PURCHASE_DAYS = (0, 3)
COVER_DAYS = 5
#: A supplier sells in round lots: steel by the 50 kg, bolts by the hundred, paint and electrodes by the 5.
LOT = {"angle": 50, "sheet": 50, "bolt": 100, "paint": 5, "rod": 5}


def buys_on(d: date) -> bool:
    return d == START or (working(d) and d.weekday() in PURCHASE_DAYS)


_ON_HAND: dict[date, dict[str, float]] = {}


def materials_on_hand(d: date) -> dict[str, float]:
    """The materials the world expects to be in the store at the start of a day: everything bought before it, less everything
    the plan made before it. The world's own figure, used only to size a purchase; the robot asks the product for the real one.
    Worked forward from the last day already known, never by recursion, so a date years on costs no stack."""
    if d <= START:
        return {}
    if d not in _ON_HAND:
        day = max((k for k in _ON_HAND if k < d), default=START)
        held = dict(_ON_HAND.get(day, {}))
        while day < d:
            for bill in purchases(day).values():
                for material, qty in bill.items():
                    held[material] = held.get(material, 0) + qty
            for material, qty in material_need(production(day)).items():
                held[material] = held.get(material, 0) - qty
            day += timedelta(days=1)
            _ON_HAND[day] = dict(held)
    return _ON_HAND[d]


def purchases(d: date) -> dict[str, dict[str, int]]:
    """The bills the company receives on a buying day: supplier key -> {material key: quantity}."""
    if not buys_on(d):
        return {}
    need: dict[str, float] = {}
    ahead, look = 0, d
    while ahead < COVER_DAYS:
        if working(look):
            for material, qty in material_need(production(look)).items():
                need[material] = need.get(material, 0) + qty
            ahead += 1
        look += timedelta(days=1)
    held = materials_on_hand(d)
    bills: dict[str, dict[str, int]] = {}
    for material, qty in sorted(need.items()):
        short = qty * 1.1 - held.get(material, 0)
        if short <= 0:
            continue
        lot = LOT[material]
        bills.setdefault(SUPPLIER_OF[material].key, {})[material] = int(math.ceil(short / lot) * lot)
    return bills


@dataclass(frozen=True)
class SaleOrder:
    """One invoice the world asks for on a day: the customer and how much of each product they want."""
    n: int
    customer: str
    wants: dict = field(default_factory=dict)


def sales(d: date) -> list[SaleOrder]:
    """The orders invoiced on a working day: one or two customers, each wanting trusses, brackets or both."""
    if not working(d):
        return []
    orders = []
    for n in range(1 + h(d, "orders") % 2):
        who = CUSTOMERS[h(d, "customer", n) % len(CUSTOMERS)].key
        wants = {}
        if h(d, "wants-truss", n) % 4:
            wants["truss"] = 1 + h(d, "truss-qty", n) % 4
        if h(d, "wants-bracket", n) % 3 or not wants:
            wants["bracket"] = 50 * (1 + h(d, "bracket-qty", n) % 3)
        orders.append(SaleOrder(n=n, customer=who, wants=wants))
    return orders


def sale_reference(d: date, n: int) -> str:
    """The robot's own key for a day's n-th invoice, kept on the invoice's reference so a rerun finds it."""
    return f"ROBOT-{d:%y%m%d}-{n + 1}"


def bill_number(supplier_key: str, d: date) -> str:
    """The supplier's own bill number for a day: its initials and the date, as a small trader numbers them."""
    initials = "".join(w[0] for w in next(s for s in SUPPLIERS if s.key == supplier_key).name.split()[1:3]).upper()
    return f"{initials}/{d:%y%m%d}"


def production_note(d: date, product: str) -> str:
    """Kept on a production run's notes so a rerun finds the day's run for the product."""
    return f"robot:{d.isoformat()}:{product}"


def customer_pays_on(invoice_no: str, invoice_date: date, credit_days: int, pays_late_by: int) -> date:
    """When a customer pays an invoice in full: its due date, plus that customer's habit, give or take three days."""
    jitter = h(invoice_no, "pays") % 7 - 3
    return max(invoice_date + timedelta(days=1), invoice_date + timedelta(days=credit_days + pays_late_by + jitter))


def company_pays_on(bill_date: date, credit_days: int) -> date:
    """When the company pays a supplier's bill: on its due date, or the next working day."""
    return next_working(bill_date + timedelta(days=credit_days))


def statement_week(monday: date) -> tuple[date, date]:
    """The days a statement uploaded on a Monday covers: the Monday before to the Sunday before, never before the first day."""
    start = max(START, monday - timedelta(days=7))
    return start, monday - timedelta(days=1)


def uploads_statement(d: date) -> bool:
    return d.weekday() == 0 and d > START


def item_name(key: str) -> str:
    return ITEM[key].name

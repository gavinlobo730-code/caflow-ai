"""Goods that have arrived and are not yet billed: what is owed for them on a day (POST-B-210).

THE RULE. Section 128(1) of the Companies Act keeps the books "on accrual basis", and AS 1 names accrual a fundamental accounting assumption: "Revenues and costs are
accrued, that is, recognised as they are earned or incurred (and not as money is received or paid)". Goods that arrived in March are owed for on 31 March whether or
not the supplier's bill has come.

WHAT THEY COST. AS 2 paragraph 7: the purchase price "including duties and taxes (other than those subsequently recoverable by the enterprise from the taxing
authorities)". So the GST on them is left out, except on a line whose credit the order says is blocked, where it is part of the cost. No credit is taken here: it waits
for the supplier's invoice (CGST Act section 16(2)(a)).

WHERE IT GOES. Stock that is still here is stock, on a ledger of its own beside the stock ledger's, because the stock ledger holds only what a bill has costed. Stock
that was sold before its bill came is a cost of the period: the item's own record shows it as less than nothing on that day. Anything that is not stock is the cost the
order says it is, or purchases.

HOW IT ENDS. The entry of the day is taken back the next day, so the bill is booked in full on its own day by the path that books every bill, at the bill's own price.

WHAT THIS DOES NOT DO. It works out no tax at source. The law treats a sum credited to any account, whatever its name, as credited to the supplier, so a supplier whose
tax is deducted at source is named and the CA decides.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from decimal import ROUND_HALF_UP, Decimal
from typing import Iterable, Mapping, Optional

from domain.gst import compensation_cess
from domain.purchases.order_cycle import to_decimal
from domain.sales.line_tax import compute_line_gst

HELD, SOLD, COST = "held", "sold", "cost"
GOES_TO = {HELD: "Stock, waiting for its bill", SOLD: "Cost of goods sold: already sold", COST: "Cost"}


@dataclass(frozen=True)
class Answer:
    """What the CA says about one row: the price of a delivery nobody ordered, and the ledger of what is not stock."""
    rate_paise: Optional[int] = None
    account_id: Optional[str] = None


@dataclass(frozen=True)
class Part:
    goes_to: str
    quantity: Decimal
    value_paise: int
    blocked_tax_paise: int
    account_id: Optional[str]          # None where the ledger is the product's own (held, sold) or nobody has said (cost)

    @property
    def amount_paise(self) -> int:
        return self.value_paise + self.blocked_tax_paise


@dataclass(frozen=True)
class Owed:
    """One row of what has arrived and is not billed."""
    row: Mapping
    quantity: Decimal
    rate_paise: Optional[int]
    exchange_rate: Optional[Decimal]
    parts: tuple[Part, ...]
    gap: Optional[str] = None          # why it is not in the total

    @property
    def key(self) -> str:
        return str(self.row.get("order_line_id") or self.row.get("receipt_line_id"))

    @property
    def amount_paise(self) -> int:
        return sum(p.amount_paise for p in self.parts)


@dataclass(frozen=True)
class Working:
    rows: tuple[Owed, ...]
    notes: tuple[str, ...] = field(default=())

    @property
    def total_paise(self) -> int:
        return sum(r.amount_paise for r in self.rows)

    @property
    def gaps(self) -> tuple[str, ...]:
        return tuple(r.gap for r in self.rows if r.gap)


def _money(value: Decimal) -> int:
    return int(value.quantize(Decimal(1), rounding=ROUND_HALF_UP))


def _name(row: Mapping) -> str:
    who = f", {row['vendor_name']}" if row.get("vendor_name") else ""
    return f"{row.get('description') or 'A line'} ({row.get('document_no') or 'no number'}{who})"


def _blocked_tax(row: Mapping, value_paise: int, quantity: Decimal) -> int:
    """The tax that is part of the cost: all of it where the order says its credit is blocked, none otherwise."""
    if row.get("itc_eligible", True) or row.get("order_line_id") is None:
        return 0
    bps = _money(to_decimal(row.get("gst_rate_percent")) * 100)
    cess = compensation_cess.line_cess(taxable_paise=value_paise, quantity=quantity, cess_rate_bps=int(row.get("cess_rate_bps") or 0),
                                       cess_specific_paise_per_unit=int(row.get("cess_specific_paise_per_unit") or 0)).cess_paise
    return sum(compute_line_gst(value_paise, bps, bool(row.get("is_inter_state")))) + cess


def _split(total: int, part: Decimal, whole: Decimal) -> int:
    return 0 if whole <= 0 else _money(Decimal(total) * part / whole)


def _priced(row: Mapping, answer: Answer, rates: Mapping[str, Decimal]) -> tuple[Optional[int], Optional[Decimal], int, int, Optional[str]]:
    """(rate for one unit, exchange rate, value, blocked tax, why it cannot be priced)."""
    quantity, name = to_decimal(row.get("unbilled")), _name(row)
    rate = row.get("rate_paise") if row.get("order_line_id") else answer.rate_paise
    if not rate:
        return None, None, 0, 0, (f"{name}: the order gives it no price, so it is not in the total. Correct the order." if row.get("order_line_id") else
                                  f"{name}: it came against no order, so no price is held. Type the price for one unit before GST, or say which bill it was billed on.")
    currency = str(row.get("currency") or "INR").upper()
    value = int(quantity * int(rate))
    if currency == "INR":
        return int(rate), None, value, _blocked_tax(row, value, quantity), None
    exchange = rates.get(currency)
    if exchange is None or exchange <= 0:
        return int(rate), None, 0, 0, f"{name}: it is priced in {currency}. Type what one {currency} was worth in rupees that day."
    value = _money(Decimal(value) * exchange)
    return int(rate), exchange, value, _blocked_tax(row, value, quantity), None


def work_out(rows: Iterable[Mapping], *, answers: Mapping[str, Answer], rates: Mapping[str, Decimal], on_hand: Mapping[str, Decimal],
             stocked: Mapping[str, Optional[str]]) -> Working:
    """`on_hand` is each stock item's quantity on the day by the stock ledger, less than nothing where more was sold than any bill has brought in. `stocked` is the
    client's goods items and the unit each is counted in; an item that is not there is not stock."""
    short = {item: -qty for item, qty in on_hand.items() if qty < 0}
    out: list[Owed] = []
    notes: list[str] = []
    for row in rows:
        quantity = to_decimal(row.get("unbilled"))
        answer = answers.get(str(row.get("order_line_id") or row.get("receipt_line_id")), Answer())
        rate, exchange, value, tax, gap = _priced(row, answer, rates)
        parts: list[Part] = []
        item = str(row.get("service_catalogue_id") or "")
        if gap:
            pass
        elif item not in stocked:
            parts.append(Part(COST, quantity, value, tax, answer.account_id or row.get("expense_account_id")))
        else:
            unit, its_unit = (str(u or "").strip().upper() for u in (row.get("unit"), stocked[item]))
            sold = min(short.get(item, Decimal(0)), quantity)
            if sold > 0 and unit and its_unit and unit != its_unit:
                notes.append(f"{_name(row)}: more of this item was sold than the stock ledger holds, but the order counts it in {unit} and the item in {its_unit}, "
                             "so none of it is treated as sold.")
                sold = Decimal(0)
            if sold > 0:
                short[item] -= sold
                parts.append(Part(SOLD, sold, _split(value, sold, quantity), _split(tax, sold, quantity), None))
            if quantity > sold:
                parts.append(Part(HELD, quantity - sold, value - sum(p.value_paise for p in parts), tax - sum(p.blocked_tax_paise for p in parts), None))
        out.append(Owed(row, quantity, rate, exchange, tuple(p for p in parts if p.amount_paise), gap))
    return Working(tuple(out), tuple(notes))


def by_ledger(parts: Iterable[tuple[str, int]], owed_account: str) -> dict[str, int]:
    """Debits as plus and the amount owed as minus, ledger by ledger. They add to nothing."""
    out: dict[str, int] = {}
    for account, amount in parts:
        out[account] = out.get(account, 0) + amount
        out[owed_account] = out.get(owed_account, 0) - amount
    return out


def change(target: Mapping[str, int], before: Mapping[str, int]) -> dict[str, int]:
    """What has to be posted so that the ledgers move from `before` to `target`."""
    moved = {a: target.get(a, 0) - before.get(a, 0) for a in [*target, *(b for b in before if b not in target)]}
    return {a: v for a, v in moved.items() if v}

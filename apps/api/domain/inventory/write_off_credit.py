"""Whose credit goes back when goods are lost, and under which head (POST-B-223). Pure: decides, reads nothing.

CGST ACT s.17(5)(h): no input tax credit on "goods lost, stolen, destroyed, written off or disposed of by way of gift or free samples". The credit to give back is the credit that
was TAKEN on those very goods, so it is a fact about the bills they came on: their rate on the day, central and State tax or integrated tax. It was worked out at the rate the item
is sold at today and split between central and State tax unless somebody said otherwise.

WHICH BILL A LOST UNIT CAME ON. Nobody records it unit by unit, and the Act does not say how to tell. So the units on hand are followed from the stock ledger, first in first out,
and the oldest of them are PROPOSED; a person who knows better (a batch number, a damaged consignment) names the bills. Goods that came on no bill recorded here (opening stock, goods
found at a count, goods made) have no bill to read, and their credit is worked at the item's own rate as before, and said to be.

  a purchase            adds units of that bill
  its cancellation,     take that bill's units first
  a return to supplier
  a sale, a loss        take the oldest units
  a sale come back      puts back the units that went out last
"""
from __future__ import annotations

from dataclasses import dataclass, field
from decimal import ROUND_HALF_UP, Decimal
from typing import Iterable, Mapping, Optional

from domain.money_text import percent_text

HEADS = ("cgst_paise", "sgst_paise", "igst_paise", "cess_paise")

#: Movements that bring back goods which had gone out, so the units are the ones that left last.
COMES_BACK = frozenset({"sale_reversal", "sale_return", "transfer", "production_reversal"})

NO_BILL_WORDS = "came on no bill recorded here"


@dataclass(frozen=True)
class ItemOnBill:
    """One bill's goods of one item, and the credit that was taken on all of them."""
    bill_id: str
    bill_no: str
    bill_date: str
    quantity: Decimal
    #: Credit taken, by head. Tax the Act blocked was never credit: it is in the cost of the goods, and is not here.
    credit: Mapping[str, int]
    #: Units already written off against this bill.
    written_off: Decimal = Decimal(0)

    def share(self, quantity: Decimal) -> dict[str, int]:
        if self.quantity <= 0:
            return dict.fromkeys(HEADS, 0)
        return {h: _round(Decimal(int(self.credit.get(h) or 0)) * quantity / self.quantity) for h in HEADS}


@dataclass
class WriteOffCredit:
    """What goes back, bill by bill, and what could only be worked at a rate."""
    portions: list[tuple[ItemOnBill, Decimal, dict[str, int]]] = field(default_factory=list)
    rate_quantity: Decimal = Decimal(0)
    rate_value_paise: int = 0
    rate_bps: int = 0
    rate_heads: dict[str, int] = field(default_factory=lambda: dict.fromkeys(HEADS, 0))
    #: Tax worked at the rate whose heads nobody has said: whether the units on no bill were bought from another State (POST-A-998). It is in no head and not in the total.
    unsaid_paise: int = 0

    @property
    def heads(self) -> dict[str, int]:
        return {h: self.rate_heads[h] + sum(p[2][h] for p in self.portions) for h in HEADS}

    @property
    def total_paise(self) -> int:
        return sum(self.heads.values())


def units_by_bill(movements: Iterable[Mapping], *, opening_deficit: Decimal = Decimal(0), named: Optional[Mapping[str, Mapping[str, Decimal]]] = None) -> list[tuple[Optional[str], Decimal]]:
    """The units on hand, oldest first, each with the bill it came on (None where there is none).

    `movements` are the item's rows in the order they were recorded, each with `of_bill` where the movement is about one bill. `named` says, for a write-off's own row, the bills a
    person said its units came on."""
    held: list[list] = []
    gone: list[list] = []
    short = Decimal(opening_deficit)
    for m in movements:
        quantity = Decimal(str(m.get("quantity_delta") or 0))
        if quantity > 0:
            covered = min(quantity, short)
            short -= covered
            _put(held, gone, m, quantity - covered)
        elif quantity < 0:
            left = -quantity
            wanted = (named or {}).get(str(m.get("id"))) or ({str(m["of_bill"]): left} if m.get("of_bill") else {})
            for bill, units in wanted.items():
                left -= _take(held, gone, min(units, left), bill)
            left -= _take(held, gone, left, None)
            short += left
    return [(bill, units) for bill, units in held if units > 0]


def _put(held: list, gone: list, movement: Mapping, quantity: Decimal) -> None:
    back = []
    while movement.get("movement_type") in COMES_BACK and gone and quantity > 0:
        bill, units = gone.pop()
        part = min(units, quantity)
        back.append([bill, part])
        quantity -= part
        if units > part:
            gone.append([bill, units - part])
    held[:0] = reversed(back)          # they were the oldest when they went, so they go back in front
    if quantity > 0:
        held.append([movement.get("of_bill"), quantity])


def _take(held: list, gone: list, quantity: Decimal, bill: Optional[str]) -> Decimal:
    """Take up to `quantity`, of one bill or of whatever is oldest, and say how many there were."""
    taken = Decimal(0)
    for layer in held:
        if taken >= quantity:
            break
        if bill is not None and str(layer[0] or "") != bill:
            continue
        part = min(layer[1], quantity - taken)
        if part > 0:
            layer[1] -= part
            taken += part
            gone.append([layer[0], part])
    return taken


def proposed(on_hand: Iterable[tuple[Optional[str], Decimal]], quantity: Decimal) -> dict[str, Decimal]:
    """The oldest units on hand, by bill. What came on no bill, and what is not on hand at all, is left out: it is worked at a rate."""
    out: dict[str, Decimal] = {}
    left = Decimal(quantity)
    for bill, units in on_hand:
        part = min(units, left)
        if part <= 0:
            continue
        left -= part
        if bill:
            out[str(bill)] = out.get(str(bill), Decimal(0)) + part
    return out


def problem_with(named: Mapping[str, Decimal], bills: Mapping[str, ItemOnBill], quantity: Decimal) -> Optional[str]:
    """Why what a person said about the bills cannot be, or None."""
    for bill_id, units in named.items():
        bill = bills.get(bill_id)
        if bill is None:
            return "One of these bills did not bring this item, or is not a received bill of this client."
        if units <= 0:
            return f"Bill {bill.bill_no}: say how many units came on it, or leave it out."
        left = bill.quantity - bill.written_off
        if units > left:
            return (f"Bill {bill.bill_no} brought {units_text(bill.quantity)} units" + (f", and {units_text(bill.written_off)} are already written off" if bill.written_off > 0 else "")
                    + f". {units_text(units)} cannot have come on it.")
    if sum(named.values(), Decimal(0)) > quantity:
        return f"The bills add up to more than the {units_text(quantity)} units being written off."
    return None


def worked(named: Mapping[str, Decimal], bills: Mapping[str, ItemOnBill], *, quantity: Decimal, value_paise: int, rate_bps: int, is_interstate: Optional[bool]) -> WriteOffCredit:
    """The credit to give back: each bill's own for its units, and the item's rate on the value of the rest. Which heads the rest is in turns on where it was bought; None is
    nobody has said, and it is then in none."""
    out = WriteOffCredit(rate_bps=rate_bps)
    for bill_id, units in named.items():
        out.portions.append((bills[bill_id], units, bills[bill_id].share(units)))
    out.rate_quantity = max(Decimal(0), quantity - sum(named.values(), Decimal(0)))
    if out.rate_quantity > 0 and quantity > 0:
        out.rate_value_paise = _round(Decimal(value_paise) * out.rate_quantity / quantity)
        tax = _round(Decimal(out.rate_value_paise) * rate_bps / 10_000)
        if is_interstate is None:
            out.unsaid_paise = tax
            return out
        half = tax // 2
        # An odd paisa goes to central tax, so the two heads add back to the entry.
        out.rate_heads.update({"igst_paise": tax} if is_interstate else {"cgst_paise": tax - half, "sgst_paise": half})
    return out


#: What a write-off is asked where some of its units are on no bill recorded here.
ASK_WHERE_BOUGHT = ("Say whether the units on no bill were bought from another State: the credit on them goes back as IGST if they were, and as CGST and SGST if they were not.")


def said(credit: WriteOffCredit, *, is_interstate: Optional[bool]) -> list[str]:
    """How the figure was reached: the register row's note, and what the screen shows."""
    out = []
    if credit.portions:
        out.append("The credit taken on " + ", ".join(f"bill {b.bill_no} ({units_text(q)} units)" for b, q, _h in credit.portions) + ", as those bills charged it.")
    if credit.unsaid_paise:
        out.append(f"{units_text(credit.rate_quantity)} units {NO_BILL_WORDS}. {ASK_WHERE_BOUGHT}")
    elif credit.rate_quantity > 0:
        out.append(f"{units_text(credit.rate_quantity)} units {NO_BILL_WORDS}. Their amount is APPROXIMATED at the item's own rate of {percent_text(credit.rate_bps)}, not from the purchase invoices; split as "
                   f"{'IGST' if is_interstate else 'CGST + SGST'}. Verify both against the original purchases for a high-value write-off.")
    return out


def units_text(quantity: Decimal) -> str:
    text = f"{Decimal(quantity):f}"
    return text.rstrip("0").rstrip(".") if "." in text else text


def _round(value: Decimal) -> int:
    return int(value.quantize(Decimal(1), rounding=ROUND_HALF_UP))

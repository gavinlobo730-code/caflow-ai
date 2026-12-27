"""Which bills are still unpaid once the vouchers of the old books have moved them (POST-A-946). Pure: no database.

A client's opening bills are what was unpaid on the day its books here begin, and the vouchers of the old books that came in after them paid some and raised
others. Tally keeps, on the line of a customer or supplier, which of its references the voucher moved, so the bills unpaid now are the opening ones plus
every movement of each reference. On Tally's own sample company that is, bill for bill, the list Tally itself gives as unpaid at the end of the year.

A REFERENCE IS ONE PARTY'S. "1" of one customer and "1" of another are two bills.

ONLY WHAT IS KNOWN TO BE A BILL BECOMES ONE. A reference nobody here opened (it was open before the books here begin and was not brought in, or it is an
invoice made here) cannot be told from what moved it alone: an advance set against a sale would read as a new unpaid bill. It is named, and so is a
reference that ends on the other side, which is an advance and not a bill.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Iterable, Optional

from domain.tally.export_reader import due_day

_OPENS_A_BILL, _OPENS_AN_ADVANCE = "new ref", "advance"
#: Money Tally leaves on the account and against no reference.
_NO_REFERENCE = "on account"


@dataclass(frozen=True)
class Moved:
    """One line of an old voucher, on one reference. `owed_paise` is above nil where it adds to what the party owes, or is owed."""
    party_id: str
    reference: str
    kind: str
    owed_paise: int
    billed_on: Optional[str]
    credit_period: str = ""


@dataclass
class OpenBill:
    party_id: str
    reference: str
    #: What was unpaid on the opening day; nil for a bill the old vouchers raised.
    opening_paise: int = 0
    paise: int = 0
    is_bill: bool = False
    is_advance: bool = False
    billed_on: Optional[str] = None
    due_on: Optional[str] = None


@dataclass
class Worked:
    bills: dict[tuple[str, str], OpenBill] = field(default_factory=dict)
    #: (party, reference, paise) of each that ends on the other side: an advance, or a bill paid twice.
    other_way: list[tuple[str, str, int]] = field(default_factory=list)
    #: (party, reference) of each moved and opened nowhere here.
    not_opened: list[tuple[str, str]] = field(default_factory=list)


def key(party_id: str, reference: str) -> tuple[str, str]:
    """Tally's references are one name whatever the capitals."""
    return str(party_id), " ".join((reference or "").split()).casefold()


def apart(reference: str, party_name: str) -> str:
    """How a reference two customers share is numbered here, where an invoice number is one per client."""
    return f"{reference} ({party_name})"


def _taken(bill: OpenBill, move: Moved) -> None:
    kind = (move.kind or "").strip().lower()
    # Its day is that of what raised it: never of money that came before it, and of the line that opened it before any other of the same day.
    opens = kind == _OPENS_A_BILL and not bill.is_bill
    if move.owed_paise > 0 and (bill.billed_on is None or opens):
        bill.billed_on = move.billed_on
        bill.due_on = due_day(move.billed_on, move.credit_period or "")[0] if move.billed_on else None
    bill.paise += move.owed_paise
    bill.is_bill = bill.is_bill or kind == _OPENS_A_BILL
    bill.is_advance = bill.is_advance or kind == _OPENS_AN_ADVANCE


def work(opening: Iterable[OpenBill], moves: Iterable[Moved]) -> Worked:
    """The bills unpaid after `moves`, given in the order they were made. A bill nothing moved comes back as it was."""
    out = Worked()
    held: dict[tuple[str, str], OpenBill] = {}
    for bill in opening:
        bill.paise, bill.is_bill = bill.opening_paise, True
        held[key(bill.party_id, bill.reference)] = bill
    for move in moves:
        if (move.kind or "").strip().lower() == _NO_REFERENCE or not (move.reference or "").strip():
            continue
        _taken(held.setdefault(key(move.party_id, move.reference), OpenBill(move.party_id, " ".join(move.reference.split()))), move)
    for at, bill in held.items():
        if bill.paise < 0 and (bill.is_bill or bill.is_advance):
            out.other_way.append((bill.party_id, bill.reference, -bill.paise))
            bill.paise = 0
        if bill.is_bill:
            out.bills[at] = bill
        elif bill.paise:
            out.not_opened.append((bill.party_id, bill.reference))
    return out

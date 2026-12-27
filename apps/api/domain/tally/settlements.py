"""What a Tally receipt or payment sets off, for one that comes in beside the year's invoices and bills (POST-B-175). Pure: no database.

Tally keeps, on the line of the customer or the supplier, which of its references the money is against ("Agst Ref"), a reference it opens for money that is
against nothing yet ("Advance", "New Ref"), and what it leaves on the account. An invoice does the same from its side: it opens a reference of its own, and
may be set against an advance. So a receipt settles the document that opened the reference it names, and one that opened a reference settles the documents
that name it.

A voucher is one of ours only where it is one party, one bank or cash ledger and at most the tax taken off. Anything else on it (a discount, bank charges,
a second party) has no place on a receipt here, and it stays the entry it was.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, Callable, Optional

from domain.spreadsheet_cells import fold_name

RECEIPT, PAYMENT = "Receipt", "Payment"
CUSTOMER, SUPPLIER = "customer", "vendor"
#: The side the party's line is on: a customer is credited with what they paid, a supplier debited with what they were paid.
_PARTY_OF = {RECEIPT: (CUSTOMER, False), PAYMENT: (SUPPLIER, True)}
_TDS = re.compile(r"\bTDS\b", re.I)
_OPENS = {"advance", "new ref"}
_AGAINST = "agst ref"
#: How the money moved, in Tally's words -> the kind of payment here.
_HOW = (("cheque", "cheque"), ("neft", "neft"), ("rtgs", "rtgs"), ("upi", "upi"))


@dataclass
class Money:
    """A receipt from one customer or a payment to one supplier."""
    party_id: str
    #: The bank or cash ledger's account.
    account: dict
    cash: bool
    #: What moved through that ledger, and the tax taken off it. The party's line is the two together.
    paid_paise: int
    tds_paise: int
    bills: list[dict] = field(default_factory=list)
    how: str = "bank"
    number: str = ""


def _line_is(line: dict, find: Callable[[str], Any]) -> tuple[str, Optional[dict]]:
    """('customer' | 'vendor' | 'cash' | 'bank' | 'tds' | 'other', the account)."""
    kind, record = find(line["ledger_name"])
    if kind in (CUSTOMER, SUPPLIER):
        return kind, {"id": record}
    if kind is None:
        return "other", None
    subtype = str(record.get("account_subtype") or "").lower()
    if subtype == "cash":
        return "cash", record
    if subtype.startswith("bank"):
        return "bank", record
    if record.get("system_account_key") in ("tds_receivable", "tds_payable") or _TDS.search(record.get("account_name") or ""):
        return "tds", record
    return "other", record


def as_money(voucher: dict, find: Callable[[str], Any]) -> Optional[Money]:
    """The voucher as a receipt or a supplier payment, or None where it is more than that. `find(ledger name)` answers (what it is, its id or its account)."""
    if voucher["base_type"] not in _PARTY_OF:
        return None
    wanted, party_debited = _PARTY_OF[voucher["base_type"]]
    said: dict[str, list[tuple[dict, dict]]] = {}
    for line in voucher["lines"]:
        what, record = _line_is(line, find)
        said.setdefault(what, []).append((line, record or {}))
    through = said.get("cash", []) + said.get("bank", [])
    party, tds = said.get(wanted, []), said.get("tds", [])
    if len(party) != 1 or len(through) != 1 or len(tds) > 1 or set(said) - {wanted, "cash", "bank", "tds"}:
        return None
    (owed, who), (money, account) = party[0], through[0]
    if bool(owed["is_debit"]) is not party_debited or any(bool(ln["is_debit"]) is party_debited for ln, _r in through + tds):
        return None
    instrument = money.get("instrument") or {}
    how = str(instrument.get("how") or "").lower()
    return Money(who["id"], account, bool(said.get("cash")), int(money["amount_paise"]), sum(int(ln["amount_paise"]) for ln, _r in tds),
                 owed.get("bills") or [], "cash" if said.get("cash") else next((ours for word, ours in _HOW if word in how), "bank"),
                 str(instrument.get("number") or ""))


@dataclass
class Paper:
    """An invoice or a bill as money is set against it: the references it opened, the ones it was itself set against, and what is left of it."""
    id: str
    name: str
    left_paise: int
    draft: bool = False
    opens: frozenset[str] = frozenset()
    against: dict[str, int] = field(default_factory=dict)


def paper(row_id: str, name: str, left_paise: int, bills: list[dict], *, draft: bool = False, also: tuple[str, ...] = ()) -> Paper:
    """`bills` are the references on the party's line of its own voucher; `also` a name it goes by where Tally's line is not kept (a carried-over bill)."""
    against: dict[str, int] = {}
    for b in bills:
        if b["kind"].lower() == _AGAINST:
            against[fold_name(b["reference"])] = against.get(fold_name(b["reference"]), 0) + abs(int(b["amount_paise"]))
    opens = {fold_name(b["reference"]) for b in bills if b["kind"].lower() in _OPENS} | {fold_name(a) for a in also}
    return Paper(row_id, name, left_paise, draft, frozenset(o for o in opens if o), against)


@dataclass
class SetOff:
    #: {document: what of it this money settles}
    paise: dict[str, int] = field(default_factory=dict)
    #: The references it names that no document here opened.
    unknown: list[str] = field(default_factory=list)
    #: The documents it settles that are not in the books yet.
    drafts: list[str] = field(default_factory=list)
    _uses: list[tuple[Paper, str, int]] = field(default_factory=list)

    def _settle(self, one: Paper, reference: str, paise: int) -> int:
        take = min(paise, one.left_paise - self.paise.get(one.id, 0))
        if take <= 0:
            return 0
        if one.draft:
            self.drafts.append(one.name)
        self.paise[one.id] = self.paise.get(one.id, 0) + take
        self._uses.append((one, reference, take))
        return take

    def recorded(self) -> None:
        """The money is in the books: what it settled is off each document, and off the advance the document was set against."""
        for one, reference, paise in self._uses:
            one.left_paise -= paise
            if reference in one.against:
                one.against[reference] -= paise


def set_off(bills: list[dict], papers: list[Paper], money_paise: int) -> SetOff:
    """What this money settles. Never more than a document has left, than the reference carries or than the money itself: one voucher can set an invoice off
    against the money and a credit note together, and the credit note is not the money. What is over stays on the party's account."""
    said, way = SetOff(), sum(int(b["amount_paise"]) for b in bills)
    for bill in bills:
        if int(bill["amount_paise"]) * way < 0:         # the credit note, on the other side from the money
            continue
        reference, left = fold_name(bill["reference"]), min(abs(int(bill["amount_paise"])), money_paise - sum(said.paise.values()))
        if bill["kind"].lower() == _AGAINST:
            opened = [p for p in papers if reference in p.opens]
            if not opened:
                said.unknown.append(bill["reference"])
            for one in opened:
                left -= said._settle(one, reference, left)
        elif bill["kind"].lower() in _OPENS:
            for one in papers:
                left -= said._settle(one, reference, min(left, one.against.get(reference, 0)))
    return said

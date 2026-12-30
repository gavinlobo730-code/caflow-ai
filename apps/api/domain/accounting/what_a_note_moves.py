"""What a credit or a debit note moves: how much of it its own document takes, what is left as the party's credit, and what the books post (POST-A-585).

A NOTE CORRECTS A SUPPLY AND NOT A BALANCE. CGST Act s.34(1) lets a supplier issue a credit note where the value or the tax charged was too much, or the goods came
back; it does not ask whether the customer has paid. So a note is measured against what the document is WORTH, and what the document still OWES decides only how much of
the note is taken off it. The rest is owed to the party: goods returned after the invoice was paid leave the customer in credit. A note that raises a document is all
taken by it.

IN A FOREIGN CURRENCY there are two amounts. The note's value for GST is at the rate frozen on its document, because it corrects the value of that supply and
that value was taken at the rate of that supply's own day (CGST Rules, rule 34), so its header in rupees is always at that rate. What the BOOKS take it at is the
question Accounting Standard 11 leaves open. Paragraph 9 records a transaction at the rate of its own date; paragraph 14 finds an exchange difference where the rate
moved between a transaction and its settlement. Neither says whether a return is a transaction of its own or the undoing of the first one, so the person who issues
the note says which (`rate_basis`):

  * `document_rate`: the note undoes that much of the document, at the document's rate. No exchange difference arises.
  * `own_day_rate`: the sale or purchase taken back (or added) is at the rate of the note's own day. What it takes off the document is what the document
    carries, and the gap is an exchange gain or loss. What is left as credit, or is newly owed, arose that day and is carried at that day's rate.

Profit is the same either way: only how much of it is called an exchange difference changes.

`exchange_paise` is a gain above nil and a loss below it. Beside the choice it holds a few paise where a note clears the last of a document's currency and takes the last
of its rupees with it, as a receipt does.

Pure: integers in, integers out.
"""
from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Any, Mapping, Optional

from domain.currency.conversion import to_base_minor
from domain.currency.open_in_currency import at_more_than_one_rate, rupees_that_go_with, what_is_open

DOCUMENT_RATE = "document_rate"
OWN_DAY_RATE = "own_day_rate"
BASES = (DOCUMENT_RATE, OWN_DAY_RATE)

_HEADS = ("cgst_paise", "sgst_paise", "igst_paise", "cess_paise")


@dataclass(frozen=True)
class Moves:
    #: What its own document takes of it, in the document's currency (paise where that is rupees) and in rupees.
    applied_minor: int
    applied_paise: int
    #: What is left of it as the party's credit.
    left_minor: int
    left_paise: int
    #: What the party's account moves by: the two rupee figures above.
    party_paise: int
    #: The sale or purchase taken back or added, in the books.
    books_taxable_paise: int
    exchange_paise: int


def _int(value: Any) -> int:
    return int(value or 0)


def is_foreign(note: Mapping[str, Any]) -> bool:
    return str(note.get("txn_currency") or "INR").strip().upper() != "INR"


def total_minor(note: Mapping[str, Any]) -> int:
    """The note's own total in the smallest unit of its currency, which is paise for a note in rupees."""
    return _int(note.get("txn_total")) if is_foreign(note) else _int(note.get("total_paise"))


def _tax(note: Mapping[str, Any]) -> int:
    """The tax in what the party owes or is owed. Under reverse charge there is none: the supplier charged no tax, and the client's own runs between its credit and its
    liability."""
    return 0 if note.get("is_reverse_charge") else sum(_int(note.get(h)) for h in _HEADS)


def _own_day(note: Mapping[str, Any]) -> Optional[Decimal]:
    if str(note.get("rate_basis") or DOCUMENT_RATE) != OWN_DAY_RATE:
        return None
    return Decimal(str(note["books_rate"]))


def _in_rupees(note: Mapping[str, Any], document: Optional[Mapping[str, Any]], *, lowers: bool, is_bill: bool) -> Moves:
    total = _int(note.get("total_paise"))
    takes = 0 if document is None else total if not lowers else max(0, min(total, what_is_open(document, is_bill=is_bill).paise))
    left = total - takes if lowers else 0
    return Moves(applied_minor=takes, applied_paise=takes, left_minor=left, left_paise=left, party_paise=total,
                 books_taxable_paise=_int(note.get("taxable_amount_paise")), exchange_paise=0)


def _exchange(party: int, value: int, *, lowers: bool, is_bill: bool) -> int:
    """What the entry is short of on its credit side, which is a gain; nil or below, a loss. The party is debited where a note lowers a bill or raises an invoice,
    and credited where it lowers an invoice or raises a bill; the sale or purchase and its tax stand on the other side."""
    return party - value if lowers == is_bill else value - party


def of_a_note(note: Mapping[str, Any], document: Optional[Mapping[str, Any]], *, lowers: bool, is_bill: bool, minor_unit: int = 2) -> Moves:
    """What issuing `note` moves. `document` is the invoice or bill it names, as it stands now, or None; a note in a foreign currency always names one.

    `lowers`: a credit note on an invoice or a debit note on a bill. The other two raise what is owed."""
    if not is_foreign(note):
        return _in_rupees(note, document, lowers=lowers, is_bill=is_bill)
    if document is None:
        raise ValueError("a note in a foreign currency corrects a document in that currency")
    whole, value, own_day = total_minor(note), _int(note.get("total_paise")), _own_day(note)
    taxable = _int(note.get("taxable_amount_paise")) if own_day is None else to_base_minor(_int(note.get("txn_taxable")), own_day, minor_unit)

    if not lowers:
        party = value if own_day is None else to_base_minor(whole, own_day, minor_unit)
        return Moves(applied_minor=whole, applied_paise=party, left_minor=0, left_paise=0, party_paise=party, books_taxable_paise=taxable,
                     exchange_paise=_exchange(party, taxable + _tax(note), lowers=lowers, is_bill=is_bill))

    left = what_is_open(document, is_bill=is_bill)
    takes = max(0, min(whole, left.minor))
    if takes == 0:
        relieved = 0
    elif takes == left.minor or at_more_than_one_rate(document, is_bill=is_bill):
        relieved = rupees_that_go_with(document, takes, is_bill=is_bill, minor_unit=minor_unit)
    else:
        relieved = min(value, left.paise)                    # all of the note, at the document's rate: its own rupee total, and no paisa of difference
    rest = whole - takes
    kept = 0 if rest == 0 else max(0, value - relieved) if own_day is None else to_base_minor(rest, own_day, minor_unit)
    party = relieved + kept
    return Moves(applied_minor=takes, applied_paise=relieved, left_minor=rest, left_paise=kept, party_paise=party, books_taxable_paise=taxable,
                 exchange_paise=_exchange(party, taxable + _tax(note), lowers=lowers, is_bill=is_bill))


def left_of(note: Mapping[str, Any]) -> tuple[int, int]:
    """What is still left of an ISSUED note that lowers: (in its currency's smallest unit, in rupees). (0, 0) for one that is not issued."""
    if note.get("status") != "issued" or note.get("deleted_at"):
        return 0, 0
    carried = _int(note["party_paise"]) if note.get("party_paise") is not None else _int(note.get("total_paise"))
    paise = carried - _int(note.get("applied_paise"))
    return (_int(note.get("txn_total")) - _int(note.get("applied_txn")), paise) if is_foreign(note) else (paise, paise)

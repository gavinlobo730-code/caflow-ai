"""What an invoice or a bill billed in a foreign currency still has open, in its own currency and in rupees, and the rupees a part of it takes with it.

A foreign document carries two amounts that move together. Three things move them: money (a receipt, a payment, an advance applied), a note that lowers it (a
credit note on an invoice, a debit note on a bill) and a note that raises it (the other two). Until POST-A-585 no note could be raised against one, so nine places
worked the foreign side out as the total less what was paid, and each left the notes out of its own copy.

THE DATABASE HOLDS THE ANSWER: `txn_outstanding` and `outstanding_paise` are generated columns (migrations 280, 278 and 1006), and a row that has them is read. A row
that came from anywhere else (mock mode, a test's double) has the same expression worked out here, which is the only other copy of it.

WHAT A PART OF IT TAKES IN RUPEES. The document's own booked rate, with the last of the currency taking the last of the rupees, so nothing is left behind by rounding.
Where its rupees are not all at that rate, each part takes its share of what is there: a bill whose TDS was worked at a rate of its own (POST-A-859), and a document a
note raised at the rate of the note's own day. Taking the booked rate there would find the rupees run out before the currency does, or some left over after it.

A note is converted head by head, so after one the rupees left may be a few paise off the currency left. A part that would take under a rupee more than is there takes
what is there (`ROUNDING`); more than that is a document an older note moved in rupees alone (POST-A-579), and the caller refuses it.

Pure: integers in, integers out.
"""
from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Any, Mapping

from domain.currency.conversion import to_base_minor


ROUNDING = 99


@dataclass(frozen=True)
class Open:
    """What is still owed on one document: `minor` in its currency's smallest unit, `paise` in rupees."""
    minor: int
    paise: int


def _int(value: Any) -> int:
    return int(value or 0)


def raised_minor(document: Mapping[str, Any], *, is_bill: bool) -> int:
    """What notes have added to it in its currency."""
    return _int(document.get("credit_note_txn" if is_bill else "debit_note_txn"))


def open_minor(document: Mapping[str, Any], *, is_bill: bool) -> int:
    if document.get("txn_outstanding") is not None:
        return _int(document["txn_outstanding"])
    total, lowered = ("txn_net_payable", "debited_txn") if is_bill else ("txn_total", "credited_txn")
    return _int(document.get(total)) + raised_minor(document, is_bill=is_bill) - _int(document.get("paid_txn")) - _int(document.get(lowered))


def open_paise(document: Mapping[str, Any], *, is_bill: bool) -> int:
    if document.get("outstanding_paise") is not None:
        return _int(document["outstanding_paise"])
    total, raised, lowered = ("net_payable_paise", "credit_note_paise", "debited_paise") if is_bill else ("total_paise", "debit_note_paise", "credited_paise")
    return _int(document.get(total)) + _int(document.get(raised)) - _int(document.get("paid_paise")) - _int(document.get(lowered))


def what_is_open(document: Mapping[str, Any], *, is_bill: bool) -> Open:
    return Open(open_minor(document, is_bill=is_bill), open_paise(document, is_bill=is_bill))


def as_expected(document: Mapping[str, Any], *, is_bill: bool) -> dict[str, int]:
    """What was read of it, for a database function to compare with the row once it holds the lock: both figures, so a note of either kind recorded meanwhile is seen."""
    left = what_is_open(document, is_bill=is_bill)
    return {"expect_open_txn": left.minor, "expect_open_paise": left.paise}


def at_more_than_one_rate(document: Mapping[str, Any], *, is_bill: bool) -> bool:
    return bool(document.get("tds_exchange_rate")) or raised_minor(document, is_bill=is_bill) != 0


def rupees_that_go_with(document: Mapping[str, Any], used_minor: int, *, is_bill: bool, minor_unit: int) -> int:
    """The rupees `used_minor` of what is open takes off the document."""
    left = what_is_open(document, is_bill=is_bill)
    if used_minor == left.minor:
        return left.paise
    if left.minor > 0 and at_more_than_one_rate(document, is_bill=is_bill):
        return (2 * left.paise * used_minor + left.minor) // (2 * left.minor)
    takes = to_base_minor(used_minor, Decimal(str(document.get("exchange_rate") or 1)), minor_unit)
    return left.paise if 0 < takes - left.paise <= ROUNDING else takes

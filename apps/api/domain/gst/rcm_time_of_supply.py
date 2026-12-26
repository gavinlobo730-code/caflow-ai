"""The day the tax on a reverse-charge purchase fell due, where it is before the bill (POST-A-887).

THE RULE
    A return declares a reverse-charge purchase in the month of the BILL's date. The Act does not always: under CGST Act s.12(3) the tax on GOODS falls
    due on the earliest of the day they are received, the day they are paid for, and the day after thirty days from the supplier's invoice; under
    s.13(3) the tax on SERVICES falls due on the earlier of the payment and the day after sixty days from the supplier's invoice, or, where the client
    has to issue the invoice itself, on that invoice's date (clause (c), section 117 of the Finance (No. 2) Act 2024, in force 1 November 2024 by
    Notification 17/2024-Central Tax). Section 20 of the IGST Act applies both to inter-State tax. The payment is the earlier of its entry in the
    books and its debit in the bank.

WHAT IS ANSWERED, AND WHAT IS NOT
    Only a day BEFORE the bill's own can put the tax in an earlier return than the one it is declared in, so the thirtieth and the sixtieth day, which
    come after it, are never the answer here. A bill dated before its tax falls due is declared early, which costs nothing but the cash.
    The receipt of goods counts for goods and the client's own invoice for services: a bill whose lines are of both kinds, or whose lines do not say,
    is judged on its payments alone, the one limb both sub-sections share.
    A part payment is reported as one. Sub-section (2) of each section says how much of a supply a part payment covers and sub-section (3) does not,
    so nothing here says how much of the tax moved. That is for the CA.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from typing import Optional

GOODS, SERVICES = "goods", "services"
#: Clause (c) of s.13(3): Notification 17/2024-Central Tax, para (b).
OWN_INVOICE_COUNTS_FROM = date(2024, 11, 1)

PAID, RECEIVED, OWN_INVOICE = "paid", "received", "own_invoice"


@dataclass(frozen=True)
class Purchase:
    bill_id: str
    bill_no: str
    supplier: str
    bill_date: date
    #: GOODS, SERVICES, or None where the lines are of both kinds or do not say.
    kind: Optional[str]
    total_paise: int
    #: (day, paise) for each payment that settled it, an advance set against it later included.
    payments: tuple[tuple[date, int], ...] = field(default_factory=tuple)
    received_on: Optional[date] = None
    own_invoice_on: Optional[date] = None


@dataclass(frozen=True)
class FellDue:
    on: date
    because: str
    #: What was paid on that day, where the payment is the reason.
    paid_paise: int = 0


def fell_due(p: Purchase) -> Optional[FellDue]:
    """The day the tax fell due where that is before the bill's own date, and which fact makes it so. None where nothing recorded puts it earlier."""
    days: list[FellDue] = []
    if p.payments:
        first = min(day for day, _paise in p.payments)
        days.append(FellDue(first, PAID, sum(paise for day, paise in p.payments if day == first)))
    if p.kind == GOODS and p.received_on:
        days.append(FellDue(p.received_on, RECEIVED))
    if p.kind == SERVICES and p.own_invoice_on and p.own_invoice_on >= OWN_INVOICE_COUNTS_FROM:
        days.append(FellDue(p.own_invoice_on, OWN_INVOICE))
    due = min(days, key=lambda d: d.on, default=None)
    return due if due and due.on < p.bill_date else None


#: Said with every answer: what the books cannot show.
NOT_SEEN = (
    "Checked against the payments, receipt notes and self-invoices recorded here. An advance not yet set against a bill, and goods that came in without "
    "a receipt note, are not seen."
)

"""Suppliers the client has paid whose GST has not come back as credit (POST-B-231, the owner's decision of 30-11-2026: a read-only report).

WHY IT IS WORTH A PAGE OF ITS OWN
    CGST Act section 16(2)(aa) gives the credit only for a document the supplier has reported and the recipient's GSTR-2B carries. A bill that is missing there, and is already
    paid, is money that has left with the tax in it: the client's one hold over the supplier, the next payment, is what this list is read for.

IT DECIDES NOTHING ABOUT THE CREDIT. Whether a bill's credit stands is `rule_36_4.assess`, the pass the GSTR-3B build runs, and it is handed in. This only keeps the bills that
were paid inside the year asked for, puts them under their supplier and words them.

WHAT IS NOT A ROW, AND IS SAID
    A month whose GSTR-2B was never compared has been judged by nobody, so its bills are neither good nor bad here: the months are named. A bill without credit that is not paid is
    counted, because nothing has left for it yet. Credit blocked by section 17(5) was never credit and is left out by the pass itself.
"""
from __future__ import annotations

import calendar
from dataclasses import dataclass
from datetime import date
from typing import Any, Iterable, Mapping, Optional

from domain.gst import rule_36_4

RULE = ("CGST Act section 16(2)(aa): credit is available only for a document the supplier has reported and your GSTR-2B carries. This compares what was paid in the year with the "
        "GSTR-2B months you have reconciled. It changes no credit and no payment.")
WHY = {
    rule_36_4.NOT_IN_2B: "Not in GSTR-2B. The supplier has not reported this bill.",
    rule_36_4.BLOCKED_BY_2B: "In GSTR-2B, and the portal says the credit is not available.",
    rule_36_4.MORE_THAN_2B: "The supplier reported less tax than the bill charges.",
}


@dataclass(frozen=True)
class PaidBill:
    """One bill the pass withholds credit on, and what was paid against it in the year asked for."""
    bill_id: str
    bill_no: str
    bill_date: str
    supplier_id: str
    supplier: str
    gstin: str
    verdict: str
    reason: str
    credit_missing_paise: int
    paid_paise: int
    last_paid_on: Optional[str]

    def as_dict(self) -> dict:
        return {"bill_id": self.bill_id, "bill_no": self.bill_no, "bill_date": self.bill_date, "why": WHY.get(self.verdict, self.reason), "detail": self.reason,
                "credit_missing_paise": self.credit_missing_paise, "paid_paise": self.paid_paise, "last_paid_on": self.last_paid_on}


def month_words(period: str) -> str:
    """A return period's key (MMYYYY) as a person reads it: 'April 2026'."""
    return f"{calendar.month_name[int(period[:2])]} {period[2:]}"


def paid_between(payments: Iterable[Any], first: date, last: date) -> tuple[int, Optional[str]]:
    """(what was paid from the first day to the last, the last day something was). A payment with no readable day counts in no year."""
    inside = [(str(p.paid_on), int(p.amount_paise)) for p in payments if p.paid_on and first.isoformat() <= str(p.paid_on)[:10] <= last.isoformat()]
    return sum(amount for _day, amount in inside), max((day[:10] for day, _amount in inside), default=None)


def by_supplier(bills: Iterable[PaidBill]) -> list[dict]:
    """The suppliers, most credit missing first, each with its bills by date."""
    held: dict[str, list[PaidBill]] = {}
    for b in bills:
        held.setdefault(b.supplier_id or b.supplier, []).append(b)
    out = [{"supplier": mine[0].supplier or "A supplier with no name", "gstin": mine[0].gstin or None, "credit_missing_paise": sum(b.credit_missing_paise for b in mine),
            "paid_paise": sum(b.paid_paise for b in mine), "last_paid_on": max((b.last_paid_on or "" for b in mine), default="") or None,
            "bills": [b.as_dict() for b in sorted(mine, key=lambda b: (b.bill_date, b.bill_no))]} for mine in held.values()]
    return sorted(out, key=lambda s: (-s["credit_missing_paise"], s["supplier"]))


def report(bills: Iterable[PaidBill], *, financial_year: str, unpaid: Mapping[str, int], not_compared: list[str], unexamined: int, also_said: Iterable[str] = ()) -> dict:
    suppliers = by_supplier(bills)
    notes = []
    if unpaid["count"]:
        notes.append(f"{unpaid['count']} more {'bill has' if unpaid['count'] == 1 else 'bills have'} no credit yet and nothing was paid for {'it' if unpaid['count'] == 1 else 'them'} in the "
                     "year, so the tax has not left.")
    if unexamined:
        notes.append(f"{unexamined} {'bill was' if unexamined == 1 else 'bills were'} recorded after the month was compared. Compare the month again to include "
                     f"{'it' if unexamined == 1 else 'them'}.")
    notes += also_said
    return {"financial_year": financial_year, "rule": RULE, "suppliers": suppliers, "notes": notes, "not_compared": not_compared,
            "totals": {"suppliers": len(suppliers), "bills": sum(len(s["bills"]) for s in suppliers), "credit_missing_paise": sum(s["credit_missing_paise"] for s in suppliers),
                       "paid_paise": sum(s["paid_paise"] for s in suppliers), "unpaid_credit_paise": unpaid["credit_paise"]}}

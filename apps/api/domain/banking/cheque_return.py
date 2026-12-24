"""A cheque the bank returned unpaid (POST-B-234, migration 875; the owner, 30-11-2026: build it on the receipt and on the bank line).

WHAT HAPPENED, AND WHY AN ORDINARY REVERSAL IS NOT ENOUGH TO SAY IT. A receipt typed by mistake is reversed and never touched the bank. A
returned cheque DID: the statement shows it credited on one day and debited on another, and both lines have to be in the books for the
reconciliation to tie. So the receipt is undone by the same reversal as any other (its invoices are owed again, its tax credit goes back),
dated THE DAY THE BANK RETURNED IT, and the document says why. The two statement lines then each have an entry: the credit is the receipt's
own entry and the debit is the entry that undid it, which `domain/banking/tie.py` accepts for a returned cheque and for nothing else.

The mirror holds for a cheque the client issued: the payment is undone and its bills are owed again.

WHAT IS NOT DECIDED HERE. The bank's charge for the return is a separate line of the statement with GST inside it, and it is passed like any
other charge. Whether the client recovers it from the customer is the client's business.
Amounts are integer paise.
"""
from __future__ import annotations

from datetime import date
from typing import Optional
from domain.day_text import day_text

#: How the money was recorded as moving. A cheque, or "bank" (what a receipt made from a statement line carries, whatever the instrument).
#: UPI, NEFT, RTGS and card receipts are not instruments a bank returns days later, and cash is nobody's cheque.
RETURNABLE_MODES = ("cheque", "bank")

#: A list offered for picking looks this far back. A cheque is good for three months (`domain/banking/pdc.py`), so an older one could not
#: be the one returned; it limits the LIST and refuses nothing chosen by hand from the receipt's own screen.
WINDOW_DAYS = 92
REASON_MAX = 200
_MODE_WORDS = {"cash": "cash", "upi": "UPI", "neft": "NEFT", "rtgs": "RTGS", "online": "an online payment"}


def clean_reason(reason: Optional[str]) -> Optional[str]:
    return " ".join(str(reason or "").split()) or None


def refusal(*, what: str, payment_mode: Optional[str], is_reversed: bool, returned_already: Optional[str], recorded_on: date,
            returned_on: date, today: date, reason: Optional[str]) -> Optional[str]:
    """Why this receipt, payment or bank line cannot be recorded as a returned cheque, in words; None when it can. `what` is the noun."""
    if returned_already:
        return f"This {what} is already recorded as a returned cheque."
    if is_reversed:
        return f"This {what} has already been reversed, so there is nothing left for a returned cheque to undo."
    if payment_mode is not None and payment_mode not in RETURNABLE_MODES:
        return (f"This {what} was recorded as {_MODE_WORDS.get(payment_mode, payment_mode)}, not as a cheque. If it was entered by "
                "mistake, reverse it instead.")
    if returned_on < recorded_on:
        return (f"The bank cannot have returned this cheque on {day_text(returned_on)}, before the {what} of "
                f"{day_text(recorded_on)}.")
    if returned_on > today:
        return f"{day_text(returned_on)} has not come yet. Give the day the bank returned the cheque."
    if reason and len(reason) > REASON_MAX:
        return f"The reason is at most {REASON_MAX} characters."
    return None


def narration(what: str, number: Optional[str], reason: Optional[str]) -> str:
    """What the entry that undoes it says."""
    head = f"Cheque returned unpaid: {what} {number}" if number else f"Cheque returned unpaid: {what}"
    return f"{head} ({reason})" if reason else head

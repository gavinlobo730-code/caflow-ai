"""When a bank line may be TIED to a ledger entry that already moved the bank for it (POST-A-660).

THE GAP. Some payments are posted from their own screen, not from the bank: a payroll run's salary payment (`disburse`, which
posts Dr Net Salary Payable / Cr Bank), a fixed asset bought and paid for, a manual journal. Each is already in the books when
the bank statement arrives, and the statement line for it could then only be posted, which writes a SECOND journal for the same
money, or left unposted, which the bank reconciliation will not accept. So a CA who pays salaries through payroll could never
reconcile the bank. Tying records that the line and the entry are the same money: it writes nothing to the ledger, it marks the
line posted against the entry that is already there, and untying it puts the line back without reversing anything.

WHAT MAKES AN ENTRY THE ONE THE LINE IS. All four, each refused in its own words:
  * the entry is in the books: not deleted, not reversed, not itself a reversal, not a draft (the challan link's own test,
    `domain.payroll.remittance_match.entry_state`, so the two links cannot disagree about which entries are payments);
  * it moved THIS bank account's ledger by exactly the line's amount, in the line's direction (money in debits the bank, money
    out credits it), counted over all its lines on that ledger;
  * the bank could have shown it when it did: the entry is dated no more than WINDOW_DAYS after the line, the product tolerance the
    challan candidates already use, and no more than CLEARS_WITHIN_DAYS before it, because a cheque recorded on the day it was
    written is debited on the day it is presented;
  * no other bank line is tied or posted to it: one entry is one movement of money.

THE ONE EXCEPTION TO THE FIRST, a cheque the bank returned (POST-B-234). Its receipt's entry is reversed and the entry that reversed it is a
reversal, and yet the bank moved for BOTH: in on one day, out on another. So for a returned cheque, and nothing else, a line may be tied to
either entry; the other three limbs are asked as always. `cheque_returned` is the caller's answer, read off the document itself.
Amounts are integer paise.
"""
from __future__ import annotations

from datetime import date
from typing import Optional

from domain.payroll.remittance_match import (
    DEFAULT_WINDOW_DAYS,
    ENTRY_DELETED,
    ENTRY_DRAFT,
    ENTRY_LIVE,
    ENTRY_REVERSAL,
    ENTRY_REVERSED,
)

WINDOW_DAYS = DEFAULT_WINDOW_DAYS

#: How long after an entry the bank may show its money. A product tolerance between the day a payment is recorded and the day it clears,
#: and not a statement of how long a cheque is valid. It was WINDOW_DAYS both ways, so a cheque presented on the eighth day could be tied
#: to nothing, and the only way left to put its line in the books was to post the same money again.
CLEARS_WITHIN_DAYS = 180

#: What a bank line can be linked to that is ALREADY in the books: recording a receipt, a payment or a journal posted its own entry, which
#: moved the bank. Such a line is tied to that entry and never posted, because posting it would move the bank twice for one movement of money.
IN_THE_BOOKS_TYPES = ("receipt", "purchase_payment", "journal_entry")


def is_already_in_the_books(matched_entity_type: Optional[str], matched_entity_id: Optional[str]) -> bool:
    return bool(matched_entity_id) and matched_entity_type in IN_THE_BOOKS_TYPES


def could_be_the_day(*, line_day: date, entry_day: date) -> bool:
    return -WINDOW_DAYS <= (line_day - entry_day).days <= CLEARS_WITHIN_DAYS

NOT_IN_THE_BOOKS = {
    ENTRY_DELETED: "That journal entry was deleted, so the bank line cannot be tied to it.",
    ENTRY_REVERSED: "That journal entry was reversed, so it no longer records a payment and the bank line cannot be tied to it.",
    ENTRY_REVERSAL: "That journal entry is the one that undid another entry, so the bank line cannot be tied to it.",
    ENTRY_DRAFT: "That journal entry is still a draft, not yet in the books, so the bank line cannot be tied to it.",
}


def line_movement_paise(txn: dict) -> int:
    """What the line did to the bank: positive for money in (a credit on the statement), negative for money out."""
    return int(txn.get("credit_paise") or 0) - int(txn.get("debit_paise") or 0)


def entry_movement_paise(lines: list[dict]) -> int:
    """What an entry did to one ledger, from its lines on that ledger: debits less credits (money in is a debit to the bank)."""
    return sum(int(r.get("debit_paise") or 0) - int(r.get("credit_paise") or 0) for r in lines)


def _amount(paise: int) -> str:
    """An amount inside a sentence, written by the one function that writes one (`domain.money_sentence.rupee_text`)."""
    from domain.money_sentence import rupee_text
    return rupee_text(abs(paise))


def refusal(*, line_status: Optional[str], entry_state: str, line_paise: int, entry_paise: int,
            line_day: date, entry_day: date, tied_elsewhere: bool, cheque_returned: bool = False) -> Optional[str]:
    """Why this line may not be tied to this entry, in words; None when it may."""
    if line_status == "posted":
        return "This bank line is already in the books. Undo it first if it was posted to the wrong place."
    if line_status == "ignored":
        return "This bank line is set aside. Bring it back before tying it."
    if entry_state != ENTRY_LIVE and not (cheque_returned and entry_state in (ENTRY_REVERSED, ENTRY_REVERSAL)):
        return NOT_IN_THE_BOOKS[entry_state]
    if line_paise == 0:
        return "This bank line moves no money, so there is nothing to tie."
    if entry_paise != line_paise:
        if entry_paise == 0:
            return "That journal entry does not move this bank account at all, so it cannot be this bank line."
        return (f"That journal entry moves this bank account by {_amount(entry_paise)} "
                f"{'in' if entry_paise > 0 else 'out'}, and the bank line is {_amount(line_paise)} "
                f"{'in' if line_paise > 0 else 'out'}, so they are not the same money.")
    if not could_be_the_day(line_day=line_day, entry_day=entry_day):
        after = (entry_day - line_day).days
        if after > 0:
            return (f"That journal entry is dated {after} days after the bank line, more than the {WINDOW_DAYS} days allowed for an entry "
                    "recorded late, so it is not taken for the same money.")
        return (f"That journal entry is dated {-after} days before the bank line, more than the {CLEARS_WITHIN_DAYS} days allowed for a "
                "payment to clear, so it is not taken for the same money.")
    if tied_elsewhere:
        return "That journal entry is already the entry of another bank line. One entry is one movement of money."
    return None

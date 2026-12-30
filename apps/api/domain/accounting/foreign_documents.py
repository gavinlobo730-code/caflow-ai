"""A document billed in a foreign currency is settled, credited or debited in that currency, or not at all (ledger POST-A-579).

WHAT WAS WRONG
    An invoice or a bill billed in a foreign currency carries two amounts that must move together: the rupees (`paid_paise`,
    `credited_paise`, ...) and the foreign amount (`paid_txn`). A foreign receipt or payment moves both, and the receipt function and
    the payment function refuse a rupee one in words (POST-A-576). Six other doors moved the rupees alone and never the foreign
    amount: a bank line matched one-to-one to the document, a party's credit applied to it, and a credit or debit note issued against
    it, on the sales side and on the purchase side. The document then read settled in rupees with its foreign amount outstanding, and
    the next foreign receipt refused it in words that blamed a rupee shortfall nobody could see.

WHAT THIS DOES, AND WHAT IT DOES NOT
    One question and the sentences a person reads when the answer is yes, for the two doors whose own money is in rupees: a bank line and
    what a bank line left over as a party's credit. A door asks `billed_in(document)` before it writes anything and refuses with the
    sentence for its own kind of door, which names the way that works (record the receipt or the payment in the document's currency) and
    says nothing was written. A credit or debit note no longer needs one: it is in the currency of its document and moves both amounts
    (POST-A-585, `services/note_settlement_service.py`).

    `billed_in` reads `txn_currency`, the column that holds a document's own currency. An absent or blank value is rupees, which is
    what every document written before the multi-currency columns is.
"""
from __future__ import annotations

RUPEES = "INR"


def billed_in(document: dict) -> str:
    """The currency a sales invoice or a purchase bill was billed in: its `txn_currency`, in capitals, and rupees where there is none."""
    return (str((document or {}).get("txn_currency") or "").strip() or RUPEES).upper()


def is_foreign(document: dict) -> bool:
    return billed_in(document) != RUPEES


def _noun(is_bill: bool) -> str:
    return "Bill" if is_bill else "Invoice"


def refusal_for_a_bank_line(number: str, currency: str, *, is_bill: bool) -> str:
    """A bank line in rupees matched one-to-one to a document billed in a foreign currency."""
    act, party = ("payment", "supplier") if is_bill else ("receipt", "customer")
    return (f"{_noun(is_bill)} {number} is billed in {currency}, and a bank line is in rupees. Matching the line to it here would "
            f"settle its rupee amount and leave its {currency} amount outstanding. Open the line, choose to settle {_noun(is_bill).lower()}s, and say how much "
            f"{currency} it paid; or record the {act} in {currency}, with the rate the money moved at, from the {party}'s page. Nothing was posted.")


def refusal_for_a_party_credit(number: str, currency: str, *, is_bill: bool) -> str:
    """A party's credit, which is held in rupees, applied to a document billed in a foreign currency."""
    act = "payment" if is_bill else "receipt"
    return (f"{_noun(is_bill)} {number} is billed in {currency}, and a party's credit is held in rupees. Applying it here would "
            f"settle the rupee amount and leave the {currency} amount outstanding. Record a {act} in {currency} instead. "
            "Nothing was applied.")

"""A line of a manual journal may name the customer or supplier it moves, and the invoice or bill it settles (POST-B-180, POST-B-186, migration 983).

WHY A COLUMN HERE AND NOWHERE ELSE
    Every other entry has a document that names its party, so the party is derived from it (`domain/accounting/party_ledger`). A journal somebody typed has none:
    who a write-off is for, and which invoice it clears, is a fact only the person typing it holds. That is the reasoning that gave a line its cost centre
    (migration 418), so the line carries it.

WHAT IT MAY NAME
    A customer on the client's Trade Receivables, a supplier on its Trade Payables. Anywhere else a named party would be counted on the party's statement and
    not in the account the statement is compared with. A document is settled by the side that lowers what is owed: a credit on receivables, a debit on payables.
    An amount with a party and no document is on that party's account, and the ageing shows it as that.

    What a named document has left, and whether it is live and in rupees, is asked by the database inside the entry's own transaction, because it changes while
    the form is open. This module says its refusals in words.
"""
from __future__ import annotations

from typing import Any, Mapping, Optional

from domain.money_sentence import rupee_text

CUSTOMER, VENDOR = "customer", "vendor"
#: The names a line can carry, as `journal_lines` keeps them.
NAMES = ("customer_id", "vendor_id", "settles_invoice_id", "settles_bill_id")

_DOCUMENT = {"invoice": "Invoice", "bill": "Bill"}


def shape_problem(line: Mapping[str, Any]) -> Optional[str]:
    """Why these names do not hang together on one line, before anything is looked up."""
    customer, vendor, invoice, bill = (line.get(k) for k in NAMES)
    if customer and vendor:
        return "A line names a customer or a supplier, not both. Use a line for each."
    if invoice and not customer or bill and not vendor:
        return "Choose whom the line is for before the document it settles."
    if invoice and int(line.get("credit_paise") or 0) <= 0:
        return "An invoice is settled by a credit on Trade Receivables. A debit adds to what the customer owes, so leave the invoice empty."
    if bill and int(line.get("debit_paise") or 0) <= 0:
        return "A bill is settled by a debit on Trade Payables. A credit adds to what the supplier is owed, so leave the bill empty."
    return None


def refusal(said: str) -> Optional[str]:
    """The database's refusal of what a line names, in words, or None where it is some other error."""
    for code, words in (
        ("JOURNAL_SETTLES_TOO_MUCH|", lambda kind, no, left="0": f"{_DOCUMENT[kind]} {no} has {rupee_text(int(left))} left to settle, and this entry puts more than that "
                                                                 "against it. Lower the line, or put the rest on a line with no document."),
        ("JOURNAL_SETTLES_NOT_LIVE|", lambda kind, no, *_: f"{_DOCUMENT[kind]} {no} is a draft or was cancelled, so nothing can be settled against it."),
        ("JOURNAL_SETTLES_FOREIGN|", lambda kind, no, *_: f"{_DOCUMENT[kind]} {no} is billed in a foreign currency, and a journal in rupees does not settle it. "
                                                          "Record the money against the document itself."),
    ):
        if code in said:
            parts = said.split(code, 1)[1].splitlines()[0].strip().strip("\"'}, ").split("|")
            return words(parts[0], parts[1] or "with no number", *("".join(c for c in p if c.isdigit()) or "0" for p in parts[2:3]))
    if "JOURNAL_PARTY:" in said:
        why = said.split("JOURNAL_PARTY:", 1)[1].splitlines()[0].strip().rstrip("\"'}, ")
        return f"This entry was not saved: {why}."
    return None

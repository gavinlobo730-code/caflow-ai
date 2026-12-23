"""One transaction on a bank account held in a foreign currency (POST-A-617).

READ: AS 11 (ICAI's Compendium of Accounting Standards, cited in docs/compliance/sources/icai/README.md). Paragraph 9: a foreign currency
transaction is recorded, on initial recognition in the reporting currency, by applying to the foreign amount the exchange rate at the date of
the transaction. Paragraph 13: exchange differences arising on the settlement of monetary items, or on reporting them at rates different from
those at which they were initially recorded, are recognised as income or expense in the period in which they arise.

SO THERE ARE TWO SHAPES.
  * A charge, interest, a receipt or an expense: both sides at the day's rate. Nothing arises on the day, and nothing is booked as a
    difference.
  * Money moved between this account and a RUPEE bank or cash account: the foreign side at the day's rate and the rupee side at the rupees
    that actually moved, which is the bank's own rate. Where they differ, the difference is the exchange gain or loss, on its own leg.

WHAT IS NOT BOOKED HERE, and the answer says so: what the BALANCE gained or lost while it was held. That is paragraph 11(a)'s retranslation of
a monetary item at the closing rate, and the period-end revaluation books it off this account's own balance.

Rupees are integer paise and the foreign amount is an integer in the currency's own minor unit (cents, yen, fils). No float.
"""
from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Optional

from domain.currency.conversion import to_base_minor

IN, OUT = "in", "out"

BALANCE_NOTE = ("What the balance itself gained or lost while it was held is booked by the period-end exchange revaluation, not here "
                "(AS 11, paragraphs 11 and 13).")


@dataclass(frozen=True)
class ForeignEntry:
    direction: str
    amount_minor: int
    rate: Decimal
    base_paise: int
    #: The rupees that moved on a rupee bank or cash account; None where the other side is an ordinary ledger.
    rupees_paise: Optional[int]
    #: Gain positive, loss negative. Nil unless the other side moved rupees.
    difference_paise: int


def work_out(*, direction: str, amount_minor: int, minor_unit: int, rate: Decimal, rupees_paise: Optional[int]) -> ForeignEntry:
    if direction not in (IN, OUT):
        raise ValueError("Money goes into the account or out of it.")
    if amount_minor <= 0:
        raise ValueError("Give the amount in the account's currency, above nil.")
    base = to_base_minor(amount_minor, rate, minor_unit)
    if base <= 0:
        raise ValueError("At this rate the amount comes to less than one paisa. Check the rate.")
    if rupees_paise is None:
        return ForeignEntry(direction, amount_minor, rate, base, None, 0)
    if rupees_paise <= 0:
        raise ValueError("Give the rupees that moved on the other account, above nil.")
    # Sold: the rupees received less what the foreign money was worth. Bought: what the foreign money was worth less the rupees paid.
    difference = rupees_paise - base if direction == OUT else base - rupees_paise
    return ForeignEntry(direction, amount_minor, rate, base, rupees_paise, difference)


def lines(e: ForeignEntry, *, currency: str, bank_id: str, counter_id: str, fx_id: Optional[str], same_currency: bool = False) -> list[dict]:
    """The balanced legs. The account's own leg carries the foreign amount and the rate, which is what its foreign balance and the revaluation
    are read from; every other leg is in rupees, unless the other side is a second account in the same currency."""
    foreign = {"txn_currency": currency, "exchange_rate": e.rate}
    into = e.direction == IN

    def leg(account: str, debit: bool, paise: int, words: str, **money) -> dict:
        return {"account_id": account, "debit_paise": paise if debit else 0, "credit_paise": 0 if debit else paise, "narration": words, **money}

    def in_currency(debit: bool) -> dict:
        return {**foreign, "txn_debit": e.amount_minor if debit else 0, "txn_credit": 0 if debit else e.amount_minor}

    rupee = {"txn_currency": "INR", "exchange_rate": Decimal(1), "rate_source": "identity"}
    out = [leg(bank_id, into, e.base_paise, f"{currency} account", **in_currency(into))]
    other = e.rupees_paise if e.rupees_paise is not None else e.base_paise
    out.append(leg(counter_id, not into, other, "Other side", **(in_currency(not into) if same_currency else rupee)))
    if e.difference_paise:
        if not fx_id:
            raise ValueError("The ledger for the exchange difference was not given.")
        gain = e.difference_paise > 0
        out.append(leg(fx_id, not gain, abs(e.difference_paise), "Exchange gain" if gain else "Exchange loss", **rupee))
    if sum(l["debit_paise"] for l in out) != sum(l["credit_paise"] for l in out):
        raise ValueError("The entry does not balance.")
    return out

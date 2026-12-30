"""One bank line in rupees that settles invoices or bills in a foreign currency (POST-A-585).

A BANK LINE IS IN RUPEES (`banking_service.assert_bank_account_is_inr` refuses a statement of any other account), and what it settles is so many dollars of each document. So
two amounts are known and neither is worked out from the other: the rupees the bank moved, off the statement, and the currency each document takes, which the person says.
The rate is what the bank gave: the one over the other. Until this module the line's rupees were read as if they were dollars, so an invoice for USD 1,000 settled by a
credit of Rs 82,500 was offered 82,500 dollars and posted at the typed rate on top.

A rate somebody states as well is only a check: it has to give the line's own rupees.
"""
from __future__ import annotations

from decimal import Decimal
from typing import Any, Optional

from domain.currency.conversion import to_base_minor
from domain.money_sentence import amount_text, rupee_text


def rate_the_bank_gave(rupees_paise: int, foreign_minor: int, minor_unit: int) -> Decimal:
    """Rupees to one unit of the currency, in the fewest decimals that give the line's rupees back to the paisa."""
    if rupees_paise <= 0 or foreign_minor <= 0:
        raise ValueError("both amounts are above nil")
    exact = Decimal(rupees_paise) / Decimal(100) / (Decimal(foreign_minor) / (Decimal(10) ** minor_unit))
    for places in range(2, 13):
        rate = exact.quantize(Decimal(1).scaleb(-places))
        if rate > 0 and to_base_minor(foreign_minor, rate, minor_unit) == rupees_paise:
            return rate
    return exact


def problem(rupees_paise: int, foreign_minor: int, minor_unit: int, currency: str, stated_rate: Any = None) -> Optional[str]:
    """Why the line cannot settle that much of the currency, or None."""
    if stated_rate is None:
        return None
    worth = to_base_minor(foreign_minor, Decimal(str(stated_rate)), minor_unit)
    if worth == rupees_paise:
        return None
    return (f"{amount_text(foreign_minor, currency, minor_unit)} at {Decimal(str(stated_rate)).normalize():f} is {rupee_text(worth)}, and this bank line is {rupee_text(rupees_paise)}. Leave the rate out and "
            f"say how much of each document it settles in {currency}: the rate is what the bank gave.")

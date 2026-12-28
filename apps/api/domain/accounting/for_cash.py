"""The two parties a client's counter trade is recorded under: one customer for what was sold for cash, one supplier for what was bought for it.

EACH STANDS FOR MANY. Tally holds such a voucher with its cash ledger as the party, so nobody's name is on it (POST-A-950, POST-A-952). What the law
measures by the person is therefore not measured by one of these: the yearly TDS limits are each seller's, and so is section 40A(3)'s limit for a day.
"""
from __future__ import annotations

from domain.spreadsheet_cells import fold_name

CASH_SALES = "Cash sales"
CASH_PURCHASES = "Cash purchases"


def is_many_sellers(vendor: dict) -> bool:
    """Whether this supplier is the one for purchases made for cash, and so many sellers and not one. A PAN or a GSTIN makes it one person."""
    return fold_name(vendor.get("name") or "") == fold_name(CASH_PURCHASES) and not vendor.get("pan") and not vendor.get("gstin")

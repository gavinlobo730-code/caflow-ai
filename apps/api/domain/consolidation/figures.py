"""One enterprise's statements as Schedule III captions, and the few sums both standards ask of them.

A figure is signed for its own side, as the statements print it: an asset, a liability and equity are positive, and so are income and an
expense. `Reserves and surplus` is the closing figure, the year's profit already in it. Amounts are integers in the smallest unit of the
currency the statement is drawn up in.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Mapping

from domain.reporting.schedule_iii import ASSET_CAPTIONS, BALANCE_SHEET_CAPTIONS, PL_INCOME_CAPTIONS, PROFIT_LOSS_CAPTIONS

SHARE_CAPITAL = "Share capital"
RESERVES = "Reserves and surplus"
#: What the owners have put in or left in: the three lines of Shareholders' funds. Money for shares not yet allotted is a heading of its own on the
#: balance sheet, outside them, so it is counted here with what is owed.
EQUITY_CAPTIONS = (SHARE_CAPITAL, RESERVES, "Money received against share warrants")
OUTSIDE_LIABILITIES = tuple(c for c in BALANCE_SHEET_CAPTIONS if c not in ASSET_CAPTIONS and c not in EQUITY_CAPTIONS)


@dataclass(frozen=True)
class Figures:
    balance_sheet: Mapping[str, int] = field(default_factory=dict)
    profit_and_loss: Mapping[str, int] = field(default_factory=dict)


def unknown_captions(figures: Figures) -> list[str]:
    """Captions that are not Schedule III's: a figure under one of these would be on no line."""
    return sorted((set(figures.balance_sheet) - set(BALANCE_SHEET_CAPTIONS)) | (set(figures.profit_and_loss) - set(PROFIT_LOSS_CAPTIONS)))


def total_assets(balance_sheet: Mapping[str, int]) -> int:
    return sum(v for c, v in balance_sheet.items() if c in ASSET_CAPTIONS)


def equity(balance_sheet: Mapping[str, int]) -> int:
    return sum(balance_sheet.get(c, 0) for c in EQUITY_CAPTIONS)


def net_assets(balance_sheet: Mapping[str, int]) -> int:
    """Assets less what is owed to anyone but the owners (AS 21, paragraph 5.6: the residual interest)."""
    return total_assets(balance_sheet) - sum(balance_sheet.get(c, 0) for c in OUTSIDE_LIABILITIES)


def out_of_balance(balance_sheet: Mapping[str, int]) -> int:
    """Assets less equity and liabilities: nil in a statement that balances."""
    return net_assets(balance_sheet) - equity(balance_sheet)


def profit(profit_and_loss: Mapping[str, int]) -> int:
    """Profit after tax."""
    return sum(v if c in PL_INCOME_CAPTIONS else -v for c, v in profit_and_loss.items())

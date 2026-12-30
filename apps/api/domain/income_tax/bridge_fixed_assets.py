"""Where the accounts and the Act part over a fixed asset, beside its depreciation: what it was written down by, and what it was sold for (POST-B-222).

The Act knows no revaluation, no impairment and no profit or loss on one asset of a block. It allows depreciation on the block (section 32), takes what a sold asset fetches off
the block (section 43(6)(c)), and allows no expenditure in the nature of capital expenditure (section 37(1)). So what these ledgers put through the profit comes out of it.

READ 29-12-2026 as stored: sections 37(1), 41(1) and 43(6)(c) of the 1961 Act (docs/compliance/sources/income-tax/ita-1961-pages-0101-0200.txt) and sections 34(1), 38(1)(a) and
41(1)(c) of the 2025 Act (income-tax-act-2025.txt).
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Mapping

from domain.accounting import control_accounts
from domain.income_tax.book_to_tax_bridge import BridgeLine, Direction


@dataclass(frozen=True)
class Row:
    key: str
    ledger: control_accounts.ControlLedger
    label: str
    direction: Direction
    under_1961: str
    under_2025: str
    note: str
    #: The row a movement the other way belongs on: a write-down taken back in a later year is that year's reversal.
    other: str


ROWS: tuple[Row, ...] = (
    Row("asset_value_loss", control_accounts.ASSET_VALUE_LOSS, "Fixed assets written down in the accounts", "add", "IT Act 1961, §37(1)", "Income-tax Act 2025, §34(1)",
        "A fall in what a capital asset is carried at is not an expense of the year. Its block, and the allowance on it, do not move.", "asset_value_loss_reversed"),
    Row("asset_value_loss_reversed", control_accounts.ASSET_VALUE_LOSS_REVERSED, "Earlier write-down of fixed assets reversed", "deduct", "IT Act 1961, §41(1)",
        "Income-tax Act 2025, §38(1)(a)", "It was not allowed when it was charged, so taking it back is not income. If an earlier year did allow it, this line is not due.",
        "asset_value_loss"),
    Row("asset_disposal_loss", control_accounts.ASSET_LOSS, "Loss on fixed assets sold, per the accounts", "add", "IT Act 1961, §43(6)(c)", "Income-tax Act 2025, §41(1)(c)",
        "What a sold asset fetches comes off its block, so the accounts' own loss on it is not allowed.", "asset_disposal_profit"),
    Row("asset_disposal_profit", control_accounts.ASSET_PROFIT, "Profit on fixed assets sold, per the accounts", "deduct", "IT Act 1961, §43(6)(c)", "Income-tax Act 2025, §41(1)(c)",
        "What a sold asset fetches comes off its block. Where that leaves nothing of the block (§50), or the asset was in none, as land is, the gain is worked out under Capital gains.",
        "asset_disposal_loss"),
)

KEYS: tuple[str, ...] = tuple(r.key for r in ROWS)


def lines(moved: Mapping[str, int], by_the_2025_act: bool) -> list[BridgeLine]:
    """`moved` holds what each ledger put through the profit in the year, a charge or an income as its name says, in paise. A nil one gives no line."""
    due = dict.fromkeys(KEYS, 0)
    for row in ROWS:
        amount = int(moved.get(row.key) or 0)
        due[row.key if amount >= 0 else row.other] += abs(amount)
    return [BridgeLine(label=r.label, amount_paise=due[r.key], direction=r.direction, reference=r.under_2025 if by_the_2025_act else r.under_1961, derived=True, note=r.note)
            for r in ROWS if due[r.key]]

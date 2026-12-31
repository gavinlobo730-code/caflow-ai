"""A foreign operation's statements brought into rupees, as AS 11 (revised 2003), paragraphs 17 to 32, asks.

Which way depends on how the operation is financed and run (paragraph 17), and that is the CA's judgement on the indications of paragraph 20:
it is recorded, never worked out here.

NON-INTEGRAL (paragraph 24)
    Assets and liabilities, monetary and not, at the closing rate; income and expenses at the rate of their dates, for which paragraph 25
    lets an average for the period stand; and every difference that comes of it is kept in a foreign currency translation reserve, not in
    the profit. What the owners had at the day control began stays at that day's rate, and each later year's profit at its own year's rate, so the
    reserve is what is left: the net assets at the closing rate less all of those. It is worked out as the remainder, so the translated
    balance sheet always balances.

INTEGRAL (paragraphs 21 to 23)
    As if the reporting enterprise had made each entry itself: what is money or is to be settled in money at the closing rate, fixed assets and
    stock at the rate of the day they were bought, and the difference in the year's profit (paragraph 13), not in a reserve. Which rupee
    figure a fixed asset or a stock stands at cannot be told from a year's balance sheet, so the CA states it, and a year without it is not translated.

WHAT IS ASKED FOR AND NEVER GUESSED
    `problems` lists what is missing, in words. A result with a problem carries no figure.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal
from typing import Mapping, Optional

from domain.consolidation.figures import (
    EQUITY_CAPTIONS, RESERVES, SHARE_CAPITAL, Figures, equity, net_assets, out_of_balance, profit, unknown_captions,
)
from domain.currency.conversion import to_base_minor
from domain.money_sentence import rupee_text
from domain.money_text import minor_units_text
from domain.reporting.schedule_iii import ASSET_CAPTIONS

INTEGRAL, NON_INTEGRAL = "integral", "non_integral"
RUPEE = "INR"

#: What an integral operation carries at the rate of the day it was bought (paragraph 22 names fixed assets and stock; investments are the other
#: assets not settled in a fixed sum of money). Everything else is money or is settled in money and takes the closing rate, unless the CA states
#: a rupee figure for it.
AT_THE_DAY_BOUGHT = ("Property, Plant and Equipment", "Intangible assets", "Capital work-in-progress", "Intangible assets under development",
                     "Non-current investments", "Current investments", "Inventories")

GAIN_ON_TRANSLATION, LOSS_ON_TRANSLATION = "Other income", "Other expenses"


@dataclass(frozen=True)
class InOwnCurrency:
    """What is known of one operation for one year, in its own currency."""
    figures: Figures                                   # the closing balance sheet, and the income and expenses since control began if that was in the year
    currency: str = RUPEE
    minor_unit: int = 2
    operation: Optional[str] = None                    # INTEGRAL or NON_INTEGRAL; not asked of an operation whose books are in rupees
    capital_at_control: int = 0
    reserves_at_control: int = 0
    rate_at_control: Optional[Decimal] = None
    #: A branch: what the parent's own books show as due from it, in rupees, which is what the head office's account in the branch's books stands at.
    #: It takes the place of a rate for the opening interest.
    head_office_paise: Optional[int] = None
    closing_rate: Optional[Decimal] = None
    average_rate: Optional[Decimal] = None
    #: The whole of the reserves earned after control began and before this year, in rupees as the earlier years' statements took them.
    brought_forward_paise: Optional[int] = None
    #: What moved the reserves or the capital this year other than its profit, a dividend paid being negative, in rupees at the rate of its day.
    other_movement_paise: Optional[int] = None
    #: Integral only: the rupee figure of a caption carried at the rate of the day it was bought, and of any income or expense that follows it
    #: (depreciation, opening stock).
    stated_paise: Mapping[str, int] = field(default_factory=dict)


@dataclass(frozen=True)
class InRupees:
    figures: Figures
    equity_at_control_paise: int = 0                   # at the rate of the day control began
    earned_since_control_paise: int = 0                # reserves since then, up to and with this year, before any translation reserve
    profit_paise: int = 0                              # this year's, with an integral operation's exchange difference in it
    exchange_difference_paise: int = 0                 # the part of `profit_paise` that is an integral operation's exchange difference
    translation_reserve_paise: int = 0                 # non-integral only
    problems: tuple[str, ...] = ()


def _own_problems(op: InOwnCurrency) -> list[str]:
    f = op.figures
    out = [f"\"{c}\" is not a line of the statements." for c in unknown_captions(f)]
    gap = out_of_balance(f.balance_sheet)
    if gap:
        out.append(f"The balance sheet does not balance: assets are {'more' if gap > 0 else 'less'} than equity and liabilities by "
                   f"{_own(abs(gap), op)}.")
    if not f.balance_sheet:
        out.append("There is no balance sheet for the year.")
    return out


def _own(amount: int, op: InOwnCurrency) -> str:
    return rupee_text(amount) if op.currency == RUPEE else f"{op.currency} {minor_units_text(amount, op.minor_unit)}"


def in_rupees(op: InOwnCurrency) -> InRupees:
    problems = _own_problems(op)
    if op.currency == RUPEE:
        if problems:
            return InRupees(op.figures, problems=tuple(problems))
        base = op.capital_at_control + op.reserves_at_control
        return InRupees(op.figures, equity_at_control_paise=base, earned_since_control_paise=net_assets(op.figures.balance_sheet) - base,
                        profit_paise=profit(op.figures.profit_and_loss))

    for value, words in ((op.closing_rate, "the closing rate"), (op.average_rate, "the average rate of the year")):
        if value is None:
            problems.append(f"State {words} for {op.currency}.")
    if op.rate_at_control is None and op.head_office_paise is None:
        problems.append(f"State the rate on the day control began for {op.currency}.")
    if op.operation not in (INTEGRAL, NON_INTEGRAL):
        problems.append("Say whether this is an integral or a non-integral foreign operation (AS 11, paragraphs 17 to 20).")
    f = op.figures
    if op.operation == INTEGRAL:
        for caption in AT_THE_DAY_BOUGHT:
            if f.balance_sheet.get(caption) and caption not in op.stated_paise:
                problems.append(f"State {caption} in rupees at the rates of the days they were bought (AS 11, paragraph 22).")
    # Everything the owners' interest has moved by since control, but for this year's profit, in the operation's own currency.
    earlier_own = net_assets(f.balance_sheet) - op.capital_at_control - op.reserves_at_control - profit(f.profit_and_loss)
    if earlier_own and op.brought_forward_paise is None and op.other_movement_paise is None:
        problems.append(f"The owners' interest has moved by {_own(earlier_own, op)} since control began, other than by this year's profit. State the profits of "
                        "the earlier years in rupees as they were taken then, and any dividend or fresh capital of this year at the rate of its day.")
    if problems:
        return InRupees(f, problems=tuple(problems))

    def at(amount: int, rate: Optional[Decimal]) -> int:
        return to_base_minor(abs(amount), rate, op.minor_unit) * (1 if amount >= 0 else -1)

    stated = op.stated_paise if op.operation == INTEGRAL else {}
    sheet = {c: stated[c] if c in stated else at(v, op.closing_rate) for c, v in f.balance_sheet.items() if c not in EQUITY_CAPTIONS}
    earned = {c: stated[c] if c in stated else at(v, op.average_rate) for c, v in f.profit_and_loss.items()}
    base = op.head_office_paise if op.head_office_paise is not None else at(op.capital_at_control + op.reserves_at_control, op.rate_at_control)
    before = (op.brought_forward_paise or 0) + (op.other_movement_paise or 0)
    difference = net_assets(sheet) - base - before - profit(earned)

    reserve = 0
    if op.operation == INTEGRAL:
        if difference:
            caption = GAIN_ON_TRANSLATION if difference > 0 else LOSS_ON_TRANSLATION
            earned[caption] = earned.get(caption, 0) + abs(difference)
    else:
        reserve = difference
    capital = 0 if op.head_office_paise is not None else at(op.capital_at_control, op.rate_at_control)
    interest = net_assets(sheet)
    sheet[SHARE_CAPITAL], sheet[RESERVES] = capital, interest - capital
    return InRupees(Figures(sheet, earned), equity_at_control_paise=base, earned_since_control_paise=before + profit(earned),
                    profit_paise=profit(earned), exchange_difference_paise=difference if op.operation == INTEGRAL else 0,
                    translation_reserve_paise=reserve)


def equity_moved(op: InOwnCurrency) -> int:
    """How far the owners' interest has moved since control began, in the operation's own currency."""
    return equity(op.figures.balance_sheet) - op.capital_at_control - op.reserves_at_control


assert set(AT_THE_DAY_BOUGHT) <= ASSET_CAPTIONS

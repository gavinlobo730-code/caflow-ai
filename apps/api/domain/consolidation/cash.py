"""The group's cash flow statement: AS 3, where the parent presents one of its own (AS 21, paragraph 6) (POST-A-982).

HOW IT IS MADE
    Each company's own cash flows are added, line by line, as its balance sheet and its profit and loss are, and what one company of the group paid another is
    taken out of both. A jointly controlled company's are in at the client's share, as its cash is on the group's balance sheet (AS 27, paragraph 30), or the
    statement could not be reconciled with that balance sheet, which AS 3, paragraph 42 asks. AS 27 has no words of its own for cash flows. An associate's are not in
    it: only what passed between it and the group is, and that is already in the books of the company that paid or got it (AS 3, paragraph 36).

    The working of the operating section starts from the group's own profit before its share of associates (paragraph 20). What an adjustment between the companies did to
    that profit moved no cash, so it is undone in the line its other side is on.

WHAT IS PUT APART
    * Paragraphs 37 and 39: what a company bought in the year cost, less the cash it had, and what one sold in the year brought, less the cash it had, are lines of
      their own and not set off against each other. The price was on the investment's line in the client's own statement and is taken from there.
    * Paragraphs 25 to 27: a company whose books are in another currency is brought in at the year's average rate, its opening and closing cash at the rates of those days,
      and the difference is the effect of exchange rates, which is not a cash flow.
    * Paragraph 34: income tax paid, inside operating.

A figure is signed as cash: what came in is above nil. Everything is in rupees and whole paise.
"""
from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Callable, Iterable, Mapping, Optional

from domain.consolidation.figures import profit
from domain.consolidation.group import JOINT_VENTURE, Adjustment, Consolidated, Member, adjusted_profit
from domain.consolidation.holding import WHOLE, part
from domain.currency.conversion import to_base_minor

OPERATING = "Operating activities"
FIXED_ASSETS, INVESTMENTS, LOANS, INCOME_RECEIVED = (
    "Fixed assets and intangible assets", "Investments", "Loans and other long-term assets", "Interest and dividends received")
SHARES, BORROWINGS, INTEREST_PAID, TO_OWNERS = (
    "Share capital and money received for shares", "Borrowings and other long-term liabilities", "Interest paid", "Dividends and other sums paid to owners")
#: The lines a company's cash is stated by, and an amount between two companies is taken out of. Each is net of what went the other way.
INVESTING_LINES = (FIXED_ASSETS, INVESTMENTS, LOANS, INCOME_RECEIVED)
FINANCING_LINES = (SHARES, BORROWINGS, INTEREST_PAID, TO_OWNERS)
CASH_LINES = (OPERATING, *INVESTING_LINES, *FINANCING_LINES)
BOUGHT, SOLD = "Companies bought in the year, less the cash they had", "Companies sold in the year, less the cash they had"

DEPRECIATION = "Depreciation and amortisation expense"
CASH_CAPTION = "Cash and cash equivalents"
#: The other side of an adjustment that is an operating current item: what it did to the profit is undone in the change in working capital.
_WORKING_CAPITAL = frozenset(("Inventories", "Trade receivables", "Trade payables", "Other current assets", "Other current liabilities", "Short-term provisions",
                              "Short-term loans and advances"))
_FIXED = frozenset(("Property, Plant and Equipment", "Intangible assets", "Capital work-in-progress", "Intangible assets under development"))
_INVESTED = frozenset(("Non-current investments", "Current investments"))
_SHARES = frozenset(("Share capital", "Money received against share warrants", "Share application money pending allotment"))


@dataclass(frozen=True)
class CashFlow:
    """One company's cash for the part of the year it was in the group."""
    operating: int = 0
    investing: Mapping[str, int] = field(default_factory=dict)
    financing: Mapping[str, int] = field(default_factory=dict)
    opening: int = 0
    closing: int = 0
    exchange: int = 0
    #: Inside `operating`: the change in stock, debtors and creditors, and the income tax paid (below nil).
    working_capital: int = 0
    income_tax: int = 0

    @property
    def out_by(self) -> int:
        """Closing cash less all that is said to have led to it: nil where the figures add up."""
        return self.closing - self.opening - self.operating - sum(self.investing.values()) - sum(self.financing.values()) - self.exchange


@dataclass(frozen=True)
class MemberCash:
    member: Member
    flow: CashFlow
    #: It came into the group in the year, and what was paid for it in cash; it left in the year, and what was got for it in cash.
    came_in: bool = False
    paid_paise: int = 0
    got_paise: int = 0


@dataclass(frozen=True)
class GroupCash:
    """{line: {column: amount}} for each section, the columns being the consolidated statements' own."""
    operating: Mapping[str, Mapping[str, int]]
    investing: Mapping[str, Mapping[str, int]]
    financing: Mapping[str, Mapping[str, int]]
    exchange: Mapping[str, int]
    opening: Mapping[str, int]
    closing: Mapping[str, int]
    income_tax: Mapping[str, int]
    #: What the group's balance sheet has as cash and cash equivalents.
    on_the_balance_sheet: int
    out_by: int


PROFIT_LINE = "Profit for the year, before the share of associates"
OTHER_LINE = "Other items that are not cash, or are under investing or financing"
WORKING_LINE = "Changes in working capital"


def line_of_an_account(*, activity: str, caption: str, is_funds: bool, is_equity: bool) -> str:
    """The group's line for a ledger the client's own statement shows under investing or financing. `is_funds` is a ledger of interest or dividends."""
    if activity == "investing":
        return INCOME_RECEIVED if is_funds else FIXED_ASSETS if caption in _FIXED else INVESTMENTS if caption in _INVESTED else LOANS
    if is_funds:
        return INTEREST_PAID
    if caption in _SHARES:
        return SHARES
    return TO_OWNERS if is_equity else BORROWINGS


def of_the_books(report: Mapping, line_of: Callable[[str, Mapping], str]) -> CashFlow:
    """The client's own cash flow statement (`domain.reporting.cash_flow`) by the group's lines."""
    sections: dict[str, dict[str, int]] = {"investing": defaultdict(int), "financing": defaultdict(int)}
    for name, lines in sections.items():
        for row in report[name]["lines"]:
            lines[line_of(name, row)] += int(row["amount_paise"])
    return CashFlow(operating=int(report["operating"]["total_paise"]), investing=dict(sections["investing"]), financing=dict(sections["financing"]),
                    opening=int(report["opening_cash_paise"]), closing=int(report["closing_cash_paise"]), exchange=int(report["exchange_effect_paise"]),
                    working_capital=int(report["operating_reconciliation"]["working_capital_change_paise"]), income_tax=int(report["income_tax_paid_paise"]))


def in_rupees(own: CashFlow, *, minor_unit: int, average: Decimal, opening: Decimal, closing: Decimal) -> CashFlow:
    """A company's cash in another currency, brought into rupees (AS 3, paragraphs 25 to 27). The effect of exchange rates is what is left."""
    def at(amount: int, rate: Decimal) -> int:
        return to_base_minor(abs(amount), rate, minor_unit) * (1 if amount >= 0 else -1)
    flow = CashFlow(operating=at(own.operating, average), investing={k: at(v, average) for k, v in own.investing.items()},
                    financing={k: at(v, average) for k, v in own.financing.items()}, opening=at(own.opening, opening), closing=at(own.closing, closing),
                    working_capital=at(own.working_capital, average), income_tax=at(own.income_tax, average))
    return CashFlow(**{**vars(flow), "exchange": flow.out_by})


def _share(flow: CashFlow, bps: int) -> CashFlow:
    """A venturer's share, each line to the nearest paisa. What rounding leaves is in the operating cash, so the share still adds up."""
    if bps == WHOLE:
        return flow
    lines = CashFlow(operating=part(flow.operating, bps), investing={k: part(v, bps) for k, v in flow.investing.items()},
                     financing={k: part(v, bps) for k, v in flow.financing.items()}, opening=part(flow.opening, bps), closing=part(flow.closing, bps),
                     exchange=part(flow.exchange, bps), working_capital=part(flow.working_capital, bps), income_tax=part(flow.income_tax, bps))
    return CashFlow(**{**vars(lines), "operating": lines.operating + lines.out_by - part(flow.out_by, bps)})


def _undone(adjustments: Iterable[Adjustment]) -> int:
    """What the adjustments did to the profit against stock, debtors and creditors, turned round."""
    return sum(-adjusted_profit(a) for a in adjustments if {a.debit, a.credit} & _WORKING_CAPITAL)


def group_cash(parent: CashFlow, members: Iterable[MemberCash], result: Consolidated, *, adjustments: Iterable[Adjustment],
               between: Iterable[Adjustment]) -> GroupCash:
    """`adjustments` are those of the statements; `between` is the cash that went from one company of the group to another: debited to the line it came in on and
    credited to the one it went out on."""
    lines: dict[str, dict[str, int]] = {k: defaultdict(int) for k in (*CASH_LINES, BOUGHT, SOLD)}
    edges: dict[str, dict[str, int]] = {k: defaultdict(int) for k in ("exchange", "opening", "closing", "income_tax", "working")}

    def add(column: str, f: CashFlow) -> None:
        lines[OPERATING][column] += f.operating
        for k, v in (*f.investing.items(), *f.financing.items()):
            lines[k][column] += v
        for name, v in (("exchange", f.exchange), ("opening", f.opening), ("closing", f.closing), ("income_tax", f.income_tax), ("working", f.working_capital)):
            edges[name][column] += v

    add("parent", parent)
    for m in members:
        key = m.member.key
        flow = _share(m.flow, m.member.holding_bps if m.member.kind == JOINT_VENTURE else WHOLE)
        add(key, flow)
        if m.came_in:                                      # what it had is not the group's opening cash: it came with the price
            edges["opening"]["adjustments"] -= flow.opening
            lines[BOUGHT]["adjustments"] += flow.opening - m.paid_paise
            lines[INVESTMENTS]["adjustments"] += m.paid_paise
        if m.member.ended:                                 # and what it had on the day it left went with the sale
            edges["closing"]["adjustments"] -= flow.closing
            lines[SOLD]["adjustments"] += m.got_paise - flow.closing
            lines[INVESTMENTS]["adjustments"] -= m.got_paise
    for a in between:
        lines[a.debit]["adjustments"] -= a.amount_paise
        lines[a.credit]["adjustments"] += a.amount_paise

    edges["working"]["adjustments"] += _undone(adjustments)
    operating: dict[str, dict[str, int]] = {k: defaultdict(int) for k in (PROFIT_LINE, DEPRECIATION, OTHER_LINE, WORKING_LINE)}
    for column in {*lines[OPERATING], *edges["working"], *(c for v in result.profit_and_loss.values() for c in v)}:
        earned = profit({c: v.get(column, 0) for c, v in result.profit_and_loss.items()})
        depreciation = result.profit_and_loss.get(DEPRECIATION, {}).get(column, 0)
        operating[PROFIT_LINE][column] = earned
        operating[DEPRECIATION][column] = depreciation
        operating[WORKING_LINE][column] = edges["working"].get(column, 0)
        operating[OTHER_LINE][column] = lines[OPERATING].get(column, 0) - earned - depreciation - edges["working"].get(column, 0)
    investing = {k: dict(lines[k]) for k in (*INVESTING_LINES, BOUGHT, SOLD)}
    financing = {k: dict(lines[k]) for k in FINANCING_LINES}
    moved = sum(sum(v.values()) for section in (operating, investing, financing) for v in section.values()) + sum(edges["exchange"].values())
    return GroupCash(operating={k: dict(v) for k, v in operating.items()}, investing=investing, financing=financing, exchange=dict(edges["exchange"]),
                     opening=dict(edges["opening"]), closing=dict(edges["closing"]), income_tax=dict(edges["income_tax"]),
                     on_the_balance_sheet=result.total(CASH_CAPTION), out_by=sum(edges["closing"].values()) - sum(edges["opening"].values()) - moved)


def bad_movement(a: Adjustment) -> Optional[str]:
    """Why an amount between two companies cannot be taken out of the cash flows, in words, or None."""
    for caption in (a.debit, a.credit):
        if caption not in CASH_LINES:
            return f"\"{caption}\" is not a line of the cash flow statement."
    if a.debit == a.credit:
        return "Cash that came in on the line it went out on is already nil between them."
    return "An adjustment needs an amount above nil." if a.amount_paise <= 0 else None

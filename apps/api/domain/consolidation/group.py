"""A parent and its subsidiaries as one enterprise: AS 21 (revised 2016), paragraphs 13 to 27.

THE STEPS OF PARAGRAPH 13, IN ITS ORDER
    The statements are added line by line. (a) What the investment stands at in the parent's books goes out against the parent's share of the
    subsidiary's equity on the day control began; (b) where it is more, the excess is goodwill, an asset; (c) where it is less, the difference is a
    capital reserve. (d) The outside owners' share of the year's profit is taken from the group's, and (e) their share of the net assets is shown
    apart from what is owed and from the parent's owners: their part of the equity on that day and of what has moved since.

    Goodwill is not set off against a capital reserve of another subsidiary: both are shown. It is not written down here (AS 21 gives no period for it): a
    write-down is an adjustment the CA states.

THE REST
    * A loss that would take the outside owners' share below nil is the majority's (paragraph 26), and later profits are the majority's until it has
      been made good, unless those owners are bound to bear it.
    * What is between members of the group is taken out in full (paragraphs 16 and 17) by the adjustments, each a debit and a credit of one amount.
      Whether the outside owners bear part of a profit taken out of what their own company sold is not said by AS 21, so the CA says it.
    * A subsidiary control of which ended in the year is in the profit to that day and not in the balance sheet (paragraph 22). The parent's own
      books show the sale at what it got less what the investment cost; the group has already counted its share of what the subsidiary earned since control,
      so that much comes off, which leaves the difference paragraph 22 asks for. A translation reserve kept for it goes with it (AS 11, paragraph 31).
    * Goodwill or a capital reserve on a non-integral foreign operation is at the closing rate (AS 11, paragraph 27), the difference going to the
      translation reserve, and the outside owners carry their share of that reserve (paragraph 26).

    A branch of the parent abroad has no outside owners and no goodwill: what the parent's books show as due from it is what the branch's books show as the
    head office's, and that is what goes out.

The balance sheet it gives balances by its construction, and `Consolidated.out_of_balance_paise` is worked out from the totals all the same.
"""
from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from decimal import ROUND_HALF_UP, Decimal
from typing import Mapping, Optional

from domain.consolidation.figures import (
    EQUITY_CAPTIONS, OUTSIDE_LIABILITIES, RESERVES, SHARE_CAPITAL, Figures, equity, net_assets, profit, total_assets,
)
from domain.consolidation.translation import INTEGRAL, NON_INTEGRAL, InRupees
from domain.reporting.schedule_iii import ASSET_CAPTIONS, CAPTIONS, PL_INCOME_CAPTIONS, PROFIT_LOSS_CAPTIONS

SUBSIDIARY, BRANCH = "subsidiary", "branch"
WHOLE = 10_000                                         # a holding of the whole, in hundredths of a per cent.

GOODWILL = "Goodwill on consolidation"
CAPITAL_RESERVE = "Capital reserve on consolidation"
TRANSLATION_RESERVE = "Foreign currency translation reserve"
MINORITY = "Minority interest"
#: The parts Reserves and surplus of the group is made of, in the order they are shown.
THE_PARENTS_OWN = "The parent's own"
SHARE_SINCE_CONTROL = "The group's share of what its members earned since control"
ADJUSTED = "Adjustments"
RESERVE_PARTS = (THE_PARENTS_OWN, SHARE_SINCE_CONTROL, CAPITAL_RESERVE, TRANSLATION_RESERVE, ADJUSTED)
#: Schedule III, Part II, General Instructions, 4 (c): a net gain or loss on the sale of investments is other income.
ON_DISPOSAL = "Other income"


@dataclass(frozen=True)
class Member:
    key: str
    name: str
    kind: str                                          # SUBSIDIARY or BRANCH
    holding_bps: int                                   # the parent's portion, held directly or through its subsidiaries
    rupees: InRupees
    #: What the investment stands at in the parent's books (paragraph 13: the carrying amount where it is not the cost), and the line it is on.
    investment_paise: int = 0
    investment_caption: str = "Non-current investments"
    operation: Optional[str] = None                    # INTEGRAL, NON_INTEGRAL, or None where its books are in rupees
    rate_at_control: Optional[Decimal] = None
    closing_rate: Optional[Decimal] = None
    #: Paragraph 26: whether the outside owners are bound, and able, to make good a loss beyond their share.
    minority_bears_losses: bool = False
    #: The loss of the outside owners the majority had taken by the end of the year before.
    absorbed_before_paise: int = 0
    #: Paragraph 27: what of the net assets belongs to preference shareholders outside the group (their capital with any dividend in arrear), what of the
    #: equity on the day control began did, and their dividend for the year, declared or not.
    preference_paise: int = 0
    preference_at_control_paise: int = 0
    preference_dividend_paise: int = 0
    #: Control ended in the year: the profit to that day is in, the balance sheet (as on that day) is not.
    ended: bool = False

    @property
    def ordinary_at_control(self) -> int:
        return self.rupees.equity_at_control_paise - self.preference_at_control_paise


@dataclass(frozen=True)
class Adjustment:
    """One amount taken from one line to another. A debit raises an asset or an expense and lowers a liability, equity or income; a credit the reverse."""
    debit: str
    credit: str
    amount_paise: int
    words: str = ""
    #: The member whose outside owners bear their part of what this does to the profit, where the CA says so.
    shared_by: Optional[str] = None


@dataclass(frozen=True)
class MemberResult:
    key: str
    name: str
    goodwill_paise: int = 0
    capital_reserve_paise: int = 0
    minority_paise: int = 0
    minority_profit_paise: int = 0
    absorbed_paise: int = 0
    translation_reserve_paise: int = 0                 # the parent's part, goodwill's difference with it
    earned_since_control_paise: int = 0                # the parent's part
    net_assets_paise: int = 0                          # the whole, in rupees
    profit_paise: int = 0
    ended: bool = False


@dataclass(frozen=True)
class Consolidated:
    #: {line: {column: amount}}; a column is "parent", a member's key or "adjustments". The total of a line is the sum of its columns.
    balance_sheet: Mapping[str, Mapping[str, int]]
    profit_and_loss: Mapping[str, Mapping[str, int]]
    members: tuple[MemberResult, ...]
    #: Reserves and surplus as the group's own parts, which add up to its line.
    reserves: Mapping[str, int]
    minority_paise: int
    profit_paise: int
    minority_profit_paise: int
    out_of_balance_paise: int

    @property
    def owners_profit_paise(self) -> int:
        return self.profit_paise - self.minority_profit_paise

    def total(self, line: str) -> int:
        return sum((self.balance_sheet.get(line) or self.profit_and_loss.get(line) or {}).values())


def part(amount: int, bps: int) -> int:
    """A holding's part of an amount, to the nearest paisa."""
    return int((Decimal(amount) * bps / WHOLE).quantize(Decimal(1), rounding=ROUND_HALF_UP))


def _on_the_statement(caption: str) -> dict[str, int]:
    """How one rupee debited to a caption moves its figure: {"sheet": +1 or -1} or {"profit": ...}."""
    if caption in PROFIT_LOSS_CAPTIONS:
        return {"profit": -1 if caption in PL_INCOME_CAPTIONS else 1}
    return {"sheet": 1 if caption in ASSET_CAPTIONS or caption == GOODWILL else -1}


def bad_adjustment(a: Adjustment) -> Optional[str]:
    """Why an adjustment cannot be made, in words, or None."""
    allowed = CAPTIONS | {GOODWILL}
    for side, caption in (("debit", a.debit), ("credit", a.credit)):
        if caption not in allowed:
            return f"The {side} side names \"{caption}\", which is not a line of the statements."
    if a.debit == a.credit:
        return "An adjustment moves an amount from one line to another, and both sides name the same line."
    if a.amount_paise <= 0:
        return "An adjustment needs an amount above nil."
    return None


def _goodwill(m: Member) -> tuple[int, int]:
    """(as on the day control began, as at the year end) of the excess of the investment over the parent's part of the equity then; below nil, a
    capital reserve."""
    if m.kind == BRANCH:
        return 0, 0
    then = m.investment_paise - part(m.ordinary_at_control, m.holding_bps)
    if m.operation != NON_INTEGRAL or not then or m.rate_at_control is None or m.closing_rate is None:
        return then, then
    now = (Decimal(then) * m.closing_rate / m.rate_at_control).quantize(Decimal(1), rounding=ROUND_HALF_UP)
    return then, int(now)


@dataclass
class _Books:
    """The group's statements while they are added up: {line: {column: amount}}, and Reserves and surplus by its parts."""
    sheet: dict = field(default_factory=lambda: defaultdict(lambda: defaultdict(int)))
    earned: dict = field(default_factory=lambda: defaultdict(lambda: defaultdict(int)))
    reserves: dict = field(default_factory=lambda: dict.fromkeys(RESERVE_PARTS, 0))
    minority: int = 0
    minority_profit: int = 0


def _add_member(books: _Books, m: Member) -> MemberResult:
    r, outside = m.rupees, WHOLE - m.holding_bps
    for caption, v in r.figures.profit_and_loss.items():
        books.earned[caption][m.key] += v
    whole = net_assets(r.figures.balance_sheet)
    theirs = m.preference_paise + part(whole - m.preference_paise, outside)     # (e): of the equity then and of every movement since
    absorbed = -theirs if theirs < 0 and not m.minority_bears_losses else 0      # paragraph 26
    their_profit = m.preference_dividend_paise + part(r.profit_paise - m.preference_dividend_paise, outside) + absorbed - m.absorbed_before_paise
    books.minority_profit += their_profit
    ours_of_reserve = r.translation_reserve_paise - part(r.translation_reserve_paise, outside)
    if m.kind == BRANCH:
        ours = whole - ours_of_reserve - m.investment_paise
    else:
        ours = whole - theirs - absorbed - ours_of_reserve - part(m.ordinary_at_control, m.holding_bps)
    if m.ended:
        # The parent's own books show what it got less what the investment cost. The group had already counted its share of what the company earned
        # after control, this year's part included, so that much comes off; the parent's reserves at the year end need nothing.
        books.earned[ON_DISPOSAL]["adjustments"] -= ours
        return MemberResult(m.key, m.name, minority_profit_paise=their_profit, absorbed_paise=absorbed, earned_since_control_paise=ours,
                            net_assets_paise=whole, profit_paise=r.profit_paise, ended=True)

    for caption, v in r.figures.balance_sheet.items():
        books.sheet[caption][m.key] += v
        if caption in EQUITY_CAPTIONS:                       # its own equity is in its own column and comes out in the next, against the investment and the minority
            books.sheet[caption]["adjustments"] -= v
    books.sheet[m.investment_caption]["adjustments"] -= m.investment_paise
    then, now = _goodwill(m)
    if now > 0:
        books.sheet[GOODWILL]["adjustments"] += now
    reserve = ours_of_reserve + now - then
    books.reserves[CAPITAL_RESERVE] += max(-now, 0)
    books.reserves[TRANSLATION_RESERVE] += reserve
    books.reserves[SHARE_SINCE_CONTROL] += ours
    books.minority += theirs + absorbed
    return MemberResult(m.key, m.name, goodwill_paise=max(now, 0), capital_reserve_paise=max(-now, 0), minority_paise=theirs + absorbed,
                        minority_profit_paise=their_profit, absorbed_paise=absorbed, translation_reserve_paise=reserve,
                        earned_since_control_paise=ours, net_assets_paise=whole, profit_paise=r.profit_paise)


def _adjust(books: _Books, a: Adjustment, outside_of: Mapping[str, int]) -> None:
    effect = 0                                                                   # on the profit
    for caption, sign in ((a.debit, 1), (a.credit, -1)):
        on = _on_the_statement(caption)
        if "profit" in on:
            moved = on["profit"] * sign * a.amount_paise
            books.earned[caption]["adjustments"] += moved
            effect += moved if caption in PL_INCOME_CAPTIONS else -moved
        elif caption == RESERVES:
            books.reserves[ADJUSTED] += on["sheet"] * sign * a.amount_paise
        else:
            books.sheet[caption]["adjustments"] += on["sheet"] * sign * a.amount_paise
    theirs = part(effect, outside_of.get(a.shared_by or "", 0))
    books.reserves[ADJUSTED] += effect - theirs
    books.minority += theirs
    books.minority_profit += theirs


def consolidate(parent: Figures, members: list[Member], adjustments: list[Adjustment]) -> Consolidated:
    for m in members:
        if m.rupees.problems:
            raise ValueError(f"{m.name}'s statements are not ready to be added: {m.rupees.problems[0]}")
        if not 0 < m.holding_bps <= WHOLE:
            raise ValueError(f"{m.name}'s holding is not a part of the whole.")
    for a in adjustments:
        reason = bad_adjustment(a)
        if reason:
            raise ValueError(reason)

    books = _Books()
    for caption, v in parent.balance_sheet.items():
        if caption != RESERVES:
            books.sheet[caption]["parent"] += v
    for caption, v in parent.profit_and_loss.items():
        books.earned[caption]["parent"] += v
    books.reserves[THE_PARENTS_OWN] = parent.balance_sheet.get(RESERVES, 0)
    results = tuple(_add_member(books, m) for m in members)
    outside_of = {m.key: WHOLE - m.holding_bps for m in members}
    for a in adjustments:
        _adjust(books, a, outside_of)

    own = books.reserves[THE_PARENTS_OWN]
    books.sheet[RESERVES]["parent"] = own
    books.sheet[RESERVES]["adjustments"] += sum(books.reserves.values()) - own
    if books.minority or any(not m.ended and (m.holding_bps < WHOLE or m.preference_paise) for m in members):
        books.sheet[MINORITY]["adjustments"] = books.minority
    totals = {c: sum(v.values()) for c, v in books.sheet.items()}
    owed = sum(totals.get(c, 0) for c in OUTSIDE_LIABILITIES)
    return Consolidated(
        balance_sheet={c: dict(v) for c, v in books.sheet.items()}, profit_and_loss={c: dict(v) for c, v in books.earned.items()}, members=results,
        reserves=dict(books.reserves), minority_paise=books.minority, minority_profit_paise=books.minority_profit,
        profit_paise=profit({c: sum(v.values()) for c, v in books.earned.items()}),
        out_of_balance_paise=total_assets(totals) + totals.get(GOODWILL, 0) - equity(totals) - totals.get(MINORITY, 0) - owed)


__all__ = ["Adjustment", "BRANCH", "CAPITAL_RESERVE", "Consolidated", "GOODWILL", "INTEGRAL", "MINORITY", "Member", "MemberResult", "NON_INTEGRAL",
           "SHARE_CAPITAL", "SUBSIDIARY", "TRANSLATION_RESERVE", "bad_adjustment", "consolidate", "part"]

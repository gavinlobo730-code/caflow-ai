"""The group accounts and a foreign branch, held to the worked examples of the Institute of Chartered Accountants of India (POST-B-191; AS 23 and AS 27, POST-A-982).

AS 21, AS 23, AS 27 and AS 11 as notified carry no worked example, so the engine and its own tests could hold one misreading together. The Institute, which writes the standards,
works them through in its study material on Advanced Accounting, at the web pages `docs/compliance/sources/icai/README.md` lists. Its text is not stored: only the
figures of a case are here, in rupees as it prints them.

What each case leaves out is said on it. Two of them restate the subsidiary's own statements first (assets revalued at the day of purchase); that restating is the
CA's, by the figures the CA gives for the subsidiary, and is done by hand here before the engine is asked.
"""
from __future__ import annotations

from decimal import Decimal

import pytest

from domain.consolidation import group as g
from domain.consolidation.figures import Figures
from domain.consolidation.holding import Change, held
from domain.consolidation.translation import INTEGRAL, InOwnCurrency, in_rupees

PPE, CASH, STOCK, INVESTMENTS = "Property, Plant and Equipment", "Cash and cash equivalents", "Inventories", "Non-current investments"
CAPITAL, RESERVES, OWED, DEBTORS = "Share capital", "Reserves and surplus", "Trade payables", "Trade receivables"
SALES, OTHER, STAFF, MATERIALS = "Revenue from operations", "Other expenses", "Employee benefits expense", "Cost of materials consumed"
STOCK_MOVED = "Changes in inventories of finished goods, work-in-progress and Stock-in-Trade"
LOANS = "Long-term borrowings"
BOUGHT, INTEREST, WEAR = "Purchases of Stock-in-Trade", "Finance costs", "Depreciation and amortisation expense"


def _company(capital: int, reserves: int, capital_then: int, reserves_then: int, *, percent: int, cost: int, profit: int = 0, **more) -> g.Member:
    """A subsidiary of which only the owners' interest is given: whatever it holds is one line of assets."""
    figures = Figures({CASH: capital + reserves, CAPITAL: capital, RESERVES: reserves}, {SALES: profit} if profit >= 0 else {OTHER: -profit})
    return g.Member("s", "S Ltd.", g.SUBSIDIARY, percent * 100, in_rupees(InOwnCurrency(figures, capital_at_control=capital_then, reserves_at_control=reserves_then)),
                    investment_paise=cost, **more)


def _with(member: g.Member, own: int = 2_00_000) -> g.Consolidated:
    parent = Figures({INVESTMENTS: member.investment_paise, CASH: own, CAPITAL: member.investment_paise, RESERVES: own})
    out = g.consolidate(parent, [member], [])
    assert out.out_of_balance_paise == 0
    return out


@pytest.mark.parametrize("percent, cost, capital, then, now, goodwill, capital_reserve, minority, added", [
    (90, 1_40_000, 1_00_000, 50_000, 70_000, 5_000, 0, 17_000, 18_000),
    (85, 1_04_000, 1_00_000, 30_000, 20_000, 0, 6_500, 18_000, -8_500),
    (80, 56_000, 50_000, 20_000, 20_000, 0, 0, 14_000, 0),
    (100, 1_00_000, 50_000, 40_000, 55_000, 10_000, 0, 0, 15_000)])
def test_goodwill_the_minority_and_the_parents_part_of_what_was_earned_since(percent, cost, capital, then, now, goodwill, capital_reserve, minority, added):
    """AS 21 chapter, Illustration 1, cases 1 to 4."""
    out = _with(_company(capital, now, capital, then, percent=percent, cost=cost))
    [s] = out.members
    assert (s.goodwill_paise, s.capital_reserve_paise, s.minority_paise, s.earned_since_control_paise) == (goodwill, capital_reserve, minority, added)
    assert out.total(RESERVES) == 2_00_000 + added + capital_reserve


def test_a_dividend_out_of_what_was_earned_since():
    """Illustration 2: 80 per cent. for Rs 1,40,000; a profit of Rs 20,000 and a dividend of Rs 15,000."""
    [s] = _with(_company(1_00_000, 65_000, 1_00_000, 60_000, percent=80, cost=1_40_000, profit=20_000)).members
    assert (s.goodwill_paise, s.minority_paise) == (12_000, 33_000)


def test_a_loss_beyond_the_minoritys_interest_is_the_majoritys_until_it_is_earned_back():
    """Illustration 4 (AS 21, paragraph 26): seven years, the interest used up in the third and what the majority took made good in the seventh."""
    reserves, absorbed, said = 80_000, 0, []
    for year in (-2_50_000, -4_00_000, -5_00_000, -1_20_000, 50_000, 1_00_000, 1_50_000):
        reserves += year
        out = _with(_company(10_00_000, reserves, 10_00_000, 80_000, percent=70, cost=10_00_000, profit=year, absorbed_before_paise=absorbed), own=20_00_000)
        [s] = out.members
        absorbed = s.absorbed_paise
        said.append((s.minority_paise, absorbed, out.owners_profit_paise, s.goodwill_paise))
    assert said == [(2_49_000, 0, -1_75_000, 2_44_000), (1_29_000, 0, -2_80_000, 2_44_000), (0, 21_000, -3_71_000, 2_44_000), (0, 57_000, -1_20_000, 2_44_000),
                    (0, 42_000, 50_000, 2_44_000), (0, 12_000, 1_00_000, 2_44_000), (33_000, 0, 1_17_000, 2_44_000)]


def test_preference_shares_held_outside_are_the_minoritys_before_the_equity_is_shared():
    """Illustration 8 (AS 21, paragraph 27), in thousands: three quarters of the equity at a quarter over its face, a dividend for the year before taken off the
    cost; preference shares of 1,000 all held outside."""
    member = _company(6_000_000, 2_590_000, 6_000_000, 1_800_000, percent=75, cost=4_687_500 - 375_000, preference_paise=1_000_000, preference_at_control_paise=1_000_000)
    [s] = _with(member).members
    assert (s.minority_paise, s.capital_reserve_paise, s.earned_since_control_paise) == (2_897_500, 787_500, 592_500)


def test_the_whole_balance_sheet_of_a_group():
    """Illustration 13. S Ltd.'s machinery and furniture were revalued on the day of purchase, by Rs 45,000 in all, and a year's depreciation on that is Rs 4,250
    more: its statement is restated by those before it is added."""
    parent = Figures({PPE: 4_50_000, INVESTMENTS: 6_00_000, CAPITAL: 6_00_000, RESERVES: 3_00_000, OWED: 1_50_000})
    sheet = {PPE: 1_35_000 + 12_750, INVESTMENTS: 1_50_000, CAPITAL: 1_00_000, RESERVES: 1_00_000 + 45_000 - 4_250, OWED: 57_000}
    s = g.Member("s", "S Ltd.", g.SUBSIDIARY, 8_000, in_rupees(InOwnCurrency(Figures(sheet), capital_at_control=1_00_000, reserves_at_control=40_000 + 45_000)),
                 investment_paise=1_60_000)
    out = g.consolidate(parent, [s], [])
    assert out.out_of_balance_paise == 0
    assert {line: out.total(line) for line in (CAPITAL, RESERVES, OWED, PPE, g.GOODWILL, INVESTMENTS)} == {
        CAPITAL: 6_00_000, RESERVES: 3_44_600, OWED: 2_07_000, PPE: 5_97_750, g.GOODWILL: 12_000, INVESTMENTS: 5_90_000}
    assert out.minority_paise == 48_150


@pytest.mark.parametrize("seller, percent, cost, ours, theirs", [("the parent", 80, 180_00_000, 20_00_000, 0), ("the subsidiary", 75, 150_00_000, 37_50_000, 12_50_000)])
def test_a_profit_still_in_stock_is_borne_by_whoever_made_it(seller, percent, cost, ours, theirs):
    """Illustration 14 (paragraphs 16 and 17): goods sold within the group for Rs 200 lakh, all still held at the year end."""
    member = _company(10_00_000, 60_00_000, 10_00_000, 0, percent=percent, cost=10_00_000 * percent // 100)
    parent = Figures({INVESTMENTS: member.investment_paise, STOCK: 200_00_000, CAPITAL: 200_00_000 + member.investment_paise})
    before = g.consolidate(parent, [member], [])
    after = g.consolidate(parent, [member], [g.Adjustment(OTHER, STOCK, 200_00_000 - cost, shared_by="s" if seller == "the subsidiary" else None)])
    assert after.out_of_balance_paise == 0 and after.total(STOCK) == cost
    assert (before.total(RESERVES) - after.total(RESERVES), before.minority_paise - after.minority_paise) == (ours, theirs)


def test_the_statement_of_profit_and_loss_of_a_group():
    """Illustration 15, in lakhs: goods of 120 sold within the group at cost plus a fifth, 24 of them in stock; a fee of 5 one way and a commission of 10 the other."""
    parent = Figures({}, {SALES: 5_000, STOCK_MOVED: -1_000, MATERIALS: 800 + 200, STAFF: 800, OTHER: 200 + 200, INTEREST: 100, WEAR: 100})
    figures = Figures({}, {SALES: 1_000, STOCK_MOVED: -200, MATERIALS: 200 + 100, STAFF: 150, OTHER: 100 + 50, INTEREST: 50, WEAR: 50})
    s = g.Member("s", "S Ltd.", g.SUBSIDIARY, 8_000, in_rupees(InOwnCurrency(Figures({CASH: 1_000, CAPITAL: 1_000}, figures.profit_and_loss), capital_at_control=1_000)))
    out = g.consolidate(parent, [s], [g.Adjustment(SALES, MATERIALS, 120), g.Adjustment(SALES, OTHER, 5), g.Adjustment(SALES, OTHER, 10), g.Adjustment(STOCK_MOVED, STOCK, 4)])
    assert {line: out.total(line) for line in (SALES, MATERIALS, STOCK_MOVED, STAFF, INTEREST, WEAR, OTHER)} == {
        SALES: 5_865, MATERIALS: 1_180, STOCK_MOVED: -1_196, STAFF: 950, INTEREST: 150, WEAR: 150, OTHER: 535}
    assert out.profit_paise == 4_096


# ── a foreign branch (AS 11, paragraphs 21 to 23) ─────────────────────────

def test_an_integral_branchs_trial_balance_in_rupees():
    """The chapter on foreign branches, question 17: a branch in Washington, in dollars. The machinery stands at the rate of the day it was bought, what came from
    the head office at the head office's own figure, and the difference is a loss of Rs 47,000 in the year's profit."""
    net = 24_000 - 2_400 + 8_000 + 4_800 + 1_200 - 3_400 - 470
    sheet = {PPE: 24_000 - 2_400, STOCK: 8_000, DEBTORS: 4_800, CASH: 1_200, OWED: 3_400, "Other current liabilities": 470, RESERVES: net}
    earned = {SALES: 84_000, BOUGHT: 64_000, STOCK_MOVED: 11_200 - 8_000, OTHER: 5_000, STAFF: 470, WEAR: 2_400}
    op = InOwnCurrency(Figures(sheet, earned), currency="USD", operation=INTEGRAL, reserves_at_control=net - 8_930, head_office_paise=8_60_000,
                       closing_rate=Decimal(48), average_rate=Decimal(47),
                       stated_paise={PPE: 9_60_000 - 96_000, STOCK: 3_84_000, BOUGHT: 29_26_000, STOCK_MOVED: 5_15_200 - 3_84_000,
                                     STAFF: 22_560, WEAR: 96_000})
    r = in_rupees(op)
    assert r.problems == ()
    assert r.exchange_difference_paise == -47_000
    assert r.profit_paise == 4_90_240 and r.equity_at_control_paise == 8_60_000


def test_an_integral_branch_of_a_foreign_office():
    """Illustration 15 of the same chapter: a Chennai branch whose head office keeps its books in dollars, so the rupee is the foreign currency and the figures below
    named for rupees are dollars. Every figure of the balance sheet, a translation loss of 2,000 and a profit of 17,500."""
    sheet = {PPE: 91_000, STOCK: 6_37_500, DEBTORS: 7_65_000 + 2_04_000, CASH: 5_68_650, OWED: 5_10_000 + 1_78_500}
    sheet[RESERVES] = sum(sheet[c] for c in (PPE, STOCK, DEBTORS, CASH)) - sheet[OWED]
    earned = {SALES: 23_43_750, BOUGHT: 15_62_500, STOCK_MOVED: 2_34_000 - 6_37_500, STAFF: 1_00_000, OTHER: 1_06_250}
    own_profit = 23_43_750 - 15_62_500 + 6_37_500 - 2_34_000 - 1_00_000 - 1_06_250
    r = in_rupees(InOwnCurrency(Figures(sheet, earned), currency="a rupee seen from New York", operation=INTEGRAL,
                                reserves_at_control=sheet[RESERVES] - own_profit, head_office_paise=13_400, closing_rate=Decimal(1) / 51, average_rate=Decimal(1) / 50,
                                stated_paise={PPE: 1_750, STOCK: 12_500, STOCK_MOVED: 4_500 - 12_500}))
    assert r.problems == ()
    assert {c: r.figures.balance_sheet[c] for c in (PPE, STOCK, DEBTORS, CASH, OWED)} == {PPE: 1_750, STOCK: 12_500, DEBTORS: 19_000, CASH: 11_150, OWED: 13_500}
    assert (r.exchange_difference_paise, r.profit_paise, r.equity_at_control_paise) == (-2_000, 17_500, 13_400)


# ── AS 23: chapter 10, unit 2 ─────────────────────────────────────────────

def _associate(reserves: int, *, percent: int, cost: int, capital_then: int, reserves_then: int, profit: int, **more) -> g.Consolidated:
    figures = Figures({CASH: capital_then + reserves, CAPITAL: capital_then, RESERVES: reserves}, {SALES: profit} if profit >= 0 else {OTHER: -profit})
    member = g.Member("b", "B Ltd.", g.ASSOCIATE, percent * 100, in_rupees(InOwnCurrency(figures, capital_at_control=capital_then, reserves_at_control=reserves_then)),
                      investment_paise=cost, **more)
    return _with(member)


def test_what_an_associate_stands_at_after_a_profit_and_a_dividend():
    """AS 23 unit, Illustration 1: 45 per cent. for Rs 15,00,000 of a company worth Rs 16,00,000; a profit of Rs 3,00,000 and a dividend of Rs 1,00,000."""
    out = _associate(8_00_000, percent=45, cost=15_00_000, capital_then=10_00_000, reserves_then=6_00_000, profit=3_00_000)
    assert out.members[0].goodwill_paise == 7_80_000 and out.total(g.EQUITY_METHOD) == 15_90_000 and out.associates_profit_paise == 1_35_000


def test_an_associate_that_loses_more_than_was_put_into_it():
    """Illustration 2: 40 per cent. for Rs 10,00,000; losses of Rs 10,00,000, Rs 12,50,000 and Rs 5,00,000 in three years."""
    stands, taken, reserves, left = [], [], 2_00_000, 0
    for loss in (10_00_000, 12_50_000, 5_00_000):
        reserves -= loss
        out = _associate(reserves, percent=40, cost=10_00_000, capital_then=10_00_000, reserves_then=2_00_000, profit=-loss, absorbed_before_paise=left)
        left = out.members[0].unrecognised_paise
        stands.append(out.total(g.EQUITY_METHOD))
        taken.append(out.associates_profit_paise)
    assert stands == [6_00_000, 1_00_000, 0] and taken == [-4_00_000, -5_00_000, -1_00_000] and left == 1_00_000


def test_more_shares_of_an_associate_bought_in_the_year():
    """The unit's case 3: 25 per cent. for Rs 1,50,000 on 1 April when it was worth Rs 5,00,000, 5 per cent. more for Rs 20,000 on 1 October; Rs 60,000 of the year's
    Rs 90,000 was earned by then. It works the shares of net assets to Rs 1,77,000, goodwill of Rs 25,000 and a capital reserve of Rs 8,000."""
    steps = held(at_control_bps=2_500, ordinary_at_control=5_00_000, control_from="2025-04-01", changes=[Change("2025-10-01", 500, 5_60_000, 60_000)],
                 first="2025-04-01", last="2026-03-31", profit=90_000)
    out = _associate(4_90_000, percent=30, cost=1_70_000, capital_then=1_00_000, reserves_then=4_00_000, profit=90_000, steps=steps)
    assert out.members[0].goodwill_paise == 25_000 - 8_000 and out.total(g.EQUITY_METHOD) == 1_77_000 + 25_000 - 8_000 and out.associates_profit_paise == 24_000


# ── AS 27: chapter 10, unit 3 ─────────────────────────────────────────────

@pytest.mark.parametrize("capital, reserves, loans, creditors, fixed, current, whole", [
    (10_00_000, 18_00_000, 3_00_000, 4_00_000, 30_50_000, 2_00_000, (10_00_000, 24_00_000, 4_00_000, 4_50_000, 40_25_000, 2_25_000)),
    (7_50_000, 16_00_000, 4_00_000, 2_50_000, 26_25_000, 1_25_000, (7_50_000, 22_00_000, 5_00_000, 3_00_000, 36_00_000, 1_50_000))])
def test_a_venturers_balance_sheet_with_half_of_a_jointly_controlled_company(capital, reserves, loans, creditors, fixed, current, whole):
    """AS 27 unit, Illustration 4: C Ltd. held half and half by A Ltd. and B Ltd., each for Rs 2,50,000, and the balance sheet of each."""
    its_own = Figures({CAPITAL: 5_00_000, RESERVES: 12_00_000, LOANS: 2_00_000, OWED: 1_00_000, PPE: 19_50_000, CASH: 50_000}, {})
    c = g.Member("c", "C Ltd.", g.JOINT_VENTURE, 5_000, in_rupees(InOwnCurrency(its_own, capital_at_control=5_00_000)), investment_paise=2_50_000)
    out = g.consolidate(Figures({CAPITAL: capital, RESERVES: reserves, LOANS: loans, OWED: creditors, PPE: fixed, INVESTMENTS: 2_50_000, CASH: current}), [c], [])
    assert out.out_of_balance_paise == 0
    assert tuple(out.total(line) for line in (CAPITAL, RESERVES, LOANS, OWED, PPE, CASH)) == whole
    assert out.total(INVESTMENTS) == 0 and out.reserves[g.JOINT_SINCE_CONTROL] == 6_00_000 and g.GOODWILL not in out.balance_sheet

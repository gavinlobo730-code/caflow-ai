"""A parent and its subsidiaries as one enterprise (AS 21), and a foreign operation in rupees (AS 11): POST-B-191.

The cases are worked by hand in the comments, each on the smallest set of figures that shows its rule. The property at the end throws arbitrary
groups at the engine and asks what must hold of every one of them: the balance sheet balances, the parts add up to the whole.
"""
from __future__ import annotations

from decimal import Decimal

import pytest
from hypothesis import given, settings, strategies as st

from domain.consolidation import group as g
from domain.consolidation.figures import OUTSIDE_LIABILITIES, Figures, equity, net_assets, out_of_balance, profit, total_assets
from domain.consolidation.translation import INTEGRAL, NON_INTEGRAL, InOwnCurrency, in_rupees

PPE, CASH, STOCK, INVESTMENTS = "Property, Plant and Equipment", "Cash and cash equivalents", "Inventories", "Non-current investments"
CAPITAL, RESERVES, OWED = "Share capital", "Reserves and surplus", "Trade payables"
SALES, COSTS, OTHER_INCOME, TAX = "Revenue from operations", "Other expenses", "Other income", "Tax expense"

#: The parent: ₹10,00,000 of capital, ₹4,00,000 of reserves, and an investment of ₹3,00,000.
PARENT = Figures({PPE: 8_00_000, CASH: 5_00_000, INVESTMENTS: 3_00_000, OWED: 2_00_000, CAPITAL: 10_00_000, RESERVES: 4_00_000},
                 {SALES: 20_00_000, COSTS: 18_00_000, TAX: 50_000})
#: The subsidiary at the year end: net assets of ₹4,00,000, of which ₹60,000 earned this year.
SUB = Figures({PPE: 3_00_000, CASH: 1_50_000, OWED: 50_000, CAPITAL: 2_00_000, RESERVES: 2_00_000}, {SALES: 6_00_000, COSTS: 5_40_000})


def _member(figures=SUB, *, capital=2_00_000, reserves=80_000, holding=8_000, cost=3_00_000, **kw) -> g.Member:
    rupees = in_rupees(InOwnCurrency(figures, capital_at_control=capital, reserves_at_control=reserves))
    return g.Member("s", "Sharda Tools", g.SUBSIDIARY, holding, rupees, investment_paise=cost, **kw)


def _add(*members, adjustments=(), parent=PARENT) -> g.Consolidated:
    out = g.consolidate(parent, list(members), list(adjustments))
    assert out.out_of_balance_paise == 0
    return out


# ── AS 21, paragraph 13 ──────────────────────────────────────────────────────────────────────────────────────────────────────────────────────

def test_the_investment_goes_out_and_the_excess_over_the_parents_part_of_the_equity_is_goodwill():
    out = _add(_member())
    # 80% of 2,80,000 is 2,24,000; the investment stands at 3,00,000.
    assert out.total(g.GOODWILL) == 76_000
    assert out.total(INVESTMENTS) == 0
    assert out.balance_sheet[PPE] == {"parent": 8_00_000, "s": 3_00_000} and out.total(PPE) == 11_00_000
    assert out.total(CAPITAL) == 10_00_000, "the subsidiary's capital is not the group's"
    # The outside owners: 20% of net assets of 4,00,000. The group: 80% of what has been earned since, 1,20,000.
    assert out.total(g.MINORITY) == out.minority_paise == 80_000
    assert out.reserves[g.SHARE_SINCE_CONTROL] == 96_000 and out.total(RESERVES) == 4_96_000


def test_an_investment_below_the_parents_part_leaves_a_capital_reserve_and_no_goodwill():
    out = _add(_member(cost=2_00_000), parent=Figures({**PARENT.balance_sheet, INVESTMENTS: 2_00_000, CASH: 6_00_000}, PARENT.profit_and_loss))
    assert out.reserves[g.CAPITAL_RESERVE] == 24_000 and g.GOODWILL not in out.balance_sheet


def test_goodwill_on_one_company_is_not_set_off_against_a_capital_reserve_on_another():
    second = g.Member("t", "Tara Pipes", g.SUBSIDIARY, 10_000, _member().rupees, investment_paise=2_50_000)
    parent = Figures({**PARENT.balance_sheet, INVESTMENTS: 5_50_000, CASH: 2_50_000}, PARENT.profit_and_loss)
    out = _add(_member(), second, parent=parent)
    assert out.total(g.GOODWILL) == 76_000 and out.reserves[g.CAPITAL_RESERVE] == 30_000


def test_the_outside_owners_part_of_the_profit_is_taken_from_the_groups():
    out = _add(_member())
    assert out.profit_paise == 1_50_000 + 60_000 and out.minority_profit_paise == 12_000 and out.owners_profit_paise == 1_98_000
    assert out.total(TAX) == 50_000, "tax is the sum of the companies' own (paragraph 13, explanation (a))"


# ── Paragraphs 26 and 27 ─────────────────────────────────────────────────────────────────────────────────────────────────────────────────────

LOSING = Figures({CASH: 50_000, OWED: 1_50_000, CAPITAL: 2_00_000, RESERVES: -3_00_000}, {SALES: 1_00_000, COSTS: 2_00_000})


def test_a_loss_beyond_the_outside_owners_interest_is_the_majoritys():
    out = _add(_member(LOSING, reserves=0))
    # Net assets are 1,00,000 below nil: 20% is 20,000, and the outside owners stop at nil.
    assert out.minority_paise == 0 and out.members[0].absorbed_paise == 20_000
    # Their part of a loss of 1,00,000 would be 20,000. Before the year they stood at nil, so none of it is theirs.
    assert out.minority_profit_paise == 0
    bound = _add(_member(LOSING, reserves=0, minority_bears_losses=True))
    assert bound.minority_paise == -20_000 and bound.minority_profit_paise == -20_000


def test_later_profits_are_the_majoritys_until_what_it_took_is_made_good():
    recovering = Figures({CASH: 1_60_000, OWED: 1_00_000, CAPITAL: 2_00_000, RESERVES: -1_40_000}, {SALES: 5_00_000, COSTS: 3_40_000})
    out = _add(_member(recovering, reserves=0, absorbed_before_paise=20_000))
    # A profit of 1,60,000: 32,000 would be theirs, 20,000 makes good what the majority took, and they stand at 20% of 60,000.
    assert out.minority_profit_paise == 12_000 and out.minority_paise == 12_000


def test_preference_capital_outside_the_group_and_its_dividend_come_before_the_split():
    out = _add(_member(preference_paise=1_08_000, preference_at_control_paise=1_00_000, preference_dividend_paise=8_000))
    # 1,00,000 of the capital is theirs with 8,000 of dividend in arrear; the ordinary interest is 2,92,000, of which 20% is theirs too.
    assert out.minority_paise == 1_08_000 + 58_400
    assert out.minority_profit_paise == 8_000 + 10_400
    assert out.total(g.GOODWILL) == 3_00_000 - 1_44_000


# ── Paragraphs 16 and 17 ─────────────────────────────────────────────────────────────────────────────────────────────────────────────────────

def test_a_balance_and_a_sale_between_members_go_out_in_full():
    out = _add(_member(), adjustments=[g.Adjustment(OWED, "Trade receivables", 40_000, "Due from Sharda Tools"),
                                       g.Adjustment(SALES, COSTS, 3_00_000, "Sold to Sharda Tools")],
               parent=Figures({**PARENT.balance_sheet, "Trade receivables": 1_00_000, CASH: 4_00_000}, PARENT.profit_and_loss))
    assert out.total("Trade receivables") == 60_000 and out.total(OWED) == 2_10_000
    assert out.total(SALES) == 23_00_000 and out.profit_paise == 2_10_000, "the profit is what it was"


def test_a_profit_still_in_the_stock_comes_off_the_stock_and_the_profit_and_the_ca_says_who_bears_it():
    taken = dict(debit="Changes in inventories of finished goods, work-in-progress and Stock-in-Trade", credit=STOCK, amount_paise=10_000)
    parent = Figures({**PARENT.balance_sheet, STOCK: 1_00_000, CASH: 4_00_000}, PARENT.profit_and_loss)
    whole = _add(_member(), adjustments=[g.Adjustment(**taken)], parent=parent)
    assert whole.total(STOCK) == 90_000 and whole.profit_paise == 2_00_000 and whole.minority_profit_paise == 12_000 and whole.minority_paise == 80_000
    shared = _add(_member(), adjustments=[g.Adjustment(**taken, shared_by="s")], parent=parent)
    assert shared.minority_profit_paise == 10_000 and shared.minority_paise == 78_000 and shared.profit_paise == 2_00_000


def test_a_dividend_from_a_subsidiary_leaves_the_years_income_and_not_the_reserves():
    parent = Figures({**PARENT.balance_sheet}, {**PARENT.profit_and_loss, OTHER_INCOME: 16_000, COSTS: 18_16_000})
    before, after = _add(_member(), parent=parent), _add(_member(), adjustments=[g.Adjustment(OTHER_INCOME, RESERVES, 16_000)], parent=parent)
    assert after.profit_paise == before.profit_paise - 16_000 and after.total(RESERVES) == before.total(RESERVES)


@pytest.mark.parametrize("bad, words", [(g.Adjustment("Sundry", STOCK, 1), "not a line of the statements"), (g.Adjustment(STOCK, STOCK, 1), "same line"),
                                        (g.Adjustment(STOCK, CASH, 0), "above nil")])
def test_an_adjustment_that_moves_nothing_between_two_lines_is_refused_in_words(bad, words):
    assert words in (g.bad_adjustment(bad) or "")
    with pytest.raises(ValueError, match=words):
        g.consolidate(PARENT, [], [bad])


# ── Paragraph 22 ─────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────

def test_a_company_sold_in_the_year_is_in_the_profit_to_that_day_and_not_in_the_balance_sheet():
    # Sold for 4,50,000: the parent's own books show a gain of 1,50,000 and hold the cash. The company had earned 1,20,000 since control.
    parent = Figures({PPE: 8_00_000, CASH: 9_50_000, OWED: 2_00_000, CAPITAL: 10_00_000, RESERVES: 5_50_000},
                     {**PARENT.profit_and_loss, OTHER_INCOME: 1_50_000})
    out = _add(_member(ended=True), parent=parent)
    assert out.total(PPE) == 8_00_000 and g.GOODWILL not in out.balance_sheet and g.MINORITY not in out.balance_sheet
    # What it got, 4,50,000, less the group's part of the net assets that day, 3,20,000, and the goodwill, 76,000.
    gain = out.total(OTHER_INCOME)
    assert gain == 4_50_000 - 3_20_000 - 76_000
    assert out.owners_profit_paise == 1_50_000 + gain + 48_000
    assert out.total(RESERVES) == 5_50_000


# ── AS 11, a non-integral operation ──────────────────────────────────────────────────────────────────────────────────────────────────────────

#: A company abroad in dollars and cents: control began at 80 with equity of $2,000; it earned $300 this year at an average of 82; the year closes at 85.
ABROAD = Figures({PPE: 1_500_00, CASH: 1_300_00, OWED: 500_00, CAPITAL: 1_000_00, RESERVES: 1_300_00}, {SALES: 5_000_00, COSTS: 4_700_00})
ABROAD_AT = InOwnCurrency(ABROAD, currency="USD", operation=NON_INTEGRAL, capital_at_control=1_000_00, reserves_at_control=1_000_00,
                          rate_at_control=Decimal(80), average_rate=Decimal(82), closing_rate=Decimal(85))


def test_assets_and_liabilities_are_at_the_closing_rate_income_at_the_years_and_the_rest_is_a_reserve():
    r = in_rupees(ABROAD_AT)
    assert not r.problems
    assert r.figures.balance_sheet[PPE] == 1_500_00 * 85 and r.figures.balance_sheet[OWED] == 500_00 * 85
    assert r.figures.profit_and_loss == {SALES: 5_000_00 * 82, COSTS: 4_700_00 * 82} and r.profit_paise == 300_00 * 82
    # 2,300 at 85, less 2,000 at 80, less 300 at 82.
    assert r.translation_reserve_paise == 2_300_00 * 85 - 2_000_00 * 80 - 300_00 * 82
    assert out_of_balance(r.figures.balance_sheet) == 0


def test_the_outside_owners_carry_their_part_of_the_reserve_and_goodwill_moves_with_the_closing_rate():
    m = g.Member("s", "Sharda Inc.", g.SUBSIDIARY, 7_500, in_rupees(ABROAD_AT), investment_paise=1_600_00 * 80, operation=NON_INTEGRAL,
                 rate_at_control=Decimal(80), closing_rate=Decimal(85))
    parent = Figures({INVESTMENTS: 1_600_00 * 80, CAPITAL: 1_600_00 * 80}, {})
    out = _add(m, parent=parent)
    assert out.total(g.GOODWILL) == 100_00 * 85, "$1,600 less 75% of $2,000, at the closing rate (paragraph 27)"
    whole = 2_300_00 * 85 - 2_000_00 * 80 - 300_00 * 82
    assert out.reserves[g.TRANSLATION_RESERVE] == whole * 3 // 4 + 100_00 * 5
    assert out.minority_paise == 2_300_00 * 85 // 4 and out.minority_profit_paise == 300_00 * 82 // 4
    assert out.reserves[g.SHARE_SINCE_CONTROL] == 300_00 * 82 * 3 // 4


def test_an_operation_nothing_has_been_stated_for_carries_no_figure_and_says_what_is_missing():
    r = in_rupees(InOwnCurrency(ABROAD, currency="USD", capital_at_control=1_000_00, reserves_at_control=1_000_00))
    said = " ".join(r.problems)
    for words in ("the closing rate", "the average rate of the year", "the day control began", "integral or a non-integral"):
        assert words in said
    earlier = in_rupees(InOwnCurrency(Figures({**ABROAD.balance_sheet, CASH: 1_400_00, RESERVES: 1_400_00}, ABROAD.profit_and_loss), currency="USD",
                                      operation=NON_INTEGRAL, capital_at_control=1_000_00, reserves_at_control=1_000_00, rate_at_control=Decimal(80),
                                      average_rate=Decimal(82), closing_rate=Decimal(85)))
    assert "moved by USD 100.00 since control began" in earlier.problems[0]
    with pytest.raises(ValueError, match="not ready"):
        g.consolidate(PARENT, [g.Member("s", "Sharda Inc.", g.SUBSIDIARY, 7_500, earlier)], [])


def test_the_earlier_years_profits_stay_at_the_rates_they_were_taken_at():
    later = Figures({**ABROAD.balance_sheet, CASH: 1_400_00, RESERVES: 1_400_00}, ABROAD.profit_and_loss)
    r = in_rupees(InOwnCurrency(later, currency="USD", operation=NON_INTEGRAL, capital_at_control=1_000_00, reserves_at_control=1_000_00,
                                rate_at_control=Decimal(80), average_rate=Decimal(82), closing_rate=Decimal(85), brought_forward_paise=100_00 * 81))
    assert r.earned_since_control_paise == 100_00 * 81 + 300_00 * 82
    assert r.translation_reserve_paise == 2_400_00 * 85 - 2_000_00 * 80 - 100_00 * 81 - 300_00 * 82


# ── AS 11, an integral operation, and a branch ───────────────────────────────────────────────────────────────────────────────────────────────

def test_an_integral_operation_keeps_its_fixed_assets_at_the_day_they_were_bought_and_the_difference_is_in_the_profit():
    op = InOwnCurrency(ABROAD, currency="USD", operation=INTEGRAL, capital_at_control=1_000_00, reserves_at_control=1_000_00,
                       rate_at_control=Decimal(80), average_rate=Decimal(82), closing_rate=Decimal(85))
    assert in_rupees(op).problems == ("State Property, Plant and Equipment in rupees at the rates of the days they were bought (AS 11, paragraph 22).",)
    from dataclasses import replace
    r = in_rupees(replace(op, stated_paise={PPE: 1_500_00 * 80}))
    interest = 1_500_00 * 80 + 1_300_00 * 85 - 500_00 * 85
    assert net_assets(r.figures.balance_sheet) == interest
    difference = interest - 2_000_00 * 80 - 300_00 * 82
    assert r.exchange_difference_paise == difference and r.translation_reserve_paise == 0
    assert r.figures.profit_and_loss[OTHER_INCOME] == difference and r.profit_paise == 300_00 * 82 + difference


def test_a_branch_abroad_goes_out_against_what_the_parents_books_show_as_due_from_it():
    books = Figures({CASH: 1_300_00, CAPITAL: 0, RESERVES: 1_300_00}, {SALES: 2_000_00, COSTS: 1_700_00})
    r = in_rupees(InOwnCurrency(books, currency="USD", operation=NON_INTEGRAL, reserves_at_control=1_000_00, head_office_paise=81_000_00,
                                average_rate=Decimal(82), closing_rate=Decimal(85)))
    m = g.Member("b", "Dubai branch", g.BRANCH, g.WHOLE, r, investment_paise=81_000_00, investment_caption="Other current assets", operation=NON_INTEGRAL)
    out = _add(m, parent=Figures({"Other current assets": 81_000_00, CAPITAL: 81_000_00}, {}))
    assert out.total("Other current assets") == 0 and out.total(CASH) == 1_300_00 * 85
    assert out.reserves[g.SHARE_SINCE_CONTROL] == 300_00 * 82 and out.reserves[g.TRANSLATION_RESERVE] == 1_300_00 * 85 - 81_000_00 - 300_00 * 82
    assert g.MINORITY not in out.balance_sheet and g.GOODWILL not in out.balance_sheet


# ── What must hold of every group ────────────────────────────────────────────────────────────────────────────────────────────────────────────

amounts = st.integers(min_value=0, max_value=10**12)
rates = st.decimals(min_value="0.05", max_value="400", places=4)


@st.composite
def _statement(draw):
    sheet = {c: draw(amounts) for c in (PPE, CASH, STOCK)} | {OWED: draw(amounts), CAPITAL: draw(amounts)}
    sheet[RESERVES] = sheet[PPE] + sheet[CASH] + sheet[STOCK] - sheet[OWED] - sheet[CAPITAL]
    return Figures(sheet, {SALES: draw(amounts), COSTS: draw(amounts), TAX: draw(amounts)})


@st.composite
def _any_member(draw, key):
    own = draw(_statement())
    foreign = draw(st.booleans())
    capital, reserves = draw(amounts), draw(st.integers(min_value=-10**11, max_value=10**12))
    way = draw(st.sampled_from((INTEGRAL, NON_INTEGRAL)))
    at, average, closing = draw(rates), draw(rates), draw(rates)
    op = InOwnCurrency(own, currency="USD", operation=way, capital_at_control=capital, reserves_at_control=reserves, rate_at_control=at,
                       average_rate=average, closing_rate=closing, brought_forward_paise=draw(amounts),
                       stated_paise={PPE: draw(amounts), STOCK: draw(amounts)}) if foreign else InOwnCurrency(
        own, capital_at_control=capital, reserves_at_control=reserves)
    return g.Member(key, key, g.SUBSIDIARY, draw(st.integers(min_value=1, max_value=g.WHOLE)), in_rupees(op), investment_paise=draw(amounts),
                    operation=way if foreign else None, rate_at_control=at if foreign else None, closing_rate=closing if foreign else None,
                    absorbed_before_paise=draw(amounts), minority_bears_losses=draw(st.booleans()), ended=draw(st.booleans()),
                    preference_paise=draw(st.integers(min_value=0, max_value=10**9)))


@settings(max_examples=120, deadline=None)
@given(parent=_statement(), a=_any_member("a"), b=_any_member("b"), amount=st.integers(min_value=1, max_value=10**10), shared=st.sampled_from((None, "a", "b")))
def test_every_group_balances_and_its_parts_add_up(parent, a, b, amount, shared):
    sides = [g.Adjustment(SALES, COSTS, amount), g.Adjustment(COSTS, STOCK, amount, shared_by=shared), g.Adjustment(OTHER_INCOME, RESERVES, amount)]
    out = g.consolidate(parent, [a, b], sides)
    assert out.out_of_balance_paise == 0
    assert sum(out.reserves.values()) == out.total(RESERVES)
    assert out.owners_profit_paise + out.minority_profit_paise == out.profit_paise == profit({c: out.total(c) for c in out.profit_and_loss})
    assert all(m.minority_paise >= 0 or x.minority_bears_losses for m, x in zip(out.members, (a, b), strict=True))
    assert out.total(CAPITAL) == parent.balance_sheet[CAPITAL]
    # Each company's own column is its own balance sheet, and what consolidation takes out and adds balances by itself.
    for column in ("parent", "a", "b", "adjustments"):
        side = {line: by_column.get(column, 0) for line, by_column in out.balance_sheet.items()}
        assert total_assets(side) + side.get(g.GOODWILL, 0) - equity(side) - side.get(g.MINORITY, 0) == sum(side.get(c, 0) for c in OUTSIDE_LIABILITIES), column

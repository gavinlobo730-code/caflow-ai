"""An associate by the equity method (AS 23), a jointly controlled company by the client's share (AS 27), and a holding that moved in steps (AS 21, paragraphs 15 and
22): POST-A-982.

The cases are worked by hand in the comments. The Institute's own are in `test_a_group_is_added_up_as_the_institutes_examples_are.py`; the property at the end asks of any
group what must hold of every one.
"""
from __future__ import annotations

from dataclasses import replace
from decimal import Decimal

import pytest
from hypothesis import given, settings, strategies as st

from domain.consolidation import group as g
from domain.consolidation.figures import OUTSIDE_LIABILITIES, Figures, equity, total_assets
from domain.consolidation.holding import Change, bps_on, held, what_is_wrong
from domain.consolidation.statement import GOODWILL_INSIDE, JOINT_SHARE, RESERVE_INSIDE, statement
from domain.consolidation.translation import NON_INTEGRAL, InOwnCurrency, in_rupees

PPE, CASH, STOCK, INVESTMENTS = "Property, Plant and Equipment", "Cash and cash equivalents", "Inventories", "Non-current investments"
CAPITAL, RESERVES, OWED = "Share capital", "Reserves and surplus", "Trade payables"
SALES, COSTS, OTHER_INCOME, TAX = "Revenue from operations", "Other expenses", "Other income", "Tax expense"
START, END = "2025-04-01", "2026-03-31"

PARENT = Figures({PPE: 8_00_000, CASH: 5_00_000, INVESTMENTS: 3_00_000, OWED: 2_00_000, CAPITAL: 10_00_000, RESERVES: 4_00_000}, {SALES: 20_00_000, COSTS: 18_50_000})
#: Net assets of ₹4,00,000 at the year end, of which ₹60,000 was earned in the year.
OTHER = Figures({PPE: 3_00_000, CASH: 1_50_000, OWED: 50_000, CAPITAL: 2_00_000, RESERVES: 2_00_000}, {SALES: 6_00_000, COSTS: 5_40_000})


def _member(kind, figures=OTHER, *, capital=2_00_000, reserves=80_000, holding=3_000, cost=1_00_000, **kw) -> g.Member:
    return g.Member("m", "Sharda Tools", kind, holding, in_rupees(InOwnCurrency(figures, capital_at_control=capital, reserves_at_control=reserves)), investment_paise=cost, **kw)


def _add(*members, adjustments=(), parent=PARENT) -> g.Consolidated:
    out = g.consolidate(parent, list(members), list(adjustments))
    assert out.out_of_balance_paise == 0
    return out


# ── an associate ──────────────────────────────────────────────────────────

def test_an_associate_is_one_line_that_moves_by_the_clients_share_of_what_it_earned():
    # 30% for 1,00,000 when its equity was 2,80,000, so 84,000 of it and goodwill of 16,000. Its equity is 4,00,000 now: 30% is 1,20,000, and it stands at 1,36,000.
    out = _add(_member(g.ASSOCIATE))
    [m] = out.members
    assert out.total(g.EQUITY_METHOD) == m.net_assets_paise == 1_36_000 and m.goodwill_paise == 16_000
    assert g.GOODWILL not in out.balance_sheet, "the goodwill is inside what it stands at (AS 23, paragraph 12)"
    assert out.total(INVESTMENTS) == 2_00_000 and out.total(PPE) == 8_00_000, "none of its own assets is the group's"
    assert out.reserves[g.ASSOCIATES_SINCE] == 36_000 and out.total(RESERVES) == 4_36_000
    assert out.associates_profit_paise == 18_000 and out.profit_paise == 1_50_000 + 18_000 == out.owners_profit_paise
    assert out.total(SALES) == 20_00_000 and g.MINORITY not in out.balance_sheet


def test_a_capital_reserve_is_inside_what_an_associate_stands_at_and_not_among_the_reserves():
    out = _add(_member(g.ASSOCIATE, cost=70_000))
    [m] = out.members
    assert (m.capital_reserve_paise, m.goodwill_paise, m.net_assets_paise) == (14_000, 0, 1_06_000) and out.reserves[g.CAPITAL_RESERVE] == 0


def test_an_associates_losses_stop_at_nil_and_are_made_good_before_a_later_profit():
    """AS 23, paragraph 18: 30% of an equity fallen to (3,00,000) is (90,000); with goodwill of 16,000 the investment would be 74,000 below nil."""
    gone = Figures({CASH: 1_00_000, OWED: 4_00_000, CAPITAL: 2_00_000, RESERVES: -5_00_000}, {COSTS: 5_80_000})
    first = _add(_member(g.ASSOCIATE, gone))
    [m] = first.members
    assert m.net_assets_paise == 0 and m.unrecognised_paise == 74_000 == g.loss_not_taken(_member(g.ASSOCIATE, gone))
    assert first.associates_profit_paise == -1_74_000 + 74_000 == -1_00_000, "no more than the investment stood at"
    back = Figures({CASH: 1_00_000, OWED: 1_00_000, CAPITAL: 2_00_000, RESERVES: -2_00_000}, {SALES: 3_00_000})       # earns 3,00,000: equity of nil, which stands at the goodwill
    later = _add(_member(g.ASSOCIATE, back, absorbed_before_paise=74_000))
    assert later.associates_profit_paise == 90_000 - 74_000 == later.total(g.EQUITY_METHOD)


def test_an_associates_preference_dividend_comes_before_the_clients_share():
    out = _add(_member(g.ASSOCIATE, preference_paise=50_000, preference_at_control_paise=50_000, preference_dividend_paise=5_000))
    assert out.associates_profit_paise == 16_500 and out.members[0].net_assets_paise == 1_00_000 + g.part(1_20_000, 3_000)


def test_an_associate_sold_in_the_year_gives_its_profit_to_that_day_and_the_sale_loses_what_was_counted():
    out = _add(_member(g.ASSOCIATE, ended=True))
    # The client's books have the sale at what it got less 1,00,000. The group had counted 36,000 on it, 18,000 of that this year.
    assert out.associates_profit_paise == 18_000 and out.total(OTHER_INCOME) == -36_000 and g.EQUITY_METHOD not in out.balance_sheet


def test_an_associate_abroad_takes_the_clients_share_of_the_translation_reserve():
    books = Figures({CASH: 1_300_00, CAPITAL: 1_000_00, RESERVES: 300_00}, {SALES: 2_000_00, COSTS: 1_700_00})
    r = in_rupees(InOwnCurrency(books, currency="USD", operation=NON_INTEGRAL, capital_at_control=1_000_00, rate_at_control=Decimal(80), average_rate=Decimal(82), closing_rate=Decimal(85)))
    m = g.Member("a", "Austin", g.ASSOCIATE, 2_500, r, investment_paise=24_000_00, operation=NON_INTEGRAL, rate_at_control=Decimal(80), closing_rate=Decimal(85))
    out = _add(m, parent=Figures({INVESTMENTS: 24_000_00, CAPITAL: 24_000_00}, {}))
    # 25% of 1,300 dollars at 85, and goodwill of 4,000 rupees at 80 restated at 85.
    assert out.total(g.EQUITY_METHOD) == 325_00 * 85 + 4_250_00 and out.associates_profit_paise == 75_00 * 82
    assert out.reserves[g.TRANSLATION_RESERVE] == 325_00 * 85 - 20_000_00 - 75_00 * 82 + 250_00


def test_an_unrealised_profit_with_an_associate_comes_off_its_share_and_what_it_stands_at():
    out = _add(_member(g.ASSOCIATE), adjustments=[g.Adjustment(g.ASSOCIATES_PROFIT, g.EQUITY_METHOD, 3_000)])
    assert out.associates_profit_paise == 15_000 and out.total(g.EQUITY_METHOD) == 1_33_000 and out.total(RESERVES) == 4_33_000


# ── a jointly controlled company ────────────────────────────────────────────

def test_a_jointly_controlled_company_is_the_clients_share_of_every_line():
    out = _add(_member(g.JOINT_VENTURE, holding=5_000, cost=1_70_000))
    assert out.balance_sheet[PPE]["m"] == 1_50_000 and out.total(CASH) == 5_75_000 and out.total(OWED) == 2_25_000
    assert out.total(SALES) == 23_00_000 and out.profit_paise == 1_50_000 + 30_000 == out.owners_profit_paise
    assert out.total(g.GOODWILL) == 1_70_000 - 1_40_000 and out.total(INVESTMENTS) == 1_30_000
    assert out.reserves[g.JOINT_SINCE_CONTROL] == 60_000 and out.reserves[g.SHARE_SINCE_CONTROL] == 0, "shown apart (AS 27, paragraph 32, the explanation)"
    assert g.MINORITY not in out.balance_sheet, "the other venturers' part was never added"


def test_a_line_of_the_statements_says_what_part_of_it_is_jointly_controlled():
    m = _member(g.JOINT_VENTURE, holding=5_000, cost=1_70_000)
    said = statement(_add(m), parent_name="Mehta", members=[m], prior=None, fy_start=START, fy_end=END)
    rows = {r["label"]: r for s in (*said["balance_sheet"]["assets"], *said["balance_sheet"]["equity_and_liabilities"], *said["profit_and_loss"]["sections"]) for r in s["rows"]}
    assert rows[PPE]["parts"] == [{"label": JOINT_SHARE, "amount_paise": 1_50_000, "before_paise": None}]
    assert rows[SALES]["parts"][0]["amount_paise"] == 3_00_000 and "parts" not in rows[INVESTMENTS]
    assert [r["kind"] for r in said["by_enterprise"]] == ["parent", "minority", "joint_venture", "adjustments", "total"]


def test_joint_control_that_ended_leaves_the_results_to_that_day():
    out = _add(_member(g.JOINT_VENTURE, holding=5_000, cost=1_70_000, ended=True))
    assert out.total(SALES) == 23_00_000 and out.total(CASH) == 5_00_000 and out.total(OTHER_INCOME) == -60_000


# ── the statements with an associate ──────────────────────────────────────────

def test_the_statements_show_an_associate_on_lines_of_its_own():
    m = _member(g.ASSOCIATE)
    said = statement(_add(m), parent_name="Mehta", members=[m], prior=_add(m), fy_start=START, fy_end=END)
    fixed = said["balance_sheet"]["assets"][0]
    labels = [r["label"] for r in fixed["rows"]]
    assert labels[labels.index(INVESTMENTS) + 1] == g.EQUITY_METHOD, "a long-term investment, disclosed separately (AS 23, paragraph 23)"
    row = fixed["rows"][labels.index(g.EQUITY_METHOD)]
    assert row["amounts"]["m"] == 1_36_000 and row["parts"] == [{"label": GOODWILL_INSIDE, "amount_paise": 16_000, "before_paise": 16_000}]
    assert fixed["total"]["amounts"]["total"] == sum(r["amounts"]["total"] for r in fixed["rows"])
    assert said["balance_sheet"]["total_assets"]["amounts"]["total"] == said["balance_sheet"]["total_equity_and_liabilities"]["amounts"]["total"]
    results = {r["label"]: r["amounts"]["total"] for r in said["profit_and_loss"]["results"]}
    assert results["Profit after tax, before the share of associates"] == 1_50_000 and results[g.ASSOCIATES_PROFIT] == 18_000 and results["Profit for the year"] == 1_68_000
    less = _member(g.ASSOCIATE, cost=70_000)
    inside = next(r for r in statement(_add(less), parent_name="M", members=[less], prior=None, fy_start=START, fy_end=END)["balance_sheet"]["assets"][0]["rows"]
                  if r["label"] == g.EQUITY_METHOD)["parts"]
    assert inside == [{"label": RESERVE_INSIDE, "amount_paise": 14_000, "before_paise": None}]


# ── a holding that moved in steps ─────────────────────────────────────────

def _held(holding, changes, **kw):
    return held(**{"at_control_bps": holding, "ordinary_at_control": 2_80_000, "control_from": "2024-04-01", "changes": changes, "first": START, "last": END, "profit": 60_000, **kw})


def test_more_shares_bring_in_their_part_of_what_the_company_was_worth_that_day():
    """80% from 1-4-2024, 10% more on 1-10-2025, when it was worth 3,70,000 and had earned 30,000 of the year's 60,000."""
    steps = _held(8_000, [Change("2025-10-01", 1_000, 3_70_000, 30_000)])
    assert (steps.bps, steps.share_at_purchase_paise, steps.periods) == (9_000, 2_24_000 + 37_000, ((30_000, 8_000), (30_000, 9_000)))
    out = _add(_member(g.SUBSIDIARY, holding=9_000, cost=2_80_000, steps=steps))
    assert out.total(g.GOODWILL) == 2_80_000 - 2_61_000 and out.total(g.MINORITY) == 40_000
    assert out.minority_profit_paise == 6_000 + 3_000
    # What the group counts: 80% of all since control, 1,20,000, and 10% of the 30,000 since it bought more.
    assert out.reserves[g.SHARE_SINCE_CONTROL] == 96_000 + 3_000


def test_shares_sold_take_out_what_was_counted_on_them():
    """80% from 1-4-2024, of which a quarter is sold on 1-10-2025, when it was worth 3,70,000: the group had counted 80% of 90,000 and a quarter of that is 18,000."""
    steps = _held(8_000, [Change("2025-10-01", -2_000, 3_70_000, 30_000)])
    assert (steps.bps, steps.share_at_purchase_paise, steps.sold_share_paise) == (6_000, 1_68_000, 18_000)
    out = _add(_member(g.SUBSIDIARY, holding=6_000, cost=1_80_000, steps=steps))
    assert out.total(OTHER_INCOME) == -18_000 and out.minority_profit_paise == 6_000 + 12_000 and out.total(g.MINORITY) == 1_60_000
    # The group's reserves move by the owners' part of the profit, 42,000, less what was counted on the shares sold. 80% of the 60,000 of before is where they began.
    assert out.reserves[g.SHARE_SINCE_CONTROL] - 48_000 == 42_000 - 18_000


def test_shares_bought_before_control_stand_at_what_the_company_was_worth_then():
    """AS 21, paragraph 15: 10% on 1-4-2022 at 1,50,000, and control with 70% in all from 1-4-2024 at 2,80,000."""
    steps = _held(7_000, [Change("2022-04-01", 1_000, 1_50_000)])
    assert steps.share_at_purchase_paise == 15_000 + 1_68_000 and steps.periods == ((60_000, 7_000),)


def test_a_change_after_the_year_is_not_in_it_and_one_before_it_moves_no_profit_of_it():
    assert _held(8_000, [Change("2026-10-01", 1_000, 1, 1)]).bps == 8_000
    earlier = _held(8_000, [Change("2024-10-01", -2_000, 3_00_000, 9_999)])
    assert earlier.sold_share_paise == 0 and earlier.periods == ((60_000, 6_000),) and earlier.share_at_purchase_paise == 1_68_000


def test_a_preference_dividend_runs_by_the_day_between_two_holdings():
    first, second = _held(8_000, [Change("2025-10-01", 1_000, 3_70_000, 30_000)], preference_dividend=364).periods
    assert (first, second) == ((30_000 - 183, 8_000), (30_000 - 181, 9_000)) and _held(8_000, [], preference_dividend=364).periods == ((59_636, 8_000),)


@pytest.mark.parametrize("steps, words", [
    ([Change("2025-10-01", 1), Change("2025-10-01", 2)], "on the same day"), ([Change("2024-04-01", 1)], "the day control began"), ([Change("2023-04-01", -1)], "only the shares bought"),
    ([Change("2023-04-01", 8_000)], "leaves none"), ([Change("2025-10-01", 2_001)], "more than the whole"), ([Change("2025-10-01", -8_000)], "Record the day it ended")])
def test_steps_that_cannot_have_been_are_refused_in_words(steps, words):
    assert words in what_is_wrong(8_000, "2024-04-01", steps)


def test_what_is_held_on_a_day():
    steps = [Change("2023-04-01", 1_000), Change("2025-10-01", -2_000)]
    assert what_is_wrong(8_000, "2024-04-01", steps) == ""
    assert [bps_on(8_000, "2024-04-01", steps, day) for day in ("2024-04-01", "2025-09-30", "2025-10-01")] == [8_000, 8_000, 6_000]


# ── what must hold of every group ───────────────────────────────────────────

amounts = st.integers(min_value=0, max_value=10**12)


@st.composite
def _any(draw, key):
    sheet = {c: draw(amounts) for c in (PPE, CASH, STOCK, OWED, CAPITAL)}
    sheet[RESERVES] = sheet[PPE] + sheet[CASH] + sheet[STOCK] - sheet[OWED] - sheet[CAPITAL]
    own = Figures(sheet, {SALES: draw(amounts), COSTS: draw(amounts)})
    rupees = in_rupees(InOwnCurrency(own, capital_at_control=draw(amounts), reserves_at_control=draw(st.integers(min_value=-10**11, max_value=10**12))))
    kind = draw(st.sampled_from((g.SUBSIDIARY, g.ASSOCIATE, g.JOINT_VENTURE)))
    holding = draw(st.integers(min_value=2, max_value=g.WHOLE - 1))
    member = g.Member(key, key, kind, holding, rupees, investment_paise=draw(amounts), ended=draw(st.booleans()), absorbed_before_paise=draw(amounts) if kind != g.JOINT_VENTURE else 0)
    if kind == g.JOINT_VENTURE or not draw(st.booleans()):
        return member
    step = Change("2025-10-01", draw(st.integers(min_value=1 - holding, max_value=g.WHOLE - holding).filter(bool)), draw(amounts), draw(amounts))
    steps = held(at_control_bps=holding, ordinary_at_control=rupees.equity_at_control_paise, control_from="2024-04-01", changes=[step], first=START, last=END, profit=rupees.profit_paise)
    return replace(member, holding_bps=steps.bps, steps=steps)


@settings(max_examples=150, deadline=None)
@given(a=_any("a"), b=_any("b"), amount=st.integers(min_value=1, max_value=10**10))
def test_every_such_group_balances_and_its_parts_add_up(a, b, amount):
    out = g.consolidate(PARENT, [a, b], [g.Adjustment(g.ASSOCIATES_PROFIT, g.EQUITY_METHOD, amount), g.Adjustment(SALES, COSTS, amount)])
    assert out.out_of_balance_paise == 0 and sum(out.reserves.values()) == out.total(RESERVES)
    assert out.owners_profit_paise + out.minority_profit_paise == out.profit_paise and out.total(CAPITAL) == PARENT.balance_sheet[CAPITAL]
    for column in ("parent", "a", "b", "adjustments"):
        side = {line: by_column.get(column, 0) for line, by_column in out.balance_sheet.items()}
        if any(m.key == column and m.kind == g.ASSOCIATE for m in (a, b)):
            assert side.get(g.EQUITY_METHOD, 0) >= 0 and not any(v for line, v in side.items() if line != g.EQUITY_METHOD)
            continue
        own = total_assets(side) + side.get(g.GOODWILL, 0) - equity(side) - side.get(g.MINORITY, 0) - sum(side.get(c, 0) for c in OUTSIDE_LIABILITIES)
        assert own == 0 or column == "adjustments"

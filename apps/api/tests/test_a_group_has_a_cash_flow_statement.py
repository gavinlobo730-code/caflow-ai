"""The group's cash flow statement (AS 3, AS 21 paragraph 6): each company's own added up, what went between them taken out, and a company bought or sold put apart
(POST-A-982). Worked by hand, in rupees.

The Institute's chapters work no consolidated cash flow statement, which `docs/compliance/published-examples.md` says; the checks here are the standard's own: every line is
followed to the company it came from, and the cash at the end is what the group's balance sheet has (paragraph 42).
"""
from __future__ import annotations

from decimal import Decimal

import pytest

from domain.consolidation import cash as c
from domain.consolidation import group as g
from domain.consolidation.figures import Figures
from domain.consolidation.statement import cash_flow_statement
from domain.consolidation.translation import InOwnCurrency, in_rupees

CASH, STOCK, INVESTMENTS, PPE = "Cash and cash equivalents", "Inventories", "Non-current investments", "Property, Plant and Equipment"
CAPITAL, RESERVES, LOANS = "Share capital", "Reserves and surplus", "Long-term borrowings"
SALES, COSTS, OTHER_INCOME, WEAR = "Revenue from operations", "Other expenses", "Other income", c.DEPRECIATION

#: The parent began with 5,00,000, earned 2,00,000 after 30,000 of depreciation, bought a machine for 1,00,000, lent nothing, took a loan of 50,000 and paid 10,000 of interest.
PARENT = Figures({CASH: 6_70_000, INVESTMENTS: 1_00_000, PPE: 70_000, CAPITAL: 5_90_000, RESERVES: 2_00_000, LOANS: 50_000}, {SALES: 5_00_000, COSTS: 2_70_000, WEAR: 30_000})
PARENTS_CASH = c.CashFlow(operating=2_30_000, investing={c.FIXED_ASSETS: -1_00_000}, financing={c.BORROWINGS: 50_000, c.INTEREST_PAID: -10_000}, opening=5_00_000, closing=6_70_000,
                          working_capital=-10_000, income_tax=-5_000)
#: The other company began with 1,00,000 and ended with 1,60,000, all of it earned.
OTHER = Figures({CASH: 1_60_000, CAPITAL: 1_00_000, RESERVES: 60_000}, {SALES: 90_000, COSTS: 30_000})
OTHERS_CASH = c.CashFlow(operating=60_000, opening=1_00_000, closing=1_60_000)


def _company(kind=g.SUBSIDIARY, holding=10_000, figures=OTHER, **kw) -> g.Member:
    return g.Member("s", "Sharda Tools", kind, holding, in_rupees(InOwnCurrency(figures, capital_at_control=1_00_000)), investment_paise=1_00_000, **kw)


def _group(member=None, flow=OTHERS_CASH, *, adjustments=(), between=(), parents=PARENTS_CASH, **bought) -> tuple[c.GroupCash, dict]:
    member = member or _company()
    result = g.consolidate(PARENT, [member], list(adjustments))
    out = c.group_cash(parents, [c.MemberCash(member, flow, **bought)] if member.kind != g.ASSOCIATE else [], result, adjustments=adjustments, between=between)
    assert out.out_by == 0
    said = cash_flow_statement(out, prior=None, parent_name="Mehta", members=[member])
    rows = {r["label"]: r["amounts"] for s in said["sections"] for r in (*s["rows"], s["total"])} | {r["label"]: r["amounts"] for r in said["results"]}
    return out, rows


def test_the_companies_own_cash_is_added_line_by_line_and_ties_to_the_balance_sheet():
    out, rows = _group()
    assert rows["Cash from operating activities"] == {"parent": 2_30_000, "s": 60_000, "adjustments": 0, "total": 2_90_000}
    assert rows["Profit for the year"]["total"] == 2_60_000 and rows[WEAR]["total"] == 30_000 and rows[c.WORKING_LINE]["total"] == -10_000
    assert rows[c.OTHER_LINE]["total"] == 2_90_000 - 2_60_000 - 30_000 + 10_000, "the interest shown under financing"
    assert rows[c.FIXED_ASSETS]["total"] == -1_00_000 and rows["Cash from financing activities"]["total"] == 40_000
    assert rows["Cash and cash equivalents at the beginning"]["total"] == 6_00_000 and rows["Cash and cash equivalents at the end"]["total"] == 8_30_000 == out.on_the_balance_sheet
    assert "Loans and other long-term assets" not in rows, "a line nobody has anything on is not shown"


def test_income_tax_paid_is_said_apart_inside_operating():
    result = g.consolidate(PARENT, [_company()], [])
    out = c.group_cash(PARENTS_CASH, [c.MemberCash(_company(), OTHERS_CASH)], result, adjustments=(), between=())
    assert cash_flow_statement(out, prior=None, parent_name="M", members=[_company()])["income_tax_paid"]["amounts"]["total"] == -5_000


def test_what_one_company_paid_another_is_taken_out_of_both_lines():
    """The subsidiary paid its parent a dividend of 20,000: investing for one, financing for the other."""
    subs = c.CashFlow(operating=60_000, financing={c.TO_OWNERS: -20_000}, opening=1_00_000, closing=1_40_000)
    parents = c.CashFlow(**{**vars(PARENTS_CASH), "operating": 2_10_000, "investing": {c.FIXED_ASSETS: -1_00_000, c.INCOME_RECEIVED: 20_000}})
    _, rows = _group(flow=subs, parents=parents, between=[g.Adjustment(c.INCOME_RECEIVED, c.TO_OWNERS, 20_000)])
    assert c.INCOME_RECEIVED in rows and rows[c.INCOME_RECEIVED] == {"parent": 20_000, "s": 0, "adjustments": -20_000, "total": 0}
    assert rows[c.TO_OWNERS]["total"] == 0


def test_a_profit_taken_out_of_the_stock_is_undone_in_the_working_capital_and_any_other_in_the_other_items():
    plain = _group()[1]
    unsold = g.Adjustment(COSTS, STOCK, 7_000)
    _, rows = _group(adjustments=[unsold])
    assert rows["Profit for the year"]["total"] == 2_53_000 and rows[c.WORKING_LINE]["total"] == -10_000 + 7_000
    assert rows["Cash from operating activities"] == plain["Cash from operating activities"], "no cash moved"
    dividend = g.Adjustment(OTHER_INCOME, RESERVES, 7_000)
    _, rows = _group(adjustments=[dividend])
    assert rows[c.WORKING_LINE]["total"] == -10_000 and rows[c.OTHER_LINE]["total"] == plain[c.OTHER_LINE]["total"] + 7_000


def test_a_company_bought_in_the_year_is_its_price_less_the_cash_it_had():
    parents = c.CashFlow(**{**vars(PARENTS_CASH), "operating": 3_30_000, "investing": {c.FIXED_ASSETS: -1_00_000, c.INVESTMENTS: -1_00_000}})
    _, rows = _group(parents=parents, came_in=True, paid_paise=1_00_000)
    assert c.BOUGHT not in rows and rows[c.INVESTMENTS]["total"] == 0                               # paid 1,00,000 for a company with 1,00,000 in the bank
    _, rows = _group(parents=parents, came_in=True, paid_paise=90_000)
    assert rows[c.BOUGHT]["total"] == 10_000 and rows[c.INVESTMENTS]["total"] == -10_000
    assert rows["Cash and cash equivalents at the beginning"]["total"] == 5_00_000, "what it had then is not the group's opening cash"


def test_a_company_sold_in_the_year_is_what_was_got_less_the_cash_it_had():
    parents = c.CashFlow(**{**vars(PARENTS_CASH), "operating": 50_000, "investing": {c.FIXED_ASSETS: -1_00_000, c.INVESTMENTS: 1_80_000}})
    _, rows = _group(_company(ended=True), parents=parents, got_paise=1_80_000)
    assert rows[c.SOLD]["total"] == 20_000 and rows[c.INVESTMENTS]["total"] == 0
    assert rows["Cash and cash equivalents at the end"]["total"] == 6_70_000, "its cash went with it"
    assert c.BOUGHT not in rows


def test_a_jointly_controlled_companys_cash_is_in_at_the_clients_share():
    half = Figures({CASH: 1_60_001, CAPITAL: 1_00_000, RESERVES: 60_001}, {SALES: 90_001, COSTS: 30_000})
    flow = c.CashFlow(operating=40_001, financing={c.BORROWINGS: 20_000}, opening=1_00_000, closing=1_60_001)
    out, rows = _group(_company(g.JOINT_VENTURE, 5_000, half), flow)
    assert rows["Cash and cash equivalents at the end"]["s"] == 80_001 and rows[c.BORROWINGS]["s"] == 10_000 and rows["Cash from operating activities"]["s"] == 20_001
    assert sum(out.closing.values()) == out.on_the_balance_sheet


def test_an_associate_has_no_cash_in_it_and_no_column():
    associate = _company(g.ASSOCIATE, 3_000)
    result = g.consolidate(PARENT, [associate], [])
    out = c.group_cash(PARENTS_CASH, [], result, adjustments=(), between=())
    said = cash_flow_statement(out, prior=out, parent_name="Mehta", members=[associate])
    assert [col["key"] for col in said["columns"]] == ["parent", "adjustments", "total"]
    first = said["sections"][0]["rows"][0]
    assert first["label"] == c.PROFIT_LINE and first["amounts"]["total"] == 2_00_000 == first["before_paise"], "before its share of the associate's profit"


def test_a_company_abroad_is_at_the_average_rate_and_the_rest_is_the_effect_of_exchange_rates():
    own = c.CashFlow(operating=300_00, investing={c.FIXED_ASSETS: -100_00}, opening=1_000_00, closing=1_200_00, working_capital=-50_00)
    flow = c.in_rupees(own, minor_unit=2, average=Decimal(82), opening=Decimal(80), closing=Decimal(85))
    assert (flow.operating, flow.investing[c.FIXED_ASSETS], flow.working_capital) == (300_00 * 82, -100_00 * 82, -50_00 * 82)
    assert flow.opening == 1_000_00 * 80 and flow.closing == 1_200_00 * 85 and flow.exchange == 1_200_00 * 85 - 1_000_00 * 80 - 200_00 * 82 and flow.out_by == 0


@pytest.mark.parametrize("activity, caption, funds, equity, line", [
    ("investing", PPE, False, False, c.FIXED_ASSETS), ("investing", "Capital work-in-progress", False, False, c.FIXED_ASSETS), ("investing", "Current investments", False, False, c.INVESTMENTS),
    ("investing", "Long-term loans and advances", False, False, c.LOANS), ("investing", OTHER_INCOME, True, False, c.INCOME_RECEIVED), ("financing", CAPITAL, False, True, c.SHARES),
    ("financing", RESERVES, False, True, c.TO_OWNERS), ("financing", LOANS, False, False, c.BORROWINGS), ("financing", "Finance costs", True, False, c.INTEREST_PAID),
    ("financing", "Share application money pending allotment", False, False, c.SHARES)])
def test_a_ledger_of_the_clients_own_statement_has_one_line_of_the_groups(activity, caption, funds, equity, line):
    assert c.line_of_an_account(activity=activity, caption=caption, is_funds=funds, is_equity=equity) == line


@pytest.mark.parametrize("debit, credit, amount, words", [
    (SALES, c.OPERATING, 1, "not a line of the cash flow statement"), (c.OPERATING, c.OPERATING, 1, "already nil"), (c.LOANS, c.BORROWINGS, 0, "above nil"), (c.LOANS, c.BORROWINGS, 1, None)])
def test_an_amount_between_two_companies_is_between_two_lines_of_the_cash_flow_statement(debit, credit, amount, words):
    said = c.bad_movement(g.Adjustment(debit, credit, amount))
    assert said is None if words is None else words in said


def test_the_lines_cover_every_caption_an_adjustment_may_name_once():
    assert len(set(c.CASH_LINES)) == len(c.CASH_LINES) == 9 and not {c.BOUGHT, c.SOLD} & set(c.CASH_LINES)

"""Part A of the return from the heads a CA gives the accounts (POST-A-343): each box is the sum of its accounts, an account with no head is named, the opening stock,
the purchases and the closing stock are worked from the stock at the two ends of the year, and the boxes come to the statements' profit to the paisa."""
from __future__ import annotations

from hypothesis import given, settings
from hypothesis import strategies as st

from domain.income_tax import books_profit_loss as filled
from domain.income_tax import books_schedules as books
from domain.income_tax import itr_heads as heads
from tests.test_the_books_schedules_place_every_line_once import FORMS, _statements

Stock = filled.Stock
_INCOME, _EXPENSE = books.PL_INCOME_LINES, books.PL_EXPENSE_LINES + books.PL_EXCEPTIONAL_LINES


def account(name, line, rupees, head=None):
    return {"account_id": name, "name": name, "schedule_line": line, "balance_paise": round(rupees * 100), "itr_head": head}


def statements_of(accounts, current_tax=0):
    """Statements whose lines are the sums of these accounts, as the year-end engine makes them."""
    total = dict.fromkeys(_INCOME + _EXPENSE, 0)
    for a in accounts:
        total[a["schedule_line"]] += a["balance_paise"]
    st_ = _statements()
    income, expense = sum(total[k] for k in _INCOME), sum(total[k] for k in books.PL_EXPENSE_LINES)
    before = income - expense - total["exceptional_items"]
    st_["profit_loss"] = {"income": {k: total[k] for k in _INCOME}, "expenses": {k: total[k] for k in books.PL_EXPENSE_LINES}, "exceptional_items_paise": total["exceptional_items"],
                          "current_tax_paise": current_tax, "deferred_tax_paise": 0, "profit_before_tax_paise": before, "profit_after_tax_paise": before - current_tax}
    return st_


def fill(accounts, stock=None, form="ITR-6", current_tax=0):
    st_ = statements_of(accounts, current_tax)
    pl = filled.profit_loss(form, st_, accounts, stock)
    whole = books.assemble(form=form, assessment_year="2026-27", financial_year="2025-26", statements=st_, by_head=pl)
    checks = {c["name"]: c for c in whole["tie_out"]["checks"]}
    assert checks["profit_loss_lines_placed_once"]["difference_paise"] == 0 and checks["profit_from_the_boxes"]["difference_paise"] == 0
    return pl


def boxes(pl):
    """Every box with a figure, by the last two names of its path."""
    out = {}
    for s in pl["slots"]:
        for b in [s, *s["parts"]]:
            out[b["json_path"].split(".", 2)[2]] = b["amount_paise"] / 100
    return out


# ---- a trader ---------------------------------------------------------------------------------------------------------------------------------

TRADER = [account("Sales", "revenue_from_operations", 10_00_000, "sale_of_goods"), account("Delivery charges", "revenue_from_operations", 20_000, "sale_of_services"),
          account("Cost of Goods Sold", "cost_of_materials_consumed", 6_00_000, "cost_of_goods_sold"), account("Rent", "other_expenses", 90_000, "rents"),
          account("Audit", "other_expenses", 25_000, "audit_fee"), account("Courier", "other_expenses", 4_000, "other_expense_by_nature"),
          account("Tea", "other_expenses", 1_000), account("Salaries", "employee_benefit_expense", 1_20_000, "salaries_and_wages"),
          account("Bank interest", "other_income", 5_000, "interest_income"), account("Exchange loss", "finance_costs", 2_000, "exchange_fluctuation")]


def test_each_box_of_a_trader_is_the_sum_of_its_accounts_and_the_stock_is_worked():
    pl = fill(TRADER, Stock(opening_finished=1_50_000_00, closing_finished=2_00_000_00))
    b = boxes(pl)
    assert b["TradingAccount.SaleOfGoods"] == 10_00_000 and b["TradingAccount.SaleOfServices"] == 20_000 and b["TradingAccount.SalesGrossReceiptsTotal"] == 10_20_000
    # 6,00,000 of goods sold, with 1,50,000 at the start and 2,00,000 at the end: 6,50,000 was bought.
    assert (b["TradingAccount.OpngStckOfFinishedStcks"], b["TradingAccount.Purchases"], b["TradingAccount.ClsngStckOfFinishedStcks"]) == (1_50_000, 6_50_000, 2_00_000)
    debit = "PARTA_PL.DebitsToPL.DebitPlAcnt."
    assert b[debit + "RentExpdr"] == 90_000 and b[debit + "AuditFee"] == 25_000 and b[debit + "EmployeeComp.TotEmployeeComp"] == b[debit + "EmployeeComp.SalsWages"] == 1_20_000
    assert b["PARTA_PL.CreditsToPL.OthIncome.ProfitOnCurrFluct"] == -2_000 and b["PARTA_PL.CreditsToPL.OthIncome.TotOthIncome"] == 3_000
    gross = next(c for c in pl["checks"] if "Gross profit" in c["label"])
    assert gross["amount_paise"] == 4_20_000_00 and "so far" in gross["label"]


def test_an_account_with_no_head_is_named_and_not_dropped():
    pl = fill(TRADER, Stock(opening_finished=1_50_000_00, closing_finished=2_00_000_00))
    [left] = [u for u in pl["unplaced"] if u["amount_paise"]]
    assert left["line"] == "other_expenses" and left["accounts"] == [{"account_id": "Tea", "name": "Tea", "amount_paise": 1_000_00}] and "in the list above" in left["question"]


def test_an_account_left_in_the_total_of_its_line_is_named_beside_it():
    pl = fill([*TRADER, account("Scrap", "other_income", 700)], Stock(opening_finished=1_50_000_00, closing_finished=2_00_000_00))
    other = next(s for s in pl["slots"] if s["key"] == "other_income")
    assert other["amount_paise"] == 3_700_00 and other["not_split_paise"] == 700_00 and other["question"].startswith("Scrap has no head of the return yet")
    assert "no head" not in next(s for s in pl["slots"] if s["key"] == "employee_benefit_expense")["question"]


def test_a_row_the_form_takes_by_name_carries_the_accounts_own_names():
    pl = fill(TRADER, Stock(opening_finished=1_50_000_00, closing_finished=2_00_000_00))
    row = next(s for s in pl["slots"] if s["key"] == "other_expense_by_nature")
    assert row["role"] == "named_list" and row["named_by"] == ["ExpenseNature", "Amount"] and [ln["label"] for ln in row["lines"]] == ["Courier"]


def test_with_no_head_recorded_nothing_moves():
    bare = [{**a, "itr_head": None} for a in TRADER]
    st_ = statements_of(bare)
    was, now = books.profit_loss("ITR-6", st_), filled.profit_loss("ITR-6", st_, bare, None)
    assert [(s["key"], s["amount_paise"], s["not_split_paise"]) for s in now["slots"]] == [(s["key"], s["amount_paise"], s["not_split_paise"]) for s in was["slots"]] or \
        {s["key"]: (s["amount_paise"], s["not_split_paise"]) for s in now["slots"]} == {s["key"]: (s["amount_paise"], s["not_split_paise"]) for s in was["slots"]}
    assert {u["line"]: u["amount_paise"] for u in now["unplaced"]} == {u["line"]: u["amount_paise"] for u in was["unplaced"]}


def test_goods_that_left_some_other_way_withhold_the_three_figures():
    pl = fill(TRADER, Stock(opening_finished=9_00_000_00, closing_finished=1_00_000_00))
    assert "TradingAccount.Purchases" not in boxes(pl) and any("below nil" in g for g in pl["gaps"])
    assert next(u for u in pl["unplaced"] if u["line"] == "cost_of_materials_consumed")["accounts"][0]["name"] == "Cost of Goods Sold"


def test_stock_in_the_books_with_no_cost_of_goods_account_is_said():
    pl = fill([a for a in TRADER if a["name"] != "Cost of Goods Sold"], Stock(opening_finished=1_00, closing_finished=1_00))
    assert any("no account is marked as the cost of goods sold" in g for g in pl["gaps"])


# ---- a client that makes goods -----------------------------------------------------------------------------------------------------------------

MAKER = [account("Sales", "revenue_from_operations", 12_00_000, "sale_of_goods"), account("Cost of Goods Sold", "cost_of_materials_consumed", 7_00_000, "cost_of_goods_sold"),
         # Wages of 1,80,000 were paid and runs took 1,50,000 of them into the goods.
         account("Wages", "employee_benefit_expense", 30_000, "direct_wages"), account("Factory power", "other_expenses", 40_000, "factory_fuel_and_power")]
MAKING = Stock(opening_finished=80_000_00, closing_finished=1_10_000_00, opening_material=60_000_00, closing_material=90_000_00, opening_in_process=10_000_00, closing_in_process=5_000_00,
               material_used=5_00_000_00, taken_in={"Wages": 1_50_000_00}, makes_goods=True)


def test_a_maker_has_a_manufacturing_account_and_the_wages_its_runs_took_are_put_back():
    pl = fill(MAKER, MAKING)
    b, m = boxes(pl), "ManufacturingAccount.OpeningInventory."
    assert (b[m + "OpngStckRawMat"], b[m + "Purchases"], b["ManufacturingAccount.ClosingStock.ClsngStckRawMaterial"]) == (60_000, 5_30_000, 90_000)
    assert b[m + "DirectWages"] == 1_80_000 and b[m + "FactoryFuelAndPower"] == 40_000
    made = next(c for c in pl["checks"] if c["label"] == "Cost of goods produced")["amount_paise"]
    # 60,000 + 10,000 + 5,30,000 + 1,80,000 + 40,000 less 90,000 and 5,000.
    assert made == 7_25_000_00
    assert b["TradingAccount.Purchases"] == 7_00_000 + (1_10_000 + 90_000 + 5_000) - (80_000 + 60_000 + 10_000) - 1_50_000 - 5_30_000
    assert next(c for c in pl["checks"] if c["label"] == "Gross profit")["amount_paise"] == (12_00_000 - 7_00_000 - 30_000 - 40_000) * 100


def test_a_cost_runs_took_in_with_no_factory_head_is_asked_for_by_name():
    pl = fill([{**a, "itr_head": "salaries_and_wages"} if a["name"] == "Wages" else a for a in MAKER], MAKING)
    assert "TradingAccount.Purchases" not in boxes(pl) and any("from Wages" in g and "manufacturing account" in g for g in pl["gaps"])


def test_a_reason_the_stock_cannot_be_read_is_the_reason_given():
    assert any("Record what the business is." in g for g in fill(TRADER, Stock(withheld="Record what the business is."))["gaps"])


# ---- every form, any books --------------------------------------------------------------------------------------------------------------------

_SIDES = {heads.INCOME: _INCOME + ("exceptional_items",), heads.EXPENSE: _EXPENSE, heads.EITHER: _INCOME + _EXPENSE}


@st.composite
def _ledger(draw):
    form = draw(st.sampled_from(FORMS))
    keys = sorted({h.key for h in heads.HEADS})
    out = []
    for n in range(draw(st.integers(1, 14))):
        key = draw(st.one_of(st.none(), st.sampled_from(keys)))
        side = next(h.side for h in heads.HEADS if h.key == key) if key else heads.EITHER
        line = draw(st.sampled_from(_SIDES[side]))
        out.append({**account(f"a{n}", line, 0, key), "balance_paise": draw(st.integers(-10**9, 10**10))})
    stock = Stock(*[draw(st.integers(0, 10**9)) for _ in range(7)], taken_in={a["account_id"]: draw(st.integers(0, 10**7)) for a in out if draw(st.booleans())}, makes_goods=draw(st.booleans()))
    return form, out, draw(st.sampled_from([None, stock])), draw(st.integers(0, 10**8))


@settings(max_examples=250, deadline=None)
@given(_ledger())
def test_whatever_the_books_and_the_heads_every_rupee_is_placed_once_and_the_boxes_come_to_the_profit(ledger):
    form, accounts, stock, tax = ledger
    pl = fill(accounts, stock, form, tax)          # `fill` holds both tie-outs
    placed = [ln["account_id"] for s in pl["slots"] for ln in s["lines"] if ln.get("account_id")]
    named = [a["account_id"] for u in pl["unplaced"] for a in u["accounts"]]
    assert len(placed) == len(set(placed)) and not set(placed) & set(named)

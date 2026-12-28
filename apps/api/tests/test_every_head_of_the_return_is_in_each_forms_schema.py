"""Every box of the return's trading, manufacturing and profit and loss accounts is a head an account can be, a figure the form works out, or said why not (POST-A-343).

The heads are a table (`domain/income_tax/itr_heads`) and the boxes are the Department's schemas, which change each year. This reads the three schemas and leaves no box
unspoken for, so a box added or renamed fails here and is not silently left empty on a client's return.
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from domain.income_tax import itr_heads as heads
from domain.income_tax import itr_schema

FORMS = ("ITR-3", "ITR-5", "ITR-6")
SCHEMAS = Path(itr_schema.__file__).parent / "schemas"
ACCOUNTS = ("ManufacturingAccount", "TradingAccount", "PARTA_PL")

#: Figures the form adds up or carries across, in every form.
WORKED_OUT = {
    "ManufacturingAccount.OpeningInventory.OpngInvntryTotal", "ManufacturingAccount.OpeningInventory.DirectExpenses", "ManufacturingAccount.OpeningInventory.TotalFactoryOverheads",
    "ManufacturingAccount.OpeningInventory.TotalDebtsManfctrngAcc", "ManufacturingAccount.ClosingStock.ClsngStckTotal", "ManufacturingAccount.CostOfGoodsPrdcd",
    "TradingAccount.OperatingRevenueTotal", "TradingAccount.SalesGrossReceiptsTotal", "TradingAccount.TotRevenueFrmOperations", "TradingAccount.TardingAccTotCred",
    "TradingAccount.DirectExpenses", "TradingAccount.DirectExpensesTotal", "TradingAccount.TotOthDirectExpenses", "TradingAccount.GoodsCostPrdcdFrmMA",
    "TradingAccount.GrossProfitFrmBusProf", "PARTA_PL.CreditsToPL.GrossProfitTrnsfFrmTrdAcc", "PARTA_PL.CreditsToPL.OthIncome.MiscOthIncome",
    "PARTA_PL.CreditsToPL.OthIncome.TotOthIncome", "PARTA_PL.CreditsToPL.TotCreditsToPL", "{debit}.EmployeeComp.TotEmployeeComp", "{debit}.Insurances.TotInsurances",
    "{debit}.CommissionExpdrDtls.Total", "{debit}.RoyalityDtls.Total", "{debit}.ProfessionalConstDtls.Total", "{debit}.RatesTaxesPays.ExciseCustomsVAT.TotExciseCustomsVAT",
    "{debit}.OtherExpenses", "{debit}.InterestExpdrtDtls.InterestExpdr", "{debit}.PBIDTA", "{debit}.PBT",
}
#: Filled from the stock at the two ends of the year (`books_profit_loss`), from no account's own balance.
FROM_THE_STOCK = {
    "ManufacturingAccount.OpeningInventory.OpngStckRawMat", "ManufacturingAccount.OpeningInventory.OpngStckWrkinPrgrs", "ManufacturingAccount.ClosingStock.ClsngStckRawMaterial",
    "ManufacturingAccount.ClosingStock.ClsngStckWrkInPrgrs", "TradingAccount.OpngStckOfFinishedStcks", "TradingAccount.ClsngStckOfFinishedStcks",
}
#: No account's balance answers these: (a prefix or a part of the name) -> why.
NOT_AN_ACCOUNTS = {
    "TradingAccount.ExciseCustomsVAT.": "the duty and tax received on sales, which the books hold as a liability and not as income",
    "TradingAccount.DutyTaxPay.": "the duty and tax paid on purchases, which the books hold as a credit and not as an expense",
    "TradingAccount.IntradayTradingTurnOver": "a turnover", "TradingAccount.TurnoverIntradayTrd": "a turnover", "TradingAccount.TurnoverFutureTrd": "a turnover",
    ".AnyCompPaidToNonRes": "yes or no", ".AmtPaidToNonRes": "who was paid",
    ".BadDebtDtls.BadDebtAmtDtls": "one debt at a time", ".BadDebtDtls.OthersPANNotAvlblDtl": "one debt at a time", ".BadDebtDtls.OthersAmtLt1Lakh": "one debt at a time",
    ".RatesTaxesPays.ExciseCustomsVAT.UnionExciseDuty": "a tax GST replaced", ".RatesTaxesPays.ExciseCustomsVAT.ServiceTax": "a tax GST replaced",
    ".RatesTaxesPays.ExciseCustomsVAT.VATorSaleTax": "a tax of goods outside GST, keyed by the CA",
    "GoodServiceTax": "GST paid to Government, which the books hold as a liability discharged and not as an expense",
    ".OthIncome.LiabilityWrittenBack": "not a row of the printed form", ".OthIncome.AmtofInterest": "not a row of the printed form", ".OthIncome.AmtofRem": "not a row of the printed form",
    ".InterestExpdrtDtls.ResPartners": "not a row of the printed form", ".InterestExpdrtDtls.ResOthers": "not a row of the printed form",
    "TaxProvAppr.": "tax, and what became of the profit after it", "PARTA_PL.SalRemrtnToPartnerFirm": "the presumptive part",
    "PARTA_PL.NatOfBus44": "the presumptive part", "PARTA_PL.PersumptiveInc44": "the presumptive part", "PARTA_PL.GoodsDtlsUs44AE": "the presumptive part",
    "PARTA_PL.TotalPrsumptvInc": "the presumptive part", "PARTA_PL.TotalNumOfMonths": "the presumptive part", "PARTA_PL.NoBooksOfAcc": "a client with no books",
    "PARTA_PL.NonResidentPL": "a non-resident's presumptive part", "PARTA_PL.TurnverFrmSpecActivity": "a speculative business, kept apart", "PARTA_PL.GrossProfit": "a speculative business, kept apart",
    "PARTA_PL.Expenditure": "a speculative business, kept apart", "PARTA_PL.NetIncomeFrmSpecActivity": "a speculative business, kept apart",
}


def _boxes(form: str) -> set[str]:
    """Every leaf of the three accounts, with the form's place for its debits written `{debit}`."""
    schema = json.loads(next(SCHEMAS.glob(f"{form.replace('-', '')}_*")).read_text(encoding="utf-8"))
    kinds, out = schema["definitions"], set()

    def walk(node: dict, path: str) -> None:
        while "$ref" in node:
            node = kinds[node["$ref"].split("/")[-1]]
        if node.get("properties"):
            for name, child in node["properties"].items():
                walk(child, f"{path}.{name}")
        else:
            out.add(path)
    for account in ACCOUNTS:
        walk(kinds[account], account)
    debits = heads.debits_of(form) + "."
    # ITR-5 and ITR-6 keep the tax provision beside the debits, not among them.
    return {("{debit}." + p[len(debits):]) if p.startswith(debits) else p for p in out}


@pytest.fixture(scope="module", params=FORMS)
def form(request):
    return request.param


def test_every_box_is_a_head_or_is_said_why_not(form):
    mine = {h.box for h in heads.HEADS if form in h.forms and h.box}
    left = {b for b in _boxes(form) - mine - WORKED_OUT - FROM_THE_STOCK if not any(why in b for why in NOT_AN_ACCOUNTS)}
    assert not left, f"{form} has boxes nobody has read: {sorted(left)}"


def test_every_head_and_every_total_is_a_box_of_the_form(form):
    boxes = _boxes(form)
    for h in heads.HEADS:
        if form not in h.forms or not h.box:
            continue
        assert h.box in boxes, (form, h.key, h.box)
        assert h.under is None or h.under in boxes, (form, h.key, h.under)
        assert h.named is None or h.named[2] in boxes, (form, h.key, h.named)


def test_a_box_named_as_a_list_is_one_with_those_two_columns(form):
    for h in heads.HEADS:
        if form in h.forms and h.named:
            rows = itr_schema.resolve(form, f"ITR.{form.replace('-', '')}.{heads.box_of(h, form)}")
            assert rows["type"] == "array", (form, h.key)
            assert set(h.named[:2]) == set(rows["items"]["properties"]) if "properties" in rows["items"] else True, (form, h.key)


def test_no_two_heads_fill_one_box_and_each_key_is_one_head_a_form(form):
    mine = [h for h in heads.HEADS if form in h.forms]
    assert len({h.key for h in mine}) == len(mine)
    boxes = [h.box for h in mine if h.box]
    assert len(set(boxes)) == len(boxes)


def test_the_words_are_the_printed_forms():
    """A few of each part, read against the notified forms' text: the row numbers and words are the form's and not this file's."""
    text = {f: next((Path(__file__).parents[3] / "docs/compliance/sources/income-tax").glob(f"itr-{f[-1]}-ay2026-27*.txt")).read_text(encoding="utf-8") for f in FORMS}
    for words in ("Freight outward", "Consumption of stores and spare parts", "Repairs to machinery", "Festival celebration expenses", "Factory general expenses", "Carriage inward",
                  "Sale of services", "Gross receipts from Profession", "Provision for bad and doubtful debts", "Leave travel benefits", "Agricultural income"):
        assert all(words in t for t in text.values()), words
    assert "Salary/Remuneration paid to Partners of the firm" in text["ITR-5"] and "Salary/Remuneration paid to Partners" not in text["ITR-6"]


def test_an_account_takes_only_a_head_of_its_own_side():
    assert heads.problem("rents", "Expense") is None and heads.problem("rent_income", "Income") is None
    assert "income account" in heads.problem("rents", "Income")
    assert "expense account" in heads.problem("sale_of_goods", "Expense")
    assert heads.problem("exchange_fluctuation", "Expense") is None and heads.problem("exchange_fluctuation", "Income") is None
    assert "Only an income or an expense account" in heads.problem("rents", "Asset")
    assert "tax on income" in heads.problem("other_rates_and_taxes", "Expense", "current_tax")
    assert "not a head" in heads.problem("Rents!", "Expense")


def test_a_suggestion_is_a_head_the_account_may_take_and_a_name_with_two_answers_gets_none():
    for key in {*heads._BY_KEY.values(), *heads._BY_NAME.values()}:
        assert key in heads.KEYS, key
    assert heads.suggested("Expense", "  Audit   Fees ", None) == "audit_fee"
    assert heads.suggested("Expense", "Cost of Goods Sold", "cogs") == "cost_of_goods_sold"
    for name, key in (("Sales Revenue", None), ("Travel & Conveyance", None), ("Contribution to Provident and Other Funds", "payroll_employer_contribution"), ("Professional Fees", "revenue")):
        assert heads.suggested("Income" if key == "revenue" or name.startswith("Sales") else "Expense", name, key) is None, name
    assert heads.suggested("Income", "Audit Fees", None) is None, "a CA's own fee income is not an audit fee paid"

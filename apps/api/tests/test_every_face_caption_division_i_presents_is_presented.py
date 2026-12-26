"""Every face caption Schedule III, Division I presents is a caption the engine presents (POST-A-595).

Read 18-12-2026 (IST) in the stored Schedule III, Part I and Part II: besides the captions the engine already had, the balance
sheet presents Other Long-term liabilities, Long-term provisions, Short-term provisions, Deferred tax assets (net), Long-term loans
and advances, Other non-current assets and Current investments, and the statement of profit and loss presents Purchases of
Stock-in-Trade and Changes in inventories of finished goods, work-in-progress and Stock-in-Trade. A balance on one of them is a line
of its own section, counted once in that section's total, in the ratio note's totals and on the year-end line the code already
declared.
"""
from __future__ import annotations

import pathlib
import re

import pytest

from domain.reporting import ratios
from domain.reporting import schedule_iii as s3
from domain.reporting.year_end_lines import schedule_line_for_account

SCHEDULE_III = (pathlib.Path(__file__).resolve().parents[3] / "docs" / "compliance" / "sources" / "companies-act"
                / "companies-act-2013-schedule-iii.txt")

ADDED_BS = {
    "Other Long-term liabilities": "III. Non-Current Liabilities",
    "Long-term provisions": "III. Non-Current Liabilities",
    "Short-term provisions": "IV. Current Liabilities",
    "Deferred tax assets (net)": "I. Non-Current Assets",
    "Long-term loans and advances": "I. Non-Current Assets",
    "Other non-current assets": "I. Non-Current Assets",
    "Current investments": "II. Current Assets",
    "Money received against share warrants": "I. Shareholders' Funds",
    "Share application money pending allotment": "II. Share Application Money Pending Allotment",
    "Intangible assets under development": "I. Non-Current Assets",
}
CHANGES = "Changes in inventories of finished goods, work-in-progress and Stock-in-Trade"
ADDED_PL = ("Purchases of Stock-in-Trade", CHANGES)
AMOUNT = 2_34_567_00


def _division_one() -> str:
    text = SCHEDULE_III.read_text(encoding="utf-8")
    return re.sub(r"\s+", " ", text[:text.index("Total expenses")])


@pytest.mark.parametrize("words", ["(c) Other Long-term liabilities", "(d) Long-term provisions", "(d) Short-term provisions",
                                   "(c) Deferred tax assets (net)", "(d) Long-term loans and advances",
                                   "(e) Other non-current assets", "(a) Current investments", "Purchases of Stock-in-Trade",
                                   "Changes in inventories of", "(c) Money received against share warrants",
                                   "(2) Share application money pending allotment", "(iv) Intangible assets under development"])
def test_each_added_caption_is_in_the_stored_text(words):
    assert words in _division_one()


def test_the_engine_presents_each_added_caption_on_its_own_statement():
    assert set(ADDED_BS) <= set(s3.BALANCE_SHEET_CAPTIONS)
    assert set(ADDED_PL) <= set(s3.PROFIT_LOSS_CAPTIONS)


@pytest.mark.parametrize("atype, subtype, caption", [
    ("Liability", "Provision for Gratuity", "Short-term provisions"),
    ("Liability", "Long-term Provision", "Long-term provisions"),
    ("Liability", "Other Long-term Liabilities", "Other Long-term liabilities"),
    ("Asset", "Deferred Tax Asset", "Deferred tax assets (net)"),
    ("Asset", "Current Investments", "Current investments"),
    ("Asset", "Non-current Investments", "Non-current investments"),
    ("Asset", "Investment", "Non-current investments"),
    ("Asset", "Long-term Loans and Advances", "Long-term loans and advances"),
    ("Asset", "Advance to Supplier", "Short-term loans and advances"),
    ("Asset", "Other Non-current Assets", "Other non-current assets"),
    ("Expense", "Purchase of Stock-in-Trade", "Purchases of Stock-in-Trade"),
    ("Expense", "Change in Inventories", CHANGES),
    ("Expense", "Purchase", "Cost of materials consumed"),
    ("Equity", "Share Warrants", "Money received against share warrants"),
    ("Liability", "Share Warrant Money", "Money received against share warrants"),
    ("Equity", "Share Application Money", "Share application money pending allotment"),
    ("Liability", "Share Application Money Pending Allotment", "Share application money pending allotment"),
    # Money to be given back is owed to the applicant and is not pending allotment.
    ("Liability", "Share Application Money due for refund", "Other current liabilities"),
    ("Equity", "Share Capital", "Share capital"),
    ("Asset", "Intangible Assets under Development", "Intangible assets under development"),
    ("Asset", "Software in progress", "Intangible assets under development"),
    ("Asset", "Capital Work in Progress", "Capital work-in-progress"),
    ("Asset", "Intangible Assets", "Intangible assets"),
])
def test_a_subtype_that_names_the_caption_reaches_it_and_a_bare_purchase_does_not_move(atype, subtype, caption):
    assert s3.classify(atype, subtype)[0] == caption


def _bs_with(caption: str, account_type: str) -> dict:
    line = {"account_name": "An account", "account_type": account_type, "account_subtype": None,
            "schedule_iii_caption": caption, "schedule_iii_basis": "mapping", "balance_paise": AMOUNT}
    side = "assets" if account_type == "Asset" else "liabilities"
    bs = {"assets": [], "liabilities": [], "equity": []}
    bs[side] = [{"label": side, "lines": [line]}]
    return bs


@pytest.mark.parametrize("caption, section", sorted(ADDED_BS.items()))
def test_a_balance_on_an_added_caption_is_a_line_of_its_section_and_in_its_total(caption, section):
    atype = "Asset" if "Assets" in section else "Liability"
    empty_pl = {"revenue": {"lines": []}, "operating_expenses": {"lines": []}, "cost_of_sales": {"lines": []}}
    doc = s3.build_schedule_iii(empty_pl, _bs_with(caption, atype), "2026-04-01", "2027-03-31")["balance_sheet"]
    sections = {sec["heading"]: sec for side in ("assets", "equity_and_liabilities") for sec in doc[side]}
    sec = sections[section]
    assert [ln["paise"] for ln in sec["lines"] if ln["label"] == caption] == [AMOUNT]
    assert sec["total_paise"] == AMOUNT
    total = doc["total_assets_paise"] if atype == "Asset" else doc["total_equity_liabilities_paise"]
    assert total == AMOUNT


@pytest.mark.parametrize("caption", ADDED_PL)
def test_an_added_expense_is_a_line_and_in_total_expenses(caption):
    pl = {"revenue": {"lines": []}, "cost_of_sales": {"lines": []}, "operating_expenses": {"lines": [{
        "account_name": "An expense", "account_type": "Expense", "account_subtype": None, "schedule_iii_caption": caption,
        "schedule_iii_basis": "mapping", "amount_paise": AMOUNT}]}}
    doc = s3.build_schedule_iii(pl, {"assets": [], "liabilities": [], "equity": []}, "2026-04-01", "2027-03-31")["profit_and_loss"]
    lines = {ln["label"]: ln["paise"] for sec in doc["expenses"] for ln in sec["lines"]}
    assert lines[caption] == AMOUNT
    assert doc["total_expenses_paise"] == AMOUNT and doc["profit_before_tax_paise"] == -AMOUNT


def test_the_ratio_note_counts_the_added_captions_in_its_totals():
    c = ratios.Components(inventories=10_00_000, trade_receivables=20_00_000, current_investments=5_00_000,
                          trade_payables=8_00_000, short_term_provisions=2_00_000, cost_of_materials=30_00_000,
                          purchases_stock_in_trade=12_00_000, changes_in_inventories=-3_00_000, revenue_from_operations=90_00_000)
    assert c.current_assets == 35_00_000
    assert c.current_liabilities == 10_00_000
    assert c.total_expenses == 39_00_000
    rows = {r["key"]: r for r in ratios.build(c)["ratios"]}
    inv = rows["inventory_turnover"]["numerator"]
    assert inv["paise"] == 39_00_000 and inv["label"].startswith("Cost of goods sold")
    pay = rows["payables_turnover"]["numerator"]
    assert pay["paise"] == 42_00_000 and "Purchases of Stock-in-Trade" in pay["label"]


def test_a_client_with_none_of_the_added_captions_reads_as_before():
    c = ratios.Components(inventories=10_00_000, cost_of_materials=30_00_000, trade_payables=6_00_000)
    rows = {r["key"]: r for r in ratios.build(c)["ratios"]}
    assert rows["inventory_turnover"]["numerator"] == {"label": "Cost of materials consumed", "paise": 30_00_000}
    assert rows["payables_turnover"]["numerator"]["label"].startswith("Cost of Materials Consumed (cash")


@pytest.mark.parametrize("caption, atype, code", [
    ("Other Long-term liabilities", "Liability", "other_long_term_liabilities"),
    ("Long-term provisions", "Liability", "long_term_provisions"),
    ("Short-term provisions", "Liability", "short_term_provisions"),
    ("Deferred tax assets (net)", "Asset", "deferred_tax_assets"),
    ("Long-term loans and advances", "Asset", "long_term_loans_and_advances"),
    ("Other non-current assets", "Asset", "other_non_current_assets"),
    ("Current investments", "Asset", "current_investments"),
    ("Purchases of Stock-in-Trade", "Expense", "purchases_of_stock_in_trade"),
    (CHANGES, "Expense", "changes_in_inventories"),
])
def test_a_mapped_account_reaches_the_year_end_line_the_code_already_declared(caption, atype, code):
    assert schedule_line_for_account(atype, None, caption) == code


# ── The independent review of 18-12-2026 (IST): what the first cut of the captions got wrong ─────────────────────────────────────

@pytest.mark.parametrize("subtype, caption", [
    (CHANGES, CHANGES),
    ("Changes in Inventories of Stock-in-Trade", CHANGES),
    ("Change in Stock-in-Trade", CHANGES),
    ("Change in stock", CHANGES),
    ("Purchase of Stock-in-Trade", "Purchases of Stock-in-Trade"),
    ("Purchases - Stock in Trade", "Purchases of Stock-in-Trade"),
    # Not a purchase: it does not say so, and it keeps the caption it had before the captions were added.
    ("Stock-in-Trade written off", "Other expenses"),
    ("Salary - Stock-in-Trade team", "Employee benefits expense"),
])
def test_the_inventory_change_is_asked_first_and_a_purchase_must_say_purchase(subtype, caption):
    assert s3.pl_bucket("Expense", subtype) == caption


@pytest.mark.parametrize("subtype", [
    "Non-current Investments", "Non–current Investments", "Non—current investments", "Non‑current investments",
    "Noncurrent Investments", "Non - current investments", "Long-term investments", "Investments",
])
def test_a_non_current_investment_stays_non_current_however_the_dash_is_typed(subtype):
    assert s3.bs_bucket("Asset", subtype) == "Non-current investments"


@pytest.mark.parametrize("subtype", ["Current Investments", "Current investments – mutual funds"])
def test_a_current_investment_is_current(subtype):
    assert s3.bs_bucket("Asset", subtype) == "Current investments"


@pytest.mark.parametrize("subtype, caption", [
    ("Provision for Gratuity", "Short-term provisions"),
    ("Long-term Provisions", "Long-term provisions"),
    ("Non-current Provisions", "Long-term provisions"),
    ("Non–current provision for leave encashment", "Long-term provisions"),
    # A borrowing the subtype names keeps the borrowing caption it always had, and "provisional" is not a provision.
    ("Provision for interest on term loan", "Long-term borrowings"),
    ("Provision - Debentures", "Long-term borrowings"),
    ("Provisional GST payable", "Other current liabilities"),
    ("Other Non-current Liabilities", "Other Long-term liabilities"),
])
def test_a_provision_is_the_word_and_non_current_means_long_term(subtype, caption):
    assert s3.bs_bucket("Liability", subtype) == caption


@pytest.mark.parametrize("subtype, caption", [
    ("Non-current loans and advances", "Long-term loans and advances"),
    ("Long-term Advances", "Long-term loans and advances"),
    ("Advances to suppliers", "Short-term loans and advances"),
])
def test_non_current_loans_and_advances_are_long_term(subtype, caption):
    assert s3.bs_bucket("Asset", subtype) == caption


def _statement(lines_by_side):
    return {side: [{"lines": lines}] for side, lines in lines_by_side.items()}


def test_a_balance_mapped_across_the_sheet_is_turned_and_the_statement_still_balances():
    """A Liability-typed Deferred Tax ledger holding a 20 debit, mapped by the CA to Deferred tax assets (net): before the fix the
    asset caption took -20 and the statement no longer balanced."""
    bs = _statement({
        "assets": [{"account_type": "Asset", "account_subtype": "Bank", "schedule_iii_caption": "Cash and cash equivalents",
                    "balance_paise": 100_00}],
        "liabilities": [{"account_type": "Liability", "account_subtype": "Deferred Tax", "schedule_iii_mapping":
                         "Deferred tax assets (net)", "schedule_iii_caption": "Deferred tax assets (net)", "balance_paise": -20_00}],
        "equity": [{"account_type": "Equity", "account_subtype": "Capital", "schedule_iii_caption": "Share capital",
                    "balance_paise": 120_00}],
    })
    empty_pl = {"revenue": {"lines": []}, "operating_expenses": {"lines": []}, "cost_of_sales": {"lines": []}}
    doc = s3.build_schedule_iii(empty_pl, bs, "2026-04-01", "2027-03-31")["balance_sheet"]
    lines = {ln["label"]: ln["paise"] for side in ("assets", "equity_and_liabilities") for sec in doc[side] for ln in sec["lines"]}
    assert lines["Deferred tax assets (net)"] == 20_00
    assert doc["total_assets_paise"] == doc["total_equity_liabilities_paise"] == 120_00


def test_an_asset_mapped_to_a_provision_is_turned_too():
    """An Asset-typed provision for doubtful debts (a credit, so -5 on the asset side) mapped to Short-term provisions."""
    bs_buckets, _ = s3.bucket_amounts({}, _statement({
        "assets": [{"account_type": "Asset", "schedule_iii_caption": "Short-term provisions", "balance_paise": -5_00}],
        "liabilities": [], "equity": []}))
    assert bs_buckets["Short-term provisions"] == 5_00


def test_every_balance_sheet_caption_is_on_one_side():
    assert s3.ASSET_CAPTIONS < set(s3.BALANCE_SHEET_CAPTIONS)
    others = set(s3.BALANCE_SHEET_CAPTIONS) - s3.ASSET_CAPTIONS
    assert others == {"Share capital", "Reserves and surplus", "Deferred tax liabilities (Net)", "Trade payables",
                      "Short-term borrowings", "Long-term borrowings", "Other current liabilities", "Other Long-term liabilities",
                      "Long-term provisions", "Short-term provisions", "Money received against share warrants",
                      "Share application money pending allotment"}


def test_the_return_on_investment_counts_current_investments_too():
    c = ratios.Components(long_term_investments=10_00_000_00, current_investments=10_00_000_00, investment_income=1_00_000_00)
    roi = {r["key"]: r for r in ratios.build(c)["ratios"]}["return_on_investment"]
    assert roi["denominator"]["paise"] == 20_00_000_00
    assert roi["value_bps"] == 500
    only_current = {r["key"]: r for r in ratios.build(ratios.Components(current_investments=10_00_000_00,
                                                                         investment_income=50_000_00))["ratios"]}
    assert only_current["return_on_investment"]["value_bps"] == 500


def test_the_trend_draws_the_goods_rows_only_where_a_year_holds_them():
    from domain.reporting import trend

    def doc(stock_purchases):
        pl = {"revenue": {"lines": []}, "cost_of_sales": {"lines": []}, "operating_expenses": {"lines": [{
            "account_name": "Goods", "account_type": "Expense", "schedule_iii_caption": "Purchases of Stock-in-Trade",
            "amount_paise": stock_purchases}]}}
        return trend.build([("2025-26", pl, {"assets": [], "liabilities": [], "equity": []})], ["2025-26"])

    with_goods = [r["label"] for r in doc(5_00_000)["profit_and_loss"]]
    assert "Purchases of Stock-in-Trade" in with_goods and CHANGES not in with_goods
    without = [r["label"] for r in doc(0)["profit_and_loss"]]
    assert "Purchases of Stock-in-Trade" not in without and CHANGES not in without


def test_the_year_end_tabs_keep_the_reclassified_lines():
    src = (pathlib.Path(__file__).resolve().parents[1] / "routers" / "year_end_statements.py").read_text(encoding="utf-8")
    block = src[src.index("_schedule_to_lines = {"):src.index("target_lines = ")]
    for tab, code in (("receivables", "long_term_loans_and_advances"), ("payables", "short_term_provisions"),
                      ("loans", "long_term_provisions"), ("loans", "other_long_term_liabilities")):
        row = re.search(rf'"{tab}":\s*\[([^\]]*)\]', block)
        assert row and f'"{code}"' in row.group(1), (tab, code)


def test_every_line_the_report_draws_is_named_by_its_caption():
    """The report's own lines carry the vocabulary's words, not a second spelling of them ("Fixed Assets — Tangible" was one, the last)."""
    doc = s3.build_schedule_iii({"revenue": {"lines": []}, "operating_expenses": {"lines": []}, "cost_of_sales": {"lines": []}},
                                {"assets": [], "liabilities": [], "equity": []}, "2026-04-01", "2027-03-31")
    drawn = [ln["label"] for part, sides in (("balance_sheet", ("equity_and_liabilities", "assets")), ("profit_and_loss", ("revenue", "expenses")))
             for side in sides for sec in doc[part][side] for ln in sec["lines"]]
    assert len(drawn) == len(set(drawn)), "a caption is drawn twice"
    assert set(drawn) == set(s3.BALANCE_SHEET_CAPTIONS) | (set(s3.PROFIT_LOSS_CAPTIONS) - {"Tax expense", "Exceptional items"})     # below the line, each

"""A company recorded as following Ind AS gets its balance sheet and statement of profit and loss in Schedule III Division II (POST-B-342).

The layout is `domain/reporting/ind_as`; which client-year gets it is `services/ind_as_service`. The captions are held to the stored text of
the Schedule, the totals to the year-end engine's own, and an account Division II splits is shown as not placed, never quietly put somewhere.
"""
from __future__ import annotations

import re
from pathlib import Path

import pytest
from fastapi import HTTPException

from domain.reporting import ind_as as m
from domain.reporting import year_end_lines as ye
from services import ind_as_service as svc

SCHEDULE = (Path(__file__).resolve().parents[3]
            / "docs/compliance/sources/companies-act/companies-act-2013-schedule-iii.txt").read_text(encoding="utf-8")


def _account(name: str, subtype: str = "", chosen=None, client_id="c1", code="1") -> dict:
    return {"id": name, "client_id": client_id, "account_code": code, "account_name": name, "account_subtype": subtype, "ind_as_line": chosen}


def _year(rows: list[tuple[str, str, int]], *, surplus: int = 0) -> dict:
    """The year-end engine's answer in the parts this layout reads: (account, year-end line, balance). `surplus` is on the reserves line and
    held by no account, as the engine's computed profit is."""
    def of(lines):
        out = dict.fromkeys(lines, 0)
        for _, line, paise in rows:
            if line in out:
                out[line] += paise
        return out
    funds, tax = of(ye.BS_EQUITY_LIABILITY_LINES), of(ye.PL_TAX_LINES)
    funds["reserves_and_surplus"] += surplus
    return {"balance_sheet": {"equity_and_liabilities": funds, "assets": of(ye.BS_ASSET_LINES)},
            "profit_loss": {"income": of(ye.PL_INCOME_LINES), "expenses": of(ye.PL_EXPENSE_LINES),
                            "exceptional_items_paise": of(ye.PL_EXCEPTIONAL_LINES)["exceptional_items"],
                            "current_tax_paise": tax["current_tax"], "deferred_tax_paise": tax["deferred_tax"]},
            "accounts": [{"account_id": a, "schedule_line": line, "balance_paise": paise} for a, line, paise in rows]}


def _build(rows, chart=(), surplus=0, prior=None, prior_surplus=0) -> dict:
    book = {a["id"]: a for a in chart}
    book = {**{name: _account(name) for name, _, _ in [*rows, *(prior or [])]}, **book}
    before = m.place_year(_year(prior, surplus=prior_surplus), book) if prior is not None else None
    return m.build(m.place_year(_year(rows, surplus=surplus), book), before, fy_start="2026-04-01", fy_end="2027-03-31",
                   prior_period={"fy_start": "2025-04-01", "fy_end": "2026-03-31"} if before else None)


def _lines(doc: dict, side: str) -> dict[str, int]:
    return {ln["code"]: ln["paise"] for sec in doc["balance_sheet"][side] for ln in sec["lines"]}


# ── the vocabulary ───────────────────────────────────────────────────────────

def _squeezed(text: str) -> str:
    return re.sub(r"[^a-z]", "", text.lower())


def test_every_caption_is_in_the_stored_text_of_division_ii():
    """Each caption is the Schedule's own words. The stored text breaks a caption over several lines and numbers it, so letters are compared."""
    division = _squeezed(SCHEDULE[SCHEDULE.index("[Division II"):])
    # The Schedule prints "Others (to be specified)" and "(iv) Bank balances other than (iii) above", which on a line of its own names nothing.
    said_differently = {"Financial Assets: Bank balances other than cash and cash equivalents": "bankbalancesotherthan"}
    for line in m.LINES:
        words = said_differently.get(line.caption) or _squeezed(line.caption.split(": ")[-1])
        assert words in division, line.caption


def test_the_sections_stand_in_the_order_the_schedule_prints_them():
    doc = _build([("Bank", "cash_and_bank", 10)], surplus=10)
    assert [s["heading"] for s in doc["balance_sheet"]["assets"]] == ["Non-current assets", "Current assets"]
    assert [s["heading"] for s in doc["balance_sheet"]["equity_and_liabilities"]] == ["Equity", "Non-current liabilities", "Current liabilities"]


def test_every_year_end_line_has_an_answer_and_every_code_is_used_once():
    every = [*ye.BS_EQUITY_LIABILITY_LINES, *ye.BS_ASSET_LINES, *ye.PL_INCOME_LINES, *ye.PL_EXPENSE_LINES, *ye.PL_EXCEPTIONAL_LINES, *ye.PL_TAX_LINES]
    assert set(m.SAME) == set(every)
    assert len(m.CODES) == len(m.LINES)
    # A line Division II splits has a section to wait in and a name to wait under.
    can_be_open = {line for line, same in m.SAME.items() if same is None} | {ln for r in m._WORDS if r.line is None for ln in r.lines}
    assert can_be_open == set(m.OPEN_SECTION) == set(m.DIVISION_I_CAPTION)
    assert all(m.LINE_BY_CODE[r.line].normal for r in m._WORDS if r.line)


# ── placing an account ───────────────────────────────────────────────────────

@pytest.mark.parametrize("line,name,subtype,expected,basis", [
    ("other_current_assets", "Input CGST", "Tax", "other_current_assets", "words"),
    ("other_current_assets", "TDS Receivable", "Tax", "current_tax_assets", "words"),
    ("other_current_assets", "Advance Tax Paid", "Tax", "current_tax_assets", "words"),
    ("other_current_assets", "Prepaid Expenses", "Current Asset", "other_current_assets", "words"),
    ("short_term_loans_and_advances", "Employee Loans & Advances", "Loans & Advances", None, "open"),
    ("short_term_loans_and_advances", "Loan to Director", "Loan", "current_loans", "words"),
    ("short_term_loans_and_advances", "Advance to Suppliers", "Current Asset", "other_current_assets", "words"),
    ("long_term_loans_and_advances", "Capital Advances", "Advances", "other_non_current_assets", "words"),
    ("other_non_current_assets", "Security Deposit - Office", "", "other_non_current_financial_assets", "words"),
    ("other_current_liabilities", "GST Output Tax Payable", "Current Liability", "other_current_liabilities", "words"),
    ("other_current_liabilities", "PF Payable", "Current Liability", "other_current_liabilities", "words"),
    ("other_current_liabilities", "Income Tax Payable", "Current Liability", "current_tax_liabilities", "words"),
    ("other_current_liabilities", "Net Salary Payable", "Current Liability", None, "open"),
    ("other_current_liabilities", "Lease Liability - current", "", "current_lease_liabilities", "words"),
    ("other_current_liabilities", "Advance from Customers", "", "other_current_liabilities", "words"),
    ("other_current_liabilities", "Unpaid Dividend", "", "other_current_financial_liabilities", "words"),
    ("intangible_assets", "Goodwill", "Intangible Asset", "goodwill", "words"),
    ("intangible_assets", "Software", "Intangible Asset", "other_intangible_assets", "same"),
    ("long_term_investments", "Shares in Subsidiary", "Investment", "non_current_investments", "same"),
    ("long_term_investments", "Investment Property - Pune", "", "investment_property", "words"),
    ("long_term_investments", "Land at Nashik", "Investment", None, "open"),
    ("cash_and_bank", "HDFC Current Account", "Bank", "cash_and_cash_equivalents", "same"),
    ("cash_and_bank", "HDFC Fixed Deposit", "Bank", None, "open"),
    ("share_capital", "Preference Share Capital", "Share Capital", None, "open"),
    ("share_capital", "Equity Share Capital", "Share Capital", "equity_share_capital", "same"),
    ("share_application_money", "Share Application Money", "", "other_equity", "same"),
    ("current_tax", "Deferred Tax Expense", "Tax", "deferred_tax", "words"),
    ("trade_payables", "Trade Payables", "Payable", "trade_payables", "same"),
])
def test_an_account_goes_where_its_own_name_or_division_i_says_and_waits_where_neither_does(line, name, subtype, expected, basis):
    assert m.place(line, _account(name, subtype)) == (expected, basis)


def test_what_the_ca_chose_outranks_the_name_but_never_moves_an_account_to_the_other_statement():
    assert m.place("other_current_liabilities", _account("Net Salary Payable", chosen="other_current_financial_liabilities")) == (
        "other_current_financial_liabilities", "chosen")
    assert m.place("other_current_assets", _account("Input CGST", chosen="current_loans")) == ("current_loans", "chosen")
    # An income line is not a place for an asset, so a stray choice is not honoured and the rule answers instead.
    assert m.place("inventories", _account("Stock", chosen="other_income")) == ("inventories", "same")


# ── the statement ────────────────────────────────────────────────────────────

BOOKS = [("Equity Share Capital", "share_capital", 5_00_000_00), ("Bank", "cash_and_bank", 7_00_000_00), ("Input CGST", "other_current_assets", 40_000_00),
         ("Loans & Advances", "short_term_loans_and_advances", 60_000_00), ("Trade Payables", "trade_payables", 1_00_000_00),
         ("Sales", "revenue_from_operations", 9_00_000_00), ("Purchases", "cost_of_materials_consumed", 6_00_000_00),
         ("Tax", "current_tax", 1_00_000_00)]


def test_the_two_sides_come_to_the_engines_totals_and_what_nobody_placed_is_a_line_of_its_own():
    doc = _build(BOOKS, surplus=2_00_000_00)
    bs = doc["balance_sheet"]
    assert bs["total_assets_paise"] == bs["total_equity_liabilities_paise"] == 8_00_000_00
    assert bs["is_balanced"] is True
    assert _lines(doc, "assets") == {"cash_and_cash_equivalents": 7_00_000_00, "other_current_assets": 40_000_00,
                                     "open:short_term_loans_and_advances": 60_000_00}
    waiting = next(ln for sec in bs["assets"] for ln in sec["lines"] if ln.get("is_open"))
    assert waiting["label"] == "Not placed yet: Short-term loans and advances (Division I)"
    assert [r["account_name"] for r in doc["placement"]["open"]] == ["Loans & Advances"]
    # The year's computed profit is held by no account and belongs to other equity.
    assert _lines(doc, "equity_and_liabilities")["other_equity"] == 2_00_000_00


def test_the_total_is_unchanged_wherever_the_ca_moves_an_account_even_across_the_sheet():
    chart = [_account("Loans & Advances", chosen="current_tax_liabilities")]
    bs = _build(BOOKS, chart, surplus=2_00_000_00)["balance_sheet"]
    # A debit shown among the liabilities reduces them, so both sides fall by it and still agree.
    assert bs["total_assets_paise"] == bs["total_equity_liabilities_paise"] == 7_40_000_00


def test_profit_is_struck_in_the_schedules_steps_and_ends_at_the_ledgers_profit():
    rows = [*BOOKS, ("Fire Loss", "other_expenses", 30_000_00), ("Deferred Tax", "current_tax", -10_000_00),
            ("Actuarial Gain", "other_income", 20_000_00), ("Tax on Actuarial Gain", "current_tax", 5_000_00),
            ("Closed Division Income", "other_income", 50_000_00), ("Closed Division Cost", "other_expenses", 15_000_00)]
    chart = [_account("Fire Loss", chosen="exceptional_items"), _account("Actuarial Gain", chosen="oci_not_reclassified"),
             _account("Tax on Actuarial Gain", chosen="oci_not_reclassified_tax"), _account("Closed Division Income", chosen="discontinued_operations"),
             _account("Closed Division Cost", chosen="discontinued_operations")]
    pl = _build(rows, chart)["profit_and_loss"]
    after = {r["code"]: r["paise"] for r in pl["after_expenses"]}
    assert pl["total_revenue_paise"] == 9_00_000_00 and pl["total_expenses_paise"] == 6_00_000_00
    assert after["before_exceptional"] == 3_00_000_00 and after["exceptional_items"] == 30_000_00
    assert after["before_tax"] == pl["profit_before_tax_paise"] == 2_70_000_00
    assert (after["current_tax"], after["deferred_tax"], after["continuing"]) == (1_00_000_00, -10_000_00, 1_80_000_00)
    # A cost moved to discontinued operations comes off their profit.
    assert after["discontinued_operations"] == 35_000_00 and after["period"] == pl["profit_after_tax_paise"] == 2_15_000_00
    assert after["oci"] == 15_000_00
    ledger = sum(p if line in ye.PL_INCOME_LINES else -p for _, line, p in rows if line in m.SAME and not ye.is_balance_sheet_line(line))
    assert after["comprehensive"] == ledger == 2_30_000_00


def test_the_year_before_stands_beside_every_figure_and_a_first_year_says_there_is_none():
    prior = [("Equity Share Capital", "share_capital", 5_00_000_00), ("Bank", "cash_and_bank", 5_00_000_00)]
    doc = _build(BOOKS, surplus=2_00_000_00, prior=prior)
    assert doc["comparatives"]["present"] is True and doc["balance_sheet"]["total_assets_prior_paise"] == 5_00_000_00
    assert all(ln["prior_paise"] is not None for sec in doc["balance_sheet"]["assets"] for ln in sec["lines"])
    alone = _build(BOOKS, surplus=2_00_000_00)
    assert alone["comparatives"]["present"] is False and alone["comparatives"]["reason"]
    assert all(ln["prior_paise"] is None for sec in alone["balance_sheet"]["assets"] for ln in sec["lines"])
    assert alone["balance_sheet"]["total_assets_prior_paise"] is None


@pytest.mark.parametrize("unit", ["hundreds", "thousands", "lakhs"])
def test_a_rounded_page_adds_up_and_its_two_sides_agree(unit):
    odd = [(name, line, paise + (n + 1) * 33_333_37) for n, (name, line, paise) in enumerate(BOOKS)]
    held = sum(p if line in ye.BS_ASSET_LINES else -p for _, line, p in odd if ye.is_balance_sheet_line(line))
    doc = m.with_rounding(_build(odd, surplus=held, prior=odd, prior_surplus=held), unit, f"in {unit}")
    bs, pl = doc["balance_sheet"], doc["profit_and_loss"]
    for total, prior in (("total_rounded", "prior_total_rounded"),):
        assert sum(s[total] for s in bs["assets"]) == sum(s[total] for s in bs["equity_and_liabilities"]) == bs["total_assets_rounded"]
        assert sum(s[prior] for s in bs["assets"]) == sum(s[prior] for s in bs["equity_and_liabilities"]) == bs["total_assets_prior_rounded"]
    for sec in (*bs["assets"], *bs["equity_and_liabilities"], *pl["revenue"], *pl["expenses"]):
        assert sum(ln["rounded"] for ln in sec["lines"]) == sec["total_rounded"]
    after = {r["code"]: r["rounded"] for r in pl["after_expenses"]}
    assert after["before_exceptional"] == pl["revenue"][0]["total_rounded"] - pl["expenses"][0]["total_rounded"]
    assert after["period"] == after["before_tax"] - after["current_tax"] - after["deferred_tax"]


def test_the_document_says_what_it_does_not_do():
    notes = " ".join(_build(BOOKS, surplus=2_00_000_00)["notes"])
    for words in ("Nothing is measured again", "statement of changes in equity", "nothing in either year"):
        assert words in notes
    both = [("Advance Tax", "other_current_assets", 10), ("Income Tax Payable", "other_current_liabilities", 10)]
    assert m.NOT_NETTED in _build(both)["notes"] and m.NOT_NETTED not in _build(BOOKS, surplus=2_00_000_00)["notes"]


# ── whose statements they are ────────────────────────────────────────────────

@pytest.mark.parametrize("client,fy,expected", [
    ({"accounting_framework": "ind_as", "ind_as_from_fy": "2024-25"}, "2024-25", True),
    ({"accounting_framework": "ind_as", "ind_as_from_fy": "2024-25"}, "2026-27", True),
    ({"accounting_framework": "ind_as", "ind_as_from_fy": "2024-25"}, "2023-24", False),
    ({"accounting_framework": "as", "ind_as_from_fy": None}, "2026-27", False),
    ({"accounting_framework": None, "ind_as_from_fy": None}, "2026-27", False),
])
def test_a_year_follows_ind_as_from_the_first_one_recorded(client, fy, expected):
    assert svc.follows_ind_as(client, fy) is expected


def test_nobody_is_told_which_standards_apply_and_a_company_with_none_recorded_is_told_that():
    company = {"id": "c1", "entity_type": "Private Limited", "accounting_framework": None, "ind_as_from_fy": None}
    assert svc.view(company)["note"] == svc.NOT_STATED and svc.view(company)["framework"] is None
    assert svc.view({**company, "entity_type": "Partnership"})["note"] is None
    assert svc.view({**company, "accounting_framework": "as"})["note"] is None


@pytest.mark.parametrize("start,end,fy", [("2026-04-01", "2027-03-31", "2026-27"), (None, "2027-03-31", "2026-27"), (None, "2099-04-01", "2099-00")])
def test_a_statements_period_names_its_financial_year(start, end, fy):
    assert svc._year_of(start, end) == fy


def test_part_of_a_year_is_refused_in_words():
    with pytest.raises(HTTPException) as said:
        svc._year_of("2026-07-01", "2026-09-30")
    assert said.value.status_code == 422 and said.value.detail == svc.A_WHOLE_YEAR

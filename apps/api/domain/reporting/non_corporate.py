"""The year-end layout for a partnership firm, an LLP or a proprietorship (POST-B-173).

A company's statements follow Schedule III (Companies Act s.129) and nothing here changes them. A partnership firm, an LLP and
a proprietorship have no statutory format for their final accounts: the owner decided on 1-12-2026 that the product lays them
out the way practices do (a trading account, a profit and loss account, for a firm or an LLP an appropriation account, and the
partners' or the proprietor's accounts), and that a practising CA signs off a sample pack before the layout is relied on. So
this module states its layout as a practice layout, never as a prescribed form, and it does not stand in for the LLP's
Statement of Account and Solvency (LLP Act 2008 s.34(2), Form 8 under the LLP Rules 2009), which `domain/mca/llp_form_8` lays out from the same statements.

It REARRANGES the figures the Schedule III statements already compute and adds nothing to them: the same per-account balances
(services/year_end_financial_service.generate_financial_statements, with_accounts=True), the same line for each account, the
same profit. The two things it decides are written down here:

1. Which expense lines are the trading account's. The cost of materials consumed, purchases of stock-in-trade and changes in
   inventories are the cost of what was sold (the "direct" side a trading account shows); revenue from operations is its
   credit. Every other expense line is the profit and loss account's.
2. Which expense accounts are an appropriation, for a firm or an LLP. A partner's remuneration and interest on a partner's
   capital are paid out of the profit (Partnership Act 1932 s.13(a) and (c), each "subject to contract between the
   partners"), so they are shown below the net profit rather than among the expenses. The product holds no key for them, so
   an account is taken as one by its NAME (`appropriation_kind`), and every account taken is listed by name on the layout so
   a CA can see what was read and correct the chart if one was taken wrongly.

What it does NOT do, and says so on the layout: it does not divide the profit between the partners (the ratio is the deed's,
s.13(b) makes it equal only where the deed is silent, and the product does not hold the deed); it does not test remuneration
or interest against Income-tax Act s.40(b), which is a question for the return; Form 8 is `domain/mca/llp_form_8`.
"""
from __future__ import annotations

import re
from typing import Iterable, Literal, Optional

from domain.day_text import day_text

LayoutKind = Literal["partnership", "llp", "proprietorship"]

#: The client entity types this layout is for, by the stored value of `clients.entity_type` (models/client.EntityType).
#: Every other type keeps the Schedule III statements (a company) or has neither (a trust, a society, an individual, which
#: this does not guess at).
KIND_OF_ENTITY: dict[str, LayoutKind] = {
    "Partnership": "partnership",
    "LLP": "llp",
    "Proprietorship": "proprietorship",
}

TITLES: dict[LayoutKind, str] = {
    "partnership": "Final accounts of a partnership firm",
    "llp": "Final accounts of a limited liability partnership",
    "proprietorship": "Final accounts of a proprietorship",
}

#: The trading account's debit: the cost of what was sold, as the Schedule III statements already compute each line.
TRADING_DEBIT_LINES: tuple[str, ...] = (
    "cost_of_materials_consumed",
    "purchases_of_stock_in_trade",
    "changes_in_inventories",
)
#: The trading account's credit.
TRADING_CREDIT_LINES: tuple[str, ...] = ("revenue_from_operations",)
#: The profit and loss account's credit, besides the gross profit brought down.
PL_CREDIT_LINES: tuple[str, ...] = ("other_income",)
#: The profit and loss account's debit: every other expense line.
PL_DEBIT_LINES: tuple[str, ...] = (
    "employee_benefit_expense",
    "finance_costs",
    "depreciation_and_amortisation",
    "other_expenses",
)
#: What the CA mapped to Exceptional items (Schedule III, Part II, VI). Drawn in the profit and loss account, last before the tax, only
#: where the year holds some: a firm's or proprietor's layout has no prescribed row for it (POST-C-151).
EXCEPTIONAL_LINES: tuple[str, ...] = ("exceptional_items",)
TAX_LINES: tuple[str, ...] = ("current_tax", "deferred_tax")
#: The balance-sheet lines an owner's or a partner's account sits on.
EQUITY_LINES: tuple[str, ...] = ("share_capital", "reserves_and_surplus")

LINE_LABELS: dict[str, str] = {
    "revenue_from_operations": "Sales and revenue from operations",
    "other_income": "Other income",
    "cost_of_materials_consumed": "Cost of materials consumed",
    "purchases_of_stock_in_trade": "Purchases of stock-in-trade",
    "changes_in_inventories": "Change in stock (opening less closing)",
    "employee_benefit_expense": "Salaries, wages and staff costs",
    "finance_costs": "Interest and finance costs",
    "depreciation_and_amortisation": "Depreciation and amortisation",
    "other_expenses": "Other expenses",
    "exceptional_items": "Exceptional items",
    "current_tax": "Income tax",
    "deferred_tax": "Deferred tax",
}

AppropriationKind = Literal["interest_on_capital", "remuneration"]


def layout_kind(entity_type: Optional[str]) -> Optional[LayoutKind]:
    """The layout for a client's entity type, or None where this layout is not the one (a company, or a type not listed)."""
    return KIND_OF_ENTITY.get(str(entity_type or "").strip())


def _words(name: str) -> str:
    return " " + re.sub(r"[^a-z0-9]+", " ", (name or "").lower()).strip() + " "


def appropriation_kind(account_name: str) -> Optional[AppropriationKind]:
    """Whether an expense account is a partner's remuneration or interest on a partner's capital, read from its NAME.

    Interest on capital: the words "interest on capital", or "interest" with "partner" and "capital" ("Interest on
    Partners' Capital"). Remuneration: "remuneration" or "salary" together with "partner" ("Partners' Remuneration",
    "Salary to Partners"). A plain "Salary" or "Interest on loan" is an expense, and is never taken.
    """
    w = _words(account_name)
    if " interest on capital " in w or (" interest " in w and " capital " in w and (" partner " in w or " partners " in w)):
        return "interest_on_capital"
    if (" remuneration " in w or " salary " in w or " salaries " in w) and (" partner " in w or " partners " in w):
        return "remuneration"
    return None


def owner_account_kind(account_name: str) -> str:
    """How an owner's or partner's account reads by its name: 'capital', 'current', 'drawings' or 'other'. For the label only."""
    w = _words(account_name)
    if " drawing " in w or " drawings " in w:
        return "drawings"
    if " current " in w:
        return "current"
    if " capital " in w or " contribution " in w:
        return "capital"
    return "other"


def _line_total(accounts: Iterable[dict], line: str, skip: set[str]) -> int:
    return sum(int(a.get("balance_paise") or 0) for a in accounts
               if a.get("schedule_line") == line and a.get("account_id") not in skip)


def build_layout(kind: LayoutKind, accounts: list[dict], names: dict[str, str], *,
                 profit_after_tax_paise: int, surplus_brought_forward_paise: int,
                 closing_entry_dates: Iterable[str] = ()) -> dict:
    """The layout, from the per-account balances of the Schedule III statements.

    `accounts`: one row per account, `{account_id, schedule_line, balance_paise, opening_paise, fy_debit_paise,
    fy_credit_paise}`, `balance_paise` normal-signed (a credit line's credit balance is positive), windowed to the year for a
    profit and loss line and cumulative to the year end for a balance-sheet line. `names`: account id to name.
    `profit_after_tax_paise`: the statements' own profit for the year, which this must reproduce, and does, by construction.
    All amounts integer paise.
    """
    firm = kind in ("partnership", "llp")
    taken: list[dict] = []
    if firm:
        for a in accounts:
            if a.get("schedule_line") in PL_DEBIT_LINES:
                k = appropriation_kind(names.get(a["account_id"], ""))
                if k:
                    taken.append({"account_id": a["account_id"], "name": names.get(a["account_id"], ""), "kind": k,
                                  "line": a["schedule_line"], "paise": int(a.get("balance_paise") or 0)})
    skip = {t["account_id"] for t in taken}

    def rows(lines: tuple[str, ...]) -> list[dict]:
        return [{"line": ln, "label": LINE_LABELS[ln], "paise": _line_total(accounts, ln, skip if ln in PL_DEBIT_LINES else set())}
                for ln in lines]

    trading_credit = rows(TRADING_CREDIT_LINES)
    trading_debit = rows(TRADING_DEBIT_LINES)
    gross_profit = sum(r["paise"] for r in trading_credit) - sum(r["paise"] for r in trading_debit)

    pl_credit = rows(PL_CREDIT_LINES)
    pl_debit = rows(PL_DEBIT_LINES) + [r for r in rows(EXCEPTIONAL_LINES) if r["paise"]]
    net_before_tax = gross_profit + sum(r["paise"] for r in pl_credit) - sum(r["paise"] for r in pl_debit)
    tax_rows = rows(TAX_LINES)
    tax = sum(r["paise"] for r in tax_rows)
    net_profit = net_before_tax - tax

    interest = [t for t in taken if t["kind"] == "interest_on_capital"]
    remuneration = [t for t in taken if t["kind"] == "remuneration"]
    interest_total = sum(t["paise"] for t in interest)
    remuneration_total = sum(t["paise"] for t in remuneration)
    divisible = net_profit - interest_total - remuneration_total

    # The statements' own profit is the line totals' profit; taking an account out of the expenses and putting it below the
    # net profit moves it and does not change it. Held here so the layout can never disagree with the statements.
    if divisible != profit_after_tax_paise:
        from domain.money_sentence import rupee_text
        raise ValueError(
            f"The layout's profit ({rupee_text(divisible)}) is not the statements' ({rupee_text(profit_after_tax_paise)}); "
            "it rearranges the statements and must reproduce them.")

    owner_accounts = [
        {
            "account_id": a["account_id"],
            "name": names.get(a["account_id"], ""),
            "kind": owner_account_kind(names.get(a["account_id"], "")),
            "opening_paise": int(a.get("opening_paise") or 0),
            "credits_paise": int(a.get("fy_credit_paise") or 0),
            "debits_paise": int(a.get("fy_debit_paise") or 0),
            "closing_paise": int(a.get("balance_paise") or 0),
        }
        for a in accounts if a.get("schedule_line") in EQUITY_LINES
    ]
    owner_accounts.sort(key=lambda r: (r["name"].lower(), r["account_id"]))

    notes: list[str] = [
        "This is a practice layout, not a form the law prescribes: the Partnership Act sets no format for a firm's accounts, no "
        "text held here sets one for a proprietorship, and an LLP's prescribed statement is its Statement of Account and Solvency "
        "(s.34(2) of the LLP Act), which this is not. A CA checks it before it is relied on.",
        "It rearranges the figures of the Schedule III statements for the same year and adds nothing to them: the profit is the "
        "same figure.",
    ]
    if firm:
        notes.append(
            "Interest on capital and partners' remuneration are taken from the expenses by the account's name, and each account "
            "taken is listed. An account named otherwise stays among the expenses.")
        notes.append(
            "The profit is not divided between the partners here: the ratio is the partnership deed's (s.13(b) of the Partnership "
            "Act makes the shares equal only where the deed is silent), and the deed is not held. Each partner's account shows "
            "what the books posted to it.")
        notes.append("Remuneration and interest are not tested against s.40(b) of the Income-tax Act: that belongs to the return.")
    if kind == "llp":
        notes.append("It is not the LLP's Statement of Account and Solvency (s.34(2) of the LLP Act; Form 8 under rule 24(4) of the "
                     "LLP Rules 2009), which is prepared under Compliance, MCA Workspace, Form 8.")
    notes.append(
        "Until a journal transfers it, the year's profit is carried in the surplus on the balance sheet; each owner's or "
        "partner's account below shows only what the books posted to it.")

    warnings: list[str] = []
    dates = sorted({str(d)[:10] for d in closing_entry_dates if d})
    if dates:
        # The statements report a closing journal and do not take it out (year_end_financial_service._closing_entries_in
        # says why); a layout read from the same balances inherits it, so it says so in the same terms.
        warnings.append(
            "A journal dated " + ", ".join(day_text(d) for d in dates) + " moves this year's income and expenses to an owner's or "
            "partner's "
            "account, so the trading and profit and loss accounts above are reduced by it. Read them with that journal in mind.")
    if firm and interest_total > 0 and net_profit < interest_total:
        warnings.append(
            "Interest on capital is more than the net profit. Under s.13(c) of the Partnership Act interest on capital is "
            "payable only out of profits, subject to the partnership deed: check the deed.")

    return {
        "kind": kind,
        "title": TITLES[kind],
        "trading": {"credit": trading_credit, "debit": trading_debit, "gross_profit_paise": gross_profit},
        "profit_and_loss": {
            "gross_profit_paise": gross_profit,
            "credit": pl_credit,
            "debit": pl_debit,
            "net_profit_before_tax_paise": net_before_tax,
            "tax": tax_rows,
            "net_profit_paise": net_profit,
        },
        "appropriation": None if not firm else {
            "net_profit_paise": net_profit,
            "interest_on_capital": interest,
            "remuneration": remuneration,
            "interest_on_capital_paise": interest_total,
            "remuneration_paise": remuneration_total,
            "balance_paise": divisible,
        },
        "owner_accounts": owner_accounts,
        "profit_for_the_year_paise": profit_after_tax_paise,
        "surplus_brought_forward_paise": surplus_brought_forward_paise,
        "notes": notes,
        "warnings": warnings,
    }

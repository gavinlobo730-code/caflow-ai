"""An LLP's Statement of Account and Solvency, LLP Form 8, laid out from its books (POST-A-614).

THE FORM is the one substituted by the LLP (Second Amendment) Rules 2022 (`docs/compliance/sources/partnership-and-llp/llp-second-amendment-rules-2022.txt`),
filed under section 34(2) and (3) of the LLP Act 2008 and rule 24 of the LLP Rules 2009, and its field-by-field notes are MCA's instruction kit of May 2024
(`mca-instruction-kits/llp-form-8-kit-2024-05.txt`). Whether the form has changed since is a check on the MCA site, so the answer names the version.

EVERY FIGURE IS THE YEAR-END STATEMENTS' OWN. Each account of the year is put on one line of the form, so what is placed always adds up to the balance sheet and the
profit the books give. Most lines follow from the account's Schedule III line, its name, or the head of the income-tax return a CA gave it (POST-A-343). Where the form
asks what the books do not say (whether a loan is secured, what a provision is for) the account waits, by name, until the CA says; the choice is kept on the account's id.

WHAT THE BOOKS CANNOT GIVE is asked for and never guessed: the contribution received (the partners' record), the turnover by kind and by where it was sold, the
contingent liabilities, and the declaration of solvency, which is the designated partners' own.

Pure: takes balances, reads nothing. Integer paise.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Iterable, Mapping, Optional, Sequence

FORM_VERSION = ("LLP Form No. 8 as substituted by the Limited Liability Partnership (Second Amendment) Rules 2022, with MCA's instruction kit of May 2024. Check on the MCA portal "
                "that the form has not changed since.")

LIABILITY, ASSET, INCOME, EXPENSE = "liability", "asset", "income", "expense"


@dataclass(frozen=True)
class Line:
    key: str
    label: str
    side: str


#: The lines of Part B that an account can be put on, in the form's own order and words.
LINES: tuple[Line, ...] = (
    Line("contribution_received", "Contribution received", LIABILITY),
    Line("reserves_and_surplus", "Reserves and surplus (including surplus being the profit/loss made during year)", LIABILITY),
    Line("secured_loans", "Secured loans", LIABILITY),
    Line("unsecured_loans", "Unsecured loans", LIABILITY),
    Line("short_term_borrowings", "Short term borrowings", LIABILITY),
    Line("trade_payables", "Creditors/Trade payables - Advance from customers", LIABILITY),
    Line("other_liabilities", "Other liabilities (to specify)", LIABILITY),
    Line("provision_for_taxation", "Provisions for taxation", LIABILITY),
    Line("provision_for_contingencies", "Provisions for contingencies", LIABILITY),
    Line("provision_for_insurance", "Provisions for insurance", LIABILITY),
    Line("other_provisions", "Other provisions (if any)", LIABILITY),
    Line("gross_fixed_assets", "Gross Fixed assets (including intangible assets)", ASSET),
    Line("depreciation_to_date", "Less: depreciation and amortization", ASSET),
    Line("investments", "Investments", ASSET),
    Line("loans_and_advances", "Loans and advances", ASSET),
    Line("inventories", "Inventories", ASSET),
    Line("trade_receivables", "Debtors/trade receivables", ASSET),
    Line("cash", "Cash and cash equivalents", ASSET),
    Line("other_assets", "Other assets (to specify)", ASSET),
    Line("turnover", "Gross turnover", INCOME),
    Line("other_income", "Other income", INCOME),
    Line("change_in_stock", "Increase/(decrease) in stocks (including for raw materials, work in progress and finished goods)", INCOME),
    Line("raw_material", "Raw material consumed", EXPENSE),
    Line("purchases", "Purchases made for re-sale", EXPENSE),
    Line("stores_and_spares", "Consumption of stores and spare parts", EXPENSE),
    Line("power_and_fuel", "Power and fuel", EXPENSE),
    Line("personnel", "Personnel Expenses", EXPENSE),
    Line("administrative", "Administrative expenses", EXPENSE),
    Line("auditors", "Payment to auditors", EXPENSE),
    Line("selling", "Selling expenses", EXPENSE),
    Line("insurance", "Insurance expenses", EXPENSE),
    Line("depreciation", "Depreciation and amortization", EXPENSE),
    Line("interest", "Interest", EXPENSE),
    Line("other_expenses", "Other expenses", EXPENSE),
    Line("tax", "Provision for Tax", EXPENSE),
)
BY_KEY: dict[str, Line] = {ln.key: ln for ln in LINES}

#: What the form asks of the turnover, which an account cannot say: one sales ledger holds goods and services, here and abroad.
TURNOVER_KINDS: tuple[tuple[str, str], ...] = (
    ("domestic_manufactured", "Domestic: sale of goods manufactured"),
    ("domestic_traded", "Domestic: sale of goods traded"),
    ("domestic_services", "Domestic: sale or supply of services"),
    ("export_manufactured", "Export: sale of goods manufactured"),
    ("export_traded", "Export: sale of goods traded"),
    ("export_services", "Export: sale or supply of services"),
)

#: The Schedule III line of the year-end statements -> the form's line, where the one settles the other.
_BY_STATEMENT_LINE: dict[str, str] = {
    "short_term_borrowings": "short_term_borrowings", "trade_payables": "trade_payables",
    "deferred_tax_liabilities": "other_liabilities", "other_current_liabilities": "other_liabilities", "other_long_term_liabilities": "other_liabilities",
    "long_term_investments": "investments", "current_investments": "investments",
    "long_term_loans_and_advances": "loans_and_advances", "short_term_loans_and_advances": "loans_and_advances",
    "inventories": "inventories", "trade_receivables": "trade_receivables", "cash_and_bank": "cash",
    "deferred_tax_assets": "other_assets", "other_non_current_assets": "other_assets", "other_current_assets": "other_assets",
    "revenue_from_operations": "turnover", "other_income": "other_income",
    "cost_of_materials_consumed": "raw_material", "purchases_of_stock_in_trade": "purchases", "changes_in_inventories": "change_in_stock",
    "employee_benefit_expense": "personnel", "finance_costs": "interest", "depreciation_and_amortisation": "depreciation",
    "current_tax": "tax", "deferred_tax": "tax", "exceptional_items": "other_expenses",
}
#: The partners' own accounts: what of them is contribution is the partners' record's to say, and the rest is reserves and surplus.
_EQUITY = frozenset({"share_capital", "reserves_and_surplus", "share_warrants", "share_application_money"})
_FIXED = frozenset({"tangible_assets", "intangible_assets", "capital_wip", "intangible_assets_under_development"})
_PROVISIONS = frozenset({"long_term_provisions", "short_term_provisions"})

#: The head of the income-tax return a CA gave an expense (`domain/income_tax/itr_heads`) -> the form's line. A head not here is one the form has no line for.
_BY_RETURN_HEAD: dict[str, str] = {
    "stores_and_spares": "stores_and_spares",
    **dict.fromkeys(("power_and_fuel", "direct_power_and_fuel", "factory_direct_power", "factory_fuel_and_power"), "power_and_fuel"),
    "audit_fee": "auditors",
    **dict.fromkeys(("medical_insurance", "life_insurance", "keyman_insurance", "other_insurance", "factory_insurance"), "insurance"),
    **dict.fromkeys(("sales_promotion", "advertisement", "freight_outward"), "selling"),
    **dict.fromkeys(("rents", "telephone", "conveyance", "travelling", "foreign_travelling", "hotel_boarding_lodging", "guest_house", "repairs_to_building"), "administrative"),
    **dict.fromkeys(("salaries_and_wages", "bonus", "staff_welfare", "direct_wages", "indirect_wages", "remuneration_to_partners"), "personnel"),
}

#: Why an account waits for the CA, by its Schedule III line.
ASKED: dict[str, str] = {
    "long_term_borrowings": "Say whether it is secured. The form takes secured and unsecured loans apart and the books do not say which this is.",
    "provision": "Say what it is for: taxation, contingencies, insurance or something else.",
}


@dataclass(frozen=True)
class Placed:
    account_id: str
    name: str
    paise: int                          # as it sits on the form's line: a credit positive among liabilities and income, a debit positive among assets and expenses
    line: Optional[str]                 # None while it waits for the CA
    chosen: bool = False                # the CA's own choice, not the product's
    asks: Optional[str] = None


@dataclass
class Column:
    """One period of the form: this year's, or the year before."""
    placed: list[Placed] = field(default_factory=list)
    lines: dict[str, int] = field(default_factory=dict)
    equity_paise: int = 0
    profit_paise: int = 0               # after tax
    tax_paise: int = 0
    total_liabilities_paise: int = 0
    total_assets_paise: int = 0


def line_for(account: Mapping, chosen: Optional[str]) -> tuple[Optional[str], bool, Optional[str]]:
    """(the form's line for one account of the statements, whether the CA chose it, what is asked where nothing says). Not asked of a partner's own account."""
    statement_line = str(account.get("schedule_line") or "")
    if chosen and may_be(account, chosen):
        return chosen, True, None
    if statement_line in _FIXED:
        return ("depreciation_to_date" if int(account.get("balance_paise") or 0) < 0 else "gross_fixed_assets"), False, None
    if statement_line == "long_term_borrowings":
        return None, False, ASKED["long_term_borrowings"]
    if statement_line in _PROVISIONS:
        if re.search(r"\btax(ation)?\b", str(account.get("name") or ""), re.IGNORECASE):
            return "provision_for_taxation", False, None        # read from its name, as the ledgers of a partner are; the CA may move it
        return None, False, ASKED["provision"]
    by_head = _BY_RETURN_HEAD.get(str(account.get("itr_head") or "")) if statement_line == "other_expenses" else None
    return by_head or _BY_STATEMENT_LINE.get(statement_line) or ("other_expenses" if statement_line == "other_expenses" else None), False, None


def may_be(account: Mapping, line: str) -> bool:
    """Whether the CA may put this account on that line: the same side of the form, and never a partner's own account or the tax."""
    wanted = BY_KEY.get(line)
    statement_line = str(account.get("schedule_line") or "")
    if wanted is None or statement_line in _EQUITY or line in ("contribution_received", "reserves_and_surplus", "tax", "turnover", "change_in_stock"):
        return False
    return wanted.side == side_of(statement_line) and statement_line not in ("current_tax", "deferred_tax", "revenue_from_operations", "changes_in_inventories")


def side_of(statement_line: str) -> Optional[str]:
    if statement_line in _PROVISIONS or statement_line == "long_term_borrowings":
        return LIABILITY
    if statement_line in _FIXED:
        return ASSET
    if statement_line == "other_expenses":
        return EXPENSE
    line = _BY_STATEMENT_LINE.get(statement_line)
    return BY_KEY[line].side if line else None


def choices_for(account: Mapping) -> list[str]:
    return [ln.key for ln in LINES if may_be(account, ln.key)]


def column(accounts: Iterable[Mapping], *, chosen: Mapping[str, str], total_liabilities_paise: int, total_assets_paise: int, profit_after_tax_paise: int,
           contribution_received_paise: Optional[int]) -> Column:
    """One period laid out. `accounts` are the statements' own, `balance_paise` on the normal side of each account's line. Raises where what is placed does not
    add up to the statements, which is a fault here and never a figure to show."""
    out = Column(profit_paise=profit_after_tax_paise, total_liabilities_paise=total_liabilities_paise, total_assets_paise=total_assets_paise)
    sums: dict[str, int] = {}
    waiting = {LIABILITY: 0, ASSET: 0, INCOME: 0, EXPENSE: 0}
    for a in accounts:
        paise, statement_line = int(a.get("balance_paise") or 0), str(a.get("schedule_line") or "")
        if not paise or statement_line in _EQUITY:
            continue
        line, mine, asks = line_for(a, chosen.get(str(a["account_id"])))
        if statement_line == "changes_in_inventories":
            paise = -paise                          # an expense in the statements, an income on the form
        out.placed.append(Placed(str(a["account_id"]), str(a.get("name") or ""), paise, line, mine, asks))
        if line:
            sums[line] = sums.get(line, 0) + paise
        else:
            waiting[side_of(statement_line) or LIABILITY] += paise
    others = sum(v for k, v in sums.items() if BY_KEY[k].side == LIABILITY) + waiting[LIABILITY]
    # The partners' accounts are what is left of the balance sheet, the year's profit in them, so the two sides cannot disagree with the statements.
    out.equity_paise = total_liabilities_paise - others
    if contribution_received_paise is not None:
        sums["contribution_received"] = contribution_received_paise
        sums["reserves_and_surplus"] = out.equity_paise - contribution_received_paise
    assets = sum(v for k, v in sums.items() if BY_KEY[k].side == ASSET) + waiting[ASSET]
    income = sum(v for k, v in sums.items() if BY_KEY[k].side == INCOME) + waiting[INCOME]
    expense = sum(v for k, v in sums.items() if BY_KEY[k].side == EXPENSE) + waiting[EXPENSE]
    if assets != total_assets_paise or income - expense != profit_after_tax_paise:
        raise ValueError("The accounts placed on the form do not add up to the year-end statements.")
    out.tax_paise = sums.get("tax", 0)
    out.lines = sums
    return out


# ── what is left to say ──────────────────────────────────────────────────────

def turnover_problem(turnover_paise: int, kinds: Mapping[str, Optional[int]]) -> Optional[str]:
    """The turnover by kind has to come to the books' turnover, or None. Nothing typed is its own gap (`gaps`)."""
    from domain.money_sentence import rupee_text
    typed = [int(v) for v in kinds.values() if v is not None]
    if not typed or sum(typed) == turnover_paise:
        return None
    return f"The turnover by kind comes to {rupee_text(sum(typed))} and the books' turnover is {rupee_text(turnover_paise)}. The form's lines have to add up to it."


def appropriation(profit_after_tax_paise: int, to_partners_paise: Optional[int]) -> Optional[dict]:
    """The form's last two rows. What went to the partners' accounts is the CA's to say; the rest went to reserves and surplus."""
    if to_partners_paise is None:
        return None
    return {"to_partners_paise": to_partners_paise, "to_reserves_paise": profit_after_tax_paise - to_partners_paise}


def said_of(columns: Sequence[Column]) -> list[str]:
    """What a CA should know of how the figures were placed, once each."""
    from domain.reporting.non_corporate import appropriation_kind
    now = columns[0]
    out = ["The form takes no line for a partner's current account, drawings or share of profit: with the year's profit they are in reserves and surplus, and only the contribution "
           "the partners' record says was received stands apart."]
    partners = sum(p.paise for p in now.placed if appropriation_kind(p.name))
    if partners:
        from domain.money_sentence import rupee_text
        out.append(f"{rupee_text(partners)} of partners' remuneration and interest on capital is in the expenses, as the books charge it. The form does not say where it goes.")
    return out

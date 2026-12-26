"""The balance sheet and the statement of profit and loss of a company that follows Ind AS, in the form of Schedule III Division II
(POST-B-342).

Division II, inserted by G.S.R. 404(E) of 6-4-2016 and amended by G.S.R. 1022(E) of 11-10-2018 and 207(E) of 24-3-2021, is for "a company
whose financial statements are drawn up in compliance of the Companies (Indian Accounting Standards) Rules, 2015". Its text is stored at
`docs/compliance/sources/companies-act/companies-act-2013-schedule-iii.txt` and every caption below is that text's own.

WHICH COMPANY IT IS FOR IS A FACT THE CA RECORDS
    The product never works out who must follow Ind AS: that turns on net worth, listing and group, and none of it is held here. See
    `services/ind_as_service`.

WHAT IT IS MADE FROM
    The year-end engine's own balances (`generate_financial_statements(..., with_accounts=True)`), so every total here is that engine's
    total. This module only decides which Division II line each account's balance is shown on.

HOW AN ACCOUNT GETS ITS LINE, in this order
    1. `chosen`: the CA picked it (`chart_of_accounts.ind_as_line`).
    2. `words`: the account's own name or type says which of Division II's lines it is, by a rule in `_WORDS`. Shown to the CA as a
       reading, with the accounts it reached.
    3. `same`: Division I's caption and Division II's hold the same thing (Inventories, Trade payables).
    4. `open`: Division II splits what Division I shows as one figure and nothing says which part this is. The balance is on a line of
       its own in the right section, called "Not placed yet", so the statement still adds up and nobody has chosen for the CA.

    Division I's "Short-term loans and advances", for one, is spread over Loans, Other financial assets, Current tax assets and Other
    current assets.

FINANCIAL OR NOT
    Division II takes the terms from the Ind AS (General Instructions, note 8), and Ind AS 32 is not stored here. What `_WORDS` settles
    rests on ICAI's own study texts on Ind AS 32 (`docs/compliance/sources/icai/README.md`), a secondary source: tax balances are
    statutory and not contractual, so they are neither financial assets nor financial liabilities; prepaid expenses and advances for goods
    or services are not financial assets; deposits given and loans are. That is why each such account is shown as a reading.

WHAT IT DOES NOT DO
    * Measure anything again. Fair values, expected credit losses, lease liabilities and the change-over to Ind AS are in these figures only
      if somebody posted them.
    * Prepare the statement of changes in equity, or earnings per share.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any, Iterable, Mapping, Optional

from domain.reporting.schedule_iii import NO_COMPARATIVES_REASON, fold_subtype, round_section, round_to_unit
from domain.reporting.year_end_lines import BS_ASSET_LINES, BS_EQUITY_LIABILITY_LINES, is_balance_sheet_line, normal_balance_for

BALANCE_SHEET, PROFIT_LOSS = "balance_sheet", "profit_loss"


@dataclass(frozen=True)
class Line:
    """One line of Division II's face."""
    code: str
    caption: str        # as the face prints it, with "Financial assets:" or "Financial liabilities:" before the lines under that heading
    section: str
    normal: str         # "debit" or "credit": which side a positive figure is

    @property
    def statement(self) -> str:
        return PROFIT_LOSS if self.section in _PL_SECTIONS else BALANCE_SHEET


#: The sections of the balance sheet in the order Division II prints them, which puts the assets first.
ASSET_SECTIONS = (("non_current_assets", "Non-current assets"), ("current_assets", "Current assets"))
EQUITY_LIABILITY_SECTIONS = (("equity", "Equity"), ("non_current_liabilities", "Non-current liabilities"),
                             ("current_liabilities", "Current liabilities"))
_PL_SECTIONS = ("income", "expenses", "exceptional", "tax", "discontinued", "oci")
_SECTION_NAMES = {**dict(ASSET_SECTIONS), **dict(EQUITY_LIABILITY_SECTIONS), "income": "Income", "expenses": "Expenses",
                  "exceptional": "Exceptional items", "tax": "Tax expense", "discontinued": "Discontinued operations",
                  "oci": "Other comprehensive income"}


def _lines(section: str, normal: str, *pairs: tuple[str, str]) -> tuple[Line, ...]:
    return tuple(Line(code, caption, section, normal) for code, caption in pairs)


LINES: tuple[Line, ...] = (
    *_lines("non_current_assets", "debit",
            ("property_plant_and_equipment", "Property, Plant and Equipment"),
            ("capital_work_in_progress", "Capital work-in-progress"),
            ("investment_property", "Investment Property"),
            ("goodwill", "Goodwill"),
            ("other_intangible_assets", "Other Intangible assets"),
            ("intangible_assets_under_development", "Intangible assets under development"),
            ("biological_assets", "Biological Assets other than bearer plants"),
            ("non_current_investments", "Financial Assets: Investments"),
            ("non_current_trade_receivables", "Financial Assets: Trade receivables"),
            ("non_current_loans", "Financial Assets: Loans"),
            ("other_non_current_financial_assets", "Financial Assets: Others"),
            ("deferred_tax_assets", "Deferred tax assets (net)"),
            ("other_non_current_assets", "Other non-current assets")),
    *_lines("current_assets", "debit",
            ("inventories", "Inventories"),
            ("current_investments", "Financial Assets: Investments"),
            ("trade_receivables", "Financial Assets: Trade receivables"),
            ("cash_and_cash_equivalents", "Financial Assets: Cash and cash equivalents"),
            ("other_bank_balances", "Financial Assets: Bank balances other than cash and cash equivalents"),
            ("current_loans", "Financial Assets: Loans"),
            ("other_current_financial_assets", "Financial Assets: Others"),
            ("current_tax_assets", "Current Tax Assets (Net)"),
            ("other_current_assets", "Other current assets")),
    *_lines("equity", "credit",
            ("equity_share_capital", "Equity Share capital"),
            ("other_equity", "Other Equity")),
    *_lines("non_current_liabilities", "credit",
            ("non_current_borrowings", "Financial Liabilities: Borrowings"),
            ("non_current_lease_liabilities", "Financial Liabilities: Lease liabilities"),
            ("non_current_trade_payables", "Financial Liabilities: Trade payables"),
            ("other_non_current_financial_liabilities", "Financial Liabilities: Other financial liabilities"),
            ("non_current_provisions", "Provisions"),
            ("deferred_tax_liabilities", "Deferred tax liabilities (Net)"),
            ("other_non_current_liabilities", "Other non-current liabilities")),
    *_lines("current_liabilities", "credit",
            ("current_borrowings", "Financial Liabilities: Borrowings"),
            ("current_lease_liabilities", "Financial Liabilities: Lease liabilities"),
            ("trade_payables", "Financial Liabilities: Trade payables"),
            ("other_current_financial_liabilities", "Financial Liabilities: Other financial liabilities"),
            ("other_current_liabilities", "Other current liabilities"),
            ("current_provisions", "Provisions"),
            ("current_tax_liabilities", "Current Tax Liabilities (Net)")),
    *_lines("income", "credit",
            ("revenue_from_operations", "Revenue From Operations"),
            ("other_income", "Other Income")),
    *_lines("expenses", "debit",
            ("cost_of_materials_consumed", "Cost of materials consumed"),
            ("purchases_of_stock_in_trade", "Purchases of Stock-in-Trade"),
            ("changes_in_inventories", "Changes in inventories of finished goods, Stock-in-Trade and work-in-progress"),
            ("employee_benefits_expense", "Employee benefits expense"),
            ("finance_costs", "Finance costs"),
            ("depreciation_and_amortization", "Depreciation and amortization expense"),
            ("other_expenses", "Other expenses")),
    *_lines("exceptional", "debit", ("exceptional_items", "Exceptional Items")),
    *_lines("tax", "debit", ("current_tax", "Current tax"), ("deferred_tax", "Deferred tax")),
    Line("discontinued_operations", "Profit/(loss) from discontinued operations", "discontinued", "credit"),
    Line("discontinued_operations_tax", "Tax expense of discontinued operations", "discontinued", "debit"),
    Line("oci_not_reclassified", "Items that will not be reclassified to profit or loss", "oci", "credit"),
    Line("oci_not_reclassified_tax", "Income tax relating to items that will not be reclassified to profit or loss", "oci", "debit"),
    Line("oci_reclassified", "Items that will be reclassified to profit or loss", "oci", "credit"),
    Line("oci_reclassified_tax", "Income tax relating to items that will be reclassified to profit or loss", "oci", "debit"),
)
LINE_BY_CODE = {ln.code: ln for ln in LINES}
CODES = frozenset(LINE_BY_CODE)

#: A year-end line and the Division II line that holds the same thing. None: Division II splits it, so a balance on it is `open` until a
#: word or the CA settles it. Every year-end line is a key (a test holds that).
SAME: dict[str, Optional[str]] = {
    "tangible_assets": "property_plant_and_equipment", "intangible_assets": "other_intangible_assets",
    "capital_wip": "capital_work_in_progress", "intangible_assets_under_development": "intangible_assets_under_development",
    "long_term_investments": "non_current_investments", "deferred_tax_assets": "deferred_tax_assets",
    "long_term_loans_and_advances": None, "other_non_current_assets": None,
    "current_investments": "current_investments", "inventories": "inventories", "trade_receivables": "trade_receivables",
    "cash_and_bank": "cash_and_cash_equivalents", "short_term_loans_and_advances": None, "other_current_assets": None,
    # Share application money and money received against share warrants are columns of B. Other Equity in Division II's statement of
    # changes in equity, and neither has a line on its balance sheet.
    "share_capital": "equity_share_capital", "reserves_and_surplus": "other_equity", "share_warrants": "other_equity",
    "share_application_money": "other_equity",
    "long_term_borrowings": "non_current_borrowings", "deferred_tax_liabilities": "deferred_tax_liabilities",
    "other_long_term_liabilities": None, "long_term_provisions": "non_current_provisions",
    "short_term_borrowings": "current_borrowings", "trade_payables": "trade_payables", "other_current_liabilities": None,
    "short_term_provisions": "current_provisions",
    "revenue_from_operations": "revenue_from_operations", "other_income": "other_income",
    "cost_of_materials_consumed": "cost_of_materials_consumed", "purchases_of_stock_in_trade": "purchases_of_stock_in_trade",
    "changes_in_inventories": "changes_in_inventories", "employee_benefit_expense": "employee_benefits_expense",
    "finance_costs": "finance_costs", "depreciation_and_amortisation": "depreciation_and_amortization",
    "other_expenses": "other_expenses", "exceptional_items": "exceptional_items", "current_tax": "current_tax",
    "deferred_tax": "deferred_tax",
}

#: The section a line's balance waits in until it is placed, and what Division I calls it.
OPEN_SECTION = {
    "long_term_loans_and_advances": "non_current_assets", "other_non_current_assets": "non_current_assets",
    "long_term_investments": "non_current_assets",
    "short_term_loans_and_advances": "current_assets", "other_current_assets": "current_assets", "cash_and_bank": "current_assets",
    "share_capital": "equity", "other_long_term_liabilities": "non_current_liabilities",
    "other_current_liabilities": "current_liabilities",
}
DIVISION_I_CAPTION = {
    "long_term_loans_and_advances": "Long-term loans and advances", "other_non_current_assets": "Other non-current assets",
    "long_term_investments": "Non-current investments", "short_term_loans_and_advances": "Short-term loans and advances",
    "other_current_assets": "Other current assets", "cash_and_bank": "Cash and cash equivalents", "share_capital": "Share capital",
    "other_long_term_liabilities": "Other Long-term liabilities", "other_current_liabilities": "Other current liabilities",
}

_NC_ASSET, _C_ASSET = ("long_term_loans_and_advances", "other_non_current_assets"), ("short_term_loans_and_advances", "other_current_assets")
_NC_LIAB, _C_LIAB = ("other_long_term_liabilities",), ("other_current_liabilities",)
_GST = r"\b(gst|cgst|sgst|igst|utgst|gstin|itc|input tax|cess)\b"
_INCOME_TAX = (r"\b(tds|tcs) (receivable|recoverable)\b|\badvance (income )?tax\b|\bincome tax\b|\bself assessment tax\b"
               r"|\bprovision for tax(ation)?\b")
_PAYROLL_DUES = r"\b(tds|tcs|pf|epf|esi|esic|pt|provident fund|professional tax|labour welfare fund|lwf)\b"
_OPEN = None


@dataclass(frozen=True)
class _Rule:
    lines: tuple[str, ...]
    says: str                      # a pattern over the account's type and name
    line: Optional[str]            # None: the words say it is NOT the ordinary case, and not which other one
    unless: Optional[str] = None


#: Read top to bottom, first match wins. Each rests on the text of Division II's own notes or on the ICAI texts named above.
_WORDS: tuple[_Rule, ...] = (
    # Division II has a line for each, and Division I folds them into the caption on the left.
    _Rule(("intangible_assets",), r"\bgoodwill\b", "goodwill"),
    _Rule(("tangible_assets", "long_term_investments"), r"\binvestment propert(y|ies)\b", "investment_property"),
    # Land or a building among the investments may be Investment Property: that turns on why it is held, which the ledger does not say.
    _Rule(("long_term_investments",), r"\b(land|building|flat|premises|property|plot)\b", _OPEN),
    _Rule(("tangible_assets",), r"\bbiological assets?\b|\blivestock\b", "biological_assets", unless=r"\bbearer\b"),
    # Preference shares are equity or a borrowing by their terms, which the ledger does not hold.
    _Rule(("share_capital",), r"\bpreference\b", _OPEN),
    # A deposit, or money that is earmarked, is not on the face of it a cash equivalent. Which of the other lines it is turns on its term.
    _Rule(("cash_and_bank",), r"\b(fixed deposits?|term deposits?|deposits?|fdr?|margin|earmarked|unpaid dividend)\b", _OPEN),
    _Rule(("long_term_borrowings",) + _NC_LIAB, r"\blease (liabilit|obligation)", "non_current_lease_liabilities"),
    _Rule(("short_term_borrowings",) + _C_LIAB, r"\blease (liabilit|obligation)", "current_lease_liabilities"),
    # Income tax has its own line on each side; Division II prints it among the current items only.
    _Rule(_C_ASSET, _INCOME_TAX, "current_tax_assets", unless=r"\bdeferred\b"),
    _Rule(_C_LIAB, _INCOME_TAX, "current_tax_liabilities", unless=r"\bdeferred\b"),
    # Statutory, not contractual, so not a financial instrument.
    _Rule(_C_ASSET, _GST, "other_current_assets"),
    _Rule(_C_LIAB, _GST + "|" + _PAYROLL_DUES, "other_current_liabilities"),
    # Notes IX and VI: capital advances are other non-current assets, and advances other than capital advances other current ones. An advance
    # that buys goods or services brings no cash.
    _Rule(_NC_ASSET, r"\bcapital advances?\b|\bprepaid\b", "other_non_current_assets"),
    _Rule(_C_ASSET, r"\bprepaid\b|\badvances? (to|for) (suppliers?|vendors?|creditors?|purchases?)\b|\b(supplier|vendor) advances?\b",
          "other_current_assets"),
    _Rule(_NC_ASSET, r"\b(security|tender|earnest money|rent|electricity|telephone) deposits?\b", "other_non_current_financial_assets"),
    _Rule(_C_ASSET, r"\b(security|tender|earnest money|rent|electricity|telephone) deposits?\b|\binterest accrued\b",
          "other_current_financial_assets"),
    # A ledger called "Loans & Advances" holds both, so the word advance leaves it open.
    _Rule(_NC_ASSET, r"\bloans?\b", "non_current_loans", unless=r"\badvances?\b"),
    _Rule(_C_ASSET, r"\bloans?\b", "current_loans", unless=r"\badvances?\b"),
    # The note on other financial liabilities names interest accrued and unpaid dividends; the note on other current liabilities names
    # revenue received in advance and other advances. A deposit received is a contractual debt.
    _Rule(_C_LIAB, r"\binterest accrued\b|\bunpaid dividends?\b|\bsecurity deposits?\b|\bdeposits? received\b",
          "other_current_financial_liabilities"),
    _Rule(_NC_LIAB, r"\binterest accrued\b|\bsecurity deposits?\b|\bdeposits? received\b", "other_non_current_financial_liabilities"),
    _Rule(_C_LIAB, r"\badvances? (from|received)\b|\bcustomer advances?\b|\breceived in advance\b|\bdeferred revenue\b|\bunearned\b",
          "other_current_liabilities"),
    # Division I's year-end line for tax does not part the two; the ledger's name does.
    _Rule(("current_tax",), r"\bdeferred\b", "deferred_tax"),
)

#: Written under the statement for an account the rules above placed.
READING = ("Placed by what the account is called. Tax balances are statutory and not contractual, so they are not financial assets or "
           "liabilities; deposits and loans are. Change any that is wrong.")
LEDGER_ONLY = ("These are the ledger's balances laid out in Division II's form. Nothing is measured again: fair values, expected credit "
               "losses, leases and the change-over to Ind AS are in the figures only if they have been posted.")
NOT_PREPARED = "The statement of changes in equity and earnings per share, which Division II also asks for, are not prepared here."
NIL_LINES = "Lines with nothing in either year are left out."
NOT_NETTED = ("Current tax is shown as an asset and as a liability, each as the ledger holds it. The Schedule prints one net figure where they "
              "may be set off.")


def words_of(account: Mapping[str, Any]) -> str:
    """The account's type and name as one folded text: lower case, dashes and ampersands as spaces."""
    text = f"{account.get('account_subtype') or ''} {account.get('account_name') or ''}"
    return " ".join(re.sub(r"[&/().,]", " ", fold_subtype(text)).split())


def choice_fits(schedule_line: str, code: Optional[str]) -> bool:
    """Whether a chosen Division II line is on the statement this account is on. A balance sheet account cannot be shown in the profit and
    loss account, or the other way round, without the two statements ceasing to agree."""
    line = LINE_BY_CODE.get(code or "")
    if line is None:
        return False
    on_sheet = schedule_line in BS_ASSET_LINES or schedule_line in BS_EQUITY_LIABILITY_LINES
    return (line.statement == BALANCE_SHEET) == on_sheet


def place(schedule_line: str, account: Mapping[str, Any]) -> tuple[Optional[str], str]:
    """(the Division II line, how it was arrived at). None with `open`: not placed yet."""
    chosen = account.get("ind_as_line")
    if chosen and choice_fits(schedule_line, chosen):
        return chosen, "chosen"
    text = words_of(account)
    for rule in _WORDS:
        if schedule_line in rule.lines and re.search(rule.says, text) and not (rule.unless and re.search(rule.unless, text)):
            return (rule.line, "words") if rule.line else (None, "open")
    same = SAME[schedule_line]
    return (same, "same") if same else (None, "open")


def _open_code(schedule_line: str) -> str:
    return f"open:{schedule_line}"


def _signed(schedule_line: str, code: str, paise: int) -> int:
    """A balance signed for the Division II line it lands on: a debit is positive on an asset and negative on a liability."""
    return paise if normal_balance_for(schedule_line) == LINE_BY_CODE[code].normal else -paise


@dataclass(frozen=True)
class Placed:
    amounts: dict[str, int]        # by Division II code, or "open:<year-end line>"
    accounts: list[dict]


def place_year(statements: Mapping[str, Any], chart: Mapping[str, Mapping[str, Any]]) -> Placed:
    """One year's balances on Division II's lines. `statements` is the year-end engine's answer with its accounts.

    What the engine shows on a line and no account holds (the surplus of earlier years and this year's profit, which are computed and
    belong to Reserves and surplus) goes where the line goes, so the totals here are the engine's whatever the accounts are."""
    bs, pl = statements["balance_sheet"], statements["profit_loss"]
    left: dict[str, int] = {k: int(v or 0) for part in (bs["equity_and_liabilities"], bs["assets"], pl["income"], pl["expenses"])
                            for k, v in part.items()}
    left["current_tax"], left["deferred_tax"] = int(pl.get("current_tax_paise") or 0), int(pl.get("deferred_tax_paise") or 0)
    left["exceptional_items"] = int(pl.get("exceptional_items_paise") or 0)
    amounts: dict[str, int] = {}
    accounts: list[dict] = []

    def add(code: str, paise: int) -> None:
        amounts[code] = amounts.get(code, 0) + paise

    for row in statements.get("accounts") or []:
        line, paise = row["schedule_line"], int(row.get("balance_paise") or 0)
        if not paise or line not in SAME:
            continue
        account = chart.get(row["account_id"]) or {}
        code, basis = place(line, account)
        left[line] = left.get(line, 0) - paise
        add(code or _open_code(line), _signed(line, code, paise) if code else paise)
        accounts.append({"account_id": row["account_id"], "account_code": account.get("account_code") or "",
                         "account_name": account.get("account_name") or "", "is_shared": account.get("client_id") is None,
                         "from_line": line, "line": code, "basis": basis, "paise": paise})
    for line, paise in left.items():
        if paise:
            same = SAME.get(line)
            add(same or _open_code(line), _signed(line, same, paise) if same else paise)
    return Placed(amounts, accounts)


# ── The document ──────────────────────────────────────────────────────────────

def _row(code: str, label: str, now: int, before: Optional[int], **more) -> dict:
    return {"code": code, "label": label, "paise": now, "indent": True, "prior_paise": before, **more}


def _codes_of(section: str) -> list[tuple[str, str]]:
    """Every line a section can hold, with its printed caption: Division II's, then the ones still waiting to be placed."""
    return ([(ln.code, ln.caption) for ln in LINES if ln.section == section]
            + [(_open_code(line), f"Not placed yet: {DIVISION_I_CAPTION[line]} (Division I)")
               for line, where in OPEN_SECTION.items() if where == section])


def _section(name: str, now: Mapping[str, int], before: Optional[Mapping[str, int]], *, heading: Optional[str] = None,
             total_label: Optional[str] = None, always: Iterable[str] = ()) -> dict:
    title = heading or _SECTION_NAMES[name]
    rows = []
    for code, caption in _codes_of(name):
        n, b = now.get(code, 0), (before.get(code, 0) if before is not None else None)
        if n or b or code in always:
            rows.append(_row(code, caption, n, b, **({"is_open": True} if code.startswith("open:") else {})))
    return {"heading": title, "lines": rows, "total_paise": sum(r["paise"] for r in rows), "total_label": total_label or f"Total {title}",
            "prior_total_paise": sum(r["prior_paise"] for r in rows) if before is not None else None}


def _profit_steps(a: Mapping[str, int]) -> dict[str, int]:
    """Items III to XV of the statement of profit and loss, from the amounts on its lines, whatever unit they are in."""
    def total(section: str) -> int:
        return sum(a.get(ln.code, 0) for ln in LINES if ln.section == section)
    income, expenses = total("income"), total("expenses")
    before_exceptional = income - expenses
    before_tax = before_exceptional - a.get("exceptional_items", 0)
    tax = total("tax")
    continuing = before_tax - tax
    discontinued = a.get("discontinued_operations", 0) - a.get("discontinued_operations_tax", 0)
    period = continuing + discontinued
    oci = (a.get("oci_not_reclassified", 0) - a.get("oci_not_reclassified_tax", 0)
           + a.get("oci_reclassified", 0) - a.get("oci_reclassified_tax", 0))
    return {"total_income": income, "total_expenses": expenses, "before_exceptional": before_exceptional, "before_tax": before_tax,
            "tax": tax, "continuing": continuing, "discontinued": discontinued, "period": period, "oci": oci,
            "comprehensive": period + oci}


def _after_expenses(now: Mapping[str, int], before: Optional[Mapping[str, int]]) -> list[dict]:
    """The rows under the expenses, V to XV. Discontinued operations and other comprehensive income only where a year holds some."""
    s, p = _profit_steps(now), (_profit_steps(before) if before is not None else None)

    def step(key: str, label: str) -> dict:
        return _row(key, label, s[key], p[key] if p else None, is_total=True)

    def line(code: str) -> dict:
        return _row(code, LINE_BY_CODE[code].caption, now.get(code, 0), before.get(code, 0) if before is not None else None)

    def held(section: str) -> bool:
        return any(now.get(ln.code) or (before or {}).get(ln.code) for ln in LINES if ln.section == section)

    rows = [step("before_exceptional", "Profit/(loss) before exceptional items and tax"), line("exceptional_items"),
            step("before_tax", "Profit/(loss) before tax"), line("current_tax"), line("deferred_tax"),
            step("continuing", "Profit/(loss) for the period from continuing operations")]
    if held("discontinued"):
        rows += [line("discontinued_operations"), line("discontinued_operations_tax"),
                 step("discontinued", "Profit/(loss) from discontinued operations (after tax)")]
    rows.append(step("period", "Profit/(loss) for the period"))
    if held("oci"):
        rows += [line(ln.code) for ln in LINES if ln.section == "oci"
                 and (now.get(ln.code) or (before or {}).get(ln.code))]
        rows.append(step("oci", "Other Comprehensive Income"))
    rows.append(step("comprehensive", "Total Comprehensive Income for the period"))
    return rows


def menu() -> list[dict]:
    """The lines a CA may choose for an account, under the section each is printed in."""
    out: list[dict] = []
    for name, title in _SECTION_NAMES.items():
        items = [{"code": ln.code, "caption": ln.caption} for ln in LINES if ln.section == name]
        out.append({"section": title, "statement": PROFIT_LOSS if name in _PL_SECTIONS else BALANCE_SHEET, "lines": items})
    return out


def _placements(now: Placed, before: Optional[Placed]) -> dict:
    """Which accounts still wait for the CA, and where every other one is and why. All of them are listed, because an exceptional item or an
    item of other comprehensive income sits in an ordinary expense or income account until the CA says so. An account is listed once, with
    both years' balances, whichever year holds one."""
    rows: dict[str, dict] = {}
    for key, year in (("paise", now), ("prior_paise", before)):
        for a in (year.accounts if year else []):
            row = rows.setdefault(a["account_id"], {**{k: v for k, v in a.items() if k != "paise"}, "paise": 0,
                                                    "prior_paise": 0 if before else None})
            row[key] = a["paise"]
    ordered = sorted(rows.values(), key=lambda r: (r["account_code"], r["account_name"]))
    for r in ordered:
        r["division_i_caption"] = DIVISION_I_CAPTION.get(r["from_line"])
        r["line_caption"] = LINE_BY_CODE[r["line"]].caption if r["line"] else None
        r["statement"] = BALANCE_SHEET if is_balance_sheet_line(r["from_line"]) else PROFIT_LOSS
    return {"open": [r for r in ordered if r["basis"] == "open"], "placed": [r for r in ordered if r["basis"] != "open"],
            "reading": READING, "menu": menu()}


def build(now: Placed, before: Optional[Placed], *, fy_start: str, fy_end: str,
          prior_period: Optional[Mapping[str, str]] = None) -> dict:
    """The Division II balance sheet and statement of profit and loss, in the shape the Schedule III report is drawn, exported and printed
    in, with `division` "II" and the rows below the expenses in `after_expenses`."""
    a, b = now.amounts, (before.amounts if before else None)
    assets = [_section(name, a, b) for name, _ in ASSET_SECTIONS]
    funds = [_section(name, a, b) for name, _ in EQUITY_LIABILITY_SECTIONS]
    income = _section("income", a, b, heading="Income", total_label="Total Income", always=("revenue_from_operations", "other_income"))
    expenses = _section("expenses", a, b, heading="Expenses", total_label="Total expenses")
    s, p = _profit_steps(a), (_profit_steps(b) if b is not None else None)

    def both(key: str, now_paise: int, before_paise: Optional[int]) -> dict:
        return {f"{key}_paise": now_paise, f"{key}_prior_paise": before_paise}

    def total(sections: list[dict]) -> int:
        return sum(sec["total_paise"] for sec in sections)

    def prior_total(sections: list[dict]) -> Optional[int]:
        return sum(sec["prior_total_paise"] for sec in sections) if b is not None else None

    notes = [LEDGER_ONLY, NOT_PREPARED, NIL_LINES]
    if any((y or {}).get("current_tax_assets") and (y or {}).get("current_tax_liabilities") for y in (a, b)):
        notes.append(NOT_NETTED)
    return {
        "division": "II",
        "period": {"fy_start": fy_start, "fy_end": fy_end},
        "balance_sheet": {
            "assets": assets, "equity_and_liabilities": funds,
            **both("total_assets", total(assets), prior_total(assets)),
            **both("total_equity_liabilities", total(funds), prior_total(funds)),
            "is_balanced": total(assets) == total(funds),
        },
        "profit_and_loss": {
            "revenue": [income], "expenses": [expenses],
            **both("total_revenue", s["total_income"], p["total_income"] if p else None),
            **both("total_expenses", s["total_expenses"], p["total_expenses"] if p else None),
            **both("profit_before_tax", s["before_tax"], p["before_tax"] if p else None),
            **both("tax_expense", s["tax"], p["tax"] if p else None),
            # Of the period, other comprehensive income apart: what Division I calls profit after tax.
            **both("profit_after_tax", s["period"], p["period"] if p else None),
            "after_expenses": _after_expenses(a, b),
        },
        "comparatives": ({"present": True, "period": dict(prior_period or {}), "reason": None} if before
                         else {"present": False, "period": None, "reason": NO_COMPARATIVES_REASON}),
        "placement": _placements(now, before),
        "notes": notes,
    }


def with_rounding(doc: dict, unit: str, label: str) -> dict:
    """The document with every figure also in the unit the statements are printed in (General Instructions, note 5: one unit, used
    uniformly), as `rounded` and `prior_rounded` beside the paise.

    Each side of the balance sheet is rounded as ONE column, so its lines add up to a total rounded from the true one, and the two totals
    stay equal because the true ones are. In the profit and loss account the lines are rounded and every step is worked from them, so the
    page adds up."""
    def round_rows(rows: list[dict], key: str, out: str) -> dict[str, int]:
        if any(r[key] is None for r in rows):
            return {}
        done = round_section({r["code"]: int(r[key]) for r in rows}, unit)
        for r in rows:
            r[out] = done[r["code"]]
        return done

    bs, pl = doc["balance_sheet"], doc["profit_and_loss"]
    years = [("paise", "rounded", "total_paise", "total_rounded")]
    if doc["comparatives"]["present"]:
        years.append(("prior_paise", "prior_rounded", "prior_total_paise", "prior_total_rounded"))
    for key, out, _total, total_out in years:
        for side in ("assets", "equity_and_liabilities"):
            round_rows([r for sec in bs[side] for r in sec["lines"]], key, out)
            for sec in bs[side]:
                sec[total_out] = sum(r[out] for r in sec["lines"])
        amounts: dict[str, int] = {}
        for sec in (*pl["revenue"], *pl["expenses"]):
            amounts.update(round_rows(sec["lines"], key, out))
            sec[total_out] = sum(r[out] for r in sec["lines"])
        for r in pl["after_expenses"]:
            if not r.get("is_total"):
                amounts[r["code"]] = round_to_unit(int(r[key]), unit)
        steps = _profit_steps(amounts)
        for r in pl["after_expenses"]:
            r[out] = steps[r["code"]] if r.get("is_total") else amounts[r["code"]]
    prior = doc["comparatives"]["present"]
    for name, side in (("total_assets", "assets"), ("total_equity_liabilities", "equity_and_liabilities")):
        bs[f"{name}_rounded"] = sum(sec["total_rounded"] for sec in bs[side])
        bs[f"{name}_prior_rounded"] = sum(sec["prior_total_rounded"] for sec in bs[side]) if prior else None
    doc["rounding"] = {"unit": unit, "label": label}
    return doc

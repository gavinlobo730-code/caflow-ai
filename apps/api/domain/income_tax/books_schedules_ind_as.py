"""Part A-BS and Part A-P&L of ITR-6 for a company that follows Ind AS, from the books laid out in Schedule III Division II (POST-B-342).

ITR-6 carries two sets of statements. "Part A-BS - Ind AS" and the Ind AS manufacturing, trading and profit and loss accounts are for "a
company whose financial statements are drawn up in compliance to the Indian Accounting Standards", and the portal takes one set or the
other: its validation rules 13 and 14 for assessment year 2026-27 close the Division I parts to a company that answers Yes to that question
and the Ind AS parts to one that answers No. Until this module a company that follows Ind AS was offered the parts closed to it.

THE FIGURES are `domain/reporting/ind_as.place_year`'s, the lines its Schedule III report prints, so the return and the statements agree.
THE BOXES are read from the printed form (G.S.R. 230(E), stored under docs/compliance/sources/income-tax) and each path is held to the
Department's schema by a test. The rules of `books_schedules` stand: a line is in one box or listed with the reason it is in none, a total
the form splits is shown as a total, and nothing is guessed. What the form leaves open here:

  * LEASE LIABILITIES. The form still has the finance lease rows of the older standard ("Long term maturities of finance lease
    obligations", "Current maturities of finance lease obligations") and no row for the lease liabilities Division II prints.
  * EXCEPTIONAL ITEMS AND DISCONTINUED OPERATIONS. The form strikes profit before tax from its heads of expenditure (item 53) and has no
    row for either, so both are listed. Its own profit figures are shown with them inside, which is what item 62 then needs.
  * AN ACCOUNT NOT PLACED ON DIVISION II YET is in no box until the CA chooses its line on the Schedule III report.

THE MANUFACTURING, TRADING AND PROFIT AND LOSS ACCOUNTS ARE FILLED FROM THE HEADS OF THE RETURN TOO (POST-A-956). The Ind AS accounts have the boxes of
the ordinary ones, name for name, but for the two names of the list of other income and for other comprehensive income (a test compares the two in the
schema). So `profit_loss_by_head` hands `books_profit_loss` the same accounts on the lines Division II gave them, and puts its answer on the Ind AS parts.

# CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT to the Income Tax Portal
"""
from __future__ import annotations

import re
from dataclasses import replace
from typing import Any, Mapping, Optional, Sequence

from domain.income_tax import books_profit_loss as heads_of
from domain.income_tax import books_schedules as books
from domain.income_tax import itr_heads
from domain.income_tax.books_schedules import Part, Slot, Unplaced
from domain.reporting import ind_as

FORM = "ITR-6"
LAYOUT = "schedule_iii_division_ii"
FRAMEWORK = "Ind AS (Schedule III, Division II)"

_FUNDS_SECTIONS = tuple(name for name, _ in ind_as.EQUITY_LIABILITY_SECTIONS)
_ASSET_SECTIONS = tuple(name for name, _ in ind_as.ASSET_SECTIONS)

_NOT_SPLIT = "The books hold this line whole; the form splits it into its parts, which the books do not record."
_NOT_SPLIT_EQUITY = ("The books keep other equity as one line: the reserves, the surplus of earlier years, this year's profit and any money "
                     "received for shares not yet issued. The form takes each reserve and the retained earnings apart.")
_NOT_SPLIT_BORROWINGS = ("The books record neither whether a loan is secured, nor its currency, nor who lent it, which is how the form splits "
                         "borrowings. The current maturities of a long-term debt have a row of their own under other financial liabilities, and "
                         "Division II keeps them in current borrowings.")
_NOT_SPLIT_INVESTMENTS = ("The books record neither whether a security is listed nor its kind (equity, preference, debentures, mutual funds), "
                          "which is how the form splits investments.")
_NOT_SPLIT_LOANS = "The books do not record which loans are security deposits and which were given to related parties, which is how the form splits them."
_NOT_SPLIT_DEBTORS = "The books keep trade receivables as one line. The form takes the secured, the unsecured and the doubtful apart."
_LEASE = ("The form has no row for lease liabilities. It has \"{row}\" under {where}, which is the row of the older leases standard, and "
          "a row for other financial liabilities. Which one takes this balance is for the CA.")
_NO_ROW = ("The form has no row for {what}. It takes profit before tax from its own heads of income and expenditure (item 53), so what makes up "
           "this figure is keyed under those heads. Profit before tax and profit after tax are shown here with it inside.")
_NOT_PLACED = "Not on a line of Division II yet, so in no box here. Choose the line for each account on the Schedule III report."

_EL = "PARTA_BSIndAS.EquityAndLiablities"      # the Department's spelling
_NCL, _CL = _EL + ".Liabilities.NonCurrLiabilities", _EL + ".Liabilities.CurrentLiabilities"
_NCA, _CA = "PARTA_BSIndAS.Assets.NonCurrAssets", "PARTA_BSIndAS.Assets.CurrentAssets"
_PPE, _FA = _NCA + ".PropertyPlantEquip", _NCA + ".PropertyPlantEquip.FinancialAssets"


def _line(code: str, path: str, **more: Any) -> Slot:
    return Slot(code, ind_as.LINE_BY_CODE[code].caption, path, (code,), **more)


def _group(code: str, container: str, total: str, question: str = _NOT_SPLIT) -> Slot:
    return _line(code, f"{container}.{total}", group=container, question=question)


LIABILITY_SLOTS: tuple[Slot, ...] = (
    _group("equity_share_capital", _EL + ".Equity.EquityShareCapital", "TotShareCapital"),
    _group("other_equity", _EL + ".Equity.OtherEquityReserv", "TotResrNRetEar", _NOT_SPLIT_EQUITY),
    _group("non_current_borrowings", _NCL + ".FinancialLiabilities", "TotalLTBorrowings", _NOT_SPLIT_BORROWINGS),
    _line("non_current_trade_payables", _NCL + ".FinancialLiabilities.TradePayables"),
    _line("other_non_current_financial_liabilities", _NCL + ".FinancialLiabilities.OtherFinancialLiab"),
    _group("non_current_provisions", _NCL + ".Provisions", "TotalProvisions"),
    _line("deferred_tax_liabilities", _NCL + ".DefrdTaxCurrLiabilites"),
    _group("other_non_current_liabilities", _NCL + ".OtherNonCurLiabilites", "TotalOthNonCurrLiab"),
    _group("current_borrowings", _CL + ".FinancialLiabBorrowings", "TotalBorrowings", _NOT_SPLIT_BORROWINGS),
    _line("trade_payables", _CL + ".FinancialLiabBorrowings.TradePayables"),
    _group("other_current_financial_liabilities", _CL + ".OthFinancialLiabilities", "TotOthFinancialLiab"),
    _group("other_current_liabilities", _CL + ".OtherCuurLiabilities", "TotalOthCurrLiab"),
    _group("current_provisions", _CL + ".Provosions", "TotalProvosions"),
    _line("current_tax_liabilities", _CL + ".CurrTaxLiabilities"),
)

ASSET_SLOTS: tuple[Slot, ...] = (
    _line("property_plant_and_equipment", _PPE + ".NetBlock",
          parts=(Part(_PPE + ".GrossBlock", "Gross block", register="gross_tangible_assets"),
                 Part(_PPE + ".Depreciation", "Depreciation", register="accumulated_tangible_assets"))),
    _line("capital_work_in_progress", _PPE + ".CapWrkProg"),
    _line("investment_property", _PPE + ".InvstPropNetBlock"),
    _line("goodwill", _PPE + ".GoodWlNetBlock"),
    _line("other_intangible_assets", _PPE + ".OthIntAstNetBlock",
          parts=(Part(_PPE + ".OthIntAstGrossBlock", "Gross block", register="gross_intangible_assets"),
                 Part(_PPE + ".OthIntAstAmortisation", "Amortisation", register="accumulated_intangible_assets"))),
    _line("intangible_assets_under_development", _PPE + ".IntAstUndrDevlpmnt"),
    _line("biological_assets", _PPE + ".BioAstNetBlock"),
    _group("non_current_investments", _FA + ".Investments", "TotalNonCurrentInvst", _NOT_SPLIT_INVESTMENTS),
    _group("non_current_trade_receivables", _FA + ".TradeReceivables", "TotalTradeReceivbls", _NOT_SPLIT_DEBTORS),
    _group("non_current_loans", _FA + ".Loans", "TotalLoans", _NOT_SPLIT_LOANS),
    _group("other_non_current_financial_assets", _FA + ".OtherFinacialAssets", "TotalOthFinancialAsst"),
    _line("deferred_tax_assets", _FA + ".OtherFinacialAssets.DefrdTaxAsst"),
    _group("other_non_current_assets", _FA + ".OtherNonCurrentAssets", "TotalNonCurrAsst"),
    _group("inventories", _CA + ".Inventories", "TotalInventories"),
    _group("current_investments", _CA + ".FinancialAssets.Investments", "TotalCurrentInvst", _NOT_SPLIT_INVESTMENTS),
    _group("trade_receivables", _CA + ".FinancialAssets.TradeReceivables", "TotalTradeReceivbls", _NOT_SPLIT_DEBTORS),
    _group("cash_and_cash_equivalents", _CA + ".FinancialAssets.CashEquivalents", "TotalCashEquivalents"),
    _line("other_bank_balances", _CA + ".FinancialAssets.CashEquivalents.BankBalanceOther"),
    _group("current_loans", _CA + ".FinancialAssets.Loans", "TotalLoans", _NOT_SPLIT_LOANS),
    _line("other_current_financial_assets", _CA + ".FinancialAssets.OtherFinancialAsst"),
    _line("current_tax_assets", _CA + ".FinancialAssets.CurrentTaxAsst"),
    _group("other_current_assets", _CA + ".FinancialAssets.OtherCurrentAssets", "TotalOthCurrentAsst"),
)

BS_UNPLACED: tuple[Unplaced, ...] = (
    Unplaced("non_current_lease_liabilities", _LEASE.format(row="Long term maturities of finance lease obligations", where="borrowings")),
    Unplaced("current_lease_liabilities", _LEASE.format(row="Current maturities of finance lease obligations", where="other financial liabilities")),
)

# The form's own names for the two heads Division II spells its own way, and the same boxes as the Division I account under another part.
_AS_DIVISION_II = {"employee_benefit_expense": "employee_benefits_expense", "depreciation_and_amortisation": "depreciation_and_amortization"}


def _ind_as_path(path: Optional[str]) -> Optional[str]:
    return path and path.replace("PARTA_PL.", "PARTA_PLIndAS.", 1)


def _oci(kind: str, title: str, container: str, total: str, tax_box: str) -> Slot:
    path = f"PARTA_PLIndAS.OtherComprnsvInc.{container}"
    return Slot(kind, title, f"{path}.{total}", (kind, f"{kind}_tax"), group=path,
                parts=(Part(f"{path}.{tax_box}", ind_as.LINE_BY_CODE[f"{kind}_tax"].caption, (f"{kind}_tax",)),),
                question="The form takes each kind of item apart (revaluation surplus, defined benefit plans, equity instruments, hedges and the "
                         "rest), which the books do not record.",
                note="The tax is entered with its sign: a charge is a minus figure, because the form's total is the sum of the rows.")


PL_SLOTS: tuple[Slot, ...] = (
    *(replace(s, key=_AS_DIVISION_II.get(s.key, s.key), path=_ind_as_path(s.path) or "", group=_ind_as_path(s.group),
              lines=tuple(_AS_DIVISION_II.get(n, n) for n in s.lines)) for s in books._pl_slots(FORM)),
    _oci("oci_not_reclassified", "Items that will not be reclassified to P&L", "ItemsNotReclsfdPnL", "TotalNotPnL", "IncomeTaxNotPnL"),
    _oci("oci_reclassified", "Items that will be reclassified to P&L", "ItemsReclsfdPnL", "TotalPnL", "IncomeTaxReclsPnL"),
)
_DISCONTINUED = ("discontinued_operations", "discontinued_operations_tax")
PL_UNPLACED: tuple[Unplaced, ...] = (
    *books._PL_UNPLACED,
    Unplaced("discontinued_operations", _NO_ROW.format(what="discontinued operations")),
    Unplaced("discontinued_operations_tax",
             "The form has no row for the tax of a discontinued operation. It takes tax as the provision for current tax and the provision for "
             "deferred tax, so this figure is added to the one it is. Profit after tax is shown here with it taken off."),
)
_PL_INCOME = ("revenue_from_operations", "other_income")

LABELS: dict[str, str] = {
    **{ln.code: ln.caption for ln in ind_as.LINES},
    **{f"open:{line}": f"{caption} (Division I)" for line, caption in ind_as.DIVISION_I_CAPTION.items()},
}


def _sides() -> tuple[tuple[str, ...], tuple[str, ...], tuple[str, ...]]:
    """(the lines of equity and liabilities, of assets, of the profit and loss account), the ones waiting to be placed included."""
    def of(*sections: str) -> tuple[str, ...]:
        return tuple(code for name in sections for code, _ in ind_as._codes_of(name))
    return of(*_FUNDS_SECTIONS), of(*_ASSET_SECTIONS), of(*ind_as._PL_SECTIONS)


FUNDS_LINES, ASSET_LINES, PL_LINES = _sides()


def _unplaced(rows: tuple[Unplaced, ...], lines: Mapping[str, int], amounts: Mapping[str, int], side: str) -> list[dict]:
    """The lines the form has no box for, and any still waiting for the CA, which is listed only where it holds a balance."""
    out = [{"line": u.line, "label": LABELS[u.line], "amount_paise": amounts.get(u.line, 0), "side": side, "question": u.question}
           for u in rows if u.line in lines]
    return out + [{"line": code, "label": LABELS[code], "amount_paise": amounts[code], "side": side, "question": _NOT_PLACED}
                  for code in lines if code.startswith("open:") and amounts.get(code)]


def _slots(slots: tuple[Slot, ...], amounts: Mapping[str, int], register: Optional[dict]) -> tuple[list[dict], list[str]]:
    out, gaps = [], []
    for slot in slots:
        drawn, said = books._slot_out(FORM, slot, dict(amounts), register, LABELS)
        out.append(drawn)
        gaps += said
    return out, gaps


def _computed(path: str, label: str, paise: int) -> dict:
    return {**books._box(FORM, path, label, paise), "kind": "form_computes"}


def _balance_sheet(amounts: Mapping[str, int], register: Optional[dict]) -> dict:
    funds, said = _slots(LIABILITY_SLOTS, amounts, register)
    assets, more = _slots(ASSET_SLOTS, amounts, register)
    total_funds, total_assets = sum(amounts.get(c, 0) for c in FUNDS_LINES), sum(amounts.get(c, 0) for c in ASSET_LINES)
    return {
        "title": "Part A-BS — balance sheet (Ind AS)", "layout": LAYOUT,
        "liability_side_label": "Equity and liabilities", "asset_side_label": "Assets",
        "liability_slots": funds, "asset_slots": assets,
        "unplaced": (_unplaced(BS_UNPLACED, dict.fromkeys(FUNDS_LINES, 0), amounts, "liability")
                     + _unplaced((), dict.fromkeys(ASSET_LINES, 0), amounts, "asset")),
        "checks": [_computed(_EL + ".Equity.OtherEquityReserv.TotalEquity", "Total equity",
                             amounts.get("equity_share_capital", 0) + amounts.get("other_equity", 0)),
                   _computed(_CL + ".TotalEquityLiab", "Total equity and liabilities", total_funds),
                   _computed("PARTA_BSIndAS.Assets.TotalAssets", "Total assets", total_assets)],
        "reconciliation": {"total_equity_and_liabilities_paise": total_funds, "total_assets_paise": total_assets,
                           "difference_paise": total_funds - total_assets},
        "gaps": said + more,
    }


def _as_keyed(amounts: Mapping[str, int]) -> dict[str, int]:
    """The form adds the tax on other comprehensive income to the items above it, so a charge is entered as a minus figure (rules 159, 160)."""
    return {**amounts, **{c: -amounts.get(c, 0) for c in ("oci_not_reclassified_tax", "oci_reclassified_tax")}}


def _profit_loss(amounts: Mapping[str, int]) -> dict:
    slots, gaps = _slots(PL_SLOTS, _as_keyed(amounts), None)
    steps = ind_as._profit_steps(amounts)
    before_tax = steps["before_tax"] + amounts.get("discontinued_operations", 0)
    tax = steps["tax"] + amounts.get("discontinued_operations_tax", 0)
    paths = books._pl_paths(FORM)
    income = steps["total_income"] + amounts.get("discontinued_operations", 0)
    expense = steps["total_expenses"] + amounts.get("exceptional_items", 0)
    return {
        "title": "Part A-P&L — profit and loss account (Ind AS)",
        "slots": slots, "unplaced": _unplaced(PL_UNPLACED, dict.fromkeys(PL_LINES, 0), amounts, "expense"),
        "checks": [_computed(_ind_as_path(paths["pbt"]) or "", "Profit before tax", before_tax),
                   _computed(_ind_as_path(paths["pat"]) or "", "Profit after tax", steps["period"]),
                   _computed("PARTA_PLIndAS.OtherComprnsvInc.TotalComprIncome", "Total comprehensive income", steps["comprehensive"])],
        "gaps": gaps,
        "reconciliation": {"income_paise": income, "expense_paise": expense, "profit_before_tax_paise": income - expense, "tax_paise": tax,
                           "profit_after_tax_paise": income - expense - tax, "difference_paise": (income - expense) - before_tax},
    }


#: Division II's name of a line -> the ordinary statement's, for the lines the profit and loss account shares with it.
_AS_DIVISION_I = {_AS_DIVISION_II.get(n, n): n for n in (*books.PL_INCOME_LINES, *books.PL_EXPENSE_LINES, *books.PL_EXCEPTIONAL_LINES, *books.PL_TAX_LINES)}
_PARTS = re.compile(r"(?<![\w])(PARTA_PL|TradingAccount|ManufacturingAccount)(?=\.|$)")
#: The list of other income is the same box under another pair of names here.
_NAMED_IN_ORDINARY = next(list(h.named[:2]) for h in itr_heads.HEADS if h.key == "other_income_by_nature" and h.named)
_NAMED_HERE = ["OthersDesc", "OthersAmount"]


def shared_accounts(placed: ind_as.Placed, accounts: Sequence[Mapping[str, Any]]) -> list[dict]:
    """The income and expense accounts Division II keeps on a line the ordinary account has too, on that line and signed for it. An account the CA has put in
    other comprehensive income or in discontinued operations is in neither account and has no head of the return."""
    where = {str(a["account_id"]): a for a in placed.accounts}
    out = []
    for a in accounts:
        at = where.get(str(a["account_id"]))
        line = _AS_DIVISION_I.get((at or {}).get("line") or "")
        if at and line:
            out.append({**a, "schedule_line": line, "balance_paise": ind_as._signed(at["from_line"], at["line"], at["paise"])})
    return out


def _on_the_ind_as_parts(value: Any) -> Any:
    """An answer of the ordinary account with every box named on the Ind AS part, and every line by Division II's name."""
    if isinstance(value, str):
        return _PARTS.sub(r"\1IndAS", value)
    if isinstance(value, dict):
        out = {k: v if k in ("label", "note", "question", "name") else _on_the_ind_as_parts(v) for k, v in value.items()}
        if out.get("named_by") == _NAMED_IN_ORDINARY:
            out["named_by"] = _NAMED_HERE
        for k in ("line", "key"):
            if k in out:
                out[k] = _AS_DIVISION_II.get(out[k], out[k])
        return out
    return [_on_the_ind_as_parts(v) for v in value] if isinstance(value, list) else value


def profit_loss_by_head(placed: ind_as.Placed, accounts: Sequence[Mapping[str, Any]], stock: Optional[heads_of.Stock], assessment_year: str) -> dict:
    """The Ind AS manufacturing, trading and profit and loss accounts from the heads the CA has given the accounts, with other comprehensive income as before."""
    amounts, whole = placed.amounts, _profit_loss(placed.amounts)
    line = {ordinary: amounts.get(here, 0) for here, ordinary in _AS_DIVISION_I.items()}
    before_tax = sum(line[n] for n in books.PL_INCOME_LINES) - sum(line[n] for n in (*books.PL_EXPENSE_LINES, *books.PL_EXCEPTIONAL_LINES))
    ordinary = {"profit_loss": {
        "income": {n: line[n] for n in books.PL_INCOME_LINES}, "expenses": {n: line[n] for n in books.PL_EXPENSE_LINES},
        "exceptional_items_paise": line["exceptional_items"], "current_tax_paise": line["current_tax"], "deferred_tax_paise": line["deferred_tax"],
        "profit_before_tax_paise": before_tax, "profit_after_tax_paise": before_tax - sum(line[n] for n in books.PL_TAX_LINES)}}
    filled = heads_of.profit_loss(FORM, ordinary, shared_accounts(placed, accounts), stock, assessment_year)
    given = _on_the_ind_as_parts({k: filled[k] for k in ("slots", "unplaced", "checks")})
    # The form's own two profits are `_profit_loss`'s, which has discontinued operations inside them; what is above them is the accounts' own.
    carried = [c for c in given["checks"] if ".GrossProfit" in c["json_path"] or ".CostOfGoods" in c["json_path"]]
    oci = [s for s in whole["slots"] if s["key"].startswith("oci_")]
    only_here = [u for u in whole["unplaced"] if u["line"] not in _AS_DIVISION_I]
    return {**whole, "slots": given["slots"] + oci, "unplaced": given["unplaced"] + only_here, "checks": carried + whole["checks"],
            "gaps": [*filled["gaps"], *whole["gaps"]], "by_head": True,
            "reconciliation": {**whole["reconciliation"], **{k: filled["reconciliation"][k] for k in ("boxes_paise", "boxes_difference_paise")}}}


def _lines_not_whole(pl: Mapping[str, Any], amounts: Mapping[str, int]) -> int:
    """How many lines of the account are not placed in full: a line's accounts may be in several boxes, and with what is unplaced they add to the line."""
    found: dict[str, int] = {}
    for row in [ln for s in pl["slots"] for ln in s["lines"]] + list(pl["unplaced"]):
        found[row["line"]] = found.get(row["line"], 0) + int(row["amount_paise"])
    keyed = _as_keyed(amounts)
    return sum(1 for code in PL_LINES if found.get(code, 0) != keyed.get(code, 0))


def _register_statements(amounts: Mapping[str, int]) -> dict:
    """The two lines the fixed-asset register is tied to, under the names the tie-out reads. Goodwill and investment property have boxes of
    their own, so a register that holds either does not tie and its cost and depreciation are left for the CA, in the tie-out's own words."""
    return {"balance_sheet": {"assets": {"tangible_assets": amounts.get("property_plant_and_equipment", 0),
                                         "intangible_assets": amounts.get("other_intangible_assets", 0)}}}


def assemble(*, assessment_year: str, financial_year: str, statements: dict, placed: ind_as.Placed,
             section_32: Optional[dict] = None, register: Optional[dict] = None, by_head: Optional[dict] = None) -> dict:
    """The answer `books_schedules.assemble` gives, on the Ind AS parts. `placed` is the same ledger as `statements`, on Division II's lines, and `by_head`
    `profit_loss_by_head`'s answer where the accounts were read one by one."""
    amounts = placed.amounts
    usable, register_gaps, register_checks = books.register_figures(FORM, register, _register_statements(amounts))
    bs, pl = _balance_sheet(amounts, usable), by_head or _profit_loss(amounts)
    dep = books.depreciation(FORM, section_32) if section_32 is not None else None

    def listed(slots: list[dict], unplaced: list[dict]) -> list[dict]:
        return [ln for s in slots for ln in s["lines"]] + unplaced

    on_sheet, in_account = listed(bs["liability_slots"] + bs["asset_slots"], bs["unplaced"]), listed(pl["slots"], pl["unplaced"])

    def misplaced(lines: tuple[str, ...], found: list[dict]) -> int:
        # A line still waiting is listed only where it holds a balance, so an empty one is not missing.
        names = [r["line"] for r in found]
        return books._each_once(tuple(c for c in lines if not c.startswith("open:") or amounts.get(c)), names)

    funds = sum(r["amount_paise"] for r in on_sheet if r["line"] in FUNDS_LINES)
    assets = sum(r["amount_paise"] for r in on_sheet if r["line"] in ASSET_LINES)
    ledger = statements["profit_loss"]
    checks = [
        books._check("balance_sheet_lines_placed_once", "Every balance sheet line is placed exactly once", 0,
                     misplaced(FUNDS_LINES + ASSET_LINES, on_sheet), unit="count"),
        books._check("balance_sheet_liabilities", "Equity and liabilities assembled equal the statements'",
                     bs["reconciliation"]["total_equity_and_liabilities_paise"], funds),
        books._check("balance_sheet_assets", "Assets assembled equal the statements'", bs["reconciliation"]["total_assets_paise"], assets),
        books._check("balance_sheet_balances", "The assembled balance sheet balances", 0, funds - assets),
        books._check("profit_loss_lines_placed_once", "Every profit and loss line is placed exactly once", 0,
                     _lines_not_whole(pl, amounts) if by_head else misplaced(PL_LINES, in_account), unit="count"),
        # The whole of the ledger's profit is in Division II's account, other comprehensive income included.
        books._check("comprehensive_income", "Total comprehensive income equals the ledger's profit for the year",
                     int(ledger["profit_after_tax_paise"]), ind_as._profit_steps(amounts)["comprehensive"]),
        *([books._check("profit_from_the_boxes", "The boxes, with the stock and what is not placed, come to the profit before tax", 0,
                        int(pl["reconciliation"]["boxes_difference_paise"]))] if by_head else []),
        *register_checks, *books._depreciation_checks(FORM, dep),
    ]
    gaps = [f"The statements are {FRAMEWORK}, the standards recorded for this company, so the Division I parts of the form stay empty. "
            "The form asks first whether the statements comply with the Indian Accounting Standards: that answer is Yes.",
            *bs["gaps"], *register_gaps,
            "The form also takes the impairment losses of each kind of asset, and the gross cost of investment property, goodwill and "
            "biological assets. The books do not record them, so they are left for the CA to key."]
    waiting = sum(1 for a in placed.accounts if a["basis"] == "open")
    if waiting:
        gaps.append(f"{waiting} account{'s are' if waiting != 1 else ' is'} not placed on a line of Division II yet and in no box here. "
                    "Choose the line for each on the Schedule III report.")
    return books.assembled(form=FORM, assessment_year=assessment_year, financial_year=financial_year, statements=statements,
                           framework=FRAMEWORK, balance_sheet=bs, profit_loss=pl, depreciation=dep, checks=checks, gaps=gaps)

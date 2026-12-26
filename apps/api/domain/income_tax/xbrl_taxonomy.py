"""The names MCA's XBRL taxonomy gives a company's statements, by version, and whether a file made from them has passed MCA's tool (POST-A-118,
POST-C-170).

WHAT IS READ
    `CI_2016` is MCA's "Final C and I Taxonomy 2016 V1.2" (dated 31-03-2016), the one its XBRL page offers for a company on the Accounting
    Standards for a year beginning on or after 1 April 2014. Every name below, which of them is a figure at a day and which over the year, and
    how each total is made up are the taxonomy's own (`docs/compliance/sources/mca-xbrl/c-and-i-taxonomy-2016-names.txt`; the totals are its
    calculation files), and which are mandatory or may not be negative is MCA's Business Rules V1.3 (stored beside it). A test reads both.

    The table this replaced held 35 names written by hand under a prefix the taxonomy does not have; five of them do not exist in it. No
    package made with it was ever stored, so it is gone and not kept beside this one.

WHAT IS NOT
    `verified` stays False and `LATEST_VERIFIED_TAXONOMY` None until a file made here has been run through MCA's XBRL Validation Tool, which
    runs only on a Windows computer (ledger POST-C-910). Two things that tool will settle and MCA's download does not: the web address it
    expects for the entry-point schema (the file names the schema alone), and the scheme an entity's CIN is written under.

    The `http://...` strings are XML NAMESPACE URIs. They are identifiers and are never dereferenced; do not "correct" one to a URL that resolves.

# CA REVIEW REQUIRED — DO NOT AUTO-FILE XBRL to MCA portal
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional

BALANCE_SHEET = "balance_sheet"      # a figure at the last day of the year (an XBRL "instant")
PROFIT_LOSS = "profit_loss"          # a figure over the year (an XBRL "duration")


@dataclass(frozen=True)
class Line:
    """One line of a statement. `parts` makes it a total: (code, sign) of each line it is the sum of, by the taxonomy's calculation files."""
    code: str
    name: str                        # the element's own name in the taxonomy
    label: str
    statement: str
    mandatory: bool = False
    not_negative: bool = False
    parts: tuple[tuple[str, int], ...] = ()


@dataclass(frozen=True)
class Taxonomy:
    version: str
    title: str
    prefix: str                      # of the statements' names
    namespace: str
    company_prefix: str              # of the company's own particulars
    company_namespace: str
    entry_point: str                 # the schema file an XBRL file points at
    first_year: str                  # the earliest financial year it serves
    lines: tuple[Line, ...] = field(default=())
    verified: bool = False

    def line(self, code: str) -> Line:
        return next(ln for ln in self.lines if ln.code == code)


def _bs(code: str, name: str, label: str, *, m: bool = False, nn: bool = False, parts: tuple = ()) -> Line:
    return Line(code, name, label, BALANCE_SHEET, m, nn, parts)


def _pl(code: str, name: str, label: str, *, m: bool = False, nn: bool = False, parts: tuple = ()) -> Line:
    return Line(code, name, label, PROFIT_LOSS, m, nn, parts)


def _plus(*codes: str) -> tuple:
    return tuple((c, 1) for c in codes)


# The codes of the lines the books give are `domain/reporting/year_end_lines`' own; the rest are totals, or parts the CA states.
_CI_2016_LINES: tuple[Line, ...] = (
    _bs("share_capital", "ShareCapital", "Share capital", m=True),
    _bs("reserves_and_surplus", "ReservesAndSurplus", "Reserves and surplus", m=True),
    _bs("share_warrants", "MoneyReceivedAgainstShareWarrants", "Money received against share warrants"),
    _bs("shareholders_funds", "ShareholdersFunds", "Shareholders' funds", parts=_plus("share_capital", "reserves_and_surplus", "share_warrants")),
    _bs("share_application_money", "ShareApplicationMoneyPendingAllotment", "Share application money pending allotment", m=True),
    _bs("long_term_borrowings", "LongTermBorrowings", "Long-term borrowings", m=True, nn=True),
    _bs("deferred_tax_liabilities", "DeferredTaxLiabilitiesNet", "Deferred tax liabilities (net)"),
    _bs("other_long_term_liabilities", "OtherLongTermLiabilities", "Other long-term liabilities"),
    _bs("long_term_provisions", "LongTermProvisions", "Long-term provisions", m=True),
    _bs("non_current_liabilities", "NoncurrentLiabilities", "Total non-current liabilities", m=True,
        parts=_plus("long_term_borrowings", "deferred_tax_liabilities", "other_long_term_liabilities", "long_term_provisions")),
    _bs("short_term_borrowings", "ShortTermBorrowings", "Short-term borrowings", m=True, nn=True),
    _bs("trade_payables", "TradePayables", "Trade payables", m=True, nn=True),
    _bs("other_current_liabilities", "OtherCurrentLiabilities", "Other current liabilities"),
    _bs("short_term_provisions", "ShortTermProvisions", "Short-term provisions", m=True),
    _bs("current_liabilities", "CurrentLiabilities", "Total current liabilities", m=True,
        parts=_plus("short_term_borrowings", "trade_payables", "other_current_liabilities", "short_term_provisions")),
    _bs("equity_and_liabilities", "EquityAndLiabilities", "Total equity and liabilities", m=True,
        parts=_plus("shareholders_funds", "share_application_money", "non_current_liabilities", "current_liabilities")),
    _bs("tangible_assets", "TangibleAssets", "Tangible assets", m=True, nn=True),
    _bs("intangible_assets", "IntangibleAssets", "Intangible assets", m=True, nn=True),
    _bs("capital_wip", "TangibleAssetsCapitalWorkInProgress", "Capital work-in-progress"),
    _bs("intangible_assets_under_development", "IntangibleAssetsUnderDevelopmentOrWorkInProgress", "Intangible assets under development"),
    _bs("fixed_assets", "FixedAssets", "Total fixed assets", m=True, nn=True,
        parts=_plus("tangible_assets", "intangible_assets", "capital_wip", "intangible_assets_under_development")),
    _bs("long_term_investments", "NoncurrentInvestments", "Non-current investments", m=True, nn=True),
    _bs("deferred_tax_assets", "DeferredTaxAssetsNet", "Deferred tax assets (net)"),
    _bs("long_term_loans_and_advances", "LongTermLoansAndAdvances", "Long-term loans and advances", m=True),
    _bs("other_non_current_assets", "OtherNoncurrentAssets", "Other non-current assets"),
    _bs("non_current_assets", "NoncurrentAssets", "Total non-current assets", m=True,
        parts=_plus("fixed_assets", "long_term_investments", "deferred_tax_assets", "long_term_loans_and_advances", "other_non_current_assets")),
    _bs("current_investments", "CurrentInvestments", "Current investments", m=True, nn=True),
    _bs("inventories", "Inventories", "Inventories", m=True),
    _bs("trade_receivables", "TradeReceivables", "Trade receivables", m=True, nn=True),
    _bs("cash_and_bank", "CashAndBankBalances", "Cash and bank balances", m=True),
    _bs("short_term_loans_and_advances", "ShortTermLoansAndAdvances", "Short-term loans and advances", m=True),
    _bs("other_current_assets", "OtherCurrentAssets", "Other current assets"),
    _bs("current_assets", "CurrentAssets", "Total current assets", m=True,
        parts=_plus("current_investments", "inventories", "trade_receivables", "cash_and_bank", "short_term_loans_and_advances", "other_current_assets")),
    _bs("assets", "Assets", "Total assets", m=True, parts=_plus("non_current_assets", "current_assets")),

    _pl("revenue_products", "RevenueFromSaleOfProducts", "Revenue from sale of products"),
    _pl("revenue_services", "RevenueFromSaleOfServices", "Revenue from sale of services"),
    _pl("revenue_other_operating", "OtherOperatingRevenues", "Other operating revenues"),
    _pl("revenue_not_finance", "RevenueFromOperationsOtherThanFinanceCompany", "Revenue from operations, other than a finance company",
        parts=_plus("revenue_products", "revenue_services", "revenue_other_operating")),
    _pl("revenue_from_operations", "RevenueFromOperations", "Total revenue from operations", m=True, parts=_plus("revenue_not_finance")),
    _pl("other_income", "OtherIncome", "Other income", m=True),
    _pl("revenue", "Revenue", "Total revenue", m=True, parts=_plus("revenue_from_operations", "other_income")),
    _pl("cost_of_materials_consumed", "CostOfMaterialsConsumed", "Cost of materials consumed", m=True),
    _pl("purchases_of_stock_in_trade", "PurchasesOfStockInTrade", "Purchases of stock-in-trade"),
    _pl("changes_in_inventories", "ChangesInInventoriesOfFinishedGoodsWorkInProgressAndStockInTrade",
        "Changes in inventories of finished goods, work-in-progress and stock-in-trade", m=True),
    _pl("employee_benefit_expense", "EmployeeBenefitExpense", "Employee benefit expense", m=True),
    _pl("finance_costs", "FinanceCosts", "Finance costs", m=True),
    _pl("depreciation", "DepreciationExpense", "Depreciation"),
    _pl("amortisation", "AmortisationExpense", "Amortisation"),
    _pl("depreciation_and_amortisation", "DepreciationDepletionAndAmortisationExpense", "Total depreciation and amortisation", m=True,
        parts=_plus("depreciation", "amortisation")),
    _pl("csr", "CSRExpenditure", "Expenditure on corporate social responsibility", m=True, nn=True),
    _pl("other_expenses", "OtherExpenses", "Other expenses"),
    _pl("expenses", "Expenses", "Total expenses", m=True,
        parts=_plus("cost_of_materials_consumed", "purchases_of_stock_in_trade", "changes_in_inventories", "employee_benefit_expense", "finance_costs",
                    "depreciation_and_amortisation", "csr", "other_expenses")),
    _pl("profit_before_exceptional", "ProfitBeforePriorPeriodItemsExceptionalItemsExtraordinaryItemsAndTax",
        "Profit before exceptional items and tax", parts=(("revenue", 1), ("expenses", -1))),
    # The taxonomy ADDS exceptional items to the profit, so a charge is written as a negative figure.
    _pl("exceptional", "ExceptionalItemsBeforeTax", "Exceptional items (a charge is negative)"),
    _pl("profit_before_extraordinary", "ProfitBeforeExtraordinaryItemsAndTax", "Profit before extraordinary items and tax",
        parts=_plus("profit_before_exceptional", "exceptional")),
    _pl("profit_before_tax", "ProfitBeforeTax", "Profit before tax", m=True, parts=_plus("profit_before_extraordinary")),
    _pl("current_tax", "CurrentTax", "Current tax"),
    _pl("deferred_tax", "DeferredTax", "Deferred tax"),
    _pl("tax_expense", "TaxExpense", "Total tax expense", m=True, parts=_plus("current_tax", "deferred_tax")),
    _pl("profit_continuing", "ProfitLossForPeriodFromContinuingOperations", "Profit from continuing operations", m=True,
        parts=(("profit_before_tax", 1), ("tax_expense", -1))),
    _pl("profit_before_minority", "ProfitLossForPeriodBeforeMinorityInterest", "Profit before minority interest", parts=_plus("profit_continuing")),
    _pl("profit_for_period", "ProfitLossForPeriod", "Profit for the year", m=True, parts=_plus("profit_before_minority")),
)

DEFAULT_TAXONOMY = "CI_2016"

TAXONOMY_BY_VERSION: dict[str, Taxonomy] = {
    "CI_2016": Taxonomy(
        version="CI_2016",
        title="MCA's Commercial and Industrial taxonomy, 2016",
        prefix="in-gaap",
        namespace="http://www.icai.org/xbrl/taxonomy/2016-03-31/in-gaap",
        company_prefix="in-ca",
        company_namespace="http://www.icai.org/xbrl/taxonomy/2016-03-31/in-ca",
        entry_point="in-ci-ent-2016-03-31.xsd",
        first_year="2014-15",
        lines=_CI_2016_LINES,
        verified=False,
    ),
}

# The newest version a file has been run through MCA's own tool under. None: none has.
LATEST_VERIFIED_TAXONOMY: Optional[str] = None


class UnknownTaxonomy(ValueError):
    """A taxonomy version this product does not hold. A ValueError so a caller that already maps ValueError to a refusal does."""


def taxonomy_for(version: Optional[str]) -> Taxonomy:
    """The registry entry for `version`; a blank or missing one means the default. An unregistered version is refused, never
    substituted: a package filed under a version whose names were never loaded would be written against the wrong taxonomy."""
    name = (version or "").strip() or DEFAULT_TAXONOMY
    try:
        return TAXONOMY_BY_VERSION[name]
    except KeyError:
        held = ", ".join(sorted(TAXONOMY_BY_VERSION))
        raise UnknownTaxonomy(f"Taxonomy version {name!r} is not one this product holds. It holds: {held}.") from None


def taxonomy_notice(version: Optional[str]) -> Optional[str]:
    """The sentence a screen shows beside a version: None once a file has passed MCA's tool, otherwise what has and has not been done."""
    try:
        entry = taxonomy_for(version)
    except UnknownTaxonomy as exc:
        return str(exc)
    if entry.verified:
        return None
    return (f"The names are those of {entry.title}. No file made here has been run through MCA's XBRL Validation Tool yet; run that tool "
            "before the file is used.")

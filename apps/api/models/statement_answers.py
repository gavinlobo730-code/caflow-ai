"""What the books' statements answer: trial balance, profit and loss, balance sheet, ledger, cash flow and the journals (POST-A-033)."""
from __future__ import annotations

from typing import ClassVar, Literal, Optional

from models.answers import ABSENT, KeptPaper, Part, StoredRow

# How an account came to its Schedule III caption: the CA's own mapping, a word in the account's subtype, or nothing that matched.
CaptionBasis = Literal["mapping", "subtype", "residual"]


# ── Trial balance ────────────────────────────────────────────────────────────

class TrialBalanceLine(Part):
    """One account's closing balance, on its normal side. The opening and period columns are there only when a period was asked for."""
    account_id: str
    account_code: str
    account_name: str
    account_type: str
    total_debit_paise: int
    total_credit_paise: int
    net_paise: int
    opening_debit_paise: int = ABSENT
    opening_credit_paise: int = ABSENT
    period_debit_paise: int = ABSENT
    period_credit_paise: int = ABSENT


class TrialBalance(Part):
    """`start_date` is there only on a trial balance for a period; `period_gap` says why a period that was asked for could not be given."""
    as_of_date: str
    lines: list[TrialBalanceLine]
    total_debit_paise: int
    total_credit_paise: int
    is_balanced: bool
    difference_paise: int
    start_date: str = ABSENT
    basis: Literal["cash"] = ABSENT
    period_gap: str = ABSENT


# ── Profit and loss ──────────────────────────────────────────────────────────

class ProfitLossLine(Part):
    account_id: str
    account_name: str
    account_code: str
    account_type: str
    account_subtype: Optional[str]
    schedule_iii_mapping: Optional[str]
    schedule_iii_caption: Optional[str]
    schedule_iii_basis: CaptionBasis
    amount_paise: int


class ProfitLossSection(Part):
    label: str
    lines: list[ProfitLossLine]
    total_paise: int


class ProfitLoss(Part):
    start_date: str
    end_date: str
    revenue: ProfitLossSection
    cost_of_sales: ProfitLossSection
    gross_profit_paise: int
    operating_expenses: ProfitLossSection
    net_profit_paise: int
    basis: Literal["cash"] = ABSENT


# ── Balance sheet ────────────────────────────────────────────────────────────

class BalanceSheetLine(Part):
    """One account's balance, or the profit to date, which is worked out and is no account (`account_id` is `__retained__`)."""
    account_id: str
    account_name: str
    account_code: str
    account_type: Literal["Asset", "Liability", "Equity"]
    account_subtype: Optional[str]
    schedule_iii_mapping: Optional[str]
    schedule_iii_caption: str
    schedule_iii_basis: CaptionBasis
    balance_paise: int


class BalanceSheetSection(Part):
    label: str
    lines: list[BalanceSheetLine]
    total_paise: int


class StatementReading(Part):
    """A placement on the statement that is the product's own reading of Schedule III, and the accounts it reaches."""
    caption: str
    accounts: list[str]
    sentence: str


class BalanceSheet(Part):
    as_of_date: str
    assets: list[BalanceSheetSection]
    liabilities: list[BalanceSheetSection]
    equity: list[BalanceSheetSection]
    total_assets_paise: int
    total_liabilities_equity_paise: int
    is_balanced: bool
    readings: list[StatementReading]
    basis: Literal["cash"] = ABSENT


# ── Ledger ───────────────────────────────────────────────────────────────────

class LedgerLine(Part):
    """One posting to the account, with the balance after it. The transaction-currency figures are in minor units, and only on a foreign line."""
    entry_id: str
    entry_date: str
    reference_no: Optional[str]
    voucher_no: Optional[str]
    narration: Optional[str]
    debit_paise: int
    credit_paise: int
    running_balance_paise: int
    is_debit: bool
    source_type: Optional[str]
    source_id: Optional[str]
    txn_currency: str = ABSENT
    txn_debit_minor: int = ABSENT
    txn_credit_minor: int = ABSENT
    exchange_rate: str = ABSENT


class LedgerAccount(Part):
    """One account's ledger for a window. The balances and totals are the whole window's; the paging keys are there when `lines` is a page of it."""
    account_id: str
    account_code: str
    account_name: str
    account_type: str
    start_date: str
    end_date: str
    opening_balance_paise: int
    opening_is_debit: bool
    closing_balance_paise: int
    closing_is_debit: bool
    total_debit_paise: int
    total_credit_paise: int
    lines: list[LedgerLine]
    total_lines: int = ABSENT
    limit: int = ABSENT
    offset: int = ABSENT
    has_foreign_lines: Literal[True] = ABSENT


# ── Cash flow ────────────────────────────────────────────────────────────────

class CashFlowLine(Part):
    """An account's cash, or a step of the operating working, which is no account (`account_id` is `__wc__` and the like, code and type empty)."""
    account_id: str
    account_code: str
    account_name: str
    account_type: str
    account_subtype: Optional[str]
    amount_paise: int


class CashFlowSection(Part):
    label: str
    lines: list[CashFlowLine]
    total_paise: int


class OperatingReconciliation(Part):
    """From the net profit to the cash from operating activities: the indirect method of AS 3."""
    net_profit_paise: int
    non_operating_adjust_paise: int
    depreciation_addback_paise: int
    working_capital_change_paise: int
    other_items_paise: int
    net_cash_operating_paise: int
    ties_out: bool


class CashFlow(Part):
    """The cash flow statement (AS 3), with the sentences that say how it sorts the cash."""
    start_date: str
    end_date: str
    operating: CashFlowSection
    investing: CashFlowSection
    financing: CashFlowSection
    exchange_effect_paise: int
    income_tax_paid_paise: int
    net_change_paise: int
    opening_cash_paise: int
    closing_cash_paise: int
    reconciles: bool
    non_cash_excluded_count: int
    operating_reconciliation: OperatingReconciliation
    how_sorted: list[str]
    basis: Literal["cash"] = ABSENT


# ── Journals ─────────────────────────────────────────────────────────────────

class JournalLineDetail(StoredRow):
    """A line of an entry with its account named. `party_name` and `settles_no` are there on a line that names a customer or a supplier."""
    TABLE: ClassVar[str] = "journal_lines"
    ONLY: ClassVar[tuple[str, ...]] = (
        "id", "account_id", "debit_paise", "credit_paise", "narration", "line_order", "created_at", "cost_centre_id",
        "customer_id", "vendor_id", "settles_invoice_id", "settles_bill_id",
    )
    customer_id: Optional[str] = None
    vendor_id: Optional[str] = None
    settles_invoice_id: Optional[str] = None
    settles_bill_id: Optional[str] = None
    account_name: Optional[str]
    account_code: Optional[str]
    party_name: Optional[str] = None
    settles_no: Optional[str] = None


class JournalEntryDetail(StoredRow):
    """One entry with its lines, and whether it may still be edited. `lock_reason` is the sentence that says why its period is closed, or null."""
    TABLE: ClassVar[str] = "journal_entries"
    ONLY: ClassVar[tuple[str, ...]] = (
        "id", "client_id", "entry_date", "reference_no", "voucher_no", "narration", "entry_type", "is_posted", "is_reversed",
        "source_type", "created_at", "attachments",
    )
    attachments: list[KeptPaper] = ABSENT
    lines: list[JournalLineDetail]
    total_debit_paise: int
    total_credit_paise: int
    status: Literal["posted", "draft"]
    lock_reason: Optional[str]
    editable: bool


class QueuedJournal(Part):
    """A journal in the approval queue: its totals and how many lines it has, without the lines."""
    id: str
    entry_date: str
    reference_no: Optional[str]
    voucher_no: Optional[str]
    narration: Optional[str]
    entry_type: Optional[str]
    source_type: Optional[str]
    source_id: Optional[str]
    created_by: Optional[str]
    created_at: Optional[str]
    is_posted: bool
    posted_at: Optional[str]
    posted_by: Optional[str]
    total_debit_paise: int
    total_credit_paise: int
    line_count: int


JournalQueue = list[QueuedJournal]

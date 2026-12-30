"""
Pydantic request models for banking & reconciliation endpoints.
All monetary amounts must be integer paise (CGST Act §2(59), never float).

Phase B.0: models use the canonical bank_transactions field names
(`transaction_date`, `account_id`) — not the legacy `txn_date`/`bank_account_id`
that never existed as columns.
"""
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator
from typing import ClassVar, FrozenSet, Literal, Optional

from domain.banking import account_kind
from domain.banking.register import OPENING_DATE_REQUIRED
from decimal import Decimal
from models.cost_centre import NamesACostCentre
from models.iso_date import IsoDate, OptionalIsoDate, PatchIsoDate


class BankAccountIn(BaseModel):
    client_id: str
    bank_name: str
    account_no: str
    ifsc: Optional[str] = None
    account_type: str = "Current"
    opening_balance_paise: int = 0
    opening_balance_date: OptionalIsoDate = None
    coa_account_id: Optional[str] = None
    # Multi-Currency Phase 5 — account denomination currency (default INR). A non-INR
    # currency is accepted only when multi-currency is active for the client (enforced
    # in the router); INR accounts behave exactly as before.
    currency: Optional[str] = None

    @field_validator("bank_name", "account_no")
    @classmethod
    def not_empty(cls, v: str) -> str:
        if not v.strip():
            raise ValueError("Field cannot be blank.")
        return v.strip()

    @field_validator("account_type")
    @classmethod
    def known_account_type(cls, v: str) -> str:
        """BANK-21. The DB CHECK was the only enforcement, so a value outside
        it reached Postgres and came back as a 500-shaped error rather than a
        refusal naming the field. It also decides the LEDGER — a card and an
        overdraft carry a liability where a current account carries an asset —
        so an unrecognised value would silently take the asset branch."""
        value = (v or "").strip()
        if value not in account_kind.ACCOUNT_TYPES:
            raise ValueError(
                f"account_type must be one of {list(account_kind.ACCOUNT_TYPES)}")
        return value

    @field_validator("currency")
    @classmethod
    def upper_currency(cls, v: Optional[str]) -> Optional[str]:
        if v is None:
            return None
        v = v.strip().upper()
        if len(v) != 3 or not v.isalpha():
            raise ValueError("currency must be a 3-letter ISO 4217 code.")
        return v

    @field_validator("opening_balance_paise")
    @classmethod
    def non_negative(cls, v: int) -> int:
        if v < 0:
            raise ValueError("Opening balance must be non-negative.")
        return v

    @model_validator(mode="after")
    def opening_balance_needs_a_date(self):
        """BANK-27. An opening balance is a balance AS AT a date, and the Bank
        Book's whole treatment of pre-opening lines is conditional on having
        one: `precedes_opening` is false for every row when the date is null,
        so a transaction the opening figure ALREADY contains is added to it
        again — silently, and by exactly its own amount. The register's
        self-check against the bank's stated balance then diverges at an
        innocent line, because the running total it compares is the wrong one.

        Refused at creation rather than warned about, because at creation
        there is nothing to lose: the CA is typing the figure and knows the
        date it came from. Accounts that already carry the pair report it as a
        named gap instead (domain/banking/register.opening_balance_gap) — a
        refusal there would lock them out of their own account.
        """
        if int(self.opening_balance_paise or 0) != 0 and not (self.opening_balance_date or "").strip():
            raise ValueError(OPENING_DATE_REQUIRED)
        return self


class BankAccountUpdateIn(BaseModel):
    # POST-A-399. The IFSC is the one optional free-text particular of this edit: a branch code a CA may take away. NOT the opening-balance date
    # (refused at the screen, POST-A-388) and NOT the ledger link, which every posting to the account reads (the screen refuses emptying one).
    CLEARABLE: ClassVar[FrozenSet[str]] = frozenset({"ifsc"})
    bank_name: Optional[str] = None
    ifsc: Optional[str] = None
    account_type: Optional[str] = None
    opening_balance_paise: Optional[int] = None
    opening_balance_date: PatchIsoDate = None
    coa_account_id: Optional[str] = None
    is_active: Optional[bool] = None

    @field_validator("account_type")
    @classmethod
    def known_account_type(cls, v: Optional[str]) -> Optional[str]:
        """A validator only at the create door is one PATCH from being none —
        the same rule the UAN and IFSC checks follow."""
        if v is None:
            return None
        value = v.strip()
        if value not in account_kind.ACCOUNT_TYPES:
            raise ValueError(
                f"account_type must be one of {list(account_kind.ACCOUNT_TYPES)}")
        return value


class StatementImportRow(BaseModel):
    """One already-parsed bank-statement line. Parsing happens upstream (Phase B.1)."""
    transaction_date: IsoDate
    description: str = ""
    debit_paise: int = 0
    credit_paise: int = 0
    balance_paise: int = 0
    reference_no: Optional[str] = None

    @model_validator(mode="after")
    def validate_amounts(self) -> "StatementImportRow":
        if self.debit_paise < 0 or self.credit_paise < 0:
            raise ValueError("debit_paise and credit_paise must be non-negative.")
        return self


class StatementImportIn(BaseModel):
    client_id: str
    bank_name: str
    account_number: Optional[str] = None
    #: REQUIRED (BANK-22). A statement with no bank account is a statement
    #: nothing downstream can place: `bank_posting_service._resolve_bank` has no
    #: ledger to post its lines to, `bank_reconciliation_service` has no account
    #: to reconcile, the bank register has no column to run a balance down, and
    #: `bank_column_mapping_service.find_mapping` returns None without one, so
    #: the CA re-maps the same layout every month. `bank_name` and
    #: `account_number` are free text about a bank; this is the row that IS the
    #: account. Ownership is checked in `banking_service._import_core`.
    bank_account_id: str
    rows: list[StatementImportRow]

    @field_validator("rows")
    @classmethod
    def at_least_one_row(cls, v: list) -> list:
        if not v:
            raise ValueError("No transactions provided.")
        return v

    @field_validator("bank_account_id")
    @classmethod
    def bank_account_is_named(cls, v: str) -> str:
        # A required `str` still accepts "". Same reason the field is required.
        if not (v or "").strip():
            raise ValueError("Choose the bank account this statement belongs to.")
        return v.strip()


class TransactionAccountIn(BaseModel):
    """Map a bank transaction to a GL (chart_of_accounts) account."""
    account_id: str
    # Account-first coding: the caller is saying "this ledger IS the answer", so
    # the category follows from it (domain/banking/account_category) instead of
    # being asked for first. Off by default because the older callers — a rule
    # proposing a category AND an account, a bulk category then an account —
    # mean the opposite, and overwriting their category would discard a
    # deliberate answer.
    derive_category: bool = False


class PostTransactionIn(BaseModel):
    """Post a bank transaction to the ledger. bank_account_id is the bank's GL
    (chart_of_accounts) account; account_id is the counter-account."""
    account_id: str
    bank_account_id: str


class PostBankTxnIn(BaseModel):
    """Banking B.3 post / preview. The category (set in B.2) drives counter
    resolution + settlement; accounts are supplied only where a GL account must be
    chosen explicitly (Expense/Salary/Loan/Capital/Interest/Other) or for a
    Transfer's destination. All optional — the service validates what each
    category requires."""
    bank_account_id: Optional[str] = None      # bank's GL account (else derived from the statement)
    account_id: Optional[str] = None           # explicitly-selected counter GL account
    to_bank_account_id: Optional[str] = None   # Transfer destination bank/cash account
    # A bank charge's amount is tax-INCLUSIVE. Supplying a rate splits it into
    # taxable value + input GST (CGST Act s.16); omitting it posts the gross, as
    # before. 0 is a real answer ("this charge carries no GST"), so the default
    # has to be None rather than 0.
    gst_rate_bps: Optional[int] = None
    # IGST Act s.12(12) — place of supply for banking services is the recipient's
    # location. Stated by the CA (a rule can prefill it); never inferred.
    is_interstate: bool = False
    # POST-A-615 (migration 857). On money paid out with a rate: the clause of CGST Act s.17(5) that blocks the credit, so the line
    # posts its whole amount to the ledger chosen and the return shows the tax in Table 4(A)(5) and takes it out in 4(B)(1). On an
    # inter-State supply received with a rate: the place of supply and the recipient's class, so it reaches Table 3.2. Whether each
    # fits the line is the posting service's to say in words, not a generic 422.
    gst_credit_blocked_clause: Optional[str] = Field(default=None, max_length=8)
    gst_place_of_supply: Optional[str] = Field(default=None, max_length=4)
    gst_recipient_class: Optional[str] = Field(default=None, max_length=20)

    @field_validator("gst_rate_bps")
    @classmethod
    def known_gst_rate(cls, v: Optional[int]) -> Optional[int]:
        return _validate_gst_rate_bps(v)

    @field_validator("gst_credit_blocked_clause", "gst_place_of_supply", "gst_recipient_class")
    @classmethod
    def blank_is_none(cls, v: Optional[str]) -> Optional[str]:
        return (v or "").strip() or None


class BankBatchIn(BaseModel):
    """Apply one action to several bank transactions (Tier 1.7).

    NOT atomic across rows, deliberately: eight good rows should not be rolled
    back because the ninth was already posted. Each row comes back with its own
    outcome — a partial success reported as a success is how a transaction
    quietly stays uncoded until year end."""
    transaction_ids: list[str]

    @field_validator("transaction_ids")
    @classmethod
    def at_least_one(cls, v: list) -> list:
        if not v:
            raise ValueError("Select at least one transaction.")
        return v


class BankAttachmentIn(BaseModel):
    """A supporting document on a bank transaction (Tier 1.8).

    EITHER a pasted link OR a file already in the firm's document store, named
    by its document id. Not both: the store's own link is signed and expires
    within the hour, so storing it would leave a dead link exactly when someone
    audits the coding. domain/banking/attachments holds the rule and the
    reasoning; a link's scheme is validated there too, because a stored
    javascript:/data: URL rendered as a link is stored XSS."""
    name: str
    url: Optional[str] = None
    document_id: Optional[str] = None


class BankAttachmentRemoveIn(BaseModel):
    """Whichever identifies it: a link by its url, a document by its id."""
    url: Optional[str] = None
    document_id: Optional[str] = None


class BankTransferPairIn(BaseModel):
    """Confirm two bank lines are one transfer (Tier 1.5). The path transaction
    is the PRIMARY (outflow) side; this names the counterpart."""
    counterpart_id: str

    @field_validator("counterpart_id")
    @classmethod
    def required(cls, v: str) -> str:
        if not (v or "").strip():
            raise ValueError("The counterpart transaction is required.")
        return v.strip()


class BankPayeeIn(BaseModel):
    """Name the other side of a bank line (Tier 1.3).

    An EMPTY name clears the payee entirely, link included — a wrong association
    must not be able to survive as a dangling id with no name beside it."""
    payee_name: Optional[str] = None
    payee_type: Optional[str] = None      # customer | vendor | other
    payee_id: Optional[str] = None

    @field_validator("payee_type")
    @classmethod
    def known_type(cls, v: Optional[str]) -> Optional[str]:
        if v is None or not str(v).strip():
            return None
        value = str(v).strip().lower()
        if value not in ("customer", "vendor", "other"):
            raise ValueError("payee_type must be one of: customer, vendor, other.")
        return value


class ForeignBankEntryIn(BaseModel):
    """One transaction on a foreign-currency account (POST-A-617). `amount_minor` is in the currency's own minor unit; `rupees_paise` is what
    moved on the other account, given only where that is a rupee bank or cash account. No rate means the one held for the day."""
    entry_date: IsoDate
    direction: Literal["in", "out"]
    amount_minor: int = Field(gt=0)
    exchange_rate: Optional[Decimal] = Field(default=None, gt=0)
    counter_account_id: str = Field(min_length=1)
    rupees_paise: Optional[int] = Field(default=None, gt=0)
    narration: Optional[str] = Field(default=None, max_length=500)


class ReturnedChequeIn(BaseModel):
    """Which cheque a statement line is the return of (POST-B-234): a receipt, a supplier payment, or a posted statement line."""
    kind: Literal["receipt", "payment", "bank_line"]
    document_id: str = Field(min_length=1)
    reason: Optional[str] = Field(default=None, max_length=400)


class BankMemoIn(BaseModel):
    """The CA's own words about a bank line, and whether the voucher it posts takes them (POST-B-229). An empty memo clears it."""
    memo: Optional[str] = Field(default=None, max_length=2000)
    use_as_narration: bool = False


class BankCostCentreIn(NamesACostCentre):
    """The cost centre of a bank line that is not in the books yet; None takes it off (POST-A-965)."""


class BankSplitLineIn(NamesACostCentre):
    """One leg of a split bank line (Tier 1.2). Always a POSITIVE amount —
    direction comes from the bank transaction, not the split."""
    account_id: str
    amount_paise: int
    narration: Optional[str] = None
    # The GST inside THIS part, whose amount includes it (POST-B-230, migration 875). The rules are a whole line's: None = nobody said,
    # 0 = it carries none; the clause and the Table 3.2 facts are refused in words where they do not fit (`bank_charge_gst.facts_refusal`).
    gst_rate_bps: Optional[int] = None
    gst_is_interstate: bool = False
    gst_credit_blocked_clause: Optional[str] = Field(default=None, max_length=8)
    gst_place_of_supply: Optional[str] = Field(default=None, max_length=4)
    gst_recipient_class: Optional[str] = Field(default=None, max_length=20)

    @field_validator("gst_rate_bps")
    @classmethod
    def a_gst_rate(cls, v: Optional[int]) -> Optional[int]:
        return _validate_gst_rate_bps(v)

    @field_validator("gst_credit_blocked_clause", "gst_place_of_supply", "gst_recipient_class")
    @classmethod
    def blank_is_not_said(cls, v: Optional[str]) -> Optional[str]:
        return (v or "").strip() or None

    @field_validator("account_id")
    @classmethod
    def account_required(cls, v: str) -> str:
        if not (v or "").strip():
            raise ValueError("Each split needs a GL account.")
        return v.strip()

    @field_validator("amount_paise")
    @classmethod
    def positive(cls, v: int) -> int:
        if v <= 0:
            raise ValueError(
                "Each split must be a positive amount — they all move in the same "
                "direction as the bank line.")
        return v


class BankSplitsIn(BaseModel):
    """Replace a transaction's splits. An EMPTY list clears them and returns the
    transaction to an ordinary single-account posting — that is a legitimate
    operation, so it is not rejected here.

    The sum-to-the-amount rule is NOT checked here: this model does not know the
    transaction. domain/banking/splits validates it (with a message naming the
    shortfall) and the replace RPC enforces it atomically."""
    splits: list[BankSplitLineIn]


class ReconcileMatchIn(BaseModel):
    bank_transaction_id: str
    journal_entry_id: str


class CategorizeIn(BaseModel):
    """Set a controlled category on a bank transaction (B.2.2)."""
    category: str


class MatchIn(BaseModel):
    """Manually match / accept a suggestion: link a transaction to a business
    entity (B.2.5). No journal is posted (that is Phase B.3)."""
    matched_entity_type: str
    matched_entity_id: str
    category: Optional[str] = None


class BankTieIn(BaseModel):
    """POST /transactions/{id}/tie: the ledger entry that already moved the bank for this line (POST-A-660)."""
    journal_entry_id: str


class BankMatchAllocationIn(BaseModel):
    entity_id: str
    allocated_paise: int

    @field_validator("allocated_paise")
    @classmethod
    def positive(cls, v: int) -> int:
        if v <= 0:
            raise ValueError("allocated_paise must be positive.")
        return v


class BankMatchMultiIn(BaseModel):
    """Match ONE bank transaction to MULTIPLE sales invoices (AR — a credit
    transaction) or purchase bills (AP — a debit transaction) in a single
    settlement (multi-invoice bank allocation). Creates a real receipt /
    purchase_payment record (with per-document allocations) sourced from this
    transaction, rather than a bare linkage — the bank transaction is matched
    to THAT record, so exactly one journal is posted (never a second,
    separate bank-side journal alongside the receipt/payment's own)."""
    entity_type: str  # "sales_invoice" | "purchase_bill"
    allocations: list[BankMatchAllocationIn]
    reference_no: Optional[str] = None
    notes: Optional[str] = None
    tds_paise: int = 0   # AR only — ignored when entity_type is purchase_bill
    # Multi-Currency — must match every allocated document's currency; each `allocated_paise` is then in that currency's minor units. The line itself
    # is always rupees, so the rate is what the bank gave for them and is not asked for; one that is sent has to give the line's rupees (POST-A-585).
    currency: Optional[str] = None
    exchange_rate: Optional[Decimal] = None

    @field_validator("entity_type")
    @classmethod
    def valid_entity_type(cls, v: str) -> str:
        if v not in ("sales_invoice", "purchase_bill"):
            raise ValueError("entity_type must be 'sales_invoice' or 'purchase_bill'.")
        return v

    @field_validator("allocations")
    @classmethod
    def at_least_one(cls, v: list) -> list:
        if not v:
            raise ValueError("Select at least one invoice/bill to allocate.")
        return v

    @field_validator("tds_paise")
    @classmethod
    def tds_non_negative(cls, v: int) -> int:
        if v < 0:
            raise ValueError("tds_paise must be non-negative.")
        return v


class ReconciliationReopenIn(BaseModel):
    """Undo a completed reconciliation (Tier 2.5). Partner-gated in the router.

    The reason is mandatory and substantive — this reverses a certification, and
    an unexplained reversal in the audit trail is barely better than no trail.
    The same minimum is enforced by a DB CHECK (migration 253), so no code path
    can reopen anonymously."""
    reason: str

    @field_validator("reason")
    @classmethod
    def substantive(cls, v: str) -> str:
        cleaned = (v or "").strip()
        if len(cleaned) < 10:
            raise ValueError(
                "Give a reason of at least 10 characters for reopening a completed "
                "reconciliation.")
        return cleaned


class ReconciliationCreateIn(BaseModel):
    """Open a reconciliation session (B.4) for one bank account + statement period.
    Balances are integer paise; the period reuses the statement's start/end dates."""
    client_id: str
    bank_account_id: str
    statement_start_date: str
    statement_end_date: str
    # None (omitted) means "carry forward" — the service fills it from the last
    # completed reconciliation's closing balance. It used to default to 0, which
    # is only correct for a brand-new account and silently wrong for every other
    # period. An explicit 0 is still honoured.
    opening_balance_paise: Optional[int] = None
    closing_balance_paise: int = 0

    @field_validator("statement_start_date", "statement_end_date")
    @classmethod
    def _a_real_date(cls, v: str) -> str:
        """Both bounds reach DATE columns and are compared as text just below, so a value that is not an ISO date is refused here in a sentence:
        it was a 500 from Postgres (an empty string) or an order check that compared text that was not dates."""
        from datetime import date as _date
        try:
            return _date.fromisoformat(str(v).strip()).isoformat()
        except ValueError:
            raise ValueError("Statement dates are written YYYY-MM-DD.") from None

    @model_validator(mode="after")
    def validate_period(self) -> "ReconciliationCreateIn":
        if self.statement_end_date < self.statement_start_date:
            raise ValueError("statement_end_date must not precede statement_start_date.")
        return self


class ReconciliationUpdateIn(BaseModel):
    """Adjust an open/in-progress session's balances.
    Rejected once the session is completed (immutable).

    `adjustments_paise` used to be here and is NOT any more — it is the one
    figure that can force a period to tie out, and it now has its own endpoint,
    its own Manager+ gate and a mandatory reason (BANK-05,
    ReconciliationAdjustmentIn). An extra field is REJECTED rather than ignored:
    a caller still sending it would otherwise watch its adjustment silently not
    apply."""
    model_config = ConfigDict(extra="forbid")

    opening_balance_paise: Optional[int] = None
    closing_balance_paise: Optional[int] = None


class ReconciliationAdjustmentIn(BaseModel):
    """The documented difference the reconciled lines do not explain.

    A reason is mandatory and substantive for any non-zero figure, and must be
    absent for zero — the same shape as ReconciliationReopenIn, and backed by a
    DB CHECK (migration 355), because this number is printed on a certified
    reconciliation and an unexplained plug on that document is worthless.
    Setting one is Manager+ (rbac("banking", "approve")) on the route."""
    adjustments_paise: int
    reason: Optional[str] = None

    @model_validator(mode="after")
    def explained(self) -> "ReconciliationAdjustmentIn":
        clean = (self.reason or "").strip()
        if self.adjustments_paise and len(clean) < 10:
            raise ValueError(
                "Say what this adjustment is, in at least 10 characters. It is "
                "printed on the reconciliation.")
        if not self.adjustments_paise and clean:
            raise ValueError("An adjustment of zero has nothing to explain.")
        self.reason = clean or None
        return self


class ReconcileItemsIn(BaseModel):
    """Manually reconcile / unreconcile a set of posted transactions (B.4.2).
    No automatic reconciliation — this is the explicit human confirmation."""
    transaction_ids: list[str]

    @field_validator("transaction_ids")
    @classmethod
    def at_least_one(cls, v: list) -> list:
        if not v:
            raise ValueError("Select at least one transaction.")
        return v


class MatchingRuleIn(BaseModel):
    client_id: str
    rule_name: str
    description_pattern: Optional[str] = None
    amount_min_paise: Optional[int] = None
    amount_max_paise: Optional[int] = None
    txn_type: str = "any"            # debit | credit | any (matches table CHECK)
    # BANK-11 / migration 380. Every default reproduces today's behaviour, so
    # an existing rule and a caller that sends none of these are unchanged.
    #
    # `priority` is LOWER FIRST and defaults to 100 so a CA can put a rule above
    # the existing ones without renumbering — the shadowing rule is usually the
    # old one, and until now the only way past it was to delete and re-create
    # it, which loses its trusted flag.
    priority: int = 100
    # Which text of the line the pattern reads. `reference_no` is often the only
    # stable part of a narration the bank rewrites monthly.
    match_field: str = "description"
    match_operator: str = "contains"
    # FURTHER alternatives, ORed with description_pattern against the same field
    # and operator — "any of these three customers" is one rule, not three.
    description_patterns: Optional[list[str]] = None
    suggested_account_id: Optional[str] = None
    suggested_category: Optional[str] = None
    suggested_narration: Optional[str] = None
    # Migration 254 — the GST treatment of a charge from this bank. Constant per
    # bank, not derivable from the statement, so it is stated once here.
    suggested_gst_rate_bps: Optional[int] = None
    suggested_is_interstate: bool = False
    # BANK-11 step 3, migration 404 — WHO the money went to. A LABEL on the
    # transaction and never a journal leg, which is what makes it safe for a
    # TRUSTED rule to apply unattended. A TDS treatment and a general split leg
    # are still refused; see domain/banking/rules.
    payee_type: Optional[str] = None
    payee_id: Optional[str] = None
    # D19, migration 413 — the CA marks this rule as covering payments that may
    # attract TDS. It is NOT a withholding: no section, no rate, no base, no
    # amount, and no figure in any journal moves. A line this rule passes is
    # ROUTED to a human worklist, which is the one kind of thing a trusted rule
    # may add — it can only ADD review and never remove one. Migration 404
    # refused a TDS TREATMENT and still does.
    #
    # ON BOTH DOORS, for the reason two lines above: a validator only at create
    # is one PATCH from being none.
    flags_tds_decision: Optional[bool] = None
    is_active: bool = True

    @field_validator("rule_name")
    @classmethod
    def not_empty(cls, v: str) -> str:
        if not v.strip():
            raise ValueError("Rule name cannot be blank.")
        return v.strip()

    @field_validator("suggested_category")
    @classmethod
    def known_category(cls, v: Optional[str]) -> Optional[str]:
        return _validate_category(v)

    @field_validator("suggested_gst_rate_bps")
    @classmethod
    def known_gst_rate(cls, v: Optional[int]) -> Optional[int]:
        return _validate_gst_rate_bps(v)

    @field_validator("txn_type")
    @classmethod
    def known_txn_type(cls, v: str) -> str:
        return _validate_txn_type(v)

    @field_validator("payee_type")
    @classmethod
    def known_payee_type(cls, v):
        return _validate_payee_type(v)

    @field_validator("match_field")
    @classmethod
    def known_match_field(cls, v):
        return _validate_match_field(v)

    @field_validator("match_operator")
    @classmethod
    def known_match_operator(cls, v):
        return _validate_match_operator(v)

    @field_validator("description_patterns")
    @classmethod
    def clean_patterns(cls, v):
        return _validate_patterns(v)

    @model_validator(mode="after")
    def coherent(self):
        return _validate_rule_shape(self)


class MatchingRuleUpdateIn(BaseModel):
    """Partial edit of an existing rule. Every field is optional; only the ones
    supplied are written. `client_id` is deliberately absent — see the router."""
    # POST-A-399. What a person may take away on the rule form, each a column whose NULL is its own answer: no narration phrase, no amount
    # bound, no proposed ledger, category or narration, no GST split. The router judges the merged rule by the create door's shape after a
    # clear, so a rule is never left with no condition, nothing proposed, a rate with no ledger, or trusted with no ledger.
    CLEARABLE: ClassVar[FrozenSet[str]] = frozenset({
        "description_pattern", "amount_min_paise", "amount_max_paise", "suggested_account_id", "suggested_category",
        "suggested_narration", "suggested_gst_rate_bps"})

    rule_name: Optional[str] = None
    description_pattern: Optional[str] = None
    amount_min_paise: Optional[int] = None
    amount_max_paise: Optional[int] = None
    txn_type: Optional[str] = None
    priority: Optional[int] = None
    match_field: Optional[str] = None
    match_operator: Optional[str] = None
    description_patterns: Optional[list[str]] = None
    suggested_account_id: Optional[str] = None
    suggested_category: Optional[str] = None
    suggested_narration: Optional[str] = None
    suggested_gst_rate_bps: Optional[int] = None
    suggested_is_interstate: Optional[bool] = None
    # BANK-11 step 3 — on BOTH doors, because a validator only at create is one
    # PATCH from being none.
    payee_type: Optional[str] = None
    payee_id: Optional[str] = None
    # D19, migration 413 — the CA marks this rule as covering payments that may
    # attract TDS. It is NOT a withholding: no section, no rate, no base, no
    # amount, and no figure in any journal moves. A line this rule passes is
    # ROUTED to a human worklist, which is the one kind of thing a trusted rule
    # may add — it can only ADD review and never remove one. Migration 404
    # refused a TDS TREATMENT and still does.
    #
    # ON BOTH DOORS, for the reason two lines above: a validator only at create
    # is one PATCH from being none.
    flags_tds_decision: Optional[bool] = None
    is_active: Optional[bool] = None
    # Migration 322 — promote to TRUSTED (posts with no click) or demote. The
    # router gates promotion on banking.approve and records who did it; the
    # model only carries the intent.
    is_trusted: Optional[bool] = None

    @field_validator("rule_name")
    @classmethod
    def not_empty(cls, v: Optional[str]) -> Optional[str]:
        if v is not None and not v.strip():
            raise ValueError("Rule name cannot be blank.")
        return v.strip() if v is not None else None

    @field_validator("suggested_category")
    @classmethod
    def known_category(cls, v: Optional[str]) -> Optional[str]:
        return _validate_category(v)

    @field_validator("suggested_gst_rate_bps")
    @classmethod
    def known_gst_rate(cls, v: Optional[int]) -> Optional[int]:
        return _validate_gst_rate_bps(v)

    @field_validator("txn_type")
    @classmethod
    def known_txn_type(cls, v: Optional[str]) -> Optional[str]:
        return _validate_txn_type(v) if v is not None else None

    # The same three as MatchingRuleIn. A validator only on the create door is
    # one PATCH from being none — the lesson `domain/payroll/identity` records.
    @field_validator("payee_type")
    @classmethod
    def known_payee_type(cls, v):
        return _validate_payee_type(v)

    @field_validator("match_field")
    @classmethod
    def known_match_field(cls, v):
        return _validate_match_field(v)

    @field_validator("match_operator")
    @classmethod
    def known_match_operator(cls, v):
        return _validate_match_operator(v)

    @field_validator("description_patterns")
    @classmethod
    def clean_patterns(cls, v):
        return _validate_patterns(v)

    @model_validator(mode="after")
    def coherent(self):
        # Only checks the fields actually supplied; a partial edit that omits one
        # side of the amount range is legitimate (the stored value stands).
        if (self.amount_min_paise is not None and self.amount_max_paise is not None
                and self.amount_min_paise > self.amount_max_paise):
            raise ValueError("Minimum amount cannot exceed the maximum amount.")
        return self


# ── Shared matching-rule validation ─────────────────────────────────────────
# A rule's suggested_category lands on bank_transactions.category, which carries
# a DB CHECK against the controlled vocabulary (domain.banking.categories). An
# unvalidated rule therefore stored fine and then failed at the moment the CA
# tried to accept it — validate at the point the rule is written instead.

_RULE_TXN_TYPES = frozenset({"debit", "credit", "any"})


def _validate_category(v: Optional[str]) -> Optional[str]:
    if v is None or not str(v).strip():
        return None
    from domain.banking import CATEGORIES, is_valid_category
    value = str(v).strip()
    if not is_valid_category(value):
        raise ValueError(f"Invalid category. Allowed: {', '.join(CATEGORIES)}")
    return value


def _validate_txn_type(v: str) -> str:
    value = (v or "any").strip().lower()
    if value not in _RULE_TXN_TYPES:
        raise ValueError("txn_type must be one of: debit, credit, any.")
    return value


def _validate_gst_rate_bps(v: Optional[int]) -> Optional[int]:
    """A closed vocabulary, matching migration 875's CHECK and charge_gst's
    ALLOWED_RATES_BPS. None means "no GST split"; 0 means "this charge carries no
    GST", which is a different statement and stays distinguishable. A typo in a
    tax head becomes a wrong GSTR-3B, so an arbitrary integer is not accepted."""
    if v is None:
        return None
    from domain.banking import CHARGE_GST_RATES_BPS
    value = int(v)
    if value not in CHARGE_GST_RATES_BPS:
        raise ValueError(
            "Invalid GST rate. Allowed (basis points): "
            + ", ".join(str(r) for r in CHARGE_GST_RATES_BPS))
    return value


def _validate_payee_type(value):
    """The three migration 404's CHECK allows, or a refusal naming them.

    Read off `domain/banking/rules.PAYEE_TYPES` rather than restated, for
    `_validate_match_field`'s reason: the engine's tuple and the database's
    CHECK are what this has to agree with, and a third list here is the one
    that drifts.
    """
    if value is None:
        return None
    from domain.banking.rules import PAYEE_TYPES
    v = str(value).strip().lower()
    if v not in PAYEE_TYPES:
        raise ValueError("Tag the party as one of: " + ", ".join(PAYEE_TYPES))
    return v


def _validate_match_field(value):
    """The four the CHECK allows, or a refusal naming them.

    Read off `domain/banking/rules.MATCH_FIELDS` rather than restated: the
    engine's map and the database's CHECK are the two things this has to agree
    with, and a third list here is the one that would drift.
    """
    if value is None:
        return None
    from domain.banking.rules import MATCH_FIELDS
    v = str(value).strip().lower()
    if v not in MATCH_FIELDS:
        raise ValueError("Match on one of: " + ", ".join(sorted(MATCH_FIELDS)))
    return v


def _validate_match_operator(value):
    if value is None:
        return None
    from domain.banking.rules import MATCH_OPERATORS
    v = str(value).strip().lower()
    if v not in MATCH_OPERATORS:
        raise ValueError("Comparison must be one of: " + ", ".join(MATCH_OPERATORS))
    return v


def _validate_patterns(value):
    """Blank alternatives are DROPPED, not stored.

    An empty string in the list would be a pattern that matches everything —
    so one stray blank row on the form would turn a narrow rule into a rule
    that fires on every transaction, and if that rule is trusted it posts them.
    """
    if value is None:
        return None
    return [t for t in ((p or "").strip() for p in value) if t]


def _validate_rule_shape(rule) -> object:
    lo, hi = rule.amount_min_paise, rule.amount_max_paise
    if lo is not None and hi is not None and lo > hi:
        raise ValueError("Minimum amount cannot exceed the maximum amount.")
    if not any([rule.description_pattern,
                getattr(rule, "description_patterns", None),
                lo is not None, hi is not None,
                (rule.txn_type or "any") != "any"]):
        # A rule with no conditions fires on EVERY transaction, which is never
        # what anyone means and would mask every rule created after it.
        raise ValueError(
            "A rule needs at least one condition — a description pattern, an "
            "amount range, or a debit/credit restriction.")
    if not any([rule.suggested_category, rule.suggested_account_id, rule.suggested_narration]):
        raise ValueError(
            "A rule needs at least one suggestion — a category, an account, or a narration.")
    if rule.suggested_gst_rate_bps is not None and not rule.suggested_account_id:
        # The GST split books the EX-TAX amount to the counter account, so
        # without one there is nowhere for it to go and the post would fail at
        # the last step. Migration 254 carries the same CHECK; catching it here
        # gives the CA the error while they still have the rule form open.
        #
        # A credit-only rule may carry a rate too: money arriving can be an
        # outward supply (a banked cash sale), whose tax is output tax under
        # CGST Act s.9 rather than input credit under s.16. The posting engine
        # decides which by direction; the rule only states the rate.
        raise ValueError(
            "A GST rate needs a ledger to code the amount to — "
            "the split books the ex-tax amount there.")
    return rule


# ── Bank entries (migration 322, docs/architecture/09-bank-entries.md) ──────

class EntriesRedraftIn(BaseModel):
    """One chunk of proposing. `stale_before` is returned by the first chunk of
    a forced refresh and passed back on every later one so the walk ends;
    omit it to draft only the lines nobody has proposed for yet."""
    client_id: str
    limit: int = 100
    stale_before: Optional[str] = None
    transaction_ids: Optional[list[str]] = None


class EntriesPassReadyIn(BaseModel):
    """One chunk of "Pass N ready". only_trusted passes only the lines a
    TRUSTED rule drafted, each on that rule's authority — what the screen
    runs after an import, and what the daily sweep runs."""
    client_id: str
    limit: int = 50
    only_trusted: bool = False
    bank_account_id: Optional[str] = None
    transaction_ids: Optional[list[str]] = None
    # POST-A-489. A person's pass states ONE GST answer for the lines in it that they coded and that can carry GST: a rate
    # from the list, or 0 for "carries none". Absent, those lines are not posted and come back in `gst_unanswered`. Ignored
    # by a trusted-rule sweep, whose lines carry the rule's own treatment.
    gst_rate_bps: Optional[int] = None
    is_interstate: bool = False

    @field_validator("gst_rate_bps")
    @classmethod
    def known_gst_rate(cls, v: Optional[int]) -> Optional[int]:
        return _validate_gst_rate_bps(v)


class PassEntryIn(BaseModel):
    """Pass ONE line. The GST treatment is the ONLY thing this door takes from
    the caller — there are deliberately no account fields, because Pass applies
    the DRAFT on the row. A coding the CA chooses themselves goes through
    `PostBankTxnIn` on `POST /transactions/{id}/post`. Same GST vocabulary as
    that model, which is what "same vocabulary as PostBankTxnIn" meant; an
    earlier wording read as though a CA could code a line here."""
    gst_rate_bps: Optional[int] = None
    is_interstate: bool = False
    # The s.17(5) clause and the Table 3.2 place and recipient, as on PostBankTxnIn (POST-A-615): the line's GST treatment, which is
    # what this door takes from the person passing one line.
    gst_credit_blocked_clause: Optional[str] = Field(default=None, max_length=8)
    gst_place_of_supply: Optional[str] = Field(default=None, max_length=4)
    gst_recipient_class: Optional[str] = Field(default=None, max_length=20)

    @field_validator("gst_rate_bps")
    @classmethod
    def known_gst_rate(cls, v: Optional[int]) -> Optional[int]:
        return _validate_gst_rate_bps(v)

    @field_validator("gst_credit_blocked_clause", "gst_place_of_supply", "gst_recipient_class")
    @classmethod
    def blank_is_none(cls, v: Optional[str]) -> Optional[str]:
        return (v or "").strip() or None

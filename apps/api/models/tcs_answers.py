"""What the routes of tax collected at source answer (POST-A-590)."""
from typing import Any, ClassVar, Optional

from models.answers import Part, StoredRow


class TcsKind(Part):
    kind: str
    label: str
    rate_bps: int
    who_is_left_out: str
    reasons: list[str]


class TcsReason(Part):
    reason: str
    label: str


class TcsChoices(Part):
    kinds: list[TcsKind]
    reasons: list[TcsReason]
    not_offered_because: Optional[str]


class TcsPreview(Part):
    tax_paise: int
    base_paise: int
    rate_bps: int
    reason: Optional[str]
    reason_label: Optional[str]
    notes: list[str]
    who_is_left_out: str
    round_off_paise: int
    total_paise: int


class KeptCustomer(Part):
    customer_id: str


class TcsPeriod(Part):
    financial_year: str
    quarter: str
    start: str
    end: str
    due_date: str


class TcsRow(Part):
    """One invoice on the statement. Its keys are the ones a TDS statement's row has, so one screen and one file writer read both; the "deductee" is the buyer."""
    deductee_name: str
    deductee_pan: str
    section: str
    section_1961: str
    payment_code: str
    payment_code_gap: Optional[str]
    payment_code_assumption: Optional[str]
    nature_of_payment: str
    payment_date: str
    payment_amount_paise: int
    tds_rate_pct: float
    tds_deducted_paise: int
    tds_deposited_paise: int
    challan_no: str
    bsr_code: str
    challan_date: str
    is_lower_deduction: bool
    lower_deduction_cert: Optional[str]
    remark_flag: Optional[str]
    reason_code: Optional[str]
    nothing_deducted_because: Optional[str]
    declaration_number: Optional[str]
    recorded_by: str
    invoice_id: str
    customer_id: Optional[str]
    deposited_by: list[list[Any]]


class TcsChallan(StoredRow):
    TABLE: ClassVar[str] = "tds_challans"


class TcsTieOut(Part):
    books_paise: int
    ledger_paise: int
    difference_paise: int
    matched: bool
    account_found: bool


class TcsStatement(Part):
    period: TcsPeriod
    form: str
    act: str
    statutory_gaps: list[str]
    source: str
    tan: str
    deductor_name: str
    deductor_pan: str
    deductor_address: str
    financial_year: str
    quarter: str
    quarter_end_date: str
    total_payment_paise: int
    total_tds_deducted_paise: int
    total_tds_deposited_paise: int
    deductee_count: int
    deductees: list[TcsRow]
    challans: list[TcsChallan]
    challan_gaps: list[dict[str, Any]]
    validation_errors: list[str]
    warnings: list[str]
    reconciliation: TcsTieOut
    ca_review_required: bool
    keying_sheet: dict[str, Any]

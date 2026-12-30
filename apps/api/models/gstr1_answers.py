"""What the routes that build a GSTR-1 from the books answer (`models/answers.py` says how this is kept true)."""
from __future__ import annotations

from typing import Any, Literal, Optional

from models.answers import ABSENT, Part


# Shared with GSTR-3B

class ReturnPeriodWindow(Part):
    """The period a return covers: a month, or a quarter under the key of its first month (`domain/gst/return_period`)."""
    key: str
    frequency: Literal["monthly", "quarterly"]
    start: str
    end: str
    months: list[str]
    label: str
    #: The month that was asked for, which is not the key where it was a later month of the quarter.
    requested: str
    months_covered: int


class ReturnProblem(Part):
    """One thing the checks found wrong in a return. An error is refused by the portal or filed wrong; a warning is for the CA to judge."""
    field: str
    message: str
    #: The document it is about, or null where it is about the return itself.
    invoice_ref: Optional[str]
    severity: Literal["error", "warning"]


class BooksAgainstLedger(Part):
    """One figure of the return as the documents give it and as the General Ledger holds it."""
    books_paise: int
    ledger_paise: int
    #: The books less the ledger.
    difference_paise: int
    matched: bool


class LedgerReconciliation(Part):
    """What every return's check against the General Ledger says."""
    reconciled: bool
    #: Both are there only for a client with several GST registrations: the ledger is not split between them, so the check is of the whole client.
    scope: Literal["client"] = ABSENT
    scope_note: str = ABSENT


class SavedReturn(Part):
    """The row a built return was kept in."""
    id: str
    status: Literal["draft", "validated"]
    #: True where the period already had a draft and this build replaced its figures.
    revised: bool


# GSTR-1

class Gstr1Counts(Part):
    b2b: int
    b2cs_rate_groups: int
    b2cl: int
    credit_notes_registered: int
    credit_notes_unregistered: int
    exports: int
    sez: int
    deemed_exports: int
    nil_exempt: int
    operator_collects_tcs: int
    operator_pays_tax: int
    client_is_operator: int


class Gstr1TotalsRupees(Part):
    taxable: float
    cgst: float
    sgst: float
    igst: float


class Gstr1Summary(Part):
    """The return in figures a person reviews. The totals are its invoices', before credit and debit notes."""
    period: str
    gstin: str
    counts: Gstr1Counts
    totals_rupees: Gstr1TotalsRupees


class PayloadGap(Part):
    """Something the file does not hold, or holds as recorded with a question about it."""
    kind: str
    #: The document, the period or the GSTIN it is about; empty where it is about the whole return.
    reference_no: str
    reason: str
    #: Only on what is said about Table 12, and empty where no code is recorded.
    hsn_sc: str = ABSENT
    #: True where a document is held out of the file, false where the file carries it and this only reports it.
    withheld: bool


class ChallanReasonCount(Part):
    reason: str
    label: str
    count: int


class Table13Challans(Part):
    """The delivery challans of the period. Both counts are null where they could not be read."""
    read: bool
    count: Optional[int]
    by_reason: list[ChallanReasonCount]
    #: How many the form has no row for.
    not_declared: Optional[int]
    needs_answer: bool
    note: str


class Table13Vouchers(Part):
    """The self-invoices and the payment, receipt and refund vouchers of the period. The count is null where they could not be read."""
    read: bool
    count: Optional[int]
    needs_answer: bool
    note: str


class Table13Coverage(Part):
    """Which kinds of document Table 13 was filled from and which it was not (`domain/gst/table_13_coverage`)."""
    declared_natures: list[str]
    not_read_natures: list[str]
    note: str
    challans: Table13Challans
    vouchers: Table13Vouchers


class Gstr1LedgerReconciliation(LedgerReconciliation):
    net_output_gst: BooksAgainstLedger


# The amendment tables: CGST Act s.37

class CorrectionWindow(Part):
    """How long a filed period can still be corrected (`domain/gst/correction_window`)."""
    period: str
    financial_year: str
    closes_on: str
    #: Below zero once it has closed.
    days_left: int
    status: Literal["open", "closing_soon", "closed"]
    statutory_cutoff: str
    shortened_by_annual_return: bool
    rule: str


class PeriodAmendmentCounts(Part):
    amendments: int
    carry_forward: int
    needs_decision: int


class AmendmentCounts(PeriodAmendmentCounts):
    already_declared: int
    source_periods: int
    expired_periods: int
    closing_soon_periods: int


class AmendedPeriod(Part):
    """An earlier filed period with something to correct, and how long it has."""
    period: str
    #: None where the period itself cannot be read as a month (`window_for`).
    window: Optional[CorrectionWindow]
    counts: PeriodAmendmentCounts


class MovedDocument(Part):
    """A document of an earlier filed period that an amendment does not settle, with its figures."""
    doc_no: str
    #: As the return's own file writes it, DD-MM-YYYY; empty where the entry has no day.
    doc_date: str
    section: str
    taxable_paise: int
    cgst_paise: int
    sgst_paise: int
    igst_paise: int
    cess_paise: int
    from_period: str
    #: None where the period itself cannot be read as a month (`window_for`).
    window: Optional[CorrectionWindow]


class DocumentCarriedForward(MovedDocument):
    """Never declared, so there is no entry to amend: it belongs in this period's ordinary table."""
    counterparty: str
    reason: str


class DocumentToDecide(MovedDocument):
    """One only the CA can settle, with the question."""
    #: Only on a supply through an e-commerce operator (Tables 14 and 15).
    counterparty: str = ABSENT
    question: str


class AmendmentAlreadyDeclared(Part):
    """A correction a later filed return has already made, so it is not made again."""
    section: str
    table: str
    from_period: str
    declared_in: str
    original_ref: str


class AmendmentsIncluded(Part):
    """The corrections to earlier filed returns that this return carries, and what was left out of it."""
    included: Literal[True]
    #: The sections of the file that carry a correction, such as `b2ba`.
    sections: list[str]
    counts: AmendmentCounts
    source_periods: list[str]
    expired: list[AmendedPeriod]
    needs_decision: list[DocumentToDecide]
    carry_forward: list[DocumentCarriedForward]
    closing_soon: list[AmendedPeriod]
    already_declared: list[AmendmentAlreadyDeclared]


class AmendmentsNotAsked(Part):
    """The build was asked to leave the amendment tables out, so none was worked out."""
    included: Literal[False]


# The Invoice Furnishing Facility: CGST Rule 59

class FurnishedMonth(Part):
    """A month recorded as furnished through the facility."""
    id: str
    period: str
    furnished_on: str
    arn: Optional[str]
    note: Optional[str]
    document_count: int
    value_paise: int
    #: Said where the day recorded is after the facility's own last day.
    notice: Optional[str]


class FurnishedDocument(Part):
    """A document left out of the quarter's file because the facility already furnished it."""
    key: str
    kind: str
    number: str
    #: DD-MM-YYYY, as the return's own file writes it.
    date: str
    ctin: str
    value_paise: int
    furnished_for: str


class ChangedSinceFurnished(Part):
    reference_no: str
    kind: str
    furnished_for: str
    reason: str


class QuarterLessFurnished(Part):
    """What a quarter's file leaves out because the facility furnished it (CGST Rule 59(3)), and the totals of each part."""
    months: list[FurnishedMonth]
    left_out: list[FurnishedDocument]
    changed_since: list[ChangedSinceFurnished]
    taxable_left_out_paise: int
    tax_left_out_paise: int
    taxable_in_file_paise: int
    tax_in_file_paise: int


# The answers

class Gstr1FromBooks(Part):
    """A GSTR-1 built from the posted documents of one registration for one period."""
    period: str
    period_window: ReturnPeriodWindow
    gstin: str
    source: Literal["posted_general_ledger"]
    total_igst_paise: int
    total_cgst_paise: int
    total_sgst_paise: int
    total_cess_paise: int
    #: The whole return in GSTN's own format.
    payload: dict[str, Any]
    #: What is uploaded: `payload`, less what a quarterly filer furnished early.
    file_payload: dict[str, Any]
    #: Null for a monthly return, and for a quarter with no month recorded as furnished.
    iff_furnished: Optional[QuarterLessFurnished]
    summary: Gstr1Summary
    invoice_count: int
    taxable_total_paise: int
    tax_total_paise: int
    validation_errors: list[ReturnProblem]
    validation_warnings: list[ReturnProblem]
    payload_gaps: list[PayloadGap]
    table_13_coverage: Table13Coverage
    #: One sentence for each note that carries no compensation cess against an invoice that did.
    cess_gaps: list[str]
    reconciliation: Gstr1LedgerReconciliation
    amendments: AmendmentsIncluded | AmendmentsNotAsked
    ca_review_required: Literal[True]


class Gstr1Kept(Gstr1FromBooks):
    """The same build, kept as the period's draft."""
    saved: SavedReturn

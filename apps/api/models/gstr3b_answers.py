"""What the two routes that build a GSTR-3B from the books answer (`models/answers.py` says how this is kept true)."""
from __future__ import annotations

from typing import Any, Literal, Optional

from pydantic import Field

from models.answers import ABSENT, Part
from models.gstr1_answers import BooksAgainstLedger, LedgerReconciliation, ReturnPeriodWindow, ReturnProblem, SavedReturn


# ── Figures used in more than one place ──────────────────────────────────────

class ThreeHeadsPaise(Part):
    """Integrated, central and State tax, in paise."""
    igst_paise: int
    cgst_paise: int
    sgst_paise: int


class TaxHeadPaise(ThreeHeadsPaise):
    """The three taxes and the cess, in paise."""
    cess_paise: int


class TaxHeadPaiseTotal(TaxHeadPaise):
    """The four heads and what they add up to, in paise."""
    total_paise: int


class TaxedValuePaise(TaxHeadPaise):
    """A taxable value and the four heads of tax on it, in paise."""
    taxable_value_paise: int


class TaxByHead(Part):
    """The four heads in paise, keyed by the head alone."""
    igst: int
    cgst: int
    sgst: int
    cess: int


# ── The electronic credit ledger ─────────────────────────────────────────────

class CreditCarriedIn(Part):
    """What the return before this one left in the credit ledger."""
    balance: TaxHeadPaiseTotal
    period: str
    status: str
    as_of: str
    is_filed: bool


class CreditRecorded(Part):
    """The opening balance a person recorded from the portal."""
    balance: TaxHeadPaiseTotal
    note: Optional[str]
    recorded_at: Optional[str]


class CreditLedgerOpening(Part):
    """The credit the return opened with and where it was taken from. `known` false has no balance: nobody gave it, or it could not be read."""
    source: Literal["recorded", "previous_return", "not_recorded", "unreadable"]
    label: str
    known: bool
    window_start: str
    balance: Optional[TaxHeadPaiseTotal]
    chain: Optional[CreditCarriedIn]
    recorded: Optional[CreditRecorded]
    recorded_minus_chain: Optional[TaxHeadPaise]
    sentences: list[str]


class CreditLedgerStatement(Part):
    """The electronic credit ledger as the return opened it and left it. Nothing is left where nothing was set off."""
    opening: CreditLedgerOpening
    closing: Optional[TaxHeadPaiseTotal]
    closing_as_of: str
    note: str


class PortalStatement(Part):
    """One of the portal's two running statements, and what this return does to it. The balances are null where the opening is not known."""
    statement: Literal["credit_reclaim", "reverse_charge"]
    name: str
    where: str
    adds_label: str
    uses_label: str
    source: Literal["recorded", "carried", "not_recorded", "unreadable"]
    known: bool
    provisional_periods: list[str]
    sentence: str
    opening: Optional[TaxHeadPaiseTotal]
    adds: TaxHeadPaiseTotal
    uses: TaxHeadPaiseTotal
    closing: Optional[TaxHeadPaiseTotal]
    short_by: Optional[TaxHeadPaiseTotal]
    recorded_here: bool
    note: Optional[str]


# ── Interest and late fee ────────────────────────────────────────────────────

class InterestStep(Part):
    """The days of a delay charged at one rate."""
    from_: str = Field(alias="from")
    to: str
    days: int
    rate_bps: int


class LateInterest(Part):
    """Section 50 interest on one head of tax. `steps` is empty where one rate ran throughout."""
    head: Literal["igst", "cgst", "sgst", "cess"]
    section: str
    base_paise: int
    rate_bps: int
    days: int
    interest_paise: int
    basis: str
    caveats: list[str]
    steps: list[InterestStep]


class LateFeeWorked(Part):
    """The section 47 late fee, and the notifications that gave up part of it."""
    return_type: str
    financial_year: str
    days: int
    is_nil_return: bool
    fee_paise: int
    capped: bool
    cap_paise: int
    turnover_band_assumed: bool
    cap_gap: Optional[str]
    caveats: list[str]
    source: str
    reliefs: list[str]


class LateFeeRefused(Part):
    """A late fee that is not worked out, and why."""
    refused: Literal[True]
    code: str
    return_type: str
    financial_year: str
    days: int
    reason: str


class LateFilingNotAsked(Part):
    """No filing date was given, so nothing late is worked out."""
    available: Literal[False]
    reason: str


class LateFilingWorked(Part):
    """What filing on the given date costs."""
    available: Literal[True]
    due_date: str
    filed_on: str
    days_late: int
    interest_by_head: list[LateInterest]
    #: None, with the sentence after it, while the tax paid in cash is not worked out.
    interest_total_paise: Optional[int]
    interest_gap: Optional[str]
    late_fee: LateFeeWorked | LateFeeRefused
    caveats: list[str]


# ── What the return says beside its figures ──────────────────────────────────

class ReturnRowNote(Part):
    """A row of the return that is nil or short, and why."""
    row: str
    label: str
    reason: str


class DistributedCredit(Part):
    """A document an Input Service Distributor sent this registration. A credit note's figures are negative."""
    id: str
    document_no: str
    document_date: str
    kind: str
    isd_gstin: str
    eligible: TaxHeadPaise
    ineligible: TaxHeadPaise
    total_paise: int
    origin: str
    period: str


class DistributorOnReturn(Part):
    """What an Input Service Distributor has to do with the return."""
    received: list[DistributedCredit]
    waiting: list[DistributedCredit]
    owed_paise: int
    said: list[str]


class InwardUntaxed(Part):
    """Table 5: purchases that bear no GST."""
    composition_exempt_nil_inter_paise: int
    composition_exempt_nil_intra_paise: int
    non_gst_inter_paise: int
    non_gst_intra_paise: int
    unsaid_paise: int
    unsaid_documents: list[str]


class LateBill(Part):
    """A bill of this return whose invoice is of an earlier month."""
    bill_id: str
    bill_no: str
    supplier: str
    invoice_date: str
    booked_on: str
    credit_paise: int
    credit_time_over: bool
    credit_until: Optional[str]


class ReverseChargeMoved(Part):
    """A reverse-charge bill whose tax fell due in another period than its own."""
    bill_id: str
    bill_no: str
    supplier: str
    bill_date: str
    fell_due_on: str
    because: Literal["paid", "received", "own_invoice"]
    why: str
    tax_paise: int
    section: str


class ReverseChargeTiming(Part):
    """`due_earlier` is in this return and fell due before it; `due_here` fell due in it and is in a later one."""
    due_earlier: list[ReverseChargeMoved]
    due_here: list[ReverseChargeMoved]
    not_seen: Optional[str]


class BillWithoutPaper(Part):
    """A bill whose credit has no paper behind it here."""
    bill_id: str
    bill_no: str
    vendor_id: str
    supplier: str
    bill_date: str
    tax_paise: int


class SelfInvoiceToIssue(BillWithoutPaper):
    """A reverse-charge bill that needs the client's own invoice, and how long is left."""
    received_on: str
    basis: Literal["receipt_note", "bill_date"]
    state: Literal["in_time", "last_day", "late", "no_limit"]
    last_day: Optional[str]
    days: int
    says: str
    stands_in: Optional[str]


class SelfInvoiceNotDecided(Part):
    """A supplier whose registration nobody has recorded, with the bills that turn on it."""
    vendor_id: str
    supplier: str
    bills: int
    tax_paise: int
    why: str


class SupplierNotRegistered(BillWithoutPaper):
    """A bill that charges GST, dated after its supplier's registration ended."""
    ended_on: str
    why: str


class PapersBehindCredit(Part):
    """The bills in the return whose credit has no paper behind it here."""
    to_issue: list[SelfInvoiceToIssue]
    not_decided: list[SelfInvoiceNotDecided]
    supplier_not_registered: list[SupplierNotRegistered]
    rests_on_it: str


# ── The check against the GSTR-1 that was filed ──────────────────────────────

class TieOutFigure(Part):
    """One figure on both returns, in paise. `difference` is the books less what was filed."""
    gstr1_filed: int
    books_3b: int
    difference: int


class TieOutRow(Part):
    """One row of the check, its figures by name."""
    code: str
    label: str
    figures: dict[str, TieOutFigure]
    state: Literal["matched", "differs"]


class DocumentHeads(Part):
    """A document's taxable value and taxes, in paise."""
    taxable_paise: int
    cgst_paise: int
    sgst_paise: int
    igst_paise: int
    cess_paise: int


class MissingDocument(DocumentHeads):
    """A document on one side only: the books or the filed GSTR-1. A note to an unregistered person carries no `inv_typ`."""
    kind: Literal["invoice", "note"]
    doc_no: str
    doc_date: str
    section: str
    inv_typ: str = ABSENT
    counterparty: str
    declare_in: str


class ChangedParticular(Part):
    """Something declared about a document, other than its figures, that the books now say differently."""
    what: str
    filed: str
    books: str


class ComparedDocument(Part):
    """A document as it was filed and as the books now give it. `delta` is the books less what was filed."""
    doc_no: str
    kind: Literal["invoice", "note"]
    counterparty: str
    doc_date: str
    filed: DocumentHeads
    books: DocumentHeads
    delta: DocumentHeads
    books_entry: dict[str, Any]
    books_group: str
    declare_in: str


class ChangedDocument(ComparedDocument):
    """A document filed with other figures than the books now give it."""
    section: str
    changed: list[ChangedParticular]


class ReclassifiedDocument(ComparedDocument):
    """A document that now belongs in another GSTR-1 table than the one it was filed in."""
    filed_section: str
    books_section: str
    filed_inv_typ: str
    books_inv_typ: str


class ChangedB2csRow(Part):
    """A Table 7 total that moved."""
    supply_type: str
    rate: Optional[float]
    place_of_supply: str
    filed: DocumentHeads
    books: DocumentHeads
    delta: DocumentHeads
    declare_in: str


class MissingDocuments(Part):
    """How many there are, and the first of them."""
    count: int
    documents: list[MissingDocument]
    truncated: bool


class ChangedDocuments(Part):
    """How many there are, and the first of them."""
    count: int
    documents: list[ChangedDocument]
    truncated: bool


class ReclassifiedDocuments(Part):
    """How many there are, and the first of them."""
    count: int
    documents: list[ReclassifiedDocument]
    truncated: bool


class ChangedB2csRows(Part):
    """How many there are, and the first of them."""
    count: int
    documents: list[ChangedB2csRow]
    truncated: bool


class DocumentNotInGstr1(Part):
    """A document the GSTR-1 build could not carry."""
    kind: Optional[str]
    reference_no: Optional[str]
    reason: Optional[str]


class CauseChangedSinceFiling(Part):
    kind: Literal["documents_changed_since_filing"]
    label: str
    figures_paise: TaxedValuePaise
    missing_from_return: MissingDocuments
    missing_from_books: MissingDocuments
    amount_changed: ChangedDocuments
    reclassified: ReclassifiedDocuments
    b2cs_changed: ChangedB2csRows


class CauseNoGstr1CanCarry(Part):
    kind: Literal["supplies_no_gstr1_can_carry"]
    label: str
    figures_paise: TaxedValuePaise
    consequence: str


class CauseBuildersDisagree(Part):
    kind: Literal["the_two_builders_disagree"]
    label: str
    figures_paise: TaxedValuePaise
    documents_the_gstr1_could_not_carry: list[DocumentNotInGstr1]


class DriftDocuments(Part):
    """Every document behind the change since filing, uncut."""
    missing_from_return: list[MissingDocument]
    missing_from_books: list[MissingDocument]
    amount_changed: list[ChangedDocument]
    reclassified: list[ReclassifiedDocument]
    b2cs_changed: list[ChangedB2csRow]


class TieOutAttribution(Part):
    """The difference split into what explains it: `total` is the other three added up."""
    total: TaxedValuePaise
    drift: TaxedValuePaise
    books_only: TaxedValuePaise
    remainder: TaxedValuePaise
    drift_documents: DriftDocuments
    held_out_of_gstr1: list[DocumentNotInGstr1]


class TieOutBase(Part):
    """What every check of the return against the filed GSTR-1 says."""
    period: str
    gstin: str
    portal_locks_outward_tables: bool
    registration_caveat: Optional[str]
    verified: bool
    ca_review_required: Literal[True]
    message: str
    gaps: list[str]


class TieOutUnavailable(TieOutBase):
    """The filed GSTR-1 could not be read, so nothing was checked."""
    status: Literal["unavailable"]


class TieOutNotFiled(TieOutBase):
    """No GSTR-1 is recorded as filed for the period, so there is nothing to check against."""
    status: Literal["not_filed"]
    draft_exists: bool


class TieOutFiled(TieOutBase):
    """The filed GSTR-1 the return is checked against. `filed_at` is when it was recorded here, `filed_on` the date stated for it."""
    filed_at: Optional[str]
    filed_on: Optional[str]
    arn: Optional[str]


class TieOutPayloadMissing(TieOutFiled):
    """The GSTR-1 is recorded as filed and its figures are not kept here."""
    status: Literal["payload_missing"]


class TieOutCompared(TieOutFiled):
    status: Literal["ok"]
    rows: list[TieOutRow]
    held_out: TaxedValuePaise
    filed_amendment_sections: list[str]


class TieOutTied(TieOutCompared):
    tied: Literal[True]


class TieOutDiffers(TieOutCompared):
    """The two do not agree: by how much, why, and how to put it right. `gstr3b_filed` is null where it could not be read."""
    tied: Literal[False]
    gstr3b_filed: Optional[bool]
    difference: TaxedValuePaise
    attribution: TieOutAttribution
    causes: list[CauseChangedSinceFiling | CauseNoGstr1CanCarry | CauseBuildersDisagree]
    route: list[str]


# ── The working behind the return's figures ──────────────────────────────────

class Gstr3bOutward(Part):
    """Table 3.1 (a), (b), (c) and (e)."""
    taxable_value_paise: int
    taxable_cgst_paise: int
    taxable_sgst_paise: int
    taxable_igst_paise: int
    zero_rated_paise: int
    zero_rated_igst_paise: int
    nil_exempt_paise: int
    non_gst_paise: int


class OperatorSupplies(Part):
    """Table 3.1.1: supplies on which an e-commerce operator pays the tax."""
    as_operator: TaxedValuePaise
    through_operator_paise: int


class ReverseChargeInward(ThreeHeadsPaise):
    """Table 3.1(d): purchases on which the client pays the tax."""
    taxable_value_paise: int


class AdvancesOnReturn(ThreeHeadsPaise):
    """The part of Table 3.1(a) that is advances received less advances adjusted. Can be negative."""
    taxable_value_paise: int
    rule: str


class InterStateValue(Part):
    """The value of the supplies to one State and the integrated tax on them, in paise."""
    txval: int
    iamt: int


class InterStateSupplies(Part):
    """Table 3.2, each by the State code of the place of supply."""
    unregistered: dict[str, InterStateValue]
    composition: dict[str, InterStateValue]
    uin: dict[str, InterStateValue]


class Gstr3bCredit(ThreeHeadsPaise):
    """The credit in the purchase register, then Table 4(A) (`avail_`) and Table 4(C) (`net_`)."""
    avail_cgst_paise: int
    avail_sgst_paise: int
    avail_igst_paise: int
    net_cgst_paise: int
    net_sgst_paise: int
    net_igst_paise: int


class CreditReversalReason(TaxHeadPaise):
    reason: str
    reclaimable: bool


class CreditReversal(Part):
    """Table 4(B): (1) is permanent, (2) can be taken again."""
    permanent_paise: TaxHeadPaise
    reclaimable_paise: TaxHeadPaise
    reasons: list[CreditReversalReason]


class Rule364Figures(Part):
    """Credit allowed and credit held back, in paise."""
    allowed_igst_paise: int
    allowed_cgst_paise: int
    allowed_sgst_paise: int
    allowed_cess_paise: int
    withheld_igst_paise: int
    withheld_cgst_paise: int
    withheld_sgst_paise: int
    withheld_cess_paise: int
    withheld_total_paise: int


class Rule364Document(Rule364Figures):
    """One purchase whose credit is held back, or that was not matched with GSTR-2B."""
    document_id: str
    label: str
    supplier: str
    verdict: Literal["not_in_2b", "blocked_by_2b", "more_than_2b", "not_assessed"]
    reason: str


class Rule364PerDocument(Rule364Figures):
    """Rule 36(4) asked of each purchase."""
    applied: bool
    withheld: list[Rule364Document]
    not_assessed: list[Rule364Document]
    notes: list[str]


class Rule364Working(Part):
    """Rule 36(4): the credit in the books against GSTR-2B. `compared` is false where no GSTR-2B is held for the period."""
    gstr2a_record_count: int
    gstr2a_cgst_paise: int
    gstr2a_sgst_paise: int
    gstr2a_igst_paise: int
    cap_applied: bool
    compared: bool
    self_assessed_cgst_paise: int
    self_assessed_sgst_paise: int
    self_assessed_igst_paise: int
    per_document: Rule364PerDocument


class CreditSpent(Part):
    """Which credit paid which tax: the credit's head, then the tax's."""
    igst: TaxByHead
    cgst: TaxByHead
    sgst: TaxByHead
    cess: TaxByHead


class CashByHead(Part):
    igst: Optional[int]
    cgst: Optional[int]
    sgst: Optional[int]
    cess: Optional[int]


class PaymentByHead(Part):
    """Table 6.1: what is payable, what credit pays and what is paid in cash. The last two are empty while nothing is set off."""
    payable: TaxByHead
    through_credit: Optional[CreditSpent]
    cash: CashByHead


class Gstr3bNetPayable(Part):
    """What is left after credit. The challan is `total_paise` and the two cash lines. All but those two lines are None while the opening
    balance of the credit ledger is not known (`credit_ledger.opening`), because nothing is then set off."""
    igst_paise: Optional[int]
    cgst_paise: Optional[int]
    sgst_paise: Optional[int]
    total_paise: Optional[int]
    rcm_cash_paise: int
    operator_cash_paise: int
    challan_total_paise: Optional[int]


class CreditUse(Part):
    available_paise: Optional[int]
    consumed_paise: Optional[int]
    carried_forward_paise: Optional[int]


class Gstr3bWorking(Part):
    """The return table by table, in paise."""
    outward: Gstr3bOutward
    operator_3_1_1: OperatorSupplies
    advances_11: AdvancesOnReturn
    inter_state_3_2: InterStateSupplies
    rcm_inward: ReverseChargeInward
    itc: Gstr3bCredit
    itc_reversal: CreditReversal
    rule_36_4: Rule364Working
    payment_by_head: PaymentByHead
    #: By whether the supplier was registered: only the words that occur in the period are there.
    reverse_charge_by_supplier: dict[str, TaxByHead]
    net_payable: Gstr3bNetPayable
    itc_utilisation: CreditUse


# ── The return against the ledger ────────────────────────────────────────────

class OutputAgainstLedger(BooksAgainstLedger):
    #: Tax on advances, which the ledger does not hold, left out of the comparison.
    advance_tax_excluded_paise: int


class BankLinesOnReturn(Part):
    """What the bank lines marked as carrying GST put on the return."""
    itc_paise: int
    blocked_paise: int
    output_tax_paise: int
    inward_line_count: int
    outward_line_count: int


class AssetDisposalsOnReturn(Part):
    """What the fixed assets sold in the period put on the return."""
    output_tax_paise: int
    taxable_value_paise: int
    count: int


class Gstr3bReconciliation(LedgerReconciliation):
    output_gst: OutputAgainstLedger
    itc: BooksAgainstLedger
    bank_lines: BankLinesOnReturn
    asset_disposals: AssetDisposalsOnReturn
    ledger_by_head: dict[str, int]


# ── The two answers ──────────────────────────────────────────────────────────

class Gstr3bFromBooks(Part):
    """A GSTR-3B built from the books: the figures, the file and everything to check before it is filed."""
    period: str
    period_window: ReturnPeriodWindow
    months_without_gstr2b: list[str]
    gstin: str
    source: Literal["posted_general_ledger"]
    validation_errors: list[ReturnProblem]
    validation_warnings: list[ReturnProblem]
    tax_liability_paise: int
    itc_claimed_paise: int
    #: This, the cash payable and the credit carried forward are None while the credit ledger's opening balance is not known.
    net_tax_paise: Optional[int]
    rcm_cash_paise: int
    operator_cash_paise: int
    cash_payable_paise: Optional[int]
    itc_carried_forward_paise: Optional[int]
    credit_ledger: CreditLedgerStatement
    portal_statements: list[PortalStatement]
    payload: dict[str, Any]
    late_filing: LateFilingNotAsked | LateFilingWorked
    table_4a_gaps: list[ReturnRowNote]
    undeclarable_rows: list[ReturnRowNote]
    distributor: DistributorOnReturn
    inward_untaxed: InwardUntaxed
    itc_barred: TaxHeadPaise
    registration_caveat: Optional[str]
    gstr1_tie_out: TieOutUnavailable | TieOutNotFiled | TieOutPayloadMissing | TieOutTied | TieOutDiffers
    bank_line_caveats: list[str]
    late_bills: list[LateBill]
    reverse_charge_timing: ReverseChargeTiming
    papers_behind_the_credit: PapersBehindCredit
    imports_waiting: Optional[str]
    disposal_caveats: list[str]
    working: Gstr3bWorking
    reconciliation: Gstr3bReconciliation
    ca_review_required: Literal[True]


class Gstr3bKept(Gstr3bFromBooks):
    """A GSTR-3B built from the books and kept as the period's draft, or shown and not kept, with what to record first."""
    saved: Optional[SavedReturn]
    not_kept: Optional[str]

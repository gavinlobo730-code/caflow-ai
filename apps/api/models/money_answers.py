"""What the routes that serve a client's documents and money answer (POST-A-033; `models/answers.py` says how this is kept true)."""
from __future__ import annotations

from typing import ClassVar, Literal, Optional

from models.answers import ABSENT, KeptPaper, Part, StoredRow
from models.invoices import ChargeKind


class SupplierName(StoredRow):
    TABLE: ClassVar[str] = "vendors"
    ONLY: ClassVar[tuple[str, ...]] = ("name",)


class CustomerOnInvoice(StoredRow):
    TABLE: ClassVar[str] = "customers"
    ONLY: ClassVar[tuple[str, ...]] = ("id", "name", "email", "gstin", "phone")


# ── Sales ────────────────────────────────────────────────────────────────────

class SalesInvoiceRow(StoredRow):
    TABLE: ClassVar[str] = "client_sales_invoices"
    status: Literal["draft", "issued", "partially_paid", "paid", "cancelled"] = ABSENT
    attachments: list[KeptPaper] = ABSENT
    # Migration 1018 (POST-A-590), later than the snapshot the columns are read from: the income tax collected from the buyer.
    tcs_kind: Optional[str] = None
    tcs_part_paise: Optional[int] = None
    tcs_base_paise: int = 0
    tcs_rate_bps: int = 0
    tcs_paise: int = 0
    tcs_reason: Optional[str] = None
    tcs_certificate_no: Optional[str] = None


class SalesInvoiceLineRow(StoredRow):
    TABLE: ClassVar[str] = "client_sales_invoice_lines"
    charge_kind: Optional[ChargeKind] = None
    cost_centre_id: Optional[str] = None                     # migration 1005 (POST-A-965), later than the snapshot the columns are read from


class SalesInvoiceWithLines(SalesInvoiceRow):
    lines: list[SalesInvoiceLineRow]


class EwayAssessment(Part):
    """Whether the goods need an e-way bill: CGST Rule 138(1) with Explanation 2 (`domain/gst/eway`)."""
    consignment_value_paise: int
    threshold_paise: int
    exceeds_threshold: bool
    goods_lines: int
    service_lines: int
    unclassified_lines: int
    excluded_exempt_paise: int
    verdict: Literal["required", "not_required", "undetermined"]
    reason: str
    gaps: list[str]


class IrpFinding(Part):
    """One thing the e-invoice portal would refuse (`domain/gst/irp_validations`)."""
    field: str
    value: str
    reason: str
    source: str


class IrnAssessment(Part):
    """Whether the invoice must carry an IRN: CGST Rule 48(4) (`domain/gst/irn_scope`)."""
    verdict: Literal["required", "not_required", "not_known"]
    supply_in_scope: Optional[bool]
    supply_reason: str
    threshold_paise: Optional[int]
    threshold_citation: str
    turnover_paise: Optional[int]
    turnover_exceeds: Optional[bool]
    turnover_unknown: bool
    reason: str
    gaps: list[str]
    irp_findings: list[IrpFinding]


class SalesInvoiceDetail(SalesInvoiceWithLines):
    """One invoice with its lines and what the server says about it: each notice is a sentence, or null where there is nothing to say."""
    customers: Optional[CustomerOnInvoice]
    eway_assessment: EwayAssessment
    gst_treatment: Literal["regular", "export_with_payment", "export_without_payment", "sez_with_payment", "sez_without_payment", "deemed_export"]
    cess_notice: Optional[str]
    classification_notice: Optional[str]
    operator_notice: Optional[str]
    document_notice: Optional[str]
    irn_assessment: IrnAssessment
    created_by_name: Optional[str]
    #: How many decimals the invoice's own currency has; null where the currency list does not hold it.
    minor_unit: Optional[int] = ABSENT


class ReceiptRow(StoredRow):
    TABLE: ClassVar[str] = "receipts"
    attachments: list[KeptPaper] = ABSENT
    #: What the posting could not tell about the account the money went into, or null (`domain/accounting/payment_account`).
    posting_account_notice: Optional[str]


# ── Purchases ────────────────────────────────────────────────────────────────

class PurchaseBillRow(StoredRow):
    TABLE: ClassVar[str] = "purchase_bills"
    status: Literal["draft", "received", "partially_paid", "paid", "cancelled"] = ABSENT


class PurchaseBillLineRow(StoredRow):
    TABLE: ClassVar[str] = "purchase_bill_lines"
    charge_kind: Optional[ChargeKind] = None
    cost_centre_id: Optional[str] = None                     # migration 1005 (POST-A-965), later than the snapshot the columns are read from


class PurchaseBillDetail(PurchaseBillRow):
    lines: list[PurchaseBillLineRow]
    cess_notice: Optional[str]
    minor_unit: Optional[int] = ABSENT


class PurchasePaymentRow(StoredRow):
    """A payment to a supplier. `allocated_to_bill_paise` is there only where the list was asked for one bill's payments."""
    TABLE: ClassVar[str] = "purchase_payments"
    attachments: list[KeptPaper] = ABSENT
    vendors: Optional[SupplierName] = None
    posting_account_notice: Optional[str]
    allocated_to_bill_paise: int = ABSENT

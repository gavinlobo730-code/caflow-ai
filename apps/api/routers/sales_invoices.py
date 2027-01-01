"""Sales invoice routes. CGST Act s.31 and Rule 46: a tax invoice and its particulars. IGST Act ss.7 and 8: inside a State the tax is CGST and SGST, between
States it is IGST.

Each route reads the request, asks who may (`rbac`), calls `services/sales_invoices/` and wraps the answer. Nothing is worked out here and no table is
read here (POST-A-039); `services/sales_invoices/__init__.py` says which module holds what.
"""

from typing import Annotated, Optional
from fastapi import APIRouter, Depends, Header, Query
from models.answers import answers
from models.money_answers import SalesInvoiceDetail, SalesInvoiceWithLines
from models.tcs_answers import TcsChoices, TcsPreview
from models.common import api_response
from models.invoices import SalesInvoiceIn, SalesInvoiceUpdateIn
from models.iso_date import OptionalIsoDate
from core.permissions import rbac
from services import idempotency
from models.sales_invoice_requests import InclusiveRateIn, TcsPreviewIn, _BulkInvoicesIn, _SendInvoiceBody
from services.sales_invoices import (
    credit_terms, invoice_creation, invoice_edits, invoice_issue, invoice_mail, invoice_numbers, invoice_pricing, invoice_reads, ledger_repair,
    supply_treatment, tcs_on_invoice,
)
router = APIRouter(prefix="/api/sales-invoices", tags=["sales_invoices"])


@router.get("/credit-position")
def credit_position(
    client_id: str = Query(...),
    customer_id: str = Query(...),
    invoice_paise: int = Query(0, ge=0),
    current_user: dict = Depends(rbac("accounting", "read")),
):
    """Where one prospective invoice would leave a customer against their recorded credit limit (SALES-25 b)."""
    return api_response(True, credit_terms.credit_position(client_id=client_id, customer_id=customer_id, invoice_paise=invoice_paise,
                                                           current_user=current_user))


@router.get("/next-number")
def next_invoice_number(
    client_id: str,
    invoice_date: Optional[str] = None,
    invoice_no: Optional[str] = None,
    current_user: dict = Depends(rbac("accounting", "read")),
):
    """The next number in this client's series, for the invoice form to pre-fill."""
    return api_response(True, invoice_numbers.next_invoice_number(client_id=client_id, invoice_date=invoice_date, invoice_no=invoice_no,
                                                                  current_user=current_user))


@router.get("/", responses=answers(list[SalesInvoiceWithLines]))
def list_invoices(
    client_id: str = Query(..., description="CA client ID — required"),
    customer_id: Optional[str] = Query(None),
    status: Optional[str] = Query(None),
    date_from: Optional[str] = Query(None),
    date_to: Optional[str] = Query(None),
    from_date: Optional[str] = Query(None, description="Alias for date_from"),
    to_date: Optional[str] = Query(None, description="Alias for date_to"),
    search: Optional[str] = Query(None, description="Match invoice number (case-insensitive)"),
    limit: int = Query(50, ge=1, le=500),
    offset: int = Query(0, ge=0),
    current_user: dict = Depends(rbac("accounting", "read")),
):
    """List sales invoices with optional filters."""
    return api_response(True, invoice_reads.list_invoices(client_id=client_id, customer_id=customer_id, status=status, date_from=date_from,
                                                          date_to=date_to, from_date=from_date, to_date=to_date, search=search, limit=limit,
                                                          offset=offset, current_user=current_user))


@router.post("/")
def create_invoice(
    data: SalesInvoiceIn,
    current_user: dict = Depends(rbac("accounting", "write")),
    idempotency_key: Annotated[Optional[str], Header(alias=idempotency.HEADER)] = None,
):
    """The same save sent again with the same key returns the first answer and makes no second document (POST-B-279, `services/idempotency.run_once`);
    without a key it runs as before."""
    return invoice_creation.create_invoice(data=data, current_user=current_user, idempotency_key=idempotency_key)


@router.post("/inclusive-rate")
def inclusive_rate(
    data: InclusiveRateIn,
    current_user: dict = Depends(rbac("accounting", "write")),
):
    """The unit rate before GST that a GST-inclusive figure stands for, with the line it gives, as the invoice will compute it
    (`domain/sales/inclusive_price` has the whole account, and why an exact rate does not always exist)."""
    return api_response(True, invoice_pricing.inclusive_rate(data=data, current_user=current_user))


@router.get("/tcs-choices", responses=answers(TcsChoices))
def tcs_choices(
    invoice_date: Annotated[OptionalIsoDate, Query()] = None,
    current_user: dict = Depends(rbac("accounting", "read")),
):
    """What an invoice of this day may collect income tax at source on, with each rate and who is left out (Income-tax Act 2025, s.394)."""
    return api_response(True, tcs_on_invoice.tcs_choices(invoice_date=invoice_date))


@router.post("/tcs-preview", responses=answers(TcsPreview))
def tcs_preview(
    data: TcsPreviewIn,
    current_user: dict = Depends(rbac("accounting", "write")),
):
    """The income tax collected from the buyer on an invoice still being typed, by the rule the save uses. It writes nothing."""
    return api_response(True, tcs_on_invoice.tcs_preview(data=data, current_user=current_user))


@router.post("/bulk")
def bulk_create_invoices(
    payload: _BulkInvoicesIn,
    current_user: dict = Depends(rbac("accounting", "write")),
):
    """Create many sales invoices in ONE request."""
    return api_response(True, invoice_creation.bulk_create_invoices(payload=payload, current_user=current_user))


@router.get("/classification-notice")
def classification_notice(
    supply_type: Optional[str] = Query(None),
    invoice_type: Optional[str] = Query(None),
    place_of_supply: Optional[str] = Query(None),
    has_central_or_state_tax: bool = Query(False),
    has_cess: bool = Query(False),
    ecommerce_supply: Optional[str] = Query(None),
    invoice_date: Optional[str] = Query(None),
    has_tax: bool = Query(False),
    current_user: dict = Depends(rbac("accounting", "read")),
):
    """What to look at where the boxes that decide an invoice's GSTR-1 table say different things, or null (POST-A-854)."""
    return api_response(True, supply_treatment.classification_notice(supply_type=supply_type, invoice_type=invoice_type,
                                                                     place_of_supply=place_of_supply,
                                                                     has_central_or_state_tax=has_central_or_state_tax, has_cess=has_cess,
                                                                     ecommerce_supply=ecommerce_supply, invoice_date=invoice_date, has_tax=has_tax,
                                                                     current_user=current_user))


@router.get("/{invoice_id}", responses=answers(SalesInvoiceDetail))
def get_invoice(
    invoice_id: str,
    current_user: dict = Depends(rbac("accounting", "read")),
):
    """Get a single invoice with its line items."""
    return api_response(True, invoice_reads.get_invoice(invoice_id=invoice_id, current_user=current_user))


@router.patch("/{invoice_id}")
def update_invoice(
    invoice_id: str,
    data: SalesInvoiceUpdateIn,
    current_user: dict = Depends(rbac("accounting", "write")),
):
    """Update an invoice."""
    return api_response(True, invoice_edits.update_invoice(invoice_id=invoice_id, data=data, current_user=current_user))


@router.get("/{invoice_id}/issue-preflight")
def issue_preflight(
    invoice_id: str,
    current_user: dict = Depends(rbac("accounting", "read")),
):
    """Everything that would stop `POST /{invoice_id}/issue` right now, listed (POST-A-125)."""
    return api_response(True, invoice_issue.issue_preflight(invoice_id=invoice_id, current_user=current_user))


@router.post("/{invoice_id}/issue")
def issue_invoice(
    invoice_id: str,
    current_user: dict = Depends(rbac("accounting", "write")),
):
    """Transition invoice from draft → issued."""
    return api_response(True, invoice_issue.issue_invoice(invoice_id=invoice_id, current_user=current_user))


@router.post("/{invoice_id}/cancel")
def cancel_invoice(
    invoice_id: str,
    current_user: dict = Depends(rbac("accounting", "approve")),
):
    """Cancel a sales invoice."""
    return api_response(True, invoice_issue.cancel_invoice(invoice_id=invoice_id, current_user=current_user))


@router.delete("/{invoice_id}")
def delete_invoice(
    invoice_id: str,
    current_user: dict = Depends(rbac("accounting", "write")),
):
    """Hard-delete a DRAFT sales invoice."""
    return api_response(True, invoice_edits.delete_invoice(invoice_id=invoice_id, current_user=current_user))


@router.get("/maintenance/unposted")
def list_unposted(
    client_id: Optional[str] = Query(None),
    current_user: dict = Depends(rbac("accounting", "read")),
):
    """List issued-but-unposted invoices (status='issued' AND journal_entry_id IS NULL)."""
    return api_response(True, ledger_repair.list_unposted(client_id=client_id, current_user=current_user))


@router.get("/maintenance/posted-drafts")
def list_posted_drafts(
    client_id: Optional[str] = Query(None),
    current_user: dict = Depends(rbac("accounting", "read")),
):
    """Draft invoices that already have a live Sales entry in the ledger (POST-A-092): the other direction of `maintenance/unposted`."""
    return api_response(True, ledger_repair.list_posted_drafts(client_id=client_id, current_user=current_user))


@router.post("/{invoice_id}/repost-journal")
def repost_journal(
    invoice_id: str,
    current_user: dict = Depends(rbac("accounting", "write")),
):
    """Remediate an issued-but-unposted invoice by posting its journal."""
    return api_response(True, ledger_repair.repost_journal(invoice_id=invoice_id, current_user=current_user))


@router.get("/{invoice_id}/pdf")
def download_sales_invoice_pdf(
    invoice_id: str,
    current_user: dict = Depends(rbac("invoice", "read")),
):
    """Download a GST tax invoice PDF for a client_sales_invoice."""
    return invoice_mail.download_sales_invoice_pdf(invoice_id=invoice_id, current_user=current_user)


@router.post("/{invoice_id}/send")
def send_invoice(
    invoice_id: str,
    body: _SendInvoiceBody,
    current_user: dict = Depends(rbac("invoice", "write")),
):
    """Send an issued sales invoice PDF to the customer by email."""
    return invoice_mail.send_invoice(invoice_id=invoice_id, body=body, current_user=current_user)


@router.post("/{invoice_id}/resend")
def resend_invoice(
    invoice_id: str,
    body: _SendInvoiceBody,
    current_user: dict = Depends(rbac("invoice", "write")),
):
    """Re-send an invoice PDF — identical to /send but semantically a resend."""
    return invoice_mail.resend_invoice(invoice_id=invoice_id, body=body, current_user=current_user)


@router.get("/{invoice_id}/deliveries")
def list_invoice_deliveries(
    invoice_id: str,
    current_user: dict = Depends(rbac("invoice", "read")),
):
    """List all delivery attempts for an invoice, newest first."""
    return api_response(True, invoice_mail.list_invoice_deliveries(invoice_id=invoice_id, current_user=current_user))


@router.post("/{invoice_id}/remind")
def remind_invoice(
    invoice_id: str,
    current_user: dict = Depends(rbac("invoice", "write")),
):
    """Manually send an overdue-payment reminder (with the invoice PDF) to the customer."""
    return api_response(True, invoice_mail.remind_invoice(invoice_id=invoice_id, current_user=current_user))


@router.get("/{invoice_id}/reminders")
def list_invoice_reminders(
    invoice_id: str,
    current_user: dict = Depends(rbac("invoice", "read")),
):
    """List all reminder sends for an invoice, newest first (kind='reminder')."""
    return api_response(True, invoice_mail.list_invoice_reminders(invoice_id=invoice_id, current_user=current_user))

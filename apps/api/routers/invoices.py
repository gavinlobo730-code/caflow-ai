"""
The practice's EARLIER fee invoices (`fee_invoices`), read-only history.

The owner decided on 20 November 2026 that the practice's own fee billing lives in My practice on the sales engine (billing
schedules and the practice's own sales invoices), and that the earlier fee bills stay as read-only history with no data move
(POST-B-193). The screens moved on 21 November ("Earlier fee bills"), the demo seeder on 3 December, and on that day the routes
that raised, numbered, moved, deleted or read one earlier fee bill were DELETED: nothing called them. What is left reads.

All endpoints require RBAC billing:read. These are the PRACTICE'S OWN fee invoices, the practice's economics, so they are a
Partner's (or a grant on the Team screen).

Endpoints:
  GET    /api/invoices                           - list the earlier fee invoices (with filters)
  GET    /api/invoices/{invoice_id}/pdf          - the earlier fee invoice as a PDF
"""
import logging
from fastapi import APIRouter, Depends, HTTPException, Query
from typing import Optional
from models.common import api_response
from core.permissions import rbac
from core.authz import assert_client_access, can_access_client, filter_by_client
from core.query_day import query_day
from repositories.invoice_repository import invoice_repo

router = APIRouter(prefix="/api/invoices", tags=["invoices"])
_logger = logging.getLogger("caflow.invoices.router")


def _assert_invoice_scope(current_user: dict, invoice_id: str) -> dict:
    """Resolve a fee_invoices row and 404 unless the caller may access its
    client. The read names the caller's firm (POST-A-019), and the firm is asked of the row again below.

    404 (not the router's previous 403) and can_access_client (not
    assert_client_access, which raises its own generic message) so a hidden
    invoice and a missing one are byte-identical — existence isn't
    disclosed, matching every other audited router. Previously a missing
    invoice_id got 404 "Invoice not found" while a wrong-firm one got 403
    "Access denied": two different status codes on the same not-yours
    outcome is itself a disclosure oracle, independent of the M2 gap this
    fixes."""
    invoice = invoice_repo.find_by_id(invoice_id, firm_id=current_user["firm_id"])
    if (not invoice or invoice.get("firm_id") != current_user.get("firm_id")
            or not can_access_client(current_user, invoice.get("client_id"))):
        raise HTTPException(status_code=404, detail="Invoice not found")
    return invoice


# ─────────────────────────────────────────────────────────────────────────────
# GET /api/invoices — List invoices with optional filters
# ─────────────────────────────────────────────────────────────────────────────

@router.get("")
def list_invoices(
    engagement_id: Optional[str] = Query(None),
    client_id: Optional[str] = Query(None),
    status: Optional[str] = Query(None),
    date_from: Optional[str] = Query(None),
    date_to: Optional[str] = Query(None),
    current_user: dict = Depends(rbac("billing", "read")),
):
    """
    List invoices with optional filters.

    Query parameters:
      - engagement_id: Filter by engagement
      - client_id: Filter by client
      - status: Filter by status (Draft, Issued, Paid, Overdue)
      - date_from: Filter from date (ISO format)
      - date_to: Filter to date (ISO format)
    """
    firm_id = current_user.get("firm_id")

    # M2 audit finding: client_id is caller-supplied and was never checked
    # against the caller's assignment — any member of the firm could list
    # any other client's invoices by id, and without one at all the query
    # returned every invoice in the firm unfiltered.
    if client_id:
        assert_client_access(current_user, client_id)

    date_from = query_day(date_from, "date_from")
    date_to = query_day(date_to, "date_to")
    invoices = invoice_repo.find_all(
        firm_id=firm_id,
        engagement_id=engagement_id,
        client_id=client_id,
        status=status,
        date_from=date_from,
        date_to=date_to,
    )
    if not client_id:
        invoices = filter_by_client(current_user, invoices)

    return api_response(True, {
        "invoices": invoices,
        "total": len(invoices),
    })


# ─────────────────────────────────────────────────────────────────────────────
# GET /api/invoices/{invoice_id} — Get single invoice
# ─────────────────────────────────────────────────────────────────────────────

# ─────────────────────────────────────────────────────────────────────────────
# POST /api/invoices/from-engagement/{engagement_id} — Generate from fixed fee
# ─────────────────────────────────────────────────────────────────────────────

# ─────────────────────────────────────────────────────────────────────────────
# GET /api/invoices/{invoice_id}/pdf — Download GST tax invoice PDF
# ─────────────────────────────────────────────────────────────────────────────

@router.get("/{invoice_id}/pdf")
def download_invoice_pdf(
    invoice_id: str,
    current_user: dict = Depends(rbac("billing", "read")),
):
    """
    Render and download the GST-compliant tax invoice PDF.
    Includes firm details, client details, SAC code and CGST/SGST/IGST breakdown.
    """
    from fastapi.responses import Response
    from services.invoice_pdf_service import get_invoice_pdf

    _assert_invoice_scope(current_user, invoice_id)

    pdf_bytes, filename = get_invoice_pdf(invoice_id, firm_id=current_user["firm_id"])
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


# ─────────────────────────────────────────────────────────────────────────────
# PATCH /api/invoices/{invoice_id}/status — Transition status
# ─────────────────────────────────────────────────────────────────────────────

# ─────────────────────────────────────────────────────────────────────────────
# DELETE /api/invoices/{invoice_id} — Delete invoice (Draft only)
# ─────────────────────────────────────────────────────────────────────────────

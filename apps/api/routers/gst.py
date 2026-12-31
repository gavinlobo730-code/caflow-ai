"""GST engine routes: returns built from the books.

Each route reads the request, asks who may (`rbac`), calls `services/gst_from_books/` and wraps the answer (POST-A-039).

# CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT
"""

from __future__ import annotations


from typing import Annotated, Optional
from fastapi import APIRouter, Depends, Query
from models.answers import answers
from models.gstr1_answers import Gstr1FromBooks
from models.gstr3b_answers import Gstr3bFromBooks
from models.common import api_response
from models.gst_period import PeriodMMYYYY
from core.permissions import rbac
from models.gst_from_books import FromBooksRequest, GSTR1FromBooksRequest
from models.gst_requests import TransactionClassifyRequest
from services.gst_from_books import books_checks, books_returns
router = APIRouter(prefix="/api/gst", tags=["gst"])


@router.post("/classify")
def classify_invoices(req: TransactionClassifyRequest, current_user: dict = Depends(rbac("gst", "compute"))):
    """Classify transactions into GSTN invoice categories."""
    return api_response(True, books_checks.classify_invoices(req=req, current_user=current_user))


@router.post("/gstr3b/from-books", responses=answers(Gstr3bFromBooks))
def gstr3b_from_books_endpoint(req: FromBooksRequest, current_user: dict = Depends(rbac("gst", "compute"))):
    """Compute GSTR-3B ENTIRELY from posted accounting data and reconcile it to the General Ledger — the single source of truth (audit H8)."""
    return api_response(True, books_returns.gstr3b_from_books_endpoint(req=req, current_user=current_user))


@router.get("/gstr3b/detail")
def gstr3b_detail_endpoint(
    client_id: str = Query(...),
    *,
    period: Annotated[PeriodMMYYYY, Query(description='MMYYYY e.g. 042026')],
    line: str = Query(..., description="One of 3.1a, 3.1d, 4A, 4B1, 4B2"),
    gstin: Optional[str] = Query(
        None, description="Which registration — omit for the primary (GST-20)"),
    current_user: dict = Depends(rbac("gst", "read")),
):
    """The documents behind one GSTR-3B figure — the detail half of the return."""
    return api_response(True, books_returns.gstr3b_detail_endpoint(client_id=client_id, period=period, line=line, gstin=gstin,
                                                                   current_user=current_user))


@router.get("/gstr1/irn-check")
def gstr1_irn_check(
    *,
    client_id: str = Query(...),
    period: Annotated[PeriodMMYYYY, Query()],
    gstin: Optional[str] = Query(None),
    current_user: dict = Depends(rbac("gst", "read")),
):
    """The period's live IRN records against the GSTR-1 the books build for it (POST-A-066): every IRN recorded as live for an invoice this return does not
    declare, with the reason (cancelled in the books, a draft, a carried-over document, another period, not declared as a B2B supply or an export, or
    no invoice at all), and every record whose invoice number or date is not its invoice's."""
    return api_response(True, books_checks.gstr1_irn_check(client_id=client_id, period=period, gstin=gstin, current_user=current_user))


@router.post("/gstr1/from-books", responses=answers(Gstr1FromBooks))
def gstr1_from_books_endpoint(req: GSTR1FromBooksRequest, current_user: dict = Depends(rbac("gst", "compute"))):
    """Build GSTR-1 ENTIRELY from posted sales invoices + issued credit notes and reconcile the net output tax to the General Ledger (audit H8)."""
    return api_response(True, books_returns.gstr1_from_books_endpoint(req=req, current_user=current_user))


@router.post("/gstr1/with-amendments", responses=answers(Gstr1FromBooks))
def gstr1_with_amendments_endpoint(req: FromBooksRequest, current_user: dict = Depends(rbac("gst", "compute"))):
    """GSTR-1 from books, with the amendment tables this period has to carry."""
    return api_response(True, books_returns.gstr1_with_amendments_endpoint(req=req, current_user=current_user))

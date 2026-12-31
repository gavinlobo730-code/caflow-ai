"""GST workspace routes: the returns of a client's registration, from the draft to the record that it was filed on the portal.

Each route reads the request, asks who may (`rbac`), calls `services/gst_workspace/` and wraps the answer. Nothing is worked out here and no table is
read here (POST-A-039); `services/gst_workspace/__init__.py` says which module holds what.

# CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT
"""

from __future__ import annotations


from typing import Annotated, Optional
from fastapi import APIRouter, Depends, Query
from models.answers import answers
from models.gstr1_answers import Gstr1Kept
from models.gstr3b_answers import Gstr3bKept
from models.common import api_response
from services.audit_service import audited
from models.gst_period import PeriodMMYYYY
from core.permissions import rbac
from models.fy import FYLabel
from models.gst_from_books import FromBooksRequest, GSTR1FromBooksRequest
from models.gst_rule_42 import Rule42PeriodIn, Rule42YearIn
from models.gst_workspace_requests import (
    GSTR2BBulkRequest, GSTR2BUploadRequest, GSTR9FromWorkingIn, GSTR9In, GSTR9WorkingIn, ITCReclaimIn, ITCReversalIn, SaveGSTR1Request,
    SaveGSTR3BRequest, UpdateStatusRequest,
)
from services.gst_workspace import annual_desk, credit_reversals, gstr1_desk, gstr3b_desk, portal_credit, return_desk, return_state, small_returns
router = APIRouter(prefix="/api/gst-workspace", tags=["gst_workspace"])


# ── Endpoints ─────────────────────────────────────────────────────────────────

@router.get("/")
def gst_dashboard(
    client_id: str = Query(...),
    current_user: dict = Depends(rbac("gst", "read")),
):
    """GST filing dashboard with upcoming due dates."""
    return api_response(True, return_desk.gst_dashboard(client_id=client_id, current_user=current_user))


@router.get("/returns")
def list_returns(
    client_id: str = Query(...),
    return_type: Optional[str] = Query(
        None, description="Filter the gstr1_returns store by return_type "
        "('gstr1' or 'gstr9'). The store holds BOTH since migration 053, so "
        "without this filter GSTR-9 annual rows appear in the 'gstr1' list. "
        "gstr3b_returns is single-type and unaffected."),
    limit: int = Query(50, ge=1, le=500),
    offset: int = Query(0, ge=0),
    current_user: dict = Depends(rbac("gst", "read")),
):
    """List all GST returns (GSTR-1 + GSTR-3B) for a client."""
    return api_response(True, return_desk.list_returns(client_id=client_id, return_type=return_type, limit=limit, offset=offset,
                                                       current_user=current_user))


@router.post("/gstr1")
def save_gstr1(
    body: SaveGSTR1Request,
    current_user: dict = Depends(rbac("gst", "compute")),
):
    """Save GSTR-1 return as draft."""
    return api_response(True, gstr1_desk.save_gstr1(body=body, current_user=current_user))


@router.patch("/gstr1/{return_id}/status")
def update_gstr1_status(
    return_id: str,
    body: UpdateStatusRequest,
    current_user: dict = Depends(rbac("gst", "compute")),
):
    """Update GSTR-1 status: draft → validated → ca_approved. # CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT to GSTN."""
    return api_response(True, gstr1_desk.update_gstr1_status(return_id=return_id, body=body, current_user=current_user))


@router.post("/gstr3b")
def save_gstr3b(
    body: SaveGSTR3BRequest,
    current_user: dict = Depends(rbac("gst", "compute")),
):
    """Save GSTR-3B return as draft."""
    return api_response(True, gstr3b_desk.save_gstr3b(body=body, current_user=current_user))


@router.post("/gstr3b/build", responses=answers(Gstr3bKept))
def build_and_keep_gstr3b(req: FromBooksRequest, current_user: dict = Depends(rbac("gst", "compute"))):
    """Build GSTR-3B from the books and keep it as the period's draft, in one request (POST-A-619)."""
    return api_response(True, gstr3b_desk.build_and_keep_gstr3b(req=req, current_user=current_user))


@router.post("/gstr1/build", responses=answers(Gstr1Kept))
def build_and_keep_gstr1(req: GSTR1FromBooksRequest, current_user: dict = Depends(rbac("gst", "compute"))):
    """Build GSTR-1 from the books and keep it as the period's draft, in one request (POST-A-619)."""
    return api_response(True, gstr1_desk.build_and_keep_gstr1(req=req, current_user=current_user))


@router.get("/gstr3b/{return_id}")
def get_gstr3b(return_id: str, current_user: dict = Depends(rbac("gst", "read"))):
    """Get GSTR-3B return by ID."""
    return api_response(True, gstr3b_desk.get_gstr3b(return_id=return_id, current_user=current_user))


@router.patch("/gstr3b/{return_id}/status")
def update_gstr3b_status(
    return_id: str,
    body: UpdateStatusRequest,
    current_user: dict = Depends(rbac("gst", "compute")),
):
    """Update GSTR-3B status: draft → validated → ca_approved. # CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT to GSTN."""
    return api_response(True, gstr3b_desk.update_gstr3b_status(return_id=return_id, body=body, current_user=current_user))


@router.get("/filing-history")
def filing_history(
    client_id: str = Query(...),
    limit: int = Query(50, ge=1, le=500),
    offset: int = Query(0, ge=0),
    current_user: dict = Depends(rbac("gst", "read")),
):
    """List filed returns (status=submitted) with ARN and filing date."""
    return api_response(True, return_desk.filing_history(client_id=client_id, limit=limit, offset=offset, current_user=current_user))


@router.post("/gstr2b/upload")
@audited("gstr2b_upload", "create")
def upload_gstr2b(
    body: GSTR2BUploadRequest,
    current_user: dict = Depends(rbac("gst", "compute")),
):
    """Reconcile a GSTR-2B download against the client's own purchase bills."""
    return api_response(True, portal_credit.upload_gstr2b(body=body, current_user=current_user))


@router.post("/gstr2b/inspect")
def inspect_gstr2b(
    body: GSTR2BUploadRequest,
    current_user: dict = Depends(rbac("gst", "compute")),
):
    """What this GSTR-2B file is, before anything is reconciled (gst-09)."""
    return api_response(True, portal_credit.inspect_gstr2b(body=body, current_user=current_user))


@router.post("/gstr2b/bulk")
@audited("gstr2b_bulk_upload", "create")
def bulk_gstr2b(
    body: GSTR2BBulkRequest,
    current_user: dict = Depends(rbac("gst", "compute")),
):
    """Reconcile several clients' GSTR-2B files in one action, each routed by the GSTIN inside it (gst-10)."""
    return api_response(True, portal_credit.bulk_gstr2b(body=body, current_user=current_user))


@router.get("/gstr2b/bulk/drops")
def read_gstr2b_bulk_drops(current_user: dict = Depends(rbac("gst", "read"))):
    """What the caller's latest bulk GSTR-2B drops did to each file (POST-A-057)."""
    return api_response(True, portal_credit.read_gstr2b_bulk_drops(current_user=current_user))


@router.get("/gstr2b/reconciliation")
def read_gstr2b_reconciliation(
    client_id: str = Query(...),
    *,
    period: Annotated[PeriodMMYYYY, Query(description='MMYYYY e.g. 042025')],
    gstin: Annotated[Optional[str], Query(description="Which registration's reconciliation; omit for the main one (POST-B-091)")] = None,
    current_user: dict = Depends(rbac("gst", "read")),
):
    """What the last reconciliation for this period found, for one registration: each keeps its own (migration 794)."""
    return api_response(True, portal_credit.read_gstr2b_reconciliation(client_id=client_id, period=period, gstin=gstin, current_user=current_user))


@router.get("/gstr2b/ims-worksheet")
def read_ims_worksheet(
    client_id: str = Query(...),
    *,
    period: Annotated[PeriodMMYYYY, Query(description='MMYYYY e.g. 042025')],
    gstin: Annotated[Optional[str], Query(description="Which registration; omit for the main one (POST-B-091)")] = None,
    current_user: dict = Depends(rbac("gst", "read")),
):
    """For each supplier document in this month's reconciled GSTR-2B, a suggestion for the Invoice Management System on the portal (accept, or keep pending)
    with the reason, read from the reconciliation (POST-B-092)."""
    return api_response(True, portal_credit.read_ims_worksheet(client_id=client_id, period=period, gstin=gstin, current_user=current_user))


@router.get("/gstr2b/ims-worksheet.csv")
def download_ims_worksheet(
    client_id: str = Query(...),
    *,
    period: Annotated[PeriodMMYYYY, Query(description='MMYYYY e.g. 042025')],
    gstin: Annotated[Optional[str], Query(description="Which registration; omit for the main one (POST-B-091)")] = None,
    current_user: dict = Depends(rbac("gst", "read")),
):
    """The IMS worksheet as a CSV, headed by what it is (POST-B-092)."""
    return portal_credit.download_ims_worksheet(client_id=client_id, period=period, gstin=gstin, current_user=current_user)


@router.get("/iff/compute")
def compute_iff(
    client_id: str = Query(...),
    *,
    period: Annotated[PeriodMMYYYY, Query(description='MMYYYY of the CALENDAR MONTH to furnish for')],
    gstin: Optional[str] = Query(None),
    current_user: dict = Depends(rbac("gst", "compute")),
):
    """One month's Invoice Furnishing Facility — CGST Rule 59(2)."""
    return api_response(True, small_returns.compute_iff(client_id=client_id, period=period, gstin=gstin, current_user=current_user))


@router.get("/cmp08/compute")
def compute_cmp08(
    client_id: str = Query(...),
    *,
    period: Annotated[PeriodMMYYYY, Query(description='MMYYYY of any month in the quarter')],
    gstin: Optional[str] = Query(None),
    interest_paise: int = Query(0, ge=0),
    current_user: dict = Depends(rbac("gst", "compute")),
):
    """FORM GST CMP-08 for one quarter — a COMPOSITION registration's flat-rate statement under CGST s.10 (GST-25), never GSTR-1/GSTR-3B."""
    return api_response(True, small_returns.compute_cmp08(client_id=client_id, period=period, gstin=gstin, interest_paise=interest_paise,
                                                          current_user=current_user))


@router.get("/gstr8/compute")
def compute_gstr8(
    client_id: str = Query(...),
    *,
    period: Annotated[PeriodMMYYYY, Query(description='MMYYYY')],
    gstin: Optional[str] = Query(None),
    current_user: dict = Depends(rbac("gst", "compute")),
):
    """FORM GSTR-8 for one month — a s.52 e-commerce operator's TCS statement (GST-25), built from the seller-supply rows recorded under
    `/api/ecommerce-operator/supplies`, never from this client's own books."""
    return api_response(True, small_returns.compute_gstr8(client_id=client_id, period=period, gstin=gstin, current_user=current_user))


@router.get("/gstr4-annual/compute")
def compute_gstr4_annual(
    client_id: str = Query(...),
    # `Annotated[...]`, NOT `FYLabel = Query(...)` — see compute_gstr9's own
    # comment; FastAPI discards the validator silently in the other form.
    *,
    financial_year: Annotated[FYLabel, Query(...)],
    gstin: Optional[str] = Query(None),
    current_user: dict = Depends(rbac("gst", "compute")),
):
    """FORM GSTR-4 Annual for one financial year — a COMPOSITION registration's annual return under CGST s.39(2)/Rule 62(1)(ii) (GST-25), built from Tables
    4A-4D recorded under `/api/gstr4-annual/*` plus Table 5, which is four already-computed CMP-08 statements summed."""
    return api_response(True, small_returns.compute_gstr4_annual(client_id=client_id, financial_year=financial_year, gstin=gstin,
                                                                 current_user=current_user))


@router.get("/gstr9/compute")
def compute_gstr9(
    client_id: str = Query(...),
    # `Annotated[...]`, NOT `FYLabel = Query(...)`: FastAPI builds the field
    # from `Query()` in the default position and DISCARDS the Annotated
    # metadata carrying the validator, silently (CLAUDE.md). `2026-28` would
    # then reach `gstr9_fy_periods` and mean 2026-27.
    *,
    financial_year: Annotated[FYLabel, Query(...)],
    gstin: Optional[str] = Query(None),
    current_user: dict = Depends(rbac("gst", "compute")),
):
    """The annual return's working, consolidated from the year's own returns."""
    return annual_desk.compute_gstr9(client_id=client_id, financial_year=financial_year, gstin=gstin, current_user=current_user)


@router.post("/gstr9/working")
def compute_gstr9_with_figures(
    data: GSTR9WorkingIn,
    current_user: dict = Depends(rbac("gst", "compute")),
):
    """The annual return's working with the CA's own figures for the rows the monthly returns do not carry (POST-A-630)."""
    return annual_desk.compute_gstr9_with_figures(data=data, current_user=current_user)


@router.get("/gstr9c/compute")
def compute_gstr9c(
    client_id: str = Query(...),
    *,
    financial_year: Annotated[FYLabel, Query(...)],
    gstin: Optional[str] = Query(None),
    current_user: dict = Depends(rbac("gst", "compute")),
):
    """FORM GSTR-9C for one financial year — the audited-books reconciliation a registered person above the notified turnover files alongside GSTR-9 (CGST
    s.44, Rule 80(3), GST-25)."""
    return api_response(True, annual_desk.compute_gstr9c(client_id=client_id, financial_year=financial_year, gstin=gstin, current_user=current_user))


@router.post("/gstr9")
def save_gstr9(
    data: GSTR9In,
    current_user: dict = Depends(rbac("gst", "compute")),
):
    """Save GSTR-9 annual return draft."""
    return api_response(True, annual_desk.save_gstr9(data=data, current_user=current_user))


@router.post("/gstr9/save-working")
def save_gstr9_working(
    data: GSTR9FromWorkingIn,
    current_user: dict = Depends(rbac("gst", "compute")),
):
    """Save the year's annual return working as its draft, built HERE from the year's own returns (CGST Act s.44 with Rule 80(1))."""
    return annual_desk.save_gstr9_working(data=data, current_user=current_user)


@router.get("/gstr9")
def get_gstr9(
    client_id: str = Query(...),
    *,
    financial_year: Annotated[FYLabel, Query(description="FY string e.g. '2025-26'")],
    gstin: Annotated[Optional[str], Query(description="Which registration's annual return; omit for the main one (POST-A-756)")] = None,
    current_user: dict = Depends(rbac("gst", "read")),
):
    """Retrieve saved GSTR-9 draft for a client, a registration and a financial year."""
    return api_response(True, annual_desk.get_gstr9(client_id=client_id, financial_year=financial_year, gstin=gstin, current_user=current_user))


@router.get("/gstr1/amendments")
def gstr1_outstanding_amendments(
    client_id: str = Query(..., description="Client whose filed periods to check"),
    *,
    period: Annotated[PeriodMMYYYY, Query(description='MMYYYY of the return being prepared')],
    gstin: Annotated[Optional[str], Query(description="Which registration's return; omit for the main one (POST-B-091)")] = None,
    current_user: dict = Depends(rbac("gst", "read")),
):
    """What this period's GSTR-1 must carry from earlier periods already filed, for one registration (each files its own)."""
    return api_response(True, gstr1_desk.gstr1_outstanding_amendments(client_id=client_id, period=period, gstin=gstin, current_user=current_user))


@router.get("/gstr1/exceptions")
def gstr1_exception_report(
    client_id: str = Query(..., description="Client whose filed period to check"),
    *,
    period: Annotated[PeriodMMYYYY, Query(description='MMYYYY, e.g. 062025')],
    gstin: Optional[str] = Query(
        None, description="Which registration — omit for the primary (GST-04)"),
    current_user: dict = Depends(rbac("gst", "read")),
):
    """What the books say now, against what the GSTR-1 actually said."""
    return api_response(True, gstr1_desk.gstr1_exception_report(client_id=client_id, period=period, gstin=gstin, current_user=current_user))


@router.get("/itc/paid-without-credit")
def itc_paid_without_credit(
    client_id: str = Query(...), *, financial_year: Annotated[FYLabel, Query(description="The year the money was paid in, e.g. 2026-27")],
    current_user: dict = Depends(rbac("gst", "read")),
):
    """Suppliers paid in the year whose GST the client's GSTR-2B does not give back as credit (POST-B-231)."""
    return api_response(True, credit_reversals.itc_paid_without_credit(client_id=client_id, financial_year=financial_year, current_user=current_user))


@router.get("/itc/time-bar")
def itc_time_bar(
    client_id: str = Query(...),
    current_user: dict = Depends(rbac("gst", "read")),
):
    """Credit not yet claimed, each row with the date it lapses — CGST §16(4) (gst-15)."""
    return api_response(True, credit_reversals.itc_time_bar(client_id=client_id, current_user=current_user))


@router.get("/itc/register")
def itc_register_for_period(
    client_id: str = Query(...),
    *,
    period: Annotated[PeriodMMYYYY, Query(description='MMYYYY')],
    current_user: dict = Depends(rbac("gst", "read")),
):
    """What this period's GSTR-3B declares in Table 4(B)(2) and Table 4(D)(1)."""
    return api_response(True, credit_reversals.itc_register_for_period(client_id=client_id, period=period, current_user=current_user))


@router.post("/itc/register/reversal")
@audited("itc_reversal", "create")
def itc_register_reversal(
    body: ITCReversalIn,
    current_user: dict = Depends(rbac("gst", "compute")),
):
    """Classify an already-posted journal as a Table 4(B)(2) reversal."""
    return api_response(True, credit_reversals.itc_register_reversal(body=body, current_user=current_user))


@router.post("/itc/register/reclaim")
@audited("itc_reversal", "reclaim")
def itc_register_reclaim(
    body: ITCReclaimIn,
    current_user: dict = Depends(rbac("gst", "compute")),
):
    """Classify an already-posted journal as a Table 4(D)(1) reclaim."""
    return api_response(True, credit_reversals.itc_register_reclaim(body=body, current_user=current_user))


@router.get("/gstr1/advances")
def gstr1_advances(
    client_id: str = Query(..., description="Client whose receipts to check"),
    *,
    period: Annotated[PeriodMMYYYY, Query(description='MMYYYY of the return being prepared')],
    current_user: dict = Depends(rbac("gst", "read")),
):
    """Advances received against no invoice — GSTR-1 Table 11."""
    return api_response(True, gstr1_desk.gstr1_advances(client_id=client_id, period=period, current_user=current_user))


@router.get("/itc/rule-43")
def rule43_capital_goods(
    client_id: str = Query(..., description="Client whose capital-goods register to apportion"),
    *,
    period: Annotated[PeriodMMYYYY, Query(description='MMYYYY of the tax period')],
    exempt_turnover_paise: Optional[int] = Query(
        None, description="E, where the proviso to Rule 43(1)(g) applies — the "
                          "LAST period for which turnover is available. Send "
                          "both or neither."),
    total_turnover_paise: Optional[int] = Query(
        None, description="F, the same period as exempt_turnover_paise."),
    current_user: dict = Depends(rbac("gst", "read")),
):
    """One-sixtieth of the credit on common capital goods, apportioned by exempt turnover."""
    return api_response(True, credit_reversals.rule43_capital_goods(client_id=client_id, period=period, exempt_turnover_paise=exempt_turnover_paise,
                                                                    total_turnover_paise=total_turnover_paise, current_user=current_user))


@router.post("/itc/rule-42")
def rule42_inputs(body: "Rule42PeriodIn", current_user: dict = Depends(rbac("gst", "read"))):
    """The common credit on inputs and input services attributable to exempt supplies and to non-business use, for one period, head by head (CGST Rule 42(1),
    POST-B-093)."""
    return api_response(True, credit_reversals.rule42_inputs(body=body, current_user=current_user))


@router.post("/itc/rule-42/year")
def rule42_true_up(body: "Rule42YearIn", current_user: dict = Depends(rbac("gst", "read"))):
    """The annual true-up of Rule 42 (Rule 42(2), POST-B-093): the year's final D1 + D2 against what was reversed month by month."""
    return api_response(True, credit_reversals.rule42_true_up(body=body, current_user=current_user))


@router.get("/itc/rule37")
def rule37_itc_reversal(
    client_id: str = Query(..., description="Client whose purchase ledger to check"),
    as_of: Optional[str] = Query(None, description="YYYY-MM-DD; defaults to today (IST)"),
    current_user: dict = Depends(rbac("gst", "read")),
):
    """Purchase bills 180 days unpaid, and the input tax credit that reverses."""
    return api_response(True, credit_reversals.rule37_itc_reversal(client_id=client_id, as_of=as_of, current_user=current_user))


@router.get("/itc/rule37a")
def rule37a_supplier_not_filed(
    client_id: str = Query(..., description="Client whose credit to check"),
    *,
    financial_year: Annotated[FYLabel, Query(
        description="The FY the credit was AVAILED in, e.g. 2025-26")],
    current_user: dict = Depends(rbac("gst", "read")),
):
    """The credit that rests on a supplier having filed their GSTR-3B."""
    return api_response(True, credit_reversals.rule37a_supplier_not_filed(client_id=client_id, financial_year=financial_year,
                                                                          current_user=current_user))


@router.delete("/gstr3b/{return_id}")
def delete_gstr3b(return_id: str,
                  current_user: dict = Depends(rbac("gst", "compute"))):
    """Delete an unfiled GSTR-3B."""
    return return_state.delete_gstr3b(return_id=return_id, current_user=current_user)


@router.delete("/gstr1/{return_id}")
def delete_gstr1(return_id: str,
                 current_user: dict = Depends(rbac("gst", "compute"))):
    """Delete an unfiled GSTR-1."""
    return return_state.delete_gstr1(return_id=return_id, current_user=current_user)


@router.post("/gstr3b/{return_id}/recompute")
def recompute_gstr3b(return_id: str,
                     dry_run: bool = Query(True, description="Compare only; do not write"),
                     current_user: dict = Depends(rbac("gst", "compute"))):
    """Re-derive a saved GSTR-3B from the books as they stand now."""
    return api_response(True, gstr3b_desk.recompute_gstr3b(return_id=return_id, dry_run=dry_run, current_user=current_user))

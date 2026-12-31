"""Purchase bills — vendor bills with GST computation and TDS auto-deduction.
IT Act Section 194C: TDS on contractor payments.
IT Act Section 194I: TDS on rent.
IT Act Section 194J: TDS on professional/technical fees.
# CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT
"""
import os
import uuid
import logging
from datetime import datetime, timezone
from decimal import Decimal
from typing import Annotated, Any, Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Header
from pydantic import BaseModel, ConfigDict, Field, ValidationError as PydanticValidationError, field_validator
from models.answers import answers
from models.money_answers import PurchaseBillDetail, PurchaseBillRow
from models.iso_date import a_real_date_text
from dataclasses import asdict, replace
from domain.purchases import near_duplicate, supplier_date
from domain.gst.uqc import recorded as unit_recorded
from domain.sales import inclusive_price
from domain.inventory import stock_effect as stock_effects
from domain.gst import cess_in_force, compensation_cess, draft_bill_from_2b, gstr2b_intake, printed_figures
from domain.gst.gstr2b import parse_gstr2b
from domain.extraction_lines import LABELS, UNIT, read_line
from models.clearable import patch_dict
from models.common import api_response
from models.cost_centre import NamesACostCentre
from models.gst_period import PeriodMMYYYY
from models.invoices import PurchaseBillIn, PurchaseBillUpdateIn, BillFromDocumentIn
from core.authz import assert_client_access
from core.db_provider import privileged_for
from core.observability import capture_soft_failure
from core.exceptions import document_failure_detail, document_failure_status, validation_sentence, unexpected_failure, log_door_failure
from core.permissions import rbac
from core.storage_door import StoragePathRefused, storage_folder
from services.audit_service import log_document_edit, log_event
from services.document_header_writer import update_header
from domain.accounting import draft_integrity
from services import draft_integrity_service, note_kinds
from services import idempotency
from services import gst_tds_service, isd_service
from services import landed_cost_service
from services import draft_document_lines
from services import document_registration
from services.credit_terms import resolve_credit_terms, apply_credit_days_due_date, apply_due_date_credit_days
from services.period_validation_service import period_validation_service
from services import period_lock_service
from services import vendor_tds
from domain.tds import exchange_rate as tds_exchange_rate_rule
from services.purchase_order_billing import order_a_bill_is_for
from services.line_item_ownership import ItemOwner, check as check_items_are_the_clients
from services.timeline_service import timeline_service
from services.statement_currency import with_its_own_decimals
from core.ist_clock import ist_fy_label, ist_today
from core.query_day import query_day
from services import personal_data_access

# _TDS_DEFAULT_BPS WAS HERE AND IS DELETED. It mapped six sections to flat
# rates and had no readers — grep proved it dead — but it was the last place in
# apps/api asserting a rate for §194IA, and it was demonstrably a Finance Act
# behind: it gave §194H 500 bps where domain/tds/section_rates.py records the
# Finance (No. 2) Act 2024 cut to 200. Left in place it is a plausible-looking
# source for exactly the numbers Phase 4 refuses to guess at.
#
# There is one rate table and it is domain/tds/section_rates.py, which carries
# per-payee-type rates, thresholds, aggregate limbs and a verified flag per FY.
# A flat map cannot express any of those.

_USE_MOCK = not os.environ.get("SUPABASE_URL")
_logger = logging.getLogger("caflow.purchase_bills")


# ── Client-assignment scope (M2) ───────────────────────────────────────────────
# `core.authz` makes only the **Partner** firm-wide (`_FIRMWIDE_ROLES`); a
# Manager, Executive or Reviewer sees only the clients in
# `user_client_assignments`. This router enforced none of it — it did not import
# core.authz at all — so `GET /?client_id=…` listed any client's payables to any
# member of the firm, `POST /` created a bill in any client's books, and the
# `/{bill_id}` endpoints accepted an id from any client, `/receive` included,
# which posts the bill's journal and its input GST credit.
#
# Same two entry points as sales_invoices: a client named directly by a
# parameter, or named indirectly by a bill id that must be resolved first.

def _bill_owner(current_user: dict, bill_id: str) -> tuple[bool, Optional[str]]:
    """`(row_exists, client_id)` for this bill, firm-scoped.

    A pair rather than just the id because "no such bill" and "a bill whose
    client_id came back empty" are different answers and must not collapse into
    one. `purchase_bills.client_id` is NOT NULL (migration 050), so the second
    case means a projection that did not select the column, not a real orphan —
    and `assert_client_access(user, None)` reads that as a firm-level resource.

    Deliberately does NOT filter `deleted_at` — who owns a soft-deleted bill is
    still the right answer to "may this caller act on it"; whether the row is
    actionable stays each handler's own decision.
    """
    if _USE_MOCK:
        bill = next((b for b in MOCK_PURCHASE_BILLS if b.get("id") == bill_id), None)
        return (bill is not None, bill.get("client_id") if bill else None)
    from core.supabase_client import get_supabase
    rows = (get_supabase().table("purchase_bills").select("client_id")
            .eq("id", bill_id).eq("firm_id", current_user.get("firm_id"))
            .limit(1).execute().data) or []
    return (bool(rows), rows[0].get("client_id") if rows else None)


def _assert_bill_scope(current_user: dict, bill_id: str) -> Optional[str]:
    """404 unless the caller may act on this bill's client.

    404 rather than 403, and the same 404 as "no such bill" — otherwise the
    status code becomes an oracle for which bill ids are real.
    """
    found, client_id = _bill_owner(current_user, bill_id)
    if not found:
        # Mock mode: several handlers answer from a stub without touching
        # MOCK_PURCHASE_BILLS, so a missing row means "nothing to scope", not
        # "denied" — each handler still raises its own 404. Real enforcement
        # runs when SUPABASE_URL is set, the only mode with assignments.
        if _USE_MOCK:
            return None
        raise HTTPException(status_code=404, detail=f"Purchase bill {bill_id} not found")
    assert_client_access(current_user, client_id, detail=f"Purchase bill {bill_id} not found")
    return client_id


def _assert_body_client_is_the_bills(bill_client: Optional[str], body_client: Optional[str], bill_id: str) -> None:
    """404, in the missing-bill words, when the client the BODY names is not the client the bill belongs to (POST-A-338).

    `_assert_bill_scope` proves the caller may act on the bill's client and `assert_client_access` proves they may act on the body's,
    and a caller who reaches both could record a charge under one client against the other's bill. `bill_client` is None in mock
    mode, where there is no bill to compare."""
    if bill_client is not None and body_client is not None and str(bill_client).lower() != str(body_client).lower():
        raise HTTPException(status_code=404, detail=f"Purchase bill {bill_id} not found")


def _assert_batch_scope(current_user: dict, client_ids) -> None:
    """Every DISTINCT client in a bulk payload, checked before ANY row is written.

    Per-row checking would let the rows before the first refusal land, leaving a
    mixed batch half-applied — and a bulk endpoint is exactly where one foreign
    client_id would be slipped in among fifty legitimate ones.
    """
    for client_id in sorted({c for c in client_ids if c}):
        assert_client_access(current_user, client_id)




router = APIRouter(prefix="/api/purchase-bills", tags=["purchase_bills"])

# ---------------------------------------------------------------------------
# Mock stores
# ---------------------------------------------------------------------------
MOCK_PURCHASE_BILLS: list[dict] = []
MOCK_PURCHASE_BILL_LINES: list[dict] = []


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _compute_line_gst(
    taxable_paise: int,
    gst_rate_bps: int,
    is_interstate: bool,
) -> tuple[int, int, int]:
    """
    Compute CGST, SGST, IGST in integer paise.
    IGST Act §§7-8: Intra-state → CGST+SGST; Inter-state → IGST.
    """
    if is_interstate:
        igst = (taxable_paise * gst_rate_bps) // 10000
        return 0, 0, igst
    # Compute the FULL tax first, then split into CGST + SGST so their sum
    # equals what the same supply would attract as IGST — identical to the
    # sales-side fix in routers/sales_invoices.py. Splitting the rate first
    # and flooring each half independently lost up to 1 paise per line for
    # odd tax amounts, and was badly wrong for odd-bps rates (0.25% → 25 bps,
    # half=12 bps → ₹24 instead of ₹25 per ₹10,000), systematically
    # understating ITC on purchases. SGST carries any odd paise.
    full_gst = (taxable_paise * gst_rate_bps) // 10000
    cgst = full_gst // 2
    sgst = full_gst - cgst
    return cgst, sgst, 0


from domain.gst import place_of_supply as _pos  # noqa: E402
from domain.money_sentence import rupee_text, rupee_whole_text


def _get_state_code_from_gstin(gstin: Optional[str]) -> Optional[str]:
    if gstin and len(gstin) >= 2:
        return gstin[:2]
    return None


# ---------------------------------------------------------------------------
# Endpoints
# ---------------------------------------------------------------------------

@router.get("/", responses=answers(list[PurchaseBillRow]))
def list_purchase_bills(
    client_id: str = Query(..., description="CA client ID — required"),
    vendor_id: Optional[str] = Query(None),
    status: Optional[str] = Query(None),
    from_date: Optional[str] = Query(None, description="Filter by bill_date >= from_date (YYYY-MM-DD)"),
    to_date: Optional[str] = Query(None, description="Filter by bill_date <= to_date (YYYY-MM-DD)"),
    limit: int = Query(50, ge=1, le=500),
    offset: int = Query(0, ge=0),
    current_user: dict = Depends(rbac("accounting", "read")),
):
    """List purchase bills with optional filters."""
    assert_client_access(current_user, client_id)
    from_date = query_day(from_date, "from_date")
    to_date = query_day(to_date, "to_date")
    try:
        if _USE_MOCK:
            result = [b for b in MOCK_PURCHASE_BILLS if b["client_id"] == client_id and not b.get("deleted_at")]
            if vendor_id:
                result = [b for b in result if b.get("vendor_id") == vendor_id]
            if status:
                result = [b for b in result if b.get("status") == status]
            if from_date:
                result = [b for b in result if b.get("bill_date", "") >= from_date]
            if to_date:
                result = [b for b in result if b.get("bill_date", "") <= to_date]
            result = result[offset:offset + limit]
            return api_response(True, result)

        from core.supabase_client import get_supabase
        db = get_supabase()
        q = db.table("purchase_bills").select("*").eq("firm_id", current_user["firm_id"]).eq("client_id", client_id).is_("deleted_at", None)
        if vendor_id:
            q = q.eq("vendor_id", vendor_id)
        if status:
            q = q.eq("status", status)
        if from_date:
            q = q.gte("bill_date", from_date)
        if to_date:
            q = q.lte("bill_date", to_date)
        resp = q.order("bill_date", desc=True).range(offset, offset + limit - 1).execute()
        return api_response(True, resp.data or [])
    except HTTPException:
        raise
    except Exception as e:
        log_door_failure(_logger, e, "list_purchase_bills")
        raise HTTPException(status_code=document_failure_status(e), detail=document_failure_detail(e, action="list the purchase bills")) from e


class BillInclusiveRateIn(BaseModel):
    """A price including GST typed for one bill line, to have the rate before GST worked back (POST-A-587). A bill line carries
    no discount, so there is none to send."""
    client_id: str
    #: The figure typed, including GST: the price of one unit, or of the whole line, per `basis`.
    inclusive_paise: int
    basis: Literal["unit", "line"]
    quantity: float = 1.0
    gst_rate_bps: int
    #: Whether the line carries compensation cess. Such a line is refused in words, not answered without the cess.
    has_cess: bool = False


@router.post("/inclusive-rate")
def bill_inclusive_rate(
    data: BillInclusiveRateIn,
    current_user: dict = Depends(rbac("accounting", "write")),
):
    """The unit rate before GST that a GST-inclusive figure on a supplier's bill stands for, with the line it gives, as the
    bill will compute it (POST-A-587). A CA keying a bill often has only the printed total, tax in.

    THE SAME RULE AS THE SALES INVOICE'S, NOT A SECOND ONE. `domain/sales/inclusive_price` values a line as the quantity
    times the rate, truncated, and takes the full tax rounded down to the paisa before halving it, and `create_purchase_bill`
    values a bill line the same way (`_compute_line_gst`), so its answer is the bill's own line; a test creates a bill at
    the answered rate and compares. A bill line has no discount of its own, so none is asked.

    IT COMPUTES AND WRITES NOTHING. The rate goes into the line's rate box only when the person accepts it, and the bill is
    then saved as any other, so the credit under CGST s.16, the journal and GSTR-3B Table 4 are untouched by this route.
    It asks what creating a bill asks and asserts the client the caller named.
    """
    assert_client_access(current_user, data.client_id)
    try:
        answer = inclusive_price.rate_for_inclusive(
            inclusive_paise=data.inclusive_paise, basis=data.basis, quantity=data.quantity,
            gst_rate_bps=data.gst_rate_bps, has_cess=data.has_cess)
    except inclusive_price.CannotWorkBack as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from None
    return api_response(True, answer.as_dict())


@router.post("/")
def create_purchase_bill_keyed(
    data: PurchaseBillIn,
    current_user: dict = Depends(rbac("accounting", "write")),
    idempotency_key: Annotated[Optional[str], Header(alias=idempotency.HEADER)] = None,
):
    """The same save sent again with the same key returns the first answer and makes no second document (POST-A-620, the rule
    of POST-B-279: `services/idempotency.run_once`); without a key it runs as before. The client's scope is asked before the key
    is claimed."""
    assert_client_access(current_user, data.client_id)
    return idempotency.run_once(idempotency.store(), key=idempotency_key, current_user=current_user, operation="purchase_bill.create",
                                body=data.model_dump(), make=lambda: create_purchase_bill(data, current_user))


def create_purchase_bill(data: PurchaseBillIn, current_user: dict):
    """
    Create a purchase bill with automatic GST computation and TDS deduction.
    IT Act §194C/194I/194J: TDS rates sourced from vendor master.
    All monetary values in integer paise. Status: 'draft'.
    """
    assert_client_access(current_user, data.client_id)
    try:
        bill = _create_purchase_bill_core(data.model_dump(), current_user)
        return api_response(True, bill)
    except HTTPException:
        raise
    except Exception as e:
        log_door_failure(_logger, e, "create_purchase_bill")
        capture_soft_failure(e, operation="create_purchase_bill")
        raise HTTPException(status_code=document_failure_status(e), detail=document_failure_detail(e, action="create the purchase bill")) from e


class NearDuplicateProbeIn(BaseModel):
    """What the bill form knows before it saves."""
    client_id: str
    vendor_id: str
    bill_no: Optional[str] = None
    bill_date: Optional[str] = None          # TOLERANT ON PURPOSE: a read-only advisory probe that never refuses; near_duplicate._as_date reads an unreadable date as none
    total_paise: int = 0


@router.post("/near-duplicates")
def probe_near_duplicates(
    data: NearDuplicateProbeIn,
    current_user: dict = Depends(rbac("accounting", "read")),
):
    """Bills of this vendor the one being typed may be a second copy of.

    The same rule the create path applies, offered BEFORE the save so the CA
    can look at the other document while the form is still open. Read-only,
    and it never refuses anything: `domain/purchases/near_duplicate` carries
    the argument for warning rather than blocking.

    Deliberately a POST rather than a GET despite reading nothing: an invoice
    number is a document identifier that has no business in a URL, a query
    string or an access log, and the same reasoning already keeps
    `/tds-preview` a POST.
    """
    assert_client_access(current_user, data.client_id)
    if _USE_MOCK:
        # Nothing to compare against. An empty list would read as "checked and
        # clean", which is a stronger claim than mock mode can make.
        return api_response(True, {"checked": False, "near_duplicates": []})
    try:
        from core.supabase_client import get_supabase
        found = _near_duplicates(
            get_supabase(), data.client_id, data.vendor_id,
            bill_no=data.bill_no, bill_date=data.bill_date,
            total_paise=data.total_paise)
        return api_response(True, {"checked": True, "near_duplicates": found})
    except HTTPException:
        raise
    except Exception as e:                                      # noqa: BLE001
        _logger.error("probe_near_duplicates: %s", e)
        raise HTTPException(status_code=500, detail="Could not check for similar bills.") from e


@router.get("/vendor-history")
def vendor_history(
    client_id: str = Query(..., description="CA client ID — required"),
    vendor_id: str = Query(..., description="The supplier the bill is from"),
    hsn: Optional[list[str]] = Query(
        None, description="HSN/SAC codes of the lines on the bill being typed"),
    current_user: dict = Depends(rbac("accounting", "read")),
):
    """What this supplier's earlier bills say about the one being typed (ai-23).

    A proposal and nothing more: the expense account and the §17(5) treatment
    the firm gave this supplier's lines before — per HSN/SAC, falling back to the
    supplier as a whole — each with the evidence ("coded this way 3 of 3 times"),
    and a notice where earlier bills were assessed under a TDS section the
    supplier record no longer carries. Nothing is written and the editor applies
    a suggestion only on a click. `domain/purchases/bill_history` is the rule and
    `services/purchase_history_service` fetches; this decides nothing.

    Declared BEFORE `/{bill_id}`, which would otherwise take "vendor-history" as
    a bill id. A GET because it reads and writes nothing and carries no document
    identifier — unlike `/near-duplicates`, which takes an invoice number.
    """
    assert_client_access(current_user, client_id)
    if _USE_MOCK:
        # Nothing to learn from. An empty answer would read as "checked, and
        # there is no history", which is a stronger claim than mock mode can make.
        return api_response(True, {"checked": False})
    try:
        from core.supabase_client import get_supabase
        from services import purchase_history_service
        return api_response(True, purchase_history_service.vendor_history(
            get_supabase(), current_user["firm_id"], client_id, vendor_id, hsn or []))
    except HTTPException:
        raise
    except Exception as e:                                      # noqa: BLE001
        _logger.error("vendor_history: %s", e)
        # A suggestion that could not be computed is silence, never a blocked bill.
        raise HTTPException(status_code=500, detail="Could not look up this supplier's earlier bills.") from e


@router.post("/tds-preview")
def preview_purchase_bill_tds(
    data: PurchaseBillIn,
    # A QUERY parameter rather than a body field: the body is the create
    # model, and the preview must take exactly what the save takes or the two
    # can drift on shape as well as on arithmetic. On an EDIT the bill already
    # exists carrying its own taxable amount, so it has to be excluded from its
    # own FY-prior aggregate — the same reason update_purchase_bill excludes it.
    exclude_bill_id: Optional[str] = Query(default=None),
    current_user: dict = Depends(rbac("accounting", "write")),
):
    """What this bill will withhold, computed by the code that will withhold it.

    THE POINT IS THAT IT IS THE SAME CODE. The bill editor used to compute its
    own preview in the browser — `estimateForeignTds(base, vendor.tds_rate_bps)`,
    a bare rate x base with no threshold, no s.206AA floor, no FY aggregate and
    no s.195 branch — and then subtract it to show "Net payable". The server
    decides on RESIDENCY first: a non-resident goes through s.195 (rate by
    nature of income, plus surcharge and cess, and a REFUSAL where chargeability
    or a treaty position is unknown), a resident through resolve_tds with the
    section threshold, the year's aggregate and the s.206AA floor. None of those
    inputs exists in the browser (TDS-14).

    So a sub-threshold s.194J bill previewed tax and saved zero, and a
    non-resident bill previewed a resident rate and saved base + surcharge +
    cess, or 422'd. The CA approved one number and the ledger recorded another.

    Computes nothing of its own: same _resolve_vendor_and_interstate, same
    _compute_bill_lines_and_totals, same inputs as _create_purchase_bill_core.
    Writes nothing, and the 422 a refusal raises is the SAME refusal the save
    would raise — which is the useful half, because it arrives while the CA can
    still act on it.
    """
    assert_client_access(current_user, data.client_id)
    try:
        body = data.model_dump()
        firm_id = current_user.get("firm_id") or ""
        vendor, is_interstate, db = _resolve_vendor_and_interstate(
            firm_id, body["client_id"], body["vendor_id"])
        dc = _resolve_bill_currency(db, firm_id, body, current_user)
        computed = _compute_bill_lines_and_totals(
            body.get("lines") or [], is_interstate, vendor, body["bill_date"],
            firm_id, dc, db=db,
            # The bill being edited must not count itself in its own FY
            # aggregate — the same reason update_purchase_bill passes it.
            exclude_bill_id=exclude_bill_id,
            is_reverse_charge=bool(body.get("is_reverse_charge", False)),
            owner=ItemOwner(None if _USE_MOCK else db, firm_id, body["client_id"]),
            **_own_month_of_a_late_rent_bill(body, vendor, {k: body.get(k) for k in ("rent_month_from", "rent_month_count")}),
            tds_exchange_rate=body.get("tds_exchange_rate"), tds_exchange_rate_date=body.get("tds_exchange_rate_date"),
            printed=body.get("printed"),
        )
        return api_response(True, {
            "taxable_amount_paise": computed["taxable_amount_paise"],
            "total_paise":          computed["total_paise"],
            "total_gst_paise":      computed["total_gst_paise"],
            # What is owed and claimed once the supplier's own figures are in it (POST-A-948).
            **{k: computed[k] for k in ("cgst_paise", "sgst_paise", "igst_paise", "round_off_paise", "tax_as_printed")},
            # Compensation cess is in total_paise and NOT in total_gst_paise
            # (Compensation Act s.8 is its own levy and s.11(2)'s proviso
            # ring-fences its credit), so the preview has to state it or the
            # CA cannot see why the total exceeds taxable + GST.
            "cess_paise":           computed["cess_paise"],
            "tds_paise":            computed["tds_paise"],
            "tds_rate_bps":         computed["tds_rate_bps"],
            "tds_section":          computed["tds_section"],
            "tds_surcharge_paise":  computed["tds_surcharge_paise"],
            "tds_cess_paise":       computed["tds_cess_paise"],
            "tds_nature_of_income": computed["tds_nature_of_income"],
            # WHY that figure, in the engine's own words. A number with no
            # reason is a number a CA cannot check, and this one moves with the
            # year's running total: the same vendor and the same amount deduct
            # differently on the bill that crosses the threshold.
            # WHY that figure. On a s.195 bill it is the basis the engine
            # resolved on (not_chargeable / treaty / act / 206aa_floor); on a
            # resident bill it is the aggregate the charge fell on and what
            # earlier bills already withheld. Whichever exists.
            "tds_basis":            computed.get("_tds_resident_reason") or computed["tds_basis"],
            "tds_citation":         computed.get("_tds_citation"),
            # What the year's aggregate demanded and this bill was too small to
            # withhold. It is not lost — the next bill to the same payee
            # re-charges it — but the CA is told rather than left to infer it
            # from a net payable of nil. s.201(1A) runs at 1% a month until it
            # is deducted.
            "tds_shortfall_paise":  computed.get("_tds_shortfall_paise", 0),
            # "month" for rent (s.194-I, POST-A-723), whose limit is a month's: a shortfall is recovered only by a later rent bill for
            # the same month, so the screen says that and not "the next bill".
            "tds_aggregate_period": computed.get("_tds_aggregate_period", "year"),
            "tds_by_month":         computed.get("tds_by_month"),
            "net_payable_paise":    computed["net_payable_paise"],
            # The same figures in the bill's own currency, so a foreign bill's
            # "net payable" is not reconstructed in the browser from an INR
            # deduction and a rate — which is a second conversion, at a rate the
            # server has already frozen.
            "txn_currency":         dc.currency,
            "txn_total":            computed["txn_total"],
            "txn_net_payable":      computed["txn_net_payable"],
            # Which rate the tax was worked at, and which one the law names (POST-A-859). None on a rupee bill and for a resident supplier.
            "tds_exchange_rate_note": tds_exchange_rate_rule.said(
                rate=computed["tds_exchange_rate"], rate_date=computed["tds_exchange_rate_date"], bill_date=body["bill_date"],
                is_foreign=dc.is_foreign, vendor=vendor, bill_rate=dc.rate),
        })
    except HTTPException:
        raise
    except Exception as e:
        log_door_failure(_logger, e, "preview_purchase_bill_tds")
        raise HTTPException(status_code=document_failure_status(e), detail=document_failure_detail(e, action="preview the TDS on this bill")) from e


def _duplicate_bill_id(db, client_id: str, vendor_id: str,
                       bill_no: Optional[str]) -> Optional[str]:
    """The id of a live bill already carrying this vendor's invoice number.

    Matched the way migration 313's unique index matches — case- and
    whitespace-insensitively, ignoring cancelled and soft-deleted bills, and
    ignoring a blank number. The index is the real guard and closes the direct
    PostgREST path too; this exists so the API can say something a CA can act
    on instead of surfacing a constraint name.

    The two must agree. If this is ever loosened without loosening the index,
    the CA gets a raw 23505; if the index is loosened without this, duplicates
    return. tests/test_no_duplicate_purchase_bill.py holds them together.
    """
    key = (bill_no or "").strip().lower()
    if db is None or not key or not client_id or not vendor_id:
        return None
    try:
        rows = (db.table("purchase_bills")
                .select("id, bill_no, status")
                .eq("client_id", client_id).eq("vendor_id", vendor_id)
                .neq("status", "cancelled").is_("deleted_at", "null")
                .execute().data) or []
    except Exception:                                           # noqa: BLE001
        # A failed lookup must not block a legitimate bill — the index still
        # refuses a real duplicate, and this only chooses the wording.
        return None
    for r in rows:
        if (r.get("bill_no") or "").strip().lower() == key:
            return r.get("id")
    return None


def _near_duplicates(db, client_id: str, vendor_id: str, *, bill_no,
                     bill_date, total_paise: int) -> list[dict]:
    """Live bills of the same vendor this one may be a second copy of.

    The EXACT check above refuses; this one only reports, and the difference
    is deliberate — see domain/purchases/near_duplicate for why two identical
    bills on one day are lawful and common. A failed lookup returns nothing:
    a warning that could not be computed must never block a legitimate bill.
    """
    if db is None or not client_id or not vendor_id:
        return []
    try:
        rows = (db.table("purchase_bills")
                .select("id, bill_no, bill_date, supplier_invoice_date, total_paise, status, deleted_at")
                .eq("client_id", client_id).eq("vendor_id", vendor_id)
                .neq("status", "cancelled").is_("deleted_at", "null")
                .order("bill_date", desc=True).limit(200)
                .execute().data) or []
    except Exception:                                           # noqa: BLE001
        return []
    return [asdict(n) for n in near_duplicate.near_duplicates(
        bill_no=bill_no, bill_date=bill_date,
        total_paise=int(total_paise or 0), existing=rows)]


def _duplicate_bill_message(bill_no: str, existing_id: str) -> str:
    return (
        f"Bill {bill_no} is already recorded against this vendor "
        f"(bill {existing_id}). Booking a supplier invoice twice double-counts "
        f"the expenditure, claims the input GST credit twice under CGST s.16, "
        f"and — where TDS was deducted — files the deductee twice. Open the "
        f"existing bill, or cancel it first if this one replaces it."
    )


def _the_tds_withheld_there(printed: Optional[dict], tds_paise: int) -> None:
    """A bill that comes from other books was paid net of the tax withheld there (POST-B-175), so ours must be the same or the bill waits."""
    there = (printed or {}).get("tds_paise")
    if there is not None and int(there) != tds_paise:
        raise HTTPException(status_code=422, detail=(
            f"The TDS on this bill works out to {rupee_text(tds_paise)} here and {rupee_text(int(there))} was withheld in the books it comes from. Check the "
            f"supplier's TDS section and PAN, and that their earlier bills of the year are here."))


class _MoreThanRounding(HTTPException):
    """The figures given as printed are a rupee or more from the lines'."""


def _value_of(line: dict, quantity, rate_paise: int) -> int:
    """The value of a line: quantity x rate, or the value the bill prints where the supplier's rate has more decimals than a paisa (POST-A-948).
    A rate kept to the paisa is out by up to half a paisa a unit, and a value further off than that is another rate or another quantity."""
    worked = int(Decimal(str(quantity)) * rate_paise)
    said = line.get("printed_value_paise")
    if said is None:
        return worked
    if abs(int(said) - worked) > Decimal(str(quantity)) / 2 + 1:
        raise HTTPException(status_code=422, detail=(
            f"{line.get('description') or 'A line'}: its quantity and rate come to {rupee_text(worked)} and the value given is {rupee_text(int(said))}. "
            f"That is more than the rate's own rounding, so check the quantity and the rate."))
    return int(said)


def _as_the_bill_has_it(lines: list[dict], printed: Optional[dict], dc, is_reverse_charge: bool) -> tuple[int, bool]:
    """(the round-off, whether the tax is the supplier's figure). Puts the supplier's tax on the lines where the bill's own is given."""
    said = printed_figures.Printed(**{k: v for k, v in (printed or {}).items() if v is not None and k != "tds_paise"})
    if said == printed_figures.Printed():
        return 0, False
    if dc.currency != "INR":
        raise HTTPException(status_code=422, detail="The tax and the total as printed are for a bill in rupees. This one is in a foreign currency.")
    if is_reverse_charge and said.says_tax:
        raise HTTPException(status_code=422, detail="The supplier charges no tax on a reverse-charge bill (CGST Act s.9(3) and 9(4)), so there is none to "
                                                    "give as printed. Leave the tax out.")
    try:
        printed_figures.tax_as_printed(lines, said)
        for ln in lines:
            ln["line_total_paise"] = ln["taxable_amount_paise"] if is_reverse_charge else printed_figures.line_total(ln)
        return printed_figures.round_off(sum(ln["line_total_paise"] for ln in lines), said), said.says_tax
    except printed_figures.NotRounding as why:
        raise _MoreThanRounding(status_code=422, detail=str(why)) from why


def _compute_bill_lines_and_totals(
    lines_data: list[dict],
    is_interstate: bool,
    vendor: dict,
    bill_date: str,
    firm_id: str,
    dc,
    db=None,
    exclude_bill_id: Optional[str] = None,
    is_reverse_charge: bool = False,
    owner: Optional[ItemOwner] = None,
    rent_month_from: Optional[str] = None,
    rent_month_count: Optional[int] = None,
    payee_cache: Optional[dict] = None,
    tds_exchange_rate=None,
    tds_exchange_rate_date: Optional[str] = None,
    printed: Optional[dict] = None,
) -> dict:
    """Compute GST-split lines + vendor TDS for a purchase bill, in integer
    paise. Shared by create (_create_purchase_bill_core) and update
    (update_purchase_bill's draft-only full line edit) so the two paths can
    never silently compute different totals for identical inputs — the same
    class of bug this codebase has hit before with duplicated financial math.

    `exclude_bill_id` excludes the bill being edited from the TDS FY-prior
    aggregate query: on update the bill already exists with its own (stale)
    taxable_amount_paise, which would otherwise double-count against itself
    when checking the §194C-style aggregate threshold. Always None on create,
    since the bill doesn't exist yet.

    `is_reverse_charge` — CGST Act §9(3)/(4): on an RCM inward supply the
    VENDOR invoices without tax; the recipient self-assesses the GST (paid in
    cash via GSTR-3B Table 3.1(d), ITC claimable per §16). The GST components
    are therefore still computed and stored (they drive 3B, ITC, and the RCM
    liability journal lines), but the amount OWED TO THE VENDOR — total_paise
    / line_total_paise / net_payable — is the taxable value only. Previously
    RCM bills were computed identically to normal bills, overstating Trade
    Payables by the GST the vendor never charged.

    `owner` (POST-A-246) is whose catalogue the lines' items are checked against: every line must name an item of the bill's
    own client, or the bill would post its payable and credit and move no stock. A caller that has no catalogue to read (mock
    mode) passes None, and `tests/test_an_item_on_a_document_line_is_the_documents_clients.py` fails a router call that omits it.

    `printed` (POST-A-948) is the tax and the total the supplier's own bill carries, where they are not to the paisa what the lines work
    out to: `domain/gst/printed_figures` puts each where it belongs, or refuses a difference that is not rounding.
    """
    check_items_are_the_clients(owner, lines_data)
    computed_lines: list[dict] = []

    for ln in lines_data:
        qty          = ln.get("quantity", 1)
        rate_paise   = int(ln.get("rate_paise", 0))
        # Model uses gst_rate_percent (e.g. 18.0), convert to bps (10000 bps = 100%)
        gst_rate_percent = float(ln.get("gst_rate_percent", 0) or ln.get("gst_rate_bps", 0) / 100)
        gst_rate_bps = int(round(gst_rate_percent * 100))
        taxable      = _value_of(ln, qty, rate_paise)
        cgst, sgst, igst = _compute_line_gst(taxable, gst_rate_bps, is_interstate)
        # Compensation cess, on the same base and through the same authority the
        # sales side uses (domain/gst/compensation_cess.py).
        _cess = compensation_cess.line_cess(
            taxable_paise=taxable,
            quantity=qty,
            cess_rate_bps=int(ln.get("cess_rate_bps") or 0),
            cess_specific_paise_per_unit=int(ln.get("cess_specific_paise_per_unit") or 0),
        )
        cess = _cess.cess_paise
        itc_eligible = ln.get("itc_eligible", True)

        computed_lines.append({
            "description":          ln.get("description", ""),
            "hsn_sac":              ln.get("hsn_sac", ""),
            "expense_account_id":   ln.get("expense_account_id"),
            "quantity":             qty,
            "unit":                 unit_recorded(ln.get("unit")),
            "rate_paise":           rate_paise,
            "gst_rate_bps":         gst_rate_bps,
            "taxable_amount_paise": taxable,
            "cgst_paise":           cgst,
            "sgst_paise":           sgst,
            "igst_paise":           igst,
            "cess_rate_bps":        int(ln.get("cess_rate_bps") or 0),
            "cess_specific_paise_per_unit": int(ln.get("cess_specific_paise_per_unit") or 0),
            "cess_paise":           cess,
            # RCM: the vendor's line total excludes the self-assessed GST
            # (CGST Act §9(3)/(4) — see the docstring above). The cess follows
            # the same rule and for the same reason: on a reverse-charge inward
            # supply the vendor charges no tax of any head, so it is not part of
            # what they are owed. The self-assessed cess still lives in
            # cess_paise for 3B Table 3.1(d), the credit and the journal.
            "line_total_paise":     taxable if is_reverse_charge else taxable + cgst + sgst + igst + cess,
            "service_catalogue_id": ln.get("service_catalogue_id"),
            "itc_eligible":         itc_eligible,
            "blocked_credit_reason": ln.get("blocked_credit_reason"),
            "untaxed_kind":         ln.get("untaxed_kind"),
            "purchase_order_line_id": ln.get("purchase_order_line_id"),
            "cost_centre_id": ln.get("cost_centre_id"),
        })

    # The supplier's own figures (POST-A-948) go on the lines first, so what is added up here is what the lines carry.
    round_off_paise, tax_as_printed = _as_the_bill_has_it(computed_lines, printed, dc, is_reverse_charge)
    # The cess is a fourth head, kept apart from the three the whole way: s.11(2)'s proviso (Compensation to States Act) ring-fences its credit
    # ("shall be utilised only towards payment of cess"), so it is never folded into total_gst_paise, which is what GSTR-3B Table 6 sets off.
    total_taxable, total_cgst, total_sgst, total_igst, total_cess = printed_figures.added_up(computed_lines)
    # CGST Act §17(5): the tax on an itc_eligible=false line is BLOCKED credit, kept apart so it can be left out of the GSTR-3B claim (Table
    # 4(A)) and reported under Table 4(D)(1). It still counts in what the supplier is owed: only the claim changes, never the bill.
    _blocked_value, total_ineligible_cgst, total_ineligible_sgst, total_ineligible_igst, total_ineligible_cess = printed_figures.added_up(
        [ln for ln in computed_lines if not ln["itc_eligible"]])

    # Multi-Currency (Phase 3): the line totals above are in the txn currency's
    # minor units; convert each to base (INR) paise (sum = base total, exact GL
    # balance) BEFORE TDS, because statutory TDS is always computed on the
    # INR-equivalent taxable.
    txn_taxable   = total_taxable
    txn_total_gst = total_cgst + total_sgst + total_igst
    txn_cess      = total_cess
    # RCM: the vendor never charged the GST, so the bill total (what the
    # vendor is owed) is the taxable value alone — the self-assessed GST
    # lives in the cgst/sgst/igst columns for 3B/ITC/journal, not in the AP.
    txn_total     = (txn_taxable if is_reverse_charge else txn_taxable + txn_total_gst + txn_cess) + round_off_paise
    total_taxable = dc.to_base(total_taxable)
    total_cgst    = dc.to_base(total_cgst)
    total_sgst    = dc.to_base(total_sgst)
    total_igst    = dc.to_base(total_igst)
    total_cess    = dc.to_base(total_cess)
    total_ineligible_cgst = dc.to_base(total_ineligible_cgst)
    total_ineligible_sgst = dc.to_base(total_ineligible_sgst)
    total_ineligible_igst = dc.to_base(total_ineligible_igst)
    total_ineligible_cess = dc.to_base(total_ineligible_cess)
    total_gst_sum = total_cgst + total_sgst + total_igst
    # Cess is part of what the vendor is owed (and so of net_payable_paise and
    # of migration 278's outstanding_paise), and is NOT part of total_gst_sum.
    total_paise   = (total_taxable if is_reverse_charge else total_taxable + total_gst_sum + total_cess) + round_off_paise

    # ── TDS — routed through the central engine (domain/tds/tds_computer).
    # No inline rate maths: the engine owns thresholds, FY aggregation, payee-type
    # rates, unknown-section handling and the rate bound (audit H5/H6/L1/L6).
    # TDS base is the taxable amount, excluding GST — IT Act §194C/194I/194J.
    # WHICH SECTION CHARGES IS DECIDED IN services/vendor_tds.py, and so is how much. Both resolvers used to live in this router as
    # private functions, which is why the payment path — where §194 charges the EARLIER of credit and payment — had no engine to call
    # and withheld nothing on an advance (PUR-10). One module, two callers. A vendor that is not TDS-applicable withholds nothing.
    # A SUM PAYABLE OUTSIDE INDIA IS VALUED FOR THE TAX AT ITS OWN RATE (Rule 26 of the 1962 Rules, rule 207 of the 2026 Rules, POST-A-859): the rate the
    # CA recorded for it, or the bill's own. The books keep the bill's rate either way.
    tds_dc = _currency_for_the_tax(dc, vendor, bill_date, tds_exchange_rate, tds_exchange_rate_date)
    _w = (vendor_tds.resolve_withholding(
        vendor, tds_dc.to_base(txn_taxable), bill_date, firm_id, db,
        exclude_bill_id=exclude_bill_id,
        # Scopes the §197 certificate lookup — the service-role key bypasses RLS, so the app-layer filter is the isolation control.
        client_id=vendor.get("client_id"),
        # Only a bill absorbs an earlier advance: the advance was charged when it was paid, and booking the bill credits the same sum.
        adjust_against_advances=True,
        # s.194-I is tested on each month's rent to the payee (POST-A-723): the months this bill's rent is for, or its own.
        rent_month_from=rent_month_from, rent_month_count=rent_month_count,
        # A bulk import's one read of the supplier records holding this PAN (POST-A-444).
        payee_cache=payee_cache,
        # What was paid in advance to a supplier outside India is counted in the bill's own currency (POST-B-136).
        foreign=vendor_tds.ForeignSum(minor=txn_taxable, at=tds_dc) if dc.is_foreign else None,
    ) if vendor.get("tds_applicable") else vendor_tds.Withholding(section=(vendor.get("tds_section") or "").upper().strip() or None))
    # `_w.why` is why the resident figure is what it is: not persisted, the preview shows it. None on a s.195 bill, where `_w.basis`
    # carries the reason instead.
    tds_paise = _w.tds_paise
    tds_section = _w.section
    _refuse_rent_months_where_the_section_is_not_rent(rent_month_from, rent_month_count, _w.aggregate_period, tds_section)
    # ── The deduction is bounded by the payment ────────────────────────────
    # TDS is withheld FROM a sum paid or credited, so it cannot exceed that
    # sum. That was academic while the charge fell on the marginal bill —
    # tds was at most 20% of the taxable value — and became real the moment the
    # charge moved to the FY AGGREGATE: the bill that crosses a threshold
    # carries the whole year's tax, which can be many times its own value.
    #
    # A §194J vendor billing ₹49,000 (nil, under the ₹50,000 limit) and then
    # ₹2,000 owes ₹5,100 on the ₹51,000 aggregate against a ₹2,360 bill. Left
    # unbounded this produced net_payable_paise = -₹3,100, and the kernel
    # credits Trade Payables with exactly that figure — against
    # `journal_lines CHECK (credit_paise >= 0)` (migration 003). The entry
    # still BALANCES, so _create_journal's own assertion passed and mock mode
    # wrote it happily; production answered 23514, receive_purchase_bill rolled
    # the status back, and the bill was stuck as a draft for ever. Migration
    # 278's generated outstanding_paise went negative with it.
    #
    # THE SHORTFALL IS NOT LOST. fy_prior_tds_paise sums what earlier bills
    # ACTUALLY withheld, so the next bill to this payee re-charges the
    # difference automatically — the same §200 credit that stops the aggregate
    # being taxed twice carries an under-deduction forward. No state is needed
    # for it and nothing has to remember.
    _the_tds_withheld_there(printed, tds_paise)
    deductible_paise = min(tds_paise, total_paise)
    tds_shortfall_paise = tds_paise - deductible_paise
    tds_paise = deductible_paise
    net_payable_paise = total_paise - tds_paise
    total_gst_paise = total_cgst + total_sgst + total_igst   # M1: persist on the bill

    return {
        "computed_lines":       computed_lines,
        "taxable_amount_paise": total_taxable,
        "cgst_paise":           total_cgst,
        "sgst_paise":           total_sgst,
        "igst_paise":           total_igst,
        "cess_paise":           total_cess,
        "total_paise":          total_paise,
        "round_off_paise":      round_off_paise,
        "tax_as_printed":       tax_as_printed,
        "total_gst_paise":      total_gst_paise,
        # CGST Act §17(5) — blocked credit, excluded from the GSTR-3B ITC
        # claim (see the itc_eligible accumulation above).
        "ineligible_itc_cgst_paise": total_ineligible_cgst,
        "ineligible_itc_sgst_paise": total_ineligible_sgst,
        "ineligible_itc_igst_paise": total_ineligible_igst,
        # Migration 240 added this column in 2025 and nothing has ever written
        # to it, because no cess could be recorded to be blocked.
        "ineligible_itc_cess_paise": total_ineligible_cess,
        # On a s.195 bill tds_paise is the TOTAL withheld (base + surcharge +
        # cess) while tds_rate_bps is the BASE rate, so the two no longer
        # satisfy tds_paise = taxable * rate / 10000 the way every
        # resident-section bill does. That is deliberate: Form 27Q's deductee
        # annexure asks for the rate tax was deducted at and reports surcharge
        # and cess in their own columns. Pinned by a test.
        "tds_paise":            tds_paise,
        "tds_rate_bps":         _w.rate_bps,
        "tds_section":          tds_section,
        # How much of this bill's value was already charged as an advance and
        # is therefore NOT charged again (§194 — credit or payment, whichever
        # is earlier). Stored because the next bill has to know the pool was
        # consumed; see services/vendor_tds.aggregate_so_far.
        "tds_advance_adjusted_paise": (_w.advance_adjusted_paise if _w.advance_adjusted_txn is None
                                       else min(total_taxable, dc.to_base(_w.advance_adjusted_txn))),
        "tds_advance_adjusted_txn": _w.advance_adjusted_txn or None,
        "tds_certificate_no": _w.certificate_no,
        # Rent only (POST-A-723, migration 839): the months the rent is for as the request gave them (none: the bill's own month), and
        # the tax withheld for each, so a later bill of the same month credits what was withheld for it.
        "rent_month_from":      rent_month_from if _w.aggregate_period == "month" else None,
        "rent_month_count":     rent_month_count if _w.aggregate_period == "month" else None,
        "tds_by_month":         vendor_tds.capped_by_month(_w.tds_by_month, tds_paise),
        "tds_exchange_rate":      None if tds_dc is dc else str(tds_dc.rate),
        "tds_exchange_rate_date": None if tds_dc is dc else tds_dc.rate_date,
        # Not persisted: what the TDS limit was added up over, so the screen says "this month's rent" rather than "the year's".
        "_tds_aggregate_period": _w.aggregate_period,
        "tds_surcharge_paise":  _w.surcharge_paise,
        "tds_cess_paise":       _w.cess_paise,
        "tds_nature_of_income": _w.nature,
        "tds_basis":            _w.basis,
        # Not persisted — the sentence the engine resolved on, carried through
        # the computed dict so the register can record it against a nil.
        "_tds_citation":        _w.citation,
        # Also not persisted: WHY the resident figure is what it is. tds_basis
        # above is the §195 basis and stays that — it is a stored column and
        # widening what it means would change what every existing row says.
        "_tds_resident_reason": _w.why,
        "net_payable_paise":    net_payable_paise,
        # What the FY aggregate demanded that this bill was too small to
        # withhold. Not persisted and not a column: it is a fact about this
        # bill's arithmetic, and the next bill to the same payee recovers it.
        # Reported so a CA is told the year's liability is not yet fully
        # deducted rather than inferring it from a net payable of nil — an
        # under-deduction carries §201(1A) interest at 1% a month until it is.
        "_tds_shortfall_paise": tds_shortfall_paise,
        # Currency columns (INR identity leaves them inert).
        "txn_taxable":          txn_taxable,
        "txn_total_gst":        txn_total_gst,
        "txn_cess":             txn_cess,
        "txn_total":            txn_total,
        # The tax is what it is worth at the rate it was worked at: 20% of 1,000 dollars is 200 dollars, whatever rate the books use.
        "txn_net_payable":      txn_total - min(txn_total, tds_dc.to_txn(tds_paise)),
    }


#: Header columns that are the computation's own and are stored as it gives them, on a create and on a draft's edit alike.
_COMPUTED_COLUMNS = ("rent_month_from", "rent_month_count", "tds_by_month", "tds_exchange_rate", "tds_exchange_rate_date",
                     "round_off_paise", "tax_as_printed", "tds_advance_adjusted_txn")


def _currency_for_the_tax(dc, vendor: dict, bill_date: str, rate, rate_date: Optional[str]):
    """The bill's currency at the rate its TDS is worked at: the recorded one, or `dc` itself where none is (POST-A-859)."""
    wrong = tds_exchange_rate_rule.problem(rate=rate, rate_date=rate_date, bill_date=str(bill_date), is_foreign=dc.is_foreign, vendor=vendor)
    if wrong:
        raise HTTPException(status_code=422, detail=wrong)
    if rate in (None, ""):
        return dc
    return replace(dc, rate=Decimal(str(rate)), rate_date=str(rate_date)[:10])


def _tds_rate_after_the_edit(data: dict, row: dict) -> dict:
    """The rate of the tax a draft will have after an edit: the pair the edit sends, else the pair the bill already records."""
    source = data if "tds_exchange_rate" in data or "tds_exchange_rate_date" in data else row
    return {k: source.get(k) for k in ("tds_exchange_rate", "tds_exchange_rate_date")}


def _rent_months_after_the_edit(data: dict, row: dict) -> dict:
    """The rent months a draft will have after an edit (POST-A-723): the pair the edit sends, else the pair the bill already records.
    A draft whose date moves keeps its recorded months; one that recorded none is for its new date's month."""
    if "rent_month_from" in data or "rent_month_count" in data:
        return {"rent_month_from": data.get("rent_month_from"), "rent_month_count": data.get("rent_month_count")}
    return {"rent_month_from": row.get("rent_month_from"), "rent_month_count": row.get("rent_month_count")}


def _own_month_of_a_late_rent_bill(after: dict, vendor: dict, months: dict) -> dict:
    """A rent bill that came late and names no month is for the month of the supplier's invoice, and not for the month it was booked in (s.194-I is tested on
    each month's rent, POST-A-723 and POST-A-964). Every other bill keeps `months` as they are."""
    from domain.tds.section_rates import is_monthly
    if (months.get("rent_month_from") or not after.get("supplier_invoice_date") or not vendor.get("tds_applicable")
            or not is_monthly(vendor.get("tds_section"), ist_fy_label(str(after["bill_date"])[:10]))):
        return months
    return {"rent_month_from": f"{str(after['supplier_invoice_date'])[:7]}-01", "rent_month_count": 1}


def _refuse_rent_months_where_the_section_is_not_rent(month_from, month_count, period: str, section: Optional[str]) -> None:
    """The months a bill's rent is for are asked only where its TDS is tested a month at a time, which is s.194-I's (POST-A-723). Sent
    for any other supplier they would be stored and mean nothing, so the request is refused in words."""
    if (month_from is not None or month_count is not None) and period != "month":
        raise HTTPException(status_code=422, detail=(
            "The months a bill's rent is for are recorded only for a resident supplier whose TDS section is rent (s.194-I); "
            f"this supplier's is {('s.' + section) if section else 'not set, or TDS does not apply'}. Leave the rent months out."))


def _resolve_bill_currency(db, firm_id: str, data: dict, current_user: dict):
    """The bill's frozen currency and rate. INR / feature-off → identity.

    Extracted from _create_purchase_bill_core for the TDS preview, which has to
    compute on the same base: on a foreign-currency bill the withholding is on
    the INR value at the frozen rate, so a preview using a different rate shows
    a different tax.
    """
    from domain.currency.document_currency import resolve_document_currency, identity_currency
    client_id = data["client_id"]
    req_ccy = (data.get("currency") or "INR").strip().upper()
    if _USE_MOCK or req_ccy == "INR":
        return identity_currency(data["bill_date"])
    _firm_row = (db.table("firms").select("multi_currency_entitled").eq("id", firm_id).limit(1).execute().data or [None])[0]
    _client_mc = (db.table("clients").select("functional_currency, multi_currency_enabled").eq("id", client_id).eq("firm_id", firm_id).limit(1).execute().data or [None])[0]
    return resolve_document_currency(
        db, _firm_row, _client_mc, currency=req_ccy,
        exchange_rate=data.get("exchange_rate"), rate_date=data["bill_date"],
        rate_selected_by=current_user.get("id"))


def _resolve_vendor_and_interstate(
    firm_id: str, client_id: str, vendor_id: str, bulk_cache: Optional[dict] = None, registration_state: Optional[str] = None,
) -> tuple[dict, bool, object]:
    """The vendor row, whether the supply is interstate, and the db handle.

    `registration_state` is the state of the ADDITIONAL GST registration the bill is received under (POST-B-091): the client receives
    it there, so that is the client's side of the comparison. None is the main registration, placed by the client's own chain as before.

    Extracted VERBATIM from _create_purchase_bill_core so the TDS preview
    endpoint resolves the vendor exactly as the save does. The preview exists
    to show the CA the figure the save will produce; resolving the vendor a
    second way is how the two start disagreeing again, which is the whole of
    TDS-14.
    """
    db = None
    if _USE_MOCK:
        # Look up vendor from in-memory store; fall back to safe defaults
        from routers.vendors import MOCK_VENDORS
        vendor = next((v for v in MOCK_VENDORS if v.get("id") == vendor_id), None)
        if vendor is None:
            vendor = {"tds_applicable": False, "tds_section": None, "tds_rate_bps": 0, "state_code": "27"}
        is_interstate = False
    else:
        from core.supabase_client import get_supabase
        db = get_supabase()

        if bulk_cache is not None:
            vendor = bulk_cache["vendor"]
            if not vendor:
                raise HTTPException(status_code=404, detail=f"Vendor {vendor_id} not found")
        else:
            # Fetch vendor for TDS info and state code (firm- AND client-scoped
            # — never resolve a vendor belonging to a DIFFERENT client of the
            # same firm, which would book this client's bill using another
            # client's vendor's TDS section/PAN/state_code).
            v_resp = (db.table("vendors").select("*")
                      .eq("id", vendor_id).eq("firm_id", firm_id).eq("client_id", client_id)
                      .limit(1).execute())
            if not v_resp.data:
                raise HTTPException(status_code=404, detail=f"Vendor {vendor_id} not found")
            vendor = v_resp.data[0]
        # Business guard: never book a bill against a deactivated vendor.
        if vendor.get("is_active") is False:
            raise HTTPException(status_code=422, detail="This vendor is inactive. Reactivate the vendor before booking a bill.")

        # Determine is_interstate
        vendor_state = vendor.get("state_code") or _get_state_code_from_gstin(vendor.get("gstin")) or ""
        # THE CLIENT'S OWN STATE HAS TWO SOURCES AND THIS READ ONLY ONE, while
        # the VENDOR line above reads both — so the two sides of one comparison
        # were resolved by different rules. For an UNREGISTERED client the
        # GSTIN-only read answers "", and `vendor_state and client_state`
        # short-circuits to False, so every bill booked central and State tax
        # however far away the vendor was. The browser's own preview
        # (`lib/purchases/editorContext.ts`) reads both columns, so the CA was
        # shown IGST and the bill saved CGST + SGST.
        # `place_of_supply.supplier_state_code` is the authority for this and
        # takes the GSTIN FIRST — CGST §25 makes its first two characters the
        # registration's state — then the recorded column.
        if registration_state:
            client_state = registration_state
        elif bulk_cache is not None:
            client_state = _pos.supplier_state_code(
                {"gstin": bulk_cache.get("client_gstin"),
                 "state_code": bulk_cache.get("client_state_code")}) or ""
        else:
            client_resp  = db.table("clients").select("gstin, state_code").eq("id", client_id).eq("firm_id", firm_id).limit(1).execute()
            client_state = ""
            if client_resp.data:
                client_state = _pos.supplier_state_code(client_resp.data[0]) or ""
        is_interstate = bool(vendor_state and client_state and vendor_state != client_state)
    return vendor, is_interstate, db


#: Said after the lock's own sentence: the date is right and the day in the books is what has to move.
_IT_CAN_BE_BOOKED_LATER = (" If this bill came late, keep the supplier's date and give a later day as the date in the books: its credit is then claimed in that month's GSTR-3B "
                           "(CGST Act section 16(4)).")


def _supplier_day(said, books_day) -> Optional[str]:
    """The supplier's date to store on a bill in the books on `books_day`, or a 422 where the two cannot stand together (`supplier_date`)."""
    day = supplier_date.settled(said, books_day)
    refusal = supplier_date.problem(day, str(books_day))
    if refusal:
        raise HTTPException(status_code=422, detail=refusal)
    return day


def _supplier_day_after_the_edit(data: dict, row: dict) -> None:
    """The supplier's date a draft will have after this edit, written onto `data` where the edit moves either day. A received bill never reaches here with one: both
    days are locked content. A draft moved to its invoice's own day is no longer late, so the second date is taken off."""
    if "supplier_invoice_date" not in data and not data.get("bill_date"):
        return
    said = data["supplier_invoice_date"] if "supplier_invoice_date" in data else row.get("supplier_invoice_date")
    data["supplier_invoice_date"] = _supplier_day(said, data.get("bill_date") or row.get("bill_date"))


def _what_the_new_lines_may_claim_and_bill(db, firm_id: str, row: dict, data: dict, figures: dict) -> None:
    """The time for the credit, and the purchase order the new lines bill (POST-B-210), asked before any of them is written."""
    data["purchase_order_id"] = order_a_bill_is_for(db, firm_id, str(row.get("client_id") or ""), row.get("vendor_id"), figures["computed_lines"])
    _late_credit_after_the_edit(db, firm_id, row, data, figures)


def _late_credit_after_the_edit(db, firm_id: str, row: dict, data: dict, figures: dict) -> None:
    """Section 16(4) asked of the draft as it will be after this edit; `figures` holds its tax."""
    after = {**row, **data}
    _late_credit_window(db, firm_id, str(row.get("client_id") or ""), after.get("supplier_invoice_date"), str(after.get("bill_date") or ""), credit_paise=_claimable(figures))


def _keep_the_terms_in_step(data: dict, row: dict) -> None:
    """The due date and the credit days, whichever of the two was edited, counted from the supplier's invoice."""
    if data.get("credit_days") is not None or data.get("due_date"):
        base_date = supplier_date.document_day({**row, **data})
        apply_credit_days_due_date(data, base_date)
        apply_due_date_credit_days(data, base_date)


def _assert_the_edited_days_are_open(db, firm_id: str, row: dict, data: dict) -> None:
    """The year locks and the filed GSTR-3B, asked of the day a bill has and of the day an edit moves it to.

    A bill inside a filed period carries credit already claimed in that GSTR-3B. A DRAFT is in no return and has posted nothing, so one that is being moved is asked about
    the new day alone: a June draft found after June was filed is moved to an open day and keeps its supplier's date (POST-A-964)."""
    draft, moved = row.get("status") == "draft", data.get("bill_date")
    for day in ([moved] if draft and moved else [row.get("bill_date"), moved]):
        if day:
            period_validation_service.validate_posting_date(firm_id, day)
            period_lock_service.assert_open(db, firm_id, row.get("client_id"), day, only_in_gstr3b=True, and_say=_IT_CAN_BE_BOOKED_LATER if draft else "")


def _claimable(computed: dict) -> int:
    """The input tax a bill claims: its tax less what its lines mark as not claimable."""
    return sum(int(computed.get(f"{h}_paise") or 0) - int(computed.get(f"ineligible_itc_{h}_paise") or 0) for h in ("igst", "cgst", "sgst", "cess"))


def _late_credit_window(db, firm_id: str, client_id: str, supplier_day: Optional[str], books_day: str, *, credit_paise: int) -> Optional[dict]:
    """Section 16(4)'s window for a bill that came late, or a 422 where its credit's time ended before the day in the books. Nothing is read for a bill that is not late."""
    if not supplier_day:
        return None
    from services.gst_amendment_service import annual_returns_filed_safely
    window = supplier_date.credit_window(supplier_day, books_day, annual_returns_filed={} if _USE_MOCK else annual_returns_filed_safely(db, firm_id, client_id))
    refusal = supplier_date.credit_problem(window, credit_paise=credit_paise)
    if refusal:
        raise HTTPException(status_code=422, detail=refusal)
    return window


def _dated_for_the_books(firm_id: str, client_id: str, document_day: str) -> dict:
    """The dates a draft made from a document takes: the document's own day, or, where that day's GSTR-3B is filed or its year closed, today with the document's day
    beside it (POST-A-964). A check that could not run is left to the create door, which refuses in its own words."""
    if not document_day or _USE_MOCK:
        return {"bill_date": document_day}
    from core.supabase_client import get_supabase
    reason = period_lock_service.lock_reason(get_supabase(), firm_id, client_id, document_day, only_in_gstr3b=True)
    if reason is None or reason == period_lock_service.UNVERIFIABLE:
        return {"bill_date": document_day}
    return {"bill_date": ist_today().isoformat(), "supplier_invoice_date": document_day}


def _bill_registration(firm_id: str, client_id: str, data: dict) -> document_registration.DocumentRegistration:
    """Which of the client's GST registrations received the bill (POST-B-091): the supplier's invoice names the recipient's GSTIN,
    and the credit is that registration's to claim. None chosen is the main registration and reads nothing."""
    if _USE_MOCK or not data.get("registration_gstin"):
        return document_registration.MAIN
    from core.supabase_client import get_supabase
    return document_registration.choose(get_supabase(), firm_id, client_id, data.get("registration_gstin"), on=str(supplier_date.document_day(data)), receiving=True)


def _the_bills_own_currency(*, computed: dict, dc: Any) -> dict:
    """The columns that keep the bill's own currency beside its rupees."""
    return {
        "txn_currency":     dc.currency,
        "exchange_rate":    str(dc.rate),
        "txn_taxable":      computed["txn_taxable"],
        "txn_total_gst":    computed["txn_total_gst"],
        "txn_total":        computed["txn_total"],
        "txn_net_payable":  computed["txn_net_payable"],
        "rate_source":      dc.rate_source,
        "rate_type":        dc.rate_type,
        "rate_date":        dc.rate_date,
        "rate_selected_by": dc.rate_selected_by,
        "rate_overridden":  dc.rate_overridden,
    }


def _bill_lines_to_write(*, bill_id: Any, computed_lines: Any) -> list[dict]:
    """The lines as `purchase_bill_lines` holds them."""
    return [
        {
            "bill_id":               bill_id,
            "description":           ln["description"],
            "hsn_sac":               ln["hsn_sac"],
            "expense_account_id":    ln.get("expense_account_id"),
            "quantity":              ln["quantity"],
            "unit":                  unit_recorded(ln.get("unit")),
            "rate_paise":            ln["rate_paise"],
            "gst_rate_bps":          ln["gst_rate_bps"],
            "taxable_amount_paise":  ln["taxable_amount_paise"],
            "cgst_paise":            ln["cgst_paise"],
            "sgst_paise":            ln["sgst_paise"],
            "igst_paise":            ln["igst_paise"],
            "cess_rate_bps":         ln["cess_rate_bps"],
            "cess_specific_paise_per_unit": ln["cess_specific_paise_per_unit"],
            "cess_paise":            ln["cess_paise"],
            "line_total_paise":      ln["line_total_paise"],
            # BUG FIX (audit): this key was missing entirely, so a product
            # picked via ServiceCataloguePicker on a Purchase Bill line never
            # actually persisted — apply_purchase_to_inventory's later SELECT
            # of this column always saw NULL, silently skipping stock-in for
            # every bill ever created through this path.
            "service_catalogue_id":  ln.get("service_catalogue_id"),
            # CGST Act §17(5) — see migration 240.
            "itc_eligible":          ln.get("itc_eligible", True),
            "blocked_credit_reason": ln.get("blocked_credit_reason"),
            # GSTR-3B Table 5 (POST-A-059, migration 859).
            "untaxed_kind":          ln.get("untaxed_kind"),
            "purchase_order_line_id": ln.get("purchase_order_line_id"),
            "cost_centre_id": ln.get("cost_centre_id"),
        }
        for ln in computed_lines
    ]


def _create_purchase_bill_core(data: dict, current_user: dict, bulk_cache: Optional[dict] = None) -> dict:
    """Shared purchase-bill-creation logic used by both create_purchase_bill
    and the bulk import endpoint below — extracted verbatim (no behavior
    change for a single create: bulk_cache is always None there) so the CSV
    importer can create many bills in ONE request instead of firing one POST
    per bill. Raises HTTPException on failure; returns the created bill dict
    (with lines) on success.

    bulk_cache (bulk import only — see bulk_create_purchase_bills, which
    pre-fetches it once per request instead of once per bill):
      "vendor": this bill's vendor row (already resolved by the caller)
      "client_gstin": the buying client's GSTIN (for the interstate check)
      "client_state_code": the buying client's recorded state, the second link
          of `supplier_state_code`'s chain — an unregistered client has no
          GSTIN and this is the only thing that can place them
        — shared across the whole batch per client_id.
    Skips the per-bill audit/timeline writes in bulk mode — both are
    documented non-fatal, best-effort UX/audit metadata (never read by
    GST/TDS/journal code); bulk_create_purchase_bills writes one summary
    audit + timeline entry for the whole batch afterward instead."""
    required = ["client_id", "vendor_id", "bill_date", "lines"]
    for field in required:
        if not data.get(field):
            raise HTTPException(status_code=422, detail=f"{field} is required")

    firm_id   = current_user.get("firm_id")
    client_id = data["client_id"]
    vendor_id = data["vendor_id"]
    lines_data = data.get("lines", [])
    if not lines_data:
        raise HTTPException(status_code=422, detail="At least one line item is required")

    data = {**data, "supplier_invoice_date": _supplier_day(data.get("supplier_invoice_date"), data["bill_date"])}
    registration = _bill_registration(firm_id or "", client_id, data)
    vendor, is_interstate, db = _resolve_vendor_and_interstate(
        firm_id or "", client_id, vendor_id, bulk_cache, registration_state=registration.state_code)

    # Snapshot credit terms onto the bill. The vendor's credit_days is the
    # DEFAULT; an explicit due_date or credit_days on the request overrides
    # it. Mirrors sales_invoices.py's identical snapshot for customers.
    # The supplier's days run from their own invoice, on a bill that came late too (POST-A-964).
    eff_due_date, eff_credit_days = resolve_credit_terms(
        supplier_date.document_day(data) or data["bill_date"], data.get("due_date"), data.get("credit_days"),
        vendor.get("credit_days"),
    )

    dc = _resolve_bill_currency(db, firm_id or "", data, current_user)

    is_reverse_charge = bool(data.get("is_reverse_charge", False))
    computed = _compute_bill_lines_and_totals(
        lines_data, is_interstate, vendor, data["bill_date"], firm_id or "", dc,
        db=(db if not _USE_MOCK else None),
        is_reverse_charge=is_reverse_charge,
        **_own_month_of_a_late_rent_bill(data, vendor, {k: data.get(k) for k in ("rent_month_from", "rent_month_count")}),
        tds_exchange_rate=data.get("tds_exchange_rate"), tds_exchange_rate_date=data.get("tds_exchange_rate_date"),
        printed=data.get("printed"),
        payee_cache=None if bulk_cache is None else bulk_cache.setdefault("payee", {}),
        # In a bulk import the batch keeps the items it has already found, so it costs one read per distinct item.
        owner=ItemOwner(None if _USE_MOCK else db, firm_id or "", client_id,
                        None if bulk_cache is None else bulk_cache.setdefault("owned_items", {}).setdefault(client_id, set())),
    )
    computed_lines    = computed["computed_lines"]
    total_taxable     = computed["taxable_amount_paise"]
    total_cgst        = computed["cgst_paise"]
    total_sgst        = computed["sgst_paise"]
    total_igst        = computed["igst_paise"]
    total_cess        = computed["cess_paise"]
    total_paise       = computed["total_paise"]
    if total_paise <= 0:
        raise HTTPException(status_code=422, detail="Purchase bill total must be positive.")
    total_gst_paise   = computed["total_gst_paise"]
    ineligible_itc_cgst_paise = computed["ineligible_itc_cgst_paise"]
    ineligible_itc_sgst_paise = computed["ineligible_itc_sgst_paise"]
    ineligible_itc_igst_paise = computed["ineligible_itc_igst_paise"]
    ineligible_itc_cess_paise = computed["ineligible_itc_cess_paise"]
    tds_paise         = computed["tds_paise"]
    tds_rate_bps      = computed["tds_rate_bps"]
    tds_section       = computed["tds_section"]
    tds_surcharge_paise = computed["tds_surcharge_paise"]
    tds_cess_paise      = computed["tds_cess_paise"]
    tds_nature_of_income = computed["tds_nature_of_income"]
    tds_basis            = computed["tds_basis"]
    tds_advance_adjusted_paise = computed["tds_advance_adjusted_paise"]
    tds_certificate_no = computed["tds_certificate_no"]
    net_payable_paise = computed["net_payable_paise"]
    rent_cols = {k: computed[k] for k in _COMPUTED_COLUMNS}

    # Currency columns (INR identity leaves them inert). Foreign net payable is
    # the foreign total less TDS expressed in the txn currency at the frozen rate.
    _ccy_cols = _the_bills_own_currency(computed=computed, dc=dc)

    # Validate posting date is not in a locked financial year (migration 020).
    # Memoized per FY within a bulk batch (bulk_cache carries the cache dict)
    # — see validate_posting_date_cached's docstring.
    period_validation_service.validate_posting_date_cached(
        firm_id or "", data["bill_date"],
        bulk_cache.get("locked_fy_cache") if bulk_cache is not None else None,
    )
    # ...and not inside a period whose GSTR-3B has already been filed. The FY
    # lock above is the CA's own switch; this is the portal's. A late March bill
    # booked in June carries ITC the filed March 3B never claimed, and §16(4)
    # says where that credit actually goes: the CURRENT return, not the closed
    # one. The sales side has refused this on create since SALES-15; the
    # purchase side is the half that matters most, because a bill is a CLAIM.
    # A filed GSTR-1 does not shut it out (POST-A-963): that return reports what
    # was sold, and this month's bills are still being entered against GSTR-2B
    # (made available on the 14th) until the GSTR-3B of the 20th.
    # Memoized on its OWN cache, not the FY one above: that key is the FIRM's
    # year, and a filed return is a fact about one client and one month, so a
    # year-keyed entry would report March's filed 3B over an open February.
    if not _USE_MOCK:
        from core.supabase_client import get_supabase
        period_lock_service.assert_open(
            get_supabase(), firm_id or "", client_id, data["bill_date"],
            bulk_cache.get("period_lock_cache") if bulk_cache is not None else None, only_in_gstr3b=True, and_say=_IT_CAN_BE_BOOKED_LATER)
    late_window = _late_credit_window(db, firm_id or "", client_id, data["supplier_invoice_date"], data["bill_date"], credit_paise=_claimable(computed))

    if _USE_MOCK:
        bill_id = str(uuid.uuid4())
        bill = {
            "id":                    bill_id,
            "firm_id":               firm_id,
            "client_id":             client_id,
            "vendor_id":             vendor_id,
            "bill_no":               data.get("bill_no", ""),
            "our_reference":         data.get("our_reference"),
            "bill_date":             data["bill_date"],
            "supplier_invoice_date": data["supplier_invoice_date"],
            "due_date":              eff_due_date,
            "credit_days":           eff_credit_days,
            "is_interstate":         is_interstate,
            "taxable_amount_paise":  total_taxable,
            "cgst_paise":            total_cgst,
            "sgst_paise":            total_sgst,
            "igst_paise":            total_igst,
            "cess_paise":            total_cess,
            "total_paise":           total_paise,
            "total_gst_paise":       total_gst_paise,
            "ineligible_itc_cgst_paise": ineligible_itc_cgst_paise,
            "ineligible_itc_sgst_paise": ineligible_itc_sgst_paise,
            "ineligible_itc_igst_paise": ineligible_itc_igst_paise,
            "ineligible_itc_cess_paise": ineligible_itc_cess_paise,
            "tds_paise":             tds_paise,
            "tds_rate_bps":          tds_rate_bps,
            "tds_section":           tds_section,
            "tds_surcharge_paise":   tds_surcharge_paise,
            "tds_cess_paise":        tds_cess_paise,
            "tds_nature_of_income":  tds_nature_of_income,
            "tds_basis":             tds_basis,
            "tds_advance_adjusted_paise": tds_advance_adjusted_paise,
            "tds_certificate_no": tds_certificate_no,
            **rent_cols,
            "is_reverse_charge":     is_reverse_charge,
            "net_payable_paise":     net_payable_paise,
            "status":                "draft",
            # Provenance, carried THROUGH rather than decided here: the
            # Purchases page badges a bill with `is_ai_extracted` and the
            # extraction blob is what a CA compares the typed figures against.
            # Absent on every ordinary create, which is the column's default.
            "is_ai_extracted":       bool(data.get("is_ai_extracted", False)),
            "ai_extraction_data":    data.get("ai_extraction_data"),
            "notes":                 data.get("notes", ""),
            "document_url":          data.get("document_url"),
            # Rule 37BB paperwork, recorded not filed — see PurchaseBillIn.
            "form_15ca_ack_no":      data.get("form_15ca_ack_no"),
            "form_15ca_filed_on":    data.get("form_15ca_filed_on"),
            "form_15cb_udin":        data.get("form_15cb_udin"),
            "created_at":            datetime.now(timezone.utc).isoformat(),
            **_ccy_cols,
            "lines":                 computed_lines,
        }
        MOCK_PURCHASE_BILLS.append(bill)
        for ln in computed_lines:
            ln["id"]      = str(uuid.uuid4())
            ln["bill_id"] = bill_id
            MOCK_PURCHASE_BILL_LINES.append(ln)
        return bill

    order_id = order_a_bill_is_for(db, firm_id or "", client_id, vendor_id, computed_lines)      # POST-B-210
    bill_payload = {
        "firm_id":               firm_id,
        "client_id":             client_id,
        "vendor_id":             vendor_id,
        "registration_gstin":    registration.stored,
        "bill_no":               data.get("bill_no", ""),
        "our_reference":         data.get("our_reference"),
        # The id it had in the books it is imported from (POST-B-175). No request carries one.
        "source_key":            data.get("source_key"),
        "source_bills":          data.get("source_bills"),
        "bill_date":             data["bill_date"],
        "supplier_invoice_date": data["supplier_invoice_date"],
        "due_date":              eff_due_date,
        "credit_days":           eff_credit_days,
        "is_interstate":         is_interstate,
        "taxable_amount_paise":  total_taxable,
        "cgst_paise":            total_cgst,
        "sgst_paise":            total_sgst,
        "igst_paise":            total_igst,
        "cess_paise":            total_cess,
        "total_paise":           total_paise,
        "total_gst_paise":       total_gst_paise,
        "ineligible_itc_cgst_paise": ineligible_itc_cgst_paise,
        "ineligible_itc_sgst_paise": ineligible_itc_sgst_paise,
        "ineligible_itc_igst_paise": ineligible_itc_igst_paise,
        "ineligible_itc_cess_paise": ineligible_itc_cess_paise,
        "tds_paise":             tds_paise,
        "tds_rate_bps":          tds_rate_bps,
        "tds_section":           tds_section,
        "tds_surcharge_paise":   tds_surcharge_paise,
        "tds_cess_paise":        tds_cess_paise,
        "tds_nature_of_income":  tds_nature_of_income,
        "tds_basis":             tds_basis,
        "tds_advance_adjusted_paise": tds_advance_adjusted_paise,
        "tds_certificate_no": tds_certificate_no,
        **rent_cols,
        "is_reverse_charge":     is_reverse_charge,
        "net_payable_paise":     net_payable_paise,
        "purchase_order_id":     order_id,
        "status":                "draft",
        "is_ai_extracted":       bool(data.get("is_ai_extracted", False)),
        "ai_extraction_data":    data.get("ai_extraction_data"),
        "notes":                 data.get("notes", ""),
        "document_url":          data.get("document_url"),
        # Rule 37BB paperwork, recorded not filed — see PurchaseBillIn.
        "form_15ca_ack_no":      data.get("form_15ca_ack_no"),
        "form_15ca_filed_on":    data.get("form_15ca_filed_on"),
        "form_15cb_udin":        data.get("form_15cb_udin"),
        "created_at":            datetime.now(timezone.utc).isoformat(),
        **_ccy_cols,
    }

    # One supplier invoice, one bill. The unique index of migration 313 is the
    # real guard — it closes the bulk path and the direct PostgREST writes too
    # — but a CA meeting a raw 23505 learns nothing, so the wording happens
    # here. Walking a client with foreign suppliers through a year booked the
    # same invoice twice and got two posted journals and two Form 27Q rows.
    _dup = _duplicate_bill_id(db, bill_payload.get("client_id"),
                              bill_payload.get("vendor_id"),
                              bill_payload.get("bill_no"))
    if _dup:
        raise HTTPException(
            status_code=409,
            detail=_duplicate_bill_message(bill_payload.get("bill_no") or "", _dup))

    # The number is DIFFERENT but the bill may not be (PUR-32). Read before
    # the insert so the new row cannot report itself, and warn rather than
    # refuse — two identical bills from one supplier on one day are lawful.
    # Not in bulk: an import of 400 bills would be 400 extra reads to produce
    # a warning nobody is looking at while a CSV uploads. The exact guard
    # above (and the batch's own pre-fetch) still refuses a true duplicate.
    _near = [] if bulk_cache is not None else _near_duplicates(
        db, bill_payload.get("client_id"), bill_payload.get("vendor_id"),
        bill_no=bill_payload.get("bill_no"),
        bill_date=supplier_date.document_day(bill_payload),
        total_paise=bill_payload.get("total_paise") or 0)

    # Written as the API, after the checks above; the row names its firm and client (the signed-in role holds no write on the header
    # once the grant is taken away, POST-A-335).
    bill_resp = privileged_for(db).table("purchase_bills").insert(bill_payload).execute()
    bill      = bill_resp.data[0] if bill_resp.data else bill_payload
    bill_id   = bill.get("id", str(uuid.uuid4()))

    line_payloads = _bill_lines_to_write(bill_id=bill_id, computed_lines=computed_lines)
    lines_resp = privileged_for(db).table("purchase_bill_lines").insert(line_payloads).execute()
    bill["lines"] = lines_resp.data or computed_lines

    # Per-bill audit/timeline writes — skipped in bulk mode (see the
    # bulk_cache docstring above): bulk_create_purchase_bills writes one
    # summary audit + timeline entry for the whole batch instead of firm_id/
    # client_id-identical rows repeated once per imported bill.
    if bulk_cache is None:
        log_event(
            firm_id or "", "purchase_bill", bill_id,
            "create", actor_id=current_user.get("auth_user_id"),
            actor_email=current_user.get("email"), new_data=bill,
        )
        timeline_service.log(
            client_id, "accounting", "Purchase Bill Created",
            f"Bill {bill.get('bill_no', '')} for {rupee_whole_text(bill.get('total_paise', 0))} created (draft)",
            "info", firm_id=firm_id or "",
            entity_type="purchase_bill", entity_id=bill_id,
            amount_paise=bill.get("total_paise"), actor_id=current_user.get("auth_user_id"),
        )
    # Carried on the bill rather than raised: the CA has just saved it, and the
    # answer to "is this the same bill twice" is a comparison only they can
    # make. Absent (rather than []) in mock mode, where there is nothing to
    # compare against and an empty list would read as "checked, and clean".
    if _near:
        bill["near_duplicates"] = _near
    late = supplier_date.late_note(data["supplier_invoice_date"], data["bill_date"], late_window)
    if late:
        bill["late_note"] = late
    return bill


class _BulkPurchaseBillsIn(BaseModel):
    bills: list[dict]
    #: The file's rates are the price of one unit INCLUDING GST (POST-A-587 (3)). Off unless the importer says so, so every
    #: existing file reads exactly as before.
    rates_include_gst: bool = False


@router.post("/bulk")
def bulk_create_purchase_bills(
    payload: _BulkPurchaseBillsIn,
    current_user: dict = Depends(rbac("accounting", "write")),
):
    """Create many purchase bills in ONE request.

    The CSV importer used to fire one POST /api/purchase-bills/ per bill — for
    a 100-row import that's 100 sequential network round-trips, and it
    multiplies badly when many firms import concurrently. This endpoint loops
    the exact same _create_purchase_bill_core logic server-side (no behavior
    change, no duplicated GST/TDS business rules), collapsing N round-trips
    to roughly 1 for the WHOLE batch: the vendor and client rows are
    pre-fetched ONCE here (bulk_cache), mirroring bulk_create_invoices —
    without it, every bill re-fetches the SAME vendor/client rows a bulk
    import naturally repeats many times (several bills per vendor). A bad
    row is reported per-item and does not abort the rest of the batch —
    matches the existing CSV-import UX (partial success with a per-row
    error list).
    """
    _assert_batch_scope(current_user, [r.get("client_id") if isinstance(r, dict) else None for r in payload.bills])
    items = payload.bills
    created: list[dict] = []
    errors: list[dict] = []
    firm_id = current_user.get("firm_id")

    parsed: list[tuple[int, str, PurchaseBillIn]] = []
    # Each rate worked back to the rate before GST by the editors' own rule, before the row is read, when the file's rates
    # include GST (POST-A-587); otherwise every row passes through as before. Read with a default, so a caller that builds
    # its own payload object and says nothing (a direct call) means before GST.
    rows, errors, notes = inclusive_price.prepare_imported_rows(
        items, rates_include_gst=getattr(payload, "rates_include_gst", False), number_key="bill_no", label_word="Bill")
    for i, bill_no, raw in rows:
        try:
            parsed.append((i, bill_no, PurchaseBillIn(**raw)))
        except PydanticValidationError as e:
            errors.append({"index": i, "bill_no": bill_no, "error": validation_sentence(e, "Invalid bill data")})

    # ── Duplicate guard (financial-record integrity) ────────────────────────
    # A large CSV import can legitimately take long enough that the browser's
    # own fetch times out or drops the connection while the backend is still
    # (or has already finished) writing the batch — CsvImportModal.handleImport
    # tells the user their rows "may have already been created" for exactly
    # this reason. Without a check here, retrying/re-uploading the same file
    # silently doubles (or triples) every bill: same vendor, same bill_no, same
    # amounts, each with its own status and, once received, its own posted
    # journal — double-counted purchases and input GST credit. Mirrors the
    # existing GSTIN/PAN dedup guard on Customers bulk-create (routers/
    # customers.py bulk_create_customers): one pre-fetch of existing
    # (client_id, vendor_id, bill_no) keys, checked before insert, duplicates
    # reported back as `skipped` instead of silently re-created.
    existing_keys: set[tuple[str, str, str]] = set()
    if parsed and not _USE_MOCK:
        from core.supabase_client import get_supabase
        db = get_supabase()
        client_ids_for_dedup = list({p[2].client_id for p in parsed})
        CHUNK = 200
        for i in range(0, len(client_ids_for_dedup), CHUNK):
            chunk = client_ids_for_dedup[i:i + CHUNK]
            # neq("status","cancelled") added to agree with migration 313's
            # index: cancelling is a credit undone, so a CA who cancels INV-001
            # because the amount was wrong and re-uploads it corrected is doing
            # the right thing. Without this the corrected row was reported as a
            # duplicate and silently SKIPPED — the guard refusing the fix.
            resp = (db.table("purchase_bills").select("client_id, vendor_id, bill_no")
                    .eq("firm_id", firm_id).in_("client_id", chunk)
                    .neq("status", "cancelled").is_("deleted_at", None).execute())
            for r in (resp.data or []):
                existing_keys.add((r.get("client_id"), r.get("vendor_id"), (r.get("bill_no") or "").strip().lower()))

    skipped: list[dict] = []
    deduped: list[tuple[int, str, PurchaseBillIn]] = []
    for i, bill_no, data in parsed:
        key = (data.client_id, data.vendor_id, (bill_no or "").strip().lower())
        if bill_no and key in existing_keys:
            skipped.append({"index": i, "bill_no": bill_no, "reason": "A bill with this vendor and bill number already exists"})
            continue
        existing_keys.add(key)  # also catches the same bill_no repeated within this same batch
        deduped.append((i, bill_no, data))
    parsed = deduped

    vendors_by_id: dict = {}
    client_gstin_by_id: dict = {}
    if parsed and not _USE_MOCK:
        from core.supabase_client import get_supabase
        db = get_supabase()
        vendor_ids = list({p[2].vendor_id for p in parsed})
        client_ids = list({p[2].client_id for p in parsed})
        CHUNK = 200  # stay well under any PostgREST IN-list/URL-length limit
        for i in range(0, len(vendor_ids), CHUNK):
            chunk = vendor_ids[i:i + CHUNK]
            # Scoped by client_id (not just firm_id) so a batch row can never
            # resolve a vendor belonging to a DIFFERENT client of the same
            # firm — keyed by (client_id, vendor_id), the same compound key
            # _create_purchase_bill_core now requires for the single-bill path.
            resp = (db.table("vendors").select("*")
                    .eq("firm_id", firm_id).in_("id", chunk).in_("client_id", client_ids).execute())
            for r in (resp.data or []):
                vendors_by_id[(r["client_id"], r["id"])] = r
        for i in range(0, len(client_ids), CHUNK):
            chunk = client_ids[i:i + CHUNK]
            # BOTH columns — the bulk path resolves the client's state through
            # the same `supplier_state_code` chain the single path does, and a
            # narrow projection here would make its second link a silent no-op
            # for imported bills only.
            resp = db.table("clients").select("id, gstin, state_code").eq("firm_id", firm_id).in_("id", chunk).execute()
            for r in (resp.data or []):
                client_gstin_by_id[r["id"]] = {"gstin": r.get("gstin"),
                                               "state_code": r.get("state_code")}

    # Locked-FY status is firm-wide and cannot change mid-request — shared and
    # mutated across the whole loop (see validate_posting_date_cached) so a
    # batch spanning 2 financial years costs 2 RPC calls, not one per bill.
    locked_fy_cache: dict = {}
    # The client lock is the same question at a finer grain — one answer per
    # (client, date) rather than per FY, since a filed GSTR-3B closes a month.
    period_lock_cache: dict = {}
    # The items each client's catalogue has already been found to hold, shared across the loop (POST-A-246): a batch costs
    # one read per distinct item, not one per bill.
    owned_items: dict = {}
    # The supplier records holding each PAN (POST-A-444), read once per PAN for the batch and not once per bill.
    payee: dict = {}

    for i, bill_no, data in parsed:
        try:
            bulk_cache = None
            if not _USE_MOCK:
                bulk_cache = {
                    "vendor": vendors_by_id.get((data.client_id, data.vendor_id)),
                    "client_gstin": (client_gstin_by_id.get(data.client_id) or {}).get("gstin"),
                    "client_state_code": (client_gstin_by_id.get(data.client_id) or {}).get("state_code"),
                    "locked_fy_cache": locked_fy_cache,
                    "period_lock_cache": period_lock_cache,
                    "owned_items": owned_items,
                    "payee": payee,
                }
            bill = _create_purchase_bill_core(data.model_dump(), current_user, bulk_cache=bulk_cache)
            created.append(bill)
        except HTTPException as e:
            errors.append({"index": i, "bill_no": bill_no, "error": e.detail})
        except Exception as e:
            log_door_failure(_logger, e, "bulk_create_purchase_bills item %d failed", i)
            errors.append({"index": i, "bill_no": bill_no,
                           "error": document_failure_detail(e, action="create this bill")})

    # One summary audit + timeline entry for the whole batch instead of one
    # per bill (skipped inside _create_purchase_bill_core for bulk_cache
    # calls — see its docstring): a bulk import's real audit-trail question
    # is "who imported N bills and when", not N near-identical entries.
    if created:
        log_event(
            firm_id or "", "purchase_bill", "bulk_import", "create",
            actor_id=current_user.get("auth_user_id"), actor_email=current_user.get("email"),
            new_data={"count": len(created), "bill_nos": [c.get("bill_no") for c in created][:100]},
        )
        by_client: dict[str, list[dict]] = {}
        for c in created:
            by_client.setdefault(c.get("client_id", ""), []).append(c)
        for cid, bills in by_client.items():
            if not cid:
                continue
            total = sum(b.get("total_paise", 0) for b in bills)
            timeline_service.log(
                cid, "accounting", "Purchase Bills Imported",
                f"{len(bills)} bill(s) imported via bulk upload, totaling {rupee_whole_text(total)}.",
                "info", firm_id=firm_id or "",
                entity_type="purchase_bill", amount_paise=total,
                actor_id=current_user.get("auth_user_id"),
            )
    return api_response(True, {"created": created, "errors": errors, "skipped": skipped, "notes": notes})


@router.get("/{bill_id}", responses=answers(PurchaseBillDetail))
def get_purchase_bill(
    bill_id: str,
    current_user: dict = Depends(rbac("accounting", "read")),
):
    """Get a purchase bill with line items."""
    _assert_bill_scope(current_user, bill_id)
    try:
        if _USE_MOCK:
            bill = next((b for b in MOCK_PURCHASE_BILLS if b["id"] == bill_id and not b.get("deleted_at")), None)
            if not bill:
                raise HTTPException(status_code=404, detail=f"Purchase bill {bill_id} not found")
            bill["lines"] = [ln for ln in MOCK_PURCHASE_BILL_LINES if ln.get("bill_id") == bill_id]
            bill["cess_notice"] = cess_in_force.for_document(supplier_date.document_day(bill), bill["lines"], cess_in_force.PURCHASE)
            return api_response(True, bill)

        from core.supabase_client import get_supabase
        db = get_supabase()
        resp = db.table("purchase_bills").select("*").eq("id", bill_id).eq("firm_id", current_user.get("firm_id")).is_("deleted_at", None).limit(1).execute()
        if not resp.data:
            raise HTTPException(status_code=404, detail=f"Purchase bill {bill_id} not found")
        bill = resp.data[0]
        lines_resp = db.table("purchase_bill_lines").select("*").eq("bill_id", bill_id).order("sort_order").execute()
        bill["lines"] = lines_resp.data or []
        bill["cess_notice"] = cess_in_force.for_document(supplier_date.document_day(bill), bill["lines"], cess_in_force.PURCHASE)
        return api_response(True, with_its_own_decimals(db, bill))
    except HTTPException:
        raise
    except Exception as e:
        log_door_failure(_logger, e, "get_purchase_bill")
        raise HTTPException(status_code=document_failure_status(e), detail=document_failure_detail(e, action="read the purchase bill")) from e


@router.get("/{bill_id}/document-url")
def get_purchase_bill_document_url(
    bill_id: str,
    current_user: dict = Depends(rbac("accounting", "read")),
):
    """Mint a fresh signed URL for the bill's attached original invoice.
    document_url on the bill is a private-bucket storage PATH, not a
    browser-openable URL — signed URLs expire, so one is generated on
    demand here rather than stored (mirrors routers/client_documents.py's
    get_download_url). 404 when no document is attached."""
    _assert_bill_scope(current_user, bill_id)
    try:
        if _USE_MOCK:
            bill = next((b for b in MOCK_PURCHASE_BILLS if b["id"] == bill_id), None)
            if not bill:
                raise HTTPException(status_code=404, detail=f"Purchase bill {bill_id} not found")
            if not bill.get("document_url"):
                raise HTTPException(status_code=404, detail="No document attached to this bill")
            return api_response(True, {"url": bill["document_url"]})

        from core.supabase_client import get_supabase
        db = get_supabase()
        resp = db.table("purchase_bills").select("document_url, client_id").eq("id", bill_id).eq("firm_id", current_user.get("firm_id")).limit(1).execute()
        if not resp.data:
            raise HTTPException(status_code=404, detail=f"Purchase bill {bill_id} not found")
        path = resp.data[0].get("document_url")
        if not path:
            raise HTTPException(status_code=404, detail="No document attached to this bill")
        # Signed by the server, and only for a key under this bill's own firm and client folder: the column is writable over
        # PostgREST by an Executive, so a row can be made to name somebody else's object, and that one is a fixed 404.
        try:
            signed = storage_folder("Documents", current_user.get("firm_id"), resp.data[0].get("client_id")).create_signed_url(path, 3600)
        except StoragePathRefused as refused:
            raise HTTPException(status_code=404, detail="No document attached to this bill") from refused
        url = signed.get("signedURL") if isinstance(signed, dict) else None
        if not url:
            raise HTTPException(status_code=502, detail="Unable to generate a download link. Please try again.")
        # Who opened which document is kept (POST-B-008): recorded before the link leaves, or the link is not given.
        personal_data_access.record(current_user, kind="document", what="the purchase bill's attached document",
                                    route="/api/purchase-bills/{bill_id}/document-url", client_id=resp.data[0].get("client_id"),
                                    record_type="purchase_bill", record_id=bill_id)
        return api_response(True, {"url": url})
    except HTTPException:
        raise
    except Exception as e:
        log_door_failure(_logger, e, "get_purchase_bill_document_url")
        raise HTTPException(status_code=document_failure_status(e), detail=document_failure_detail(e, action="open the bill's document")) from e


# Human-readable phrasing for statuses that block deletion.
_BILL_DELETE_BLOCKED = {
    "received":         "a received",
    "partially_paid":   "a partially-paid",
    "paid":             "a paid",
    "cancelled":        "a cancelled",
}


@router.delete("/{bill_id}")
def delete_purchase_bill(
    bill_id: str,
    current_user: dict = Depends(rbac("accounting", "write")),
):
    """Hard-delete a DRAFT purchase bill. Mirrors sales_invoices.py's
    delete_invoice exactly.

    Only drafts may be deleted. Received / partially-paid / paid / cancelled
    bills are protected — they have a posted journal (and, for received
    bills, possible ITC/inventory effects) and must never be removed. A
    draft never appears in any accounting report or ITC computation, so
    removing it has zero effect on the Trial Balance / P&L / Balance Sheet.
    The row is genuinely removed (not soft-deleted): the create/delete
    audit_log events already capture the full document and a status summary
    respectively, independent of whether the row itself still exists.
    """
    _assert_bill_scope(current_user, bill_id)
    try:
        if _USE_MOCK:
            for i, b in enumerate(MOCK_PURCHASE_BILLS):
                if b["id"] == bill_id:
                    st = b.get("status")
                    if st != "draft":
                        raise HTTPException(
                            status_code=422,
                            detail=f"Cannot delete {_BILL_DELETE_BLOCKED.get(st, st)} bill — only drafts can be deleted",
                        )
                    MOCK_PURCHASE_BILLS.pop(i)
                    return api_response(True, {"id": bill_id, "deleted": True})
            raise HTTPException(status_code=404, detail=f"Purchase bill {bill_id} not found")

        from core.supabase_client import get_supabase
        db = get_supabase()
        resp = (
            db.table("purchase_bills").select("*")
            .eq("id", bill_id).eq("firm_id", current_user.get("firm_id")).is_("deleted_at", None).limit(1).execute()
        )
        if not resp.data:
            raise HTTPException(status_code=404, detail=f"Purchase bill {bill_id} not found")
        bill = resp.data[0]
        st = bill.get("status")
        if st != "draft":
            raise HTTPException(
                status_code=422,
                detail=f"Cannot delete {_BILL_DELETE_BLOCKED.get(st, st)} bill — only drafts can be deleted",
            )

        # Hard delete — draft-only, so purchase_bill_lines cascades automatically
        # (FK ON DELETE CASCADE) and nothing else can reference a still-draft
        # bill (debit notes / purchase credit notes / payments only attach to
        # received bills). The audit_log 'delete' event below (and the 'create'
        # event's full snapshot, logged when the bill was made) survive
        # independently — audit_log.entity_id is a bare text column, not an FK.
        privileged_for(db).table("purchase_bills").delete().eq("id", bill_id).eq("firm_id", current_user.get("firm_id")).eq("client_id", bill.get("client_id")).execute()

        log_event(
            current_user.get("firm_id", ""), "purchase_bill", bill_id,
            "delete", actor_id=current_user.get("auth_user_id"),
            actor_email=current_user.get("email"),
            old_data={
                "bill_no":     bill.get("bill_no"),
                "status":      st,
                "total_paise": bill.get("total_paise"),
            },
        )
        return api_response(True, {"id": bill_id, "deleted": True})
    except HTTPException:
        raise
    except Exception as e:
        log_door_failure(_logger, e, "delete_purchase_bill")
        raise HTTPException(status_code=document_failure_status(e), detail=document_failure_detail(e, action="delete the purchase bill")) from e


# Once a bill is received, only these fields may still change — mirrors the
# same rule on sales invoices (routers/sales_invoices.py:_SOFT_UPDATE_FIELDS).
# line_units is handled separately, always allowed regardless of status.
# The last three are the Form 15CA / 15CB references, and they are here for the
# same reason the shipping bill is on a sales invoice: they come into existence
# AFTER the document. Form 15CB's UDIN is generated when the CA signs the
# certificate; Form 15CA's acknowledgement number only exists once the
# declaration has been filed on the income-tax portal; the remittance itself
# follows the bill. None of the three is a particular of the supplier's
# invoice — they are this client's own compliance references for the payment —
# so CGST s.34 is untouched.
_SOFT_BILL_UPDATE_FIELDS = {"notes", "due_date", "credit_days", "our_reference",
                            "document_url", "form_15ca_ack_no",
                            "form_15ca_filed_on", "form_15cb_udin"}


def _refuse_a_reverse_charge_change_that_leaves_the_total_behind(data: dict, row: dict) -> None:
    """What a bill owes its supplier depends on the reverse-charge flag (CGST s.9(3)/(4): the supplier charged no tax, so the total is
    the taxable value alone), and the total is worked out from the lines. A draft edited to change the flag WITHOUT its lines would
    keep the old total under the new flag, and the issue-time check (`domain/accounting/draft_integrity`) would refuse it with advice
    to save again; say so here, where the cause is."""
    if "lines" not in data and data.get("is_reverse_charge") is not None \
            and bool(data["is_reverse_charge"]) != bool(row.get("is_reverse_charge")):
        raise HTTPException(
            status_code=422,
            detail=("Changing reverse charge changes what the supplier is owed, so send the bill's lines with it and the "
                    "totals are worked out again."))


def _reject_an_edit_the_bill_cannot_take(status: str, data: dict, row: dict, *, db=None, firm_id: str = "") -> None:
    """The refusals an edit of an existing bill can meet before it is applied, as one call (the route sits at the lint ratchet's
    statement baseline): a received bill's locked fields, a draft's reverse-charge change without its lines, and (with the database in
    hand) the registration a draft is moved to (`_registration_on_a_draft_bill_edit`, POST-B-091)."""
    if status != "draft":
        _reject_locked_bill_fields(data)
    else:
        _refuse_a_reverse_charge_change_that_leaves_the_total_behind(data, row)
        if "lines" not in data and "printed" in data:
            raise HTTPException(status_code=422, detail="The tax and the total as printed are checked against the bill's lines, so send the lines with them.")
        if "lines" not in data and ("rent_month_from" in data or "rent_month_count" in data):
            raise HTTPException(status_code=422, detail=(
                "Changing the months a bill's rent is for changes its TDS (s.194-I is tested on each month's rent), so send the bill's "
                "lines with it and the TDS is worked out again."))
        if "lines" not in data and ("tds_exchange_rate" in data or "tds_exchange_rate_date" in data
                                    or (data.get("bill_date") and str(row.get("tds_exchange_rate_date") or "")[:10] > data["bill_date"])):
            raise HTTPException(status_code=422, detail=(
                "Changing the exchange rate the TDS is worked at changes the TDS, so send the bill's lines with it and it is worked out again."))
        _supplier_day_after_the_edit(data, row)
        if "lines" not in data:
            _late_credit_after_the_edit(db, firm_id, row, data, row)
    if db is not None:
        _registration_on_a_draft_bill_edit(db, firm_id, row, data)


def _registration_on_a_draft_bill_edit(db, firm_id: str, row: dict, data: dict) -> None:
    """The registration a draft bill is received under, on an edit (POST-B-091). Asked only when the edit names one, or moves the
    date of a draft under an additional one. A received bill never reaches here with one: it is refused as locked content.

    Another registration is another state the bill is received in, so whether it is inter-State changes, and with it the tax on every
    line: the lines must come with the change, and inter-State is worked out again from the supplier's state and the new one, by the
    rule the create path uses (`_resolve_vendor_and_interstate`)."""
    sent = "registration_gstin" in data
    if not sent and not ((data.get("bill_date") or "supplier_invoice_date" in data) and row.get("registration_gstin")):
        return
    chosen = data.get("registration_gstin") if sent else row.get("registration_gstin")
    reg = document_registration.choose(db, firm_id, row["client_id"], chosen, on=str(supplier_date.document_day({**row, **data})), receiving=True)
    if not sent:
        return
    if reg.stored == (row.get("registration_gstin") or None):
        data.pop("registration_gstin")
        return
    if "lines" not in data:
        raise HTTPException(
            status_code=422,
            detail=("Choosing another registration changes the state the bill is received in, and with it the tax on every line, "
                    "so send the lines with it and the tax is worked out again."))
    data["registration_gstin"] = reg.stored
    vendor = (db.table("vendors").select("state_code, gstin").eq("id", row.get("vendor_id")).eq("firm_id", firm_id)
              .eq("client_id", row.get("client_id")).limit(1).execute().data or [{}])[0]
    vendor_state = vendor.get("state_code") or _get_state_code_from_gstin(vendor.get("gstin")) or ""
    recipient = reg.state_code
    if recipient is None:
        client = (db.table("clients").select("gstin, state_code").eq("id", row.get("client_id")).eq("firm_id", firm_id)
                  .limit(1).execute().data or [{}])[0]
        recipient = _pos.supplier_state_code(client) or ""
    data["is_interstate"] = bool(vendor_state and recipient and vendor_state != recipient)


def _reject_locked_bill_fields(data: dict) -> None:
    """bill_no/bill_date/lines/is_inter_state are locked once a bill is
    received — a correction to any of those needs a Debit Note instead of a
    silent edit (CGST Act §34, same principle as the sales-invoice side)."""
    locked = sorted(set(data.keys()) - _SOFT_BILL_UPDATE_FIELDS)
    if locked:
        raise HTTPException(
            status_code=422,
            detail=(
                f"Cannot change {', '.join(locked)} on a received bill — only "
                "our reference, notes, payment terms, due date and the attached "
                "invoice can still be edited. Issue a Debit Note to correct "
                "anything else (CGST Act §34)."
            ),
        )


def _correct_mock_lines(bill_id: str, line_units: Optional[dict], line_untaxed_kinds: Optional[dict]) -> None:
    """The two corrections a bill's lines take at any status, in mock mode: the unit, and why a 0% line bears no GST."""
    for ln in MOCK_PURCHASE_BILL_LINES:
        if ln.get("bill_id") != bill_id:
            continue
        if line_units and ln.get("id") in line_units:
            ln["unit"] = unit_recorded(line_units[ln["id"]])
        if line_untaxed_kinds and ln.get("id") in line_untaxed_kinds:
            ln["untaxed_kind"] = line_untaxed_kinds[ln["id"]] or None


@router.patch("/{bill_id}")
def update_purchase_bill(
    bill_id: str,
    data: PurchaseBillUpdateIn,
    current_user: dict = Depends(rbac("accounting", "write")),
):
    """Update a purchase bill. DRAFT: full edit. RECEIVED/PARTIALLY_PAID/
    PAID: only our_reference, notes, due_date and line_units may change —
    see _reject_locked_bill_fields. CANCELLED: cannot be updated at all."""
    _assert_bill_scope(current_user, bill_id)
    try:
        # Our reference or a note SENT AS NULL is cleared (POST-A-399); every other null still reads as "not sent": the due date and the credit days, and the bill
        # number, the attached copy of the supplier's invoice and the Form 15CA / 15CB references, which are the evidence of the bill.
        data = patch_dict(data)
        # The request model field is is_inter_state; the DB column is
        # is_interstate — same mapping sales_invoices.py's update_invoice
        # applies (without it, sending this field 400s: no such column).
        if "is_inter_state" in data:
            data["is_interstate"] = data.pop("is_inter_state")
        # Always allowed regardless of status — unit alone never touches
        # rate/quantity/amount/GST.
        line_units = data.pop("line_units", None)
        line_untaxed_kinds = data.pop("line_untaxed_kinds", None)

        if _USE_MOCK:
            for i, b in enumerate(MOCK_PURCHASE_BILLS):
                if b["id"] == bill_id:
                    status = b.get("status")
                    if status == "cancelled":
                        raise HTTPException(status_code=422, detail="Cancelled bills cannot be updated")
                    _reject_an_edit_the_bill_cannot_take(status, data, b)
                    if data.get("credit_days") is not None or data.get("due_date"):
                        base_date = supplier_date.document_day({**b, **data})
                        apply_credit_days_due_date(data, base_date)
                        apply_due_date_credit_days(data, base_date)
                    _correct_mock_lines(bill_id, line_units, line_untaxed_kinds)
                    if "lines" in data:
                        # Draft-only (guarded above via _reject_locked_bill_fields —
                        # "lines" isn't in _SOFT_BILL_UPDATE_FIELDS, so this branch is
                        # unreachable for a non-draft bill). Recompute GST + TDS with
                        # the exact same engine create uses (_compute_bill_lines_and_totals)
                        # so an edited draft can never diverge from a freshly-created one.
                        lines_data = data.pop("lines")
                        if not lines_data:
                            raise HTTPException(status_code=422, detail="At least one line item is required")
                        from routers.vendors import MOCK_VENDORS
                        vendor = next((v for v in MOCK_VENDORS if v.get("id") == b.get("vendor_id")), None) or {}
                        is_interstate = data.get("is_interstate", b.get("is_interstate", False))
                        from domain.currency.document_currency import identity_currency
                        bill_date_for_calc = data.get("bill_date") or b.get("bill_date")
                        dc = identity_currency(bill_date_for_calc)
                        computed = _compute_bill_lines_and_totals(
                            lines_data, is_interstate, vendor, bill_date_for_calc,
                            current_user.get("firm_id") or "", dc, db=None, exclude_bill_id=bill_id,
                            is_reverse_charge=bool(data.get("is_reverse_charge", b.get("is_reverse_charge"))),
                            owner=None,   # mock mode has no catalogue to read
                            **_own_month_of_a_late_rent_bill({**b, **data}, vendor, _rent_months_after_the_edit(data, b)), **_tds_rate_after_the_edit(data, b),
                        )
                        MOCK_PURCHASE_BILL_LINES[:] = [ln for ln in MOCK_PURCHASE_BILL_LINES if ln.get("bill_id") != bill_id]
                        for ln in computed["computed_lines"]:
                            MOCK_PURCHASE_BILL_LINES.append({**ln, "id": str(uuid.uuid4()), "bill_id": bill_id})
                        data.update({
                            "taxable_amount_paise": computed["taxable_amount_paise"],
                            "cgst_paise":            computed["cgst_paise"],
                            "sgst_paise":            computed["sgst_paise"],
                            "igst_paise":            computed["igst_paise"],
                            "cess_paise":            computed["cess_paise"],
                            "total_paise":           computed["total_paise"],
                            "total_gst_paise":       computed["total_gst_paise"],
                            "ineligible_itc_cgst_paise": computed["ineligible_itc_cgst_paise"],
                            "ineligible_itc_sgst_paise": computed["ineligible_itc_sgst_paise"],
                            "ineligible_itc_igst_paise": computed["ineligible_itc_igst_paise"],
                            "ineligible_itc_cess_paise": computed["ineligible_itc_cess_paise"],
                            "tds_paise":             computed["tds_paise"],
                            "tds_rate_bps":          computed["tds_rate_bps"],
                            "tds_section":           computed["tds_section"],
                            "tds_surcharge_paise":   computed["tds_surcharge_paise"],
                            "tds_cess_paise":        computed["tds_cess_paise"],
                            "tds_nature_of_income":  computed["tds_nature_of_income"],
                            "tds_basis":             computed["tds_basis"],
                            "tds_advance_adjusted_paise": computed["tds_advance_adjusted_paise"],
                            "tds_certificate_no": computed["tds_certificate_no"],
                            **{k: computed[k] for k in _COMPUTED_COLUMNS},
                            "net_payable_paise":     computed["net_payable_paise"],
                            "txn_taxable":           computed["txn_taxable"],
                            "txn_total_gst":         computed["txn_total_gst"],
                            "txn_total":             computed["txn_total"],
                            "txn_net_payable":       computed["txn_net_payable"],
                        })
                    MOCK_PURCHASE_BILLS[i] = {**b, **data, "updated_at": datetime.now(timezone.utc).isoformat()}
                    return api_response(True, MOCK_PURCHASE_BILLS[i])
            raise HTTPException(status_code=404, detail=f"Purchase bill {bill_id} not found")

        from core.supabase_client import get_supabase
        db = get_supabase()
        # Tenant isolation (OOS-5): firm-scope the guard read and the write so a
        # foreign-firm bill id cannot be read or mutated under service-role.
        # select("*") — a "lines" edit needs vendor_id/is_interstate/currency
        # columns off this same row, not just status/bill_date.
        resp = db.table("purchase_bills").select("*").eq("id", bill_id).eq("firm_id", current_user.get("firm_id")).limit(1).execute()
        if not resp.data:
            raise HTTPException(status_code=404, detail=f"Purchase bill {bill_id} not found")
        bill_row = resp.data[0]
        status = bill_row["status"]
        if status == "cancelled":
            raise HTTPException(status_code=422, detail="Cancelled bills cannot be updated")
        _reject_an_edit_the_bill_cannot_take(status, data, bill_row, db=db, firm_id=current_user.get("firm_id") or "")
        firm_id = current_user.get("firm_id") or ""
        existing_date = bill_row.get("bill_date")
        _client_id = bill_row.get("client_id")
        _assert_the_edited_days_are_open(db, firm_id, bill_row, data)

        # Keep due_date and credit_days in sync whichever one was edited
        # directly (credit_days -> due_date, or due_date -> credit_days), so
        # the derived "Terms" label never goes stale relative to the actual
        # due date. Mirrors sales_invoices.py's identical update-time sync.
        _keep_the_terms_in_step(data, bill_row)

        # Per-line unit correction — safe on any non-cancelled status since
        # unit never affects rate/quantity/amount/GST.
        # (`bill_id` was read under the firm above, and a line is confined to it.) Each unit that changed is recorded with the one it
        # replaced (POST-A-424): a unit-only save used to leave nothing at all.
        draft_document_lines.set_line_units(db, "purchase_bill", bill_id, current_user.get("firm_id") or "", line_units, edited_by=current_user)
        # Why a 0% line bears no GST (POST-A-059): allowed at any status for the same reason, and recorded the same way.
        draft_document_lines.set_line_untaxed_kinds(db, bill_id, current_user.get("firm_id") or "", line_untaxed_kinds, edited_by=current_user)

        if "lines" in data:
            # Draft-only (guarded above via _reject_locked_bill_fields — "lines"
            # isn't in _SOFT_BILL_UPDATE_FIELDS, so this branch is unreachable
            # for a non-draft bill). Recompute GST + TDS with the exact same
            # engine create uses (_compute_bill_lines_and_totals) so an edited
            # draft can never diverge from a freshly-created one.
            lines_data = data.pop("lines")
            if not lines_data:
                raise HTTPException(status_code=422, detail="At least one line item is required")
            v_resp = (db.table("vendors").select("*")
                      .eq("id", bill_row.get("vendor_id")).eq("firm_id", firm_id)
                      .eq("client_id", bill_row.get("client_id")).limit(1).execute())
            if not v_resp.data:
                raise HTTPException(status_code=404, detail="Vendor not found")
            vendor = v_resp.data[0]
            is_interstate = data.get("is_interstate", bill_row.get("is_interstate", False))
            from domain.currency.document_currency import document_currency_from_row
            dc = document_currency_from_row(db, bill_row)
            computed = _compute_bill_lines_and_totals(
                lines_data, is_interstate, vendor, data.get("bill_date") or existing_date,
                firm_id, dc, db=db, exclude_bill_id=bill_id,
                # The flag the bill will HAVE after this edit, not the one it had: a draft edited to reverse charge and saved with
                # its lines was totalled as if the supplier still charged the tax (POST-A-335, found by the issue-time check).
                is_reverse_charge=bool(data.get("is_reverse_charge", bill_row.get("is_reverse_charge"))),
                owner=ItemOwner(db, firm_id or "", bill_row.get("client_id") or ""),
                **_own_month_of_a_late_rent_bill({**bill_row, **data}, vendor, _rent_months_after_the_edit(data, bill_row)), **_tds_rate_after_the_edit(data, bill_row),
                printed=data.pop("printed", None),
            )
            _what_the_new_lines_may_claim_and_bill(db, firm_id, bill_row, data, computed)
            line_payloads = [
                {
                    "bill_id":               bill_id,
                    "description":           ln["description"],
                    "hsn_sac":               ln["hsn_sac"],
                    "expense_account_id":    ln.get("expense_account_id"),
                    "quantity":              ln["quantity"],
                    "unit":                  unit_recorded(ln.get("unit")),
                    "rate_paise":            ln["rate_paise"],
                    "gst_rate_bps":          ln["gst_rate_bps"],
                    "taxable_amount_paise":  ln["taxable_amount_paise"],
                    "cgst_paise":            ln["cgst_paise"],
                    "sgst_paise":            ln["sgst_paise"],
                    "igst_paise":            ln["igst_paise"],
                    "cess_rate_bps":         ln["cess_rate_bps"],
                    "cess_specific_paise_per_unit": ln["cess_specific_paise_per_unit"],
                    "cess_paise":            ln["cess_paise"],
                    "line_total_paise":      ln["line_total_paise"],
                    "service_catalogue_id":  ln.get("service_catalogue_id"),
                    "itc_eligible":          ln.get("itc_eligible", True),
                    "blocked_credit_reason": ln.get("blocked_credit_reason"),
                    "untaxed_kind":          ln.get("untaxed_kind"),
                    "purchase_order_line_id": ln.get("purchase_order_line_id"),
                    "cost_centre_id": ln.get("cost_centre_id"),
                }
                for ln in computed["computed_lines"]
            ]
            # One transaction, header locked first, refused if the bill was issued meanwhile (POST-A-332).
            draft_document_lines.replace_draft_lines(db, "purchase_bill", bill_id, firm_id, line_payloads, edited_by=current_user)
            data.update({
                "taxable_amount_paise": computed["taxable_amount_paise"],
                "cgst_paise":            computed["cgst_paise"],
                "sgst_paise":            computed["sgst_paise"],
                "igst_paise":            computed["igst_paise"],
                "cess_paise":            computed["cess_paise"],
                "total_paise":           computed["total_paise"],
                "total_gst_paise":       computed["total_gst_paise"],
                "ineligible_itc_cgst_paise": computed["ineligible_itc_cgst_paise"],
                "ineligible_itc_sgst_paise": computed["ineligible_itc_sgst_paise"],
                "ineligible_itc_igst_paise": computed["ineligible_itc_igst_paise"],
                "ineligible_itc_cess_paise": computed["ineligible_itc_cess_paise"],
                "tds_paise":             computed["tds_paise"],
                "tds_rate_bps":          computed["tds_rate_bps"],
                "tds_section":           computed["tds_section"],
                "tds_surcharge_paise":   computed["tds_surcharge_paise"],
                "tds_cess_paise":        computed["tds_cess_paise"],
                "tds_nature_of_income":  computed["tds_nature_of_income"],
                "tds_basis":             computed["tds_basis"],
                "tds_advance_adjusted_paise": computed["tds_advance_adjusted_paise"],
                "tds_certificate_no": computed["tds_certificate_no"],
                **{k: computed[k] for k in _COMPUTED_COLUMNS},
                "net_payable_paise":     computed["net_payable_paise"],
                "txn_taxable":           computed["txn_taxable"],
                "txn_total_gst":         computed["txn_total_gst"],
                "txn_total":             computed["txn_total"],
                "txn_net_payable":       computed["txn_net_payable"],
            })

        data["updated_at"] = datetime.now(timezone.utc).isoformat()
        upd = (privileged_for(db).table("purchase_bills").update(data)
               .eq("id", bill_id).eq("firm_id", current_user.get("firm_id")).eq("client_id", _client_id).execute())
        updated = upd.data[0] if upd.data else data
        # WHAT THE EDIT REPLACED IS RECORDED (POST-A-424), as the invoice's is: by the application whatever the database captures, and
        # not for an UPDATE that matched no row.
        log_document_edit(
            current_user.get("firm_id", ""), "purchase_bill", bill_id, bill_row, data,
            actor_id=current_user.get("auth_user_id"), actor_email=current_user.get("email"), updated=updated, matched=bool(upd.data),
        )
        return api_response(True, updated)
    except HTTPException:
        raise
    except Exception as e:
        raise unexpected_failure(document_failure_detail(e, action="save the purchase bill"), e, logger=_logger, where="update_purchase_bill", status=document_failure_status(e)) from e


def _sync_tds_register(db, firm_id: str, bill: dict) -> dict:
    """Keep tds_deductions in step with one bill, and RETURN what it found.

    Deliberately never raises: a bill that received and posted its journal
    correctly must not be rolled back because its register row could not be
    written. tds_register_service logs loudly and the row is repaired on the
    next transition of the same bill.

    The return value was previously discarded — this function was declared
    `-> None`, so the `statutory_gaps` sync_for_bill computes reached nothing
    and nothing else in the backend read them. Found by driving a client with
    foreign suppliers through a year: five gap codes were being computed and
    thrown away on every bill. Payroll's equivalent has always reached its
    caller (routers/payroll.py returns `{**run, "statutory_gaps": ...}`); this
    is the same shape for the same reason.
    """
    try:
        from services.tds_register_service import sync_for_bill
        vendor: dict = {}
        if bill.get("vendor_id"):
            # residential_status / country_of_residence / tax_identification
            # _number decide whether this deduction belongs in 26Q or 27Q and
            # what the 27Q deductee row must carry — migration 308.
            # firm_id added here too: this read had only .eq("id", ...), which
            # is the one query shape CLAUDE.md says never to write.
            got = (db.table("vendors")
                   .select("id, name, pan, residential_status, "
                           "country_of_residence, tax_identification_number, "
                           "no_pe_declaration_on_file, no_pe_declaration_on, "
                           "no_pe_declaration_by")
                   .eq("id", bill["vendor_id"]).eq("firm_id", firm_id)
                   .limit(1).execute().data) or []
            vendor = got[0] if got else {}
        return sync_for_bill(db, firm_id, bill.get("client_id", ""), bill, vendor) or {}
    except Exception as e:                                      # noqa: BLE001
        _logger.error("TDS register sync failed for bill %s: %s", bill.get("id"), e)
        capture_soft_failure(e, operation="tds_register_sync")
    # A failed sync is reported as a synced=False result rather than silence:
    # the caller shows the CA that the register is out of step with the bill.
    return {"synced": False, "reason": "the TDS register could not be updated"}


@router.post("/{bill_id}/receive")
def receive_purchase_bill(
    bill_id: str,
    current_user: dict = Depends(rbac("accounting", "write")),
):
    """
    Transition purchase bill draft → received.
    Auto-creates journal entry via Phase2JournalService.
    IT Act §194C/194I/194J: Journal records TDS payable.
    """
    _assert_bill_scope(current_user, bill_id)
    try:
        from services.phase2_journal_service import phase2_journal_service

        if _USE_MOCK:
            for i, b in enumerate(MOCK_PURCHASE_BILLS):
                if b["id"] == bill_id:
                    if b.get("status") != "draft":
                        raise HTTPException(status_code=422, detail="Only draft bills can be received")
                    MOCK_PURCHASE_BILLS[i]["status"]      = "received"
                    MOCK_PURCHASE_BILLS[i]["received_at"] = datetime.now(timezone.utc).isoformat()
                    phase2_journal_service.journal_for_purchase_bill(
                        MOCK_PURCHASE_BILLS[i],
                        current_user.get("firm_id", ""),
                        MOCK_PURCHASE_BILLS[i]["client_id"],
                        created_by=current_user.get("id"),
                    )
                    return api_response(True, MOCK_PURCHASE_BILLS[i])
            raise HTTPException(status_code=404, detail=f"Purchase bill {bill_id} not found")

        from core.supabase_client import get_supabase
        db = get_supabase()
        # Tenant isolation (OOS-5): firm-scope the guard read and the write so a
        # foreign-firm bill id cannot be read or mutated under service-role.
        resp = db.table("purchase_bills").select("*").eq("id", bill_id).eq("firm_id", current_user.get("firm_id")).limit(1).execute()
        if not resp.data:
            raise HTTPException(status_code=404, detail=f"Purchase bill {bill_id} not found")
        bill = resp.data[0]
        draft_integrity_service.assert_a_draft(bill, not_a_draft="Only draft bills can be received")
        # FY-lock: receiving posts a dated journal — block if the year was locked
        # after the draft was created (deferred-posting gap).
        if bill.get("bill_date"):
            period_validation_service.validate_posting_date(current_user.get("firm_id") or "", bill["bill_date"])
            # ...and the PORTAL's lock, re-checked HERE and not only at create.
            # Receiving is what posts the journal, and it posts with the BILL's
            # date: a draft entered in March and received in June is credit
            # taken in a GSTR-3B filed in April. Checking only at create is
            # checking at the moment nothing was posted.
            period_lock_service.assert_open(
                db, current_user.get("firm_id") or "", bill.get("client_id"),
                bill["bill_date"], only_in_gstr3b=True, and_say=_IT_CAN_BE_BOOKED_LATER)

        # POST-A-335: the stored figures are what the journal posts, and a draft is a row a member's own token can still change,
        # so the draft is asked whether it adds up to its own lines (and is not flagged as carried over) before anything is posted.
        draft_integrity_service.assert_draft_adds_up(db, draft_integrity.PURCHASE_BILL, bill)
        waits = landed_cost_service.why_the_receipt_waits(db, firm_id=current_user.get("firm_id") or "", client_id=str(bill.get("client_id") or ""), bill_id=bill_id)
        if waits:
            raise HTTPException(status_code=422, detail=waits)
        now_iso = datetime.now(timezone.utc).isoformat()
        update_header(
            db, "purchase_bills", bill_id, {"status": "received", "received_at": now_iso},
            firm_id=current_user.get("firm_id"), client_id=bill.get("client_id"), actor=current_user,
            before={"status": bill.get("status"), "received_at": bill.get("received_at")})
        # The journal is posted from the row the figures were CHECKED on, with the two columns this write changed, and not from the row
        # the status UPDATE returned: a member's own token can change a draft's header between the check and the write, and the
        # returned row would carry that (the other five issue routes post from the row they checked, as this one now does).
        updated_bill = {**bill, "status": "received", "received_at": now_iso}

        # task #103: the bill above is already flipped to "received" — if the
        # journal fails to post (journal_for_purchase_bill now re-raises
        # unexpected errors instead of swallowing them; a falsy id is also
        # treated as failure), roll the status back so the bill stays a
        # re-tryable draft instead of getting stuck "received" with no GL
        # entry behind it (mirrors credit_notes.py's issue_credit_note rollback).
        try:
            journal_id = phase2_journal_service.journal_for_purchase_bill(
                bill=updated_bill,
                firm_id=current_user.get("firm_id", ""),
                client_id=updated_bill.get("client_id", ""),
                created_by=current_user.get("id"),
            )
            if not journal_id:
                raise RuntimeError("purchase-bill journal posting returned no id")
        except Exception as jerr:
            update_header(
                db, "purchase_bills", bill_id, {"status": "draft", "received_at": None},
                firm_id=current_user.get("firm_id"), client_id=bill.get("client_id"), actor=current_user,
                before={"status": "received", "received_at": now_iso},
                reason="the bill's journal could not be posted")
            # A deliberate business-rule rejection (e.g. period_validation_service's
            # locked-FY check inside the journal kernel) carries a real, actionable
            # status+message the CA needs — collapsing it into "Please try again" is
            # actively misleading, since retrying identical input will never succeed.
            # Only a genuinely unexpected failure gets the safe generic message.
            if isinstance(jerr, HTTPException):
                # A refusal (below 500) is said to the CA in its own words and is not a fault (POST-A-671).
                _logger.log(logging.WARNING if jerr.status_code < 500 else logging.ERROR,
                            "receive_purchase_bill: journal posting failed (HTTP %s); receipt rolled back: %s",
                            jerr.status_code, jerr.detail)
                raise
            log_door_failure(_logger, jerr, "receive_purchase_bill: journal posting failed; receipt rolled back")
            capture_soft_failure(jerr, operation="receive_purchase_bill")
            raise HTTPException(status_code=document_failure_status(jerr), detail=document_failure_detail(jerr, action="receive the purchase bill")) from jerr

        # Persist the journal link so cancellation can reverse it directly.
        update_header(
            db, "purchase_bills", bill_id, {"journal_entry_id": journal_id},
            firm_id=current_user.get("firm_id"), client_id=bill.get("client_id"), actor=current_user,
            before={"journal_entry_id": bill.get("journal_entry_id")})

        # The TDS register follows the CREDIT, which is what receiving the bill
        # is: s.194C(3) and its neighbours all say deduct at credit to the
        # payee's account or at payment, whichever is EARLIER, and a draft
        # credits nothing. Without this the deduction sat on the bill and never
        # reached the register, so there was no challan to pay by the 7th and
        # nothing to assemble 26Q from.
        _tds_sync = _sync_tds_register(db, current_user.get("firm_id", ""), updated_bill)

        log_event(
            current_user.get("firm_id", ""), "purchase_bill", bill_id,
            "status_change", actor_id=current_user.get("auth_user_id"),
            actor_email=current_user.get("email"),
            new_data={"status": "received", "journal_entry_id": journal_id},
        )
        # Record timeline event for received/posted bill
        timeline_service.log_timeline_event(
            client_id=updated_bill.get("client_id", ""),
            firm_id=current_user.get("firm_id", ""),
            financial_year=ist_fy_label(updated_bill.get("bill_date")),
            category="accounting",
            event_type="bill_posted",
            title=f"Purchase Bill {updated_bill.get('bill_no', bill_id)} posted",
            description=f"Vendor bill for {rupee_whole_text(updated_bill.get('total_paise', 0))} received.",
            severity="success",
            entity_type="purchase_bill",
            entity_id=bill_id,
            amount_paise=updated_bill.get("total_paise"),
            actor_id=current_user.get("auth_user_id"),
            actor_name=current_user.get("email"),
        )

        # Inventory: stock-in + moving-average recompute for any goods lines
        # linked to a stock-tracked catalogue item, plus a reclassification
        # journal entry moving that value from the expense account it landed
        # on into Inventory. Runs AFTER the bill is committed received — a
        # failure here must never affect an already-received bill.
        # apply_purchase_to_inventory itself never raises; this try/except is
        # belt-and-suspenders.
        # What it did comes back and rides on the response (POST-A-092).
        from domain.inventory_service import apply_purchase_to_inventory
        stock = stock_effects.guarded(
            "purchase_bill", updated_bill.get("bill_no"),
            lambda: apply_purchase_to_inventory(
                db, firm_id=current_user.get("firm_id", ""), client_id=updated_bill.get("client_id", ""),
                # journal_entries.created_by FK references users(id), not auth_user_id.
                bill=updated_bill, created_by=current_user.get("id"),
            ),
            lambda e: _logger.error("receive_purchase_bill: inventory posting failed for %s: %s", bill_id, e, exc_info=True),
        )

        updated_bill["journal_entry_id"] = journal_id
        stock_effects.attach(updated_bill, stock)
        # The register's own account of what it wrote, and what it could not
        # establish. Carried on the receive response because THIS is the moment
        # the deduction becomes real — the credit under s.194C(3)/s.195 — and
        # the moment a CA can still act on a missing declaration or a missing
        # Form 15CA without unwinding anything.
        return api_response(True, {**updated_bill, "tds_register": _tds_sync})
    except HTTPException:
        raise
    except Exception as e:
        log_door_failure(_logger, e, "receive_purchase_bill")
        raise HTTPException(status_code=document_failure_status(e), detail=document_failure_detail(e, action="receive the purchase bill")) from e


@router.post("/{bill_id}/cancel")
def cancel_purchase_bill(
    bill_id: str,
    current_user: dict = Depends(rbac("accounting", "approve")),
):
    """Cancel a purchase bill. Requires accounting.approve (Partner only)."""
    _assert_bill_scope(current_user, bill_id)
    try:
        if _USE_MOCK:
            for i, b in enumerate(MOCK_PURCHASE_BILLS):
                if b["id"] == bill_id:
                    if b.get("status") == "cancelled":
                        raise HTTPException(status_code=422, detail="Bill already cancelled")
                    MOCK_PURCHASE_BILLS[i]["status"]       = "cancelled"
                    MOCK_PURCHASE_BILLS[i]["cancelled_at"] = datetime.now(timezone.utc).isoformat()
                    return api_response(True, MOCK_PURCHASE_BILLS[i])
            raise HTTPException(status_code=404, detail=f"Purchase bill {bill_id} not found")

        from core.supabase_client import get_supabase
        from services.phase2_journal_service import phase2_journal_service, purchase_bill_journal_ref
        db = get_supabase()
        firm_id = current_user.get("firm_id")
        # Tenant isolation (OOS-5): firm-scope the guard read and the write so a
        # foreign-firm bill id cannot be read or mutated under service-role.
        resp = (db.table("purchase_bills")
                .select("status, journal_entry_id, bill_no, our_reference, client_id, paid_paise, debited_paise, credit_note_paise")
                .eq("id", bill_id).eq("firm_id", firm_id).limit(1).execute())
        if not resp.data:
            raise HTTPException(status_code=404, detail=f"Purchase bill {bill_id} not found")
        bill = resp.data[0]
        status = bill.get("status")
        if status == "cancelled":
            raise HTTPException(status_code=422, detail="Bill already cancelled")
        if status == "draft":
            raise HTTPException(status_code=422, detail="Draft bills are deleted, not cancelled.")
        # Accounting guard: never cancel a bill that has payments or debit/credit
        # notes applied — those journals (and, for a debit/credit note, its
        # allocation) would be stranded. Reverse/withdraw those first.
        gst_tds_service.refuse_if_gst_was_deducted(db, firm_id or "", bill.get("client_id"), bill_id)
        if (int(bill.get("paid_paise") or 0) > 0 or int(bill.get("debited_paise") or 0) > 0
                or int(bill.get("credit_note_paise") or 0) > 0):
            raise HTTPException(status_code=409, detail="This bill has payments, debit notes or credit notes applied and cannot be cancelled. Reverse those first.")
        note_kinds.refuse_if_an_issued_note_names_it(db, bill_id, is_bill=True, firm_id=firm_id or "", client_id=bill.get("client_id") or "")
        # task #102: this used to block on ANY purchase_payments row, live or
        # reversed — reverse_purchase_payment (services/reversal_service)
        # never deletes the row (audit trail), so a bill with only reversed
        # payments could never be cancelled even after every payment on it
        # was correctly undone. Filtered in Python (not .eq("is_reversed",
        # False)) so a row lacking the key — impossible on the real NOT NULL
        # DEFAULT false column, but common in older test doubles — is
        # correctly treated as live, not excluded.
        pay = (db.table("purchase_payments").select("id, is_reversed")
               .eq("firm_id", firm_id).eq("purchase_bill_id", bill_id).execute().data or [])
        if any(not p.get("is_reversed") for p in pay):
            raise HTTPException(status_code=409, detail="This bill has payments allocated and cannot be cancelled. Reverse the payment(s) first.")
        isd_service.refuse_if_isd_credit_went_out(db, firm_id or "", bill.get("client_id"), "bill", bill_id)

        # A cancellation reversal is a NEW posting dated today — open FY required.
        reversal_date = ist_today().isoformat()
        period_validation_service.validate_posting_date(firm_id or "", reversal_date)

        # Locate the bill's posted receive-journal and reverse it THROUGH the kernel
        # (append-only; original untouched). Idempotent on retry.
        jrnl_id = bill.get("journal_entry_id")
        if not jrnl_id:
            # New bills post under the system-unique PB-{id} reference
            # (phase2_journal_service.purchase_bill_journal_ref); bills
            # received before that fix posted under the vendor's bill_no —
            # try both so legacy bills stay cancellable.
            for ref in (purchase_bill_journal_ref(bill_id), bill.get("bill_no")):
                if not ref:
                    continue
                jr = (db.table("journal_entries").select("id")
                      .eq("firm_id", firm_id).eq("client_id", bill.get("client_id"))
                      .eq("reference_no", ref).eq("entry_type", "Purchase").eq("is_posted", True)
                      .limit(1).execute().data)
                if jr:
                    jrnl_id = jr[0]["id"]
                    break
        if not jrnl_id:
            raise HTTPException(status_code=422, detail="No posted journal found for this bill to reverse.")
        already = (db.table("journal_entries").select("id")
                   .eq("firm_id", firm_id).eq("reversal_of", jrnl_id).limit(1).execute().data)
        if not already:
            phase2_journal_service.reverse_entry(
                db, firm_id, jrnl_id, reversal_date,
                narration=f"Cancellation of purchase bill {bill.get('bill_no') or bill_id}",
                created_by=current_user.get("id"),
            )

        upd = update_header(
            db, "purchase_bills", bill_id,
            {"status": "cancelled", "cancelled_at": datetime.now(timezone.utc).isoformat()},
            firm_id=firm_id, client_id=bill.get("client_id"), actor=current_user,
            before={"status": status})
        updated = upd.data[0] if upd.data else {}

        # The credit is undone, so the deduction never happened. Leaving the
        # register row would file 26Q on tax the books no longer say was
        # withheld — and would leave a challan to pay for a bill that does not
        # exist.
        _sync_tds_register(db, firm_id or "", {**bill, "id": bill_id,
                                               "status": "cancelled"})

        # Inventory: undo the stock-in + Inventory-reclass journal
        # apply_purchase_to_inventory posted at receive time, for any goods
        # lines on this bill. Runs AFTER cancellation is committed — never
        # blocks it.
        try:
            from domain.inventory_service import reverse_purchase_stock
            reverse_purchase_stock(
                db, firm_id=firm_id or "", client_id=bill.get("client_id", ""), bill_id=bill_id,
                bill_reference=bill.get("bill_no") or bill.get("our_reference") or bill_id,
                # journal_entries.created_by FK references users(id), not auth_user_id.
                created_by=current_user.get("id"),
            )
        except Exception as e:
            _logger.error("cancel_purchase_bill: inventory reversal failed for %s: %s", bill_id, e, exc_info=True)

        log_event(
            firm_id or "", "purchase_bill", bill_id,
            "cancel", actor_id=current_user.get("auth_user_id"),
            actor_email=current_user.get("email"),
            new_data={"status": "cancelled", "reversed_journal": jrnl_id},
        )
        return api_response(True, updated)
    except HTTPException:
        raise
    except Exception as e:
        log_door_failure(_logger, e, "cancel_purchase_bill")
        raise HTTPException(status_code=document_failure_status(e), detail=document_failure_detail(e, action="cancel the purchase bill")) from e


def _own_document_path(path: object, firm_id: str, client_id: str) -> Optional[str]:
    """A stored file's path if it is in this firm's and client's own folder, else None."""
    p = str(path or "")
    return p if firm_id and client_id and p.startswith(f"{firm_id}/{client_id}/") and ".." not in p else None


def _chosen_vendor(firm_id: str, client_id: str, vendor_id: str) -> Optional[str]:
    """The vendor a person chose for an extracted bill, if it is this client's (POST-B-083), else None. Firm- and client-scoped:
    a vendor of another client carries the wrong TDS section, PAN and state code."""
    if _USE_MOCK:
        from routers.vendors import MOCK_VENDORS
        return next((v["id"] for v in MOCK_VENDORS if v.get("id") == vendor_id
                     and v.get("client_id") in (None, client_id)), None)
    from core.supabase_client import get_supabase
    rows = (get_supabase().table("vendors").select("id")
            .eq("firm_id", firm_id).eq("client_id", client_id).eq("id", vendor_id)
            .limit(1).execute().data) or []
    return rows[0]["id"] if rows else None


def _match_extracted_vendor(db, firm_id: str, client_id: str, extracted: dict):
    """The vendor an extracted invoice names, by GSTIN and then by name.

    GSTIN first because it identifies a registration; the name is a fallback
    for an unregistered supplier and is deliberately an `ilike` contains — a
    scanned bill rarely reproduces a legal name exactly. Firm- AND
    client-scoped: the service-role key bypasses RLS, and a vendor belonging
    to another client of the same firm carries the wrong TDS section, PAN and
    state code.

    Returns None when neither matches. The caller REFUSES on that; it used to
    carry the None through to the insert, against a NOT NULL column.
    """
    gstin = (extracted.get("gstin") or extracted.get("vendor_gstin") or "").strip()
    name = (extracted.get("vendor_name") or "").strip()
    if gstin:
        rows = (db.table("vendors").select("id")
                .eq("firm_id", firm_id).eq("client_id", client_id)
                .eq("gstin", gstin).limit(1).execute().data) or []
        if rows:
            return rows[0]["id"]
    if name:
        rows = (db.table("vendors").select("id")
                .eq("firm_id", firm_id).eq("client_id", client_id)
                .ilike("name", f"%{name}%").limit(1).execute().data) or []
        if rows:
            return rows[0]["id"]
    return None


def _lines_from_extraction(extracted: dict) -> list[dict]:
    """The extracted line items in `PurchaseBillLineIn`'s shape.

    The rate and the quantity are what carry over; the AMOUNTS do not, because
    `_compute_bill_lines_and_totals` derives them and is the one place that may
    (CLAUDE.md: computation lives in apps/api, once). An extracted taxable
    amount that disagrees with rate x quantity is a fact about the extraction,
    and it survives in `ai_extraction_data` for the CA to compare against.

    `gst_rate_bps` is the model's own reading of the rate; the core takes a
    percentage, so it is divided rather than re-derived from the tax heads —
    deriving it would turn two extracted figures into a third that neither the
    document nor the model ever stated.

    A QUANTITY, A RATE OR A GST RATE NOBODY READ IS REFUSED, NOT DEFAULTED
    (AI-01). This used to read `int(x or 0)` for the rate — so a line whose rate
    the model could not read became a nil-rated one, and a missing quantity
    became 1 — while the editor's own extraction path defaulted the same
    missing rate to 18%: two doors disagreeing about one unknown. Only an
    ABSENT value is unknown (`domain/extraction_lines.unread_fields`); a real
    `0` is a reading and passes. The unit is the one field left alone: it is
    optional here and this function invents none.
    """
    out: list[dict] = []
    problems: list[str] = []
    for i, ln in enumerate(extracted.get("line_items") or [], start=1):
        # `read_line` on a COPY: it is the one coercion (a string "2", a
        # "1,000", a float 1800.0), and the caller's dict is the audit copy kept
        # in `ai_extraction_data`, which must stay exactly what was posted.
        read = read_line(dict(ln))
        missing = [f for f in read["not_read"] if f != UNIT]
        if missing:
            problems.append(
                f"line {i} ({str(ln.get('description') or 'no description').strip()[:40]}): "
                + ", ".join(LABELS[f] for f in missing))
            continue
        out.append({
            "description": str(ln.get("description") or "").strip() or "As per supplier invoice",
            "hsn_sac": ln.get("hsn_sac") or None,
            "quantity": float(read["quantity"]),
            "unit": ln.get("unit") or None,
            "rate_paise": int(read["rate_paise"]),
            "gst_rate_percent": float(int(read["gst_rate_bps"])) / 100.0,
            # No product-catalogue awareness in an extraction, and none
            # invented: the CA links a Product/Service in the draft's editor.
            "service_catalogue_id": None,
        })
    if problems:
        raise HTTPException(status_code=422, detail=(
            "The document did not state everything a bill line needs, and a "
            "figure nobody read is not filled in: " + "; ".join(problems)
            + ". Enter the bill directly, or re-upload a clearer scan."))
    return out


def create_bill_from_document(data: BillFromDocumentIn, current_user: dict) -> dict:
    """Create a DRAFT purchase bill from AI-extracted document data. The batch of uploaded bills asks it (`services/bill_upload_service`),
    whose own routes ask for `accounting:write`. It had an address of its own that no screen called, removed with POST-A-162.

    # CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT
    Always 'draft' whatever the extraction confidence. A human calls /receive
    to post it; nothing here reaches the general ledger.

    ONE CREATE PATH (PUR-17). This used to build the bill row and its lines by
    hand and insert them itself, and it had drifted a long way from
    `_create_purchase_bill_core`:

      * a failed vendor match left `vendor_id = None` and inserted it against
        a NOT NULL column (migration 050), so the CA got
        "Unable to complete purchase bill operation" and no reason;
      * the lines went in with all three GST heads hard ZERO while the header
        carried the extracted tax, so the bill did not foot to its own lines;
      * `is_interstate`, `total_gst_paise` and the s.17(5) `ineligible_itc_*`
        columns were never set, so the bill classified wrongly in GSTR-3B and
        its blocked credit read as claimable;
      * TDS was a hard zero under a comment saying it "requires CA review",
        which the ordinary create path does not do and CLAUDE.md forbids —
        the rate is the engine's, and the bill is a draft either way; and
      * neither the financial-year lock nor the filed-return lock was checked,
        so an extraction could book a bill into a period a return had closed.

    Now it resolves the vendor, maps the extraction into the core's own input
    shape and calls the core. What the extraction cannot supply is REFUSED and
    named rather than filled in: no vendor match and no line items are both
    422s that say what to do.

    ONE DIVERGENCE SURVIVES, DELIBERATELY. The core is handed plain dicts, not
    `PurchaseBillLineIn`, so the model's "Product/Service is required on every
    line" validator does not run — an extraction has no product-catalogue
    awareness and inventing a link would be worse than leaving it. A line with
    no `service_catalogue_id` simply moves no stock
    (`inventory_service.apply_purchase_to_inventory` skips it and returns), and
    the CA links the item in the draft's line editor before /receive. Do not
    "tidy" these into the model: it would refuse every extracted bill.
    """
    assert_client_access(current_user, data.client_id)
    # CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT
    try:
        client_id      = data.client_id
        extracted_data = data.extracted_data
        firm_id        = current_user.get("firm_id")

        if not client_id:
            raise HTTPException(status_code=422, detail="client_id is required")
        if not extracted_data:
            raise HTTPException(status_code=422, detail="extracted_data is required")
        # The date inside a free body is outside the request-model types (POST-A-380): a reading is a proposal, so a date that is not a day is a 422 with the sentence
        # and not a bill dated "soon". A blank stays what it was, a missing bill date, which the core refuses in its own words.
        if extracted_data.get("invoice_date"):
            try:
                extracted_data = {**extracted_data, "invoice_date": a_real_date_text(extracted_data.get("invoice_date"), "invoice_date")}
            except ValueError as exc:
                raise HTTPException(status_code=422, detail=str(exc)) from exc

        if data.vendor_id:
            # A supplier a person chose in the review queue (POST-B-083): it must be one of this client's vendors.
            vendor_id = _chosen_vendor(firm_id or "", client_id, data.vendor_id)
            if not vendor_id:
                raise HTTPException(status_code=422, detail="That supplier is not one of this client's vendors.")
        elif _USE_MOCK:
            from routers.vendors import MOCK_VENDORS
            gstin = (extracted_data.get("gstin")
                     or extracted_data.get("vendor_gstin") or "").strip()
            name = (extracted_data.get("vendor_name") or "").strip().lower()
            vendor_id = next(
                (v["id"] for v in MOCK_VENDORS
                 if (gstin and v.get("gstin") == gstin)
                 or (name and name in str(v.get("name", "")).lower())), None)
        else:
            from core.supabase_client import get_supabase
            vendor_id = _match_extracted_vendor(
                get_supabase(), firm_id or "", client_id, extracted_data)

        if not vendor_id:
            raise HTTPException(status_code=422, detail=(
                "No vendor on this client's books matches the supplier on this "
                "document. Add the supplier as a vendor and upload again, or "
                "enter the bill directly. A bill cannot be booked without one: "
                "the vendor carries the TDS section, PAN and state code the "
                "bill is computed from."))

        lines = _lines_from_extraction(extracted_data)
        if not lines:
            raise HTTPException(status_code=422, detail=(
                "No line items were read from this document. A purchase bill "
                "needs at least one line — GST is charged per line at the "
                "line's own rate. Enter the bill directly, or re-upload a "
                "clearer scan."))

        bill = _create_purchase_bill_core({
            "client_id":          client_id,
            "vendor_id":          vendor_id,
            "bill_no":            extracted_data.get("invoice_no", ""),
            **_dated_for_the_books(firm_id or "", client_id, extracted_data.get("invoice_date", "")),
            "lines":              lines,
            "is_ai_extracted":    True,
            "ai_extraction_data": extracted_data,
            # The stored original, where the reading came from a file kept in this client's own folder (POST-B-083); a path
            # outside it is not attached.
            "document_url":       _own_document_path(extracted_data.get("document_url"), firm_id or "", client_id),
        }, current_user)

        # Separate audit event for document_extraction — tracks AI extraction
        # usage. The core writes the ordinary "create" event already.
        log_event(
            firm_id or "", "purchase_bill", bill.get("id"),
            "document_extraction", actor_id=current_user.get("auth_user_id"),
            actor_email=current_user.get("email"),
            metadata={
                "vendor_gstin": extracted_data.get("vendor_gstin"),
                "invoice_no":   extracted_data.get("invoice_no"),
                "requires_review": True,
            },
        )
        return api_response(True, {**bill, "requires_review": True})
    except HTTPException:
        raise
    except Exception as e:
        log_door_failure(_logger, e, "create_bill_from_document")
        raise HTTPException(status_code=document_failure_status(e), detail=document_failure_detail(e, action="create the bill from the document")) from e


class BillFrom2BIn(BaseModel):
    """The ADDRESS of a GSTR-2B document, and nothing else (gst-13).

    No amount, no date and no rate is accepted: they come off the stored row
    and the kept file, so a caller cannot draft a bill the portal never
    carried. The five fields are the stored row's natural key
    (`uq_gstr2a_records_document`) with the client.
    """
    client_id: str
    #: MMYYYY — the reconciliation the row sits in, as the result returned it.
    period: PeriodMMYYYY
    section: str
    document_type: str
    supplier_gstin: str
    document_number: str


def _vendor_for_supplier_gstin(db, firm_id: str, client_id: str, gstin: str) -> str:
    """The client's ONE vendor carrying this GSTIN, or a 422 saying what to do.

    Firm- AND client-scoped, for `_match_extracted_vendor`'s reason: a vendor of
    another client carries the wrong TDS section, PAN and State. Stricter than
    that function in one way — more than one live vendor with the GSTIN is
    REFUSED rather than taking the first, because the bill would carry one
    vendor's TDS section on the strength of a coin toss.
    """
    rows = (db.table("vendors").select("id, name, is_active")
            .eq("firm_id", firm_id).eq("client_id", client_id)
            .eq("gstin", gstin).execute().data) or []
    live = [r for r in rows if r.get("is_active") is not False]
    if len(live) > 1:
        raise HTTPException(status_code=422, detail=(
            f"More than one supplier on this client's books carries GSTIN "
            f"{gstin} ({', '.join(str(r.get('name') or r.get('id')) for r in live)}), "
            f"so the bill cannot be drafted against either. Merge or correct "
            f"them first — the vendor carries the TDS section the bill is "
            f"computed from."))
    chosen = live[0] if live else (rows[0] if rows else None)
    if chosen is None:
        raise HTTPException(status_code=422, detail=(
            f"No supplier on this client's books carries GSTIN {gstin}. Add the "
            f"supplier as a vendor and create the draft again — a bill cannot be "
            f"booked without one, because the vendor carries the TDS section, "
            f"PAN and State it is computed from. If the supplier IS on the "
            f"books under a different GSTIN, correct that record instead: "
            f"that is what the probable-match list is for."))
    return chosen["id"]


@router.post("/from-2b")
def create_bill_from_2b(
    data: BillFrom2BIn,
    current_user: dict = Depends(rbac("accounting", "write")),
):
    """Create a DRAFT purchase bill from a GSTR-2B document with no bill in the
    books — the supplier filed it and the client never entered it (gst-13).

    # CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT
    Always 'draft'. Nothing reaches the general ledger and no credit is claimed:
    that happens when a CA calls /receive, exactly as for a typed bill. Nothing
    is sent to any portal.

    ONE CREATE PATH, as `from-document` has been since PUR-17. This resolves the
    vendor, takes the lines from `domain/gst/draft_bill_from_2b` and calls
    `_create_purchase_bill_core`, which computes the totals, withholds the TDS
    and asks the financial-year and filed-return locks. What the file cannot
    supply is REFUSED and named — see that module for the list.

    THE VENDOR'S NUMBER IS THEIRS: `bill_no` is the supplier's invoice number
    exactly as 2B carries it. And there is no stored link to the 2B row: the
    draft carries the supplier's number under the supplier's GSTIN, so once it
    is received the next reconciliation matches it by key. A link written now
    would make a bill nobody has received read as matched.

    The answer says whether the engine's arithmetic REPRODUCES the supplier's
    figures (`agrees_with_2b`) and names every head where it does not. A tax
    within a rupee of ours is recorded as the supplier filed it (POST-A-948);
    a bigger difference is named and never adjusted.
    """
    assert_client_access(current_user, data.client_id)
    try:
        firm_id = current_user.get("firm_id") or ""
        if _USE_MOCK:
            raise HTTPException(status_code=503, detail=(
                "GSTR-2B reconciliations are kept in the database, and there is "
                "none here: running without one, so no draft was created."))
        from core.supabase_client import get_supabase
        from services import gst_2b_reconciliation_service as recon
        db = get_supabase()

        # Already a real MMYYYY: `BillFrom2BIn.period` is a `PeriodMMYYYY`, so a malformed one never reaches here.
        period = data.period
        section = (data.section or "").strip()
        dtype = (data.document_type or "").strip()
        gstin = (data.supplier_gstin or "").strip().upper()
        number = (data.document_number or "").strip()

        why = draft_bill_from_2b.refusal_for_kind(section, dtype)
        if why:
            raise HTTPException(status_code=422, detail=why)

        rows = recon.find_records(
            db, firm_id=firm_id, client_id=data.client_id, period=period,
            section=section, document_type=dtype, supplier_gstin=gstin,
            document_number=number)
        if not rows:
            raise HTTPException(status_code=404, detail=(
                f"No such document on this client's GSTR-2B reconciliation for "
                f"{gstr2b_intake.label_of(period)}. Upload the file again and "
                f"choose the document from the result."))
        if len(rows) > 1:
            raise HTTPException(status_code=409, detail=(
                "More than one stored document matches that address, so none was "
                "chosen. Upload the file again."))
        row = rows[0]
        if row.get("purchase_bill_id"):
            raise HTTPException(status_code=409, detail=(
                f"This document is already matched to bill "
                f"{row['purchase_bill_id']} — there is nothing to draft."))

        kept = recon.read_kept_file(db, firm_id=firm_id, client_id=data.client_id,
                                    period=period)
        if kept is None:
            raise HTTPException(status_code=422, detail=(
                "No copy of the GSTR-2B file is kept for this month, and the "
                "rates the supplier charged are only in the file. Upload it "
                "again, then create the draft."))
        parsed = parse_gstr2b(kept)
        doc = next((d for d in parsed.documents
                    if d.section == section and d.document_type == dtype
                    and d.supplier_gstin == gstin
                    and d.document_number == number), None)
        if doc is None:
            raise HTTPException(status_code=422, detail=(
                "The copy of the GSTR-2B file kept for this month does not "
                "contain this document, so it cannot be the file the stored "
                "row came from. Upload the file again."))

        plan = draft_bill_from_2b.plan(
            doc, row, period_label=gstr2b_intake.label_of(period))
        if not plan.ok:
            raise HTTPException(status_code=422, detail=plan.refusal)

        vendor_id = _vendor_for_supplier_gstin(db, firm_id, data.client_id, gstin)

        payload = {
            "client_id": data.client_id,
            "vendor_id": vendor_id,
            # The supplier's own number, as filed. Never folded or replaced.
            "bill_no":   doc.document_number,
            **_dated_for_the_books(firm_id, data.client_id, str(doc.document_date)),
            "lines":     list(plan.lines),
            "notes":     plan.notes,
        }
        try:
            # The tax as the supplier filed it, where it is within a rupee of the lines' (POST-A-948): a few paise of rounding is no difference to
            # chase, and the next reconciliation must not call it one. A rupee or more is drafted at our working and named below.
            bill = _create_purchase_bill_core({**payload, "printed": draft_bill_from_2b.tax_as_filed(doc)}, current_user)
        except _MoreThanRounding:
            bill = _create_purchase_bill_core(payload, current_user)

        agrees, differences = draft_bill_from_2b.describe_agreement(bill, doc)

        log_event(
            firm_id, "purchase_bill", bill.get("id"),
            "created_from_gstr2b", actor_id=current_user.get("auth_user_id"),
            actor_email=current_user.get("email"),
            metadata={"period": period, "section": section,
                      "supplier_gstin": gstin, "document_number": number,
                      "agrees_with_2b": agrees},
        )
        return api_response(True, {
            "bill": bill,
            "status": bill.get("status"),
            "agrees_with_2b": agrees,
            "differences": differences,
            "caveats": [*([bill["late_note"]] if bill.get("late_note") else []), *plan.caveats],
        })
    except HTTPException:
        raise
    except Exception as e:
        log_door_failure(_logger, e, "create_bill_from_2b")
        raise HTTPException(status_code=document_failure_status(e), detail=document_failure_detail(e, action="create the bill from GSTR-2B")) from e


# ── What else the goods cost to get here (AS-2 par. 6, INV-05) ───────────────
#
# `apply_purchase_to_inventory` costs a receipt at the line's taxable value
# plus its s.17(5)-blocked tax and nothing else. AS-2 paragraph 6 puts freight
# inwards and other expenditure directly attributable to the acquisition in the
# cost of purchase too — so stock was carried at less than it cost and every
# later COGS was wrong with it.
#
# `domain/inventory/landed_cost.py` decides the basis and the split;
# `services/landed_cost_service.py` reads and writes. Nothing here decides.


class LandedCostIn(NamesACostCentre):
    """One charge — freight inward, insurance in transit, a clearing agent's fee.

    `description` is free text because AS-2 paragraph 6's category is open
    ("other expenditure directly attributable to the acquisition"), and a fixed
    list would refuse a real charge. `expense_account_id` is the account the
    charge ALREADY landed on, which the receipt journal relieves; nullable,
    because the same %Purchase% → %Expense% fallback the bill journal uses
    applies and a charge must never be refused for want of an account.
    """
    client_id: str
    description: str
    amount_paise: int
    expense_account_id: Optional[str] = None
    notes: Optional[str] = None

    @field_validator("description")
    @classmethod
    def says_what_it_is(cls, v: str) -> str:
        if not (v or "").strip():
            raise ValueError(
                "Say what the charge is. It goes into the cost of the stock and "
                "a CA reading the working months later has only this.")
        return v.strip()

    @field_validator("amount_paise")
    @classmethod
    def a_real_amount(cls, v: int) -> int:
        if int(v) <= 0:
            raise ValueError("A landed cost is a positive amount.")
        return int(v)


class LandedCostBasisIn(BaseModel):
    """How landed costs are split across the lines they covered.

    Recorded on the CLIENT (an accounting policy, applied consistently) or
    overridden on one BILL. `basis` of null clears a bill override; the
    permitted values come from `domain/inventory/landed_cost.py`.
    """
    client_id: str
    basis: Optional[str] = None
    bill_id: Optional[str] = None


class ItemMeasuresIn(BaseModel):
    """What one unit of each item weighs (`weight_kg`) or takes up (`volume_cbm`), typed on the bill whose freight is being shared (POST-B-224). A blank takes a figure away."""
    model_config = ConfigDict(extra="forbid")

    client_id: str
    name: Literal["weight_kg", "volume_cbm"]
    figures: dict[str, Optional[str]] = Field(max_length=500)


@router.put("/{bill_id}/item-measures")
def put_item_measures(bill_id: str, data: ItemMeasuresIn, current_user: dict = Depends(rbac("accounting", "write"))):
    """Keep each item's weight or volume. It stays on the item, so the next bill has it already."""
    assert_client_access(current_user, data.client_id)
    _assert_body_client_is_the_bills(_assert_bill_scope(current_user, bill_id), data.client_id, bill_id)
    if _USE_MOCK:
        return api_response(True, None)
    from core.supabase_client import get_supabase
    from services import landed_cost_service as svc
    firm_id = current_user.get("firm_id") or ""
    result = svc.keep_measures(get_supabase(), firm_id=firm_id, client_id=data.client_id, bill_id=bill_id, name=data.name, figures=data.figures, actor_id=current_user.get("id"))
    if not result.get("ok"):
        raise HTTPException(status_code=422, detail=result.get("refusal"))
    log_event(firm_id, "item_freight_measure", bill_id, "update", actor_id=current_user.get("auth_user_id"), actor_email=current_user.get("email"),
              new_data={"measure": data.name, "figures": data.figures, "bill_id": bill_id})
    return api_response(True, result)


@router.get("/{bill_id}/landed-costs")
def get_landed_costs(
    bill_id: str,
    client_id: str = Query(...),
    current_user: dict = Depends(rbac("accounting", "read")),
):
    """The charges on this bill, the basis in force, and the split they make.

    The split is a PREVIEW over the charges not yet in a receipt, run through
    the same function the receipt runs — so what a CA is shown before receiving
    is what gets posted.
    """
    # The BILL's own client, resolved rather than taken from the request — a
    # client_id the caller may reach says nothing about a bill_id they may not.
    _assert_bill_scope(current_user, bill_id)
    assert_client_access(current_user, client_id)
    if _USE_MOCK:
        return api_response(True, None)
    from core.supabase_client import get_supabase
    from services import landed_cost_service as svc
    return api_response(True, svc.read_for_bill(
        get_supabase(), firm_id=current_user.get("firm_id") or "",
        client_id=client_id, bill_id=bill_id))


@router.post("/{bill_id}/landed-costs")
def add_landed_cost(
    bill_id: str,
    data: LandedCostIn,
    current_user: dict = Depends(rbac("accounting", "write")),
):
    """Record a charge against a bill.

    ACCEPTED EVEN AFTER THE BILL IS RECEIVED, and that is deliberate: the
    charge is a fact, refusing the entry would send it somewhere worse, and
    `applied_at` staying NULL is what lets the register report that it is not
    in the cost rather than leaving it out of a figure that reads as complete.
    """
    bill_client = _assert_bill_scope(current_user, bill_id)
    assert_client_access(current_user, data.client_id)
    _assert_body_client_is_the_bills(bill_client, data.client_id, bill_id)
    if _USE_MOCK:
        return api_response(True, None)
    from core.supabase_client import get_supabase
    from services import landed_cost_service as svc
    firm_id = current_user.get("firm_id") or ""
    row = svc.add_charge(
        get_supabase(), firm_id=firm_id, client_id=data.client_id, bill_id=bill_id,
        description=data.description, amount_paise=data.amount_paise,
        expense_account_id=data.expense_account_id, notes=data.notes,
        actor_id=current_user.get("id"), cost_centre_id=data.cost_centre_id,
    )
    log_event(firm_id, "purchase_bill_landed_cost", str(row.get("id") or bill_id),
              "create", actor_id=current_user.get("auth_user_id"),
              actor_email=current_user.get("email"), new_data=row)
    return api_response(True, row)


@router.delete("/{bill_id}/landed-costs/{charge_id}")
def delete_landed_cost(
    bill_id: str,
    charge_id: str,
    client_id: str = Query(...),
    current_user: dict = Depends(rbac("accounting", "write")),
):
    """Remove a charge that has not reached a receipt. An applied one is refused."""
    bill_client = _assert_bill_scope(current_user, bill_id)
    assert_client_access(current_user, client_id)
    # The charge is removed with the privileged client under the client named here (POST-A-008), so that client must be the bill's own,
    # as the door that records a charge has asked since POST-A-338.
    _assert_body_client_is_the_bills(bill_client, client_id, bill_id)
    if _USE_MOCK:
        return api_response(True, None)
    from core.supabase_client import get_supabase
    from services import landed_cost_service as svc
    firm_id = current_user.get("firm_id") or ""
    result = svc.remove_charge(get_supabase(), firm_id=firm_id, client_id=client_id,
                               charge_id=charge_id, bill_id=bill_id)
    if not result.get("ok"):
        raise HTTPException(status_code=422, detail=result.get("refusal"))
    log_event(firm_id, "purchase_bill_landed_cost", charge_id, "delete",
              actor_id=current_user.get("auth_user_id"),
              actor_email=current_user.get("email"),
              old_data={"bill_id": bill_id})
    return api_response(True, result)


@router.put("/landed-cost-basis")
def put_landed_cost_basis(
    data: LandedCostBasisIn,
    current_user: dict = Depends(rbac("accounting", "write")),
):
    """Record the client's basis, or override it for one consignment."""
    assert_client_access(current_user, data.client_id)
    if data.bill_id:
        # A bill-level override is addressed by the bill's id: the bill must be the body's client's (POST-A-338).
        _assert_body_client_is_the_bills(_assert_bill_scope(current_user, data.bill_id), data.client_id, data.bill_id)
    if _USE_MOCK:
        return api_response(True, None)
    from core.supabase_client import get_supabase
    from services import landed_cost_service as svc
    firm_id = current_user.get("firm_id") or ""
    result = svc.set_basis(
        get_supabase(), firm_id=firm_id, client_id=data.client_id,
        basis=data.basis, bill_id=data.bill_id)
    if not result.get("ok"):
        raise HTTPException(status_code=422, detail=result.get("refusal"))
    # The edit log says what the basis was as well as what it is now (POST-A-430).
    was = result.pop("was", None)
    log_event(firm_id, "purchase_bill_landed_cost",
              data.bill_id or data.client_id, "update",
              actor_id=current_user.get("auth_user_id"),
              actor_email=current_user.get("email"),
              old_data={"basis": was, "bill_id": data.bill_id},
              new_data={"basis": data.basis, "bill_id": data.bill_id})
    return api_response(True, result)

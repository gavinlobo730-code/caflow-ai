"""Sales invoices — invoice creation with HSN/SAC, GST auto-computation, status tracking.
CGST Act Section 31: Tax invoice requirements.
IGST Act Sections 7 and 8: Intra-state → CGST+SGST, Inter-state → IGST.
CGST Rule 46: Mandatory fields on tax invoice.
"""
import os
import re
import uuid
import logging
from datetime import datetime, timezone, date, timedelta
from decimal import Decimal
from typing import Annotated, Any, Literal, Optional, cast

from fastapi import APIRouter, Depends, Header, HTTPException, Query
from pydantic import BaseModel, ValidationError as PydanticValidationError
from models.answers import answers
from models.money_answers import SalesInvoiceDetail, SalesInvoiceWithLines
from models.clearable import draft_only_clears, patch_dict, put_back_on_a_draft, without
from models.common import api_response
from models.invoices import SalesInvoiceIn, SalesInvoiceUpdateIn
from domain.gst import discount as gst_discount
from domain.gst.uqc import recorded as unit_recorded
from domain.sales.line_tax import compute_line_gst
from domain.sales import inclusive_price
from domain.sales import credit_limit
from domain.accounting import journal_figures, journal_source as JS, opening_documents
from domain.currency.document_currency import DocumentCurrency
from domain.inventory import stock_effect as stock_effects
from domain.gst import cess_in_force, compensation_cess, printed_figures
from core.authz import assert_client_access, filter_by_client
from core.db_provider import privileged_for
from core.permissions import rbac
from services.audit_service import log_document_edit, log_event
from services import draft_document_lines, gst_tds_credit_service
from services.document_header_writer import update_header
from services import issue_readiness_service
from services import named_row_ownership
from services import document_registration
from services import note_kinds
from services import income_ledger
from services import supply_document_service
from domain.gst import place_of_supply
from domain.gst import inter_state as _inter_state
from domain.gst import ecommerce_operator, supply_classification
from services.period_validation_service import period_validation_service
from services import period_lock_service
from services.timeline_service import timeline_service
from services.statement_currency import with_its_own_decimals
from services.internal_client_service import is_internal_client, assert_partner_for_internal_id, is_partner
from services.email_service import GENERIC_SEND_FAILURE_MESSAGE
from core.ist_clock import ist_fy_label, ist_today
from core.exceptions import validation_sentence, unexpected_failure
from core.query_day import query_day
from domain.gst import invoice_series
from services import sales_numbering_service
from services.line_item_ownership import assert_items_are_the_clients
from domain.day_text import day_text
from domain.money_sentence import rupee_text, rupee_whole_text
from services import idempotency  # POST-B-279: a save sent again with the same key makes no second document

_USE_MOCK = not os.environ.get("SUPABASE_URL")
_logger = logging.getLogger("caflow.sales_invoices")

router = APIRouter(prefix="/api/sales-invoices", tags=["sales_invoices"])

# ---------------------------------------------------------------------------
# Mock stores
# ---------------------------------------------------------------------------
MOCK_SALES_INVOICES: list[dict] = []
MOCK_SALES_INVOICE_LINES: list[dict] = []


# ---------------------------------------------------------------------------
# Client-assignment scope (M2)
# ---------------------------------------------------------------------------
# `core.authz` makes only the **Partner** firm-wide (`_FIRMWIDE_ROLES`); a
# Manager, Executive or Reviewer sees only the clients in
# `user_client_assignments`. This router enforced none of it — it did not import
# core.authz at all — so every endpoint here was firm-scoped and nothing more:
#
#   * `GET /?client_id=…` and `/outstanding` listed ANY client's invoices in the
#     firm to any authenticated member of it. No id-guessing needed.
#   * `POST /` created an invoice in any client's books.
#   * The `/{invoice_id}` endpoints accepted an id from any client, including
#     `/issue` and `/cancel`, which post and reverse real journals.
#
# Two entry points, because there are two ways an endpoint names its client:
# directly (a parameter, checked before anything else runs) or indirectly (an
# invoice id, which must be resolved to its client first).

def _invoice_owner(current_user: dict, invoice_id: str) -> tuple[bool, Optional[str]]:
    """`(row_exists, client_id)` for this invoice, firm-scoped.

    Returns a pair rather than just the id because "no such invoice" and "an
    invoice whose client_id came back empty" are different answers and must not
    collapse into one. `client_sales_invoices.client_id` is NOT NULL (migration
    050), so the second case means a projection that did not select the column,
    not a real orphan — and `assert_client_access(user, None)` treats it as a
    firm-level resource, which is the right reading of "no client to scope to".

    Deliberately does NOT filter `deleted_at` — resolving the owner of a
    soft-deleted invoice is still the right answer to "may this caller act on
    it"; whether the row is actionable stays each handler's own decision.
    """
    if _USE_MOCK:
        inv = next((i for i in MOCK_SALES_INVOICES if i.get("id") == invoice_id), None)
        return (inv is not None, inv.get("client_id") if inv else None)
    from core.supabase_client import get_supabase
    rows = (get_supabase().table("client_sales_invoices").select("client_id")
            .eq("id", invoice_id).eq("firm_id", current_user.get("firm_id"))
            .limit(1).execute().data) or []
    return (bool(rows), rows[0].get("client_id") if rows else None)


def _assert_invoice_scope(current_user: dict, invoice_id: str) -> Optional[str]:
    """404 unless the caller may act on this invoice's client.

    404 rather than 403, and the same 404 as "no such invoice" — otherwise the
    status code becomes an oracle for which invoice ids are real.
    """
    found, client_id = _invoice_owner(current_user, invoice_id)
    if not found:
        # Mock mode has no invoice store worth speaking of — several handlers
        # answer from a stub without touching MOCK_SALES_INVOICES at all — so a
        # missing row means "nothing to scope", not "denied". Each handler still
        # raises its own 404. Real enforcement runs when SUPABASE_URL is set,
        # which is the only mode with clients to be assigned to.
        if _USE_MOCK:
            return None
        raise HTTPException(status_code=404, detail=f"Invoice {invoice_id} not found")
    assert_client_access(current_user, client_id, detail=f"Invoice {invoice_id} not found")
    return client_id


def _assert_batch_scope(current_user: dict, client_ids) -> None:
    """Every DISTINCT client in a bulk payload, checked before ANY row is written.

    Per-row checking would let the rows before the first refusal land, so a
    mixed batch would be half-applied — and a bulk endpoint is exactly where
    someone would slip one foreign client_id in among fifty of their own.
    """
    for client_id in sorted({c for c in client_ids if c}):
        assert_client_access(current_user, client_id)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------



def _assert_invoice_no_legal(invoice_no: str) -> None:
    """Refuse a number CGST Rule 46(b) does not permit — over sixteen
    characters, or carrying a character outside letters, digits, hyphen and
    slash. `domain/gst/invoice_series.py` is the rule and carries the reasoning.

    A REFUSAL, unlike a break in the sequence, which only warns: these two are
    not judgement calls, no legitimate series needs them, and both are rejected
    downstream by machines the CA cannot argue with — the GSTR-1 schema caps the
    document number at sixteen characters and the IRP rejects a malformed one
    outright. Refusing here costs an edit; not refusing costs a return.
    """
    problem = invoice_series.format_violation(invoice_no)
    if problem:
        raise HTTPException(status_code=422, detail=problem)


def _assert_invoice_no_is_not_a_placeholder(invoice_no: str) -> None:
    """Refuse to ISSUE a number an unattended process made up (POST-A-216).

    Billing, recurring invoices and late-interest drafts carry `DRAFT-XXXXXXXXXX` "the CA must replace". That string is a legal
    Rule 46(b) number (sixteen characters of letters, digits and a hyphen), so `_assert_invoice_no_legal` cannot refuse it, and
    until now replacing it was a convention: issue it and it is a tax invoice number in the books, the GSTR-1 and the
    customer's copy, correctable only by a §34 credit note. A draft may hold it; an invoice may not.
    """
    problem = issue_readiness_service.placeholder_number_problem(invoice_no)
    if problem:
        raise HTTPException(status_code=422, detail=problem)


def _assert_invoice_no_available(
    db, firm_id: str, client_id: str, invoice_no: str, exclude_id: Optional[str] = None,
) -> None:
    """Reject a duplicate invoice number for this client, and one Rule 46(b)
    does not allow at all.

    Numbering is SUGGESTED and manually overridable — `services/
    sales_numbering_service.py` reads the firm's own `invoice_settings` and
    pre-fills the next number in the series, and what is written is still
    whatever the request body carries. So a collision remains a genuine user
    mistake, not a numbering race: fail fast with a clear message rather than
    the graceful-retry-with-a-different-number pattern services/numbering.py
    uses for auto-generated document numbers, which would silently override
    what the CA typed.
    (Until 2026-09-12 numbering here was fully manual with no scheme at all.
    That was legal but left Rule 46(b)'s CONSECUTIVE limb unguarded and the
    firm's own Invoice Settings unread — SALES-12.)
    CGST Rule 46(b) requires uniqueness only within a financial year; Caflow
    enforces the stricter "unique for this client, full stop" — a partial
    unique index on (firm_id, client_id, invoice_no) WHERE deleted_at IS NULL
    (migration 151 added the constraint; migration 209 made it partial once
    soft-delete existed, so a deleted invoice's number is free to reuse).
    """
    _assert_invoice_no_legal(invoice_no)
    # deleted_at IS NULL — a soft-deleted invoice (e.g. an abandoned draft the
    # CA deleted) is invisible everywhere in the UI, but without this filter
    # its invoice_no stayed permanently blocked: the CA deletes draft "00002",
    # tries to reuse "00002" for a real invoice later, and gets a 409 for a
    # number the app shows nowhere as taken. The DB-level UNIQUE constraint is
    # a partial index with the same WHERE clause (migration 209) so this stays
    # true even on a concurrent-race fallback.
    if _USE_MOCK:
        for inv in MOCK_SALES_INVOICES:
            if (inv.get("firm_id") == firm_id and inv.get("client_id") == client_id
                    and inv.get("invoice_no") == invoice_no and inv.get("id") != exclude_id
                    and not inv.get("deleted_at")):
                raise HTTPException(status_code=409, detail=f"Invoice number '{invoice_no}' already exists for this client.")
        return
    q = (
        db.table("client_sales_invoices").select("id")
        .eq("firm_id", firm_id).eq("client_id", client_id).eq("invoice_no", invoice_no)
        .is_("deleted_at", "null")
    )
    if exclude_id:
        q = q.neq("id", exclude_id)
    if q.limit(1).execute().data:
        raise HTTPException(status_code=409, detail=f"Invoice number '{invoice_no}' already exists for this client.")


# MOVED to `domain/sales/line_tax.py` (SALES-21) and RE-EXPORTED here, so every
# existing import still resolves — `tests/generate_gst_parity_vectors.py` among
# them, which pins this function against `apps/web/lib/money/gstLine.ts` through
# `shared/gst-parity-vectors.json`. Three more documents now carry taxed lines
# (quotation, proforma invoice, delivery challan) and a service reaching into a
# router for a statutory calculation is the wrong direction, which is why
# `domain/fixed_assets/` was carved out of `routers/fixed_assets.py` for the
# same reason.
_compute_line_gst = compute_line_gst


def _round_off_paise(amount_paise: int) -> int:
    """Invoice-level round-off delta (integer paise) to the nearest rupee, half-up.

    Returns the adjustment to ADD to ``amount_paise`` so the payable total becomes
    a whole rupee: negative when rounding down (remainder < 50), positive when
    rounding up (remainder >= 50), and 0 when already whole. Range: [-49, +50].

    Commercial round-off (nearest ₹1). It is posted to the 'Round Off' ledger so
    the general ledger stays balanced. CGST Act §15: the value of supply and the
    GST thereon are NOT changed — round-off adjusts only the invoice total, and
    the tax heads (CGST/SGST/IGST) remain exactly as computed at source.
    """
    remainder = amount_paise % 100
    if remainder == 0:
        return 0
    if remainder < 50:
        return -remainder
    return 100 - remainder


def _get_state_code_from_gstin(gstin: Optional[str]) -> Optional[str]:
    if gstin and len(gstin) >= 2:
        return gstin[:2]
    return None


def _normalize_desc(description: Optional[str]) -> str:
    """Normalise a line description into a stable lookup key: lower-cased,
    whitespace-collapsed, trimmed. Used to match HSN/SAC suggestions (migration
    101). Pure string handling — no tax/financial meaning."""
    return re.sub(r"\s+", " ", (description or "").strip()).lower()


def _record_hsn_preferences(db, firm_id: str, client_id: str, lines: list[dict]) -> None:
    """Learn the HSN/SAC a firm uses for each line description so the invoice form
    can auto-suggest it next time and reduce manual entry (CGST Rule 46(g): HSN/SAC
    is a mandatory tax-invoice field). The most recently / most frequently chosen
    code surfaces first, so a user override is prioritised on the next invoice.

    Pure UX metadata — this table is NEVER read by any GST, journal, or report
    code. Non-fatal: a failure here must never break an invoice save (same
    contract as the audit logger).
    """
    if not firm_id or not client_id:
        return
    now_iso = datetime.now(timezone.utc).isoformat()
    for ln in lines or []:
        try:
            desc = (ln.get("description") or "").strip()
            hsn = (ln.get("hsn_sac") or "").strip()
            if not desc or not hsn:
                continue
            key = _normalize_desc(desc)
            gst_rate_bps = ln.get("gst_rate_bps")
            existing = (
                db.table("hsn_sac_preferences")
                .select("id,use_count")
                .eq("firm_id", firm_id)
                .eq("client_id", client_id)
                .eq("description_key", key)
                .eq("hsn_sac", hsn)
                .limit(1)
                .execute()
            )
            if existing.data:
                row = existing.data[0]
                privileged_for(db).table("hsn_sac_preferences").update({
                    "use_count":          (row.get("use_count") or 0) + 1,
                    "last_used_at":       now_iso,
                    "sample_description": desc,
                    "gst_rate_bps":       gst_rate_bps,
                }).eq("id", row["id"]).eq("firm_id", firm_id).eq("client_id", client_id).execute()
            else:
                privileged_for(db).table("hsn_sac_preferences").insert({
                    "firm_id":            firm_id,
                    "client_id":          client_id,
                    "description_key":    key,
                    "sample_description": desc,
                    "hsn_sac":            hsn,
                    "gst_rate_bps":       gst_rate_bps,
                    "use_count":          1,
                    "last_used_at":       now_iso,
                }).execute()
        except Exception as e:
            _logger.warning("hsn preference record skipped: %s", e)


def _resolve_creator_name(db, invoice_id: str, created_by: Optional[str]) -> Optional[str]:
    """Best-effort display name for who created an invoice (detail view, UX only).
    Tries the users table by auth_user_id then id; falls back to the 'create'
    audit event's actor_email for legacy rows. Never raises."""
    try:
        if created_by:
            for col in ("auth_user_id", "id"):
                u = (
                    db.table("users").select("full_name,email")
                    .eq(col, created_by).limit(1).execute()
                )
                if u.data:
                    return u.data[0].get("full_name") or u.data[0].get("email")
        a = (
            db.table("audit_log").select("actor_email")
            .eq("entity_id", invoice_id).eq("action", "create")
            .order("created_at").limit(1).execute()
        )
        if a.data:
            return a.data[0].get("actor_email")
    except Exception as e:
        _logger.warning("creator name resolve skipped: %s", e)
    return None


# ---------------------------------------------------------------------------
# Endpoints
# ---------------------------------------------------------------------------

@router.get("/outstanding")
def get_outstanding(
    client_id: str = Query(...),
    current_user: dict = Depends(rbac("accounting", "read")),
):
    """Sum of outstanding (unpaid) invoices for a client, in integer paise."""
    assert_client_access(current_user, client_id)
    try:
        if _USE_MOCK:
            total = sum(
                (inv.get("total_paise", 0) + (inv.get("debit_note_paise", 0) or 0)
                 - inv.get("paid_paise", 0) - (inv.get("credited_paise", 0) or 0))
                for inv in MOCK_SALES_INVOICES
                if inv["client_id"] == client_id and inv.get("status") not in ("paid", "cancelled", "draft")
            )
            return api_response(True, {"client_id": client_id, "outstanding_paise": total})

        from core.supabase_client import get_supabase
        db = get_supabase()
        resp = (
            db.table("client_sales_invoices")
            .select("total_paise,paid_paise,credited_paise,debit_note_paise")
            .eq("client_id", client_id)
            .eq("firm_id", current_user.get("firm_id"))
            .not_.in_("status", ["paid", "cancelled", "draft"])
            .execute()
        )
        # Net receivable = (total + debit notes) − cash paid − credit notes applied
        # (CGST Act §34, integer paise). A draft invoice was never issued (no journal
        # posted) so it isn't a receivable yet — matches customer_statement_service.py's
        # _DEAD_INVOICE exclusion set.
        outstanding = sum(
            (r.get("total_paise", 0) + (r.get("debit_note_paise", 0) or 0)
             - r.get("paid_paise", 0) - (r.get("credited_paise", 0) or 0))
            for r in (resp.data or [])
        )
        return api_response(True, {"client_id": client_id, "outstanding_paise": outstanding})
    except HTTPException:
        raise
    except Exception as e:
        _logger.error("get_outstanding: %s", e)
        raise HTTPException(status_code=500, detail="Unable to complete invoice operation. Please try again.") from e


@router.get("/credit-position")
def credit_position(
    client_id: str = Query(...),
    customer_id: str = Query(...),
    invoice_paise: int = Query(0, ge=0),
    current_user: dict = Depends(rbac("accounting", "read")),
):
    """Where one prospective invoice would leave a customer against their
    recorded credit limit (SALES-25 b).

    NOT STATUTORY. A credit limit is a commercial term between the client and
    their customer; no Act sets it and it changes no figure on the invoice, its
    tax or its journal. `domain/sales/credit_limit.py` says so on every answer.

    Served so the invoice FORM can warn while the CA is typing rather than
    only at save. The same module and the same three inputs decide both, so a
    warning shown here and a refusal at save cannot disagree — the shape a
    screen must never be allowed to get wrong is being invited to type
    something the server will refuse.

    `invoice_paise` defaults to 0, which answers "what does this customer owe
    against their limit right now" — a useful question on its own, and the one
    a customer list would ask.
    """
    assert_client_access(current_user, client_id)
    if _USE_MOCK:
        return api_response(True, credit_limit.assess(
            limit_paise=None, outstanding_paise=0,
            invoice_paise=invoice_paise).as_dict())
    from core.supabase_client import get_supabase
    from services import customer_credit_service as _credit
    db = get_supabase()
    firm_id = current_user.get("firm_id")
    cust = (db.table("customers").select("credit_limit_paise")
            .eq("id", customer_id).eq("firm_id", firm_id)
            .eq("client_id", client_id).limit(1).execute().data) or []
    if not cust:
        raise HTTPException(status_code=404, detail="Customer not found.")
    return api_response(True, _credit.assess_invoice(
        db, firm_id, client_id, customer_id, invoice_paise,
        customer=cust[0]).as_dict())


@router.get("/next-number")
def next_invoice_number(
    client_id: str,
    invoice_date: Optional[str] = None,
    invoice_no: Optional[str] = None,
    current_user: dict = Depends(rbac("accounting", "read")),
):
    """The next number in this client's series, for the invoice form to pre-fill.

    CGST Rule 46(b): a consecutive serial number, at most sixteen characters,
    from the permitted character set, unique for the financial year. The firm's
    own `invoice_settings` (migration 126) say what the series looks like;
    `services/sales_numbering_service.py` reads them and this is the one route
    that serves the answer. The number stays EDITABLE — what gets written is
    whatever the create request carries, exactly as before.

    Declared above `/{invoice_id}`: FastAPI matches in declaration order, so a
    literal path segment placed after a parameterised one is never reached.

    `invoice_date` decides the financial year, not the clock — SALES-24. A
    March invoice keyed in April belongs to March's series.

    Passing `invoice_no` also asks the second question, which is the one the
    form asks on blur: is this number legal, and is it the next one? A
    `format_problem` is a refusal the create call will repeat; a `gap` is a
    warning the CA may accept.
    """
    assert_client_access(current_user, client_id)
    invoice_date = query_day(invoice_date, "invoice_date")
    firm_id = current_user.get("firm_id") or ""
    if _USE_MOCK:
        db = None
        existing = [inv.get("invoice_no") or "" for inv in MOCK_SALES_INVOICES
                    if inv.get("firm_id") == firm_id and inv.get("client_id") == client_id
                    and not inv.get("deleted_at")]
    else:
        from core.supabase_client import get_supabase
        db = get_supabase()
        existing = None
    try:
        answer = sales_numbering_service.suggest(
            db, firm_id, client_id, invoice_date=invoice_date, existing=existing)
    except ValueError as e:
        # An unparseable invoice_date. The FY cannot be decided, so neither can
        # the series — say so rather than silently answering for today, which is
        # the exact substitution SALES-24 was about.
        raise HTTPException(status_code=422, detail=f"Invalid invoice date: {e}") from e
    typed = (invoice_no or "").strip()
    answer["format_problem"] = invoice_series.format_violation(typed) if typed else None
    answer["sequence_warning"] = (
        sales_numbering_service.gap_notice(
            db, firm_id, client_id, typed, invoice_date=invoice_date, existing=existing)
        if typed and not answer["format_problem"] else None)
    return api_response(True, answer)


@router.get("/hsn-suggestions")
def hsn_suggestions(
    client_id: str = Query(...),
    query: str = Query("", description="Partial line description typed by the user"),
    limit: int = Query(5, ge=1, le=20),
    current_user: dict = Depends(rbac("accounting", "read")),
):
    """Suggest HSN/SAC codes for a line description from the firm's own invoice
    history (migration 101). Ranked by most-recent then most-used, so a code the
    CA picked last time (an override) is prioritised on the next invoice.

    CGST Rule 46(g): HSN/SAC is a mandatory tax-invoice field. This endpoint only
    reduces manual entry — it is never used in any GST or journal computation.
    """
    assert_client_access(current_user, client_id)
    try:
        firm_id = current_user.get("firm_id", "")
        key = _normalize_desc(query)
        if _USE_MOCK or not key:
            return api_response(True, [])

        from core.supabase_client import get_supabase
        db = get_supabase()
        rows = (
            db.table("hsn_sac_preferences")
            .select("hsn_sac,sample_description,gst_rate_bps,use_count,last_used_at")
            .eq("firm_id", firm_id)
            .eq("client_id", client_id)
            .ilike("description_key", f"%{key}%")
            .order("last_used_at", desc=True)
            .order("use_count", desc=True)
            .limit(limit * 4)
            .execute()
        ).data or []

        # De-dupe by HSN/SAC (rows already ranked; first occurrence wins).
        seen: set[str] = set()
        out: list[dict] = []
        for r in rows:
            h = (r.get("hsn_sac") or "").strip()
            if not h or h in seen:
                continue
            seen.add(h)
            n = r.get("use_count") or 1
            sample = r.get("sample_description") or query
            out.append({
                "hsn_sac":            h,
                "gst_rate_bps":       r.get("gst_rate_bps"),
                "use_count":          n,
                "sample_description": sample,
                "reason":             f"Used in {n} previous {sample} invoice" + ("s" if n != 1 else ""),
            })
            if len(out) >= limit:
                break
        return api_response(True, out)
    except HTTPException:
        raise
    except Exception as e:
        _logger.error("hsn_suggestions: %s", e)
        raise HTTPException(status_code=500, detail="Unable to fetch HSN suggestions. Please try again.") from e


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
    """List sales invoices with optional filters. Soft-deleted drafts are excluded."""
    assert_client_access(current_user, client_id)
    date_from = query_day(date_from, "date_from")
    date_to = query_day(date_to, "date_to")
    from_date = query_day(from_date, "from_date")
    to_date = query_day(to_date, "to_date")
    try:
        # Support both date_from/date_to and from_date/to_date aliases
        effective_from = date_from or from_date
        effective_to = date_to or to_date

        if _USE_MOCK:
            result = [inv for inv in MOCK_SALES_INVOICES
                      if inv["client_id"] == client_id and not inv.get("deleted_at")]
            if customer_id:
                result = [inv for inv in result if inv.get("customer_id") == customer_id]
            if status:
                result = [inv for inv in result if inv.get("status") == status]
            if effective_from:
                result = [inv for inv in result if inv.get("invoice_date", "") >= effective_from]
            if effective_to:
                result = [inv for inv in result if inv.get("invoice_date", "") <= effective_to]
            if search:
                result = [inv for inv in result if search.lower() in inv.get("invoice_no", "").lower()]
            result = result[offset:offset + limit]
            # Each with its lines, as the read below gives it, and without what the create said of itself.
            return api_response(True, [
                {**{k: v for k, v in inv.items() if k not in ("numbering_warning", "credit_limit")},
                 "lines": [ln for ln in MOCK_SALES_INVOICE_LINES if ln["sales_invoice_id"] == inv["id"]]} for inv in result])

        from core.supabase_client import get_supabase
        db = get_supabase()
        # Tenant isolation: service-role bypasses RLS, so firm_id is the only guard
        # against a cross-tenant read via a guessed client_id (H15).
        q = (db.table("client_sales_invoices").select("*")
             .eq("firm_id", current_user.get("firm_id")).eq("client_id", client_id))
        if customer_id:
            q = q.eq("customer_id", customer_id)
        if status:
            q = q.eq("status", status)
        if effective_from:
            q = q.gte("invoice_date", effective_from)
        if effective_to:
            q = q.lte("invoice_date", effective_to)
        if search:
            q = q.ilike("invoice_no", f"%{search}%")
        # Exclude soft-deleted drafts (migration 100).
        q = q.is_("deleted_at", None)
        resp = q.order("invoice_date", desc=True).range(offset, offset + limit - 1).execute()
        invoices = resp.data or []

        # Batch-fetch lines for the whole page in ONE query (was N+1 — audit H19):
        # 51 queries per 50-row page → 2. Group in Python.
        inv_ids = [inv["id"] for inv in invoices]
        lines_by_inv: dict[str, list] = {}
        if inv_ids:
            lr = (db.table("client_sales_invoice_lines").select("*")
                  .in_("sales_invoice_id", inv_ids).order("sort_order").execute().data) or []
            for l in lr:
                lines_by_inv.setdefault(l.get("sales_invoice_id"), []).append(l)
        for inv in invoices:
            inv["lines"] = lines_by_inv.get(inv["id"], [])

        return api_response(True, invoices)
    except Exception as e:
        # Full exception + traceback go to server logs only; client sees a generic message. Nothing in the `try` raises an error
        # status of its own (the client is asked before it), so this is the one answer a failure here can have.
        _logger.error("list_invoices failed: %s", e, exc_info=True)
        raise HTTPException(status_code=500, detail="Unable to complete invoice operation. Please try again.") from e


_DEFAULT_CREDIT_DAYS = 30  # fallback when neither invoice nor customer sets terms (mirrors collections_service)


def _resolve_credit_terms(
    invoice_date: str,
    due_date: Optional[str],
    credit_days: Optional[int],
    customer_credit_days: Optional[int],
) -> tuple[Optional[str], Optional[int]]:
    """
    Resolve the credit terms to SNAPSHOT onto a new invoice, in priority order:
      1. explicit due_date (kept; credit_days derived from the gap when absent)
      2. explicit credit_days override
      3. the customer's credit_days default
      4. _DEFAULT_CREDIT_DAYS
    Returns (due_date_iso, credit_days). Pure; never raises on malformed input.
    Snapshotting here is what makes a saved invoice immune to later changes to the
    customer's Credit Days.
    """
    try:
        inv_d: Optional[date] = date.fromisoformat(str(invoice_date)[:10])
    except (ValueError, TypeError):
        # 'Never raises on malformed input' (docstring): with no readable invoice date, no due date or credit days are derived from it.
        inv_d = None

    if due_date:
        cd = credit_days
        if cd is None and inv_d is not None:
            try:
                cd = (date.fromisoformat(str(due_date)[:10]) - inv_d).days
            except (ValueError, TypeError):
                # The due date given is not a date: it is passed through as given and no credit days are derived from it.
                cd = None
        return str(due_date)[:10], (int(cd) if cd is not None else None)

    cd = credit_days
    if cd is None:
        cd = customer_credit_days
    if cd is None:
        cd = _DEFAULT_CREDIT_DAYS
    cd = max(0, int(cd))
    due = (inv_d + timedelta(days=cd)).isoformat() if inv_d is not None else None
    return due, cd


def _apply_credit_days_due_date(data: dict, base_invoice_date: Optional[str]) -> None:
    """On a draft edit: when credit_days is set without an explicit due_date, recompute due_date from the (new or stored)
    invoice_date in place. The rule is `services.credit_terms`'s, which purchase bills already use (POST-A-021: this was a second
    copy whose unreadable date was swallowed with no word)."""
    from services.credit_terms import apply_credit_days_due_date
    apply_credit_days_due_date(data, base_invoice_date)


def _apply_due_date_credit_days(data: dict, base_invoice_date: Optional[str]) -> None:
    """Mirror of _apply_credit_days_due_date: when due_date is set without credit_days, re-store credit_days as the day-gap, so the
    derived "Terms" label never goes stale. `services.credit_terms`'s rule, as above."""
    from services.credit_terms import apply_due_date_credit_days
    apply_due_date_credit_days(data, base_invoice_date)


@router.post("/")
def create_invoice(
    data: SalesInvoiceIn,
    current_user: dict = Depends(rbac("accounting", "write")),
    idempotency_key: Annotated[Optional[str], Header(alias=idempotency.HEADER)] = None,
):
    """The same save sent again with the same key returns the first answer and makes no second document (POST-B-279,
    `services/idempotency.run_once`); without a key it runs as before. The client's scope is asked before the key is claimed."""
    assert_client_access(current_user, data.client_id)
    return idempotency.run_once(idempotency.store(), key=idempotency_key, current_user=current_user, operation="sales_invoice.create",
                                body=data.model_dump(), make=lambda: _create_invoice(data, current_user))


def _create_invoice(data: SalesInvoiceIn, current_user: dict):
    """
    Create a sales invoice with GST auto-computation.
    CGST Act §31: Tax invoice. IGST §§7 and 8: CGST+SGST (intra), IGST (inter).
    CGST Rule 46: Mandatory fields — invoice_no, date, GSTIN, HSN, tax amounts.
    All monetary values in integer paise.
    """
    assert_client_access(current_user, data.client_id)
    try:
        if data.attachments and not _USE_MOCK:
            from core.supabase_client import get_supabase
            named_row_ownership.attachments_are_the_clients(get_supabase(), current_user.get("firm_id") or "", data.client_id, data.attachments)
        invoice = _create_invoice_core(data.model_dump(), current_user)
        return api_response(True, invoice)
    except HTTPException:
        raise
    except Exception as e:
        # Full exception + traceback go to server logs only; client sees a generic message.
        _logger.error("create_invoice failed: %s", e, exc_info=True)
        raise HTTPException(status_code=500, detail="Unable to create invoice. Please try again.") from e


def _supplier_registration(db, firm_id: str, client_id: str, data: dict, client_rec: dict):
    """The registration an invoice is issued under and the state it is supplied from (POST-B-091): the chosen additional
    registration's state, or for the main registration the client's own chain (`place_of_supply.supplier_state_code`), as before."""
    registration = document_registration.choose(db, firm_id, client_id, data.get("registration_gstin"), on=data["invoice_date"])
    return registration, registration.state_code or place_of_supply.supplier_state_code(client_rec) or ""


def _refuse_a_contradiction(row: dict) -> None:
    """422 where an invoice, as it will be stored, says one thing of itself and carries another: its supply type or reverse charge against its tax
    (SALES-16), and an e-commerce operator who pays the tax against the same (POST-B-094)."""
    said = supply_classification.tax_conflict(
        supply_type=row.get("supply_type"), is_reverse_charge=row.get("is_reverse_charge"), cgst_paise=int(row.get("cgst_paise") or 0),
        sgst_paise=int(row.get("sgst_paise") or 0), igst_paise=int(row.get("igst_paise") or 0),
    ) or ecommerce_operator.problem_with_the_row(row)
    if said:
        raise HTTPException(status_code=422, detail=said)


def _the_tax_it_was_issued_with(lines: list[dict], data: dict) -> bool:
    """An invoice issued outside this product (POST-B-175) carries the tax it charged, where that is within a rupee of what the lines work out to."""
    if data.get("printed") and (data.get("currency") or "INR").upper() != "INR":
        raise HTTPException(status_code=422, detail="The tax an invoice was issued with can be given only for an invoice in rupees.")
    try:
        return printed_figures.on_an_invoice(lines, data.get("printed"))
    except printed_figures.NotRounding as why:
        raise HTTPException(status_code=422, detail=str(why)) from why


def _is_the_total_it_was_issued_for(data: dict, total_paise: int) -> None:
    there = (data.get("printed") or {}).get("total_paise")
    if there is not None and int(there) != total_paise:
        raise HTTPException(status_code=422, detail=(
            f"This invoice comes to {rupee_text(total_paise)} here and was issued for {rupee_text(int(there))}. What it was rounded by, or a line, is "
            f"not the same."))


def _invoices_customer(*, data: dict, bulk_cache: dict | None, client_id: Any, db: Any, firm_id: Any) -> tuple[Any | dict, dict]:
    """The customer the invoice names and the client's own row, refused where either is not there or the customer is switched off."""
    if bulk_cache is not None:
        customer = bulk_cache["customer"]
        client_rec = bulk_cache["client_rec"]
    else:
        # Fetch customer state code (firm- AND client-scoped -- never read
        # another firm's master, and never silently pull in a customer
        # belonging to a DIFFERENT client of the same firm, which would
        # invoice this client using another client's customer's
        # state_code/gstin/credit_days).
        cust_resp = (
            db.table("customers")
            .select("state_code, gstin, credit_days, is_active, credit_limit_paise")
            .eq("id", data["customer_id"])
            .eq("firm_id", firm_id)
            .eq("client_id", client_id)
            .limit(1)
            .execute()
        )
        customer = cust_resp.data[0] if cust_resp.data else {}
        # Fetch client state code from GSTIN (firm-scoped)
        client_resp = (
            db.table("clients")
            # BOTH columns, because `supplier_state_code` reads both and a
            # narrow projection would make its second link a silent no-op —
            # the trap `domain/accounting/opening_documents` records for
            # `is_opening` and `domain/firm/identity` for `gst_number`.
            .select("gstin, state_code")
            .eq("id", client_id)
            .eq("firm_id", firm_id)
            .limit(1)
            .execute()
        )
        client_rec = client_resp.data[0] if client_resp.data else {}
    if not customer:
        raise HTTPException(status_code=422, detail="Customer not found for this client.")
    # Business guard: never raise an invoice against a deactivated customer.
    if customer.get("is_active") is False:
        raise HTTPException(status_code=422, detail="This customer is inactive. Reactivate the customer before invoicing.")
    return client_rec, customer


def _invoices_priced_lines(*, data: dict, is_interstate: bool, lines_data: Any) -> tuple[list[dict], bool]:
    """Every line with its discount, its taxable value and its tax, and whether the tax is the one printed on a document issued elsewhere."""
    # Compute lines — use Decimal for quantity × rate_paise, cast to int immediately
    computed_lines: list[dict] = []

    # ── §15(3)(a): THE DISCOUNT COMES OFF BEFORE THE TAX ────────────────────
    # "The value of the supply shall not include any discount which is given
    # before or at the time of the supply if such discount has been duly
    # recorded in the invoice." So the gross is qty x rate, the discount is
    # subtracted, and the TAX is charged on what is left.
    #
    # Resolved for the whole document at once, and not per line in the loop
    # below, because a document-level discount is allocated pro-rata across the
    # lines and a line cannot know its own share until every line's own discount
    # is settled. domain/gst/discount.py holds the rule; this is the only place
    # the sales-invoice path calls it.
    _gross = [int(Decimal(str(l.get("quantity", 1))) * int(l.get("rate_paise", 0)))
              for l in lines_data]
    try:
        _discounts = gst_discount.apply_to_lines(
            [{"gross_paise": g,
              "discount_percent_bps": l.get("discount_percent_bps"),
              "discount_paise": l.get("discount_paise")}
             for g, l in zip(_gross, lines_data, strict=False)],
            document_percent_bps=data.get("discount_percent_bps"),
            document_amount_paise=data.get("discount_paise"),
        )
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e)) from e

    for ln, _d in zip(lines_data, _discounts, strict=False):
        qty        = ln.get("quantity", 1)
        rate_paise = int(ln.get("rate_paise", 0))
        # Model uses gst_rate_percent (e.g. 18.0), convert to bps (10000 bps = 100%)
        gst_rate_percent = float(ln.get("gst_rate_percent", 0) or ln.get("gst_rate_bps", 0) / 100)
        gst_rate_bps = int(round(gst_rate_percent * 100))

        # Integer multiplication: use Decimal for quantity precision, cast
        # immediately. This is the GROSS; taxable_paise is what is left after
        # the §15(3)(a) discount, and it is the value of supply — what the
        # journal, GSTR-1, the ledgers and the ageing all already mean by it.
        discount_paise = int(_d["discount_paise"])
        taxable_paise = int(_d["taxable_paise"])

        cgst_paise, sgst_paise, igst_paise = _compute_line_gst(
            taxable_paise, gst_rate_bps, is_interstate
        )
        # Compensation cess, on the SAME base the GST heads use — the value of
        # supply after the s.15(3)(a) discount. Compensation Act s.11(1) applies
        # CGST s.15 to this levy, so charging it on the gross would take cess on
        # money the customer was never asked for.
        _cess = compensation_cess.line_cess(
            taxable_paise=taxable_paise,
            quantity=qty,
            cess_rate_bps=int(ln.get("cess_rate_bps") or 0),
            cess_specific_paise_per_unit=int(ln.get("cess_specific_paise_per_unit") or 0),
        )
        cess_paise = _cess.cess_paise

        computed_lines.append({
            "description":    ln.get("description", ""),
            "hsn_sac":        ln.get("hsn_sac", ""),
            # WHETHER THIS IS A SUPPLY OF SERVICES (migration 411). Declared on
            # `InvoiceLineIn` since it was written and, until 411, dropped here:
            # the column did not exist, so a caller set it and the create path
            # discarded it silently.
            #
            # `.get(k)` WITHOUT a default and NO `bool()` — the three states are
            # True, False and "nobody said", and coercing the third to False
            # would assert every line is goods, which is the whole reason 411's
            # column is nullable. The e-invoice portal makes quantity and UQC
            # mandatory for GOODS and optional for services, so guessing waives
            # a particular CGST Rule 46(i) asks for or demands one it does not.
            "is_service":     ln.get("is_service"),
            "quantity":       qty,
            # A line given no unit stores none (POST-B-208): it used to be
            # stored as NOS, counted in NUMBERS, which nobody had said; the
            # GSTR-1 build now reports an absent unit on a goods line.
            "unit":           unit_recorded(ln.get("unit")),
            "rate_paise":     rate_paise,
            "gst_rate_bps":   gst_rate_bps,
            # The line's GROSS is taxable_amount_paise + discount_paise, by
            # construction — see migration 364 for why it is not a third column.
            "discount_paise": discount_paise,
            "discount_percent_bps": _d.get("discount_percent_bps"),
            "taxable_amount_paise": taxable_paise,
            "cgst_paise":     cgst_paise,
            "sgst_paise":     sgst_paise,
            "igst_paise":     igst_paise,
            # The two limbs are stored, not just the amount: a CA checking a
            # cigarette line against the Schedule needs to see the percentage
            # and the per-thousand separately, and an amount no rate produces
            # cannot be re-derived on an edit.
            "cess_rate_bps":  int(ln.get("cess_rate_bps") or 0),
            "cess_specific_paise_per_unit": int(ln.get("cess_specific_paise_per_unit") or 0),
            "cess_paise":     cess_paise,
            "line_total_paise": taxable_paise + cgst_paise + sgst_paise + igst_paise + cess_paise,
            # Pure traceability (migration 184) — see InvoiceLineIn.service_catalogue_id.
            "service_catalogue_id": ln.get("service_catalogue_id"),
            # The order line this line bills (POST-A-104, migration 589); checked above.
            "sales_order_line_id": ln.get("sales_order_line_id"),
            "charge_kind": ln.get("charge_kind"),     # freight, packing or insurance with the supply (POST-B-199)
            "cost_centre_id": ln.get("cost_centre_id"),
        })

    # The tax of an invoice already issued elsewhere is the tax it was issued with (POST-B-175), put on the lines before they are added up.
    tax_as_printed = _the_tax_it_was_issued_with(computed_lines, data)
    return computed_lines, tax_as_printed


def _invoices_totals_in_rupees(
        *, data: dict, bulk_cache: dict | None, client_id: Any, computed_lines: list[dict], db: Any, dc: DocumentCurrency, firm_id: Any,
        lines_data: Any) -> tuple[dict[str, object], bool, int, int, int, Any, int, int, int, int]:
    """The header's figures in rupees, whatever currency the lines are in, with the round-off and the columns that keep the currency itself."""
    # The cess (GST (Compensation to States) Act 2017 s.8) is its own head, kept apart from the three all the way through, because s.11(2)'s proviso
    # ring-fences its credit ("shall be utilised only towards payment of cess") and gstr3b_computer's s.49(5) set-off ladder must never see it.
    total_taxable_paise, total_cgst_paise, total_sgst_paise, total_igst_paise, total_cess_paise = printed_figures.added_up(computed_lines)
    total_discount_paise = sum(ln["discount_paise"] for ln in computed_lines)

    # The revenue ledger each line moves: its own, else its item's, else Sales (POST-B-177). A bulk import keeps what it has read.
    income_ledger.put_on(
        None if _USE_MOCK else db, firm_id or "", client_id, computed_lines, lines_data,
        cache=None if bulk_cache is None else bulk_cache.setdefault("income_ledgers", {}).setdefault(client_id, {}))

    # The line totals above are in the document (txn) currency's minor units.
    # Convert each component to base (INR) paise at the frozen rate and define the
    # base TOTAL as their SUM, so the GL balances exactly with no FX-rounding
    # account. For INR, dc is the identity ⇒ base == txn and nothing changes.
    txn_taxable, txn_total_gst = total_taxable_paise, total_cgst_paise + total_sgst_paise + total_igst_paise
    # Cess is part of what the customer OWES, so it is in the invoice total and
    # therefore in outstanding_paise (migration 278) — but it is NOT part of
    # `total_gst_paise`, which is the three s.9 heads and is what Table 6 sets
    # off. Folding cess into that figure would offer it to the s.49(5) ladder.
    txn_total     = txn_taxable + txn_total_gst + total_cess_paise
    base_taxable  = dc.to_base(total_taxable_paise)
    base_cgst     = dc.to_base(total_cgst_paise)
    base_sgst     = dc.to_base(total_sgst_paise)
    base_igst     = dc.to_base(total_igst_paise)
    base_cess     = dc.to_base(total_cess_paise)
    base_total_gst = base_cgst + base_sgst + base_igst
    base_total     = base_taxable + base_total_gst + base_cess
    # Invoice-level round-off (nearest ₹1) — OPT-IN per invoice (migration 247)
    # and INR only. When enabled it absorbs the sub-rupee GST remainder so the
    # payable total is a clean rupee, and the delta is posted to the 'Round Off'
    # ledger by journal_for_sales_invoice so the journal stays balanced. Default
    # is OFF: the invoice shows its exact calculated amount. Foreign-currency
    # invoices are never rupee-rounded regardless of the flag.
    round_off_enabled = bool(data.get("round_off_enabled", False))
    round_off_paise = (
        _round_off_paise(base_total)
        if (round_off_enabled and dc.currency == "INR")
        else 0
    )
    # Base is authoritative for the header/GL/reports; the *_paise names below now
    # carry base INR. (For INR these equal the txn values — byte-for-byte.)
    total_taxable_paise = base_taxable
    total_cgst_paise    = base_cgst
    total_sgst_paise    = base_sgst
    total_igst_paise    = base_igst
    total_cess_paise    = base_cess
    total_paise         = base_total + round_off_paise
    _is_the_total_it_was_issued_for(data, total_paise)
    if total_paise <= 0:
        raise HTTPException(status_code=422, detail="Invoice total must be positive.")

    # Currency columns written to the invoice (INR identity leaves them inert).
    _ccy_cols = {
        "txn_currency":     dc.currency,
        "exchange_rate":    str(dc.rate),
        "txn_taxable":      txn_taxable,
        "txn_total_gst":    txn_total_gst,
        # For INR, dc is identity so txn == base; keep txn_total consistent with
        # the rounded base total. round_off_paise is 0 for foreign currency.
        "txn_total":        txn_total + round_off_paise,
        "rate_source":      dc.rate_source,
        "rate_type":        dc.rate_type,
        "rate_date":        dc.rate_date,
        "rate_selected_by": dc.rate_selected_by,
        "rate_overridden":  dc.rate_overridden,
    }
    return _ccy_cols, round_off_enabled, round_off_paise, total_cess_paise, total_cgst_paise, total_discount_paise, total_igst_paise, total_paise, total_sgst_paise, total_taxable_paise


def _invoice_in_mock_mode(
        *, data: dict, current_user: dict, _ccy_cols: dict[str, object], client_id: Any, computed_lines: list[dict], eff_credit_days: int | None,
        eff_due_date: str | None, effective_supply_state: str, firm_id: Any, invoice_no: Any, is_interstate: bool, numbering_warning: str | None,
        round_off_enabled: bool, round_off_paise: int, tax_as_printed: bool, total_cess_paise: int, total_cgst_paise: int, total_discount_paise: Any,
        total_igst_paise: int, total_paise: int, total_sgst_paise: int, total_taxable_paise: int) -> dict:
    """The invoice as mock mode keeps it: a dict in a list."""
    invoice_id = str(uuid.uuid4())
    invoice = {
        "id":                    invoice_id,
        "firm_id":               firm_id,
        "client_id":             client_id,
        "customer_id":           data["customer_id"],
        "invoice_no":            invoice_no,
        "invoice_date":          data["invoice_date"],
        "due_date":              eff_due_date,
        "credit_days":           eff_credit_days,
        "supply_state_code":     effective_supply_state,
        "is_interstate":         is_interstate,
        # GSTR-1 classification (migration 268). Omitted means an
        # ordinary domestic taxable sale — the column defaults say so,
        # and that is what every invoice was treated as before.
        "supply_type":           data.get("supply_type") or "taxable",
        "invoice_type":          data.get("invoice_type") or "Regular",
        "is_reverse_charge":     bool(data.get("is_reverse_charge") or False),
        "ecommerce_supply":      data.get("ecommerce_supply"),
        "ecommerce_gstin":       data.get("ecommerce_gstin"),
        "delivery_address":      data.get("delivery_address"),
        "destination_country":   data.get("destination_country"),
    # Table 6A's shipping bill (migration 349). Written for every invoice,
    # not only an export: reclassifying a domestic sale to an export later
    # must not have to remember to bring these with it, and NULL is the
    # accurate value on a sale that has none.
    "shipping_bill_no":      data.get("shipping_bill_no") or None,
    "shipping_bill_date":    data.get("shipping_bill_date") or None,
    "port_code":             data.get("port_code") or None,
        "reference_no":          data.get("reference_no"),
        # The footer line the customer was shown (§15(3)(a)). Summed from
        # the lines rather than taken from the request, so the header can
        # never disagree with the figures the tax was charged on.
        "discount_paise":        total_discount_paise,
        "discount_percent_bps":  data.get("discount_percent_bps"),
        "taxable_amount_paise":  total_taxable_paise,
        "cgst_paise":            total_cgst_paise,
        "sgst_paise":            total_sgst_paise,
        "igst_paise":            total_igst_paise,
        "cess_paise":            total_cess_paise,
        "total_paise":           total_paise,
        "total_gst_paise":       total_cgst_paise + total_sgst_paise + total_igst_paise,
        "round_off_paise":       round_off_paise, "tax_as_printed": tax_as_printed,
        "round_off_enabled":     round_off_enabled,
        "paid_paise":            0,
        "status":                "draft",
        "notes":                 data.get("notes", ""),
        "attachments":           data.get("attachments") or [],
        "created_by":            current_user.get("auth_user_id"),
        "created_at":            datetime.now(timezone.utc).isoformat(),
        **_ccy_cols,
        "lines":                 computed_lines,
    }
    MOCK_SALES_INVOICES.append(invoice)
    for ln in computed_lines:
        ln["id"] = str(uuid.uuid4())
        ln["sales_invoice_id"] = invoice_id
        MOCK_SALES_INVOICE_LINES.append(ln)
    # Advisory only, and never stored: there is no column for it and there
    # should not be. It describes the moment the number was chosen.
    invoice["numbering_warning"] = numbering_warning
    # Mock mode has no customers table, so there is no limit to read and
    # the answer is `not_set` — the SAME SHAPE the real branch returns, so
    # a screen written against one works against the other.
    invoice["credit_limit"] = credit_limit.assess(
        limit_paise=None, outstanding_paise=0,
        invoice_paise=total_paise).as_dict()
    return invoice


def _invoice_row(
        *, data: dict, current_user: dict, _ccy_cols: dict[str, object], client_id: Any, dc: DocumentCurrency, eff_credit_days: int | None,
        eff_due_date: str | None, effective_supply_state: str, firm_id: Any, invoice_no: Any, is_interstate: bool,
        registration: document_registration.DocumentRegistration | Any, round_off_enabled: bool, round_off_paise: int, tax_as_printed: bool,
        total_cess_paise: int, total_cgst_paise: int, total_discount_paise: Any, total_igst_paise: int, total_paise: int, total_sgst_paise: int,
        total_taxable_paise: int) -> dict:
    """The header as `client_sales_invoices` holds it."""
    return {
        "firm_id":               firm_id,
        "client_id":             client_id,
        "customer_id":           data["customer_id"],
        "registration_gstin":    registration.stored,
        "invoice_no":            invoice_no,
        "invoice_date":          data["invoice_date"],
        "due_date":              eff_due_date,
        "credit_days":           eff_credit_days,
        "supply_state_code":     effective_supply_state,
        "is_interstate":         is_interstate,
        # GSTR-1 classification (migration 268). Omitted means an
        # ordinary domestic taxable sale — the column defaults say so,
        # and that is what every invoice was treated as before.
        "supply_type":           data.get("supply_type") or "taxable",
        "invoice_type":          data.get("invoice_type") or "Regular",
        "is_reverse_charge":     bool(data.get("is_reverse_charge") or False),
        # Whether an e-commerce operator stands between the client and the customer, and who pays the tax (migration 920).
        "ecommerce_supply":      data.get("ecommerce_supply"),
        "ecommerce_gstin":       data.get("ecommerce_gstin"),
        # Where the goods go (migration 930).
        "delivery_address":      data.get("delivery_address"),
        "destination_country":   data.get("destination_country"),
        # Table 6A's shipping bill (migration 349). Written for every invoice,
        # not only an export: reclassifying a domestic sale to an export later
        # must not have to remember to bring these with it, and NULL is the
        # accurate value on a sale that has none.
        "shipping_bill_no":      data.get("shipping_bill_no") or None,
        "shipping_bill_date":    data.get("shipping_bill_date") or None,
        "port_code":             data.get("port_code") or None,
        "reference_no":          data.get("reference_no"),
        # See above — summed from the lines, never taken from the request, and in rupees like every other column of the header.
        "discount_paise":        dc.to_base(total_discount_paise),
        "discount_percent_bps":  data.get("discount_percent_bps"),
        "taxable_amount_paise":  total_taxable_paise,
        "cgst_paise":            total_cgst_paise,
        "sgst_paise":            total_sgst_paise,
        "igst_paise":            total_igst_paise,
        "cess_paise":            total_cess_paise,
        "total_paise":           total_paise,
        "total_gst_paise":       total_cgst_paise + total_sgst_paise + total_igst_paise,
        "round_off_paise":       round_off_paise, "tax_as_printed": tax_as_printed,
        # The id it had in the books it is imported from (POST-B-175). No request carries one, nor `printed`.
        "source_key":            data.get("source_key"),
        "source_bills":          data.get("source_bills"),
        "round_off_enabled":     round_off_enabled,
        "paid_paise":            0,
        "status":                "draft",
        "notes":                 data.get("notes", ""),
        "attachments":           data.get("attachments") or [],
        "created_by":            current_user.get("auth_user_id"),
        "created_at":            datetime.now(timezone.utc).isoformat(),
        **_ccy_cols,
    }


def _write_the_invoices_lines(*, client_id: Any, computed_lines: list[dict], db: Any, firm_id: Any, invoice: Any) -> Any:
    """The lines under a header just written; if they are refused, the header is taken away again."""
    invoice_id = invoice.get("id", str(uuid.uuid4()))

    # Insert lines
    line_payloads = []
    for ln in computed_lines:
        line_payloads.append({
            # FK column per migration 050 is sales_invoice_id (not invoice_id)
            "sales_invoice_id":      invoice_id,
            "description":           ln["description"],
            "hsn_sac":               ln["hsn_sac"],
            "quantity":              ln["quantity"],
            "unit":                  ln["unit"],
            "rate_paise":            ln["rate_paise"],
            "gst_rate_bps":          ln["gst_rate_bps"],
            "discount_paise":        ln["discount_paise"],
            "discount_percent_bps":  ln["discount_percent_bps"],
            "taxable_amount_paise":  ln["taxable_amount_paise"],
            "cgst_paise":            ln["cgst_paise"],
            "sgst_paise":            ln["sgst_paise"],
            "igst_paise":            ln["igst_paise"],
            "cess_rate_bps":         ln["cess_rate_bps"],
            "cess_specific_paise_per_unit": ln["cess_specific_paise_per_unit"],
            "cess_paise":            ln["cess_paise"],
            "line_total_paise":      ln["line_total_paise"],
            "service_catalogue_id":  ln["service_catalogue_id"],
            "income_account_id":     ln["income_account_id"],
            "is_service":            ln["is_service"],
            "sales_order_line_id":   ln["sales_order_line_id"],
            "charge_kind":           ln["charge_kind"],
            "cost_centre_id":        ln["cost_centre_id"],
        })
    # Atomicity: PostgREST exposes no multi-statement transaction here, so if
    # the line insert fails we compensate by deleting the just-created header.
    # This guarantees we never leave an orphan invoice (header with no lines).
    try:
        lines_resp = privileged_for(db).table("client_sales_invoice_lines").insert(line_payloads).execute()
    except Exception:
        privileged_for(db).table("client_sales_invoices").delete().eq("id", invoice_id).eq("firm_id", firm_id).eq("client_id", client_id).execute()
        raise
    invoice["lines"] = lines_resp.data or computed_lines
    return invoice_id


def _create_invoice_core(data: dict, current_user: dict, bulk_cache: Optional[dict] = None) -> dict:
    """Shared invoice-creation logic used by both create_invoice and the bulk
    import endpoint below — extracted verbatim (no behavior change for a
    single create: bulk_cache is always None there) so the CSV importer can
    create many invoices in ONE request instead of firing one POST per
    invoice. Raises HTTPException on failure; returns the created invoice
    dict (with lines) on success.

    bulk_cache (bulk import only — see bulk_create_invoices, which pre-fetches
    it once per request instead of once per invoice):
      "customer": this invoice's customer row (already resolved by the caller,
        scoped to BOTH firm_id and this invoice's own client_id)
      "client_rec": the selling client's row (shared across the whole batch)
      "existing_invoice_nos": mutable set of invoice_nos already taken for
        this client — checked and updated here instead of a per-invoice query,
        which also catches an intra-batch duplicate the CSV mapper missed.
    Skips the per-invoice HSN-preference/audit/timeline writes in bulk mode —
    all three are documented non-fatal, best-effort UX/audit metadata (never
    read by GST/journal/report code); bulk_create_invoices writes one summary
    audit + timeline entry for the whole batch afterward instead."""
    lines_data = data.get("lines", [])
    if not lines_data:
        raise HTTPException(status_code=422, detail="At least one line item is required")

    firm_id    = current_user.get("firm_id")
    client_id  = data["client_id"]
    invoice_no = data["invoice_no"]  # shape already validated by SalesInvoiceIn
    # ONE STATED PLACE OF SUPPLY, from either spelling of the field.
    # `SalesInvoiceIn` declares `supply_state_code` AND `place_of_supply` and
    # refuses a request whose two disagree, so the `or` here cannot silently
    # pick a side. Until SALES-31 the real branch read only the first and the
    # mock branch read both, which is a divergence a test suite structurally
    # cannot see.
    supply_state_code = (data.get("supply_state_code")
                         or data.get("place_of_supply") or "")

    customer: dict = {}
    if _USE_MOCK:
        # Mock mode has no clients table; the fixture firm sits in Maharashtra.
        registration, client_state_code, db = document_registration.MAIN, "27", cast(Any, None)
    else:
        from core.supabase_client import get_supabase
        db = get_supabase()

        client_rec, customer = _invoices_customer(data=data, bulk_cache=bulk_cache, client_id=client_id, db=db, firm_id=firm_id)
        # THE CLIENT'S OWN STATE HAS TWO SOURCES AND THIS READ ONLY ONE.
        # `_get_state_code_from_gstin` alone answers "" for an UNREGISTERED
        # client — who has no GSTIN by definition and may well have
        # `clients.state_code` recorded — and an empty supplier state makes
        # every sale intra-State whatever the customer's state is.
        # `place_of_supply.supplier_state_code` is the authority and has
        # carried the chain since it was written: the GSTIN first, because
        # CGST §25 makes its first two characters the registration's state,
        # then the recorded column.
        # WHICH OF THE CLIENT'S REGISTRATIONS ISSUES IT (POST-B-091): an invoice under an additional registration is supplied from
        # that registration's state, so the supplier's state, and with it IGST against CGST and SGST, is the registration's. None
        # chosen is the main registration and reads nothing.
        registration, client_state_code = _supplier_registration(db, firm_id, client_id, data, client_rec)

    if bulk_cache is not None:
        # Rule 46(b) applies to an imported number exactly as it does to a typed
        # one. DEFENCE IN DEPTH, honestly labelled: `SalesInvoiceIn`'s field
        # validator has already refused an illegal number on both routes into
        # this function today, and delegates to the same module this does. What
        # this adds is that bulk deliberately does NOT call
        # `_assert_invoice_no_available` — so without it the two paths would
        # differ in which guards they name, and the next hand-built caller of
        # `_create_invoice_core` (there is precedent: the recurring generator
        # builds its own row) would inherit the shorter list.
        _assert_invoice_no_legal(invoice_no)
        if invoice_no in bulk_cache["existing_invoice_nos"]:
            raise HTTPException(status_code=409, detail=f"Invoice number '{invoice_no}' already exists for this client.")
        bulk_cache["existing_invoice_nos"].add(invoice_no)
    else:
        _assert_invoice_no_available(None if _USE_MOCK else db, firm_id, client_id, invoice_no)

    # EVERY LINE NAMES AN ITEM OF THIS CLIENT (POST-A-246). The posting paths look an item up under the firm AND the client, so
    # a line naming a sibling's item would otherwise issue, post revenue and GST, and move no stock. In a bulk import the
    # batch keeps the set it has already found, so it costs one read per distinct item and not one per invoice.
    # And a line that bills an order line bills one of this client's, with that much left unbilled (POST-A-104): asked by the same call.
    assert_items_are_the_clients(
        None if _USE_MOCK else db, firm_id or "", client_id, lines_data,
        known=None if bulk_cache is None else bulk_cache.setdefault("owned_items", {}).setdefault(client_id, set()),
        customer_id=data.get("customer_id"))

    # RULE 46(b)'s CONSECUTIVE LIMB, SAID ONCE, AT THE MOMENT THE NUMBER IS
    # CHOSEN. A warning and not a refusal — `domain/gst/invoice_series.py`
    # records why, and the short version is that a gap has legitimate causes (a
    # series carried over mid-year, a cancelled invoice, a second series Rule
    # 46(b) expressly allows) and refusing would make the product wrong about
    # practices that are right.
    #
    # Computed BEFORE the insert, because afterwards this invoice's own number
    # is the highest in the series and there is no longer a gap to see.
    #
    # NOT in bulk mode, and that is the same call the HSN/audit/timeline writes
    # below make: it would be one query per imported row, and an import is
    # precisely the case where a gap is expected — warning on every line of a
    # CSV is noise that teaches a CA to ignore the warning that matters.
    numbering_warning = None
    if bulk_cache is None:
        numbering_warning = sales_numbering_service.gap_notice(
            None if _USE_MOCK else db, firm_id or "", client_id, invoice_no,
            invoice_date=data.get("invoice_date"),
            existing=[inv.get("invoice_no") or "" for inv in MOCK_SALES_INVOICES
                      if inv.get("firm_id") == firm_id and inv.get("client_id") == client_id
                      and not inv.get("deleted_at")] if _USE_MOCK else None,
        )

    # Effective place of supply. THE CUSTOMER'S GSTIN IS A THIRD SOURCE, and it
    # is the best one where the state code is blank: CGST §25 makes the first
    # two characters of a GSTIN the registration's state, so a registered
    # customer always carries their own place of supply whether or not anyone
    # filled the field in. Falling straight to "" was how an invoice reached
    # issue with no place of supply at all (SALES-29) — and Rule 46(n) requires
    # it on the document.
    # FOUR SOURCES, IN THE ORDER THE STATUTE PUTS THEM, and the last is the one
    # that makes this answerable rather than merely checked:
    #
    #   1. what the CA typed on the invoice;
    #   2. the customer's recorded state;
    #   3. the customer's GSTIN — CGST §25 makes its first two characters the
    #      registration's state, so a REGISTERED customer always carries their
    #      own place of supply whether or not anybody filled the field in;
    #   4. THE CLIENT'S OWN STATE. IGST §12(2)(b)(ii): where the recipient is
    #      unregistered and no address is on record, the place of supply is the
    #      location of the SUPPLIER. That is the ordinary over-the-counter B2C
    #      sale, and it is a rule rather than a guess — without it, requiring a
    #      place of supply at issue would block billing an unregistered walk-in
    #      customer, which is most of a retail client's day.
    #
    # The chain is `domain/gst/place_of_supply.recipient_place_of_supply` and
    # BOTH branches call it — it used to be this expression inline, with the
    # mock branch answering the same question its own way six lines earlier.
    effective_supply_state, _pos_source = place_of_supply.recipient_place_of_supply(
        stated=supply_state_code,
        customer=customer,
        supplier_state=client_state_code,
    )

    # WHETHER THIS IS INTER-STATE IS NOT ONLY A QUESTION ABOUT STATES.
    # This was `client_state_code != effective_supply_state` with the request's
    # own flag OR-ed in front — IGST §§7 and 8, right for an ordinary domestic
    # supply and wrong for the two classes IGST §7(5) makes inter-State by
    # statute whatever the geography. A supply to an SEZ unit inside the
    # supplier's own state compared EQUAL and booked CGST + SGST; an export to
    # a buyer with no GSTIN and no state fell through `recipient_place_of_supply`
    # to the SUPPLIER's state, compared equal, and did the same.
    # `domain/gst/inter_state` asks the treatment first and the states second,
    # and carries the sentence saying which rule decided.
    _supply_treatment = _gst_treatment_for(data)
    is_interstate, _inter_state_reason = _inter_state.is_inter_state(
        gst_treatment=_supply_treatment,
        supplier_state_code=client_state_code,
        place_of_supply=effective_supply_state,
        stated=data.get("is_inter_state"),
    )

    # ── Multi-Currency (Phase 3): resolve + freeze the document currency ──────
    # INR / feature-off → identity (behaviour unchanged). For a foreign currency
    # this validates policy + master + rate and freezes the booking rate; the
    # line rate_paise below are then that currency's minor units.
    from domain.currency.document_currency import resolve_document_currency, identity_currency
    req_ccy = (data.get("currency") or "INR").strip().upper()
    if _USE_MOCK or req_ccy == "INR":
        dc = identity_currency(data["invoice_date"])
    else:
        _firm_row = (db.table("firms").select("multi_currency_entitled").eq("id", firm_id).limit(1).execute().data or [None])[0]
        _client_mc = (db.table("clients").select("functional_currency, multi_currency_enabled").eq("id", client_id).eq("firm_id", firm_id).limit(1).execute().data or [None])[0]
        dc = resolve_document_currency(
            db, _firm_row, _client_mc, currency=req_ccy,
            exchange_rate=data.get("exchange_rate"), rate_date=data["invoice_date"],
            rate_selected_by=current_user.get("id"))

    computed_lines, tax_as_printed = _invoices_priced_lines(data=data, is_interstate=is_interstate, lines_data=lines_data)
    _ccy_cols, round_off_enabled, round_off_paise, total_cess_paise, total_cgst_paise, total_discount_paise, total_igst_paise, total_paise, total_sgst_paise, total_taxable_paise = _invoices_totals_in_rupees(
        data=data, bulk_cache=bulk_cache, client_id=client_id, computed_lines=computed_lines, db=db, dc=dc, firm_id=firm_id, lines_data=lines_data)

    # Snapshot credit terms onto the invoice. The customer's credit_days is the
    # DEFAULT; an explicit due_date or credit_days on the request overrides it.
    # Storing the resolved values here means later edits to the customer's
    # Credit Days never change this (or any existing) invoice.
    eff_due_date, eff_credit_days = _resolve_credit_terms(
        data["invoice_date"], data.get("due_date"), data.get("credit_days"),
        customer.get("credit_days"),
    )

    # Validate posting date is not in a locked financial year (migration 020).
    # Memoized per FY within a bulk batch (bulk_cache carries the cache dict)
    # — see validate_posting_date_cached's docstring.
    period_validation_service.validate_posting_date_cached(
        firm_id or "", data["invoice_date"],
        bulk_cache.get("locked_fy_cache") if bulk_cache is not None else None,
    )
    # ...and not inside a period whose return has already been filed. The FY
    # lock above is the CA's own switch; this is the portal's. A new invoice
    # dated inside a filed GSTR-1 belongs to a return that can no longer accept
    # it (CGST §37 — corrections go in a later period's amendment tables).
    # Memoized per (client, date) within a bulk batch, which is a DIFFERENT
    # cache from the FY one above: that key is the firm's year, and a filed
    # return is a fact about one client and one month.
    if not _USE_MOCK:
        from core.supabase_client import get_supabase
        period_lock_service.assert_open(
            get_supabase(), firm_id or "", data.get("client_id"), data.get("invoice_date"),
            bulk_cache.get("period_lock_cache") if bulk_cache is not None else None, outward=True)

    # WHAT THE INVOICE DECLARES HAS TO MATCH THE TAX IT CARRIES (SALES-16).
    # `supply_type` and `is_reverse_charge` were stored and never consulted, so
    # a CA could tick "Exempt" — or "Reverse charge" — and leave the lines at
    # 18%: the ledger charged the tax, and GSTR-1 declared a value-only nil
    # supply or an rchrg=Y row telling the portal the CUSTOMER owes it. See
    # domain/gst/supply_classification for the two statutes and why zero-rated
    # is deliberately not among them.
    _refuse_a_contradiction({**data, "cgst_paise": total_cgst_paise, "sgst_paise": total_sgst_paise, "igst_paise": total_igst_paise})

    if _USE_MOCK:
        return _invoice_in_mock_mode(
            data=data, current_user=current_user, _ccy_cols=_ccy_cols, client_id=client_id, computed_lines=computed_lines,
            eff_credit_days=eff_credit_days, eff_due_date=eff_due_date, effective_supply_state=effective_supply_state, firm_id=firm_id,
            invoice_no=invoice_no, is_interstate=is_interstate, numbering_warning=numbering_warning, round_off_enabled=round_off_enabled,
            round_off_paise=round_off_paise, tax_as_printed=tax_as_printed, total_cess_paise=total_cess_paise, total_cgst_paise=total_cgst_paise,
            total_discount_paise=total_discount_paise, total_igst_paise=total_igst_paise, total_paise=total_paise, total_sgst_paise=total_sgst_paise,
            total_taxable_paise=total_taxable_paise)

    # ── The customer's credit position (SALES-25 b, migration 414) ──────────
    #
    # ASSESSED BEFORE THE INSERT and never after: a block has to happen while
    # there is still nothing to undo. It is a COMMERCIAL term and not a
    # statutory one — it changes no figure on this invoice, its tax or its
    # journal — so it is computed here, attached to the response, and refuses
    # only where the firm asked for a refusal.
    #
    # An OPENING document is never refused whatever the switch says: it records
    # a balance the client arrived with, and refusing it would make a migration
    # impossible for the clients who most need one (ACC-14's reasoning), on the
    # very documents that push a customer past a limit somebody just typed in.
    from services import customer_credit_service as _credit
    credit_assessment = _credit.assess_invoice(
        db, firm_id, client_id, data["customer_id"], total_paise,
        customer=customer, is_opening=bool(data.get("is_opening")))
    if credit_assessment.blocks:
        raise HTTPException(status_code=422, detail=credit_assessment.message)

    invoice_payload = _invoice_row(
        data=data, current_user=current_user, _ccy_cols=_ccy_cols, client_id=client_id, dc=dc, eff_credit_days=eff_credit_days,
        eff_due_date=eff_due_date, effective_supply_state=effective_supply_state, firm_id=firm_id, invoice_no=invoice_no, is_interstate=is_interstate,
        registration=registration, round_off_enabled=round_off_enabled, round_off_paise=round_off_paise, tax_as_printed=tax_as_printed,
        total_cess_paise=total_cess_paise, total_cgst_paise=total_cgst_paise, total_discount_paise=total_discount_paise,
        total_igst_paise=total_igst_paise, total_paise=total_paise, total_sgst_paise=total_sgst_paise, total_taxable_paise=total_taxable_paise)

    # invoice_no is manual (CA-typed) and already duplicate-checked above;
    # the UNIQUE(firm_id, client_id, invoice_no) constraint (migration 151)
    # is still the final backstop for a genuine concurrent race — translate
    # that into the same friendly message rather than a raw 500. Unlike
    # auto-generated document numbers (services.numbering.insert_with_number),
    # retrying with a DIFFERENT number would silently override what the CA typed.
    from services.numbering import is_unique_violation
    try:
        # The header is written as the API, after the checks above, and names its firm and client in the row (the signed-in role
        # holds no write on it once the grant is taken away, POST-A-335).
        ins_resp = privileged_for(db).table("client_sales_invoices").insert(invoice_payload).execute()
        invoice = (ins_resp.data or [invoice_payload])[0]
    except HTTPException:
        raise
    except Exception as e:
        if is_unique_violation(e):
            raise HTTPException(status_code=409, detail=f"Invoice number '{invoice_no}' already exists for this client.") from e
        raise
    invoice_id = _write_the_invoices_lines(client_id=client_id, computed_lines=computed_lines, db=db, firm_id=firm_id, invoice=invoice)

    # Per-invoice HSN-preference/audit/timeline writes — skipped in bulk mode
    # (see the bulk_cache docstring above): bulk_create_invoices writes one
    # summary audit + timeline entry for the whole batch instead of firm_id/
    # client_id-identical rows repeated once per imported invoice.
    if bulk_cache is None:
        # Learn HSN/SAC choices for smart suggestions (UX only; non-fatal).
        _record_hsn_preferences(db, firm_id or "", client_id, computed_lines)

        log_event(
            firm_id, "sales_invoice", invoice_id,
            "create", actor_id=current_user.get("auth_user_id"),
            actor_email=current_user.get("email"), new_data=invoice,
        )
        timeline_service.log(
            client_id, "accounting", "Sales Invoice Created",
            f"Invoice {invoice.get('invoice_no', '')} for {rupee_whole_text(invoice.get('total_paise', 0))} created (draft)",
            "info", firm_id=firm_id or "",
            entity_type="sales_invoice", entity_id=invoice_id,
            amount_paise=invoice.get("total_paise"), actor_id=current_user.get("auth_user_id"),
        )
    # Advisory only, and never stored — see the mock branch above.
    invoice["numbering_warning"] = numbering_warning
    # ALWAYS PRESENT, even when nobody recorded a limit. A key that appears
    # only on a breach is a key a screen has to guess the meaning of, and
    # `state: "not_set"` is a different answer from "there is no problem".
    invoice["credit_limit"] = credit_assessment.as_dict()
    return invoice


class _BulkInvoicesIn(BaseModel):
    invoices: list[dict]
    #: The file's rates are the price of one unit INCLUDING GST (POST-A-587 (3)). Off unless the importer says so, so every
    #: existing file reads exactly as before.
    rates_include_gst: bool = False


class InclusiveRateIn(BaseModel):
    """What a person typed to have a GST-inclusive price worked back (POST-A-490). Paise and basis points, as everywhere."""
    client_id: str
    #: The figure typed, including GST: the price of one unit, or of the whole line, per `basis`.
    inclusive_paise: int
    basis: Literal["unit", "line"]
    quantity: float = 1.0
    gst_rate_bps: int
    #: The line's own discount as typed on the line, if it has one (the same two fields a line carries).
    discount_percent_bps: Optional[int] = None
    discount_paise: Optional[int] = None
    #: Whether the line carries compensation cess. Such a line is refused in words, not answered without the cess.
    has_cess: bool = False


@router.post("/inclusive-rate")
def inclusive_rate(
    data: InclusiveRateIn,
    current_user: dict = Depends(rbac("accounting", "write")),
):
    """The unit rate before GST that a GST-inclusive figure stands for, with the line it gives, as the invoice will
    compute it (`domain/sales/inclusive_price` has the whole account, and why an exact rate does not always exist).

    IT COMPUTES AND WRITES NOTHING. The person reads the answer and, if they accept it, the rate goes into the line's
    rate box and the line is saved like any other, so CGST s.15's value of supply, the tax, the journal and GSTR-1 are
    untouched by this route. It asks `accounting:write` because it is a tool of the invoice editor and of nobody who
    cannot raise an invoice, and it asserts the client the caller named, as every route in this router does.
    """
    assert_client_access(current_user, data.client_id)
    try:
        answer = inclusive_price.rate_for_inclusive(
            inclusive_paise=data.inclusive_paise, basis=data.basis, quantity=data.quantity,
            gst_rate_bps=data.gst_rate_bps, discount_percent_bps=data.discount_percent_bps,
            discount_paise=data.discount_paise, has_cess=data.has_cess)
    except inclusive_price.CannotWorkBack as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from None
    return api_response(True, answer.as_dict())


@router.post("/bulk")
def bulk_create_invoices(
    payload: _BulkInvoicesIn,
    current_user: dict = Depends(rbac("accounting", "write")),
):
    """Create many sales invoices in ONE request.

    The CSV importer used to fire one POST /api/sales-invoices/ per invoice —
    for a 100-row import that's 100 sequential network round-trips, and it
    multiplies badly when many firms import concurrently. This endpoint loops
    the exact same _create_invoice_core logic server-side, so N round-trips
    collapse to roughly 1 for the WHOLE batch: the customer/client rows and
    the set of already-used invoice numbers are pre-fetched ONCE here
    (bulk_cache) instead of once per invoice inside _create_invoice_core —
    at a few thousand rows, that per-invoice version is the difference
    between a few seconds and tens of minutes (almost certainly past any
    request timeout, and with no way to tell how much of the batch actually
    landed if it does). A bad row is reported per-item and does not abort the
    rest of the batch — matches the existing CSV-import UX (partial success
    with a per-row error list).
    """
    _assert_batch_scope(current_user, [r.get("client_id") if isinstance(r, dict) else None for r in payload.invoices])
    items = payload.invoices
    created: list[dict] = []
    errors: list[dict] = []
    firm_id = current_user.get("firm_id")

    # Parse/validate every row up front so the pre-fetch below only has to
    # cover rows that will actually reach _create_invoice_core.
    parsed: list[tuple[int, str, SalesInvoiceIn]] = []
    # Each rate worked back to the rate before GST by the editors' own rule, before the row is read, when the file's rates
    # include GST (POST-A-587); otherwise every row passes through as before. Read with a default, so a caller that builds
    # its own payload object and says nothing (a direct call) means before GST.
    rows, errors, notes = inclusive_price.prepare_imported_rows(
        items, rates_include_gst=getattr(payload, "rates_include_gst", False), number_key="invoice_no", label_word="Invoice")
    for i, invoice_no, raw in rows:
        try:
            parsed.append((i, invoice_no, SalesInvoiceIn(**raw)))
        except PydanticValidationError as e:
            errors.append({"index": i, "invoice_no": invoice_no, "error": validation_sentence(e, "Invalid invoice data")})

    customers_by_id: dict = {}
    clients_by_id: dict = {}
    # client_id -> set(invoice_no already taken) — scoped per client to match
    # the real UNIQUE(firm_id, client_id, invoice_no) constraint (migration
    # 151); shared/mutated across the loop below so an intra-batch duplicate
    # (two rows with the same invoice_no the CSV mapper somehow let through)
    # is caught the same way a pre-existing one is.
    existing_invoice_nos_by_client: dict = {}
    if parsed and not _USE_MOCK:
        from core.supabase_client import get_supabase
        db = get_supabase()
        client_ids = list({p[2].client_id for p in parsed})
        customer_ids = list({p[2].customer_id for p in parsed})
        CHUNK = 200  # stay well under any PostgREST IN-list/URL-length limit
        for i in range(0, len(customer_ids), CHUNK):
            chunk = customer_ids[i:i + CHUNK]
            # Scoped by client_id (not just firm_id) so a batch row can never
            # resolve a customer belonging to a DIFFERENT client of the same
            # firm — keyed by (client_id, customer_id), the same compound key
            # _create_invoice_core now requires for the single-invoice path.
            resp = (db.table("customers")
                    .select("id, client_id, state_code, gstin, credit_days, is_active, credit_limit_paise")
                    .eq("firm_id", firm_id).in_("id", chunk).in_("client_id", client_ids).execute())
            for r in (resp.data or []):
                customers_by_id[(r["client_id"], r["id"])] = r
        for i in range(0, len(client_ids), CHUNK):
            chunk = client_ids[i:i + CHUNK]
            # BOTH columns — the bulk path places the client through the same
            # `supplier_state_code` chain the single path does, and a narrow
            # projection would make its second link a silent no-op for
            # IMPORTED invoices only. A cache that drops a column is a
            # divergence between one invoice and a hundred, which is the kind
            # of defect a suite structurally cannot see: both paths pass their
            # own tests.
            resp = db.table("clients").select("id, gstin, state_code").eq("firm_id", firm_id).in_("id", chunk).execute()
            for r in (resp.data or []):
                clients_by_id[r["id"]] = r
        for cid in client_ids:
            # deleted_at filter — same reasoning as _assert_invoice_no_available:
            # a deleted invoice's number is free to reuse, including via import.
            resp = (db.table("client_sales_invoices").select("invoice_no")
                    .eq("firm_id", firm_id).eq("client_id", cid).is_("deleted_at", "null").execute())
            existing_invoice_nos_by_client[cid] = {r["invoice_no"] for r in (resp.data or [])}
    elif parsed and _USE_MOCK:
        for cid in {p[2].client_id for p in parsed}:
            existing_invoice_nos_by_client[cid] = {
                inv.get("invoice_no") for inv in MOCK_SALES_INVOICES
                if inv.get("firm_id") == firm_id and inv.get("client_id") == cid and not inv.get("deleted_at")
            }

    # Locked-FY status is firm-wide and cannot change mid-request — shared and
    # mutated across the whole loop (see validate_posting_date_cached) so a
    # batch spanning 2 financial years costs 2 RPC calls, not one per invoice.
    locked_fy_cache: dict = {}
    # The client lock is the same question at a finer grain — one answer per
    # (client, date) rather than per FY, since a filed GSTR-1 closes a month.
    # An import is usually one client and a handful of dates, so this turns a
    # round trip per row into a round trip per distinct date.
    period_lock_cache: dict = {}
    # The items each client's catalogue has already been found to hold, shared across the loop (POST-A-246): a batch costs
    # one read per distinct item, not one per invoice.
    owned_items: dict = {}
    # The same for the sales ledger each item carries and the ledgers already found usable (POST-B-177).
    income_ledgers: dict = {}

    for i, invoice_no, data in parsed:
        try:
            bulk_cache = {
                "customer": customers_by_id.get((data.client_id, data.customer_id), {}),
                "client_rec": clients_by_id.get(data.client_id, {}),
                "existing_invoice_nos": existing_invoice_nos_by_client.setdefault(data.client_id, set()),
                "locked_fy_cache": locked_fy_cache,
                "period_lock_cache": period_lock_cache,
                "owned_items": owned_items,
                "income_ledgers": income_ledgers,
            }
            invoice = _create_invoice_core(data.model_dump(), current_user, bulk_cache=bulk_cache)
            created.append(invoice)
        except HTTPException as e:
            errors.append({"index": i, "invoice_no": invoice_no, "error": e.detail})
        except Exception as e:
            _logger.error("bulk_create_invoices item %d failed: %s", i, e, exc_info=True)
            errors.append({"index": i, "invoice_no": invoice_no, "error": "Unable to create this invoice. Please try again."})

    # One summary audit + timeline entry for the whole batch instead of one
    # per invoice (skipped inside _create_invoice_core for bulk_cache calls
    # — see its docstring): a bulk import's real audit-trail question is
    # "who imported N invoices and when", not N near-identical entries.
    if created:
        log_event(
            firm_id, "sales_invoice", "bulk_import", "create",
            actor_id=current_user.get("auth_user_id"), actor_email=current_user.get("email"),
            new_data={"count": len(created), "invoice_nos": [c.get("invoice_no") for c in created][:100]},
        )
        by_client: dict[str, list[dict]] = {}
        for c in created:
            by_client.setdefault(c.get("client_id", ""), []).append(c)
        for cid, invs in by_client.items():
            if not cid:
                continue
            total = sum(inv.get("total_paise", 0) for inv in invs)
            timeline_service.log(
                cid, "accounting", "Sales Invoices Imported",
                f"{len(invs)} invoice(s) imported via bulk upload, totaling {rupee_whole_text(total)}.",
                "info", firm_id=firm_id or "",
                entity_type="sales_invoice", amount_paise=total,
                actor_id=current_user.get("auth_user_id"),
            )
    return api_response(True, {"created": created, "errors": errors, "notes": notes})



def _eway_assessment(lines: list) -> dict:
    """CGST Rule 138(1) with Explanation 2 — served with the invoice.

    THE AUTHORITY IS HERE, not in the browser (SALES-17). The Compliance panel
    used to decide this itself and decided it on the pre-GST taxable value, so a
    ₹48,000 consignment at 18% — ₹56,640, over the limit — was advised as
    "usually not required". `apps/web/lib/invoices/compliance.assessEway`
    survives as a FALLBACK for the window where the frontend has redeployed
    ahead of the backend, and is pinned to this module by
    shared/eway-parity-vectors.json; the panel prefers what is served here.
    """
    from domain.gst.eway import EwayLine, assess
    return assess([
        EwayLine(
            hsn_sac=ln.get("hsn_sac"),
            taxable_amount_paise=int(ln.get("taxable_amount_paise") or 0),
            cgst_paise=int(ln.get("cgst_paise") or 0),
            sgst_paise=int(ln.get("sgst_paise") or 0),
            igst_paise=int(ln.get("igst_paise") or 0),
            # Rule 138's Explanation 2 measures the consignment value
            # INCLUDING the cess charged in the document, and the field has
            # been on EwayLine since SALES-17 waiting for a column. Migration
            # 374 gives it one, so a cess-bearing consignment is no longer
            # measured short of the ₹50,000 limit by the cess.
            cess_paise=int(ln.get("cess_paise") or 0),
            gst_rate_bps=int(ln.get("gst_rate_bps") or 0),
        )
        for ln in (lines or [])
    ]).as_dict()


def _irn_assessment(inv: dict, treatment: str, db=None,
                    firm_id: Optional[str] = None) -> dict:
    """CGST Rule 48(4) — must this supply carry an IRN? Served with the invoice.

    THE AUTHORITY IS HERE, not in the browser (SALES-18).
    `apps/web/lib/invoices/compliance.irnEligibility` was the only
    implementation of the Rule 48(4) scope test in the repository, which is the
    same defect SALES-17 was — a statutory rule with no Python twin and no
    parity vector. `domain/gst/irn_scope.assess` decides it now and
    `assessIrnScope` in the browser survives as a FALLBACK for the window where
    the frontend has redeployed ahead of the backend, pinned to this module by
    shared/irn-parity-vectors.json.

    THE TURNOVER LIMB IS THE HALF THE BROWSER CANNOT ANSWER AT ALL, which is
    why this is served rather than left mirrored. CGST §2(6) aggregate turnover
    is recorded per financial year on `client_gst_turnover` (migration 401,
    GST-17) and no screen holds it, so the panel used to decline the whole
    person-side limb with a fixed sentence on every invoice: "E-invoicing
    applies only above your firm's turnover threshold — confirm before
    generating."

    `highest_turnover_within_rule_48_4` rather than the preceding-year hop:
    Rule 48(4) reads on "any preceding financial year from 2017-18 onwards", so
    it latches. `None` where nobody has recorded one — never 0, which is a real
    turnover below every threshold — and `irn_scope` then takes the strict
    reading and names the gap.

    The treatment is PASSED IN rather than re-derived, because
    `domain/gst/treatment` is the one authority for what kind of supply an
    invoice is (SALES-19) and `get_invoice` has already asked it.
    """
    from domain.gst import goods_or_services as _goods_or_services
    from domain.gst import irp_validations as _irp_validations
    from domain.gst.irn_scope import assess

    highest = None
    client_id = inv.get("client_id")
    if db is not None and firm_id and client_id:
        from services.client_gst_turnover_service import (
            highest_turnover_within_rule_48_4,
        )
        highest = highest_turnover_within_rule_48_4(
            db, firm_id, str(client_id), str(inv.get("invoice_date") or ""))
    scope = assess(
        treatment=treatment,
        # The RECIPIENT's registration, which is what the supply limb turns on
        # for an ordinary domestic supply. The embed is the customer row.
        recipient_gstin=(inv.get("customers") or {}).get("gstin"),
        invoice_date=str(inv.get("invoice_date") or ""),
        highest_aato_paise=highest,
    ).as_dict()
    # WHAT THE PORTAL WOULD REFUSE, BESIDE WHETHER IT MUST BE ASKED (GST-32).
    #
    # Rule 48(4) says WHICH supplies need an IRN; `domain/gst/irp_validations`
    # is the separate, stricter authority for whether the IRP would accept the
    # values this one carries — its published `Document_Num` expression admits
    # a first character of a letter or 1-9 only, so `0001` is a lawful Rule
    # 46(b) number the portal refuses, and `sales_numbering_service` will
    # suggest exactly that to a firm with an empty prefix.
    #
    # ASKED ONLY WHERE THE SUPPLY LIMB IS IN SCOPE, which is `irn_scope`'s own
    # short-circuit: a B2C invoice never reaches an IRP, so reporting its
    # number format would put a portal's rule on every retail document. The
    # TURNOVER limb is deliberately not a gate — it only warns, and a client
    # about to cross the threshold wants the series fixed before they do.
    _lines = list(inv.get("lines") or [])
    scope["irp_findings"] = (
        [f.__dict__ for f in _irp_validations.assess(
            document_number=inv.get("invoice_no"),
            hsn_codes=[(ln.get("hsn_sac") or "") for ln in _lines],
            # `.get` with no default and no bool(): migration 411's column is
            # nullable and `None` is "nobody said", which the rule reports
            # rather than resolving.
            # A charge for freight or packing is sent as an item of its own, one OTH ("others"), and not as a unit nobody recorded.
            units=["OTH" if ln.get("charge_kind") else ln.get("unit") for ln in _lines],
            # RESOLVED, not read raw. The stored column is an OVERRIDE and the
            # HSN itself usually answers — a SAC is Chapter 99 of the tariff —
            # so reading `is_service` alone would report "nobody said" on every
            # line whose own code says `998313`.
            is_service_flags=[
                _goods_or_services.resolve(
                    recorded=ln.get("is_service"),
                    hsn_sac_code=ln.get("hsn_sac"))[0]
                for ln in _lines
            ],
        )]
        if scope.get("supply_in_scope") else [])
    return scope


def _gst_treatment_for(data: dict) -> str:
    """The treatment of a document being CREATED, before any tax is computed.

    `_gst_treatment` reads a STORED invoice and passes its `igst_paise`, which
    is what tells an export made on payment of tax from one made under an LUT.
    At create time that figure does not exist yet — it is what the caller is
    about to compute — so this passes zero, and the two export variants and the
    two SEZ variants collapse into one another.

    That is sound for the one question this feeds: IGST §7(5) makes BOTH export
    variants and BOTH SEZ variants inter-State, so the limb that is being
    guessed cannot change the answer. It would NOT be sound for anything that
    turns on which limb applies, which is why this is its own function with its
    own name rather than a default argument on the other one.
    """
    from domain.gst.treatment import treatment_for_invoice
    return treatment_for_invoice(
        supply_type=data.get("supply_type"),
        invoice_type=data.get("invoice_type"),
        igst_paise=0,
    )


def _gst_treatment(inv: dict) -> str:
    """The supply's treatment, DERIVED FROM THE INVOICE (SALES-19).

    The Compliance panel used to read this off the e-invoice record, which is a
    separate vocabulary captured separately — so an invoice marked zero-rated /
    SEZ showed as "Regular" until somebody also prepared an IRN, and showed
    whatever that record said if they prepared one disagreeing. The invoice's
    own `supply_type` + `invoice_type` is what GSTR-1 is built from, so it is
    what the screen is told."""
    from domain.gst.treatment import treatment_for_invoice
    return treatment_for_invoice(
        supply_type=inv.get("supply_type"),
        invoice_type=inv.get("invoice_type"),
        igst_paise=int(inv.get("igst_paise") or 0),
    )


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
    """What to look at where the boxes that decide an invoice's GSTR-1 table say different things, or null (POST-A-854). The sentence is
    `domain/gst/supply_classification`'s, asked as the invoice is typed so it is read before the invoice is issued and frozen. It reads
    no row and refuses nothing but a day that is not one. `operator_notice` is the same for an invoice through an e-commerce operator (`domain/gst/ecommerce_operator`)."""
    return api_response(True, {
        "notice": supply_classification.classification_notice(
            supply_type=supply_type, invoice_type=invoice_type, place_of_supply=place_of_supply,
            has_central_or_state_tax=has_central_or_state_tax, has_cess=has_cess),
        "operator_notice": ecommerce_operator.notice(
            kind=ecommerce_supply, invoice_date=query_day(invoice_date, "invoice_date"), tax_paise=int(has_tax))})


def _as_its_own_page_shows_it(invoice: dict, lines: list, *, db=None, firm_id: Optional[str] = None) -> dict:
    """One invoice with its lines and everything the server says of it, each notice null where there is nothing to say (`models/money_answers.SalesInvoiceDetail`)."""
    shown = {**invoice, "lines": lines, "customers": invoice.get("customers")}
    treatment = _gst_treatment(shown)
    return {
        **shown,
        "eway_assessment": _eway_assessment(lines),
        "gst_treatment": treatment,
        "cess_notice": cess_in_force.for_document(shown.get("invoice_date"), lines),
        "classification_notice": supply_classification.classification_notice_for(shown),
        "operator_notice": ecommerce_operator.notice_for(shown),
        "document_notice": supply_document_service.question_for(db, str(firm_id), shown) if db is not None else None,
        "irn_assessment": _irn_assessment(shown, treatment, db, firm_id),
        # Resolve a human "Created By" for the detail view (UX only). Prefer the
        # users table; fall back to the create event in the audit trail (covers
        # invoices created before created_by was captured). Never fatal.
        "created_by_name": _resolve_creator_name(db, str(shown["id"]), shown.get("created_by")) if db is not None else None,
    }


@router.get("/{invoice_id}", responses=answers(SalesInvoiceDetail))
def get_invoice(
    invoice_id: str,
    current_user: dict = Depends(rbac("accounting", "read")),
):
    """Get a single invoice with its line items."""
    _assert_invoice_scope(current_user, invoice_id)
    try:
        if _USE_MOCK:
            inv = next((i for i in MOCK_SALES_INVOICES if i["id"] == invoice_id), None)
            if not inv:
                raise HTTPException(status_code=404, detail=f"Invoice {invoice_id} not found")
            # No `db` in mock mode, so no recorded turnover: the answer is the
            # strict reading with the gap naming it, which is honest about a
            # fixture rather than asserting a figure nobody holds.
            return api_response(True, _as_its_own_page_shows_it(
                inv, [ln for ln in MOCK_SALES_INVOICE_LINES if ln["sales_invoice_id"] == invoice_id]))

        from core.supabase_client import get_supabase
        db = get_supabase()
        resp = (
            db.table("client_sales_invoices")
            .select("*, customers(id,name,email,gstin,phone)")
            .eq("id", invoice_id)
            .eq("firm_id", current_user.get("firm_id"))
            .is_("deleted_at", None)
            .limit(1)
            .execute()
        )
        if not resp.data:
            raise HTTPException(status_code=404, detail=f"Invoice {invoice_id} not found")
        invoice = resp.data[0]
        lines_resp = (
            db.table("client_sales_invoice_lines")
            .select("*")
            .eq("sales_invoice_id", invoice_id)
            .order("sort_order")
            .execute()
        )
        shown = _as_its_own_page_shows_it(invoice, lines_resp.data or [], db=db, firm_id=current_user.get("firm_id"))
        return api_response(True, with_its_own_decimals(db, shown))
    except HTTPException:
        raise
    except Exception as e:
        # Full exception + traceback go to server logs only; client sees a generic message.
        _logger.error("get_invoice failed: %s", e, exc_info=True)
        raise HTTPException(status_code=500, detail="Unable to complete invoice operation. Please try again.") from e


# Once an invoice is issued, only these fields may still change — none of
# them affect amount or tax, so a correction doesn't need a Credit Note.
# (line_units is handled separately below; it's popped out of `data` before
# this set is checked, since it's always allowed regardless of status.)
# Editable after issue. The first four are commercial, not statutory.
#
# The shipping-bill three are here for a reason worth stating: CUSTOMS ISSUES
# THE SHIPPING BILL AFTER THE INVOICE, often days later when the goods actually
# ship. Locked with the rest of the Rule 46 content, there would be no moment
# at which a CA could ever record them and GSTR-1 Table 6A would carry three
# empty strings for a new reason. None of the three is a Rule 46 particular of
# the tax invoice — they are customs's reference for the consignment — so
# recording one changes nothing about what was supplied, to whom, or the tax on
# it, and CGST s.34 is untouched.
_SOFT_UPDATE_FIELDS = {"reference_no", "notes", "due_date", "credit_days",
                       "shipping_bill_no", "shipping_bill_date", "port_code"}


def _reject_locked_invoice_fields(data: dict) -> None:
    """Everything outside _SOFT_UPDATE_FIELDS is CGST Rule 46 tax-invoice
    content (invoice_no, dates, customer, line qty/rate/HSN/GST,
    is_interstate) — CGST Act §34 requires a Credit Note to correct any of
    that once issued, never a silent edit."""
    locked = sorted(set(data.keys()) - _SOFT_UPDATE_FIELDS)
    if locked:
        raise HTTPException(
            status_code=422,
            detail=(
                f"Cannot change {', '.join(locked)} on an issued invoice — only "
                "reference/PO number, notes and due date can still be edited. "
                "Issue a Credit Note to correct anything else (CGST Act §34)."
            ),
        )


def _reject_an_edit_the_invoice_cannot_take(status: str, data: dict, *, db=None, firm_id: str = "", inv: Optional[dict] = None) -> None:
    """The refusals an edit of an existing invoice can meet before it is applied, as one call (the route sits at the lint
    ratchet's statement baseline): an issued invoice's locked fields, a draft's document discount sent without its lines, and (with
    the stored invoice in hand) the registration a draft is moved to (`_registration_on_a_draft_edit`, POST-B-091).

    A document discount is spread across the lines and the tax is charged on what is left (CGST s.15(3)(a)), so it is worked out
    from the lines. Written to the header alone it would show a discount that reduced no tax, and `domain/accounting/draft_integrity`
    would refuse the draft at issue with advice (save it again) that does nothing; refuse it here, where the cause is."""
    if status != "draft":
        _reject_locked_invoice_fields(data)
    elif "lines" not in data and ("discount_paise" in data or "discount_percent_bps" in data):
        raise HTTPException(
            status_code=422,
            detail=("A document discount is spread over the invoice's lines and the tax is charged on what is left, so send the "
                    "lines with it and the totals are worked out again."))
    if inv is not None:
        _registration_on_a_draft_edit(db, firm_id, inv, data)
        named_row_ownership.attachments_are_the_clients(db, firm_id, inv.get("client_id") or "", data.get("attachments"))


def _what_the_edit_sent(model: SalesInvoiceUpdateIn) -> tuple[dict, dict, Optional[dict]]:
    """What an invoice edit writes, what only a draft may take away, and the per-line units, read off the request once.

    A reference or a note SENT AS NULL is cleared (POST-A-399); every other null (the due date and the credit days included) still reads as
    "not sent". What only a DRAFT may take away (its place of supply) is held aside until the stored invoice is read: on an issued invoice
    it is frozen and a null for it reads "not sent", as it always did.
    """
    draft_clears = draft_only_clears(model)
    data = without(patch_dict(model), draft_clears)
    # The request model field is is_inter_state; the DB column is is_interstate.
    # Map it so the flag (the form's IGST checkbox) both drives the GST recompute
    # below and persists correctly — without this the column write would 400.
    if "is_inter_state" in data:
        data["is_interstate"] = data.pop("is_inter_state")
    # Always allowed regardless of status — unit alone never touches
    # rate/quantity/amount/GST, unlike a full `lines` replace.
    return data, draft_clears, data.pop("line_units", None)


def _registration_on_a_draft_edit(db, firm_id: str, inv: dict, data: dict) -> None:
    """The registration a draft is issued under, on an edit (POST-B-091). Asked only when the edit names a registration, or moves the
    date of a draft under an additional one (which may not have been in force on the new day). An issued invoice never reaches here
    with one: `_reject_an_edit_the_invoice_cannot_take` refuses it as Rule 46 content.

    Another registration is another state the invoice is supplied from, so the tax on every line changes with it: the lines must come
    with the change (as a document discount must), and whether the supply is inter-State is worked out again from the new state and
    the place of supply, by the rule the create path uses."""
    sent = "registration_gstin" in data
    if not sent and not (data.get("invoice_date") and inv.get("registration_gstin")):
        return
    chosen = data.get("registration_gstin") if sent else inv.get("registration_gstin")
    reg = document_registration.choose(db, firm_id, inv["client_id"], chosen, on=data.get("invoice_date") or inv.get("invoice_date"))
    if not sent:
        return
    if reg.stored == (inv.get("registration_gstin") or None):
        data.pop("registration_gstin")
        return
    if "lines" not in data:
        raise HTTPException(
            status_code=422,
            detail=("Choosing another registration changes the state the invoice is supplied from, and with it the tax on every "
                    "line, so send the lines with it and the tax is worked out again."))
    data["registration_gstin"] = reg.stored
    supplier = reg.state_code
    if supplier is None:
        client = (db.table("clients").select("gstin, state_code").eq("id", inv["client_id"]).eq("firm_id", firm_id)
                  .limit(1).execute().data or [{}])[0]
        supplier = place_of_supply.supplier_state_code(client) or ""
    merged = {**inv, **data}
    data["is_interstate"], _reason = _inter_state.is_inter_state(
        gst_treatment=_gst_treatment_for(merged), supplier_state_code=supplier,
        place_of_supply=merged.get("supply_state_code") or "", stated=data.get("is_interstate"))


def _reprice_the_edited_lines(*, invoice_id: str, data: dict, current_user: dict, db: Any) -> None:
    """The lines as edited, each priced and taxed again, and the header's figures that follow from them written onto the edit."""
    # Fetch current invoice for the is_interstate flag. An edit may change
    # it (the IGST checkbox) — honour the new value, else keep the stored
    # one. The GST math (_compute_line_gst) itself is unchanged.
    inv_resp = db.table("client_sales_invoices").select("*").eq("id", invoice_id).eq("firm_id", current_user.get("firm_id")).limit(1).execute()
    inv = inv_resp.data[0]
    # The order lines the edited lines bill are checked against what every OTHER invoice bills (POST-A-104): this draft's own
    # lines are the ones being replaced.
    assert_items_are_the_clients(db, current_user.get("firm_id") or "", inv.get("client_id") or "", data["lines"],
                                 customer_id=data.get("customer_id") or inv.get("customer_id"), exclude_invoice_id=invoice_id)
    is_interstate = data.get("is_interstate", inv.get("is_interstate", False))
    # task #103: currency/exchange_rate can never change on edit (no such
    # fields on SalesInvoiceUpdateIn) — reconstruct the FROZEN DocumentCurrency
    # from the already-stored row (never re-resolve/re-validate a new rate).
    from domain.currency.document_currency import document_currency_from_row
    dc = document_currency_from_row(db, inv)

    computed_lines = []

    # §15(3)(a), identically to the create path and through the same
    # module — two implementations of a value-of-supply rule is how an
    # edited invoice comes to disagree with the one that was issued.
    # A document discount ABSENT from the patch keeps the stored one:
    # a PATCH that only re-sends the lines is not a request to drop the
    # footer discount the customer was shown.
    _doc_pct = (data.get("discount_percent_bps")
                if "discount_percent_bps" in data else None)
    _doc_amt = (data.get("discount_paise") if "discount_paise" in data
                else (None if _doc_pct is not None
                      else int(inv.get("discount_paise") or 0) or None))
    _gross = [int(Decimal(str(l.get("quantity", 1))) * int(l.get("rate_paise", 0)))
              for l in data["lines"]]
    try:
        _discounts = gst_discount.apply_to_lines(
            [{"gross_paise": g,
              "discount_percent_bps": l.get("discount_percent_bps"),
              "discount_paise": l.get("discount_paise")}
             for g, l in zip(_gross, data["lines"], strict=False)],
            document_percent_bps=_doc_pct,
            document_amount_paise=_doc_amt,
        )
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e)) from e

    for ln, _d in zip(data["lines"], _discounts, strict=False):
        qty          = ln.get("quantity", 1)
        rate_paise   = int(ln.get("rate_paise", 0))
        gst_rate_percent = float(ln.get("gst_rate_percent", 0) or ln.get("gst_rate_bps", 0) / 100)
        gst_rate_bps = int(round(gst_rate_percent * 100))
        line_discount = int(_d["discount_paise"])
        taxable      = int(_d["taxable_paise"])
        cgst, sgst, igst = _compute_line_gst(taxable, gst_rate_bps, is_interstate)
        # Compensation cess, through the same module the create path
        # uses. Two implementations of a levy is how an edited invoice
        # comes to disagree with the one that was issued.
        _cess = compensation_cess.line_cess(
            taxable_paise=taxable,
            quantity=qty,
            cess_rate_bps=int(ln.get("cess_rate_bps") or 0),
            cess_specific_paise_per_unit=int(ln.get("cess_specific_paise_per_unit") or 0),
        )
        cess = _cess.cess_paise

        computed_lines.append({
            # FK column per migration 050 is sales_invoice_id (not invoice_id)
            "sales_invoice_id":     invoice_id,
            "description":          ln.get("description", ""),
            "hsn_sac":              ln.get("hsn_sac", ""),
            "quantity":             qty,
            # A line given no unit stores none (POST-B-208), as in create_invoice.
            "unit":                 unit_recorded(ln.get("unit")),
            "rate_paise":           rate_paise,
            "gst_rate_bps":         gst_rate_bps,
            "discount_paise":       line_discount,
            "discount_percent_bps": _d.get("discount_percent_bps"),
            "taxable_amount_paise": taxable,
            "cgst_paise":           cgst,
            "sgst_paise":           sgst,
            "igst_paise":           igst,
            "cess_rate_bps":        int(ln.get("cess_rate_bps") or 0),
            "cess_specific_paise_per_unit": int(ln.get("cess_specific_paise_per_unit") or 0),
            "cess_paise":           cess,
            "line_total_paise":     taxable + cgst + sgst + igst + cess,
            # Pure traceability (migration 184) — see InvoiceLineIn.service_catalogue_id.
            # Must be carried through here too: this is a delete-then-
            # reinsert, so any line the frontend re-sends without it
            # would silently drop the link on save, wrongly making an
            # in-use preset look deletable again.
            "service_catalogue_id": ln.get("service_catalogue_id"),
            # Carried through the delete-then-reinsert for the service_catalogue_id reason above: a line re-sent without it
            # would silently stop billing its order line (POST-A-104).
            "sales_order_line_id": ln.get("sales_order_line_id"),
            "charge_kind": ln.get("charge_kind"),
            "cost_centre_id": ln.get("cost_centre_id"),
        })

    # An invoice issued elsewhere keeps the tax it was issued with while its lines still come to it (POST-B-175).
    data["tax_as_printed"] = printed_figures.on_an_invoice(computed_lines, inv if inv.get("tax_as_printed") else None, may_differ=True)
    total_taxable, total_cgst, total_sgst, total_igst, total_cess = printed_figures.added_up(computed_lines)
    total_discount = sum(ln["discount_paise"] for ln in computed_lines)
    # Replace the lines in ONE transaction that locks the header first and refuses if the invoice was issued meanwhile
    # (POST-A-332): a delete and then an insert, two requests, left an issued invoice with no lines.
    income_ledger.put_on(db, current_user.get("firm_id") or "", inv.get("client_id") or "", computed_lines, data["lines"])
    draft_document_lines.replace_draft_lines(
        db, "sales_invoice", invoice_id, current_user.get("firm_id") or "", computed_lines, edited_by=current_user)

    # Learn HSN/SAC choices (incl. overrides) for smart suggestions.
    _record_hsn_preferences(
        db, current_user.get("firm_id", ""), inv.get("client_id", ""), computed_lines
    )

    # Update aggregate totals in invoice
    data.pop("lines")
    # task #103: the per-line totals above are in the document's TXN currency
    # minor units (same as _create_invoice_core's pre-conversion sums) — they
    # must be converted to base (INR) paise via dc.to_base before being written
    # to the base *_paise columns, exactly like create does (and like
    # update_purchase_bill already does via _compute_bill_lines_and_totals).
    # Previously this wrote the raw txn-currency sums straight into the base
    # columns (a $1,000 line at rate 83.5 wrote ₹1,000, not ₹83,500 — a ~83x
    # understatement) and never refreshed txn_taxable/txn_total_gst/txn_total,
    # leaving them stale from creation.
    txn_taxable, txn_total_gst = total_taxable, total_cgst + total_sgst + total_igst
    txn_total      = txn_taxable + txn_total_gst + total_cess
    base_taxable   = dc.to_base(total_taxable)
    base_cgst      = dc.to_base(total_cgst)
    base_sgst      = dc.to_base(total_sgst)
    base_igst      = dc.to_base(total_igst)
    base_cess      = dc.to_base(total_cess)
    base_total_gst = base_cgst + base_sgst + base_igst
    # Cess is in the payable total and NOT in total_gst_paise — the
    # three s.9 heads are what Table 6 sets off, and s.11(2)'s proviso
    # ring-fences cess credit out of that ladder.
    base_total     = base_taxable + base_total_gst + base_cess
    # Invoice-level round-off (nearest ₹1), mirroring the create path:
    # opt-in per invoice (migration 247) and INR only. Honour a toggle in
    # this request, else keep whatever the invoice already had — without
    # this, re-saving an un-rounded invoice would silently re-round it.
    round_off_on_edit = bool(
        data.get("round_off_enabled", inv.get("round_off_enabled", False))
    )
    round_off_edit = (
        _round_off_paise(base_total)
        if (round_off_on_edit and dc.currency == "INR")
        else 0
    )
    # The footer line the customer was shown. Summed from the lines, so
    # the header can never disagree with the figures the tax was charged
    # on — and converted to base like every other money column, because
    # a discount on a USD invoice is USD.
    data["discount_paise"] = dc.to_base(total_discount)
    if _doc_pct is not None:
        data["discount_percent_bps"] = _doc_pct
    data["taxable_amount_paise"] = base_taxable
    data["cgst_paise"]           = base_cgst
    data["sgst_paise"]           = base_sgst
    data["igst_paise"]           = base_igst
    data["cess_paise"]           = base_cess
    data["total_gst_paise"]      = base_total_gst
    data["round_off_paise"]      = round_off_edit
    data["total_paise"]          = base_total + round_off_edit
    data["txn_taxable"]          = txn_taxable
    data["txn_total_gst"]        = txn_total_gst
    data["txn_total"]            = txn_total + round_off_edit


@router.patch("/{invoice_id}")
def update_invoice(
    invoice_id: str,
    data: SalesInvoiceUpdateIn,
    current_user: dict = Depends(rbac("accounting", "write")),
):
    """Update an invoice. DRAFT: full edit, recomputes GST if lines change.
    ISSUED/PARTIALLY_PAID/PAID: only reference_no, notes, due_date/
    credit_days and per-line unit (line_units) may change — see
    _reject_locked_invoice_fields. CANCELLED: cannot be updated at all."""
    _assert_invoice_scope(current_user, invoice_id)
    try:
        data, draft_clears, line_units = _what_the_edit_sent(data)

        if _USE_MOCK:
            for i, inv in enumerate(MOCK_SALES_INVOICES):
                if inv["id"] == invoice_id:
                    status = inv.get("status")
                    if status == "cancelled":
                        raise HTTPException(status_code=422, detail="Cancelled invoices cannot be updated")
                    put_back_on_a_draft(data, draft_clears, status)
                    _reject_an_edit_the_invoice_cannot_take(status, data)
                    if "invoice_no" in data:
                        _assert_invoice_no_available(
                            None, current_user.get("firm_id"), inv.get("client_id"),
                            data["invoice_no"], exclude_id=invoice_id,
                        )
                    _apply_credit_days_due_date(data, data.get("invoice_date") or inv.get("invoice_date"))
                    _apply_due_date_credit_days(data, data.get("invoice_date") or inv.get("invoice_date"))
                    if line_units:
                        for ln in MOCK_SALES_INVOICE_LINES:
                            if ln.get("id") in line_units and ln.get("sales_invoice_id") == invoice_id:
                                ln["unit"] = unit_recorded(line_units[ln["id"]])
                    MOCK_SALES_INVOICES[i] = {**inv, **data, "updated_at": datetime.now(timezone.utc).isoformat()}
                    return api_response(True, MOCK_SALES_INVOICES[i])
            raise HTTPException(status_code=404, detail=f"Invoice {invoice_id} not found")

        from core.supabase_client import get_supabase
        db = get_supabase()
        firm_id = current_user.get("firm_id") or ""

        # Check current status
        # The whole row, once: the guards below read three columns off it and the edit record (POST-A-424) keeps what each column held
        # before the write replaced it.
        resp = db.table("client_sales_invoices").select("*").eq("id", invoice_id).eq("firm_id", firm_id).limit(1).execute()
        if not resp.data:
            raise HTTPException(status_code=404, detail=f"Invoice {invoice_id} not found")
        status = resp.data[0]["status"]
        if status == "cancelled":
            raise HTTPException(status_code=422, detail="Cancelled invoices cannot be updated")
        put_back_on_a_draft(data, draft_clears, status)
        _reject_an_edit_the_invoice_cannot_take(status, data, db=db, firm_id=firm_id, inv=resp.data[0])
        if "invoice_no" in data:
            _assert_invoice_no_available(
                db, firm_id, resp.data[0]["client_id"], data["invoice_no"], exclude_id=invoice_id,
            )
        # FY-lock: block editing an invoice dated in a locked year, and block moving
        # it INTO a locked year. (Create already validates; edits were the gap.)
        existing_date = resp.data[0].get("invoice_date")
        for _posting_date in (existing_date, data.get("invoice_date")):
            if _posting_date:
                period_validation_service.validate_posting_date(firm_id, _posting_date)
        # Both dates again, against filed returns. Moving an invoice INTO a
        # filed period changes that period's numbers as surely as editing one
        # already there, which is why the new date is checked too.
        _client_id = resp.data[0].get("client_id")
        # A DRAFT CANNOT BE RE-POINTED AT A SIBLING CLIENT'S CUSTOMER (POST-A-338): create reads the customer under the client
        # and this door wrote `customer_id` wholesale.
        named_row_ownership.customer_is_the_clients(db, firm_id, _client_id, data.get("customer_id"))
        period_lock_service.assert_open(db, firm_id, _client_id, existing_date, outward=True)
        if data.get("invoice_date"):
            period_lock_service.assert_open(db, firm_id, _client_id, data["invoice_date"], outward=True)

        # Keep due_date and credit_days in sync whichever one was edited directly
        # (credit_days -> due_date, or due_date -> credit_days), so the derived
        # "Terms" label never goes stale relative to the actual due date. Snapshot
        # stays on the invoice only.
        if data.get("credit_days") is not None or data.get("due_date"):
            base_date = data.get("invoice_date")
            if not base_date:
                d2 = (db.table("client_sales_invoices").select("invoice_date")
                      .eq("id", invoice_id).eq("firm_id", current_user.get("firm_id")).limit(1).execute())
                base_date = d2.data[0].get("invoice_date") if d2.data else None
            _apply_credit_days_due_date(data, base_date)
            _apply_due_date_credit_days(data, base_date)

        # If lines are provided, recompute GST
        if "lines" in data:
            _reprice_the_edited_lines(invoice_id=invoice_id, data=data, current_user=current_user, db=db)

        elif "round_off_enabled" in data:
            # Rounding toggled on a draft without touching the lines. The tax
            # heads don't move (CGST Act §15 — round-off never changes the value
            # of supply or the tax on it), but the payable total does, so it must
            # be recomputed from the stored components or it would go stale.
            inv_resp = (db.table("client_sales_invoices").select("*")
                        .eq("id", invoice_id).eq("firm_id", current_user.get("firm_id"))
                        .limit(1).execute())
            inv = inv_resp.data[0]
            base_total = (
                int(inv.get("taxable_amount_paise") or 0)
                + int(inv.get("cgst_paise") or 0)
                + int(inv.get("sgst_paise") or 0)
                + int(inv.get("igst_paise") or 0)
                # Compensation cess is part of what the customer owes, so it is
                # part of the figure being rounded. Omitting it here would drop
                # the cess out of total_paise the moment a CA toggled rounding
                # on a cess invoice, without touching a single line.
                + int(inv.get("cess_paise") or 0)
            )
            is_inr = (inv.get("txn_currency") or "INR") == "INR"
            round_off_edit = (
                _round_off_paise(base_total)
                if (bool(data["round_off_enabled"]) and is_inr) else 0
            )
            data["round_off_paise"] = round_off_edit
            data["total_paise"]     = base_total + round_off_edit
            if is_inr:
                # INR: txn mirrors base byte-for-byte. Foreign currency is never
                # rupee-rounded, so its txn_total is left exactly as stored.
                data["txn_total"] = base_total + round_off_edit

        # Per-line unit correction — independent of the full lines-replace
        # block above (draft-only), safe on any non-cancelled status since
        # unit never affects rate/quantity/amount/GST.
        # (`invoice_id` was read under the firm and the client above, and a line is confined to it.) Each unit that changed is recorded
        # with the one it replaced (POST-A-424): a unit-only save used to leave nothing at all.
        draft_document_lines.set_line_units(
            db, "sales_invoice", invoice_id, current_user.get("firm_id") or "", line_units, edited_by=current_user)

        data["updated_at"] = datetime.now(timezone.utc).isoformat()
        # THE SAME CHECK AS CREATE, ON WHAT THE INVOICE WILL HOLD (SALES-16).
        # An edit can reach the conflict from either side — reclassify a taxable
        # invoice as exempt, or put taxed lines on one already exempt — so the
        # merged values are what is tested, not the request alone.
        # Read the stored row EXPLICITLY. `inv` above is bound only inside two
        # conditional branches — a lines-replace and a round-off toggle — so
        # referring to it here raises NameError on every other edit, which the
        # handler's broad `except` would then report as a generic failure.
        _cur = (db.table("client_sales_invoices")
                .select("supply_type, invoice_type, is_reverse_charge, cgst_paise, sgst_paise, igst_paise, ecommerce_supply, ecommerce_gstin")
                .eq("id", invoice_id).eq("firm_id", current_user.get("firm_id"))
                .limit(1).execute().data or [{}])[0]
        _refuse_a_contradiction({**_cur, **data})

        upd_resp = (privileged_for(db).table("client_sales_invoices").update(data)
                    .eq("id", invoice_id).eq("firm_id", current_user.get("firm_id")).eq("client_id", _client_id).execute())
        updated = upd_resp.data[0] if upd_resp.data else data
        # WHAT THE EDIT REPLACED IS RECORDED (POST-A-424), by the application whatever the database captures: this route used to log
        # only the row AFTER the change, with no old value. An UPDATE that matched no row records nothing.
        log_document_edit(
            current_user.get("firm_id", ""), "sales_invoice", invoice_id, resp.data[0], data,
            actor_id=current_user.get("auth_user_id"), actor_email=current_user.get("email"), updated=updated, matched=bool(upd_resp.data),
        )
        return api_response(True, updated)
    except HTTPException:
        raise
    except Exception as e:
        # Full exception + traceback go to server logs only; client sees a generic message.
        raise unexpected_failure("Unable to complete invoice operation. Please try again.", e, logger=_logger, where="update_invoice failed") from e


@router.get("/{invoice_id}/issue-preflight")
def issue_preflight(
    invoice_id: str,
    current_user: dict = Depends(rbac("accounting", "read")),
):
    """Everything that would stop `POST /{invoice_id}/issue` right now, listed (POST-A-125). Reads and writes nothing.

    `{ready, blockers: [{code, message, action}]}`, the SAME list the issue route refuses from (its first entry is the refusal), so the
    editor can say what is in the way before the click and offer the action that clears it. It is a reading at one moment: a lock set a
    second later still refuses the issue. In the in-memory mode, which has no database, only the checks that need none are made."""
    _assert_invoice_scope(current_user, invoice_id)
    firm_id = current_user.get("firm_id") or ""
    if _USE_MOCK:
        mock = next((i for i in MOCK_SALES_INVOICES if i["id"] == invoice_id), None)
        if mock is None:
            raise HTTPException(status_code=404, detail=f"Invoice {invoice_id} not found")
        blockers = issue_readiness_service.blockers_without_database(mock)
    else:
        from core.supabase_client import get_supabase
        db = get_supabase()
        found = db.table("client_sales_invoices").select("*").eq("id", invoice_id).eq("firm_id", firm_id).limit(1).execute().data
        if not found:
            raise HTTPException(status_code=404, detail=f"Invoice {invoice_id} not found")
        blockers = issue_readiness_service.blockers_for_sales_invoice(db, firm_id, found[0])
    return api_response(True, {"ready": not blockers, "blockers": [b.as_dict() for b in blockers]})


def _post_and_mark_issued(db, current_user: dict, inv: dict, invoice_id: str):
    """Post the invoice's entry AND mark it issued, linked to the entry, in ONE database transaction (`issue_sales_invoice_atomic`,
    migration 577; POST-A-092). Returns `(the issued row, the entry id)`, or raises the refusal as an error status (POST-A-033).

    A failure anywhere in the function (the lines, a closed year, the status) undoes the entry as well, so a draft with an entry behind it is
    no longer something an issue can leave. If the Chart of Accounts is not set up this refuses and the invoice stays a draft (CGST Act §9)."""
    from services.phase2_journal_service import phase2_journal_service
    now_iso = datetime.now(timezone.utc).isoformat()
    firm_id = current_user.get("firm_id", "")
    client_id = inv.get("client_id", "")
    issued_by_one_transaction = True
    try:
        try:
            journal_id = phase2_journal_service.journal_for_sales_invoice(
                invoice=inv, firm_id=firm_id, client_id=client_id, issue_at=now_iso, created_by=current_user.get("id"))
        except journal_figures.AtomicIssueNotInstalled:
            # The API is live a few minutes before the migration that goes with it. Issue the way it was issued until it is,
            # and say so: this branch has no other reason to exist and is deleted once migration 577 has been in production.
            _logger.error("issue_invoice: migration 577 is not applied to this database; issuing %s in two statements", invoice_id)
            issued_by_one_transaction = False
            journal_id = phase2_journal_service.journal_for_sales_invoice(
                invoice=inv, firm_id=firm_id, client_id=client_id, created_by=current_user.get("id"))
    except journal_figures.InvoiceNoLongerADraft as gone:
        # Another click or session issued, cancelled or removed it between the read and the database's lock. Nothing was posted.
        raise HTTPException(
            status_code=409, detail="Cannot issue — this invoice is no longer a draft (it was issued or changed a moment ago). "
                                    "Reload the invoice to see where it stands.") from gone
    except journal_figures.InvoiceBillsMoreThanItsOrder as over:
        # The database holds what issued invoices bill against an order line (migration 650, POST-A-440): another invoice billing the
        # same line was issued between this route's check and the database's lock. Nothing was posted.
        raise HTTPException(
            status_code=409, detail="Cannot issue — another invoice billing the same sales order line was issued a moment ago, and "
                                    "together they would bill more than was ordered. Nothing was posted and this invoice remains a draft. "
                                    "Reload the order to see what is left to bill.") from over
    except journal_figures.EntryCannotBeReused as ve:
        # An entry from an earlier issue that did not finish is in the ledger and the draft no longer matches it (POST-A-092).
        # The sentence is whole, and the advice to seed the chart of accounts would be wrong here.
        raise HTTPException(status_code=409, detail=f"Cannot issue — {ve}") from ve
    except ValueError as ve:
        raise HTTPException(
            status_code=422, detail=f"Cannot issue — {ve} Invoice remains a draft; seed the Chart of Accounts and retry.") from ve
    if not journal_id:
        raise HTTPException(status_code=500, detail="Cannot issue — journal posting failed. Invoice remains a draft; retry.")

    if issued_by_one_transaction:
        # The invoice IS issued and committed by now, so a read that fails here must not end the request: the stock effect, the
        # timeline and the audit row still have to happen (a retry would be refused as already issued and never record them).
        try:
            reread = (db.table("client_sales_invoices").select("*")
                      .eq("id", invoice_id).eq("firm_id", firm_id).eq("client_id", client_id).limit(1).execute().data)
        except Exception as read_error:
            _logger.error("issue_invoice: the issued row of %s could not be read back: %s", invoice_id, read_error)
            reread = None
        return (reread[0] if reread else {**inv, "status": "issued", "issued_at": now_iso, "journal_entry_id": journal_id}), journal_id
    upd = update_header(
        db, "client_sales_invoices", invoice_id,
        {"status": "issued", "issued_at": now_iso, "journal_entry_id": journal_id},
        firm_id=current_user.get("firm_id"), client_id=inv.get("client_id"), actor=current_user,
        before={"status": inv.get("status"), "issued_at": inv.get("issued_at"), "journal_entry_id": inv.get("journal_entry_id")})
    return (upd.data[0] if upd.data else {**inv, "status": "issued", "journal_entry_id": journal_id}), journal_id


@router.post("/{invoice_id}/issue")
def issue_invoice(
    invoice_id: str,
    current_user: dict = Depends(rbac("accounting", "write")),
):
    """
    Transition invoice from draft → issued.
    ATOMIC (POST-A-092, migration 577): the posted journal entry and the invoice's
    move to 'issued' (with the link to that entry) are ONE database transaction. A
    posting failure (e.g. missing Chart of Accounts) leaves the invoice a re-tryable
    DRAFT with nothing posted; a failure after the posting undoes the posting too —
    never an issued-but-unposted state and never a posted-but-still-draft one.
    CGST Act §31: Invoice must be issued before GST reporting. §9: GST on supply.
    """
    _assert_invoice_scope(current_user, invoice_id)
    try:
        from services.phase2_journal_service import phase2_journal_service

        if _USE_MOCK:
            for i, inv in enumerate(MOCK_SALES_INVOICES):
                if inv["id"] == invoice_id:
                    if inv.get("status") != "draft":
                        raise HTTPException(status_code=422, detail="Only draft invoices can be issued")
                    _assert_invoice_no_legal(inv.get("invoice_no") or "")
                    _assert_invoice_no_is_not_a_placeholder(inv.get("invoice_no") or "")
                    # Post journal FIRST — failure keeps the invoice a draft.
                    try:
                        jid = phase2_journal_service.journal_for_sales_invoice(
                            inv, current_user.get("firm_id", ""), inv["client_id"], created_by=current_user.get("id"))
                    except ValueError as ve:
                        raise HTTPException(status_code=422,
                                            detail=f"Cannot issue — {ve} Invoice remains a draft; retry after setup.") from ve
                    MOCK_SALES_INVOICES[i]["status"] = "issued"
                    MOCK_SALES_INVOICES[i]["issued_at"] = datetime.now(timezone.utc).isoformat()
                    MOCK_SALES_INVOICES[i]["journal_entry_id"] = jid or "mock-journal"
                    return api_response(True, MOCK_SALES_INVOICES[i])
            raise HTTPException(status_code=404, detail=f"Invoice {invoice_id} not found")

        from core.supabase_client import get_supabase
        db = get_supabase()
        resp = db.table("client_sales_invoices").select("*").eq("id", invoice_id).eq("firm_id", current_user.get("firm_id")).limit(1).execute()
        if not resp.data:
            raise HTTPException(status_code=404, detail=f"Invoice {invoice_id} not found")
        inv = resp.data[0]
        # POST-A-125: everything that can stand between this draft and its issue is asked in ONE place, in the order this route has
        # always refused in (status, the firm's locked year, a filed return, the number's two rules, the place of supply, whether the
        # draft adds up to its own lines, the chart of accounts), and the first blocker is the refusal. `GET /{id}/issue-preflight`
        # answers the same list to a screen BEFORE the click. The reasoning for each check is in `services/issue_readiness_service`.
        # POST-A-335: the stored figures are what the journal posts, and a draft is a row a member's own token can still change.
        blockers = issue_readiness_service.blockers_for_sales_invoice(db, current_user.get("firm_id") or "", inv, first_only=True)
        if blockers:
            issue_readiness_service.refuse(blockers[0])
        updated_inv, journal_id = _post_and_mark_issued(db, current_user, inv, invoice_id)

        log_event(
            current_user.get("firm_id", ""), "sales_invoice", invoice_id,
            "status_change", actor_id=current_user.get("auth_user_id"),
            actor_email=current_user.get("email"),
            new_data={"status": "issued", "journal_entry_id": journal_id},
        )

        # Record timeline event for issued invoice
        timeline_service.log_timeline_event(
            client_id=updated_inv.get("client_id", ""),
            firm_id=current_user.get("firm_id", ""),
            financial_year=ist_fy_label(updated_inv.get("invoice_date")),
            category="accounting",
            event_type="invoice_posted",
            title=f"Sales Invoice {updated_inv.get('invoice_no', '')} posted",
            description=f"Invoice for {rupee_whole_text(updated_inv.get('total_paise', 0))} issued.",
            severity="success",
            entity_type="sales_invoice",
            entity_id=invoice_id,
            amount_paise=updated_inv.get("total_paise"),
            actor_id=current_user.get("auth_user_id"),
            actor_name=current_user.get("email"),
        )

        # Inventory: stock-out + COGS journal for any goods lines linked to a
        # stock-tracked catalogue item. Runs AFTER the invoice is committed
        # issued above — a failure here (e.g. Inventory/COGS control accounts
        # not set up yet) must never affect an already-issued invoice.
        # apply_sale_to_inventory itself never raises; this try/except is
        # belt-and-suspenders.
        # What it did comes back and rides on the response (POST-A-092): an invoice whose stock effect was not
        # all recorded is issued all the same, and the CA is told on the same screen that issued it.
        from domain.inventory_service import apply_sale_to_inventory
        stock = stock_effects.guarded(
            "sales_invoice", updated_inv.get("invoice_no"),
            lambda: apply_sale_to_inventory(
                db, firm_id=current_user.get("firm_id", ""), client_id=updated_inv.get("client_id", ""),
                # journal_entries.created_by FK references users(id), not the
                # auth_user_id (JWT sub / auth.users.id) — see
                # phase2_journal_service.reverse_entry's created_by a few
                # lines above, which already gets this right.
                invoice=updated_inv, created_by=current_user.get("id"),
            ),
            lambda e: _logger.error("issue_invoice: inventory posting failed for %s: %s", invoice_id, e, exc_info=True),
        )

        updated_inv["journal_entry_id"] = journal_id
        stock_effects.attach(updated_inv, stock)
        return api_response(True, updated_inv)
    except HTTPException:
        raise
    except Exception as e:
        # journal_for_sales_invoice now re-raises unexpected errors (Batch 1) — log
        # the full traceback so an operator can diagnose, while the CA sees a safe
        # generic message and the invoice remains a re-tryable draft (nothing posted).
        _logger.error("issue_invoice: %s", e, exc_info=True)
        raise HTTPException(status_code=500, detail="Unable to complete invoice operation. Please try again.") from e


def _release_billed_time(db, firm_id: str, invoice_id: str, client_id) -> Optional[int]:
    """Unmark the time a cancelled invoice had billed, and answer how many entries (None when it could not be done). The cancellation is
    already committed when this runs and stands whatever happens here; a failure is logged and reported, never raised."""
    try:
        from services.time_billing_service import release_for_invoice
        return release_for_invoice(db, firm_id, invoice_id)
    except Exception as e:  # noqa: BLE001 - reported here; the cancellation stands
        from core.observability import capture_soft_failure
        _logger.error("cancel_invoice: the time billed by %s could not be released: %s", invoice_id, e, exc_info=True)
        capture_soft_failure(e, operation="sales_invoice.cancel.release_time", firm_id=firm_id, client_id=client_id)
        return None


@router.post("/{invoice_id}/cancel")
def cancel_invoice(
    invoice_id: str,
    current_user: dict = Depends(rbac("accounting", "approve")),
):
    """Cancel a sales invoice. Requires accounting.approve (Partner only)."""
    _assert_invoice_scope(current_user, invoice_id)
    try:
        if _USE_MOCK:
            for i, inv in enumerate(MOCK_SALES_INVOICES):
                if inv["id"] == invoice_id:
                    if inv.get("status") == "cancelled":
                        raise HTTPException(status_code=422, detail="Invoice already cancelled")
                    MOCK_SALES_INVOICES[i]["status"] = "cancelled"
                    MOCK_SALES_INVOICES[i]["cancelled_at"] = datetime.now(timezone.utc).isoformat()
                    return api_response(True, MOCK_SALES_INVOICES[i])
            raise HTTPException(status_code=404, detail=f"Invoice {invoice_id} not found")

        from core.supabase_client import get_supabase
        from services.phase2_journal_service import phase2_journal_service
        db = get_supabase()
        firm_id = current_user.get("firm_id")
        resp = (db.table("client_sales_invoices")
                .select("status, journal_entry_id, invoice_no, client_id, paid_paise, credited_paise, debit_note_paise")
                .eq("id", invoice_id).eq("firm_id", firm_id).limit(1).execute())
        if not resp.data:
            raise HTTPException(status_code=404, detail=f"Invoice {invoice_id} not found")
        inv = resp.data[0]
        status = inv.get("status")
        if status == "cancelled":
            raise HTTPException(status_code=422, detail="Invoice already cancelled")
        if status == "draft":
            raise HTTPException(status_code=422, detail="Draft invoices are deleted, not cancelled.")
        gst_tds_credit_service.refuse_if_a_customer_deducted(db, firm_id or "", inv.get("client_id"), invoice_id)
        # Accounting guard (prevent cancellation where the rules require): never cancel
        # an invoice that carries settlements — the receipt/credit-note/debit-note
        # journals would be stranded (a debit note's allocation would orphan too).
        # Reverse those or issue a credit/debit note instead (CGST Act §34).
        if (int(inv.get("paid_paise") or 0) > 0 or int(inv.get("credited_paise") or 0) > 0
                or int(inv.get("debit_note_paise") or 0) > 0):
            raise HTTPException(
                status_code=409,
                detail=("This invoice has receipts, credit notes or debit notes applied and cannot be cancelled. "
                        "Reverse the receipt(s) or issue a credit/debit note instead."),
            )
        note_kinds.refuse_if_an_issued_note_names_it(db, invoice_id, is_bill=False, firm_id=firm_id or "", client_id=inv.get("client_id") or "")

        # A cancellation reversal is a NEW posting dated today — it must fall in an
        # open financial year.
        reversal_date = ist_today().isoformat()
        period_validation_service.validate_posting_date(firm_id or "", reversal_date)

        # Locate the invoice's posted issue-journal and reverse it THROUGH the kernel
        # (append-only; the original entry is never modified). Idempotent: if a prior
        # attempt already posted the reversal, skip straight to the status flip.
        jrnl_id = inv.get("journal_entry_id")
        if not jrnl_id:
            # entry_type filter matters: without it, ANY posted journal whose
            # reference matched the invoice number could be picked — e.g. a
            # purchase journal from a vendor bill numbered the same — and this
            # cancellation would reverse the WRONG document's journal. The
            # purchase-bill cancel path already filtered entry_type; this was
            # the one asymmetric lookup.
            jr = (db.table("journal_entries").select("id")
                  .eq("firm_id", firm_id).eq("client_id", inv.get("client_id"))
                  .eq("reference_no", inv.get("invoice_no")).eq("entry_type", "Sales").eq("is_posted", True)
                  .limit(1).execute().data)
            jrnl_id = jr[0]["id"] if jr else None
        if not jrnl_id:
            raise HTTPException(status_code=422, detail="No posted journal found for this invoice to reverse.")
        already = (db.table("journal_entries").select("id")
                   .eq("firm_id", firm_id).eq("reversal_of", jrnl_id).limit(1).execute().data)
        if not already:
            phase2_journal_service.reverse_entry(
                db, firm_id, jrnl_id, reversal_date,
                narration=f"Cancellation of invoice {inv.get('invoice_no') or invoice_id}",
                created_by=current_user.get("id"),
            )

        # No cancelled_at: client_sales_invoices has never had that column, and
        # PostgREST rejects the WHOLE update over one unknown name — so this
        # statement failed every time, AFTER the reversal above had already
        # posted. That left the worst possible state: the reversal on the books
        # and the invoice still showing live, and unrecoverable by retrying,
        # because the `already` check above then skips straight back to this
        # same failing update. The status flip is the fact, updated_at carries
        # the time, and audit_log records who and when.
        upd = update_header(
            db, "client_sales_invoices", invoice_id, {"status": "cancelled"},
            firm_id=firm_id, client_id=inv.get("client_id"), actor=current_user,
            before={"status": status})

        updated = upd.data[0] if upd.data else {}

        # Inventory: undo the stock-out + COGS journal apply_sale_to_inventory
        # posted at issue time, for any goods lines on this invoice. Runs
        # AFTER cancellation is committed — never blocks it.
        try:
            from domain.inventory_service import reverse_sale_stock
            reverse_sale_stock(
                db, firm_id=firm_id or "", client_id=inv.get("client_id", ""), invoice_id=invoice_id,
                # journal_entries.created_by FK references users(id), not auth_user_id.
                invoice_no=inv.get("invoice_no", ""), created_by=current_user.get("id"),
            )
        except Exception as e:
            _logger.error("cancel_invoice: inventory reversal failed for %s: %s", invoice_id, e, exc_info=True)

        # Time billed by this invoice is unbilled again (POST-B-194): a cancelled invoice bills nothing, so the entries it
        # carried are released and offered for the next invoice. An invoice that billed no time releases nothing. After
        # the cancellation is committed and never blocking it; a release that fails is reported, because entries left
        # marked against a cancelled invoice would never be billed.
        time_released = _release_billed_time(db, firm_id or "", invoice_id, inv.get("client_id"))

        log_event(
            firm_id or "", "sales_invoice", invoice_id,
            "cancel", actor_id=current_user.get("auth_user_id"),
            actor_email=current_user.get("email"),
            new_data={"status": "cancelled", "reversed_journal": jrnl_id, "time_entries_released": time_released},
        )
        return api_response(True, updated)
    except HTTPException:
        raise
    except Exception as e:
        _logger.error("cancel_invoice: %s", e)
        raise HTTPException(status_code=500, detail="Unable to complete invoice operation. Please try again.") from e


# Human-readable phrasing for statuses that block deletion.
_DELETE_BLOCKED = {
    "issued":         "an issued",
    "partially_paid": "a partially-paid",
    "paid":           "a paid",
    "cancelled":      "a cancelled",
}


@router.delete("/{invoice_id}")
def delete_invoice(
    invoice_id: str,
    current_user: dict = Depends(rbac("accounting", "write")),
):
    """Hard-delete a DRAFT sales invoice.

    Only drafts may be deleted. Issued / partially-paid / paid / cancelled
    invoices are protected — they are legal records (CGST Act §31) with a posted
    journal and must never be removed. A draft never appears in any accounting
    report, so removing it has zero effect on the Trial Balance / P&L / Balance
    Sheet. The row is genuinely removed (not soft-deleted): the create/delete
    audit_log events already capture the full document and a status summary
    respectively, independent of whether the row itself still exists.
    """
    _assert_invoice_scope(current_user, invoice_id)
    try:
        if _USE_MOCK:
            for i, inv in enumerate(MOCK_SALES_INVOICES):
                if inv["id"] == invoice_id:
                    st = inv.get("status")
                    if st != "draft":
                        raise HTTPException(
                            status_code=422,
                            detail=f"Cannot delete {_DELETE_BLOCKED.get(st, st)} invoice — only drafts can be deleted",
                        )
                    MOCK_SALES_INVOICES.pop(i)
                    return api_response(True, {"id": invoice_id, "deleted": True})
            raise HTTPException(status_code=404, detail=f"Invoice {invoice_id} not found")

        from core.supabase_client import get_supabase
        db = get_supabase()
        resp = (
            db.table("client_sales_invoices").select("*")
            .eq("id", invoice_id).eq("firm_id", current_user.get("firm_id")).is_("deleted_at", None).limit(1).execute()
        )
        if not resp.data:
            raise HTTPException(status_code=404, detail=f"Invoice {invoice_id} not found")
        inv = resp.data[0]
        st = inv.get("status")
        if st != "draft":
            raise HTTPException(
                status_code=422,
                detail=f"Cannot delete {_DELETE_BLOCKED.get(st, st)} invoice — only drafts can be deleted",
            )

        # A draft whose first issue posted its entry and then failed to mark the invoice issued has a LIVE entry behind it. Deleting the
        # draft would leave that entry with nothing behind it, and the next draft to take the same number on another date would post a
        # second live entry beside it: the sale counted twice in the ledger, the output tax and the customer's balance. The entry has to
        # be reversed first (a Partner's step, in the ledger), and a ledger that cannot be asked refuses as the issue does.
        from services.phase2_journal_service import phase2_journal_service
        try:
            left_behind = phase2_journal_service.live_entry_of_source(
                db, firm_id=current_user.get("firm_id"), client_id=inv.get("client_id"), source_type=JS.SALES_INVOICE,
                source_id=invoice_id, entry_type="Sales")
        except journal_figures.EntryCannotBeReused as refusal:
            raise HTTPException(status_code=409, detail=str(refusal)) from refusal
        if left_behind:
            raise HTTPException(status_code=409, detail=journal_figures.kept_by_delete(
                what=f"invoice {inv.get('invoice_no')}", number=str(left_behind.get("reference_no") or ""),
                date=str(left_behind.get("entry_date") or "")))

        # Hard delete — draft-only, so client_sales_invoice_lines cascades
        # automatically (FK ON DELETE CASCADE); nothing else can reference a
        # still-draft invoice (credit notes / debit notes / payments / e-way
        # bills only attach to issued invoices). The audit_log 'delete' event
        # below (and the 'create' event's full snapshot) survive
        # independently — audit_log.entity_id is a bare text column, not an FK.
        privileged_for(db).table("client_sales_invoices").delete().eq("id", invoice_id).eq("firm_id", current_user.get("firm_id")).eq("client_id", inv.get("client_id")).execute()

        log_event(
            current_user.get("firm_id", ""), "sales_invoice", invoice_id,
            "delete", actor_id=current_user.get("auth_user_id"),
            actor_email=current_user.get("email"),
            old_data={
                "invoice_no":  inv.get("invoice_no"),
                "status":      st,
                "total_paise": inv.get("total_paise"),
            },
        )
        return api_response(True, {"id": invoice_id, "deleted": True})
    except HTTPException:
        raise
    except Exception as e:
        _logger.error("delete_invoice: %s", e)
        raise HTTPException(status_code=500, detail="Unable to complete invoice operation. Please try again.") from e


# ---------------------------------------------------------------------------
# Batch 3.1 — issued-but-unposted detection + remediation
# ---------------------------------------------------------------------------

@router.get("/maintenance/unposted")
def list_unposted(
    client_id: Optional[str] = Query(None),
    current_user: dict = Depends(rbac("accounting", "read")),
):
    """List issued-but-unposted invoices (status='issued' AND journal_entry_id IS NULL).
    These are legacy/edge invoices that need a journal reposted. The internal
    practice client's invoices are visible only to Partners (G1)."""
    # Optional client_id, so it needs both halves: check the one that was asked
    # for, or — for the firm-wide view — narrow the result to the caller's own
    # book rather than handing an Executive every client's unposted invoices.
    if client_id:
        assert_client_access(current_user, client_id)
    try:
        firm_id = current_user.get("firm_id", "")
        partner = is_partner(current_user)
        if _USE_MOCK:
            rows = [i for i in MOCK_SALES_INVOICES
                    if i.get("status") == "issued" and not i.get("journal_entry_id")
                    and (client_id is None or i.get("client_id") == client_id)]
        else:
            from core.supabase_client import get_supabase
            db = get_supabase()
            q = (db.table("client_sales_invoices").select("*")
                 .eq("firm_id", firm_id).eq("status", "issued").is_("journal_entry_id", None))
            if client_id:
                q = q.eq("client_id", client_id)
            rows = q.execute().data or []
        # A carried-over opening document posts no journal BY DESIGN (its receivable is in the opening balance), so it is not "issued
        # without an entry": listing it would put a permanent warning on every migrated client and offer a repost that cannot work
        # (POST-A-092; `domain/accounting/opening_documents` is the one rule).
        rows = opening_documents.without_carried_over(rows)
        if not client_id:
            rows = filter_by_client(current_user, rows)
        # G1: hide the internal client's invoices from non-Partners.
        if not partner:
            rows = [r for r in rows if not is_internal_client(r.get("client_id"), firm_id)]
        return api_response(True, {"unposted": rows, "count": len(rows)})
    except HTTPException:
        raise
    except Exception as e:
        _logger.error("list_unposted: %s", e)
        raise HTTPException(status_code=500, detail="Unable to complete invoice operation. Please try again.") from e


_OPENING_DOCUMENT_POSTS_NOTHING = ("This invoice was carried over from the books the client kept before. It posts no journal entry by design: its "
                                   "receivable is already in the client's opening balance, and posting one would count it twice.")

#: How many stranded drafts are asked "what stands in the way of finishing this?" in one reading. Each question is several reads, and a
#: firm with more than this many stranded drafts has a different problem; the rest are listed unchecked and the answer says so.
POSTED_DRAFTS_CHECKED_AT_MOST = 25


@router.get("/maintenance/posted-drafts")
def list_posted_drafts(
    client_id: Optional[str] = Query(None),
    current_user: dict = Depends(rbac("accounting", "read")),
):
    """Draft invoices that already have a live Sales entry in the ledger (POST-A-092): the other direction of `maintenance/unposted`.

    Since migration 577 an issue posts the entry and marks the invoice issued in one transaction, so an issue cannot leave this behind.
    An issue made before it could (a failure between its two statements), and an invoice edited and re-issued since, can. Such an
    invoice's revenue and output tax are in the ledger and the customer's balance while the invoice list, the receipts screen and
    GSTR-1 do not count it, and nothing else names the difference. Each row says which entry is behind the draft, and what, if
    anything, stands in the way of finishing it: issuing the draft again finishes it when the entry carries the very figures the draft
    does (the posting reuses the entry and the invoice is marked issued with it), and is refused in words when it does not.

    The match is the one the posting makes: the entry's source is this draft, or it is a live, unreversed Sales entry of the same client
    under the draft's number and date. Reads and writes nothing. The internal practice client's invoices are visible only to Partners (G1)."""
    if client_id:
        assert_client_access(current_user, client_id)
    firm_id = current_user.get("firm_id", "")
    try:
        if _USE_MOCK:
            return api_response(True, {"drafts": [], "count": 0, "checked": 0, "not_checked": 0})
        from core.db_paging import fetch_all, fetch_all_in
        from core.supabase_client import get_supabase
        db = get_supabase()

        def _drafts():
            q = (db.table("client_sales_invoices").select("*").eq("firm_id", firm_id).eq("status", "draft").is_("deleted_at", "null"))
            return q.eq("client_id", client_id) if client_id else q

        drafts = fetch_all(_drafts, "id", label="posted_drafts.drafts")
        if not client_id:
            drafts = filter_by_client(current_user, drafts)
        if not is_partner(current_user):
            drafts = [d for d in drafts if not is_internal_client(d.get("client_id"), firm_id)]

        def _sales_entries():
            return (db.table("journal_entries").select("id,client_id,reference_no,entry_date,source_id")
                    .eq("firm_id", firm_id).eq("entry_type", "Sales").eq("is_reversed", False)
                    .is_("deleted_at", "null").is_("reversal_of", "null"))

        by_source = fetch_all_in(_sales_entries, "source_id", [d["id"] for d in drafts], "id", label="posted_drafts.by_source")
        by_number = fetch_all_in(_sales_entries, "reference_no", [d.get("invoice_no") for d in drafts if d.get("invoice_no")],
                                 "id", label="posted_drafts.by_number")
        entries = {e["id"]: e for e in [*by_source, *by_number]}.values()
        out = []
        for d in sorted(drafts, key=lambda r: (str(r.get("invoice_date") or ""), str(r.get("invoice_no") or ""), str(r.get("id")))):
            held = next((e for e in entries
                         if str(e.get("client_id")) == str(d.get("client_id")) and (
                             str(e.get("source_id") or "") == str(d["id"])
                             or (e.get("reference_no") == d.get("invoice_no")
                                 and str(e.get("entry_date"))[:10] == str(d.get("invoice_date"))[:10]))), None)
            if held is None:
                continue
            out.append({"invoice": d, "entry": held})
        rows = []
        for n, item in enumerate(out):
            d, held = item["invoice"], item["entry"]
            blockers = None
            if n < POSTED_DRAFTS_CHECKED_AT_MOST:
                blockers = [b.as_dict() for b in issue_readiness_service.blockers_for_sales_invoice(db, firm_id, d)]
            rows.append({
                "invoice_id": d["id"], "client_id": d.get("client_id"), "invoice_no": d.get("invoice_no"),
                "invoice_date": d.get("invoice_date"), "total_paise": d.get("total_paise"),
                "entry_id": held["id"], "entry_reference_no": held.get("reference_no"), "entry_date": held.get("entry_date"),
                # None is "not asked" (past the limit); an empty list is "nothing in the way": a screen must not read one as the other.
                "blockers": blockers,
            })
        checked = min(len(rows), POSTED_DRAFTS_CHECKED_AT_MOST)
        return api_response(True, {"drafts": rows, "count": len(rows), "checked": checked, "not_checked": len(rows) - checked})
    except HTTPException:
        raise
    except Exception as e:
        _logger.error("list_posted_drafts: %s", e, exc_info=True)
        raise HTTPException(status_code=500, detail="Unable to complete invoice operation. Please try again.") from e


def _assert_repostable(inv: dict) -> None:
    """Only an ISSUED invoice that is not a carried-over opening document has an entry to repost (422 in words otherwise)."""
    if inv.get("status") != "issued":
        raise HTTPException(status_code=422, detail="Only issued invoices can be reposted")
    if opening_documents.carried_over(inv):
        raise HTTPException(status_code=422, detail=_OPENING_DOCUMENT_POSTS_NOTHING)


@router.post("/{invoice_id}/repost-journal")
def repost_journal(
    invoice_id: str,
    current_user: dict = Depends(rbac("accounting", "write")),
):
    """Remediate an issued-but-unposted invoice by posting its journal.
    Idempotent: if a journal already exists it is reused (_create_journal de-dups
    by reference_no+date+client) and the link is set. Returns the journal id."""
    _assert_invoice_scope(current_user, invoice_id)
    try:
        from services.phase2_journal_service import phase2_journal_service
        firm_id = current_user.get("firm_id", "")

        if _USE_MOCK:
            inv = next((i for i in MOCK_SALES_INVOICES if i["id"] == invoice_id), None)
            if not inv:
                raise HTTPException(status_code=404, detail=f"Invoice {invoice_id} not found")
            assert_partner_for_internal_id(inv.get("client_id"), current_user)
            _assert_repostable(inv)
            if inv.get("journal_entry_id"):
                return api_response(True, {"invoice_id": invoice_id, "journal_entry_id": inv["journal_entry_id"], "already_posted": True})
            jid = phase2_journal_service.journal_for_sales_invoice(
                inv, firm_id, inv["client_id"], created_by=current_user.get("id")) or "mock-journal"
            inv["journal_entry_id"] = jid
            return api_response(True, {"invoice_id": invoice_id, "journal_entry_id": jid, "already_posted": False})

        from core.supabase_client import get_supabase
        db = get_supabase()
        resp = db.table("client_sales_invoices").select("*").eq("id", invoice_id).eq("firm_id", firm_id).limit(1).execute()
        if not resp.data:
            raise HTTPException(status_code=404, detail=f"Invoice {invoice_id} not found")
        inv = resp.data[0]
        assert_partner_for_internal_id(inv.get("client_id"), current_user)
        _assert_repostable(inv)
        if inv.get("journal_entry_id"):
            return api_response(True, {"invoice_id": invoice_id, "journal_entry_id": inv["journal_entry_id"], "already_posted": True})

        # H3: reposting writes a dated journal — it must respect the FY lock exactly
        # like issue_invoice does (this path previously skipped the check).
        if inv.get("invoice_date"):
            period_validation_service.validate_posting_date(firm_id or "", inv["invoice_date"])

        try:
            journal_id = phase2_journal_service.journal_for_sales_invoice(
                inv, firm_id, inv.get("client_id", ""), created_by=current_user.get("id"))
        except journal_figures.EntryCannotBeReused as ve:
            raise HTTPException(status_code=409, detail=f"Cannot repost — {ve}") from ve
        except ValueError as ve:
            raise HTTPException(status_code=422, detail=f"Cannot repost — {ve} Seed the Chart of Accounts and retry.") from ve
        if not journal_id:
            raise HTTPException(status_code=500, detail="Cannot repost — journal posting failed. Retry after setup.")

        update_header(
            db, "client_sales_invoices", invoice_id, {"journal_entry_id": journal_id},
            firm_id=firm_id, client_id=inv.get("client_id"), actor=current_user,
            before={"journal_entry_id": inv.get("journal_entry_id")})
        log_event(firm_id, "sales_invoice", invoice_id, "repost_journal",
                  actor_id=current_user.get("auth_user_id"), actor_email=current_user.get("email"),
                  new_data={"journal_entry_id": journal_id})
        return api_response(True, {"invoice_id": invoice_id, "journal_entry_id": journal_id, "already_posted": False})
    except HTTPException:
        raise
    except Exception as e:
        _logger.error("repost_journal: %s", e)
        raise HTTPException(status_code=500, detail="Unable to complete invoice operation. Please try again.") from e


# ---------------------------------------------------------------------------
# Phase 2 — Invoice Delivery
# ---------------------------------------------------------------------------

class _SendInvoiceBody(BaseModel):
    to_email: Optional[str] = None


@router.get("/{invoice_id}/pdf")
def download_sales_invoice_pdf(
    invoice_id: str,
    current_user: dict = Depends(rbac("invoice", "read")),
):
    """Download a GST tax invoice PDF for a client_sales_invoice."""
    _assert_invoice_scope(current_user, invoice_id)
    from fastapi.responses import Response
    from services.invoice_pdf_service import get_sales_invoice_pdf
    if _USE_MOCK:
        raise HTTPException(status_code=501, detail="PDF not available in mock mode")
    firm_id = current_user.get("firm_id", "")
    try:
        pdf_bytes, filename = get_sales_invoice_pdf(invoice_id, firm_id)
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e)) from e
    except HTTPException:
        raise
    except Exception as e:
        _logger.error("download_sales_invoice_pdf %s: %s", invoice_id, e)
        raise HTTPException(status_code=500, detail="PDF generation failed") from e
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


def _do_send_invoice(invoice_id: str, body: _SendInvoiceBody, current_user: dict) -> dict:
    """
    Core send logic shared by /send and /resend.
    Creates a new invoice_deliveries row on every call — re-send always appends,
    preserving the full delivery history. Returns the standard API response dict.
    """
    from core.supabase_client import get_supabase
    from services.invoice_pdf_service import get_sales_invoice_pdf
    from services.client_invoice_look_service import wording_of
    from services.email_service import send_fee_invoice_to_client, send_invoice_to_customer

    db = get_supabase()
    firm_id     = current_user.get("firm_id", "")
    actor_id    = current_user.get("auth_user_id")
    actor_email = current_user.get("email")

    # 1. Load invoice — must belong to this firm
    inv_resp = (
        db.table("client_sales_invoices")
        .select("*, customers(id,name,email)")
        .eq("id", invoice_id)
        .eq("firm_id", firm_id)
        .maybe_single()
        .execute()
    )
    if not inv_resp.data:
        raise HTTPException(status_code=404, detail="Invoice not found")
    inv      = inv_resp.data
    customer = inv.get("customers") or {}

    # 2. Status guard: only issued invoices may be sent
    status = inv.get("status", "")
    if status == "draft":
        raise HTTPException(status_code=422, detail="Issue the invoice before sending it")
    if status == "cancelled":
        raise HTTPException(status_code=422, detail="Cannot send a cancelled invoice")

    # 3. Resolve destination email
    to_email = body.to_email or customer.get("email")
    if not to_email:
        raise HTTPException(
            status_code=422,
            detail="No email address available — add one to the customer record or provide it in the request",
        )

    # 4. Validate email format
    try:
        from email_validator import validate_email as _ve
        _ve(to_email, check_deliverability=False)
    except HTTPException:
        raise
    except Exception as _cause:
        raise HTTPException(status_code=422, detail=f"Invalid email address: {to_email}") from _cause

    # 5. Create delivery record (status=sending). Written with the privileged client (POST-A-008, the payment and delivery records):
    # both routes asked the person's invoice permission and that the invoice is a client's they may act for.
    delivery = (
        privileged_for(db).table("invoice_deliveries")
        .insert({
            "firm_id":       firm_id,
            "client_id":     inv["client_id"],
            "invoice_id":    invoice_id,
            "sent_to":       to_email,
            "sent_by_id":    actor_id,
            "sent_by_email": actor_email,
            "status":        "sending",
        })
        .execute()
    ).data[0]
    delivery_id = delivery["id"]

    # 6. Generate PDF
    try:
        pdf_bytes, pdf_filename = get_sales_invoice_pdf(invoice_id, firm_id)
    except HTTPException:
        raise
    except Exception as e:
        _logger.error("PDF gen failed for invoice %s: %s", invoice_id, e)
        privileged_for(db).table("invoice_deliveries").update({
            "status":        "failed",
            "error_message": f"PDF generation failed: {str(e)[:200]}",
        }).eq("id", delivery_id).eq("firm_id", firm_id).eq("client_id", inv["client_id"]).execute()
        raise HTTPException(status_code=500, detail="PDF generation failed") from e

    # 7. WHOSE INVOICE THIS IS, for the email body.
    #
    # THE CLIENT'S, NOT THE PRACTICE'S (no finding; found building SALES-13).
    # This mail carries a CLIENT's sales invoice to that client's CUSTOMER —
    # the PDF has refused the practice's name, logo and bank details since
    # `build_sales_invoice_pdf` was written, and the covering email was still
    # saying "Invoice INV/001 from Sharma & Co" and "Regards, Sharma & Co" to
    # somebody who bought goods from Acme Traders. It misstates who supplied,
    # and it tells the customer who their supplier's accountant is.
    #
    # `legal_name` first, then `client_name`: the same preference
    # `invoice_pdf_service._client_party(legal_name_first=True)` applies to
    # this very document, because Rule 46(b) wants the name the registration
    # is held in and the covering mail must agree with the invoice it carries.
    #
    # `email` rides on the same read (practice_management-04): it is the
    # CLIENT's contact address, the Reply-To of this mail, so a customer who
    # answers the invoice reaches the supplier who issued it. The client's
    # name is the From display name, but only where there IS one — the neutral
    # "Your supplier" is body text and is never put on a header.
    supplier_row = (
        db.table("clients").select("legal_name, client_name, email, is_internal")
        .eq("id", inv["client_id"]).eq("firm_id", firm_id)
        .maybe_single().execute()
    ).data or {}
    real_supplier_name = (supplier_row.get("legal_name")
                          or supplier_row.get("client_name"))
    firm_name = real_supplier_name or "Your supplier"

    # 8. Send via Resend
    letter = {
        "to": to_email, "firm_name": firm_name, "invoice_no": inv["invoice_no"], "invoice_date": str(inv["invoice_date"])[:10],
        "due_date": str(inv["due_date"])[:10] if inv.get("due_date") else None, "total_paise": inv.get("total_paise", 0),
        "pdf_bytes": pdf_bytes, "pdf_filename": pdf_filename, "sender_name": real_supplier_name, "reply_to": supplier_row.get("email"),
    }
    if supplier_row.get("is_internal"):
        # The practice's own fee invoice: the supplier IS the practice, so its own wording opens the mail (POST-A-960).
        success, provider_id = send_fee_invoice_to_client(client_name=customer.get("name") or "Client", firm_id=firm_id, **letter)
    else:
        opening = wording_of(db, firm_id, str(inv["client_id"]), {
            "customer_name": customer.get("name"), "business_name": real_supplier_name, "invoice_number": inv["invoice_no"],
            "invoice_amount": rupee_text(int(inv.get("total_paise") or 0)), "due_date": day_text(inv["due_date"]) if inv.get("due_date") else None})
        success, provider_id = send_invoice_to_customer(customer_name=customer.get("name") or "Customer", opening=opening, **letter)

    # 9. Update delivery status
    now_iso = datetime.now(timezone.utc).isoformat()
    update_data: dict = {"status": "sent" if success else "failed"}
    if provider_id:
        update_data["provider_message_id"] = provider_id
    if success:
        update_data["sent_at"] = now_iso
    else:
        update_data["error_message"] = GENERIC_SEND_FAILURE_MESSAGE
    privileged_for(db).table("invoice_deliveries").update(update_data).eq("id", delivery_id).eq(
        "firm_id", firm_id).eq("client_id", inv["client_id"]).execute()

    # 10. Audit log
    log_event(
        firm_id, "sales_invoice", invoice_id, "send",
        actor_id=actor_id, actor_email=actor_email,
        metadata={
            "sent_to":     to_email,
            "delivery_id": delivery_id,
            "status":      update_data["status"],
        },
    )

    if not success:                 # the attempt is kept as a failed delivery above, and the person is told it did not go
        raise HTTPException(status_code=502, detail=GENERIC_SEND_FAILURE_MESSAGE)
    final = (
        db.table("invoice_deliveries").select("*").eq("id", delivery_id).maybe_single().execute()
    ).data
    return api_response(True, final)


@router.post("/{invoice_id}/send")
def send_invoice(
    invoice_id: str,
    body: _SendInvoiceBody,
    current_user: dict = Depends(rbac("invoice", "write")),
):
    """Send an issued sales invoice PDF to the customer by email. Creates a delivery record."""
    _assert_invoice_scope(current_user, invoice_id)
    if _USE_MOCK:
        return api_response(True, {"status": "sent", "sent_to": body.to_email or "customer@example.com"})
    try:
        return _do_send_invoice(invoice_id, body, current_user)
    except HTTPException:
        raise
    except Exception as e:
        _logger.error("send_invoice %s: %s", invoice_id, e)
        raise HTTPException(status_code=500, detail="Unable to send invoice. Please try again.") from e


@router.post("/{invoice_id}/resend")
def resend_invoice(
    invoice_id: str,
    body: _SendInvoiceBody,
    current_user: dict = Depends(rbac("invoice", "write")),
):
    """Re-send an invoice PDF — identical to /send but semantically a resend. Always appends a new delivery record."""
    _assert_invoice_scope(current_user, invoice_id)
    if _USE_MOCK:
        return api_response(True, {"status": "sent", "sent_to": body.to_email or "customer@example.com"})
    try:
        return _do_send_invoice(invoice_id, body, current_user)
    except HTTPException:
        raise
    except Exception as e:
        _logger.error("resend_invoice %s: %s", invoice_id, e)
        raise HTTPException(status_code=500, detail="Unable to resend invoice. Please try again.") from e


@router.get("/{invoice_id}/deliveries")
def list_invoice_deliveries(
    invoice_id: str,
    current_user: dict = Depends(rbac("invoice", "read")),
):
    """List all delivery attempts for an invoice, newest first."""
    _assert_invoice_scope(current_user, invoice_id)
    if _USE_MOCK:
        return api_response(True, [])
    try:
        from core.supabase_client import get_supabase
        db = get_supabase()
        firm_id = current_user.get("firm_id", "")
        # Verify invoice belongs to this firm before returning delivery records
        exists = (
            db.table("client_sales_invoices")
            .select("id")
            .eq("id", invoice_id)
            .eq("firm_id", firm_id)
            .maybe_single()
            .execute()
        ).data
        if not exists:
            raise HTTPException(status_code=404, detail="Invoice not found")
        rows = (
            db.table("invoice_deliveries")
            .select("*")
            .eq("invoice_id", invoice_id)
            .order("created_at", desc=True)
            .execute()
        ).data or []
        return api_response(True, rows)
    except HTTPException:
        raise
    except Exception as e:
        _logger.error("list_invoice_deliveries %s: %s", invoice_id, e)
        raise HTTPException(status_code=500, detail="Unable to fetch delivery history. Please try again.") from e


# ---------------------------------------------------------------------------
# Phase 4.2 — Payment Reminders (collections only — posts no journal, changes
# no accounting figure; reminders reuse invoice_deliveries with kind='reminder').
# ---------------------------------------------------------------------------

@router.post("/{invoice_id}/remind")
def remind_invoice(
    invoice_id: str,
    current_user: dict = Depends(rbac("invoice", "write")),
):
    """Manually send an overdue-payment reminder (with the invoice PDF) to the
    customer. Allowed for any overdue invoice; bypasses the automatic cadence but
    never sends before the invoice is due. Records the send in invoice_deliveries."""
    _assert_invoice_scope(current_user, invoice_id)
    if _USE_MOCK:
        return api_response(True, {"sent": True, "to": "customer@example.com", "reminder_number": 1})
    from services import collections_service
    try:
        result = collections_service.send_invoice_reminder(
            current_user.get("firm_id", ""), invoice_id,
            actor_id=current_user.get("auth_user_id"))
        return api_response(True, result)
    except HTTPException:
        raise
    except Exception as e:
        _logger.error("remind_invoice %s: %s", invoice_id, e)
        raise HTTPException(status_code=500, detail="Unable to send reminder. Please try again.") from e


@router.get("/{invoice_id}/reminders")
def list_invoice_reminders(
    invoice_id: str,
    current_user: dict = Depends(rbac("invoice", "read")),
):
    """List all reminder sends for an invoice, newest first (kind='reminder')."""
    _assert_invoice_scope(current_user, invoice_id)
    if _USE_MOCK:
        return api_response(True, [])
    from services import collections_service
    try:
        rows = collections_service.invoice_reminder_history(current_user.get("firm_id", ""), invoice_id)
        return api_response(True, rows)
    except HTTPException:
        raise
    except Exception as e:
        _logger.error("list_invoice_reminders %s: %s", invoice_id, e)
        raise HTTPException(status_code=500, detail="Unable to fetch reminder history. Please try again.") from e

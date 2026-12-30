"""Credit notes — sales returns with GST reversal.
CGST Act Section 34: Credit notes for reduction in taxable value or tax charged.
IGST Act Sections 7 and 8: Intra-state → CGST+SGST; Inter-state → IGST.
"""
import os
import uuid
import logging
from datetime import date, datetime, timezone
from decimal import Decimal
from typing import ClassVar, FrozenSet, Optional, Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, Header
from pydantic import BaseModel, field_validator
from models.iso_date import IsoDate, PatchIsoDate
from models.clearable import draft_only_clears, patch_dict, put_back_on_a_draft, without
from models.common import api_response
from models.invoices import SalesNoteLineIn, registration_choice
from core import db_provider
from core.authz import assert_client_access, can_access_client
from core.exceptions import unexpected_failure
from domain.gst import compensation_cess
from domain.gst.uqc import recorded as unit_recorded
from domain.inventory import note_goods
from domain.inventory import stock_effect as stock_effects
from services import idempotency
from services import note_pdf_service
from services import inclusive_import
from services import named_row_ownership
from services import document_registration
from services import income_ledger
from services import operator_supply_service
from services import draft_document_lines
from core.permissions import rbac
from core.db_provider import privileged_for
from services.audit_service import log_document_edit, log_event
from services.document_header_writer import update_header
from domain.accounting import draft_integrity
from services import draft_integrity_service
from services.line_item_ownership import ItemOwner, check as check_items_are_the_clients
from domain.accounting import opening_documents as _opening
from services.note_target_guard import assert_a_note_can_reach
from services.period_validation_service import period_validation_service
from services import period_lock_service
from services.timeline_service import timeline_service
from services.numbering import sequence_after
from core.ist_clock import fy_code, ist_fy_label
from domain.money_sentence import rupee_text, rupee_whole_text
from core.observability import capture_posting_failure


class CreditNoteIn(BaseModel):
    client_id: str
    customer_id: str
    credit_note_date: IsoDate  # YYYY-MM-DD
    lines: list[SalesNoteLineIn]
    sales_invoice_id: str | None = None
    reason: str | None = None
    #: Did the goods on this note physically come back? Required to ISSUE a note that names goods (domain/inventory/note_goods).
    goods_returned: bool | None = None
    is_interstate: bool = False
    #: Which of the client's GST registrations it is issued under (POST-B-091). A note against an invoice takes the invoice's; one
    #: against none takes this, and none chosen is the client's main registration.
    registration_gstin: str | None = None
    #: The note the Notes box on the new-credit-note screen takes. The create model had no such field, so a note typed there was dropped on the way
    #: in and the note was saved without it (POST-A-399): the edit door has always had it.
    notes: str | None = None

    @field_validator("notes")
    @classmethod
    def _a_blank_note_is_no_note(cls, v):
        return (v.strip() or None) if isinstance(v, str) else v

    @field_validator("registration_gstin")
    @classmethod
    def _registration_choice(cls, v):
        return registration_choice(v)

    @field_validator("lines")
    @classmethod
    def at_least_one_line(cls, v: list) -> list:
        if not v:
            raise ValueError("Credit note must have at least one line.")
        return v


class CreditNoteUpdateIn(BaseModel):
    """The note can be cleared (POST-A-399): `notes` is typed by the person, is not a Rule 46 / s.34 particular and is a NULL-able column, so a
    request that sends it as null (or blank) takes it away (`models.clearable.patch_dict`). Everything else reads null as "not sent"."""
    CLEARABLE: ClassVar[FrozenSet[str]] = frozenset({"notes"})
    #: What a DRAFT may take away and an issued note may not (POST-A-399, the sixth slice): the document it is raised against and its reason.
    #: A create takes neither, so a draft may be without them; on an issued note both are frozen and a null still reads "not sent".
    CLEARABLE_ON_A_DRAFT: ClassVar[FrozenSet[str]] = frozenset({"sales_invoice_id", "reason"})
    customer_id: str | None = None
    credit_note_date: PatchIsoDate = None
    sales_invoice_id: str | None = None
    reason: str | None = None
    goods_returned: bool | None = None
    is_interstate: bool | None = None
    lines: list[SalesNoteLineIn] | None = None
    notes: str | None = None
    #: A draft's registration (POST-B-091); refused on an issued note. A null reads "not sent".
    registration_gstin: str | None = None

    @field_validator("registration_gstin")
    @classmethod
    def _registration_choice(cls, v):
        return registration_choice(v)


_USE_MOCK = not os.environ.get("SUPABASE_URL")
_logger = logging.getLogger("caflow.credit_notes")



router = APIRouter(prefix="/api/credit-notes", tags=["credit_notes"])

# ---------------------------------------------------------------------------
# Mock stores
# ---------------------------------------------------------------------------
MOCK_CREDIT_NOTES: list[dict] = []
MOCK_CREDIT_NOTE_LINES: list[dict] = []


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


#: The client `credit_note_allocations` is written through: the privileged one (POST-A-018, migration 513). A signed-in session
#: holds no write privilege on the table, so an application of a credit note to an invoice is written here and not as the
#: caller. Row security is no longer the second lock, so both writes name their firm.
_write_db = db_provider.service_db


def _cn_owner(current_user: dict, cn_id: str) -> tuple[bool, Optional[str]]:
    """`(row_exists, client_id)` for this credit note, firm-scoped.

    Mirrors sales_invoices.py's `_invoice_owner`: returns a pair rather than
    just the id so "no such credit note" and "a credit note with no
    client_id" cannot collapse into one answer.
    """
    if _USE_MOCK:
        cn = next((c for c in MOCK_CREDIT_NOTES if c.get("id") == cn_id), None)
        return (cn is not None, cn.get("client_id") if cn else None)
    from core.supabase_client import get_supabase
    rows = (get_supabase().table("credit_notes").select("client_id")
            .eq("id", cn_id).eq("firm_id", current_user.get("firm_id"))
            .limit(1).execute().data) or []
    return (bool(rows), rows[0].get("client_id") if rows else None)


def _assert_cn_scope(current_user: dict, cn_id: str) -> Optional[str]:
    """404 unless the caller may act on this credit note's client.

    can_access_client (not assert_client_access) and ONE fixed message for
    every failure branch — missing, wrong firm, and right firm but
    unassigned all read identically, so the response cannot be used as an
    oracle for which ids exist (mirrors year_end.py's _assert_engagement_scope).
    """
    found, client_id = _cn_owner(current_user, cn_id)
    if not found or not can_access_client(current_user, client_id):
        raise HTTPException(status_code=404, detail="Credit note not found")
    return client_id




def _next_cn_seq(db, firm_id: str, client_id: str, fy: str) -> int:
    from services.numbering import next_sequence
    return next_sequence(db, "credit_notes", f"CN-{fy}-",
                         firm_id=firm_id, client_id=client_id)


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
    # Full tax first, then split (SGST carries any odd paise) — matches the
    # sales-side fix in routers/sales_invoices.py. A credit note computed with
    # the old floor-each-half split could differ from its invoice's GST by
    # 1 paise per line, leaving a full-value credit note unable to fully
    # reverse its invoice (residue stuck in AR / GST output overstated).
    full_gst = (taxable_paise * gst_rate_bps) // 10000
    cgst = full_gst // 2
    sgst = full_gst - cgst
    return cgst, sgst, 0


def _section_34_2_warning(db, firm_id: str, client_id: str, note_date: str,
                          original_invoice: Optional[dict]) -> Optional[str]:
    """CGST §34(2), measured against the ORIGINAL SUPPLY's financial year.

    Returns the sentence to show the CA, or None. Never raises and never
    refuses: §34(2) bars the tax adjustment, not the document, and a lookup
    that fails must not stop a credit note being raised.
    `domain/gst/credit_note_window.py` holds the rule and the wording.
    """
    from domain.gst.credit_note_window import late_credit_note
    raw_supply = (original_invoice or {}).get("invoice_date")
    if not raw_supply:
        # No linked invoice, so no supply to measure against. Guessing the
        # supply's financial year from the NOTE's date would reproduce the
        # exact error this check exists to catch.
        return None
    try:
        supply = date.fromisoformat(str(raw_supply)[:10])
        note = date.fromisoformat(str(note_date)[:10])
    except (TypeError, ValueError):
        # Without two readable dates the s.34(2) window cannot be measured: no warning is invented.
        return None
    filed_on = None
    if db is not None:
        try:
            from services.gst_amendment_service import annual_returns_filed_safely
            filed_on = annual_returns_filed_safely(db, firm_id, client_id).get(
                ist_fy_label(supply))
        except Exception:                                          # noqa: BLE001
            # Fail OPEN, deliberately, and for the reason
            # annual_returns_filed_safely already argues: this date SHORTENS the
            # window, so a failed read that shortened it would report a
            # correction as expired when it is not. Without it the 30 November
            # statutory limit still applies, which is the answer the section
            # gives when no annual return has been furnished.
            filed_on = None
    return late_credit_note(note, supply, filed_on)


def _compute_lines(lines_data: list, is_interstate: bool, owner: Optional[ItemOwner] = None):
    """Shared by create and PATCH — matches debit_notes.py / purchase_credit_notes.py
    / sales_debit_notes.py's own _compute_lines exactly, including "unit"
    (those three routers originally omitted it, silently dropping every line's
    unit despite the column, model field and editor UI all supporting it). A line
    given no unit stores none, never NOS (POST-B-208)."""
    # Every line names an item of the note's own client (POST-A-246); None means there is no catalogue to read (mock mode).
    check_items_are_the_clients(owner, lines_data)
    computed, total_taxable, total_cgst, total_sgst, total_igst = [], 0, 0, 0, 0
    for ln in lines_data:
        ln = ln if isinstance(ln, dict) else ln.model_dump()
        qty = ln.get("quantity", 1)
        rate_paise = int(ln.get("rate_paise", 0))
        gst_rate_bps = int(ln.get("gst_rate_bps") or 0)
        if not gst_rate_bps and ln.get("gst_rate_percent"):
            gst_rate_bps = int(round(float(ln.get("gst_rate_percent")) * 100))
        taxable = int(Decimal(str(qty)) * rate_paise)
        cgst, sgst, igst = _compute_line_gst(taxable, gst_rate_bps, is_interstate)
        # Compensation cess on the SAME value of supply the three heads are charged on, by the one derivation every line table
        # that carries it uses (migration 615): a note adjusts a document whose lines were charged that way.
        cess = compensation_cess.line_columns(ln, taxable_paise=taxable, quantity=qty)
        total_taxable += taxable; total_cgst += cgst; total_sgst += sgst; total_igst += igst
        computed.append({
            "description": ln.get("description", ""), "hsn_sac": ln.get("hsn_sac", ""),
            "quantity": qty, "unit": unit_recorded(ln.get("unit")), "rate_paise": rate_paise, "gst_rate_bps": gst_rate_bps,
            "taxable_amount_paise": taxable, "cgst_paise": cgst, "sgst_paise": sgst,
            "igst_paise": igst, **cess,
            "line_total_paise": taxable + cgst + sgst + igst + cess["cess_paise"],
            # Which Product/Service (goods only, in practice) this return
            # restocks — migration 189. Optional: a line with no pick just
            # never moves stock (domain.inventory_service.apply_credit_note_to_inventory).
            "service_catalogue_id": ln.get("service_catalogue_id"),
            "cost_centre_id": ln.get("cost_centre_id"),
            "charge_kind": ln.get("charge_kind"),     # the invoice's freight, packing or insurance, corrected (POST-B-199)
        })
    return computed, total_taxable, total_cgst, total_sgst, total_igst


# ---------------------------------------------------------------------------
# Endpoints
# ---------------------------------------------------------------------------

@router.get("/")
def list_credit_notes(
    client_id: str = Query(..., description="CA client ID — required"),
    customer_id: Optional[str] = Query(None),
    current_user: dict = Depends(rbac("accounting", "read")),
):
    """List credit notes for a client."""
    assert_client_access(current_user, client_id)
    try:
        if _USE_MOCK:
            result = [cn for cn in MOCK_CREDIT_NOTES if cn["client_id"] == client_id and not cn.get("deleted_at")]
            if customer_id:
                result = [cn for cn in result if cn.get("customer_id") == customer_id]
            return api_response(True, result)

        from core.supabase_client import get_supabase
        db = get_supabase()
        # Tenant isolation: the service-role client bypasses RLS, so the firm filter
        # is the ONLY thing preventing a cross-tenant read via a guessed client_id (H15/L4).
        q = (db.table("credit_notes").select("*")
             .eq("firm_id", current_user.get("firm_id")).eq("client_id", client_id).is_("deleted_at", None))
        if customer_id:
            q = q.eq("customer_id", customer_id)
        resp = q.order("credit_note_date", desc=True).execute()
        return api_response(True, resp.data or [])
    except HTTPException:
        raise
    except Exception as e:
        _logger.error("list_credit_notes: %s", e)
        raise HTTPException(status_code=500, detail="Unable to complete credit note operation. Please try again.") from e


@router.post("/")
def create_credit_note_keyed(
    data: CreditNoteIn,
    current_user: dict = Depends(rbac("accounting", "write")),
    idempotency_key: Annotated[Optional[str], Header(alias=idempotency.HEADER)] = None,
    rates_include_gst: Annotated[bool, Query()] = False,
):
    """The same save sent again with the same key returns the first answer and makes no second document (POST-A-620, the rule
    of POST-B-279: `services/idempotency.run_once`); without a key it runs as before. The client's scope is asked before the key
    is claimed."""
    assert_client_access(current_user, data.client_id)
    # An import whose rates include GST (POST-A-587 (2)) is worked back before the key is claimed, so a replay compares the
    # note that was stored; an editor's save never sends the choice.
    data, worked = inclusive_import.rates_before_gst(data, rates_include_gst=rates_include_gst, label="Credit note")
    return inclusive_import.with_import_notes(idempotency.run_once(idempotency.store(), key=idempotency_key, current_user=current_user, operation="credit_note.create",
                                body=data.model_dump(), make=lambda: create_credit_note(data, current_user)), worked)


def create_credit_note(data: CreditNoteIn, current_user: dict):
    """
    Create a credit note.
    If sales_invoice_id is provided, inherit is_interstate from that invoice.
    CGST Act §34: Credit notes must reference the original supply.
    All money in integer paise.
    """
    try:
        data = data.model_dump()
        firm_id   = current_user.get("firm_id")
        client_id = data["client_id"]
        assert_client_access(current_user, client_id)
        lines_data = data.get("lines", [])
        if not lines_data:
            raise HTTPException(status_code=422, detail="At least one line item is required")

        # Determine is_interstate
        is_interstate = False
        original_invoice = None

        if _USE_MOCK:
            # Mock: if sales_invoice_id given, look it up
            if data.get("sales_invoice_id"):
                # The mock store is a module of this package: it is always importable, so there is no failure to swallow (POST-A-021).
                from routers.sales_invoices import MOCK_SALES_INVOICES  # mock store, table is client_sales_invoices in DB
                original_invoice = next(
                    (i for i in MOCK_SALES_INVOICES if i["id"] == data["sales_invoice_id"]),
                    None
                )
                if original_invoice:
                    is_interstate = original_invoice.get("is_interstate", False)
        else:
            from core.supabase_client import get_supabase
            db = get_supabase()
            # THE CUSTOMER IS THIS CLIENT'S (POST-A-338): the foreign key is not client-aware.
            named_row_ownership.customer_is_the_clients(db, firm_id, client_id, data["customer_id"])
            if data.get("sales_invoice_id"):
                inv_resp = (
                    db.table("client_sales_invoices")
                    # invoice_date as well as is_interstate: §34(2)'s window runs
                    # from the financial year of the ORIGINAL SUPPLY, so the
                    # supply's own date is the input, not the note's.
                    # `is_opening` because a §34 note against a carried-over
                    # invoice adjusts tax that was charged and DECLARED in the
                    # system the client migrated from: reducing this client's
                    # output tax by it claims a relief against a liability its
                    # own returns never carried (ACC-14, migration 391).
                    .select("is_interstate, invoice_date, is_opening, registration_gstin")
                    .eq("id", data["sales_invoice_id"])
                    .eq("firm_id", firm_id)
                    # CLIENT-SCOPED, and it was not (SALES-30). The service-role
                    # key bypasses RLS, so the `.eq("client_id", …)` filter is
                    # the isolation control, not a convenience — and a lookup by
                    # id alone let one client's credit note read ANOTHER client
                    # of the same firm's invoice. The issue path a few hundred
                    # lines below has always filtered it; the create path never
                    # did.
                    #
                    # The cost of the gap grew when §34(2) started reading
                    # through the same select: a cross-client link no longer
                    # only mis-set `is_interstate` (which fails safe, because
                    # issue re-derives the place of supply) — it measured the
                    # correction window from a stranger's invoice date, and that
                    # answer is a WARNING, so nothing downstream would catch it.
                    .eq("client_id", client_id)
                    .limit(1)
                    .execute()
                )
                if not inv_resp.data:
                    # 422 rather than a silent `original_invoice = None`. The
                    # note names an invoice; if that invoice is not this
                    # client's, the CA has picked the wrong one and every
                    # downstream answer — the tax split, the §34(2) window, the
                    # allocation at issue — would be computed as though the
                    # link were simply absent.
                    raise HTTPException(
                        status_code=422,
                        detail="The invoice this credit note refers to is not part of this client's books.")
                # ...AND IT IS THIS CUSTOMER'S (POST-A-553): the read above is scoped to the client and no further, so a note for one
                # customer could name another customer's invoice. Asked after the refusal above, which keeps its own sentence.
                named_row_ownership.note_invoice_is_its_customers(db, firm_id, client_id, data)
                original_invoice = inv_resp.data[0]
                if _opening.carried_over(original_invoice):
                    raise HTTPException(
                        status_code=422,
                        detail=(
                            "That invoice was carried over from the system this "
                            "client migrated from, so its GST was charged and "
                            "declared there. A §34 credit note here would reduce "
                            "this client's output tax by an amount its own "
                            "returns never declared. Raise the note in the system "
                            "that issued the invoice, or record the adjustment as "
                            "a change to the opening balance."))
                is_interstate = original_invoice.get("is_interstate", False)

        # WHICH REGISTRATION ISSUES IT (POST-B-091): the invoice's, for a note against one; the one chosen, for a note against none.
        registration = document_registration.MAIN if _USE_MOCK else document_registration.for_note(
            db, firm_id or "", client_id, original_table=document_registration.SALES_INVOICE,   # type: ignore[possibly-undefined]
            original_id=data.get("sales_invoice_id"), original_stored=(original_invoice or {}).get("registration_gstin") or "",
            chosen=data.get("registration_gstin"), on=data["credit_note_date"], note="credit note")

        # Compute lines (shared with the PATCH endpoint — see _compute_lines)
        computed_lines, total_taxable, total_cgst, total_sgst, total_igst = _compute_lines(
            lines_data, is_interstate, owner=None if _USE_MOCK else ItemOwner.live(firm_id or "", client_id))
        # The ledger each line takes from: the invoice's own, unless the line says another (POST-B-177).
        income_ledger.put_on(None if _USE_MOCK else db, firm_id or "", client_id, computed_lines, lines_data,   # type: ignore[possibly-undefined]
                             invoice_id=data.get("sales_invoice_id"))
        total_cess = compensation_cess.lines_cess(computed_lines)
        total_paise = total_taxable + total_cgst + total_sgst + total_igst + total_cess
        if total_paise <= 0:
            raise HTTPException(status_code=422, detail="Credit note total must be positive.")

        # Validate posting date is not in a locked financial year (migration 020)
        period_validation_service.validate_posting_date(firm_id or "", data["credit_note_date"])
        # ...and not inside a period whose return has already been filed. The FY
        # lock above is the CA's own switch; this is the portal's. §34(2) allows
        # a credit note to be declared only up to 30 November following the FY
        # or the date GSTR-9 was furnished, and once GSTR-1 for the note's own
        # period is filed that return cannot take it — the reduction goes in a
        # later period's amendment tables instead.
        if not _USE_MOCK:
            from core.supabase_client import get_supabase
            period_lock_service.assert_open(
                get_supabase(), firm_id or "", client_id, data["credit_note_date"], outward=True)

        # §34(2): CAN THIS NOTE STILL REDUCE THE TAX? A THIRD QUESTION, ABOUT A
        # THIRD PERIOD. The two checks above both ask about the NOTE's own date
        # — is its year locked, is its return filed. §34(2) asks about the
        # SUPPLY's year, which is often a different one and is sometimes closed
        # while the note's own period is wide open: a June 2025 invoice credited
        # in January 2027 sits in an open period and outside a window that shut
        # on 30 November 2026 (SALES-25a).
        #
        # A WARNING, not a refusal. §34(2) bars the tax ADJUSTMENT, not the
        # document — a commercial credit note after the window is lawful, it
        # simply carries no GST. `domain/gst/credit_note_window.py` carries the
        # reasoning and the wording.
        section_34_warning = _section_34_2_warning(
            None if _USE_MOCK else db, firm_id or "", client_id,   # type: ignore[possibly-undefined]
            data["credit_note_date"], original_invoice)

        # The FY of the NUMBER comes from the DOCUMENT'S OWN DATE, not from
        # today (SALES-24). A March-dated document keyed in April used to be
        # numbered into next year's series and sat out of order in the year it
        # belongs to; the lock and period checks above used the document date
        # correctly all along. core.ist_clock.fy_code also fixes the second
        # half of the same line: `datetime.now(timezone.utc)` is still on
        # 31 March between 00:00 and 05:30 IST on 1 April.
        fy = fy_code(data["credit_note_date"])

        if _USE_MOCK:
            seq = sequence_after(
                (cn.get("credit_note_no") for cn in MOCK_CREDIT_NOTES
                 if cn["client_id"] == client_id), f"CN-{fy}-")
            cn_no = f"CN-{fy}-{seq:04d}"
            cn_id = str(uuid.uuid4())
            cn = {
                "id":                   cn_id,
                "firm_id":              firm_id,
                "client_id":            client_id,
                "customer_id":          data["customer_id"],
                "sales_invoice_id":     data.get("sales_invoice_id"),
                "credit_note_no":       cn_no,
                "credit_note_date":     data["credit_note_date"],
                "reason":               data.get("reason", ""),
                "notes":                data.get("notes"),
                "goods_returned":       data.get("goods_returned"),
                "is_interstate":        is_interstate,
                "taxable_amount_paise": total_taxable,
                "cgst_paise":           total_cgst,
                "sgst_paise":           total_sgst,
                "igst_paise":           total_igst,
                "cess_paise":           total_cess,
                "total_paise":          total_paise,
                "total_gst_paise":      total_cgst + total_sgst + total_igst,
                "status":               "draft",
                "created_at":           datetime.now(timezone.utc).isoformat(),
                "lines":                computed_lines,
            }
            MOCK_CREDIT_NOTES.append(cn)
            for ln in computed_lines:
                ln["id"]             = str(uuid.uuid4())
                ln["credit_note_id"] = cn_id
                MOCK_CREDIT_NOTE_LINES.append(ln)
            # Advisory, and never stored: it describes the moment the note was
            # raised against the supply's own window, not a fact about the row.
            cn["section_34_2_warning"] = section_34_warning
            return api_response(True, cn)

        cn_payload = {
            "firm_id":              firm_id,
            "client_id":            client_id,
            "customer_id":          data["customer_id"],
            "sales_invoice_id":     data.get("sales_invoice_id"),
            "registration_gstin":   registration.stored,
            "credit_note_date":     data["credit_note_date"],
            "reason":               data.get("reason", ""),
            "notes":                data.get("notes"),
            "is_interstate":        is_interstate,
            "taxable_amount_paise": total_taxable,
            "cgst_paise":           total_cgst,
            "sgst_paise":           total_sgst,
            "igst_paise":           total_igst,
            "cess_paise":           total_cess,
            "total_paise":          total_paise,
            "total_gst_paise":      total_cgst + total_sgst + total_igst,
            "status":               "draft",
            "created_at":           datetime.now(timezone.utc).isoformat(),
        }
        cn_payload.update(note_goods.stated_column(data))   # written only when stated (domain/inventory/note_goods)

        from services.numbering import insert_numbered_document_with_lines
        cn = insert_numbered_document_with_lines(
            db, "credit_notes", cn_payload, "credit_note_no",
            lambda s: f"CN-{fy}-{s:04d}",
            lambda: _next_cn_seq(db, firm_id, client_id, fy),
            "credit_note_lines", computed_lines, "credit_note_id")
        cn_id = cn.get("id", str(uuid.uuid4()))
        cn["lines"] = computed_lines

        log_event(
            firm_id or "", "credit_note", cn_id,
            "create", actor_id=current_user.get("auth_user_id"),
            actor_email=current_user.get("email"), new_data=cn,
        )
        cn["section_34_2_warning"] = section_34_warning
        return api_response(True, cn)
    except HTTPException:
        raise
    except Exception as e:
        _logger.error("create_credit_note: %s", e)
        raise HTTPException(status_code=500, detail="Unable to complete credit note operation. Please try again.") from e


@router.get("/{cn_id}")
def get_credit_note(
    cn_id: str,
    current_user: dict = Depends(rbac("accounting", "read")),
):
    """Get a single credit note with its line items."""
    _assert_cn_scope(current_user, cn_id)
    try:
        if _USE_MOCK:
            cn = next((c for c in MOCK_CREDIT_NOTES if c["id"] == cn_id and not c.get("deleted_at")), None)
            if not cn:
                raise HTTPException(status_code=404, detail=f"Credit note {cn_id} not found")
            cn["lines"] = [ln for ln in MOCK_CREDIT_NOTE_LINES if ln.get("credit_note_id") == cn_id]
            return api_response(True, cn)

        from core.supabase_client import get_supabase
        db = get_supabase()
        resp = (db.table("credit_notes").select("*").eq("id", cn_id)
                .eq("firm_id", current_user.get("firm_id")).is_("deleted_at", None).limit(1).execute())
        if not resp.data:
            raise HTTPException(status_code=404, detail=f"Credit note {cn_id} not found")
        cn = resp.data[0]
        lines_resp = db.table("credit_note_lines").select("*").eq("credit_note_id", cn_id).order("sort_order").execute()
        cn["lines"] = lines_resp.data or []
        # §34(2), DERIVED ON EVERY READ RATHER THAN STORED. It is a function of
        # three dates the books already hold — the supply's, the note's, and the
        # annual return's — so a column would be a cache that goes stale the day
        # GSTR-9 is furnished. Deriving also means the drawer keeps saying it
        # after the toast that first said it has gone.
        supply_row = None
        if cn.get("sales_invoice_id"):
            inv = (db.table("client_sales_invoices").select("invoice_date")
                   .eq("id", cn["sales_invoice_id"])
                   .eq("firm_id", current_user.get("firm_id"))
                   # Client-scoped for SALES-30's reason: the link is a stored FK
                   # to another document, not this row's own identity, so the
                   # caller's scope check on the NOTE says nothing about the
                   # invoice. A note created before the create path was scoped
                   # can still carry a foreign link, and reading it here would
                   # measure §34(2) from a stranger's date.
                   .eq("client_id", cn.get("client_id"))
                   .limit(1).execute()).data
            supply_row = inv[0] if inv else None
        cn["section_34_2_warning"] = _section_34_2_warning(
            db, current_user.get("firm_id") or "", cn.get("client_id") or "",
            cn.get("credit_note_date") or "", supply_row)
        return api_response(True, cn)
    except HTTPException:
        raise
    except Exception as e:
        _logger.error("get_credit_note: %s", e)
        raise HTTPException(status_code=500, detail="Unable to complete credit note operation. Please try again.") from e


@router.get("/{cn_id}/pdf")
def download_credit_note_pdf(cn_id: str, current_user: dict = Depends(rbac("accounting", "read"))):
    """The credit note as the paper its customer is given: CGST s.34(1), with the particulars of Rule 53(1A) (POST-A-922)."""
    _assert_cn_scope(current_user, cn_id)
    if _USE_MOCK:
        raise HTTPException(status_code=501, detail="PDF not available in mock mode")
    return note_pdf_service.note_pdf_response("credit", cn_id, current_user.get("firm_id", ""))


@router.patch("/{cn_id}")
def update_credit_note(cn_id: str, data: CreditNoteUpdateIn, current_user: dict = Depends(rbac("accounting", "write"))):
    """Edit a DRAFT credit note — full edit, including lines. Once issued, a
    credit note is immutable like a Sales Invoice past issue; the correction
    path is a fresh note, not an edit (CGST Act §34). notes stays editable
    regardless of status (mirrors sales_invoices' own soft-update fields —
    this router has no attachment concept, matching the Sales Invoice
    baseline, which has none either)."""
    _assert_cn_scope(current_user, cn_id)
    try:
        # What only a draft may take away (the document it is raised against, the reason): held aside until the stored note is read.
        draft_clears = draft_only_clears(data)
        data = without(patch_dict(data), draft_clears)
        lines_data = data.pop("lines", None)
        soft_fields = {"notes"}

        if _USE_MOCK:
            for i, c in enumerate(MOCK_CREDIT_NOTES):
                if c["id"] == cn_id and not c.get("deleted_at"):
                    if c.get("status") != "draft" and (set(data.keys()) - soft_fields or lines_data is not None):
                        raise HTTPException(status_code=422, detail="Only a draft credit note can be edited — issue a new credit note to correct an issued one (CGST Act §34).")
                    put_back_on_a_draft(data, draft_clears, c.get("status"))
                    computed = []
                    if lines_data is not None:
                        is_interstate = data.get("is_interstate", c.get("is_interstate", False))
                        computed, total_taxable, total_cgst, total_sgst, total_igst = _compute_lines(
                            lines_data, is_interstate, owner=None)   # mock mode has no catalogue
                        total_cess = compensation_cess.lines_cess(computed)
                        total_paise = total_taxable + total_cgst + total_sgst + total_igst + total_cess
                        if total_paise <= 0:
                            raise HTTPException(status_code=422, detail="Credit note total must be positive.")
                        data.update({
                            "taxable_amount_paise": total_taxable, "cgst_paise": total_cgst,
                            "sgst_paise": total_sgst, "igst_paise": total_igst, "cess_paise": total_cess, "total_paise": total_paise,
                            "total_gst_paise": total_cgst + total_sgst + total_igst,
                        })
                        MOCK_CREDIT_NOTE_LINES[:] = [l for l in MOCK_CREDIT_NOTE_LINES if l.get("credit_note_id") != cn_id]
                        for ln in computed:
                            MOCK_CREDIT_NOTE_LINES.append({**ln, "credit_note_id": cn_id})
                    MOCK_CREDIT_NOTES[i] = {**c, **data}
                    return api_response(True, {**MOCK_CREDIT_NOTES[i], "lines": computed or [l for l in MOCK_CREDIT_NOTE_LINES if l.get("credit_note_id") == cn_id]})
            raise HTTPException(status_code=404, detail=f"Credit note {cn_id} not found")

        from core.supabase_client import get_supabase
        db = get_supabase()
        firm_id = current_user.get("firm_id")
        resp = (db.table("credit_notes").select("*")
                .eq("id", cn_id).eq("firm_id", firm_id).is_("deleted_at", None).limit(1).execute())
        if not resp.data:
            raise HTTPException(status_code=404, detail=f"Credit note {cn_id} not found")
        c = resp.data[0]
        named_row_ownership.customer_is_the_clients(db, firm_id, c.get("client_id"), data.get("customer_id"))
        named_row_ownership.note_invoice_is_its_customers(db, firm_id, c.get("client_id"), data, c, cleared="sales_invoice_id" in draft_clears)
        status = c.get("status")
        if status != "draft" and (set(data.keys()) - soft_fields or lines_data is not None):
            raise HTTPException(
                status_code=422,
                detail="Only a draft credit note can be edited — issue a new credit note to correct an issued one (CGST Act §34).",
            )
        put_back_on_a_draft(data, draft_clears, status)
        document_registration.on_note_edit(db, firm_id or "", c, data, link_field="sales_invoice_id", date_field="credit_note_date",
                                           original_table=document_registration.SALES_INVOICE,
                                           cleared="sales_invoice_id" in draft_clears, note="credit note")
        if data.get("credit_note_date"):
            period_validation_service.validate_posting_date(firm_id or "", data["credit_note_date"])
            if not _USE_MOCK:
                from core.supabase_client import get_supabase
                # Both dates: moving a note OUT of a filed period changes that
                # return's figures as much as moving one in.
                period_lock_service.assert_open(
                    get_supabase(), firm_id or "", c.get("client_id"), c.get("credit_note_date"), outward=True)
                period_lock_service.assert_open(
                    get_supabase(), firm_id or "", c.get("client_id"), data["credit_note_date"], outward=True)

        if lines_data is not None:
            is_interstate = data.get("is_interstate", c.get("is_interstate", False))
            computed, total_taxable, total_cgst, total_sgst, total_igst = _compute_lines(
                lines_data, is_interstate,
                owner=ItemOwner.live(current_user.get("firm_id") or "", c.get("client_id") or ""))
            total_cess = compensation_cess.lines_cess(computed)
            total_paise = total_taxable + total_cgst + total_sgst + total_igst + total_cess
            if total_paise <= 0:
                raise HTTPException(status_code=422, detail="Credit note total must be positive.")
            data.update({
                "taxable_amount_paise": total_taxable, "cgst_paise": total_cgst,
                "sgst_paise": total_sgst, "igst_paise": total_igst, "cess_paise": total_cess, "total_paise": total_paise,
                "total_gst_paise": total_cgst + total_sgst + total_igst,
            })
            income_ledger.put_on(db, firm_id or "", c.get("client_id") or "", computed, lines_data,
                                 invoice_id=data.get("sales_invoice_id", c.get("sales_invoice_id")))
            draft_document_lines.replace_draft_lines(db, "credit_note", cn_id, firm_id or "", computed, edited_by=current_user)

        if data:
            upd = privileged_for(db).table("credit_notes").update(data).eq("id", cn_id).eq("firm_id", firm_id).eq("client_id", c.get("client_id")).execute()
            updated = upd.data[0] if upd.data else {**c, **data}
            # WHAT THE EDIT REPLACED IS RECORDED (POST-A-424), by the application whatever the database captures. This route logged
            # nothing, and a note that was changed or cleared left no record of what it had been on a deployment without the capture.
            log_document_edit(
                firm_id or "", "credit_note", cn_id, c, data,
                actor_id=current_user.get("auth_user_id"), actor_email=current_user.get("email"), updated=updated,
                matched=bool(upd.data),
            )
        else:
            updated = c
        lines = (db.table("credit_note_lines").select("*").eq("credit_note_id", cn_id).order("sort_order").execute().data or [])
        return api_response(True, {**updated, "lines": lines})
    except HTTPException:
        raise
    except Exception as e:
        _logger.error("update_credit_note: %s", e)
        raise HTTPException(status_code=500, detail="Unable to complete credit note operation. Please try again.") from e


@router.post("/{cn_id}/issue")
def issue_credit_note(
    cn_id: str,
    current_user: dict = Depends(rbac("accounting", "write")),
):
    """
    Transition credit note draft → issued.
    Auto-creates journal entry via Phase2JournalService.
    CGST Act §34: Credit note must be issued to reverse GST liability.
    """
    _assert_cn_scope(current_user, cn_id)
    try:
        from services.phase2_journal_service import phase2_journal_service

        if _USE_MOCK:
            for i, cn in enumerate(MOCK_CREDIT_NOTES):
                if cn["id"] == cn_id:
                    if cn.get("status") != "draft":
                        raise HTTPException(status_code=422, detail="Only draft credit notes can be issued")
                    MOCK_CREDIT_NOTES[i]["status"]    = "issued"
                    MOCK_CREDIT_NOTES[i]["issued_at"] = datetime.now(timezone.utc).isoformat()
                    phase2_journal_service.journal_for_credit_note(
                        MOCK_CREDIT_NOTES[i],
                        current_user.get("firm_id", ""),
                        MOCK_CREDIT_NOTES[i]["client_id"],
                        created_by=current_user.get("id"),
                    )
                    return api_response(True, MOCK_CREDIT_NOTES[i])
            raise HTTPException(status_code=404, detail=f"Credit note {cn_id} not found")

        from core.supabase_client import get_supabase
        db, firm_id = get_supabase(), current_user.get("firm_id")
        # Tenant isolation (OOS-5): firm-scope the guard read and the write so a
        # foreign-firm credit-note id cannot be read or mutated under service-role.
        resp = db.table("credit_notes").select("*").eq("id", cn_id).eq("firm_id", firm_id).is_("deleted_at", None).limit(1).execute()
        if not resp.data:
            raise HTTPException(status_code=404, detail=f"Credit note {cn_id} not found")
        cn = resp.data[0]
        draft_integrity_service.assert_a_draft(cn, not_a_draft="Only draft credit notes can be issued")
        # POST-A-371: a note that names goods says whether they came back BEFORE anything is posted, so the stock effect is never assumed.
        names_goods = note_goods.refuse_unless_stated(db, "credit_note", cn, firm_id=firm_id or "", note_id=cn_id)
        # FY-lock: issuing posts a dated journal — block if the year was locked after
        # the draft was created (deferred-posting gap).
        if cn.get("credit_note_date"):
            period_validation_service.validate_posting_date(firm_id or "", cn["credit_note_date"])
            # Re-checked at ISSUE, not only at create: a draft raised in June
            # and issued in September posts with its June date, and GSTR-1 for
            # June may have been filed in between.
            period_lock_service.assert_open(
                get_supabase(), firm_id or "", cn.get("client_id"), cn["credit_note_date"], outward=True)

        # POST-A-335: the stored figures are what the journal posts, and a draft is a row a member's own token can still change,
        # so the draft is asked whether it adds up to its own lines (and is not flagged as carried over) before anything is posted.
        draft_integrity_service.assert_draft_adds_up(db, draft_integrity.CREDIT_NOTE, cn)
        operator_supply_service.refuse_tax_the_operator_pays(db, cn)
        client_id, cn_total, inv_id = cn.get("client_id", ""), int(cn.get("total_paise") or 0), cn.get("sales_invoice_id")

        # ── (C1) Apply the credit note to the linked invoice's SUB-LEDGER before
        # posting to the GL, capturing prior values for rollback. A credit note may
        # not exceed the invoice's net outstanding (CGST Act §34: it corrects an
        # existing supply's value/tax and cannot exceed it). This keeps the invoice
        # sub-ledger, the GL AR control (moved by the journal below) and the customer
        # statement reconciled: invoice net outstanding = total − paid − credited.
        prior_inv = None
        # The supply's own date, for §34(2) below. Kept separately from
        # `prior_inv`, which is a rollback snapshot of exactly the two columns
        # the compensation writes back and must not grow a third.
        supply_invoice: Optional[dict] = None
        if inv_id and cn_total > 0:
            # task #227 audit finding: CAS-guarded (mirrors receipts._adjust_invoice_paid
            # and reversal_service's rollback helpers) — a plain read-then-write here
            # raced with any CONCURRENT credit note issuance against the same invoice,
            # silently losing whichever wrote second (a lost update to credited_paise,
            # not merely a stale-ceiling read the outstanding check alone would catch).
            for _attempt in range(6):
                inv_resp = (db.table("client_sales_invoices")
                            # invoice_date rides along free on a query that is
                            # already made: §34(2)'s window runs from the
                            # ORIGINAL SUPPLY's financial year, and issuing is
                            # when the reduction actually reaches the books.
                            .select("total_paise,paid_paise,credited_paise,debit_note_paise,status,invoice_date,invoice_no,txn_currency")
                            .eq("id", inv_id).eq("firm_id", firm_id).eq("client_id", client_id).limit(1).execute())
                if not inv_resp.data:
                    raise HTTPException(status_code=422, detail="Linked invoice is not part of this client's books.")
                inv = inv_resp.data[0]
                # A draft or cancelled invoice cannot be credited, and (POST-A-579) neither can one billed in a foreign currency: a
                # credit note moves the rupee amount and carries no foreign one. Refused before anything is written.
                assert_a_note_can_reach(inv, is_bill=False, note="credit note", number=inv.get("invoice_no") or inv_id, cannot="credit")
                total       = int(inv.get("total_paise") or 0)
                paid        = int(inv.get("paid_paise") or 0)
                raw_credited = inv.get("credited_paise")   # CAS guard must match this exact stored value
                credited    = int(raw_credited or 0)
                # A sales debit note (CGST Act §34(3)) increases what's receivable
                # before this credit note's own reduction is applied.
                debit_noted = int(inv.get("debit_note_paise") or 0)
                effective_total = total + debit_noted
                net_outstanding = effective_total - paid - credited
                if cn_total > net_outstanding:
                    raise HTTPException(
                        status_code=422,
                        detail=(f"Credit note ({rupee_text(cn_total)}) exceeds the invoice's outstanding "
                                f"({rupee_text(net_outstanding)})."),
                    )
                new_credited = credited + cn_total
                settled = paid + new_credited
                new_status = "paid" if settled >= effective_total else ("partially_paid" if settled > 0 else inv.get("status"))
                upd = update_header(
                    db, "client_sales_invoices", inv_id,
                    {"credited_paise": new_credited, "status": new_status},
                    firm_id=firm_id, client_id=client_id, actor=current_user,
                    expect={"credited_paise": raw_credited},
                    before={"credited_paise": credited, "status": inv.get("status")})
                if upd.data:
                    prior_inv = {"credited_paise": credited, "status": inv.get("status")}
                    supply_invoice = {"invoice_date": inv.get("invoice_date")}
                    break
            else:
                raise HTTPException(status_code=409, detail=f"Invoice {inv_id} is being updated concurrently — please retry.")
            try:
                _write_db().table("credit_note_allocations").insert({
                    "firm_id": firm_id, "credit_note_id": cn_id,
                    "sales_invoice_id": inv_id, "allocated_paise": cn_total,
                }).execute()
            except Exception:
                update_header(
                    db, "client_sales_invoices", inv_id,
                    {"credited_paise": credited, "status": prior_inv["status"]},
                    firm_id=firm_id, client_id=client_id, actor=current_user,
                    before={"credited_paise": new_credited, "status": new_status},
                    reason="the credit note's application could not be recorded")
                raise

        # ── Post the GL journal (Dr Sales Returns + Dr GST reversed / Cr Trade
        # Receivables). On failure, roll back the sub-ledger application so the books
        # never go partial; the credit note stays a re-tryable draft.
        try:
            journal_id = phase2_journal_service.journal_for_credit_note(
                cn=cn, firm_id=firm_id or "", client_id=client_id, created_by=current_user.get("id"),
            )
            if not journal_id:
                raise RuntimeError("credit-note journal posting returned no id")
        except Exception as jerr:
            if prior_inv is not None and inv_id:
                try:
                    (_write_db().table("credit_note_allocations").delete()
                     .eq("credit_note_id", cn_id).eq("sales_invoice_id", inv_id).eq("firm_id", firm_id).execute())
                    update_header(
                        db, "client_sales_invoices", inv_id,
                        {"credited_paise": prior_inv["credited_paise"], "status": prior_inv["status"]},
                        firm_id=firm_id, client_id=client_id, actor=current_user,
                        before={"credited_paise": new_credited, "status": new_status},
                        reason="the credit note's journal could not be posted")
                except Exception as swallowed:
                    capture_posting_failure(swallowed, operation="credit_note.allocation_rollback", firm_id=firm_id, credit_note_id=cn_id, invoice_id=inv_id)
            # A deliberate business-rule rejection (e.g. period_validation_service's
            # locked-FY check inside the journal kernel) carries a real, actionable
            # status+message the CA needs (e.g. "FY 2025-26 is locked for posting") —
            # collapsing it into "Please try again" is actively misleading, since
            # retrying identical input will never succeed. Only a genuinely
            # unexpected failure gets the safe generic message.
            if isinstance(jerr, HTTPException):
                _logger.error("issue_credit_note: journal posting failed (HTTP %s); application rolled back: %s",
                               jerr.status_code, jerr.detail)
                raise
            raise unexpected_failure("Unable to issue credit note. Please try again.", jerr, logger=_logger, where="issue_credit_note: journal posting failed; application rolled back") from jerr

        # ── Mark the credit note issued and record how much was applied to invoices.
        applied = cn_total if (inv_id and cn_total > 0) else 0
        # No issued_at: credit_notes has never had that column, and PostgREST
        # rejects the WHOLE update over one unknown name — so this statement
        # failed every time, AFTER the GL journal above had already posted and
        # committed. A credit note could not be issued: the ledger moved and
        # the document stayed draft. The status flip is the fact, updated_at
        # carries the time, and audit_log records who and when.
        upd = update_header(
            db, "credit_notes", cn_id,
            {"status": "issued", "applied_paise": applied},
            firm_id=firm_id, client_id=client_id, actor=current_user,
            before={"status": cn.get("status"), "applied_paise": cn.get("applied_paise")})
        updated_cn = upd.data[0] if upd.data else {**cn, "status": "issued", "applied_paise": applied}

        log_event(
            firm_id or "", "credit_note", cn_id,
            "status_change", actor_id=current_user.get("auth_user_id"),
            actor_email=current_user.get("email"),
            new_data={"status": "issued", "journal_entry_id": journal_id, "applied_paise": applied},
        )
        # Record timeline event for issued credit note
        timeline_service.log_timeline_event(
            client_id=client_id,
            firm_id=firm_id or "",
            financial_year=ist_fy_label(updated_cn.get("credit_note_date")),
            category="accounting",
            event_type="credit_note_issued",
            title=f"Credit Note {updated_cn.get('credit_note_no', '')} issued",
            description=f"Credit note for {rupee_whole_text(updated_cn.get('total_paise', 0))} issued.",
            severity="success",
            entity_type="credit_note",
            entity_id=cn_id,
            amount_paise=updated_cn.get("total_paise"),
            actor_id=current_user.get("auth_user_id"),
            actor_name=current_user.get("email"),
        )

        # Inventory: sales return — goods physically return to stock (goods
        # lines only). Runs AFTER issuance and the AR/GL effects above have
        # committed — never blocks issuing the credit note.
        # What it did comes back and rides on the response (POST-A-092).
        from domain.inventory_service import apply_credit_note_to_inventory
        stock = stock_effects.guarded(
            "credit_note", updated_cn.get("credit_note_no"),
            lambda: apply_credit_note_to_inventory(
                db, firm_id=firm_id or "", client_id=client_id,
                # journal_entries.created_by FK references users(id), not auth_user_id.
                credit_note=updated_cn, created_by=current_user.get("id"),
            ),
            lambda e: _logger.error("issue_credit_note: inventory apply failed for %s: %s", cn_id, e, exc_info=True),
        )

        updated_cn["journal_entry_id"] = journal_id
        stock_effects.attach(updated_cn, stock)
        note_goods.attach_declined(updated_cn, "credit_note", names_goods)
        # §34(2), said again at the moment it bites. Create warns when the note
        # is drafted; this is when the reduction reaches the ledger and the
        # return, and a draft raised inside the window can be issued outside it.
        # Still a warning: the section bars the tax adjustment, not the document.
        updated_cn["section_34_2_warning"] = _section_34_2_warning(
            db, firm_id or "", client_id, cn.get("credit_note_date") or "", supply_invoice)
        return api_response(True, updated_cn)
    except HTTPException:
        raise
    except Exception as e:
        raise unexpected_failure("Unable to complete credit note operation. Please try again.", e, logger=_logger, where="issue_credit_note") from e


# Human-readable phrasing for statuses that block deletion.
_DELETE_BLOCKED = {"issued": "an issued", "applied": "an applied"}


@router.delete("/{cn_id}")
def delete_credit_note(
    cn_id: str,
    current_user: dict = Depends(rbac("accounting", "write")),
):
    """Hard-delete a DRAFT credit note.

    Only drafts may be deleted. Issued/applied credit notes are protected —
    once issued they carry a posted journal and, if linked to an invoice,
    have already reduced that invoice's outstanding balance (CGST Act §34);
    removing one outright would corrupt both. The row is genuinely removed
    (not soft-deleted): the create/delete audit_log events already capture
    the full document and a status summary respectively, independent of
    whether the row itself still exists.
    """
    _assert_cn_scope(current_user, cn_id)
    try:
        if _USE_MOCK:
            for i, cn in enumerate(MOCK_CREDIT_NOTES):
                if cn["id"] == cn_id and not cn.get("deleted_at"):
                    st = cn.get("status")
                    if st != "draft":
                        raise HTTPException(
                            status_code=422,
                            detail=f"Cannot delete {_DELETE_BLOCKED.get(st, st)} credit note — only drafts can be deleted",
                        )
                    MOCK_CREDIT_NOTES.pop(i)
                    return api_response(True, {"id": cn_id, "deleted": True})
            raise HTTPException(status_code=404, detail=f"Credit note {cn_id} not found")

        from core.supabase_client import get_supabase
        db = get_supabase()
        firm_id = current_user.get("firm_id")
        resp = (
            db.table("credit_notes").select("*")
            .eq("id", cn_id).eq("firm_id", firm_id).is_("deleted_at", None).limit(1).execute()
        )
        if not resp.data:
            raise HTTPException(status_code=404, detail=f"Credit note {cn_id} not found")
        cn = resp.data[0]
        st = cn.get("status")
        if st != "draft":
            raise HTTPException(
                status_code=422,
                detail=f"Cannot delete {_DELETE_BLOCKED.get(st, st)} credit note — only drafts can be deleted",
            )

        # Hard delete — draft-only, so credit_note_lines cascades automatically
        # (FK ON DELETE CASCADE); nothing else can reference a still-draft
        # note. The audit_log 'delete' event below (and the 'create' event's
        # full snapshot) survive independently — audit_log.entity_id is a
        # bare text column, not an FK.
        privileged_for(db).table("credit_notes").delete().eq("id", cn_id).eq("firm_id", firm_id).eq("client_id", cn.get("client_id")).execute()

        log_event(
            firm_id or "", "credit_note", cn_id,
            "delete", actor_id=current_user.get("auth_user_id"),
            actor_email=current_user.get("email"),
            old_data={
                "credit_note_no": cn.get("credit_note_no"),
                "status":         st,
                "total_paise":    cn.get("total_paise"),
            },
        )
        return api_response(True, {"id": cn_id, "deleted": True})
    except HTTPException:
        raise
    except Exception as e:
        _logger.error("delete_credit_note: %s", e)
        raise HTTPException(status_code=500, detail="Unable to complete credit note operation. Please try again.") from e

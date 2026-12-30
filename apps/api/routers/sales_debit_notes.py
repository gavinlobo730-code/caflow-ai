"""Sales debit notes — increase to a customer's payable (undercharge correction).

The sales-side mirror of credit_notes.py, for the OTHER direction CGST Act §34
covers: §34(3), where the value/tax charged on the original invoice was found
to be LESS than what should have been charged (undercharge, price escalation
after supply, additional charges). A debit note here DEBITS the customer's
receivable — increases what they owe — the exact inverse of a credit note.

A sales debit note increases the linked invoice's PAYABLE in the sub-ledger
(debit_note_paise + sales_debit_note_allocations) and posts a kernel journal
(Dr Trade Receivables / Cr Sales / Cr GST Output) so the AR sub-ledger, the GL
AR control and the customer statement stay reconciled:
  invoice net outstanding = (total_paise + debit_note_paise) - paid_paise - credited_paise.

Unlike a credit note, there is no "exceeds outstanding" ceiling on issue — you
can always owe more; the amount just adds to what's still due.

Scope (MVP Phase 1): modelled purely as a financial/GST correction — it does
NOT move inventory. The common real-world case for undercharging is a rate or
tax correction, not additional physical goods shipped; if a future need for
"additional units shipped, not on the original invoice" emerges, that's a
separate feature, not a natural extension of this one.

CGST Act Section 34: debit/credit notes for change in taxable value or tax.
IGST Act Sections 7 and 8: Intra-state → CGST+SGST; Inter-state → IGST.
Integer paise throughout.
"""
import os
import uuid
import logging
from datetime import datetime, timezone
from decimal import Decimal
from typing import ClassVar, FrozenSet, Optional, Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, Header
from pydantic import BaseModel, field_validator
from models.iso_date import IsoDate, PatchIsoDate
from models.clearable import draft_only_clears, patch_dict, put_back_on_a_draft, without
from models.common import api_response
from models.invoices import SalesNoteLineIn, registration_choice
from domain.gst import compensation_cess
from domain.gst.uqc import recorded as unit_recorded
from domain.accounting import opening_documents as _opening
from services.note_target_guard import assert_a_note_can_reach
from core.authz import assert_client_access, can_access_client
from core.exceptions import unexpected_failure
from core.db_provider import privileged_for
from services import idempotency
from services import note_pdf_service
from services import inclusive_import
from services import named_row_ownership
from services import document_registration
from services import income_ledger
from services import operator_supply_service
from services import draft_document_lines
from core.permissions import rbac
from services.audit_service import log_document_edit, log_event
from services.document_header_writer import update_header
from domain.accounting import draft_integrity
from services import draft_integrity_service
from services.line_item_ownership import ItemOwner, check as check_items_are_the_clients
from services.period_validation_service import period_validation_service
from services import period_lock_service
from services.timeline_service import timeline_service
from services.numbering import sequence_after
from core.ist_clock import fy_code, ist_fy_label
from domain.money_sentence import rupee_whole_text
from core.observability import capture_posting_failure


class SalesDebitNoteIn(BaseModel):
    client_id: str
    customer_id: str
    debit_note_date: IsoDate  # YYYY-MM-DD
    lines: list[SalesNoteLineIn]
    sales_invoice_id: str | None = None
    reason: str | None = None
    is_interstate: bool = False
    #: The note the Notes box on the new-debit-note screen takes (the create model had no such field, so a note typed there was dropped: POST-A-399).
    notes: str | None = None
    #: Which of the client's GST registrations it is issued under (POST-B-091). A note against an invoice takes the invoice's; one
    #: against none takes this, and none chosen is the client's main registration.
    registration_gstin: str | None = None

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
            raise ValueError("Debit note must have at least one line.")
        return v


class SalesDebitNoteUpdateIn(BaseModel):
    """The note can be cleared (POST-A-399): `notes` is typed by the person, is not a Rule 46 / s.34 particular and is a NULL-able column, so a
    request that sends it as null (or blank) takes it away (`models.clearable.patch_dict`). Everything else reads null as "not sent"."""
    CLEARABLE: ClassVar[FrozenSet[str]] = frozenset({"notes"})
    #: What a DRAFT may take away and an issued note may not (POST-A-399, the sixth slice): the document it is raised against and its reason.
    #: A create takes neither, so a draft may be without them; on an issued note both are frozen and a null still reads "not sent".
    CLEARABLE_ON_A_DRAFT: ClassVar[FrozenSet[str]] = frozenset({"sales_invoice_id", "reason"})
    customer_id: str | None = None
    debit_note_date: PatchIsoDate = None
    sales_invoice_id: str | None = None
    reason: str | None = None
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
_logger = logging.getLogger("caflow.sales_debit_notes")
router = APIRouter(prefix="/api/sales-debit-notes", tags=["sales_debit_notes"])

MOCK_SALES_DEBIT_NOTES: list[dict] = []
MOCK_SALES_DEBIT_NOTE_LINES: list[dict] = []






def _sdn_owner(current_user: dict, sdn_id: str) -> tuple[bool, Optional[str]]:
    """`(row_exists, client_id)` for this sales debit note, firm-scoped.
    Mirrors credit_notes.py's `_cn_owner` / debit_notes.py's `_dn_owner`."""
    if _USE_MOCK:
        d = next((x for x in MOCK_SALES_DEBIT_NOTES if x.get("id") == sdn_id), None)
        return (d is not None, d.get("client_id") if d else None)
    from core.supabase_client import get_supabase
    rows = (get_supabase().table("sales_debit_notes").select("client_id")
            .eq("id", sdn_id).eq("firm_id", current_user.get("firm_id"))
            .limit(1).execute().data) or []
    return (bool(rows), rows[0].get("client_id") if rows else None)


def _assert_sdn_scope(current_user: dict, sdn_id: str) -> Optional[str]:
    """404 unless the caller may act on this sales debit note's client.

    can_access_client (not assert_client_access) and ONE fixed message for
    every failure branch — missing, wrong firm, and right firm but
    unassigned all read identically, so the response cannot be used as an
    oracle for which ids exist (mirrors year_end.py's _assert_engagement_scope).
    """
    found, client_id = _sdn_owner(current_user, sdn_id)
    if not found or not can_access_client(current_user, client_id):
        raise HTTPException(status_code=404, detail="Debit note not found")
    return client_id


def _next_sdn_seq(db, firm_id: str, client_id: str, fy: str) -> int:
    from services.numbering import next_sequence
    return next_sequence(db, "sales_debit_notes", f"SDN-{fy}-",
                         firm_id=firm_id, client_id=client_id)


def _compute_line_gst(taxable: int, gst_rate_bps: int, is_interstate: bool) -> tuple[int, int, int]:
    if is_interstate:
        return 0, 0, (taxable * gst_rate_bps) // 10000
    # Full tax first, then split (SGST carries any odd paise) — matches the
    # sales-side fix in routers/sales_invoices.py.
    full_gst = (taxable * gst_rate_bps) // 10000
    cgst = full_gst // 2
    return cgst, full_gst - cgst, 0


def _compute_lines(lines_data: list, is_interstate: bool, owner: Optional[ItemOwner] = None):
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
            "service_catalogue_id": ln.get("service_catalogue_id"),
            "cost_centre_id": ln.get("cost_centre_id"),
            "charge_kind": ln.get("charge_kind"),     # the invoice's freight, packing or insurance, corrected (POST-B-199)
        })
    return computed, total_taxable, total_cgst, total_sgst, total_igst


@router.get("/")
def list_sales_debit_notes(
    client_id: str = Query(..., description="CA client ID — required"),
    customer_id: Optional[str] = Query(None),
    current_user: dict = Depends(rbac("accounting", "read")),
):
    """List sales debit notes for a client (firm-scoped — tenant isolation)."""
    assert_client_access(current_user, client_id)
    try:
        if _USE_MOCK:
            res = [d for d in MOCK_SALES_DEBIT_NOTES if d["client_id"] == client_id and not d.get("deleted_at")]
            if customer_id:
                res = [d for d in res if d.get("customer_id") == customer_id]
            return api_response(True, res)
        from core.supabase_client import get_supabase
        db = get_supabase()
        q = (db.table("sales_debit_notes").select("*")
             .eq("firm_id", current_user.get("firm_id")).eq("client_id", client_id).is_("deleted_at", None))
        if customer_id:
            q = q.eq("customer_id", customer_id)
        return api_response(True, q.order("debit_note_date", desc=True).execute().data or [])
    except HTTPException:
        raise
    except Exception as e:
        _logger.error("list_sales_debit_notes: %s", e)
        raise HTTPException(status_code=500, detail="Unable to complete debit note operation. Please try again.") from e


@router.post("/")
def create_sales_debit_note_keyed(
    data: SalesDebitNoteIn,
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
    data, worked = inclusive_import.rates_before_gst(data, rates_include_gst=rates_include_gst, label="Debit note")
    return inclusive_import.with_import_notes(idempotency.run_once(idempotency.store(), key=idempotency_key, current_user=current_user, operation="sales_debit_note.create",
                                body=data.model_dump(), make=lambda: create_sales_debit_note(data, current_user)), worked)


def create_sales_debit_note(data: SalesDebitNoteIn, current_user: dict):
    """Create a DRAFT sales debit note. Never auto-posts — a human must issue it."""
    try:
        data = data.model_dump()
        firm_id = current_user.get("firm_id")
        client_id = data["client_id"]
        assert_client_access(current_user, client_id)
        is_interstate = bool(data.get("is_interstate"))
        computed, total_taxable, total_cgst, total_sgst, total_igst = _compute_lines(
            data.get("lines", []), is_interstate,
            owner=None if _USE_MOCK else ItemOwner.live(firm_id or "", client_id))
        total_cess = compensation_cess.lines_cess(computed)
        total_paise = total_taxable + total_cgst + total_sgst + total_igst + total_cess
        if total_paise <= 0:
            raise HTTPException(status_code=422, detail="Debit note total must be positive.")
        period_validation_service.validate_posting_date(firm_id or "", data["debit_note_date"])
        # ...and not inside a period whose GSTR-1 has already been filed. The FY
        # lock above is the CA's own switch; this is the portal's. §34(3) makes a
        # debit note a declaration in the return for the month it is issued in,
        # and a filed return can no longer take one (CGST §37) — the increase
        # goes in a later period's amendment tables.
        if not _USE_MOCK:
            from core.supabase_client import get_supabase
            period_lock_service.assert_open(
                get_supabase(), firm_id or "", client_id, data["debit_note_date"], outward=True)
        # The FY of the NUMBER comes from the DOCUMENT'S OWN DATE, not from
        # today (SALES-24). A March-dated document keyed in April used to be
        # numbered into next year's series and sat out of order in the year it
        # belongs to; the lock and period checks above used the document date
        # correctly all along. core.ist_clock.fy_code also fixes the second
        # half of the same line: `datetime.now(timezone.utc)` is still on
        # 31 March between 00:00 and 05:30 IST on 1 April.
        fy = fy_code(data["debit_note_date"])

        payload = {
            "firm_id": firm_id, "client_id": client_id, "customer_id": data["customer_id"],
            "sales_invoice_id": data.get("sales_invoice_id"),
            "debit_note_date": data["debit_note_date"], "reason": data.get("reason", ""),
            "notes": data.get("notes"),
            "is_interstate": is_interstate,
            "taxable_amount_paise": total_taxable, "cgst_paise": total_cgst,
            "sgst_paise": total_sgst, "igst_paise": total_igst, "cess_paise": total_cess, "total_paise": total_paise,
            "total_gst_paise": total_cgst + total_sgst + total_igst,
            "status": "draft", "created_at": datetime.now(timezone.utc).isoformat(),
        }
        if _USE_MOCK:
            payload["id"] = str(uuid.uuid4())
            seq = sequence_after(
                (d.get("debit_note_no") for d in MOCK_SALES_DEBIT_NOTES
                 if d["client_id"] == client_id), f"SDN-{fy}-")
            payload["debit_note_no"] = f"SDN-{fy}-{seq:04d}"
            MOCK_SALES_DEBIT_NOTES.append(payload)
            return api_response(True, {**payload, "lines": computed})

        from core.supabase_client import get_supabase
        from services.numbering import insert_numbered_document_with_lines
        db = get_supabase()
        # THE CUSTOMER IS THIS CLIENT'S (POST-A-338): the foreign key is not client-aware.
        named_row_ownership.customer_is_the_clients(db, firm_id, client_id, data["customer_id"])
        named_row_ownership.note_invoice_is_its_customers(db, firm_id, client_id, data)   # the invoice it debits is this customer's (POST-A-553)
        # WHICH REGISTRATION ISSUES IT (POST-B-091): the invoice's, for a note against one; the one chosen, for a note against none.
        payload["registration_gstin"] = document_registration.for_note(
            db, firm_id or "", client_id, original_table=document_registration.SALES_INVOICE, original_id=data.get("sales_invoice_id"),
            chosen=data.get("registration_gstin"), on=data["debit_note_date"], note="debit note").stored
        # The ledger each line adds to: the invoice's own, unless the line says another (POST-B-177).
        income_ledger.put_on(db, firm_id or "", client_id, computed, data.get("lines", []), invoice_id=data.get("sales_invoice_id"))
        sdn = insert_numbered_document_with_lines(
            db, "sales_debit_notes", payload, "debit_note_no",
            lambda s: f"SDN-{fy}-{s:04d}",
            lambda: _next_sdn_seq(db, firm_id, client_id, fy),
            "sales_debit_note_lines", computed, "debit_note_id")
        return api_response(True, {**sdn, "lines": computed})
    except HTTPException:
        raise
    except Exception as e:
        _logger.error("create_sales_debit_note: %s", e)
        raise HTTPException(status_code=500, detail="Unable to complete debit note operation. Please try again.") from e


@router.get("/{sdn_id}")
def get_sales_debit_note(sdn_id: str, current_user: dict = Depends(rbac("accounting", "read"))):
    """Get a single sales debit note with its line items."""
    _assert_sdn_scope(current_user, sdn_id)
    try:
        if _USE_MOCK:
            d = next((x for x in MOCK_SALES_DEBIT_NOTES if x["id"] == sdn_id and not x.get("deleted_at")), None)
            if not d:
                raise HTTPException(status_code=404, detail=f"Debit note {sdn_id} not found")
            d["lines"] = [ln for ln in MOCK_SALES_DEBIT_NOTE_LINES if ln.get("debit_note_id") == sdn_id]
            return api_response(True, d)
        from core.supabase_client import get_supabase
        db = get_supabase()
        resp = (db.table("sales_debit_notes").select("*").eq("id", sdn_id)
                .eq("firm_id", current_user.get("firm_id")).is_("deleted_at", None).limit(1).execute())
        if not resp.data:
            raise HTTPException(status_code=404, detail=f"Debit note {sdn_id} not found")
        d = resp.data[0]
        d["lines"] = db.table("sales_debit_note_lines").select("*").eq("debit_note_id", sdn_id).order("sort_order").execute().data or []
        return api_response(True, d)
    except HTTPException:
        raise
    except Exception as e:
        _logger.error("get_sales_debit_note: %s", e)
        raise HTTPException(status_code=500, detail="Unable to complete debit note operation. Please try again.") from e


@router.get("/{sdn_id}/pdf")
def download_sales_debit_note_pdf(sdn_id: str, current_user: dict = Depends(rbac("accounting", "read"))):
    """The debit note as the paper its customer is given: CGST s.34(3), with the particulars of Rule 53(1A) (POST-A-922)."""
    _assert_sdn_scope(current_user, sdn_id)
    if _USE_MOCK:
        raise HTTPException(status_code=501, detail="PDF not available in mock mode")
    return note_pdf_service.note_pdf_response("debit", sdn_id, current_user.get("firm_id", ""))


@router.patch("/{sdn_id}")
def update_sales_debit_note(sdn_id: str, data: SalesDebitNoteUpdateIn, current_user: dict = Depends(rbac("accounting", "write"))):
    """Edit a DRAFT sales debit note — full edit, including lines. Once
    issued, a debit note is immutable like a Sales Invoice past issue; the
    correction path is a fresh note, not an edit (CGST Act §34). notes stays
    editable regardless of status (mirrors sales_invoices' own soft-update
    fields — this router has no attachment concept, matching the Sales
    Invoice baseline, which has none either)."""
    _assert_sdn_scope(current_user, sdn_id)
    try:
        # What only a draft may take away (the document it is raised against, the reason): held aside until the stored note is read.
        draft_clears = draft_only_clears(data)
        data = without(patch_dict(data), draft_clears)
        lines_data = data.pop("lines", None)
        soft_fields = {"notes"}

        if _USE_MOCK:
            for i, d in enumerate(MOCK_SALES_DEBIT_NOTES):
                if d["id"] == sdn_id and not d.get("deleted_at"):
                    if d.get("status") != "draft" and (set(data.keys()) - soft_fields or lines_data is not None):
                        raise HTTPException(status_code=422, detail="Only a draft debit note can be edited — issue a new debit note to correct an issued one (CGST Act §34).")
                    put_back_on_a_draft(data, draft_clears, d.get("status"))
                    computed = []
                    if lines_data is not None:
                        is_interstate = data.get("is_interstate", d.get("is_interstate", False))
                        computed, total_taxable, total_cgst, total_sgst, total_igst = _compute_lines(
                            lines_data, is_interstate, owner=None)   # mock mode has no catalogue
                        total_cess = compensation_cess.lines_cess(computed)
                        total_paise = total_taxable + total_cgst + total_sgst + total_igst + total_cess
                        if total_paise <= 0:
                            raise HTTPException(status_code=422, detail="Debit note total must be positive.")
                        data.update({
                            "taxable_amount_paise": total_taxable, "cgst_paise": total_cgst,
                            "sgst_paise": total_sgst, "igst_paise": total_igst, "cess_paise": total_cess, "total_paise": total_paise,
                            "total_gst_paise": total_cgst + total_sgst + total_igst,
                        })
                        MOCK_SALES_DEBIT_NOTE_LINES[:] = [l for l in MOCK_SALES_DEBIT_NOTE_LINES if l.get("debit_note_id") != sdn_id]
                        for ln in computed:
                            MOCK_SALES_DEBIT_NOTE_LINES.append({**ln, "debit_note_id": sdn_id})
                    MOCK_SALES_DEBIT_NOTES[i] = {**d, **data}
                    return api_response(True, {**MOCK_SALES_DEBIT_NOTES[i], "lines": computed or [l for l in MOCK_SALES_DEBIT_NOTE_LINES if l.get("debit_note_id") == sdn_id]})
            raise HTTPException(status_code=404, detail=f"Debit note {sdn_id} not found")

        from core.supabase_client import get_supabase
        db = get_supabase()
        firm_id = current_user.get("firm_id")
        resp = (db.table("sales_debit_notes").select("*")
                .eq("id", sdn_id).eq("firm_id", firm_id).is_("deleted_at", None).limit(1).execute())
        if not resp.data:
            raise HTTPException(status_code=404, detail=f"Debit note {sdn_id} not found")
        d = resp.data[0]
        named_row_ownership.customer_is_the_clients(db, firm_id, d.get("client_id"), data.get("customer_id"))
        named_row_ownership.note_invoice_is_its_customers(db, firm_id, d.get("client_id"), data, d, cleared="sales_invoice_id" in draft_clears)
        status = d.get("status")
        if status != "draft" and (set(data.keys()) - soft_fields or lines_data is not None):
            raise HTTPException(
                status_code=422,
                detail="Only a draft debit note can be edited — issue a new debit note to correct an issued one (CGST Act §34).",
            )
        put_back_on_a_draft(data, draft_clears, status)
        document_registration.on_note_edit(db, firm_id or "", d, data, link_field="sales_invoice_id", date_field="debit_note_date",
                                           original_table=document_registration.SALES_INVOICE,
                                           cleared="sales_invoice_id" in draft_clears, note="debit note")
        if data.get("debit_note_date"):
            period_validation_service.validate_posting_date(firm_id or "", data["debit_note_date"])
            if not _USE_MOCK:
                from core.supabase_client import get_supabase
                # Both dates: moving a note OUT of a filed period changes that
                # return's figures as much as moving one in.
                period_lock_service.assert_open(
                    get_supabase(), firm_id or "", d.get("client_id"), d.get("debit_note_date"), outward=True)
                period_lock_service.assert_open(
                    get_supabase(), firm_id or "", d.get("client_id"), data["debit_note_date"], outward=True)

        if lines_data is not None:
            is_interstate = data.get("is_interstate", d.get("is_interstate", False))
            computed, total_taxable, total_cgst, total_sgst, total_igst = _compute_lines(
                lines_data, is_interstate,
                owner=ItemOwner.live(current_user.get("firm_id") or "", d.get("client_id") or ""))
            total_cess = compensation_cess.lines_cess(computed)
            total_paise = total_taxable + total_cgst + total_sgst + total_igst + total_cess
            if total_paise <= 0:
                raise HTTPException(status_code=422, detail="Debit note total must be positive.")
            data.update({
                "taxable_amount_paise": total_taxable, "cgst_paise": total_cgst,
                "sgst_paise": total_sgst, "igst_paise": total_igst, "cess_paise": total_cess, "total_paise": total_paise,
                "total_gst_paise": total_cgst + total_sgst + total_igst,
            })
            income_ledger.put_on(db, firm_id or "", d.get("client_id") or "", computed, lines_data,
                                 invoice_id=data.get("sales_invoice_id", d.get("sales_invoice_id")))
            draft_document_lines.replace_draft_lines(db, "sales_debit_note", sdn_id, firm_id or "", computed, edited_by=current_user)

        if data:
            upd = privileged_for(db).table("sales_debit_notes").update(data).eq("id", sdn_id).eq("firm_id", firm_id).eq("client_id", d.get("client_id")).execute()
            updated = upd.data[0] if upd.data else {**d, **data}
            # WHAT THE EDIT REPLACED IS RECORDED (POST-A-424), by the application whatever the database captures. This route logged
            # nothing, and a note that was changed or cleared left no record of what it had been on a deployment without the capture.
            log_document_edit(
                firm_id or "", "sales_debit_note", sdn_id, d, data,
                actor_id=current_user.get("auth_user_id"), actor_email=current_user.get("email"), updated=updated,
                matched=bool(upd.data),
            )
        else:
            updated = d
        lines = (db.table("sales_debit_note_lines").select("*").eq("debit_note_id", sdn_id).order("sort_order").execute().data or [])
        return api_response(True, {**updated, "lines": lines})
    except HTTPException:
        raise
    except Exception as e:
        _logger.error("update_sales_debit_note: %s", e)
        raise HTTPException(status_code=500, detail="Unable to complete debit note operation. Please try again.") from e


@router.post("/{sdn_id}/issue")
def issue_sales_debit_note(sdn_id: str, current_user: dict = Depends(rbac("accounting", "write"))):
    """Issue a draft sales debit note: increase the linked invoice's payable in the
    sub-ledger, then post the GL journal. AR sub-ledger, GL AR control and customer
    statement stay reconciled: invoice net outstanding =
    (total + debit_note_paise) - paid - credited. No upper bound — unlike a credit
    note there is nothing to exceed when you're increasing what's owed."""
    _assert_sdn_scope(current_user, sdn_id)
    try:
        from services.phase2_journal_service import phase2_journal_service
        if _USE_MOCK:
            for i, d in enumerate(MOCK_SALES_DEBIT_NOTES):
                if d["id"] == sdn_id:
                    if d.get("status") != "draft":
                        raise HTTPException(status_code=422, detail="Only draft debit notes can be issued")
                    MOCK_SALES_DEBIT_NOTES[i]["status"] = "issued"
                    return api_response(True, MOCK_SALES_DEBIT_NOTES[i])
            raise HTTPException(status_code=404, detail=f"Debit note {sdn_id} not found")

        from core.supabase_client import get_supabase
        db = get_supabase()
        firm_id = current_user.get("firm_id")
        resp = db.table("sales_debit_notes").select("*").eq("id", sdn_id).eq("firm_id", firm_id).is_("deleted_at", None).limit(1).execute()
        if not resp.data:
            raise HTTPException(status_code=404, detail=f"Debit note {sdn_id} not found")
        sdn = resp.data[0]
        draft_integrity_service.assert_a_draft(sdn, not_a_draft="Only draft debit notes can be issued")
        if sdn.get("debit_note_date"):
            period_validation_service.validate_posting_date(firm_id or "", sdn["debit_note_date"])
            # Re-checked at ISSUE, not only at create: a draft raised in June
            # and issued in September posts with its June date, and GSTR-1 for
            # June may have been filed in between.
            period_lock_service.assert_open(
                db, firm_id or "", sdn.get("client_id"), sdn["debit_note_date"], outward=True)

        # POST-A-335: the stored figures are what the journal posts, and a draft is a row a member's own token can still change,
        # so the draft is asked whether it adds up to its own lines (and is not flagged as carried over) before anything is posted.
        draft_integrity_service.assert_draft_adds_up(db, draft_integrity.SALES_DEBIT_NOTE, sdn)
        operator_supply_service.refuse_tax_the_operator_pays(db, sdn)
        client_id, sdn_total, inv_id = sdn.get("client_id", ""), int(sdn.get("total_paise") or 0), sdn.get("sales_invoice_id")

        # ── Apply to the linked invoice's receivable sub-ledger (CGST Act §34(3)),
        # with rollback on failure. No ceiling check — increasing what's owed has
        # no natural upper bound (unlike a credit note capped by net_outstanding).
        prior_inv = None
        if inv_id and sdn_total > 0:
            # task #227 audit finding: CAS-guarded (mirrors credit_notes.py's
            # identical fix and receipts._adjust_invoice_paid) — a plain
            # read-then-write here raced with any CONCURRENT debit note issuance
            # against the same invoice, silently losing whichever wrote second.
            for _attempt in range(6):
                inv_resp = (db.table("client_sales_invoices")
                            .select("total_paise,paid_paise,credited_paise,debit_note_paise,status,is_opening,invoice_no,txn_currency")
                            .eq("id", inv_id).eq("firm_id", firm_id).eq("client_id", client_id).limit(1).execute())
                if not inv_resp.data:
                    raise HTTPException(status_code=422, detail="Linked invoice is not part of this client's books.")
                inv = inv_resp.data[0]
                # POST-A-579: see credit_notes.py. A debit note moves the rupee amount only.
                assert_a_note_can_reach(inv, is_bill=False, note="debit note", number=inv.get("invoice_no") or inv_id, cannot="debit-note")
                if _opening.carried_over(inv):
                    raise HTTPException(status_code=422,
                                        detail=_opening.note_refusal(_opening.RECEIVABLE))
                total = int(inv.get("total_paise") or 0)
                paid = int(inv.get("paid_paise") or 0)
                credited = int(inv.get("credited_paise") or 0)
                raw_debit_note = inv.get("debit_note_paise")   # CAS guard must match this exact stored value
                prior_debit_note = int(raw_debit_note or 0)
                new_debit_note = prior_debit_note + sdn_total
                effective_total = total + new_debit_note
                settled = paid + credited
                new_status = "paid" if settled >= effective_total else ("partially_paid" if settled > 0 else inv.get("status"))
                upd = update_header(
                    db, "client_sales_invoices", inv_id,
                    {"debit_note_paise": new_debit_note, "status": new_status},
                    firm_id=firm_id, client_id=client_id, actor=current_user,
                    expect={"debit_note_paise": raw_debit_note},
                    before={"debit_note_paise": prior_debit_note, "status": inv.get("status")})
                if upd.data:
                    prior_inv = {"debit_note_paise": prior_debit_note, "status": inv.get("status")}
                    break
            else:
                raise HTTPException(status_code=409, detail=f"Invoice {inv_id} is being updated concurrently — please retry.")
            try:
                privileged_for(db).table("sales_debit_note_allocations").insert({
                    "firm_id": firm_id, "debit_note_id": sdn_id,
                    "sales_invoice_id": inv_id, "allocated_paise": sdn_total,
                }).execute()
            except Exception:
                update_header(
                    db, "client_sales_invoices", inv_id,
                    {"debit_note_paise": prior_debit_note, "status": prior_inv["status"]},
                    firm_id=firm_id, client_id=client_id, actor=current_user,
                    before={"debit_note_paise": new_debit_note, "status": new_status},
                    reason="the sales debit note's application could not be recorded")
                raise

        # ── Post the GL journal (Dr Trade Receivables / Cr Sales / Cr GST Output).
        # On failure, roll back the sub-ledger application so the books never go
        # partial; the debit note stays a re-tryable draft.
        try:
            journal_id = phase2_journal_service.journal_for_sales_debit_note(
                dn=sdn, firm_id=firm_id or "", client_id=client_id, created_by=current_user.get("id"),
            )
            if not journal_id:
                raise RuntimeError("sales debit-note journal posting returned no id")
        except Exception as jerr:
            if prior_inv is not None and inv_id:
                try:
                    privileged_for(db).table("sales_debit_note_allocations").delete().eq("debit_note_id", sdn_id).eq("sales_invoice_id", inv_id).eq("firm_id", firm_id).execute()
                    update_header(
                        db, "client_sales_invoices", inv_id,
                        {"debit_note_paise": prior_inv["debit_note_paise"], "status": prior_inv["status"]},
                        firm_id=firm_id, client_id=client_id, actor=current_user,
                        before={"debit_note_paise": new_debit_note, "status": new_status},
                        reason="the sales debit note's journal could not be posted")
                except Exception as swallowed:
                    capture_posting_failure(swallowed, operation="sales_debit_note.allocation_rollback", firm_id=firm_id, debit_note_id=sdn_id, invoice_id=inv_id)
            # A deliberate business-rule rejection (e.g. a locked-FY check inside the
            # journal kernel) carries a real, actionable status+message the CA needs —
            # collapsing it into "Please try again" is actively misleading, since
            # retrying identical input will never succeed. Only a genuinely
            # unexpected failure gets the safe generic message.
            if isinstance(jerr, HTTPException):
                _logger.error("issue_sales_debit_note: journal posting failed (HTTP %s); application rolled back: %s",
                               jerr.status_code, jerr.detail)
                raise
            raise unexpected_failure("Unable to issue debit note. Please try again.", jerr, logger=_logger, where="issue_sales_debit_note: journal posting failed; application rolled back") from jerr

        applied = sdn_total if (inv_id and sdn_total > 0) else 0
        upd = update_header(
            db, "sales_debit_notes", sdn_id,
            {"status": "issued", "journal_entry_id": journal_id, "applied_paise": applied},
            firm_id=firm_id, client_id=client_id, actor=current_user,
            before={"status": sdn.get("status"), "journal_entry_id": sdn.get("journal_entry_id"),
                    "applied_paise": sdn.get("applied_paise")})
        updated = upd.data[0] if upd.data else {**sdn, "status": "issued", "applied_paise": applied}

        log_event(
            firm_id or "", "sales_debit_note", sdn_id,
            "status_change", actor_id=current_user.get("auth_user_id"),
            actor_email=current_user.get("email"),
            new_data={"status": "issued", "journal_entry_id": journal_id, "applied_paise": applied},
        )
        timeline_service.log_timeline_event(
            client_id=client_id, firm_id=firm_id or "", financial_year=ist_fy_label(updated.get("debit_note_date")),
            category="accounting", event_type="sales_debit_note_issued",
            title=f"Debit Note {updated.get('debit_note_no', '')} issued",
            description=f"Sales debit note for {rupee_whole_text(updated.get('total_paise', 0))} issued.",
            severity="success", entity_type="sales_debit_note", entity_id=sdn_id,
            amount_paise=updated.get("total_paise"),
            actor_id=current_user.get("auth_user_id"), actor_name=current_user.get("email"),
        )

        updated["journal_entry_id"] = journal_id
        return api_response(True, updated)
    except HTTPException:
        raise
    except Exception as e:
        raise unexpected_failure("Unable to complete debit note operation. Please try again.", e, logger=_logger, where="issue_sales_debit_note") from e


_DELETE_BLOCKED = {"issued": "an issued"}


@router.delete("/{sdn_id}")
def delete_sales_debit_note(sdn_id: str, current_user: dict = Depends(rbac("accounting", "write"))):
    """Hard-delete a DRAFT sales debit note. Only drafts may be deleted — once
    issued they carry a posted journal and have already increased the linked
    invoice's payable (CGST Act §34); removing one outright would corrupt both.
    The row is genuinely removed (not soft-deleted): the create/delete
    audit_log events already capture the full document and a status summary
    respectively, independent of whether the row itself still exists."""
    _assert_sdn_scope(current_user, sdn_id)
    try:
        if _USE_MOCK:
            for i, d in enumerate(MOCK_SALES_DEBIT_NOTES):
                if d["id"] == sdn_id and not d.get("deleted_at"):
                    st = d.get("status")
                    if st != "draft":
                        raise HTTPException(status_code=422, detail=f"Cannot delete {_DELETE_BLOCKED.get(st, st)} debit note — only drafts can be deleted")
                    MOCK_SALES_DEBIT_NOTES.pop(i)
                    return api_response(True, {"id": sdn_id, "deleted": True})
            raise HTTPException(status_code=404, detail=f"Debit note {sdn_id} not found")

        from core.supabase_client import get_supabase
        db = get_supabase()
        firm_id = current_user.get("firm_id")
        resp = (db.table("sales_debit_notes").select("*")
                .eq("id", sdn_id).eq("firm_id", firm_id).is_("deleted_at", None).limit(1).execute())
        if not resp.data:
            raise HTTPException(status_code=404, detail=f"Debit note {sdn_id} not found")
        d = resp.data[0]
        st = d.get("status")
        if st != "draft":
            raise HTTPException(status_code=422, detail=f"Cannot delete {_DELETE_BLOCKED.get(st, st)} debit note — only drafts can be deleted")

        # Hard delete — draft-only, so sales_debit_note_lines cascades
        # automatically (FK ON DELETE CASCADE); nothing else can reference a
        # still-draft note. The audit_log 'delete' event below (and the
        # 'create' event's full snapshot) survive independently —
        # audit_log.entity_id is a bare text column, not an FK.
        privileged_for(db).table("sales_debit_notes").delete().eq("id", sdn_id).eq("firm_id", firm_id).eq("client_id", d.get("client_id")).execute()
        log_event(
            firm_id or "", "sales_debit_note", sdn_id,
            "delete", actor_id=current_user.get("auth_user_id"),
            actor_email=current_user.get("email"),
            old_data={"debit_note_no": d.get("debit_note_no"), "status": st, "total_paise": d.get("total_paise")},
        )
        return api_response(True, {"id": sdn_id, "deleted": True})
    except HTTPException:
        raise
    except Exception as e:
        _logger.error("delete_sales_debit_note: %s", e)
        raise HTTPException(status_code=500, detail="Unable to complete debit note operation. Please try again.") from e

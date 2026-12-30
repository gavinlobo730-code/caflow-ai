"""Purchase credit notes — increase to what we owe a vendor (undercharge correction).

The purchase-side mirror of debit_notes.py, for the OTHER direction CGST Act §34
covers: §34(3), where the value/tax charged on the original bill was found to be
LESS than what the vendor should have charged (undercharge, price escalation
after supply, additional charges). A credit note here CREDITS our trade
payable — increases what we owe the vendor — the exact inverse of a (purchase)
debit note.

A purchase credit note increases the linked bill's PAYABLE in the sub-ledger
(credit_note_paise + purchase_credit_note_allocations) and posts a kernel
journal (Dr Purchases / Dr GST Input / Cr Trade Payables) so the AP sub-ledger,
the GL AP control and the vendor statement stay reconciled:
  bill net outstanding = (net_payable_paise + credit_note_paise) - paid_paise - debited_paise.

Unlike a (purchase) debit note, there is no "exceeds outstanding" ceiling on
issue — you can always owe more; the amount just adds to what's still due.

Scope (MVP Phase 1): modelled purely as a financial/GST correction — it does
NOT move inventory (mirrors sales_debit_notes.py's own scope note: the common
real-world case for undercharging is a rate or tax correction, not additional
physical goods received).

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

from fastapi import APIRouter, Depends, HTTPException, Query, UploadFile, File, Form, Header
from pydantic import BaseModel, field_validator
from models.iso_date import IsoDate, PatchIsoDate
from models.clearable import draft_only_clears, patch_dict, put_back_on_a_draft, without
from models.common import api_response
from models.invoices import PurchaseNoteLineIn, registration_choice
from domain.gst import note_blocked_credit
from domain.gst.uqc import recorded as unit_recorded
from domain.gst import compensation_cess
from domain.accounting import opening_documents as _opening
from services.note_target_guard import assert_a_note_can_reach
from core.authz import assert_client_access, can_access_client
from core.exceptions import unexpected_failure
from core.db_provider import privileged_for
from services import idempotency
from services import inclusive_import
from services import named_row_ownership
from services import document_registration
from services import draft_document_lines
from core.permissions import rbac
from core.storage_door import StoragePathRefused, storage_folder
from core.uploads import accept_upload, safe_path_segment
from services.audit_service import log_document_edit, log_event
from services.document_header_writer import update_header
from domain.accounting import draft_integrity
from services import draft_integrity_service
from services.line_item_ownership import ItemOwner, check as check_items_are_the_clients
from services.period_validation_service import period_validation_service
from services import period_lock_service
from services.timeline_service import timeline_service
from services import tds_register_service
from services.numbering import sequence_after
from core.ist_clock import fy_code, ist_fy_label
from domain.money_sentence import rupee_whole_text
from core.observability import capture_posting_failure
from services import personal_data_access

# Same private Storage bucket routers/client_documents.py and debit_notes.py use —
# plain attachment, no AI extraction (a credit note is CA-authored, not
# scanned from an incoming document).
_BUCKET = "Documents"


class PurchaseCreditNoteIn(BaseModel):
    client_id: str
    vendor_id: str
    credit_note_date: IsoDate  # YYYY-MM-DD
    lines: list[PurchaseNoteLineIn]
    purchase_bill_id: str | None = None
    reason: str | None = None
    is_interstate: bool = False
    is_reverse_charge: bool = False
    #: The note and the attached copy the new-credit-note screen takes (it uploads the copy first and sends the path). The create model had neither field, so both were dropped on the way in
    #: and the screen said "saved as draft" without them (POST-A-399); the edit door has always had both. The path is stored as sent, as the edit door stores it: the signed-URL door re-checks
    #: that it lies under this note's own firm and client folder every time it is opened.
    notes: str | None = None
    document_url: str | None = None
    #: Which of the client's GST registrations received it (POST-B-091). A note against a bill takes the bill's; one against none
    #: takes this, and none chosen is the client's main registration.
    registration_gstin: str | None = None

    @field_validator("notes", "document_url")
    @classmethod
    def _a_blank_is_nothing(cls, v):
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


class PurchaseCreditNoteUpdateIn(BaseModel):
    """The note can be cleared (POST-A-399): `notes` is typed by the person, is not a Rule 46 / s.34 particular and is a NULL-able column, so a
    request that sends it as null (or blank) takes it away (`models.clearable.patch_dict`). Everything else reads null as "not sent", and the
    attached copy of a purchase note (`document_url`) is evidence, so it is not clearable."""
    CLEARABLE: ClassVar[FrozenSet[str]] = frozenset({"notes"})
    #: What a DRAFT may take away and an issued note may not (POST-A-399, the sixth slice): the document it is raised against and its reason.
    #: A create takes neither, so a draft may be without them; on an issued note both are frozen and a null still reads "not sent".
    CLEARABLE_ON_A_DRAFT: ClassVar[FrozenSet[str]] = frozenset({"purchase_bill_id", "reason"})
    vendor_id: str | None = None
    credit_note_date: PatchIsoDate = None
    purchase_bill_id: str | None = None
    reason: str | None = None
    is_interstate: bool | None = None
    is_reverse_charge: bool | None = None
    lines: list[PurchaseNoteLineIn] | None = None
    notes: str | None = None
    document_url: str | None = None
    #: A draft's registration (POST-B-091); refused on an issued note. A null reads "not sent".
    registration_gstin: str | None = None

    @field_validator("registration_gstin")
    @classmethod
    def _registration_choice(cls, v):
        return registration_choice(v)


_USE_MOCK = not os.environ.get("SUPABASE_URL")
_logger = logging.getLogger("caflow.purchase_credit_notes")
router = APIRouter(prefix="/api/purchase-credit-notes", tags=["purchase_credit_notes"])

MOCK_PURCHASE_CREDIT_NOTES: list[dict] = []
MOCK_PURCHASE_CREDIT_NOTE_LINES: list[dict] = []






def _pcn_owner(current_user: dict, pcn_id: str) -> tuple[bool, Optional[str]]:
    """`(row_exists, client_id)` for this purchase credit note, firm-scoped.
    Mirrors credit_notes.py's `_cn_owner` / debit_notes.py's `_dn_owner`."""
    if _USE_MOCK:
        d = next((x for x in MOCK_PURCHASE_CREDIT_NOTES if x.get("id") == pcn_id), None)
        return (d is not None, d.get("client_id") if d else None)
    from core.supabase_client import get_supabase
    rows = (get_supabase().table("purchase_credit_notes").select("client_id")
            .eq("id", pcn_id).eq("firm_id", current_user.get("firm_id"))
            .limit(1).execute().data) or []
    return (bool(rows), rows[0].get("client_id") if rows else None)


def _assert_pcn_scope(current_user: dict, pcn_id: str) -> Optional[str]:
    """404 unless the caller may act on this purchase credit note's client.

    can_access_client (not assert_client_access) and ONE fixed message for
    every failure branch — missing, wrong firm, and right firm but
    unassigned all read identically, so the response cannot be used as an
    oracle for which ids exist (mirrors year_end.py's _assert_engagement_scope).
    """
    found, client_id = _pcn_owner(current_user, pcn_id)
    if not found or not can_access_client(current_user, client_id):
        raise HTTPException(status_code=404, detail="Credit note not found")
    return client_id


def _next_pcn_seq(db, firm_id: str, client_id: str, fy: str) -> int:
    from services.numbering import next_sequence
    return next_sequence(db, "purchase_credit_notes", f"PCN-{fy}-",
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
        })
    # CGST Act s.17(5): each line keeps the blocked mark it was sent with (POST-A-459, migration 685).
    computed = note_blocked_credit.mark_lines(computed, lines_data)
    return computed, total_taxable, total_cgst, total_sgst, total_igst


@router.get("/")
def list_purchase_credit_notes(
    client_id: str = Query(..., description="CA client ID — required"),
    vendor_id: Optional[str] = Query(None),
    current_user: dict = Depends(rbac("accounting", "read")),
):
    """List purchase credit notes for a client (firm-scoped — tenant isolation)."""
    assert_client_access(current_user, client_id)
    try:
        if _USE_MOCK:
            res = [d for d in MOCK_PURCHASE_CREDIT_NOTES if d["client_id"] == client_id and not d.get("deleted_at")]
            if vendor_id:
                res = [d for d in res if d.get("vendor_id") == vendor_id]
            return api_response(True, res)
        from core.supabase_client import get_supabase
        db = get_supabase()
        q = (db.table("purchase_credit_notes").select("*")
             .eq("firm_id", current_user.get("firm_id")).eq("client_id", client_id).is_("deleted_at", None))
        if vendor_id:
            q = q.eq("vendor_id", vendor_id)
        return api_response(True, q.order("credit_note_date", desc=True).execute().data or [])
    except HTTPException:
        raise
    except Exception as e:
        _logger.error("list_purchase_credit_notes: %s", e)
        raise HTTPException(status_code=500, detail="Unable to complete credit note operation. Please try again.") from e


@router.post("/")
def create_purchase_credit_note_keyed(
    data: PurchaseCreditNoteIn,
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
    return inclusive_import.with_import_notes(idempotency.run_once(idempotency.store(), key=idempotency_key, current_user=current_user, operation="purchase_credit_note.create",
                                body=data.model_dump(), make=lambda: create_purchase_credit_note(data, current_user)), worked)


def create_purchase_credit_note(data: PurchaseCreditNoteIn, current_user: dict):
    """Create a DRAFT purchase credit note. Never auto-posts — a human must issue it."""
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
            raise HTTPException(status_code=422, detail="Credit note total must be positive.")
        period_validation_service.validate_posting_date(firm_id or "", data["credit_note_date"])
        # ...and not inside a period whose GSTR-3B has already been filed. The
        # FY lock above is the CA's own switch; this is the portal's. A purchase
        # credit note REVERSES input credit (§16(2) second proviso / Rule 37),
        # so dating one into a filed period makes that return's 4(B) reversal
        # figure wrong in the direction that overstates credit — the mirror of
        # the sales side, which has refused this since SALES-15.
        if not _USE_MOCK:
            from core.supabase_client import get_supabase
            period_lock_service.assert_open(
                get_supabase(), firm_id or "", client_id, data["credit_note_date"], only_in_gstr3b=True)
        # The FY of the NUMBER comes from the DOCUMENT'S OWN DATE, not from
        # today (SALES-24). A March-dated document keyed in April used to be
        # numbered into next year's series and sat out of order in the year it
        # belongs to; the lock and period checks above used the document date
        # correctly all along. core.ist_clock.fy_code also fixes the second
        # half of the same line: `datetime.now(timezone.utc)` is still on
        # 31 March between 00:00 and 05:30 IST on 1 April.
        fy = fy_code(data["credit_note_date"])

        payload = {
            "firm_id": firm_id, "client_id": client_id, "vendor_id": data["vendor_id"],
            "purchase_bill_id": data.get("purchase_bill_id"),
            "credit_note_date": data["credit_note_date"], "reason": data.get("reason", ""),
            "notes": data.get("notes"), "document_url": data.get("document_url"),
            "is_interstate": is_interstate, "is_reverse_charge": bool(data.get("is_reverse_charge")),
            "taxable_amount_paise": total_taxable, "cgst_paise": total_cgst,
            "sgst_paise": total_sgst, "igst_paise": total_igst, "cess_paise": total_cess, "total_paise": total_paise,
            "total_gst_paise": total_cgst + total_sgst + total_igst,
            "status": "draft", "created_at": datetime.now(timezone.utc).isoformat(),
        }
        payload.update(note_blocked_credit.header_columns(computed))   # s.17(5), only when a line is blocked (POST-A-459)
        if _USE_MOCK:
            payload["id"] = str(uuid.uuid4())
            seq = sequence_after(
                (d.get("credit_note_no") for d in MOCK_PURCHASE_CREDIT_NOTES
                 if d["client_id"] == client_id), f"PCN-{fy}-")
            payload["credit_note_no"] = f"PCN-{fy}-{seq:04d}"
            MOCK_PURCHASE_CREDIT_NOTES.append(payload)
            return api_response(True, {**payload, "lines": computed})

        from core.supabase_client import get_supabase
        from services.numbering import insert_numbered_document_with_lines
        db = get_supabase()
        # THE VENDOR IS THIS CLIENT'S (POST-A-338): the foreign key is not client-aware.
        named_row_ownership.vendor_is_the_clients(db, firm_id, client_id, data["vendor_id"])
        named_row_ownership.note_bill_is_its_suppliers(db, firm_id, client_id, data)   # the bill it credits is this supplier's (POST-A-553)
        # WHICH REGISTRATION RECEIVED IT (POST-B-091): the bill's, for a note against one; the one chosen, for a note against none.
        payload["registration_gstin"] = document_registration.for_note(
            db, firm_id or "", client_id, original_table=document_registration.PURCHASE_BILL, original_id=data.get("purchase_bill_id"),
            chosen=data.get("registration_gstin"), on=data["credit_note_date"], note="credit note").stored
        pcn = insert_numbered_document_with_lines(
            db, "purchase_credit_notes", payload, "credit_note_no",
            lambda s: f"PCN-{fy}-{s:04d}",
            lambda: _next_pcn_seq(db, firm_id, client_id, fy),
            "purchase_credit_note_lines", computed, "credit_note_id")
        return api_response(True, {**pcn, "lines": computed})
    except HTTPException:
        raise
    except Exception as e:
        _logger.error("create_purchase_credit_note: %s", e)
        raise HTTPException(status_code=500, detail="Unable to complete credit note operation. Please try again.") from e


@router.get("/{pcn_id}")
def get_purchase_credit_note(pcn_id: str, current_user: dict = Depends(rbac("accounting", "read"))):
    """Get a single purchase credit note with its line items."""
    _assert_pcn_scope(current_user, pcn_id)
    try:
        if _USE_MOCK:
            d = next((x for x in MOCK_PURCHASE_CREDIT_NOTES if x["id"] == pcn_id and not x.get("deleted_at")), None)
            if not d:
                raise HTTPException(status_code=404, detail=f"Credit note {pcn_id} not found")
            d["lines"] = [ln for ln in MOCK_PURCHASE_CREDIT_NOTE_LINES if ln.get("credit_note_id") == pcn_id]
            return api_response(True, d)
        from core.supabase_client import get_supabase
        db = get_supabase()
        resp = (db.table("purchase_credit_notes").select("*").eq("id", pcn_id)
                .eq("firm_id", current_user.get("firm_id")).is_("deleted_at", None).limit(1).execute())
        if not resp.data:
            raise HTTPException(status_code=404, detail=f"Credit note {pcn_id} not found")
        d = resp.data[0]
        d["lines"] = db.table("purchase_credit_note_lines").select("*").eq("credit_note_id", pcn_id).order("sort_order").execute().data or []
        return api_response(True, d)
    except HTTPException:
        raise
    except Exception as e:
        _logger.error("get_purchase_credit_note: %s", e)
        raise HTTPException(status_code=500, detail="Unable to complete credit note operation. Please try again.") from e


@router.patch("/{pcn_id}")
def update_purchase_credit_note(pcn_id: str, data: PurchaseCreditNoteUpdateIn, current_user: dict = Depends(rbac("accounting", "write"))):
    """Edit a DRAFT purchase credit note — full edit, including lines. Once
    issued, a credit note is immutable like a Purchase Bill past receipt; the
    correction path is a fresh note, not an edit (CGST Act §34). notes/
    document_url stay editable regardless of status — mirrors debit_notes.py's
    identical draft/locked split."""
    _assert_pcn_scope(current_user, pcn_id)
    try:
        # What only a draft may take away (the document it is raised against, the reason): held aside until the stored note is read.
        draft_clears = draft_only_clears(data)
        data = without(patch_dict(data), draft_clears)
        lines_data = data.pop("lines", None)
        soft_fields = {"notes", "document_url"}

        if _USE_MOCK:
            for i, d in enumerate(MOCK_PURCHASE_CREDIT_NOTES):
                if d["id"] == pcn_id and not d.get("deleted_at"):
                    if d.get("status") != "draft" and (set(data.keys()) - soft_fields or lines_data is not None):
                        raise HTTPException(status_code=422, detail="Only a draft credit note can be edited — issue a new credit note to correct an issued one (CGST Act §34).")
                    put_back_on_a_draft(data, draft_clears, d.get("status"))
                    computed = []
                    if lines_data is not None:
                        is_interstate = data.get("is_interstate", d.get("is_interstate", False))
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
                        data.update(note_blocked_credit.header_columns(computed, always=note_blocked_credit.carries_any(d)))   # s.17(5) (POST-A-459)
                        MOCK_PURCHASE_CREDIT_NOTE_LINES[:] = [l for l in MOCK_PURCHASE_CREDIT_NOTE_LINES if l.get("credit_note_id") != pcn_id]
                        for ln in computed:
                            MOCK_PURCHASE_CREDIT_NOTE_LINES.append({**ln, "credit_note_id": pcn_id})
                    MOCK_PURCHASE_CREDIT_NOTES[i] = {**d, **data}
                    return api_response(True, {**MOCK_PURCHASE_CREDIT_NOTES[i], "lines": computed or [l for l in MOCK_PURCHASE_CREDIT_NOTE_LINES if l.get("credit_note_id") == pcn_id]})
            raise HTTPException(status_code=404, detail=f"Credit note {pcn_id} not found")

        from core.supabase_client import get_supabase
        db = get_supabase()
        firm_id = current_user.get("firm_id")
        resp = (db.table("purchase_credit_notes").select("*")
                .eq("id", pcn_id).eq("firm_id", firm_id).is_("deleted_at", None).limit(1).execute())
        if not resp.data:
            raise HTTPException(status_code=404, detail=f"Credit note {pcn_id} not found")
        d = resp.data[0]
        named_row_ownership.vendor_is_the_clients(db, firm_id, d.get("client_id"), data.get("vendor_id"))
        named_row_ownership.note_bill_is_its_suppliers(db, firm_id, d.get("client_id"), data, d, cleared="purchase_bill_id" in draft_clears)
        status = d.get("status")
        if status != "draft" and (set(data.keys()) - soft_fields or lines_data is not None):
            raise HTTPException(
                status_code=422,
                detail="Only a draft credit note can be edited — issue a new credit note to correct an issued one (CGST Act §34).",
            )
        put_back_on_a_draft(data, draft_clears, status)
        document_registration.on_note_edit(db, firm_id or "", d, data, link_field="purchase_bill_id", date_field="credit_note_date",
                                           original_table=document_registration.PURCHASE_BILL,
                                           cleared="purchase_bill_id" in draft_clears, note="credit note")
        if data.get("credit_note_date"):
            period_validation_service.validate_posting_date(firm_id or "", data["credit_note_date"])
            if not _USE_MOCK:
                from core.supabase_client import get_supabase
                # Both dates: moving a note OUT of a filed period changes that
                # return's figures as much as moving one in.
                period_lock_service.assert_open(
                    get_supabase(), firm_id or "", d.get("client_id"), d.get("credit_note_date"), only_in_gstr3b=True)
                period_lock_service.assert_open(
                    get_supabase(), firm_id or "", d.get("client_id"), data["credit_note_date"], only_in_gstr3b=True)

        if lines_data is not None:
            is_interstate = data.get("is_interstate", d.get("is_interstate", False))
            computed, total_taxable, total_cgst, total_sgst, total_igst = _compute_lines(
                lines_data, is_interstate,
                owner=ItemOwner.live(current_user.get("firm_id") or "", d.get("client_id") or ""))
            total_cess = compensation_cess.lines_cess(computed)
            total_paise = total_taxable + total_cgst + total_sgst + total_igst + total_cess
            if total_paise <= 0:
                raise HTTPException(status_code=422, detail="Credit note total must be positive.")
            data.update({
                "taxable_amount_paise": total_taxable, "cgst_paise": total_cgst,
                "sgst_paise": total_sgst, "igst_paise": total_igst, "cess_paise": total_cess, "total_paise": total_paise,
                "total_gst_paise": total_cgst + total_sgst + total_igst,
            })
            data.update(note_blocked_credit.header_columns(computed, always=note_blocked_credit.carries_any(d)))   # s.17(5) (POST-A-459)
            draft_document_lines.replace_draft_lines(db, "purchase_credit_note", pcn_id, firm_id or "", computed, edited_by=current_user)

        if data:
            upd = privileged_for(db).table("purchase_credit_notes").update(data).eq("id", pcn_id).eq("firm_id", firm_id).eq("client_id", d.get("client_id")).execute()
            updated = upd.data[0] if upd.data else {**d, **data}
            # WHAT THE EDIT REPLACED IS RECORDED (POST-A-424), by the application whatever the database captures. This route logged
            # nothing, and a note that was changed or cleared left no record of what it had been on a deployment without the capture.
            log_document_edit(
                firm_id or "", "purchase_credit_note", pcn_id, d, data,
                actor_id=current_user.get("auth_user_id"), actor_email=current_user.get("email"), updated=updated,
                matched=bool(upd.data),
            )
        else:
            updated = d
        lines = (db.table("purchase_credit_note_lines").select("*").eq("credit_note_id", pcn_id).order("sort_order").execute().data or [])
        return api_response(True, {**updated, "lines": lines})
    except HTTPException:
        raise
    except Exception as e:
        _logger.error("update_purchase_credit_note: %s", e)
        raise HTTPException(status_code=500, detail="Unable to complete credit note operation. Please try again.") from e


@router.post("/upload")
def upload_purchase_credit_note_document(
    file: UploadFile = File(...),
    client_id: str = Form(...),
    current_user: dict = Depends(rbac("accounting", "write")),
):
    """Plain attachment upload (no AI extraction). Mirrors debit_notes.py's
    upload_debit_note_document."""
    assert_client_access(current_user, client_id)
    # OUTSIDE the try: a refusal is an HTTPException (413 / 415 / 422) and the
    # broad `except Exception` below would turn it into "Unable to upload
    # attachment" with a 200 — the very reason a bad file must be refused here.
    accepted = accept_upload(file)
    safe_client = safe_path_segment(client_id, field="client_id")
    try:
        content = accepted.content
        firm_id = current_user.get("firm_id")
        if _USE_MOCK:
            return api_response(True, {"document_url": f"mock/{firm_id}/{safe_client}/purchase_credit_note/{uuid.uuid4()}"})

        # The server's client, bound to this firm's and client's folder (POST-A-339): `assert_client_access` above has proved the
        # client is the caller's, and the door will not store a key outside `{firm}/{client}/`.
        storage_path = f"{firm_id}/{safe_client}/purchase_credit_note/{uuid.uuid4()}_{accepted.storage_name}"
        storage_folder(_BUCKET, firm_id, safe_client).upload(storage_path, content, accepted.content_type)
        return api_response(True, {"document_url": storage_path})
    except HTTPException:
        raise
    except Exception as e:
        _logger.error("upload_purchase_credit_note_document: %s", e)
        raise HTTPException(status_code=500, detail="Unable to upload attachment. Please try again.") from e


@router.get("/{pcn_id}/document-url")
def get_purchase_credit_note_document_url(pcn_id: str, current_user: dict = Depends(rbac("accounting", "read"))):
    """Mint a fresh signed URL for the note's attachment. Mirrors
    debit_notes.py's get_debit_note_document_url."""
    _assert_pcn_scope(current_user, pcn_id)
    try:
        if _USE_MOCK:
            d = next((x for x in MOCK_PURCHASE_CREDIT_NOTES if x["id"] == pcn_id), None)
            if not d:
                raise HTTPException(status_code=404, detail=f"Credit note {pcn_id} not found")
            if not d.get("document_url"):
                raise HTTPException(status_code=404, detail="No document attached to this credit note")
            return api_response(True, {"url": d["document_url"]})

        from core.supabase_client import get_supabase
        db = get_supabase()
        resp = db.table("purchase_credit_notes").select("document_url, client_id").eq("id", pcn_id).eq("firm_id", current_user.get("firm_id")).limit(1).execute()
        if not resp.data:
            raise HTTPException(status_code=404, detail=f"Credit note {pcn_id} not found")
        path = resp.data[0].get("document_url")
        if not path:
            raise HTTPException(status_code=404, detail="No document attached to this credit note")
        # Signed by the server, and only for a key under this note's own firm and client folder: the column is writable over
        # PostgREST by an Executive, so a row can be made to name somebody else's object, and that one is a fixed 404.
        try:
            signed = storage_folder(_BUCKET, current_user.get("firm_id"), resp.data[0].get("client_id")).create_signed_url(path, 3600)
        except StoragePathRefused as refused:
            raise HTTPException(status_code=404, detail="No document attached to this credit note") from refused
        url = signed.get("signedURL") if isinstance(signed, dict) else None
        if not url:
            raise HTTPException(status_code=502, detail="Unable to generate a download link. Please try again.")
        # Who opened which document is kept (POST-B-008): recorded before the link leaves, or the link is not given.
        personal_data_access.record(current_user, kind="document", what="the supplier's credit note's attached document",
                                    route="/api/purchase-credit-notes/{pcn_id}/document-url", client_id=resp.data[0].get("client_id"),
                                    record_type="purchase_credit_note", record_id=pcn_id)
        return api_response(True, {"url": url})
    except HTTPException:
        raise
    except Exception as e:
        _logger.error("get_purchase_credit_note_document_url: %s", e)
        raise HTTPException(status_code=500, detail="Unable to complete credit note operation. Please try again.") from e


@router.post("/{pcn_id}/issue")
def issue_purchase_credit_note(pcn_id: str, current_user: dict = Depends(rbac("accounting", "write"))):
    """Issue a draft purchase credit note: increase the linked bill's payable in the
    sub-ledger, then post the GL journal. AP sub-ledger, GL AP control and vendor
    statement stay reconciled: bill net outstanding =
    (net_payable + credit_note_paise) - paid - debited. No upper bound — unlike a
    (purchase) debit note there is nothing to exceed when you're increasing what's
    owed."""
    _assert_pcn_scope(current_user, pcn_id)
    try:
        from services.phase2_journal_service import phase2_journal_service
        if _USE_MOCK:
            for i, d in enumerate(MOCK_PURCHASE_CREDIT_NOTES):
                if d["id"] == pcn_id:
                    if d.get("status") != "draft":
                        raise HTTPException(status_code=422, detail="Only draft credit notes can be issued")
                    MOCK_PURCHASE_CREDIT_NOTES[i]["status"] = "issued"
                    return api_response(True, MOCK_PURCHASE_CREDIT_NOTES[i])
            raise HTTPException(status_code=404, detail=f"Credit note {pcn_id} not found")

        from core.supabase_client import get_supabase
        db = get_supabase()
        firm_id = current_user.get("firm_id")
        resp = db.table("purchase_credit_notes").select("*").eq("id", pcn_id).eq("firm_id", firm_id).is_("deleted_at", None).limit(1).execute()
        if not resp.data:
            raise HTTPException(status_code=404, detail=f"Credit note {pcn_id} not found")
        pcn = resp.data[0]
        draft_integrity_service.assert_a_draft(pcn, not_a_draft="Only draft credit notes can be issued")
        if pcn.get("credit_note_date"):
            period_validation_service.validate_posting_date(firm_id or "", pcn["credit_note_date"])
            # Re-checked at ISSUE, not only at create: a draft raised in June
            # and issued in September posts with its June date, and GSTR-3B for
            # June may have been filed in between.
            period_lock_service.assert_open(
                db, firm_id or "", pcn.get("client_id"), pcn["credit_note_date"], only_in_gstr3b=True)

        # POST-A-335: the stored figures are what the journal posts, and a draft is a row a member's own token can still change,
        # so the draft is asked whether it adds up to its own lines (and is not flagged as carried over) before anything is posted.
        draft_integrity_service.assert_draft_adds_up(db, draft_integrity.PURCHASE_CREDIT_NOTE, pcn)
        client_id = pcn.get("client_id", "")
        pcn_total = int(pcn.get("total_paise") or 0)
        bill_id = pcn.get("purchase_bill_id")

        # ── Apply to the linked bill's payable sub-ledger (CGST Act §34(3)),
        # with rollback on failure. No ceiling check — increasing what's owed
        # has no natural upper bound (unlike a debit note capped by outstanding).
        prior_bill = None
        if bill_id and pcn_total > 0:
            # task #227 audit finding: CAS-guarded (mirrors credit_notes.py's
            # identical fix on the AR side) — a plain read-then-write here raced
            # with any CONCURRENT purchase credit note issuance against the same
            # bill, silently losing whichever wrote second.
            for _attempt in range(6):
                b = (db.table("purchase_bills")
                     .select("net_payable_paise,paid_paise,debited_paise,credit_note_paise,status,is_opening,bill_no,txn_currency")
                     .eq("id", bill_id).eq("firm_id", firm_id).eq("client_id", client_id).limit(1).execute())
                if not b.data:
                    raise HTTPException(status_code=422, detail="Linked bill is not part of this client's books.")
                bill = b.data[0]
                # POST-A-579: see credit_notes.py. A credit note moves the rupee amount only.
                assert_a_note_can_reach(bill, is_bill=True, note="credit note", number=bill.get("bill_no") or bill_id, cannot="credit-note")
                if _opening.carried_over(bill):
                    raise HTTPException(status_code=422,
                                        detail=_opening.note_refusal(_opening.PAYABLE))
                net_payable = int(bill.get("net_payable_paise") or 0)
                paid = int(bill.get("paid_paise") or 0)
                debited = int(bill.get("debited_paise") or 0)
                raw_credit_note = bill.get("credit_note_paise")   # CAS guard must match this exact stored value
                prior_credit_note = int(raw_credit_note or 0)
                new_credit_note = prior_credit_note + pcn_total
                effective_payable = net_payable + new_credit_note
                settled = paid + debited
                new_status = "paid" if settled >= effective_payable else ("partially_paid" if settled > 0 else bill.get("status"))
                upd = update_header(
                    db, "purchase_bills", bill_id,
                    {"credit_note_paise": new_credit_note, "status": new_status},
                    firm_id=firm_id, client_id=client_id, actor=current_user,
                    expect={"credit_note_paise": raw_credit_note},
                    before={"credit_note_paise": prior_credit_note, "status": bill.get("status")})
                if upd.data:
                    prior_bill = {"credit_note_paise": prior_credit_note, "status": bill.get("status")}
                    break
            else:
                raise HTTPException(status_code=409, detail=f"Bill {bill_id} is being updated concurrently — please retry.")
            try:
                privileged_for(db).table("purchase_credit_note_allocations").insert({
                    "firm_id": firm_id, "credit_note_id": pcn_id,
                    "purchase_bill_id": bill_id, "allocated_paise": pcn_total,
                }).execute()
            except Exception:
                update_header(
                    db, "purchase_bills", bill_id,
                    {"credit_note_paise": prior_credit_note, "status": prior_bill["status"]},
                    firm_id=firm_id, client_id=client_id, actor=current_user,
                    before={"credit_note_paise": new_credit_note, "status": new_status},
                    reason="the purchase credit note's application could not be recorded")
                raise

        # ── Post the GL journal (Dr Purchases / Dr GST Input / Cr Trade Payables).
        # On failure, roll back the sub-ledger application so the books never go
        # partial; the credit note stays a re-tryable draft.
        try:
            journal_id = phase2_journal_service.journal_for_purchase_credit_note(
                cn=pcn, firm_id=firm_id or "", client_id=client_id, created_by=current_user.get("id"),
            )
            if not journal_id:
                raise RuntimeError("purchase credit-note journal posting returned no id")
        except Exception as jerr:
            if prior_bill is not None and bill_id:
                try:
                    privileged_for(db).table("purchase_credit_note_allocations").delete().eq("credit_note_id", pcn_id).eq("purchase_bill_id", bill_id).eq("firm_id", firm_id).execute()
                    update_header(
                        db, "purchase_bills", bill_id,
                        {"credit_note_paise": prior_bill["credit_note_paise"], "status": prior_bill["status"]},
                        firm_id=firm_id, client_id=client_id, actor=current_user,
                        before={"credit_note_paise": new_credit_note, "status": new_status},
                        reason="the purchase credit note's journal could not be posted")
                except Exception as swallowed:
                    capture_posting_failure(swallowed, operation="purchase_credit_note.allocation_rollback", firm_id=firm_id, credit_note_id=pcn_id, bill_id=bill_id)
            # A deliberate business-rule rejection (e.g. a locked-FY check inside the
            # journal kernel) carries a real, actionable status+message the CA needs —
            # collapsing it into "Please try again" is actively misleading, since
            # retrying identical input will never succeed. Only a genuinely
            # unexpected failure gets the safe generic message.
            if isinstance(jerr, HTTPException):
                _logger.error("issue_purchase_credit_note: journal posting failed (HTTP %s); application rolled back: %s",
                               jerr.status_code, jerr.detail)
                raise
            raise unexpected_failure("Unable to issue credit note. Please try again.", jerr, logger=_logger, where="issue_purchase_credit_note: journal posting failed; application rolled back") from jerr

        applied = pcn_total if (bill_id and pcn_total > 0) else 0
        upd = update_header(
            db, "purchase_credit_notes", pcn_id,
            {"status": "issued", "journal_entry_id": journal_id, "applied_paise": applied},
            firm_id=firm_id, client_id=client_id, actor=current_user,
            before={"status": pcn.get("status"), "journal_entry_id": pcn.get("journal_entry_id"),
                    "applied_paise": pcn.get("applied_paise")})
        updated = upd.data[0] if upd.data else {**pcn, "status": "issued", "applied_paise": applied}

        log_event(
            firm_id or "", "purchase_credit_note", pcn_id,
            "status_change", actor_id=current_user.get("auth_user_id"),
            actor_email=current_user.get("email"),
            new_data={"status": "issued", "journal_entry_id": journal_id, "applied_paise": applied},
        )
        timeline_service.log_timeline_event(
            client_id=client_id, firm_id=firm_id or "", financial_year=ist_fy_label(updated.get("credit_note_date")),
            category="accounting", event_type="purchase_credit_note_issued",
            title=f"Credit Note {updated.get('credit_note_no', '')} issued",
            description=f"Purchase credit note for {rupee_whole_text(updated.get('total_paise', 0))} issued.",
            severity="success", entity_type="purchase_credit_note", entity_id=pcn_id,
            amount_paise=updated.get("total_paise"),
            actor_id=current_user.get("auth_user_id"), actor_name=current_user.get("email"),
        )

        # THE TDS REGISTER, THE MIRROR OF THE DEBIT-NOTE PATH (PUR-23 ≡ TDS-32).
        # A §34(3) credit note runs the OTHER way — it INCREASES what was
        # credited to the payee, so the aggregate the section charges on has
        # grown and the deduction may be SHORT, which is the §201(1A)
        # direction and the expensive one. Same treatment either way: the
        # register is revisited, no figure is adjusted, and the gap is what
        # reaches the CA. Never raises into this path.
        try:
            if bill_id:
                _b = (db.table("purchase_bills").select("*")
                      .eq("id", bill_id).eq("firm_id", firm_id)
                      .eq("client_id", client_id).limit(1).execute().data or [])
                if _b:
                    _v = (db.table("vendors").select("*")
                          .eq("id", _b[0].get("vendor_id")).eq("firm_id", firm_id)
                          .limit(1).execute().data or [{}])[0]
                    _reg = tds_register_service.sync_for_bill(
                        db, firm_id or "", client_id, _b[0], _v)
                    if _reg.get("statutory_gaps"):
                        updated = {**updated,
                                   "statutory_gaps": _reg["statutory_gaps"],
                                   "gap_details": _reg.get("gap_details")}
        except Exception as e:
            _logger.error("issue_purchase_credit_note: TDS register resync failed for %s: %s", pcn_id, e)

        updated["journal_entry_id"] = journal_id
        return api_response(True, updated)
    except HTTPException:
        raise
    except Exception as e:
        raise unexpected_failure("Unable to complete credit note operation. Please try again.", e, logger=_logger, where="issue_purchase_credit_note") from e


_DELETE_BLOCKED = {"issued": "an issued"}


@router.delete("/{pcn_id}")
def delete_purchase_credit_note(pcn_id: str, current_user: dict = Depends(rbac("accounting", "write"))):
    """Hard-delete a DRAFT purchase credit note. Only drafts may be deleted — once
    issued they carry a posted journal and have already increased the linked
    bill's payable (CGST Act §34); removing one outright would corrupt both.
    The row is genuinely removed (not soft-deleted): the create/delete
    audit_log events already capture the full document and a status summary
    respectively, independent of whether the row itself still exists."""
    _assert_pcn_scope(current_user, pcn_id)
    try:
        if _USE_MOCK:
            for i, d in enumerate(MOCK_PURCHASE_CREDIT_NOTES):
                if d["id"] == pcn_id and not d.get("deleted_at"):
                    st = d.get("status")
                    if st != "draft":
                        raise HTTPException(status_code=422, detail=f"Cannot delete {_DELETE_BLOCKED.get(st, st)} credit note — only drafts can be deleted")
                    MOCK_PURCHASE_CREDIT_NOTES.pop(i)
                    return api_response(True, {"id": pcn_id, "deleted": True})
            raise HTTPException(status_code=404, detail=f"Credit note {pcn_id} not found")

        from core.supabase_client import get_supabase
        db = get_supabase()
        firm_id = current_user.get("firm_id")
        resp = (db.table("purchase_credit_notes").select("*")
                .eq("id", pcn_id).eq("firm_id", firm_id).is_("deleted_at", None).limit(1).execute())
        if not resp.data:
            raise HTTPException(status_code=404, detail=f"Credit note {pcn_id} not found")
        d = resp.data[0]
        st = d.get("status")
        if st != "draft":
            raise HTTPException(status_code=422, detail=f"Cannot delete {_DELETE_BLOCKED.get(st, st)} credit note — only drafts can be deleted")

        # Hard delete — draft-only, so purchase_credit_note_lines cascades
        # automatically (FK ON DELETE CASCADE); nothing else can reference a
        # still-draft note. The audit_log 'delete' event below (and the
        # 'create' event's full snapshot) survive independently —
        # audit_log.entity_id is a bare text column, not an FK.
        privileged_for(db).table("purchase_credit_notes").delete().eq("id", pcn_id).eq("firm_id", firm_id).eq("client_id", d.get("client_id")).execute()
        log_event(
            firm_id or "", "purchase_credit_note", pcn_id,
            "delete", actor_id=current_user.get("auth_user_id"),
            actor_email=current_user.get("email"),
            old_data={"credit_note_no": d.get("credit_note_no"), "status": st, "total_paise": d.get("total_paise")},
        )
        return api_response(True, {"id": pcn_id, "deleted": True})
    except HTTPException:
        raise
    except Exception as e:
        _logger.error("delete_purchase_credit_note: %s", e)
        raise HTTPException(status_code=500, detail="Unable to complete credit note operation. Please try again.") from e

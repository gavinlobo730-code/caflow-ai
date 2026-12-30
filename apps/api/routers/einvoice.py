"""
E-Invoice Integration — IRN generation, cancellation, status.
CGST Act Section 31B, Rule 48(4) — E-Invoice mandate.

# CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT to IRP
#
# TODO(compliance): docs/compliance/02-gst.md
#   These routes RECORD an IRN a human obtained from an IRP; they do not
#   generate one. e-invoicing is the ONE place where the GSP gate does not
#   apply: NIC's sandbox at einv-apisandbox.nic.in is self-service with any
#   GSTIN, so rails could be built and tested before any commercial
#   conversation. Direct production API access is for turnover above Rs 500
#   crore; Rs 100-500 crore is GSP-only. Note the 30-day reporting limit for
#   AATO >= Rs 10 crore (from 01-04-2025) — it is an IRP VALIDATION, not
#   advice, and it applies to credit and debit notes too.
"""
from __future__ import annotations
import logging
from typing import Annotated, Any, Literal, Optional
from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile
from pydantic import BaseModel, Field, field_validator
from domain.day_text import day_text
from models.iso_date import IsoDate
from core.exceptions import _sqlstate
from core.ist_clock import ist_today, portal_day
from core.list_window import DEFAULT_LIST_LIMIT, MAX_LIST_LIMIT, probe, split
from core.permissions import rbac
from core.authz import assert_client_access, can_access_client, effective_client_ids
from models.common import api_response
from services.timeline_service import timeline_service
from services.audit_service import audited

router = APIRouter(prefix="/api/einvoice", tags=["einvoice"])
_logger = logging.getLogger("caflow.einvoice.router")


def _assert_record_scope(record_id: str, current_user: dict) -> dict:
    """Resolve record_id to its row inside the caller's firm AND assigned book.

    The two IRN routes below are row-addressed: the mount-level guard only
    fires on a client_id in the path/query/JSON body, and neither request
    carries one, so both previously scoped on firm_id alone — any member of
    the firm could mark an IRN generated against, or cancel the e-invoice of,
    another staff member's client. ONE fixed message covers missing,
    wrong-firm and unassigned alike, so the response is not an existence
    oracle.

    Callers MUST invoke this OUTSIDE their `try`: both handlers wrap the
    service call in `except Exception -> HTTPException(500)`, which would
    otherwise catch this 404 (HTTPException is an Exception) and re-raise it
    as a 500, turning a denial into a server error.
    """
    from domain.income_tax.einvoice_service import get_einvoice_record
    record = get_einvoice_record(current_user["firm_id"], record_id)
    if not record:
        raise HTTPException(status_code=404, detail="E-invoice record not found")
    if not can_access_client(current_user, record.get("client_id")):
        raise HTTPException(status_code=404, detail="E-invoice record not found")
    return record


_GST_TREATMENTS = {
    "regular", "export_with_payment", "export_without_payment",
    "sez_with_payment", "sez_without_payment", "deemed_export",
}


class CreateEInvoiceRequest(BaseModel):
    client_id: str
    invoice_number: str
    invoice_date: IsoDate  # YYYY-MM-DD
    sales_invoice_id: Optional[str] = None
    provider: str = "manual"
    # Compliance treatment captured for the IRN (metadata only — never used in
    # any tax/journal computation). LUT/Bond ref applies to without-payment.
    gst_treatment: Optional[str] = None
    lut_number: Optional[str] = None
    # POST-A-711: the s.31(3)(f) self-invoice this record is for, in place of a sales invoice (migration 844). Its supply type
    # (RCMDOM or RCMIMP) is derived from the supplier on the server, never taken from the request.
    rcm_document_id: Optional[str] = None
    # POST-A-067: the credit or debit note to a customer this record is for, in place of a sales invoice (migration 860).
    sales_credit_note_id: Optional[str] = None
    sales_debit_note_id: Optional[str] = None

    @field_validator("gst_treatment")
    @classmethod
    def _valid_treatment(cls, v: Optional[str]) -> Optional[str]:
        if v is not None and v not in _GST_TREATMENTS:
            raise ValueError(f"Invalid gst_treatment '{v}'.")
        return v


#: What the acknowledgement date keeps of a longer value, said to the caller in the request's own schema.
_A_DAY_NOT_A_TIME = ("A value with a time of day is read for the Indian day it falls on and the time is not kept (POST-A-392): the column holds a day, and nothing in the product reads a time from it.")


class RecordIRNRequest(BaseModel):
    irn: str
    ack_number: str
    ack_date: str = Field(..., description="The day the e-invoice portal printed, YYYY-MM-DD. " + _A_DAY_NOT_A_TIME)
    qr_data: Optional[str] = None
    provider_response: Optional[dict] = None

    @field_validator("ack_date")
    @classmethod
    def _the_day_the_portal_printed(cls, v: str) -> str:
        """The IRP's acknowledgement DAY, stored as a bare date (POST-A-251): the column is a timestamptz, so a longer value kept its time of
        day and a reader had to guess whether that was Indian wall-clock labelled UTC or a true instant."""
        day = portal_day(v)
        if day is None:
            raise ValueError("must be a date, YYYY-MM-DD: the day the e-invoice portal printed")
        # The portal has printed it, so it has come (PRE-A-015, sixteenth slice).
        if day > ist_today():
            raise ValueError("The acknowledgement date cannot be after today's date in India.")
        return day.isoformat()


class CancelIRNRequest(BaseModel):
    cancellation_reason: str


def _already_has_a_record(record: dict) -> str:
    """The sentence a second record for one invoice is refused with: which record is there and what to do with it."""
    state = {"draft": "a draft, with no IRN recorded yet", "generated": "recorded with its IRN"}.get(
        str(record.get("status")), str(record.get("status") or "on file"))
    return (f"This invoice already has an e-invoice record ({state}). Open the invoice and record the IRN on it, "
            f"or cancel that record first if the IRN was cancelled on the portal.")


def _refuse_a_spent_number(firm_id: str, client_id: str, word: str, **document: Any) -> None:
    """Refuse a second record for a document whose IRN was obtained and cancelled: the portal takes the number once (`domain/gst/irn_cancellation`)."""
    from domain.gst import irn_cancellation
    from domain.income_tax.einvoice_service import list_einvoices
    if irn_cancellation.cancelled_irn(list_einvoices(firm_id, client_id, "cancelled", **document)):
        raise HTTPException(409, detail=irn_cancellation.number_is_spent(word))


def _invoice_treatment(firm_id: str, client_id: str, sales_invoice_id: Optional[str]) -> Optional[str]:
    """The treatment of the invoice this record NAMES, or None where it names
    none this product holds (SALES-19).

    `sales_invoice_id` is optional on the request — a record may be prepared for
    an invoice raised outside the product — so None is a real answer and not a
    failure. The read is scoped to the firm AND the client for the ordinary
    reason: a record must not be able to reach another book's invoice to borrow
    a treatment from it.
    """
    if not sales_invoice_id:
        return None
    from domain.gst.treatment import treatment_for_invoice

    def _of(inv: dict) -> str:
        return treatment_for_invoice(
            supply_type=inv.get("supply_type"),
            invoice_type=inv.get("invoice_type"),
            igst_paise=int(inv.get("igst_paise") or 0),
        )

    try:
        from routers.sales_invoices import _USE_MOCK as _SALES_MOCK, MOCK_SALES_INVOICES
        if _SALES_MOCK:
            inv = next(
                (i for i in MOCK_SALES_INVOICES
                 if i.get("id") == sales_invoice_id
                 and i.get("firm_id") == firm_id
                 and i.get("client_id") == client_id),
                None,
            )
            return _of(inv) if inv else None

        from core.supabase_client import get_supabase
        rows = (
            get_supabase().table("client_sales_invoices")
            .select("supply_type, invoice_type, igst_paise")
            .eq("id", sales_invoice_id)
            .eq("firm_id", firm_id)
            .eq("client_id", client_id)
            .is_("deleted_at", None)
            .limit(1)
            .execute().data
        ) or []
        return _of(rows[0]) if rows else None
    except Exception:
        # An unreadable invoice must not stop a record being prepared: the
        # caller's own value then stands, exactly as it did before this check.
        _logger.warning("Could not read invoice %s to derive its GST treatment", sales_invoice_id)
        return None


@router.post("/records")
@audited("einvoice_record", "create")
def create_record(
    req: CreateEInvoiceRequest,
    current_user: dict = Depends(rbac("gst", "compute")),
):
    """Create e-invoice record in draft state."""
    assert_client_access(current_user, req.client_id)
    if req.sales_credit_note_id or req.sales_debit_note_id:
        return _create_note_record(req, current_user)
    if req.rcm_document_id:
        return _create_self_invoice_record(req, current_user)
    # THE INVOICE MUST BE THIS CLIENT'S (POST-A-337). `_invoice_treatment` answers None for an invoice it cannot find under the client,
    # on purpose (an unreadable invoice must not stop a record being prepared), so a foreign invoice id passed straight through: the
    # record was stored against it, and the 409 below named another client's live record. Asked once, before anything else, in the words
    # a missing invoice gets. Mock mode has no table to ask.
    if req.sales_invoice_id:
        from routers.sales_invoices import _USE_MOCK as _SALES_MOCK
        if not _SALES_MOCK:
            from core.supabase_client import get_supabase
            from services import named_row_ownership
            named_row_ownership.sales_invoice_is_the_clients(
                get_supabase(), current_user["firm_id"], req.client_id, req.sales_invoice_id)
    # ONE SUPPLY CANNOT BE DECLARED TWO WAYS (SALES-19). The invoice already
    # settles its own treatment through `supply_type` + `invoice_type` — the
    # fields GSTR-1 is built from — and this endpoint used to store whatever the
    # caller typed beside it, so a record could contradict its own invoice and
    # the compliance panel rendered both labels at once. The rule is
    # `domain/gst/treatment.treatment_for_record`; this is a 422 rather than a
    # 500 because the request is wrong, not the server.
    from domain.gst.treatment import treatment_for_record
    treatment, refusal = treatment_for_record(
        stated=req.gst_treatment,
        derived=_invoice_treatment(current_user["firm_id"], req.client_id, req.sales_invoice_id),
    )
    if refusal:
        raise HTTPException(422, detail=refusal)

    from domain.income_tax.einvoice_service import create_einvoice_record, live_einvoice_for_invoice
    # AN INVOICE HAS ONE IRN (POST-A-263). A second live record for it is a draft that is never recorded or cancelled,
    # so the one that is there is named and nothing is created. A record cancelled before it carried an IRN does not count.
    # Asked here so the refusal can say WHICH record; the unique index of migration
    # 518 is the same rule held by the database against two requests at the same moment.
    if req.sales_invoice_id:
        _refuse_a_spent_number(current_user["firm_id"], req.client_id, "invoice", sales_invoice_id=req.sales_invoice_id)
        existing = live_einvoice_for_invoice(current_user["firm_id"], req.sales_invoice_id)
        if existing:
            raise HTTPException(409, detail=_already_has_a_record(existing))
    try:
        rec = create_einvoice_record(
            firm_id=current_user["firm_id"],
            client_id=req.client_id,
            invoice_number=req.invoice_number,
            invoice_date=req.invoice_date,
            created_by=current_user["id"],
            sales_invoice_id=req.sales_invoice_id,
            provider=req.provider,
            gst_treatment=treatment,
            lut_number=req.lut_number,
        )
        return api_response(True, {**rec, "ca_review_required": True})
    except Exception as e:
        if _sqlstate(e) == "23505":
            # Two requests for one invoice at the same moment: the first made the record, this one lost the race.
            raise HTTPException(409, detail=(
                "This invoice already has an e-invoice record that is not cancelled, made a moment ago. "
                "Open the invoice to see it.")) from e
        raise HTTPException(500, detail=str(e)) from e


#: Each kind of note: its number and date columns, and the word a sentence uses.
_NOTES = {
    "credit_note": ("credit_note_no", "credit_note_date", "credit note"),
    "debit_note": ("debit_note_no", "debit_note_date", "debit note"),
}


def _issued_note(db, firm_id: str, client_id: str, kind: str, note_id: str) -> dict:
    """The note under the firm and the client, or a refusal in words: a draft is not issued, so no IRN is obtained for it yet."""
    from services import named_row_ownership
    number, day, word = _NOTES[kind]
    named_row_ownership.recorded_document_is_the_clients(db, firm_id, client_id, word, note_id)
    if kind == "credit_note":
        query = db.table("credit_notes").select("id, credit_note_no, credit_note_date, status")
    else:
        query = db.table("sales_debit_notes").select("id, debit_note_no, debit_note_date, status")
    rows = query.eq("id", note_id).eq("firm_id", firm_id).eq("client_id", client_id).limit(1).execute().data or []
    note = {"number": rows[0].get(number), "day": str(rows[0].get(day) or "")[:10], "status": rows[0].get("status")} if rows else {}
    if note.get("status") != "issued":
        raise HTTPException(422, detail=f"This {word} is not issued, so no IRN is obtained for it yet. Issue it first.")
    return note


def _create_note_record(req: "CreateEInvoiceRequest", current_user: dict):
    """A draft e-invoice record for a credit or debit note to a customer (POST-A-067, migration 860).

    The note is read under the firm and the client; its number and date are the note's own, and a request that disagrees is told so.
    It carries no treatment of its own: what the supply is comes from the invoice the note is against. One live record per note, as for
    an invoice.

    # CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT
    """
    from core.supabase_client import get_supabase
    from domain.income_tax.einvoice_service import create_einvoice_record, live_einvoice_for_note
    named = [v for v in (req.sales_invoice_id, req.rcm_document_id, req.sales_credit_note_id, req.sales_debit_note_id) if v]
    if len(named) > 1:
        raise HTTPException(422, detail="A record is for one document: an invoice, a self-invoice, a credit note or a debit note.")
    if req.gst_treatment or req.lut_number:
        raise HTTPException(422, detail="A note's record takes its export or SEZ treatment from the invoice it is against, so it carries none of its own.")
    kind = "credit_note" if req.sales_credit_note_id else "debit_note"
    note_id, word = named[0], _NOTES[kind][2]
    note = _issued_note(get_supabase(), current_user["firm_id"], req.client_id, kind, note_id)
    if (req.invoice_number or "").strip() != str(note["number"] or "").strip() or str(req.invoice_date)[:10] != note["day"]:
        raise HTTPException(422, detail=(
            f"This {word} is numbered {note['number']} and dated {day_text(note['day'])}; the record takes the document's own number and date."))
    _refuse_a_spent_number(current_user["firm_id"], req.client_id, word, **{"sales_credit_note_id" if kind == "credit_note" else "sales_debit_note_id": note_id})
    existing = live_einvoice_for_note(current_user["firm_id"], kind, note_id)
    if existing:
        raise HTTPException(409, detail=_already_has_a_record(existing).replace("This invoice", f"This {word}").replace("the invoice", f"the {word}"))
    try:
        rec = create_einvoice_record(
            firm_id=current_user["firm_id"], client_id=req.client_id, invoice_number=str(note["number"]), invoice_date=note["day"],
            created_by=current_user["id"], provider=req.provider,
            sales_credit_note_id=req.sales_credit_note_id, sales_debit_note_id=req.sales_debit_note_id)
    except Exception as e:
        if _sqlstate(e) == "23505":
            raise HTTPException(409, detail=f"This {word} already has an e-invoice record that is not cancelled, made a moment ago.") from e
        raise HTTPException(500, detail=str(e)) from e
    return api_response(True, {**rec, "ca_review_required": True})


def _create_self_invoice_record(req: "CreateEInvoiceRequest", current_user: dict):
    """A draft e-invoice record for an s.31(3)(f) self-invoice (POST-A-711, migration 844).

    The document is read under the firm and the client, so a record cannot name another book's self-invoice; its number and
    date are the document's own, and a request that disagrees is told so rather than overridden. The supply type is derived
    from the supplier (`irn_scope.self_invoice_irp_type`). A document dated before the IRP takes one (15 December 2026, GSTN
    advisory 688) is refused, because no IRN can be obtained for it; one live record per self-invoice, as for an invoice.

    # CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT
    """
    from core.supabase_client import get_supabase
    from domain.gst import irn_scope
    from domain.income_tax.einvoice_service import create_einvoice_record, live_einvoice_for_self_invoice
    from services import rcm_document_service

    if req.sales_invoice_id:
        raise HTTPException(422, detail="A record is for a sales invoice or for a self-invoice, not both.")
    if req.gst_treatment or req.lut_number:
        raise HTTPException(422, detail=(
            "A self-invoice's record carries no export or SEZ treatment and no LUT: its supply type is RCMDOM or RCMIMP, "
            "which is read from the supplier."))
    from services import named_row_ownership
    db = get_supabase()
    # THE DOCUMENT MUST BE THIS CLIENT'S, asked in the words a missing one gets, before anything else is read (POST-A-337's rule).
    named_row_ownership.rcm_document_is_the_clients(db, current_user["firm_id"], req.client_id, req.rcm_document_id)
    doc = rcm_document_service.self_invoice_for_irn(
        db, firm_id=current_user["firm_id"], client_id=req.client_id, document_id=str(req.rcm_document_id))
    if not doc:
        # The client's, but a payment voucher or not issued as a self-invoice: no IRN is generated for it.
        raise HTTPException(422, detail="That document is a payment voucher, not a self-invoice, so no IRN is generated for it.")
    day = str(doc.get("document_date") or "")[:10]
    if (req.invoice_number or "").strip() != str(doc.get("document_no") or "").strip() or str(req.invoice_date)[:10] != day:
        raise HTTPException(422, detail=(
            f"This self-invoice is numbered {doc.get('document_no')} and dated {day_text(day)}; the record takes the document's own "
            "number and date."))
    if day < irn_scope.SELF_INVOICE_IRP_ACCEPTS_FROM:
        raise HTTPException(422, detail=(
            f"The IRP takes a self-invoice dated 15 December 2026 or later (GSTN advisory 688), and this one is dated {day_text(day)}, "
            "so no IRN can be obtained for it. Rule 48(4) reaches a self-invoice only from 1 January 2027."))
    _refuse_a_spent_number(current_user["firm_id"], req.client_id, "self-invoice", rcm_document_id=req.rcm_document_id)
    existing = live_einvoice_for_self_invoice(current_user["firm_id"], str(req.rcm_document_id))
    if existing:
        raise HTTPException(409, detail=_already_has_a_record(existing).replace("This invoice", "This self-invoice"))
    irp_type, _gap = irn_scope.self_invoice_irp_type((doc.get("vendor") or {}).get("residential_status"))
    try:
        rec = create_einvoice_record(
            firm_id=current_user["firm_id"], client_id=req.client_id, invoice_number=str(doc.get("document_no")),
            invoice_date=day, created_by=current_user["id"], provider=req.provider,
            rcm_document_id=req.rcm_document_id, irp_supply_type=irp_type)
    except Exception as e:
        if _sqlstate(e) == "23505":
            raise HTTPException(409, detail=(
                "This self-invoice already has an e-invoice record that is not cancelled, made a moment ago.")) from e
        raise HTTPException(500, detail=str(e)) from e
    return api_response(True, {**rec, "ca_review_required": True, "irp_type_gap": _gap})


class ImportedIrn(BaseModel):
    """One IRN the CA confirmed. Which document it belongs to is worked out again by the server and is not sent."""
    irn: str = Field(..., min_length=64, max_length=64)
    ack_number: str = Field(..., min_length=1, max_length=20)
    ack_date: str
    qr_data: Optional[str] = Field(None, max_length=8000)

    @field_validator("ack_date")
    @classmethod
    def _a_day_that_has_come(cls, v: str) -> str:
        return RecordIRNRequest._the_day_the_portal_printed(v)


class ImportIrnsRequest(BaseModel):
    client_id: str
    rows: list[ImportedIrn] = Field(..., min_length=1, max_length=2000)


def _import_db():
    from core.db_provider import request_db_or_none
    db = request_db_or_none()
    if db is None:
        raise HTTPException(503, detail="The books cannot be read here, so an IRN cannot be matched to its document.")
    return db


@router.post("/import/preview")
def preview_irn_import(
    client_id: str = Form(...),
    file: UploadFile = File(...),
    ack_number_column: Optional[int] = Form(None),
    ack_date_column: Optional[int] = Form(None),
    current_user: dict = Depends(rbac("gst", "read")),
):
    """The IRNs in a file, each with the document it belongs to and what would be done with it (POST-B-117). Stores nothing.

    For a CSV or Excel file the answer carries its headings and which column each fact was read from, so the CA can point at the right
    one and ask again.

    # CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT
    """
    assert_client_access(current_user, client_id)
    from core.uploads import accept_upload
    from domain.gst import irn_import
    from services import irn_import_service
    upload = accept_upload(file, allowed=("json", "csv", "xlsx"))
    try:
        read = irn_import.read_file(upload.display_name, upload.content, {"ack_number": ack_number_column, "ack_date": ack_date_column})
    except irn_import.UnreadableFile as e:
        raise HTTPException(422, detail=str(e)) from e
    rows = irn_import_service.preview(_import_db(), current_user["firm_id"], client_id, read.rows)
    return api_response(True, {"rows": rows, "ready": sum(1 for r in rows if r["state"] == "ready"),
                               "headings": read.headings, "columns": read.columns})


@router.post("/import")
def import_irns(req: ImportIrnsRequest, current_user: dict = Depends(rbac("gst", "approve"))):
    """Record the IRNs the CA confirmed, each on the document whose IRN it is (POST-B-117). A second import of the same rows records
    nothing. Each record made is written to the audit log.

    # CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT: the CA's own tool obtained these IRNs and nothing here reaches a portal.
    """
    assert_client_access(current_user, req.client_id)
    from domain.gst.irn_import import Imported
    from services import irn_import_service
    from services.audit_service import log_event
    firm_id = current_user["firm_id"]
    rows = irn_import_service.apply(
        _import_db(), firm_id, req.client_id, current_user["id"],
        [Imported(irn=r.irn.strip().lower(), ack_number=r.ack_number.strip(), ack_date=r.ack_date, qr_data=r.qr_data) for r in req.rows],
        treatment_of=lambda invoice_id: _invoice_treatment(firm_id, req.client_id, invoice_id))
    for r in rows:
        if r["recorded"]:
            log_event(firm_id, "einvoice_record", r["recorded"], "irn_recorded", actor_id=current_user.get("auth_user_id"),
                      actor_email=current_user.get("email"),
                      new_data={"irn": r["irn"], "ack_number": r["ack_number"], "ack_date": r["ack_date"], "from": "import"})
    return api_response(True, {"rows": rows, "recorded": sum(1 for r in rows if r["recorded"])})


class PortalFileDocument(BaseModel):
    kind: Literal["invoice", "credit_note", "debit_note", "self_invoice"]
    id: str = Field(..., min_length=1, max_length=64)


class PortalFileRequest(BaseModel):
    client_id: str
    documents: list[PortalFileDocument] = Field(..., min_length=1, max_length=500)


@router.post("/upload-file")
def make_the_portals_upload_file(req: PortalFileRequest, current_user: dict = Depends(rbac("gst", "compute"))):
    """The file the e-invoice portal takes for many documents at once, for the documents asked for (POST-B-115): one per GSTIN of the client, and every
    document that is not in one with what to correct. A document is written whole and true or left out.

    It makes no IRN, records none and changes no document: the CA uploads the file on the portal, the portal signs, and the answer is brought back by
    the import above. The audit log keeps that a file was made and which documents were in it.

    # CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT
    """
    assert_client_access(current_user, req.client_id)
    from services import irp_upload_service
    from services.audit_service import log_event
    firm_id = current_user["firm_id"]
    made = irp_upload_service.make(_import_db(), firm_id, req.client_id, [(d.kind, d.id) for d in req.documents], today=ist_today().isoformat())
    if made["ready"]:
        log_event(firm_id, "einvoice_upload_file", req.client_id, "made", actor_id=current_user.get("auth_user_id"), actor_email=current_user.get("email"),
                  new_data={"documents": [f"{d['kind']} {d['number']}" for d in made["documents"] if d["ready"]], "files": [f["name"] for f in made["files"]]})
    return api_response(True, made)


@router.get("/missing-irn")
def invoices_that_owe_an_irn_and_have_none(
    client_id: Optional[str] = None,
    since: Optional[str] = None,
    current_user: dict = Depends(rbac("gst", "read")),
):
    """In-scope invoices with no live IRN, oldest first, with the IRP's clock
    (GST-20).

    CGST Rule 48(5): an invoice Rule 48(4) reaches, issued without an IRN, is
    not treated as an invoice — so the RECIPIENT's input credit goes with it.
    `irn_scope` has decided, for the one invoice somebody has open, whether
    Rule 48(4) reaches it; nothing listed the ones that do and have none. This
    does, per client or across the caller's own book.

    THE TWO LIMBS ARE KEPT APART. Rule 48(4)'s ₹5 crore decides whether an IRN
    is OWED; the IRP's thirty-day limit, for ₹10 crore and over, decides whether
    there is a CLOCK. So an in-scope invoice of a smaller client is listed with
    no deadline rather than dropped or given one nobody imposes. The window's
    figures are named constants read from GSTN's advisory of 05-11-2024, and
    the answer says so.

    FIRM-WIDE, a client with no recorded turnover is NAMED and not assessed —
    strict-reading every B2B invoice of every unrecorded client would bury the
    clients that really are over the line. For ONE client the invoices are
    listed, flagged.

    Nothing here generates an IRN or reaches a portal: the CA obtains it on the
    IRP and RECORDS it (`POST /records/{id}/irn-generated`).

    # CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT
    """
    import os
    firm_id = current_user["firm_id"]
    if client_id:
        assert_client_access(current_user, client_id)
    scope = effective_client_ids(current_user)
    if not os.environ.get("SUPABASE_URL"):
        # No database to read: an empty answer that says so, never a made-up one.
        return api_response(True, {"invoices": [], "counts": {"total": 0},
                                   "clients_not_assessed": [], "caveats": [],
                                   "scope": "client" if client_id else "firm"})
    try:
        from core.supabase_client import get_supabase
        from services import irn_worklist_service
        return api_response(True, irn_worklist_service.worklist(
            get_supabase(), firm_id, client_id=client_id, scope=scope, since=since))
    except ValueError as e:
        raise HTTPException(422, detail=str(e)) from e
    except HTTPException:
        raise
    except Exception as e:                                       # noqa: BLE001
        _logger.error("invoices_that_owe_an_irn_and_have_none: %s", e, exc_info=True)
        raise HTTPException(status_code=500, detail="Unable to load the invoices that need an IRN. Please try again.") from e


@router.get("/records")
def list_records(
    client_id: str,
    status: Optional[str] = None,
    sales_invoice_id: Optional[str] = None,
    limit: Annotated[int, Query(ge=1, le=MAX_LIST_LIMIT)] = DEFAULT_LIST_LIMIT,
    rcm_document_id: Optional[str] = None,
    sales_credit_note_id: Optional[str] = None,
    sales_debit_note_id: Optional[str] = None,
    current_user: dict = Depends(rbac("gst", "read")),
):
    """A client's e-invoice records, newest first, as a WINDOW: `{records, returned, has_more, limit, max_limit}`
    (core/list_window). `sales_invoice_id` asks for one invoice's own records, which is what the invoice drawer wants;
    the whole list is for the e-invoice screen, which says when it stopped short (POST-A-263)."""
    from domain.gst import irn_cancellation
    from domain.income_tax.einvoice_service import list_einvoices
    # client_id is a required query param, so main.py's mount-level guard
    # already fired; explicit so the scope check is visible at the read.
    assert_client_access(current_user, client_id)
    records, has_more = split(list_einvoices(
        current_user["firm_id"], client_id, status, sales_invoice_id=sales_invoice_id, limit=probe(limit),
        rcm_document_id=rcm_document_id, sales_credit_note_id=sales_credit_note_id, sales_debit_note_id=sales_debit_note_id), limit)
    # One document asked about: say where its number is spent, and what to know before cancelling (POST-A-932). A whole-client list is many documents.
    word = ("invoice" if sales_invoice_id else "self-invoice" if rcm_document_id else "credit note" if sales_credit_note_id
            else "debit note" if sales_debit_note_id else None)
    spent = irn_cancellation.number_is_spent(word) if word and irn_cancellation.cancelled_irn(records) else None
    return api_response(True, {
        "records": records, "returned": len(records), "has_more": has_more,
        "limit": limit, "max_limit": MAX_LIST_LIMIT,
        "number_is_spent": spent, "before_you_cancel": irn_cancellation.BEFORE_YOU_CANCEL if word else None,
    })


@router.post("/records/{record_id}/irn-generated")
@audited("einvoice_record", "irn_recorded", id_in=("id",))
def record_irn_generated(
    record_id: str,
    req: RecordIRNRequest,
    current_user: dict = Depends(rbac("gst", "approve")),
):
    """
    Record IRN generated by CA on IRP portal.
    # CA REVIEW REQUIRED — CA must generate IRN manually on https://einvoice1.gst.gov.in
    """
    # Outside the try on purpose — see _assert_record_scope.
    _assert_record_scope(record_id, current_user)
    from domain.income_tax.einvoice_service import record_irn_generated as _record
    try:
        result = _record(
            firm_id=current_user["firm_id"],
            record_id=record_id,
            irn=req.irn,
            ack_number=req.ack_number,
            ack_date=req.ack_date,
            qr_data=req.qr_data,
            provider_response=req.provider_response,
        )
        # Bug fix (Batch 7): timeline_service.log takes title/…, not action/
        # metadata — the old call raised TypeError → 500. Logged at client level;
        # the invoice Hub derives compliance activity from the records themselves
        # (compliance.complianceTimelineItems) so we do NOT entity-scope here —
        # that would double-list the event in the Hub timeline (Batch 8 fix).
        timeline_service.log(
            client_id=result.get("client_id", ""),
            firm_id=current_user["firm_id"],
            category="tax",
            title="E-Invoice IRN generated",
            description=f"IRN {req.irn} (ACK {req.ack_number})",
            severity="success",
        )
        return api_response(True, result)
    except Exception as e:
        raise HTTPException(500, detail=str(e)) from e


@router.post("/records/{record_id}/cancel")
@audited("einvoice_record", "cancel")
def cancel_irn(
    record_id: str,
    req: CancelIRNRequest,
    current_user: dict = Depends(rbac("gst", "approve")),
):
    """
    Record IRN cancellation.
    # CA REVIEW REQUIRED — Cancellation must be done on IRP portal first
    """
    # Outside the try on purpose — see _assert_record_scope.
    _assert_record_scope(record_id, current_user)
    from domain.income_tax.einvoice_service import record_irn_cancelled
    try:
        result = record_irn_cancelled(
            firm_id=current_user["firm_id"],
            record_id=record_id,
            cancellation_reason=req.cancellation_reason,
        )
        timeline_service.log(
            client_id=result.get("client_id", ""),
            firm_id=current_user["firm_id"],
            category="tax",
            title="E-Invoice cancelled",
            description=f"IRN cancelled: {req.cancellation_reason}",
            severity="warning",
        )
        return api_response(True, result)
    except Exception as e:
        raise HTTPException(500, detail=str(e)) from e

"""
E-Way Bill Integration — CGST Act Section 68, Rule 138.
# CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT to NIC portal
#
# TODO(compliance): docs/compliance/02-gst.md
#   These routes RECORD an e-way bill a human generated. The EWB system is run
#   by NIC, not GSTN, with its own developer portal and its own credentials —
#   though the same GSP typically serves returns, e-invoice and EWB under one
#   contract. API enablement is self-service on the EWB portal above the
#   turnover threshold.
"""
from __future__ import annotations
import logging
from datetime import date, datetime, time, timezone
from typing import Annotated, Literal, Optional
from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field, field_validator
from core.list_window import DEFAULT_LIST_LIMIT, MAX_LIST_LIMIT, probe, split
from core.permissions import rbac
from domain.day_text import day_text
from domain.gst import eway_validity
from core.authz import assert_client_access, can_access_client, effective_client_ids
from core.ist_clock import ist_date_of, ist_day_iso, ist_today, portal_day
from core.query_day import query_day
from models.common import api_response
from services.timeline_service import timeline_service
from services.audit_service import audited, log_event

router = APIRouter(prefix="/api/eway-bill", tags=["eway_bill"])
_logger = logging.getLogger("caflow.eway_bill.router")


def _assert_ewb_scope(current_user: dict, record_id: str) -> dict:
    """Resolve record_id to its row and verify the caller's client-assignment
    scope — record_ewb_generated/extend/cancel are row-addressed with no
    client_id in the request body at all. One fixed 404 covers both a
    missing record and one outside the caller's assigned book."""
    from domain.income_tax.eway_service import get_eway_bill
    rec = get_eway_bill(current_user["firm_id"], record_id)
    if rec is None or not can_access_client(current_user, rec.get("client_id")):
        raise HTTPException(status_code=404, detail="E-Way Bill record not found")
    return rec


class Movement(BaseModel):
    """What the e-way bill portal's bulk upload asks for beside the rest (migration 919). Each is optional here: a record may be kept without it, and the
    file's maker names what a bill still needs."""
    transport_doc_no: Optional[str] = Field(None, max_length=15)
    transport_doc_date: Optional[date] = None
    # The portal's own codes for a movement out on a challan (`eway_upload_file.CHALLAN_SUB_TYPES`). An invoice's is read from the invoice.
    sub_supply_type: Optional[Literal[4, 5, 8, 9, 10, 11, 12]] = None
    sub_supply_desc: Optional[str] = Field(None, max_length=100)
    dispatch_address: Optional[str] = Field(None, max_length=240)
    dispatch_place: Optional[str] = Field(None, max_length=50)
    dispatch_pincode: Optional[str] = Field(None, pattern=r"^[1-9][0-9]{5}$")
    ship_to_address: Optional[str] = Field(None, max_length=240)
    ship_to_place: Optional[str] = Field(None, max_length=50)
    ship_to_pincode: Optional[str] = Field(None, pattern=r"^[1-9][0-9]{5}$")

    @field_validator("transport_doc_no", "sub_supply_desc", "dispatch_address", "dispatch_place", "dispatch_pincode", "ship_to_address", "ship_to_place",
                     "ship_to_pincode", mode="before")
    @classmethod
    def _a_blank_is_nothing(cls, v):
        return (v.strip() or None) if isinstance(v, str) else v


class CreateEWayBillRequest(Movement):
    client_id: str
    invoice_number: str
    dispatch_from: str
    ship_to: str
    goods_description: str
    taxable_value_paise: int = Field(..., ge=0)
    sales_invoice_id: Optional[str] = None
    # POST-A-439: the Rule 55 delivery challan the goods move on, in place of a sales invoice (migration 860).
    delivery_challan_id: Optional[str] = None
    hsn_code: Optional[str] = None
    vehicle_number: Optional[str] = None
    # The two vocabularies the table's own CHECKs allow (migration 156, restated
    # in 319). Typed rather than free text because an unlisted value used to
    # reach Postgres and come back as a 500 with a constraint name in it, and
    # because `vehicle_type` is now load-bearing: it is what Rule 138(10)'s
    # 20 km Over Dimensional Cargo slab keys on.
    vehicle_type: Optional[Literal["regular", "over_dimensional"]] = None
    transport_mode: Optional[Literal["road", "rail", "air", "ship"]] = None
    # Rule 138(10)'s only input. Stored since migration 156 and, until
    # 2026-09-12, read by nothing and asked for by no screen (SALES-28).
    distance_km: Optional[int] = Field(None, ge=0)
    transporter_id: Optional[str] = None
    transporter_name: Optional[str] = None
    provider: str = "manual"


class CompleteEWayBillRequest(Movement):
    """A draft's particulars of the movement, corrected or completed. Only what is sent is written, and a field sent as null is cleared. The document, its
    number and its value are not here: they are the invoice's or the challan's."""
    dispatch_from: Optional[str] = Field(None, min_length=1)
    ship_to: Optional[str] = Field(None, min_length=1)
    goods_description: Optional[str] = Field(None, min_length=1)
    hsn_code: Optional[str] = None
    vehicle_number: Optional[str] = None
    vehicle_type: Optional[Literal["regular", "over_dimensional"]] = None
    transport_mode: Optional[Literal["road", "rail", "air", "ship"]] = None
    distance_km: Optional[int] = Field(None, ge=0)
    transporter_id: Optional[str] = None
    transporter_name: Optional[str] = None


class BulkFileRequest(BaseModel):
    client_id: str
    record_ids: list[str] = Field(..., min_length=1, max_length=500)


class VehicleFileRequest(BulkFileRequest):
    """One vehicle, and the bills whose goods go on in it."""
    reason: Literal[1, 2, 3, 4]
    from_place: str = Field(..., min_length=1, max_length=50)
    from_state: Optional[str] = None
    transport_mode: Literal["road", "rail", "air", "ship"] = "road"
    vehicle_number: Optional[str] = None
    vehicle_type: Optional[Literal["regular", "over_dimensional"]] = None
    transport_doc_no: Optional[str] = Field(None, max_length=15)
    transport_doc_date: Optional[date] = None
    remark: Optional[str] = Field(None, max_length=25)


#: What the two dates keep of a longer value, said to the caller in the request's own schema.
_A_DAY_NOT_A_TIME = ("A value with a time of day is read for the Indian day it falls on and the time is not kept (POST-A-392): the column holds a day, and nothing in the product reads a time from it.")


class RecordEWBGeneratedRequest(BaseModel):
    ewb_number: str
    ewb_date: str = Field(..., description="The day the e-way bill was generated, as the portal printed it, YYYY-MM-DD. " + _A_DAY_NOT_A_TIME)
    ewb_valid_upto: str = Field(..., description="The last day the bill is valid, as the portal printed it, YYYY-MM-DD. " + _A_DAY_NOT_A_TIME)
    provider_response: Optional[dict] = None

    @field_validator("ewb_date", "ewb_valid_upto")
    @classmethod
    def _the_day_the_portal_printed(cls, v: str, info) -> str:
        """Both are DAYS the NIC portal printed, stored as a bare date (POST-A-251): the column is a timestamptz, so a longer value kept
        its time of day and a reader had to guess whether that was Indian wall-clock labelled UTC or a true instant. The day the bill was
        GENERATED has come by the time it is recorded; the day it is valid UPTO is a plan and may be ahead (PRE-A-015, sixteenth slice)."""
        day = portal_day(v)
        if day is None:
            raise ValueError("must be a date, YYYY-MM-DD: the day the e-way bill portal printed")
        if info.field_name == "ewb_date" and day > ist_today():
            raise ValueError("The e-way bill date cannot be after today's date in India.")
        return day.isoformat()


class ExtendEWBRequest(BaseModel):
    """What the CA read off the NIC portal after extending there.

    THIS PRODUCT EXTENDS NOTHING. The proviso to Rule 138(10) lets the
    transporter extend a bill in transit by updating Part B on the portal;
    what is recorded here is the NEW validity that came back from it, which
    is why `source` on the expiry report then reads "recorded" — the
    authoritative claim — rather than "computed".

    Both fields were bare `str` and validated nothing until 24-09-2026, on the
    one write that moves a date the §129 detention question turns on.
    """
    new_valid_upto: str = Field(..., description="ISO date, YYYY-MM-DD")
    extension_reason: str = Field(..., min_length=1)

    @field_validator("new_valid_upto")
    @classmethod
    def _a_date(cls, v: str) -> str:
        try:
            return date.fromisoformat(str(v)[:10]).isoformat()
        except ValueError as _cause:
            raise ValueError("new_valid_upto must be an ISO date (YYYY-MM-DD)") from _cause

    @field_validator("extension_reason")
    @classmethod
    def _not_blank(cls, v: str) -> str:
        if not str(v).strip():
            raise ValueError("extension_reason is required")
        return str(v).strip()


class CancelEWBRequest(BaseModel):
    cancellation_reason: str


def _challan_the_bill_is_for(req: CreateEWayBillRequest, firm_id: str) -> None:
    """The delivery challan is this client's, is not cancelled, and is the document the request describes.

    A DRAFT may have one: Rule 138(1) wants the e-way bill "before commencement of such movement", and issuing a challan here records
    that the goods left on it. The number and the value are the challan's own, so a request that disagrees is told so."""
    if req.sales_invoice_id:
        raise HTTPException(422, detail="An e-way bill is for one document: a sales invoice or a delivery challan.")
    from core.supabase_client import get_supabase
    from services import named_row_ownership
    db = get_supabase()
    named_row_ownership.recorded_document_is_the_clients(db, firm_id, req.client_id, "delivery challan", req.delivery_challan_id)
    rows = (db.table("delivery_challans").select("id, document_no, status, taxable_paise")
            .eq("id", req.delivery_challan_id).eq("firm_id", firm_id).eq("client_id", req.client_id).limit(1).execute().data or [{}])
    challan = rows[0]
    if challan.get("status") == "cancelled":
        raise HTTPException(422, detail="This delivery challan is cancelled, so no goods move on it.")
    if (req.invoice_number or "").strip() != str(challan.get("document_no") or "").strip():
        raise HTTPException(422, detail=f"This challan is numbered {challan.get('document_no')}; the record takes the challan's own number.")
    if req.taxable_value_paise != int(challan.get("taxable_paise") or 0):
        raise HTTPException(422, detail="The record takes the value the challan declares. The challan has changed since this was opened: open it again.")


def _as_stored(values: dict) -> dict:
    """A request's values as the row holds them: a day as its ISO text."""
    return {k: v.isoformat() if isinstance(v, date) else v for k, v in values.items()}


@router.post("/records")
@audited("eway_bill_record", "create")
def create_eway_bill(
    req: CreateEWayBillRequest,
    current_user: dict = Depends(rbac("gst", "compute")),
):
    assert_client_access(current_user, req.client_id)
    # The invoice this bill names is this client's (POST-A-350): the record is listed on the invoice's own hub, so another client's
    # invoice would show a bill its owner never made. Mock mode has no table to ask, as on the e-invoice route.
    if req.sales_invoice_id:
        from routers.sales_invoices import _USE_MOCK as _SALES_MOCK
        if not _SALES_MOCK:
            from core.supabase_client import get_supabase
            from services import named_row_ownership
            named_row_ownership.sales_invoice_is_the_clients(
                get_supabase(), current_user["firm_id"], req.client_id, req.sales_invoice_id)
    if req.delivery_challan_id:
        _challan_the_bill_is_for(req, current_user["firm_id"])
    from domain.income_tax.eway_service import create_eway_bill as _create
    try:
        rec = _create(
            firm_id=current_user["firm_id"],
            client_id=req.client_id,
            invoice_number=req.invoice_number,
            dispatch_from=req.dispatch_from,
            ship_to=req.ship_to,
            goods_description=req.goods_description,
            taxable_value_paise=req.taxable_value_paise,
            created_by=current_user["id"],
            sales_invoice_id=req.sales_invoice_id,
            delivery_challan_id=req.delivery_challan_id,
            hsn_code=req.hsn_code,
            vehicle_number=req.vehicle_number,
            vehicle_type=req.vehicle_type,
            transport_mode=req.transport_mode,
            distance_km=req.distance_km,
            transporter_id=req.transporter_id,
            transporter_name=req.transporter_name,
            provider=req.provider,
            movement=_as_stored(req.model_dump(include=set(Movement.model_fields))),
        )
        return api_response(True, {**rec, "ca_review_required": True})
    except Exception as e:
        raise HTTPException(500, detail=str(e)) from e


@router.get("/records")
def list_eway_bills(
    client_id: str,
    status: Optional[str] = None,
    sales_invoice_id: Optional[str] = None,
    delivery_challan_id: Optional[str] = None,
    limit: Annotated[int, Query(ge=1, le=MAX_LIST_LIMIT)] = DEFAULT_LIST_LIMIT,
    current_user: dict = Depends(rbac("gst", "read")),
):
    """A client's e-way bill records, newest first, as a WINDOW: `{records, returned, has_more, limit, max_limit}`
    (core/list_window). `sales_invoice_id` asks for one invoice's own and `delivery_challan_id` for one challan's (POST-A-439).
    An invoice may carry several e-way bills (a second consignment, a new vehicle), so nothing here or at create treats a second as a
    duplicate (POST-A-263)."""
    assert_client_access(current_user, client_id)
    from domain.income_tax.eway_service import list_eway_bills as _list
    records, has_more = split(_list(
        current_user["firm_id"], client_id, status, sales_invoice_id=sales_invoice_id, delivery_challan_id=delivery_challan_id, limit=probe(limit)), limit)
    return api_response(True, {
        "records": records, "returned": len(records), "has_more": has_more,
        "limit": limit, "max_limit": MAX_LIST_LIMIT,
    })


def _computed_validity(rec: dict, ewb_date: Optional[str]) -> dict:
    """Rule 138(10)'s answer for this record, or the reason there isn't one.

    THE PORTAL REMAINS AUTHORITATIVE. This is a cross-check and a pre-fill, not
    a substitute: `source` says the date was computed and `caveat` says when the
    computation cannot see enough. An e-way bill that has expired exposes the
    consignment to detention and seizure under §129, so a date presented as
    known and wrong is the failure to avoid — which is why a missing distance
    returns a gap rather than a guess.
    """
    gap = eway_validity.expiry_gap(rec.get("distance_km"))
    if gap:
        return {"valid_upto": None, "days": None, "slab_km": None,
                "source": None, "caveat": None, "gap": gap}
    generated_on = ist_date_of(ewb_date)
    if generated_on is None:
        return {"valid_upto": None, "days": None, "slab_km": None,
                "source": None, "caveat": None,
                "gap": "The e-way bill's own date is needed before its validity can be worked out."}
    v = eway_validity.validity_for(
        int(rec.get("distance_km") or 0),
        datetime.combine(generated_on, time.min, tzinfo=timezone.utc),
        vehicle_type=rec.get("vehicle_type"),
        transport_mode=rec.get("transport_mode"))
    return {"valid_upto": v.valid_upto.date().isoformat(), "days": v.days,
            "slab_km": v.slab_km, "source": v.source, "caveat": v.caveat, "gap": None}


def _bulk_db():
    """The caller's own client, or a refusal in words in mock mode, which has no books to read."""
    from core.db_provider import request_db_or_none
    db = request_db_or_none()
    if db is None:
        raise HTTPException(503, detail="The portal's file is made from the books in the database, which this copy has none of.")
    return db


@router.post("/upload-file")
def make_the_portals_generation_file(req: BulkFileRequest, current_user: dict = Depends(rbac("gst", "compute"))):
    """The file the e-way bill portal takes for many bills at once, for the draft records asked for (POST-B-116): one per GSTIN of the client, and every
    record that is not in one with what to complete.

    It gives no number and changes no record: the file is loaded on the portal, the portal gives the numbers, and each is recorded here as it always was.

    # CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT
    """
    assert_client_access(current_user, req.client_id)
    from services import eway_upload_service
    made = eway_upload_service.make(_bulk_db(), current_user["firm_id"], req.client_id, req.record_ids, today=ist_today().isoformat())
    _file_made(current_user, req.client_id, "eway_generation_file", made)
    return api_response(True, made)


@router.post("/vehicle-file")
def make_the_portals_vehicle_file(req: VehicleFileRequest, current_user: dict = Depends(rbac("gst", "compute"))):
    """The file the portal takes to put several bills on another vehicle (Part B, CGST Rule 138(5)). Nothing is stored: the portal's answer is the record.

    # CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT
    """
    assert_client_access(current_user, req.client_id)
    from domain.gst import eway_upload_file as rule
    from services import eway_upload_service
    today = ist_today().isoformat()
    change = rule.VehicleChange(
        reason=req.reason, from_place=req.from_place, mode=req.transport_mode, vehicle_number=req.vehicle_number, vehicle_type=req.vehicle_type,
        from_state=req.from_state, document_no=req.transport_doc_no, document_date=req.transport_doc_date.isoformat() if req.transport_doc_date else None,
        remark=req.remark)
    wrong = rule.change_problems(change, today)
    if wrong:
        raise HTTPException(422, detail=" ".join(wrong))
    made = eway_upload_service.make_vehicle_file(_bulk_db(), current_user["firm_id"], req.client_id, req.record_ids, change, today=today)
    _file_made(current_user, req.client_id, "eway_vehicle_file", made)
    return api_response(True, made)


def _file_made(current_user: dict, client_id: str, what: str, made: dict) -> None:
    if made["ready"]:
        log_event(current_user["firm_id"], what, client_id, "made", actor_id=current_user.get("auth_user_id"), actor_email=current_user.get("email"),
                  new_data={"documents": [d["ewb_number"] or d["number"] for d in made["documents"] if d["ready"]], "files": [f["name"] for f in made["files"]]})


@router.patch("/records/{record_id}")
@audited("eway_bill_record", "complete")
def complete_a_draft(record_id: str, req: CompleteEWayBillRequest, current_user: dict = Depends(rbac("gst", "compute"))):
    """What a DRAFT says of the movement, completed or corrected before the portal is asked for the number (POST-B-116)."""
    _assert_ewb_scope(current_user, record_id)
    from domain.income_tax.eway_service import complete_draft
    changes = _as_stored(req.model_dump(exclude_unset=True))
    for name in ("dispatch_from", "ship_to", "goods_description"):
        if name in changes and changes[name] is None:
            raise HTTPException(422, detail="Where the goods leave from, where they go and what they are cannot be left blank.")
    if not changes:
        raise HTTPException(422, detail="Nothing was sent to change.")
    done = complete_draft(current_user["firm_id"], record_id, changes)
    if done is None:
        raise HTTPException(409, detail="This e-way bill is no longer a draft. What the portal holds is changed on the portal.")
    return api_response(True, done)


@router.get("/records/{record_id}/validity")
def eway_validity_for_record(
    record_id: str,
    ewb_date: Optional[str] = None,
    current_user: dict = Depends(rbac("gst", "read")),
):
    """How long this bill is valid for under Rule 138(10) — CGST Rules.

    Declared above nothing that would shadow it, and read by the Record E-Way
    Bill modal to pre-fill "Valid upto" instead of defaulting it to today, which
    is what it did until 2026-09-12 (SALES-28): the CA re-keyed a date off the
    portal into a box whose default was always wrong, beside a distance the
    product had stored and never used.
    """
    rec = _assert_ewb_scope(current_user, record_id)
    ewb_date = query_day(ewb_date, "ewb_date")
    return api_response(True, {
        "distance_km": rec.get("distance_km"),
        "vehicle_type": rec.get("vehicle_type"),
        "transport_mode": rec.get("transport_mode"),
        **_computed_validity(rec, ewb_date),
    })


@router.get("/expiring")
def expiring_eway_bills(
    within_days: int = 2,
    current_user: dict = Depends(rbac("gst", "read")),
):
    """Live e-way bills at or past their Rule 138(10) validity (SALES-28).

    `eway_validity` has computed the expiry since SALES-28's first half and
    `/records/{id}/validity` served it — but only to somebody who opened that
    one record. A bill that lapses while the lorry is still moving exposes the
    consignment to detention and seizure under CGST §129, and the extension
    path (the proviso to Rule 138(10)) has existed the whole time with nothing
    to prompt it.

    AN EXPIRY IS NOT A COMPLIANCE OBLIGATION, so this is its own answer rather
    than a `ComplianceEntry`: nothing is filed, the action is to EXTEND on the
    portal, and forcing it into that shape would mean inventing a
    `compliance_type` and offering a Mark Filed button that means nothing.

    THE RECORDED DATE WINS. The portal is authoritative and may know what this
    cannot — a leg by ship, an extension already granted — so a computed date
    is used only where the record carries none, and every row says which it
    used. A bill whose expiry cannot be told at all is LISTED as undeterminable
    rather than dropped: a silent omission reads as a clean answer.
    """
    firm_id = current_user["firm_id"]
    scope = effective_client_ids(current_user)
    horizon = max(0, min(int(within_days or 0), 30))
    try:
        from domain.gst import eway_expiry
        from domain.income_tax.eway_service import live_eway_bills
        rows = live_eway_bills(firm_id, scope)
        answer = eway_expiry.assess(
            rows, ist_today(), horizon,
            computed_expiry=lambda r: _computed_validity(r, r.get("ewb_date")))
        return api_response(True, {
            **{k: v for k, v in answer.items() if k != "bills"},
            "bills": [vars(b) for b in answer["bills"]],
        })
    except HTTPException:
        raise
    except Exception as e:                                   # noqa: BLE001
        _logger.error("expiring_eway_bills: %s", e)
        return api_response(False, None,
                            "Unable to load expiring e-way bills. Please try again.")


@router.post("/records/{record_id}/generated")
@audited("eway_bill_record", "generated")
def record_ewb_generated(
    record_id: str,
    req: RecordEWBGeneratedRequest,
    current_user: dict = Depends(rbac("gst", "approve")),
):
    """# CA REVIEW REQUIRED — Record EWB generated on NIC portal."""
    rec = _assert_ewb_scope(current_user, record_id)
    from domain.income_tax.eway_service import record_ewb_generated as _record
    try:
        result = _record(
            firm_id=current_user["firm_id"],
            record_id=record_id,
            ewb_number=req.ewb_number,
            ewb_date=req.ewb_date,
            ewb_valid_upto=req.ewb_valid_upto,
            provider_response=req.provider_response,
        )
        # Bug fix (Batch 7): timeline_service.log takes title/…, not action/
        # metadata (the old call raised TypeError → 500). Logged at client level;
        # the invoice Hub derives compliance activity from the records to avoid a
        # duplicate entry, so we do NOT entity-scope here (Batch 8 fix).
        timeline_service.log(
            client_id=result.get("client_id", ""),
            firm_id=current_user["firm_id"],
            category="tax",
            title="E-Way Bill generated",
            description=f"E-Way Bill {req.ewb_number} (valid to {day_text(req.ewb_valid_upto)})",
            severity="success",
        )
        # THE PORTAL'S DATE IS WHAT IS STORED, AND THE COMPUTED ONE IS RETURNED
        # BESIDE IT. Rule 138(10) is arithmetic on a distance the record already
        # holds, so a typed date that disagrees means one of the two is wrong —
        # and both matter: a wrong distance misstates every later cross-check,
        # a wrong date is a lorry that thinks it is covered. Reported, never
        # enforced: NIC computes the real figure and this cannot see a leg by
        # ship or an extension already granted.
        computed = _computed_validity(rec, req.ewb_date)
        result["validity_check"] = {
            **computed,
            "recorded_valid_upto": req.ewb_valid_upto,
            # `req.ewb_valid_upto` is the bare day the validator stored, so it compares as it is.
            "agrees": (computed["valid_upto"] == req.ewb_valid_upto
                       if computed["valid_upto"] else None),
        }
        return api_response(True, result)
    except Exception as e:
        raise HTTPException(500, detail=str(e)) from e


@router.post("/records/{record_id}/extend")
@audited("eway_bill_record", "extend")
def extend_ewb(
    record_id: str,
    req: ExtendEWBRequest,
    current_user: dict = Depends(rbac("gst", "approve")),
):
    """Record an extension the CA obtained on the NIC portal.

    # CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT to NIC portal
    """
    rec = _assert_ewb_scope(current_user, record_id)

    # AN EXTENSION MOVES THE DATE FORWARD, and the check is against the
    # RECORD's own validity rather than against today: a CA who extended on
    # the 20th and gets round to recording it on the 23rd is recording a real
    # extension, and refusing that would push the record outside the product.
    # What is refused is a date that does not extend anything — which would
    # SHORTEN the window this screen exists to watch, and would flip `source`
    # to "recorded" (the authoritative claim) while doing it.
    current = ist_day_iso(rec.get("ewb_valid_upto"))
    if current and req.new_valid_upto <= current:
        raise HTTPException(
            422,
            detail=(f"This bill is already valid upto {day_text(current)}. An extension "
                    f"has to be later than that; {day_text(req.new_valid_upto)} is not."))

    from domain.income_tax.eway_service import record_ewb_extended
    try:
        result = record_ewb_extended(
            current_user["firm_id"], record_id, req.new_valid_upto, req.extension_reason
        )
        return api_response(True, result)
    except Exception as e:
        raise HTTPException(500, detail=str(e)) from e


@router.post("/records/{record_id}/cancel")
@audited("eway_bill_record", "cancel")
def cancel_ewb(
    record_id: str,
    req: CancelEWBRequest,
    current_user: dict = Depends(rbac("gst", "approve")),
):
    """# CA REVIEW REQUIRED — Cancel EWB on NIC portal first."""
    _assert_ewb_scope(current_user, record_id)
    from domain.income_tax.eway_service import record_ewb_cancelled
    try:
        result = record_ewb_cancelled(
            current_user["firm_id"], record_id, req.cancellation_reason
        )
        timeline_service.log(
            client_id=result.get("client_id", ""),
            firm_id=current_user["firm_id"],
            category="tax",
            title="E-Way Bill cancelled",
            description=f"E-Way Bill cancelled: {req.cancellation_reason}",
            severity="warning",
        )
        return api_response(True, result)
    except Exception as e:
        raise HTTPException(500, detail=str(e)) from e

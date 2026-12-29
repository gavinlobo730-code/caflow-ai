"""A Bill of Entry — the customs assessment on an import of goods (PUR-18).

Thin surface over `services/bill_of_entry_service.py`, which is in turn a fetch
and posting layer over `domain/gst/bill_of_entry.py`. Nothing here decides which
figure is credit and which is cost.

# CA REVIEW REQUIRED — the assessment is confirmed before it is posted.
# Nothing here transmits anything to any portal.

Every route below uses get_service_supabase(), not get_supabase().
`authenticated` has no INSERT/UPDATE/DELETE grant on bills_of_entry at all,
so under USE_USER_JWT every list/create/update/post/delete 500'd with "The
server is not permitted to write this table." Each is already gated by
rbac() + assert_client_access() above, so this is the privileged path —
same fix as routers/fixed_assets.py (PR #626).
"""
import os
from datetime import date
from typing import ClassVar, Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field, field_validator

from core.authz import assert_client_access
from core.permissions import rbac
from services.audit_service import audited
from core.query_day import query_day
from models.common import api_response
from domain.gst import bill_of_entry as boe
from domain.gst import bill_of_entry_lines as boe_lines
from domain.gst import customs_deferral, customs_refund
from domain.quantity import quantity_violation
from models.clearable import patch_dict
from services import bill_of_entry_service as svc
from services import customs_duty_service as duty
from services import landed_cost_service
from services import named_row_ownership
from models.iso_date import IsoDate, OptionalIsoDate, PatchIsoDate

router = APIRouter(prefix="/api/bills-of-entry", tags=["bills_of_entry"])


class BillOfEntryLineIn(BaseModel):
    """One item of the assessed document (POST-B-197). Nothing on it is worked out: every figure is typed off the Bill of Entry."""
    invoice_serial_no: Optional[int] = Field(None, ge=1, le=99999)
    item_serial_no: Optional[int] = Field(None, ge=1, le=99999)
    description: Optional[str] = Field(None, max_length=500)
    hsn_code: Optional[str] = None
    quantity: Optional[float] = None
    uqc: Optional[str] = Field(None, max_length=10)
    assessable_value_paise: int = Field(0, ge=0)
    basic_customs_duty_paise: int = Field(0, ge=0)
    social_welfare_surcharge_paise: int = Field(0, ge=0)
    other_duty_paise: int = Field(0, ge=0)
    igst_paise: int = Field(0, ge=0)
    cess_paise: int = Field(0, ge=0)
    ineligible_igst_paise: int = Field(0, ge=0)
    ineligible_cess_paise: int = Field(0, ge=0)
    purchase_bill_line_id: Optional[str] = None

    @field_validator("quantity")
    @classmethod
    def three_decimals(cls, v: Optional[float]) -> Optional[float]:
        said = quantity_violation(v)
        if said:
            raise ValueError(said)
        return v


def _items_can_be_kept(lines: Optional[list[BillOfEntryLineIn]]) -> Optional[list[BillOfEntryLineIn]]:
    said = boe_lines.problems([line.model_dump() for line in lines or []])
    if said:
        raise ValueError(" ".join(said))
    return lines


class BillOfEntryIn(BaseModel):
    """What customs assessed.

    Every amount is integer paise. The four duty fields and the two tax fields
    are kept apart rather than summed by the caller, because which of them is
    input tax and which is cost is exactly the question this feature exists to
    answer — CGST Act s.2(62)(a) against AS-2 paragraph 6.
    """
    client_id: str
    be_number: str
    be_date: IsoDate
    port_code: Optional[str] = None
    vendor_id: Optional[str] = None
    purchase_bill_id: Optional[str] = None
    assessable_value_paise: int = Field(0, ge=0)
    basic_customs_duty_paise: int = Field(0, ge=0)
    social_welfare_surcharge_paise: int = Field(0, ge=0)
    other_duty_paise: int = Field(0, ge=0)
    igst_paise: int = Field(0, ge=0)
    cess_paise: int = Field(0, ge=0)
    ineligible_igst_paise: int = Field(0, ge=0)
    ineligible_cess_paise: int = Field(0, ge=0)
    is_sez: bool = False
    payment_account_id: Optional[str] = None
    duty_expense_account_id: Optional[str] = None
    notes: Optional[str] = None
    # POST-B-198: the duty is paid after the goods are cleared (proviso to Customs Act s.47(1)).
    is_deferred: bool = False
    deferral_class: Optional[Literal["aeo_tier_two", "aeo_tier_three", "manufacturer_importer"]] = None
    returned_for_payment_on: OptionalIsoDate = None
    duty_due_on: OptionalIsoDate = None
    tax_waiting_account_id: Optional[str] = None
    lines: list[BillOfEntryLineIn] = Field(default_factory=list)

    _items = field_validator("lines")(_items_can_be_kept)

    @field_validator("be_number")
    @classmethod
    def number_is_a_number(cls, v: str) -> str:
        value = (v or "").strip()
        if not value:
            raise ValueError("The Bill of Entry number is the customs house's "
                             "own reference and is required.")
        return value

    @field_validator("port_code")
    @classmethod
    def tidy_port(cls, v: Optional[str]) -> Optional[str]:
        value = (v or "").strip().upper()
        return value or None


class BillOfEntryUpdateIn(BaseModel):
    """Every field optional: a PATCH leaves what it omits alone, and clears one of `CLEARABLE` that is sent empty. `lines` replaces the items whole."""
    CLEARABLE: ClassVar[frozenset[str]] = frozenset({
        "port_code", "vendor_id", "purchase_bill_id", "payment_account_id", "duty_expense_account_id", "notes", "deferral_class", "returned_for_payment_on",
        "duty_due_on", "tax_waiting_account_id"})

    be_number: Optional[str] = None
    be_date: PatchIsoDate = None
    port_code: Optional[str] = None
    vendor_id: Optional[str] = None
    purchase_bill_id: Optional[str] = None
    assessable_value_paise: Optional[int] = Field(None, ge=0)
    basic_customs_duty_paise: Optional[int] = Field(None, ge=0)
    social_welfare_surcharge_paise: Optional[int] = Field(None, ge=0)
    other_duty_paise: Optional[int] = Field(None, ge=0)
    igst_paise: Optional[int] = Field(None, ge=0)
    cess_paise: Optional[int] = Field(None, ge=0)
    ineligible_igst_paise: Optional[int] = Field(None, ge=0)
    ineligible_cess_paise: Optional[int] = Field(None, ge=0)
    is_sez: Optional[bool] = None
    payment_account_id: Optional[str] = None
    duty_expense_account_id: Optional[str] = None
    notes: Optional[str] = None
    is_deferred: Optional[bool] = None
    deferral_class: Optional[Literal["aeo_tier_two", "aeo_tier_three", "manufacturer_importer"]] = None
    returned_for_payment_on: PatchIsoDate = None
    duty_due_on: PatchIsoDate = None
    tax_waiting_account_id: Optional[str] = None
    lines: Optional[list[BillOfEntryLineIn]] = None

    _items = field_validator("lines")(_items_can_be_kept)


class DutyPaymentIn(BaseModel):
    """The day a deferred duty was paid, and any interest Customs charged for paying late (Customs Act s.47(2))."""
    paid_on: IsoDate
    paid_from_account_id: str
    interest_paise: int = Field(0, ge=0)
    interest_account_id: Optional[str] = None
    reference: Optional[str] = Field(None, max_length=100)


class DutyRefundIn(BaseModel):
    """A claim made to Customs under s.27."""
    applied_on: IsoDate
    amount_paise: int = Field(..., gt=0)
    basis: Literal["payment", "under_protest", "exemption_order", "appeal", "provisional"]
    basis_date: OptionalIsoDate = None
    reason: str = Field(..., min_length=1, max_length=500)
    passed_on: Optional[bool] = None
    reference: Optional[str] = Field(None, max_length=100)


class DutyRefundOutcomeIn(BaseModel):
    """How a claim ended. All three sums nil is a claim Customs refused."""
    decided_on: IsoDate
    received_on: OptionalIsoDate = None
    received_paise: int = Field(0, ge=0)
    to_the_fund_paise: int = Field(0, ge=0)
    interest_paise: int = Field(0, ge=0)
    received_in_account_id: Optional[str] = None
    credit_account_id: Optional[str] = None
    interest_account_id: Optional[str] = None


def _mock_enabled() -> bool:
    return not os.environ.get("SUPABASE_URL")


@router.get("/authorities")
def authorities(current_user: dict = Depends(rbac("accounting", "read"))):
    """What makes the split, and what this document deliberately cannot say.

    Served rather than written on the screen: the two citations are the whole
    of the rule, and a copy in the browser is a second place for them to drift.
    """
    return api_response(True, {
        "credit_authority": boe.CREDIT_AUTHORITY,
        "cost_authority": boe.COST_AUTHORITY,
        "table_4a_row": boe.TABLE_4A_ROW,
        "gstr2b_sections": [boe.SECTION_IMPG, boe.SECTION_IMPGSEZ],
        "not_modelled": list(boe.NOT_MODELLED),
        "deferral_classes": [{"value": k, "label": v} for k, v in customs_deferral.CLASSES.items()],
        "credit_waits": customs_deferral.CREDIT_WAITS,
        "interest_is_typed": customs_deferral.INTEREST_IS_TYPED,
        "due_dates_from": customs_deferral.DUE_DATES_FROM.isoformat(),
        "refund_bases": [{"value": b.key, "label": b.label, "day_label": b.day_label} for b in customs_refund.BASES.values()],
        "passed_on": customs_refund.PASSED_ON,
    })


@router.get("")
def list_bills_of_entry(
    client_id: str = Query(...),
    date_from: Optional[str] = Query(None),
    date_to: Optional[str] = Query(None),
    current_user: dict = Depends(rbac("accounting", "read")),
):
    assert_client_access(current_user, client_id)
    date_from = query_day(date_from, "date_from")
    date_to = query_day(date_to, "date_to")
    if _mock_enabled():
        return api_response(True, [])
    from core.supabase_client import get_service_supabase
    db, firm_id = get_service_supabase(), current_user.get("firm_id") or ""
    rows = svc.listing(db, firm_id, client_id, start=date_from, end=date_to)
    claims = duty.refunds_of(db, firm_id, client_id, [str(r["id"]) for r in rows])
    late = customs_deferral.repeated_failures(rows)
    return api_response(True, [
        {**r, "caveats": [*r["caveats"], late] if late and r["is_deferred"] and r["status"] != "posted" else r["caveats"],
         "refund": duty.refund_position(r, claims.get(str(r["id"]), []))} for r in rows])


@router.get("/supplier-bills")
def supplier_bills(
    client_id: str = Query(...),
    q: Optional[str] = Query(None, max_length=80),
    current_user: dict = Depends(rbac("accounting", "read")),
):
    """The supplier's bills a Bill of Entry may be tied to, newest first, each with its lines. A window: `q` narrows it by the bill's number."""
    assert_client_access(current_user, client_id)
    if _mock_enabled():
        return api_response(True, {"bills": [], "more": False})
    from core.supabase_client import get_service_supabase
    return api_response(True, svc.supplier_bills(get_service_supabase(), current_user.get("firm_id") or "", client_id, q=q))


@router.post("")
def create_bill_of_entry(
    data: BillOfEntryIn,
    current_user: dict = Depends(rbac("accounting", "write")),
):
    assert_client_access(current_user, data.client_id)
    if data.ineligible_igst_paise > data.igst_paise:
        raise HTTPException(
            status_code=422,
            detail="Blocked credit cannot exceed the integrated tax paid — "
                   "CGST Act s.17(5) bars part of a credit, never more than it.")
    if data.ineligible_cess_paise > data.cess_paise:
        raise HTTPException(
            status_code=422,
            detail="Blocked cess credit cannot exceed the cess paid.")
    if _mock_enabled():
        return api_response(True, {"id": "mock-bill-of-entry", **data.model_dump()})

    from core.supabase_client import get_service_supabase
    from services.audit_service import log_event
    db = get_service_supabase()
    # THE VENDOR AND THE BILL ARE THIS CLIENT'S (POST-A-338). The carry-over below attaches the customs duty to the named bill, so a
    # bill of a sibling client would have taken this client's duty into its own stock cost.
    named_row_ownership.vendor_is_the_clients(db, current_user.get("firm_id"), data.client_id, data.vendor_id)
    named_row_ownership.purchase_bill_is_the_clients(db, current_user.get("firm_id"), data.client_id, data.purchase_bill_id)
    lines = [line.model_dump() for line in data.lines]
    svc.lines_name_the_bills_own_lines(db, data.purchase_bill_id, lines)
    # EVERY COLUMN NAMED, rather than `**data.model_dump()`. The spread reads
    # better and is invisible to
    # `tests/test_backend_inserts_supply_every_required_column_pg.py` and to the
    # column scan beside it — and PostgREST rejects the WHOLE write on one
    # column that does not exist, so a name nobody can check is a write nobody
    # notices failing. The same reason the reads in
    # `services/rcm_document_service.py` are spelled out.
    # INLINE rather than through a `payload` variable: `scan` in
    # tests/_backend_query_parser resolves no names, so a write whose argument
    # is a variable is a blind spot to the column check even when the
    # insert-payload scanner beside it can follow it.
    rows = db.table("bills_of_entry").insert({
        "firm_id": current_user.get("firm_id"),
        "client_id": data.client_id,
        "be_number": data.be_number,
        "be_date": data.be_date,
        "port_code": data.port_code,
        "vendor_id": data.vendor_id,
        "purchase_bill_id": data.purchase_bill_id,
        "assessable_value_paise": data.assessable_value_paise,
        "basic_customs_duty_paise": data.basic_customs_duty_paise,
        "social_welfare_surcharge_paise": data.social_welfare_surcharge_paise,
        "other_duty_paise": data.other_duty_paise,
        "igst_paise": data.igst_paise,
        "cess_paise": data.cess_paise,
        "ineligible_igst_paise": data.ineligible_igst_paise,
        "ineligible_cess_paise": data.ineligible_cess_paise,
        "is_sez": data.is_sez,
        "payment_account_id": data.payment_account_id,
        "duty_expense_account_id": data.duty_expense_account_id,
        "notes": data.notes,
        "is_deferred": data.is_deferred,
        "deferral_class": data.deferral_class,
        "returned_for_payment_on": data.returned_for_payment_on,
        "duty_due_on": data.duty_due_on,
        "tax_waiting_account_id": data.tax_waiting_account_id,
        "created_by": current_user.get("id"),
    }).execute().data or []
    row = rows[0] if rows else {}
    items = svc.replace_lines(db, current_user.get("firm_id") or "", data.client_id, row["id"], lines) if lines and row else []
    # AS-2 paragraph 6 — basic customs duty and the social welfare surcharge
    # are recoverable from nobody, so they belong in the cost of the goods.
    # This module has said so since it was written and could not act on it:
    # apportioning needs a basis, and migration 396 is that basis taken. Where
    # this Bill of Entry names a purchase bill, the non-creditable duty becomes
    # a landed cost on it (INV-05). Never raises — the input-credit half of
    # this document is the urgent one.
    _landed = landed_cost_service.carry_over_from_bill_of_entry(
        db, firm_id=current_user.get("firm_id") or "", row=row,
        actor_id=current_user.get("id"), lines=items)
    # The ROW as written, not the payload as sent — the two differ by every
    # defaulted column, and the audit log wants what is on the record.
    log_event(current_user.get("firm_id") or "", "bill_of_entry",
              row.get("id") or "", "create",
              actor_id=current_user.get("auth_user_id"),
              actor_email=current_user.get("email"), new_data={**row, "lines": items})
    return api_response(True, {**row, "lines": items, "landed_cost": _landed})


@router.patch("/{be_id}")
@audited("bill_of_entry", "update")
def update_bill_of_entry(
    be_id: str,
    data: BillOfEntryUpdateIn,
    client_id: str = Query(...),
    current_user: dict = Depends(rbac("accounting", "write")),
):
    """Correct a Bill of Entry that has not been posted.

    A POSTED one is refused: its journal is on the ledger and a posted entry
    cannot be rewritten in place (migration 251). The correction is a reversal.
    """
    assert_client_access(current_user, client_id)
    if _mock_enabled():
        return api_response(True, {"id": be_id, **patch_dict(data)})
    from core.supabase_client import get_service_supabase
    db = get_service_supabase()
    row = svc.get(db, current_user.get("firm_id"), be_id, client_id=client_id)
    if row.get("status") == "posted":
        raise HTTPException(
            status_code=409,
            detail="This Bill of Entry is posted. Its journal is on the ledger "
                   "and a posted entry cannot be rewritten — reverse it instead.")
    # Only the ids this request SENDS are asked: a field left out is what the row already holds (POST-A-338).
    named_row_ownership.vendor_is_the_clients(db, current_user.get("firm_id"), client_id, data.vendor_id)
    named_row_ownership.purchase_bill_is_the_clients(db, current_user.get("firm_id"), client_id, data.purchase_bill_id)
    # What was sent: a value, or an empty box where the field may be cleared (`CLEARABLE`). What was left out is what the row already holds.
    patch = patch_dict(data)
    patch.pop("lines", None)
    lines = [line.model_dump() for line in data.lines] if data.lines is not None else None
    if not patch and lines is None:
        return api_response(True, row)
    if lines is not None:
        svc.lines_name_the_bills_own_lines(db, patch.get("purchase_bill_id", row.get("purchase_bill_id")), lines)

    # WRITTEN AS A MERGE, not as the patch alone. A `.update(patch)` hides the
    # column names from the scan above; a literal dict of `patch.get(k)` would
    # send NULL for every field the CA did not touch and wipe them. `_merged`
    # falls back to what the row already holds, so every column is named AND
    # nothing is cleared by omission.
    def _merged(key: str):
        return patch[key] if key in patch else row.get(key)

    updated = (db.table("bills_of_entry")
               .update({
                   "be_number": _merged("be_number"),
                   "be_date": _merged("be_date"),
                   "port_code": _merged("port_code"),
                   "vendor_id": _merged("vendor_id"),
                   "purchase_bill_id": _merged("purchase_bill_id"),
                   "assessable_value_paise": _merged("assessable_value_paise"),
                   "basic_customs_duty_paise": _merged("basic_customs_duty_paise"),
                   "social_welfare_surcharge_paise": _merged("social_welfare_surcharge_paise"),
                   "other_duty_paise": _merged("other_duty_paise"),
                   "igst_paise": _merged("igst_paise"),
                   "cess_paise": _merged("cess_paise"),
                   "ineligible_igst_paise": _merged("ineligible_igst_paise"),
                   "ineligible_cess_paise": _merged("ineligible_cess_paise"),
                   "is_sez": _merged("is_sez"),
                   "payment_account_id": _merged("payment_account_id"),
                   "duty_expense_account_id": _merged("duty_expense_account_id"),
                   "notes": _merged("notes"),
                   "is_deferred": _merged("is_deferred"),
                   "deferral_class": _merged("deferral_class"),
                   "returned_for_payment_on": _merged("returned_for_payment_on"),
                   "duty_due_on": _merged("duty_due_on"),
                   "tax_waiting_account_id": _merged("tax_waiting_account_id"),
               })
               .eq("id", be_id).eq("firm_id", current_user.get("firm_id"))
               .eq("client_id", client_id)
               .execute().data) or []
    kept = updated[0] if updated else {**row, **patch}
    firm_id = current_user.get("firm_id") or ""
    items = (svc.replace_lines(db, firm_id, client_id, be_id, lines) if lines is not None
             else svc.lines_of(db, firm_id, client_id, [be_id]).get(be_id, []))
    # THE SAME CARRY-OVER THE CREATE PATH RUNS. A correction that raises the
    # basic customs duty raises what the goods cost, and a carry-over on the
    # create door only is one PATCH away from being none — the shape this
    # repository keeps having to undo, most recently on the attachment
    # validator (ACC-25). Restating is safe by construction: a charge already inside a
    # posted receipt journal is left exactly as it was, and so is every other of this document.
    landed_cost_service.carry_over_from_bill_of_entry(
        db, firm_id=firm_id, row=kept, actor_id=current_user.get("id"), lines=items)
    return api_response(True, {**kept, "lines": items})


@router.post("/{be_id}/post")
def post_bill_of_entry(
    be_id: str,
    client_id: str = Query(...),
    current_user: dict = Depends(rbac("accounting", "write")),
):
    """Post the assessment to the ledger.

    # CA REVIEW REQUIRED — the CA confirms the figures first.
    """
    assert_client_access(current_user, client_id)
    if _mock_enabled():
        return api_response(True, {"id": be_id, "status": "posted"})
    from core.supabase_client import get_service_supabase
    from services.audit_service import log_event
    row = svc.post(get_service_supabase(), current_user.get("firm_id"), be_id,
                   client_id=client_id, actor_id=current_user.get("id"))
    log_event(current_user.get("firm_id") or "", "bill_of_entry", be_id, "post",
              actor_id=current_user.get("auth_user_id"),
              actor_email=current_user.get("email"),
              new_data={"journal_entry_id": row.get("journal_entry_id")})
    return api_response(True, row)


@router.delete("/{be_id}")
def delete_bill_of_entry(
    be_id: str,
    client_id: str = Query(...),
    current_user: dict = Depends(rbac("accounting", "write")),
):
    """Withdraw a Bill of Entry entered in error. Soft delete, and refused once
    posted — the ledger entry behind it is immutable."""
    assert_client_access(current_user, client_id)
    if _mock_enabled():
        return api_response(True, {"id": be_id, "deleted": True})
    from core.supabase_client import get_service_supabase
    from services.audit_service import log_event
    db = get_service_supabase()
    row = svc.get(db, current_user.get("firm_id"), be_id, client_id=client_id)
    if row.get("status") == "posted":
        raise HTTPException(
            status_code=409,
            detail="This Bill of Entry is posted. Reverse its journal first — "
                   "deleting it would leave a credit on the return with nothing "
                   "in the ledger behind it.")
    from datetime import datetime, timezone
    db.table("bills_of_entry").update(
        {"deleted_at": datetime.now(timezone.utc).isoformat()}
    ).eq("id", be_id).eq("firm_id", current_user.get("firm_id")).eq("client_id", client_id).execute()
    # The duty it put on the supplier's bill goes with it, unless those goods were already received with it in their cost.
    landed_cost_service.withdraw_duty_charges(db, firm_id=current_user.get("firm_id") or "", client_id=client_id, be_id=be_id)
    log_event(current_user.get("firm_id") or "", "bill_of_entry", be_id, "delete",
              actor_id=current_user.get("auth_user_id"),
              actor_email=current_user.get("email"), old_data=row)
    return api_response(True, {"id": be_id, "deleted": True})


def _day(value: Optional[str]) -> Optional[date]:
    return date.fromisoformat(value) if value else None


@router.post("/{be_id}/duty-payment")
def record_deferred_duty_paid(
    be_id: str,
    data: DutyPaymentIn,
    client_id: str = Query(...),
    current_user: dict = Depends(rbac("accounting", "write")),
):
    """The day a deferred duty was paid (POST-B-198). It posts the payment, and the document's tax becomes credit on that day.

    # CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT
    """
    assert_client_access(current_user, client_id)
    if _mock_enabled():
        return api_response(True, {"id": be_id, "duty_paid_on": data.paid_on})
    from core.supabase_client import get_service_supabase
    from services.audit_service import log_event
    row = duty.pay(get_service_supabase(), current_user.get("firm_id") or "", be_id, client_id=client_id, paid_on=date.fromisoformat(data.paid_on),
                   paid_from_account_id=data.paid_from_account_id, interest_paise=data.interest_paise, interest_account_id=data.interest_account_id,
                   reference=(data.reference or "").strip() or None, actor_id=current_user.get("id"))
    log_event(current_user.get("firm_id") or "", "bill_of_entry", be_id, "duty_paid", actor_id=current_user.get("auth_user_id"),
              actor_email=current_user.get("email"), new_data=data.model_dump())
    return api_response(True, row)


@router.post("/{be_id}/refunds")
def record_duty_refund_claim(
    be_id: str,
    data: DutyRefundIn,
    client_id: str = Query(...),
    current_user: dict = Depends(rbac("accounting", "write")),
):
    """A refund of duty claimed from Customs under s.27. The claim is made on ICEGATE or at the customs house; it is recorded here.

    # CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT
    """
    assert_client_access(current_user, client_id)
    if _mock_enabled():
        return api_response(True, {"id": "mock-refund", **data.model_dump()})
    from core.supabase_client import get_service_supabase
    from services.audit_service import log_event
    kept = duty.claim_refund(get_service_supabase(), current_user.get("firm_id") or "", be_id, client_id=client_id, applied_on=date.fromisoformat(data.applied_on),
                      amount_paise=data.amount_paise, basis=data.basis, basis_date=_day(data.basis_date), reason=data.reason.strip(), passed_on=data.passed_on,
                      reference=(data.reference or "").strip() or None, actor_id=current_user.get("id"))
    log_event(current_user.get("firm_id") or "", "customs_duty_refund", str(kept.get("id") or ""), "create", actor_id=current_user.get("auth_user_id"),
              actor_email=current_user.get("email"), new_data=kept)
    return api_response(True, kept)


@router.post("/{be_id}/refunds/{refund_id}/outcome")
def record_duty_refund_outcome(
    be_id: str,
    refund_id: str,
    data: DutyRefundOutcomeIn,
    client_id: str = Query(...),
    current_user: dict = Depends(rbac("accounting", "write")),
):
    """How a claim ended: money received (posted on that day), money credited to the Fund, or neither.

    # CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT
    """
    assert_client_access(current_user, client_id)
    if _mock_enabled():
        return api_response(True, {"id": refund_id, **data.model_dump()})
    from core.supabase_client import get_service_supabase
    from services.audit_service import log_event
    kept = duty.decide(get_service_supabase(), current_user.get("firm_id") or "", be_id, refund_id, client_id=client_id,
                       decided_on=date.fromisoformat(data.decided_on), received_on=_day(data.received_on), received_paise=data.received_paise,
                       to_the_fund_paise=data.to_the_fund_paise, interest_paise=data.interest_paise, received_in_account_id=data.received_in_account_id,
                       credit_account_id=data.credit_account_id, interest_account_id=data.interest_account_id, actor_id=current_user.get("id"))
    log_event(current_user.get("firm_id") or "", "customs_duty_refund", refund_id, "outcome", actor_id=current_user.get("auth_user_id"),
              actor_email=current_user.get("email"), new_data=kept)
    return api_response(True, kept)


@router.delete("/{be_id}/refunds/{refund_id}")
def withdraw_duty_refund_claim(
    be_id: str,
    refund_id: str,
    client_id: str = Query(...),
    current_user: dict = Depends(rbac("accounting", "write")),
):
    """Take off a claim recorded in error, while Customs has not decided it."""
    assert_client_access(current_user, client_id)
    if _mock_enabled():
        return api_response(True, {"id": refund_id, "deleted": True})
    from core.supabase_client import get_service_supabase
    from services.audit_service import log_event
    gone = duty.withdraw_claim(get_service_supabase(), current_user.get("firm_id") or "", be_id, refund_id, client_id=client_id)
    log_event(current_user.get("firm_id") or "", "customs_duty_refund", refund_id, "delete", actor_id=current_user.get("auth_user_id"),
              actor_email=current_user.get("email"), old_data=gone)
    return api_response(True, {"id": refund_id, "deleted": True})

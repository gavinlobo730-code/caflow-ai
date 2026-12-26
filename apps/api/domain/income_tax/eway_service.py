"""
E-Way Bill Integration Layer — CGST Act Section 68, Rule 138.
E-Way Bill required for goods movement exceeding ₹50,000 in value.

# CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT to NIC/GST portal
"""
from __future__ import annotations

import logging
import os
from abc import ABC, abstractmethod
from datetime import datetime, timezone
from uuid import uuid4
from core import db_provider

_logger = logging.getLogger("caflow.eway_bill")
_USE_MOCK = not os.environ.get("SUPABASE_URL")

_MOCK_RECORDS: dict[str, dict] = {}


class EWayBillProvider(ABC):
    @abstractmethod
    def generate(self, data: dict) -> dict: ...

    @abstractmethod
    def extend_validity(self, ewb_number: str, data: dict) -> dict: ...

    @abstractmethod
    def cancel(self, ewb_number: str, reason: str) -> dict: ...

    @abstractmethod
    def get_status(self, ewb_number: str) -> dict: ...


class ManualEWayProvider(EWayBillProvider):
    """CA generates on government portal and records here."""

    def generate(self, data: dict) -> dict:
        return {"ewb_number": None, "ewb_date": None, "ewb_valid_upto": None}

    def extend_validity(self, ewb_number: str, data: dict) -> dict:
        return {"ewb_valid_upto": None}

    def cancel(self, ewb_number: str, reason: str) -> dict:
        return {"status": "cancelled"}

    def get_status(self, ewb_number: str) -> dict:
        return {"status": "unknown"}


_supabase = db_provider.request_db

# A WRITE TO `eway_bill_records` IS MADE WITH THE PRIVILEGED CLIENT (POST-A-394), NAMING THE FIRM, and a read is made with the caller's own. The routes ask the caller's tier and the client
# (`assert_client_access`), whether the invoice is the client's (`named_row_ownership`) and, for a row-addressed route, the row's client (`_assert_ewb_scope`) BEFORE they call this module,
# which is what lets the signed-in role's write grant be taken away (migration 583). The record is labelled with the person of the request (`privileged_for`), so the audit trigger still names
# who made it.
def _writer():
    return db_provider.privileged_for(_supabase())


#: What migration 919 added: the transport document, why goods on a challan move, and a place that is neither party's own address.
MOVEMENT_COLUMNS = ("transport_doc_no", "transport_doc_date", "sub_supply_type", "sub_supply_desc", "dispatch_address", "dispatch_place", "dispatch_pincode",
                    "ship_to_address", "ship_to_place", "ship_to_pincode")


def create_eway_bill(
    firm_id: str,
    client_id: str,
    invoice_number: str,
    dispatch_from: str,
    ship_to: str,
    goods_description: str,
    taxable_value_paise: int,
    created_by: str,
    sales_invoice_id: str | None = None,
    hsn_code: str | None = None,
    vehicle_number: str | None = None,
    vehicle_type: str | None = None,
    transport_mode: str | None = None,
    distance_km: int | None = None,
    transporter_id: str | None = None,
    transporter_name: str | None = None,
    provider: str = "manual",
    delivery_challan_id: str | None = None,
    movement: dict | None = None,
) -> dict:
    """Create E-Way Bill record in draft state, naming a sales invoice or the delivery challan the goods move on (migration 860). `movement` is what the
    portal's bulk upload asks for beside the rest (`MOVEMENT_COLUMNS`, migration 919), and only what was given is written."""
    said = {k: v for k, v in (movement or {}).items() if k in MOVEMENT_COLUMNS and v is not None}
    if _USE_MOCK:
        row = {
            "id": str(uuid4()),
            "firm_id": firm_id,
            "client_id": client_id,
            "sales_invoice_id": sales_invoice_id,
            "delivery_challan_id": delivery_challan_id,
            "invoice_number": invoice_number,
            "ewb_number": None,
            "ewb_date": None,
            "ewb_valid_upto": None,
            "vehicle_number": vehicle_number,
            "vehicle_type": vehicle_type,
            "transport_mode": transport_mode,
            "distance_km": distance_km,
            "transporter_id": transporter_id,
            "transporter_name": transporter_name,
            "dispatch_from": dispatch_from,
            "ship_to": ship_to,
            "hsn_code": hsn_code,
            "goods_description": goods_description,
            "taxable_value_paise": taxable_value_paise,
            "status": "draft",
            "provider": provider,
            "ca_review_required": True,
            "created_by": created_by,
            "created_at": datetime.now(timezone.utc).isoformat(),
            **said,
        }
        _MOCK_RECORDS[row["id"]] = row
        return row

    sb = _writer()
    row = {
        "firm_id": firm_id,
        "client_id": client_id,
        "sales_invoice_id": sales_invoice_id,
        "invoice_number": invoice_number,
        "vehicle_number": vehicle_number,
        "vehicle_type": vehicle_type,
        "transport_mode": transport_mode,
        "distance_km": distance_km,
        "transporter_id": transporter_id,
        "transporter_name": transporter_name,
        "dispatch_from": dispatch_from,
        "ship_to": ship_to,
        "hsn_code": hsn_code,
        "goods_description": goods_description,
        "taxable_value_paise": taxable_value_paise,
        "status": "draft",
        "provider": provider,
        "ca_review_required": True,
        "created_by": created_by,
        **said,
    }
    if delivery_challan_id:
        row["delivery_challan_id"] = delivery_challan_id
    res = sb.table("eway_bill_records").insert(row).execute()
    return res.data[0] if res.data else row


def complete_draft(firm_id: str, record_id: str, changes: dict) -> dict | None:
    """What a draft says of the movement, corrected or completed. None where it is no longer a draft: a bill the portal has numbered is what the portal
    holds, and its particulars are changed there. The row's own status decides, so a number recorded in the meantime is not written over."""
    update = {**changes, "updated_at": datetime.now(timezone.utc).isoformat()}
    if _USE_MOCK:
        record = _MOCK_RECORDS.get(record_id)
        if record is None or record.get("firm_id") != firm_id or record.get("status") != "draft":
            return None
        record.update(update)
        return record
    res = _writer().table("eway_bill_records").update(update).eq("id", record_id).eq("firm_id", firm_id).eq("status", "draft").execute()
    return res.data[0] if res.data else None


def record_ewb_generated(
    firm_id: str,
    record_id: str,
    ewb_number: str,
    ewb_date: str,
    ewb_valid_upto: str,
    provider_response: dict | None = None,
) -> dict:
    """
    Record E-Way Bill generated by CA on government portal.
    # CA REVIEW REQUIRED — EWB must be generated by CA on NIC portal
    """
    update = {
        "ewb_number": ewb_number,
        "ewb_date": ewb_date,
        "ewb_valid_upto": ewb_valid_upto,
        "status": "generated",
        "provider_response": provider_response or {},
        "updated_at": datetime.now(timezone.utc).isoformat(),
    }
    if _USE_MOCK:
        if record_id in _MOCK_RECORDS:
            _MOCK_RECORDS[record_id].update(update)
        return _MOCK_RECORDS.get(record_id, {})

    sb = _writer()
    res = sb.table("eway_bill_records").update(update).eq("id", record_id).eq(
        "firm_id", firm_id
    ).execute()
    return res.data[0] if res.data else {}


def record_ewb_extended(
    firm_id: str,
    record_id: str,
    new_valid_upto: str,
    extension_reason: str,
) -> dict:
    update = {
        "ewb_valid_upto": new_valid_upto,
        "extension_reason": extension_reason,
        "status": "extended",
        "updated_at": datetime.now(timezone.utc).isoformat(),
    }
    if _USE_MOCK:
        if record_id in _MOCK_RECORDS:
            _MOCK_RECORDS[record_id].update(update)
        return _MOCK_RECORDS.get(record_id, {})

    sb = _writer()
    res = sb.table("eway_bill_records").update(update).eq("id", record_id).eq(
        "firm_id", firm_id
    ).execute()
    return res.data[0] if res.data else {}


def record_ewb_cancelled(
    firm_id: str,
    record_id: str,
    cancellation_reason: str,
) -> dict:
    update = {
        "status": "cancelled",
        "cancellation_reason": cancellation_reason,
        "updated_at": datetime.now(timezone.utc).isoformat(),
    }
    if _USE_MOCK:
        if record_id in _MOCK_RECORDS:
            _MOCK_RECORDS[record_id].update(update)
        return _MOCK_RECORDS.get(record_id, {})

    sb = _writer()
    res = sb.table("eway_bill_records").update(update).eq("id", record_id).eq(
        "firm_id", firm_id
    ).execute()
    return res.data[0] if res.data else {}


def list_eway_bills(
    firm_id: str,
    client_id: str,
    status: str | None = None,
    sales_invoice_id: str | None = None,
    limit: int | None = None,
    delivery_challan_id: str | None = None,
) -> list[dict]:
    """The client's e-way bill records, newest first, optionally those of one invoice (POST-A-263) and at most `limit`
    rows. An invoice may carry several (a second consignment, a new vehicle), so this lists them all and nothing here
    treats a second as a duplicate."""
    if _USE_MOCK:
        records = [r for r in _MOCK_RECORDS.values()
                   if r["firm_id"] == firm_id and r["client_id"] == client_id]
        if status:
            records = [r for r in records if r["status"] == status]
        if sales_invoice_id:
            records = [r for r in records if r.get("sales_invoice_id") == sales_invoice_id]
        if delivery_challan_id:
            records = [r for r in records if r.get("delivery_challan_id") == delivery_challan_id]
        records.sort(key=lambda r: (str(r.get("created_at") or ""), str(r.get("id"))), reverse=True)
        return records[:limit] if limit else records

    sb = _supabase()
    q = sb.table("eway_bill_records").select("*").eq("firm_id", firm_id).eq("client_id", client_id)
    if status:
        q = q.eq("status", status)
    if sales_invoice_id:
        q = q.eq("sales_invoice_id", sales_invoice_id)
    if delivery_challan_id:
        q = q.eq("delivery_challan_id", delivery_challan_id)
    q = q.order("created_at", desc=True).order("id", desc=True)
    if limit:
        q = q.limit(limit)
    return q.execute().data or []


def live_eway_bills(firm_id: str, client_ids=None) -> list[dict]:
    """Every GENERATED, uncancelled record across the firm, or a set of clients.

    The expiring-bills panel is firm-wide (the deadlines screen is), so unlike
    `list_eway_bills` this takes no single client — `client_ids` is the
    caller's own assignment scope from `core.authz.effective_client_ids`, where
    None means firm-wide and an EMPTY SET means nothing rather than "no
    filter". Getting that backwards is a cross-client read, which is why the
    empty case is written out rather than left to a falsy test.

    Bounded by construction: a live e-way bill covers a consignment in transit,
    so the population is what is on the road, not the history. Cancelled and
    never-generated rows are dropped here rather than in the domain rule so the
    read itself stays small.
    """
    if client_ids is not None and len(client_ids) == 0:
        return []

    if _USE_MOCK:
        rows = [r for r in _MOCK_RECORDS.values() if r["firm_id"] == firm_id]
        if client_ids is not None:
            rows = [r for r in rows if r.get("client_id") in client_ids]
        return [r for r in rows
                if (r.get("ewb_number") or "").strip()
                and (r.get("status") or "").lower() != "cancelled"]

    sb = _supabase()
    q = (sb.table("eway_bill_records")
         .select("id, client_id, invoice_number, ewb_number, ewb_date, "
                 "ewb_valid_upto, status, distance_km, vehicle_type, transport_mode")
         .eq("firm_id", firm_id)
         .neq("status", "cancelled")
         .not_.is_("ewb_number", "null"))
    if client_ids is not None:
        q = q.in_("client_id", list(client_ids))
    return q.order("ewb_valid_upto", desc=False).execute().data or []


def get_eway_bill(firm_id: str, record_id: str) -> dict | None:
    """Firm-scoped lookup by id — the resolve half of a resolve-then-assert
    guard. record_ewb_generated/extend/cancel are all row-addressed by
    record_id with no client_id in the request at all, so the caller's
    client-assignment scope can only be checked after loading the record's
    own client_id via this."""
    if _USE_MOCK:
        rec = _MOCK_RECORDS.get(record_id)
        return rec if rec and rec.get("firm_id") == firm_id else None

    sb = _supabase()
    res = sb.table("eway_bill_records").select("*").eq("id", record_id).eq("firm_id", firm_id).limit(1).execute()
    return res.data[0] if res.data else None

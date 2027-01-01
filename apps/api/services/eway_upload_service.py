"""A client's own e-way bill records, read for the e-way bill portal's two bulk files (POST-B-116).

`domain/gst/eway_upload_file` is the shape and the rules. This reads what each DRAFT record says of the movement, and the invoice or challan it names for the
rest, under the firm and the client the route proved. It answers the files, each for one GSTIN of the client, and every record asked for that is not in one,
with what to complete.

IT RECORDS NOTHING. A file that was made was not necessarily loaded: the number is an e-way bill's only once the portal gave it and somebody recorded it.

# CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT: the file is loaded on the portal under the client's login. Nothing here reaches it.
"""
from __future__ import annotations

import re
from collections import defaultdict
from dataclasses import dataclass
from typing import Optional

from core.db_paging import fetch_all_in
from core.ist_clock import ist_date_of
from domain.accounting import opening_documents
from domain.currency.lines_in_rupees import in_rupees
from domain.gst import delivery_challan as challans
from domain.gst import eway_upload_file as rule, supply_document, treatment
from domain.day_text import day_text
from domain.gst import registrations as reg
from services.gst_return_service import _SALES_POSTED
from services.irp_upload_service import _by_id, _Client, _customers, _grouped, _invoice_rows, _party

MAX_RECORDS = 500

NOT_FOUND = "It was not found for this client."
HAS_A_NUMBER = "Its number is recorded already."
CANCELLED = "It is cancelled."
NO_DOCUMENT = "It names no invoice and no challan, so there is nothing to read its goods from."
NOT_ISSUED = "The invoice is not issued."
CARRIED_OVER = "The invoice was carried over from the books before this product, and its lines are not here."
CHALLAN_CANCELLED = "The delivery challan is cancelled, so no goods move on it."

NOT_ON_THE_ROAD = "It has no number recorded, so the portal has no bill to change."
LAPSED = "Its validity ended on {day}. The portal changes the vehicle only while a bill is valid: extend it there first."
WITH_THE_TRANSPORTER = "It was assigned to the transporter {who}, and then only the transporter may change the vehicle."

#: The challan's own reasons that ARE one of the portal's. Any other is the CA's to say, because the portal's list is not Rule 55's.
_SUB_TYPE = {challans.REASON_JOB_WORK: rule.JOB_WORK, challans.REASON_SKD_CKD_OR_LOTS: rule.LOTS}


@dataclass
class _Read:
    record: dict
    bill: Optional[rule.Bill] = None
    party: Optional[str] = None
    problem: Optional[str] = None


def _records(db, firm_id: str, client_id: str, ids: list[str]) -> dict[str, dict]:
    return _by_id(fetch_all_in(
        lambda: db.table("eway_bill_records").select(
            "id, client_id, sales_invoice_id, delivery_challan_id, invoice_number, status, ewb_number, ewb_valid_upto, vehicle_number, vehicle_type, "
            "transport_mode, distance_km, transporter_id, transporter_name, transport_doc_no, transport_doc_date, sub_supply_type, sub_supply_desc, "
            "dispatch_from, dispatch_address, dispatch_place, dispatch_pincode, ship_to, ship_to_address, ship_to_place, ship_to_pincode")
        .eq("firm_id", firm_id).eq("client_id", client_id), "id", ids, key="id", label="eway_upload.records"))


def _place(record: dict, side: str, state: str) -> rule.Place:
    typed = str(record.get(state) or "").strip()
    return rule.Place(rule.state_of(typed) or typed or None, record.get(f"{side}_address"), record.get(f"{side}_place"), record.get(f"{side}_pincode"))


def _movement(record: dict, document: dict) -> dict:
    """What the record says of the movement, and the challan's own vehicle and transporter where the record names none."""
    return {
        "dispatch": _place(record, "dispatch", "dispatch_from"), "ship_to": _place(record, "ship_to", "ship_to"),
        "transport": rule.Transport(
            mode=record.get("transport_mode"), vehicle_type=record.get("vehicle_type"), vehicle_number=record.get("vehicle_number") or document.get("vehicle_no"),
            distance_km=record.get("distance_km"), transporter_id=record.get("transporter_id") or document.get("transporter_id"),
            transporter_name=record.get("transporter_name") or document.get("transporter_name"), document_no=record.get("transport_doc_no"),
            document_date=str(record.get("transport_doc_date") or "")[:10] or None),
        "sub_type_words": record.get("sub_supply_desc"),
    }


def _goods(line: dict, *, rate_bps: int) -> rule.Goods:
    return rule.Goods(
        description=line.get("description"), hsn=line.get("hsn_sac"), quantity=line.get("quantity"), unit=line.get("unit"),
        taxable_paise=int(line.get("taxable_amount_paise") or 0), rate_bps=rate_bps, igst_paise=int(line.get("igst_paise") or 0),
        cgst_paise=int(line.get("cgst_paise") or 0), sgst_paise=int(line.get("sgst_paise") or 0),
        cess_paise=int(line.get("cess_paise") or line.get("line_cess_paise") or 0), cess_rate_bps=int(line.get("cess_rate_bps") or 0),
        cess_specific_paise_per_unit=int(line.get("cess_specific_paise_per_unit") or 0), is_service=line.get("is_service"))


def _on_invoices(db, firm_id: str, client_id: str, reads: list[_Read], client: _Client) -> None:
    ids = {str(r.record["sales_invoice_id"]) for r in reads}
    invoices = {str(r["id"]): r for r in _invoice_rows(db, firm_id, client_id, ids) if not r.get("deleted_at")} if ids else {}
    lines = _grouped(fetch_all_in(lambda: db.table("client_sales_invoice_lines").select("*"), "sales_invoice_id", list(invoices), key="id",
                                  label="eway_upload.invoice_lines"), "sales_invoice_id") if invoices else {}
    customers = _customers(db, firm_id, invoices.values()) if invoices else {}
    for read in reads:
        row = invoices.get(str(read.record["sales_invoice_id"]))
        if row is None or row.get("status") not in _SALES_POSTED:
            read.problem = NOT_FOUND if row is None else NOT_ISSUED
            continue
        if opening_documents.carried_over(row):
            read.problem = CARRIED_OVER
            continue
        ours, kind = client.registration(row.get("registration_gstin"))
        supply = treatment.treatment_for_invoice(supply_type=row.get("supply_type"), invoice_type=row.get("invoice_type"), igst_paise=int(row.get("igst_paise") or 0))
        party = _party(customers.get(str(row.get("customer_id"))))
        read.party = party.name
        read.bill = rule.Bill(
            document_type=rule.BILL_OF_SUPPLY if kind == reg.COMPOSITION or supply_document.is_exempt_supply(row) else rule.TAX_INVOICE, number=row.get("invoice_no"),
            date=str(row.get("invoice_date") or "")[:10], client=ours, party=party, total_paise=int(row.get("total_paise") or 0) - int(row.get("tcs_paise") or 0),
            goods=[_goods(ln, rate_bps=int(ln.get("gst_rate_bps") or 0)) for ln in in_rupees(row, lines.get(str(row["id"]), []))],
            export=supply in (treatment.EXPORT_WITH_PAYMENT, treatment.EXPORT_WITHOUT_PAYMENT),
            sez=kind in (reg.SEZ_UNIT, reg.SEZ_DEVELOPER) or supply in (treatment.SEZ_WITH_PAYMENT, treatment.SEZ_WITHOUT_PAYMENT),
            **_movement(read.record, {}))


def _consignee(challan: dict, master: dict) -> rule.Party:
    """Whom the challan is made out to. Its own words come first, and the master's town and pincode are taken only with the master's own address: a site
    typed on the challan is another place, whose pincode nobody has recorded."""
    known = _party(master)
    folded = [re.sub(r"\W+", "", str(v or "")).casefold() for v in (challan.get("consignee_address"), known.address)]
    same = not folded[0] or folded[0] == folded[1]
    gstin = str(challan.get("consignee_gstin") or "").strip().upper() or known.gstin
    state = (gstin or "")[:2] or (known.state_code if same else challan.get("place_of_supply")) or known.state_code
    return rule.Party(name=challan.get("consignee_name") or known.name, gstin=gstin, address=challan.get("consignee_address") or known.address,
                      place=known.place if same else None, pincode=known.pincode if same else None, state_code=state)


def _on_challans(db, firm_id: str, client_id: str, reads: list[_Read], client: _Client) -> None:
    ids = [str(r.record["delivery_challan_id"]) for r in reads]
    rows = _by_id(fetch_all_in(
        lambda: db.table("delivery_challans").select(
            "id, document_no, document_date, status, reason, customer_id, vendor_id, consignee_name, consignee_gstin, consignee_address, place_of_supply, "
            "vehicle_no, transporter_id, transporter_name, total_paise").eq("firm_id", firm_id).eq("client_id", client_id),
        "id", ids, key="id", label="eway_upload.challans")) if ids else {}
    lines = _grouped(fetch_all_in(lambda: db.table("delivery_challan_lines").select("*").eq("firm_id", firm_id), "challan_id", list(rows), key="id",
                                  label="eway_upload.challan_lines"), "challan_id") if rows else {}
    customers = _customers(db, firm_id, rows.values()) if rows else {}
    vendors = _by_id(fetch_all_in(lambda: db.table("vendors").select("id, name, gstin, address, city, pincode, state_code").eq("firm_id", firm_id), "id",
                                  {str(r["vendor_id"]) for r in rows.values() if r.get("vendor_id")}, key="id", label="eway_upload.vendors")) if rows else {}
    for read in reads:
        row = rows.get(str(read.record["delivery_challan_id"]))
        if row is None or row.get("status") == challans.STATUS_CANCELLED:
            read.problem = NOT_FOUND if row is None else CHALLAN_CANCELLED
            continue
        party = _consignee(row, customers.get(str(row.get("customer_id"))) or vendors.get(str(row.get("vendor_id"))) or {})
        ours, kind = client.registration(None)
        read.party = party.name
        read.bill = rule.Bill(
            document_type=rule.DELIVERY_CHALLAN, number=row.get("document_no"), date=str(row.get("document_date") or "")[:10], client=ours, party=party,
            goods=[_goods(ln, rate_bps=0) for ln in sorted(lines.get(str(row["id"]), []), key=lambda ln: ln.get("line_order") or 0)],
            total_paise=int(row.get("total_paise") or 0), sez=kind in (reg.SEZ_UNIT, reg.SEZ_DEVELOPER),
            sub_type=read.record.get("sub_supply_type") or _SUB_TYPE.get(row.get("reason")), **_movement(read.record, row))


def _answer(record: dict, record_id: str, why: list[str], party: Optional[str]) -> dict:
    return {"id": record_id, "number": record.get("invoice_number"), "ewb_number": record.get("ewb_number"), "party": party, "ready": not why, "problems": why}


def make(db, firm_id: str, client_id: str, record_ids: list[str], *, today: str) -> dict:
    """The generation files for the records asked for, and every record with whether it is in one."""
    asked = list(dict.fromkeys(record_ids))
    found, client = _records(db, firm_id, client_id, asked), _Client(db, firm_id, client_id)
    reads = {one: _Read(found.get(one, {})) for one in asked}
    for one, read in reads.items():
        status = read.record.get("status")
        read.problem = (NOT_FOUND if one not in found else CANCELLED if status == "cancelled" else HAS_A_NUMBER if status != "draft"
                        else None if read.record.get("sales_invoice_id") or read.record.get("delivery_challan_id") else NO_DOCUMENT)
    open_reads = [r for r in reads.values() if r.problem is None]
    _on_invoices(db, firm_id, client_id, [r for r in open_reads if r.record.get("sales_invoice_id")], client)
    _on_challans(db, firm_id, client_id, [r for r in open_reads if not r.record.get("sales_invoice_id")], client)

    said, ready = [], defaultdict(list)
    for one, read in reads.items():
        why = [read.problem] if read.problem else rule.problems(read.bill, today) if read.bill is not None else [NOT_FOUND]
        said.append(_answer(read.record, one, why, read.party))
        if not why and read.bill is not None:
            ready[read.bill.client.gstin].append(read.bill)
    files = [{"name": f"eway-bills-{gstin}-{today}.json", "gstin": gstin, "documents": len(bills), "content": rule.generation_file(bills, today)}
             for gstin, bills in sorted(ready.items())]
    return {"documents": said, "files": files, "ready": sum(d["ready"] for d in said), "left_out": sum(not d["ready"] for d in said),
            "not_proven": rule.NOT_PROVEN}


def _vehicle_problem(record: dict, ours: str, today: str) -> Optional[str]:
    """Why the portal would not let this client change this bill's vehicle (its validations 1 to 3)."""
    if record.get("status") == "cancelled":
        return CANCELLED
    if not str(record.get("ewb_number") or "").strip():
        return NOT_ON_THE_ROAD
    ends = ist_date_of(record.get("ewb_valid_upto"))
    if ends is not None and ends.isoformat() < today:
        return LAPSED.format(day=day_text(ends.isoformat()))
    if str(record.get("transporter_id") or "").strip().upper() not in ("", ours):
        return WITH_THE_TRANSPORTER.format(who=record.get("transporter_name") or record.get("transporter_id"))
    return rule.bill_number_problem(record.get("ewb_number"))


def make_vehicle_file(db, firm_id: str, client_id: str, record_ids: list[str], change: rule.VehicleChange, *, today: str) -> dict:
    """The vehicle-update files that put the bills asked for on one vehicle, and every bill with whether it is in one."""
    asked = list(dict.fromkeys(record_ids))
    found, client = _records(db, firm_id, client_id, asked), _Client(db, firm_id, client_id)
    invoices = {str(r["id"]): r for r in _invoice_rows(db, firm_id, client_id, {str(r["sales_invoice_id"]) for r in found.values() if r.get("sales_invoice_id")})}
    said, ready = [], defaultdict(list)
    for one in asked:
        record = found.get(one, {})
        ours = client.registration((invoices.get(str(record.get("sales_invoice_id"))) or {}).get("registration_gstin"))[0].gstin or ""
        why = _vehicle_problem(record, ours, today) if record else NOT_FOUND
        said.append(_answer(record, one, [why] if why else [], None))
        if not why:
            ready[ours].append(str(record["ewb_number"]).strip())
    files = [{"name": f"eway-vehicle-{gstin}-{today}.json", "gstin": gstin, "documents": len(numbers), "content": rule.vehicle_file(gstin, numbers, change, today)}
             for gstin, numbers in sorted(ready.items())]
    return {"documents": said, "files": files, "ready": sum(d["ready"] for d in said), "left_out": sum(not d["ready"] for d in said),
            "not_proven": rule.NOT_PROVEN}

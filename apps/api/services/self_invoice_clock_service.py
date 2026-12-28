"""Which reverse-charge bills still need the client's own invoice, and how long is left (POST-B-109).

Who owes one is `domain/gst/rcm_documents.self_invoice_due` (CGST Act section 31(3)(f)) and how long there is is `domain/gst/self_invoice_clock` (Rule 47A);
this reads the bills, the suppliers, the receipt notes and the invoices already issued. It lists and it moves nothing.
"""
from __future__ import annotations

from collections import Counter
from datetime import date
from typing import Any, Optional

from core.db_paging import fetch_all, fetch_all_in
from core.ist_clock import ist_today
from domain.accounting import opening_documents
from domain.day_text import day_text
from domain.gst import rcm_documents as rd
from domain.gst import self_invoice_clock as rule
from domain.purchases import supplier_date
from services import rcm_timing_service
from services.bill_payments import iso_day

RESTS_ON_IT = "The credit of this tax rests on the client's own invoice (CGST Rule 36(1)(b)), and it is dated the day it is issued."
_HEADS = ("cgst", "sgst", "igst", "cess")


def _suppliers(db: Any, firm_id: str, client_id: str, bills: list[dict]) -> dict[str, dict]:
    ids = sorted({str(b["vendor_id"]) for b in bills if b.get("vendor_id")})
    return {str(v["id"]): v for v in fetch_all_in(
        lambda: db.table("vendors").select("id, name, gstin, gst_registration_status, gst_registration_ended_on").eq("firm_id", firm_id).eq("client_id", client_id), "id", ids, label="self_invoice.suppliers")}


def _issued(db: Any, firm_id: str, client_id: str, bill_ids: list[str]) -> set[str]:
    return {str(d.get("purchase_bill_id")) for d in fetch_all_in(
        lambda: db.table("rcm_documents").select("id, purchase_bill_id, deleted_at").eq("firm_id", firm_id).eq("client_id", client_id)
        .eq("kind", rd.KIND_SELF_INVOICE), "purchase_bill_id", bill_ids, label="self_invoice.issued") if not d.get("deleted_at")}


def _tax(bill: dict) -> int:
    return sum(int(bill.get(f"{h}_paise") or 0) for h in _HEADS)


def clock_of(bill: dict, received: Optional[date], on: date) -> Optional[rule.Clock]:
    day = received or iso_day(supplier_date.document_day(bill))
    return rule.clock(day, rule.RECEIPT_NOTE if received else rule.BILL_DATE, on) if day else None


def _named(bill: dict, vendor: dict) -> dict:
    return {"bill_id": str(bill.get("id")), "bill_no": str(bill.get("bill_no") or bill.get("our_reference") or ""), "vendor_id": bill.get("vendor_id"),
            "supplier": vendor.get("name") or "", "bill_date": supplier_date.document_day(bill), "tax_paise": _tax(bill)}


def of_bills(db: Any, firm_id: str, client_id: str, bills: list[dict]) -> dict:
    """{"to_issue": one row a bill, the least time first, "not_decided": one row a supplier whose registration nobody has recorded}."""
    asked = [b for b in bills if b.get("is_reverse_charge") and b.get("id")]
    if not asked:
        return {"to_issue": [], "not_decided": []}
    issued = _issued(db, firm_id, client_id, [str(b["id"]) for b in asked])
    asked = [b for b in asked if str(b["id"]) not in issued]
    suppliers = _suppliers(db, firm_id, client_id, asked)
    receipts = rcm_timing_service.first_receipts(db, firm_id, client_id, asked)
    today = ist_today()
    to_issue: list[dict] = []
    not_decided: dict[str, dict] = {}
    for bill in asked:
        vendor = suppliers.get(str(bill.get("vendor_id"))) or {}
        received = receipts.get(str(bill["id"]))
        decision = rd.self_invoice_due(bill, vendor, received)
        if decision.undecided:
            held = not_decided.setdefault(str(bill.get("vendor_id")), {
                "vendor_id": bill.get("vendor_id"), "supplier": vendor.get("name") or "", "bills": 0, "tax_paise": 0, "why": " ".join(decision.gaps)})
            held["bills"] += 1
            held["tax_paise"] += _tax(bill)
        clock = clock_of(bill, received, today) if decision.due else None
        if clock:
            to_issue.append({**_named(bill, vendor), **rule.as_dict(clock, issued=False)})
    to_issue.sort(key=lambda r: (r["last_day"] or r["received_on"], r["bill_no"]))
    return {"to_issue": to_issue, "not_decided": sorted(not_decided.values(), key=lambda r: (r["supplier"], str(r["vendor_id"])))}


def for_client(db: Any, firm_id: str, client_id: str) -> dict:
    """Every live reverse-charge bill of the client without the invoice it needs. One carried over at the takeover was invoiced from the old books."""
    bills = opening_documents.without_carried_over(fetch_all(
        lambda: db.table("purchase_bills").select("*").eq("firm_id", firm_id).eq("client_id", client_id).eq("is_reverse_charge", True)
        .in_("status", list(rcm_timing_service.LIVE_BILLS)), label="self_invoice.bills"))
    found = of_bills(db, firm_id, client_id, bills)
    return {**found, "counts": dict(Counter(r["state"] for r in found["to_issue"])), "as_of": ist_today().isoformat(), "rests_on_it": RESTS_ON_IT}


def _after_the_registration_ended(db: Any, firm_id: str, client_id: str, bills: list[dict]) -> list[dict]:
    """Bills that charge GST and are dated on or after the day their supplier's registration ended. Section 32(1): a person who is not registered shall not
    collect tax; section 16(2)(a): the credit needs a tax invoice from a registered supplier."""
    charging = [b for b in bills if not b.get("is_reverse_charge") and _tax(b) > 0]
    if not charging:
        return []
    ended = {str(v["id"]): v for v in fetch_all(
        lambda: db.table("vendors").select("id, name, gstin, gst_registration_status, gst_registration_ended_on").eq("firm_id", firm_id).eq("client_id", client_id).not_.is_("gst_registration_ended_on", "null"),
        label="self_invoice.ended")}
    rows = []
    for bill in charging:
        vendor = ended.get(str(bill.get("vendor_id")))
        if vendor and rd.registration_of(vendor, iso_day(supplier_date.document_day(bill)))[0] == rd.UNREGISTERED:
            rows.append({**_named(bill, vendor), "ended_on": str(vendor["gst_registration_ended_on"])[:10],
                         "why": f"The supplier's registration ended on {day_text(vendor['gst_registration_ended_on'])}. From that day they may not collect GST "
                                "(CGST Act section 32(1)), and the credit needs a tax invoice from a registered supplier (section 16(2)(a))."})
    return sorted(rows, key=lambda r: (r["bill_date"], r["bill_no"]))


def behind_the_credit(db: Any, firm_id: str, client_id: str, bills: list[dict]) -> dict:
    """For one GSTR-3B: the bills in it whose credit has no paper behind it here."""
    return {**of_bills(db, firm_id, client_id, bills), "supplier_not_registered": _after_the_registration_ended(db, firm_id, client_id, bills),
            "rests_on_it": RESTS_ON_IT}

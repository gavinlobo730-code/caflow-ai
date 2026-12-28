"""Which reverse-charge bills of a GSTR-3B carry tax that fell due in another period than the one their bill is dated in (POST-A-887).

The rule is `domain/gst/rcm_time_of_supply`; this reads the facts it needs. It NAMES bills and moves none: a return already filed for the earlier period
cannot take the tax back, and which period should carry it is the CA's to settle.
"""
from __future__ import annotations

from datetime import date
from typing import Any, Optional

from core.db_paging import fetch_all, fetch_all_in
from domain.accounting import opening_documents
from domain.gst import goods_or_services, rcm_documents
from domain.gst import rcm_time_of_supply as rule
from domain.money_sentence import rupee_text
from domain.purchases import supplier_date
from services import gst_registration_scope
from services.bill_payments import iso_day, paid_by_bill

LIVE_BILLS = ("received", "partially_paid", "paid")


def _kinds(db: Any, bill_ids: list[str]) -> dict[str, Optional[str]]:
    """GOODS or SERVICES where every line of the bill answers the same, None otherwise."""
    said: dict[str, set] = {}
    for line in fetch_all_in(lambda: db.table("purchase_bill_lines").select("id, bill_id, hsn_sac"), "bill_id", bill_ids, label="rcm_timing.lines"):
        said.setdefault(str(line.get("bill_id")), set()).add(goods_or_services.is_service_code(line.get("hsn_sac")))
    words = {True: rule.SERVICES, False: rule.GOODS}
    return {bill: words.get(next(iter(answers))) if len(answers) == 1 else None for bill, answers in said.items()}


def first_receipts(db: Any, firm_id: str, client_id: str, bills: list[dict]) -> dict[str, date]:
    """The first day goods came in on the bill's purchase order. Only where the order has this one bill: with two, a receipt note does not say whose
    goods it brought."""
    orders = {str(b["purchase_order_id"]) for b in bills if b.get("purchase_order_id")}
    if not orders:
        return {}
    billed: dict[str, list[str]] = {}
    for b in fetch_all_in(lambda: db.table("purchase_bills").select("id, purchase_order_id").eq("firm_id", firm_id).eq("client_id", client_id)
                          .in_("status", list(LIVE_BILLS)), "purchase_order_id", sorted(orders), label="rcm_timing.order_bills"):
        billed.setdefault(str(b.get("purchase_order_id")), []).append(str(b.get("id")))
    first: dict[str, date] = {}
    for note in fetch_all_in(lambda: db.table("goods_receipt_notes").select("id, order_id, received_on, status").eq("firm_id", firm_id)
                             .eq("client_id", client_id), "order_id", sorted(orders), label="rcm_timing.receipts"):
        order, day = str(note.get("order_id")), iso_day(note.get("received_on"))
        if note.get("status") != "recorded" or day is None or len(billed.get(order, [])) != 1:
            continue
        bill = billed[order][0]
        first[bill] = min(day, first.get(bill, day))
    return first


def _own_invoices(db: Any, firm_id: str, client_id: str, bill_ids: list[str]) -> dict[str, date]:
    out: dict[str, date] = {}
    for doc in fetch_all_in(lambda: db.table("rcm_documents").select("id, purchase_bill_id, document_date, kind, deleted_at").eq("firm_id", firm_id)
                            .eq("client_id", client_id).eq("kind", rcm_documents.KIND_SELF_INVOICE), "purchase_bill_id", bill_ids,
                            label="rcm_timing.self_invoices"):
        day, bill = iso_day(doc.get("document_date")), str(doc.get("purchase_bill_id"))
        if day and not doc.get("deleted_at"):
            out[bill] = min(day, out.get(bill, day))
    return out


def _bills_dated_after(db: Any, firm_id: str, client_id: str, end: str) -> list[dict]:
    """Reverse-charge bills dated after the period: the tax on one paid for inside it belongs to this return."""
    return [b for b in gst_registration_scope.keep(opening_documents.without_carried_over(fetch_all(
        lambda: db.table("purchase_bills").select("*").eq("firm_id", firm_id).eq("client_id", client_id).eq("is_reverse_charge", True)
        .in_("status", list(LIVE_BILLS)).gt("bill_date", end), label="rcm_timing.later_bills"))) if b.get("is_reverse_charge")]


_WHY = {
    rule.RECEIVED: "the goods came in that day",
    rule.OWN_INVOICE: "the client's own invoice for it is dated that day",
}


def _because(purchase: rule.Purchase, due: rule.FellDue) -> str:
    if due.because != rule.PAID:
        return _WHY[due.because]
    if due.paid_paise < purchase.total_paise:
        return f"{rupee_text(due.paid_paise)} of it was paid that day, a part of the bill, and the Act does not say how much of the tax a part payment moves"
    return "it was paid for that day"


def _row(purchase: rule.Purchase, due: rule.FellDue, bill: dict) -> dict:
    return {
        "bill_id": purchase.bill_id, "bill_no": purchase.bill_no, "supplier": purchase.supplier, "bill_date": purchase.bill_date.isoformat(),
        "fell_due_on": due.on.isoformat(), "because": due.because, "why": _because(purchase, due),
        "tax_paise": sum(int(bill.get(f"{h}_paise") or 0) for h in ("cgst", "sgst", "igst", "cess")),
        "section": "s.13(3)" if purchase.kind == rule.SERVICES else "s.12(3)" if purchase.kind == rule.GOODS else "s.12(3) and s.13(3)",
    }


def build(db: Any, firm_id: str, client_id: str, *, bills: list[dict], start: str, end: str, vendor_names: dict) -> dict:
    """{"due_earlier": bills of this return whose tax fell due before it, "due_here": later bills whose tax fell due inside it, "not_seen": sentence}."""
    declared = [b for b in bills if b.get("is_reverse_charge")]
    later = _bills_dated_after(db, firm_id, client_id, end)
    asked = [b for b in [*declared, *later] if b.get("id") and iso_day(supplier_date.document_day(b))]
    if not asked:
        return {"due_earlier": [], "due_here": [], "not_seen": None}
    ids = [str(b["id"]) for b in asked]
    paid = paid_by_bill(db, firm_id, ids)
    kinds, received, own = _kinds(db, ids), first_receipts(db, firm_id, client_id, asked), _own_invoices(db, firm_id, client_id, ids)
    first_day, last_day = date.fromisoformat(start[:10]), date.fromisoformat(end[:10])
    here = {str(b["id"]) for b in declared if b.get("id")}
    due_earlier: list[dict] = []
    due_here: list[dict] = []
    for bill in asked:
        bill_id = str(bill["id"])
        purchase = rule.Purchase(
            bill_id=bill_id, bill_no=str(bill.get("bill_no") or bill.get("our_reference") or ""), supplier=vendor_names.get(bill.get("vendor_id"), ""),
            bill_date=date.fromisoformat(str(supplier_date.document_day(bill))), kind=kinds.get(bill_id), total_paise=int(bill.get("net_payable_paise") or 0),
            payments=tuple((p.paid_on, p.amount_paise) for p in paid.get(bill_id, []) if p.paid_on),
            received_on=received.get(bill_id), own_invoice_on=own.get(bill_id))
        due = rule.fell_due(purchase)
        if due is None:
            continue
        if bill_id in here and due.on < first_day:
            due_earlier.append(_row(purchase, due, bill))
        elif bill_id not in here and first_day <= due.on <= last_day:
            due_here.append(_row(purchase, due, bill))
    for rows in (due_earlier, due_here):
        rows.sort(key=lambda r: (r["fell_due_on"], r["bill_no"]))
    return {"due_earlier": due_earlier, "due_here": due_here, "not_seen": rule.NOT_SEEN}

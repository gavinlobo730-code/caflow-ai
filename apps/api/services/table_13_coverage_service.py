"""The reads behind GSTR-1 Table 13's documents that are not invoices or notes (POST-A-415).

`tests/test_the_sales_cycle_before_the_tax_invoice.py::test_no_return_builder_reads_any_of_the_six_tables` keeps the GSTR-1 and GSTR-3B builders off
the documents that do not declare a supply (a proforma invoice is the trap: a return that picked one up would declare a supply that never
happened). A delivery challan is a statutory document that left (Rule 55) and Table 13 has rows for it by name, but it still declares no supply, so
it reaches the return through this module alone, as a NUMBER for Table 13 and nothing else: no value, no party and no tax goes with it.
"""
from __future__ import annotations

from typing import Optional

from core.db_paging import fetch_all, fetch_all_in
from core.observability import capture_soft_failure
from core.db_provider import privileged_for
from domain.gst import advance_vouchers as av
from domain.gst import delivery_challan as dc
from domain.gst import rcm_documents as rd
from domain.gst.table_13_coverage import Challan, OtherDocuments, Voucher
from services import gst_registration_scope


def issued_challans(db, firm_id: str, client_id: str, start: str, end: str) -> Optional[list[Challan]]:
    """Every challan of the window that is not a draft, or None where the read failed (said on the return, never a nil).

    One that was issued or received back went out. A cancelled one keeps its number, and `issued_at` says whether it had gone out first; a challan
    issued before that column existed has none, so a cancelled one without it is not known to have gone out.
    """
    try:
        rows = fetch_all(
            lambda: db.table("delivery_challans").select("id, document_no, reason, status, issued_at")
                .eq("firm_id", firm_id).eq("client_id", client_id)
                .in_("status", [dc.STATUS_ISSUED, dc.STATUS_RECEIVED_BACK, dc.STATUS_CANCELLED])
                .gte("document_date", start).lte("document_date", end),
            key="id", label="gstr1.table_13.challans")
    except Exception as exc:  # noqa: BLE001 — a missing count is said, never a nil
        capture_soft_failure(exc, operation="gstr1.table_13_challans", firm_id=firm_id, client_id=client_id)
        return None
    return [Challan(number=str(r.get("document_no") or ""), reason=str(r.get("reason") or ""),
                    is_cancelled=r.get("status") == dc.STATUS_CANCELLED,
                    went_out=r.get("status") != dc.STATUS_CANCELLED or bool(r.get("issued_at")))
            for r in gst_registration_scope.keep(rows)]


def issued_vouchers(db, firm_id: str, client_id: str, start: str, end: str) -> Optional[list[Voucher]]:
    """The self-invoices and vouchers of the window, or None where a read failed.

    A self-invoice belongs to the registration its bill was received under, and a receipt or refund voucher to the one its receipt was. A
    payment may settle bills of more than one, so a payment voucher names none.
    """
    try:
        rows = fetch_all(
            lambda: db.table("rcm_documents").select("id, kind, document_no, purchase_bill_id")
                .eq("firm_id", firm_id).eq("client_id", client_id).is_("deleted_at", "null")
                .gte("document_date", start).lte("document_date", end),
            key="id", label="gstr1.table_13.vouchers")
        if gst_registration_scope.current() is not None:
            bills = {str(b["id"]): b.get("registration_gstin") for b in fetch_all_in(
                lambda: db.table("purchase_bills").select("id, registration_gstin").eq("firm_id", firm_id).eq("client_id", client_id),
                "id", [r.get("purchase_bill_id") for r in rows], label="gstr1.table_13.voucher_bills")}
            rows = gst_registration_scope.keep([{**r, "registration_gstin": bills.get(str(r.get("purchase_bill_id")))} for r in rows])
        advances = gst_registration_scope.keep(fetch_all(
            lambda: privileged_for(db).table("advance_vouchers").select("id, kind, document_no, receipt_id, registration_gstin")
                .eq("firm_id", firm_id).eq("client_id", client_id).gte("document_date", start).lte("document_date", end),
            key="id", label="gstr1.table_13.advance_vouchers"))
        reversed_receipts = {str(r["id"]) for r in fetch_all_in(
            lambda: db.table("receipts").select("id, is_reversed").eq("firm_id", firm_id).eq("client_id", client_id),
            "id", [r.get("receipt_id") for r in advances], label="gstr1.table_13.voucher_receipts") if r.get("is_reversed")} if advances else set()
    except Exception as exc:  # noqa: BLE001 — a missing count is said, never a nil
        capture_soft_failure(exc, operation="gstr1.table_13_vouchers", firm_id=firm_id, client_id=client_id)
        return None
    return [Voucher(number=str(r.get("document_no") or ""), kind=str(r.get("kind") or "")) for r in rows
            if r.get("kind") in (rd.KIND_SELF_INVOICE, rd.KIND_PAYMENT_VOUCHER)] + [
        Voucher(number=str(r.get("document_no") or ""), kind=str(r.get("kind") or ""), is_cancelled=str(r.get("receipt_id")) in reversed_receipts)
        for r in advances if r.get("kind") in av.KINDS]


def other_documents(db, firm_id: str, client_id: str, start: str, end: str) -> OtherDocuments:
    return OtherDocuments(challans=issued_challans(db, firm_id, client_id, start, end),
                          vouchers=issued_vouchers(db, firm_id, client_id, start, end))

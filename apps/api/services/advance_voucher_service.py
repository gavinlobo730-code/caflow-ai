"""Receipt vouchers and refund vouchers: what is read, the number, and the row (POST-A-770).

`domain/gst/advance_vouchers.py` decides whether one is due and what it says; this module fetches the facts, numbers the document and writes
it, the split `rcm_document_service` keeps for the two reverse-charge documents.

THE WRITE IS THE API'S ALONE (migration 872): no signed-in session holds a privilege on `advance_vouchers`, so every read and write of it is
made on the privileged client and names the firm and the client. The receipt itself is read on the caller's own client.

BOTH VOUCHERS ASK THE PERIOD LOCK. GSTR-1 Table 13 declares the numbers issued in a period, so one dated inside a filed period changes what
that return should have said.
"""
from __future__ import annotations

import logging
from typing import Any, Optional

from fastapi import HTTPException

from core.db_paging import fetch_all
from core.db_provider import privileged_for
from core.ist_clock import ist_fy_label, ist_today
from domain.gst import advance_vouchers as av
from domain.gst.invoice_series import SeriesSettings, format_number, format_violation, next_sequence, split_number
from services import gst_advance_service, invoice_pdf_service
from services.rcm_document_service import client_party

_logger = logging.getLogger("caflow.advance_vouchers")

#: How many numbers are read back before taking the highest, for the reason `rcm_document_service` gives.
_SEQUENCE_WINDOW = 50


def _suggested_number(db, firm_id: str, client_id: str, kind: str, day: str) -> str:
    """The next number in this kind's series, as a suggestion: what is written is what the CA confirms."""
    settings = SeriesSettings(prefix=av.PREFIX_FOR_KIND[kind], manual_override_allowed=True)
    fy = ist_fy_label(day)
    head, _ = split_number(format_number(settings, fy, 1))
    try:
        rows = (privileged_for(db).table("advance_vouchers").select("document_no").eq("firm_id", firm_id).eq("client_id", client_id)
                .eq("kind", kind).like("document_no", f"{head}%").order("document_no", desc=True).limit(_SEQUENCE_WINDOW).execute().data) or []
    except Exception:  # noqa: BLE001 — a numbering read that fails must not stop the document: the number stays editable
        _logger.warning("advance vouchers: could not read the %s series", kind)
        rows = []
    return format_number(settings, fy, next_sequence([r.get("document_no") or "" for r in rows], settings, fy))


def _receipt(db, firm_id: str, client_id: str, receipt_id: str) -> dict:
    """The receipt, if it is THIS client's: another client's answers in the words a missing one does."""
    rows = (db.table("receipts").select(
        "id, firm_id, client_id, customer_id, receipt_no, receipt_date, amount_paise, tds_paise, refunded_paise, txn_currency, is_reversed, "
        "gst_rate_bps, place_of_supply, is_interstate, registration_gstin")
        .eq("id", receipt_id).eq("firm_id", firm_id).eq("client_id", client_id).limit(1).execute().data) or []
    if not rows:
        raise HTTPException(status_code=404, detail="Receipt not found.")
    return rows[0]


def _live_allocations(db, firm_id: str, client_id: str, receipt_id: str) -> list[av.Allocation]:
    rows = fetch_all(lambda: db.table("receipt_allocations").select("id, sales_invoice_id, allocated_paise, is_voided").eq("receipt_id", receipt_id),
                     key="id", label="advance_vouchers.allocations")
    live = [r for r in rows if not r.get("is_voided")]
    ids = sorted({str(r["sales_invoice_id"]) for r in live if r.get("sales_invoice_id")})
    dates: dict[str, str] = {}
    for k in range(0, len(ids), 200):
        for i in (db.table("client_sales_invoices").select("id, invoice_date").eq("firm_id", firm_id).eq("client_id", client_id)
                  .in_("id", ids[k:k + 200]).execute().data) or []:
            dates[str(i["id"])] = str(i.get("invoice_date") or "")
    return [av.Allocation(int(r.get("allocated_paise") or 0), dates.get(str(r.get("sales_invoice_id"))) or None) for r in live]


def _issued_for(db, firm_id: str, client_id: str, receipt_id: str) -> dict[str, dict]:
    """The vouchers already issued for this receipt, by kind. One of each at most (migration 872)."""
    rows = (privileged_for(db).table("advance_vouchers").select("id, kind, document_no, document_date, amount_paise, particulars_json")
            .eq("firm_id", firm_id).eq("client_id", client_id).eq("receipt_id", receipt_id).execute().data) or []
    return {r["kind"]: r for r in rows}


def _supplier(db, firm_id: str, client_id: str, registration_gstin: Optional[str]) -> av.Party:
    """The client, as the registration the money was received under has it: an additional registration prints its own GSTIN and address."""
    rows = (db.table("clients").select("id, client_name, legal_name, gstin, pan, state_code, address_line1, address_line2, city, state, pincode")
            .eq("id", client_id).eq("firm_id", firm_id).limit(1).execute().data) or []
    if not rows:
        raise HTTPException(status_code=404, detail="Client not found.")
    return client_party(invoice_pdf_service._supplier_under_registration(db, firm_id, rows[0], registration_gstin))


def _recipient(db, firm_id: str, client_id: str, customer_id: str) -> av.Party:
    rows = (db.table("customers").select("id, name, gstin, state_code, address, city, state, pincode")
            .eq("id", customer_id).eq("firm_id", firm_id).eq("client_id", client_id).limit(1).execute().data) or []
    if not rows:
        raise HTTPException(status_code=404, detail="Customer not found.")
    return client_party(rows[0])


def voucher_preview(db, *, firm_id: str, client_id: str, receipt_id: str, kind: str, amount_paise: Optional[int] = None, description: str = "",
            reverse_charge: bool = False, document_no: Optional[str] = None, document_date: Optional[str] = None) -> dict[str, Any]:
    """What this voucher would say, or why there is none. Writes nothing."""
    receipt = _receipt(db, firm_id, client_id, receipt_id)
    allocations = _live_allocations(db, firm_id, client_id, receipt_id)
    issued = _issued_for(db, firm_id, client_id, receipt_id)
    first = issued.get(av.KIND_RECEIPT)
    left = av.advance_left_paise(receipt, allocations)
    bears_tax = gst_advance_service.advance_tax_applicable(db, firm_id, client_id)
    if kind == av.KIND_RECEIPT:
        amount = av.advance_paise(receipt, allocations)
        answer = av.receipt_voucher_due(receipt, amount, bears_tax=bears_tax, reverse_charge=reverse_charge)
        day = document_date or str(receipt.get("receipt_date") or "")[:10]
    else:
        said = (first or {}).get("particulars_json") or {}
        most = min(left, int((first or {}).get("amount_paise") or 0))
        amount = most if amount_paise is None else int(amount_paise)
        answer = av.refund_voucher_due(receipt, first, left)
        day = document_date or ist_today().isoformat()
        # The refund voucher answers the receipt voucher, so what that one said the advance was for, and whose tax it is, stand.
        description = description or str(said.get("description") or "")
        reverse_charge = bool(said.get("tax_payable_on_reverse_charge"))
        bears_tax = bool(said.get("taxes"))
    out: dict[str, Any] = {
        "kind": kind, "title": av.TITLE_FOR_KIND[kind], "section": av.SECTION_FOR_KIND[kind], "rule": av.RULE_FOR_KIND[kind],
        "due": answer.due, "reasons": answer.reasons, "gaps": answer.gaps, "existing": issued.get(kind), "receipt_voucher": first,
        "left_paise": left, "particulars": None, "problems": []}
    if not answer.due:
        return out
    pos = str(receipt.get("place_of_supply") or "") or None
    out["particulars"] = av.particulars(
        kind, receipt=receipt, amount_paise=amount,
        treatment=av.Treatment(rate_bps=receipt.get("gst_rate_bps"), is_interstate=receipt.get("is_interstate"), place_of_supply=pos,
                               bears_tax=bears_tax, reverse_charge=reverse_charge),
        supplier=_supplier(db, firm_id, client_id, receipt.get("registration_gstin")), recipient=_recipient(db, firm_id, client_id, receipt["customer_id"]),
        description=description, document_no=(document_no or "").strip() or _suggested_number(db, firm_id, client_id, kind, day),
        document_date=day, state_name=invoice_pdf_service._state_name(pos), receipt_voucher=first if kind == av.KIND_REFUND else None)
    found = [av.date_problem(day, receipt_date=str(receipt.get("receipt_date") or ""), today=ist_today().isoformat(),
                             receipt_voucher_date=str(first["document_date"]) if kind == av.KIND_REFUND and first else None)]
    if kind == av.KIND_REFUND and first:
        found.append(av.refund_problem(amount, left=left, voucher_amount=int(first.get("amount_paise") or 0)))
    out["problems"] = [p for p in found if p]
    return out


def issue_voucher(db, *, firm_id: str, client_id: str, receipt_id: str, kind: str, amount_paise: Optional[int], description: str, reverse_charge: bool,
          document_no: Optional[str], document_date: Optional[str], actor_id: Optional[str]) -> dict:
    """Issue the voucher, once.

    # CA REVIEW REQUIRED — the CA confirms the particulars before this runs. Nothing is sent to any portal.
    """
    seen = voucher_preview(db, firm_id=firm_id, client_id=client_id, receipt_id=receipt_id, kind=kind, amount_paise=amount_paise, description=description,
                   reverse_charge=reverse_charge, document_no=document_no, document_date=document_date)
    already = f"{av.TITLE_FOR_KIND[kind]} {{}} has already been issued for this receipt. There is one against a payment."
    if seen["existing"]:
        raise HTTPException(status_code=409, detail=already.format(seen["existing"].get("document_no")))
    if not seen["due"]:
        raise HTTPException(status_code=422, detail=" ".join(seen["reasons"] + seen["gaps"]))
    said = seen["particulars"]
    violation = format_violation(said["document_no"])
    refused = [*seen["problems"], *said["gaps"], *([f"{av.RULE_FOR_KIND[kind]}(b) gives a voucher's number the shape of a tax invoice's. {violation}"] if violation else [])]
    if refused:
        raise HTTPException(status_code=422, detail=" ".join(refused))

    from services import period_lock_service
    from services.period_validation_service import period_validation_service
    period_validation_service.validate_posting_date(firm_id or "", said["document_date"])
    period_lock_service.assert_open(db, firm_id, client_id, said["document_date"], outward=True)

    receipt = _receipt(db, firm_id, client_id, receipt_id)
    heads = {t["head"]: int(t["amount_paise"]) for t in said["taxes"]}
    try:
        rows = privileged_for(db).table("advance_vouchers").insert({
            "firm_id": firm_id, "client_id": client_id, "customer_id": receipt["customer_id"], "receipt_id": receipt_id, "kind": kind,
            "receipt_voucher_id": seen["receipt_voucher"]["id"] if kind == av.KIND_REFUND else None,
            "registration_gstin": receipt.get("registration_gstin"), "document_no": said["document_no"], "document_date": said["document_date"],
            "particulars_json": said, "amount_paise": said["amount_paise"], "taxable_paise": said["taxable_paise"],
            "cgst_paise": heads.get("CGST", 0), "sgst_paise": heads.get("SGST", 0), "igst_paise": heads.get("IGST", 0),
            "created_by": actor_id}).execute().data or []
    except Exception as exc:
        words = str(exc)
        if "advance_vouchers_one_of_each_a_receipt" in words:
            raise HTTPException(status_code=409, detail=already.format("").replace("  ", " ")) from exc
        if "advance_vouchers_number_is_used_once" in words:
            raise HTTPException(status_code=409, detail=f"{said['document_no']} is already the number of another {av.TITLE_FOR_KIND[kind].lower()} "
                                                        "of this client. Give this one its own.") from exc
        raise
    if not rows or not rows[0].get("id"):
        raise HTTPException(status_code=500, detail="Could not issue the voucher.")
    return rows[0]


def issued_vouchers_of_a_client(db, *, firm_id: str, client_id: str) -> list[dict]:
    """Every voucher issued for this client, newest first."""
    rows = fetch_all(lambda: privileged_for(db).table("advance_vouchers").select(
        "id, kind, receipt_id, customer_id, document_no, document_date, amount_paise, taxable_paise, cgst_paise, sgst_paise, igst_paise")
        .eq("firm_id", firm_id).eq("client_id", client_id), key="id", label="advance_vouchers.list")
    return sorted(rows, key=lambda r: (str(r.get("document_date") or ""), str(r.get("document_no") or "")), reverse=True)


def voucher_pdf(db, *, firm_id: str, client_id: str, voucher_id: str) -> tuple[bytes, str]:
    """(the printed voucher, its file name), from the particulars as they were issued and never worked out again."""
    from services.advance_voucher_pdf_service import build_advance_voucher_pdf
    rows = (privileged_for(db).table("advance_vouchers").select("id, document_no, particulars_json").eq("id", voucher_id)
            .eq("firm_id", firm_id).eq("client_id", client_id).limit(1).execute().data) or []
    if not rows:
        raise HTTPException(status_code=404, detail="Voucher not found.")
    name = str(rows[0].get("document_no") or "voucher").replace("/", "-")
    return build_advance_voucher_pdf(rows[0]["particulars_json"]), f"{name}.pdf"

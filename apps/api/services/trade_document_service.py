"""A client's quotation, proforma invoice or purchase order as a PDF, and sent to the other side by one click (POST-B-204).

What each page says and when it may leave is `domain/sales/trade_document.py`; the page is the one sales renderer's (`invoice_pdf_service.render_trade_document`). Every
send is one person's click on one document: nothing here runs on a schedule. The row in `trade_document_deliveries` is written BEFORE the mail and settled after it, so a
send that dies part way is seen as one that never finished, and it keeps the number and the total the document had that day.

THE CALLER HAS ASKED whether the person may act on the client, and hands over a document already read under the firm and that client.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Optional

from fastapi import HTTPException
from fastapi.responses import Response

from core.db_provider import privileged_for
from core.ist_clock import ist_today
from domain.validators import validate_email
from domain.day_text import day_text
from domain.sales import trade_document as trade
from services import email_service, invoice_pdf_service
from services.audit_service import log_event

_logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class TradeDocument:
    """One document as its own module read it: the kind (`domain.sales.trade_document.KINDS`), the row and its lines."""
    kind: str
    row: dict
    lines: list


def _client_row(db, firm_id: str, client_id: str) -> dict:
    return ((db.table("clients").select("id, client_name, legal_name, trade_name, gstin, pan, email, address_line1, address_line2, city, state, pincode, state_code")
             .eq("firm_id", firm_id).eq("id", client_id).limit(1).execute()).data or [{}])[0]


def _other_side(db, firm_id: str, client_id: str, doc: TradeDocument) -> dict:
    """The customer or the supplier: the name and the GSTIN the document itself holds, and the address and the e-mail of the master, which is where they are kept."""
    if doc.kind == trade.PURCHASE_ORDER:
        rows = (db.table("vendors").select("id, name, email, address, city, state, pincode, gstin, pan").eq("firm_id", firm_id).eq("client_id", client_id)
                .eq("id", doc.row.get("vendor_id")).limit(1).execute()).data or [{}]
        name, gstin = doc.row.get("vendor_name"), doc.row.get("vendor_gstin")
    else:
        rows = (db.table("customers").select("id, name, email, address, city, state, pincode, gstin, pan").eq("firm_id", firm_id).eq("client_id", client_id)
                .eq("id", doc.row.get("customer_id")).limit(1).execute()).data or [{}]
        name, gstin = doc.row.get("customer_name"), doc.row.get("customer_gstin")
    return {**rows[0], "name": name or rows[0].get("name") or trade.KINDS[doc.kind].to, "gstin": gstin or rows[0].get("gstin")}


def _page(doc: TradeDocument, client: dict, other_side: dict) -> tuple[bytes, str]:
    body = invoice_pdf_service.render_trade_document(trade.page_of(doc.row, doc.lines), client, other_side, trade.document_of(doc.kind, doc.row))
    return body, trade.file_name(doc.kind, doc.row)


def trade_document_pdf(db, firm_id: str, client_id: str, doc: TradeDocument) -> Response:
    refused = trade.why_not_printed(doc.kind, doc.row)
    if refused:
        raise HTTPException(status_code=422, detail=refused)
    body, name = _page(doc, _client_row(db, firm_id, client_id), _other_side(db, firm_id, client_id, doc))
    return Response(content=body, media_type="application/pdf", headers={"Content-Disposition": f'attachment; filename="{name}"'})


def _sends_of(db, firm_id: str, client_id: str, doc: TradeDocument) -> list:
    held = (privileged_for(db).table("trade_document_deliveries")
            .select("id, document_no, total_paise, sent_to, status, error_message, sent_at, created_at").eq("firm_id", firm_id).eq("client_id", client_id))
    one = held.eq("purchase_order_id", doc.row["id"]) if doc.kind == trade.PURCHASE_ORDER else held.eq("quotation_id", doc.row["id"])
    return one.order("created_at", desc=True).limit(50).execute().data or []


def how_a_trade_document_was_sent(db, firm_id: str, client_id: str, doc: TradeDocument) -> dict[str, Any]:
    """What the screen's Send needs: the address on the master, what stops the page or the mail as a sentence, and each send with whether the document has changed since."""
    row, sends = doc.row, _sends_of(db, firm_id, client_id, doc)
    now = (row.get("document_no"), int(row.get("total_paise") or 0))
    return {
        "send_to": _other_side(db, firm_id, client_id, doc).get("email") or None,
        "cannot_print": trade.why_not_printed(doc.kind, row), "cannot_send": trade.why_not_sent(doc.kind, row, today=ist_today().isoformat()),
        "moves": [] if doc.kind == trade.PURCHASE_ORDER else trade.quotation_moves(str(row.get("status") or "")),
        "sends": [{**s, "differs_now": (s.get("document_no"), int(s.get("total_paise") or 0)) != now} for s in sends],
    }


def _address_to_use(typed: Optional[str], held: Optional[str], kind: str) -> str:
    address = (typed or "").strip() or (held or "").strip()
    if not address:
        who = "supplier" if kind == trade.PURCHASE_ORDER else "customer"
        raise HTTPException(status_code=422, detail=f"There is no e-mail address for this {who}. Type one here, or add it to the {who}'s record.")
    problem = validate_email(address)
    if problem:
        raise HTTPException(status_code=422, detail=problem)
    return address


def _settle(db, firm_id: str, client_id: str, delivery_id: str, *, went: bool, provider_id: Optional[str]) -> str:
    status = "sent" if went else "failed"
    privileged_for(db).table("trade_document_deliveries").update({
        "status": status, "sent_at": datetime.now(timezone.utc).isoformat() if went else None, "provider_message_id": provider_id,
        "error_message": None if went else email_service.GENERIC_SEND_FAILURE_MESSAGE,
    }).eq("id", delivery_id).eq("firm_id", firm_id).eq("client_id", client_id).execute()
    return status


def send_trade_document(db, current_user: dict, client_id: str, doc: TradeDocument, *, typed: Optional[str]) -> dict:
    """Mail the document as it stands to one address. A draft quotation or proforma invoice that goes out becomes `sent`; an order's status is not touched, because
    approving it is the decision and mailing it is not."""
    firm_id, row = str(current_user.get("firm_id") or ""), doc.row
    refused = trade.why_not_sent(doc.kind, row, today=ist_today().isoformat())
    if refused:
        raise HTTPException(status_code=422, detail=refused)
    client, other_side = _client_row(db, firm_id, client_id), _other_side(db, firm_id, client_id, doc)
    address = _address_to_use(typed, other_side.get("email"), doc.kind)
    pdf_bytes, pdf_name = _page(doc, client, other_side)
    is_order, said = doc.kind == trade.PURCHASE_ORDER, trade.KINDS[doc.kind]
    delivery = (privileged_for(db).table("trade_document_deliveries").insert({
        "firm_id": firm_id, "client_id": client_id, "quotation_id": None if is_order else row["id"], "purchase_order_id": row["id"] if is_order else None,
        "document_no": row["document_no"], "total_paise": int(row.get("total_paise") or 0), "sent_to": address, "sent_by": current_user.get("id"), "status": "sending",
    }).execute()).data[0]
    sender = client.get("legal_name") or client.get("client_name")
    went, provider_id = email_service.send_trade_document(
        to=address, other_side=other_side["name"], sender=sender or "Your " + ("customer" if is_order else "supplier"), label=said.label, number=str(row["document_no"]),
        facts=[(f"{said.label} No", str(row["document_no"])), ("Date", day_text(row.get("document_date"))), *trade.facts_of(doc.kind, row),
               ("Total", email_service._fmt_rupees(int(row.get("total_paise") or 0)))],
        pdf_bytes=pdf_bytes, pdf_filename=pdf_name, sender_name=sender, reply_to=client.get("email"))
    status = _settle(db, firm_id, client_id, delivery["id"], went=went, provider_id=provider_id)
    if went and not is_order:
        (db.table("sales_quotations").update({"status": "sent"}).eq("firm_id", firm_id).eq("client_id", client_id).eq("id", row["id"]).eq("status", "draft").execute())
    log_event(firm_id, "purchase_order" if is_order else "sales_quotation", str(row["id"]), "send", actor_id=current_user.get("auth_user_id"),
              actor_email=current_user.get("email"), metadata={"client_id": client_id, "sent_to": address, "delivery_id": delivery["id"], "status": status})
    return {"sent": went, "sent_to": address, "said": None if went else email_service.GENERIC_SEND_FAILURE_MESSAGE}

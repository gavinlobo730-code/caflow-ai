"""What a printed quotation, proforma invoice or purchase order says, and when it may be printed or sent (POST-B-204).

The three were kept in the product and could not leave it: a client typed them again elsewhere to give them to the other side. None of them is a document any Act
prescribes, so nothing here lists a missing particular. One thing is the law's: a quotation or a proforma invoice supplies nothing and charges nothing, and section 31 of
the CGST Act has the tax invoice issued on the supply, so its page says it is not one (`order_cycle.NOT_A_TAX_INVOICE`, the sentence the screen carries).

No imports of services and nothing read: the row and its lines come in, the page's shape comes out.
"""
from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from typing import Any, Iterable, Mapping, Optional

from domain.day_text import day_text
from domain.gst.supply_document import SupplyDocument
from domain.sales.order_cycle import NOT_A_TAX_INVOICE, is_expired

QUOTATION, PROFORMA, PURCHASE_ORDER = "quotation", "proforma", "purchase_order"


@dataclass(frozen=True)
class TradeKind:
    title: str
    label: str
    #: Above the other side's name.
    to: str
    #: The day the document names, its key on the row and its words on the page.
    day_key: str
    day_word: str
    says: tuple[str, ...] = ()


KINDS: dict[str, TradeKind] = {
    QUOTATION: TradeKind("QUOTATION", "Quotation", "To", "valid_until", "Valid Until", (NOT_A_TAX_INVOICE,)),
    PROFORMA: TradeKind("PROFORMA INVOICE", "Proforma Invoice", "To", "valid_until", "Valid Until", (NOT_A_TAX_INVOICE,)),
    PURCHASE_ORDER: TradeKind("PURCHASE ORDER", "Purchase Order", "Supplier", "expected_date", "Deliver By"),
}


def why_not_printed(kind: str, row: Mapping[str, Any]) -> Optional[str]:
    """A sentence, or None where the page may be made. A quotation binds nobody, so its draft prints; a supplier acts on an order, so a draft one does not."""
    what, status = KINDS[kind].label.lower(), str(row.get("status") or "")
    if status == "cancelled":
        return f"This {what} is cancelled, so it is not given to anybody."
    if kind == PURCHASE_ORDER and status == "draft":
        return "Approve the order first. A supplier acts on the order it is given, and a draft can still change."
    currency = str(row.get("currency") or "INR").upper()
    if currency != "INR":
        return f"This {what} is in {currency}, and the page states its figures in rupees. It cannot be printed here."
    return None


def why_not_sent(kind: str, row: Mapping[str, Any], *, today: str) -> Optional[str]:
    """What stops the mail: whatever stops the page, an offer the customer turned down, and an offer whose last day has passed."""
    refused = why_not_printed(kind, row)
    if refused or kind == PURCHASE_ORDER:
        return refused
    status = str(row.get("status") or "")
    if status == "declined":
        return f"The customer declined this {KINDS[kind].label.lower()}. Raise a new one to offer again."
    if status in ("draft", "sent") and is_expired(row.get("valid_until"), today):
        return f"It was valid until {day_text(row['valid_until'])}, so it offers nothing today. Give it a later last day first."
    return None


def quotation_moves(status: str) -> list[dict[str, str]]:
    """What a person may record about an offer in this state: a status, the words on its button and what it means. `converted` is the order's own doing, and `sent` is also
    for a paper handed over or sent some other way."""
    given = [{"status": "sent", "label": "Given to the customer", "says": "For one handed over, or sent some other way."}] if status == "draft" else []
    answers = [{"status": "accepted", "label": "The customer accepted", "says": "An order can be raised from it."},
               {"status": "declined", "label": "The customer declined", "says": "It cannot be sent again. Raise a new one to offer again."}] if status in ("draft", "sent") else []
    stop = [{"status": "cancelled", "label": "Cancel it", "says": "It keeps its number, and is neither printed nor sent after this."}] if status in ("draft", "sent", "accepted") else []
    return [*given, *answers, *stop]


def _bps(percent: Any) -> Optional[int]:
    try:
        return int(Decimal(str(percent)) * 100)
    except (InvalidOperation, ValueError):
        # No rate on the line, or text that is not one: the page leaves the rate blank rather than printing nil.
        return None


def facts_of(kind: str, row: Mapping[str, Any]) -> list[tuple[str, str]]:
    said, day = KINDS[kind], row.get(KINDS[kind].day_key)
    return [(said.day_word, day_text(day))] if day else []


def document_of(kind: str, row: Mapping[str, Any]) -> SupplyDocument:
    said = KINDS[kind]
    taxed = any(int(row.get(f"{head}_paise") or 0) for head in ("cgst", "sgst", "igst", "cess"))
    return SupplyDocument(said.title, "", said.label, value_word="Taxable Value" if taxed else "Value", says=said.says,
                          facts=tuple(f"{word}: {what}" for word, what in facts_of(kind, row)), states_reverse_charge=False, recipient_word=said.to)


def page_of(row: Mapping[str, Any], lines: Iterable[Mapping[str, Any]]) -> dict[str, Any]:
    """The row as the one page renderer reads a document. The discount is what the lines were given, a share of the whole document's included: the header keeps only what
    was typed, which for a percentage is no amount at all. The status is the client's own working and is not on the paper."""
    held = [{**ln, "gst_rate_bps": _bps(ln.get("gst_rate_percent"))} for ln in lines]
    return {**row, "invoice_no": row.get("document_no"), "invoice_date": row.get("document_date"), "due_date": None, "status": None,
            "amount_paise": int(row.get("taxable_paise") or 0), "supply_state_code": row.get("supply_state_code") or row.get("place_of_supply"),
            "discount_percent_bps": None, "discount_paise": sum(int(ln.get("discount_paise") or 0) for ln in held), "states_reverse_charge": False, "lines": held}


def file_name(kind: str, row: Mapping[str, Any]) -> str:
    number = "".join(ch if ch.isalnum() or ch in "-_." else "-" for ch in str(row.get("document_no") or "document"))
    return f"{KINDS[kind].label.lower().replace(' ', '-')}-{number}.pdf"

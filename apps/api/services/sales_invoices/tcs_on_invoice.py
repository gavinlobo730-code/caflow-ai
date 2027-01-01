"""The income tax a client collects from its buyer, on the sales invoice that bills it (POST-A-590).

The rule is `domain/tcs/collection`; this reads the buyer, puts the tax on the invoice's columns, and adds it to what the buyer owes. It is worked out again on every
change to a draft, because the buyer, the day and the amount all move it, and is fixed once the invoice is issued.
"""
from __future__ import annotations

from datetime import date
from typing import Any, Mapping, Optional

from fastapi import HTTPException

from core.authz import assert_client_access
from domain.gst import treatment
from domain.tcs import collection, heads
from models.invoices import TcsIn
from models.sales_invoice_requests import TcsPreviewIn
from services.sales_invoices.invoice_pricing import with_tax_collected

#: What a request that says nothing of the tax carries: an edit then keeps what the draft has.
NOT_SENT: Any = object()
#: A change to one of these can move the tax of a draft whose lines are not sent.
_MOVES_THE_TAX = frozenset({"customer_id", "invoice_date", "supply_state_code", "supply_type", "invoice_type", "destination_country"})
#: The place of supply of a buyer outside India (`domain/gst/validator.VALID_STATE_CODES`).
_OUTSIDE_INDIA = "96"


def _outside_india(invoice: Mapping[str, Any], customer: Mapping[str, Any]) -> bool:
    export = treatment.treatment_for_invoice(supply_type=invoice.get("supply_type"), invoice_type=invoice.get("invoice_type"),
                                             igst_paise=int(invoice.get("igst_paise") or 0)) in (treatment.EXPORT_WITH_PAYMENT, treatment.EXPORT_WITHOUT_PAYMENT)
    return export or _OUTSIDE_INDIA in (invoice.get("supply_state_code"), customer.get("state_code")) or (invoice.get("destination_country") or "IN") != "IN"


def _worked_out(asked: Mapping[str, Any], *, invoice: Mapping[str, Any], customer: Mapping[str, Any], taxable_paise: int, payable_paise: int,
                currency: Optional[str]) -> collection.Collection:
    try:
        return collection.work_out(
            kind=str(asked.get("kind") or ""), on=date.fromisoformat(str(invoice["invoice_date"])[:10]), taxable_paise=taxable_paise, payable_paise=payable_paise,
            customer=dict(customer), outside_india=_outside_india(invoice, customer), currency=currency or "INR", part_paise=asked.get("part_paise"),
            reason=asked.get("reason"), given_rate_bps=asked.get("rate_bps"), certificate_no=asked.get("certificate_no"))
    except collection.CannotCollect as why:
        raise HTTPException(status_code=422, detail=str(why)) from why


def columns_for(asked: Optional[Mapping[str, Any]], *, invoice: Mapping[str, Any], customer: Mapping[str, Any], taxable_paise: int, payable_paise: int,
                currency: Optional[str]) -> dict[str, Any]:
    """The invoice's own columns for what was asked, and for nothing asked the ones that say no tax is collected."""
    if not asked:
        return dict(collection.NONE)
    return _worked_out(asked, invoice=invoice, customer=customer, taxable_paise=taxable_paise, payable_paise=payable_paise, currency=currency).columns()


def as_asked(invoice: Mapping[str, Any]) -> Optional[dict[str, Any]]:
    """What a stored invoice was asked to collect, in the shape a request gives it."""
    if not invoice.get("tcs_kind"):
        return None
    reason = invoice.get("tcs_reason")
    given = reason in collection.REASONS_A_PERSON_GIVES
    return {"kind": invoice["tcs_kind"], "part_paise": invoice.get("tcs_part_paise"), "reason": reason if given else None,
            "rate_bps": invoice.get("tcs_rate_bps") if given else None, "certificate_no": invoice.get("tcs_certificate_no")}


def an_edit_moves_it(asked: Any, *, draft: bool, stored: Mapping[str, Any], sent: Mapping[str, Any]) -> bool:
    """Whether an edit that sends no lines still changes the tax, and with it the total."""
    return draft and (asked is not NOT_SENT or (bool(stored.get("tcs_kind")) and bool(_MOVES_THE_TAX & set(sent))))


def after_an_edit(db, firm_id: str, asked: Any, *, stored: Mapping[str, Any], sent: Mapping[str, Any], taxable_paise: int, payable_paise: int) -> dict[str, Any]:
    """The columns of a draft as it will be once the edit is written."""
    wanted = as_asked(stored) if asked is NOT_SENT else asked
    if not wanted:
        return dict(collection.NONE)
    invoice = {**stored, **sent}
    customer = _customer(db, firm_id, str(stored.get("client_id") or ""), str(invoice.get("customer_id") or ""))
    return columns_for(wanted, invoice=invoice, customer=customer, taxable_paise=taxable_paise, payable_paise=payable_paise, currency=stored.get("txn_currency"))


def _customer(db, firm_id: str, client_id: str, customer_id: str) -> dict:
    row = (db.table("customers").select("id, pan, gstin, state_code").eq("firm_id", firm_id).eq("client_id", client_id).eq("id", customer_id)
           .maybe_single().execute()) if customer_id else None
    return (row.data if row else None) or {}


def tcs_choices(*, invoice_date: Optional[str]) -> dict:
    """What the invoice screen offers for a sale of this day, or why it offers nothing."""
    on = date.fromisoformat(str(invoice_date)[:10]) if invoice_date else heads.BEGAN_ON
    begun = on >= heads.BEGAN_ON
    return {"kinds": collection.choices(on) if begun else [],
            "reasons": [{"reason": r, "label": collection.REASON_LABELS[r]} for r in collection.REASONS_A_PERSON_GIVES],
            "not_offered_because": None if begun else "Tax collected before 1 April 2026 came under the earlier Act and is not worked out here."}


def tcs_preview(*, data: TcsPreviewIn, current_user: dict) -> dict:
    """The tax on an invoice still being typed, worked out by the rule the save uses. It writes nothing."""
    from core.supabase_client import get_supabase
    assert_client_access(current_user, data.client_id)
    customer = _customer(get_supabase(), current_user.get("firm_id") or "", data.client_id, data.customer_id)
    asked: TcsIn = data.tcs
    found = _worked_out(asked.model_dump(), invoice=data.model_dump(), customer=customer, taxable_paise=data.taxable_paise, payable_paise=data.payable_paise,
                        currency=data.currency)
    total, round_off = with_tax_collected(data.payable_paise, found.tax_paise, rounded=data.round_off_enabled)
    return {"round_off_paise": round_off, "total_paise": total, "tax_paise": found.tax_paise, "base_paise": found.base_paise, "rate_bps": found.rate_bps, "reason": found.reason,
            "reason_label": collection.REASON_LABELS.get(found.reason or ""), "notes": list(found.notes), "who_is_left_out": collection.who_is_left_out(found.head)}

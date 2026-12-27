"""What to look at before a saved sales document is sent, for the invoice screen (POST-A-919). The rule is `domain/gst/supply_document`; this finds the registration."""
from __future__ import annotations

from typing import Any, Mapping, Optional

from fastapi import HTTPException

from domain.gst import supply_document
from services import client_gst_registration_service as registrations


def question_for(db, firm_id: str, invoice: Mapping[str, Any]) -> Optional[str]:
    """`invoice` carries its lines and its customer, as the detail route has read them. An opening document is another system's and is not asked."""
    if invoice.get("is_opening"):
        return None
    try:
        held = registrations.held(db, firm_id, str(invoice.get("client_id")))
    except HTTPException:
        # The client's row is not there to read. What the lines say can still be asked, and an invoice must open without it.
        held = []
    named = str(invoice.get("registration_gstin") or "").strip().upper()
    ours = next((r for r in held if (r.gstin == named if named else r.is_primary)), None)
    return supply_document.question(invoice, invoice.get("lines") or [], registration_type=ours.registration_type if ours else None,
                                    buyer_registered=bool((invoice.get("customers") or {}).get("gstin")))

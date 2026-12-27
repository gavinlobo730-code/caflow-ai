"""A delivery challan as the paper that travels with the goods, in the three copies Rule 55(2) names (POST-A-922).

Rule 55(1) lets the consigner issue a challan "in lieu of invoice at the time of removal of goods for transportation", and (2) prepares it in triplicate, each copy marked
in the rule's own words. The product numbered and issued one, listed its nine particulars and its three legends on a screen, and printed nothing for the vehicle.

The particulars, what is missing and the legends are `sales_cycle_service.challan_particulars`' own answer, so the page and the screen cannot say different things.
"""
from __future__ import annotations

import io
from decimal import Decimal, InvalidOperation
from typing import Any, Optional

from fastapi import HTTPException
from fastapi.responses import Response

from domain.gst import delivery_challan as rule, supply_document
from services import invoice_pdf_service as pdf

NOT_ISSUED = {
    rule.STATUS_DRAFT: "Issue the challan first. Goods leave on an issued challan, and a draft can still change.",
    rule.STATUS_CANCELLED: "This challan is cancelled, so no goods move on it.",
}


def _bps(percent: Any) -> Optional[int]:
    try:
        return int(Decimal(str(percent)) * 100)
    except (InvalidOperation, ValueError):
        # No rate on the line, or text that is not one: the page leaves the rate blank rather than printing nil.
        return None


def _line(row: dict, *, is_supply: bool) -> dict:
    """A challan line as the page reads one. The rate is printed only where the movement is a supply (Rule 55(1)(vii)): on a job-work challan it is kept for FORM GST ITC-04
    and charges nothing. A provisional quantity says so (clause (v))."""
    words = str(row.get("description") or "")
    return {**row, "description": f"{words} (provisional quantity)" if row.get("quantity_is_provisional") else words,
            "gst_rate_bps": _bps(row.get("gst_rate_percent")) if is_supply else None}


def challan_pdf(said: dict, consigner: dict) -> tuple[bytes, str]:
    """(the three copies as one PDF, its file name). `said` is `sales_cycle_service.challan_particulars`' answer."""
    from pypdf import PdfReader, PdfWriter
    row = said["challan"]
    refused = NOT_ISSUED.get(str(row.get("status")))
    if refused:
        raise HTTPException(status_code=422, detail=refused)
    is_supply = str(row.get("reason")) in rule.REASONS_THAT_ARE_A_SUPPLY
    number = str(row.get("document_no") or "")
    page = {**row, "invoice_no": number, "invoice_date": row.get("document_date"), "amount_paise": row.get("taxable_paise") or 0, "supply_state_code": row.get("place_of_supply"),
            "lines": [_line(ln, is_supply=is_supply) for ln in said["lines"]]}
    out = PdfWriter()
    for copy in said["copies"]:
        document = supply_document.challan_document(row, legend=copy["legend"], reason=said["reason_label"], missing=said["missing"], is_supply=is_supply)
        out.append(PdfReader(io.BytesIO(pdf.render_challan_copy(page, consigner, document))))
    out.add_metadata({"/Title": f"Delivery Challan {number}"})
    body = io.BytesIO()
    out.write(body)
    return body.getvalue(), f"delivery-challan-{number.replace('/', '-')}.pdf"


def challan_pdf_response(said: dict, consigner: Optional[dict]) -> Response:
    body, name = challan_pdf(said, consigner or {})
    return Response(content=body, media_type="application/pdf", headers={"Content-Disposition": f'attachment; filename="{name}"'})

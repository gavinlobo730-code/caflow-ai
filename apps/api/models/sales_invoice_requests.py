"""What the sales-invoice routes are sent, beside `models/invoices.py` (the invoice and its lines)."""

from typing import Literal, Optional
from pydantic import BaseModel


class _BulkInvoicesIn(BaseModel):
    invoices: list[dict]
    #: The file's rates are the price of one unit INCLUDING GST (POST-A-587 (3)). Off unless the importer says so, so every
    #: existing file reads exactly as before.
    rates_include_gst: bool = False


class InclusiveRateIn(BaseModel):
    """What a person typed to have a GST-inclusive price worked back (POST-A-490). Paise and basis points, as everywhere."""
    client_id: str
    #: The figure typed, including GST: the price of one unit, or of the whole line, per `basis`.
    inclusive_paise: int
    basis: Literal["unit", "line"]
    quantity: float = 1.0
    gst_rate_bps: int
    #: The line's own discount as typed on the line, if it has one (the same two fields a line carries).
    discount_percent_bps: Optional[int] = None
    discount_paise: Optional[int] = None
    #: Whether the line carries compensation cess. Such a line is refused in words, not answered without the cess.
    has_cess: bool = False


# ---------------------------------------------------------------------------
# Phase 2 — Invoice Delivery
# ---------------------------------------------------------------------------
class _SendInvoiceBody(BaseModel):
    to_email: Optional[str] = None

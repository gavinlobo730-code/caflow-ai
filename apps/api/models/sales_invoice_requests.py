"""What the sales-invoice routes are sent, beside `models/invoices.py` (the invoice and its lines)."""

from typing import Literal, Optional
from pydantic import BaseModel, Field

from models.invoices import TcsIn
from models.iso_date import IsoDate
from models.said import fact


class _BulkInvoicesIn(BaseModel):
    invoices: list[dict]
    #: The file's rates are the price of one unit INCLUDING GST (POST-A-587 (3)). Off unless the importer says so, so every
    #: existing file reads exactly as before.
    rates_include_gst: bool = fact(False)


class InclusiveRateIn(BaseModel):
    """What a person typed to have a GST-inclusive price worked back (POST-A-490). Paise and basis points, as everywhere."""
    client_id: str
    #: The figure typed, including GST: the price of one unit, or of the whole line, per `basis`.
    inclusive_paise: int
    basis: Literal["unit", "line"]
    quantity: float = fact(1.0)
    gst_rate_bps: int
    #: The line's own discount as typed on the line, if it has one (the same two fields a line carries).
    discount_percent_bps: Optional[int] = None
    discount_paise: Optional[int] = None
    #: Whether the line carries compensation cess. Such a line is refused in words, not answered without the cess.
    has_cess: bool = fact(False)


class TcsPreviewIn(BaseModel):
    """An invoice still being typed, to have the income tax collected from its buyer worked out (POST-A-590)."""
    client_id: str
    customer_id: str = ""
    invoice_date: IsoDate
    #: The value of the supply, and that with its GST and cess, before rounding.
    taxable_paise: int = Field(ge=0)
    payable_paise: int = Field(ge=0)
    currency: Optional[str] = None
    supply_state_code: Optional[str] = None
    supply_type: Optional[str] = None
    invoice_type: Optional[str] = None
    destination_country: Optional[str] = None
    round_off_enabled: bool = False
    tcs: TcsIn


# ---------------------------------------------------------------------------
# Phase 2 — Invoice Delivery
# ---------------------------------------------------------------------------
class _SendInvoiceBody(BaseModel):
    to_email: Optional[str] = None

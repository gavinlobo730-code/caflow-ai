"""A client's own look for its own invoices, as a screen sends it (POST-B-207)."""
from typing import Optional

from pydantic import BaseModel, ConfigDict


class ClientInvoiceLookIn(BaseModel):
    """The whole form. A blank box takes the thing away."""
    model_config = ConfigDict(extra="forbid")

    tagline: Optional[str] = None
    accent_colour: Optional[str] = None
    bank_account_id: Optional[str] = None
    upi_id: Optional[str] = None
    footer_text: Optional[str] = None
    mail_opening: Optional[str] = None

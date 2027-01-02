"""What the purchase-bill routes are sent, beside `models/invoices.py` (the bill and its lines)."""

from typing import Literal, Optional
from pydantic import BaseModel, ConfigDict, Field, field_validator
from models.cost_centre import NamesACostCentre
from models.gst_period import PeriodMMYYYY
from models.said import fact


class BillInclusiveRateIn(BaseModel):
    """A price including GST typed for one bill line, to have the rate before GST worked back (POST-A-587). A bill line carries
    no discount, so there is none to send."""
    client_id: str
    #: The figure typed, including GST: the price of one unit, or of the whole line, per `basis`.
    inclusive_paise: int
    basis: Literal["unit", "line"]
    quantity: float = fact(1.0)
    gst_rate_bps: int
    #: Whether the line carries compensation cess. Such a line is refused in words, not answered without the cess.
    has_cess: bool = fact(False)


class NearDuplicateProbeIn(BaseModel):
    """What the bill form knows before it saves."""
    client_id: str
    vendor_id: str
    bill_no: Optional[str] = None
    bill_date: Optional[str] = None          # TOLERANT ON PURPOSE: a read-only advisory probe that never refuses; near_duplicate._as_date reads an unreadable date as none
    total_paise: int = 0


class _BulkPurchaseBillsIn(BaseModel):
    bills: list[dict]
    #: The file's rates are the price of one unit INCLUDING GST (POST-A-587 (3)). Off unless the importer says so, so every
    #: existing file reads exactly as before.
    rates_include_gst: bool = fact(False)


class BillFrom2BIn(BaseModel):
    """The ADDRESS of a GSTR-2B document, and nothing else (gst-13).

    No amount, no date and no rate is accepted: they come off the stored row
    and the kept file, so a caller cannot draft a bill the portal never
    carried. The five fields are the stored row's natural key
    (`uq_gstr2a_records_document`) with the client.
    """
    client_id: str
    #: MMYYYY — the reconciliation the row sits in, as the result returned it.
    period: PeriodMMYYYY
    section: str
    document_type: str
    supplier_gstin: str
    document_number: str


# ── What else the goods cost to get here (AS-2 par. 6, INV-05) ───────────────
#
# `apply_purchase_to_inventory` costs a receipt at the line's taxable value
# plus its s.17(5)-blocked tax and nothing else. AS-2 paragraph 6 puts freight
# inwards and other expenditure directly attributable to the acquisition in the
# cost of purchase too — so stock was carried at less than it cost and every
# later COGS was wrong with it.
#
# `domain/inventory/landed_cost.py` decides the basis and the split;
# `services/landed_cost_service.py` reads and writes. Nothing here decides.
class LandedCostIn(NamesACostCentre):
    """One charge — freight inward, insurance in transit, a clearing agent's fee.

    `description` is free text because AS-2 paragraph 6's category is open
    ("other expenditure directly attributable to the acquisition"), and a fixed
    list would refuse a real charge. `expense_account_id` is the account the
    charge ALREADY landed on, which the receipt journal relieves; nullable,
    because the same %Purchase% → %Expense% fallback the bill journal uses
    applies and a charge must never be refused for want of an account.
    """
    client_id: str
    description: str
    amount_paise: int
    expense_account_id: Optional[str] = None
    notes: Optional[str] = None

    @field_validator("description")
    @classmethod
    def says_what_it_is(cls, v: str) -> str:
        if not (v or "").strip():
            raise ValueError(
                "Say what the charge is. It goes into the cost of the stock and "
                "a CA reading the working months later has only this.")
        return v.strip()

    @field_validator("amount_paise")
    @classmethod
    def a_real_amount(cls, v: int) -> int:
        if int(v) <= 0:
            raise ValueError("A landed cost is a positive amount.")
        return int(v)


class LandedCostBasisIn(BaseModel):
    """How landed costs are split across the lines they covered.

    Recorded on the CLIENT (an accounting policy, applied consistently) or
    overridden on one BILL. `basis` of null clears a bill override; the
    permitted values come from `domain/inventory/landed_cost.py`.
    """
    client_id: str
    basis: Optional[str] = None
    bill_id: Optional[str] = None


class ItemMeasuresIn(BaseModel):
    """What one unit of each item weighs (`weight_kg`) or takes up (`volume_cbm`), typed on the bill whose freight is being shared (POST-B-224). A blank takes a figure away."""
    model_config = ConfigDict(extra="forbid")

    client_id: str
    name: Literal["weight_kg", "volume_cbm"]
    figures: dict[str, Optional[str]] = Field(max_length=500)

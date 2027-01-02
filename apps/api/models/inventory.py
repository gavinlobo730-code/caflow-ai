"""
Manual stock adjustment — physical count correction, damage, theft,
destruction, or free samples given away. The only inventory movement not
already driven by a sales invoice / purchase bill / credit note / debit
note (routers/inventory.py: POST /items/{id}/adjust).

CGST Act §17(5)(h): input tax credit must be reversed for goods lost,
stolen, destroyed, written off, or disposed of by way of gift or free
samples. That does NOT apply to a favourable physical-count surplus (stock
found, not lost) — reverse_itc is only meaningful when direction="decrease".
Whether a given write-off actually falls under §17(5)(h) is a judgment call
only the CA can make (e.g. damaged stock might still be sold at a discount
rather than written off) — this model never infers reverse_itc from reason;
the caller (the Inventory tab's adjustment form) suggests a default per
reason and always sends the CA-confirmed value explicitly.
"""
from decimal import Decimal

from pydantic import BaseModel, Field, field_validator
from typing import Literal, Optional
from models.iso_date import IsoDate, OptionalIsoDate
from models.said import fact

ADJUSTMENT_REASONS = {
    "physical_count_shortage",
    "physical_count_surplus",
    "damage",
    "theft_loss",
    "destroyed",
    "free_sample",
    "other",
}


class UnitsOnBill(BaseModel):
    """How many of the units being written off came on this bill."""
    bill_id: str
    quantity: float

    @field_validator("quantity")
    @classmethod
    def _as_the_ledger_keeps_it(cls, v: float) -> float:
        from domain.quantity import quantity_violation
        problem = quantity_violation(v)
        if problem or v <= 0:
            raise ValueError(problem or "Say how many units came on the bill.")
        return v


class WriteOffCreditIn(BaseModel):
    """The credit a write-off would give back (POST-B-223). `bills` left out means the oldest units on hand are taken; an empty list means they came on no bill here."""
    client_id: str
    quantity: float
    bills: Optional[list[UnitsOnBill]] = Field(default=None, max_length=100)
    itc_reversal_is_interstate: Optional[bool] = None

    @field_validator("quantity")
    @classmethod
    def _more_than_nothing(cls, v: float) -> float:
        from domain.quantity import quantity_violation
        problem = quantity_violation(v)
        if problem or v <= 0:
            raise ValueError(problem or "Say how many units are being written off.")
        return v

    def named(self) -> Optional[dict]:
        return units_by_bill(self.bills)


def units_by_bill(bills: Optional[list[UnitsOnBill]]) -> Optional[dict]:
    """{bill id: units}, or None where nobody has said. A bill named twice is added up."""
    if bills is None:
        return None
    out: dict = {}
    for b in bills:
        out[b.bill_id] = out.get(b.bill_id, Decimal(0)) + Decimal(str(b.quantity))
    return out


class StockAdjustmentIn(BaseModel):
    client_id: str
    adjustment_date: IsoDate  # YYYY-MM-DD
    quantity: float
    direction: str  # "increase" | "decrease"
    reason: str
    # CA-confirmed — only meaningful (and only ever applied) when
    # direction="decrease". CGST Act §17(5)(h).
    reverse_itc: bool = fact(False)
    # WHICH BILLS the goods came on (POST-B-223): the credit given back is
    # theirs, head by head. Left out, the oldest units on hand are taken.
    bills: Optional[list[UnitsOnBill]] = Field(default=None, max_length=100)
    # For the units that came on NO bill recorded here, whose amount is worked
    # at the item's own rate: were they bought from another State? None is
    # "not said", and where there are such units the write-off is refused until
    # it is (POST-A-998). The register row records which way it went.
    itc_reversal_is_interstate: Optional[bool] = None
    reference_no: Optional[str] = None
    notes: Optional[str] = None

    @field_validator("quantity")
    @classmethod
    def positive(cls, v: float) -> float:
        if v <= 0:
            raise ValueError("Adjustment quantity must be positive.")
        # Three decimals, because that is what NUMERIC(10,3) keeps and the money
        # is computed from what was TYPED — see domain/quantity.py (INV-09).
        from domain.quantity import quantity_violation
        problem = quantity_violation(v)
        if problem:
            raise ValueError(problem)
        return v

    @field_validator("direction")
    @classmethod
    def valid_direction(cls, v: str) -> str:
        if v not in ("increase", "decrease"):
            raise ValueError("direction must be 'increase' or 'decrease'.")
        return v

    @field_validator("reason")
    @classmethod
    def valid_reason(cls, v: str) -> str:
        if v not in ADJUSTMENT_REASONS:
            raise ValueError(f"reason must be one of {sorted(ADJUSTMENT_REASONS)}.")
        return v


class NrvWritedownIn(BaseModel):
    """Write inventory down to net realisable value (routers/inventory.py:
    POST /items/{id}/writedown). AS-2 / Ind AS 2 / ICDS-II require
    inventory to be carried at the LOWER of cost or net realisable value —
    a value-only correction, quantity never changes. A no-op if NRV x the
    quantity on hand (rounded half up) is not below the carrying value on
    the stock ledger (inventory stays at cost, the normal case). The test
    is on the carrying value, not on the rounded average cost."""
    client_id: str
    writedown_date: IsoDate  # YYYY-MM-DD
    nrv_per_unit_paise: int
    reference_no: Optional[str] = None
    notes: Optional[str] = None

    @field_validator("nrv_per_unit_paise")
    @classmethod
    def non_negative(cls, v: int) -> int:
        if v < 0:
            raise ValueError("nrv_per_unit_paise must be non-negative.")
        return v


class NrvWritedownPreviewIn(BaseModel):
    """Ask what a write-down to this NRV would do, without doing it (routers/inventory.py:
    POST /items/{id}/writedown-preview). The same two inputs the write takes that the answer depends on."""
    client_id: str
    nrv_per_unit_paise: int

    @field_validator("nrv_per_unit_paise")
    @classmethod
    def non_negative(cls, v: int) -> int:
        if v < 0:
            raise ValueError("nrv_per_unit_paise must be non-negative.")
        return v


# ── The cross-item NRV review (POST-A-111) ──────────────────────────────────
# One sheet for the register, not one modal per item. Each line is an NRV the
# CA estimated for one item; nothing here carries a figure the server works
# out (the carrying value, the write-down), and nothing is defaulted: an item
# with no line is not written down.

class NrvReviewLineIn(BaseModel):
    service_catalogue_id: str
    nrv_per_unit_paise: int

    @field_validator("nrv_per_unit_paise")
    @classmethod
    def non_negative(cls, v: int) -> int:
        if v < 0:
            raise ValueError("nrv_per_unit_paise must be non-negative.")
        return v


class NrvReviewSheetIn(BaseModel):
    """Ask what the NRVs typed so far would do (POST /api/inventory/nrv-review/preview). No lines is the sheet as it stands."""
    client_id: str
    lines: list[NrvReviewLineIn] = []


class NrvReviewPostIn(BaseModel):
    """Post the reviewed lines as write-downs under one reference (POST /api/inventory/nrv-review/post)."""
    client_id: str
    writedown_date: IsoDate  # YYYY-MM-DD
    lines: list[NrvReviewLineIn]
    reference_no: Optional[str] = None
    notes: Optional[str] = None


# ── The physical count (INV-08) ──────────────────────────────────────────────
# One session, not a hundred adjustments. The variance is DERIVED — nothing
# here carries one — and the s.17(5)(h) decision is per line and tri-state:
# None means the CA has not decided, which is not False.

class StockCountOpenIn(BaseModel):
    client_id: str
    count_date: OptionalIsoDate = None     # YYYY-MM-DD; defaults to today in IST
    reference_no: Optional[str] = None   # defaults to PC-<date>
    notes: Optional[str] = None


class StockCountEntryIn(BaseModel):
    service_catalogue_id: str
    #: None means NOT COUNTED and is deliberately not zero — a zero count
    #: writes the whole of an item's stock off.
    counted_qty_units: Optional[float] = None
    #: CGST Act s.17(5)(h). None means the CA has not decided; a SHORTAGE with
    #: no decision cannot post.
    reverse_itc: Optional[bool] = None
    itc_reversal_is_interstate: Optional[bool] = None
    notes: Optional[str] = None

    @field_validator("counted_qty_units")
    @classmethod
    def three_decimals(cls, v: Optional[float]) -> Optional[float]:
        if v is None:
            return None
        if v < 0:
            raise ValueError("A counted quantity cannot be negative.")
        from domain.quantity import quantity_violation
        problem = quantity_violation(v)
        if problem:
            raise ValueError(problem)
        return v


class StockCountSaveIn(BaseModel):
    client_id: str
    entries: list[StockCountEntryIn]



class CostingPolicyIn(BaseModel):
    """Record the client's cost formula — AS-2 paragraph 16 (INV-02).

    `effective_from` is REQUIRED in substance and optional in the model, so
    the refusal that explains why comes from `domain/inventory/costing.py`
    with the statutory reasoning attached rather than from a Pydantic
    "field required". A CA who leaves the date blank needs to read the
    sentence about AS-5 paragraph 29, not a validation error.

    There is no `method` validator here for the same reason: the two
    permitted formulas, and the refusal naming why standard cost is not a
    third, live in the domain module. A `Literal` here would be a second
    list of them.
    """
    client_id: str
    method: str
    effective_from: OptionalIsoDate = None  # YYYY-MM-DD


class StockEffectRetryIn(BaseModel):
    """Complete the stock effect of one issued document (POST-A-092). The kind is closed on the four documents that move stock."""
    client_id: str
    kind: Literal["sales_invoice", "purchase_bill", "credit_note", "debit_note"]
    document_id: str

    @field_validator("document_id")
    @classmethod
    def _document_id_is_an_id(cls, value: str) -> str:
        """An id the database cannot read is a 422 with a sentence, not a failed query that reads as a server fault."""
        import uuid
        try:
            uuid.UUID(str(value))
        except (ValueError, AttributeError, TypeError):
            raise ValueError("document_id must be the document's id.") from None
        return str(value)


class StockEffectSettleIn(StockEffectRetryIn):
    """Mark one issued document's stock effect as settled by hand (POST-A-092): the same document key as a retry, and the reason the CA gives.
    The reason is judged by `domain/inventory/stock_settlement.reason_problem` at the route, so one speaker words the refusal."""
    reason: str

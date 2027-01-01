"""Request models for the sales cycle BEFORE the tax invoice (SALES-21).

Every one of these documents is validated at BOTH doors — create and update —
because a validator on one door is one PATCH away from being none, which is
the shape ACC-25 and GST-29 both turned out to be.
"""
from __future__ import annotations

from datetime import date
from typing import Literal, Optional

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from core.ist_clock import ist_today
from models.iso_date import IsoDate, OptionalIsoDate, PatchIsoDate, a_real_date
from models.said import fact
from domain.gst import delivery_challan as dc
from domain.gst.gstin import problem_with
from domain.gst.itc_04 import FORM_STATE_CODES
from domain.gst.invoice_series import format_violation
from domain.gst.validator import VALID_STATE_CODES
from domain.quantity import quantity_violation
from domain.sales import order_cycle as oc


def _document_no(v: str) -> str:
    """Rule 46(b)'s shape, imposed on documents the rule does not reach.

    A quotation becomes an invoice, and a number that cannot be a tax-invoice
    number is a conversion that fails at the last step — after the customer
    has the quotation. Rule 55(1) puts the SAME sixteen-character limit on a
    delivery challan, where it is the rule itself rather than a convenience.
    """
    v = (v or "").strip()
    if not v:
        raise ValueError("The document number cannot be blank.")
    violation = format_violation(v)
    if violation:
        raise ValueError(violation)
    return v


def _state(v):
    if v is None or v == "":
        return None
    code = str(v).strip()
    if code not in VALID_STATE_CODES:
        raise ValueError(
            f"{code!r} is not a state code. The place of supply is a two-digit "
            f"state code (the State's code that begins a GSTIN, CGST Rule 10(1); "
            f"96 is a place outside India).")
    return code


def _gstin(v):
    """The COUNTERPARTY's GSTIN, check digit and all.

    GST-29's lesson: a valid-SHAPED wrong GSTIN sends the credit to whoever it
    names, and on the sales side that is a stranger, correctable only by an
    amendment inside the s.37(3) window. A quotation's GSTIN becomes the
    invoice's, so it is checked here rather than at the end of the chain.
    """
    if v is None or v == "":
        return None
    problem = problem_with(str(v).strip().upper())
    if problem:
        raise ValueError(problem)
    return str(v).strip().upper()


class CycleInclusiveRateIn(BaseModel):
    """A price including GST typed on a quotation, order or delivery challan line, to be worked back to the rate before GST
    (POST-A-587 (2)). The cycle form's lines carry no discount and no cess, so neither is asked; a price of one unit only."""
    client_id: str
    inclusive_paise: int
    quantity: float = fact(1.0)
    gst_rate_bps: int

    @field_validator("quantity")
    @classmethod
    def _qty(cls, v: float) -> float:
        # The line this answers is saved in a NUMERIC(10,3) quantity column, so the question is asked of the same rule
        # the line's own door asks (INV-09): a fourth decimal would answer for a line that cannot be stored.
        if v <= 0:
            raise ValueError("quantity must be positive.")
        problem = quantity_violation(v)
        if problem:
            raise ValueError(problem)
        return v


class PreInvoiceLineIn(BaseModel):
    """One line of a quotation, proforma, order or challan."""
    model_config = ConfigDict(from_attributes=True)

    description: str
    hsn_sac: Optional[str] = None
    quantity: float = fact(1.0)
    unit: Optional[str] = None
    rate_paise: int = 0
    gst_rate_percent: float = fact(18.0)

    @field_validator("gst_rate_percent")
    @classmethod
    def _gst_rate_is_a_rate(cls, v: float) -> float:
        """Delegates to `domain/gst/rate_bounds` — one level of indirection, the
        shape `models/invoices._validate_quantity` already uses, so the rule
        lives once and a reader here is pointed at it."""
        from domain.gst.rate_bounds import rate_percent_violation
        problem = rate_percent_violation(v)
        if problem:
            raise ValueError(problem)
        return v
    # None is "not said": the HSN or SAC code answers, and where it cannot the line is refused (domain/gst/goods_or_services.each_line_said).
    is_service: Optional[bool] = None
    service_catalogue_id: Optional[str] = None
    # CGST s.15(3)(a). Present here because a quotation that offered a discount
    # and an invoice that did not is the commonest complaint a customer makes.
    discount_percent_bps: Optional[int] = None
    discount_paise: Optional[int] = None
    # GST (Compensation to States) Act s.8(2), both limbs.
    cess_rate_bps: Optional[int] = None
    cess_specific_paise_per_unit: Optional[int] = None
    # Rule 55(1)(v), and only meaningful on a challan. Carried on the shared
    # line model because a quotation converted to a challan keeps its lines.
    quantity_is_provisional: bool = False
    # Which order line this delivers against, on a challan raised from an order.
    order_line_id: Optional[str] = None

    @field_validator("description")
    @classmethod
    def _described(cls, v: str) -> str:
        if not (v or "").strip():
            raise ValueError("Every line needs a description.")
        return v.strip()

    @field_validator("quantity")
    @classmethod
    def _qty(cls, v: float) -> float:
        if v <= 0:
            raise ValueError("quantity must be positive.")
        problem = quantity_violation(v)
        if problem:
            raise ValueError(problem)
        return v

    @field_validator("rate_paise")
    @classmethod
    def _rate(cls, v: int) -> int:
        if v < 0:
            raise ValueError("rate_paise must be non-negative.")
        return v

    @field_validator("discount_percent_bps")
    @classmethod
    def _disc_pct(cls, v):
        if v is not None and (v < 0 or v > 10_000):
            raise ValueError("discount_percent_bps must be between 0 and 10000.")
        return v

    @field_validator("discount_paise", "cess_rate_bps",
                     "cess_specific_paise_per_unit")
    @classmethod
    def _non_negative(cls, v):
        if v is not None and v < 0:
            raise ValueError("This figure must be non-negative.")
        return v


class _PreInvoiceHeader(BaseModel):
    document_no: str
    document_date: IsoDate
    customer_name: Optional[str] = None
    customer_gstin: Optional[str] = None
    place_of_supply: Optional[str] = None
    supply_state_code: Optional[str] = None
    #: Not sent: the two States on record say (services/tax_heads_service). Sent, it is the person's own word.
    is_inter_state: Optional[bool] = None
    currency: Optional[str] = None
    notes: Optional[str] = None
    # Document-level s.15(3)(a) discount, allocated pro-rata across the lines
    # before tax — the same treatment the invoice gives it, because GST is
    # charged per line at the line's own rate.
    discount_percent_bps: Optional[int] = None
    discount_paise: Optional[int] = None

    @field_validator("document_no")
    @classmethod
    def _no(cls, v: str) -> str:
        return _document_no(v)

    @field_validator("place_of_supply", "supply_state_code")
    @classmethod
    def _pos(cls, v):
        return _state(v)

    @field_validator("customer_gstin")
    @classmethod
    def _gst(cls, v):
        return _gstin(v)

    @model_validator(mode="after")
    def _states_agree(self):
        # SALES-31's rule, on the document that becomes the invoice. A request
        # whose two state fields disagree is refused rather than silently
        # resolved one way, because which one the caller meant is unknowable.
        a, b = self.place_of_supply, self.supply_state_code
        if a and b and a != b:
            raise ValueError(
                f"place_of_supply {a!r} and supply_state_code {b!r} disagree. "
                f"Send one, or send two that agree.")
        return self


class QuotationIn(_PreInvoiceHeader):
    """A quotation or a proforma invoice. NEITHER IS A TAX INVOICE."""
    client_id: str
    customer_id: str
    kind: str = oc.KIND_QUOTATION
    valid_until: OptionalIsoDate = None
    lines: list = []

    @field_validator("kind")
    @classmethod
    def _kind(cls, v: str) -> str:
        k = (v or "").strip().lower()
        if k not in oc.QUOTE_KINDS:
            raise ValueError(
                f"kind must be one of {', '.join(oc.QUOTE_KINDS)} — a quotation "
                f"is an offer and a proforma invoice is the same offer "
                f"formatted for a payment. Neither is a tax invoice.")
        return k

    @model_validator(mode="after")
    def _has_lines(self):
        if not self.lines:
            raise ValueError("A quotation needs at least one line.")
        return self


class QuotationUpdateIn(BaseModel):
    """Amend a quotation. Every field optional; `None` means unchanged."""
    document_no: Optional[str] = None
    document_date: PatchIsoDate = None
    valid_until: PatchIsoDate = None
    status: Optional[str] = None
    customer_name: Optional[str] = None
    customer_gstin: Optional[str] = None
    place_of_supply: Optional[str] = None
    supply_state_code: Optional[str] = None
    is_inter_state: Optional[bool] = None
    notes: Optional[str] = None
    discount_percent_bps: Optional[int] = None
    discount_paise: Optional[int] = None
    #: An empty list REPLACES the lines with none, which is refused by the
    #: service; `None` means leave them alone.
    lines: Optional[list] = None

    @field_validator("document_no")
    @classmethod
    def _no(cls, v):
        return _document_no(v) if v is not None else None

    @field_validator("place_of_supply", "supply_state_code")
    @classmethod
    def _pos(cls, v):
        return _state(v)

    @field_validator("customer_gstin")
    @classmethod
    def _gst(cls, v):
        return _gstin(v)

    @field_validator("status")
    @classmethod
    def _status(cls, v):
        if v is None:
            return None
        if v not in oc.QUOTE_STATUSES:
            raise ValueError(f"status must be one of {', '.join(oc.QUOTE_STATUSES)}.")
        return v


class SalesOrderIn(_PreInvoiceHeader):
    """The customer's acceptance. CGST s.7 charges a supply; this is a promise."""
    client_id: str
    customer_id: str
    customer_po_no: Optional[str] = None
    customer_po_date: OptionalIsoDate = None
    expected_delivery_date: OptionalIsoDate = None
    quotation_id: Optional[str] = None
    lines: list = []

    @model_validator(mode="after")
    def _has_lines(self):
        if not self.lines:
            raise ValueError("A sales order needs at least one line.")
        return self


class SalesOrderUpdateIn(BaseModel):
    document_no: Optional[str] = None
    document_date: PatchIsoDate = None
    customer_po_no: Optional[str] = None
    customer_po_date: PatchIsoDate = None
    expected_delivery_date: PatchIsoDate = None
    status: Optional[str] = None
    customer_name: Optional[str] = None
    customer_gstin: Optional[str] = None
    place_of_supply: Optional[str] = None
    supply_state_code: Optional[str] = None
    is_inter_state: Optional[bool] = None
    notes: Optional[str] = None
    discount_percent_bps: Optional[int] = None
    discount_paise: Optional[int] = None
    lines: Optional[list] = None

    @field_validator("document_no")
    @classmethod
    def _no(cls, v):
        return _document_no(v) if v is not None else None

    @field_validator("place_of_supply", "supply_state_code")
    @classmethod
    def _pos(cls, v):
        return _state(v)

    @field_validator("customer_gstin")
    @classmethod
    def _gst(cls, v):
        return _gstin(v)

    @field_validator("status")
    @classmethod
    def _status(cls, v):
        if v is None:
            return None
        if v not in oc.ORDER_STATUSES:
            raise ValueError(f"status must be one of {', '.join(oc.ORDER_STATUSES)}.")
        return v


class SendTradeDocumentIn(BaseModel):
    """Send a quotation, a proforma invoice or a purchase order (POST-B-204). No address means the one on the customer's or supplier's record."""
    model_config = ConfigDict(extra="forbid")

    to_email: Optional[str] = None


class DeliveryChallanIn(BaseModel):
    """CGST Rule 55 — goods moved without a tax invoice.

    DELIBERATELY NOT a subclass of `_PreInvoiceHeader`. A challan's
    counterparty is the CONSIGNEE, which Rule 55(1)(iii) names as its own
    particular and which is often not the customer at all — a job-work
    despatch goes to a vendor and a movement "other than by way of supply" may
    go to the client's own second premises. Inheriting `customer_name`,
    `customer_gstin` and the s.15(3)(a) document discount would put four
    fields on the model that Rule 55 has no place for, and a caller filling
    one in would have it silently dropped.
    """
    client_id: str
    #: NULLABLE on purpose, for the reason above.
    customer_id: Optional[str] = None
    vendor_id: Optional[str] = None
    document_no: str
    document_date: IsoDate
    reason: str
    goods_kind: Optional[str] = None
    extended_to: Optional[str] = None
    sales_invoice_id: Optional[str] = None
    order_id: Optional[str] = None
    consignee_name: Optional[str] = None
    consignee_gstin: Optional[str] = None
    consignee_address: Optional[str] = None
    transporter_name: Optional[str] = None
    transporter_id: Optional[str] = None
    vehicle_no: Optional[str] = None
    place_of_supply: Optional[str] = None
    #: Not sent: the two States on record say (services/tax_heads_service). Sent, it is the person's own word.
    is_inter_state: Optional[bool] = None
    notes: Optional[str] = None
    lines: list = []

    @field_validator("document_no")
    @classmethod
    def _no(cls, v: str) -> str:
        return _document_no(v)

    @field_validator("place_of_supply")
    @classmethod
    def _pos(cls, v):
        return _state(v)

    @field_validator("reason")
    @classmethod
    def _reason(cls, v: str) -> str:
        r = (v or "").strip().lower()
        if r not in dc.REASONS:
            raise ValueError(
                "A delivery challan states which of Rule 55's movements it "
                "covers: " + ", ".join(dc.REASONS) + ".")
        return r

    @field_validator("goods_kind")
    @classmethod
    def _goods_kind(cls, v):
        if v is None or v == "":
            return None
        k = str(v).strip().lower()
        if k not in dc.GOODS_KINDS:
            raise ValueError(
                "goods_kind is one of " + ", ".join(dc.GOODS_KINDS) + " — CGST "
                "s.143 runs one year for inputs and three for capital goods, "
                "and moulds, dies, jigs, fixtures and tools are outside both.")
        return k

    @field_validator("consignee_gstin")
    @classmethod
    def _consignee_gst(cls, v):
        return _gstin(v)

    @model_validator(mode="after")
    def _rule_55_shape(self):
        if not self.lines:
            raise ValueError("A delivery challan needs at least one line.")
        # The database CHECKs both of these too. They are refused HERE as well
        # so the CA gets the sentence rather than a constraint-violation 500 —
        # and so the rule is stated where a reader of the model can see it.
        if self.goods_kind and self.reason != dc.REASON_JOB_WORK:
            raise ValueError(
                "Only a job-work movement carries a kind of goods: CGST s.143 "
                "reaches goods sent to a job worker and nothing else, so "
                "recording one here would assert a clock that does not run.")
        if self.extended_to and self.reason != dc.REASON_JOB_WORK:
            raise ValueError(
                "An extension under the proviso to s.143(1) applies to a "
                "job-work movement only.")
        return self


class DeliveryChallanUpdateIn(BaseModel):
    """Amend a challan. `None` means unchanged.

    `reason`, `order_id`, `customer_id` and `vendor_id` are absent on purpose
    and recorded in the editability guard's immutable map with their reasons.
    """
    document_no: Optional[str] = None
    document_date: Optional[str] = None
    status: Optional[str] = None
    goods_kind: Optional[str] = None
    #: When the goods came back. This is the field the whole s.143 clock turns
    #: off, so it is on the update door and never on create: a challan is made
    #: as a draft and issued when the goods LEAVE.
    received_back_on: Optional[str] = None
    extended_to: Optional[str] = None
    sales_invoice_id: Optional[str] = None
    consignee_name: Optional[str] = None
    consignee_gstin: Optional[str] = None
    consignee_address: Optional[str] = None
    transporter_name: Optional[str] = None
    transporter_id: Optional[str] = None
    vehicle_no: Optional[str] = None
    place_of_supply: Optional[str] = None
    is_inter_state: Optional[bool] = None
    notes: Optional[str] = None
    lines: Optional[list] = None

    @field_validator("document_no")
    @classmethod
    def _no(cls, v):
        return _document_no(v) if v is not None else None

    @field_validator("document_date", "extended_to")
    @classmethod
    def _days_when_sent(cls, v, info):
        """Real days, stored as the canonical day (PRE-A-015, seventeenth slice). The route reads this PATCH without what was not sent (`None` means unchanged), so a blank date read
        as absent would be dropped and a success reported, and one written as it came would reach a DATE column: it is refused in a sentence, and an omitted one stays omitted."""
        return None if v is None else a_real_date(v, info.field_name)

    @field_validator("received_back_on")
    @classmethod
    def _the_goods_are_back(cls, v):
        """The day the goods came back has happened by the time it is recorded, so it is not after today in India. The day they went out is the challan's, which this model does not
        hold: `sales_cycle_service.update_challan` compares the two, through the same rule (`delivery_challan.goods_back_problem`)."""
        if v is None:
            return None
        day = a_real_date(v, "received_back_on")
        problem = dc.goods_back_problem(None, date.fromisoformat(day), ist_today())
        if problem:
            raise ValueError(problem)
        return day

    @field_validator("place_of_supply")
    @classmethod
    def _pos(cls, v):
        return _state(v)

    @field_validator("consignee_gstin")
    @classmethod
    def _gst(cls, v):
        return _gstin(v)

    @field_validator("goods_kind")
    @classmethod
    def _goods_kind(cls, v):
        if v is None or v == "":
            return None
        k = str(v).strip().lower()
        if k not in dc.GOODS_KINDS:
            raise ValueError("goods_kind is one of " + ", ".join(dc.GOODS_KINDS) + ".")
        return k

    @field_validator("status")
    @classmethod
    def _status(cls, v):
        if v is None:
            return None
        if v not in oc.CHALLAN_STATUSES:
            raise ValueError(f"status must be one of {', '.join(oc.CHALLAN_STATUSES)}.")
        return v


class ChallanReturnIn(BaseModel):
    """One lot of goods sent for job work — CGST Rule 45(3), ITC-04 Table 5
    (GST-30, migration 462; its three kinds, POST-C-043, migration 914).

    `lot_kind` says which part of Table 5 it is: back from the job worker it was
    sent to (5A, what a lot with no word is), back from another job worker (5B,
    who is then named by GSTIN or State), or supplied from a job worker's
    premises (5C, on the client's own invoice, whose number and date the form
    makes mandatory; `quantity_returned` is then the quantity supplied and
    `returned_on` the day it was).

    Recorded against the challan LINE the goods were sent on, because that is
    the grain the form asks for and the one the s.143 balance is kept at.
    `quantity_returned` and `quantity_lost_or_wasted` are both quantities and
    both ask `quantity_violation`: they land in NUMERIC(10,3) columns, and a
    fourth decimal is accepted by Postgres and silently rounded.

    THE JOB WORKER'S OWN CHALLAN AND THE NATURE OF THE WORK ARE OPTIONAL. A
    return is worth recording from a bare "the goods are back" before the job
    worker's paperwork is in hand, and the statement names each one still
    missing rather than printing a blank. The job worker's challan number is
    NOT held to Rule 55(1)'s sixteen characters: it is somebody else's document
    — the reasoning `opening_documents` gives for not checking a carried-over
    invoice number against Rule 46(b).
    """
    client_id: str
    challan_line_id: str
    returned_on: str
    quantity_returned: float = 0.0
    quantity_lost_or_wasted: float = 0.0
    job_worker_challan_no: Optional[str] = None
    job_worker_challan_date: Optional[str] = None
    nature_of_job_work: Optional[str] = None
    lot_kind: Literal["back_from_the_same_worker", "back_from_another_worker", "supplied_from_the_premises"] = fact("back_from_the_same_worker")
    other_worker_name: Optional[str] = Field(None, max_length=200)
    other_worker_gstin: Optional[str] = None
    other_worker_state_code: Optional[str] = None
    supply_invoice_no: Optional[str] = Field(None, max_length=40)
    supply_invoice_date: Optional[str] = None
    notes: Optional[str] = None

    @field_validator("supply_invoice_date")
    @classmethod
    def _invoice_date(cls, v):
        return None if v in (None, "") else a_real_date(v, "supply_invoice_date")

    @field_validator("other_worker_gstin")
    @classmethod
    def _worker_gstin(cls, v):
        v = (v or "").strip().upper() or None
        problem = problem_with(v) if v else None
        if problem:
            raise ValueError(problem)
        return v

    @field_validator("other_worker_state_code")
    @classmethod
    def _worker_state(cls, v):
        v = (v or "").strip() or None
        if v and v not in FORM_STATE_CODES:
            raise ValueError(f"The GST department's ITC-04 tool offers no State with the code {v}. Pick the job worker's State.")
        return v

    @field_validator("returned_on")
    @classmethod
    def _returned_on(cls, v):
        """A real day, stored as the canonical day: it was cut to its first ten characters, so "2026-08-201" read as another day (PRE-A-015, seventeenth slice). That it is not after today
        and not before the goods went out is judged where the challan is known (`itc_04_service.record_return`)."""
        return a_real_date(v, "returned_on")

    @field_validator("job_worker_challan_date")
    @classmethod
    def _jw_date(cls, v):
        return None if v in (None, "") else a_real_date(v, "job_worker_challan_date")

    @field_validator("quantity_returned", "quantity_lost_or_wasted")
    @classmethod
    def _quantities(cls, v: float) -> float:
        if v < 0:
            raise ValueError("A quantity cannot be negative.")
        problem = quantity_violation(v)
        if problem:
            raise ValueError(problem)
        return v

    @field_validator("job_worker_challan_no", "nature_of_job_work", "notes", "other_worker_name", "supply_invoice_no")
    @classmethod
    def _text(cls, v):
        v = (v or "").strip()
        return v or None

    @model_validator(mode="after")
    def _something_moved(self):
        if not (self.quantity_returned > 0 or self.quantity_lost_or_wasted > 0):
            raise ValueError(
                "A return that returns nothing and wastes nothing records nothing — "
                "give the quantity that came back, or the quantity lost or wasted.")
        return self

    @model_validator(mode="after")
    def _the_kind_says_what_it_needs(self):
        """Each kind of lot carries its own particulars and no other's (the table's own checks, migration 914, in words)."""
        worker = self.other_worker_gstin or self.other_worker_state_code
        if self.lot_kind == "back_from_another_worker" and not worker:
            raise ValueError("Name the other job worker by GSTIN, or by State if they are not registered. The form asks for one of them.")
        if self.lot_kind == "back_from_the_same_worker" and (worker or self.other_worker_name):
            raise ValueError("Another job worker is named, so say the goods came back from another job worker.")
        if self.lot_kind == "supplied_from_the_premises":
            if not (self.supply_invoice_no and self.supply_invoice_date):
                raise ValueError("Give the number and date of the client's own invoice for the supply. The form makes both mandatory.")
            if self.job_worker_challan_no or self.job_worker_challan_date:
                raise ValueError("Goods supplied from the job worker's premises go on the client's own invoice, so leave the job worker's challan out.")
            if self.other_worker_name and not worker:
                raise ValueError("Give the GSTIN or the State of the job worker the goods were supplied from.")
        elif self.supply_invoice_no or self.supply_invoice_date:
            raise ValueError("An invoice is named, so say the goods were supplied from the job worker's premises.")
        if self.other_worker_gstin:
            self.other_worker_state_code = None           # the GSTIN carries the State
        return self


class ChallanLotRetractIn(BaseModel):
    """A lot recorded on FORM GST ITC-04 by mistake is taken back (POST-A-418, migration 651). The client is asserted for access and is what the lot is looked up under; the reason is kept with the
    retracted row and may not be blank."""
    client_id: str
    reason: str = Field(..., min_length=1, max_length=500)

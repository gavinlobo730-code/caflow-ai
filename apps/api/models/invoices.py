"""
Pydantic request models for sales invoices, purchase bills, receipts, and payments.
CGST Act §31: Tax invoice mandatory fields.
IGST §§7 and 8 (CGST s.2(64)-(65)): CGST+SGST (intra-state), IGST (inter-state).
All monetary values in integer paise.
"""
import uuid

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from domain.attachments import AttachmentError, parse_attachments
from domain.gst import inward_untaxed as _inward_untaxed
from domain.gst import other_charges, supply_document
from domain.gst import uqc as _uqc
from typing import ClassVar, FrozenSet, Literal, Optional, Any
from decimal import Decimal
from domain.money_sentence import amount_text
from models.cost_centre import NamesACostCentre
from models.iso_date import IsoDate, OptionalIsoDate, PatchIsoDate, a_day_that_has_happened
from models.said import fact

# CGST Rule 46(b): a tax invoice's serial number must be a consecutive serial
# number not exceeding sixteen characters, using only alphabets, numerals, and
# the special characters '-' and '/'.
#
# THE RULE IS NOT WRITTEN HERE. It lives in domain/gst/invoice_series.py, which
# this delegates to, because there used to be three copies of the same regex —
# this one, the router's, and the browser's — and a rule with three spellings
# has three chances to drift. Two remain and they are pinned to each other by
# tests/fixtures/invoice_number.json, the same arrangement GSTIN has.
#
# What this layer adds is NORMALISATION: it returns the trimmed value, so a
# number that arrives padded is stored clean rather than merely accepted.
#
# The numbering SCHEME is no longer entirely the CA's to remember. Since
# 2026-09-12 (SALES-12) the firm's own invoice_settings suggest the next number
# and services/sales_numbering_service.py serves it; what is written is still
# whatever the request carries, so this validator's job is unchanged.
# Per-client uniqueness is checked separately in services/sales_invoices,
# which needs DB access this pure model layer doesn't have.


def _validate_state_code(v, *, field: str):
    """A GST state code, or a refusal naming what it decides.

    CGST Rule 46(n) makes the place of supply a particular of the tax invoice,
    and it is what puts the line in a GSTR-1 bucket and decides IGST against
    CGST+SGST. `ReceiptIn.place_of_supply` has been validated since GST-15 and
    the invoice's two spellings of the same field were not (SALES-31), so a
    typo reached the document, the ledger and the return.
    """
    if v is None:
        return None
    v = str(v).strip()
    if not v:
        return None
    from domain.gst.validator import VALID_STATE_CODES
    if v not in VALID_STATE_CODES:
        raise ValueError(
            f"'{v}' is not a GST state code. The place of supply decides IGST "
            "against CGST+SGST and which GSTR-1 table the invoice lands in, so "
            "it cannot be a free string.")
    return v


def registration_choice(v: Optional[str]) -> Optional[str]:
    """The GST registration a document is issued or received under, as the person chose it (POST-B-091): upper-cased and trimmed, a
    blank is no choice (the client's main registration). Its shape is not judged here: whether the client HOLDS it is the stricter
    question, asked by `services/document_registration`, and a number the client does not hold is refused there whatever its shape."""
    if v is None:
        return None
    v = str(v).strip().upper()
    return v or None


def _validate_invoice_no_shape(v: str) -> str:
    from domain.gst.invoice_series import format_violation
    v = (v or "").strip()
    problem = format_violation(v)
    if problem:
        raise ValueError(problem)
    return v


def _validate_quantity(v: float) -> float:
    """Three decimals, because NUMERIC(10,3) is what every quantity column in
    this schema keeps (migrations 050, 188, 210) and the line's money is
    computed from what was TYPED. `domain/quantity.py` carries the reasoning and
    the wording; both line models delegate to it rather than each carrying a
    rule (INV-09)."""
    from domain.quantity import quantity_violation
    problem = quantity_violation(v)
    if problem:
        raise ValueError(problem)
    return v


def _validate_gst_rate_percent(v: float) -> float:
    """Bounded, not enumerated — `domain/gst/rate_bounds` carries the reasoning
    and the wording, and every line model delegates to it rather than each
    keeping a rule (SALES-35). A list of allowed slabs here would be the
    central rate table CLAUDE.md says not to build, and would refuse a rate a
    Council notification adds."""
    from domain.gst.rate_bounds import rate_percent_violation
    problem = rate_percent_violation(v)
    if problem:
        raise ValueError(problem)
    return v


class InvoiceLineIn(BaseModel):
    """Single line on a sales invoice or purchase bill."""
    description: str
    hsn_sac: Optional[str] = None
    quantity: float = fact(1.0)
    # Unit of measure (UQC), e.g. "NOS", "KGS", "HRS" — CGST Rule 46(i). The
    # client_sales_invoice_lines column and the create/update insert path
    # (services/sales_invoices: `ln.get("unit", "NOS")`) already existed;
    # this field was the missing link — without it Pydantic silently dropped
    # any `unit` the frontend sent, so every line fell back to "NOS".
    unit: Optional[str] = None
    rate_paise: int
    gst_rate_percent: float = fact(18.0)

    @field_validator("gst_rate_percent")
    @classmethod
    def _gst_rate_is_a_rate(cls, v: float) -> float:
        return _validate_gst_rate_percent(v)
    #: Whether this line is a supply of SERVICES. THREE STATES, and the third is
    #: `None` (migration 411). It was `bool = False`, so a caller who said
    #: nothing was recorded as having said GOODS — and until 411 the column did
    #: not exist at all, so every value was discarded either way.
    #:
    #: The default matters now because something reads it: the e-invoice
    #: portal makes quantity and Unit Quantity Code mandatory for GOODS and
    #: optional for services, so `False` by omission demands a UQC on every
    #: professional's fee line. `PurchaseBillLineIn` deliberately KEEPS
    #: `bool = False`, because `purchase_bill_lines.is_service` is NOT NULL
    #: with a default and has been written by a door that sets it since it was
    #: created — a different column with a different history.
    is_service: Optional[bool] = None
    # Which service_catalogue preset (if any) this line was picked from —
    # pure traceability for the Products & Services delete-guard (real
    # "is this used on any invoice" check, mirroring how customer deletion
    # already checks real linked records). Never read by any GST/journal
    # computation directly: the line's own description/hsn_sac/rate are
    # always the authoritative values, copied at pick time. Shared by Sales
    # Invoices, Credit Notes and Debit Notes (all reuse this model) — for
    # goods items it's also how services/inventory_service.py identifies a
    # line as a stock movement for a specific product (migrations 184/188/189).
    service_catalogue_id: Optional[str] = None

    # ── GST compensation cess ───────────────────────────────────────────────
    # GST (Compensation to States) Act 2017 s.8(2): the cess is levied "on the
    # basis of VALUE, QUANTITY or on such basis". Two limbs, because real
    # Schedule entries use each and one uses both — aerated waters ad valorem,
    # coal per tonne, cigarettes a percentage PLUS a figure per thousand. The
    # AMOUNT is derived from these by domain/gst/compensation_cess.py and is
    # never accepted from the caller, for the same reason cgst/sgst/igst are
    # derived from gst_rate_percent.
    #
    # ON THE SHARED PARENT, so the four s.34 notes take it too (POST-A-058,
    # migration 615). Until 615 the note tables had no cess column and the
    # fields lived on the invoice's subclass alone, because a field the note
    # path accepted and then dropped would have let a CA believe they had
    # reversed a cess charge they had not. Now the note stores both limbs and
    # the amount, and its journal and its return carry the cess.
    cess_rate_bps: Optional[int] = None
    cess_specific_paise_per_unit: Optional[int] = None

    @field_validator("cess_rate_bps", "cess_specific_paise_per_unit")
    @classmethod
    def cess_non_negative(cls, v: Optional[int]) -> Optional[int]:
        # No upper bound on the rate: Schedule column (4) carries entries above
        # 100%, so a ceiling would be invented and would refuse a lawful charge.
        if v is not None and v < 0:
            raise ValueError("A compensation cess rate cannot be negative.")
        return v

    @field_validator("quantity")
    @classmethod
    def quantity_positive(cls, v: float) -> float:
        if v <= 0:
            raise ValueError("quantity must be positive.")
        return _validate_quantity(v)

    @field_validator("rate_paise")
    @classmethod
    def non_negative(cls, v: int) -> int:
        if v < 0:
            raise ValueError("rate_paise must be non-negative.")
        return v

    @field_validator("unit")
    @classmethod
    def normalize_unit(cls, v: Optional[str]) -> Optional[str]:
        # Normalize only — do NOT reject values outside the official UQC list
        # (VALID_UQC_CODES). This field predates the UQC dropdown and existing
        # lines/products may carry a pre-existing free-text value (e.g. "HRS"
        # for service hours); rejecting it here would make an old line
        # un-editable for any unrelated field change. The dropdown (new UI)
        # only offers valid UQC codes, so new data is compliant by construction —
        # this validator just normalizes case/whitespace for whatever comes in.
        # Delegates to `domain/gst/uqc.normalise` — the authority this
        # validator used to name in a COMMENT and never import. Same
        # answer as the respelling it replaces (case, whitespace, and
        # empty reads as absent); asking means a later change to what
        # normalising means happens in one place.
        return _uqc.normalise(v)

    # model_validator (not field_validator) — Pydantic v2 skips field_validator
    # on a field that was simply omitted (uses its `= None` default) unless
    # validate_default=True; model_validator(mode="after") always runs, so
    # this is the only reliable way to reject "field left out entirely",
    # not just "field explicitly sent blank". Every Product/Service catalogue
    # link is now mandatory (decision: every line — including pure-expense/
    # service lines — must reference a catalogue item), covering Sales
    # Invoices, Credit Notes and Debit Notes at once since all three share
    # this model.
    #
    # THE MESSAGE NAMES WHERE TO GO, because this is the first wall a CA hits
    # on a new client and it used to say only what was missing. Creating the
    # client, its customers, its vendors and its bank account all succeed, and
    # then the first invoice 422s — with no hint that a catalogue exists, let
    # alone that it is empty. Walking a full year through the API found three
    # such prerequisites stacked (catalogue, then the firm HSN library behind
    # it), each discovered by failing the next.
    @model_validator(mode="after")
    def require_service_catalogue_id(self) -> "InvoiceLineIn":
        # A charge for freight, packing or insurance on a sales invoice, or on a note against one, is an amount and not a product
        # (POST-B-199); only the sales documents' own lines have the field, and `domain/gst/other_charges` refuses one that names an item.
        if getattr(self, "charge_kind", None):
            return self
        if not self.service_catalogue_id or not self.service_catalogue_id.strip():
            raise ValueError("Product/Service is required on every line item. Pick one with "
                             "\"+ Add Product/Service\" on the line, or create it "
                             "there — a new client has an empty catalogue until "
                             "somebody adds to it.")
        return self


ChargeKind = Literal["freight", "packing", "insurance", "other"]


#: `domain/gst/ecommerce_operator.KINDS`, as a type: a value outside it is a 422 at the door (a test holds the two together).
EcommerceSupply = Literal["operator_collects_tcs", "operator_pays_tax", "client_is_operator"]


class TcsIn(BaseModel):
    """The income tax collected from the buyer on an invoice (Income-tax Act 2025, s.394; POST-A-590). What may be asked, and what comes of it, is `domain/tcs/collection`'s to
    say, in words: this is its shape only."""
    kind: str                                   # domain/tcs/heads.BY_KEY
    part_paise: Optional[int] = Field(default=None, gt=0)   # None: the whole invoice is of this kind
    reason: Optional[Literal["A", "B", "Z"]] = None         # a certificate, the buyer's declaration, a notification
    rate_bps: Optional[int] = Field(default=None, ge=0, le=2000)
    certificate_no: Optional[str] = Field(default=None, max_length=40)


def _blank_is_none(v):
    """An emptied box is no answer."""
    return v.strip() or None if isinstance(v, str) else v


def ledger_id_or_none(v: Optional[str], what: str) -> Optional[str]:
    """An id of a ledger account as the database spells it, None for a blank, and a sentence for anything else."""
    if v is None or not str(v).strip():
        return None
    try:
        return str(uuid.UUID(str(v).strip()))
    except ValueError:
        raise ValueError(f"{what} must be one of the client's ledgers.") from None


class _MovesASalesLedger(BaseModel):
    """A sales line that may name the revenue ledger its value moves (POST-B-177, migration 864). On the SALES documents only, and not on the
    parent the purchase notes share: a field a purchase note took and then dropped would let a person believe it had been recorded.
    None means the item's own ledger, else Sales; `services/income_ledger` settles it at save and refuses one the client may not use."""
    income_account_id: Optional[str] = None

    @field_validator("income_account_id")
    @classmethod
    def income_ledger_is_an_id(cls, v: Optional[str]) -> Optional[str]:
        return ledger_id_or_none(v, "The sales ledger")


class SalesNoteLineIn(NamesACostCentre, _MovesASalesLedger, InvoiceLineIn):
    """A line of a sales credit note or a sales debit note: an invoice line, and the ledger it takes from or adds to."""
    # A plain `InvoiceLineIn` built in Python is read by its attributes, so a caller that builds one still works.
    model_config = ConfigDict(from_attributes=True)
    # The freight, packing, insurance or other charge on the invoice that this line corrects (POST-B-199, migration 876). None is an ordinary line.
    charge_kind: Optional[ChargeKind] = None

    @model_validator(mode="after")
    def _a_charge_is_an_amount(self) -> "SalesNoteLineIn":
        why = other_charges.amount_problem(self)
        if why:
            raise ValueError(why)
        return self


class SalesInvoiceLineIn(NamesACostCentre, _MovesASalesLedger, InvoiceLineIn):
    """A sales-invoice line, which may carry a §15(3)(a) discount.

    WHY THIS IS A SUBCLASS AND NOT TWO MORE FIELDS ON InvoiceLineIn

    `InvoiceLineIn` is shared by sales invoices, credit notes and debit notes.
    CGST §15(3) treats those differently and the difference is the whole point
    of the section:

      * (a) a discount given BEFORE or AT the time of supply and duly recorded
        in the invoice is excluded from the value of supply. That is this class.
      * (b) a discount given AFTER the supply is excluded only where it was
        established in an agreement at or before the time of supply, is
        specifically linked to the invoices, AND the recipient has reversed the
        attributable input tax credit. That is the §34 credit-note path, which
        the product already has.

    Putting a discount field on the shared model would let a post-supply
    discount reduce the value of a supply already made, with no credit note, no
    linkage and no reversal at the other end — which is exactly what §15(3)(b)
    exists to prevent. The notes cannot carry one because the type does not have
    one.

    `from_attributes` is set so a caller holding a plain `InvoiceLineIn` — the
    recurring-invoice builder, the billing service, and a hundred tests — is
    still accepted, with no discount, which is the truth about such a line. The
    guarantee that matters is not that a sales line must be constructed by name;
    it is that a NOTE cannot carry a discount, and that holds because the note
    models are typed to the parent, which has no such field.
    """
    model_config = ConfigDict(from_attributes=True)
    # How the discount was arrived at, for the customer's copy. Basis points:
    # 500 = 5.00%. When both arrive the PERCENTAGE wins — see
    # domain/gst/discount.discount_for.
    discount_percent_bps: Optional[int] = None
    # A flat amount instead, in paise. Resolved against the line's gross; the
    # resolved figure is what is stored and what the tax is charged on.
    discount_paise: Optional[int] = None
    # Which sales-order line this line bills (POST-A-104, migration 589), set when the invoice was raised from an order. NOT on the
    # shared parent: a credit or debit note does not bill an order line. Checked on save against the client's orders and what is left
    # unbilled (`sales_cycle_service.check_invoice_lines_against_orders`); the database refuses another client's line as well.
    sales_order_line_id: Optional[str] = None
    # Freight, packing, insurance or another charge made with the supply (POST-B-199, migration 876). None is an ordinary line. A charge takes the
    # code and rate of a line on the same invoice, which is asked of the whole list by the document (`domain/gst/other_charges.problem`).
    charge_kind: Optional[ChargeKind] = None

    @field_validator("sales_order_line_id")
    @classmethod
    def order_line_is_an_id(cls, v: Optional[str]) -> Optional[str]:
        if v is None or not str(v).strip():
            return None
        try:
            return str(uuid.UUID(str(v).strip()))
        except ValueError:
            raise ValueError("sales_order_line_id must be the id of a sales-order line.") from None

    @field_validator("discount_percent_bps")
    @classmethod
    def percent_in_range(cls, v: Optional[int]) -> Optional[int]:
        if v is None:
            return v
        if v < 0 or v > 10_000:
            raise ValueError("discount_percent_bps must be between 0 and 10000 "
                             "(0% to 100%).")
        return v

    @field_validator("discount_paise")
    @classmethod
    def discount_non_negative(cls, v: Optional[int]) -> Optional[int]:
        if v is not None and v < 0:
            raise ValueError("discount_paise must be non-negative — a discount "
                             "is money taken off.")
        return v

    # GST compensation cess: the two limbs are on the parent `InvoiceLineIn`,
    # which the four s.34 notes share, since migration 615 gave the note tables
    # the columns (POST-A-058). An invoice line takes them from there.


class PurchaseNoteLineIn(NamesACostCentre, InvoiceLineIn):
    """A line of a purchase debit note (a return to the supplier) or a purchase credit note (the supplier's increase): an invoice line
    that also says whether its input credit is blocked, CGST Act s.17(5), the two fields `PurchaseBillLineIn` carries (migration 240 on
    the bill, 685 on the notes). CA-set only, never inferred, and a blocked line names its reason. A note against a bill whose line was
    blocked marks the same line blocked, so the note moves the credit ledgers by the creditable tax only, as the bill did (POST-A-459)."""
    # An `InvoiceLineIn` built in Python (what the notes took before) is read by its attributes, so a caller that builds one still works.
    model_config = ConfigDict(from_attributes=True)

    itc_eligible: bool = fact(True)
    blocked_credit_reason: Optional[str] = None

    @model_validator(mode="after")
    def require_blocked_credit_reason(self) -> "PurchaseNoteLineIn":
        if not self.itc_eligible and not (self.blocked_credit_reason or "").strip():
            raise ValueError("blocked_credit_reason is required when itc_eligible is false.")
        return self


class _ASalesInvoicesLinesAndDocuments(BaseModel):
    """What a sales invoice's create and edit both check, once: its charges against its other lines (POST-B-199), and the documents kept with it
    (POST-B-202): a purchase order or a work order, by a link or by an uploaded document's id. The documents are never part of a tax or a posting."""
    attachments: Optional[list[dict]] = None

    @field_validator("lines", check_fields=False)
    @classmethod
    def _charges_go_with_a_line(cls, v):
        why = other_charges.problem(v or [])
        if why:
            raise ValueError(why)
        return v

    @field_validator("attachments")
    @classmethod
    def _attachments_are_safe(cls, v: Optional[list[dict]]) -> Optional[list[dict]]:
        try:
            return None if v is None else [a.to_dict() for a in parse_attachments(v)]
        except AttachmentError as e:
            raise ValueError(str(e).replace("A transaction can", "An invoice can")) from e


class SalesInvoiceIn(_ASalesInvoicesLinesAndDocuments):
    """Create a new sales invoice. CGST Act §31."""
    client_id: str
    customer_id: str
    # Fully manual (Decision: no Caflow-generated numbering scheme) — the CA
    # types it, Caflow only enforces the CGST Rule 46(b) shape here and
    # per-client uniqueness in the router.
    invoice_no: str
    invoice_date: IsoDate  # YYYY-MM-DD
    due_date: OptionalIsoDate = None
    # Optional override of the credit period (days). When neither due_date nor
    # credit_days is given, the customer's credit_days is used as the default and
    # the resulting due_date + credit_days are snapshotted onto the invoice.
    credit_days: Optional[int] = None
    lines: list[SalesInvoiceLineIn]
    reference_no: Optional[str] = None
    # Document-level discount under §15(3)(a), allocated PRO-RATA across the
    # lines before tax — GST is charged per line at the line's own rate, so a
    # bill-level discount that stayed at bill level could not be taxed at all on
    # an invoice whose lines carry different rates. See domain/gst/discount.py.
    discount_percent_bps: Optional[int] = None
    discount_paise: Optional[int] = None
    notes: Optional[str] = None
    is_inter_state: bool = False   # False is "nothing stated": the two States decide (domain/gst/inter_state)
    # Optional display/override fields (CGST Rule 46 mandatory fields on tax invoice)
    customer_name: Optional[str] = None
    customer_gstin: Optional[str] = None
    place_of_supply: Optional[str] = None  # 2-digit state code
    supply_state_code: Optional[str] = None
    # GSTR-1 classification (migration 268). The classifier in
    # domain/gst/classifier.py branches on these to pick the return table; left
    # unset an invoice is an ordinary domestic taxable sale, which is what every
    # invoice was implicitly treated as before.
    supply_type: Optional[str] = None       # taxable|zero_rated|nil_rated|exempt|non_gst
    invoice_type: Optional[str] = None      # Regular|SEZ_with_payment|SEZ_without_payment|Deemed_export
    is_reverse_charge: Optional[bool] = None
    # Multi-Currency (Phase 3) — omit / 'INR' for a normal INR invoice. When a
    # foreign currency is given, line rate_paise are that currency's minor units;
    # exchange_rate is an optional manual override (else resolved via the service).
    currency: Optional[str] = None
    exchange_rate: Optional[Decimal] = None
    # Invoice-level round-off to the nearest ₹1 is OPT-IN (migration 247). The
    # default is False: an invoice shows its exact calculated amount. Set True
    # to have the sub-rupee remainder pushed to the 'Round Off' ledger. Ignored
    # for foreign-currency invoices, which are never rupee-rounded.
    round_off_enabled: bool = False
    # THE SHIPPING BILL AN EXPORT IS REFUNDED AGAINST (migration 349) — GSTR-1
    # Table 6A's sbnum / sbdt / sbpcode. The builder used to emit three empty
    # strings because there was nowhere to record them. CGST Rule 96(1) makes
    # the shipping bill the application for refund of the IGST paid on an
    # export, matched against ICEGATE, so on an export WITH PAYMENT these are
    # what the refund turns on.
    #
    # Optional, and no format CHECK on the port code: the ICEGATE list is
    # theirs and grows, and a pattern written from memory would refuse a real
    # port with no way round it. Shape is guarded where a human types it.
    shipping_bill_no: Optional[str] = None
    shipping_bill_date: Optional[str] = None   # YYYY-MM-DD
    port_code: Optional[str] = None
    # A SUPPLY THROUGH AN E-COMMERCE OPERATOR (POST-B-094, migration 920): who pays its tax, and the operator's GSTIN, or the supplier's where
    # this client is the operator. None is a sale through nobody. `domain/gst/ecommerce_operator` says what each may carry.
    ecommerce_supply: Optional[EcommerceSupply] = None
    ecommerce_gstin: Optional[str] = None
    # INCOME TAX COLLECTED FROM THE BUYER (POST-A-590, migration 1018). None is an invoice no tax is collected on. Draft only, like everything that moves the total.
    tcs: Optional[TcsIn] = None
    # WHERE THE GOODS GO (POST-A-920, migration 930): Rule 46(e), (f) and (o), and for an export its proviso, which wants the country too. Printed, never judged.
    delivery_address: Optional[str] = Field(default=None, max_length=500)
    destination_country: Optional[str] = None
    # WHICH OF THE CLIENT'S GST REGISTRATIONS ISSUES IT (POST-B-091, migration 793). None is the client's main registration.
    registration_gstin: Optional[str] = None

    @field_validator("delivery_address", "destination_country", mode="before")
    @classmethod
    def _an_empty_destination_box_is_none(cls, v):
        return _blank_is_none(v)

    @field_validator("destination_country")
    @classmethod
    def _a_country_the_goods_can_go_to(cls, v: Optional[str]) -> Optional[str]:
        return supply_document.country_of_destination(v)

    @field_validator("ecommerce_supply", "ecommerce_gstin", mode="before")
    @classmethod
    def _an_empty_operator_box_is_none(cls, v):
        return _blank_is_none(v)

    @field_validator("ecommerce_gstin")
    @classmethod
    def _operator_gstin_in_capitals(cls, v: Optional[str]) -> Optional[str]:
        return v.upper() if v else None

    @field_validator("registration_gstin")
    @classmethod
    def _registration_choice(cls, v: Optional[str]) -> Optional[str]:
        return registration_choice(v)

    @field_validator("shipping_bill_date")
    @classmethod
    def _shipping_bill_is_a_day_that_has_happened(cls, v: Optional[str]) -> Optional[str]:
        return _shipping_bill_day(v, a_blank_is_no_date=True)

    @field_validator("invoice_no")
    @classmethod
    def _invoice_no_shape(cls, v: str) -> str:
        return _validate_invoice_no_shape(v)

    @field_validator("place_of_supply", "supply_state_code")
    @classmethod
    def _place_of_supply_is_a_state(cls, v):
        return _validate_state_code(v, field="place of supply")

    @model_validator(mode="after")
    def _one_place_of_supply(self):
        """TWO SPELLINGS OF ONE FIELD, and they must not disagree.

        This model has always declared both, and until SALES-31 the real
        create path read only `supply_state_code` while the mock branch read
        `place_of_supply or supply_state_code`. Both are now resolved through
        `domain/gst/place_of_supply.recipient_place_of_supply`, which takes ONE
        stated code — so a request carrying two different ones is a request
        that means two different things, and picking either silently is how
        the divergence happened in the first place.
        """
        pos = (self.place_of_supply or "").strip()
        ssc = (self.supply_state_code or "").strip()
        if pos and ssc and pos != ssc:
            raise ValueError(
                f"place_of_supply '{pos}' and supply_state_code '{ssc}' are "
                "two spellings of one field and they disagree. Send one.")
        return self

    @field_validator("port_code")
    @classmethod
    def _port_code_shape(cls, v: Optional[str]) -> Optional[str]:
        """Upper-cased and length-checked, not membership-checked.

        An ICEGATE port code is six characters ("INMAA1"). Refusing anything
        else would refuse a port this file has never heard of; refusing nothing
        at all lets a typo reach a statutory payload. Six characters is the one
        property the whole list shares.
        """
        if v is None:
            return None
        v = v.strip().upper()
        if not v:
            return None
        if len(v) != 6:
            raise ValueError(
                "An ICEGATE port code is 6 characters, e.g. INMAA1 "
                "(GSTR-1 Table 6A sbpcode).")
        return v

    @field_validator("lines")
    @classmethod
    def at_least_one_line(cls, v: list) -> list:
        if not v:
            raise ValueError("Invoice must have at least one line.")
        return v


class SalesInvoiceUpdateIn(_ASalesInvoicesLinesAndDocuments):
    """Partial update of a sales invoice.

    Draft invoices: every field below is editable. Once issued, the router
    (services/sales_invoices: update_invoice) only accepts reference_no,
    notes, due_date/credit_days and line_units — CGST Rule 46 tax-invoice
    content (invoice_no, dates, customer, line qty/rate/HSN/GST,
    is_inter_state) is locked post-issue; a correction to those must go
    through a Credit Note (CGST Act §34), not a silent edit.

    THE TWO FREE-TEXT PARTICULARS CAN BE CLEARED (POST-A-399): a reference and a note are typed by the person, are not Rule 46 content, and are
    NULL-able columns, so a request that sends one as null (or blank) takes it away (`models.clearable.patch_dict`). The due date and the credit
    days are NOT clearable: every invoice made here carries a due date (a create that names none resolves one from the customer's terms or 30 days,
    and the collections and ageing readers say so), so a null for either still reads "not sent" and the screen refuses to empty a due date that is
    on file. Every other field reads null as "not sent" too.
    """
    CLEARABLE: ClassVar[FrozenSet[str]] = frozenset({"reference_no", "notes"})
    #: What a DRAFT may take away and an issued invoice may not (POST-A-399, the sixth slice): its place of supply. A draft may be without
    #: one (the server refuses to ISSUE without one and resolves one from the customer when none is stored); once issued it is Rule 46(n)
    #: content, frozen, and a null still reads "not sent". And whether it was sold through an e-commerce operator, which a draft may take back.
    #: And where the goods go, and the income tax collected on it.
    CLEARABLE_ON_A_DRAFT: ClassVar[FrozenSet[str]] = frozenset({"supply_state_code", "ecommerce_supply", "ecommerce_gstin", "delivery_address", "destination_country", "tcs"})
    customer_id: Optional[str] = None
    # Editable only while the invoice is a draft (enforced by the router,
    # which already blocks any update once issued) — same manual, CA-owned
    # numbering as SalesInvoiceIn.invoice_no.
    invoice_no: Optional[str] = None
    invoice_date: PatchIsoDate = None
    due_date: PatchIsoDate = None
    credit_days: Optional[int] = None
    # Validated below — a correction path with no check is one PATCH away from
    # having none at all (the same reasoning as the UAN/IFSC validators).
    supply_state_code: Optional[str] = None
    lines: Optional[list[SalesInvoiceLineIn]] = None
    # See SalesInvoiceIn — the same two, on the edit path.
    discount_percent_bps: Optional[int] = None
    discount_paise: Optional[int] = None
    # GSTR-1 classification (migration 268). The classifier in
    # domain/gst/classifier.py branches on these to pick the return table; left
    # unset an invoice is an ordinary domestic taxable sale, which is what every
    # invoice was implicitly treated as before.
    supply_type: Optional[str] = None       # taxable|zero_rated|nil_rated|exempt|non_gst
    invoice_type: Optional[str] = None      # Regular|SEZ_with_payment|SEZ_without_payment|Deemed_export
    is_reverse_charge: Optional[bool] = None
    # THE SHIPPING BILL, AND IT IS EDITABLE AFTER ISSUE (migration 349).
    #
    # Customs issues the shipping bill AFTER the export invoice is raised —
    # often days later, once the goods are actually shipped. If these were
    # locked with the rest of the Rule 46 content at issue, there would be no
    # moment at which a CA could ever record them, and Table 6A would go on
    # carrying three empty strings for a different reason.
    #
    # Adding them to _SOFT_UPDATE_FIELDS does not weaken s.34: none of the
    # three is a particular of the tax invoice under Rule 46. They are
    # customs's own reference for the consignment, and correcting one does not
    # change what was supplied, to whom, or the tax on it.
    shipping_bill_no: Optional[str] = None
    shipping_bill_date: Optional[str] = None
    port_code: Optional[str] = None
    reference_no: Optional[str] = None
    notes: Optional[str] = None
    is_inter_state: Optional[bool] = None
    # A draft's registration (POST-B-091). Rule 46 content, so an issued invoice refuses it; to go back to the main registration,
    # send the main GSTIN (a null reads "not sent").
    registration_gstin: Optional[str] = None
    # See SalesInvoiceIn. Draft only: which return row the sale is in is not a thing to change on an issued invoice.
    ecommerce_supply: Optional[EcommerceSupply] = None
    ecommerce_gstin: Optional[str] = None
    # See SalesInvoiceIn. Draft only; sent as null it takes the tax off.
    tcs: Optional[TcsIn] = None
    # See SalesInvoiceIn. Draft only: both are Rule 46 particulars of the invoice.
    delivery_address: Optional[str] = Field(default=None, max_length=500)
    destination_country: Optional[str] = None

    @field_validator("delivery_address", "destination_country", mode="before")
    @classmethod
    def _an_empty_destination_box_is_none(cls, v):
        return _blank_is_none(v)

    @field_validator("destination_country")
    @classmethod
    def _a_country_the_goods_can_go_to(cls, v: Optional[str]) -> Optional[str]:
        return supply_document.country_of_destination(v)

    @field_validator("ecommerce_supply", "ecommerce_gstin", mode="before")
    @classmethod
    def _an_empty_operator_box_is_none(cls, v):
        return _blank_is_none(v)

    @field_validator("ecommerce_gstin")
    @classmethod
    def _operator_gstin_in_capitals(cls, v: Optional[str]) -> Optional[str]:
        return v.upper() if v else None

    @field_validator("registration_gstin")
    @classmethod
    def _registration_choice(cls, v: Optional[str]) -> Optional[str]:
        return registration_choice(v)

    @field_validator("shipping_bill_date")
    @classmethod
    def _shipping_bill_is_a_day_that_has_happened(cls, v: Optional[str]) -> Optional[str]:
        return _shipping_bill_day(v, a_blank_is_no_date=False)
    # {line_id: new unit} — unit alone never affects rate/quantity/amount/GST,
    # so it's allowed on an issued invoice unlike the rest of `lines` above
    # (a full line replace, draft-only). Handled separately in the router,
    # independent of every other field here.
    line_units: Optional[dict[str, str]] = None
    # Toggle invoice-level round-off (migration 247). Draft-only, like the other
    # amount-affecting fields — flipping it changes the payable total, which
    # CGST Rule 46 locks once the invoice is issued.
    round_off_enabled: Optional[bool] = None


    @field_validator("supply_state_code")
    @classmethod
    def _place_of_supply_is_a_state(cls, v):
        return _validate_state_code(v, field="place of supply")

    @field_validator("invoice_no")
    @classmethod
    def _invoice_no_shape(cls, v: Optional[str]) -> Optional[str]:
        return None if v is None else _validate_invoice_no_shape(v)

    @field_validator("line_units")
    @classmethod
    def _normalize_line_units(cls, v: Optional[dict[str, str]]) -> Optional[dict[str, str]]:
        # Same lenient normalize-only rule as InvoiceLineIn.unit above — see
        # that validator's comment for why values are never rejected.
        if v is None:
            return None
        return {k: (val.strip().upper() if val else val) for k, val in v.items()}


class PurchaseBillLineIn(NamesACostCentre):
    description: str
    hsn_sac: Optional[str] = None
    quantity: float = fact(1.0)
    # Unit of measure (UQC), e.g. "NOS", "KGS" — migration 190. purchase_bill_lines
    # had no unit column at all until now, unlike client_sales_invoice_lines/
    # credit_note_lines/debit_note_lines, which all share InvoiceLineIn.unit.
    unit: Optional[str] = None
    rate_paise: int
    #: The value of the line as the bill prints it, where the supplier's rate has more decimals than a paisa (POST-A-948). None is quantity x rate.
    printed_value_paise: Optional[int] = Field(default=None, ge=0)
    gst_rate_percent: float = fact(18.0)

    @field_validator("gst_rate_percent")
    @classmethod
    def _gst_rate_is_a_rate(cls, v: float) -> float:
        return _validate_gst_rate_percent(v)
    expense_account_id: Optional[str] = None   # per-line expense classification (H10)
    # Which service_catalogue preset (if any) this line restocks — required so
    # a received bill line can be identified as a stock-in movement for a
    # specific item (services/inventory_service.apply_purchase_to_inventory).
    # Pure traceability like InvoiceLineIn's own field: never read by any
    # GST/journal computation, only by the inventory costing engine.
    service_catalogue_id: Optional[str] = None
    # CGST Act §17(5): blocked input tax credit. CA-set only, never inferred
    # (HSN/expense_account_id are not a reliable proxy for §17(5) eligibility
    # — see migration 240). False excludes this line's GST from the GSTR-3B
    # ITC claim (services/purchase_bills/bill_figures.py._compute_bill_lines_and_totals).
    itc_eligible: bool = fact(True)
    blocked_credit_reason: Optional[str] = None
    # Why a line at 0% bears no GST, for GSTR-3B Table 5 (POST-A-059): exempt, nil_rated, composition or non_gst. None is "not said".
    untaxed_kind: Optional[str] = None
    # Which purchase-order line this line bills (POST-B-210). None is a line nobody ordered, which is ordinary.
    purchase_order_line_id: Optional[str] = None

    @field_validator("purchase_order_line_id")
    @classmethod
    def order_line_is_an_id(cls, v: Optional[str]) -> Optional[str]:
        if v is None or not str(v).strip():
            return None
        try:
            return str(uuid.UUID(str(v).strip()))
        except ValueError:
            raise ValueError("purchase_order_line_id must be the id of a purchase-order line.") from None
    # GST compensation cess — the inward half. Same two limbs and the same
    # derivation as SalesInvoiceLineIn; see the comment there. On a bill the
    # s.17(5) `itc_eligible` flag above governs the cess exactly as it governs
    # the GST heads, so a blocked line's cess is a cost and not a credit.
    cess_rate_bps: Optional[int] = None
    cess_specific_paise_per_unit: Optional[int] = None

    @field_validator("cess_rate_bps", "cess_specific_paise_per_unit")
    @classmethod
    def cess_non_negative(cls, v: Optional[int]) -> Optional[int]:
        if v is not None and v < 0:
            raise ValueError("A compensation cess rate cannot be negative.")
        return v

    @field_validator("quantity")
    @classmethod
    def quantity_positive(cls, v: float) -> float:
        if v <= 0:
            raise ValueError("quantity must be positive.")
        return _validate_quantity(v)

    @field_validator("rate_paise")
    @classmethod
    def non_negative(cls, v: int) -> int:
        if v < 0:
            raise ValueError("rate_paise must be non-negative.")
        return v

    @field_validator("unit")
    @classmethod
    def normalize_unit(cls, v: Optional[str]) -> Optional[str]:
        # Same lenient normalize-only rule as InvoiceLineIn.unit — see that
        # validator's comment for why values are never rejected.
        # Delegates to `domain/gst/uqc.normalise` — the authority this
        # validator used to name in a COMMENT and never import. Same
        # answer as the respelling it replaces (case, whitespace, and
        # empty reads as absent); asking means a later change to what
        # normalising means happens in one place.
        return _uqc.normalise(v)

    # See InvoiceLineIn.require_service_catalogue_id — model_validator, not
    # field_validator, for the same "must fire even when the field is
    # omitted, not just sent blank" reason.
    @model_validator(mode="after")
    def require_service_catalogue_id(self) -> "PurchaseBillLineIn":
        if not self.service_catalogue_id or not self.service_catalogue_id.strip():
            raise ValueError("Product/Service is required on every line item. Pick one with "
                             "\"+ Add Product/Service\" on the line, or create it "
                             "there — a new client has an empty catalogue until "
                             "somebody adds to it.")
        return self

    @model_validator(mode="after")
    def require_blocked_credit_reason(self) -> "PurchaseBillLineIn":
        if not self.itc_eligible and not (self.blocked_credit_reason or "").strip():
            raise ValueError("blocked_credit_reason is required when itc_eligible is false.")
        return self

    @model_validator(mode="after")
    def untaxed_kind_fits_the_rate(self) -> "PurchaseBillLineIn":
        said = _inward_untaxed.problem(self.untaxed_kind or None, gst_rate_percent=self.gst_rate_percent)
        if said:
            raise ValueError(said)
        self.untaxed_kind = self.untaxed_kind or None
        return self


def _form_15ca_day(v: Optional[str], *, a_blank_is_no_date: bool) -> Optional[str]:
    """The day Form 15CA was filed on the portal, or None when it is not stated (PRE-A-015, sixteenth slice).

    It was a bare string stored as typed. It is a real day, kept as the canonical YYYY-MM-DD, and a day after today (in India) is a filing that has not happened. On a new bill a blank
    is no date: the acknowledgement number and the UDIN beside it are optional too (they are recorded after the remittance, which is later than the bill). On a PATCH it is REFUSED."""
    return a_day_that_has_happened(v, "form_15ca_filed_on", "The Form 15CA date cannot be after today's date in India.", a_blank_is_no_date=a_blank_is_no_date)


def _shipping_bill_day(v: Optional[str], *, a_blank_is_no_date: bool) -> Optional[str]:
    """The day customs issued the shipping bill an export is refunded against (GSTR-1 Table 6A's sbdt; PRE-A-015, eighteenth slice), or None when it is not stated.

    It was a bare string stored as typed in a DATE column: text that is not a day reached the database and came back as "Unable to … Please try again." (a 200 with `success: false`, naming
    no field), and a day ahead was kept. Customs issues it AFTER the invoice (it is recorded on an issued invoice too), so by the day it is recorded it is in the past: a day after today
    in India is a typing mistake. Nothing here says how far before the invoice it may be dated (no reading of customs
    practice is assumed). A blank is no date on a new invoice and is REFUSED on an update, as the Form 15CA date is."""
    return a_day_that_has_happened(v, "shipping_bill_date", "The shipping bill date cannot be after today's date in India.", a_blank_is_no_date=a_blank_is_no_date)


def _rent_months_problem(month_from: Optional[str], count: Optional[int], *, both_required: bool = True) -> Optional[str]:
    """What is wrong with the months a rent bill says it is for, or None (POST-A-723).

    s.194-I tests the rent "for a month or part of a month" (its proviso; s.393(1) Table Sl. No. 2(ii) of the 2025 Act), so a bill for
    rent records its first month and how many months it covers. Both or neither: neither means the bill's own month. A first month is
    named by its first day, and a bill covers at most twelve months, which is also how far back `vendor_tds.rent_by_month` looks."""
    if month_from is None and count is None:
        return None
    if month_from is None or count is None:
        return ("Give both the first month this rent is for and the number of months, or neither (a bill with neither is for the month "
                "of its own date).") if both_required else None
    if not str(month_from).endswith("-01"):
        return "The first month this rent is for is named by its first day (for example 2025-06-01)."
    if not 1 <= int(count) <= 12:
        return "A rent bill covers from one to twelve months; record a longer period as more than one bill."
    return None


class PrintedFiguresIn(BaseModel):
    """The tax and the total as the supplier's own bill has them (POST-A-948), each optional. A difference from the lines of under a rupee is recorded as
    it is printed (`domain/gst/printed_figures`); a rupee or more is refused with both figures."""
    cgst_paise: Optional[int] = Field(default=None, ge=0)
    sgst_paise: Optional[int] = Field(default=None, ge=0)
    igst_paise: Optional[int] = Field(default=None, ge=0)
    cess_paise: Optional[int] = Field(default=None, ge=0)
    #: Before any TDS: what the bill asks for.
    total_paise: Optional[int] = Field(default=None, gt=0)


class PurchaseBillIn(BaseModel):
    """Create a purchase bill. IT Act §194C/194I/194J: TDS from vendor master."""
    client_id: str
    vendor_id: str
    # The day the bill is in the books (YYYY-MM-DD). It is also the day on the supplier's invoice, unless the next field says an earlier one.
    bill_date: IsoDate
    # A BILL THAT CAME LATE (POST-A-964, migration 975): the day on the supplier's invoice, where it is before `bill_date`. Its own month's
    # GSTR-3B is filed, so it is booked now and its credit is claimed in this month's (section 16(4)).
    supplier_invoice_date: OptionalIsoDate = None
    due_date: OptionalIsoDate = None
    # Optional override of the credit period (days). When neither due_date nor
    # credit_days is given, the vendor's credit_days is used as the default and
    # the resulting due_date + credit_days are snapshotted onto the bill.
    # Mirrors SalesInvoiceIn.credit_days.
    credit_days: Optional[int] = None
    bill_no: Optional[str] = None
    # The firm's OWN internal reference/tracking number for this bill —
    # distinct from bill_no (the vendor's own document number). Optional,
    # firm-set, never validated against anything external.
    our_reference: Optional[str] = None
    lines: list[PurchaseBillLineIn]
    notes: Optional[str] = None
    is_inter_state: bool = False   # False is "nothing stated": the two States decide (domain/gst/inter_state)
    is_reverse_charge: bool = fact(False)   # inward supply liable to RCM (CGST Act §9(3)/(4))
    # Multi-Currency (Phase 3) — omit / 'INR' for a normal INR bill. When a foreign
    # currency is given, line rate_paise are that currency's minor units.
    currency: Optional[str] = None
    exchange_rate: Optional[Decimal] = None
    # Supabase Storage PATH (not a signed URL — those expire) of the original
    # uploaded invoice, set by document-intelligence-v1's extract-invoice
    # response. Retained as ITC/audit evidence — CGST Rule 36(1) conditions
    # ITC on possession of the vendor's tax invoice.
    document_url: Optional[str] = None
    # Rule 37BB with IT Act §195(6) — the remittance paperwork for a payment to
    # a non-resident. RECORDED here, never filed from here: 15CA is a portal
    # submission and CLAUDE.md forbids submitting to one from this software.
    # 15CA is per REMITTANCE, which is why it sits on the bill and not the
    # vendor — a vendor paid four times in a year needs four of them.
    form_15ca_ack_no: Optional[str] = None
    form_15ca_filed_on: Optional[str] = None
    form_15cb_udin: Optional[str] = None
    # WHICH OF THE CLIENT'S GST REGISTRATIONS RECEIVED IT (POST-B-091, migration 793): the recipient GSTIN on the supplier's invoice.
    # None is the client's main registration.
    registration_gstin: Optional[str] = None
    # THE MONTHS A RENT BILL IS FOR (POST-A-723, migration 839): s.194-I's ₹50,000 is per month to the payee, so a bill for rent says
    # which month or months it covers. Neither means the month of the bill's own date; a supplier whose section is not rent is refused.
    rent_month_from: OptionalIsoDate = None
    rent_month_count: Optional[int] = None
    # THE RATE THE TAX IS WORKED AT on a bill payable outside India in a foreign currency (POST-A-859, migration 913; Rule 26 of the 1962 Rules, rule 207 of
    # the 2026 Rules), with the day it was published for. Neither: the bill's own exchange rate is used and the preview says so.
    tds_exchange_rate: Optional[Decimal] = None
    tds_exchange_rate_date: OptionalIsoDate = None
    printed: Optional[PrintedFiguresIn] = None

    @model_validator(mode="after")
    def _rent_months(self):
        problem = _rent_months_problem(self.rent_month_from, self.rent_month_count)
        if problem:
            raise ValueError(problem)
        return self

    @field_validator("registration_gstin")
    @classmethod
    def _registration_choice(cls, v: Optional[str]) -> Optional[str]:
        return registration_choice(v)

    @field_validator("lines")
    @classmethod
    def at_least_one_line(cls, v: list) -> list:
        if not v:
            raise ValueError("Bill must have at least one line.")
        return v

    @field_validator("form_15ca_filed_on")
    @classmethod
    def _the_15ca_has_been_filed(cls, v):
        return _form_15ca_day(v, a_blank_is_no_date=True)


class PurchaseBillUpdateIn(BaseModel):
    """Partial update of a purchase bill.

    Draft bills: every field below is editable. Once received (or later),
    the router (services/purchase_bills: update_purchase_bill) only
    accepts our_reference, notes, due_date, credit_days, document_url and
    line_units — bill_no, bill_date, lines and is_inter_state are locked
    post-receipt, matching the same rule applied to sales invoices
    (services/sales_invoices).

    THE TWO FREE-TEXT PARTICULARS CAN BE CLEARED (POST-A-399): our reference and the note. NOT the due date or the credit days (every bill made here
    carries a due date, so the screen refuses to empty one that is on file and a null for either still reads "not sent"), and NOT the bill number,
    the attached copy of the supplier's invoice or the Form 15CA / 15CB references: those are the evidence of the bill, and a request that sends one
    as null still reads it as "not sent". (The screen refuses to empty the Form 15CA DATE, POST-A-388; it does not yet refuse to empty the other
    evidence texts, which is still POST-A-399's.)
    """
    #: The rate of the tax too (POST-A-859): null takes a draft back to the bill's own rate, and a received bill refuses either as locked content.
    CLEARABLE: ClassVar[FrozenSet[str]] = frozenset({"our_reference", "notes", "tds_exchange_rate", "tds_exchange_rate_date", "supplier_invoice_date"})
    bill_date: PatchIsoDate = None
    # A draft's (POST-A-964). Null says the invoice's day is the day in the books.
    supplier_invoice_date: PatchIsoDate = None
    due_date: PatchIsoDate = None
    credit_days: Optional[int] = None
    bill_no: Optional[str] = None
    our_reference: Optional[str] = None
    lines: Optional[list[PurchaseBillLineIn]] = None
    #: Sent with the lines, which it is checked against. Lines sent without it leave the bill at our own working.
    printed: Optional[PrintedFiguresIn] = None
    notes: Optional[str] = None
    is_inter_state: Optional[bool] = None
    # Attach (or replace) the original invoice after the bill was already
    # created — e.g. the CA scans a paper copy later. See PurchaseBillIn.
    document_url: Optional[str] = None
    # Editable on a DRAFT, like everything above it. It was on PurchaseBillIn
    # and not here, so a bill created with the wrong answer could not be
    # corrected even while it was still a draft — while the same flag has
    # always been editable on a draft sales invoice.
    is_reverse_charge: Optional[bool] = None
    # ── FORM 15CA / 15CB, AND THEY ARE EDITABLE AFTER RECEIPT ────────────────
    #
    # Same shape as the shipping bill on an export (migration 349): these come
    # into existence AFTER the document they belong to.
    #
    #   Form 15CB is the chartered accountant's certificate on a remittance to
    #   a non-resident, and its UDIN is generated on the ICAI portal when the
    #   CA signs it. Form 15CA is the remitter's own declaration, filed on the
    #   income-tax portal, and the acknowledgement number only exists once it
    #   has been filed.
    #
    # A bill is entered when it arrives; the remittance, the certificate and
    # the declaration follow. Locked with the rest of the bill at receipt there
    # would be no moment at which a CA could record any of the three, so the
    # columns (which the create path has always written) would stay empty for
    # every bill that was not born complete.
    #
    # None of the three is a particular of the SUPPLIER's invoice, so CGST s.34
    # is untouched: they are this client's own compliance references for the
    # payment, not a statement about what was supplied.
    form_15ca_ack_no: Optional[str] = None
    form_15ca_filed_on: Optional[str] = None
    form_15cb_udin: Optional[str] = None
    # {line_id: new unit} — always allowed regardless of status, same
    # rationale as SalesInvoiceUpdateIn.line_units above.
    line_units: Optional[dict[str, str]] = None
    # {line_id: why the line bears no GST, or null to clear it} (POST-A-059): allowed at any status, as the unit is. It moves no amount
    # and no tax; it places a 0% line in GSTR-3B Table 5. Refused once the period's return is filed, as every edit of a bill is.
    line_untaxed_kinds: Optional[dict[str, Optional[str]]] = None
    # A draft's registration (POST-B-091); a received bill refuses it. A null reads "not sent".
    registration_gstin: Optional[str] = None
    # A draft's rent months (POST-A-723), sent as a pair; a received bill refuses them. To go back to the bill's own month, send that
    # month's first day and 1.
    rent_month_from: PatchIsoDate = None
    rent_month_count: Optional[int] = None
    # A draft's own rate for its tax (POST-A-859), sent as a pair with the lines; null for both takes it back to the bill's rate.
    tds_exchange_rate: Optional[Decimal] = None
    tds_exchange_rate_date: PatchIsoDate = None

    @model_validator(mode="after")
    def _rent_months(self):
        problem = _rent_months_problem(self.rent_month_from, self.rent_month_count)
        if problem:
            raise ValueError(problem)
        return self

    @field_validator("registration_gstin")
    @classmethod
    def _registration_choice(cls, v: Optional[str]) -> Optional[str]:
        return registration_choice(v)

    @field_validator("form_15ca_filed_on")
    @classmethod
    def _the_15ca_has_been_filed(cls, v):
        return _form_15ca_day(v, a_blank_is_no_date=False)

    @field_validator("line_units")
    @classmethod
    def _normalize_line_units(cls, v: Optional[dict[str, str]]) -> Optional[dict[str, str]]:
        if v is None:
            return None
        return {k: (val.strip().upper() if val else val) for k, val in v.items()}


class BillFromDocumentIn(BaseModel):
    """Create a draft bill from AI-extracted document data. Always draft — CA must review."""
    client_id: str
    extracted_data: dict[str, Any] = {}
    #: The supplier a person chose for a reading no vendor matched (POST-B-083's review queue). It must be one of this client's
    #: vendors; without it the vendor is matched from the reading as before.
    vendor_id: Optional[str] = None


class ReceiptAllocationIn(BaseModel):
    sales_invoice_id: str
    allocated_paise: int

    @field_validator("allocated_paise")
    @classmethod
    def non_negative(cls, v: int) -> int:
        if v < 0:
            raise ValueError("allocated_paise must be non-negative.")
        return v


class ReceiptIn(BaseModel):
    """Create a customer receipt. Auto-creates journal Dr Bank (+ Dr TDS Receivable
    when tds_paise > 0) / Cr Trade Receivables. Settlement = amount_paise + tds_paise."""
    client_id: str
    customer_id: str
    receipt_date: IsoDate  # YYYY-MM-DD
    amount_paise: int
    # TDS THE CUSTOMER WITHHELD from this payment — §194C, §194J or whichever
    # section their payment falls under. The comment here used to say "deducted
    # by the client on the firm fee", which is the CA firm's own billing and the
    # wrong party: this is the CLIENT's sales receipt and the deductor is the
    # client's customer.
    #
    # The settlement is amount + TDS because §198 deems the tax deducted to be
    # income received and §199 gives the deductee credit for it, so a customer
    # who banks ₹90,000 and deposits ₹10,000 has discharged the whole ₹1,00,000
    # invoice. Nothing SENT this until SALES-07 — the field, the journal leg and
    # the settlement arithmetic all worked and no screen filled it in.
    #
    # ON A RECEIPT IN A FOREIGN CURRENCY (POST-B-339) this stays RUPEES, the credit as the certificate or Form 26AS shows it, and
    # `tds_txn` beside it is the same tax in the receipt's currency, in its minor units, which is what settles the invoice. Both or
    # neither, and only Indian tax: a tax another country withheld is not TDS and gives no credit under s.199.
    tds_paise: int = 0
    tds_txn: int = Field(0, ge=0)
    # WHAT THE RECEIPT WRITES OFF (POST-B-172, migration 826): a shortfall the firm will not collect, books-only, to Bad Debts
    # ('bad_debt') or Discount Allowed ('discount'), with no GST effect (a CGST s.34 credit note is a separate, deliberate act). The
    # receipt then settles amount + TDS + this, and the whole of it must be applied to invoices: a write-off is the rest of an
    # invoice, never a credit balance. Both or neither.
    writeoff_paise: int = Field(0, ge=0)
    writeoff_kind: Optional[Literal["bad_debt", "discount"]] = None
    # "bank_transfer" was never a valid value against the receipts.payment_mode
    # CHECK constraint (migration 050: bank/cash/cheque/upi/neft/rtgs/online,
    # widened by migration 161) — any caller relying on this default violated
    # it against a real database (R2.12 adversarial review). "bank" is correct.
    payment_mode: str = fact("bank")
    bank_account_id: Optional[str] = None
    reference_no: Optional[str] = None
    notes: Optional[str] = None
    allocations: list[ReceiptAllocationIn] = []
    # Multi-Currency (Phase 3) — must match the settled invoice's currency; amounts
    # are in that currency's minor units. Settlement uses the invoice's frozen rate.
    currency: Optional[str] = None
    exchange_rate: Optional[Decimal] = None
    # ── GSTR-1 Table 11A: tax on an advance received (migration 286) ─────────
    #
    # CGST Act s.13(2) makes an advance for SERVICES taxable when it is
    # received; Notification 66/2017-Central Tax removed the charge for GOODS,
    # where the liability arises at the invoice instead (s.12(2)(a), for a person not under composition). So
    # these matter only for a client marked gst_advance_tax_applicable, and are
    # optional for everyone else.
    #
    # gst_advance_service.table_11_sections has read these three columns since
    # migration 286 and skips any receipt missing a rate or a place of supply.
    # NOTHING HAS EVER WRITTEN THEM: they were absent from this model, from
    # both receipt payloads and from the frontend, so the only place they were
    # ever set was a test fixture seeding the database directly — green in CI
    # and dead in production. The same shape as bank_account_id (SALES-08),
    # which was accepted by this model and dropped by the service.
    #
    # An advance without them is still RECORDED and still appears in
    # advances_report; what it cannot do is be declared, because a guessed rate
    # is a guessed liability on a filed return.
    gst_rate_bps: Optional[int] = None
    place_of_supply: Optional[str] = None   # 2-digit state code
    is_interstate: Optional[bool] = None
    # WHICH OF THE CLIENT'S GST REGISTRATIONS RECEIVED IT (POST-B-091, migration 795). None is the main registration. It is the
    # registration whose Table 11 declares the advance, for a client whose advances bear tax.
    registration_gstin: Optional[str] = None

    @field_validator("registration_gstin")
    @classmethod
    def _registration_choice(cls, v: Optional[str]) -> Optional[str]:
        return registration_choice(v)

    @model_validator(mode="after")
    def _tax_in_a_foreign_currency_needs_one(self):
        if self.tds_txn and (self.currency or "INR").strip().upper() == "INR":
            raise ValueError("The tax withheld in a foreign currency belongs to a receipt in that currency. On a rupee receipt give it in rupees only.")
        return self

    @model_validator(mode="after")
    def _writeoff_has_its_kind(self):
        if (self.writeoff_paise > 0) != (self.writeoff_kind is not None):
            raise ValueError("A write-off needs both its amount and what it is (a bad debt or a discount allowed), or neither.")
        return self

    @field_validator("gst_rate_bps")
    @classmethod
    def _rate_in_range(cls, v: Optional[int]) -> Optional[int]:
        """Bounded, not enumerated.

        CLAUDE.md is explicit that GST rate slabs are per-line on the document
        and deliberately NOT a central table in this codebase — so a list of
        allowed rates here would be the very thing that file says not to build,
        and would refuse a rate a notification adds. 0 to 100% is the range a
        basis-point rate can occupy at all; anything outside it is a typo or a
        unit mix-up (1800 is 18%, 18 is 0.18%).
        """
        if v is None:
            return None
        if not 0 <= v <= 10000:
            raise ValueError(
                "gst_rate_bps is BASIS POINTS: 1800 is 18%. It must be between "
                "0 and 10000.")
        return v

    @field_validator("place_of_supply")
    @classmethod
    def _pos_is_a_state(cls, v: Optional[str]) -> Optional[str]:
        if v is None:
            return None
        v = v.strip()
        if not v:
            return None
        from domain.gst.validator import VALID_STATE_CODES
        if v not in VALID_STATE_CODES:
            raise ValueError(
                f"'{v}' is not a GST state code. Table 11A is declared per "
                "place of supply, so an advance with the wrong one is declared "
                "against the wrong state.")
        return v

    @field_validator("amount_paise")
    @classmethod
    def positive(cls, v: int) -> int:
        if v <= 0:
            raise ValueError("Receipt amount must be positive.")
        return v

    @field_validator("tds_paise")
    @classmethod
    def tds_non_negative(cls, v: int) -> int:
        if v < 0:
            raise ValueError("tds_paise must be non-negative.")
        return v

    @model_validator(mode="after")
    def allocations_dont_exceed_settlement(self) -> "ReceiptIn":
        # Settlement capacity includes TDS deducted at source.
        total = sum(a.allocated_paise for a in self.allocations)
        settlement = self.amount_paise + self.tds_paise
        if total > settlement:
            raise ValueError(
                f"Total allocated ({amount_text(total, self.currency)}) exceeds settlement value "
                f"({amount_text(settlement, self.currency)} = amount {amount_text(self.amount_paise, self.currency)} "
                f"+ TDS {amount_text(self.tds_paise, self.currency)})."
            )
        return self


class ReceiptAllocationsUpdateIn(BaseModel):
    allocations: list[ReceiptAllocationIn]


class PurchasePaymentAllocationIn(BaseModel):
    purchase_bill_id: str
    allocated_paise: int

    @field_validator("allocated_paise")
    @classmethod
    def non_negative(cls, v: int) -> int:
        if v < 0:
            raise ValueError("allocated_paise must be non-negative.")
        return v


class PurchasePaymentIn(BaseModel):
    """Record a vendor payment. What settles a bill had its TDS deducted when the bill was booked; what is paid before any bill is an advance, and has it
    deducted here: `amount_paise` is then the sum before the tax, and the supplier is sent the rest."""
    client_id: str
    vendor_id: str
    payment_date: IsoDate  # YYYY-MM-DD
    amount_paise: int
    purchase_bill_id: Optional[str] = None   # link to the bill being paid (AP sub-ledger)
    # "bank_transfer" was never a valid value against the purchase_payments.
    # payment_mode CHECK constraint (migration 050, widened by 161) — see the
    # identical fix on ReceiptIn.payment_mode above.
    payment_mode: str = fact("bank")
    bank_account_id: Optional[str] = None
    reference_no: Optional[str] = None
    notes: Optional[str] = None
    # Multi-Currency (Phase 3) — must match the settled bill's currency; amount is in
    # that currency's minor units. Settlement uses the bill's frozen rate.
    currency: Optional[str] = None
    exchange_rate: Optional[Decimal] = None
    # The rate the TDS on an advance to a supplier outside India is worked at, and the day it was published for (POST-B-136, migration 954): a bill's pair of
    # the same name, for a payment made before its bill. Blank uses the payment's own rate, and the answer says so.
    tds_exchange_rate: Optional[Decimal] = None
    tds_exchange_rate_date: OptionalIsoDate = None
    # ONE PAYMENT, SEVERAL BILLS (PUR-22). A practice settles a month's
    # supplier bills with one NEFT; recording six payments against one bank
    # line means six fabricated references and six journal entries.
    # `services/purchase_payment_service.create_payment_core` has done the
    # multi-bill settlement since migration 226 — CAS-guarded per bill, live
    # outstanding pre-validated, compensated on failure — and the only caller
    # was the bank match queue. Sending this list routes the request there.
    # Mutually exclusive with `purchase_bill_id`: the two say the same thing
    # in two shapes, and a request carrying both is a caller who does not know
    # which one it means.
    allocations: Optional[list[PurchasePaymentAllocationIn]] = None
    # A DISCOUNT RECEIVED AT SETTLEMENT (POST-B-172, migration 826): the rest of the bills this payment settles, which the supplier
    # agreed not to ask for, books-only to Discount Received with no GST effect. The payment then settles amount + this, the whole of it
    # applied to the bills it names (`allocations`); a payment that names no bills has nothing to take a discount on.
    discount_paise: int = Field(0, ge=0)


class PurchasePaymentAllocationsUpdateIn(BaseModel):
    allocations: list[PurchasePaymentAllocationIn]

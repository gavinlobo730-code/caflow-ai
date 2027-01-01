"""
Pydantic request models for the Product & Service master (Sales-Invoice Batch
6; broadened to goods in the HSN/SAC architecture redesign, migration 180;
made client-owned in migration 182 — "Client B must never inherit Client A's
products"; given real stock/valuation tracking for kind='good' items in
migration 188 — see services/inventory_service.py).

A billing preset for goods AND services. The catalogue stores the defaults
the invoice editor drops onto a line (all still CA-editable afterwards) PLUS,
for kind='good' items only, an opening stock balance and the current
moving-average cost. `hsn_sac`, when provided, must be a code from the
firm's own `firm_hsn_library` (the firm-wide shared library — a Product/
Service is client-owned, but the HSN/SAC it references still comes from the
one library shared across the firm's clients) — checked by the router (not
here), since that check needs a DB read.
"""
from pydantic import BaseModel, field_validator, model_validator

from domain.gst import uqc as _uqc
from domain.gst.goods_or_services import catalogue_kind
from domain.inventory.capital_goods import CAPITAL_GOOD, is_capital_good
from typing import ClassVar, FrozenSet, Optional
from models.invoices import ledger_id_or_none
from models.iso_date import OptionalIsoDate
from models.said import fact


class ServiceCatalogueIn(BaseModel):
    client_id: str
    name: str
    description: Optional[str] = None
    kind: str = fact("service")                       # 'good' | 'service' | 'capital_good'
    hsn_sac: Optional[str] = None                # must exist in the firm's firm_hsn_library
    gst_rate_bps: Optional[int] = None                # None is "not said"; a pre-fill only, never used in tax math
    default_rate_paise: int = 0                 # integer paise (money rule); 0 = no default price
    purchase_price_paise: Optional[int] = None   # optional; integer paise
    unit: Optional[str] = None                   # official CBIC UQC code — goods only
    # A SECOND unit the item may be bought or sold in (migration 409). The
    # stock ledger is always kept in `unit`; a quantity typed in this one is
    # converted at the door by domain/inventory/units.to_primary and nothing
    # ever stores a quantity in it. Both or neither — see the pair validator.
    alternate_unit: Optional[str] = None
    units_per_alternate: Optional[float] = None
    # The on-hand quantity at or below which to reorder. NULL is NOT zero:
    # zero is a real answer meaning "tell me when it runs out", so an absent
    # level is reported by domain/inventory/reorder as its own state.
    reorder_level_units: Optional[float] = None
    category: Optional[str] = None
    notes: Optional[str] = None
    # The sales ledger a new sales line naming this item starts from (POST-B-177, migration 864). None is the client's Sales ledger. An
    # active income ledger of the client, checked by the router (`services/income_ledger.assert_usable`); a line keeps the one it was
    # saved with when this changes.
    income_account_id: Optional[str] = None
    # Opening stock balance — goods only, meaningless for services. Seeds the
    # moving-average costing ledger (services/inventory_service.seed_opening_balance).
    opening_qty_units: Optional[float] = None
    opening_cost_paise: Optional[int] = None
    # The "as of" date the opening balance is struck at — distinct from when
    # the row is created. Optional: the router defaults to the client's
    # financial-year start (matching QuickBooks Online / Zoho Books, and the
    # platform's own opening_balance_service.py convention for AR/AP/bank
    # opening balances) rather than silently using today's date.
    opening_balance_date: OptionalIsoDate = None

    @field_validator("income_account_id")
    @classmethod
    def income_ledger_is_an_id(cls, v: Optional[str]) -> Optional[str]:
        return ledger_id_or_none(v, "The sales ledger")

    @field_validator("name")
    @classmethod
    def name_not_blank(cls, v: str) -> str:
        v = (v or "").strip()
        if not v:
            raise ValueError("Product/service name cannot be blank.")
        return v

    @field_validator("kind")
    @classmethod
    def kind_valid(cls, v: str) -> str:
        # Either door's word is accepted and the catalogue's own is stored (POST-A-107): `goods` is `good`, `services` is `service`.
        # A capital good (migration 816, POST-A-662) is goods for GST and is never stocked; it has one spelling.
        if is_capital_good(v):
            return CAPITAL_GOOD
        word = catalogue_kind(v)
        if word is None:
            raise ValueError("kind must be 'good' (stocked), 'service' or 'capital_good' (bought to keep, never stocked).")
        return word

    @field_validator("gst_rate_bps")
    @classmethod
    def gst_rate_in_range(cls, v: Optional[int]) -> Optional[int]:
        if v is None:
            return v
        if v < 0 or v > 10000:
            raise ValueError("GST rate must be between 0% and 100% (0–10000 bps).")
        return v

    @field_validator("default_rate_paise")
    @classmethod
    def rate_non_negative(cls, v: int) -> int:
        if v < 0:
            raise ValueError("Default rate cannot be negative.")
        return v

    @field_validator("purchase_price_paise")
    @classmethod
    def purchase_price_non_negative(cls, v: Optional[int]) -> Optional[int]:
        if v is not None and v < 0:
            raise ValueError("Purchase price cannot be negative.")
        return v

    @field_validator("unit")
    @classmethod
    def normalize_unit(cls, v: Optional[str]) -> Optional[str]:
        # Normalize only — do NOT reject values outside VALID_UQC_CODES. An
        # existing product/service may carry a pre-UQC-dropdown free-text
        # value; rejecting it would make the row un-editable for any
        # unrelated field change. The new UI's dropdown only offers valid
        # UQC codes, so new/changed unit values are compliant by construction.
        # Delegates to `domain/gst/uqc.normalise` — the authority this
        # validator used to name in a COMMENT and never import. Same
        # answer as the respelling it replaces (case, whitespace, and
        # empty reads as absent); asking means a later change to what
        # normalising means happens in one place.
        return _uqc.normalise(v)

    @field_validator("opening_qty_units")
    @classmethod
    def opening_qty_is_a_storable_quantity(cls, v: Optional[float]) -> Optional[float]:
        """Non-negative AND within the column's three decimals (INV-09).

        `domain.quantity.quantity_violation` is the rule every other quantity
        door already asks — the adjustment, the count sheet, both document line
        models — and the OPENING one did not, so `opening_qty_units=1.2345` was
        accepted while the same figure on a stock adjustment was refused.
        `seed_opening_balance` then derives `value_delta_paise` from the
        UNROUNDED figure while Postgres rounds `quantity_delta` to
        NUMERIC(10,3), which is exactly the drift `domain/quantity.py`'s own
        docstring says it exists to stop.
        """
        from domain.quantity import quantity_violation
        if v is not None and v < 0:
            raise ValueError("Opening quantity cannot be negative.")
        problem = quantity_violation(v)
        if problem:
            raise ValueError(problem)
        return v

    @field_validator("opening_cost_paise")
    @classmethod
    def opening_cost_non_negative(cls, v: Optional[int]) -> Optional[int]:
        if v is not None and v < 0:
            raise ValueError("Opening cost cannot be negative.")
        return v


    @field_validator("alternate_unit")
    @classmethod
    def normalize_alternate_unit(cls, v: Optional[str]) -> Optional[str]:
        """Same normalisation as `unit`, and for the same reason — one spelling.

        Runs BEFORE the pair validator (Pydantic orders field validators ahead
        of model ones), so the pair check and the stored value see the same
        string. An empty string reads as absent, which on the PATCH door is
        how a CA CLEARS the pair; `update_service` tells that apart from
        "unchanged" by asking `model_fields_set`.
        """
        return _uqc.normalise(v)
    @field_validator("units_per_alternate", "reorder_level_units")
    @classmethod
    def a_stored_quantity_keeps_three_decimals(cls, v):
        """INV-09's rule on the two new NUMERIC(10,3) columns (migration 409).

        Asked on BOTH doors, because a validator on one is one PATCH from
        being none — which is exactly how `opening_qty_units` came to be
        guarded on create and not on edit.
        """
        from domain.quantity import quantity_violation
        problem = quantity_violation(v)
        if problem:
            raise ValueError(problem)
        return v

    @field_validator("reorder_level_units")
    @classmethod
    def reorder_level_not_negative(cls, v):
        # Zero is allowed and is a real answer — "tell me when it runs out".
        # Negative is not a level.
        if v is not None and v < 0:
            raise ValueError("A reorder level cannot be negative.")
        return v

    @model_validator(mode="after")
    def a_capital_good_carries_no_stock(self):
        """A capital good is never stocked, so it has no opening stock, no reorder level and no second unit to count stock in.
        Refused in words rather than stored and ignored, as a service's would be: a CA who typed an opening quantity for a machine
        expects it to be somewhere."""
        if self.kind == CAPITAL_GOOD:
            stock = [name for name, value in (("opening stock", self.opening_qty_units), ("opening cost", self.opening_cost_paise),
                                              ("reorder level", self.reorder_level_units), ("second unit", self.alternate_unit))
                     if value not in (None, 0, "")]
            if stock:
                raise ValueError(f"A capital good is bought to keep and is never stocked, so it has no {', '.join(stock)}. "
                                 "Record the asset in the fixed asset register from its bill.")
        return self

    @model_validator(mode="after")
    def alternate_unit_and_its_factor_agree(self):
        """Both or neither, a real UQC, and not the primary unit itself.

        `domain/inventory/units.problem_with_pair` is the authority and is
        asked here rather than restated: the factor's DIRECTION is the thing
        that is easy to get wrong (a box of twelve applied upside down is a
        144x error that still looks like a plausible quantity), and one place
        that knows it beats a door that re-derives it.

        Note this REFUSES an alternate unit outside the UQC list where `unit`
        only normalises it. That is not an inconsistency: `unit` carries a
        carve-out for rows that predate the dropdown, and a column added by
        migration 409 has no such rows — so GST-29's argument applies with
        nothing on the other side of it.
        """
        from domain.inventory.units import problem_with_pair
        problem = problem_with_pair(self.unit, self.alternate_unit,
                                    self.units_per_alternate)
        if problem:
            raise ValueError(problem)
        return self



class ServiceCatalogueUpdateIn(BaseModel):
    """Partial edit. Any field left None is untouched; `is_active` toggles
    archive (false) / restore (true). `kind` is immutable after creation —
    archive and re-create instead."""
    #: What an edit may CLEAR (POST-A-399, fifth slice; read through `models.clearable.patch_dict`). Every one of these is a HINT or a
    #: soft particular of the item and never a fact a document or a return reads back: a line copies the description, the code, the
    #: unit and the price when the item is PICKED and keeps its own afterwards (see routers/service_catalogue.py's header), so taking
    #: one away changes what the next line starts from and nothing already written. The description, the item group and the note are
    #: free text. The HSN/SAC code and the unit are optional on a new item, so "none recorded" is a state the item can already be in;
    #: the unit is still judged with the alternate unit against the MERGED row, so it cannot be removed from under a conversion.
    #: The two figures are ones whose NULL is its own answer: no purchase price recorded (a bill line then starts blank), and no
    #: reorder level chosen (the reorder list then says no level is recorded, where a level of 0 means "tell me when it runs out").
    #: The sales ledger's absence is its own answer too: the next line posts to the client's Sales ledger.
    #: NOT the name (required), the selling price and GST rate (the form always sends a figure), the opening stock (a posting, with
    #: a door of its own) and the alternate-unit pair (cleared together by `_alternate_unit_problem`, as before).
    CLEARABLE: ClassVar[FrozenSet[str]] = frozenset({
        "description", "category", "notes", "hsn_sac", "unit", "purchase_price_paise", "reorder_level_units", "income_account_id"})

    name: Optional[str] = None
    description: Optional[str] = None
    hsn_sac: Optional[str] = None
    gst_rate_bps: Optional[int] = None
    default_rate_paise: Optional[int] = None
    purchase_price_paise: Optional[int] = None
    unit: Optional[str] = None
    # See ServiceCatalogueIn. On this PARTIAL door the pair cannot be settled
    # from the request alone — `unit` may be absent because it is unchanged —
    # so routers/service_catalogue.update_service asks
    # domain/inventory/units.problem_with_pair against the MERGED row. An
    # empty-string alternate_unit is an explicit CLEAR of both columns.
    alternate_unit: Optional[str] = None
    units_per_alternate: Optional[float] = None
    reorder_level_units: Optional[float] = None
    category: Optional[str] = None
    notes: Optional[str] = None
    income_account_id: Optional[str] = None
    is_active: Optional[bool] = None
    opening_qty_units: Optional[float] = None
    opening_cost_paise: Optional[int] = None
    #: judged by `routers/service_catalogue._resolve_opening_balance_date`, where a blank sent asks for the client's financial-year start and is not
    #: "keep the stored date" (POST-A-380: bare on purpose)
    opening_balance_date: Optional[str] = None

    @field_validator("income_account_id")
    @classmethod
    def income_ledger_is_an_id(cls, v: Optional[str]) -> Optional[str]:
        return ledger_id_or_none(v, "The sales ledger")

    @field_validator("name")
    @classmethod
    def name_not_blank(cls, v: Optional[str]) -> Optional[str]:
        if v is None:
            return v
        v = v.strip()
        if not v:
            raise ValueError("Product/service name cannot be blank.")
        return v

    @field_validator("gst_rate_bps")
    @classmethod
    def gst_rate_in_range(cls, v: Optional[int]) -> Optional[int]:
        if v is None:
            return v
        if v < 0 or v > 10000:
            raise ValueError("GST rate must be between 0% and 100% (0–10000 bps).")
        return v

    @field_validator("default_rate_paise")
    @classmethod
    def rate_non_negative(cls, v: Optional[int]) -> Optional[int]:
        if v is not None and v < 0:
            raise ValueError("Default rate cannot be negative.")
        return v

    @field_validator("purchase_price_paise")
    @classmethod
    def purchase_price_non_negative(cls, v: Optional[int]) -> Optional[int]:
        if v is not None and v < 0:
            raise ValueError("Purchase price cannot be negative.")
        return v

    @field_validator("unit")
    @classmethod
    def normalize_unit(cls, v: Optional[str]) -> Optional[str]:
        # Normalize only — do NOT reject values outside VALID_UQC_CODES. An
        # existing product/service may carry a pre-UQC-dropdown free-text
        # value; rejecting it would make the row un-editable for any
        # unrelated field change. The new UI's dropdown only offers valid
        # UQC codes, so new/changed unit values are compliant by construction.
        # Delegates to `domain/gst/uqc.normalise` — the authority this
        # validator used to name in a COMMENT and never import. Same
        # answer as the respelling it replaces (case, whitespace, and
        # empty reads as absent); asking means a later change to what
        # normalising means happens in one place.
        return _uqc.normalise(v)

    @field_validator("opening_qty_units")
    @classmethod
    def opening_qty_is_a_storable_quantity(cls, v: Optional[float]) -> Optional[float]:
        """Non-negative AND within the column's three decimals (INV-09).

        `domain.quantity.quantity_violation` is the rule every other quantity
        door already asks — the adjustment, the count sheet, both document line
        models — and the OPENING one did not, so `opening_qty_units=1.2345` was
        accepted while the same figure on a stock adjustment was refused.
        `seed_opening_balance` then derives `value_delta_paise` from the
        UNROUNDED figure while Postgres rounds `quantity_delta` to
        NUMERIC(10,3), which is exactly the drift `domain/quantity.py`'s own
        docstring says it exists to stop.
        """
        from domain.quantity import quantity_violation
        if v is not None and v < 0:
            raise ValueError("Opening quantity cannot be negative.")
        problem = quantity_violation(v)
        if problem:
            raise ValueError(problem)
        return v

    @field_validator("opening_cost_paise")
    @classmethod
    def opening_cost_non_negative(cls, v: Optional[int]) -> Optional[int]:
        if v is not None and v < 0:
            raise ValueError("Opening cost cannot be negative.")
        return v


    @field_validator("alternate_unit")
    @classmethod
    def normalize_alternate_unit(cls, v: Optional[str]) -> Optional[str]:
        """Same normalisation as `unit`, and for the same reason — one spelling.

        Runs BEFORE the pair validator (Pydantic orders field validators ahead
        of model ones), so the pair check and the stored value see the same
        string. An empty string reads as absent, which on the PATCH door is
        how a CA CLEARS the pair; `update_service` tells that apart from
        "unchanged" by asking `model_fields_set`.
        """
        return _uqc.normalise(v)
    @field_validator("units_per_alternate", "reorder_level_units")
    @classmethod
    def a_stored_quantity_keeps_three_decimals(cls, v):
        """INV-09's rule on the two new NUMERIC(10,3) columns (migration 409).

        Asked on BOTH doors, because a validator on one is one PATCH from
        being none — which is exactly how `opening_qty_units` came to be
        guarded on create and not on edit.
        """
        from domain.quantity import quantity_violation
        problem = quantity_violation(v)
        if problem:
            raise ValueError(problem)
        return v

    @field_validator("reorder_level_units")
    @classmethod
    def reorder_level_not_negative(cls, v):
        # Zero is allowed and is a real answer — "tell me when it runs out".
        # Negative is not a level.
        if v is not None and v < 0:
            raise ValueError("A reorder level cannot be negative.")
        return v


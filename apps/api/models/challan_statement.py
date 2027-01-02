"""What a CA records for a tax deducted with a statement of its own (POST-A-592): the payment, and each person paid.

A blank stays unknown and the prepared statement asks for it. What makes a statement impossible (shares that do not come to the whole, a PAN that cannot be one, a day
before the payment) is refused here, in words. The rules are `domain/tds/challan_statement.py`.
"""
from __future__ import annotations

from datetime import date
from typing import Annotated, Literal, Optional, Union

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from core.ist_clock import ist_today
from domain.money_text import percent_text
from domain.pan import normalised, pan_problem
from models.iso_date import IsoDate, OptionalIsoDate
from models.said import fact

Paise = Annotated[Optional[int], Field(ge=0, le=10**15)]
Bps = Annotated[Optional[int], Field(ge=0, le=10_000)]
ShareBps = Annotated[Optional[int], Field(ge=1, le=10_000)]
_WHOLE = 10_000


class _Typed(BaseModel):
    """What a person typed: nothing unknown is taken, and a blank box is nothing said."""
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    @model_validator(mode="before")
    @classmethod
    def _a_blank_says_nothing(cls, data: object) -> object:
        return {k: None if isinstance(v, str) and not v.strip() else v for k, v in data.items()} if isinstance(data, dict) else data


class OtherPayerIn(_Typed):
    """Another buyer or tenant, whom the form names beside the client."""
    name: str = Field(max_length=200)
    pan: Optional[str] = Field(None, max_length=10)
    share_bps: int = Field(ge=1, le=_WHOLE)

    @field_validator("pan")
    @classmethod
    def _can_be_a_pan(cls, v: Optional[str]) -> Optional[str]:
        return _a_pan(v)


def _a_pan(v: Optional[str]) -> Optional[str]:
    problem = pan_problem(v) if v else None
    if problem:
        raise ValueError(problem)
    return normalised(v) if v else None


# ── the payment, one shape for each kind ────────────────────────────────

class _Shared(_Typed):
    client_share_bps: int = Field(_WHOLE, ge=1, le=_WHOLE)
    other_payers: list[OtherPayerIn] = Field(default_factory=list, max_length=50)

    @model_validator(mode="after")
    def _the_payers_come_to_the_whole(self) -> "_Shared":
        total = self.client_share_bps + sum(p.share_bps for p in self.other_payers)
        if total != _WHOLE:
            raise ValueError(f"The client's share and the other buyers' or tenants' shares come to {percent_text(total)}. They have to come to 100%.")
        return self


class PropertyFacts(_Shared):
    property_address: Optional[str] = Field(None, max_length=500)
    property_type: Optional[Literal["land", "building", "agricultural"]] = None
    agreement_date: OptionalIsoDate = None
    registration_date: OptionalIsoDate = None
    stamp_value_paise: Paise = None
    #: With every charge that comes with the property: club membership, car parking, electricity or water, maintenance, advance (the section's Explanation).
    consideration_paise: Paise = None
    mode: Literal["lumpsum", "first", "subsequent", "last"] = fact("lumpsum")
    previous_acknowledgement: Optional[str] = Field(None, max_length=40)
    stamp_method: Optional[Literal["at_the_last", "in_proportion"]] = None


class RentFacts(_Shared):
    over_the_limit: Optional[bool] = None
    property_address: Optional[str] = Field(None, max_length=500)
    property_type: Optional[Literal["land", "building", "both"]] = None
    months: Optional[int] = Field(None, ge=1, le=12)
    because: Optional[Literal["year_end", "tenancy_end"]] = None
    year_rent_paise: Paise = None
    highest_month_rent_paise: Paise = None
    last_month_rent_paise: Paise = None
    rent_of_months_over_paise: Paise = None

    @model_validator(mode="after")
    def _the_rents_agree(self) -> "RentFacts":
        year = self.year_rent_paise
        for what, part in (("The dearest month's rent", self.highest_month_rent_paise), ("The last month's rent", self.last_month_rent_paise),
                           ("The rent of the months over ₹50,000", self.rent_of_months_over_paise)):
            if year is not None and part is not None and part > year:
                raise ValueError(f"{what} is more than the whole year's rent.")
        if self.highest_month_rent_paise is not None and self.last_month_rent_paise is not None and self.last_month_rent_paise > self.highest_month_rent_paise:
            raise ValueError("The last month's rent is more than the dearest month's.")
        return self


class ContractFacts(_Typed):
    must_deduct_otherwise: Optional[bool] = None


class AssetFacts(_Typed):
    over_the_limit: Optional[bool] = None
    transaction: Optional[Literal["cash", "in_kind"]] = None


# ── the person paid ───────────────────────────────────────────────

class _Payee(_Typed):
    name: str = Field(max_length=200)
    pan_state: Literal["valid", "missing", "inoperative"]
    pan: Optional[str] = Field(None, max_length=10)
    email: Optional[str] = Field(None, max_length=200)
    phone: Optional[str] = Field(None, max_length=30)
    certificate_no: Optional[str] = Field(None, max_length=40)
    certificate_rate_bps: Bps = None

    @field_validator("pan")
    @classmethod
    def _can_be_a_pan(cls, v: Optional[str]) -> Optional[str]:
        return _a_pan(v)

    @model_validator(mode="after")
    def _the_pan_agrees_with_what_is_said_of_it(self) -> "_Payee":
        if self.pan_state == "missing" and self.pan:
            raise ValueError(f"{self.name} has a PAN here and is said to have given none. Change one of the two.")
        if self.pan_state != "missing" and not self.pan:
            raise ValueError(f"Type {self.name}'s PAN, or say that none was given.")
        return self


class _WithAShare(_Payee):
    share_bps: int = Field(_WHOLE, ge=1, le=_WHOLE)


class PropertyPayee(_WithAShare):
    paid_paise: int = Field(ge=0, le=10**15)
    previous_paise: Paise = None
    previous_base_paise: Paise = None


class RentPayee(_WithAShare):
    pass


class ContractPayee(_Payee):
    nature: Optional[Literal["contract", "commission", "professional"]] = None
    agreement_date: OptionalIsoDate = None
    paid_paise: int = Field(ge=0, le=10**15)
    earlier_paise: Paise = None
    earlier_taxed_paise: Paise = None

    @model_validator(mode="after")
    def _taxed_is_part_of_paid(self) -> "ContractPayee":
        return _taxed_within(self)


class AssetPayee(_Payee):
    transfer_date: OptionalIsoDate = None
    total_value_paise: Paise = None
    cash_paise: Paise = None
    in_kind_paise: Paise = None
    exchange_paise: Paise = None
    earlier_paise: Paise = None
    earlier_taxed_paise: Paise = None
    tax_paid_paise: Paise = None
    tax_paid_bsr: Optional[str] = Field(None, pattern=r"^[0-9]{7}$")
    tax_paid_on: OptionalIsoDate = None
    tax_paid_serial: Optional[str] = Field(None, max_length=20)

    @model_validator(mode="after")
    def _taxed_is_part_of_paid(self) -> "AssetPayee":
        if not (self.cash_paise or self.in_kind_paise or self.exchange_paise):
            raise ValueError(f"Type what {self.name} was paid: in money, in kind or in another asset.")
        return _taxed_within(self)


def _taxed_within(payee):
    if (payee.earlier_taxed_paise or 0) > (payee.earlier_paise or 0):
        raise ValueError(f"More was taxed earlier in the year than was paid to {payee.name}.")
    return payee


class NonResidentPayee(PropertyPayee):
    status_code: Optional[Literal["01", "02", "03", "04", "05", "06", "07", "08", "09", "10"]] = None
    address: Optional[str] = Field(None, max_length=500)
    residency_certificate_no: Optional[str] = Field(None, max_length=60)
    tax_id_abroad: Optional[str] = Field(None, max_length=60)
    opted_out: Optional[bool] = None
    gains: Optional[Literal["long_term", "short_term"]] = None
    #: The amount the tax is taken on, where a certificate says it is not the whole payment.
    taxable_paise: Paise = None
    #: With surcharge and cess (the form's note 10).
    rate_bps: Bps = None
    payer_certificate_no: Optional[str] = Field(None, max_length=40)
    form_145_acknowledgement: Optional[str] = Field(None, max_length=40)


# ── the statement ──────────────────────────────────────────────

class _Statement(_Typed):
    event_on: IsoDate
    deducted_on: OptionalIsoDate = None

    @model_validator(mode="after")
    def _the_days_are_in_order(self):
        if self.deducted_on and self.deducted_on < self.event_on:
            raise ValueError("Tax is deducted when the sum is credited or paid, so it cannot have been deducted before that day.")
        if self.deducted_on and date.fromisoformat(str(self.deducted_on)) > ist_today():
            raise ValueError("The day the tax was deducted cannot be after today. Leave it empty until it is.")
        return self


def _the_sellers_come_to_the_whole(statement):
    total = sum(p.share_bps for p in statement.payees)
    if total != _WHOLE:
        raise ValueError(f"The shares of the people paid come to {percent_text(total)}. They have to come to 100%.")
    return statement


def _an_only_payment_has_none_before_it(statement):
    if statement.facts.mode in ("lumpsum", "first") and any(p.previous_paise or p.previous_base_paise for p in statement.payees):
        raise ValueError("A single payment or a first instalment has no earlier instalments. Choose a later instalment, or empty the boxes for what was paid earlier.")
    return statement


class PropertyStatement(_Statement):
    kind: Literal["property"]
    facts: PropertyFacts
    payees: list[PropertyPayee] = Field(min_length=1, max_length=50)
    _whole = model_validator(mode="after")(_the_sellers_come_to_the_whole)
    _earlier = model_validator(mode="after")(_an_only_payment_has_none_before_it)


class RentStatement(_Statement):
    kind: Literal["rent"]
    facts: RentFacts
    payees: list[RentPayee] = Field(min_length=1, max_length=50)
    _whole = model_validator(mode="after")(_the_sellers_come_to_the_whole)


class ContractStatement(_Statement):
    kind: Literal["contract"]
    facts: ContractFacts = Field(default_factory=ContractFacts)
    payees: list[ContractPayee] = Field(min_length=1, max_length=50)


class AssetStatement(_Statement):
    kind: Literal["virtual_asset"]
    facts: AssetFacts = Field(default_factory=AssetFacts)
    payees: list[AssetPayee] = Field(min_length=1, max_length=50)


class NonResidentStatement(_Statement):
    kind: Literal["property_non_resident"]
    facts: PropertyFacts
    payees: list[NonResidentPayee] = Field(min_length=1, max_length=50)
    _whole = model_validator(mode="after")(_the_sellers_come_to_the_whole)
    _earlier = model_validator(mode="after")(_an_only_payment_has_none_before_it)


class ChallanStatementIn(BaseModel):
    """One statement, whole: what is not sent is not kept."""
    model_config = ConfigDict(extra="forbid")
    statement: Annotated[Union[PropertyStatement, RentStatement, ContractStatement, AssetStatement, NonResidentStatement], Field(discriminator="kind")]


class ChallanStatementFiledIn(_Typed):
    """What the portal gave when the payer filed and paid."""
    acknowledgement_no: str = Field(min_length=3, max_length=40)
    filed_on: IsoDate
    paid_on: IsoDate
    bsr_code: Optional[str] = Field(None, pattern=r"^[0-9]{7}$")
    challan_serial: Optional[str] = Field(None, max_length=20)

    @field_validator("filed_on", "paid_on")
    @classmethod
    def _has_happened(cls, v: str) -> str:
        if date.fromisoformat(str(v)) > ist_today():
            raise ValueError("The day the statement was filed and the day the tax was paid cannot be after today.")
        return v

"""What a person types for an LLP's partners and its two yearly forms (POST-A-614)."""
from __future__ import annotations

from typing import Literal, Optional

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from domain.mca import llp_form_8
from models.iso_date import OptionalIsoDate
from models.said import fact

Paise = Optional[int]
_MONEY = Field(default=None, ge=0, le=10**15)
BodyType = Literal["llp", "company", "foreign_llp", "foreign_company", "llp_outside_india", "company_outside_india"]
IdentifierKind = Literal["DPIN", "PAN", "PASSPORT", "CIN", "FCRN", "LLPIN", "FLLPIN", "OTHER"]
_OF_A_PERSON = {"DPIN", "PAN", "PASSPORT"}


class LlpPartnerIn(BaseModel):
    """One partner as fields 7 and 8 of Form 11 ask for them. A blank stays unknown and the form names it."""
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    kind: Literal["individual", "body_corporate"]
    body_type: Optional[BodyType] = None
    name: str = Field(min_length=1, max_length=200)
    designated: bool = fact(False)
    identifier_kind: Optional[IdentifierKind] = None
    identifier: Optional[str] = Field(default=None, max_length=40)
    address: Optional[str] = Field(default=None, max_length=500)
    country: Optional[str] = Field(default=None, max_length=80)
    nominee_name: Optional[str] = Field(default=None, max_length=200)
    nominee_identifier: Optional[str] = Field(default=None, max_length=40)
    nominee_designation: Optional[str] = Field(default=None, max_length=80)
    appointed_on: OptionalIsoDate = None
    ceased_on: OptionalIsoDate = None
    designation_changed_on: OptionalIsoDate = None
    previous_designation: Optional[str] = Field(default=None, max_length=80)
    previous_name: Optional[str] = Field(default=None, max_length=200)
    obligation_paise: Paise = _MONEY
    received_paise: Paise = _MONEY
    resident_in_india: Optional[bool] = None
    llps_count: Optional[int] = Field(default=None, ge=0, le=10_000)
    companies_count: Optional[int] = Field(default=None, ge=0, le=10_000)
    notes: Optional[str] = Field(default=None, max_length=1000)

    @model_validator(mode="after")
    def _agrees_with_itself(self) -> "LlpPartnerIn":
        if self.kind == "body_corporate" and not self.body_type:
            raise ValueError("Say what kind of body corporate this partner is.")
        if self.kind == "individual" and self.body_type:
            raise ValueError("A partner who is an individual has no kind of body corporate.")
        for blank in ("identifier", "address", "country", "nominee_name", "nominee_identifier", "nominee_designation", "previous_designation", "previous_name", "notes"):
            if getattr(self, blank) == "":
                setattr(self, blank, None)
        if (self.identifier is None) != (self.identifier_kind is None):
            raise ValueError("Give the identification number and say what kind of number it is, or leave both blank.")
        if self.identifier_kind and (self.identifier_kind in _OF_A_PERSON) != (self.kind == "individual"):
            raise ValueError("That kind of number does not belong to this kind of partner.")
        if self.identifier_kind == "PAN" and self.identifier:
            from domain.pan import pan_problem
            problem = pan_problem(self.identifier)
            if problem:
                raise ValueError(problem)
        if self.appointed_on and self.ceased_on and self.ceased_on < self.appointed_on:
            raise ValueError("The day a partner ceased cannot be before the day they were appointed.")
        return self


class ContingentLiability(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    description: str = Field(min_length=1, max_length=500)
    amount_paise: int = Field(ge=0, le=10**15)


class TurnoverByKind(BaseModel):
    model_config = ConfigDict(extra="forbid")
    domestic_manufactured: Paise = _MONEY
    domestic_traded: Paise = _MONEY
    domestic_services: Paise = _MONEY
    export_manufactured: Paise = _MONEY
    export_traded: Paise = _MONEY
    export_services: Paise = _MONEY


class LlpForm8AnswersIn(BaseModel):
    """What the books do not say for Form 8 of one year. Sent whole: what is left out is not said."""
    model_config = ConfigDict(extra="forbid")

    account_lines: dict[str, str] = Field(default_factory=dict, max_length=1000)
    turnover: TurnoverByKind = Field(default_factory=TurnoverByKind)
    turnover_before: TurnoverByKind = Field(default_factory=TurnoverByKind)
    #: 4(a): that the LLP is able to pay its debts in full as they fall due. The designated partners' declaration, never worked out here.
    able_to_pay: Optional[bool] = None
    #: 4(c): that creation, change and satisfaction of charges have been filed up to the year.
    charges_filed: Optional[bool] = None
    #: 6(a), and its rows.
    has_contingent: Optional[bool] = None
    contingent: list[ContingentLiability] = Field(default_factory=list, max_length=50)
    to_partners_paise: Optional[int] = Field(default=None, ge=-10**15, le=10**15)
    to_partners_before_paise: Optional[int] = Field(default=None, ge=-10**15, le=10**15)

    @field_validator("account_lines")
    @classmethod
    def _lines_of_the_form(cls, value: dict[str, str]) -> dict[str, str]:
        unknown = sorted({v for v in value.values() if v not in llp_form_8.BY_KEY})
        if unknown:
            raise ValueError("That is not a line of Form 8.")
        return value

    @model_validator(mode="after")
    def _contingent_agrees(self) -> "LlpForm8AnswersIn":
        if self.contingent and self.has_contingent is not True:
            raise ValueError("Say Yes to contingent liabilities, or take the rows out.")
        return self


class PartnerFigures(BaseModel):
    model_config = ConfigDict(extra="forbid")
    obligation_paise: Paise = _MONEY
    received_paise: Paise = _MONEY


class PenaltyRow(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    #: "llp", or a partner's id
    on: str = Field(min_length=1, max_length=60)
    section: str = Field(min_length=1, max_length=60)
    offence: str = Field(min_length=1, max_length=500)
    penalty: str = Field(min_length=1, max_length=200)


class CompoundingRow(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    section: str = Field(min_length=1, max_length=60)
    offence: str = Field(min_length=1, max_length=500)
    compounded_on: OptionalIsoDate = None


class LlpForm11AnswersIn(BaseModel):
    """What the partners' record does not say for Form 11 of one year. Sent whole."""
    model_config = ConfigDict(extra="forbid")

    #: A partner's contribution as at the year end, where it is not what the record holds today.
    partner_figures: dict[str, PartnerFigures] = Field(default_factory=dict, max_length=500)
    penalties: list[PenaltyRow] = Field(default_factory=list, max_length=100)
    compounding: list[CompoundingRow] = Field(default_factory=list, max_length=100)


class LlpinIn(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    llpin: Optional[str] = Field(default=None, max_length=20)

"""The income-tax worksheets' request models: house property, salary (TDS-INCOME-TAX-14, -15), and the credit for tax paid abroad and foreign assets (POST-C-103).

These are the API DOOR for `income_tax_worksheets.payload_json`, which is
free-shaped JSON in the database — the vocabulary is Python's and a CHECK cannot
read it — so the shape and every closed vocabulary are held HERE and re-held by
the domain modules, which refuse again (`WorksheetRefused`): a validator on one
door only is one write path from being none.

Every amount is an INTEGER in paise. The browser converts the rupees a CA types
with `lib/money/rupeeInput`, so nothing here parses a rupee string, and a
fractional paise is a 422 rather than a rounding.
"""
from __future__ import annotations

from datetime import date
from typing import Literal, Optional

from pydantic import BaseModel, Field, field_validator

from core.validators import validate_tan
from domain.income_tax import foreign_assets as fa
from domain.income_tax import foreign_tax_credit as ftc
from domain.income_tax import house_property as hp
from domain.income_tax import return_countries
from domain.income_tax import schedule_s as ss
from models.fy import AYLabel

#: A worksheet is a few properties or employers. The cap is a bound on the
#: request, not a statutory limit.
MAX_PROPERTIES = 50
MAX_EMPLOYERS = 20
MAX_LINES = 50


def _paise():
    """A fresh FieldInfo each time: one instance shared across fields is how
    pydantic metadata ends up merged between them."""
    return Field(default=0, ge=0)


class _Strict(BaseModel):
    model_config = {"extra": "forbid"}


# ── House property ──────────────────────────────────────────────────────────

class PropertyIn(_Strict):
    key: str = Field(min_length=1, max_length=64)
    name: str = Field(min_length=1, max_length=200)
    use: str
    share_bps: int = Field(default=10_000, ge=1, le=10_000)
    municipal_value_paise: int = _paise()
    fair_rent_paise: int = _paise()
    standard_rent_paise: Optional[int] = Field(default=None, ge=0)
    rent_receivable_paise: int = _paise()
    unrealised_rent_paise: int = _paise()
    unrealised_rent_rule_4_met: Optional[bool] = None
    vacant_part_of_year: bool = False
    municipal_tax_paid_paise: int = _paise()
    interest_paise: int = _paise()
    pre_construction_interest_paise: int = _paise()
    completion_fy: Optional[str] = None
    loan_taken_on: Optional[date] = None
    completed_on: Optional[date] = None
    loan_purpose: Optional[str] = None
    lender_certificate: Optional[bool] = None

    @field_validator("use")
    @classmethod
    def _use(cls, v: str) -> str:
        if v not in hp.USES:
            raise ValueError(f"use must be one of {', '.join(hp.USES)}")
        return v

    @field_validator("loan_purpose")
    @classmethod
    def _purpose(cls, v: Optional[str]) -> Optional[str]:
        if v in (None, ""):
            return None
        if v not in hp.PURPOSES:
            raise ValueError(f"loan_purpose must be one of {', '.join(hp.PURPOSES)}")
        return v

    @field_validator("completion_fy")
    @classmethod
    def _fy(cls, v: Optional[str]) -> Optional[str]:
        if v in (None, ""):
            return None
        from core.ist_clock import normalise_fy_label
        return normalise_fy_label(v, field="completion year")

    def to_domain(self) -> hp.Property:
        return hp.Property(**self.model_dump())


class HousePropertyPayload(_Strict):
    properties: list[PropertyIn] = Field(default_factory=list, max_length=MAX_PROPERTIES)

    def to_domain(self) -> list[hp.Property]:
        return [p.to_domain() for p in self.properties]


# ── Salary ──────────────────────────────────────────────────────────────────

class PerquisiteIn(_Strict):
    kind: str
    amount_paise: int = _paise()
    description: str = Field(default="", max_length=200)

    @field_validator("kind")
    @classmethod
    def _kind(cls, v: str) -> str:
        if v not in ss.PERQUISITE_KINDS:
            raise ValueError(f"kind must be one of {', '.join(ss.PERQUISITE_KINDS)}")
        return v


class ExemptionIn(_Strict):
    kind: str
    amount_paise: int = _paise()

    @field_validator("kind")
    @classmethod
    def _kind(cls, v: str) -> str:
        if v not in ss.EXEMPTION_KINDS:
            raise ValueError(f"kind must be one of {', '.join(ss.EXEMPTION_KINDS)}")
        return v


class EsopIn(_Strict):
    description: str = Field(default="", max_length=200)
    shares: int = _paise()
    fmv_per_share_paise: int = _paise()
    exercise_price_per_share_paise: int = _paise()


class EmployerIn(_Strict):
    key: str = Field(min_length=1, max_length=64)
    name: str = Field(min_length=1, max_length=200)
    tan: Optional[str] = None
    is_previous_employer: bool = False
    salary_17_1_paise: int = _paise()
    perquisites: list[PerquisiteIn] = Field(default_factory=list, max_length=MAX_LINES)
    esop_exercises: list[EsopIn] = Field(default_factory=list, max_length=MAX_LINES)
    profits_in_lieu_17_3_paise: int = _paise()
    exemptions: list[ExemptionIn] = Field(default_factory=list, max_length=MAX_LINES)
    professional_tax_paise: int = _paise()

    @field_validator("tan")
    @classmethod
    def _tan(cls, v: Optional[str]) -> Optional[str]:
        if v in (None, ""):
            return None
        problem = validate_tan(v)
        if problem:
            raise ValueError(problem)
        return v.strip().upper()

    def to_domain(self) -> ss.Employer:
        return ss.Employer(
            key=self.key, name=self.name, tan=self.tan,
            is_previous_employer=self.is_previous_employer,
            salary_17_1_paise=self.salary_17_1_paise,
            perquisites=tuple(ss.PerquisiteLine(p.kind, p.amount_paise, p.description)
                              for p in self.perquisites),
            esop_exercises=tuple(
                ss.EsopExercise(e.description, e.shares, e.fmv_per_share_paise,
                                e.exercise_price_per_share_paise)
                for e in self.esop_exercises),
            profits_in_lieu_17_3_paise=self.profits_in_lieu_17_3_paise,
            exemptions=tuple(ss.ExemptionLine(x.kind, x.amount_paise)
                             for x in self.exemptions),
            professional_tax_paise=self.professional_tax_paise,
        )


class HraIn(_Strict):
    basic_salary_paise: int = _paise()
    hra_received_paise: int = _paise()
    rent_paid_paise: int = _paise()
    is_metro: bool = False

    def to_domain(self) -> ss.Hra:
        return ss.Hra(**self.model_dump())


class SalaryPayload(_Strict):
    employers: list[EmployerIn] = Field(default_factory=list, max_length=MAX_EMPLOYERS)
    hra: HraIn = Field(default_factory=HraIn)

    def to_domain(self) -> tuple[list[ss.Employer], ss.Hra]:
        return [e.to_domain() for e in self.employers], self.hra.to_domain()


# ── Tax paid abroad ───────────────────────────────────────────────

class ForeignCountryIn(_Strict):
    code: str = Field(min_length=1, max_length=5)
    relief: Literal["treaty", "treaty_specified", "no_treaty"]
    #: The client's taxpayer number there, or the passport number where there is none (Schedules FSI and TR).
    tax_id: str = Field(default="", max_length=75)

    @field_validator("code")
    @classmethod
    def _code(cls, v: str) -> str:
        if return_countries.name_of(v) is None:
            raise ValueError("choose the country from the return's own list")
        return v

    def to_domain(self) -> ftc.Country:
        return ftc.Country(self.code, return_countries.name_of(self.code) or self.code, self.relief, self.tax_id)


class ForeignIncomeIn(_Strict):
    key: str = Field(min_length=1, max_length=64)
    country: str = Field(min_length=1, max_length=5)
    head: Literal["salary", "house_property", "business", "capital_gains", "other_sources"]
    description: str = Field(default="", max_length=200)
    income_paise: int = _paise()
    currency: str = Field(pattern=r"^[A-Z]{3}$")
    #: Amounts in the foreign currency and the bank's rate are kept as typed: no float touches them.
    foreign_tax: str = Field(max_length=20)
    paid_on: date
    rate: Optional[str] = Field(default=None, max_length=20)
    income_all_years_paise: Optional[int] = Field(default=None, ge=0)
    treaty_rate_bps: Optional[int] = Field(default=None, ge=0, le=10_000)
    gross_income: Optional[str] = Field(default=None, max_length=20)
    article: str = Field(default="", max_length=60)
    disputed: bool = False
    settled_on: Optional[date] = None
    basis: Literal["average", "stated"] = "average"
    stated_tax_paise: Optional[int] = Field(default=None, ge=0)

    def to_domain(self) -> ftc.Income:
        return ftc.Income(**self.model_dump())


class ForeignYearIn(_Strict):
    total_income_paise: Optional[int] = Field(default=None, ge=0)
    tax_paise: Optional[int] = Field(default=None, ge=0)
    minimum_tax_payable: Optional[bool] = None


class ForeignRefundIn(_Strict):
    amount_paise: int = Field(gt=0)
    assessment_year: AYLabel


class ForeignTaxCreditPayload(_Strict):
    countries: list[ForeignCountryIn] = Field(default_factory=list, max_length=MAX_LINES)
    incomes: list[ForeignIncomeIn] = Field(default_factory=list, max_length=MAX_LINES)
    year: ForeignYearIn = Field(default_factory=ForeignYearIn)
    refund: Optional[ForeignRefundIn] = None
    is_company: Optional[bool] = None

    @field_validator("countries")
    @classmethod
    def _once(cls, v: list[ForeignCountryIn]) -> list[ForeignCountryIn]:
        codes = [c.code for c in v]
        if len(codes) != len(set(codes)):
            raise ValueError("the same country is on the list twice")
        return v

    def result(self, fy: str) -> dict:
        refund = ftc.Refund(self.refund.amount_paise, self.refund.assessment_year) if self.refund else None
        return ftc.compute([c.to_domain() for c in self.countries], [i.to_domain() for i in self.incomes], ftc.Year(**self.year.model_dump()),
                           fy=fy, refund=refund, is_company=self.is_company)


# ── Foreign assets ─────────────────────────────────────────────────

class ForeignAssetIn(_Strict):
    key: str = Field(min_length=1, max_length=64)
    table: str = Field(min_length=1, max_length=60)
    #: The return's own box names. `foreign_assets.compute` holds each to the table it names and says what is wrong with it in words.
    values: dict[str, int | str | None] = Field(default_factory=dict)


class ForeignAssetsPayload(_Strict):
    rows: list[ForeignAssetIn] = Field(default_factory=list, max_length=fa.MAX_ROWS)

    def result(self, fy: str) -> dict:
        return fa.compute([fa.Row(r.key, r.table, r.values) for r in self.rows], fy=fy)


#: kind -> payload model. The router dispatches on this and nothing else, so a
#: third kind is one entry here, one in the service and one in the migration's
#: CHECK — and a guard asserts the three agree.
PAYLOADS: dict[str, type[BaseModel]] = {
    "house_property": HousePropertyPayload,
    "salary": SalaryPayload,
    "foreign_tax_credit": ForeignTaxCreditPayload,
    "foreign_assets": ForeignAssetsPayload,
}

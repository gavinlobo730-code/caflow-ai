"""What the group-accounts routes are sent (POST-B-191). Amounts are integers in the smallest unit of the currency they are in; a rate is text, so that no
digit of it is lost on the way."""
from __future__ import annotations

from decimal import Decimal, InvalidOperation
from typing import Annotated, Literal, Optional

from pydantic import BaseModel, BeforeValidator, Field, model_validator

from domain.consolidation.group import GOODWILL
from domain.reporting.schedule_iii import BALANCE_SHEET_CAPTIONS, CAPTIONS, PROFIT_LOSS_CAPTIONS
from models.fy import FYLabel
from models.iso_date import IsoDate, OptionalIsoDate

BIGGEST = 10**16
Amount = Annotated[int, Field(ge=-BIGGEST, le=BIGGEST)]
Owed = Annotated[int, Field(ge=0, le=BIGGEST)]


def _rate(value: object) -> Optional[str]:
    """A rate a person typed, as the digits they typed, or a sentence saying it is not one."""
    if value is None or str(value).strip() == "":
        return None
    try:
        rate = Decimal(str(value).strip())
    except InvalidOperation:
        raise ValueError("An exchange rate is a number: the rupees one unit of the currency is worth.") from None
    if not rate.is_finite() or rate <= 0 or rate >= 10**9:
        raise ValueError("An exchange rate is above nil: the rupees one unit of the currency is worth.")
    if -int(rate.as_tuple().exponent) > 8:
        raise ValueError("An exchange rate is kept to eight decimals.")
    return format(rate, "f")


Rate = Annotated[Optional[str], BeforeValidator(_rate)]


class MemberIn(BaseModel):
    """A subsidiary or a branch, whole: an edit sends every box again."""
    client_id: str
    name: str = Field(min_length=1, max_length=200)
    kind: Literal["subsidiary", "branch"]
    member_client_id: Optional[str] = None
    country: str = Field(default="India", min_length=1, max_length=80)
    currency: str = Field(default="INR", min_length=3, max_length=3)
    operation: Optional[Literal["integral", "non_integral"]] = None
    holding_bps: int = Field(default=10_000, ge=1, le=10_000)
    voting_bps: Optional[int] = Field(default=None, ge=0, le=10_000)
    control_nature: Optional[str] = Field(default=None, max_length=500)
    control_from: IsoDate
    control_to: OptionalIsoDate = None
    investment_account_id: Optional[str] = None
    investment_paise: Optional[Owed] = None
    capital_at_control: Amount = 0
    reserves_at_control: Amount = 0
    preference_at_control: Owed = 0
    rate_at_control: Rate = None
    minority_bears_losses: bool = False
    left_out: Optional[Literal["temporary", "restricted"]] = None
    left_out_reason: Optional[str] = Field(default=None, max_length=1000)

    @model_validator(mode="after")
    def _agree_with_each_other(self) -> "MemberIn":
        self.currency = self.currency.strip().upper()
        foreign = self.currency != "INR"
        if self.member_client_id and self.member_client_id == self.client_id:
            raise ValueError("A client is not a member of its own group.")
        if self.member_client_id and foreign:
            raise ValueError("The books kept here are in rupees. A company whose books are in another currency is added with its statements stated for each year.")
        if self.operation and not foreign:
            raise ValueError("Only an operation whose books are in another currency is integral or non-integral.")
        if self.kind == "branch" and self.holding_bps != 10_000:
            raise ValueError("A branch is wholly the client's own.")
        if self.control_to and self.control_to < self.control_from:
            raise ValueError("Control cannot end before it began.")
        more_than_half = (self.voting_bps if self.voting_bps is not None else self.holding_bps) > 5_000
        if self.kind == "subsidiary" and not more_than_half and not (self.control_nature or "").strip():
            raise ValueError("The holding is not more than half of the voting power. Say what the control rests on (AS 21, paragraph 29 (b)(i)).")
        if (self.left_out is None) != (not (self.left_out_reason or "").strip()):
            raise ValueError("Say both why the company is left out and the reason to be disclosed (AS 21, paragraph 11).")
        if self.left_out and self.kind == "branch":
            raise ValueError("A branch is part of the client and is not left out.")
        if self.left_out is None and self.investment_account_id is None and self.investment_paise is None:
            raise ValueError("Name the account the investment is on in the client's books, or state what it stands at.")
        return self


class StatementIn(BaseModel):
    """A member's own statements for a year, by the lines of Schedule III, in its own currency."""
    balance_sheet: dict[str, Amount] = Field(default_factory=dict)
    profit_and_loss: dict[str, Amount] = Field(default_factory=dict)

    @model_validator(mode="after")
    def _by_the_lines_of_the_schedule(self) -> "StatementIn":
        for given, lines, which in ((self.balance_sheet, BALANCE_SHEET_CAPTIONS, "balance sheet"), (self.profit_and_loss, PROFIT_LOSS_CAPTIONS, "statement of profit and loss")):
            stray = sorted(set(given) - set(lines))
            if stray:
                raise ValueError(f"\"{stray[0]}\" is not a line of the {which}.")
        return self


class MemberYearIn(BaseModel):
    client_id: str
    financial_year: FYLabel
    closing_rate: Rate = None
    average_rate: Rate = None
    rate_source: Optional[str] = Field(default=None, max_length=300)
    statement: Optional[StatementIn] = None
    statement_to: OptionalIsoDate = None
    brought_forward_paise: Optional[Amount] = None
    other_movement_paise: Optional[Amount] = None
    stated_figures: dict[str, Amount] = Field(default_factory=dict)
    preference_amount: Owed = 0
    preference_dividend: Owed = 0
    absorbed_before_paise: Optional[Owed] = None
    policy_note: Optional[str] = Field(default=None, max_length=2000)

    @model_validator(mode="after")
    def _stated_by_the_lines(self) -> "MemberYearIn":
        stray = sorted(set(self.stated_figures) - CAPTIONS)
        if stray:
            raise ValueError(f"\"{stray[0]}\" is not a line of the statements.")
        return self


class AdjustmentIn(BaseModel):
    client_id: str
    financial_year: FYLabel
    kind: Literal["balance", "transaction", "unrealised_profit", "dividend", "policy", "other"]
    debit: str
    credit: str
    amount_paise: int = Field(gt=0, le=BIGGEST)
    words: str = Field(min_length=1, max_length=500)
    shared_by: Optional[str] = None

    @model_validator(mode="after")
    def _between_two_lines(self) -> "AdjustmentIn":
        for side in (self.debit, self.credit):
            if side not in CAPTIONS and side != GOODWILL:
                raise ValueError(f"\"{side}\" is not a line of the statements.")
        if self.debit == self.credit:
            raise ValueError("An adjustment moves an amount from one line to another: choose two different lines.")
        return self

"""What the group-accounts routes are sent (POST-B-191). Amounts are integers in the smallest unit of the currency they are in; a rate is text, so that no
digit of it is lost on the way."""
from __future__ import annotations

from decimal import Decimal, InvalidOperation
from typing import Annotated, Literal, Optional

from pydantic import BaseModel, BeforeValidator, Field, model_validator

from domain.consolidation.cash import FINANCING_LINES, INVESTING_LINES, bad_movement
from domain.consolidation.group import ASSOCIATE, ASSOCIATES_PROFIT, BRANCH, EQUITY_METHOD, GOODWILL, JOINT_VENTURE, SUBSIDIARY, Adjustment
from domain.consolidation.holding import Change, bps_on, what_is_wrong
from domain.reporting.schedule_iii import BALANCE_SHEET_CAPTIONS, CAPTIONS, PROFIT_LOSS_CAPTIONS
from models.fy import FYLabel
from models.iso_date import IsoDate, OptionalIsoDate
from models.said import fact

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


class HoldingChangeIn(BaseModel):
    """Shares bought (above nil) or sold on a day other than the one control began. `equity` is what belonged to the ordinary owners on that day, and `profit_before` what
    the company had earned in that year before it. Either left empty is read from the company's books where they are kept here."""
    changed_on: IsoDate
    bps: int = Field(ge=-10_000, le=10_000)
    equity: Optional[Amount] = None
    profit_before: Optional[Amount] = None


#: What each kind of company is refused for where more than half of its voting power is held.
_MORE_THAN_HALF = {
    ASSOCIATE: "More than half of the voting power is control (AS 23, paragraph 3.3), so this is a subsidiary and not an associate.",
    JOINT_VENTURE: "More than half of the voting power makes it a subsidiary, whatever the contract shares out (AS 27, paragraph 6).",
}


class MemberIn(BaseModel):
    """A company of the group or a branch, whole: an edit sends every box again."""
    client_id: str
    name: str = Field(min_length=1, max_length=200)
    kind: Literal["subsidiary", "branch", "associate", "joint_venture"]
    member_client_id: Optional[str] = None
    country: str = fact("India", min_length=1, max_length=80)
    currency: str = fact("INR", min_length=3, max_length=3)
    operation: Optional[Literal["integral", "non_integral"]] = None
    holding_bps: int = fact(10_000, ge=1, le=10_000)
    holding_changes: list[HoldingChangeIn] = Field(default_factory=list, max_length=50)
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
    minority_bears_losses: bool = fact(False)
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
        if self.kind == BRANCH and self.holding_bps != 10_000:
            raise ValueError("A branch is wholly the client's own.")
        if self.control_to and self.control_to < self.control_from:
            raise ValueError("Control cannot end before it began.")
        self._held_as_its_kind_is()
        if (self.left_out is None) != (not (self.left_out_reason or "").strip()):
            raise ValueError("Say both why the company is left out and the reason to be disclosed (AS 21, paragraph 11).")
        if self.left_out and self.kind == BRANCH:
            raise ValueError("A branch is part of the client and is not left out.")
        if self.left_out is None and self.investment_account_id is None and self.investment_paise is None:
            raise ValueError("Name the account the investment is on in the client's books, or state what it stands at.")
        return self

    def _held_as_its_kind_is(self) -> None:
        """The voting power and what it rests on, as each standard draws its line; and the steps the holding moved in."""
        votes = self.voting_bps if self.voting_bps is not None else self.holding_bps
        rests_on = (self.control_nature or "").strip()
        if self.kind in _MORE_THAN_HALF and votes > 5_000:
            raise ValueError(_MORE_THAN_HALF[self.kind])
        if self.kind == SUBSIDIARY and votes <= 5_000 and not rests_on:
            raise ValueError("The holding is not more than half of the voting power. Say what the control rests on (AS 21, paragraph 29 (b)(i)).")
        if self.kind == ASSOCIATE and votes < 2_000 and not rests_on:
            raise ValueError("Less than 20% of the voting power is presumed to give no significant influence. Say what shows it (AS 23, paragraphs 4 and 5).")
        if self.kind != SUBSIDIARY and self.minority_bears_losses:
            raise ValueError("Only a subsidiary has outside owners in the group's statements.")
        if self.kind == JOINT_VENTURE and self.preference_at_control:
            raise ValueError("The client's share of a jointly controlled company is taken of every line, so its preference shares are not asked for.")
        if self.holding_changes:
            self._steps_that_can_have_been()

    def _steps_that_can_have_been(self) -> None:
        if self.kind not in (SUBSIDIARY, ASSOCIATE) or self.currency != "INR":
            raise ValueError("Shares bought or sold on other days are worked out for a subsidiary or an associate whose books are in rupees. For any other, state the "
                             "difference they make as an adjustment.")
        steps = [Change(c.changed_on, c.bps) for c in self.holding_changes]
        if any(c.bps == 0 for c in steps):
            raise ValueError("Say how much was bought or sold on each day.")
        if self.control_to and any(c.day >= self.control_to for c in steps):
            raise ValueError("A change in what is held is before the day it ended.")
        wrong = what_is_wrong(self.holding_bps, self.control_from, steps)
        if wrong:
            raise ValueError(wrong)
        now = bps_on(self.holding_bps, self.control_from, steps, "9999-12-31")
        if self.voting_bps is None and self.kind == ASSOCIATE and now > 5_000:
            raise ValueError(_MORE_THAN_HALF[ASSOCIATE])
        if self.voting_bps is None and self.kind == SUBSIDIARY and now <= 5_000 and not (self.control_nature or "").strip():
            raise ValueError("What is held now is not more than half of the voting power. Say what the control rests on, or record the day it ended (AS 21, paragraphs 22 and 29).")
        if not self.member_client_id and any(c.equity is None for c in self.holding_changes):
            raise ValueError("Its books are not kept here, so state what belonged to its shareholders on each day shares were bought or sold.")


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


class CashFlowIn(BaseModel):
    """A company's cash for the part of the year it was in the group, in its own currency: what came in above nil, what went out below."""
    operating: Amount = 0
    working_capital: Amount = 0
    income_tax: Amount = 0
    investing: dict[str, Amount] = Field(default_factory=dict)
    financing: dict[str, Amount] = Field(default_factory=dict)
    opening: Amount = 0
    closing: Amount = 0

    @model_validator(mode="after")
    def _by_the_lines_of_the_statement(self) -> "CashFlowIn":
        for given, lines in ((self.investing, INVESTING_LINES), (self.financing, FINANCING_LINES)):
            stray = sorted(set(given) - set(lines))
            if stray:
                raise ValueError(f"\"{stray[0]}\" is not a line of the cash flow statement.")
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
    cash_flow: Optional[CashFlowIn] = None
    consideration_paise: Optional[Owed] = None
    consideration_cash_paise: Optional[Owed] = None

    @model_validator(mode="after")
    def _stated_by_the_lines(self) -> "MemberYearIn":
        stray = sorted(set(self.stated_figures) - CAPTIONS)
        if stray:
            raise ValueError(f"\"{stray[0]}\" is not a line of the statements.")
        if (self.consideration_paise is None) != (self.consideration_cash_paise is None):
            raise ValueError("State both the whole price and the part of it in cash, nil where there was none (AS 3, paragraph 38).")
        if self.consideration_paise is not None and self.consideration_cash_paise is not None and self.consideration_cash_paise > self.consideration_paise:
            raise ValueError("The part in cash is more than the whole price.")
        return self


class AdjustmentIn(BaseModel):
    client_id: str
    financial_year: FYLabel
    kind: Literal["balance", "transaction", "unrealised_profit", "dividend", "policy", "other", "cash"]
    debit: str
    credit: str
    amount_paise: int = Field(gt=0, le=BIGGEST)
    words: str = Field(min_length=1, max_length=500)
    shared_by: Optional[str] = None

    @model_validator(mode="after")
    def _between_two_lines(self) -> "AdjustmentIn":
        if self.kind == "cash":
            wrong = bad_movement(Adjustment(self.debit, self.credit, self.amount_paise))
            if wrong:
                raise ValueError(wrong)
            return self
        for side in (self.debit, self.credit):
            if side not in CAPTIONS and side not in (GOODWILL, EQUITY_METHOD, ASSOCIATES_PROFIT):
                raise ValueError(f"\"{side}\" is not a line of the statements.")
        if self.debit == self.credit:
            raise ValueError("An adjustment moves an amount from one line to another: choose two different lines.")
        return self

"""What the routes of a client's group answer: its members, what is stated of each for a year, what is taken out between them, and the statements (POST-B-191)."""
from __future__ import annotations

from typing import Literal, Optional, Union

from pydantic import Field

from models.answers import ABSENT, Part

#: A rate as the database gives it: a number, or text where it was put away as it was typed.
Rate = Union[float, str]


class Removed(Part):
    id: str


class StatementLine(Part):
    """One line of Schedule III a figure is stated by. `at_the_day_bought` is one an integral foreign operation carries at the rate of the day it was bought."""
    line: str
    side: Literal["equity_and_liabilities", "assets", "income", "expenses"]
    at_the_day_bought: bool


class GroupLines(Part):
    balance_sheet: list[StatementLine]
    profit_and_loss: list[StatementLine]
    goodwill: str


class KnownCurrency(Part):
    code: str
    name: str
    minor_unit: int


class GroupMember(Part):
    """A member as it is stored. An amount "at control" is in the member's own currency and its smallest unit."""
    id: str
    firm_id: str
    client_id: str
    name: str
    kind: Literal["subsidiary", "branch"]
    member_client_id: Optional[str]
    country: str
    currency: str
    operation: Optional[Literal["integral", "non_integral"]]
    holding_bps: int
    voting_bps: Optional[int]
    control_nature: Optional[str]
    control_from: str
    control_to: Optional[str]
    investment_account_id: Optional[str]
    investment_paise: Optional[int]
    capital_at_control: int
    reserves_at_control: int
    preference_at_control: int
    rate_at_control: Optional[Rate]
    minority_bears_losses: bool
    left_out: Optional[Literal["temporary", "restricted"]]
    left_out_reason: Optional[str]
    created_at: str = ABSENT
    updated_by: Optional[str]
    updated_at: str


class StatedStatement(Part):
    """A member's own balance sheet and profit and loss, by line, in its own currency's smallest unit."""
    balance_sheet: dict[str, int]
    profit_and_loss: dict[str, int]


class MemberYear(Part):
    id: str
    firm_id: str
    client_id: str
    member_id: str
    financial_year: str
    closing_rate: Optional[Rate]
    average_rate: Optional[Rate]
    rate_source: Optional[str]
    statement: Optional[StatedStatement]
    statement_to: Optional[str]
    brought_forward_paise: Optional[int]
    other_movement_paise: Optional[int]
    stated_figures: dict[str, int]
    preference_amount: int
    preference_dividend: int
    absorbed_before_paise: Optional[int]
    policy_note: Optional[str]
    updated_by: Optional[str]
    updated_at: str


class GroupOf(Part):
    members: list[GroupMember]
    years: list[MemberYear]
    lines: GroupLines
    currencies: list[KnownCurrency]


class InterestAtControl(Part):
    """What a member's own books held on the day control began. `nothing_posted` is a day before their first entry, where nil is not a reading."""
    as_on: str
    capital_paise: int
    reserves_paise: int
    nothing_posted: bool


class PairBetween(Part):
    seller: str
    buyer: str
    seller_has_it: bool
    buyer_has_it: bool
    sold_paise: int
    bought_paise: int
    owed_to_the_seller_paise: int
    owed_by_the_buyer_paise: int


class Between(Part):
    financial_year: str
    pairs: list[PairBetween]
    notes: list[str]


class GroupAdjustment(Part):
    id: str
    firm_id: str
    client_id: str
    financial_year: str
    kind: Literal["balance", "transaction", "unrealised_profit", "dividend", "policy", "other"]
    debit: str
    credit: str
    amount_paise: int
    words: str
    shared_by: Optional[str]
    created_at: str = ABSENT
    updated_by: Optional[str]
    updated_at: str


class RowPart(Part):
    label: str
    amount_paise: int
    before_paise: Optional[int]


class StatementRow(Part):
    """A line with its amount in every column, and last year's of the whole group: null where last year could not be worked out."""
    label: str
    amounts: dict[str, int]
    before_paise: Optional[int]
    parts: list[RowPart] = ABSENT


class StatementSection(Part):
    title: str
    rows: list[StatementRow]
    total: Optional[StatementRow]


class StatementColumn(Part):
    key: str
    name: str


class GroupBalanceSheet(Part):
    equity_and_liabilities: list[StatementSection]
    assets: list[StatementSection]
    total_equity_and_liabilities: StatementRow
    total_assets: StatementRow
    out_of_balance_paise: int


class GroupProfitAndLoss(Part):
    sections: list[StatementSection]
    results: list[StatementRow]


class TranslationReserve(Part):
    opening_paise: Optional[int]
    movement_paise: Optional[int]
    closing_paise: int


class OfEachEnterprise(Part):
    """A part of the net assets and of the profit. The shares are null of a whole that is nil."""
    name: str
    kind: str
    net_assets_paise: int
    net_assets_bps: Optional[int]
    profit_paise: int
    profit_bps: Optional[int]


class GroupStatement(Part):
    columns: list[StatementColumn]
    balance_sheet: GroupBalanceSheet
    profit_and_loss: GroupProfitAndLoss
    translation_reserve: Optional[TranslationReserve]
    by_enterprise: list[OfEachEnterprise]


class MemberInTheYear(Part):
    """A member in one year. What it came to is null while the statements cannot be worked out, and of a member that is left out."""
    id: str
    name: str
    kind: str
    country: str
    currency: str
    operation: Optional[str]
    holding_bps: int
    voting_bps: Optional[int]
    control_nature: Optional[str]
    control_from: str
    control_to: Optional[str]
    left_out: bool
    goodwill_paise: Optional[int]
    capital_reserve_paise: Optional[int]
    minority_paise: Optional[int]
    minority_profit_paise: Optional[int]
    earned_since_control_paise: Optional[int]
    translation_reserve_paise: Optional[int]


class MemberLeftOut(Part):
    id: str
    name: str
    ground: str
    reason: str


class WhatIsMissing(Part):
    member_id: str
    name: str
    words: str


class TheParent(Part):
    client_id: str
    name: str


class GroupYear(Part):
    """A year of the group: the statements, or what is still missing before they can be worked out."""
    financial_year: str
    from_: str = Field(alias="from")
    to: str
    parent: TheParent
    ready: bool
    no_members: bool
    problems: list[WhatIsMissing]
    statements: Optional[GroupStatement]
    no_year_before: Optional[str]
    notes: list[str]
    members: list[MemberInTheYear]
    left_out: list[MemberLeftOut]
    adjustments: list[GroupAdjustment]
    not_in_it: list[str]

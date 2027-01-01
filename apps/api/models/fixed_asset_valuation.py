"""What is sent to revalue, impair or undo the impairment of a client's fixed assets, or to move their revaluation surplus (POST-B-222).

One shape for each, chosen by `kind`. What each asks for is what the Standard has to be shown afterwards: AS 10 paragraph 85 for a revaluation and AS 28 paragraph 121
for an impairment or its reversal. What an answer means is `domain/fixed_assets/value`'s and `services/fixed_asset_valuation_service`'s; nothing here decides a figure.
"""
from __future__ import annotations

from decimal import Decimal
from typing import Annotated, Literal, Optional, Union

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from domain.fixed_assets.value import ELIMINATE
from models.accounting import one_line
from models.iso_date import IsoDate, OptionalIsoDate
from models.said import fact

#: The most assets one entry takes: its journal has a line or more for each.
MOST_ASSETS = 500
_Paise = Annotated[int, Field(ge=0, le=10**15)]
_Rate = Annotated[Decimal, Field(gt=0, le=100, max_digits=5, decimal_places=2)]


class _Asked(BaseModel):
    model_config = ConfigDict(extra="forbid")

    @model_validator(mode="before")
    @classmethod
    def _lines_of_text(cls, given):
        """Words are kept as one line, and a box left blank is one not answered."""
        return {k: one_line(v) for k, v in given.items()} if isinstance(given, dict) else given


class _OneAsset(_Asked):
    asset_id: str
    #: Revised with it where the answer to "how long will it last, and what will it fetch" has changed too (AS 10 paragraphs 53 and 63).
    useful_life_years: Optional[int] = Field(None, ge=1, le=200)
    salvage_value_paise: Optional[_Paise] = None
    wdv_rate_percent: Optional[_Rate] = None


class RevaluedAsset(_OneAsset):
    fair_value_paise: _Paise
    #: Where an impairment stands on it and the CA has the figure: what it would stand at had it never been impaired. Left out, it is worked out
    #: (`domain/fixed_assets/untouched`).
    unimpaired_paise: Optional[_Paise] = None


class RecoverableAsset(_OneAsset):
    #: What selling it would bring after the costs of selling (AS 28 paragraph 4.3), and what using it would bring (4.2). The higher is what can be recovered. For an
    #: asset of a group: its own, where it has one, which is the least it is brought down to.
    selling_price_paise: Optional[_Paise] = None
    value_in_use_paise: Optional[_Paise] = None
    #: Asked of an intangible asset.
    goodwill: Optional[bool] = None


class ReversedAsset(RecoverableAsset):
    #: As on `RevaluedAsset`: the most it may be raised to (AS 28 paragraph 101).
    unimpaired_paise: Optional[_Paise] = None


class AssetWithSurplus(_Asked):
    asset_id: str
    #: Left out: what has been used of it, or all of it where the asset was sold.
    amount_paise: Optional[Annotated[int, Field(gt=0, le=10**15)]] = None


class _Entry(_Asked):
    client_id: str
    valued_on: IsoDate
    note: Optional[str] = Field(None, max_length=2000)


def _once_each(assets: list) -> list:
    if len({a.asset_id for a in assets}) != len(assets):
        raise ValueError("An asset is given twice.")
    return assets


class RevaluationIn(_Entry):
    kind: Literal["revaluation"]
    asset_category: str
    treatment: Literal["eliminate", "proportionate"] = ELIMINATE          # type: ignore[assignment]
    assets: list[RevaluedAsset] = Field(..., min_length=1, max_length=MOST_ASSETS)
    #: AS 10 paragraph 85(b) to (d), and Schedule III's question: whether a registered valuer valued them.
    valuer_name: str = Field(..., max_length=200)
    independent_valuer: bool
    registered_valuer: bool
    from_market_prices: bool
    method: str = Field(..., max_length=2000)
    #: Where part of the class is left for now (paragraph 41, a rolling basis): the day the whole of it will have been revalued by.
    rest_by: OptionalIsoDate = None

    _each_once = field_validator("assets")(_once_each)


class _Recoverable(_Entry):
    #: True: they bring in their money together, and `selling_price_paise` and `value_in_use_paise` here are the group's.
    together: bool = fact(False)
    selling_price_paise: Optional[_Paise] = None
    value_in_use_paise: Optional[_Paise] = None
    assets: list[RecoverableAsset] = Field(..., min_length=1, max_length=MOST_ASSETS)
    #: AS 28 paragraph 121(a), (d), (f) and (g).
    reason: str = Field(..., max_length=2000)
    unit_name: Optional[str] = Field(None, max_length=500)
    selling_price_basis: Optional[str] = Field(None, max_length=2000)
    #: Small and medium-sized companies may give a reasonable estimate of the value in use, with no discount rate (proviso to paragraph 4.2 and to 121(g)).
    value_in_use_estimated: bool = fact(False)
    discount_rate_percent: Optional[_Rate] = None
    earlier_discount_rate_percent: Optional[_Rate] = None

    _each_once = field_validator("assets")(_once_each)

    @model_validator(mode="after")
    def _says_how_it_was_found(self):
        if self.together and len(self.assets) < 2:
            raise ValueError("A group is two assets or more. Record one asset on its own.")
        if self.together and not self.unit_name:
            raise ValueError("Say what the group of assets is: a product line, a plant, a shop.")
        prices = [self.selling_price_paise] if self.together else [a.selling_price_paise for a in self.assets]
        uses = [self.value_in_use_paise] if self.together else [a.value_in_use_paise for a in self.assets]
        if any(p is None and u is None for p, u in zip(prices, uses, strict=True)):
            raise ValueError("Give what selling would bring, or what using would bring, or both. The higher is what can be recovered.")
        if any(p is not None for p in prices) and not self.selling_price_basis:
            raise ValueError("Say how the selling price was found: a sale agreement, a market price, another way.")
        if any(u is not None for u in uses) and not self.value_in_use_estimated and self.discount_rate_percent is None:
            raise ValueError("Give the discount rate the value in use was worked out at. A small or medium-sized company may give a reasonable estimate instead: say that it is one.")
        return self


class ImpairmentIn(_Recoverable):
    kind: Literal["impairment"]


class ImpairmentReversalIn(_Recoverable):
    kind: Literal["impairment_reversal"]
    assets: list[ReversedAsset] = Field(..., min_length=1, max_length=MOST_ASSETS)          # type: ignore[assignment]
    #: Goodwill alone: the exceptional event from outside that caused the loss, and what has undone it since (AS 28 paragraph 108).
    exceptional_event: Optional[str] = Field(None, max_length=2000)


class SurplusTransferIn(_Entry):
    kind: Literal["surplus_transfer"]
    assets: list[AssetWithSurplus] = Field(..., min_length=1, max_length=MOST_ASSETS)

    _each_once = field_validator("assets")(_once_each)


ValuationIn = Annotated[Union[RevaluationIn, ImpairmentIn, ImpairmentReversalIn, SurplusTransferIn], Field(discriminator="kind")]

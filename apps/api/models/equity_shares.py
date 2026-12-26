"""What a company states for its earnings per share in one financial year (POST-C-151; Accounting Standard 20)."""
from __future__ import annotations

from typing import Optional

from pydantic import BaseModel, model_validator

from models.fy import FYLabel

#: No company has this many shares, and past it a browser can no longer hold the number exactly.
_MOST = 10**14


class EquityShareFactsIn(BaseModel):
    weighted_average_shares: int
    nominal_value_paise: int
    preference_dividend_paise: int = 0
    #: None is "not said", and the diluted figure is then not worked out.
    has_potential_shares: Optional[bool] = None
    potential_shares: Optional[int] = None
    #: Signed: what conversion would add to the year's earnings after tax (interest or preference dividend saved, less the tax on it).
    potential_shares_earnings_paise: Optional[int] = None
    #: Last year's counts as this year's bonus issue, split or consolidation restates them (paragraph 44).
    prior_weighted_average_shares: Optional[int] = None
    prior_potential_shares: Optional[int] = None
    note: Optional[str] = None

    @model_validator(mode="after")
    def _says_enough(self) -> "EquityShareFactsIn":
        if not 0 < self.weighted_average_shares <= _MOST:
            raise ValueError("Give the weighted average number of equity shares as a whole number more than nil.")
        if not 0 < self.nominal_value_paise <= _MOST:
            raise ValueError("Give the nominal value of one share, more than nil.")
        if not 0 <= self.preference_dividend_paise <= 10 * _MOST:
            raise ValueError("The preference dividend cannot be less than nil. Leave it at nil where there is none.")
        if self.has_potential_shares:
            if not self.potential_shares or not 0 < self.potential_shares <= _MOST:
                raise ValueError("Give the number of shares the potential equity shares would add, more than nil.")
            if self.potential_shares_earnings_paise is None:
                raise ValueError("Say what conversion would add to the year's earnings after tax. Give nil where it adds nothing.")
        elif self.potential_shares is not None or self.potential_shares_earnings_paise is not None:
            raise ValueError("Say that the company has potential equity shares, or leave their number and their earnings blank.")
        if self.prior_weighted_average_shares is not None and not 0 < self.prior_weighted_average_shares <= _MOST:
            raise ValueError("Give last year's restated number of shares as a whole number more than nil, or leave it blank.")
        if self.prior_potential_shares is not None and not 0 <= self.prior_potential_shares <= _MOST:
            raise ValueError("Last year's restated potential shares cannot be less than nil. Leave the box blank where they did not change.")
        self.note = (self.note or "").strip() or None
        if self.note and len(self.note) > 500:
            raise ValueError("Keep the note to 500 characters.")
        return self


class EquitySharesIn(BaseModel):
    client_id: str
    fy: FYLabel
    #: Null takes back what was recorded for the year.
    facts: Optional[EquityShareFactsIn] = None

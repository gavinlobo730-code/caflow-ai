"""What a request says about a credit or debit note against a document billed in a foreign currency (POST-A-585).

Nobody chooses the note's currency: it is its document's (`services/note_money`). What is asked is how the books take it, which Accounting Standard 11 leaves open."""
from decimal import Decimal
from typing import Literal, Optional

from pydantic import BaseModel, field_validator


class HowTheBooksTakeIt(BaseModel):
    #: At the document's own rate, or at the rate of the note's own day with the difference an exchange gain or loss. Left out on a draft it is asked for at issue.
    rate_basis: Optional[Literal["document_rate", "own_day_rate"]] = None
    #: The rate of the note's own day, where that is what was chosen. Left out, the one recorded for that day is used.
    books_rate: Optional[Decimal] = None

    @field_validator("books_rate")
    @classmethod
    def _a_rate_is_above_nil(cls, v: Optional[Decimal]) -> Optional[Decimal]:
        if v is not None and (not v.is_finite() or v <= 0):
            raise ValueError("The exchange rate of the note's own day must be above nil.")
        return v

"""What a claim is decided with, and how a flexible benefit is divided, in the portal or by the practice (POST-B-149)."""
from __future__ import annotations

from typing import Annotated, Optional

from pydantic import BaseModel, Field

from models.calendar_month import MonthLabel

Paise = Annotated[int, Field(ge=0, le=10**13)]
#: A photo or a scan of a bill. Nothing that can carry a program.
BILL_BYTES, BILL_TYPES = 10 * 1024 * 1024, ("pdf", "png", "jpg", "jpeg", "webp", "heic")


class ClaimDecisionIn(BaseModel):
    approve: bool
    #: Left out: all of it.
    approved_paise: Optional[Annotated[int, Field(gt=0, le=10**13)]] = None
    #: The payroll month that pays it. Left out: the next one that is not released.
    pay_month: Optional[MonthLabel] = None
    note: Optional[str] = Field(None, max_length=500)


class FlexibleChoiceIn(BaseModel):
    """{kind id: paise} for the year."""
    choices: dict[str, Paise] = Field(max_length=50)

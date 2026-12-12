"""The two Rule 42 working requests (POST-B-093): the period's T to T4 for each head, as the registered person determines them (Rule
42(1)(g)), and whether common inputs are used partly for non-business purposes (which is what makes D2 apply)."""
from __future__ import annotations

from typing import Optional

from pydantic import BaseModel, Field

from models.fy import FYLabel
from models.gst_period import PeriodMMYYYY
from models.iso_date import OptionalIsoDate


class Rule42Head(BaseModel):
    """One head's input tax on inputs and input services, in paise: T, and the parts of it T1 (exclusively non-business), T2
    (exclusively exempt supplies), T3 (blocked by section 17(5)) and T4 (exclusively taxable supplies, zero-rated included)."""
    t: int = Field(..., ge=0)
    t1: int = Field(0, ge=0)
    t2: int = Field(0, ge=0)
    t3: int = Field(0, ge=0)
    t4: int = Field(0, ge=0)


class Rule42Declared(BaseModel):
    igst: Rule42Head
    cgst: Rule42Head
    sgst: Rule42Head


class Rule42PeriodIn(BaseModel):
    client_id: str
    period: PeriodMMYYYY
    declared: Rule42Declared
    #: Rule 42(1)(j): D2 (five per cent of the common credit) applies only where common inputs are used partly for non-business purposes.
    non_business_common: bool
    #: E and F, only where the second proviso to Rule 42(1)(i) applies (no turnover this period): the last period's. Both or neither.
    exempt_turnover_paise: Optional[int] = Field(None, ge=0)
    total_turnover_paise: Optional[int] = Field(None, ge=0)


class Rule42YearIn(BaseModel):
    client_id: str
    financial_year: FYLabel
    #: The year's own T to T4, head by head (Rule 42(2): "calculated finally for the financial year ... in the manner specified").
    declared: Rule42Declared
    non_business_common: bool
    #: What was reversed as D1 + D2 in the year's returns, head by head.
    reversed_igst_paise: int = Field(..., ge=0)
    reversed_cgst_paise: int = Field(..., ge=0)
    reversed_sgst_paise: int = Field(..., ge=0)
    #: The year's E and F. Required: the year's turnover is the sum of its twelve periods, and a period with no figures is the CA's to fill.
    exempt_turnover_paise: int = Field(..., ge=0)
    total_turnover_paise: int = Field(..., ge=0)
    #: When the further reversal is paid, for the section 50(1) interest; none gives the interest to today (IST).
    paid_on: OptionalIsoDate = None

"""What a leave is asked with, by an employee in the portal or by the practice (POST-B-154)."""
from __future__ import annotations

from datetime import date
from typing import Optional

from pydantic import BaseModel, Field


class LeaveAskedIn(BaseModel):
    """The days of one leave, whoever asks."""
    kind_id: str
    first_day: date
    last_day: date
    from_midday: bool = False
    until_midday: bool = False
    reason: Optional[str] = Field(None, max_length=500)

    def days_named(self) -> dict:
        return {"first_day": self.first_day, "last_day": self.last_day, "from_midday": self.from_midday, "until_midday": self.until_midday}

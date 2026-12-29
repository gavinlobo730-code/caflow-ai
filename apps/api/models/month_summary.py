"""What a person types for a client's month on one page (POST-B-181)."""
from typing import Optional

from pydantic import BaseModel, ConfigDict, Field


class MonthSummaryIn(BaseModel):
    """The things to fix, in the order they are printed, and a few words of the CA's own. An empty list is an answer: nothing to fix."""
    model_config = ConfigDict(extra="forbid")

    points: list[str] = Field(default_factory=list, max_length=10)
    note: Optional[str] = None


class SendMonthSummaryIn(BaseModel):
    """Who it goes to, each judged again against the client's own people, and whether it is also put on the client's portal."""
    model_config = ConfigDict(extra="forbid")

    to: list[str] = Field(default_factory=list, max_length=50)
    on_portal: bool = False

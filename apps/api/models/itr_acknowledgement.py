"""The acknowledgement of a filed income-tax return, as a person records it."""
from __future__ import annotations

from pydantic import BaseModel, Field, field_validator


class AcknowledgementRequest(BaseModel):
    acknowledgement_number: str = Field(..., min_length=1)
    #: The day the CA filed on the portal: YYYY-MM-DD, a real date, not in the future (IST). Free text reached a DATE
    #: column and came back as a 500 from Postgres; `clean_filed_date` is the rule the GST status door applies too.
    filing_date: str

    @field_validator("acknowledgement_number")
    @classmethod
    def _number_is_present(cls, v: str) -> str:
        text = str(v or "").strip()
        if not text:
            raise ValueError("Enter the acknowledgement number from the income-tax portal.")
        return text

    @field_validator("filing_date")
    @classmethod
    def _date_is_a_filing_date(cls, v: str) -> str:
        from domain.compliance.filed_day import clean_filed_date
        try:
            return clean_filed_date(v, "The filing date")
        except ValueError as refusal:
            raise ValueError(str(refusal)) from None

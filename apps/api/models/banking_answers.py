"""What the bank routes answer, where they say so (`models/answers.py`)."""
from __future__ import annotations

from typing import Optional

from models.answers import Part


class BankLineCostCentre(Part):
    id: str
    cost_centre_id: Optional[str]

"""Which GST a document bears, as an editor is told it (POST-A-998)."""
from __future__ import annotations

from typing import Literal, Optional

from models.answers import Part


class TaxHeadsAnswer(Part):
    #: True: IGST. False: CGST and SGST. Null: not known, and `said` is what to record.
    inter_state: Optional[bool]
    said: str
    by: Literal["document", "person", "states", "nobody"]

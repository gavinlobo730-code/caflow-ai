"""What a door of the capital gains register answers (POST-A-998)."""
from __future__ import annotations

from typing import ClassVar, Optional

from models.answers import StoredRow


class RegisteredGain(StoredRow):
    """One entry as it stands, with the gain worked from its own facts or the questions it still waits for."""
    TABLE: ClassVar[str] = "capital_gains"
    gain_paise: Optional[int]
    questions: list[str]

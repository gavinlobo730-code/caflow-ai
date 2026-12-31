"""Text that is a day, or a sentence saying it is not one."""
from __future__ import annotations

from datetime import date


def a_real_date(value: object, name: str) -> str:
    """The canonical YYYY-MM-DD of `value`, or a ValueError whose message is the sentence a person is shown (a Pydantic validator turns it into a 422)."""
    try:
        return date.fromisoformat(str(value).strip()).isoformat()
    except ValueError:
        raise ValueError(f"{name} must be a date written YYYY-MM-DD.") from None

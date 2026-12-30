"""The cost centre a line of a document, a bank line or an employee may name (POST-A-965, migration 1005)."""
from __future__ import annotations

import uuid
from typing import Optional

from pydantic import BaseModel, field_validator


class NamesACostCentre(BaseModel):
    """None is none, and the norm: a cost centre changes no figure (`domain/accounting/cost_centre`), so nobody is asked for one. Whether the centre is this
    client's is asked at the door (`services/document_centres`) and again by the database."""
    cost_centre_id: Optional[str] = None

    @field_validator("cost_centre_id")
    @classmethod
    def _the_centre_is_an_id(cls, v: Optional[str]) -> Optional[str]:
        if v is None or not str(v).strip():
            return None
        try:
            return str(uuid.UUID(str(v).strip()))
        except ValueError:
            raise ValueError("The cost centre must be one of the client's.") from None

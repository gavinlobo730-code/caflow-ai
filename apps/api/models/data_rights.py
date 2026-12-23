"""What a person sends when they ask about their own data on a portal (POST-B-261; POST-A-760 for the employee's portal).

One body for both portals, so a kind of request added to one cannot be missing from the other. It names no person, no company and no
firm: who is asking comes from the principal the route resolved, never from the request.
"""
from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

PortalRequestKind = Literal["access", "correction", "erasure", "grievance", "consent_withdrawn", "nomination"]


class PortalDataRequestIn(BaseModel):
    kind: PortalRequestKind
    about: str = Field(..., min_length=1, max_length=2000)

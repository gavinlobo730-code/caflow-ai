"""The request that builds a quarter's TDS statement from the books, for the door that shows one and the door that keeps one.

Moved out of routers/tds.py (POST-B-328, 29-12-2026) so the TDS workspace's build-and-keep door takes the same shape without one router importing another for a model.
routers/tds.py imports it back under the same name.
"""
from __future__ import annotations

from typing import Optional

from pydantic import BaseModel, Field

from models.fy import FYLabel


class FromBooksRequest(BaseModel):
    """A quarter to build, and optionally who to build it for.

    THE DEDUCTOR BLOCK IS NO LONGER REQUIRED, AND THAT CLOSES A HOLE.
        These four were mandatory because there was nowhere to read them
        from — which is what migration 325's own header says it was created
        to end. Nothing then read it, so `apps/web/app/tds/returns/page.tsx`
        went on inventing them: `const tan = "MUMB00000A"`, `deductor_pan:
        "AAAAA0000A"`, `deductor_address: "Address not configured"`. Both
        literals are the right SHAPE, so every validator passed and the
        return saved clean under a TAN belonging to nobody.

        Omitted now means "read it from the books" — `client_statutory_
        identity.tan`, the client's own PAN, legal name and postal address —
        and a value that is neither supplied nor recorded is REFUSED by name
        (`domain/tds/deductor.py`), never defaulted. A caller that supplies
        the block still wins, because the per-client compute form has always
        offered it and a client whose registrations are not yet recorded has
        no other way to compute a quarter.
    """
    client_id: str
    financial_year: FYLabel = Field(..., description="e.g. 2025-26")
    quarter: str = Field(..., description="Q1, Q2, Q3, Q4")
    tan: Optional[str] = None
    deductor_name: Optional[str] = None
    deductor_pan: Optional[str] = None
    deductor_address: Optional[str] = None

"""The firm's own practice as a client: which one it is."""
from __future__ import annotations

from typing import Optional
from core import db_provider

_db = db_provider.service_db


def get_internal_client_id(firm_id: Optional[str]) -> Optional[str]:
    """Return firms.internal_client_id for the firm, or None (also None with no database)."""
    if not firm_id:
        return None
    res = _db().table("firms").select("internal_client_id").eq("id", firm_id).limit(1).execute()
    if res.data:
        return res.data[0].get("internal_client_id")
    return None

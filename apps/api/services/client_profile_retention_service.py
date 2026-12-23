"""The nightly clean-up of superseded client profiles (POST-B-313).

The memory pipeline computes one profile per client per day: it retires the current row, inserts the next version and keeps a snapshot of the old one in
`client_profile_history`. Nothing reads an old version, and nothing deleted one, so both tables grew by a row per client per day for ever.

THE RULE, decided by the owner on 30 November 2026: every daily version is kept for ninety days and then deleted; a client's current profile is always
kept, however old. The snapshots go with the version they are of (`client_profile_history.profile_id` cascades), so one delete clears both and neither
table can hold the half of a pair. The rows are the product's own working, computed from records that are kept under their own rules
(`domain/dpdp/retention`, category `client_profiles`), so no law asks for them longer.
"""
from __future__ import annotations

import logging
import os
from datetime import timedelta

from core import db_provider
from core.ist_clock import ist_now

_logger = logging.getLogger("caflow.client_profile_retention")

KEEP_DAYS = 90
_USE_MOCK = not os.environ.get("SUPABASE_URL")
_get_db = db_provider.service_db


def forget_old_versions(firm_id: str) -> dict:
    """Delete one firm's superseded profiles computed more than `KEEP_DAYS` ago and say how many went. The rows are not sent back: a firm that has never
    been cleaned holds one per client per day. Raises when the database cannot answer, and the sweep records the step as failed."""
    if _USE_MOCK:
        return {"skipped": "no database"}
    before = (ist_now() - timedelta(days=KEEP_DAYS)).isoformat()
    gone = (_get_db().table("client_profiles").delete(count="exact", returning="minimal")
            .eq("firm_id", firm_id).eq("is_current", False).lt("created_at", before).execute())
    outcome = {"deleted": int(getattr(gone, "count", None) or 0), "kept_for_days": KEEP_DAYS}
    if outcome["deleted"]:
        _logger.info("caflow.client_profile_retention: firm %s: %d superseded profile(s) deleted", firm_id, outcome["deleted"])
    return outcome

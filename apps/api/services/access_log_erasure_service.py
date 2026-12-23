"""The daily erasure of access and traffic logs past their year (POST-A-769). `domain/dpdp/log_erasure` says which and why.

The database counts and erases (migration 862, `erase_expired_access_logs`), so no row crosses the wire. A run COUNTS first, and erases
only where the rule is in force and something is due; the count and what went are kept on the sweep's own run log. One run erases at most
`AT_MOST` rows of a table: whatever is left goes the next day, and the answer says how much that is.
"""
from __future__ import annotations

import logging
import os

from core import db_provider
from domain.dpdp import log_erasure

_logger = logging.getLogger("caflow.access_log_erasure")

AT_MOST = 5000
_USE_MOCK = not os.environ.get("SUPABASE_URL")
_get_db = db_provider.service_db


def _call(db, firm_id: str, *, apply: bool) -> dict:
    data = db.rpc("erase_expired_access_logs", {"p_firm_id": firm_id, "p_apply": apply, "p_at_most": AT_MOST}).execute().data
    if not isinstance(data, dict) or not isinstance(data.get("due"), dict):
        raise RuntimeError("the database did not say what is due to be erased")
    return data


def erase_for_firm(firm_id: str) -> dict:
    """Count one firm's expired log rows and erase them. Raises when the database cannot answer: the sweep records the step as failed,
    because a log kept past its year is the breach this exists to prevent and a silent miss would look like nothing was due."""
    if _USE_MOCK:
        return {"skipped": "no database"}
    db = _get_db()
    counted = _call(db, firm_id, apply=False)
    due = {t: int(n or 0) for t, n in counted["due"].items()}
    outcome = {"in_force": bool(counted.get("in_force")), "in_force_from": log_erasure.IN_FORCE_FROM.isoformat(), "due": due,
               "erased": dict.fromkeys(due, 0), "left_for_tomorrow": 0}
    if not outcome["in_force"] or not any(due.values()):
        return outcome
    erased = {t: int(n or 0) for t, n in (_call(db, firm_id, apply=True).get("erased") or {}).items()}
    outcome["erased"] = erased
    outcome["left_for_tomorrow"] = sum(max(0, n - erased.get(t, 0)) for t, n in due.items())
    _logger.info("caflow.access_log_erasure: firm %s: %d expired log row(s) erased, %d left", firm_id, sum(erased.values()),
                 outcome["left_for_tomorrow"])
    return outcome

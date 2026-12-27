"""Uploaded bills whose reading stopped with the server are taken up again by themselves, once each (POST-B-083, migration 928).

A batch is read in the background of the request that uploaded it, so a restart, a deploy or the free tier's sleep drops whatever was left. The files stay
`waiting` or `reading` with nobody reading them, and until this job a person had to notice and press Read again for each.

It reads the queue ACROSS firms, which is why it lives here and not in the service; every update names the file's own firm.

WHAT IT DOES, every few minutes: takes the oldest files whose WHOLE BATCH has been still for `STUCK_AFTER` (a file at the end of a long batch waits its turn and
is not stuck), claims each by one conditional update, and reads it exactly as the upload would have.

AS WHOM. As the person who uploaded it, and only while they could still upload it: a live member who may enter bills and may change that client. Otherwise the
file is left for a person, saying so. ONCE for a file: one that brings the server down is not read for ever.
"""
from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Optional

from fastapi import HTTPException

from core import authz, db_provider
from core.permissions import ACTING_TO_CHANGE, can_user
from services import bill_upload_service as svc

_logger = logging.getLogger("caflow.bill_upload_job")

#: How many files one run reads. Each is a model call and they are read one at a time, so a run ends well before the next begins.
FILES_A_RUN = 5
STOPPED = "The server restarted while this bill was being read, and it was not taken up by itself: {why} Press Read again."
NOBODY = "the person who uploaded it can no longer enter bills for this client."
AGAIN = "that had been tried once already."


def tick(now: Optional[datetime] = None) -> dict:
    """One run. Answers what was taken up, and what was left for a person."""
    out = {"read": 0, "left_for_a_person": 0}
    db = db_provider.service_db_or_none()
    if db is None:
        return out
    moment = now or datetime.now(timezone.utc)
    for item in stopped(db, moment):
        why = AGAIN if item.get("resumed_at") else None
        person = None if why else uploader(db, item)
        if not person:
            if svc.claim(item, to="failed", error=STOPPED.format(why=why or NOBODY)):
                out["left_for_a_person"] += 1
            continue
        if take_up(db, item, moment):
            svc.read_one(person, item)
            out["read"] += 1
    if any(out.values()):
        _logger.info("caflow.bill_upload_job: %s", out)
    return out


def stopped(db, now: datetime) -> list[dict]:
    """The oldest unread files of every firm whose batch nobody is reading, at most `FILES_A_RUN`."""
    rows = (db.table("bill_upload_items").select("id, firm_id, client_id, batch_id, file_name, storage_path, content_type, status, "
                                                 "uploaded_by, updated_at, created_at, resumed_at")
            .in_("status", ["waiting", "reading"]).lt("updated_at", (now - svc.STUCK_AFTER).isoformat())
            .order("updated_at").order("id").limit(FILES_A_RUN * 4).execute().data) or []
    still: dict[str, bool] = {}
    out = []
    for row in rows:
        if row["batch_id"] not in still:
            still[row["batch_id"]] = svc.is_stopped(svc.batch_of(row), now)
        if still[row["batch_id"]]:
            out.append(row)
    return out[:FILES_A_RUN]


def take_up(db, item: dict, now: datetime) -> bool:
    """`bill_upload_service.claim`, recording that the server took the file up by itself."""
    return bool(db.table("bill_upload_items").update({"status": "reading", "error": None, "updated_at": now.isoformat(),
                                                      "resumed_at": now.isoformat()})
                .eq("id", item["id"]).eq("firm_id", item["firm_id"]).eq("status", item["status"])
                .eq("updated_at", item["updated_at"]).execute().data)


def uploader(db, item: dict) -> Optional[dict]:
    """The person who uploaded the file, as a request of theirs would carry them, or None where they may no longer do this."""
    from services.trusted_rule_authority import _firm_gap
    from services.user_permission_service import overrides_for
    firm_id, user_id = item["firm_id"], item.get("uploaded_by")
    if not user_id or _firm_gap(db, firm_id):
        return None
    rows = (db.table("users").select("id, role, is_active, auth_user_id, email, full_name").eq("firm_id", firm_id).eq("id", user_id)
            .is_("deleted_at", "null").limit(1).execute().data) or []
    if not rows or rows[0].get("is_active") is False or not rows[0].get("role"):
        return None
    person = {**rows[0], "firm_id": firm_id, "permission_overrides": overrides_for(db, firm_id, user_id)}
    if not can_user(person, "accounting", "write"):
        return None
    person[ACTING_TO_CHANGE] = "accounting:write"
    try:
        return person if authz.can_access_client(person, item["client_id"]) else None
    except HTTPException:                       # a Partner has made the client read-only for them
        return None

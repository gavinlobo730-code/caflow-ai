"""The runner for books exports prepared in the background (POST-A-205, slice 5).

A system job: it reads the export queue ACROSS firms, which is why it lives here and not in the service. It claims the oldest queued
export by moving it to running only while it is still queued (so two runners cannot both build it), hands it to
`services/data_export_job_service.build_and_store`, and on the scheduler's minute tick marks a job a vanished server left running as
failed and removes files whose seven days are up. Every update names the job's own firm.
"""
from __future__ import annotations

import logging
import threading
from datetime import datetime, timezone
from typing import Optional

from services import data_export_job_service as svc

_logger = logging.getLogger("caflow.data_export_jobs")
_builder = threading.Lock()


def _now() -> datetime:
    return datetime.now(timezone.utc)


def claim_next(db) -> Optional[dict]:
    """The oldest queued export of any firm, claimed for this runner, or None."""
    rows = (db.table("data_export_jobs").select("id, firm_id").eq("status", "queued").order("requested_at").order("id")
            .limit(5).execute().data or [])
    for r in rows:
        claimed = (db.table("data_export_jobs").update({"status": "running", "started_at": _now().isoformat()})
                   .eq("id", r["id"]).eq("firm_id", r["firm_id"]).eq("status", "queued").execute().data or [])
        if claimed:
            return svc.own_job(db, r["firm_id"], r["id"])
    return None


def run_next(db=None) -> Optional[str]:
    """Build the oldest queued export, if there is one. Returns its id, or None when nothing was queued. Never raises."""
    db = db or svc._prod_db()
    if db is None:
        return None
    try:
        job = claim_next(db)
    except Exception:  # noqa: BLE001 - a queue that cannot be read now is read again on the next tick
        _logger.warning("caflow.data_export_jobs: could not claim a job", exc_info=True)
        return None
    if not job:
        return None
    return svc.build_and_store(db, job)


def start_soon() -> None:
    """Start building on a thread of its own, so a Partner does not wait for the minute tick. One builder per process."""
    if not _builder.acquire(blocking=False):
        return  # a builder is already running here; it takes the next queued job when it finishes

    def work() -> None:
        try:
            while run_next():
                pass
        finally:
            _builder.release()
    threading.Thread(target=work, name="data-export-build", daemon=True).start()


def tick(db=None) -> dict:
    """The minute tick: mark a job a vanished server left running as failed, remove files whose seven days are up, build what is queued."""
    db = db or svc._prod_db()
    if db is None:
        return {"abandoned": 0, "expired": 0}
    now = _now()
    abandoned = expired = 0
    for r in (db.table("data_export_jobs").select("id, firm_id, started_at").eq("status", "running").limit(50).execute().data or []):
        started = svc._parse(r.get("started_at"))
        if started is None or now - started > svc.ABANDONED_AFTER:
            gone = (db.table("data_export_jobs").update({"status": "failed", "finished_at": now.isoformat(),
                                                          "error": "The server restarted while this export was being prepared. Ask for a new one."})
                    .eq("id", r["id"]).eq("firm_id", r["firm_id"]).eq("status", "running").execute().data or [])
            abandoned += len(gone)
    for r in (db.table("data_export_jobs").select("id, firm_id, file_path, parts, expires_at").eq("status", "done")
              .lt("expires_at", now.isoformat()).limit(50).execute().data or []):
        if svc.remove_expired_file(db, r):
            expired += 1
    start_soon()
    return {"abandoned": abandoned, "expired": expired}

"""The claim state machine of migration 471 in a dict, for a database double that has no functions (`tests/e2e_harness.FakeDB`).

`tests/_claim_scenarios.py` runs one table of scenarios through this and through the SQL, so the double answers what the database does."""
from __future__ import annotations

import threading
import time
import uuid
from datetime import timedelta
from typing import Any, Callable


class MemoryClaimStore:
    """The claim state machine in a dict. Mirrors `claim_scheduler_job` clause
    for clause; `tests/_claim_scenarios.py` runs the same table through both."""

    def __init__(self, *, clock: Callable[[], float] = time.time,
                 persist_finished: bool = True) -> None:
        self._clock = clock
        self._persist_finished = persist_finished
        self._lock = threading.Lock()
        self._rows: dict[tuple, dict] = {}

    # -- the contract every store keeps ----------------------------------------
    def claim(self, job_name: str, run_date, firm_id: str, claim_key: str, *, owner: str,
              lease_seconds: int, force: bool, retry_failed_after_seconds: int) -> dict:
        if lease_seconds < 30 or lease_seconds > 86400:
            raise ValueError("a lease is between 30 seconds and a day")
        key = (job_name, str(run_date), str(firm_id), claim_key or "")
        now = self._clock()
        with self._lock:
            row = self._rows.get(key)
            if row is None:
                first: dict[str, Any] = {"id": str(uuid.uuid4()), "owner": owner, "status": "running",
                       "attempt": 1, "expires_at": now + lease_seconds, "finished_at": None,
                       "run_date": str(run_date)}
                self._rows[key] = first
                return {"claimed": True, "id": first["id"], "attempt": 1}
            may_take = (
                (row["status"] == "running" and row["expires_at"] <= now)
                or (row["status"] == "failed"
                    and (retry_failed_after_seconds <= 0 or row["finished_at"] is None
                         or row["finished_at"] <= now - retry_failed_after_seconds))
                or (row["status"] == "success" and force)
            )
            if not may_take:
                return {"claimed": False, "status": row["status"], "owner": row["owner"],
                        "expires_at": row["expires_at"]}
            row.update(owner=owner, status="running", attempt=row["attempt"] + 1,
                       expires_at=now + lease_seconds, finished_at=None)
            return {"claimed": True, "id": row["id"], "attempt": row["attempt"]}

    def renew(self, claim_id: str, owner: str, lease_seconds: int) -> bool:
        now = self._clock()
        with self._lock:
            for row in self._rows.values():
                if row["id"] == claim_id and row["owner"] == owner and row["status"] == "running":
                    row["expires_at"] = now + lease_seconds
                    return True
        return False

    def finish(self, claim_id: str, owner: str, status: str) -> bool:
        if status not in ("success", "failed"):
            raise ValueError("a claim finishes as success or failed")
        now = self._clock()
        with self._lock:
            for key, row in list(self._rows.items()):
                if row["id"] == claim_id and row["owner"] == owner and row["status"] == "running":
                    if self._persist_finished:
                        row.update(status=status, finished_at=now)
                    else:
                        del self._rows[key]
                    return True
        return False

    def prune(self, older_than_days: int) -> int:
        if older_than_days < 2:
            raise ValueError("keep at least two days")
        from core.ist_clock import ist_today
        cutoff = (ist_today() - timedelta(days=older_than_days)).isoformat()
        with self._lock:
            stale = [k for k, r in self._rows.items() if r["run_date"] < cutoff]
            for k in stale:
                del self._rows[k]
        return len(stale)

    # -- for tests ----------------------------------------------------------------
    def expire(self, job_name: str, run_date, firm_id: str, claim_key: str = "") -> None:
        """Make the live lease lapse, as if the holder had died a lease ago."""
        key = (job_name, str(run_date), str(firm_id), claim_key or "")
        with self._lock:
            self._rows[key]["expires_at"] = self._clock() - 1

    def rows(self) -> list[dict]:
        with self._lock:
            return [dict(r) for r in self._rows.values()]

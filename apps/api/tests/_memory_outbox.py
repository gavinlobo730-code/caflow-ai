"""The practice's mail outbox in a list: a model of `claim_email_outbox` and its siblings for a test that sends no mail and has no database.

The real-Postgres test drives the same scenarios at the functions."""
from __future__ import annotations

import threading
import uuid
from datetime import datetime, timedelta
from typing import Callable, Optional

from services.email_outbox_service import _TERMINAL, MAX_ATTEMPTS, _now


class MemoryOutboxStore:
    """The outbox in a list: what the suite and mock mode use, and a model of the SQL.

    `claim_due` mirrors `claim_email_outbox` clause for clause; the real-Postgres test drives the
    same scenarios at the function."""

    def __init__(self, clock: Callable[[], datetime] = _now) -> None:
        self._clock = clock
        self._lock = threading.Lock()
        self.rows: dict[str, dict] = {}
        self.suppressions: dict[str, dict] = {}

    def now(self) -> datetime:
        return self._clock()

    # outbox ------------------------------------------------------------------------
    def insert(self, row: dict) -> dict:
        now = self._clock()
        stored = {
            "id": str(uuid.uuid4()), "status": "pending", "attempts": 0, "max_attempts": MAX_ATTEMPTS,
            "next_attempt_at": now, "lease_expires_at": None, "last_attempt_at": None, "sent_at": None,
            "provider_message_id": None, "last_status_code": None, "last_error_code": None,
            "final_reason": None, "delivery_event": None, "delivery_event_at": None,
            "created_at": now, "updated_at": now, **row,
        }
        with self._lock:
            self.rows[stored["id"]] = stored
        return dict(stored)

    def claim_due(self, limit: int, lease_seconds: int) -> list[dict]:
        if not 1 <= limit <= 200 or not 30 <= lease_seconds <= 3600:
            raise ValueError("out of range")
        now = self._clock()
        with self._lock:
            due = sorted(
                (r for r in self.rows.values()
                 if (r["status"] == "pending" and r["next_attempt_at"] <= now)
                 or (r["status"] == "sending" and r["lease_expires_at"] <= now)),
                key=lambda r: r["next_attempt_at"])[:limit]
            for r in due:
                r.update(status="sending", attempts=r["attempts"] + 1,
                         lease_expires_at=now + timedelta(seconds=lease_seconds),
                         last_attempt_at=now, updated_at=now)
            return [dict(r) for r in due]

    def _held(self, row_id: str, attempts: int) -> Optional[dict]:
        r = self.rows.get(row_id)
        return r if r and r["status"] == "sending" and r["attempts"] == attempts else None

    def mark_sent(self, row_id: str, attempts: int, *, provider_message_id, status_code) -> bool:
        with self._lock:
            r = self._held(row_id, attempts)
            if r is None:
                return False
            r.update(status="sent", sent_at=self._clock(), provider_message_id=provider_message_id,
                     last_status_code=status_code, last_error_code=None, lease_expires_at=None,
                     subject="", html="", updated_at=self._clock())
            return True

    def mark_retry(self, row_id: str, attempts: int, *, next_attempt_at: datetime, status_code,
                   error_code) -> bool:
        with self._lock:
            r = self._held(row_id, attempts)
            if r is None:
                return False
            r.update(status="pending", next_attempt_at=next_attempt_at, last_status_code=status_code,
                     last_error_code=error_code, lease_expires_at=None, updated_at=self._clock())
            return True

    def mark_final(self, row_id: str, attempts: int, *, status: str, final_reason, status_code,
                   error_code) -> bool:
        with self._lock:
            r = self._held(row_id, attempts)
            if r is None:
                return False
            r.update(status=status, final_reason=final_reason, last_status_code=status_code,
                     last_error_code=error_code, lease_expires_at=None, subject="", html="",
                     updated_at=self._clock())
            return True

    def by_provider_message(self, message_id: str) -> list[dict]:
        with self._lock:
            return [dict(r) for r in self.rows.values() if r["provider_message_id"] == message_id]

    def set_delivery_event(self, message_id: str, event: str) -> int:
        n = 0
        with self._lock:
            for r in self.rows.values():
                if r["provider_message_id"] == message_id:
                    r.update(delivery_event=event, delivery_event_at=self._clock())
                    n += 1
        return n

    def prune(self, older_than_days: int) -> int:
        cutoff = self._clock() - timedelta(days=older_than_days)
        with self._lock:
            old = [k for k, r in self.rows.items()
                   if r["status"] in _TERMINAL and r["updated_at"] < cutoff]
            for k in old:
                del self.rows[k]
        return len(old)

    # suppressions --------------------------------------------------------------------
    def is_suppressed(self, address: str) -> bool:
        with self._lock:
            return address in self.suppressions

    def suppressed_among(self, addresses: list[str]) -> set[str]:
        with self._lock:
            return {a for a in addresses if a in self.suppressions}

    def suppress(self, address: str, reason: str, message_id: Optional[str]) -> None:
        now = self._clock()
        with self._lock:
            row = self.suppressions.get(address)
            if row is None:
                self.suppressions[address] = {"address": address, "reason": reason,
                                              "provider_message_id": message_id,
                                              "first_event_at": now, "last_event_at": now}
            else:
                # A complaint outranks a bounce: it is the stronger statement about this person.
                row.update(reason="complaint" if "complaint" in (row["reason"], reason) else reason,
                           provider_message_id=message_id, last_event_at=now)

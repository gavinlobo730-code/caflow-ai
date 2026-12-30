"""
Module 9.0 / M4 — approval_requests storage (mock + Supabase).
"""
import os
import threading
import uuid
from datetime import datetime, timezone
from typing import List, Optional
from core import db_provider

_USE_MOCK = not os.environ.get("SUPABASE_URL")
_MOCK_REQUESTS: list[dict] = []
# The mock store's stand-in for the single UPDATE ... WHERE status = 'pending' the real table makes atomic.
_MOCK_CLAIM_LOCK = threading.Lock()


_db = db_provider.service_db


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


class ApprovalRepository:
    def create(self, data: dict) -> dict:
        if _USE_MOCK:
            row = {
                "id": f"apr-{uuid.uuid4().hex[:8]}",
                "status": "pending",
                "created_at": _now(),
                "updated_at": _now(),
                "result": None, "decided_by": None, "decided_by_email": None,
                "decided_at": None, "reason": None,
                **data,
            }
            _MOCK_REQUESTS.append(row)
            return row
        payload = {**data, "created_at": _now(), "updated_at": _now()}
        res = _db().table("approval_requests").insert(payload).execute()
        return res.data[0] if res.data else payload

    def get(self, firm_id: str, request_id: str) -> Optional[dict]:
        if _USE_MOCK:
            return next((r for r in _MOCK_REQUESTS
                         if r["id"] == request_id and r["firm_id"] == firm_id), None)
        res = (_db().table("approval_requests").select("*")
               .eq("id", request_id).eq("firm_id", firm_id).limit(1).execute())
        return res.data[0] if res.data else None

    def list(self, firm_id: str, status: Optional[str] = None, limit: int = 100) -> list[dict]:
        if _USE_MOCK:
            rows = [r for r in _MOCK_REQUESTS if r["firm_id"] == firm_id
                    and (status is None or r["status"] == status)]
            return sorted(rows, key=lambda r: r["created_at"], reverse=True)[:limit]
        q = _db().table("approval_requests").select("*").eq("firm_id", firm_id)
        if status:
            q = q.eq("status", status)
        res = q.order("created_at", desc=True).limit(limit).execute()
        return res.data or []

    def pending_with_payload(self, firm_id: str, request_type: str, key: str, value, limit: int = 50) -> "List[dict]":
        """The PENDING requests of one type whose payload names `value` under `key`, asked of the database directly
        (a JSON field filter) and not read out of the firm's latest hundred, where an old one is missed once the inbox
        is long. `key` is a name this code chose, never a caller's word."""
        if not isinstance(value, str) or not value.strip():
            return []
        if _USE_MOCK:
            rows = [r for r in _MOCK_REQUESTS if r["firm_id"] == firm_id and r["status"] == "pending"
                    and r["request_type"] == request_type and (r.get("payload") or {}).get(key) == value]
            return sorted(rows, key=lambda r: r["created_at"], reverse=True)[:limit]
        res = (_db().table("approval_requests").select("*").eq("firm_id", firm_id).eq("status", "pending")
               .eq("request_type", request_type).eq(f"payload->>{key}", value)
               .order("created_at", desc=True).limit(limit).execute())
        return res.data or []

    def by_requester(self, firm_id: str, request_type: str, requested_by, limit: int = 50) -> "List[dict]":
        """One person's own requests of one type, newest first, asked of the database by the person (not read out of
        the firm's latest hundred). An id that names nobody is never put to the database."""
        if not isinstance(requested_by, str) or not requested_by.strip():
            return []
        if _USE_MOCK:
            rows = [r for r in _MOCK_REQUESTS if r["firm_id"] == firm_id and r["request_type"] == request_type
                    and r.get("requested_by") == requested_by]
            return sorted(rows, key=lambda r: r["created_at"], reverse=True)[:limit]
        res = (_db().table("approval_requests").select("*").eq("firm_id", firm_id).eq("request_type", request_type)
               .eq("requested_by", requested_by).order("created_at", desc=True).limit(limit).execute())
        return res.data or []

    def update(self, firm_id: str, request_id: str, data: dict) -> Optional[dict]:
        if _USE_MOCK:
            row = self.get(firm_id, request_id)
            if row:
                row.update(data, updated_at=_now())
            return row
        payload = {**data, "updated_at": _now()}
        res = (_db().table("approval_requests").update(payload)
               .eq("id", request_id).eq("firm_id", firm_id).execute())
        return res.data[0] if res.data else None

    def decide_if_pending(self, firm_id: str, request_id: str, data: dict) -> Optional[dict]:
        """Give a request that is STILL pending its decision, once: one UPDATE ... WHERE status = 'pending'.

        Returns the updated row, or None when the request was no longer pending (somebody decided it first, or
        it does not exist). This is the claim: of two simultaneous decisions exactly one gets a row back.
        """
        if _USE_MOCK:
            with _MOCK_CLAIM_LOCK:
                row = self.get(firm_id, request_id)
                if not row or row.get("status") != "pending":
                    return None
                row.update(data, updated_at=_now())
                return row
        payload = {**data, "updated_at": _now()}
        res = (_db().table("approval_requests").update(payload)
               .eq("id", request_id).eq("firm_id", firm_id).eq("status", "pending").execute())
        return res.data[0] if res.data else None


approval_repo = ApprovalRepository()

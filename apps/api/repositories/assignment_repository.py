"""
Module 9.0 / M3 — user↔client assignment storage.

Thin CRUD over public.user_client_assignments (created in migration 022). This is
the data the M2 authorization engine (core.authz) reads to scope non-Partner
access. Dual-path: in-memory in mock/dev, Supabase in production.
"""
import os
import uuid
from typing import Optional

from core import db_provider
from core.ist_clock import ist_today
from domain.identity.assignment_term import is_live, live_rows

_USE_MOCK = not os.environ.get("SUPABASE_URL")

# In-memory store for mock/dev/tests — list of {id, firm_id, user_id, client_id}.
_MOCK_ASSIGNMENTS: list[dict] = []


_db = db_provider.request_db
#: The READS run as the server (POST-B-041, migration 811): row security lets a member read only their own assignments and
#: whoever may change assignments read the firm's, while the assignments screen is Manager and above by `rbac("assignment",
#: "read")` and the routes that call these are already gated by it and name the firm. The WRITES stay on the caller's client,
#: so the three Partner policies of migration 478 still decide who may change an assignment.
_server_db = db_provider.service_db


class AssignmentRepository:
    """`ends_on` (POST-B-043, migration 1000) is the last day an assignment counts. An ended row is kept, so every read here that answers "who has
    this client" or "which clients does this person have" leaves the ended ones out, and `terms_for_user` is the one that gives them."""

    def create(self, firm_id: str, user_id: str, client_id: str, ends_on: Optional[str] = None) -> dict:
        """Idempotent: a live assignment is given back as it stands, unless a last day is named and is another one. An assignment that has ENDED is
        given again, until the day named or for good; what it was (full, or read only) it still is."""
        if _USE_MOCK:
            for a in _MOCK_ASSIGNMENTS:
                if a["user_id"] == user_id and a["client_id"] == client_id:
                    if _is_given_again(a, ends_on):
                        a["ends_on"] = ends_on
                    return a
            row = {"id": f"asg-{uuid.uuid4().hex[:8]}", "firm_id": firm_id,
                   "user_id": user_id, "client_id": client_id, "ends_on": ends_on}
            _MOCK_ASSIGNMENTS.append(row)
            return row

        # In the caller's firm only (migration 530): a row of another firm for the same pair is not this assignment, and
        # reporting it back as "already linked" would tell a Partner it worked while their own firm's list shows nothing.
        existing = (_server_db().table("user_client_assignments").select("*")
                    .eq("firm_id", firm_id).eq("user_id", user_id).eq("client_id", client_id).limit(1).execute())
        if existing.data:
            if not _is_given_again(existing.data[0], ends_on):
                return existing.data[0]
            return self.set_last_day(firm_id, user_id, client_id, ends_on) or existing.data[0]
        res = (_db().table("user_client_assignments")
               .insert({"firm_id": firm_id, "user_id": user_id, "client_id": client_id, "ends_on": ends_on})
               .execute())
        return res.data[0] if res.data else {"firm_id": firm_id, "user_id": user_id, "client_id": client_id, "ends_on": ends_on}

    def remove(self, firm_id: str, user_id: str, client_id: str) -> bool:
        """Returns True if a row was removed."""
        if _USE_MOCK:
            before = len(_MOCK_ASSIGNMENTS)
            _MOCK_ASSIGNMENTS[:] = [
                a for a in _MOCK_ASSIGNMENTS
                if not (a["firm_id"] == firm_id and a["user_id"] == user_id and a["client_id"] == client_id)
            ]
            return len(_MOCK_ASSIGNMENTS) < before

        res = (_db().table("user_client_assignments").delete()
               .eq("firm_id", firm_id).eq("user_id", user_id).eq("client_id", client_id).execute())
        return bool(res.data)

    def remove_all_for_user(self, firm_id: str, user_id: str) -> None:
        """Every client this member is assigned to, taken away: a person removed from the team keeps none (POST-A-924)."""
        if _USE_MOCK:
            _MOCK_ASSIGNMENTS[:] = [a for a in _MOCK_ASSIGNMENTS if not (a["firm_id"] == firm_id and a["user_id"] == user_id)]
            return
        _db().table("user_client_assignments").delete().eq("firm_id", firm_id).eq("user_id", user_id).execute()

    def list_for_user(self, firm_id: str, user_id: str) -> list[str]:
        """Client ids assigned to a user today."""
        return [r["client_id"] for r in live_rows(self.terms_for_user(firm_id, user_id), ist_today())]

    def terms_for_user(self, firm_id: str, user_id: str) -> list[dict]:
        """Every assignment of this member, an ended one included: the client, the last day (None: no end) and the access."""
        if _USE_MOCK:
            return [{"client_id": a["client_id"], "ends_on": a.get("ends_on"), "access": a.get("access") or "full"} for a in _MOCK_ASSIGNMENTS
                    if a["firm_id"] == firm_id and a["user_id"] == user_id]
        res = (_server_db().table("user_client_assignments").select("client_id, ends_on, access")
               .eq("firm_id", firm_id).eq("user_id", user_id).execute())
        return res.data or []

    def read_only_for_user(self, firm_id: str, user_id: str) -> list[str]:
        """Client ids a Partner has made read-only for this member (migration 797)."""
        return [r["client_id"] for r in live_rows(self.terms_for_user(firm_id, user_id), ist_today()) if r.get("access") == "read_only"]

    def set_last_day(self, firm_id: str, user_id: str, client_id: str, ends_on: Optional[str]) -> "dict | None":
        """Write, move or clear the last day of an existing assignment. None where the member has none for the client, as `set_access` says."""
        if _USE_MOCK:
            for a in _MOCK_ASSIGNMENTS:
                if a["firm_id"] == firm_id and a["user_id"] == user_id and a["client_id"] == client_id:
                    a["ends_on"] = ends_on
                    return a
            return None
        res = (_db().table("user_client_assignments").update({"ends_on": ends_on})
               .eq("firm_id", firm_id).eq("user_id", user_id).eq("client_id", client_id).execute())
        return res.data[0] if res.data else None

    def set_access(self, firm_id: str, user_id: str, client_id: str, access: str) -> "dict | None":
        """Make an existing assignment full or read-only. None where the member is not assigned to the client: an assignment is
        never created by this, because read-only access to a client the member does not reach would grant it."""
        if _USE_MOCK:
            for a in _MOCK_ASSIGNMENTS:
                if a["firm_id"] == firm_id and a["user_id"] == user_id and a["client_id"] == client_id:
                    a["access"] = access
                    return a
            return None
        res = (_db().table("user_client_assignments").update({"access": access})
               .eq("firm_id", firm_id).eq("user_id", user_id).eq("client_id", client_id).execute())
        return res.data[0] if res.data else None

    def list_for_client(self, firm_id: str, client_id: str) -> list[str]:
        """User ids assigned to a client today."""
        if _USE_MOCK:
            rows = [a for a in _MOCK_ASSIGNMENTS if a["firm_id"] == firm_id and a["client_id"] == client_id]
        else:
            rows = (_server_db().table("user_client_assignments").select("user_id, ends_on")
                    .eq("firm_id", firm_id).eq("client_id", client_id).execute().data) or []
        return [r["user_id"] for r in live_rows(rows, ist_today())]

    def exists(self, firm_id: str, user_id: str, client_id: str) -> bool:
        return client_id in self.list_for_user(firm_id, user_id)


def _is_given_again(row: dict, ends_on: Optional[str]) -> bool:
    """Whether giving a client that is already on the member's list changes the row: it has ended, or another last day is named."""
    return not is_live(row.get("ends_on"), ist_today()) or (ends_on is not None and str(row.get("ends_on") or "")[:10] != ends_on)


assignment_repo = AssignmentRepository()

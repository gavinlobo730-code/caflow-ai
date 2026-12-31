"""
User capacity repository — weekly capacity hours and concurrent task limits
per user, used by the workload engine for utilisation and overload detection.
"""
from typing import Optional
from repositories.base import BaseRepository
from core import db_provider


DEFAULT_WEEKLY_HOURS = 40
DEFAULT_MAX_TASKS = 15


_get_db = db_provider.request_db


def _write_db():
    """The client the upsert of `user_capacity` goes through: the privileged one (POST-A-018, migration 513).

    A signed-in session holds no write privilege on the table, so nothing here may write as the caller. Reads stay on
    `_get_db`. Row security is no longer the second lock on the write, so the write names its firm and asks that the person
    whose capacity it sets is a member of that firm (the table has no foreign key on `user_id`)."""
    return db_provider.service_db()


class CapacityRepository(BaseRepository[dict]):

    def find_all(self, firm_id: Optional[str] = None, **filters) -> list[dict]:
        query = _get_db().table("user_capacity").select("*")
        if firm_id:
            query = query.eq("firm_id", firm_id)
        result = query.execute()
        return result.data or []

    def upsert(self, firm_id: str, user_id: str, data: dict) -> dict:
        """Create or update a user's capacity row (one per firm/user pair)."""
        payload = {
            "weekly_capacity_hours": data.get("weekly_capacity_hours", DEFAULT_WEEKLY_HOURS),
            "max_concurrent_tasks": data.get("max_concurrent_tasks", DEFAULT_MAX_TASKS),
            "updated_by": data.get("updated_by"),
            "updated_at": self.now_iso(),
        }
        member = (_write_db().table("users").select("id").eq("id", user_id).eq("firm_id", firm_id)
                  .limit(1).execute().data) or []
        if not member:
            raise ValueError("User not found")
        result = (
            _write_db().table("user_capacity")
            .upsert({"firm_id": firm_id, "user_id": user_id, **payload}, on_conflict="firm_id,user_id")
            .execute()
        )
        return result.data[0] if result.data else {}

    def capacity_map(self, firm_id: str) -> dict[str, dict]:
        """Map of user_id -> capacity row for a firm (defaults applied by caller)."""
        return {r["user_id"]: r for r in self.find_all(firm_id=firm_id)}


capacity_repo = CapacityRepository()

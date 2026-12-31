"""
Base repository pattern.
Every method reads or writes the database.
"""
from typing import Any, Generic, Optional, TypeVar
from datetime import datetime, timezone

T = TypeVar("T")


class BaseRepository(Generic[T]):
    """Abstract base — concrete repos override these methods, each with the parameters its table needs."""

    def find_by_id(self, *args: Any, **kwargs: Any) -> Optional[T]:
        raise NotImplementedError

    def find_all(self, *args: Any, **kwargs: Any) -> list[T]:
        raise NotImplementedError

    def create(self, *args: Any, **kwargs: Any) -> T:
        raise NotImplementedError

    def update(self, *args: Any, **kwargs: Any) -> Optional[T]:
        raise NotImplementedError

    def soft_delete(self, *args: Any, **kwargs: Any) -> bool:
        raise NotImplementedError

    @staticmethod
    def now_iso() -> str:
        return datetime.now(timezone.utc).isoformat()

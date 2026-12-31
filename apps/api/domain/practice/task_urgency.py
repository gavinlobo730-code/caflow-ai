"""How near a task's due day is, on the Indian day."""
from __future__ import annotations

from datetime import date
from typing import Optional
from core.ist_clock import ist_today


def compute_task_urgency(due_date_str: Optional[str], status: str) -> str:
    if status == "completed":
        return "none"
    if not due_date_str:
        return "low"
    due = date.fromisoformat(due_date_str)
    days = (due - ist_today()).days
    if days < 0:
        return "overdue"
    if days <= 1:
        return "critical"
    if days <= 3:
        return "high"
    if days <= 7:
        return "medium"
    return "low"

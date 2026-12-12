"""The `compliance_deadline` trigger fires, once per obligation (POST-A-204).

A workflow template can say "when a compliance obligation comes due, do this" (trigger type `compliance_deadline`, optionally with
`trigger_config.days_before`), and until now nothing ever fired it: `fire_trigger` had two callers, the minute tick for clock
schedules and a person pressing Run. The nightly sweep now fires it, after the obligations are generated and escalated, for every
open obligation of the firm that falls due within the widest window any of the firm's active deadline templates asks for.

ONCE PER OBLIGATION, WHATEVER THE NUMBER OF NIGHTS. The engine keys a run on the firm, the trigger, the client and the trigger's
data, and migration 481 makes a live run unique per firm, template and key. So the data handed over here names the obligation and
nothing that changes from night to night: the engine works out `days_remaining` itself AFTER it has taken the key, which is what
lets `days_before` be judged afresh each night without a new run each night. A run that failed or was cancelled releases its key,
so the next night tries again; one that ran keeps it, so the obligation's task is made exactly once.

WHAT IS READ: open obligations (not filed, not marked not required, not deleted) due from today to today plus the window, where the
window is the largest `days_before` among the firm's active deadline templates, or SEVEN days when none states one. An obligation
already overdue when a template is first switched on is not swept up: the trigger is about a deadline coming, and a firm switching
on a template does not ask for one run per old miss.
"""
from __future__ import annotations

from datetime import date, timedelta
from typing import Optional

from core import db_provider
from core.db_paging import fetch_all
from core.ist_clock import ist_today
from domain.practice.compliance_overdue import SETTLED

#: The window when no active deadline template states `days_before`.
DEFAULT_WINDOW_DAYS = 7
#: The widest window a template may ask for here: a year of obligations is not a deadline coming.
MAX_WINDOW_DAYS = 90


def window_days(templates: list[dict]) -> int:
    """The number of days ahead to read: the largest `days_before` among the templates (a whole number from 0), bounded by
    MAX_WINDOW_DAYS, or DEFAULT_WINDOW_DAYS where none states one."""
    stated = []
    for t in templates:
        raw = (t.get("trigger_config") or {}).get("days_before")
        try:
            n = int(raw)
        except (TypeError, ValueError):
            # a template whose days_before cannot be read asks for no window of its own; the others, or the default, decide
            continue
        if n >= 0:
            stated.append(min(n, MAX_WINDOW_DAYS))
    return max(stated) if stated else DEFAULT_WINDOW_DAYS


def trigger_data_for(row: dict) -> dict:
    """What the engine is handed for one obligation: the obligation and nothing that changes from night to night."""
    return {
        "obligation_id": row.get("id"),
        "compliance_type": row.get("compliance_type"),
        "obligation_type": row.get("obligation_type"),
        "period_label": row.get("period_label"),
        "due_date": str(row.get("due_date") or "")[:10] or None,
    }


def _open_obligations(firm_id: str, start: date, end: date) -> list[dict]:
    db = db_provider.service_db_or_none()
    if db is None:
        return []

    return fetch_all(
        lambda: db.table("compliance_records").select("id, client_id, compliance_type, obligation_type, period_label, due_date, status")
        .eq("firm_id", firm_id).is_("deleted_at", "null").not_.in_("status", list(SETTLED))
        .gte("due_date", start.isoformat()).lte("due_date", end.isoformat()),
        key="id", label="workflow_deadline_job.open_obligations")


def run_compliance_deadline_triggers_for_firm(firm_id: str, *, today: Optional[date] = None) -> dict:
    """Fire the deadline trigger for each open obligation in the window. Answers what it read and what it started."""
    from domain.workflow_engine_v2 import workflow_engine as engine
    from repositories.workflow_repository import workflow_repo
    templates = [t for t in workflow_repo.list_templates(firm_id=firm_id, trigger_type="compliance_deadline", is_active=True,
                                                          limit=200)
                 if t.get("trigger_type") == "compliance_deadline"]
    if not templates:
        return {"templates": 0, "obligations": 0, "started": 0, "already_run": 0}
    start = today or ist_today()
    days = window_days(templates)
    rows = _open_obligations(firm_id, start, start + timedelta(days=days))
    started = already = 0
    for row in rows:
        if not row.get("client_id"):
            continue
        for outcome in engine.fire_trigger(firm_id, "compliance_deadline", trigger_data_for(row), client_id=row["client_id"]):
            if (outcome or {}).get("status") == "duplicate_skipped":
                already += 1
            else:
                started += 1
    return {"templates": len(templates), "window_days": days, "obligations": len(rows), "started": started, "already_run": already}

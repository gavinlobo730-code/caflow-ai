"""An obligation worked as one staged task (POST-A-206, second slice). See `domain/practice/obligation_stages.py` for the design.

`work` makes the task that names the obligation (`tasks.compliance_record_id`), due on its due date and assigned to its preparer, with
the obligation type's stages as checklist items; a second press finds the same open task rather than making another. `after_tick`
is asked by the checklist's tick route: when every stage is ticked, the obligation moves to Ready For Review through the one door
that moves an obligation, if the person may move obligations and the lifecycle allows it, and the answer says what happened.
"""
from __future__ import annotations

import logging
import os
import uuid
from typing import Optional

from domain.practice import obligation_stages as stages
from services import obligation_stage_lists_service as lists

_logger = logging.getLogger("caflow.obligation_work")
_USE_MOCK = not os.environ.get("SUPABASE_URL")

#: The task source a compliance family maps to (migration 003's CHECK); any other family is 'Manual'.
_SOURCE = {"GST": "GST", "TDS": "TDS", "Income Tax": "Income Tax", "MCA": "MCA"}
#: A linked task in one of these is no longer open work.
_CLOSED = ("completed", "cancelled")


def linked_open_task(firm_id: str, record_id: str) -> Optional[dict]:
    """The open task that works this obligation, if there is one."""
    if _USE_MOCK:
        from repositories.task_repository import MOCK_TASKS
        return next((t for t in MOCK_TASKS if t.get("firm_id") == firm_id and t.get("compliance_record_id") == record_id
                     and not t.get("deleted_at") and t.get("status") not in _CLOSED), None)
    from core import db_provider
    rows = (db_provider.service_db().table("tasks")
            .select("id, title, status, assignee_id, due_date, client_id, compliance_record_id")
            .eq("firm_id", firm_id).eq("compliance_record_id", record_id).is_("deleted_at", "null")
            .not_.in_("status", list(_CLOSED)).limit(1).execute().data) or []
    return rows[0] if rows else None


def linked_open_tasks(firm_id: str, record_ids: list[str]) -> dict[str, dict]:
    """The open task working each of these obligations, by obligation id (one read)."""
    ids = [str(r) for r in record_ids if r]
    if not ids:
        return {}
    if _USE_MOCK:
        from repositories.task_repository import MOCK_TASKS
        return {t["compliance_record_id"]: t for t in MOCK_TASKS if t.get("firm_id") == firm_id
                and t.get("compliance_record_id") in ids and not t.get("deleted_at") and t.get("status") not in _CLOSED}
    from core import db_provider
    from core.db_paging import fetch_all
    db = db_provider.service_db()
    rows = fetch_all(lambda: db.table("tasks").select("id, title, status, assignee_id, compliance_record_id")
                     .eq("firm_id", firm_id).in_("compliance_record_id", ids).is_("deleted_at", "null")
                     .not_.in_("status", list(_CLOSED)),
                     key="id", label="obligation_work.linked_open_tasks")
    return {str(r["compliance_record_id"]): r for r in rows}


def work(current_user: dict, record: dict) -> dict:
    """The obligation's open task, made now with its stages if it has none. Answers {task, checklist, created}."""
    from repositories.task_extras_repository import task_extras_repo
    from repositories.task_repository import task_repo
    from domain import task_checklist as tc

    firm_id = current_user["firm_id"]
    existing = linked_open_task(firm_id, record["id"])
    if existing:
        events = task_extras_repo.get_events(existing["id"], firm_id=firm_id, event_types=tc.CHECKLIST_EVENTS)
        return {"task": existing, "checklist": tc.replay(events), "created": False}
    task = task_repo.create({
        "firm_id": firm_id,
        "client_id": record.get("client_id"),
        "title": stages.task_title(record),
        "description": "The work for this obligation, stage by stage. Ticking the last stage sends it for review.",
        "status": "todo",
        "priority": "medium",
        "due_date": str(record.get("due_date") or "")[:10] or None,
        "assignee_id": record.get("preparer_id") or record.get("assigned_to"),
        "compliance_record_id": record["id"],
        "source": _SOURCE.get(str(record.get("compliance_type") or ""), "Manual"),
        "completed_at": None,
    })
    actor = {"actor_id": current_user.get("id"), "actor_name": current_user.get("full_name") or current_user.get("email")}
    for title in stages.stages_for(record.get("obligation_type"), lists.read(firm_id)):
        task_extras_repo.log_event(task_id=task["id"], event_type=tc.ADDED, firm_id=firm_id, **actor,
                                   new_value={"item_id": str(uuid.uuid4()), "title": title})
    events = task_extras_repo.get_events(task["id"], firm_id=firm_id, event_types=tc.CHECKLIST_EVENTS)
    return {"task": task, "checklist": tc.replay(events), "created": True}


def after_tick(current_user: dict, task: dict, checklist: dict, ticked_done: bool) -> Optional[dict]:
    """When the last stage of an obligation's task is ticked, move the obligation to Ready For Review. Answers what happened, or
    None where the task works no obligation or the checklist is not finished."""
    record_id = task.get("compliance_record_id")
    if not record_id or not ticked_done or not stages.all_done(checklist):
        return None
    from core.permissions import can_user
    if not can_user(current_user, "compliance", "write"):
        return {"moved": False, "note": "Every stage is done. Someone who may move obligations sends it for review on Deadlines."}
    from core.exceptions import NotFoundError, ValidationError
    from services import compliance_obligation_service as obligations
    try:
        obligations.transition(current_user["firm_id"], record_id, stages.READY_FOR_REVIEW, actor=current_user)
    except ValidationError as exc:
        return {"moved": False, "note": f"Every stage is done, and the obligation stays where it is: {exc.message}"}
    except NotFoundError:
        return {"moved": False, "note": "Every stage is done; the obligation this task works was not found."}
    return {"moved": True, "note": "Every stage is done: the obligation is now Ready For Review."}

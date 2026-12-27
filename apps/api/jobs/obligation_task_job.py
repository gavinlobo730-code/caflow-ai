"""The task that works an obligation is made by itself, some days before the due date, where the firm asked for it (POST-A-206, third slice).

Until now the task was made by a press, so work nobody pressed for was on nobody's task list. A firm says, for a kind of obligation or for all of
them, how many days before the due date its task is made (`obligation_stage_lists`, migration 927). A firm that has said nothing is not read further.

WHAT IT MAKES A TASK FOR: an open obligation due from today to the kind's own number of days ahead, with a preparer who can open the client. An
obligation nobody is named on is left alone, because a task on nobody's list is what the listing already says; it is counted. An obligation overdue
when the firm switches this on is not swept up, as the deadline workflows do not (`workflow_deadline_job`).

ONCE. An obligation that has ever had a task is left alone, a finished or a deleted one included: a person who deleted the task meant it. The
practice's own payroll dates are left out, because no list of the firm's work carries them.

The preparer is told as if a person had assigned the task: the bell, and the mail where the firm's own mail is on.
"""
from __future__ import annotations

from datetime import date, timedelta
from typing import Optional

from core import db_provider
from core.brand import PRODUCT_NAME
from core.db_paging import fetch_all, fetch_all_in
from core.ist_clock import ist_today
from domain.practice import obligation_stages as stages
from domain.practice.compliance_overdue import SETTLED


def run_for_firm(firm_id: str, *, today: Optional[date] = None) -> dict:
    """Make the tasks that are due to be made. Answers what was read, made and left alone."""
    from services import obligation_stage_lists_service, obligation_work_service
    from services.compliance_obligation_service import _people_who_can_open
    from services.internal_client_service import is_internal_client
    from services.notification_service import NotificationService
    from repositories.user_repository import user_repo
    out = {"obligations": 0, "made": 0, "no_preparer": 0, "already_worked": 0, "preparer_cannot_open_the_client": 0}
    db = db_provider.service_db_or_none()
    own = obligation_stage_lists_service.read(firm_id)
    widest = max((r["make_task_days_before"] or 0 for r in own.values()), default=0)
    if db is None or not widest:
        return out
    start = today or ist_today()
    due = [r for r in fetch_all(
        lambda: db.table("compliance_records")
        .select("id, client_id, compliance_type, obligation_type, period_label, due_date, status, preparer_id, assigned_to")
        .eq("firm_id", firm_id).is_("deleted_at", "null").not_.in_("status", list(SETTLED))
        .gte("due_date", start.isoformat()).lte("due_date", (start + timedelta(days=widest)).isoformat()),
        key="id", label="obligation_task_job.open_obligations")
        if r.get("client_id") and _is_time(r, own, start) and not is_internal_client(r["client_id"], firm_id)]
    out["obligations"] = len(due)
    if not due:
        return out
    worked = {str(t["compliance_record_id"]) for t in fetch_all_in(
        lambda: db.table("tasks").select("id, compliance_record_id").eq("firm_id", firm_id), "compliance_record_id", [str(r["id"]) for r in due],
        label="obligation_task_job.tasks")}
    robot = {"firm_id": firm_id, "id": None, "full_name": PRODUCT_NAME}
    reach: dict = {}
    for record in due:
        preparer = record.get("preparer_id") or record.get("assigned_to")
        if str(record["id"]) in worked:
            out["already_worked"] += 1
        elif not preparer:
            out["no_preparer"] += 1
        elif preparer not in _people_who_can_open(firm_id, record["client_id"], {preparer}, reach):
            out["preparer_cannot_open_the_client"] += 1
        else:
            task = obligation_work_service.work(robot, record)["task"]
            out["made"] += 1
            person = user_repo.find_by_id(preparer, firm_id=firm_id)
            if person:
                NotificationService.notify_task_assigned(task, person, robot)
    return out


def _is_time(record: dict, own: dict, start: date) -> bool:
    days = stages.days_before(record.get("obligation_type"), own)
    return days is not None and str(record.get("due_date"))[:10] <= (start + timedelta(days=days)).isoformat()

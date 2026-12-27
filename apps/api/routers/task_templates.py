from fastapi import APIRouter, Depends, HTTPException
import uuid

from pydantic import BaseModel, field_validator
from typing import ClassVar, FrozenSet, Optional
from models.common import api_response
from core.permissions import rbac
from core.authz import assert_client_access
from services import named_row_ownership
from domain import task_checklist
from domain.practice import task_estimate
from repositories.task_template_repository import task_template_repo
from models.iso_date import OptionalIsoDate
from models.clearable import patch_dict
from core.observability import capture_soft_failure

router = APIRouter(prefix="/api/task-templates", tags=["task-templates"])


class TemplateCreate(BaseModel):
    name: str
    description: Optional[str] = None
    default_priority: str = "medium"
    estimated_hours: Optional[int] = None
    tags: list[str] = []
    default_assignee_role: Optional[str] = None
    #: The steps each task made from the template begins with (POST-A-199, migration 922).
    checklist: list[str] = []

    @field_validator("checklist")
    @classmethod
    def _steps_are_steps(cls, v: list[str]) -> list[str]:
        return task_checklist.template_lines(v)


class TemplateUpdate(BaseModel):
    """An edit of a firm's own task template. A field that is ABSENT is left as it is (POST-A-399): the three below may also be taken
    away, by sending them as null (or, for text, blank), because each is an optional default a new task copies and "none" is its own
    answer (no description, no estimate, no default role). The name and the priority are what every template carries and are only
    changed, and an empty tag list is already how the tags are cleared."""
    CLEARABLE: ClassVar[FrozenSet[str]] = frozenset({"description", "estimated_hours", "default_assignee_role"})
    name: Optional[str] = None
    description: Optional[str] = None
    default_priority: Optional[str] = None
    estimated_hours: Optional[int] = None
    tags: Optional[list[str]] = None
    default_assignee_role: Optional[str] = None
    checklist: Optional[list[str]] = None

    @field_validator("checklist")
    @classmethod
    def _steps_are_steps(cls, v: Optional[list[str]]) -> Optional[list[str]]:
        return None if v is None else task_checklist.template_lines(v)


class InstantiateRequest(BaseModel):
    client_id: str
    assignee_id: Optional[str] = None
    due_date: OptionalIsoDate = None
    title_override: Optional[str] = None


@router.get("")
def list_templates(current_user: dict = Depends(rbac("task", "read"))):
    firm_id = current_user.get("firm_id")
    templates = task_template_repo.find_all(firm_id=firm_id)
    return api_response(True, {"templates": templates, "total": len(templates)})


@router.get("/{template_id}")
def get_template(template_id: str, current_user: dict = Depends(rbac("task", "read"))):
    firm_id = current_user.get("firm_id")
    tpl = task_template_repo.find_by_id(template_id, firm_id=firm_id)
    if not tpl:
        raise HTTPException(status_code=404, detail="Template not found")
    return api_response(True, {"template": tpl})


@router.post("")
def create_template(body: TemplateCreate, current_user: dict = Depends(rbac("task", "write"))):
    firm_id = current_user.get("firm_id")
    tpl = task_template_repo.create({
        "firm_id": firm_id,
        "name": body.name,
        "description": body.description,
        "default_priority": body.default_priority,
        "estimated_hours": body.estimated_hours,
        "tags": body.tags,
        "default_assignee_role": body.default_assignee_role,
        "checklist": body.checklist,
    })
    return api_response(True, {"template": tpl})


@router.put("/{template_id}")
def update_template(template_id: str, body: TemplateUpdate, current_user: dict = Depends(rbac("task", "write"))):
    firm_id = current_user.get("firm_id")
    # find_by_id(firm_id=...) also allows reading shared system templates
    # (firm_id IS NULL), which must stay read-only for every firm — reject
    # here before the update is attempted, same guard delete_template uses.
    tpl = task_template_repo.find_by_id(template_id, firm_id=firm_id)
    if not tpl:
        raise HTTPException(status_code=404, detail="Template not found")
    if not tpl.get("firm_id"):
        raise HTTPException(status_code=403, detail="Cannot edit system templates")
    updates = patch_dict(body)
    updated = task_template_repo.update(template_id, updates, firm_id=firm_id)
    if not updated:
        raise HTTPException(status_code=404, detail="Template not found")
    return api_response(True, {"template": updated})


@router.delete("/{template_id}")
def delete_template(template_id: str, current_user: dict = Depends(rbac("task", "write"))):
    firm_id = current_user.get("firm_id")
    tpl = task_template_repo.find_by_id(template_id, firm_id=firm_id)
    if not tpl:
        raise HTTPException(status_code=404, detail="Template not found")
    if not tpl.get("firm_id"):
        raise HTTPException(status_code=403, detail="Cannot delete system templates")
    if not task_template_repo.delete(template_id, firm_id=firm_id):
        raise HTTPException(status_code=404, detail="Template not found")
    return api_response(True, {"deleted": True})


def _begin_the_checklist(current_user: dict, task_id: str, steps: list[str]) -> int:
    """Write the template's steps as the task's own checklist, in order, and say how many were written. The task then owns them: a later change to the
    template does not reach it, as with its hours. One that could not be written stops there and is reported, so the steps never stand out of order."""
    from repositories.task_extras_repository import task_extras_repo
    written = 0
    for step in steps:
        try:
            task_extras_repo.log_event(task_id=task_id, event_type=task_checklist.ADDED, firm_id=current_user["firm_id"], actor_id=current_user.get("id"),
                                       actor_name=current_user.get("full_name") or current_user.get("email"),
                                       new_value={"item_id": str(uuid.uuid4()), "title": step})
        except Exception as swallowed:
            capture_soft_failure(swallowed, operation="task_templates.checklist", firm_id=current_user["firm_id"], task_id=task_id)
            break
        written += 1
    return written


@router.post("/{template_id}/instantiate")
def instantiate_template(
    template_id: str,
    body: InstantiateRequest,
    current_user: dict = Depends(rbac("task", "write")),
):
    from datetime import datetime, timezone
    from repositories.task_extras_repository import task_extras_repo
    from core.supabase_client import get_supabase

    firm_id = current_user.get("firm_id")
    assert_client_access(current_user, body.client_id)

    tpl = task_template_repo.find_by_id(template_id, firm_id=firm_id)
    if not tpl:
        raise HTTPException(status_code=404, detail="Template not found")

    now = datetime.now(timezone.utc).isoformat()

    db = get_supabase()
    # The person named is a member of this firm (the insert below goes through the privileged client, so nothing else asks) and can
    # open the client the task is for (POST-A-451): the mail below names the client, and they do the work inside it.
    named_row_ownership.member_is_the_firms(db, firm_id, body.assignee_id)
    named_row_ownership.member_reaches_client(db, firm_id, body.assignee_id, body.client_id)
    task_data = {
        "firm_id": firm_id,
        "client_id": body.client_id,
        "title": body.title_override or tpl["name"],
        "description": tpl.get("description"),
        "status": "todo",
        "priority": tpl.get("default_priority", "medium"),
        "assigned_to": body.assignee_id,
        "assignee_id": body.assignee_id,
        "due_date": body.due_date,
        "completed_at": None,
        "created_at": now,
        "updated_at": now,
    }
    # The template says how long the work takes (whole hours); the task carries it
    # in minutes from the moment it is made, so the forecast reads this task's own
    # figure and a later edit to the template does not re-estimate it. A template
    # with no estimate adds no key at all — never a 0.
    estimate = task_estimate.minutes_from_hours(tpl.get("estimated_hours"))
    if estimate is not None:
        task_data["estimated_minutes"] = estimate
    result = db.table("tasks").insert(task_data).execute()
    if not result.data:
        raise HTTPException(status_code=500, detail="Failed to create task")

    task = result.data[0]

    # A task handed to somebody is an assignment however it was made, and the
    # other two doors (POST /api/tasks and PATCH) tell the assignee — in the app
    # and by mail (practice_management-03). This one told nobody. The assignee
    # is resolved through the firm-scoped repository, so a request cannot name
    # another firm's user and have a mail sent to them.
    if body.assignee_id:
        try:
            from repositories.user_repository import user_repo
            from services.notification_service import notification_service
            assignee = user_repo.find_by_id(body.assignee_id, firm_id=firm_id)
            if assignee:
                notification_service.notify_task_assigned(task, assignee, current_user)
        except Exception as exc:
            # The task was made; telling its assignee is best-effort, but a failure is reported.
            capture_soft_failure(exc, operation="task_templates.assigned_mail", firm_id=firm_id)

    if tpl.get("tags"):
        for tag in tpl["tags"]:
            try:
                task_extras_repo.add_tag(firm_id=firm_id, task_id=task["id"], tag=tag)
            except Exception as swallowed:
                capture_soft_failure(swallowed, operation="task_templates.tag", firm_id=firm_id, task_id=task["id"])

    try:
        task_extras_repo.log_event(
            task_id=task["id"],
            event_type="created",
            firm_id=firm_id,
            actor_id=current_user.get("id"),
            actor_name=current_user.get("full_name") or current_user.get("email"),
            new_value={"source": "template", "template_id": template_id, "template_name": tpl["name"]},
        )
    except Exception as swallowed:
        capture_soft_failure(swallowed, operation="task_templates.created_timeline", firm_id=firm_id, task_id=task["id"])

    steps = [str(s) for s in tpl.get("checklist") or []]
    return api_response(True, {"task": task, "checklist_steps": len(steps), "checklist_written": _begin_the_checklist(current_user, task["id"], steps)})

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from models.common import api_response
from core.authz import assert_client_access, effective_client_ids
from core.permissions import rbac
from repositories.task_extras_repository import task_extras_repo
from repositories.task_repository import task_repo
from core.observability import capture_soft_failure
from services.audit_service import audited

router = APIRouter(prefix="/api/tasks", tags=["task-extras"])


# ── Client-assignment scope (M2) ──────────────────────────────────────────────
# `core.authz` makes only the **Partner** firm-wide (`_FIRMWIDE_ROLES`); a
# Manager, Executive or Reviewer sees only the clients in
# `user_client_assignments`. This router did not import core.authz at all.
#
# `tasks.client_id` is NOT NULL, and every handler here ALREADY loads its task
# firm-scoped and 404s when it is missing — so the client is in hand and the
# guard costs no extra query. `task_tags`, `task_dependencies` and
# `task_timeline_events` carry no client of their own (task_dependencies has no
# firm_id either); they are all reached through that task.

def _assert_task_scope(current_user: dict, task: dict) -> None:
    """Check the client of a task the caller has already loaded.

    Takes the ROW, not an id, because every caller has one by this point.
    Re-fetching would be a second query for an answer already on the desk.
    """
    # "Task not found" is what a missing task answers at every door of this file: the default "Not found" for a task of a client the caller
    # is not assigned told them which ids exist (POST-A-353).
    assert_client_access(current_user, task.get("client_id"), detail="Task not found")


# ── Tags ─────────────────────────────────────────────────────────────────────

class AddTagBody(BaseModel):
    tag: str


@router.get("/{task_id}/tags")
def get_tags(task_id: str, current_user: dict = Depends(rbac("task", "read"))):
    task = task_repo.find_by_id(task_id, firm_id=current_user.get("firm_id"))
    if not task:
        raise HTTPException(status_code=404, detail="Task not found")
    _assert_task_scope(current_user, task)
    tags = task_extras_repo.get_tags(task_id, firm_id=current_user["firm_id"])
    return api_response(True, {"tags": tags})


@router.post("/{task_id}/tags")
def add_tag(task_id: str, body: AddTagBody, current_user: dict = Depends(rbac("task", "write"))):
    firm_id = current_user.get("firm_id")
    task = task_repo.find_by_id(task_id, firm_id=firm_id)
    if not task:
        raise HTTPException(status_code=404, detail="Task not found")
    _assert_task_scope(current_user, task)
    tag = task_extras_repo.add_tag(firm_id=firm_id, task_id=task_id, tag=body.tag)
    try:
        task_extras_repo.log_event(
            task_id=task_id,
            event_type="tagged",
            firm_id=firm_id,
            actor_id=current_user.get("id"),
            actor_name=current_user.get("full_name") or current_user.get("email"),
            new_value={"tag": body.tag},
        )
    except Exception as swallowed:
        capture_soft_failure(swallowed, operation="task_extras.tag_timeline", firm_id=firm_id, task_id=task_id)
    return api_response(True, {"tag": tag})


@router.delete("/{task_id}/tags/{tag}")
def remove_tag(task_id: str, tag: str, current_user: dict = Depends(rbac("task", "write"))):
    task = task_repo.find_by_id(task_id, firm_id=current_user.get("firm_id"))
    if not task:
        raise HTTPException(status_code=404, detail="Task not found")
    _assert_task_scope(current_user, task)
    task_extras_repo.remove_tag(task_id, tag, firm_id=current_user.get("firm_id"))
    return api_response(True, {"removed": True})


# ── Dependencies ──────────────────────────────────────────────────────────────

class AddDependencyBody(BaseModel):
    depends_on_task_id: str


@router.get("/{task_id}/dependencies")
def get_dependencies(task_id: str, current_user: dict = Depends(rbac("task", "read"))):
    task = task_repo.find_by_id(task_id, firm_id=current_user.get("firm_id"))
    if not task:
        raise HTTPException(status_code=404, detail="Task not found")
    _assert_task_scope(current_user, task)
    deps = task_extras_repo.get_dependencies(task_id, firm_id=current_user["firm_id"])
    return api_response(True, {"dependencies": deps})


@router.post("/{task_id}/dependencies")
def add_dependency(task_id: str, body: AddDependencyBody, current_user: dict = Depends(rbac("task", "write"))):
    firm_id = current_user.get("firm_id")
    if task_id == body.depends_on_task_id:
        raise HTTPException(status_code=400, detail="A task cannot depend on itself")
    task = task_repo.find_by_id(task_id, firm_id=firm_id)
    if not task:
        raise HTTPException(status_code=404, detail="Task not found")
    _assert_task_scope(current_user, task)
    dep_task = task_repo.find_by_id(body.depends_on_task_id, firm_id=firm_id)
    if not dep_task:
        raise HTTPException(status_code=404, detail="Dependency task not found")
    # The dependency's own client too: the response and the timeline event echo
    # dep_task["title"], so linking to another client's task discloses it.
    # The same words as a missing task: "Dependency task not found" for one that does not exist and "Not found" for one in a client the caller
    # cannot reach told them which ids exist (POST-A-353).
    assert_client_access(current_user, dep_task.get("client_id"), detail="Dependency task not found")
    try:
        dep = task_extras_repo.add_dependency(task_id, body.depends_on_task_id, firm_id=firm_id)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    try:
        task_extras_repo.log_event(
            task_id=task_id,
            event_type="dependency_added",
            firm_id=current_user.get("firm_id"),
            actor_id=current_user.get("id"),
            actor_name=current_user.get("full_name") or current_user.get("email"),
            new_value={"depends_on": body.depends_on_task_id, "depends_on_title": dep_task.get("title")},
        )
    except Exception as swallowed:
        capture_soft_failure(swallowed, operation="task_extras.dependency_timeline", firm_id=current_user.get("firm_id"), task_id=task_id)
    return api_response(True, {"dependency": dep})


@router.delete("/{task_id}/dependencies/{dependency_id}")
@audited("task", "remove_dependency")
def remove_dependency(task_id: str, dependency_id: str, current_user: dict = Depends(rbac("task", "write"))):
    task = task_repo.find_by_id(task_id, firm_id=current_user.get("firm_id"))
    if not task:
        raise HTTPException(status_code=404, detail="Task not found")
    _assert_task_scope(current_user, task)
    task_extras_repo.remove_dependency(task_id, dependency_id, firm_id=current_user.get("firm_id"))
    return api_response(True, {"removed": True})


# ── Timeline ──────────────────────────────────────────────────────────────────

@router.get("/{task_id}/timeline")
def get_timeline(task_id: str, current_user: dict = Depends(rbac("task", "read"))):
    task = task_repo.find_by_id(task_id, firm_id=current_user.get("firm_id"))
    if not task:
        raise HTTPException(status_code=404, detail="Task not found")
    _assert_task_scope(current_user, task)
    events = task_extras_repo.get_timeline(task_id, firm_id=current_user["firm_id"])
    return api_response(True, {"events": events, "total": len(events)})


# ── Checklist and comments (POST-A-199) ───────────────────────────────────────
# Both are events on the task's own timeline, replayed by domain/task_checklist.py, which says why there are no tables of their
# own. Reading follows the timeline's own rule (task:read, the caller's assignment); writing a checklist item or ticking one is
# task:write; a comment is task:read, because a reviewer who may not edit a task is exactly who leaves a note on it.

class ChecklistItemIn(BaseModel):
    title: str


class ChecklistTickIn(BaseModel):
    done: bool


class CommentIn(BaseModel):
    body: str
    #: Internal ids of the members this comment mentions, each asked to be a member of the firm who can open the task's client.
    mentions: list[str] = []


def _task_or_404(task_id: str, current_user: dict) -> dict:
    """The task by id within the caller's firm; each route then asks its client itself (`_assert_task_scope`)."""
    task = task_repo.find_by_id(task_id, firm_id=current_user.get("firm_id"))
    if not task:
        raise HTTPException(status_code=404, detail="Task not found")
    return task


def _checklist(task_id: str, firm_id: str) -> dict:
    from domain import task_checklist as tc
    return tc.replay(task_extras_repo.get_events(task_id, firm_id=firm_id, event_types=tc.CHECKLIST_EVENTS))


def _actor(current_user: dict) -> dict:
    return {"actor_id": current_user.get("id"), "actor_name": current_user.get("full_name") or current_user.get("email")}


@router.get("/{task_id}/checklist")
def get_checklist(task_id: str, current_user: dict = Depends(rbac("task", "read"))):
    _assert_task_scope(current_user, _task_or_404(task_id, current_user))
    return api_response(True, _checklist(task_id, current_user["firm_id"]))


@router.post("/{task_id}/checklist")
@audited("task", "add_checklist_item")
def add_checklist_item(task_id: str, body: ChecklistItemIn, current_user: dict = Depends(rbac("task", "write"))):
    import uuid
    from domain import task_checklist as tc
    _assert_task_scope(current_user, _task_or_404(task_id, current_user))
    problem = tc.item_problem(body.title)
    if problem:
        raise HTTPException(status_code=422, detail=problem)
    task_extras_repo.log_event(task_id=task_id, event_type=tc.ADDED, firm_id=current_user["firm_id"], **_actor(current_user),
                               new_value={"item_id": str(uuid.uuid4()), "title": body.title.strip()})
    return api_response(True, _checklist(task_id, current_user["firm_id"]))


@router.patch("/{task_id}/checklist/{item_id}")
@audited("task", "tick_checklist_item")
def tick_checklist_item(task_id: str, item_id: str, body: ChecklistTickIn,
                        current_user: dict = Depends(rbac("task", "write"))):
    from domain import task_checklist as tc
    task = _task_or_404(task_id, current_user)
    _assert_task_scope(current_user, task)
    current = _checklist(task_id, current_user["firm_id"])
    if not any(i["item_id"] == item_id for i in current["items"]):
        raise HTTPException(status_code=404, detail="That checklist item is not on this task.")
    task_extras_repo.log_event(task_id=task_id, event_type=tc.TICKED, firm_id=current_user["firm_id"], **_actor(current_user),
                               new_value={"item_id": item_id, "done": body.done})
    after = _checklist(task_id, current_user["firm_id"])
    # A task that works an obligation sends it for review when its last stage is ticked (POST-A-206).
    from services import obligation_work_service
    moved = obligation_work_service.after_tick(current_user, task, after, body.done)
    return api_response(True, {**after, **({"obligation": moved} if moved else {})})


@router.delete("/{task_id}/checklist/{item_id}")
@audited("task", "remove_checklist_item")
def remove_checklist_item(task_id: str, item_id: str, current_user: dict = Depends(rbac("task", "write"))):
    from domain import task_checklist as tc
    _assert_task_scope(current_user, _task_or_404(task_id, current_user))
    current = _checklist(task_id, current_user["firm_id"])
    if not any(i["item_id"] == item_id for i in current["items"]):
        raise HTTPException(status_code=404, detail="That checklist item is not on this task.")
    task_extras_repo.log_event(task_id=task_id, event_type=tc.REMOVED, firm_id=current_user["firm_id"], **_actor(current_user),
                               new_value={"item_id": item_id})
    return api_response(True, _checklist(task_id, current_user["firm_id"]))


@router.get("/{task_id}/comments")
def get_comments(task_id: str, current_user: dict = Depends(rbac("task", "read"))):
    from domain import task_checklist as tc
    _assert_task_scope(current_user, _task_or_404(task_id, current_user))
    rows = tc.comments(task_extras_repo.get_events(task_id, firm_id=current_user["firm_id"], event_types=(tc.COMMENT,)))
    return api_response(True, {"comments": rows, "total": len(rows)})


@router.post("/{task_id}/comments")
@audited("task", "add_comment")
def add_comment(task_id: str, body: CommentIn, current_user: dict = Depends(rbac("task", "read"))):
    from core import db_provider
    from domain import task_checklist as tc
    from services import named_row_ownership
    task = _task_or_404(task_id, current_user)
    _assert_task_scope(current_user, task)
    problem = tc.comment_problem(body.body)
    if problem:
        raise HTTPException(status_code=422, detail=problem)
    firm_id = current_user["firm_id"]
    db = db_provider.service_db_or_none()
    mentioned = list(dict.fromkeys(m for m in body.mentions if m))
    for member_id in mentioned:
        # A REQUEST THAT NAMES A PERSON ASKS WHETHER THEY ARE A MEMBER OF THE CALLER'S FIRM, and whether they can open the client the
        # task is about: a mention tells them something about that client.
        named_row_ownership.member_is_the_firms(db, firm_id, member_id)
        if task.get("client_id"):
            named_row_ownership.member_reaches_client(db, firm_id, member_id, task.get("client_id"))
    event = task_extras_repo.log_event(task_id=task_id, event_type=tc.COMMENT, firm_id=firm_id, **_actor(current_user),
                                       new_value={"body": body.body.strip(), "mentions": mentioned})
    from services.notification_service import notification_service
    for member_id in mentioned:
        if member_id != current_user.get("id"):
            notification_service.notify_mentioned(task, member_id, current_user, body.body.strip())
    return api_response(True, {"comment": tc.comments([event])[0] if event else None})


# ── Firm-wide tag list ────────────────────────────────────────────────────────

@router.get("/tags/all")
def list_firm_tags(current_user: dict = Depends(rbac("task", "read"))):
    firm_id = current_user.get("firm_id")
    # A tag is free text somebody typed on a client's task —
    # "acme-gst-migration" names a client as surely as a client_id does — so an
    # autocomplete list is not a reason to hand out labels from books the caller
    # cannot open. effective_client_ids returns None for a firm-wide role, which
    # takes the single-query path this always had.
    tags = task_extras_repo.get_firm_tags(
        firm_id, allowed_client_ids=effective_client_ids(current_user))
    return api_response(True, {"tags": tags})

"""The person's own open tasks for the general AI (POST-A-677), read once here for the chat and for the list beside it.

`domain.ai.my_tasks.TaskBrief` does the arithmetic of the list and the tokens; this module reads what it needs: the tasks
assigned to the caller (`tasks.assigned_to` is a key to `users.id`, the internal id), narrowed to the clients the caller may
open, and those clients' names, so a name can be matched and never sent. A read that fails is said, never an empty list:
"you have no tasks" and "the tasks could not be read" are different answers.
"""
from __future__ import annotations

from typing import Optional

from core.authz import effective_client_ids
from core.ist_clock import ist_today
from core.observability import capture_soft_failure
from domain.ai.my_tasks import TaskBrief
from services.task_service import VALID_TRANSITIONS

#: The status moves the Tasks screen allows, handed to the chat so a proposal is checked against the same rule.
TASK_MOVES = VALID_TRANSITIONS


def brief_for(current_user: dict, scope) -> tuple[Optional[TaskBrief], Optional[str]]:
    """(the brief, None), or (None, the sentence saying why the tasks could not be read). `scope` is the route's own narrowing
    to the clients the caller may open (`core.authz.filter_by_client`), handed in so the route that serves the list is seen to
    apply it."""
    from repositories.client_repository import client_repo
    from repositories.task_repository import task_repo

    firm_id = current_user.get("firm_id")
    user_id = current_user.get("id")
    if not user_id:
        return None, "Your tasks could not be read: this sign-in has no member record."
    try:
        tasks = scope(current_user, task_repo.find_all(firm_id=firm_id, assigned_to=str(user_id),
                                                       exclude_statuses=["completed"]))
        allowed = effective_client_ids(current_user)
        clients = [c for c in (client_repo.find_all(firm_id=firm_id) or [])
                   if allowed is None or str(c.get("id")) in allowed]
    except Exception as swallowed:                                   # noqa: BLE001
        capture_soft_failure(swallowed, operation="my_tasks.brief_for", firm_id=firm_id)
        return None, "Your tasks could not be read just now, so the AI was not given them."
    return TaskBrief(tasks, clients, ist_today()), None

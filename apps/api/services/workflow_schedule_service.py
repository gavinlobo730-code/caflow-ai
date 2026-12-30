"""A workflow that starts on the days a firm chose, once for each of the clients it chose (POST-A-204).

THE DAYS AND THE CLIENTS ARE THE WORKFLOW'S OWN (`workflow_templates.trigger_config`: every, day or weekday, hour, clients), checked when it is saved, and the
`workflow_schedules` row is kept in step with it: it holds only when the next occurrence is. So a workflow is changed in one place, a paused one does not run
(the engine asks), and there is no second screen of schedules that can disagree with the list of workflows.

EACH OCCURRENCE STARTS ONCE PER CLIENT. The run is keyed on the schedule, the time it was due and the client, so a tick that died half way through a firm's
clients starts the rest and none twice. "All clients" is asked for on the day, so a client added later is in it; an archived or deleted client, the firm's
own practice, and one that is not the firm's are not.
"""
from __future__ import annotations

from typing import Any, Optional

from core.observability import capture_soft_failure
from domain.workflow import vocabulary
from repositories.client_repository import client_repo
from repositories.workflow_repository import workflow_repo
from services import workflow_actions, workflow_ai_steps  # noqa: F401 — registers the steps and checks a run may reach


def keep(firm_id: str, template: dict, user_id: Optional[str]) -> None:
    """Put the schedule row in step with a workflow just saved: made or moved where it runs on days, taken away where it no longer does."""
    if template.get("trigger_type") == "scheduled":
        workflow_repo.set_schedule(firm_id, template["id"], str(template.get("name") or "Workflow"), vocabulary.cron_of(template.get("trigger_config") or {}), user_id)
    else:
        workflow_repo.remove_schedules_of(firm_id, template["id"])


def _clients(firm_id: str, chosen: Any) -> list[str]:
    now = [str(c["id"]) for c in client_repo.find_all(firm_id=firm_id)]
    return now if chosen == "all" else [c for c in now if c in set(chosen or [])]


def fire(schedule: dict, engine: Any) -> int:
    """Start the schedule's workflow for each of its clients (or once, for one made before a schedule named clients). How many runs were started."""
    firm_id, template_id = schedule["firm_id"], schedule.get("template_id")
    template = workflow_repo.get_template(firm_id, template_id) or {}
    if not template.get("is_active"):
        return 0
    chosen = (template.get("trigger_config") or {}).get("clients")
    occurrence = {"schedule_id": schedule["id"], "schedule_name": schedule.get("name"), "due_at": schedule.get("next_run_at")}
    started = 0
    for client_id in (_clients(firm_id, chosen) if chosen else [None]):
        try:
            started += len(engine.fire_trigger(firm_id=firm_id, trigger_type="scheduled", trigger_data={**occurrence, "client_id": client_id}, client_id=client_id,
                                               template_id=template_id))
        except Exception as failed:                               # noqa: BLE001 — one client's run never stops the next client's
            if not client_id:
                raise
            capture_soft_failure(failed, operation="workflow_schedule.fire", firm_id=firm_id, schedule_id=schedule["id"])
    return started

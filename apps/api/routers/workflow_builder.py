"""
Phase 10 — Workflow Builder API.
Endpoints for managing workflow templates, instances, approvals, schedules, analytics.
"""
from fastapi import APIRouter, Depends, HTTPException, Query
from typing import Annotated, Optional
from models.common import api_response
from models.workflow import (
    WorkflowTemplateIn, WorkflowTemplateUpdate,
    WorkflowScheduleIn, ApprovalResponseIn,
)
from core.authz import assert_client_access, effective_client_ids, filter_by_client
from core.list_window import probe, split
from core.db_errors import error_code
from core.permissions import can_user, rbac
from domain.workflow import ai_steps, vocabulary
from repositories.workflow_repository import IN_FLIGHT_STATUSES
from services import workflow_actions, workflow_ai_steps, workflow_schedule_service  # noqa: F401 — the first registers the steps and checks a run may reach

router = APIRouter(prefix="/api/workflows", tags=["Workflows Phase 10"])

#: What a manual start can answer that is not a run it created.
NOT_A_NEW_RUN = ("duplicate_skipped", "not_started")


def _runs(count: int) -> str:
    return f"{count} run" if count == 1 else f"{count} runs"


def _cannot_delete(ran: Optional[int]) -> str:
    history = _runs(ran) if ran else "runs"
    return (f"This workflow has {history} on record, and deleting it would erase that "
            "history. Pause it instead: a paused workflow does not start by itself.")


def _repo():
    from repositories.workflow_repository import workflow_repo
    return workflow_repo


def _engine():
    from domain.workflow_engine_v2 import workflow_engine
    return workflow_engine


# ── Client-assignment scope (M2) ──────────────────────────────────────────────
# `core.authz` makes only the **Partner** firm-wide (`_FIRMWIDE_ROLES`); a
# Manager, Executive or Reviewer sees only the clients in
# `user_client_assignments`. This router did not import core.authz at all.
#
# WHICH OF THESE RESOURCES IS CLIENT DATA — the interesting part of this router
#   * `workflow_instances` has a `client_id` (nullable: a workflow can be a
#     firm-level sweep with no client). Guarded directly.
#   * `workflow_executions`, `workflow_failures` and `workflow_approvals` have a
#     `firm_id` and **no client_id of their own** — but each has a NOT NULL
#     `instance_id`, and that instance may name a client. They are client data
#     stored in a table with no client column, so scoping by "does this table
#     have a client_id" would have declared all three firm-level and moved on.
#     They are scoped THROUGH the parent instance instead.
#   * `workflow_templates` and `workflow_schedules` have a `firm_id` and nothing
#     else — they are firm property, the definitions rather than the runs. Not
#     guarded, and listed in EXEMPT in tests/test_router_client_scope.py with
#     that reason.

def _assert_instance_scope(current_user: dict, instance_id: str) -> Optional[str]:
    """404 unless the caller may act on this workflow instance's client.

    404 rather than 403, and the same 404 as "no such instance" — otherwise the
    status code becomes an oracle for which instance ids are real.
    """
    instance = _repo().get_instance(current_user["firm_id"], instance_id)
    if not instance:
        raise HTTPException(404, "Workflow instance not found")
    # A NULL client_id is a firm-level run, which assert_client_access(user,
    # None) correctly lets through — not something to 404.
    assert_client_access(current_user, instance.get("client_id"), detail="Workflow instance not found")
    return instance.get("client_id")


def _scope_by_instance(current_user: dict, rows: list, key: str = "instance_id") -> list:
    """Narrow child rows (executions / failures / approvals) by their parent's
    client, in ONE lookup for the whole page rather than one per row.

    A row whose parent has vanished is dropped: it cannot be shown to belong to
    a client the caller may see, and keeping it would be the permissive reading
    of an unanswerable question.
    """
    owners = _repo().client_ids_for_instances(
        current_user["firm_id"], [r.get(key) for r in rows])
    stamped = [dict(r, client_id=owners.get(r.get(key))) for r in rows
               if r.get(key) in owners]
    return filter_by_client(current_user, stamped)


# ── Templates ──────────────────────────────────────────────────────────────────

@router.get("/templates")
def list_templates(
    category: Optional[str] = None,
    trigger_type: Optional[str] = None,
    is_active: Optional[bool] = None,
    search: Optional[str] = None,
    include_archived: bool = False,
    limit: int = Query(50, le=200),
    offset: int = 0,
    current_user: dict = Depends(rbac("task", "read")),
):
    firm_id = current_user["firm_id"]
    templates = _repo().list_templates(firm_id, category=category, trigger_type=trigger_type,
                                        is_active=is_active, search=search, limit=limit, offset=offset,
                                        include_archived=include_archived)
    return api_response(True, {"templates": templates, "total": len(templates)})


# ── The builder: what it may offer, the six starters, archive ─────────────────

def _sees_every_client(current_user: dict) -> bool:
    return effective_client_ids(current_user) is None


@router.get("/builder-options")
def builder_options(current_user: dict = Depends(rbac("task", "read"))):
    """What the workflow builder offers (POST-A-200): the triggers that fire, the steps the engine carries out, and which of
    the six CA starter workflows the firm has installed. The screen draws its choices from this answer, so it never offers
    a trigger nothing fires or a step that would be skipped."""
    from services import workflow_starters as starters
    have = {row.get("starter_key"): row for row in _repo().starter_rows(current_user["firm_id"])}
    return api_response(True, {
        "triggers": [{"key": key, "label": label} for key, label in starters.LIVE_TRIGGERS.items()],
        "step_kinds": [{"key": key, "label": label} for key, label in starters.STEP_KINDS if _may_use(current_user, key)],
        "checks": [{"key": key, "label": label, "triggers": list(only) if only else None} for key, (label, only) in vocabulary.CHECKS.items()],
        "every": [{"key": key, "label": label} for key, label in vocabulary.EVERY.items()],
        "ai": {"read_as": [{"key": k, "label": v} for k, v in ai_steps.READ_AS.items()], "summary_of": [{"key": k, "label": v} for k, v in ai_steps.SUMMARY_OF.items()],
               "purposes": [{"key": k, "label": v} for k, v in ai_steps.PURPOSES.items()], "document_triggers": list(ai_steps.DOCUMENT_TRIGGERS),
               "words": [{"word": word, "made_by": action} for word, action in ai_steps.WORDS_OF.items()]},
        "filled_in": [{"word": word, "deadline_only": deadline_only} for word, deadline_only in vocabulary.FILLED_IN.items()],
        "may_choose_all_clients": _sees_every_client(current_user),
        "starter_days_before": starters.STARTER_DAYS_BEFORE,
        "deadline_kinds": [{"key": key, "label": label} for key, label in starters.DEADLINE_KINDS.items()],
        "starters": [
            {"starter_key": s.key, "name": starters.template_row(s)["name"], "description": s.description,
             "installed": s.key in have, "template_id": (have.get(s.key) or {}).get("id"),
             "archived": bool((have.get(s.key) or {}).get("archived_at"))}
            for s in starters.STARTERS
        ],
    })


@router.post("/starters/install")
def install_starters(current_user: dict = Depends(rbac("task", "write"))):
    """Install the CA starter workflows the firm does not have yet, PAUSED: nothing starts until somebody switches one on.
    A second press installs nothing (each starter is held once per firm, migration 481)."""
    from services import workflow_starters as starters
    installed = starters.install(current_user["firm_id"], current_user.get("auth_user_id"))
    return api_response(True, {"installed": len(installed),
                               "names": [t.get("name") for t in installed]})


def _set_archived(current_user: dict, template_id: str, archived: bool) -> dict:
    firm_id = current_user["firm_id"]
    template = _repo().get_template(firm_id, template_id)
    if not template or template.get("firm_id") != firm_id:
        raise HTTPException(404, "Workflow template not found")
    if archived:
        in_flight = _repo().count_instances(firm_id, template_id, IN_FLIGHT_STATUSES)
        if in_flight:
            raise HTTPException(
                409,
                f"This workflow has {_runs(in_flight)} still in progress. Cancel those runs or let them finish, "
                "then archive it.",
            )
    updated = _repo().set_archived(firm_id, template_id, archived, current_user.get("auth_user_id"))
    if not updated:
        raise HTTPException(404, "Workflow template not found")
    return updated


@router.post("/templates/{template_id}/archive")
def archive_template(template_id: str, current_user: dict = Depends(rbac("task", "write"))):
    """Archive a workflow: hidden from the list, paused, never started, and every run kept on record (which a delete of a
    workflow that has run cannot do)."""
    updated = _set_archived(current_user, template_id, True)
    return api_response(True, {"template_id": template_id, "archived_at": updated.get("archived_at"),
                               "is_active": updated.get("is_active")})


@router.post("/templates/{template_id}/restore")
def restore_template(template_id: str, current_user: dict = Depends(rbac("task", "write"))):
    """Bring an archived workflow back to the list, still paused."""
    updated = _set_archived(current_user, template_id, False)
    return api_response(True, {"template_id": template_id, "archived_at": updated.get("archived_at"),
                               "is_active": updated.get("is_active")})


#: What a step that reaches the client asks beyond `task:write`: the pair the same act asks where a person does it by hand (a document request), and, for a mail
#: that goes by itself in the firm's name, the pair the firm's own reminder rule asks.
#: An AI step (POST-A-051) asks what the same work asks by hand: writing to the client, or keeping a client's documents.
_STEP_ASKS = {"request_document": ("portal", "write"), "email_client": ("firm", "admin"), "ai_client_message": ("portal", "write"),
              "ai_read_document": ("document", "write"), "ai_summary": ("document", "write")}


def _may_use(current_user: dict, kind: str) -> bool:
    if kind in ai_steps.READS_THE_CLIENT and not workflow_ai_steps.may_read_clients(current_user["firm_id"]):
        return False
    return kind not in _STEP_ASKS or can_user(current_user, *_STEP_ASKS[kind])


def _refuse_what_cannot_be_saved(current_user: dict, template: dict) -> None:
    """A workflow that would not run as it reads, or that this person may not set up, is refused in words before anything is stored."""
    steps = template.get("steps") or []
    problem = vocabulary.problem_with(str(template.get("trigger_type") or ""), template.get("trigger_config"), steps)
    if problem:
        raise HTTPException(422, problem)
    used = vocabulary.actions_in(steps)
    if used & set(ai_steps.READS_THE_CLIENT) and not workflow_ai_steps.may_read_clients(current_user["firm_id"]):
        raise HTTPException(422, "The AI does not read clients' documents or messages for your firm, so a step that needs it cannot be saved. Leave that step out.")
    if not all(_may_use(current_user, kind) for kind in used - {"email_client", "request_document"}):
        raise HTTPException(403, "A step of this workflow uses the AI for work you do not have permission to do yourself. Leave that step out, or ask someone who may to save it.")
    if not all(_may_use(current_user, kind) for kind in vocabulary.writes_to_the_client(steps)):
        raise HTTPException(403, "A step of this workflow writes to the client by itself, which needs a permission you do not have. Leave that step out, or ask "
                                 "someone who may change the practice's settings to save it.")
    chosen, mine = (template.get("trigger_config") or {}).get("clients"), effective_client_ids(current_user)
    if template.get("trigger_type") == "scheduled" and mine is not None and (chosen == "all" or not set(chosen or []) <= set(mine)):
        raise HTTPException(403, "Choose only clients you work on: this workflow would start for others too.")


@router.post("/templates")
def create_template(
    payload: WorkflowTemplateIn,
    current_user: dict = Depends(rbac("task", "write")),
):
    firm_id = current_user["firm_id"]
    user_id = current_user.get("auth_user_id")
    data = payload.model_dump()
    _refuse_what_cannot_be_saved(current_user, data)
    template = _repo().create_template(firm_id, data, user_id)
    workflow_schedule_service.keep(firm_id, template, user_id)
    return api_response(True, template)


@router.get("/templates/{template_id}")
def get_template(
    template_id: str,
    current_user: dict = Depends(rbac("task", "read")),
):
    firm_id = current_user["firm_id"]
    template = _repo().get_template(firm_id, template_id)
    if not template:
        raise HTTPException(404, "Workflow template not found")
    return api_response(True, template)


@router.patch("/templates/{template_id}")
def update_template(
    template_id: str,
    payload: WorkflowTemplateUpdate,
    current_user: dict = Depends(rbac("task", "write")),
):
    firm_id = current_user["firm_id"]
    user_id = current_user.get("auth_user_id")
    data = payload.model_dump(exclude_none=True)
    existing = _repo().get_template(firm_id, template_id)
    if not existing:
        raise HTTPException(404, "Workflow template not found")
    if {"steps", "trigger_type", "trigger_config"} & set(data) or data.get("is_active"):
        _refuse_what_cannot_be_saved(current_user, {**existing, **data})
    if "steps" in data:
        # Replacing the steps replaces their ids. A run that is working, or
        # waiting on a person, holds the id of the step it is at, so it would be
        # left pointing at a step that no longer exists. Renaming the workflow,
        # changing its trigger or pausing it (no `steps` in the request) never
        # reaches this: those do not touch a run.
        in_flight = _repo().count_instances(firm_id, template_id, IN_FLIGHT_STATUSES)
        if in_flight:
            raise HTTPException(
                409,
                f"This workflow has {_runs(in_flight)} still in progress, so its steps "
                "cannot be changed under them. Cancel those runs or let them finish, "
                "then save the steps again.",
            )
    updated = _repo().update_template(firm_id, template_id, data, user_id)
    if not updated:
        raise HTTPException(404, "Workflow template not found")
    if {"trigger_type", "trigger_config", "name"} & set(data):
        workflow_schedule_service.keep(firm_id, updated, user_id)
    return api_response(True, updated)


@router.post("/templates/{template_id}/duplicate")
def duplicate_template(template_id: str, current_user: dict = Depends(rbac("task", "write"))):
    """A copy of a workflow, paused, to change into another (POST-A-200)."""
    from services import workflow_starters as starters
    template = _repo().get_template(current_user["firm_id"], template_id)
    if not template:
        raise HTTPException(404, "Workflow template not found")
    copy = starters.duplicate(current_user["firm_id"], template, current_user.get("auth_user_id"))
    workflow_schedule_service.keep(current_user["firm_id"], copy, current_user.get("auth_user_id"))
    return api_response(True, copy)


@router.delete("/templates/{template_id}")
def delete_template(
    template_id: str,
    current_user: dict = Depends(rbac("task", "delete")),
):
    firm_id = current_user["firm_id"]
    # Every run of a workflow points at it, and the database refuses to delete a
    # template that runs point at. That refusal used to surface as a 500 for any
    # workflow that had ever run; the answer is a 409 that says why and what to
    # do instead. The count is the check (a template with no runs is deleted as
    # before); the 23503 below is the same refusal arriving from a run that
    # started between the count and the delete.
    ran = _repo().count_instances(firm_id, template_id)
    if ran:
        raise HTTPException(409, _cannot_delete(ran))
    try:
        deleted = _repo().delete_template(firm_id, template_id)
    except Exception as exc:
        if error_code(exc) == "23503":
            raise HTTPException(409, _cannot_delete(None)) from exc
        raise
    if not deleted:
        raise HTTPException(404, "Workflow template not found")
    return api_response(True, {"deleted": True, "template_id": template_id})


@router.post("/templates/{template_id}/toggle")
def toggle_template(
    template_id: str,
    current_user: dict = Depends(rbac("task", "write")),
):
    firm_id = current_user["firm_id"]
    template = _repo().get_template(firm_id, template_id)
    if not template:
        raise HTTPException(404, "Workflow template not found")
    if template.get("archived_at") and not template["is_active"]:
        raise HTTPException(409, "This workflow is archived. Restore it before switching it on.")
    if not template["is_active"]:
        _refuse_what_cannot_be_saved(current_user, template)
    updated = _repo().update_template(firm_id, template_id, {"is_active": not template["is_active"]})
    return api_response(True, {"is_active": updated["is_active"]})


# ── Trigger (manually fire a workflow) ────────────────────────────────────────

@router.post("/templates/{template_id}/trigger")
def manually_trigger(
    template_id: str,
    payload: dict = {},   # noqa: B006 — FastAPI deep-copies a default body per request, so no request shares it
    current_user: dict = Depends(rbac("task", "write")),
):
    """Start ONE workflow template by hand, with optional trigger data."""
    firm_id = current_user["firm_id"]
    template = _repo().get_template(firm_id, template_id)
    if not template:
        raise HTTPException(404, "Workflow template not found")
    # The template is firm property, but firing it CREATES an instance against
    # the client named in the payload — that is the client-scoped act here.
    assert_client_access(current_user, payload.get("client_id"))
    # THIS template, not every active template of its trigger type: the call used
    # to be fire_trigger(trigger_type=...), so one press started every workflow
    # the firm had on that trigger.
    results = _engine().start_manually(
        firm_id=firm_id,
        template_id=template_id,
        trigger_data=payload,
        client_id=payload.get("client_id"),
        started_by=current_user.get("auth_user_id"),
    )
    # Only a run that was created counts as started. A repeat of a run that
    # already holds its key, and a workflow whose conditions did not match, are
    # answered in `instances` with their status and are not "started".
    started = [r for r in results if r.get("status") not in NOT_A_NEW_RUN]
    return api_response(True, {"instances_started": len(started), "instances": results})


# ── Instances ─────────────────────────────────────────────────────────────────

@router.get("/instances")
def list_instances(
    template_id: Optional[str] = None,
    client_id: Optional[str] = None,
    status: Optional[str] = None,
    limit: int = Query(50, le=200),
    offset: int = 0,
    current_user: dict = Depends(rbac("task", "read")),
):
    # Optional client_id: check the one asked for, or narrow the firm-wide view.
    if client_id:
        assert_client_access(current_user, client_id)
    firm_id = current_user["firm_id"]
    instances = _repo().list_instances(firm_id, template_id=template_id, client_id=client_id,
                                        status=status, limit=limit, offset=offset)
    if not client_id:
        # filter_by_client keeps rows with no client_id, so firm-level runs
        # survive the narrowing instead of disappearing from the list.
        instances = filter_by_client(current_user, instances)
    return api_response(True, {"instances": instances, "total": len(instances)})


@router.get("/instances/{instance_id}")
def get_instance(
    instance_id: str,
    current_user: dict = Depends(rbac("task", "read")),
):
    _assert_instance_scope(current_user, instance_id)
    firm_id = current_user["firm_id"]
    instance = _repo().get_instance(firm_id, instance_id)
    if not instance:
        raise HTTPException(404, "Workflow instance not found")
    logs = _repo().list_action_logs(instance_id)
    executions = _repo().list_executions(firm_id, instance_id=instance_id)
    return api_response(True, {**instance, "action_logs": logs, "audit_trail": executions})


@router.post("/instances/{instance_id}/cancel")
def cancel_instance(
    instance_id: str,
    current_user: dict = Depends(rbac("task", "write")),
):
    _assert_instance_scope(current_user, instance_id)
    firm_id = current_user["firm_id"]
    instance = _repo().get_instance(firm_id, instance_id)
    if not instance:
        raise HTTPException(404, "Workflow instance not found")
    if instance["status"] in ("completed", "failed", "cancelled"):
        raise HTTPException(400, f"Cannot cancel instance in status: {instance['status']}")
    # F11/F12 hardening: this call passed (instance_id, "cancelled") into a
    # (firm_id, instance_id, status, ...) signature — a TypeError on every
    # cancel; the builder's write paths had never been exercised end to end.
    updated = _repo().update_instance_status(firm_id, instance_id, "cancelled")
    _repo().log_execution(instance_id, firm_id, "cancelled", {"by": current_user.get("auth_user_id")})
    return api_response(True, updated)


# ── Approvals ─────────────────────────────────────────────────────────────────

#: The most approvals one read may ask for. Served to the screen as `max_limit`.
APPROVALS_LIST_MAX = 200


@router.get("/approvals")
def list_approvals(
    status: Optional[str] = "pending",
    limit: Annotated[int, Query(ge=1, le=APPROVALS_LIST_MAX)] = 50,
    current_user: dict = Depends(rbac("task", "read")),
):
    """The latest `limit` approvals and whether older ones exist (core/list_window). `has_more` comes from the READ, not
    from what is left once the caller's clients are narrowed, so a scoped caller is never told the list is complete
    because the narrowing ate the overflow (POST-A-262)."""
    firm_id = current_user["firm_id"]
    approvals, has_more = split(_repo().list_approvals(firm_id, status=status, limit=probe(limit)), limit)
    # Enrich with template names
    for a in approvals:
        instance = _repo().get_instance(firm_id, a["instance_id"])
        if instance:
            template = _repo().get_template(firm_id, instance["template_id"])
            a["template_name"] = template["name"] if template else None
            a["client_id"] = instance.get("client_id")
    # An approval has no client_id column — the enrichment above borrowed it
    # from the parent instance, and that is what the narrowing acts on.
    approvals = workflow_ai_steps.shown(current_user, _scope_by_instance(current_user, approvals))
    return api_response(True, {
        "approvals": approvals, "returned": len(approvals), "has_more": has_more,
        "limit": limit, "max_limit": APPROVALS_LIST_MAX,
    })


@router.post("/approvals/{approval_id}/respond")
def respond_to_approval(
    approval_id: str,
    payload: ApprovalResponseIn,
    current_user: dict = Depends(rbac("task", "write")),
):
    firm_id = current_user["firm_id"]
    user_id = current_user.get("auth_user_id", "unknown")
    # Resolve the approval to its instance, and the instance to its client,
    # BEFORE responding — respond_approval() writes, and resuming the workflow
    # after it runs real steps against that client's data.
    existing = _repo().get_approval(firm_id, approval_id)
    if not existing:
        raise HTTPException(404, "Approval not found or already responded")
    _assert_instance_scope(current_user, existing["instance_id"])
    refused = workflow_ai_steps.why_not_theirs(current_user, existing)
    if refused:
        raise HTTPException(403, refused)
    context = workflow_ai_steps.as_approved(existing, payload) or existing.get("context_data") or {}
    # Signature is (firm_id, approval_id, decision, response_notes,
    # responder_id) — the old call swapped the last two, persisting the
    # responder's id as the notes and the notes as the responder.
    approval = _repo().respond_approval(
        firm_id, approval_id, payload.decision, payload.response_notes or "", user_id, context_data=context)
    if not approval:
        raise HTTPException(404, "Approval not found or already responded")
    # Resume/cancel workflow
    run = _engine().resume_after_approval(
        firm_id,
        approval["instance_id"],
        approved=(payload.decision == "approved"),
        user_id=user_id,
        approval_step_id=approval.get("step_id"),
        proposal=context.get("proposal"),
    )
    return api_response(True, {**approval, "outcome": workflow_ai_steps.outcome_of(run)})


# ── Schedules ─────────────────────────────────────────────────────────────────

@router.get("/schedules")
def list_schedules(
    is_active: Optional[bool] = None,
    current_user: dict = Depends(rbac("task", "read")),
):
    firm_id = current_user["firm_id"]
    schedules = _repo().list_schedules(firm_id, is_active=is_active)
    # Enrich with template names
    for s in schedules:
        template = _repo().get_template(firm_id, s["template_id"])
        s["template_name"] = template["name"] if template else None
    return api_response(True, {"schedules": schedules})


@router.post("/schedules")
def create_schedule(
    payload: WorkflowScheduleIn,
    current_user: dict = Depends(rbac("task", "write")),
):
    firm_id = current_user["firm_id"]
    user_id = current_user.get("auth_user_id")
    template = _repo().get_template(firm_id, payload.template_id)
    if not template:
        raise HTTPException(404, "Workflow template not found")
    # Explicit kwargs — the old call passed the whole payload dict as the
    # template_id positional (TypeError on every schedule creation).
    schedule = _repo().create_schedule(
        firm_id,
        template_id=payload.template_id,
        name=payload.name,
        cron_expression=payload.cron_expression,
        timezone=payload.timezone,
        user_id=user_id,
    )
    return api_response(True, schedule)


@router.patch("/schedules/{schedule_id}/toggle")
def toggle_schedule(
    schedule_id: str,
    current_user: dict = Depends(rbac("task", "write")),
):
    firm_id = current_user["firm_id"]
    # Find schedule
    schedules = _repo().list_schedules(firm_id)
    schedule = next((s for s in schedules if s["id"] == schedule_id), None)
    if not schedule:
        raise HTTPException(404, "Schedule not found")
    # toggle_schedule(firm_id, schedule_id) flips is_active itself — the old
    # call passed a third bool that the 2-arg signature rejects (TypeError).
    updated = _repo().toggle_schedule(firm_id, schedule_id)
    return api_response(True, updated)


@router.delete("/schedules/{schedule_id}")
def delete_schedule(
    schedule_id: str,
    current_user: dict = Depends(rbac("task", "delete")),
):
    firm_id = current_user["firm_id"]
    deleted = _repo().delete_schedule(firm_id, schedule_id)
    if not deleted:
        raise HTTPException(404, "Schedule not found")
    return api_response(True, {"deleted": True})


# ── Analytics ─────────────────────────────────────────────────────────────────

@router.get("/analytics")
def get_analytics(
    template_id: Optional[str] = None,
    days: int = Query(30, ge=1, le=365),
    current_user: dict = Depends(rbac("analytics", "read")),
):
    """
    GET /api/workflows/analytics?firm_id=&days=30

    `analytics:read` (Manager and above by default) since POST-A-543: these are counts over EVERY run of the firm, whichever
    client it was for (executions, failures, approvals waiting), and no assignment narrows a count taken across the firm. It
    was `task:read`, which every member of staff holds.

    Returns workflow performance analytics: execution counts, success rate,
    avg duration, top templates, and common failure patterns.
    Product Bible Chapter 17 — Workflow Engine analytics.
    """
    firm_id = current_user["firm_id"]
    analytics = _repo().get_analytics(firm_id, template_id=template_id)
    pending_approvals = len(_repo().list_approvals(firm_id, status="pending"))
    unresolved_failures = len(_repo().list_failures(firm_id, resolved=False))
    total_executions = sum(a["total_executions"] for a in analytics)
    total_successful = sum(a["successful"] for a in analytics)
    overall_success_rate = (total_successful * 100 // total_executions) if total_executions > 0 else 0

    # Build top_templates sorted by execution count descending
    top_templates = sorted(
        [
            {
                "template_id": a.get("template_id"),
                "template_name": a.get("template_name", "Unknown"),
                "executions": a["total_executions"],
                "success_rate": (
                    (a["successful"] * 100 // a["total_executions"])
                    if a["total_executions"] > 0 else 0
                ),
                "avg_duration_ms": a.get("avg_duration_ms", 0),
            }
            for a in analytics
        ],
        key=lambda x: x["executions"],
        reverse=True,
    )[:10]

    # Aggregate common failure patterns from failure records
    failures = _repo().list_failures(firm_id, resolved=False, limit=200)
    failure_counts: dict[str, int] = {}
    for f in failures:
        error_type = f.get("error_type") or f.get("failure_type") or "unknown"
        failure_counts[error_type] = failure_counts.get(error_type, 0) + 1
    common_failures = [
        {"error_type": k, "count": v}
        for k, v in sorted(failure_counts.items(), key=lambda x: -x[1])
    ][:5]

    # avg_duration_ms: weighted average across all templates
    total_weighted_ms = sum(
        (a.get("avg_duration_ms") or 0) * a["total_executions"]
        for a in analytics
    )
    avg_duration_ms = (total_weighted_ms // total_executions) if total_executions > 0 else 0

    return api_response(True, {
        "total_executions": total_executions,
        "success_rate": overall_success_rate,
        "avg_duration_ms": avg_duration_ms,
        "top_templates": top_templates,
        "common_failures": common_failures,
        # Legacy summary block kept for backward compatibility
        "summary": {
            "total_templates": len(analytics),
            "total_executions": total_executions,
            "overall_success_rate": overall_success_rate,
            "pending_approvals": pending_approvals,
            "unresolved_failures": unresolved_failures,
        },
        "by_template": analytics,
        "days": days,
    })


# ── Failures ──────────────────────────────────────────────────────────────────

@router.get("/failures")
def list_failures(
    resolved: Optional[bool] = False,
    limit: int = 50,
    current_user: dict = Depends(rbac("task", "read")),
):
    firm_id = current_user["firm_id"]
    failures = _repo().list_failures(firm_id, resolved=resolved, limit=limit)
    failures = _scope_by_instance(current_user, failures)
    return api_response(True, {"failures": failures})


@router.post("/failures/{failure_id}/resolve")
def resolve_failure(
    failure_id: str,
    current_user: dict = Depends(rbac("task", "write")),
):
    firm_id = current_user["firm_id"]
    user_id = current_user.get("auth_user_id", "unknown")
    # Before the write: a failure has no client_id of its own, so its parent
    # instance is what says whose client this is.
    existing = _repo().get_failure(firm_id, failure_id)
    if not existing:
        raise HTTPException(404, "Failure not found")
    _assert_instance_scope(current_user, existing["instance_id"])
    resolved = _repo().resolve_failure(firm_id, failure_id, user_id)
    if not resolved:
        raise HTTPException(404, "Failure not found")
    return api_response(True, resolved)


# ── Executions (audit trail) ──────────────────────────────────────────────────

@router.get("/executions")
def list_executions(
    instance_id: Optional[str] = None,
    limit: int = Query(100, le=500),
    current_user: dict = Depends(rbac("task", "read")),
):
    # Asking for one instance's trail is a named request — refuse it outright
    # rather than answer with a silently empty list, which reads as "nothing
    # happened" instead of "not yours".
    if instance_id:
        _assert_instance_scope(current_user, instance_id)
    firm_id = current_user["firm_id"]
    executions = _repo().list_executions(firm_id, instance_id=instance_id, limit=limit)
    if not instance_id:
        executions = _scope_by_instance(current_user, executions)
    return api_response(True, {"executions": executions})

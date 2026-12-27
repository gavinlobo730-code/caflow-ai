"""What the workflow builder may offer, and the six CA starter workflows a firm can install (POST-A-200).

WHAT THE BUILDER OFFERS IS WHAT RUNS. A workflow the screen lets a Partner save must do what its steps say, so:

  * TRIGGERS are the ones with a place in the code that fires them. `fire_trigger` is called with "compliance_deadline" by
    the nightly sweep (POST-A-204) and with "document_uploaded" after a document is stored; "manual" is a person pressing
    Run for one client (`start_manually`). The model's `TriggerType` also lists some twenty event names (client_created,
    proposal_sent, health_score_below_threshold and the like) that nothing fires: a template on one of them is stored
    and never starts, so the builder does not offer them. "scheduled" IS fired, by the schedule tick, but a scheduled run
    names no client and a task needs one (`tasks.client_id` is NOT NULL), so a scheduled workflow of tasks fails on its
    first step; it is left out until a schedule can name its clients (POST-A-204, per-client schedules).
    `tests/test_the_workflow_builder_offers_only_what_runs.py` derives the fired names from the source and holds this
    list to them, so a trigger that gains a firing site is added here and one that loses it is taken off.
  * STEPS are the four kinds the engine carries out: a task (`create_task`), a notification (`send_notification`), an
    approval a Partner or Manager answers, and a wait. Every other action type is recorded as skipped when it is reached,
    and a condition or branch ends the run after its first step until the API can wire a branch's two paths; neither is
    offered.

THE STARTERS are the six CA workflows that lived only in `services/workflow_service.WORKFLOW_TEMPLATES` (read by the mock
data and nothing else). Each step becomes a task step with the step's own words, the hours it was given and who it suits.
They are installed PAUSED, when a firm signs up or by an explicit press, once per firm (`workflow_templates.starter_key` is unique per firm,
migration 481): nothing a firm did not switch on starts by itself. Five start from the deadline of their own return, a
week before it unless the firm changes it; the monthly GST one covers two returns and is started by hand for a client.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

from domain.workflow import step_links

#: The triggers the builder offers, each with the words a Partner chooses by. Order is the order shown.
LIVE_TRIGGERS: dict[str, str] = {
    "manual": "A person starts it for one client",
    "compliance_deadline": "A compliance deadline is coming up",
    "document_uploaded": "A document is uploaded for a client",
}

#: Fired by the code but not offered, and why (held by the test beside the list above).
FIRED_BUT_NOT_OFFERED: dict[str, str] = {
    "scheduled": "a scheduled run names no client, and a task needs one; it waits for schedules that name their clients",
}

#: The step kinds the builder offers, as (key, words). The engine carries out each of these.
STEP_KINDS: tuple[tuple[str, str], ...] = (
    ("create_task", "Create a task for the client"),
    ("send_notification", "Send a notification inside the firm"),
    ("approval", "Wait for a Partner's or Manager's approval"),
    ("delay", "Wait for a number of hours"),
)

#: The returns a deadline workflow can be limited to, with the words a person reads: the calendar's own return obligations
#: (`compliance_obligation_service.RETURN_OBLIGATION_TYPES`, held equal by the test). A workflow limited to none starts for
#: every deadline.
DEADLINE_KINDS: dict[str, str] = {
    "GSTR1": "GSTR-1",
    "GSTR3B": "GSTR-3B",
    "GSTR9": "GSTR-9 (annual)",
    "GSTR9C": "GSTR-9C (reconciliation)",
    "CMP08": "CMP-08 (composition, quarterly)",
    "GSTR4": "GSTR-4 (composition, annual)",
    "GSTR5": "GSTR-5 (non-resident taxable person)",
    "GSTR6": "GSTR-6 (input service distributor)",
    "GSTR7": "GSTR-7 (tax deductor)",
    "GSTR8": "GSTR-8 (e-commerce operator)",
    "TDS24Q": "Quarterly TDS statement on salary",
    "TDS26Q": "Quarterly TDS statement for residents",
    "TDS27Q": "Quarterly TDS statement for non-residents",
    "TDS27EQ": "Quarterly TCS statement",
    "ITR": "Return of income",
    "MCA_ADT1": "Auditor's appointment (ADT-1)",
    "MCA_AOC4": "Financial statements (AOC-4)",
    "MCA_MGT7": "Annual return (MGT-7)",
    "PT_MH_YEARLY_DEPOSIT": "Yearly professional tax, Maharashtra",
    "PT_KA_RETURN": "Yearly professional tax return, Karnataka",
    "PT_WB_RETURN": "Yearly professional tax return, West Bengal",
    "LABOUR_ANNUAL_RETURN": "Yearly labour return (Form XXIII)",
}

#: The days before a deadline a starter starts, unless the firm changes it.
STARTER_DAYS_BEFORE = 7

_ROLE_WORDS = {"staff": "an Executive", "manager": "a Manager", "owner": "a Partner"}


@dataclass(frozen=True)
class Starter:
    key: str
    source_id: str              # the id in services/workflow_service.WORKFLOW_TEMPLATES
    category: str
    obligation_type: Optional[str]   # None: started by hand
    description: str


STARTERS: tuple[Starter, ...] = (
    Starter("gst_monthly", "wf-tpl-001", "gst", None,
            "The month's GST work for one client, from collecting invoices to filing GSTR-1 and GSTR-3B. Start it by hand "
            "for a client at the start of the month."),
    Starter("gstr1", "wf-tpl-002", "gst", "GSTR1",
            "Starts a week before a client's GSTR-1 is due and lays out the work as tasks."),
    Starter("gstr3b", "wf-tpl-003", "gst", "GSTR3B",
            "Starts a week before a client's GSTR-3B is due and lays out the work as tasks."),
    Starter("itr", "wf-tpl-004", "income_tax", "ITR",
            "Starts a week before a client's return of income is due and lays out the work as tasks."),
    Starter("tds_26q", "wf-tpl-005", "tds", "TDS26Q",
            "Starts a week before a client's quarterly TDS statement for residents is due and lays out the work as tasks."),
    Starter("gstr9", "wf-tpl-006", "gst", "GSTR9",
            "Starts a week before a client's annual GST return is due and lays out the work as tasks."),
)

STARTER_KEYS = frozenset(s.key for s in STARTERS)


def _source(starter: Starter) -> dict:
    from services.workflow_service import WORKFLOW_TEMPLATES
    for template in WORKFLOW_TEMPLATES:
        if template["id"] == starter.source_id:
            return template
    raise LookupError(f"starter {starter.key}: no source template {starter.source_id}")


def _step_words(step: dict) -> str:
    text = " ".join(line.strip() for line in str(step.get("step_description") or "").split("\n") if line.strip())
    if text and not text.endswith((".", "?", "!")):
        text += "."
    role = _ROLE_WORDS.get(str(step.get("default_assignee_role") or ""))
    if role:
        text = f"{text} Suits {role}." if text else f"Suits {role}."
    return text


def template_row(starter: Starter) -> dict:
    """The template a starter installs as (without firm, ids or counters, which the repository adds). Paused."""
    source = _source(starter)
    if starter.obligation_type is None:
        trigger_type, trigger_config, conditions = "manual", {}, {}
    else:
        trigger_type = "compliance_deadline"
        trigger_config = {"days_before": STARTER_DAYS_BEFORE}
        conditions = {"logic": "AND", "groups": [], "rules": [
            {"field": "obligation_type", "operator": "equals", "value": starter.obligation_type, "value_type": "string"}]}
    return {
        "name": source["name"],
        "description": starter.description,
        "category": starter.category,
        "trigger_type": trigger_type,
        "trigger_config": trigger_config,
        "conditions": conditions,
        "is_active": False,
        "starter_key": starter.key,
    }


def steps(starter: Starter) -> list[dict]:
    """The starter's steps as the builder saves steps: one task each, in order, due on the deadline that started it."""
    out: list[dict] = []
    for position, step in enumerate(sorted(_source(starter)["steps"], key=lambda s: s["step_order"])):
        params: dict = {"title": step["step_name"], "description": _step_words(step),
                        "estimated_hours": step.get("estimated_hours")}
        if starter.obligation_type is not None:
            params["due_on_the_deadline"] = True
        out.append({
            "step_order": position,
            "step_type": "action",
            "name": step["step_name"],
            "description": None,
            "config": {"action_type": "create_task", "params": params},
            "next_step_id": None,
            "true_branch_step_id": None,
            "false_branch_step_id": None,
        })
    return out


def install(firm_id: str, user_id: Optional[str]) -> list[dict]:
    """The starters the firm does not have yet, installed paused with their steps; answers the ones installed now. A second call installs nothing."""
    from repositories.workflow_repository import workflow_repo
    return workflow_repo.install_starters(firm_id, [(template_row(s), steps(s)) for s in STARTERS], user_id=user_id)


#: The most a workflow's name holds (`models.workflow.WorkflowTemplateIn`).
NAME_LIMIT = 200


def duplicate(firm_id: str, template: dict, user_id: Optional[str]) -> dict:
    """A copy of one workflow in the firm's own list, PAUSED: two switched on would do everything twice. It carries what the workflow says (its trigger,
    its conditions and its steps, each step wired to the copy of the step it was wired to) and nothing of what it is or did: not a starter, no runs, version 1."""
    from repositories.workflow_repository import workflow_repo
    return workflow_repo.create_template(firm_id, {
        "name": f"Copy of {template['name']}"[:NAME_LIMIT], "description": template.get("description"), "category": template.get("category") or "general",
        "trigger_type": template["trigger_type"], "trigger_config": template.get("trigger_config") or {}, "conditions": template.get("conditions") or {},
        "is_active": False, "steps": step_links.copied(template.get("steps") or []),
    }, user_id)

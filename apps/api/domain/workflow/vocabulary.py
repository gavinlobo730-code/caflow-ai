"""What a workflow may be started by, what its steps may do and what it may check (POST-A-200, POST-A-204). Pure: the words and the rules of a save.

A WORKFLOW DOES WHAT ITS STEPS SAY, OR IT IS NOT SAVED. The model used to accept some twenty trigger names nothing fired and any step kind at all; a template on
one was stored, shown as switched on and never started, and an unknown step was recorded as skipped when it was reached. A save now takes only what is
listed here, and `tests/test_the_workflow_builder_offers_only_what_runs.py` holds each list to the code: every trigger has a place that fires it and every
action a function that carries it out.

A CHECK IS A STEP. It asks one thing at the moment the run reaches it (which after a wait is days later): where the answer is yes the run goes on to the next
step, and where it is no it goes to the later step the author named, or ends. Forward only, so a run always finishes.
"""
from __future__ import annotations

import re
from typing import Any, Iterable, Optional

from domain.workflow import ai_steps

#: The triggers, each with the words a person chooses by. Order is the order shown.
LIVE_TRIGGERS: dict[str, str] = {
    "manual": "A person starts it for one client",
    "compliance_deadline": "A compliance deadline is coming up",
    "document_uploaded": "A document is uploaded for a client",
    "client_sent_document": "A client sends a document you asked for",
    "client_created": "A client is added",
    "engagement_signed": "An engagement letter is signed",
    "client_health_fell": "A client's health falls to At Risk or Critical",
    "scheduled": "On the days you choose, for the clients you choose",
}

#: The kinds of step, as (key, words).
STEP_KINDS: tuple[tuple[str, str], ...] = (
    ("create_task", "Create a task for the client"),
    ("send_notification", "Send a notification inside the firm"),
    ("request_document", "Ask the client for a document"),
    ("email_client", "E-mail the client"),
    ("approval", "Wait for a Partner's or Manager's approval"),
    ("delay", "Wait for a number of hours"),
    ("check", "Go on only if something is true"),
    *ai_steps.STEP_KINDS,
)

#: The step kinds that are actions (`step_type` "action"); the rest are step types of their own, a check being stored as "condition".
ACTIONS = ("create_task", "send_notification", "request_document", "email_client", *ai_steps.ACTIONS)

#: What a check may ask, and the triggers it can be asked under (None: any). `services/workflow_actions.CHECKS` answers each.
CHECKS: dict[str, tuple[str, Optional[tuple[str, ...]]]] = {
    "deadline_is_open": ("The return or payment is still not filed", ("compliance_deadline",)),
    "document_is_awaited": ("A document this workflow asked for has still not come", None),
    "client_has_gst": ("The client has a GST registration", None),
}

#: The words an e-mail to a client may leave for the run to fill in, and whether only a deadline's run can.
FILLED_IN: dict[str, bool] = {"{client}": False, "{return}": True, "{due date}": True}

#: A schedule's days. The 29th to the 31st do not come in every month, so a monthly one is on the 1st to the 28th.
EVERY: dict[str, str] = {"month": "Every month", "week": "Every week", "day": "Every day"}
WEEKDAYS: tuple[str, ...] = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")
LAST_DAY_OF_EVERY_MONTH = 28


def cron_of(config: dict) -> str:
    """The five-field cron of a schedule's days, in Indian time. For a config `schedule_problem` has passed."""
    hour = int(config["hour"])
    if config["every"] == "month":
        return f"0 {hour} {int(config['day'])} * *"
    return f"0 {hour} * * {config['weekday']}" if config["every"] == "week" else f"0 {hour} * * *"


def _whole(value: Any, low: int, high: int) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and low <= value <= high


def schedule_problem(config: dict) -> Optional[str]:
    """What is missing or impossible in a scheduled workflow's days and clients, or None."""
    if config.get("every") not in EVERY:
        return "Say whether it runs every month, every week or every day."
    if not _whole(config.get("hour"), 0, 23):
        return "Say the hour of the day it runs, from 0 to 23."
    if config["every"] == "month" and not _whole(config.get("day"), 1, LAST_DAY_OF_EVERY_MONTH):
        return f"Choose a day of the month from 1 to {LAST_DAY_OF_EVERY_MONTH}: the later ones do not come in every month."
    if config["every"] == "week" and config.get("weekday") not in WEEKDAYS:
        return "Choose the day of the week it runs."
    clients = config.get("clients")
    if clients != "all" and not (isinstance(clients, list) and clients and all(isinstance(c, str) and c for c in clients)):
        return "Choose the clients it runs for."
    return None


def _check_problem(where: str, position: int, count: int, config: dict, trigger: str) -> Optional[str]:
    asked = CHECKS.get(str(config.get("check") or ""))
    if asked is None:
        return f"{where}: choose what to check."
    if asked[1] is not None and trigger not in asked[1]:
        return f"{where}: \"{asked[0]}\" can be asked only of a workflow a deadline starts."
    otherwise = config.get("otherwise")
    if otherwise is not None and not _whole(otherwise, position + 1, count - 1):
        return f"{where}: where it is not true the run can go only to a later step, or end."
    return None


def _action_problem(where: str, config: dict, trigger: str, earlier: list) -> Optional[str]:
    action, params = config.get("action_type"), config.get("params") or {}
    if action not in ACTIONS:
        return f"{where} is of a kind that is not carried out ({action or 'none named'})."
    if action in ai_steps.ACTIONS:
        problem = ai_steps.problem_with(action, params, trigger)
        unfilled = None if problem else unfilled_word(str(params.get("about") or ""), trigger)
        problem = problem or (f"{unfilled} is not something this workflow can fill in." if unfilled else None)
        return f"{where}: {problem}" if problem else None
    if action in ("create_task", "send_notification"):
        missing = ai_steps.missing_step(" ".join(str(params.get(k) or "") for k in ("title", "description", "message", "body")), earlier)
        return f"{where}: {missing}" if missing else None
    if action == "email_client":
        subject, message = str(params.get("subject") or "").strip(), str(params.get("message") or "").strip()
        if not (subject and message):
            return f"{where}: an e-mail to a client needs a subject and a message."
        unfilled = unfilled_word(f"{subject} {message}", trigger)
        if unfilled:
            return f"{where}: {unfilled} is not something this workflow can fill in, so the client would read it as it is."
    if action == "request_document" and not str(params.get("title") or "").strip():
        return f"{where}: say which document to ask for."
    days = params.get("due_in_days")
    if days is not None and not _whole(days, 0, 365):
        return f"{where}: the days to send it in are a whole number, up to 365."
    return None


def problem_with(trigger: str, trigger_config: Optional[dict], steps: Iterable[dict]) -> Optional[str]:
    """Why this workflow cannot be saved, in words, or None. The one question every door that stores a workflow asks."""
    if trigger not in LIVE_TRIGGERS:
        return f"Nothing starts a workflow by \"{trigger}\", so it would never run. Choose what starts it from the list."
    if trigger == "scheduled":
        problem = schedule_problem(trigger_config or {})
        if problem:
            return problem
    steps = list(steps)
    for position, step in enumerate(steps):
        where, kind, config = f"Step {position + 1}", step.get("step_type"), step.get("config") or {}
        if kind == "action":
            problem = _action_problem(where, config, trigger, [(s.get("config") or {}).get("action_type") for s in steps[:position]])
        elif kind == "condition":
            problem = _check_problem(where, position, len(steps), config, trigger)
        elif kind == "branch":
            problem = f"{where} is of a kind that is not carried out (a branch). Use a check."
        else:
            problem = None                          # an approval, a wait (its hours are the model's) or the trigger's own step
        if problem:
            return problem
    return None


def unfilled_word(text: str, trigger: str) -> Optional[str]:
    """The first word in braces a run of this trigger cannot fill in, or None: a client is never sent one."""
    for word in re.findall(r"\{[^{}]*\}", text):
        if word not in FILLED_IN or (FILLED_IN[word] and trigger != "compliance_deadline"):
            return word
    return None


def writes_to_the_client(steps: Iterable[dict]) -> set[str]:
    """Which of the steps reach the client: saving or switching on a workflow with one asks more than a task does."""
    return actions_in(steps) & {"email_client", "request_document"}


def actions_in(steps: Iterable[dict]) -> set[str]:
    """The actions the steps carry out: some ask a permission of whoever sets them up."""
    return {str((s.get("config") or {}).get("action_type")) for s in steps if s.get("step_type") == "action"}

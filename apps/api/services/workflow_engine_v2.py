"""
Phase 10 Workflow Automation Engine.
Evaluates triggers, conditions, and executes multi-step workflow actions.
Supports: tasks, notifications, lifecycle, health, AI actions, approvals,
delays, branches.

Key production features:
- Step-map-based execution with O(1) branch resolution
- Cycle detection (visited-set) and MAX_STEPS guard
- Per-step retry with exponential back-off (skipped for approval pauses)
- SHA-256 idempotency key on fire_trigger to prevent duplicate runs
"""
from __future__ import annotations

import hashlib
import json
import logging
import time
from datetime import datetime, timedelta, timezone
from typing import Optional, Any
from core.db_errors import error_code
from core.exceptions import refusal_sentence
from core.ist_clock import ist_today
from domain.workflow import ai_steps, outside
import calendar
import re

_logger = logging.getLogger("caflow.workflow_engine")


def _iso_day(value: Any):
    """An ISO date, or None when the value is not one. A trigger's due date comes from the caller; a missing or malformed one is a
    known absence, asked for here rather than caught as an exception (POST-A-021)."""
    from datetime import date
    if not isinstance(value, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
        return None
    y, m, d = (int(x) for x in value.split("-"))
    if not (1 <= m <= 12 and 1 <= y and 1 <= d <= calendar.monthrange(y, m)[1]):
        return None
    return date(y, m, d)


MAX_RETRIES = 3
RETRY_DELAYS = [2, 4, 8]   # seconds between attempts
MAX_STEPS = 100             # absolute cycle-protection cap


class WorkflowEngineV2:
    """Core workflow execution engine."""

    def __init__(self) -> None:
        from repositories.workflow_repository import workflow_repo
        self._repo = workflow_repo

    # Convenience alias used internally
    @property
    def repo(self):
        return self._repo

    # ── Public: Trigger event ─────────────────────────────────────────────────

    def fire_trigger(
        self,
        firm_id: str,
        trigger_type: str,
        trigger_data: dict,
        client_id: Optional[str] = None,
        template_id: Optional[str] = None,
    ) -> list[dict]:
        """Evaluate all active templates for this trigger; start instances for matches.

        An idempotency key (SHA-256 of firm+trigger+client+data) prevents
        duplicate instances when the same event fires more than once.

        template_id: when given, fire this EXACT template only — used by the
        workflow-schedule tick (run_due_schedules), where a workflow_schedule
        row targets one specific template_id and "due" means "run THIS
        template now," not "broadcast to every active template whose
        trigger_type happens to be 'scheduled'" (R2.7 adversarial-review
        finding: the firm-wide broadcast fired unrelated templates and fired
        nothing at all — while still recording success — for a schedule
        whose target template declared any other trigger_type). Direct
        targeting skips the trigger_type/trigger_config match but still
        respects is_active and the template's own conditions.
        """
        # Generate idempotency key from trigger inputs
        idempotency_key = self._idempotency_key(firm_id, trigger_type, client_id, trigger_data)

        # Validate and enrich trigger_data for the given trigger_type
        if not self._evaluate_trigger(trigger_type, trigger_data):
            return []

        if template_id is not None:
            target = self._repo.get_template(firm_id, template_id)
            templates = [target] if target and target.get("is_active") else []
        else:
            templates = self._repo.list_templates(firm_id=firm_id, trigger_type=trigger_type, is_active=True, limit=200)
        started: list[dict] = []

        for template in templates:
            if template_id is None and template["trigger_type"] != trigger_type:
                continue
            if template_id is None and not self._matches_trigger_config(template.get("trigger_config", {}), trigger_data):
                continue
            if template.get("conditions") and not self._evaluate_conditions(template["conditions"], trigger_data):
                continue

            started.append(self._start_instance(
                template, firm_id, trigger_type, trigger_data, client_id, idempotency_key))

        return started

    # ── Public: a person starts one workflow ──────────────────────────────────

    def start_manually(
        self,
        firm_id: str,
        template_id: str,
        trigger_data: dict,
        client_id: Optional[str] = None,
        started_by: Optional[str] = None,
    ) -> list[dict]:
        """Start THE template a person chose, and no other.

        A person pressing "run" on one workflow is not an event to broadcast:
        the old route fired `fire_trigger` with the template's trigger TYPE, so
        every active template of that type started with it (three templates on
        `client_created` meant three runs from one press, two of them somebody
        else's workflow) and a paused template started nothing at all while the
        answer still said it had run.

        What a manual start does and does not ask:
          * it does NOT require the template to be active. `is_active` governs
            whether the template fires on its own (an event, a schedule); a
            person who runs a paused workflow by hand has decided to. Whether
            that is the right rule is the owner's to confirm.
          * it does NOT match the trigger type or `trigger_config`: those say
            which EVENTS start a template, and nobody pressed an event.
          * it DOES evaluate the template's own conditions on the data supplied
            and says so when they are not met, rather than answering with an
            empty list that reads as "nothing happened".
          * it keeps the idempotency key, so the same press with the same data
            while the first run is still going, or after it completed, is a
            duplicate (said as such, never counted as a new run). A run that
            failed or was cancelled does not hold the key: pressing again is
            how a failed run is retried.

        Returns one result dict for the template: the run's summary, or
        `status` "duplicate_skipped" (with the run it duplicates), or
        `status` "not_started" with a `reason` and a sentence. Empty when the
        template does not exist in this firm.
        """
        template = self._repo.get_template(firm_id, template_id)
        if not template:
            return []
        if template.get("archived_at"):
            return [{
                "status": "not_started",
                "template_id": template["id"],
                "reason": "archived",
                "message": "This workflow is archived, so it does not start. Restore it first.",
            }]
        trigger_type = template["trigger_type"]
        idempotency_key = self._idempotency_key(firm_id, trigger_type, client_id, trigger_data)
        if not self._evaluate_trigger(trigger_type, trigger_data):
            return [{
                "status": "not_started",
                "template_id": template["id"],
                "reason": "trigger_not_recognised",
                "message": "This workflow's trigger type is not one the engine recognises, so it was not started.",
            }]
        if template.get("conditions") and not self._evaluate_conditions(template["conditions"], trigger_data):
            return [{
                "status": "not_started",
                "template_id": template["id"],
                "reason": "conditions_not_met",
                "message": "This workflow's conditions did not match the data supplied, so it was not started.",
            }]
        return [self._start_instance(
            template, firm_id, trigger_type, trigger_data, client_id, idempotency_key,
            started_by=started_by)]

    @staticmethod
    def _idempotency_key(firm_id: str, trigger_type: str, client_id: Optional[str], trigger_data: dict) -> str:
        key_data = f"{firm_id}:{trigger_type}:{client_id}:{json.dumps(trigger_data, sort_keys=True)}"
        return hashlib.sha256(key_data.encode()).hexdigest()[:32]

    def _start_instance(
        self,
        template: dict,
        firm_id: str,
        trigger_event: str,
        trigger_data: dict,
        client_id: Optional[str],
        idempotency_key: str,
        started_by: Optional[str] = None,
    ) -> dict:
        """Create ONE run of `template` for this event and drive it.

        The per-template body of `fire_trigger`, shared with `start_manually` so
        an event and a person start a run the same way.
        """
        existing = self._repo.check_idempotency(firm_id, template["id"], trigger_event, idempotency_key)
        if existing:
            return self._duplicate(template, existing, idempotency_key)

        try:
            instance = self._repo.create_instance(
                firm_id=firm_id,
                template_id=template["id"],
                trigger_event=trigger_event,
                trigger_data=trigger_data,
                client_id=client_id,
                idempotency_key=idempotency_key,
            )
        except Exception as exc:
            # A database that enforces one live run per key (a unique index) says
            # 23505 to the second of two simultaneous starts. That is the first
            # run having won, not a fault: report it as the duplicate it is.
            if error_code(exc) == "23505":
                existing = self._repo.check_idempotency(firm_id, template["id"], trigger_event, idempotency_key)
                if existing:
                    return self._duplicate(template, existing, idempotency_key)
            raise
        started = {"template_name": template["name"]}
        if started_by:
            started["started_by"] = started_by
        self._repo.log_execution(instance["id"], firm_id, "started", started)
        self._repo.update_instance_status(
            firm_id, instance["id"], "running",
            started_at=datetime.utcnow().isoformat(),
        )
        return self._execute_steps(template, instance, dict(trigger_data), firm_id)

    @staticmethod
    def _duplicate(template: dict, existing: dict, idempotency_key: str) -> dict:
        _logger.info(
            "WF: duplicate trigger skipped — instance %s already exists for key %s",
            existing["id"], idempotency_key,
        )
        return {"instance_id": existing["id"], "status": "duplicate_skipped", "template_id": template["id"]}

    # ── Condition evaluation ──────────────────────────────────────────────────

    # ── Trigger type evaluation ───────────────────────────────────────────────

    # Product Bible Chapter 17 — all 7 recognised trigger types.
    SUPPORTED_TRIGGER_TYPES: set[str] = {
        "client_event",        # client lifecycle events (created, status_changed, etc.)
        "compliance_deadline", # compliance due dates approaching or missed
        "ai_signal",           # AI insights trigger workflows
        "scheduled",           # cron-based recurring triggers
        "health_change",       # health score crosses a threshold
        "document_uploaded",   # document ingestion completes
        "portal_activity",     # client portal actions (login, document view, etc.)
    }

    def _evaluate_trigger(self, trigger_type: str, trigger_data: dict) -> bool:
        """
        Validate and pre-process a trigger event before template matching.

        Each trigger type can enrich trigger_data with derived fields so that
        _matches_trigger_config and _evaluate_conditions have a consistent data
        shape regardless of caller convention.

        Returns True when the trigger is valid and should proceed to template
        matching.  Returns False to silently drop unrecognised trigger types.
        """
        if trigger_type == "client_event":
            # Expected keys: event_name, client_id, client_status
            # No transformation needed — passed through as-is.
            return True

        elif trigger_type == "compliance_deadline":
            # Expected keys: compliance_type, due_date, days_remaining
            # Ensure days_remaining is computed if not provided.
            if "due_date" in trigger_data and "days_remaining" not in trigger_data:
                due = _iso_day(trigger_data["due_date"])
                if due is not None:   # no usable due_date: days_remaining stays absent, which the rule then reads as unknown
                    trigger_data["days_remaining"] = (due - ist_today()).days
            return True

        elif trigger_type == "ai_signal":
            # Expected keys: insight_id, severity, category
            # Map severity to numeric priority for condition rules.
            _severity_priority = {"critical": 4, "high": 3, "medium": 2, "low": 1, "info": 0}
            if "severity" in trigger_data and "severity_priority" not in trigger_data:
                trigger_data["severity_priority"] = _severity_priority.get(
                    trigger_data["severity"], 0
                )
            return True

        elif trigger_type == "scheduled":
            # Expected keys: schedule_id, cron_expression, last_run_at
            # Scheduled triggers are always valid.
            return True

        elif trigger_type == "health_change":
            # Expected keys: client_id, old_score, new_score, old_grade, new_grade
            # Add derived field for score delta.
            if "old_score" in trigger_data and "new_score" in trigger_data:
                trigger_data.setdefault(
                    "score_delta",
                    trigger_data["new_score"] - trigger_data["old_score"],
                )
            return True

        elif trigger_type == "document_uploaded":
            # Expected keys: document_id, doc_type, client_id, extraction_confidence
            return True

        elif trigger_type == "portal_activity":
            # Expected keys: client_id, activity_type, portal_user_id
            return True

        else:
            # Allow legacy and custom trigger types through — template matching
            # will filter to only those templates that subscribe to this type.
            return True

    def _matches_trigger_config(self, config: dict, data: dict) -> bool:
        """Check trigger_config constraints (e.g., days_before, threshold)."""
        if not config:
            return True
        for key, expected in config.items():
            if key == "days_before":
                actual = data.get("days_remaining", data.get("days_before", 999))
                if actual > expected:
                    return False
            elif key == "threshold":
                actual = data.get("score", data.get("value", 0))
                if actual >= expected:
                    return False
            elif key == "severity":
                if data.get("severity") != expected:
                    return False
        return True

    def _evaluate_conditions(self, condition_group: dict, data: dict) -> bool:
        """Recursively evaluate a nested condition group (AND/OR)."""
        if not condition_group:
            return True
        logic = condition_group.get("logic", "AND")
        rules = condition_group.get("rules", [])
        groups = condition_group.get("groups", [])

        results: list[bool] = []
        for rule in rules:
            results.append(self._eval_rule(rule, data))
        for group in groups:
            results.append(self._evaluate_conditions(group, data))

        if not results:
            return True
        return all(results) if logic == "AND" else any(results)

    def _eval_rule(self, rule: dict, data: dict) -> bool:
        field = rule.get("field", "")
        op = rule.get("operator", "=")
        expected_raw = rule.get("value", "")
        value_type = rule.get("value_type", "string")
        actual = data.get(field)

        try:
            if value_type == "number":
                expected = float(expected_raw)
                actual_f = float(actual) if actual is not None else 0.0
                if op == ">":  return actual_f > expected
                if op == "<":  return actual_f < expected
                if op == "=":  return actual_f == expected
                if op == ">=": return actual_f >= expected
                if op == "<=": return actual_f <= expected
            elif value_type == "date":
                today = ist_today()
                expected_date = datetime.fromisoformat(str(expected_raw)).date()
                actual_date = datetime.fromisoformat(str(actual)).date() if actual else today
                if op == "before":      return actual_date < expected_date
                if op == "after":       return actual_date > expected_date
                if op == "within_days":
                    delta = int(expected_raw)
                    return (actual_date - today).days <= delta
            else:  # string
                actual_str = str(actual or "")
                if op == "equals":      return actual_str == str(expected_raw)
                if op == "contains":    return str(expected_raw).lower() in actual_str.lower()
                if op == "starts_with": return actual_str.lower().startswith(str(expected_raw).lower())
        except (ValueError, TypeError, AttributeError):
            return False  # a value that cannot be compared is a rule that does not match
        return False

    # ── Step execution ────────────────────────────────────────────────────────

    def _execute_steps(self, template: dict, instance: dict, context: dict, firm_id: str) -> dict:
        """Drive the workflow using a step-map for O(1) branch resolution.

        Uses a visited-set for cycle detection and a MAX_STEPS hard cap.
        Each step is wrapped with retry logic (_execute_step_with_retry).
        Returns a summary dict (not the instance object).
        """
        steps = self._repo.list_steps(template["id"])
        if not steps:
            self._repo.update_instance_status(
                firm_id, instance["id"], "completed",
                completed_at=datetime.utcnow().isoformat(),
            )
            self._repo.log_execution(instance["id"], firm_id, "completed", {"steps_executed": 0})
            return {"status": "completed", "instance_id": instance["id"], "steps_executed": 0}

        # Skip trigger step — begin at first non-trigger step
        first_non_trigger = next(
            (s for s in sorted(steps, key=lambda s: s["step_order"]) if s["step_type"] != "trigger"),
            None,
        )
        return self._run_from(instance, steps, first_non_trigger, context, firm_id)

    def _run_from(
        self,
        instance: dict,
        steps: list[dict],
        current_step: Optional[dict],
        context: dict,
        firm_id: str,
        visited: Optional[set] = None,
        steps_executed: int = 0,
    ) -> dict:
        """The ONE loop that runs steps, from `current_step` to the end of the flow.

        A fresh run enters at the first step; a run resumed after an approval
        enters at the step after it, with `visited` and `steps_executed` carried
        over from what the run has already logged. It used to be two loops (this
        one and a weaker copy in `resume_after_approval`), and everything after
        an approval ran in the copy: no action logs, no `current_step_id`, a
        visited set and a step budget that started again from nothing.
        """
        # Build step map for O(1) lookup by id
        step_map: dict[str, dict] = {s["id"]: s for s in steps}
        visited = set() if visited is None else visited

        while current_step and steps_executed < MAX_STEPS:
            step_id, step_name = current_step["id"], current_step["name"]

            # Cycle detection
            if step_id in visited:
                self._repo.log_failure(
                    firm_id, instance["id"], step_id,
                    "cycle_detected",
                    f"Cycle detected at step {current_step['name']}",
                )
                self._repo.update_instance_status(
                    firm_id, instance["id"], "failed",
                    error_message="Cycle detected in workflow",
                    failed_at=datetime.utcnow().isoformat(),
                )
                self._repo.log_execution(instance["id"], firm_id, "failed", {"error": "cycle_detected"})
                return {"status": "failed", "instance_id": instance["id"], "error": "cycle_detected"}

            visited.add(step_id)
            steps_executed += 1

            # Update instance to reflect current running step
            self._repo.update_instance_status(firm_id, instance["id"], "running", current_step_id=step_id)

            # Log action start
            log = self._repo.log_action(
                instance_id=instance["id"],
                step_id=step_id,
                step_name=current_step["name"],
                action_type=current_step["step_type"],
                config=current_step.get("config", {}),
                status="running",
                firm_id=firm_id,
            )

            try:
                result, next_step_id = self._execute_step_with_retry(current_step, instance, context, firm_id)

                # Honest statuses (F12): a step that did not do its work and says why (a mail with
                # nobody to send it to) carries the _action_status sentinel and is logged as
                # 'skipped', never 'success' — analytics and the failures view stay truthful.
                log_status = "success"
                if isinstance(result, dict) and result.get("_action_status") == "skipped":
                    log_status = "skipped"
                    result = {k: v for k, v in result.items() if k != "_action_status"}
                self._repo.update_action_log(log["id"], log_status, result_data=result,
                                             firm_id=firm_id, instance_id=instance["id"])

                context.update(result or {})
                self._repo.log_execution(
                    instance["id"], firm_id, "step_completed",
                    {"step": current_step["name"], "result": result},
                )

                # Branch logic: step result next_step_id takes precedence over step config
                if next_step_id:
                    current_step = step_map.get(next_step_id)
                elif current_step.get("next_step_id"):
                    current_step = step_map.get(current_step["next_step_id"])
                else:
                    current_step = None  # end of flow

            except _DelayPause as pause:
                self._repo.update_action_log(log["id"], "paused", result_data={"resume_at": pause.resume_at},
                                             firm_id=firm_id, instance_id=instance["id"])
                # The run stays AT the delay step, with what its earlier steps made and the moment it may go on: the tick reads
                # both, and resumes it from the step after this one.
                self._repo.update_instance_status(
                    firm_id, instance["id"], WAITING_DELAY,
                    current_step_id=step_id,
                    context_data={**context, RESUME_AT: pause.resume_at, **({RESUME_HERE: True} if pause.here else {})},
                )
                self._repo.log_execution(instance["id"], firm_id, "delay_waiting",
                                         {"step_id": step_id, "resume_at": pause.resume_at})
                return {"status": WAITING_DELAY, "instance_id": instance["id"], "resume_at": pause.resume_at,
                        "steps_executed": steps_executed}

            except _ApprovalPause as pause:
                self._repo.update_action_log(log["id"], "paused", firm_id=firm_id, instance_id=instance["id"])
                self._repo.log_execution(
                    instance["id"], firm_id, "approval_requested",
                    {"approval_id": pause.approval_id},
                )
                # Execution deliberately halted — will resume via resume_after_approval
                return {"status": "waiting_approval", "instance_id": instance["id"], "approval_id": pause.approval_id, "steps_executed": steps_executed}

            except Exception as exc:
                _logger.exception("Workflow step permanently failed after retries: %s", exc)
                self._repo.update_action_log(log["id"], "failed", error_message=refusal_sentence(exc),
                                             firm_id=firm_id, instance_id=instance["id"])
                self._repo.update_instance_status(
                    firm_id, instance["id"], "failed",
                    failed_at=datetime.utcnow().isoformat(),
                    error_message=refusal_sentence(exc),
                )
                self._repo.log_execution(
                    instance["id"], firm_id, "failed",
                    {"step": step_name, "error": refusal_sentence(exc)},
                )
                return {"status": "failed", "instance_id": instance["id"], "error": refusal_sentence(exc), "steps_executed": steps_executed}

        if steps_executed >= MAX_STEPS:
            self._repo.log_failure(
                firm_id, instance["id"], None,
                "max_steps_exceeded",
                f"Workflow exceeded {MAX_STEPS} steps",
            )
            self._repo.update_instance_status(
                firm_id, instance["id"], "failed",
                error_message="Max steps exceeded",
                failed_at=datetime.utcnow().isoformat(),
            )
            self._repo.log_execution(instance["id"], firm_id, "failed", {"error": "max_steps_exceeded"})
            return {"status": "failed", "instance_id": instance["id"], "error": "max_steps_exceeded"}

        self._repo.update_instance_status(
            firm_id, instance["id"], "completed",
            completed_at=datetime.utcnow().isoformat(),
            context_data=context,
        )
        self._repo.log_execution(instance["id"], firm_id, "completed", {"steps_executed": steps_executed})
        return {"status": "completed", "instance_id": instance["id"], "steps_executed": steps_executed}

    def _execute_step_with_retry(
        self,
        step: dict,
        instance: dict,
        context: dict,
        firm_id: str,
    ) -> tuple[dict, Optional[str]]:
        """Execute a step with up to MAX_RETRIES attempts on failure.

        Approval pauses (_ApprovalPause) and deterministic validation
        failures (WorkflowStepValidationError) are never retried — they
        bubble up immediately. Everything else logs a workflow_failure row
        per attempt and backs off exponentially. After all attempts are
        exhausted the last exception is re-raised to the caller.
        """
        last_error: Exception = RuntimeError("No attempt made")
        for attempt in range(MAX_RETRIES):
            try:
                result, next_step_id = self._execute_step(step, instance, context, firm_id)
                if attempt > 0:
                    self._repo.log_execution(
                        instance["id"], instance.get("firm_id", firm_id),
                        "step_retried_success",
                        {"step_id": step["id"], "step_name": step["name"], "attempt": attempt + 1},
                    )
                return result, next_step_id
            except (_ApprovalPause, _DelayPause):
                raise  # never retry a pause: an approval asked for, or a delay begun
            except WorkflowStepValidationError as exc:
                self._repo.log_failure(
                    instance.get("firm_id", firm_id), instance["id"], step["id"],
                    type(exc).__name__, str(exc), {"retryable": False},
                    retry_count=1,
                )
                raise  # deterministic — retrying can't change the outcome
            except Exception as exc:
                last_error = exc
                retry_delay = RETRY_DELAYS[attempt] if attempt < len(RETRY_DELAYS) else 8
                self._repo.log_failure(
                    instance.get("firm_id", firm_id),
                    instance["id"],
                    step["id"],
                    type(exc).__name__,
                    str(exc),
                    {"attempt": attempt + 1, "retry_delay_s": retry_delay},
                    retry_count=attempt + 1,
                )
                _logger.warning(
                    "WF step '%s' attempt %d/%d failed: %s — retrying in %ds",
                    step["name"], attempt + 1, MAX_RETRIES, exc, retry_delay,
                )
                if attempt < MAX_RETRIES - 1:
                    time.sleep(retry_delay)
        raise last_error

    def _execute_step(
        self,
        step: dict,
        instance: dict,
        context: dict,
        firm_id: str,
    ) -> tuple[dict, Optional[str]]:
        """Execute a single step. Returns (result_dict, next_step_id).

        For branch/condition steps next_step_id reflects the taken branch.
        Approval steps raise _ApprovalPause to halt execution.
        """
        step_type = step["step_type"]
        config = step.get("config", {})

        if step_type == "action" and config.get("action_type") in ai_steps.ACTIONS:
            self._prepare(step, config, instance, context, firm_id)     # always a pause: for the background, then for a person

        if step_type == "action":
            result = self._execute_action(config, instance, context, firm_id)
            return result, step.get("next_step_id")

        elif step_type in ("condition", "branch"):
            merged_data = {**context, **(instance.get("trigger_data") or {})}
            condition_matched = (self._ask(config["check"], instance, context, firm_id) if config.get("check")
                                 else self._evaluate_conditions(config.get("condition", {}), merged_data))
            next_id = (
                step.get("true_branch_step_id") if condition_matched
                else step.get("false_branch_step_id")
            )
            self._repo.log_execution(
                instance["id"], firm_id, "branch_taken",
                {
                    "step_id": step["id"],
                    "step_name": step["name"],
                    "condition_result": condition_matched,
                    "branch": "true" if condition_matched else "false",
                    "next_step_id": next_id,
                },
            )
            return {"branch_taken": "true" if condition_matched else "false", "next_step_id": next_id}, next_id

        elif step_type == "approval":
            due_hours = config.get("due_hours", 48)
            due_at = (datetime.utcnow() + timedelta(hours=due_hours)).isoformat()
            approval = self._repo.create_approval(
                firm_id=firm_id,
                instance_id=instance["id"],
                step_id=step["id"],
                step_name=step["name"],
                approver_role=config.get("approver_role", "Partner"),
                title=config.get("title", "Approval Required"),
                description=config.get("description", ""),
                context_data=context,
                due_at=due_at,
            )
            # The run stays AT this step while it waits, and carries what its
            # earlier steps produced. It used to record the step AFTER this one,
            # and an approval that is the last step has none: the field kept
            # the approval step's own id, so approving re-ran the approval,
            # created a second one, and the run never completed. Where to go on
            # is read from the step when the answer comes (resume_after_approval).
            # The context was not stored here at all, so what earlier steps made
            # (task ids) was gone by the time the approval was answered.
            self._repo.update_instance_status(
                firm_id, instance["id"],
                "waiting_approval",
                current_step_id=step["id"],
                context_data=dict(context),
            )
            raise _ApprovalPause(approval["id"])

        elif step_type == "delay":
            # A delay WAITS (POST-A-204). It used to log "delay_skipped" and carry straight on, so a workflow saved as "send the
            # reminder, wait two days, then escalate" escalated in the same second. The run now stops here, says when it may go on,
            # and the per-minute tick (`resume_due_delays`) takes it up from the step after this one once that moment has passed.
            raise _DelayPause(step["id"], _resume_moment(config, datetime.now(timezone.utc)))

        return {}, step.get("next_step_id")

    def _prepare(self, step: dict, config: dict, instance: dict, context: dict, firm_id: str) -> None:
        """A step the AI does (POST-A-051): what it made is put to a person, and the run waits for them. Raises, always.

        It runs in the background, a minute or so after the run reaches it: a run is often started by somebody uploading a file or by a client on the portal,
        and they are not kept waiting for an AI's answer. A failure is the step's own sentence and stops the run (`_run_from`); it is not tried three times over,
        because the AI's gateway has already tried again."""
        if not instance.get(IN_BACKGROUND):
            raise _DelayPause(step["id"], datetime.now(timezone.utc).isoformat(), here=True)
        action, params = config["action_type"], config.get("params") or {}
        prepare = outside.PREPARES.get(action)
        if prepare is None:
            raise WorkflowStepValidationError(f"This step is of a kind that is not carried out ({action}), so the run stopped here.")
        client_id = self._client_for(action, instance, context, firm_id)
        try:
            proposal = prepare(firm_id, client_id, params, {"instance": instance, "context": context, "due_day": self._task_due_date(params, instance, context)})
        except outside.NotYet:
            raise _DelayPause(step["id"], (datetime.now(timezone.utc) + timedelta(minutes=2)).isoformat(), here=True) from None
        approval = self._repo.create_approval(
            firm_id=firm_id, instance_id=instance["id"], step_id=step["id"], step_name=step["name"], approver_role=params.get("approver_role") or "Partner",
            title=step["name"], description="", context_data={**context, PROPOSAL: {**proposal, "action": action}},
            due_at=(datetime.now(timezone.utc) + timedelta(hours=48)).isoformat())
        self._repo.update_instance_status(firm_id, instance["id"], "waiting_approval", current_step_id=step["id"], context_data=dict(context))
        raise _ApprovalPause(approval["id"])

    def _carry_out(self, step: Optional[dict], instance: dict, context: dict, firm_id: str, approved: Optional[dict]) -> dict:
        """What an approval of an AI's work does: send the message as it was approved, or hand the approved words to the steps after. Nothing for a plain approval."""
        config = (step or {}).get("config") or {}
        action = config.get("action_type")
        if action not in ai_steps.ACTIONS:
            return {}
        carry = outside.CARRIES.get(action)
        if carry is None or not approved:
            raise WorkflowStepValidationError("What was approved is not on record, so nothing was done with it.")
        params = config.get("params") or {}
        return carry(firm_id, self._client_for(action, instance, context, firm_id), params,
                     {"instance": instance, "context": context, "due_day": self._task_due_date(params, instance, context)}, approved)

    @staticmethod
    def _task_due_date(params: dict, instance: dict, context: dict) -> Optional[str]:
        """The day a step's task is due: the date the step names, or, for a step that says `due_on_the_deadline` (the starter
        workflows started by a compliance deadline, POST-A-200), the due date of the obligation that started the run. A date
        that cannot be read is no date, never a guess."""
        if params.get("due_date"):
            return params.get("due_date")
        if not params.get("due_on_the_deadline"):
            return None
        day = _iso_day((instance.get("trigger_data") or {}).get("due_date") or context.get("due_date"))
        return day.isoformat() if day else None

    # Task priority CHECK vocabulary (migration 002) — clamp workflow params
    # so a template typo can't fail an otherwise-valid task insert.
    _TASK_PRIORITIES = {"low", "medium", "high", "critical"}
    _NOTIF_SEVERITIES = {"critical", "high", "medium", "low", "info"}

    @staticmethod
    def _client_named(instance: dict, context: dict) -> Optional[str]:
        return instance.get("client_id") or context.get("client_id") or (instance.get("trigger_data") or {}).get("client_id")

    def _client_for(self, action: str, instance: dict, context: dict, firm_id: str) -> str:
        """The client a step works on: the run's own, of the run's own firm. A step that has none fails in words, never quietly.

        Tenancy guard (R2.7 adversarial-review finding): a manual start accepts a caller-supplied, unvalidated trigger_data/client_id
        (routers/workflow_builder.py's POST .../trigger), and the task and document routes validate every client id against the caller's firm
        before they write, so this write path must too."""
        client_id = self._client_named(instance, context)
        if not client_id:
            # tasks.client_id is NOT NULL (migration 002), and nothing can be asked of or sent to nobody.
            raise WorkflowStepValidationError(
                f"{action} requires a client: the workflow instance has no client_id in its instance/trigger context")
        from repositories.client_repository import client_repo
        if not client_repo.find_by_id(client_id, firm_id):
            raise WorkflowStepValidationError(f"{action}: client {client_id} does not belong to firm {firm_id}")
        return client_id

    def _ask(self, check: str, instance: dict, context: dict, firm_id: str) -> bool:
        """The answer to a check, as things stand now. One nothing can answer fails the run: guessing either way would do the wrong work."""
        ask = outside.CHECKS.get(check)
        if ask is None:
            raise WorkflowStepValidationError(f"This workflow asks something that cannot be answered here ({check}).")
        return bool(ask(firm_id, self._client_named(instance, context), {"instance": instance, "context": context}))

    def _execute_action(self, config: dict, instance: dict, context: dict, firm_id: str) -> dict:
        """Carry out an action step and return what it did (F12: a real row through the repository or service the routes use, never an id made
        up for the log). An action nothing here carries out FAILS the run in words: a save refuses one (`domain/workflow/vocabulary`), and one
        stored before that rule was recorded as skipped, which left a run that had not done its work reading as completed."""
        action_type, params = config.get("action_type", ""), config.get("params", {})
        if action_type == "create_task":
            return self._create_task(params, instance, context, firm_id)
        if action_type == "send_notification":
            return self._send_notification({k: ai_steps.with_approved_words(v, context) for k, v in params.items()}, instance, firm_id)
        carry_out = outside.ACTIONS.get(action_type)
        if carry_out is None:
            raise WorkflowStepValidationError(f"This step is of a kind that is not carried out ({action_type or 'none named'}), so the run stopped here.")
        return carry_out(firm_id, self._client_for(action_type, instance, context, firm_id), params,
                         {"instance": instance, "context": context, "due_day": self._task_due_date(params, instance, context)})

    def _create_task(self, params: dict, instance: dict, context: dict, firm_id: str) -> dict:
        client_id = self._client_for("create_task", instance, context, firm_id)
        from repositories.task_repository import task_repo
        priority = params.get("priority", "medium")
        if priority not in self._TASK_PRIORITIES:
            priority = "medium"
        task_fields = {
            "firm_id": firm_id,
            "client_id": client_id,
            "title": ai_steps.with_approved_words(params.get("title", "Workflow Task"), context)[:TASK_TITLE_LIMIT],
            "description": ai_steps.with_approved_words(params.get("description"), context)
                or f"Created by workflow instance {instance['id']}",
            "status": "todo",
            "priority": priority,
            "due_date": self._task_due_date(params, instance, context),
            "completed_at": None,
        }
        # A step that says how long its task takes — `estimated_minutes`, or
        # `estimated_hours` as the starter workflows write it — hands that to
        # the task it makes. An unusable figure is dropped, never stored as 0.
        from domain.practice import task_estimate
        estimate = (task_estimate.clean_minutes(params.get("estimated_minutes"))
                    or task_estimate.minutes_from_hours(params.get("estimated_hours")))
        if estimate is not None:
            task_fields["estimated_minutes"] = estimate
        task = task_repo.create(task_fields)
        _logger.info("WF: created task %s ('%s') for firm %s",
                     task["id"], task["title"], firm_id)
        return {"task_id": task["id"], "title": task["title"]}

    def _send_notification(self, params: dict, instance: dict, firm_id: str) -> dict:
        from repositories.notifications_repository import notifications_repo
        severity = params.get("severity", "info")
        if severity not in self._NOTIF_SEVERITIES:
            severity = "info"
        # Same tenancy guard as a client's: a caller-controlled user_id
        # must belong to this firm, or a notification could be addressed
        # to another firm's user.
        user_id = params.get("user_id")
        if user_id:
            from repositories.user_repository import user_repo
            target_user = user_repo.find_by_id(user_id, firm_id=firm_id)
            if not target_user or target_user.get("firm_id") != firm_id:
                raise WorkflowStepValidationError(
                    f"send_notification: user {user_id} not found in firm {firm_id}"
                )
        notif = notifications_repo.create({
            "firm_id": firm_id,
            "client_id": instance.get("client_id"),
            "user_id": user_id,
            # 'workflow' added to notifications.type CHECK by migration 157
            "type": "workflow",
            "title": params.get("title", "Workflow notification"),
            "body": params.get("message") or params.get("body") or "",
            "severity": severity,
            "action_url": params.get("action_url"),
        })
        _logger.info("WF: created notification %s for firm %s", notif["id"], firm_id)
        return {"notification_id": notif["id"]}

    # ── Resume after approval ─────────────────────────────────────────────────

    def resume_after_approval(
        self,
        firm_id: str,
        instance_id: str,
        approved: bool,
        user_id: str,
        approval_step_id: Optional[str] = None,
        proposal: Optional[dict] = None,
    ) -> Optional[dict]:
        """Continue workflow execution after an approval decision. `proposal` is what an AI step made, as it was approved (POST-A-051): the
        approval is what sends it, or hands its words to the steps after, and the run stops in words where that could not be done.

        If rejected the instance is cancelled. If approved, execution goes on
        from the step AFTER the approval, through the same loop a fresh run uses
        (`_run_from`): its steps are logged, `current_step_id` follows them, and
        a run that has no step after the approval is COMPLETE.

        Which step the run was paused at is read from its own action log (the
        step whose log says "paused"), not from `current_step_id`: that field
        held the step AFTER the approval for as long as there was one and the
        approval step itself when there was not, so it could not say which.
        `approval_step_id` (the answered approval's own step) is the second
        source, for a run with no such log; the last resort is `current_step_id`
        as the step to go on at, which is what a run paused by the older code
        recorded.
        """
        instance = self._repo.get_instance(firm_id, instance_id)
        if not instance or instance["status"] != "waiting_approval":
            return None

        if not approved:
            self._repo.update_instance_status(firm_id, instance_id, "cancelled")
            self._repo.log_execution(
                instance_id, firm_id, "cancelled",
                {"reason": "approval_rejected", "by": user_id},
            )
            return instance

        template = self._repo.get_template(firm_id, instance["template_id"])
        if not template:
            return None

        self._repo.update_instance_status(firm_id, instance_id, "running")
        self._repo.log_execution(instance_id, firm_id, "approved", {"by": user_id})

        steps = self._repo.list_steps(template["id"])
        step_map: dict[str, dict] = {s["id"]: s for s in steps}
        logs = self._repo.list_action_logs(instance_id)
        paused = [log for log in logs if log.get("status") == "paused"]
        approval_step = step_map.get(str(paused[-1].get("step_id") if paused else approval_step_id))
        context = dict(instance.get("context_data") or {})
        decided = {"decision": "approved", "approved_by": user_id}
        try:
            done = self._carry_out(approval_step, instance, context, firm_id, proposal)
        except Exception as exc:  # noqa: BLE001 — whatever stopped it, the run says so and does not go on as if it were done
            return self._approved_and_not_done(instance, firm_id, paused, decided, exc)
        outcome = "skipped" if done.pop("_action_status", None) == "skipped" else "success"
        context.update(done)
        if paused:
            # The approval step is done now: say so in its log, so the run's
            # history does not end with a step "paused" on a finished run.
            self._repo.update_action_log(
                paused[-1]["id"], outcome, result_data={**decided, **done},
                firm_id=firm_id, instance_id=instance_id,
            )
        if approval_step:
            after = approval_step.get("next_step_id")
            current_step = step_map.get(after) if after else None
        else:
            current_step = step_map.get(str(instance.get("current_step_id")))

        # What the run has already done is what it may not do again, and what it
        # has already spent of its step budget.
        visited = {log["step_id"] for log in logs if log.get("step_id")}
        self._run_from(instance, steps, current_step, context, firm_id,
                       visited=visited, steps_executed=len(logs))
        return {**(self._repo.get_instance(firm_id, instance_id) or instance), "done": done}

    def _approved_and_not_done(self, instance: dict, firm_id: str, paused: list[dict], decided: dict, exc: Exception) -> dict:
        """The run of an approval that was given and could not be carried out (a message nobody could be sent): it stops, and says why."""
        _logger.exception("What an approval settled could not be carried out")
        why = str(exc) if isinstance(exc, WorkflowStepValidationError) else "What was approved could not be carried out, so the run stopped here."
        if paused:
            self._repo.update_action_log(paused[-1]["id"], "failed", result_data=decided, error_message=why, firm_id=firm_id, instance_id=instance["id"])
        self._repo.update_instance_status(firm_id, instance["id"], "failed", failed_at=datetime.now(timezone.utc).isoformat(), error_message=why)
        self._repo.log_execution(instance["id"], firm_id, "failed", {"error": why})
        return self._repo.get_instance(firm_id, instance["id"]) or instance

    # ── Resume after a delay ──────────────────────────────────────────────────

    def resume_due_delays(self, waiting_runs: list[dict], now: Optional[datetime] = None) -> list[dict]:
        """Take up every run of `waiting_runs` whose delay has passed, from the step after the delay (POST-A-204). The per-minute
        tick reads the waiting runs of every firm (`workflow_repo.list_waiting_delays`, the one read across firms, made where the
        scheduler's other cross-firm reads are) and hands them here; everything this then reads or writes names the run's firm.

        A run is CLAIMED before it is resumed: its status moves from waiting to running only where it is still waiting, so two
        ticks on two instances cannot both resume it. It then goes on through the same loop a fresh run uses (`_run_from`), with
        what it has already done and spent carried over, exactly as a run resumed after an approval does. A run whose workflow
        has been deleted fails in words instead of waiting for ever."""
        now = now or datetime.now(timezone.utc)
        out: list[dict] = []
        asked = 0
        for waiting in waiting_runs:
            resume_at = (waiting.get("context_data") or {}).get(RESUME_AT)
            moment = _parse_moment(resume_at)
            if moment is not None and moment > now:
                continue
            firm_id, instance_id = waiting["firm_id"], waiting["id"]
            here = bool((waiting.get("context_data") or {}).get(RESUME_HERE))
            if here and asked >= AI_STEPS_A_TICK:
                continue                                    # the next tick takes it: an AI's answers must not hold up everything else that waits
            asked += here
            if not self._repo.claim_instance(firm_id, instance_id, WAITING_DELAY, "running"):
                continue
            if moment is None:
                # The delay step writes the moment itself, so one that cannot be read is a damaged row; skipped, it would wait for
                # ever with nothing said, so the run is stopped in words instead.
                self._repo.update_instance_status(firm_id, instance_id, "failed", failed_at=datetime.now(timezone.utc).isoformat(),
                                                  error_message="The moment this run was waiting until cannot be read, so it was "
                                                                "stopped rather than left waiting.")
                out.append({"status": "failed", "instance_id": instance_id})
                continue
            template = self._repo.get_template(firm_id, waiting["template_id"])
            if not template:
                self._repo.update_instance_status(firm_id, instance_id, "failed", failed_at=datetime.now(timezone.utc).isoformat(),
                                                  error_message="The workflow this run belongs to no longer exists.")
                out.append({"status": "failed", "instance_id": instance_id})
                continue
            steps = self._repo.list_steps(template["id"])
            step_map: dict[str, dict] = {s["id"]: s for s in steps}
            logs = self._repo.list_action_logs(instance_id)
            paused = [log for log in logs if log.get("status") == "paused"]
            if paused:
                self._repo.update_action_log(paused[-1]["id"], "success", result_data={"waited_until": resume_at},
                                             firm_id=firm_id, instance_id=instance_id)
            delay_key = paused[-1].get("step_id") if paused else waiting.get("current_step_id")
            delay_step = step_map.get(str(delay_key)) if delay_key else None
            after = (delay_step or {}).get("next_step_id")
            current_step = delay_step if here else (step_map.get(after) if after else None)
            context = {k: v for k, v in (waiting.get("context_data") or {}).items() if k not in (RESUME_AT, RESUME_HERE)}
            self._repo.log_execution(instance_id, firm_id, "delay_resumed", {"resume_at": resume_at})
            visited = {log["step_id"] for log in logs if log.get("step_id")} - ({delay_step["id"]} if here and delay_step else set())
            out.append(self._run_from({**waiting, IN_BACKGROUND: True}, steps, current_step, context, firm_id,
                                      visited=visited, steps_executed=len(logs)))
        return out


#: The status of a run that is waiting out a delay step, and the key in its context that says until when (an ISO moment in UTC).
WAITING_DELAY = "waiting_delay"
RESUME_AT = "_resume_at"
#: In that context: the run goes on AT the step it stopped at, which is one the background does (POST-A-051), and not at the one after.
RESUME_HERE = "_resume_here"
#: The most AI steps one tick begins: each may take half a minute, and the tick also starts what is due.
AI_STEPS_A_TICK = 5
#: On the run handed to the steps by the minute tick, never stored: this is the background, where an AI step may take its time.
IN_BACKGROUND = "_in_background"
#: In an approval's context: what the AI prepared, as the person is shown it.
PROPOSAL = "proposal"
#: The most a task's title holds once an earlier step's words are put in it.
TASK_TITLE_LIMIT = 300
#: The longest a delay may wait. A year: a figure past it is a typing mistake, not a plan.
MAX_DELAY_HOURS = 24 * 366


def _resume_moment(config: dict, now: datetime) -> str:
    """When a delay step may go on: now plus its hours, as an ISO moment in UTC. A delay that is not a number of hours above zero
    and at most a year is refused in words (a template saved before the model checked it can still hold one)."""
    raw = config.get("delay_hours", 1)
    try:
        hours = float(raw)
    except (TypeError, ValueError):
        hours = float("nan")
    if isinstance(raw, bool) or not (0 < hours <= MAX_DELAY_HOURS):
        raise WorkflowStepValidationError(
            f"A delay step waits a number of hours above zero and at most a year; this one says {raw!r}.")
    return (now + timedelta(hours=hours)).isoformat()


def _parse_moment(value: Any) -> Optional[datetime]:
    try:
        moment = datetime.fromisoformat(str(value))
    except (TypeError, ValueError):
        # no moment: the tick then stops the run in words (resume_due_delays), never leaves it waiting unseen
        return None
    return moment if moment.tzinfo else moment.replace(tzinfo=timezone.utc)


class _DelayPause(Exception):
    """Raised to halt a run at a delay step until its moment has passed."""
    def __init__(self, step_id: str, resume_at: str, *, here: bool = False) -> None:
        self.step_id, self.resume_at, self.here = step_id, resume_at, here
        super().__init__(f"Waiting until {resume_at}")


class _ApprovalPause(Exception):
    """Raised to halt workflow execution pending approval."""
    def __init__(self, approval_id: str) -> None:
        self.approval_id = approval_id
        super().__init__(f"Waiting for approval: {approval_id}")


class WorkflowStepValidationError(Exception):
    """Deterministic, input-validation-style step failure (e.g. a required
    client_id is missing, or a caller-supplied id doesn't belong to this
    firm). Retrying can never fix this — the same input produces the same
    error every time — so _execute_step_with_retry re-raises it immediately
    instead of burning RETRY_DELAYS (2s/4s/8s) and writing MAX_RETRIES
    duplicate workflow_failures rows for one failure (R2.7 adversarial-review
    finding)."""


workflow_engine = WorkflowEngineV2()

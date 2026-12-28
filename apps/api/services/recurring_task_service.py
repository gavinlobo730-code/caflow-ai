"""
Recurring task generation service.
Scans active recurring configs and generates tasks for those due today or past due.
Ensures idempotency by checking last_generated_at, and by CLAIMING a config before its task is written: the config is moved to its next due
date only where it still holds the date this run read, so two runs at once (the nightly one and a person pressing "Make due tasks now") cannot
both make the task. The dates are `domain/practice/recurring_task_dates` (POST-B-334).
"""
import logging
from domain.practice import recurring_task_dates, task_estimate
from datetime import date, datetime, timezone
from typing import Optional
from core.authz import member_reaches_client, of_client
from core.ist_clock import ist_today, ist_date_of
from core import db_provider


logger = logging.getLogger("caflow.services")


_get_db = db_provider.request_db


def _is_already_generated_today(config: dict) -> bool:
    """
    Check if a task was already generated today for this config.
    Ensures idempotency.
    """
    last_generated = config.get("last_generated_at")
    if not last_generated:
        return False

    try:
        stamped = datetime.fromisoformat(last_generated.replace('Z', '+00:00'))
        # THE TWO DATES MUST BE IN THE SAME ZONE, AND THEY WERE NOT.
        #
        # `last_generated_at` is a timestamptz, so PostgREST hands it back in
        # UTC, and `.date()` on it is the UTC calendar date. `ist_today()` is
        # the INDIAN calendar date. Between 18:30 and 24:00 UTC — which is
        # 00:00 to 05:30 IST the following day — those are different days, so
        # the comparison said "not generated today" about a config generated
        # minutes earlier and the sweep generated the task AGAIN.
        #
        # IST is the right "today" to keep: a recurring task is due on the
        # firm's day, not on UTC's. So the STAMP moves into IST rather than
        # the comparison moving out of it.
        #
        # A naive value is read as UTC, which is what it is: everything that
        # writes this column writes `datetime.now(timezone.utc)`, and reading
        # a naive stamp as local time would re-open the same gap on any host
        # not set to UTC.
        return ist_date_of(stamped) == ist_today()
    except Exception:
        return False


def _who_takes_it(config: dict, users: list[dict], assignee_id: Optional[str]) -> Optional[str]:
    """`assignee_id` when that person can do the work: a member of the firm whose access is not suspended and who can open the client. Otherwise
    None, and the task is made with nobody on it, so it shows as unassigned to whoever hands out the work instead of sitting with a person who
    cannot open it. An empty `users` (the read failed, or a run with no team list) decides nothing."""
    if not assignee_id or not users:
        return assignee_id
    member = next((u for u in users if str(u.get("id")) == str(assignee_id)), None)
    if member is None or member.get("is_active") is False or not member_reaches_client(member, config.get("client_id"), config["firm_id"]):
        logger.warning("Recurring config %s names somebody who cannot take its task; the task is made unassigned", config.get("id"))
        return None
    return assignee_id


def _assignee(config: dict) -> Optional[str]:
    """The person an assignment rule names, else the one the config names, when that person can take the task."""
    from repositories.assignment_rule_repository import assignment_rule_repo
    from repositories.user_repository import user_repo

    assignee_id = config.get("assignee_id")
    available_users: list[dict] = []
    try:
        available_users = user_repo.find_all(firm_id=config["firm_id"]) or []
        if available_users:
            evaluated_assignee = assignment_rule_repo.evaluate_rules(
                firm_id=config["firm_id"],
                recurring_config_id=config["id"],
                available_users=available_users
            )
            if evaluated_assignee:
                assignee_id = evaluated_assignee
    except Exception as e:
        # The config's own assignee is the fallback.
        logger.warning(f"Failed to evaluate rules for config {config['id']}: {str(e)}")
    return _who_takes_it(config, available_users, assignee_id)


def _what_the_task_says(db, config: dict) -> tuple:
    """(title, description, priority, estimated hours): the config's own words, and the template's where the config gives none."""
    title = config.get("title")
    description = config.get("description")
    priority = config.get("priority", "medium")
    estimated_hours = None
    if config.get("template_id"):
        try:
            tpl_result = db.table("task_templates").select("name, description, default_priority, estimated_hours").eq("id", config["template_id"]).or_(
                f"firm_id.eq.{config['firm_id']},firm_id.is.null"
            ).maybe_single().execute()
            if tpl_result.data:
                tpl = tpl_result.data
                title = title or tpl.get("name")
                description = description or tpl.get("description")
                priority = priority or tpl.get("default_priority", "medium")
                estimated_hours = tpl.get("estimated_hours")
        except Exception as e:
            logger.warning(f"Failed to load template {config.get('template_id')}: {str(e)}")
    return title, description, priority, estimated_hours


def _record_and_tell(config: dict, created_task: dict, title: str, assignee_id: Optional[str]) -> None:
    """The task's own history says where it came from, and the person it is given to is told. Neither undoes a task that was made."""
    from repositories.task_extras_repository import task_extras_repo
    from repositories.user_repository import user_repo

    try:
        task_extras_repo.log_event(
            task_id=created_task["id"],
            event_type="created",
            firm_id=config["firm_id"],
            actor_name="Recurring Engine",
            new_value={
                "source": "recurring",
                "config_id": config["id"],
                "frequency": config["frequency"],
                "title": title,
            },
        )
    except Exception as e:
        logger.warning(f"Failed to log timeline event for task {created_task['id']}: {str(e)}")

    if not assignee_id:
        return
    try:
        from services.notification_service import notification_service
        assignee = user_repo.find_by_id(assignee_id, firm_id=config["firm_id"])
        if assignee:
            notification_service.notify_recurring_generated(
                task=created_task,
                assignee_user=assignee,
                template_name=config.get("title") or title,
            )
    except Exception as e:
        logger.warning(f"Failed to create notification for task {created_task['id']}: {str(e)}")


def _claim(db, config: dict, due: date, now: str) -> bool:
    """Move the config on to its next due date, only where it still holds the date this run read. False when another run has already moved it."""
    anchor = date.fromisoformat(str(config.get("anchor_date") or config["next_due_date"])[:10])
    following = recurring_task_dates.next_after(config["frequency"], anchor, due)
    done = of_client(db_provider.privileged_for(db).table("task_recurring_configs").update({
        "next_due_date": following.isoformat(),
        "last_generated_at": now,
    }).eq("id", config["id"]).eq("firm_id", config["firm_id"]).eq("next_due_date", config["next_due_date"]), config.get("client_id")).execute()
    return bool(getattr(done, "data", None))


def _give_back(db, config: dict) -> None:
    """The task was not written, so the config goes back to the date it held and the next run tries again."""
    of_client(db_provider.privileged_for(db).table("task_recurring_configs").update({
        "next_due_date": config["next_due_date"],
        "last_generated_at": config.get("last_generated_at"),
    }).eq("id", config["id"]).eq("firm_id", config["firm_id"]), config.get("client_id")).execute()


def generate_due_recurring_tasks(firm_id: Optional[str] = None,
                                 allowed_client_ids: Optional[set] = None) -> list[dict]:
    """
    Generate tasks for all active recurring configs where next_due_date <= today.
    Uses assignment rules to determine assignee. Falls back to config.assignee_id if no rules match.
    One task per config per run: the latest due date that has passed, then the first after today (POST-B-334).
    Idempotent: skips configs that were already generated today.

    Args:
        firm_id: Optional firm ID to limit generation to a specific firm.
        allowed_client_ids: Optional set of client ids to confine generation
            to. None means every client in the firm (a firm-wide role, or
            the nightly cron), which is the single-pass behaviour this
            always had.

    Returns:
        list[dict] - List of created task objects.
    """
    db = _get_db()
    today = ist_today()
    created_tasks = []

    # Query all active configs with next_due_date <= today
    query = db.table("task_recurring_configs").select("*").eq("is_active", True).lte("next_due_date", today.isoformat())
    if firm_id:
        query = query.eq("firm_id", firm_id)
    result = query.execute()
    configs = result.data or []

    if allowed_client_ids is not None:
        # A config with no client is a FIRM-level recurring task -- it sits in
        # nobody's book in particular, so a narrowed run must still generate it
        # rather than quietly stop producing it. Same rule as
        # core.authz.filter_by_client, which keeps rows with no client_id.
        # Filtered here rather than in the query because PostgREST's `in_`
        # cannot match NULL, so pushing it down would drop exactly those rows.
        configs = [c for c in configs
                   if not c.get("client_id")
                   or str(c["client_id"]) in allowed_client_ids]

    for config in configs:
        try:
            # Idempotency check: skip if already generated today
            if _is_already_generated_today(config):
                logger.info(f"Skipping config {config['id']} - already generated today")
                continue

            title, description, priority, estimated_hours = _what_the_task_says(db, config)

            if not title:
                logger.warning(f"Skipping config {config['id']} - no title found")
                continue

            now = datetime.now(timezone.utc).isoformat()
            stored_next = date.fromisoformat(str(config["next_due_date"])[:10])
            anchor = date.fromisoformat(str(config.get("anchor_date") or config["next_due_date"])[:10])
            due = recurring_task_dates.due_by(config["frequency"], anchor, stored_next, today)
            if due is None:
                continue

            assignee_id = _assignee(config)

            if not _claim(db, config, due, now):
                logger.info("Skipping config %s - another run has already made its task", config["id"])
                continue

            # Create the task
            task_data = {
                "firm_id": config["firm_id"],
                "client_id": config.get("client_id"),
                "title": title,
                "description": description,
                "status": "todo",
                "priority": priority,
                "assigned_to": assignee_id,
                "assignee_id": assignee_id,
                "due_date": due.isoformat(),
                "completed_at": None,
                "created_at": now,
                "updated_at": now,
            }

            # The template's own estimate travels with the task it generates (one
            # rule, `domain/practice/task_estimate`); no template, or none on it,
            # adds no key rather than a 0.
            estimate = task_estimate.minutes_from_hours(estimated_hours)
            if estimate is not None:
                task_data["estimated_minutes"] = estimate

            try:
                task_result = db.table("tasks").insert(task_data).execute()
            except Exception:
                _give_back(db, config)
                raise
            if task_result.data:
                created_task = task_result.data[0]
                created_tasks.append(created_task)
                logger.info(f"Created recurring task {created_task['id']} from config {config['id']}")

                _record_and_tell(config, created_task, title, assignee_id)

        except Exception as e:
            logger.error(f"Error processing config {config.get('id')}: {str(e)}", exc_info=True)
            # Continue with next config despite error

    logger.info(f"Recurring task generation completed: {len(created_tasks)} tasks created" + (f" for firm {firm_id}" if firm_id else ""))
    return created_tasks

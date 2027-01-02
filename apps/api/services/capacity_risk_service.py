"""
Fetches what `domain/practice/capacity_risk` needs, and decides none of it.

THREE READS, EACH BOUNDED BY THE WINDOW. Open tasks with a due date inside the
next quarter, unfiled compliance obligations in the same window, and the firm's
own capacity rows — none of them proportional to transaction volume, and the
tasks read carries `workflow_step_id` so the one effort estimate this product
actually records can be resolved without a fourth query per task.

THE EFFORT ESTIMATE IS THE TASK'S OWN, AND IT MAY BE ABSENT, AND THAT IS THE POINT.
`tasks.estimated_minutes` (migration 452) is where effort lives, copied at
creation from the template or workflow step a task was made from
(`domain/practice/task_estimate`). Until then `tasks` carried none, and the one
estimate this product recorded sat on `workflow_steps` behind a
`workflow_step_id` that nothing writes, so the forecast said "no effort
estimates recorded" for practically every firm.

That join is KEPT, as a fallback only: a task with no estimate of its own but a
workflow step that has one still resolves, looked up for the steps actually
referenced by tasks that NEED it — a bounded `.in_` over the distinct ids, not
one read per task. A task with neither simply carries None, which the domain
module counts rather than averages over.
"""
from __future__ import annotations

import logging
from datetime import date, timedelta
from typing import Optional

from core import db_errors
from core.authz import filter_by_client
from core.db_paging import fetch_all
from core.ist_clock import ist_today
from domain.practice import capacity_risk as rule
from domain.practice import obligation_estimate, task_estimate
from repositories.compliance_effort_repository import compliance_effort_repo
from domain.risk.register import SETTLED_FILING_STATUSES
from domain.practice.compliance_overdue import as_calendar_entry

#: Statuses that mean the work is done. Everything else is outstanding —
#: written this way round rather than as a list of live statuses, because
#: migration 002's CHECK carries five and a sixth added later must default to
#: "still to do" rather than silently vanishing from the forecast.
_TASK_DONE = frozenset({"completed", "cancelled"})

#: The calendar words that mean nothing is owed: filed, and 'na', the CA saying the obligation does not apply to this client, which is a
#: decision and not a gap. THE SAME PAIR THE RISK REGISTER SETTLES ON, taken from it and not written a second time (POST-A-208). An
#: obligation's state reaches them through `compliance_overdue.calendar_filing_status` (POST-B-326).
_COMPLIANCE_SETTLED = SETTLED_FILING_STATUSES

_logger = logging.getLogger("caflow.capacity_risk")


def _stated_hours(firm_id: str) -> dict[str, float]:
    """What the firm says one filing of each kind takes (POST-A-212), as hours by kind.

    THE CODE DEPLOYS BEFORE ITS MIGRATION. Render serves a push to `main` while the job that applies migration 671 is still waiting on
    the tests, so for a while this database has no `compliance_effort_estimates`. In that window the forecast answers as it did before
    the table existed (no kind has a figure, so every obligation not worked as a task is an item without an estimate) and says so at
    ERROR, rather than failing the whole forecast over the newer half of it. Only "the table is not there" is read that way
    (`core.db_errors.is_missing_store`): any other failure (the database unreachable, a refusal) is raised, because an unread figure
    is not a figure of nothing."""
    try:
        rows = compliance_effort_repo.find_all(firm_id=firm_id)
    except Exception as exc:                                    # noqa: BLE001
        if not db_errors.is_missing_store(exc):
            raise
        _logger.error("the filing-effort estimates are NOT read: this database has no compliance_effort_estimates (migration 671 has "
                      "not been applied), so every obligation not worked as a task counts as an item without an estimate. %s", exc)
        return {}
    return obligation_estimate.hours_by_type(rows)


def _effort_by_step(db, step_ids: list[str]) -> dict[str, float]:
    """`workflow_steps.estimated_hours` for the steps some task references."""
    out: dict[str, float] = {}
    for i in range(0, len(step_ids), 200):
        rows = (db.table("workflow_steps")
                .select("id, estimated_hours")
                .in_("id", step_ids[i:i + 200])
                .execute().data) or []
        for r in rows:
            if r.get("estimated_hours") is not None:
                out[str(r["id"])] = float(r["estimated_hours"])
    return out


def capacity_risk(db, current_user: dict, *,
                  weeks_ahead: int = rule.DEFAULT_WEEKS_AHEAD,
                  today: Optional[date] = None) -> dict:
    firm_id = current_user.get("firm_id")
    today = today or ist_today()
    window_end = (rule.monday_of(today) + timedelta(weeks=weeks_ahead)).isoformat()

    # ── tasks ────────────────────────────────────────────────────────────────
    # PAGED: a firm's open task list crosses PostgREST's ~1000-row cap on any
    # real book, and a truncated read reports a quiet quarter. `id` is in the
    # projection because it is fetch_all's cursor; `client_id` because
    # filter_by_client narrows this firm-wide read to the caller's own book.
    tasks = fetch_all(
        lambda: db.table("tasks")
        .select("id, due_date, status, client_id, workflow_step_id, title, estimated_minutes, compliance_record_id")
        .eq("firm_id", firm_id)
        .lt("due_date", window_end),
        label="capacity_risk_service.tasks")
    tasks = [t for t in filter_by_client(current_user, tasks)
             if (t.get("status") or "") not in _TASK_DONE]

    # Only a task with NO estimate of its own needs the step lookup: its own
    # figure is the one a person sees on the task and the one a later edit to a
    # workflow step must not silently change.
    step_ids = sorted({str(t["workflow_step_id"]) for t in tasks
                       if t.get("workflow_step_id")
                       and task_estimate.clean_minutes(t.get("estimated_minutes")) is None})
    effort = _effort_by_step(db, step_ids) if step_ids else {}

    # ── the undated backlog, which the window read CANNOT see ────────────────
    # `.lt("due_date", ...)` excludes NULLs, so a task nobody dated is absent
    # from the fetch above — and `CapacityRisk.undated_items` would be a
    # structural zero reading as "everything is dated", the `capital_wip`
    # shape. Its own bounded read, `is null`, rather than dropping the filter
    # above and narrowing in Python: that would make the main read
    # proportional to the whole task history.
    undated = fetch_all(
        lambda: db.table("tasks")
        .select("id, status, client_id")
        .eq("firm_id", firm_id)
        .is_("due_date", "null"),
        label="capacity_risk_service.undated")
    undated_count = sum(1 for t in filter_by_client(current_user, undated)
                        if (t.get("status") or "") not in _TASK_DONE)

    items: list[rule.DueItem] = []
    #: The obligations an open task in the list above is working (`tasks.compliance_record_id`, migration 003).
    worked_as_tasks: set[str] = set()
    for t in tasks:
        if t.get("compliance_record_id"):
            worked_as_tasks.add(str(t["compliance_record_id"]))
        step = t.get("workflow_step_id")
        own = task_estimate.hours_from_minutes(t.get("estimated_minutes"))
        items.append(rule.DueItem(
            due_date=t.get("due_date") or "",
            source="task",
            effort_hours=own if own is not None
            else (effort.get(str(step)) if step else None),
            label=t.get("title"),
        ))

    # ── compliance obligations ───────────────────────────────────────────────
    # The obligation store, the one deadline list (POST-B-326): this read `compliance_calendar`, a second table nothing kept in step
    # with it, so the forecast counted a different population from the one Deadlines shows. A deleted obligation owes nothing.
    obligations = fetch_all(
        lambda: db.table("compliance_records")
        .select("id, due_date, status, client_id, obligation_type, compliance_type")
        .eq("firm_id", firm_id)
        .is_("deleted_at", "null")
        .lt("due_date", window_end),
        label="capacity_risk_service.compliance")
    obligations = [o for o in (as_calendar_entry(r) for r in filter_by_client(current_user, obligations))
                   if (o.get("filing_status") or "") not in _COMPLIANCE_SETTLED]

    # ONE PIECE OF WORK, NOT TWO. A task naming the obligation (`tasks.compliance_record_id`) means it is already being worked as a task
    # that is in the list above — counting both would double every GSTR-1 in the forecast, which is the biggest population. The fold is
    # COUNTED, not silent: a partner comparing this with the deadline list would otherwise read the difference as the forecast being short.
    # What the firm itself says one filing of each kind takes (POST-A-212, migration 671). An obligation worked as a task is counted by
    # that task's own estimate above and never here; a kind the firm has not stated stays None, which the rule counts and never averages.
    stated = _stated_hours(firm_id)
    folded = 0
    for o in obligations:
        if str(o.get("id")) in worked_as_tasks:
            folded += 1
            continue
        items.append(rule.DueItem(
            due_date=o.get("due_date") or "",
            source="compliance",
            effort_hours=stated.get(str(o.get("compliance_type") or "")),   # None unless the firm stated it for this kind
            label=o.get("compliance_type"),
        ))

    # ── the team ─────────────────────────────────────────────────────────────
    users = (db.table("users").select("id, is_active")
             .eq("firm_id", firm_id).execute().data) or []
    active = [u for u in users if u.get("is_active") is not False]
    caps = (db.table("user_capacity").select("user_id, weekly_capacity_hours")
            .eq("firm_id", firm_id).execute().data) or []
    hours_by_user = {str(c["user_id"]): int(c["weekly_capacity_hours"]) for c in caps}
    recorded = [hours_by_user[str(u["id"])] for u in active if str(u["id"]) in hours_by_user]

    # The undated tasks are handed in as items with no date; the rule counts
    # them and places none, which is where that decision belongs.
    items.extend(rule.DueItem(due_date="", source="task")
                 for _ in range(undated_count))

    answer = rule.forecast(
        items,
        today=today,
        people=len(active),
        # Only what somebody recorded. A member with no capacity row is counted
        # beside the total and was given forty hours until POST-A-998.
        configured_weekly_hours=sum(recorded) if recorded else None,
        people_without_hours=len(active) - len(recorded),
        obligations_folded_into_tasks=folded,
        weeks_ahead=weeks_ahead,
    )
    return as_payload(answer)


def as_payload(answer: rule.CapacityRisk) -> dict:
    return {
        "weeks": [
            {
                "week_start": w.week_start,
                "items_due": w.items_due,
                "tasks_due": w.tasks_due,
                "compliance_due": w.compliance_due,
                "estimated_hours": w.estimated_hours,
                "items_without_an_estimate": w.items_without_an_estimate,
                "vs_median_pct": w.vs_median_pct,
                "is_peak": w.is_peak,
            }
            for w in answer.weeks
        ],
        "overdue_items": answer.overdue_items,
        "overdue_tasks": answer.overdue_tasks,
        "overdue_compliance": answer.overdue_compliance,
        "undated_items": answer.undated_items,
        "obligations_folded_into_tasks": answer.obligations_folded_into_tasks,
        "median_week_items": answer.median_week_items,
        "peak_weeks": list(answer.peak_weeks),
        "people": answer.people,
        "configured_weekly_hours": answer.configured_weekly_hours,
        "people_without_hours": answer.people_without_hours,
        "peak_multiple": rule.PEAK_MULTIPLE,
        "not_forecast": list(answer.not_forecast),
    }

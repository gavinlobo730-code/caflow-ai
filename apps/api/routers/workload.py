import logging
from typing import Optional
from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from models.common import api_response
from core.permissions import rbac
from core.authz import filter_by_client
from domain.practice import obligation_estimate, task_estimate
from domain.practice.compliance_overdue import obligation_kind
from repositories.compliance_effort_repository import compliance_effort_repo
from core.db_paging import fetch_all
from repositories.capacity_repository import capacity_repo
from services import capacity_risk_service

from datetime import timedelta
from core.ist_clock import ist_today
from core import db_provider

_logger = logging.getLogger("caflow.workload")
router = APIRouter(prefix="/api/workload", tags=["workload"])

#: How many of a person's open tasks ride on their card, and how many unassigned
#: ones ride on the page. The COUNTS are always the whole truth; the lists are
#: what a person can act on from one screen, so the payload is proportional to
#: the answer and not to the size of the firm's task history.
OPEN_TASKS_SHOWN_PER_MEMBER = 8
UNASSIGNED_TASKS_SHOWN = 50

_OPEN_TASK_FIELDS = ("id", "title", "client_id", "due_date", "priority", "status",
                     "estimated_minutes")


def _open_task_row(t: dict) -> dict:
    """The part of an open task a person allocating work needs to see."""
    return {k: t.get(k) for k in _OPEN_TASK_FIELDS}


def _by_urgency(tasks: list[dict]) -> list[dict]:
    """Earliest due first, undated last, id as the tie-break so the same list
    comes back in the same order on every read."""
    return sorted(tasks, key=lambda t: (t.get("due_date") is None,
                                        t.get("due_date") or "", str(t.get("id") or "")))


# sweep-team-hub-04: this router reads `public.users` to build the firm's
# roster (get_team_workload). Under USE_USER_JWT,
# get_supabase() returns the CALLER's own JWT client, and `users`' RLS
# SELECT policy (`users_own_row_select`) shows a caller exactly one row —
# itself — the same defect `repositories/user_repository.py`'s header
# documents for the identity router. The service role bypasses that, and
# every query here already carries its own `.eq("firm_id", …)` (plus
# filter_by_client on the task rows), which is the tenant boundary per
# CLAUDE.md's "Tenancy and access" — so this is not a widening of scope.
_get_db = db_provider.service_db


class CapacityUpdate(BaseModel):
    user_id: str
    weekly_capacity_hours: int = Field(ge=1, le=100)
    max_concurrent_tasks: int = Field(ge=1, le=100)


@router.get("/capacity")
def list_capacity(current_user: dict = Depends(rbac("workload", "read"))):
    """The weekly hours and task limit recorded for each member. A member not in the list has none recorded."""
    firm_id = current_user.get("firm_id")
    rows = capacity_repo.find_all(firm_id=firm_id)
    return api_response(True, {
        "capacities": rows,
    })


@router.put("/capacity")
def set_capacity(body: CapacityUpdate, current_user: dict = Depends(rbac("workload", "write"))):
    """Set a user's weekly capacity (Manager+)."""
    firm_id = current_user.get("firm_id")
    try:
        record = capacity_repo.upsert(firm_id, body.user_id, {
            "weekly_capacity_hours": body.weekly_capacity_hours,
            "max_concurrent_tasks": body.max_concurrent_tasks,
            "updated_by": current_user.get("id"),
        })
    except ValueError:
        # Not a member of this firm: the same answer for a person who does not exist and one who belongs to another firm.
        raise HTTPException(status_code=404, detail="User not found") from None
    return api_response(True, {"capacity": record})


#: What the utilisation on Team Overview and Team Workload counts, served with it so the card says it (POST-A-453). A person's
#: capacity is the same whoever's client the hour was for, so the hours are every client's; a member who can open only some
#: clients is told that rather than reading the figure as their clients' alone. No client is named in it.
UTILISATION_COUNTS = (
    "For a person who logged time since Monday, counts every hour they logged, on every client of the practice, "
    "not only the clients you can open. For a person who logged none, counts their open tasks against their task limit, "
    "on the clients you can open. A person whose weekly hours and task limit nobody has recorded has no figure and is not in the average."
)


class ObligationEstimateIn(BaseModel):
    compliance_type: str
    estimated_minutes: int


def _refuse_type(value: str) -> str:
    cleaned = obligation_estimate.clean_type(value)
    if cleaned is None:
        raise HTTPException(status_code=422, detail=obligation_estimate.TYPE_PROBLEM)
    return cleaned


@router.get("/obligation-estimates")
def list_obligation_estimates(current_user: dict = Depends(rbac("workload", "read"))):
    """What this practice says one filing of each obligation type takes (POST-A-212), with the types its obligations hold that have no
    figure yet, so a screen can ask for them. Nothing is defaulted: a type with no figure is an unknown, and the forecast counts it as
    an item without an estimate. Firm-wide names only (no client, no count per client), read for the firm's own calendar."""
    firm_id = current_user["firm_id"]
    rows = compliance_effort_repo.find_all(firm_id=firm_id)
    recorded = {r["compliance_type"] for r in rows}
    # The kinds the obligation store holds (POST-B-326: the retired calendar held a different population), in the generator's words.
    calendar = fetch_all(
        lambda: _get_db().table("compliance_records").select("id, obligation_type, compliance_type, client_id")
        .eq("firm_id", firm_id).is_("deleted_at", "null"),
        label="workload.obligation_estimate_types")
    seen = sorted({obligation_kind(o) for o in filter_by_client(current_user, calendar) if obligation_kind(o)} - recorded)
    return api_response(True, {
        "estimates": [{"compliance_type": r["compliance_type"], "estimated_minutes": r["estimated_minutes"],
                       "updated_at": r.get("updated_at")} for r in rows],
        "types_without_an_estimate": seen,
        "max_minutes": obligation_estimate.MAX_MINUTES,
    })


@router.put("/obligation-estimates")
def set_obligation_estimate(body: ObligationEstimateIn, current_user: dict = Depends(rbac("workload", "write"))):
    """Record how long one filing of an obligation type takes here, in whole minutes (> 0). The firm's own statement; it changes the
    capacity forecast only, and no due date, filing or figure of any client."""
    kind = _refuse_type(body.compliance_type)
    try:
        minutes = obligation_estimate.check_minutes(body.estimated_minutes)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from None
    row = compliance_effort_repo.upsert(current_user["firm_id"], kind, minutes, current_user.get("id"))
    _audit(current_user, "obligation_estimate_set", row.get("id") or kind, {"compliance_type": kind, "estimated_minutes": minutes})
    return api_response(True, {"estimate": {"compliance_type": kind, "estimated_minutes": minutes}})


@router.delete("/obligation-estimates")
def clear_obligation_estimate(compliance_type: str = Query(...), current_user: dict = Depends(rbac("workload", "write"))):
    """Take a figure back: the type is an unknown again, not zero minutes."""
    kind = _refuse_type(compliance_type)
    if not compliance_effort_repo.delete(current_user["firm_id"], kind):
        raise HTTPException(status_code=404, detail="No figure is recorded for that kind of filing.")
    _audit(current_user, "obligation_estimate_cleared", kind, {"compliance_type": kind})
    return api_response(True, {"cleared": kind})


def _audit(current_user: dict, event: str, entity_id: str, data: dict) -> None:
    """The audit row names the person by their sign-in id (`audit_log.actor_id` takes the auth id). A lost row is reported, not raised:
    the figure is a planning aid and the row is kept by the database either way."""
    try:
        from services.audit_service import log_event
        log_event(current_user["firm_id"], "compliance_effort_estimate", str(entity_id), event,
                  actor_id=current_user.get("auth_user_id"), actor_email=current_user.get("email"), new_data=data)
    except Exception as exc:  # noqa: BLE001
        from core.observability import capture_soft_failure
        capture_soft_failure(exc, operation="workload.obligation_estimate.audit", firm_id=current_user.get("firm_id"))


def _minutes_logged_this_week(db, firm_id: str) -> dict[str, int]:
    """Minutes logged per user since Monday of the current week."""
    today = ist_today()
    week_start = (today - timedelta(days=today.weekday())).isoformat()
    try:
        result = (
            db.table("time_entries").select("user_id, duration_minutes")
            .eq("firm_id", firm_id).gte("started_at", week_start).execute()
        )
        minutes: dict[str, int] = {}
        for e in result.data or []:
            if e.get("duration_minutes"):
                minutes[e["user_id"]] = minutes.get(e["user_id"], 0) + e["duration_minutes"]
        return minutes
    except Exception:
        return {}


@router.get("/capacity-risk")
def capacity_risk_forecast(
    weeks_ahead: int = Query(13, ge=4, le=26),
    current_user: dict = Depends(rbac("workload", "read")),
):
    """Which of the next weeks the practice is about to be short-staffed for.

    THE FORWARD-LOOKING HALF OF THIS ROUTER. `GET /api/workload` and
    `compute_workload_insights` both describe TODAY — who has too many tasks
    open right now. Neither can tell a partner that the week of 8 December is
    four times an ordinary week because sixty clients' GSTR-3B and a quarterly
    TDS statement land in it together, which is the only version of this
    question they can still act on.

    `domain/practice/capacity_risk` is the rule and refuses two temptations it
    would be easy to give in to: it never averages an effort estimate over the
    tasks that carry none, and it never treats `max_concurrent_tasks` as a
    weekly throughput. Load is measured against the practice's own median week.

    Assignment-scoped through `filter_by_client`, like every other firm-wide
    read here, so a Manager sees the risk in their own book.

    Uses the SAME service-role client as the rest of this router (see
    `_get_db`'s docstring) — `capacity_risk_service.capacity_risk` reads
    `users` for the roster alongside `tasks`/`compliance_records`/
    `user_capacity`, and a caller-JWT client would silently under-report the
    team to "1 person" the same way `get_team_workload` did."""
    try:
        return api_response(True, capacity_risk_service.capacity_risk(
            _get_db(), current_user, weeks_ahead=weeks_ahead))
    except Exception as e:
        _logger.error("capacity_risk: %s", e, exc_info=True)
        raise HTTPException(status_code=500, detail="The weeks ahead could not be worked out just now. Please try again.") from e


@router.get("")
def get_team_workload(current_user: dict = Depends(rbac("workload", "read"))):
    firm_id = current_user.get("firm_id")
    db = _get_db()
    today = ist_today().isoformat()
    week_end = (ist_today() + timedelta(days=7)).isoformat()

    # Single query for all firm users
    users_result = db.table("users").select("id, full_name, email, role, is_active").eq("firm_id", firm_id).execute()
    users = [u for u in (users_result.data or []) if u.get("is_active") is not False]

    # Single query for all open tasks for the firm
    # M2: client_id is selected purely so these firm-wide reads can be narrowed
    # to the caller's assigned book — every figure below (active/overdue/
    # due-this-week/utilisation, per named colleague) is otherwise computed
    # over every client in the firm. tasks.client_id is NOT NULL (migration 002).
    # `title` and `estimated_minutes` are selected so the SAME read that counts
    # each person's open work can say what it is and how long it is expected to
    # take — the screen that used to answer "who is loaded" from a task count and
    # a per-role constant is retired (practice_management-24), and this is the one
    # model it is merged into.
    tasks_result = db.table("tasks").select("id, title, assigned_to, assignee_id, status, due_date, priority, client_id, estimated_minutes").eq("firm_id", firm_id).neq("status", "completed").execute()
    tasks = filter_by_client(current_user, tasks_result.data or [])

    # Single query for recently completed (this month)
    month_start = ist_today().replace(day=1).isoformat()
    completed_result = db.table("tasks").select("id, assigned_to, assignee_id, updated_at, client_id").eq("firm_id", firm_id).eq("status", "completed").gte("updated_at", month_start).execute()
    completed_tasks = filter_by_client(current_user, completed_result.data or [])

    # Aggregate per user in Python — avoids N+1
    def get_uid(t: dict) -> str:
        return t.get("assignee_id") or t.get("assigned_to") or ""

    user_tasks: dict[str, list] = {u["id"]: [] for u in users}
    for t in tasks:
        uid = get_uid(t)
        if uid in user_tasks:
            user_tasks[uid].append(t)

    user_completed: dict[str, int] = {u["id"]: 0 for u in users}
    for t in completed_tasks:
        uid = get_uid(t)
        if uid in user_completed:
            user_completed[uid] += 1

    # Capacity configuration + actual time logged this week
    capacity_map = capacity_repo.capacity_map(firm_id)
    minutes_logged = _minutes_logged_this_week(db, firm_id)

    members = []
    overloaded = []
    underutilised = []

    for u in users:
        uid = u["id"]
        utasks = user_tasks.get(uid, [])
        active = len(utasks)
        overdue = sum(1 for t in utasks if t.get("due_date") and t["due_date"] < today)
        due_week = sum(1 for t in utasks if t.get("due_date") and today <= t["due_date"] <= week_end)
        completed_month = user_completed.get(uid, 0)

        # What this person's open work is EXPECTED to take, where anybody said:
        # the recorded minutes are totalled and the tasks that carry none are
        # counted beside them, never averaged over (`domain/practice/task_estimate`).
        expected = task_estimate.summarise(t.get("estimated_minutes") for t in utasks)

        # A person whose week nobody recorded was measured against forty hours and fifteen tasks until POST-A-998. They have no utilisation now.
        cap = capacity_map.get(uid)
        weekly_hours = int(cap["weekly_capacity_hours"]) if cap else None
        max_tasks = int(cap["max_concurrent_tasks"]) if cap else None
        logged_min = minutes_logged.get(uid, 0)

        # Utilisation = time logged this week vs configured weekly capacity.
        # Falls back to task-count utilisation when no time has been logged.
        utilisation: Optional[int] = None
        if weekly_hours is not None and logged_min > 0:
            utilisation = round((logged_min / (weekly_hours * 60)) * 100)
        elif max_tasks is not None and logged_min == 0:
            utilisation = min(100, round((active / max(max_tasks, 1)) * 100))

        is_overloaded = overdue > 3 or (utilisation is not None and utilisation > 100) or (max_tasks is not None and active > max_tasks)
        is_underutilised = utilisation is not None and utilisation < 40 and active < 3

        member = {
            "user_id": uid,
            "user_name": u.get("full_name") or u.get("email") or "Unknown",
            "user_email": u.get("email", ""),
            "role": u.get("role", ""),
            "active_tasks": active,
            "overdue_tasks": overdue,
            "due_this_week": due_week,
            "completed_this_week": completed_month,
            "weekly_capacity_hours": weekly_hours,
            "max_concurrent_tasks": max_tasks,
            "minutes_logged_this_week": logged_min,
            "estimated_open_minutes": expected.minutes,
            "open_tasks_without_estimate": expected.without_estimate,
            "open_tasks": [_open_task_row(t) for t in
                           _by_urgency(utasks)[:OPEN_TASKS_SHOWN_PER_MEMBER]],
            "utilisation_pct": utilisation,
            "is_overloaded": is_overloaded,
            "is_underutilised": is_underutilised,
        }
        members.append(member)
        if member["is_overloaded"]:
            overloaded.append(member)
        if member["is_underutilised"]:
            underutilised.append(member)

    # The population no member card shows: an open task with nobody on it. It is
    # in no person's count and no utilisation figure, so it is the work most
    # likely to go missing — and it is what the retired Work Allocation screen
    # was the only place to see.
    unassigned_tasks = [t for t in tasks if not get_uid(t)]
    unassigned_expected = task_estimate.summarise(
        t.get("estimated_minutes") for t in unassigned_tasks)

    total_active = sum(m["active_tasks"] for m in members)
    total_overdue = sum(m["overdue_tasks"] for m in members)
    measured = [m["utilisation_pct"] for m in members if m["utilisation_pct"] is not None]
    avg_util = round(sum(measured) / len(measured)) if measured else None

    members.sort(key=lambda m: m["active_tasks"], reverse=True)

    return api_response(True, {
        "members": members,
        "total_active_tasks": total_active,
        "total_overdue_tasks": total_overdue,
        "overloaded_count": len(overloaded),
        "underutilised_count": len(underutilised),
        "avg_utilisation_pct": avg_util,
        "members_without_capacity": len([m for m in members if m["weekly_capacity_hours"] is None]),
        "utilisation_counts": UTILISATION_COUNTS,
        "unassigned": {
            "count": len(unassigned_tasks),
            "estimated_minutes": unassigned_expected.minutes,
            "without_estimate": unassigned_expected.without_estimate,
            "tasks": [_open_task_row(t) for t in
                      _by_urgency(unassigned_tasks)[:UNASSIGNED_TASKS_SHOWN]],
        },
    })

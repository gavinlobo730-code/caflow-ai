from datetime import date

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from typing import ClassVar, FrozenSet, Optional
from models.common import api_response
from core.permissions import rbac
from core.authz import (
    assert_client_access, filter_by_client, effective_client_ids, member_reaches_client, of_client,
)
from repositories.assignment_rule_repository import assignment_rule_repo
from core import db_provider
from core.ist_clock import ist_today
from domain.practice import recurring_task_dates
from services import named_row_ownership
from models.clearable import patch_dict
from models.iso_date import IsoDate, PatchIsoDate

router = APIRouter(prefix="/api/task-recurring", tags=["task-recurring"])


_get_db = db_provider.request_db


def _now_iso():
    from datetime import datetime, timezone
    return datetime.now(timezone.utc).isoformat()


class RecurringCreate(BaseModel):
    client_id: Optional[str] = None
    template_id: Optional[str] = None
    assignee_id: Optional[str] = None
    title: Optional[str] = None
    description: Optional[str] = None
    priority: str = "medium"
    frequency: str  # daily, weekly, monthly, quarterly, annual
    next_due_date: IsoDate  # YYYY-MM-DD
    is_active: bool = True


class RecurringUpdate(BaseModel):
    """`description` and `assignee_id` can be taken away (sent as null or ""): a series with nobody named makes unassigned tasks, which is a real
    choice. The client cannot be, because a series with no client is the firm's own and only a Partner may make one of a client's."""
    CLEARABLE: ClassVar[FrozenSet[str]] = frozenset({"description", "assignee_id"})
    client_id: Optional[str] = None
    assignee_id: Optional[str] = None
    title: Optional[str] = None
    description: Optional[str] = None
    priority: Optional[str] = None
    frequency: Optional[str] = None
    next_due_date: PatchIsoDate = None
    is_active: Optional[bool] = None


class AssignmentRuleCreate(BaseModel):
    rule_type: str  # 'fixed_user', 'by_role', 'by_team', 'fallback'
    target_value: Optional[str] = None  # user_id, role, team_id, or NULL
    priority: int = 0
    is_active: bool = True


class AssignmentRuleUpdate(BaseModel):
    rule_type: Optional[str] = None
    target_value: Optional[str] = None
    priority: Optional[int] = None
    is_active: Optional[bool] = None


VALID_FREQUENCIES = recurring_task_dates.FREQUENCIES
#: What `tasks.priority` may hold: a word it does not know is refused here, or the task could not be written on the morning it falls due.
VALID_PRIORITIES = ("low", "medium", "high", "critical")
PAST_FIRST_DATE = "The first due date has already passed. Choose today or a later day."
NOBODY_SUSPENDED = "{name}'s access is suspended, so these tasks will be made with nobody on them. Choose somebody else."
NOBODY_UNASSIGNED = "{name} is not assigned to this client, so these tasks will be made with nobody on them. Choose somebody else, or ask a Partner to assign them."
NOBODY_GONE = "The person named here is no longer in the firm, so these tasks will be made with nobody on them. Choose somebody else."
VALID_RULE_TYPES = {"fixed_user", "by_role", "by_team", "fallback"}


# ── Client-assignment scope (M2) ────────────────────────────────────────
# This router already checked the client on the way IN — create_recurring and
# update_recurring both call assert_client_access on a caller-supplied
# body.client_id. Nothing checked the client of a config the caller names by
# ID, so every stored config was open: edit it, delete it, or rewrite the
# assignment rules that decide who in the firm ends up doing the work.
#
# `task_recurring_configs.client_id` is NULLABLE (migration 063) — a config with
# no client is a firm-level recurring task, not a hidden one. assert_client_access
# reads None as "firm-level resource" and filter_by_client keeps client-less
# rows, so both paths treat it as visible rather than making it vanish.
#
# `assignment_rules` (migration 045) carries a firm_id and a recurring_config_id
# and no client of its own; it is reached through its config.

def _check_words(frequency: Optional[str], priority: Optional[str], title: Optional[str], title_sent: bool) -> None:
    if frequency is not None and frequency not in VALID_FREQUENCIES:
        raise HTTPException(status_code=400, detail=f"How often must be one of: {', '.join(VALID_FREQUENCIES)}.")
    if priority is not None and priority not in VALID_PRIORITIES:
        raise HTTPException(status_code=400, detail=f"Priority must be one of: {', '.join(VALID_PRIORITIES)}.")
    if title_sent and title is not None and not title.strip():
        raise HTTPException(status_code=400, detail="Give the task a title.")


def _refuse_a_past_day(day: str) -> None:
    """A series is started on, or moved to, a day that has not passed: a first due date in the past makes a task that is late when it is made."""
    if day < ist_today().isoformat():
        raise HTTPException(status_code=422, detail=PAST_FIRST_DATE)


def _assignee_problem(member: Optional[dict], client_id: Optional[str], firm_id: str) -> Optional[str]:
    """Why the person named will not be given the tasks this series makes, in words, or None. The rule is the engine's
    (`recurring_task_service._who_takes_it`): somebody who has left, whose access is suspended, or who cannot open the client."""
    if member is None:
        return NOBODY_GONE
    name = member.get("full_name") or "The person named here"
    if member.get("is_active") is False:
        return NOBODY_SUSPENDED.format(name=name)
    if not member_reaches_client(member, client_id, firm_id):
        return NOBODY_UNASSIGNED.format(name=name)
    return None


def _assert_config_scope(current_user: dict, config_id: str) -> dict:
    """Load a recurring config within the firm, then check its client.

    Returns the row so a caller that needs the client_id does not fetch it
    twice. The firm check and the client check give the SAME 404, so the
    status code never becomes an oracle for which config ids are real.
    """
    res = (
        _get_db().table("task_recurring_configs")
        .select("id, client_id, assignee_id, frequency, next_due_date, anchor_date, is_active")
        .eq("id", config_id).eq("firm_id", current_user.get("firm_id"))
        .maybe_single().execute()
    )
    config = getattr(res, "data", None)
    if not config:
        raise HTTPException(status_code=404, detail="Recurring config not found")
    assert_client_access(current_user, config.get("client_id"), detail="Recurring config not found")
    return config


@router.get("")
def list_recurring(current_user: dict = Depends(rbac("task", "read"))):
    firm_id = current_user.get("firm_id")
    db = _get_db()
    result = db.table("task_recurring_configs").select("*").eq("firm_id", firm_id).order("next_due_date").execute()
    configs = result.data or []
    # Narrow before enriching: an unassigned client's config is not worth
    # looking up a client_name for, and the name is the disclosure.
    configs = filter_by_client(current_user, configs)

    # Enrich with template names — scoped to this firm's own templates or
    # shared system templates (firm_id IS NULL), never another firm's private
    # template even if a stray template_id somehow ended up on a config row.
    template_ids = list({c["template_id"] for c in configs if c.get("template_id")})
    template_map = {}
    if template_ids:
        tpl_result = db.table("task_templates").select("id, name").in_("id", template_ids).or_(
            f"firm_id.eq.{firm_id},firm_id.is.null"
        ).execute()
        template_map = {t["id"]: t["name"] for t in (tpl_result.data or [])}

    # Enrich with client names — scoped to this firm only.
    client_ids = list({c["client_id"] for c in configs if c.get("client_id")})
    client_map = {}
    if client_ids:
        cl_result = db.table("clients").select("id, client_name").in_("id", client_ids).eq("firm_id", firm_id).execute()
        client_map = {c["id"]: c["client_name"] for c in (cl_result.data or [])}

    # Who does the work, by name, and in words when the person named will not be given it. Members are read by the ids the rows hold.
    member_ids = sorted({str(c["assignee_id"]) for c in configs if c.get("assignee_id")})
    members = {}
    if member_ids:
        rows = db.table("users").select("id, full_name, role, is_active").in_("id", member_ids).eq("firm_id", firm_id).is_(
            "deleted_at", None).execute()
        members = {str(m["id"]): m for m in (rows.data or [])}

    for c in configs:
        c["template_name"] = template_map.get(c.get("template_id"))
        c["client_name"] = client_map.get(c.get("client_id"))
        named = members.get(str(c.get("assignee_id")))
        c["assignee_name"] = (named or {}).get("full_name")
        c["assignee_problem"] = _assignee_problem(named, c.get("client_id"), firm_id) if c.get("assignee_id") else None

    return api_response(True, {"configs": configs, "total": len(configs)})


@router.post("")
def create_recurring(body: RecurringCreate, current_user: dict = Depends(rbac("task", "write"))):
    _check_words(body.frequency, body.priority, body.title, "title" in body.model_fields_set)
    if not body.title and not body.template_id:
        raise HTTPException(status_code=400, detail="Either title or template_id is required")

    firm_id = current_user.get("firm_id")
    db = _get_db()

    # client_id/template_id are caller-supplied — verify ownership before
    # inserting, so a recurring config can't be planted cross-referencing
    # another firm's real client/template (which would then leak that firm's
    # client_name/template_name back out through list_recurring's enrichment).
    if body.client_id:
        assert_client_access(current_user, body.client_id)
    if body.template_id:
        tpl = db.table("task_templates").select("id").eq("id", body.template_id).or_(
            f"firm_id.eq.{firm_id},firm_id.is.null"
        ).maybe_single().execute()
        if not tpl.data:
            raise HTTPException(status_code=404, detail="Template not found")
    # `assignee_id` is a bare uuid on this table: nothing but this line asks whether the person named belongs to the caller's firm.
    named_row_ownership.member_is_the_firms(db, firm_id, body.assignee_id)
    # POST-A-451: and can open the client every task this configuration makes will be for.
    named_row_ownership.member_reaches_client(db, firm_id, body.assignee_id, body.client_id)
    _refuse_a_past_day(body.next_due_date)

    now = _now_iso()
    result = db_provider.privileged_for(db).table("task_recurring_configs").insert({
        "firm_id": firm_id,
        "client_id": body.client_id,
        "template_id": body.template_id,
        "assignee_id": body.assignee_id,
        "title": body.title,
        "description": body.description,
        "priority": body.priority,
        "frequency": body.frequency,
        "next_due_date": body.next_due_date,
        # Every later date is measured from the first (migration 880), so the 31st comes back after a short month.
        "anchor_date": body.next_due_date,
        "is_active": body.is_active,
        "created_at": now,
        "updated_at": now,
    }).execute()
    return api_response(True, {"config": result.data[0]})


def _dates_after(config: dict, updates: dict) -> dict:
    """The due date and the day the series is measured from, after an edit.

    A new next due date is a new start: it must not have passed, and later dates are measured from it. A new frequency is measured from the next
    due date, which is the date the person can see. A paused series that is resumed goes on from the first of its dates that has not passed:
    otherwise it came back with the date it was paused at and made a task that was already late. An edit that names none of these moves nothing."""
    stored_next = str(config.get("next_due_date") or "")[:10]
    asked = updates.get("next_due_date")
    moved = asked is not None and asked != stored_next
    if moved:
        _refuse_a_past_day(asked)
        return {"next_due_date": asked, "anchor_date": asked}
    out: dict = {}
    anchor = str(config.get("anchor_date") or stored_next)[:10]
    if updates.get("frequency") not in (None, config.get("frequency")):
        anchor = stored_next
        out["anchor_date"] = anchor
    if updates.get("is_active") is True and config.get("is_active") is False and stored_next:
        frequency = updates.get("frequency") or config["frequency"]
        out["next_due_date"] = recurring_task_dates.on_or_after(
            frequency, date.fromisoformat(anchor), max(ist_today(), date.fromisoformat(stored_next))).isoformat()
    return out


@router.put("/{config_id}")
def update_recurring(config_id: str, body: RecurringUpdate, current_user: dict = Depends(rbac("task", "write"))):
    firm_id = current_user.get("firm_id")
    db = _get_db()
    config = _assert_config_scope(current_user, config_id)

    # Both ends: the config you are editing, and the client you are moving it
    # to. Checking only the destination would let a config be lifted out of
    # another client's book; checking only the source would let it be pushed
    # into one.
    if body.client_id:
        assert_client_access(current_user, body.client_id)

    updates = patch_dict(body)
    _check_words(updates.get("frequency"), updates.get("priority"), updates.get("title"), "title" in updates)
    named_row_ownership.member_is_the_firms(db, firm_id, updates.get("assignee_id"))
    # POST-A-451: the person the configuration will name can open the client it will be for (either may change here).
    if "assignee_id" in updates or "client_id" in updates:
        named_row_ownership.member_reaches_client(
            db, firm_id, updates.get("assignee_id", (config or {}).get("assignee_id")),
            updates.get("client_id", (config or {}).get("client_id")))
    updates.update(_dates_after(config, updates))
    updates["updated_at"] = _now_iso()
    result = of_client(db_provider.privileged_for(db).table("task_recurring_configs").update(updates).eq("id", config_id).eq("firm_id", firm_id),
                       config.get("client_id")).execute()
    return api_response(True, {"config": result.data[0] if result.data else None})


@router.delete("/{config_id}")
def delete_recurring(config_id: str, current_user: dict = Depends(rbac("task", "write"))):
    firm_id = current_user.get("firm_id")
    db = _get_db()
    config = _assert_config_scope(current_user, config_id)
    of_client(db_provider.privileged_for(db).table("task_recurring_configs").delete().eq("id", config_id).eq("firm_id", firm_id), config.get("client_id")).execute()
    return api_response(True, {"deleted": True})


@router.post("/generate")
def generate_tasks(current_user: dict = Depends(rbac("task", "write"))):
    from services.recurring_task_service import generate_due_recurring_tasks
    firm_id = current_user.get("firm_id")
    # A WRITE across the firm, not a list — narrowing the response afterwards
    # would be the wrong shape entirely, because the tasks would already exist
    # in every client's book by then. So the RUN is confined instead.
    # effective_client_ids returns None for a firm-wide role, which keeps the
    # single firm-wide pass this always had.
    created = generate_due_recurring_tasks(
        firm_id=firm_id,
        allowed_client_ids=effective_client_ids(current_user))
    return api_response(True, {"generated": len(created), "tasks": created})


@router.get("/{config_id}/rules")
def list_assignment_rules(config_id: str, current_user: dict = Depends(rbac("task", "read"))):
    firm_id = current_user.get("firm_id")
    _assert_config_scope(current_user, config_id)

    rules = assignment_rule_repo.find_all(firm_id=firm_id, recurring_config_id=config_id)
    return api_response(True, {"rules": rules, "total": len(rules)})


@router.post("/{config_id}/rules")
def create_assignment_rule(config_id: str, body: AssignmentRuleCreate, current_user: dict = Depends(rbac("task", "write"))):
    firm_id = current_user.get("firm_id")
    db = _get_db()

    # Validate rule_type
    if body.rule_type not in VALID_RULE_TYPES:
        raise HTTPException(status_code=400, detail=f"Invalid rule_type. Must be one of: {', '.join(VALID_RULE_TYPES)}")

    _assert_config_scope(current_user, config_id)

    # For fixed_user type, verify the user exists and belongs to firm
    if body.rule_type == "fixed_user" and body.target_value:
        user_result = db.table("users").select("id").eq("id", body.target_value).eq("firm_id", firm_id).is_("deleted_at", None).maybe_single().execute()
        if not user_result.data:
            raise HTTPException(status_code=400, detail="Invalid user_id for fixed_user rule")

    rule = assignment_rule_repo.create({
        "firm_id": firm_id,
        "recurring_config_id": config_id,
        "rule_type": body.rule_type,
        "target_value": body.target_value,
        "priority": body.priority,
        "is_active": body.is_active,
    })
    return api_response(True, {"rule": rule})


@router.patch("/{config_id}/rules/{rule_id}")
def update_assignment_rule(config_id: str, rule_id: str, body: AssignmentRuleUpdate, current_user: dict = Depends(rbac("task", "write"))):
    firm_id = current_user.get("firm_id")
    db = _get_db()

    # The config first — that is where the client lives. The rule row itself
    # carries only a firm_id, so it can only be scoped through its config.
    _assert_config_scope(current_user, config_id)

    # Verify rule exists and belongs to firm
    rule_result = db.table("assignment_rules").select("id, rule_type").eq("id", rule_id).eq("firm_id", firm_id).eq("recurring_config_id", config_id).maybe_single().execute()
    if not rule_result.data:
        raise HTTPException(status_code=404, detail="Assignment rule not found")

    # Validate rule_type if provided
    if body.rule_type and body.rule_type not in VALID_RULE_TYPES:
        raise HTTPException(status_code=400, detail=f"Invalid rule_type. Must be one of: {', '.join(VALID_RULE_TYPES)}")

    # For fixed_user type, verify the user exists and belongs to firm. The type that counts is the one the rule WILL have: a request that
    # changes only the target of a rule that is already fixed_user names a person too, and used to be stored as typed (it matched no member
    # when the rule was evaluated, so it did nothing, but it was kept).
    effective_type = body.rule_type or rule_result.data.get("rule_type")
    if effective_type == "fixed_user" and body.target_value:
        user_result = db.table("users").select("id").eq("id", body.target_value).eq("firm_id", firm_id).is_("deleted_at", None).maybe_single().execute()
        if not user_result.data:
            raise HTTPException(status_code=400, detail="Invalid user_id for fixed_user rule")

    updates = {k: v for k, v in body.model_dump().items() if v is not None}
    rule = assignment_rule_repo.update(rule_id, updates, firm_id=firm_id)
    return api_response(True, {"rule": rule})


@router.delete("/{config_id}/rules/{rule_id}")
def delete_assignment_rule(config_id: str, rule_id: str, current_user: dict = Depends(rbac("task", "write"))):
    firm_id = current_user.get("firm_id")
    db = _get_db()

    # The config first — that is where the client lives. The rule row itself
    # carries only a firm_id, so it can only be scoped through its config.
    _assert_config_scope(current_user, config_id)

    # Verify rule exists and belongs to firm
    rule_result = db.table("assignment_rules").select("id").eq("id", rule_id).eq("firm_id", firm_id).eq("recurring_config_id", config_id).maybe_single().execute()
    if not rule_result.data:
        raise HTTPException(status_code=404, detail="Assignment rule not found")

    assignment_rule_repo.delete(rule_id, firm_id=firm_id)
    return api_response(True, {"deleted": True})

"""A firm's own stages for a kind of obligation, and when the task is made by itself (POST-A-206, migration 927). The rules are
`domain/practice/obligation_stages.py`; this reads and writes `obligation_stage_lists` on the privileged client, naming the firm. No row is the
product's own stages and no task made by itself."""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Optional

from fastapi import HTTPException

from core import db_provider
from domain.compliance_names import OBLIGATION_NAMES
from domain.practice import obligation_stages as stages
from services.audit_service import log_event

GENERAL_NAME = "Every other kind of obligation"
NOT_A_KIND = "That kind of obligation is not on the compliance calendar."


def read(firm_id: str) -> dict[str, dict]:
    """The firm's lists by kind: {kind: {"stages": [...] or None, "make_task_days_before": n or None}}."""
    db = db_provider.service_db_or_none()
    if db is None:
        return {}
    rows = (db.table("obligation_stage_lists").select("id, obligation_type, stages, make_task_days_before").eq("firm_id", firm_id).execute().data) or []
    return {r["obligation_type"]: {"stages": r.get("stages") or None, "make_task_days_before": r.get("make_task_days_before")} for r in rows}


def listing(firm_id: str) -> dict:
    own = read(firm_id)
    return {"kinds": [_shown(key, name, own) for key, name in [(stages.GENERAL_KEY, GENERAL_NAME), *OBLIGATION_NAMES.items()]],
            "max_stages": stages.MAX_STAGES, "max_stage_chars": stages.MAX_STAGE_CHARS, "max_days": stages.MAX_DAYS_BEFORE}


def _shown(key: str, name: str, own: dict) -> dict:
    row = own.get(key)
    return {
        "obligation_type": key, "name": name,
        "stages": list(stages.stages_for(key, own)),
        "own_stages": bool(row and row["stages"]),
        # What the list goes back to when the firm's own words are taken away.
        "stages_without_own": list(stages.stages_for(key, {k: v for k, v in own.items() if k != key})),
        "make_task_days_before": stages.days_before(key, own),
        # The days are the firm's general choice, because it has said nothing about this kind.
        "days_from_general": row is None and key != stages.GENERAL_KEY and stages.days_before(key, own) is not None,
    }


def save(user: dict, obligation_type: str, wanted: Optional[list], days: Optional[int]) -> dict:
    """Keep the firm's choice for one kind. No stages and no days is no choice: the row goes and the kind follows the product and the general list again."""
    key = str(obligation_type or "").upper()
    if key != stages.GENERAL_KEY and key not in OBLIGATION_NAMES:
        raise HTTPException(status_code=404, detail=NOT_A_KIND)
    kept, problem = stages.clean_stages(wanted)
    problem = problem or stages.days_problem(days)
    if problem:
        raise HTTPException(status_code=422, detail=problem)
    db = db_provider.service_db_or_none()
    if db is None:
        raise HTTPException(status_code=503, detail="The stages are kept in the database, which is not connected here.")
    firm_id, before = user["firm_id"], read(user["firm_id"]).get(key)
    if kept is None and days is None:
        db.table("obligation_stage_lists").delete().eq("firm_id", firm_id).eq("obligation_type", key).execute()
    else:
        db.table("obligation_stage_lists").upsert({
            "firm_id": firm_id, "obligation_type": key, "stages": kept, "make_task_days_before": days, "updated_by": user.get("id"),
            "updated_at": datetime.now(timezone.utc).isoformat()}, on_conflict="firm_id,obligation_type").execute()
    log_event(firm_id, "obligation_stage_list", key, "obligation_stages_changed", actor_id=user.get("auth_user_id"), old_data=before,
              new_data={"stages": kept, "make_task_days_before": days})
    own = read(firm_id)
    return _shown(key, GENERAL_NAME if key == stages.GENERAL_KEY else OBLIGATION_NAMES[key], own)

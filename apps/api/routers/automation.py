from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from core.permissions import rbac
from typing import Any
from models.common import api_response
from repositories.automation_repository import automation_repo
from domain.automation_engine import evaluate_rules

router = APIRouter(prefix="/api/automation", tags=["automation"])


class TriggerBody(BaseModel):
    trigger_type: str
    trigger_data: dict[str, Any] = {}


@router.get("/rules")
def list_rules(current_user: dict = Depends(rbac("automation", "read"))):
    firm_id = current_user.get("firm_id")
    rules = automation_repo.get_rules(firm_id=firm_id)
    return api_response(True, rules)


@router.patch("/rules/{rule_id}/toggle")
def toggle(rule_id: str, enabled: bool = True, current_user: dict = Depends(rbac("automation", "write"))):
    firm_id = current_user.get("firm_id")
    rule = automation_repo.toggle_rule(rule_id, enabled, firm_id=firm_id)
    if rule is None:
        # A refusal is an error status carrying its sentence (POST-A-033).
        raise HTTPException(status_code=404, detail="Rule not found")
    return api_response(True, rule)


@router.post("/trigger")
def manual_trigger(body: TriggerBody, current_user: dict = Depends(rbac("automation", "write"))):
    firm_id = current_user.get("firm_id")
    executed = evaluate_rules(body.trigger_type, body.trigger_data, firm_id=firm_id)
    return api_response(True, {"executions": executed, "count": len(executed)})

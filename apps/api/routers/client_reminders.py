"""A firm's automatic reminders to its clients about documents it has asked for and about coming deadlines (POST-B-322).

`services/client_reminder_service` holds the rule and the run, and `services/client_deadline_reminder_service` the deadlines'. Here: the rule is read and written by whoever holds `firm:admin`
(the Settings page's own gate), because switching it on mails the firm's clients in its name without anybody pressing Send; the
open requests with when each is next due, and the log of what the rule sent, are narrowed to the caller's own clients.
"""
from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field

from core.authz import effective_client_ids
from core.permissions import rbac
from models.common import api_response
from domain.practice import deadline_reminder
from services import client_deadline_reminder_service as deadlines
from services import client_reminder_service as svc
from services import practice_mail_service as mail
from services.audit_service import audited

router = APIRouter(prefix="/api/client-reminders", tags=["client-reminders"])


class ReminderRuleIn(BaseModel):
    automatic_on: bool
    chase_every_days: int
    chase_at_most: int
    message: Optional[str] = None
    # Which coming deadlines a client is reminded of (none until chosen; left as they are where none is named), how many days before, and the firm's own words.
    deadline_kinds: Optional[list[str]] = Field(default=None, max_length=60)
    deadline_days_before: Optional[list[int]] = Field(default=None, max_length=10)
    deadline_message: Optional[str] = None


def _public_rule(rule: dict) -> dict:
    return {k: rule.get(k) for k in ("automatic_on", "chase_every_days", "chase_at_most", "message", "deadline_kinds", "deadline_days_before", "deadline_message", "updated_at",
                                      "saved")}


@router.get("")
def reminders_overview(current_user: dict = Depends(rbac("firm", "admin"))):
    """The firm's rule, whether the deployment can send mail at all, every open request with when it is next reminded, and the log."""
    firm_id = current_user["firm_id"]
    scope = effective_client_ids(current_user)
    allowed = None if scope is None else {str(c) for c in scope}
    standing = svc.reminder_standing(firm_id, client_ids=allowed)
    names = mail.client_names(firm_id, {str(s["client_id"]) for s in standing if s.get("client_id")})
    rule = svc.reminder_rule(firm_id)
    log = svc.reminder_log(firm_id, allowed) + deadlines.deadline_reminder_log(firm_id, allowed)
    return api_response(True, {
        "rule": _public_rule(rule),
        "mail_enabled": mail.mail_enabled(),
        "open_requests": [{**{k: v for k, v in s.items() if k != "_request"}, "client_name": names.get(str(s.get("client_id")))}
                          for s in standing],
        "deadlines_offered": deadline_reminder.offered(),
        "deadlines": deadlines.deadline_standing(firm_id, rule, client_ids=allowed),
        "log": sorted(log, key=lambda r: str(r.get("created_at") or ""), reverse=True)[:200],
    })


@router.put("/rule")
@audited("client_reminder_settings", "update", id_in=("firm_id",))
def save_reminder_rule(body: ReminderRuleIn, current_user: dict = Depends(rbac("firm", "admin"))):
    """Write the firm's rule. Switching it on is what lets the daily run mail a client; switching it off stops every reminder."""
    rule = svc.save_reminder_rule(current_user, automatic_on=body.automatic_on, chase_every_days=body.chase_every_days,
                    chase_at_most=body.chase_at_most, message=body.message, deadline_kinds=body.deadline_kinds,
                    deadline_days_before=body.deadline_days_before, deadline_message=body.deadline_message)
    return api_response(True, {"firm_id": current_user["firm_id"], "rule": _public_rule(rule)})

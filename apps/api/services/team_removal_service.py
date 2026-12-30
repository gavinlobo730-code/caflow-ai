"""Take a person who has signed in off the firm's team, and bring them back by inviting them again (POST-A-924).

WHAT A REMOVAL DOES, in this order, so a failure part-way never leaves access behind: the row is switched off, its sessions revoked and
the row marked removed (`users.deleted_at`) in ONE statement; then the clients they were assigned to and their permission ticks are taken
away, so somebody brought back starts as a new colleague does and never silently regains an old client. Nothing they did is touched.

WHAT IT DOES NOT DO: it hands nobody's work to anybody. What is still with them is counted and shown before the question is asked, and the
Partner gives it to somebody. A recurring task that names them makes its tasks unassigned, as it does for a suspended member.

BROUGHT BACK, NOT RE-CREATED. Their sign-in stays linked to this row, and one sign-in belongs to one practice, so a second row for the same
person could never be joined (`accept-invite` refuses it). An invitation to a removed person's address therefore opens the SAME row again,
under the role the Partner chose, and they sign in as they always did; the mail says so. Somebody removed before they ever joined (a record
names them) is sent an ordinary invitation on that row.
"""
from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any, Mapping, Optional

from core import db_provider
from core.observability import capture_soft_failure
from core.urls import frontend_base
from domain.firm import team_removal as rule
from domain.practice.compliance_overdue import SETTLED
from repositories.assignment_repository import assignment_repo
from repositories.user_repository import user_repo
from services import email_service, login_devices_service, practice_mail_service, staff_team_service, user_permission_service
from services.staff_invite_service import Invitation, MailResult

_logger = logging.getLogger("caflow.team_removal")

#: An engagement that is not finished, and a lead still being worked.
_OPEN_ENGAGEMENTS = ("Draft", "Active", "In Progress", "Review")
_LEADS_OVER = ("Exited", "_deleted")

MAIL_NOT_SENT = ("Their access is back, but the mail service did not accept the email that tells them so. Let them know that they can "
                 "sign in as before.")


def _count(query) -> int:
    return int(query.limit(1).execute().count or 0)


def still_with(firm_id: str, member: Mapping[str, Any]) -> dict:
    """{"work": the words for what is open and names them, "clients": how many clients they are assigned to}. Raises when it cannot be read:
    a failed read is not "nothing". No database (local development) holds nothing."""
    clients = len(assignment_repo.list_for_user(firm_id, member["id"]))
    db = db_provider.service_db_or_none()
    if db is None:
        return {"work": [], "clients": clients}
    who, auth_id = str(member["id"]), member.get("auth_user_id")

    counts = {
        "tasks": _count(db.table("tasks").select("id", count="exact").eq("firm_id", firm_id).is_("deleted_at", None)
                        .neq("status", "completed").or_(f"assigned_to.eq.{who},assignee_id.eq.{who}")),
        "obligations": _count(db.table("compliance_records").select("id", count="exact").eq("firm_id", firm_id).is_("deleted_at", None)
                              .not_.in_("status", sorted(SETTLED))
                              .or_(f"preparer_id.eq.{who},reviewer_id.eq.{who},approver_id.eq.{who}")),
        "engagements": _count(db.table("fee_engagements").select("id", count="exact").eq("firm_id", firm_id)
                              .in_("status", list(_OPEN_ENGAGEMENTS))
                              .or_(f"assigned_to.eq.{who},reviewer_id.eq.{who},partner_id.eq.{who}")),
        "recurring_tasks": _count(db.table("task_recurring_configs").select("id", count="exact").eq("firm_id", firm_id)
                                  .eq("is_active", True).eq("assignee_id", who)),
        # A lead's assignee is the sign-in's id and not the member's (migration 566's map of person columns).
        "leads": _count(db.table("leads").select("id", count="exact").eq("firm_id", firm_id).eq("assigned_to", auth_id)
                        .eq("is_converted", False).not_.in_("stage", list(_LEADS_OVER))) if auth_id else 0,
        "workflow_approvals": _count(db.table("workflow_approvals").select("id", count="exact").eq("firm_id", firm_id)
                                     .eq("status", "pending").eq("approver_id", who)),
    }
    return {"work": rule.work_words(counts) + [f"the lead of the team {name}" for name in staff_team_service.names_of_teams_led_by(firm_id, who)], "clients": clients}


def _take_away_grants(firm_id: str, member: Mapping[str, Any]) -> None:
    """The clients they were assigned to and their permission ticks. Their access has already ended, so a failure here is reported and not
    raised; `bring_back` clears them again before it lets anybody in."""
    try:
        assignment_repo.remove_all_for_user(firm_id, member["id"])
        staff_team_service.leave_every_team(firm_id, member["id"])
        user_permission_service.clear_all(db_provider.service_db_or_none(), firm_id, member)
    except Exception as exc:                                            # noqa: BLE001
        capture_soft_failure(exc, operation="team_removal.grants", firm_id=firm_id)


def remove(firm_id: str, member: Mapping[str, Any]) -> Optional[dict]:
    """Mark `member` removed, end their access and every session, and take their grants away. The row as it now stands, or None when it is
    not there to change."""
    now = datetime.now(timezone.utc).isoformat()
    removed = user_repo.update(member["id"], {
        "deleted_at": now, "is_active": False, "sessions_revoked_at": now, "invite_token": None, "invite_expires_at": None,
    }, firm_id=firm_id)
    if not removed:
        return None
    _take_away_grants(firm_id, member)
    login_devices_service.end_all(firm_id, member["id"], "suspended")
    return removed


def bring_back(firm_id: str, former: Mapping[str, Any], *, full_name: str, role: str, invitation: Invitation) -> Optional[dict]:
    """Open a removed person's own row again under the name and role now given. One who had signed in is active at once and signs in as
    before (sessions revoked at the removal stay revoked); one who never had is waiting on `invitation` like any other."""
    _take_away_grants(firm_id, former)
    change: dict = {"deleted_at": None, "is_active": True, "full_name": full_name, "role": role}
    change.update({"status": "active"} if former.get("auth_user_id") else {"status": "invited", **invitation.columns})
    return user_repo.update(former["id"], change, firm_id=firm_id)


def tell_they_are_back(member: Mapping[str, Any], inviter: Mapping[str, Any]) -> MailResult:
    """The mail to somebody brought back. Never raises: their access is back whether or not it goes."""
    practice_name, _ = practice_mail_service.practice_sender(str(member.get("firm_id") or ""))
    try:
        ok = email_service.send_back_on_the_team(
            str(member.get("email") or ""), practice_name=practice_name,
            inviter_name=(str(inviter.get("full_name") or "").strip() or None), role=str(member.get("role") or "a member of staff"),
            sign_in_link=f"{frontend_base()}/login", reply_to=inviter.get("email"))
    except Exception:                                                   # noqa: BLE001 — logged here, and the screen is told it did not go
        _logger.exception("the mail that tells member %s they are back could not be built or sent", member.get("id"))
        ok = False
    return MailResult(True) if ok else MailResult(False, MAIL_NOT_SENT)

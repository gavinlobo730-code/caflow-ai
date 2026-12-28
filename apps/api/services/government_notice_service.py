"""What follows from a notice a CA stands behind: its response task and the word to the partners (ai-16, POST-B-123).

Two doors lead here and no other: a CA approving what the AI read (`routers/document_intelligence_v2.approve_notice`) and a CA typing a notice on the
income-tax notices screen (`services/income_tax_notice_service.record_notice`). A reading nobody has checked never reaches either function.
"""
from __future__ import annotations

import logging
import uuid
from datetime import datetime, timezone
from typing import Mapping, Optional

from core.db_provider import privileged_for
from domain import notices
from domain.day_text import day_text

_logger = logging.getLogger("caflow.government_notices")


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def page_of(notice: Mapping) -> str:
    """The screen the notice is on: the income-tax notices list, or the client's own compliance page for every other kind."""
    if notice.get("notice_type") in notices.INCOME_TAX_TYPES or not notice.get("client_id"):
        return "/income-tax/notices"
    return f"/clients/{notice['client_id']}/compliance"


def create_response_task(db, firm_id: str, client_id: str, notice: Mapping, *, source: str = "AI") -> Optional[str]:
    """A high-priority task to answer the notice, due on the notice's own response date. Returns its id, or None where it could not be made: the
    notice stands without it, and the caller says so. `source` is the task's own vocabulary: AI for a reading, Income Tax for one a CA typed on that screen."""
    try:
        task_id = str(uuid.uuid4())
        db.table("tasks").insert({
            "id": task_id,
            "firm_id": firm_id,
            "client_id": client_id,
            "title": f"Respond to {notices.label(notice, inside_a_sentence=True)} from {notice.get('authority') or 'the issuing authority'}",
            "description": (f"Reference: {notice.get('reference_no') or 'N/A'}. "
                            f"Due: {day_text(notice.get('response_due_date') or 'Not stated')}. {notice.get('description') or ''}"),
            "due_date": notice.get("response_due_date"),
            "priority": "high",
            "status": "todo",
            "source": source,
            "created_at": _now(),
        }).execute()
        return task_id
    except Exception as e:  # noqa: BLE001 - said to the caller as None; the notice itself is recorded
        _logger.warning("Failed to create task for notice: %s", e)
        return None


def tell_partners(db, firm_id: str, notice_id: str, notice: Mapping, *, headline: str = "Government notice approved",
                  except_user_id: Optional[str] = None) -> None:
    """Tell the firm's partners a notice is waiting. Fail-soft: a bell that does not ring never undoes the notice. The person who typed the notice is
    not told about it."""
    try:
        # `users`, not `team_members` (which has no user_id): notifications.user_id FKs to users(id), and users.role is CHECKed to capitalised values.
        partners = db.table("users").select("id,email").eq("firm_id", firm_id).eq("role", "Partner").eq("is_active", True).execute()
        for partner in (partners.data or []):
            if except_user_id and str(partner["id"]) == str(except_user_id):
                continue
            # The body column is `body`, what the row is about goes in `metadata`, and a notice with a response date is a `compliance_due`
            # (the type CHECK has no other word for it).
            privileged_for(db).table("notifications").insert({
                "firm_id": firm_id,
                "user_id": partner["id"],
                "title": f"{headline}: {notice.get('authority') or 'Unknown authority'}",
                "body": (f"Reference: {notice.get('reference_no') or 'N/A'}. "
                         f"Response due: {day_text(notice.get('response_due_date') or 'Not stated')}"),
                "type": "compliance_due",
                "severity": "high",
                "action_url": page_of(notice),
                "metadata": {"entity_type": "government_notice", "entity_id": notice_id},
                "is_read": False,
                "created_at": _now(),
            }).execute()
    except Exception as _notif_err:  # noqa: BLE001 - see above
        _logger.warning("Partner notification failed (non-fatal): %s", _notif_err)

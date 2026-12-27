"""Taking a person off the firm's team: who may not be taken off, and what is still with them (POST-A-924, the owner, 27-12-2026 IST).

A person who has signed in is REMOVED FROM THE TEAM and never deleted: the row stays, marked (`users.deleted_at`), because the entries,
tasks and documents they made name them and the edit log the proviso to Rule 3(1) of the Companies (Accounts) Rules 2014 requires keeps
who made each change. So a removed person is on no list a person is picked from, reaches nothing, and is still named on what they did.
How much of such a row may ever be erased is counsel's question (POST-A-705), and nothing here erases anything.

Pure: no database. `services/team_removal_service` reads and writes.
"""
from __future__ import annotations

from typing import Any, Iterable, Mapping, Optional

from core.permissions import canonical_role


def is_removed(row: Mapping[str, Any]) -> bool:
    return bool(row.get("deleted_at"))


def _name(row: Mapping[str, Any]) -> str:
    return str(row.get("full_name") or row.get("email") or "This person").strip() or "This person"


def leaves_no_partner(members: Iterable[Mapping[str, Any]], user_id: str) -> bool:
    """Whether the firm would have no Partner able to sign in once this person is switched off, removed or given another role. A Partner
    who has not accepted their invitation cannot sign in, so they do not count."""
    return not any(
        str(m.get("id")) != str(user_id) and canonical_role(m.get("role")) == "Partner" and m.get("is_active") is not False
        and m.get("auth_user_id") and not is_removed(m)
        for m in members)


def only_partner_sentence(member: Mapping[str, Any]) -> str:
    return (f"{_name(member)} is the only Partner who can sign in, and a practice cannot be left without one. Make somebody else a "
            "Partner first.")


OWN_REMOVAL = "You cannot remove yourself from the team. Another Partner can."

#: What may still be with a person, in the order it is shown: the key a count is kept under, one of it, and more than one.
WORK_KINDS: tuple[tuple[str, str, str], ...] = (
    ("tasks", "open task", "open tasks"),
    ("obligations", "compliance obligation not yet filed", "compliance obligations not yet filed"),
    ("engagements", "engagement in progress", "engagements in progress"),
    ("recurring_tasks", "recurring task", "recurring tasks"),
    ("leads", "lead in the pipeline", "leads in the pipeline"),
    ("workflow_approvals", "workflow approval waiting", "workflow approvals waiting"),
)


def work_words(counts: Mapping[str, Optional[int]]) -> list[str]:
    """"3 open tasks", "1 engagement in progress": only what there is any of."""
    out = []
    for key, one, many in WORK_KINDS:
        n = int(counts.get(key) or 0)
        if n:
            out.append(f"{n} {one if n == 1 else many}")
    return out

"""The firm's staff list, with each member's live task workload.

ONE ROUTE, AND THE SECOND ONE WAS DELETED ON 24-09-2026.

`PATCH /api/team/{user_id}/role` lived here and was a SECOND WRITE PATH for a
member's role: `PATCH /api/identity/users/{user_id}/role` is the other, it is
what `app/team/page.tsx` calls through `api.identity.changeRole`, and it sits
beside the suspend, reactivate and force-logout routes that make up the rest of
that lifecycle. Nothing in either frontend ever called this one — the
reachability ratchet had it as the single unreachable route on this prefix —
so the two never had to agree, and they did not: this copy validated against a
local `VALID_ROLES` set while identity.py validates against `_CANONICAL`, and
only identity.py's route is part of the state machine the Team screen drives.

Two write paths for one fact is the shape this codebase refuses everywhere
else (one posting kernel, one supplier master, one filing demo). The one that
no screen could reach is the one that goes.
"""
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query
from models.common import api_response
from models.fy import FYLabel
from core import db_provider
from core.ist_clock import fy_bounds, ist_today
from core.permissions import rbac
from core.authz import effective_client_ids, filter_by_client
from repositories.user_repository import user_repo
from repositories.task_repository import task_repo
from services.task_service import compute_team_workload

router = APIRouter(prefix="/api/team", tags=["team"])


@router.get("")
def list_team(current_user: dict = Depends(rbac("team", "read"))):
    firm_id = current_user.get("firm_id")
    members = user_repo.find_all(firm_id=firm_id)
    # M2: the per-member counts are computed over every task in the firm.
    # Narrow to the caller's assigned book first — tasks.client_id is NOT NULL
    # (migration 002), so nothing legitimately client-less is dropped here.
    tasks = filter_by_client(current_user, task_repo.find_all(firm_id=firm_id))
    workload = compute_team_workload(tasks, members)
    return api_response(True, {"team": workload, "total": len(workload)})


# ── each member's work for a financial year (POST-B-344, migration 802) ─────────────────────────────────────────────────

#: The measures the owner chose that nothing in the product records yet, each with why. Shown beside the figures, never as a zero.
NOT_COUNTED = (
    {"measure": "Returns that came back from review",
     "why": "Nothing records a return sent back by its reviewer, so it cannot be counted."},
    {"measure": "Hours against the engagement's budget",
     "why": "An engagement has no hour budget yet (it is being built), so only the hours logged are shown."},
    {"measure": "What late filings cost in fee and interest",
     "why": "The late fee and interest are not yet worked out filing by filing, so only the number of late filings is shown."},
)


@router.get("/performance")
def team_performance(
    financial_year: Annotated[FYLabel, Query(description="e.g. 2026-27")],
    current_user: dict = Depends(rbac("team", "write")),
):
    """Each member's work for a financial year, as plain figures with no combined score (POST-B-344): tasks and filings due in
    the year (on time, late, overdue, open, and the ones whose moment was not recorded, kept apart), how long work waited with
    them, the hours they logged, the clients they carry and the late filings on those clients. Counted in the database
    (`public.team_performance`, migration 802) for the caller's own clients; the measures nothing records are named in
    `not_counted`. Whoever may manage the team reads it (`team` `write`, a Partner's to start with)."""
    db = db_provider.service_db_or_none()
    if db is None:
        raise HTTPException(status_code=503, detail="The team's figures are counted in the database, which is not connected here.")
    start, end = fy_bounds(financial_year)
    scope = effective_client_ids(current_user)
    rows = db.rpc("team_performance", {
        "p_firm_id": current_user["firm_id"], "p_from": start, "p_to": end, "p_today": ist_today().isoformat(),
        "p_client_ids": sorted(scope) if scope is not None else None,
    }).execute().data
    members = [m for m in (rows if isinstance(rows, list) else []) if m.get("is_active") or _has_any_figure(m)]
    return api_response(True, {"financial_year": financial_year, "from": start, "to": end, "as_of": ist_today().isoformat(),
                               "scoped": scope is not None, "members": members, "not_counted": list(NOT_COUNTED)})


_FIGURES = ("tasks_due", "filings_due", "wait_measured", "wait_unmeasured", "minutes_logged", "clients_carried")


def _has_any_figure(member: dict) -> bool:
    """A member who has left is listed only where the year holds something of theirs."""
    return any(int(member.get(k) or 0) for k in _FIGURES)

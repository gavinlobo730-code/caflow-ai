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
from datetime import date
from typing import Annotated, Optional

from domain.day_text import day_text
from fastapi import APIRouter, Depends, HTTPException, Query
from models.common import api_response
from models.fy import FYLabel
from models.iso_date import OptionalIsoDate
from pydantic import BaseModel
from services.audit_service import audited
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


@router.get("/people")
def firm_people(current_user: dict = Depends(rbac("task", "read"))):
    """The names of the firm's people, for every member of staff: who a task or a lead can be given to, and whose name to show on one.

    The browser read `users` itself for this, and row security shows a signed-in person only their OWN row there (migration 153), so on
    Tasks, Recurring tasks and the pipeline each person could pick nobody but themselves and a colleague's task read as "Unassigned" (found
    27-12-2026 IST with POST-A-924; the live practice has one active member, so nobody had met it). A list of names and roles and nothing
    else: the Team screen's own list, with addresses and states, stays `GET /api/identity/users` and a Manager's.

    Somebody switched off or removed from the team is in the list, marked, because their name is still on what they did; `can_be_given_work`
    is the server's word for who a screen may offer. `auth_user_id` is the sign-in they worked here with, whether or not they have since joined
    another practice with it (POST-A-939): it only names them on what they did."""
    return api_response(True, {"people": [
        {"id": u.get("id"), "auth_user_id": u.get("auth_user_id") or u.get("former_auth_user_id"), "full_name": u.get("full_name") or u.get("email") or "",
         "role": u.get("role"), "is_active": u.get("is_active") is not False, "removed": bool(u.get("deleted_at")),
         "can_be_given_work": u.get("is_active") is not False and not u.get("deleted_at") and u.get("role") != "Client"}
        for u in user_repo.find_all(firm_id=current_user.get("firm_id"), include_removed=True)]})


# ── each member's work for a financial year (POST-B-344, migration 802) ─────────────────────────────────────────────────

#: The day the product began to count an obligation sent back from review (migration 926). A year that began before it holds moves nobody counted.
SENT_BACK_COUNTED_FROM = date(2026, 12, 27)

@router.get("/performance")
def team_performance(
    financial_year: Annotated[FYLabel, Query(description="e.g. 2026-27")],
    current_user: dict = Depends(rbac("team", "write")),
):
    """Each member's work for a financial year, as plain figures with no combined score (POST-B-344): tasks and filings due in
    the year (on time, late, overdue, open, sent back from review, and the ones whose moment was not recorded, kept apart), how long
    work waited with them, the hours they logged and how many of them on engagements with an hour budget, the clients they carry and
    the late filings on those clients; what those cost is `/performance/late-filings`. Counted in the database (`public.team_performance`, migrations 802 and 926) for
    the caller's own clients. Whoever may manage the team reads it (`team` `write`, a Partner's to start with)."""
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
                               "scoped": scope is not None, "members": members,
                               "sent_back_note": _sent_back_note(start)})


@router.get("/performance/late-filings")
def team_late_filings(
    financial_year: Annotated[FYLabel, Query(description="e.g. 2026-27")],
    current_user: dict = Depends(rbac("team", "write")),
):
    """The filings counted as late on each member's clients in the year, with the fee and interest the delay cost, and each member's total (POST-B-344). A filing
    whose cost cannot be told says why and is counted apart. What the law charges for the delay, not what the client paid."""
    from domain.practice import late_cost
    from services import late_filing_cost_service
    db = db_provider.service_db_or_none()
    if db is None:
        raise HTTPException(status_code=503, detail="Late filings are listed from the database, which is not connected here.")
    start, end = fy_bounds(financial_year)
    scope = effective_client_ids(current_user)
    filings = late_filing_cost_service.late_filings(db, current_user["firm_id"], start, end, sorted(scope) if scope is not None else None)
    return api_response(True, {"financial_year": financial_year, "filings": filings, "by_member": late_cost.by_member(filings)})


def _sent_back_note(start: str) -> str | None:
    """What a year that began before the count did must say beside it, or None."""
    if start >= SENT_BACK_COUNTED_FROM.isoformat():
        return None
    return (f"Work sent back from review is counted from {day_text(SENT_BACK_COUNTED_FROM)}. Anything sent back earlier in this year was not recorded, so "
            "it is not in the figure.")


_FIGURES = ("tasks_due", "filings_due", "wait_measured", "wait_unmeasured", "minutes_logged", "clients_carried")


def _has_any_figure(member: dict) -> bool:
    """A member who has left is listed only where the year holds something of theirs."""
    return any(int(member.get(k) or 0) for k in _FIGURES)


# ── Appraisals (POST-A-589) ──────────────────────────────────────────────────

class AppraisalIn(BaseModel):
    """One member's appraisal for a year: a rating from 1 to 5, notes, and the increment decided (a monthly amount in paise and
    the date it takes effect, both or neither). Nothing here is proposed by a formula."""
    rating: int
    notes: Optional[str] = None
    increment_monthly_paise: Optional[int] = None
    increment_effective_from: OptionalIsoDate = None


@router.get("/appraisals")
def list_appraisals(
    financial_year: Annotated[FYLabel, Query(description="e.g. 2026-27")],
    current_user: dict = Depends(rbac("team", "write")),
):
    """Every member's appraisal for a year, for whoever may manage the team (`team` `write`, a Partner's to start with), shown
    beside the year's performance figures."""
    from services import team_appraisal_service
    rows = team_appraisal_service.for_year(current_user["firm_id"], financial_year)
    return api_response(True, {"financial_year": financial_year, "appraisals": rows, "payroll_note": PAYROLL_NOTE})


@router.get("/appraisals/mine")
def my_appraisals(current_user: dict = Depends(rbac("identity", "read"))):
    """The caller's own appraisals, every year, newest first, and nobody else's: the member is the signed-in person, so there is
    no id for a caller to substitute."""
    from services import team_appraisal_service
    rows = team_appraisal_service.of_member(current_user["firm_id"], current_user["id"])
    return api_response(True, {"appraisals": rows, "payroll_note": PAYROLL_NOTE})


@router.put("/appraisals/{member_id}")
@audited("team_appraisal", "save")
def save_appraisal(
    member_id: str,
    body: AppraisalIn,
    financial_year: Annotated[FYLabel, Query(description="e.g. 2026-27")],
    current_user: dict = Depends(rbac("team", "write")),
):
    """Record or change one member's appraisal for a year. The member is asked to be the firm's first."""
    from services import named_row_ownership, team_appraisal_service
    named_row_ownership.member_is_the_firms(db_provider.service_db_or_none(), current_user["firm_id"], member_id)
    row = team_appraisal_service.save(
        current_user["firm_id"], member_id, financial_year, rating=body.rating, notes=body.notes,
        increment_monthly_paise=body.increment_monthly_paise, increment_effective_from=body.increment_effective_from,
        decided_by=current_user["id"])
    return api_response(True, {"appraisal": row})


#: Said wherever an increment is shown: recording one changes no salary until it is carried into the payroll, which is marked.
PAYROLL_NOTE = ("Recording an increment changes no salary by itself. It is carried into the firm's own payroll as a separate step, and is marked here once "
                "it is.")

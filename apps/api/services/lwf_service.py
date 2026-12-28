"""What is recorded of a client and the Labour Welfare Fund of each State its staff work in (migration 947, POST-A-934).

`domain/payroll/lwf` is the rule; this reads and writes `client_lwf_registrations`, which only the API may touch: every read and write goes through the
privileged client whatever client the caller holds, and names the firm and the client.
"""
from __future__ import annotations

from datetime import date
from typing import Any, Optional

from fastapi import HTTPException

from core.db_provider import privileged_for, service_db_or_503
from domain.payroll import contribution_rate, lwf
from domain.payroll.lwf import Registration

_RELEASED = ("finalized", "paid")


def registrations(db: Any, firm_id: str, client_id: str) -> dict[str, Registration]:
    """The client's answer for each State it has given one for. A failed read raises: a deduction is not worked out on "nothing recorded" because the
    database was away."""
    rows = (privileged_for(db).table("client_lwf_registrations").select("state, is_reached, reached_since, board_number")
            .eq("firm_id", firm_id).eq("client_id", client_id).execute().data) or []
    return {str(r["state"]).upper(): Registration(
        bool(r["is_reached"]), date.fromisoformat(str(r["reached_since"])[:10]) if r.get("reached_since") else None, r.get("board_number") or "") for r in rows}


def staff_by_state(db: Any, firm_id: str, client_id: str) -> dict[str, int]:
    """How many active employees the client has in each State."""
    from core.db_paging import fetch_all
    found: dict[str, int] = {}
    for e in fetch_all(lambda: privileged_for(db).table("payroll_employees").select("id, pt_state").eq("firm_id", firm_id).eq("client_id", client_id)
                       .eq("is_active", True), "id", label="lwf.staff_by_state"):
        code = str(e.get("pt_state") or "").strip().upper()
        if code:
            found[code] = found.get(code, 0) + 1
    return found


def _refuse_a_change_under_a_released_month(db: Any, firm_id: str, client_id: str, state: str, before: Registration, after: Registration) -> None:
    """A released month keeps what its payslips deducted, so the record may not come to say another thing of it."""
    rows = (privileged_for(db).table("payroll_runs").select("month").eq("firm_id", firm_id).eq("client_id", client_id)
            .in_("status", list(_RELEASED)).execute().data) or []
    for month in sorted({str(r["month"])[:7] for r in rows}):
        on = lwf.count_day(state, int(month[:4]), int(month[5:7]))
        if on is not None and lwf.rate_on(state, on) and before.reaches(on) is not None and bool(before.reaches(on)) != bool(after.reaches(on)):
            raise HTTPException(status_code=409, detail=(
                f"The payroll of {contribution_rate.month_words(month)} is released, and this would change whether the fund was owed in it. Choose a later day, or "
                "take that release back first."))


def record(db: Any, *, firm_id: str, client_id: str, state: str, reached: bool, since: Optional[date], number: Optional[str], user_id: Optional[str]) -> None:
    code, number = (state or "").strip().upper(), (number or "").strip()
    if code not in lwf.MODELLED_STATES:
        raise HTTPException(status_code=422, detail="The fund is worked out here for Maharashtra and Karnataka only.")
    if len(number) > 60:
        raise HTTPException(status_code=422, detail="The number the Board gave is at most 60 characters.")
    after = Registration(reached, since if reached else None, number)
    _refuse_a_change_under_a_released_month(db, firm_id, client_id, code, registrations(db, firm_id, client_id).get(code, Registration()), after)
    (service_db_or_503("Recording the Labour Welfare Fund").table("client_lwf_registrations").upsert({
        "firm_id": firm_id, "client_id": client_id, "state": code, "is_reached": after.reached,
        "reached_since": after.since.isoformat() if after.since else None, "board_number": after.number or None, "updated_by": user_id},
        on_conflict="firm_id,client_id,state").execute())

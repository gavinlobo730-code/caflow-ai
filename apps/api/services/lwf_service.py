"""What is recorded of a client and the Labour Welfare Fund of each State its staff work in (migration 947, POST-A-934).

`domain/payroll/lwf` is the rule; this reads and writes `client_lwf_registrations`, which only the API may touch: every read and write goes through the
privileged client whatever client the caller holds, and names the firm and the client.
"""
from __future__ import annotations

from collections import defaultdict
from datetime import date
from typing import Any, Mapping, Optional

from fastapi import HTTPException

from core.db_provider import privileged_for, service_db_or_503
from core.ist_clock import ist_today
from domain.payroll import contribution_rate, lwf, lwf_recorded
from domain.payroll.lwf import Act, Recorded, Registration

_RELEASED = ("finalized", "paid")


def recorded_amounts(db: Any, firm_id: str) -> list[dict]:
    """The sets of amounts the firm recorded for other States, newest first within a State."""
    return (privileged_for(db).table("firm_lwf_amounts").select(
        "id, state, effective_from, employee_paise, employer_paise, count_months, pay_by_months, pay_by_day, establishment, from_people, leaves_out, "
        "notification_reference, notification_date, note").eq("firm_id", firm_id).order("state").order("effective_from", desc=True).execute().data) or []


def acts(db: Any, firm_id: str) -> dict[str, Act]:
    """Every State whose fund can be worked out for this firm: the two held here and those it recorded."""
    return lwf_recorded.acts_of(recorded_amounts(db, firm_id))


def registrations(db: Any, firm_id: str, client_id: str) -> Recorded:
    """The client's answer for each State it has given one for, with the firm's own States in it. A failed read raises: a deduction is not worked out on
    "nothing recorded" because the database was away."""
    rows = (privileged_for(db).table("client_lwf_registrations").select("state, is_reached, reached_since, board_number")
            .eq("firm_id", firm_id).eq("client_id", client_id).execute().data) or []
    return Recorded({str(r["state"]).upper(): Registration(
        bool(r["is_reached"]), date.fromisoformat(str(r["reached_since"])[:10]) if r.get("reached_since") else None, r.get("board_number") or "") for r in rows},
        acts(db, firm_id))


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


def _refuse_a_change_under_a_released_month(db: Any, firm_id: str, client_id: str, state: str, before: Registration, after: Registration,
                                            held: Mapping[str, Act]) -> None:
    """A released month keeps what its payslips deducted, so the record may not come to say another thing of it."""
    rows = (privileged_for(db).table("payroll_runs").select("month").eq("firm_id", firm_id).eq("client_id", client_id)
            .in_("status", list(_RELEASED)).execute().data) or []
    for month in sorted({str(r["month"])[:7] for r in rows}):
        on = lwf.count_day(state, int(month[:4]), int(month[5:7]), held)
        if on is not None and lwf.rate_on(state, on, held) and before.reaches(on) is not None and bool(before.reaches(on)) != bool(after.reaches(on)):
            raise HTTPException(status_code=409, detail=(
                f"The payroll of {contribution_rate.month_words(month)} is released, and this would change whether the fund was owed in it. Choose a later day, or "
                "take that release back first."))


def record(db: Any, *, firm_id: str, client_id: str, state: str, reached: bool, since: Optional[date], number: Optional[str], user_id: Optional[str]) -> None:
    code, number = (state or "").strip().upper(), (number or "").strip()
    recorded = registrations(db, firm_id, client_id)
    if code not in recorded.acts:
        raise HTTPException(status_code=422, detail="The fund is worked out here for Maharashtra and Karnataka, and for a State you have recorded under Settings, "
                                                    "Statutory values.")
    if len(number) > 60:
        raise HTTPException(status_code=422, detail="The number the Board gave is at most 60 characters.")
    after = Registration(reached, since if reached else None, number)
    _refuse_a_change_under_a_released_month(db, firm_id, client_id, code, recorded.get(code, Registration()), after, recorded.acts)
    (service_db_or_503("Recording the Labour Welfare Fund").table("client_lwf_registrations").upsert({
        "firm_id": firm_id, "client_id": client_id, "state": code, "is_reached": after.reached,
        "reached_since": after.since.isoformat() if after.since else None, "board_number": after.number or None, "updated_by": user_id},
        on_conflict="firm_id,client_id,state").execute())


# ── what a firm recorded of another State ──────────────────────────────────────

def _refuse_if_a_released_month_would_change(db: Any, firm_id: str, state: str, before: list[dict], after: list[dict]) -> None:
    """A released month keeps what its payslips took and the day it is paid by, so a set may not be added, changed or removed under one. The clients asked are
    those recorded as within the State's fund."""
    reached = (privileged_for(db).table("client_lwf_registrations").select("client_id, reached_since").eq("firm_id", firm_id).eq("state", state)
               .eq("is_reached", True).execute().data) or []
    if not reached:
        return
    since = {str(r["client_id"]): str(r.get("reached_since") or "")[:10] for r in reached}
    was, now = lwf_recorded.acts_of(before), lwf_recorded.acts_of(after)

    def owed(held: Mapping[str, Act], year: int, month: int) -> Any:
        on = lwf.count_day(state, year, month, held)
        rate = lwf.rate_on(state, on, held) if on else None
        return on and rate and (on, rate.employee_paise, rate.employer_paise, held[state].paid_by(on), sorted(held[state].leaves_out))
    from core.db_paging import fetch_all
    released: dict[str, set[str]] = defaultdict(set)
    ids = sorted(since)
    for i in range(0, len(ids), 100):
        chunk = ids[i:i + 100]
        for run in fetch_all(lambda chunk=chunk: privileged_for(db).table("payroll_runs").select("id, client_id, month").eq("firm_id", firm_id)
                             .in_("client_id", chunk).in_("status", list(_RELEASED)), "id", label="lwf.released_months"):
            released[str(run["month"])[:7]].add(str(run["client_id"]))
    for month in sorted(released):
        year, number = int(month[:4]), int(month[5:7])
        a, b = owed(was, year, number), owed(now, year, number)
        clients = {c for c in released[month] if since[c] <= ((a or b) and (a or b)[0].isoformat() or "")}
        if a != b and clients:
            raise HTTPException(status_code=409, detail=(
                f"The payroll of {contribution_rate.month_words(month)} is released for {len(clients)} {'client' if len(clients) == 1 else 'clients'} within this "
                "State's fund, and this would change what was owed in it. Record new amounts from a later day, or take that release back first."))


def record_amounts(db: Any, *, firm_id: str, row: dict, user_id: Optional[str]) -> None:
    """One State's set from its day, replacing a set from the same day."""
    code, begins = str(row["state"]).upper(), str(row["effective_from"])[:10]
    every = recorded_amounts(db, firm_id)
    mine = [r for r in every if r["state"] == code]
    others = [r for r in mine if str(r["effective_from"])[:10] != begins]
    problem = lwf_recorded.problem_with(row, others, ist_today())
    if problem:
        raise HTTPException(status_code=422, detail=problem)
    _refuse_if_a_released_month_would_change(db, firm_id, code, mine, [*others, row])
    (service_db_or_503("Recording the Labour Welfare Fund").table("firm_lwf_amounts").upsert({
        "firm_id": firm_id, "state": code, "effective_from": begins, "employee_paise": row["employee_paise"], "employer_paise": row["employer_paise"],
        "count_months": row["count_months"], "pay_by_months": row["pay_by_months"], "pay_by_day": row["pay_by_day"], "establishment": row["establishment"],
        "from_people": row["from_people"], "leaves_out": row["leaves_out"], "notification_reference": row["notification_reference"],
        "notification_date": row["notification_date"], "note": row["note"], "recorded_by": user_id}, on_conflict="firm_id,state,effective_from").execute())


def remove_amounts(db: Any, *, firm_id: str, state: str, effective_from: str) -> None:
    code = (state or "").strip().upper()
    mine = [r for r in recorded_amounts(db, firm_id) if r["state"] == code]
    kept = [r for r in mine if str(r["effective_from"])[:10] != effective_from]
    if len(kept) == len(mine):
        raise HTTPException(status_code=404, detail="Those amounts are not recorded.")
    _refuse_if_a_released_month_would_change(db, firm_id, code, mine, kept)
    (service_db_or_503("Removing the recorded amounts").table("firm_lwf_amounts").delete().eq("firm_id", firm_id).eq("state", code)
     .eq("effective_from", effective_from).execute())

"""The kind of employer a client was recorded as for provident fund at ten per cent. (migration 940, POST-A-933).

`domain/payroll/contribution_rate` is the rule; this reads and writes the three columns of `client_payroll_settings` that hold it, with the privileged
client, naming the firm and the client.
"""
from __future__ import annotations

from typing import Any, Optional

from fastapi import HTTPException

from core.db_provider import privileged_for, service_db_or_503
from domain.payroll import contribution_rate
from domain.payroll.contribution_rate import ClientPf, Reduced

_RELEASED = ("finalized", "paid")


def of_client(db: Any, firm_id: str, client_id: str) -> ClientPf:
    """What the client's payroll settings decide of its provident fund. A failed read raises: a deduction must not be worked out on "nothing recorded"
    because the database was away."""
    rows = (privileged_for(db).table("client_payroll_settings")
            .select("employer_pf_in_half_test, pf_reduced_class, pf_reduced_from, pf_reduced_to")
            .eq("firm_id", firm_id).eq("client_id", client_id).limit(1).execute().data) or []
    if not rows:
        return contribution_rate.NOTHING_RECORDED
    return ClientPf(rows[0].get("employer_pf_in_half_test"), contribution_rate.of_settings(rows[0]))


def _released_months(db: Any, firm_id: str, client_id: str) -> list[str]:
    rows = (privileged_for(db).table("payroll_runs").select("month").eq("firm_id", firm_id).eq("client_id", client_id)
            .in_("status", list(_RELEASED)).gte("month", contribution_rate.FROM_MONTH).execute().data) or []
    return sorted({str(r["month"])[:7] for r in rows})


def _refuse_a_change_under_a_released_month(db: Any, firm_id: str, client_id: str, before: Optional[Reduced], after: Optional[Reduced]) -> None:
    """A released month keeps the rate its payslips deducted at, so the record may not come to say another one of it."""
    changed = [m for m in _released_months(db, firm_id, client_id)
               if bool(before and before.covers(m)) != bool(after and after.covers(m))]
    if changed:
        raise HTTPException(status_code=409, detail=(
            f"The payroll of {contribution_rate.month_words(changed[0])} is released, and this would change the provident fund rate it was worked out at. "
            "Choose months after it, or take that release back first."))


def record(db: Any, *, firm_id: str, client_id: str, kind: Optional[str], first_month: Optional[str], last_month: Optional[str],
           user_id: Optional[str]) -> Optional[Reduced]:
    """Record the class and its months, or none at all (`kind` None: twelve per cent. for every month)."""
    after = None
    if kind is not None:
        wrong = contribution_rate.problems(kind=kind, first_month=first_month, last_month=last_month)
        if wrong:
            raise HTTPException(status_code=422, detail=" ".join(wrong))
        after = Reduced(kind, str(first_month), str(last_month) if last_month else None)
    _refuse_a_change_under_a_released_month(db, firm_id, client_id, of_client(db, firm_id, client_id).reduced, after)
    (service_db_or_503("Recording the provident fund rate").table("client_payroll_settings").upsert({
        "firm_id": firm_id, "client_id": client_id, "updated_by": user_id,
        "pf_reduced_class": after.kind if after else None,
        "pf_reduced_from": f"{after.first_month}-01" if after else None,
        "pf_reduced_to": f"{after.last_month}-01" if after and after.last_month else None}, on_conflict="firm_id,client_id").execute())
    return after

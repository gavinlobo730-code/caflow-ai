"""E and F for CGST Rules 42 and 43, less what the CA has recorded as left out of them (POST-B-111, migration 971).

`gst_return_service.outward_turnover` reads the books; `domain/gst/exempt_turnover` says what comes out and of which figure.
"""
from __future__ import annotations

from datetime import date
from typing import Mapping, Optional

from fastapi import HTTPException

from core.db_provider import privileged_for
from domain.gst import exempt_turnover as rule


def first_day(period: str) -> date:
    return date(int(period[2:]), int(period[:2]), 1)


def recorded(db, firm_id: str, client_id: str, periods: list[str]) -> dict[str, int]:
    """The amounts recorded for these tax periods, added together by kind."""
    rows = (privileged_for(db).table("gst_exempt_turnover_exclusions").select("period, kind, amount_paise")
            .eq("firm_id", firm_id).eq("client_id", client_id).in_("period", periods).execute().data) or []
    out: dict[str, int] = {}
    for r in rows:
        out[str(r["kind"])] = out.get(str(r["kind"]), 0) + int(r["amount_paise"])
    return out


def of_period(db, firm_id: str, client_id: str, period: str) -> dict:
    """What can be recorded for the period, and what is."""
    amounts = recorded(db, firm_id, client_id, [period])
    return {"period": period, "kinds": [{"key": k.key, "label": k.label, "from_total": k.from_total, "amount_paise": amounts.get(k.key)} for k in rule.kinds_for(first_day(period))]}


def save(db, firm_id: str, client_id: str, period: str, amounts: Mapping[str, int], *, by: Optional[str]) -> dict:
    """Put the period's amounts in place of what was recorded. Checked against the period's own turnover first, so a figure larger than what it is inside of is refused."""
    from services import gst_return_service
    wanted = {k: int(v) for k, v in amounts.items() if v}
    if wanted:
        book = gst_return_service.outward_turnover(db, firm_id, client_id, period)
        problem = rule.problem_with(wanted, first_day(period), exempt_paise=int(book["exempt_paise"]), total_paise=int(book["total_paise"]))
        if problem:
            raise HTTPException(status_code=422, detail=problem)
    # The new amounts first and what they replace after, so a failure between the two leaves an amount too many on the screen and never a period with none.
    if wanted:
        privileged_for(db).table("gst_exempt_turnover_exclusions").upsert([
            {"firm_id": firm_id, "client_id": client_id, "period": period, "kind": k, "amount_paise": v, "created_by": by} for k, v in wanted.items()],
            on_conflict="client_id,period,kind").execute()
    gone = [k.key for k in rule.KINDS if k.key not in wanted]
    if gone:
        (privileged_for(db).table("gst_exempt_turnover_exclusions").delete().eq("firm_id", firm_id).eq("client_id", client_id).eq("period", period)
         .in_("kind", gone).execute())
    return of_period(db, firm_id, client_id, period)


def turnover(db, firm_id: str, client_id: str, period: str, frequency: Optional[str] = None) -> dict:
    """`outward_turnover`, with E and F as the two rules divide them. `exempt_paise` and `total_paise` are after what comes out; `breakdown` stays what the books say."""
    from services import gst_return_service
    book = gst_return_service.outward_turnover(db, firm_id, client_id, period, frequency) if frequency else gst_return_service.outward_turnover(db, firm_id, client_id, period)
    months = list((book.get("period_window") or {}).get("months") or [period])
    amounts = recorded(db, firm_id, client_id, months)
    try:
        f = rule.exclude(exempt_paise=int(book["exempt_paise"]), total_paise=int(book["total_paise"]), amounts=amounts, period_start=first_day(months[0]))
    except rule.ExclusionProblem as exc:
        # The books have moved since the amounts were recorded: neither the old fraction nor a clipped one is the period's.
        raise HTTPException(status_code=422, detail=f"What is recorded as left out of the exempt supplies no longer fits this period. {exc}") from exc
    return {**book, "exempt_paise": f.exempt_paise, "total_paise": f.total_paise, "caveats": [*(book.get("caveats") or []), *f.caveats]}

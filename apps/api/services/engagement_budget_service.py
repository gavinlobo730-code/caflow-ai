"""Engagement budgets (POST-B-325): set an engagement's hour and fee budget and its alert level, and read how much of each its
time entries have used. The arithmetic is domain/practice/engagement_budget.py; this reads and writes, on the privileged client,
after the route has asked the caller's scope, with every read and write carrying the firm.
"""
from __future__ import annotations

from typing import Optional

from fastapi import HTTPException

from core import db_provider
from core.db_paging import fetch_all_in
from domain.practice import engagement_budget as eb


def set_budget(firm_id: str, engagement_id: str, minutes: Optional[int], fee_paise: Optional[int],
               alert_percent: Optional[int]) -> dict:
    problem = eb.budget_problem(minutes, fee_paise, alert_percent)
    if problem:
        raise HTTPException(status_code=422, detail=problem)
    values = {"budget_minutes": minutes, "budget_fee_paise": fee_paise, "budget_alert_percent": alert_percent}
    db = db_provider.service_db_or_none()
    if db is None:
        from repositories.engagement_repository import engagement_repo
        e = engagement_repo.find_by_id(engagement_id)
        if not e or e.get("firm_id") != firm_id:
            raise HTTPException(status_code=404, detail="Engagement not found")
        e.update(values)
        return {"engagement_id": engagement_id, **values}
    res = db.table("fee_engagements").update({
        "budget_minutes": minutes, "budget_fee_paise": fee_paise, "budget_alert_percent": alert_percent,
    }).eq("firm_id", firm_id).eq("id", engagement_id).execute()
    if not res.data:
        raise HTTPException(status_code=404, detail="Engagement not found")
    return {"engagement_id": engagement_id, **values}


def _entries_by_engagement(firm_id: str, engagement_ids: list[str]) -> dict[str, list[dict]]:
    db = db_provider.service_db_or_none()
    out: dict[str, list[dict]] = {i: [] for i in engagement_ids}
    if db is None or not engagement_ids:
        return out
    rows = fetch_all_in(
        lambda: db.table("time_entries").select("id, engagement_id, duration_minutes, billable_rate_paise").eq("firm_id", firm_id),
        "engagement_id", engagement_ids, key="id", label="engagement_budget_service.time_entries")
    for r in rows:
        out.setdefault(str(r.get("engagement_id")), []).append(r)
    return out


def burns(firm_id: str, engagements: list[dict]) -> list[dict]:
    """The burn of each engagement given (already scoped to the caller), with its id, client and service named."""
    ids = [str(e["id"]) for e in engagements if e.get("id")]
    entries = _entries_by_engagement(firm_id, ids)
    return [{"engagement_id": str(e["id"]), "client_id": e.get("client_id"), "service_type": e.get("service_type"),
             "status": e.get("status"), **eb.burn(e, entries.get(str(e["id"]), []))} for e in engagements if e.get("id")]

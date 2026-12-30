"""Engagement budgets (POST-B-325): set an engagement's hour and fee budget and its alert level, and read how much of each its
time entries have used. The arithmetic is domain/practice/engagement_budget.py; this reads and writes, on the privileged client,
after the route has asked the caller's scope, with every read and write carrying the firm.
"""
from __future__ import annotations

import logging
from typing import Any, Mapping, Optional

from fastapi import HTTPException

from core import db_provider
from core.db_paging import fetch_all_in
from domain.practice import engagement_budget as eb
from repositories.notifications_repository import notifications_repo
from repositories.user_repository import user_repo

_logger = logging.getLogger("caflow.engagement_budgets")


def set_budget(firm_id: str, engagement_id: str, minutes: Optional[int], fee_paise: Optional[int],
               alert_percent: Optional[int]) -> dict:
    problem = eb.budget_problem(minutes, fee_paise, alert_percent)
    if problem:
        raise HTTPException(status_code=422, detail=problem)
    values = {"budget_minutes": minutes, "budget_fee_paise": fee_paise, "budget_alert_percent": alert_percent}
    db = db_provider.service_db_or_none()
    if db is None:
        from repositories.engagement_repository import engagement_repo
        e = engagement_repo.find_by_id(engagement_id, firm_id=firm_id)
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


def tell_when_a_budget_is_reached(firm_id: str, before: Optional[Mapping[str, Any]], after: Optional[Mapping[str, Any]]) -> int:
    """Tell the firm's Partners when this change to a time entry carried its engagement to its alert level or past its budget. Returns how many were told.

    Asked by the routes that record time, after the entry is saved: a bell that cannot ring never undoes the time. An engagement with no budget costs one
    read. A Partner, because a fee is a Partner's and the budgets are on their own screen."""
    # An entry's engagement is its own client's (`time_rates_service` refuses another's), so an entry with no client has none.
    engagement_id, client_id = (after or {}).get("engagement_id"), (after or {}).get("client_id")
    db = db_provider.service_db_or_none()
    if db is None or not engagement_id or not client_id or not after:
        return 0
    try:
        found = (db.table("fee_engagements").select("id, client_id, service_type, budget_minutes, budget_fee_paise, budget_alert_percent")
                 .eq("firm_id", firm_id).eq("id", engagement_id).eq("client_id", client_id).limit(1).execute().data) or []
        if not found or (found[0].get("budget_minutes") is None and found[0].get("budget_fee_paise") is None):
            return 0
        engagement = found[0]
        now = eb.risen(engagement, _entries_by_engagement(firm_id, [str(engagement_id)])[str(engagement_id)], dict(before) if before else None, dict(after))
        if now is None:
            return 0
        named = (db.table("clients").select("client_name").eq("firm_id", firm_id).eq("id", engagement["client_id"]).limit(1).execute().data) or []
        client = (named[0].get("client_name") if named else None) or "A client"
        work = str(engagement.get("service_type") or "engagement").replace("_", " ")
        told = 0
        for person in user_repo.find_all(firm_id=firm_id, role="Partner"):
            if person.get("is_active") is False or not person.get("id"):
                continue
            notifications_repo.create({
                "firm_id": firm_id, "user_id": person["id"], "type": "engagement_budget", "severity": "high" if now["over_budget"] else "medium",
                "title": f"{client}: {'over budget' if now['over_budget'] else 'budget level reached'}",
                "body": f"{work[:1].upper()}{work[1:]}. {now['sentence']} {_used(now)}",
                "action_url": "/time?tab=rates", "metadata": {"entity_type": "fee_engagement", "entity_id": str(engagement_id)},
                "is_read": False, "is_archived": False,
            }, db=db)
            told += 1
        return told
    except Exception:                                                                                       # noqa: BLE001 - said above
        _logger.warning("could not tell the Partners of firm %s about the budget of engagement %s", firm_id, engagement_id, exc_info=True)
        return 0


def _used(now: Mapping[str, Any]) -> str:
    """What of each budget is used, in words."""
    parts = []
    if now.get("hours_used_bps") is not None:
        parts.append(f"{now['hours_used_bps'] // 100}% of its hours")
    if now.get("fee_used_bps") is not None:
        parts.append(f"{now['fee_used_bps'] // 100}% of its fee")
    return f"Used: {' and '.join(parts)}." if parts else ""

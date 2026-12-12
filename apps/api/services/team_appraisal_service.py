"""Team appraisals (POST-A-589): read and write `team_appraisals` on the privileged client, every read and write carrying the firm,
after the route has asked who the caller is. Mock mode keeps them in memory."""
from __future__ import annotations

from datetime import date
from typing import Optional

from fastapi import HTTPException

from core import db_provider
from core.db_paging import fetch_all
from core.ist_clock import ist_now
from domain.practice import appraisal

_MOCK: dict[tuple[str, str, str], dict] = {}


def for_year(firm_id: str, financial_year: str) -> list[dict]:
    db = db_provider.service_db_or_none()
    if db is None:
        return [r for (f, _m, y), r in _MOCK.items() if f == firm_id and y == financial_year]
    return fetch_all(lambda: db.table("team_appraisals").select("id, member_id, financial_year, rating, notes, increment_monthly_paise, increment_effective_from, decided_by, decided_at, updated_at").eq("firm_id", firm_id).eq("financial_year", financial_year),
                     key="id", label="team_appraisal_service.for_year")


def of_member(firm_id: str, member_id: str) -> list[dict]:
    db = db_provider.service_db_or_none()
    if db is None:
        return sorted((r for (f, m, _y), r in _MOCK.items() if f == firm_id and m == member_id),
                      key=lambda r: r["financial_year"], reverse=True)
    rows = fetch_all(lambda: db.table("team_appraisals").select("id, member_id, financial_year, rating, notes, increment_monthly_paise, increment_effective_from, decided_by, decided_at, updated_at").eq("firm_id", firm_id).eq("member_id", member_id),
                     key="id", label="team_appraisal_service.of_member")
    return sorted(rows, key=lambda r: r.get("financial_year") or "", reverse=True)


def save(firm_id: str, member_id: str, financial_year: str, *, rating: int, notes: Optional[str],
         increment_monthly_paise: Optional[int], increment_effective_from: Optional[date | str], decided_by: str) -> dict:
    p = appraisal.problem(rating, notes, increment_monthly_paise, increment_effective_from)
    if p:
        raise HTTPException(status_code=422, detail=p)
    row = {"firm_id": firm_id, "member_id": member_id, "financial_year": financial_year, "rating": rating,
           "notes": (notes or "").strip() or None, "increment_monthly_paise": increment_monthly_paise,
           # The route's date type hands over checked ISO text; a date object is written the same way.
           "increment_effective_from": str(increment_effective_from)[:10] if increment_effective_from else None,
           "decided_by": decided_by, "decided_at": ist_now().isoformat(), "updated_at": ist_now().isoformat()}
    db = db_provider.service_db_or_none()
    if db is None:
        key = (firm_id, member_id, financial_year)
        _MOCK[key] = {"id": (_MOCK.get(key) or {}).get("id") or f"appr-{len(_MOCK) + 1}", **row}
        return _MOCK[key]
    # One a member a year (the table's unique key): change the year's row where there is one, else write it.
    found = (db.table("team_appraisals").select("id").eq("firm_id", firm_id).eq("member_id", member_id)
             .eq("financial_year", financial_year).limit(1).execute())
    existing = (getattr(found, "data", None) or [None])[0]
    if existing:
        res = (db.table("team_appraisals").update({
            "rating": row["rating"], "notes": row["notes"], "increment_monthly_paise": row["increment_monthly_paise"],
            "increment_effective_from": row["increment_effective_from"], "decided_by": row["decided_by"],
            "decided_at": row["decided_at"], "updated_at": row["updated_at"],
        }).eq("firm_id", firm_id).eq("id", existing["id"]).execute())
    else:
        # The row is written out here, its firm with it, so the firm it is written for is read off the statement itself.
        res = db.table("team_appraisals").insert({
            "firm_id": firm_id, "member_id": member_id, "financial_year": financial_year, "rating": row["rating"],
            "notes": row["notes"], "increment_monthly_paise": row["increment_monthly_paise"],
            "increment_effective_from": row["increment_effective_from"], "decided_by": row["decided_by"],
            "decided_at": row["decided_at"], "updated_at": row["updated_at"],
        }).execute()
    out = (res.data or [None])[0]
    if not out:
        raise HTTPException(status_code=500, detail="The appraisal was not saved.")
    return out

"""Team appraisals (POST-A-589): read and write `team_appraisals` on the privileged client, every read and write carrying the firm,
after the route has asked who the caller is. Mock mode keeps them in memory.

An increment carried into the firm's payroll (`appraisal_increment_service`) is a salary there, so it is not changed here any more; the rating and the notes
are. What a reader is told is only whether it is in the payroll, never which payroll row it is."""
from __future__ import annotations

from datetime import date
from typing import Optional

from fastapi import HTTPException

from core import db_provider
from core.db_paging import fetch_all
from core.ist_clock import ist_now
from domain.practice import appraisal

_MOCK: dict[tuple[str, str, str], dict] = {}

IN_THE_PAYROLL = ("This increment is already in the firm's payroll, so it is not changed here. Its rating and notes can be. To change the salary, record a revision on "
                  "the employee's own record in payroll.")


def _told(row: dict) -> dict:
    """The row as a reader is given it."""
    return {**{k: v for k, v in row.items() if k != "salary_revision_id"}, "in_payroll": bool(row.get("salary_revision_id"))}


def for_year(firm_id: str, financial_year: str) -> list[dict]:
    db = db_provider.service_db_or_none()
    if db is None:
        return [r for (f, _m, y), r in _MOCK.items() if f == firm_id and y == financial_year]
    rows = fetch_all(lambda: db.table("team_appraisals").select("id, member_id, financial_year, rating, notes, increment_monthly_paise, increment_effective_from, decided_by, decided_at, updated_at, salary_revision_id").eq("firm_id", firm_id).eq("financial_year", financial_year),
                     key="id", label="team_appraisal_service.for_year")
    return [_told(r) for r in rows]


def of_member(firm_id: str, member_id: str) -> list[dict]:
    db = db_provider.service_db_or_none()
    if db is None:
        return sorted((r for (f, m, _y), r in _MOCK.items() if f == firm_id and m == member_id),
                      key=lambda r: r["financial_year"], reverse=True)
    rows = fetch_all(lambda: db.table("team_appraisals").select("id, member_id, financial_year, rating, notes, increment_monthly_paise, increment_effective_from, decided_by, decided_at, updated_at, salary_revision_id").eq("firm_id", firm_id).eq("member_id", member_id),
                     key="id", label="team_appraisal_service.of_member")
    return [_told(r) for r in sorted(rows, key=lambda r: r.get("financial_year") or "", reverse=True)]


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
    found = (db.table("team_appraisals").select("id, increment_monthly_paise, increment_effective_from, salary_revision_id").eq("firm_id", firm_id).eq("member_id", member_id)
             .eq("financial_year", financial_year).limit(1).execute())
    existing = (getattr(found, "data", None) or [None])[0]
    if existing and existing.get("salary_revision_id") and (existing.get("increment_monthly_paise") != row["increment_monthly_paise"]
                                                            or str(existing.get("increment_effective_from") or "")[:10] != (row["increment_effective_from"] or "")):
        raise HTTPException(status_code=409, detail=IN_THE_PAYROLL)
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
    return _told(out)

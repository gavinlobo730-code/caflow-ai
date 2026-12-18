"""A client's business turnover for a year, the s.194Q buyer test (POST-A-612; domain/tds/buyer_test.py).

Read and written with the API's privileged client only (migration 853), every query naming the firm and the client. A year with
no row is NOT RECORDED, never nil.
"""
from __future__ import annotations

from typing import Optional

from core import db_provider
from core.ist_clock import ist_now

MOCK: dict[tuple, dict] = {}


def _db():
    db = db_provider.service_db_or_none()
    return db_provider.privileged_for(db) if db is not None else None


def turnover_for(firm_id: str, client_id: Optional[str], fy: str) -> Optional[int]:
    if not client_id:
        return None
    db = _db()
    if db is None:
        row = MOCK.get((firm_id, client_id, fy))
        return int(row["turnover_paise"]) if row else None
    rows = (db.table("client_business_turnover").select("turnover_paise").eq("firm_id", firm_id).eq("client_id", client_id)
            .eq("financial_year", fy).limit(1).execute().data) or []
    return int(rows[0]["turnover_paise"]) if rows else None


def years_for(firm_id: str, client_id: str) -> list[dict]:
    db = _db()
    if db is None:
        rows = [dict(r) for (f, c, _y), r in MOCK.items() if f == firm_id and c == client_id]
    else:
        rows = (db.table("client_business_turnover").select("financial_year, turnover_paise, note, stated_by, updated_at")
                .eq("firm_id", firm_id).eq("client_id", client_id).limit(50).execute().data) or []
    return sorted(rows, key=lambda r: r["financial_year"], reverse=True)


def save(firm_id: str, client_id: str, fy: str, turnover_paise: int, note: Optional[str], stated_by: Optional[str]) -> dict:
    row = {"firm_id": firm_id, "client_id": client_id, "financial_year": fy, "turnover_paise": int(turnover_paise),
           "note": (note or "").strip() or None, "stated_by": stated_by, "updated_at": ist_now().isoformat()}
    db = _db()
    if db is None:
        MOCK[(firm_id, client_id, fy)] = dict(row)
        return row
    made = (db.table("client_business_turnover").upsert({
        "firm_id": row["firm_id"], "client_id": row["client_id"], "financial_year": row["financial_year"],
        "turnover_paise": row["turnover_paise"], "note": row["note"], "stated_by": row["stated_by"], "updated_at": row["updated_at"],
    }, on_conflict="firm_id,client_id,financial_year").execute().data) or [row]
    return made[0]

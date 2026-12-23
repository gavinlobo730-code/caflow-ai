"""The days an asset worked double or triple shift, by month (POST-A-597). See `services/fixed_asset_shift_days`."""
from __future__ import annotations

import calendar
from typing import Annotated, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field, StringConstraints

from core import db_provider
from core.authz import can_access_client
from core.ist_clock import ist_today
from core.permissions import rbac
from domain.fixed_assets import extra_shift
from models.common import api_response
from services import fixed_asset_shift_days as shift_days
from services.audit_service import log_event

router = APIRouter(prefix="/api/fixed-assets", tags=["fixed_assets"])


class ShiftDaysIn(BaseModel):
    """The days of one month. No day is on both: a day on triple shift is not one on double shift as well."""
    month: Annotated[str, StringConstraints(pattern=r"^\d{4}-(0[1-9]|1[0-2])$")]
    double_days: int = Field(0, ge=0, le=31)
    triple_days: int = Field(0, ge=0, le=31)


def _db():
    # The register's own door, as routers/fixed_asset_movements: every read is firm-scoped and asked of the client check first.
    db = db_provider.service_db_or_none()
    if db is None:
        raise HTTPException(status_code=503, detail="The database is not configured, so shift days cannot be read or recorded.")
    return db


def _live_asset(db, firm_id: str, asset_id: str) -> Optional[dict]:
    rows = (db.table("fixed_assets")
            .select("id, firm_id, client_id, asset_category, extra_shift_class, purchase_date, depreciation_posted_through, is_disposed")
            .eq("id", asset_id).eq("firm_id", firm_id).is_("deleted_at", "null").limit(1).execute().data) or []
    return rows[0] if rows else None


def _next(month: str) -> str:
    y, m = int(month[:4]), int(month[5:7])
    return f"{y + 1:04d}-01" if m == 12 else f"{y:04d}-{m + 1:02d}"


def _months_open(asset: dict) -> list[str]:
    """The months whose days can still be recorded, latest first: held, begun, and not charged yet."""
    if asset.get("is_disposed"):
        return []
    posted, today = str(asset.get("depreciation_posted_through") or "")[:7], ist_today().strftime("%Y-%m")
    month, out = _next(posted) if posted else str(asset.get("purchase_date") or "")[:7], []
    while month and month <= today:
        out.append(month)
        month = _next(month)
    return out[::-1]


def _answer(db, asset: dict) -> dict:
    posted = str(asset.get("depreciation_posted_through") or "")[:7]
    recorded = shift_days.of_asset(db, asset)
    return {
        "category": asset.get("asset_category"), "bears_it": asset.get("asset_category") == extra_shift.CATEGORY,
        "extra_shift_class": asset.get("extra_shift_class"), "note": extra_shift.NOTE_6,
        "classes": [{"key": c.key, "item": c.item, "label": c.label, "useful_life_years": c.useful_life_years} for c in extra_shift.CLASSES],
        "months_open": _months_open(asset),
        "recorded": [{"month": m, "double_days": d.double, "triple_days": d.triple, "charged": m <= posted,
                      "days_in_month": calendar.monthrange(int(m[:4]), int(m[5:7]))[1]} for m, d in sorted(recorded.items(), reverse=True)],
    }


@router.get("/{asset_id}/shift-days")
def asset_shift_days(asset_id: str, current_user: dict = Depends(rbac("accounting", "read"))):
    """The asset's class, the classes that bear extra shift depreciation, the months whose days can still be recorded, and those recorded."""
    db = _db()
    asset = _live_asset(db, current_user["firm_id"], asset_id)
    if not asset or not can_access_client(current_user, asset.get("client_id")):
        raise HTTPException(status_code=404, detail=shift_days.NOT_FOUND)
    return api_response(True, _answer(db, asset))


@router.post("/{asset_id}/shift-days")
def record_shift_days(asset_id: str, body: ShiftDaysIn, current_user: dict = Depends(rbac("accounting", "write"))):
    """Record one month's double and triple shift days, or take them away by sending none. The month's own depreciation charges for them."""
    db = _db()
    asset = _live_asset(db, current_user["firm_id"], asset_id)
    if not asset or not can_access_client(current_user, asset.get("client_id")):
        raise HTTPException(status_code=404, detail=shift_days.NOT_FOUND)
    firm_id, client_id = current_user["firm_id"], asset["client_id"]
    before = shift_days.of_asset(db, asset).get(body.month, extra_shift.SINGLE_SHIFT)
    days = extra_shift.ShiftDays(double=body.double_days, triple=body.triple_days)
    shift_days.record(db, firm_id, client_id, asset_id, body.month, days, current_user.get("id"))
    log_event(firm_id, "fixed_asset", asset_id, "shift_days", actor_id=current_user.get("auth_user_id"), actor_email=current_user.get("email"),
              old_data={"month": body.month, "double_days": before.double, "triple_days": before.triple},
              new_data={"month": body.month, "double_days": days.double, "triple_days": days.triple})
    return api_response(True, _answer(db, asset))

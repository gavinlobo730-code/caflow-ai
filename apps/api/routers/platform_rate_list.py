"""The platform administrator's side of the GST rate list (POST-B-107, POST-C-938).

The list is the product's own reference and belongs to no firm, so whoever keeps the platform checks it, on the administration site, against the
notification. A row nobody has checked gives no hint and no warning anywhere (`domain/gst/rate_list`).

Every route is behind the platform locks (`middleware/platform_auth`), and each change is recorded in `platform_audit`, which the site's Activity page
shows. A tick is not a destructive action on a firm, so it asks for no fresh code and sends no mail; a mail for each of some twelve hundred ticks
would bury the ones that matter.
"""
from __future__ import annotations

from datetime import date
from typing import Annotated, Literal, Optional

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field, field_validator

from middleware.platform_auth import require_platform_admin
from core.supabase_client import get_service_supabase
from models.common import api_response
from services import gst_rate_list_service as rates

router = APIRouter(prefix="/api/platform/gst-rates", tags=["platform"])


class MarkIn(BaseModel):
    ids: list[str] = Field(min_length=1, max_length=100)
    checked: bool


class EndIn(BaseModel):
    last_day: date


class EntryIn(BaseModel):
    notification_no: str = Field(max_length=60)
    notification_date: date
    schedule: str = Field(max_length=20)
    serial_no: str = Field(max_length=20)
    codes: str = Field(max_length=600)
    description: str = Field(max_length=4000)
    rate_bps: int = Field(ge=0, le=10_000)
    effective_from: date

    @field_validator("notification_no", "schedule", "serial_no", "codes", "description")
    @classmethod
    def _said(cls, value: str) -> str:
        said = " ".join(value.split())
        if not said:
            raise ValueError("Fill this in from the notification.")
        return said


def _record(db, admin: dict, action: str, detail: str) -> None:
    db.table("platform_audit").insert({"action": action, "actor_auth_user_id": admin.get("auth_user_id") or None, "actor_email": admin.get("email"),
                                       "metadata": {"detail": detail}}).execute()


def _named(row: dict) -> str:
    return f"{row['notification_no']}, Schedule {row['schedule']} S. No. {row['serial_no']}"


@router.get("")
def list_entries(
    state: Annotated[Optional[Literal["to check", "checked", "open point"]], Query()] = None,
    schedule: Annotated[Optional[str], Query(max_length=20)] = None,
    code: Annotated[Optional[str], Query(max_length=12)] = None,
    page: Annotated[int, Query(ge=1, le=500)] = 1,
    _admin: dict = Depends(require_platform_admin),
):
    return api_response(True, rates.listed(get_service_supabase(), state=state, schedule=schedule, code=code, page=page))


@router.post("/mark")
def mark_entries(body: MarkIn, admin: dict = Depends(require_platform_admin)):
    db = get_service_supabase()
    done = rates.mark(db, body.ids, checked=body.checked, by=admin.get("email") or "a platform administrator")
    _record(db, admin, "platform_gst_rates_checked" if body.checked else "platform_gst_rates_unchecked", f"{done} {'entry' if done == 1 else 'entries'} of the GST rate list")
    return api_response(True, {"marked": done})


@router.post("")
def add_entry(body: EntryIn, admin: dict = Depends(require_platform_admin)):
    db = get_service_supabase()
    row = rates.add(db, **body.model_dump(), by=admin.get("email") or "a platform administrator")
    _record(db, admin, "platform_gst_rate_added", _named({"notification_no": body.notification_no, "schedule": body.schedule, "serial_no": body.serial_no}))
    return api_response(True, {"id": row.get("id")})


@router.post("/{entry_id}/end")
def end_entry(entry_id: str, body: EndIn, admin: dict = Depends(require_platform_admin)):
    db = get_service_supabase()
    _record(db, admin, "platform_gst_rate_ended", f"{_named(rates.end(db, entry_id, body.last_day))}, last day {body.last_day.isoformat()}")
    return api_response(True, {"id": entry_id})


@router.post("/{entry_id}/settle")
def settle_entry(entry_id: str, admin: dict = Depends(require_platform_admin)):
    db = get_service_supabase()
    _record(db, admin, "platform_gst_rate_settled", _named(rates.settle(db, entry_id)))
    return api_response(True, {"id": entry_id})


@router.delete("/{entry_id}")
def remove_entry(entry_id: str, admin: dict = Depends(require_platform_admin)):
    db = get_service_supabase()
    _record(db, admin, "platform_gst_rate_removed", _named(rates.remove(db, entry_id)))
    return api_response(True, {"id": entry_id})

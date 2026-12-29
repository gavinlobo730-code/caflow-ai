"""What a capital good is used for under CGST Rule 43, and since when (POST-B-111). See `services/fixed_asset_gst_uses`."""
from __future__ import annotations

from typing import Literal, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field, field_validator, model_validator

from core import db_provider
from core.authz import can_access_client
from core.ist_clock import ist_today
from core.permissions import rbac
from domain.gst.rule_43 import USE_COMMON, USE_EXCLUSIVELY_EXEMPT
from models.common import api_response
from models.iso_date import a_real_date
from services import fixed_asset_gst_uses as uses
from services.audit_service import log_event

router = APIRouter(prefix="/api/fixed-assets", tags=["fixed_assets"])

Use = Literal["common", "exclusively_exempt", "exclusively_taxable"]


class GstUseChangeIn(BaseModel):
    changed_on: str
    #: What it was used for until then: the register's own answer, or the CA's where the register had none.
    from_use: Use
    to_use: Use
    #: Rule 43(1)(c), first proviso: asked where an asset used only for exempt supplies comes into common use, and of nothing else.
    credit_claimed: Optional[bool] = None
    note: Optional[str] = Field(None, max_length=uses.MAX_NOTE)

    @field_validator("changed_on")
    @classmethod
    def _a_day_that_has_come(cls, v):
        day = a_real_date(v, "changed_on")
        if day > ist_today().isoformat():
            raise ValueError("Changed on: that day has not come yet. A change is recorded once it has happened.")
        return day

    @model_validator(mode="after")
    def _the_claim_is_answered_where_it_is_asked(self):
        asked = self.from_use == USE_EXCLUSIVELY_EXEMPT and self.to_use == USE_COMMON
        if asked and self.credit_claimed is None:
            raise ValueError("Say whether the credit on this asset is claimed on the change.")
        if not asked and self.credit_claimed is not None:
            raise ValueError("Whether the credit is claimed is asked only where an asset used for exempt supplies alone comes into common use.")
        return self


def _db():
    # The register's own door (`routers/fixed_assets._db`), for the reason `routers/fixed_asset_movements` gives.
    db = db_provider.service_db_or_none()
    if db is None:
        raise HTTPException(status_code=503, detail="The database is not configured, so what an asset is used for cannot be read or recorded.")
    return db


def _live_asset(db, firm_id: str, asset_id: str) -> Optional[dict]:
    """The live asset of the firm, or None. Whether the caller may reach its client is asked by each route, on the row's own client."""
    rows = (db.table("fixed_assets").select("id, client_id, rule_43_use").eq("id", asset_id).eq("firm_id", firm_id).is_("deleted_at", "null").limit(1).execute().data) or []
    return rows[0] if rows else None


def _as_it_stands(db, firm_id: str, asset_id: str, use: Optional[str]) -> dict:
    return {"use": use, "changes": uses.of_asset(db, firm_id, asset_id)}


@router.get("/{asset_id}/gst-uses")
def asset_gst_uses(asset_id: str, current_user: dict = Depends(rbac("accounting", "read"))):
    """What the asset is used for now, and every recorded change, latest first."""
    db = _db()
    asset = _live_asset(db, current_user["firm_id"], asset_id)
    # One answer for a missing asset and for another person's, so the reply does not say which ids exist.
    if not asset or not can_access_client(current_user, asset.get("client_id")):
        raise HTTPException(status_code=404, detail=uses.NOT_FOUND)
    return api_response(True, _as_it_stands(db, current_user["firm_id"], asset_id, asset.get("rule_43_use")))


@router.post("/{asset_id}/gst-uses")
def record_asset_gst_use(asset_id: str, body: GstUseChangeIn, current_user: dict = Depends(rbac("accounting", "write"))):
    """Record that the asset is used for something else from a day that has come. It writes no journal: the Rule 43 working of that tax period says what follows."""
    db = _db()
    asset = _live_asset(db, current_user["firm_id"], asset_id)
    # One answer for a missing asset and for another person's, so the reply does not say which ids exist.
    if not asset or not can_access_client(current_user, asset.get("client_id")):
        raise HTTPException(status_code=404, detail=uses.NOT_FOUND)
    row = uses.record(db, current_user["firm_id"], asset["client_id"], asset_id, changed_on=body.changed_on, from_use=body.from_use, to_use=body.to_use,
                      credit_claimed=body.credit_claimed, note=body.note, by=current_user.get("id"))
    log_event(current_user["firm_id"], "fixed_asset", asset_id, "gst_use_changed", actor_id=current_user.get("auth_user_id"), actor_email=current_user.get("email"),
              old_data={"rule_43_use": body.from_use}, new_data={"rule_43_use": body.to_use, "changed_on": body.changed_on, "credit_claimed": body.credit_claimed, "change_id": row.get("id")})
    return api_response(True, _as_it_stands(db, current_user["firm_id"], asset_id, body.to_use))


@router.delete("/{asset_id}/gst-uses/{change_id}")
def withdraw_asset_gst_use(asset_id: str, change_id: str, current_user: dict = Depends(rbac("accounting", "write"))):
    """Take back the asset's latest recorded change, as when its day was mistyped. The register goes back to what it said before."""
    db = _db()
    asset = _live_asset(db, current_user["firm_id"], asset_id)
    # One answer for a missing asset and for another person's, so the reply does not say which ids exist.
    if not asset or not can_access_client(current_user, asset.get("client_id")):
        raise HTTPException(status_code=404, detail=uses.NOT_FOUND)
    row = uses.withdraw(db, current_user["firm_id"], asset["client_id"], asset_id, change_id)
    log_event(current_user["firm_id"], "fixed_asset", asset_id, "gst_use_change_withdrawn", actor_id=current_user.get("auth_user_id"), actor_email=current_user.get("email"),
              old_data={"rule_43_use": row.get("to_use"), "changed_on": row.get("changed_on")}, new_data={"rule_43_use": row.get("from_use")})
    return api_response(True, _as_it_stands(db, current_user["firm_id"], asset_id, row.get("from_use")))

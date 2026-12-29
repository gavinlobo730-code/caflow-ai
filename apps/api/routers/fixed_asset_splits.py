"""Splitting one recorded asset into the whole and a significant part of it (POST-B-214). See `services/fixed_asset_split_service`."""
from __future__ import annotations

from decimal import Decimal
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field, field_validator

from core import db_provider
from core.authz import can_access_client
from core.ist_clock import ist_date_of
from core.permissions import rbac
from domain.fixed_assets import asset_code as code_rule
from domain.fixed_assets.charge import month_charge
from domain.money_sentence import rupee_whole_text
from models.accounting import one_line
from models.common import api_response
from services import fixed_asset_split_service as splits
from services import fixed_asset_valuation_service as valuations
from services.audit_service import log_event
from services.numbering import next_sequence
from services.timeline_service import timeline_service

router = APIRouter(prefix="/api/fixed-assets", tags=["fixed_assets"])


class SplitIn(BaseModel):
    #: The part: what it is, what it cost out of the asset's cost, and how long it lasts from the day the asset was bought. All three are the CA's judgement.
    part_name: str = Field(..., max_length=200)
    cost_paise: int = Field(..., gt=0)
    useful_life_years: int = Field(..., ge=1, le=100)
    #: Reducing balance only. Left out: the rate that takes the part to its residual by the end of its own life.
    wdv_rate_percent: Optional[Decimal] = Field(None, gt=0, le=100, max_digits=5, decimal_places=2)
    asset_code: Optional[str] = None
    notes: Optional[str] = Field(None, max_length=2000)
    #: Work it out and write nothing.
    preview: bool = False

    @field_validator("part_name", mode="before")
    @classmethod
    def _named(cls, v):
        said = one_line(v)
        if not said:
            raise ValueError("Say what the part is.")
        return said

    @field_validator("asset_code")
    @classmethod
    def _a_code_of_ones_own(cls, v):
        code = (v or "").strip() or None
        problem = code_rule.problem_with(code) if code else None
        if problem:
            raise ValueError(problem)
        return code


def _asset_in_reach(asset_id: str, current_user: dict) -> tuple:
    """The database and the live asset, once the caller may reach the client the row is of."""
    db = db_provider.service_db_or_none()
    if db is None:
        raise HTTPException(status_code=503, detail="The database is not configured, so an asset cannot be split.")
    rows = (db.table("fixed_assets").select("*").eq("id", asset_id).eq("firm_id", current_user["firm_id"]).is_("deleted_at", "null").limit(1).execute().data) or []
    if not rows or not can_access_client(current_user, rows[0].get("client_id")):
        raise HTTPException(status_code=404, detail=splits.NOT_FOUND)
    return db, rows[0]


@router.get("/{asset_id}/split")
def how_it_was_split(asset_id: str, current_user: dict = Depends(rbac("accounting", "read"))):
    """Whether this asset came out of the one it is a component of, and when, or was recorded on its own."""
    _db, asset = _asset_in_reach(asset_id, current_user)
    given = asset.get("carved_out") or None
    on = ist_date_of(given.get("at")) if given else None
    return api_response(True, {"split_out": bool(given), "split_on": on.isoformat() if on else None, "charged_together_through": (given or {}).get("through")})


@router.post("/{asset_id}/split")
def split_asset(asset_id: str, body: SplitIn, current_user: dict = Depends(rbac("accounting", "write"))):
    """Take a significant part out of a recorded asset, to be depreciated over its own life. No journal moves."""
    db, asset = _asset_in_reach(asset_id, current_user)
    valuations.refuse_while_one_stands(db, asset, "This asset is not split")
    firm_id, client_id = current_user["firm_id"], asset["client_id"]
    code = body.asset_code or "FA-{:04d}".format(next_sequence(db, "fixed_assets", "FA-", firm_id=firm_id, client_id=client_id))
    plan = splits.work_out(asset, name=body.part_name, cost_paise=body.cost_paise, life_years=body.useful_life_years, rate=body.wdv_rate_percent, code=code, notes=body.notes,
                           by=current_user.get("id"))
    try:
        shown = splits.as_shown(asset, plan, lambda row, month: month_charge(row, month)[:2])
    except ValueError as e:                                             # neither the row nor Schedule II gives a basis for a charge
        raise HTTPException(status_code=422, detail=str(e)) from e
    if body.preview:
        return api_response(True, {**shown, "asset_code": code})
    part_id = splits.write(db, firm_id, client_id, asset, plan)
    log_event(firm_id, "fixed_asset", asset_id, "update", actor_id=current_user.get("auth_user_id"), actor_email=current_user.get("email"),
              old_data={k: asset.get(k) for k in sorted(plan.whole)}, new_data=plan.whole, metadata={"action": "split", "part_id": part_id, "part_code": code})
    timeline_service.log(client_id, "accounting", "Asset Split", f"{asset.get('asset_code')}: {body.part_name} ({code}), {rupee_whole_text(body.cost_paise)} of its cost, "
                         f"is depreciated over its own life of {body.useful_life_years} years", "info", firm_id=firm_id, actor_id=current_user.get("auth_user_id"))
    return api_response(True, {**shown, "asset_code": code, "part_id": part_id})


@router.post("/{asset_id}/split/take-back")
def take_back_split(asset_id: str, current_user: dict = Depends(rbac("accounting", "write"))):
    """Put a part split out of an asset back into it, while neither has been charged since."""
    db, part = _asset_in_reach(asset_id, current_user)
    valuations.refuse_while_one_stands(db, part, "This part is not put back into the asset")
    firm_id, client_id = current_user["firm_id"], part["client_id"]
    whole_id = splits.take_back(db, firm_id, client_id, asset_id, current_user.get("id"))
    log_event(firm_id, "fixed_asset", whole_id, "update", actor_id=current_user.get("auth_user_id"), actor_email=current_user.get("email"),
              old_data={"part_id": asset_id, "part_code": part.get("asset_code"), "cost_paise": part.get("purchase_cost_paise")}, new_data={"part_id": None},
              metadata={"action": "split_taken_back"})
    timeline_service.log(client_id, "accounting", "Asset Split Taken Back", f"{part.get('asset_code')}: {part.get('asset_name')} is part of the asset it was split out of again",
                         "warning", firm_id=firm_id, actor_id=current_user.get("auth_user_id"))
    return api_response(True, {"asset_id": whole_id})

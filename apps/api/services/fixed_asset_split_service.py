"""Splitting a recorded asset into the whole and a significant part of it, and putting the two together again (POST-B-214, migration 949).

`domain/fixed_assets/split` works out the two rows; one database function writes both, with nothing between them, and refuses an asset that moved since it
was read. No journal moves: the part shares the acquisition entry and the ledgers of the asset it came out of. That is also why a split asset's cost,
category and purchase are not corrected, and neither row is deleted, until the two are put together again: each would reverse or repost the entry for one of
them alone. And a month charged before the split is one entry for both, so it is not taken back on either, and a sale is not dated inside those months.
"""
from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal
from typing import Any, Callable, Optional

from fastapi import HTTPException

from core.db_errors import error_code
from domain.day_text import day_text
from domain.fixed_assets import estimate, split
from services.period_validation_service import get_fy_for_date

NOT_FOUND = "Asset not found"
_STATUS = {"P0002": 404, "55000": 409, "23514": 422}


def _raised(exc: BaseException) -> str:
    """The sentence the database function raised, wherever the client put it."""
    first = (getattr(exc, "args", None) or [None])[0]
    said = getattr(exc, "message", None) or (first.get("message") if isinstance(first, dict) else None) or str(exc)
    return str(said).strip()


def _refused(exc: BaseException, code: Optional[str]) -> HTTPException:
    """The function's own refusals as the status each is; anything else is not one and goes on as it came."""
    said = error_code(exc)
    if said == "23505":
        return HTTPException(status_code=409, detail=f"Asset code '{code}' is already used by another asset of this client.")
    if said not in _STATUS:
        raise exc
    return HTTPException(status_code=_STATUS[said], detail=NOT_FOUND if said == "P0002" else _raised(exc))


def _asked(name: str, cost_paise: int, life_years: int, rate: Optional[Decimal], code: str, notes: Optional[str]) -> split.PartAsked:
    return split.PartAsked(name=name, cost_paise=cost_paise, life_years=life_years, wdv_rate_percent=rate, asset_code=code, notes=notes)


def work_out(whole: dict, *, name: str, cost_paise: int, life_years: int, rate: Optional[Decimal], code: str, notes: Optional[str], by: Optional[str]) -> split.Plan:
    """The two rows, or a refusal in words."""
    problem = split.why_not(whole, cost_paise)
    if problem:
        raise HTTPException(status_code=422, detail=problem)
    month = split.next_month(whole)
    if month and estimate.months_left(whole["purchase_date"], life_years, month) <= 0:
        ended = estimate.life_ends_on(whole["purchase_date"], life_years)
        raise HTTPException(status_code=422, detail=(
            f"A life of {life_years} year{'' if life_years == 1 else 's'} from {day_text(whole['purchase_date'])} ended on {day_text(ended.isoformat())}, before the next month to be "
            "charged, so there is no life left to spread what remains of the part over. Give a life that is still running. If the part is no longer in use, split it out on one and dispose of it."))
    through = str(whole.get("depreciation_posted_through") or "")[:10]
    return split.plan(whole, _asked(name, cost_paise, life_years, rate, code, notes), year_of_through=get_fy_for_date(through) if through else None,
                      at=datetime.now(timezone.utc).isoformat(), by=by)


def as_shown(whole: dict, plan: split.Plan, charge: Callable[[dict, str], tuple[int, int]]) -> dict:
    """What the CA reads before saying yes: each row's figures and what each is charged in the first month and in its financial year, beside what the asset was.
    `charge` is the depreciation engine's own (the month's charge, the year's figure), handed in by the route."""
    month = split.next_month(whole) or str(whole["purchase_date"])[:7]
    part, rest = {**whole, **plan.part}, {**whole, **plan.whole}

    def row(asset: dict) -> dict[str, Any]:
        a_month, a_year = charge(asset, month)
        return {"cost_paise": asset["purchase_cost_paise"], "accumulated_paise": asset["accumulated_depreciation_paise"] or 0, "stands_at_paise": asset["current_wdv_paise"],
                "salvage_paise": asset.get("salvage_value_paise") or 0, "useful_life_years": asset.get("useful_life_years"), "wdv_rate_percent": asset.get("wdv_rate_percent"),
                "month_charge_paise": a_month, "year_charge_paise": a_year}

    before = {**whole, "current_wdv_paise": int(whole["purchase_cost_paise"]) - int(whole.get("accumulated_depreciation_paise") or 0)}
    return {"first_month": month, "asset": row(before), "whole": row(rest),
            "part": {**row(part), "life_ends_on": estimate.life_ends_on(whole["purchase_date"], int(plan.part["useful_life_years"])).isoformat(),
                     "rate_worked_out": plan.rate_worked_out}}


def write(db, firm_id: str, client_id: str, whole: dict, plan: split.Plan) -> str:
    """Both rows, in one transaction. The id of the part."""
    try:
        return str(db.rpc("split_fixed_asset", {
            "p_firm_id": firm_id, "p_client_id": client_id, "p_asset_id": whole["id"], "p_version": int(whole.get("register_version") or 0),
            "p_whole": plan.whole, "p_part": plan.part}).execute().data)
    except HTTPException:
        raise
    except Exception as exc:                                                    # noqa: BLE001 - only the function's own refusals are answered; the rest is raised
        raise _refused(exc, plan.part.get("asset_code")) from exc


def take_back(db, firm_id: str, client_id: str, part_id: str, by: Optional[str]) -> str:
    """The two together again. The id of the whole asset."""
    try:
        return str(db.rpc("take_back_fixed_asset_split", {
            "p_firm_id": firm_id, "p_client_id": client_id, "p_part_id": part_id, "p_deleted_by": by}).execute().data)
    except Exception as exc:                                                    # noqa: BLE001 - as above
        raise _refused(exc, None) from exc


def _parts(db, firm_id: str, client_id: str, asset_id: str) -> list[str]:
    """The codes of the parts split out of this asset and still on the register."""
    rows = (db.table("fixed_assets").select("asset_code, carved_out").eq("firm_id", firm_id).eq("client_id", client_id).eq("component_of", asset_id)
            .is_("deleted_at", "null").execute().data) or []
    return sorted(str(r.get("asset_code") or "") for r in rows if r.get("carved_out"))


def refuse_what_the_one_entry_carries(db, asset: dict, *, asking: str, about: bool = True) -> None:
    """A split asset and its part share one acquisition entry, so `asking` is refused on either until the two are put together again. `about` is whether the
    request asks for it at all, so that a caller need not branch."""
    if not about:
        return
    if asset.get("carved_out"):
        raise HTTPException(status_code=422, detail=(
            f"This part was split out of another asset and shares the entry that asset was bought on, so {asking}. Put it back into the asset first (Take back the split)."))
    parts = _parts(db, asset["firm_id"], asset["client_id"], asset["id"])
    if parts:
        raise HTTPException(status_code=422, detail=(
            f"{', '.join(parts)} {'was' if len(parts) == 1 else 'were'} split out of this asset and {'shares' if len(parts) == 1 else 'share'} the entry it was bought on, so "
            f"{asking}. Take back the split on {parts[0] if len(parts) == 1 else 'each'} first."))


def refuse_another_place_for_a_part(asset: dict, changes: dict) -> None:
    """A part split out of an asset stays that asset's component: recorded as a whole asset, or as part of another, it would have no entry of its own."""
    if asset.get("carved_out") and "component_of" in changes and changes["component_of"] != asset.get("component_of"):
        raise HTTPException(status_code=422, detail=(
            "This part was split out of the asset it is a component of and shares the entry that asset was bought on, so it stays its component. Take back the split to undo it."))


def refuse_before_the_split(asset: dict, month: str, *, asking: str) -> None:
    """`month` ('YYYY-MM') was charged while the asset and its part were one, under one entry."""
    through = str(asset.get("split_through") or "")[:7]
    if through and month <= through:
        raise HTTPException(status_code=422, detail=(
            f"{datetime.strptime(month, '%Y-%m').strftime('%b %Y')} was charged before this asset was split into parts, in one entry for all of it, so {asking}. Take back the split first."))

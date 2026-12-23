"""The days an asset worked more than one shift, by month (Schedule II Part C Note 6, POST-A-597, migration 866).

`domain/fixed_assets/extra_shift` holds the rule and the classes that bear it. This reads what is recorded and records it, through the one
database function, which asks under the asset's lock that the month is not charged yet and that the days fit. A posting reads the days AFTER the
asset row it charges from, and its register write is conditional on that row's version, which recording days moves: days recorded in between
make the post a miss, never a month charged without them.

No signed-in session holds a privilege on the table, so every read goes through the server's own client and names the firm, after the route has
asked whether the caller may see the client.
"""
from __future__ import annotations

from typing import Optional

from fastapi import HTTPException

from core.db_errors import error_code
from core.db_paging import fetch_all
from core.db_provider import privileged_for
from domain.fixed_assets.extra_shift import SINGLE_SHIFT, ShiftDays

NOT_FOUND = "Asset not found"


def _days(row: dict) -> ShiftDays:
    return ShiftDays(double=int(row.get("double_days") or 0), triple=int(row.get("triple_days") or 0))


def of_month(db, asset: dict, period: str) -> ShiftDays:
    """What is recorded for one asset and one 'YYYY-MM' month. An asset with no class bears no extra shift depreciation, so nothing is read."""
    if not asset.get("extra_shift_class"):
        return SINGLE_SHIFT
    rows = (privileged_for(db).table("fixed_asset_shift_days").select("double_days, triple_days")
            .eq("firm_id", asset["firm_id"]).eq("asset_id", asset["id"]).eq("month_start", f"{period}-01").limit(1).execute().data) or []
    return _days(rows[0]) if rows else SINGLE_SHIFT


def of_asset(db, asset: dict) -> dict[str, ShiftDays]:
    """Every month recorded for one asset, by 'YYYY-MM'."""
    rows = fetch_all(lambda: privileged_for(db).table("fixed_asset_shift_days").select("id, month_start, double_days, triple_days")
                     .eq("firm_id", asset["firm_id"]).eq("asset_id", asset["id"]), label="fixed_asset_shift_days.asset")
    return {str(r["month_start"])[:7]: _days(r) for r in sorted(rows, key=lambda r: str(r["month_start"]))}


def of_client(db, firm_id: str, client_id: str) -> dict[str, dict[str, ShiftDays]]:
    """Every month recorded for a client's assets, by asset."""
    out: dict[str, dict[str, ShiftDays]] = {}
    for r in fetch_all(lambda: privileged_for(db).table("fixed_asset_shift_days").select("id, asset_id, month_start, double_days, triple_days")
                       .eq("firm_id", firm_id).eq("client_id", client_id), label="fixed_asset_shift_days.client"):
        out.setdefault(str(r["asset_id"]), {})[str(r["month_start"])[:7]] = _days(r)
    return out


def _sentence(exc: BaseException) -> str:
    said = getattr(exc, "message", None)
    if isinstance(said, str) and said.strip():
        return said.strip()
    first = (getattr(exc, "args", None) or [None])[0]
    return first["message"].strip() if isinstance(first, dict) and isinstance(first.get("message"), str) else str(exc).strip()


def record(db, firm_id: str, client_id: str, asset_id: str, period: str, days: ShiftDays, recorded_by: Optional[str]) -> None:
    """Record one month's days, or take them away where there are none, in the function's own words where it refuses."""
    try:
        privileged_for(db).rpc("record_fixed_asset_shift_days", {
            "p_firm_id": firm_id, "p_client_id": client_id, "p_asset_id": asset_id, "p_month_start": f"{period}-01",
            "p_double_days": days.double, "p_triple_days": days.triple, "p_created_by": recorded_by}).execute()
    except Exception as exc:  # noqa: BLE001 - a refusal of the function is a sentence, and anything else is raised as it was
        status = {"P0002": 404, "55000": 409, "23514": 422}.get(error_code(exc) or "")
        if status is None:
            raise
        raise HTTPException(status_code=status, detail=NOT_FOUND if status == 404 else _sentence(exc)) from exc

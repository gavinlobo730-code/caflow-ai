"""What a capital good is used for, with the day each change happened (POST-B-111, migration 971; CGST Rule 43(1)).

`fixed_assets.rule_43_use` is what the asset is used for now. A change is a row of `fixed_asset_gst_uses`, written with the column by one database function, and the latest
one can be taken back by another, which is how a mistyped day is put right. `domain/gst/rule_43` reads the history; nothing here decides what it means.

No signed-in session holds a privilege on the table, so every read goes through the server's own client and names the firm, after the route has asked who may see the asset.
"""
from __future__ import annotations

from datetime import date
from typing import Iterable, Mapping, Optional

from fastapi import HTTPException

from core.db_errors import error_code
from core.db_paging import fetch_all, fetch_all_in
from core.db_provider import privileged_for
from domain.gst.rule_43 import UseChange

NOT_FOUND = "Asset not found"
MAX_NOTE = 500
_STATUS = {"P0002": 404, "55000": 409, "23514": 422}


def _sentence(exc: BaseException) -> str:
    first = (getattr(exc, "args", None) or [None])[0]
    said = getattr(exc, "message", None) or (first.get("message") if isinstance(first, dict) else None) or str(exc)
    return str(said).strip()


def _asked(ask) -> dict:
    """The row a database function answers with. `ask` is the call, written where the function is named so that a name nothing defines is caught by a test."""
    try:
        row = ask.execute().data
    except Exception as exc:                                                    # noqa: BLE001 - only the function's own refusals are answered; the rest is raised
        code = error_code(exc)
        if code not in _STATUS:
            raise
        raise HTTPException(status_code=_STATUS[code], detail=NOT_FOUND if code == "P0002" else _sentence(exc)) from exc
    row = row[0] if isinstance(row, list) and row else row
    if not isinstance(row, dict):
        raise HTTPException(status_code=500, detail="The change was recorded but its row could not be read back. Reload the asset.")
    return row


def record(db, firm_id: str, client_id: str, asset_id: str, *, changed_on: str, from_use: str, to_use: str, credit_claimed: Optional[bool], note: Optional[str],
           by: Optional[str]) -> dict:
    return _asked(privileged_for(db).rpc("record_fixed_asset_gst_use", {
        "p_firm_id": firm_id, "p_client_id": client_id, "p_asset_id": asset_id, "p_changed_on": changed_on, "p_from_use": from_use, "p_to_use": to_use,
        "p_credit_claimed": credit_claimed, "p_note": note, "p_created_by": by}))


def withdraw(db, firm_id: str, client_id: str, asset_id: str, change_id: str) -> dict:
    return _asked(privileged_for(db).rpc("withdraw_fixed_asset_gst_use", {
        "p_firm_id": firm_id, "p_client_id": client_id, "p_asset_id": asset_id, "p_change_id": change_id}))


def of_asset(db, firm_id: str, asset_id: str) -> list[dict]:
    """The asset's changes, latest first, each with who recorded it."""
    rows = fetch_all(lambda: privileged_for(db).table("fixed_asset_gst_uses").select("id, changed_on, from_use, to_use, credit_claimed, note, created_by")
                     .eq("firm_id", firm_id).eq("asset_id", asset_id), label="fixed_asset_gst_uses.asset")
    ids = {str(r["created_by"]) for r in rows if r.get("created_by")}
    names = {str(u["id"]): u.get("full_name") or u.get("email") for u in fetch_all_in(
        lambda: db.table("users").select("id, full_name, email").eq("firm_id", firm_id), "id", ids, label="fixed_asset_gst_uses.recorded_by")} if ids else {}
    out = [{"id": r["id"], "changed_on": r["changed_on"], "from_use": r["from_use"], "to_use": r["to_use"], "credit_claimed": r.get("credit_claimed"), "note": r.get("note"),
            "recorded_by": names.get(str(r.get("created_by")))} for r in rows]
    return sorted(out, key=lambda r: str(r["changed_on"]), reverse=True)


def _change(row: Mapping) -> UseChange:
    return UseChange(changed_on=date.fromisoformat(str(row["changed_on"])[:10]), from_use=str(row["from_use"]), to_use=str(row["to_use"]), credit_claimed=row.get("credit_claimed"))


def of_client(db, firm_id: str, client_id: str, assets: Iterable[Mapping]) -> dict[str, tuple[UseChange, ...]]:
    """Every asset's changes in the order they happened. A part split out of an asset (POST-B-214) has the changes recorded on that asset before the split too: until then
    it was that asset."""
    rows = fetch_all(lambda: privileged_for(db).table("fixed_asset_gst_uses").select("id, asset_id, changed_on, from_use, to_use, credit_claimed, created_at")
                     .eq("firm_id", firm_id).eq("client_id", client_id), label="fixed_asset_gst_uses.client")
    by_asset: dict[str, list[dict]] = {}
    for r in rows:
        by_asset.setdefault(str(r["asset_id"]), []).append(r)
    out = {}
    for a in assets:
        own = list(by_asset.get(str(a.get("id")), []))
        if a.get("carved_out") and a.get("component_of"):
            own += [r for r in by_asset.get(str(a["component_of"]), []) if str(r.get("created_at") or "") < str(a.get("created_at") or "")]
        if own:
            out[str(a["id"])] = tuple(_change(r) for r in sorted(own, key=lambda r: str(r["changed_on"])))
    return out


def refuse_a_correction(db, asset: Mapping, changes: Mapping) -> None:
    """The use of an asset with a dated history is not typed over: the history would then end on something else than the register says."""
    if "rule_43_use" not in changes or changes["rule_43_use"] == asset.get("rule_43_use"):
        return
    if of_asset(db, str(asset["firm_id"]), str(asset["id"])):
        raise HTTPException(status_code=422, detail=(
            "What this asset is used for has a dated history. Take back its latest change, or record a new one, from the asset's own row."))

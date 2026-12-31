"""What is recorded about a group: its members, what is stated for each for a year, and what is taken out between them (migration 1015).

The three tables are the server's alone. Every read and write names the firm and the parent client; a change that names another client asks that the
caller may read its books, because the group's statements show them.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Optional

from fastapi import HTTPException

from core.authz import can_reach_client
from core.db_paging import fetch_all
from core.db_provider import privileged_for
from models.consolidation import AdjustmentIn, MemberIn, MemberYearIn
from services.audit_service import log_event

MEMBER_GONE = "That member of the group was not found."
ADJUSTMENT_GONE = "That adjustment was not found."


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def currencies(db: Any) -> list[dict]:
    """The currencies a member's books may be kept in, and how many decimals an amount of each has."""
    return sorted(({"code": str(r["code"]), "name": r.get("display_name") or str(r["code"]), "minor_unit": int(r["minor_unit"])}
                   for r in (db.table("currencies").select("code, display_name, minor_unit").execute().data or [])), key=lambda r: (r["code"] != "INR", r["code"]))


def members(db: Any, firm_id: str, client_id: str) -> list[dict]:
    rows = fetch_all(lambda: privileged_for(db).table("consolidation_members").select("*").eq("firm_id", firm_id).eq("client_id", client_id),
                     "id", label="consolidation.members", strict=True)
    return sorted(rows, key=lambda r: (str(r["control_from"]), str(r["name"]).lower()))


def years(db: Any, firm_id: str, client_id: str) -> dict[tuple[str, str], dict]:
    """{(member, financial year): what is stated for it}."""
    rows = fetch_all(lambda: privileged_for(db).table("consolidation_member_years").select("*").eq("firm_id", firm_id).eq("client_id", client_id),
                     "id", label="consolidation.years", strict=True)
    return {(str(r["member_id"]), str(r["financial_year"])): r for r in rows}


def adjustments(db: Any, firm_id: str, client_id: str, financial_year: str) -> list[dict]:
    rows = fetch_all(lambda: privileged_for(db).table("consolidation_adjustments").select("*").eq("firm_id", firm_id).eq("client_id", client_id)
                     .eq("financial_year", financial_year), "id", label="consolidation.adjustments", strict=True)
    return sorted(rows, key=lambda r: (str(r.get("created_at")), str(r["id"])))


def the_member(db: Any, firm_id: str, client_id: str, member_id: str) -> dict:
    rows = (privileged_for(db).table("consolidation_members").select("*").eq("id", member_id).eq("firm_id", firm_id).eq("client_id", client_id)
            .limit(1).execute().data) or []
    if not rows:
        raise HTTPException(status_code=404, detail=MEMBER_GONE)
    return rows[0]


def _said(current_user: dict, client_id: str, what: str, entity_id: str, action: str, *, old: Optional[dict] = None, new: Optional[dict] = None) -> None:
    log_event(current_user["firm_id"], what, entity_id, action, actor_id=current_user.get("auth_user_id"), actor_email=current_user.get("email"),
              old_data=old, new_data=new, metadata={"client_id": client_id})


def _row(data: MemberIn, current_user: dict) -> dict:
    values = data.model_dump()
    for text in ("name", "country", "control_nature", "left_out_reason"):
        values[text] = (values[text] or "").strip() or None
    return {**values, "firm_id": current_user["firm_id"], "updated_by": current_user.get("id"), "updated_at": _now()}


def _what_it_names_is_in_reach(db: Any, data: MemberIn, current_user: dict, *, but: Optional[str] = None) -> None:
    """The member's own client is one the caller may read; the account is one of the parent's books; nobody is in the group twice."""
    firm_id = current_user["firm_id"]
    if data.member_client_id and not can_reach_client(current_user, data.member_client_id):
        raise HTTPException(status_code=404, detail="Client not found")
    if data.investment_account_id:
        found = (db.table("chart_of_accounts").select("id, client_id").eq("id", data.investment_account_id).eq("firm_id", firm_id).limit(1).execute().data) or []
        if not found or found[0].get("client_id") not in (None, data.client_id):
            raise HTTPException(status_code=404, detail="That account was not found in this client's books.")
    for other in members(db, firm_id, data.client_id):
        if str(other["id"]) == but:
            continue
        if data.member_client_id and str(other.get("member_client_id")) == data.member_client_id:
            raise HTTPException(status_code=409, detail=f"{other['name']} is already in this group.")
        if str(other["name"]).strip().lower() == data.name.strip().lower():
            raise HTTPException(status_code=409, detail=f"The group already has a member called {other['name']}.")
    if not (db.table("currencies").select("code").eq("code", data.currency).limit(1).execute().data):
        raise HTTPException(status_code=422, detail=f"{data.currency} is not a currency this product knows. Use its three-letter code, such as USD.")


def add_member(db: Any, *, data: MemberIn, current_user: dict) -> dict:
    _what_it_names_is_in_reach(db, data, current_user)
    row = privileged_for(db).table("consolidation_members").insert(_row(data, current_user)).execute().data[0]
    _said(current_user, data.client_id, "consolidation_member", str(row["id"]), "create", new=row)
    return row


def change_member(db: Any, *, member_id: str, data: MemberIn, current_user: dict) -> dict:
    before = the_member(db, current_user["firm_id"], data.client_id, member_id)
    _what_it_names_is_in_reach(db, data, current_user, but=str(before["id"]))
    row = (privileged_for(db).table("consolidation_members").update(_row(data, current_user)).eq("id", member_id)
           .eq("firm_id", current_user["firm_id"]).eq("client_id", data.client_id).execute().data or [None])[0]
    if row is None:
        raise HTTPException(status_code=404, detail=MEMBER_GONE)
    _said(current_user, data.client_id, "consolidation_member", member_id, "update", old=before, new=row)
    return row


def remove_member(db: Any, *, member_id: str, client_id: str, current_user: dict) -> dict:
    """The member and what was stated for it go. An adjustment that named it stays, shared by nobody."""
    before = the_member(db, current_user["firm_id"], client_id, member_id)
    (privileged_for(db).table("consolidation_members").delete().eq("id", member_id).eq("firm_id", current_user["firm_id"])
     .eq("client_id", client_id).execute())
    _said(current_user, client_id, "consolidation_member", member_id, "delete", old=before)
    return {"id": member_id}


def state_a_year(db: Any, *, member_id: str, data: MemberYearIn, current_user: dict) -> dict:
    """Everything stated for one member for one year, whole: what is left empty is not stated."""
    firm_id = current_user["firm_id"]
    member = the_member(db, firm_id, data.client_id, member_id)
    if member.get("member_client_id") and data.statement is not None:
        raise HTTPException(status_code=422, detail=f"{member['name']}'s books are kept here, so its statements are read from them.")
    values = data.model_dump()
    row = {**values, "member_id": member_id, "firm_id": firm_id, "updated_by": current_user.get("id"), "updated_at": _now()}
    held = (privileged_for(db).table("consolidation_member_years").select("*").eq("member_id", member_id).eq("firm_id", firm_id)
            .eq("client_id", data.client_id).eq("financial_year", data.financial_year).limit(1).execute().data) or []
    saved = (privileged_for(db).table("consolidation_member_years").upsert(row, on_conflict="member_id,financial_year").execute().data or [row])[0]
    _said(current_user, data.client_id, "consolidation_member_year", str(saved.get("id") or member_id), "update" if held else "create",
          old=held[0] if held else None, new=saved)
    return saved


def _adjustment_row(db: Any, data: AdjustmentIn, current_user: dict) -> dict:
    if data.shared_by:
        the_member(db, current_user["firm_id"], data.client_id, data.shared_by)
    return {**data.model_dump(), "words": data.words.strip(), "firm_id": current_user["firm_id"], "updated_by": current_user.get("id"), "updated_at": _now()}


def add_adjustment(db: Any, *, data: AdjustmentIn, current_user: dict) -> dict:
    row = privileged_for(db).table("consolidation_adjustments").insert(_adjustment_row(db, data, current_user)).execute().data[0]
    _said(current_user, data.client_id, "consolidation_adjustment", str(row["id"]), "create", new=row)
    return row


def _the_adjustment(db: Any, firm_id: str, client_id: str, adjustment_id: str) -> dict:
    rows = (privileged_for(db).table("consolidation_adjustments").select("*").eq("id", adjustment_id).eq("firm_id", firm_id).eq("client_id", client_id)
            .limit(1).execute().data) or []
    if not rows:
        raise HTTPException(status_code=404, detail=ADJUSTMENT_GONE)
    return rows[0]


def change_adjustment(db: Any, *, adjustment_id: str, data: AdjustmentIn, current_user: dict) -> dict:
    before = _the_adjustment(db, current_user["firm_id"], data.client_id, adjustment_id)
    row = (privileged_for(db).table("consolidation_adjustments").update(_adjustment_row(db, data, current_user)).eq("id", adjustment_id)
           .eq("firm_id", current_user["firm_id"]).eq("client_id", data.client_id).execute().data or [None])[0]
    if row is None:
        raise HTTPException(status_code=404, detail=ADJUSTMENT_GONE)
    _said(current_user, data.client_id, "consolidation_adjustment", adjustment_id, "update", old=before, new=row)
    return row


def remove_adjustment(db: Any, *, adjustment_id: str, client_id: str, current_user: dict) -> dict:
    before = _the_adjustment(db, current_user["firm_id"], client_id, adjustment_id)
    (privileged_for(db).table("consolidation_adjustments").delete().eq("id", adjustment_id).eq("firm_id", current_user["firm_id"])
     .eq("client_id", client_id).execute())
    _said(current_user, client_id, "consolidation_adjustment", adjustment_id, "delete", old=before)
    return {"id": adjustment_id}

"""Taking back a disposal that was recorded by mistake (POST-A-773).

A disposal moves the ledger (its own entry, and the depreciation charged or taken back to the day of the sale) and the register (sold, on a day,
for a price, with the figures the days changed). Reversing the entry from the ledger undid the first and left the second, so the asset stayed
sold with its cost back on the balance sheet, and nothing could be recorded for it again. This undoes both together.

    * WHAT STOOD BEFORE is kept on the row with the sale (`before_disposal`, migration 870), because the figures cannot be worked back: which
      month was last posted, and what the year opened at, are not in the sale. A sale recorded before that migration has none, and is taken back
      only where it changed no figure.
    * THE REVERSALS ARE DATED THE DAY OF THE SALE, so the sale leaves nothing in any month, and the same locks are asked as when it was
      recorded: the closed year always, and a filed return where the sale declared GST (it is in that return's outward supplies).
    * THE REGISTER IS CLAIMED FIRST, conditionally, and put back if a reversal fails, so a failure leaves the asset sold and the click can be
      made again: an entry already reversed is work already done.
"""
from __future__ import annotations

from typing import Callable, Optional

from fastapi import HTTPException

from core.db_provider import privileged_for
from core.observability import capture_posting_failure
from domain.accounting import journal_source as JS
from domain.day_text import day_text
from services import period_lock_service
from services.fixed_asset_ledger_links import _live_entries
from services.period_validation_service import period_validation_service

#: The register's own figures a sale can change.
REGISTER = ("accumulated_depreciation_paise", "current_wdv_paise", "depreciation_posted_through", "depreciation_fy", "depreciation_fy_start_accum_paise")
#: What a sale writes, as an asset that is not sold holds it.
NOT_SOLD = {"is_disposed": False, "disposal_date": None, "disposal_value_paise": None, "disposal_is_supply": None, "disposal_gst_rate_bps": None,
            "disposal_is_interstate": False, "disposal_day_counted": None, "before_disposal": None}


def as_it_stands(asset: dict) -> dict:
    """What the row keeps of itself when a sale is recorded on it."""
    return {**{k: asset.get(k) for k in REGISTER}, "notes": asset.get("notes")}


def _entries_of_the_sale(db, firm_id: str, asset: dict) -> list[dict]:
    """The live entries the sale posted: its own, then the depreciation to its day."""
    sold_on, client_id = str(asset["disposal_date"])[:10], asset["client_id"]
    sale = _live_entries(db, firm_id, client_id, JS.ASSET_DISPOSAL).eq("source_id", asset["id"]).execute().data or []
    dated = (_live_entries(db, firm_id, client_id, JS.DEPRECIATION).eq("source_id", asset["id"]).eq("entry_date", sold_on).execute().data) or []
    return [*sale, *(e for e in dated if str(e.get("reference_no") or "").endswith("-SALE"))]


def _refuse_while_the_bank_answers_for_it(db, firm_id: str, client_id: str, entries: list[dict]) -> None:
    """Asked with the server's own access: a member whose Banking is blocked would be shown no line at all, and the tie would be missed."""
    ids = [e["id"] for e in entries]
    lines = (privileged_for(db).table("bank_transactions").select("id, transaction_date").eq("firm_id", firm_id).eq("client_id", client_id)
             .in_("posted_journal_id", ids).limit(1).execute().data or []) if ids else []
    if lines:
        raise HTTPException(status_code=409, detail=(
            f"The bank line of {day_text(lines[0].get('transaction_date'))} is tied to this sale's entry. Untie it on the Bank tab first, so that "
            "the money is not left without an entry behind it."))


def _refuse_a_part_of_a_sold_asset(db, firm_id: str, asset: dict) -> None:
    if not asset.get("component_of"):
        return
    whole = (db.table("fixed_assets").select("asset_code, is_disposed").eq("firm_id", firm_id).eq("client_id", asset["client_id"])
             .eq("id", asset["component_of"]).limit(1).execute().data or [{}])[0]
    if whole.get("is_disposed"):
        raise HTTPException(status_code=422, detail=(
            f"This is a component of {whole.get('asset_code')}, which has been disposed of too. Take back the sale of {whole.get('asset_code')} "
            "first, then this one."))


def take_back(db, *, firm_id: str, asset: dict, actor_id: Optional[str], as_read: Callable, reverse: Callable, why: Callable) -> dict:
    """Undo the disposal recorded on `asset`, a live row read under its firm. `as_read` conditions a write on the row still being the one read,
    `reverse` reverses one entry and tolerates one already reversed, `why` puts a failure in words: the register's own, handed in."""
    client_id, code = asset["client_id"], asset.get("asset_code")
    if not asset.get("is_disposed"):
        raise HTTPException(status_code=409, detail="This asset is not recorded as disposed of, so there is nothing to take back.")
    sold_on = str(asset["disposal_date"])[:10]
    period_validation_service.validate_posting_date(firm_id, sold_on)
    if asset.get("disposal_gst_rate_bps") is not None:
        period_lock_service.assert_open(db, firm_id, client_id, sold_on)
    else:
        period_lock_service.assert_not_closed(db, firm_id, client_id, sold_on)
    _refuse_a_part_of_a_sold_asset(db, firm_id, asset)
    entries = _entries_of_the_sale(db, firm_id, asset)
    _refuse_while_the_bank_answers_for_it(db, firm_id, client_id, entries)
    kept = asset.get("before_disposal")
    if not kept and any(str(e.get("reference_no") or "").endswith("-SALE") for e in entries):
        raise HTTPException(status_code=422, detail=(
            "Depreciation was charged to the day of this sale, and what the register stood at before it was not kept when it was recorded, so the "
            "figures cannot be put back here. Correct it with a journal entry, and tell us so that we can put the register right."))

    before = {k: kept.get(k) for k in (*REGISTER, "notes")} if kept else {}
    stood = {**before, **NOT_SOLD}
    claim = as_read(db.table("fixed_assets").update(stood).eq("id", asset["id"]).eq("firm_id", firm_id).eq("is_disposed", True),
                    asset).execute()
    if not claim.data:
        raise HTTPException(status_code=409, detail="This asset changed since you opened it. Reload it and try again.")
    said = f"Reversal: the disposal of {code} recorded for {day_text(sold_on)} was taken back"
    try:
        reversed_ids = [i for i in (reverse(db, firm_id, e["id"], sold_on, said, actor_id) for e in entries) if i]
    except Exception as exc:
        _sold_again(db, firm_id, asset, claim.data[0], as_read, exc)
        raise HTTPException(status_code=getattr(exc, "status_code", 502), detail=(
            f"The sale was not taken back, because its entry could not be reversed ({why(exc)}). The asset still shows as disposed of. "
            "Try again.")) from exc
    return {"asset_id": asset["id"], "asset_code": code, "disposed": False, "sold_on": sold_on, "reversed_entry_ids": reversed_ids,
            "entries_found": len(entries), "accumulated_depreciation_paise": claim.data[0].get("accumulated_depreciation_paise"),
            "depreciation_posted_through": claim.data[0].get("depreciation_posted_through")}


def _sold_again(db, firm_id: str, asset: dict, claimed: dict, as_read: Callable, cause: Exception) -> None:
    """Put the sale back on the row after a reversal failed, so the register never says an asset is held while its sale is in the ledger."""
    capture_posting_failure(cause, operation="fixed_assets.take_back_disposal", firm_id=firm_id, client_id=asset["client_id"], asset_id=asset["id"])
    was = {k: asset.get(k) for k in (*NOT_SOLD, *REGISTER, "notes")}
    was["disposal_is_interstate"] = bool(was["disposal_is_interstate"])
    try:
        back = as_read(db.table("fixed_assets").update(was).eq("id", asset["id"]).eq("firm_id", firm_id).eq("is_disposed", False), claimed).execute()
        if back.data:
            return
    except Exception as exc:
        capture_posting_failure(exc, operation="fixed_assets.take_back_disposal.put_back", firm_id=firm_id, client_id=asset["client_id"],
                                asset_id=asset["id"])
    raise HTTPException(status_code=502, detail=(
        "The sale's entry could not be reversed, and the register could not be put back: the asset shows as held while the ledger still has its "
        "sale. Dispose of nothing on it and report this.")) from cause

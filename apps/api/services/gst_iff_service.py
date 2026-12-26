"""A month a quarterly filer furnished through the Invoice Furnishing Facility: recorded, taken back, and left out of the quarter's file (POST-A-850).

`domain/gst/iff_furnished` is the rule (CGST Rule 59(3)). `gst_iff_furnished` (migration 911) keeps one live row per registration and month, with the
very lines that were furnished. What is recorded is chosen from what the books build for the month at that moment (`gst_return_service.iff_from_books`),
by each document's own key, so a screen cannot record a document the facility never held. The table is the server's own (no privilege for the signed-in
role), so it is reached with the privileged client whatever client the caller holds; the routes assert the client first.

# CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT. The CA furnishes on the portal and records it here. Nothing is transmitted and no period is locked.
"""
from __future__ import annotations

from datetime import date, datetime, timezone
from typing import Any, Optional, Sequence

from fastapi import HTTPException

from core import db_provider
from core.ist_clock import ist_today
from domain.gst import iff, iff_furnished
from domain.gst.return_period import MONTHLY, resolve
from services import gst_return_service



def live(db: Any, firm_id: str, client_id: str, gstin: str, months: Sequence[str]) -> list[dict]:
    """The months of `months` recorded as furnished for this registration, in the order they were asked."""
    rows = (db_provider.privileged_for(db).table("gst_iff_furnished")
            .select("id, client_id, gstin, period, furnished_on, arn, documents, note, created_at, retracted_at")
            .eq("firm_id", firm_id).eq("client_id", client_id).eq("gstin", gstin)
            .in_("period", list(months)).is_("retracted_at", "null").limit(len(months) + 1).execute().data) or []
    return sorted(rows, key=lambda r: list(months).index(r["period"]))


def _late_notice(period: str, furnished_on: date) -> Optional[str]:
    opens = date.fromisoformat(resolve(period, MONTHLY).end)
    closes = date(opens.year + (opens.month == 12), opens.month % 12 + 1, iff.WINDOW_CLOSES_DAY)
    if furnished_on <= closes:
        return None
    return (f"The facility for {opens:%B %Y} closes on {closes.day} {closes:%B %Y} (CGST Rule 59(2)) and the day recorded is later. Check it, unless the "
            "date was extended.")


def _served(row: dict) -> dict:
    documents = row.get("documents") or []
    return {"id": row["id"], "period": row["period"], "furnished_on": str(row["furnished_on"])[:10], "arn": row.get("arn"), "note": row.get("note"),
            "document_count": len(documents), "value_paise": sum(int(d.get("value_paise") or 0) for d in documents),
            "notice": _late_notice(row["period"], date.fromisoformat(str(row["furnished_on"])[:10]))}


def month(db: Any, firm_id: str, client_id: str, period: str, gstin: str) -> dict:
    """The month as the books build it, with each document named so the CA can say which were furnished, and the record where there is one."""
    built = gst_return_service.iff_from_books(db, firm_id, client_id, period, gstin)
    if not built["available"]:
        return {**built, "documents": [], "furnished": None}
    recorded = live(db, firm_id, client_id, gstin, [built["period"]])
    return {**built, "documents": [{k: d[k] for k in ("key", "kind", "number", "date", "ctin", "value_paise")} for d in iff_furnished.documents(built["payload"])],
            "furnished": _served(recorded[0]) if recorded else None}


def _refuse_the_day(period: str, furnished_on: date) -> None:
    opens = date.fromisoformat(resolve(period, MONTHLY).end)
    if furnished_on <= opens:
        raise HTTPException(status_code=422, detail=(
            f"The facility for {opens:%B %Y} opens on the 1st of the next month (CGST Rule 59(2)), so it cannot have been used on "
            f"{furnished_on.day} {furnished_on:%B %Y}."))
    if furnished_on > ist_today():
        raise HTTPException(status_code=422, detail="The day the details were furnished cannot be in the future.")


def record(db: Any, *, firm_id: str, client_id: str, gstin: str, period: str, furnished_on: date, arn: Optional[str], note: Optional[str],
           keys: Sequence[str], recorded_by: Optional[str]) -> dict:
    """Record one month as furnished, with the documents the CA says were in it."""
    built = gst_return_service.iff_from_books(db, firm_id, client_id, period, gstin)
    if not built["available"]:
        raise HTTPException(status_code=422, detail=built["reason"])
    _refuse_the_day(period, furnished_on)
    if live(db, firm_id, client_id, gstin, [period]):
        raise HTTPException(status_code=409, detail="This month is already recorded as furnished. Take that record back first if it is wrong.")
    by_key = {d["key"]: d for d in iff_furnished.documents(built["payload"])}
    unknown = [k for k in keys if k not in by_key]
    if unknown:
        raise HTTPException(status_code=409, detail=(
            f"{len(unknown)} of the documents chosen are no longer in this month's facility. Prepare the month again and choose from what it shows."))
    chosen = [by_key[k] for k in dict.fromkeys(keys)]
    made = db.table("gst_iff_furnished").insert({"firm_id": firm_id, "client_id": client_id, "gstin": gstin, "period": period, "furnished_on": furnished_on.isoformat(),
                                    "arn": arn, "documents": chosen, "note": note, "recorded_by": recorded_by}).execute().data or []
    return _served(made[0])


def find(db: Any, firm_id: str, record_id: str) -> Optional[dict]:
    rows = (db.table("gst_iff_furnished").select("id, client_id, gstin, period, furnished_on, arn, documents, note, created_at, retracted_at")
            .eq("id", record_id).eq("firm_id", firm_id).limit(1).execute().data) or []
    return rows[0] if rows else None


def take_back(db: Any, *, firm_id: str, row: dict, reason: str, taken_back_by: Optional[str]) -> bool:
    """Retract a record made by mistake. It stays on file with the reason; False where somebody else already had."""
    done = (db.table("gst_iff_furnished").update({"retracted_at": datetime.now(timezone.utc).isoformat(), "retracted_by": taken_back_by, "retraction_reason": reason})
            .eq("id", row["id"]).eq("firm_id", firm_id).is_("retracted_at", "null").execute().data) or []
    return bool(done)


def quarter_file(db: Any, firm_id: str, client_id: str, base: dict, payload: dict) -> dict:
    """What `/gstr1/from-books` and `/gstr1/with-amendments` add to a quarter's return: the file to upload and what it leaves out.

    A monthly return, or a quarter with no month recorded, uploads what it declares, so `file_payload` is `payload` itself."""
    window = base.get("period_window") or {}
    if window.get("frequency") != "quarterly":
        return {"file_payload": payload, "iff_furnished": None}
    recorded = live(db, firm_id, client_id, base["gstin"], window["months"])
    if not recorded:
        return {"file_payload": payload, "iff_furnished": None}
    cut = iff_furnished.without_furnished(payload, [
        iff_furnished.FurnishedMonth(period=r["period"], furnished_on=str(r["furnished_on"])[:10], documents=r.get("documents") or []) for r in recorded])
    left = cut.amounts_left_out
    tax = left["igst"] + left["cgst"] + left["sgst"]
    return {"file_payload": cut.payload, "iff_furnished": {
        "months": [_served(r) for r in recorded], "left_out": cut.left_out, "changed_since": cut.changed,
        "taxable_left_out_paise": left["taxable"], "tax_left_out_paise": tax,
        "taxable_in_file_paise": base["taxable_total_paise"] - left["taxable"], "tax_in_file_paise": base["tax_total_paise"] - tax,
    }}

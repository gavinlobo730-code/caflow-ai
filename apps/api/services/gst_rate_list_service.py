"""The GST rate list in the database (POST-B-107): what a screen is told of a code, and what a platform administrator does to a row.

`domain/gst/rate_list` decides; this reads the rows and writes them. `public.gst_rate_list` belongs to no firm and is reached by the server's
own client alone (migration 976), so every query here starts at `privileged_for`.

A LIST WITH NOTHING CHECKED COSTS A SCREEN NOTHING. Only a checked row says anything, so whether any row is checked is asked first and a "no" is
remembered for ten minutes. A tick made through this service clears it at once in this process.
"""
from __future__ import annotations

import re
import time
from collections.abc import Iterable, Sequence
from datetime import date, datetime, timezone
from typing import Any, Optional

from fastapi import HTTPException

from core.db_paging import fetch_all, fetch_all_ordered
from core.db_provider import privileged_for
from core.ist_clock import ist_date_of
from domain.gst import rate_list as rule
from domain.money_text import percent_text

#: The notifications known to amend a held one that nobody has read yet, and where what is known of each was read. Shown above the list.
UNREAD_LATER = (
    ("19/2025-Central Tax (Rate)", "31 December 2025", "Pan masala and tobacco from 1 February 2026: Schedule VII goes, biris to 18%, the rest to 40% (GST Council newsletter, December 2025)."),
    ("1/2026-Central Tax (Rate)", "30 April 2026", "The entries of heading 2202 (drinks) re-worded (GST Council newsletter, April 2026)."),
    ("2/2026-Central Tax (Rate)", "27 October 2026", "Reported to change retreaded tyres and fertilisers from 1 November 2026. Known only from what others say of it."),
)

_SILENT_FOR = 600.0
_silent_until = 0.0

#: How many of an entry's neighbours a screen is given beside a rate.
_ENTRIES_SHOWN = 3
_NO_ROW = "This entry is not on the list any more. Load the page again."


def _day(value: Any) -> Optional[date]:
    return date.fromisoformat(str(value)[:10]) if value else None


def entry_of(row: dict) -> rule.Entry:
    return rule.Entry(
        notification_no=row["notification_no"], notification_date=_day(row["notification_date"]) or date.min, schedule=row["schedule"], serial_no=row["serial_no"],
        codes=rule.Codes(tuple(row.get("code_prefixes") or ()), tuple(row.get("code_exceptions") or ()), bool(row.get("any_chapter"))),
        description=row["description"], rate_bps=int(row["rate_bps"]), effective_from=_day(row["effective_from"]) or date.min,
        effective_to=_day(row.get("effective_to")), checked_on=ist_date_of(row["checked_at"]) if row.get("checked_at") else None)


def forget() -> None:
    """Ask again whether anything is checked: called when a row is ticked, and by the tests."""
    global _silent_until
    _silent_until = 0.0


def _says_nothing(db) -> bool:
    global _silent_until
    if time.monotonic() < _silent_until:
        return True
    if privileged_for(db).table("gst_rate_list").select("id").not_.is_("checked_at", "null").limit(1).execute().data:
        return False
    _silent_until = time.monotonic() + _SILENT_FOR
    return True


def entries_for(db, codes: Iterable[Any]) -> list[rule.Entry]:
    """Every entry that could reach one of ``codes``; none while no row at all is checked."""
    keys = sorted({k for c in codes for k in rule.keys_for(c)})
    if not keys or _says_nothing(db):
        return []
    rows = fetch_all(lambda: privileged_for(db).table("gst_rate_list").select(
        "id, notification_no, notification_date, schedule, serial_no, code_prefixes, code_exceptions, any_chapter, description, rate_bps, effective_from, effective_to, checked_at")
        .overlaps("lookup_keys", keys), label="gst_rate_list.codes")
    return [entry_of(r) for r in rows]


def _brief(rate: dict) -> dict:
    """A rate with the first entries that give it: the words a person chooses by, and how many more there are."""
    shown = rate["entries"][:_ENTRIES_SHOWN]
    return {"rate_bps": rate["rate_bps"], "reach": rate["reach"], "entries": shown, "more": len(rate["entries"]) - len(shown)}


def asked(db, on: date, lines: Sequence[tuple[str, Optional[int]]]) -> list[dict]:
    """What the list says of each (code, rate) on a day, in the order asked; a line it says nothing of has no rates."""
    entries = entries_for(db, [code for code, _ in lines])
    out = []
    for code, bps in lines:
        said = rule.asked(entries, code, on, bps)
        out.append({"hsn": code, "rate_bps": bps, "rates": [_brief(r) for r in said.rates if r["reach"] != "any"], "warning": said.warning, "note": said.note})
    return out


def out_of_date(db, on: date, rows: Iterable[dict], *, code: str, rate_bps) -> list[dict]:
    """The rows of a catalogue or a library whose rate is not one the list gives their code on a day, each with the sentence."""
    held = [r for r in rows if r.get(code) and rate_bps(r)]
    entries = entries_for(db, [r[code] for r in held]) if held else []
    if not entries:
        return []
    found = []
    for r in held:
        said = rule.asked(entries, r[code], on, rate_bps(r))
        if said.warning:
            found.append({"id": r["id"], "hsn": r[code], "rate_bps": rate_bps(r), "warning": said.warning, "rates": [_brief(x) for x in said.rates if x["reach"] != "any"]})
    return found


# ── the platform administrator's side ─────────────────────────────────────────────────────────────────────────────────────────────

STATES = ("to check", "checked", "open point")
_PAGE = 25


def _all_rows(db) -> list[dict]:
    return fetch_all_ordered(lambda: privileged_for(db).table("gst_rate_list").select(
        "id, notification_no, notification_date, schedule, serial_no, codes_as_printed, code_prefixes, code_exceptions, any_chapter, description, rate_bps, effective_from, "
        "effective_to, open_point, place, checked_at, checked_by_email, added_by_email"),
        [("any_chapter", True), ("effective_from", False), ("place", False)], label="gst_rate_list.all")


def _state(row: dict) -> str:
    return "open point" if row.get("open_point") else "checked" if row.get("checked_at") else "to check"


def listed(db, *, state: Optional[str], schedule: Optional[str], code: Optional[str], page: int) -> dict:
    """A page of the list for the person who checks it: the entries that reach every code first, then in the order printed."""
    rows = _all_rows(db)
    counts = {s: sum(1 for r in rows if _state(r) == s) for s in STATES}
    digits = "".join(ch for ch in code or "" if ch.isdigit())
    wanted = [r for r in rows if (not state or _state(r) == state) and (not schedule or r["schedule"] == schedule)
              and (not digits or rule.reach(entry_of(r).codes, digits) in ("is", "may be"))]
    start = (page - 1) * _PAGE
    return {
        "counts": counts, "total": len(wanted), "page": page, "pages": max(1, -(-len(wanted) // _PAGE)),
        "schedules": list(dict.fromkeys(r["schedule"] for r in sorted(rows, key=lambda r: (r["effective_from"], r["place"])))),
        "rows": [{**{k: r[k] for k in ("id", "notification_no", "schedule", "serial_no", "codes_as_printed", "description", "effective_from", "effective_to", "open_point",
                                        "checked_at", "checked_by_email", "added_by_email", "any_chapter")},
                  "rate": percent_text(int(r["rate_bps"])), "state": _state(r)} for r in wanted[start:start + _PAGE]],
        "unread_later": [{"notification_no": n, "dated": d, "says": s} for n, d, s in UNREAD_LATER],
    }


def _row(db, entry_id: str) -> dict:
    found = (privileged_for(db).table("gst_rate_list").select("id, notification_no, schedule, serial_no, effective_from, open_point, checked_at, added_by_email")
             .eq("id", entry_id).maybe_single().execute())
    if not found or not found.data:
        raise HTTPException(status_code=404, detail=_NO_ROW)
    return found.data


def mark(db, ids: Sequence[str], *, checked: bool, by: str) -> int:
    """Tick the entries a person has read against the notification, or take a tick off. An entry with an open point is refused by name."""
    rows = privileged_for(db).table("gst_rate_list").select("id, schedule, serial_no, open_point").in_("id", list(ids)).execute().data or []
    if len(rows) != len(set(ids)):
        raise HTTPException(status_code=409, detail=_NO_ROW)
    held = [f"Schedule {r['schedule']} S. No. {r['serial_no']}" for r in rows if checked and r.get("open_point")]
    if held:
        raise HTTPException(status_code=422, detail=f"Not ticked: {', '.join(held)} still {'has' if len(held) == 1 else 'have'} an open point. Settle it first.")
    done = (privileged_for(db).table("gst_rate_list").update({"checked_at": datetime.now(timezone.utc).isoformat() if checked else None, "checked_by_email": by if checked else None})
            .in_("id", list(ids)).execute().data) or []
    forget()
    return len(done)


def settle(db, entry_id: str) -> dict:
    """The later notification was read and this entry stands as it is written: the open point goes, and the entry still waits for its tick."""
    row = _row(db, entry_id)
    if not row.get("open_point"):
        raise HTTPException(status_code=409, detail="This entry has no open point.")
    privileged_for(db).table("gst_rate_list").update({"open_point": None}).eq("id", entry_id).execute()
    return row


def end(db, entry_id: str, last_day: date) -> dict:
    """The last day an entry is in force. It settles what was open about it: what a later notification changes is the entry's end."""
    row = _row(db, entry_id)
    if last_day < (_day(row["effective_from"]) or date.min):
        raise HTTPException(status_code=422, detail=f"The last day cannot be before the entry began ({rule.day_words(_day(row['effective_from']) or date.min)}).")
    privileged_for(db).table("gst_rate_list").update({"effective_to": last_day.isoformat(), "open_point": None}).eq("id", entry_id).execute()
    forget()
    return row


_NOTIFICATION = re.compile(r"^\d{1,3}/20\d{2}-(Central|Integrated|Union Territory) Tax \(Rate\)$")


def add(db, *, notification_no: str, notification_date: date, schedule: str, serial_no: str, codes: str, description: str, rate_bps: int, effective_from: date,
        by: str) -> dict:
    """A new entry, unchecked. Refused without a notification, and where the column of codes names none."""
    if not _NOTIFICATION.match(notification_no):
        raise HTTPException(status_code=422, detail='Name the notification as it is cited: "19/2025-Central Tax (Rate)".')
    if effective_from < notification_date:
        raise HTTPException(status_code=422, detail="A rate cannot begin before the notification that gives it.")
    read = rule.codes_read(codes)
    if not rule.keys_of(read):
        raise HTTPException(status_code=422, detail='Give the codes as the notification prints them: "3305 10, 3306", or "Any Chapter".')
    same = (privileged_for(db).table("gst_rate_list").select("id").eq("notification_no", notification_no).eq("schedule", schedule).eq("serial_no", serial_no)
            .eq("effective_from", effective_from.isoformat()).limit(1).execute().data)
    if same:
        raise HTTPException(status_code=409, detail=f"Schedule {schedule} S. No. {serial_no} of that notification is on the list already.")
    number = re.match(r"\d+", serial_no)
    row = privileged_for(db).table("gst_rate_list").insert({
        "notification_no": notification_no, "notification_date": notification_date.isoformat(), "schedule": schedule, "serial_no": serial_no, "codes_as_printed": codes,
        "code_prefixes": list(read.prefixes), "code_exceptions": list(read.exceptions), "any_chapter": read.any_chapter, "lookup_keys": rule.keys_of(read),
        "description": description, "rate_bps": rate_bps, "effective_from": effective_from.isoformat(), "place": int(number.group()) if number else 0,
        "added_by_email": by}).execute().data
    return row[0] if row else {}


def remove(db, entry_id: str) -> dict:
    """Take off an entry a person typed and nobody has checked. One read off the stored notification is ended, never removed."""
    row = _row(db, entry_id)
    if not row.get("added_by_email") or row.get("checked_at"):
        raise HTTPException(status_code=409, detail="Only an entry added here and not yet checked can be removed. Give this one its last day instead.")
    privileged_for(db).table("gst_rate_list").delete().eq("id", entry_id).execute()
    return row

"""FORM GSTR-1A for a client's filed GSTR-1: prepare it, open the month for it, and record it once filed (POST-B-097, migration 974).

`domain/gst/gstr1a` is the rule and the text it rests on. This reads the filed return and the books, and keeps the record.

OPENING THE MONTH IS ITS OWN ACT. A filed GSTR-1 closes its month to sales documents, and it should: an invoice dated in it by mistake would leave the books saying what no return
does. So the month is opened for a GSTR-1A by somebody who may approve a GST return, the sales documents of the month may then be entered and corrected, and it closes when the
GSTR-1A is recorded, when it is closed unused, or when the GSTR-3B is filed. `period_lock_service.outward_lock_reason` reads it.

NOTHING IS FILED FROM HERE. The CA enters it on the portal and records it.  # CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT
"""
from __future__ import annotations

from datetime import date, datetime, timezone
from typing import Any, Iterable, Mapping, Optional

from fastapi import HTTPException

from core.db_provider import privileged_for
from core.ist_clock import ist_today
from domain.compliance import dates_in_force
from domain.day_text import day_text
from domain.gst import gstr1a as rule
from domain.gst import return_period
from services import client_gst_registration_service as registrations
from services import gst_exception_service as exceptions
from services import gst_filing_record_service as filing_record

NOT_FILED = "This period's GSTR-1 is not recorded as filed, so there is nothing for a GSTR-1A to correct. Until it is filed, correct the GSTR-1 itself."
PAYLOAD_MISSING = "This GSTR-1 was recorded as filed before the product kept what was filed, so what a GSTR-1A has to say cannot be worked out here."
SHUT = "This period's GSTR-3B is filed, so its GSTR-1A has closed. A later month's GSTR-1 carries the correction."
ALREADY = "A GSTR-1A for this period is already recorded. It can be filed only once for a tax period (GSTN's FAQs), so what is left goes in a later month's GSTR-1."
NOT_OPEN = "This month is not open for a GSTR-1A."
CHANGED = "The books have changed since this list was read. Nothing was recorded. Read it again and check what you entered on the portal."


def live_statement(db, firm_id: str, client_id: str, period: str, gstin: str) -> Optional[dict]:
    """The period's open or filed GSTR-1A, or None. There is never more than one (`uq_gstr1a_statements_one_a_period`)."""
    rows = (privileged_for(db).table("gstr1a_statements").select("*").eq("firm_id", firm_id).eq("client_id", client_id).eq("period", period).eq("gstin", gstin)
            .in_("status", ["open", "filed"]).limit(1).execute().data) or []
    return rows[0] if rows else None


def _gstr3b_filed_on(db, firm_id: str, client_id: str, window: Any, gstin: str) -> tuple[bool, Optional[str]]:
    """(recorded as filed, the day the CA stated). The return row says whether; the filing record says when."""
    rows = (db.table("gstr3b_returns").select("id, status, arn").eq("firm_id", firm_id).eq("client_id", client_id).eq("period", window.key).eq("gstin", gstin)
            .limit(1).execute().data) or []
    submitted = bool(rows) and str(rows[0].get("status") or "").lower() == "submitted"
    day = filing_record.stated_filed_date(db, firm_id, client_id, filing_record.FILING_TYPE_GSTR3B, window.start, arn=(rows[0].get("arn") if rows else None),
                                          client_holds_several=lambda: len(registrations.held(db, firm_id, client_id)) > 1)
    return submitted or day is not None, day


def _read(db, firm_id: str, client_id: str, period: str, gstin: Optional[str]) -> dict:
    """What every answer here turns on: the registration, its window, the GSTR-1 as filed, the GSTR-3B, and any GSTR-1A."""
    registration = registrations.resolve(db, firm_id, client_id, gstin)
    window = return_period.resolve(period, registration.filing_frequency)
    filed = exceptions.gstr1_as_filed(db, firm_id, client_id, window.key, registration.gstin)
    submitted = filed is not None and filed.get("status") == exceptions.SUBMITTED
    month, year = int(window.key[:2]), int(window.key[2:])
    due = dates_in_force.gstr1(year, month, window.frequency, registration.state_code)
    gstr1_on = exceptions.filed_on(db, firm_id, client_id, window.key, arn=filed.get("arn")) if filed and submitted else None
    shut, gstr3b_on = _gstr3b_filed_on(db, firm_id, client_id, window, registration.gstin)
    return {
        "registration": registration, "window": window, "filed": filed if submitted else None, "gstr1_on": gstr1_on, "gstr3b_filed": shut, "gstr3b_on": gstr3b_on,
        # Instruction 2: from the due date of the GSTR-1 or the day it was filed, whichever is later.
        "opens_on": max(due.isoformat(), gstr1_on or "") if submitted else None, "statement": live_statement(db, firm_id, client_id, window.key, registration.gstin),
    }


def _status(read: Mapping[str, Any]) -> str:
    if read["statement"] and read["statement"]["status"] == "filed":
        return "filed"
    if not read["filed"]:
        return "not_filed"
    if not read["filed"].get("payload_json"):
        return "payload_missing"
    if read["gstr3b_filed"]:
        return "shut"
    return "open" if read["statement"] else "available"


_SAYS = {"not_filed": NOT_FILED, "payload_missing": PAYLOAD_MISSING, "shut": SHUT}


def _books(db, firm_id: str, client_id: str, read: Mapping[str, Any], against: dict) -> dict:
    window = read["window"]
    books, _ = exceptions.drift_since_filing(db, firm_id, client_id, window.key, read["registration"].gstin, against, frequency=window.frequency)
    return books.get("payload") or {}


def _statement_json(s: Optional[Mapping[str, Any]]) -> Optional[dict]:
    if not s:
        return None
    return {k: s.get(k) for k in ("id", "status", "opened_at", "arn", "filed_on", "recorded_at")}


def prepare(db, firm_id: str, client_id: str, period: str, gstin: Optional[str]) -> dict:
    """The GSTR-1A this period's books call for, by table, and where the period stands. A filed one answers with what was entered in it."""
    read = _read(db, firm_id, client_id, period, gstin)
    status = _status(read)
    notes = [rule.NOT_OURS_TO_WRITE, rule.TABLE_13]
    caveat = registrations.documents_not_split_caveat(db, firm_id, client_id, read["registration"].gstin)
    out = {
        "period": read["window"].key, "gstin": read["registration"].gstin, "status": status, "message": _SAYS.get(status), "gstr1_filed_on": read["gstr1_on"],
        "gstr1_arn": (read["filed"] or {}).get("arn"), "portal_opens_on": read["opens_on"], "gstr3b_filed_on": read["gstr3b_on"],
        "statement": _statement_json(read["statement"]), "entries": [], "left_over": 0, "notes": notes, "registration_caveat": caveat, "ca_review_required": True,
    }
    if status in ("not_filed", "payload_missing"):
        return out
    if status == "filed":
        out["entries"] = list(read["statement"].get("entries") or [])
        after = read["statement"]["as_amended"]
        # What the books say beyond both returns is a later month's Table 9A or ordinary tables, which the amendments list there already carries.
        out["left_over"] = len(rule.entries(after, _books(db, firm_id, client_id, read, after)))
        return out
    filed = read["filed"]["payload_json"]
    out["entries"] = [{**e, "can_be_entered": rule.can_be_entered(e)} for e in rule.entries(filed, _books(db, firm_id, client_id, read, filed))]
    return out


def open_month(db, firm_id: str, client_id: str, period: str, gstin: Optional[str], *, by: Optional[str]) -> dict:
    """Let the month's sales documents be entered and corrected, for a GSTR-1A. Refused once the GSTR-3B is filed."""
    read = _read(db, firm_id, client_id, period, gstin)
    status = _status(read)
    if status in _SAYS:
        raise HTTPException(status_code=409, detail=_SAYS[status])
    if status == "filed":
        raise HTTPException(status_code=409, detail=ALREADY)
    if status == "available":
        window = read["window"]
        privileged_for(db).table("gstr1a_statements").insert({"firm_id": firm_id, "client_id": client_id, "period": window.key, "period_start": window.start, "period_end": window.end,
                           "gstin": read["registration"].gstin, "status": "open", "opened_by": by, "opened_at": _now()}).execute()
    return prepare(db, firm_id, client_id, period, gstin)


def close_month(db, firm_id: str, client_id: str, period: str, gstin: Optional[str], *, by: Optional[str]) -> dict:
    """Close a month opened and not used. What was changed in it stays in the books and is for a later month's GSTR-1."""
    read = _read(db, firm_id, client_id, period, gstin)
    if not read["statement"] or read["statement"]["status"] != "open":
        raise HTTPException(status_code=409, detail=NOT_OPEN)
    done = (privileged_for(db).table("gstr1a_statements").update({"status": "closed", "closed_by": by, "closed_at": _now()}).eq("id", read["statement"]["id"]).eq("firm_id", firm_id).eq("client_id", client_id).eq("status", "open")
            .execute().data)
    if not done:
        raise HTTPException(status_code=409, detail=NOT_OPEN)
    return prepare(db, firm_id, client_id, period, gstin)


def _check_day(read: Mapping[str, Any], filed_on: str) -> None:
    if filed_on > ist_today().isoformat():
        raise HTTPException(status_code=422, detail="Filed on: that day has not come yet.")
    earliest = max(read["opens_on"], rule.IN_FORCE_FROM)
    if filed_on < earliest:
        raise HTTPException(status_code=422, detail=(f"Filed on: the portal opens a GSTR-1A on the due date of the GSTR-1 or the day it was filed, whichever is later, which is "
                                                     f"{day_text(earliest)} for this period."))
    if read["gstr3b_on"] and filed_on > read["gstr3b_on"]:
        raise HTTPException(status_code=422, detail=f"Filed on: this period's GSTR-3B was filed on {day_text(read['gstr3b_on'])}, and a GSTR-1A cannot be filed after it.")


def record_filed(db, firm_id: str, client_id: str, period: str, gstin: Optional[str], *, arn: str, filed_on: date, entered: Iterable[str], by: Optional[str]) -> dict:
    """Record the GSTR-1A the CA filed on the portal, with the entries they made. The GSTR-1 is read as the two leave it from here on."""
    read = _read(db, firm_id, client_id, period, gstin)
    status = _status(read)
    if status in ("not_filed", "payload_missing"):
        raise HTTPException(status_code=409, detail=_SAYS[status])
    if status == "filed":
        raise HTTPException(status_code=409, detail=ALREADY)
    day = filed_on.isoformat()
    _check_day(read, day)
    filed = read["filed"]["payload_json"]
    books = _books(db, firm_id, client_id, read, filed)
    keys = set(entered)
    made = [e for e in rule.entries(filed, books) if e["key"] in keys and rule.can_be_entered(e)]
    if not keys:
        raise HTTPException(status_code=422, detail="Tick what you entered on the portal. A GSTR-1A with nothing in it changes nothing.")
    if len(made) != len(keys):
        raise HTTPException(status_code=409, detail=CHANGED)
    values = {"status": "filed", "arn": arn, "filed_on": day, "entries": made, "as_amended": rule.amended(filed, books, keys), "recorded_by": by, "recorded_at": _now()}
    if read["statement"]:
        done = (privileged_for(db).table("gstr1a_statements").update({"status": "filed", "arn": values["arn"], "filed_on": values["filed_on"], "entries": values["entries"], "as_amended": values["as_amended"],
                                   "recorded_by": values["recorded_by"], "recorded_at": values["recorded_at"]})
                .eq("id", read["statement"]["id"]).eq("firm_id", firm_id).eq("client_id", client_id).eq("status", "open").execute().data)
        if not done:
            raise HTTPException(status_code=409, detail=CHANGED)
    else:
        window = read["window"]
        privileged_for(db).table("gstr1a_statements").insert({"firm_id": firm_id, "client_id": client_id, "period": window.key, "period_start": window.start, "period_end": window.end,
                           "gstin": read["registration"].gstin, "status": "filed", "arn": values["arn"], "filed_on": values["filed_on"], "entries": values["entries"],
                           "as_amended": values["as_amended"], "recorded_by": values["recorded_by"], "recorded_at": values["recorded_at"]}).execute()
    return prepare(db, firm_id, client_id, period, gstin)


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def amended_payloads(db, firm_id: str, client_id: str, gstin: str) -> dict[str, dict]:
    """{period: the GSTR-1 as its filed GSTR-1A leaves it}, for the annual return, which reads the whole year at once."""
    return {period: row["as_amended"] for period, row in exceptions.filed_gstr1as(db, firm_id, client_id, gstin).items()}

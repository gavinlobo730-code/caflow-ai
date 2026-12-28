"""A client's statements of tax deducted with a statement of its own, kept and worked out (POST-A-592).

The rules are `domain/tds/challan_statement.py` and the boxes `domain/tds/challan_statement_form.py`; this reads what they are given and keeps what a CA records. Both tables
are the server's alone (migration 977): every read and write names the firm and the client, and the router has asked whether the person may open this client before it calls.

A DRAFT IS WORKED OUT ON EVERY READ and never stored, so a correction of a rule reaches it. A statement recorded as filed keeps the figures it was filed with.
THE CALENDAR FOLLOWS. A month with a deduction in it carries one obligation, thirty days after the month ends, and it closes when every statement of the month is filed.

NOTHING HERE POSTS. What is recorded is the client's own purchase or rent; where it is in the books it is there already.
# CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT. The payer files and pays on the income-tax portal, and the CA records the acknowledgement here.
"""
from __future__ import annotations

from calendar import month_name
from datetime import date, datetime, timezone
from typing import Any, Optional
from uuid import uuid4

from fastapi import HTTPException

from core.db_paging import fetch_all
from core.db_provider import privileged_for
from core.ist_clock import ist_today
from domain import compliance_engine as ce
from domain.day_text import day_text
from domain.practice.compliance_overdue import is_settled
from domain.tds import challan_statement as rule
from domain.tds import challan_statement_form as form
from repositories.compliance_records_repository import compliance_records_repo
from services import compliance_obligation_service as obligations
from services.obligation_closure import ALREADY_FILED, NOT_ALLOWED, NOT_CLOSED, answer, mark_filed_and_answer

OBLIGATION_TYPE, COMPLIANCE_TYPE = "TDS_CHALLAN_STATEMENT", "TDS"

NOT_FOUND = "That statement was not found."
ALREADY_RECORDED = "This statement is recorded as filed, so it is not changed. Reopen it first if what was recorded is wrong."
#: What a person paid carries in its own column; the rest of what was typed is `particulars`.
_OWN_COLUMNS = ("name", "pan", "pan_state", "email", "phone", "address", "share_bps", "certificate_no", "certificate_rate_bps")


def _day(value: Any) -> Optional[date]:
    return date.fromisoformat(str(value)[:10]) if value else None


def the_payer(db: Any, firm_id: str, client_id: str) -> dict:
    """Part A of the form, from the client's own record."""
    row = (db.table("clients").select("id, client_name, legal_name, pan, entity_type, address_line1, address_line2, city, state, pincode, email, mobile, phone")
           .eq("firm_id", firm_id).eq("id", client_id).limit(1).execute().data or [None])[0]
    if row is None:
        raise HTTPException(status_code=404, detail="Client not found")
    address = ", ".join(str(row[k]).strip() for k in ("address_line1", "address_line2", "city", "state", "pincode") if str(row.get(k) or "").strip())
    return {"name": row.get("legal_name") or row.get("client_name"), "address": address, "pan": row.get("pan"), "email": row.get("email"),
            "phone": row.get("mobile") or row.get("phone"), "entity_type": row.get("entity_type")}


# ── reading ─────────────────────────────────────────────────────

def _statement_rows(db: Any, firm_id: str, client_id: str) -> list[dict]:
    return fetch_all(lambda: privileged_for(db).table("tds_challan_statements").select("*").eq("firm_id", firm_id).eq("client_id", client_id), label="challan_statements")


def _people_paid(db: Any, firm_id: str, client_id: str) -> dict[str, list[dict]]:
    rows = fetch_all(lambda: privileged_for(db).table("tds_challan_statement_payees").select("*").eq("firm_id", firm_id).eq("client_id", client_id), label="challan_statement_payees")
    out: dict[str, list[dict]] = {}
    for r in sorted(rows, key=lambda r: int(r["position"])):
        out.setdefault(str(r["statement_id"]), []).append({**{k: r.get(k) for k in _OWN_COLUMNS}, **(r.get("particulars") or {})})
    return out


def _worked_out(row: dict, people: list[dict], payer: dict, today: date) -> dict:
    """One statement as a screen shows it: what was typed, what comes of it, and the form's boxes."""
    if row.get("status") == "filed" and row.get("figures"):
        return {**_as_typed(row, people), **row["figures"]}
    event_on, deducted_on = _day(row["event_on"]) or today, _day(row.get("deducted_on"))
    facts = row.get("facts") or {}
    prepared = rule.prepare(kind=row["kind"], event_on=event_on, deducted_on=deducted_on, facts=facts, payees=people, entity_type=payer.get("entity_type"), today=today,
                            paid_on=_day(row.get("paid_on")), filed_on=_day(row.get("filed_on")))
    return {**_as_typed(row, people), "prepared": prepared,
            "boxes": form.boxes(kind=row["kind"], facts=facts, payees=people, prepared=prepared, client=payer, event_on=event_on, deducted_on=deducted_on)}


def _as_typed(row: dict, people: list[dict]) -> dict:
    return {**{k: row.get(k) for k in ("id", "kind", "event_on", "deducted_on", "status", "acknowledgement_no", "filed_on", "paid_on", "bsr_code", "challan_serial")},
            "facts": row.get("facts") or {}, "payees": people}


def challan_statements(db: Any, firm_id: str, client_id: str, today: Optional[date] = None) -> dict:
    """Every statement of the client, the newest payment first, with who the payer is."""
    on, payer, people = today or ist_today(), the_payer(db, firm_id, client_id), _people_paid(db, firm_id, client_id)
    rows = sorted(_statement_rows(db, firm_id, client_id), key=lambda r: (str(r["event_on"]), str(r.get("created_at") or "")), reverse=True)
    return {"payer": payer, "is_a_person_or_huf": rule.is_a_person_or_huf(payer.get("entity_type")),
            "statements": [_worked_out(r, people.get(str(r["id"]), []), payer, on) for r in rows]}


def _the_statement(db: Any, firm_id: str, client_id: str, statement_id: str) -> tuple[dict, list[dict]]:
    row = (privileged_for(db).table("tds_challan_statements").select("*").eq("firm_id", firm_id).eq("client_id", client_id).eq("id", statement_id).limit(1).execute().data or [None])[0]
    if row is None:
        raise HTTPException(status_code=404, detail=NOT_FOUND)
    return row, _people_paid(db, firm_id, client_id).get(str(row["id"]), [])


def one_challan_statement(db: Any, firm_id: str, client_id: str, statement_id: str) -> dict:
    row, people = _the_statement(db, firm_id, client_id, statement_id)
    return _worked_out(row, people, the_payer(db, firm_id, client_id), ist_today())


# ── keeping ─────────────────────────────────────────────────────

def _to_store(typed: dict) -> tuple[dict, list[dict]]:
    people = []
    for p in typed["payees"]:
        said = {k: v for k, v in p.items() if v is not None}
        people.append({**{k: said.get(k) for k in _OWN_COLUMNS}, "particulars": {k: v for k, v in said.items() if k not in _OWN_COLUMNS}})
    return ({"kind": typed["kind"], "event_on": typed["event_on"], "deducted_on": typed.get("deducted_on"), "facts": {k: v for k, v in typed["facts"].items() if v is not None}}, people)


def keep_challan_statement(db: Any, firm_id: str, client_id: str, statement_id: Optional[str], typed: dict, actor: dict) -> tuple[Optional[dict], dict]:
    """(as it was, as it is). The whole statement is sent, so what was emptied on the screen is emptied here."""
    before = None
    if statement_id is not None:
        before, _ = _the_statement(db, firm_id, client_id, statement_id)
        if before["status"] != "draft":
            raise HTTPException(status_code=409, detail=ALREADY_RECORDED)
    statement, people = _to_store(typed)
    kept = privileged_for(db).rpc("save_tds_challan_statement", {
        "p_firm_id": firm_id, "p_client_id": client_id, "p_statement_id": statement_id or str(uuid4()), "p_is_new": statement_id is None, "p_statement": statement,
        "p_payees": people, "p_by": actor.get("id")}).execute().data
    if not kept:
        raise HTTPException(status_code=409, detail=ALREADY_RECORDED)
    after = one_challan_statement(db, firm_id, client_id, str(kept))
    _the_calendar_follows(db, firm_id, client_id, {_month_of(r) for r in (before, after) if r}, actor)
    return before, after


def remove_challan_statement(db: Any, firm_id: str, client_id: str, statement_id: str, actor: dict) -> dict:
    """A draft that is not wanted. One recorded as filed is reopened first."""
    before, people = _the_statement(db, firm_id, client_id, statement_id)
    done = (privileged_for(db).table("tds_challan_statements").delete().eq("firm_id", firm_id).eq("client_id", client_id).eq("id", statement_id).eq("status", "draft").execute().data) or []
    if not done:
        raise HTTPException(status_code=409, detail=ALREADY_RECORDED)
    _the_calendar_follows(db, firm_id, client_id, {_month_of(before)}, actor)
    return {**before, "payees": people}


# ── recording it filed ──────────────────────────────────────────────

def _cannot_be_filed(prepared: dict, deducted_on: Optional[date], filed_on: date, paid_on: date) -> Optional[str]:
    if prepared.get("refused"):
        return str(prepared["refused"])
    if deducted_on is None:
        return "Type the day the tax was deducted before recording this statement as filed."
    if prepared.get("asks"):
        return "Something is still to be said before this can be recorded as filed: " + " ".join(prepared["asks"])
    if not prepared.get("tax_paise"):
        return "No tax was to be deducted here, so there is no statement to file."
    if paid_on < deducted_on or filed_on < deducted_on:
        return f"The tax was deducted on {day_text(deducted_on)}, so it cannot have been paid or its statement filed before that day."
    return None


def record_challan_statement_filed(db: Any, firm_id: str, client_id: str, statement_id: str, filed: dict, actor: dict, *, may_write_compliance: bool) -> tuple[dict, dict]:
    """(the statement as filed, what became of the calendar's obligation)."""
    row, people = _the_statement(db, firm_id, client_id, statement_id)
    if row["status"] != "draft":
        raise HTTPException(status_code=409, detail=ALREADY_RECORDED)
    payer = the_payer(db, firm_id, client_id)
    worked = _worked_out({**row, "paid_on": filed["paid_on"], "filed_on": filed["filed_on"]}, people, payer, ist_today())
    deducted_on = _day(row.get("deducted_on"))
    problem = _cannot_be_filed(worked["prepared"], deducted_on, date.fromisoformat(filed["filed_on"]), date.fromisoformat(filed["paid_on"]))
    if problem:
        raise HTTPException(status_code=422, detail=problem)
    done = (privileged_for(db).table("tds_challan_statements").update({
        "status": "filed", "acknowledgement_no": filed["acknowledgement_no"], "filed_on": filed["filed_on"], "paid_on": filed["paid_on"], "bsr_code": filed.get("bsr_code"),
        "challan_serial": filed.get("challan_serial"), "figures": {"prepared": worked["prepared"], "boxes": worked["boxes"]}, "updated_by": actor.get("id"), "updated_at": _stamped(),
    }).eq("firm_id", firm_id).eq("client_id", client_id).eq("id", statement_id).eq("status", "draft").execute().data) or []
    if not done:
        raise HTTPException(status_code=409, detail=ALREADY_RECORDED)
    month = _month_of(row)
    _the_calendar_follows(db, firm_id, client_id, {month}, actor)
    return one_challan_statement(db, firm_id, client_id, statement_id), _close_the_month(db, firm_id, client_id, month, actor, may_write_compliance)


def reopen_challan_statement(db: Any, firm_id: str, client_id: str, statement_id: str, actor: dict) -> tuple[dict, dict]:
    """(as it was recorded, the draft it is again). The obligation it closed stays closed: reopening one is the calendar's own door, with a reason."""
    before, _ = _the_statement(db, firm_id, client_id, statement_id)
    done = (privileged_for(db).table("tds_challan_statements").update({
        "status": "draft", "acknowledgement_no": None, "filed_on": None, "paid_on": None, "bsr_code": None, "challan_serial": None, "figures": None, "updated_by": actor.get("id"),
        "updated_at": _stamped(),
    }).eq("firm_id", firm_id).eq("client_id", client_id).eq("id", statement_id).eq("status", "filed").execute().data) or []
    if not done:
        raise HTTPException(status_code=409, detail="This statement is not recorded as filed, so there is nothing to reopen.")
    return before, one_challan_statement(db, firm_id, client_id, statement_id)


def _stamped() -> str:
    return datetime.now(timezone.utc).isoformat()


# ── the calendar ─────────────────────────────────────────────────

def _month_of(row: dict) -> date:
    """The first day of the month the due date is counted from: the month of the deduction, or of the payment until one is recorded."""
    on = _day(row.get("deducted_on")) or _day(row["event_on"]) or ist_today()
    return on.replace(day=1)


def _of_the_month(db: Any, firm_id: str, client_id: str, month: date) -> list[dict]:
    """The month's statements that carry tax."""
    payer, people = the_payer(db, firm_id, client_id), _people_paid(db, firm_id, client_id)
    worked = [_worked_out(r, people.get(str(r["id"]), []), payer, ist_today()) for r in _statement_rows(db, firm_id, client_id) if _month_of(r) == month]
    return [w for w in worked if not w["prepared"]["refused"] and w["prepared"]["tax_paise"] != 0]


def _obligation(firm_id: str, client_id: str, month: date) -> Optional[dict]:
    return next((r for r in compliance_records_repo.find_all(firm_id=firm_id, client_id=client_id, include_practice=True)
                 if r.get("obligation_type") == OBLIGATION_TYPE and str(r.get("period_start") or "")[:10] == month.isoformat()), None)


def _the_calendar_follows(db: Any, firm_id: str, client_id: str, months: set[date], actor: dict) -> None:
    """One obligation for a month with tax to pay this way, and none for a month left with nothing: an untouched one is taken off again."""
    for month in sorted(months):
        if _of_the_month(db, firm_id, client_id, month):
            end = ce.last_day_of_month(month.year, month.month)
            obligations.keep_one_for_a_record(firm_id, client_id, {
                "obligation_type": OBLIGATION_TYPE, "compliance_type": COMPLIANCE_TYPE, "period_label": f"TDS paid with its own statement, {month_name[month.month]} {month.year}",
                "period_start": month.isoformat(), "period_end": end.isoformat(), "due_date": ce.tds_challan_statement_due_date(month).isoformat()}, actor, source="tds_challan_statement")
            continue
        standing = _obligation(firm_id, client_id, month)
        if standing and standing.get("status") == "Not Started":
            compliance_records_repo.soft_delete(standing["id"], firm_id=firm_id, client_id=client_id)


def _close_the_month(db: Any, firm_id: str, client_id: str, month: date, actor: dict, may_write_compliance: bool) -> dict:
    what = f"obligation for tax paid with its own statement, {month_name[month.month]} {month.year}"
    standing, of_month = _obligation(firm_id, client_id, month), _of_the_month(db, firm_id, client_id, month)
    waiting = [s for s in of_month if s["status"] != "filed"]
    if standing is None:
        return answer(NOT_CLOSED, f"No {what} was found on the calendar.")
    if is_settled(standing.get("status")):
        return answer(ALREADY_FILED, f"The {what} was already recorded as filed, so it was left as it is.", standing.get("id"))
    if waiting:
        return answer(NOT_CLOSED, f"The {what} stays open: {len(waiting)} more statement(s) of the month are not filed.", standing.get("id"))
    if not may_write_compliance:
        return answer(NOT_ALLOWED, f"Your access does not include Compliance, so the {what} was left open. Someone with Compliance access can mark it filed there.", standing.get("id"))
    last = max(of_month, key=lambda s: str(s["filed_on"]))
    return mark_filed_and_answer(standing, what=what, operation="challan_statement_service.mark_filed", firm_id=firm_id, client_id=client_id, compliance_type=COMPLIANCE_TYPE,
                                 filed_date=str(last["filed_on"])[:10], arn=last.get("acknowledgement_no"), actor=actor)

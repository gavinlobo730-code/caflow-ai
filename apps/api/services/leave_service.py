"""A client's kinds of leave, its holidays, what each person has left, and the requests (migration 981, POST-B-154).

`domain/payroll/leave` is the rule; this reads and writes the five leave tables, which only the API may touch: every read and write goes through the privileged client
and names the firm and the client. A request is decided once: the write asks for the row still being `asked`, so two people deciding at once cannot both.
"""
from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from typing import Any, Iterable, Optional

from fastapi import HTTPException

from core.db_paging import fetch_all, fetch_all_in
from core.db_provider import privileged_for, service_db_or_503
from core.ist_clock import ist_today
from domain.day_text import day_text
from domain.payroll import leave
from domain.payroll.run_status import PAYROLL_RELEASED

_LIVE = ("asked", "approved")
_NOBODY = {"weekly_off": [6], "month_days": None}


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _day(value: Any) -> Optional[date]:
    return date.fromisoformat(str(value)[:10]) if value else None


# ── the client's own rules ─────────────────────────────────────────────────

def leave_settings(db: Any, firm_id: str, client_id: str) -> dict:
    found = (privileged_for(db).table("payroll_leave_settings").select("weekly_off, month_days").eq("firm_id", firm_id).eq("client_id", client_id)
             .limit(1).execute().data) or []
    return found[0] if found else dict(_NOBODY)


def leave_kinds(db: Any, firm_id: str, client_id: str) -> list[dict]:
    """The client's kinds of leave, in the order they were made."""
    found = (privileged_for(db).table("payroll_leave_kinds").select(
        "id, name, counts_as, gives, days, work_days, needs_days, carries, carry_most, half_days, holidays_inside_count, counts_as_worked, paid_on_leaving, "
        "from_year, is_active, created_at").eq("firm_id", firm_id).eq("client_id", client_id).execute().data) or []
    return sorted(found, key=lambda k: (str(k.get("created_at") or ""), str(k["id"])))


def leave_holidays(db: Any, firm_id: str, client_id: str) -> dict[date, str]:
    return {date.fromisoformat(str(h["on_date"])[:10]): str(h["name"]) for h in fetch_all(
        lambda: privileged_for(db).table("payroll_leave_holidays").select("id, on_date, name").eq("firm_id", firm_id).eq("client_id", client_id),
        "id", label="payroll_leave_holidays", strict=True)}


def save_leave_settings(db: Any, *, firm_id: str, client_id: str, weekly_off: list[int], month_days: Optional[int], user_id: Optional[str]) -> dict:
    off = sorted(set(weekly_off))
    if any(d not in range(7) for d in off) or len(off) > 6:
        raise HTTPException(status_code=422, detail="The weekly off is any of the seven days, and at least one day is worked.")
    if month_days is not None and not 1 <= month_days <= 28:
        raise HTTPException(status_code=422, detail="A fixed number of days for every month is from 1 to 28, because February has 28. Leave it empty to count the month's own working days.")
    saved = (service_db_or_503("Saving the leave rules").table("payroll_leave_settings").upsert({
        "firm_id": firm_id, "client_id": client_id, "weekly_off": off, "month_days": month_days, "updated_by": user_id, "updated_at": _now()},
        on_conflict="client_id").execute().data) or []
    return saved[0] if saved else {"weekly_off": off, "month_days": month_days}


def _clean_kind(values: dict, others: Iterable[str]) -> dict:
    gives = values.get("gives")
    row = {**values, "name": " ".join(str(values.get("name") or "").split())}
    for key, asked in (("days", gives in ("year", "month")), ("work_days", gives == "work"), ("needs_days", gives == "work")):
        row[key] = values.get(key) if asked else None
    if gives == "work" and row["needs_days"] is None:
        row["needs_days"] = 0
    counted = gives != "none"
    row["carries"] = bool(values.get("carries")) and counted
    row["carry_most"] = values.get("carry_most") if row["carries"] else None
    wrong = leave.problems_of_kind(row, taken_names=list(others))
    if wrong:
        raise HTTPException(status_code=422, detail=" ".join(wrong))
    return row


def _text(days: Any) -> Optional[str]:
    return None if days is None else str(days)


def add_leave_kind(db: Any, *, firm_id: str, client_id: str, values: dict, user_id: Optional[str]) -> dict:
    row = _clean_kind(values, [str(k["name"]) for k in leave_kinds(db, firm_id, client_id)])
    saved = (service_db_or_503("Saving a kind of leave").table("payroll_leave_kinds").insert({
        "firm_id": firm_id, "client_id": client_id, "is_active": True, "name": row["name"], "counts_as": row["counts_as"], "gives": row["gives"], "days": _text(row["days"]), "work_days": row["work_days"], "needs_days": row["needs_days"],
        "carries": row["carries"], "carry_most": _text(row["carry_most"]), "half_days": bool(row.get("half_days", True)), "holidays_inside_count": bool(row.get("holidays_inside_count")),
        "counts_as_worked": bool(row.get("counts_as_worked")), "paid_on_leaving": bool(row.get("paid_on_leaving")), "from_year": int(row["from_year"]),
        "updated_by": user_id, "updated_at": _now()}).execute().data) or [row]
    return saved[0]


def _kind(db: Any, firm_id: str, client_id: str, kind_id: str) -> dict:
    found = next((k for k in leave_kinds(db, firm_id, client_id) if str(k["id"]) == str(kind_id)), None)
    if found is None:
        raise HTTPException(status_code=404, detail="That kind of leave was not found.")
    return found


def change_leave_kind(db: Any, *, firm_id: str, client_id: str, kind_id: str, values: dict, user_id: Optional[str]) -> dict:
    """A changed rule counts for the whole of every year kept here. Leave already approved keeps its own days."""
    was = _kind(db, firm_id, client_id, kind_id)
    row = _clean_kind(values, [str(k["name"]) for k in leave_kinds(db, firm_id, client_id) if str(k["id"]) != str(kind_id)])
    if row["counts_as"] != was["counts_as"] and _requests(db, firm_id, client_id, kind_id=kind_id):
        raise HTTPException(status_code=409, detail=f"Leave has been asked for under {was['name']}, so how it counts on the attendance sheet stays. Make another kind for the other.")
    saved = (service_db_or_503("Saving a kind of leave").table("payroll_leave_kinds").update({
        "is_active": bool(values.get("is_active", True)), "name": row["name"], "counts_as": row["counts_as"], "gives": row["gives"], "days": _text(row["days"]), "work_days": row["work_days"], "needs_days": row["needs_days"],
        "carries": row["carries"], "carry_most": _text(row["carry_most"]), "half_days": bool(row.get("half_days", True)), "holidays_inside_count": bool(row.get("holidays_inside_count")),
        "counts_as_worked": bool(row.get("counts_as_worked")), "paid_on_leaving": bool(row.get("paid_on_leaving")), "from_year": int(row["from_year"]),
        "updated_by": user_id, "updated_at": _now()}).eq("id", kind_id).eq("firm_id", firm_id).eq("client_id", client_id).execute().data) or [row]
    return saved[0]


def remove_leave_kind(db: Any, *, firm_id: str, client_id: str, kind_id: str) -> None:
    was = _kind(db, firm_id, client_id, kind_id)
    if _requests(db, firm_id, client_id, kind_id=kind_id):
        raise HTTPException(status_code=409, detail=f"Leave has been asked for under {was['name']}. Switch it off instead: nobody can ask for it again and the record stays.")
    service_db_or_503("Removing a kind of leave").table("payroll_leave_kinds").delete().eq("id", kind_id).eq("firm_id", firm_id).eq("client_id", client_id).execute()


def save_leave_holidays(db: Any, *, firm_id: str, client_id: str, year: int, days: list[dict], user_id: Optional[str]) -> dict:
    """The holidays of one calendar year, replaced by what is sent. Leave approved before keeps the days it took."""
    wanted: dict[date, str] = {}
    for d in days:
        on, name = d["on_date"], " ".join(str(d.get("name") or "").split())
        if on.year != year:
            raise HTTPException(status_code=422, detail=f"{day_text(on)} is not in {year}.")
        if not 1 <= len(name) <= 80:
            raise HTTPException(status_code=422, detail=f"Say what the holiday on {day_text(on)} is, in at most 80 letters.")
        if on in wanted:
            raise HTTPException(status_code=422, detail=f"{day_text(on)} is written twice.")
        wanted[on] = name
    was = {d: n for d, n in leave_holidays(db, firm_id, client_id).items() if d.year == year}
    svc = service_db_or_503("Saving the holidays")
    gone = [d.isoformat() for d in was if d not in wanted]
    if gone:
        svc.table("payroll_leave_holidays").delete().eq("firm_id", firm_id).eq("client_id", client_id).in_("on_date", gone).execute()
    if wanted:
        svc.table("payroll_leave_holidays").upsert([{"firm_id": firm_id, "client_id": client_id, "on_date": d.isoformat(), "name": n, "updated_by": user_id, "updated_at": _now()}
                                                    for d, n in sorted(wanted.items())], on_conflict="client_id,on_date").execute()
    new = {d.isoformat() for d in wanted if d not in was}
    on_them = sum(1 for r in _requests(db, firm_id, client_id, year=year) if r["status"] == "approved" and any(d[0] in new for d in r["by_day"]))
    return {"saved": len(wanted), "approved_on_new_holidays": on_them}


# ── the record ─────────────────────────────────────────────────────────────

def _requests(db: Any, firm_id: str, client_id: str, *, year: Optional[int] = None, kind_id: Optional[str] = None, employee_id: Optional[str] = None) -> list[dict]:
    def query():
        q = (privileged_for(db).table("payroll_leave_requests").select(
            "id, employee_id, kind_id, first_day, last_day, from_midday, until_midday, days, unpaid_days, by_day, reason, status, asked_by_employee, decided_by, "
            "decided_by_employee_id, decided_at, decision_note, created_at").eq("firm_id", firm_id).eq("client_id", client_id))
        q = q.gte("first_day", f"{year}-01-01").lte("first_day", f"{year}-12-31") if year else q
        q = q.eq("kind_id", kind_id) if kind_id else q
        return q.eq("employee_id", employee_id) if employee_id else q
    return sorted(fetch_all(query, "id", label="payroll_leave_requests", strict=True), key=lambda r: (str(r["first_day"]), str(r.get("created_at") or "")))


def _people(db: Any, firm_id: str, client_id: str, employee_ids: Optional[list[str]] = None) -> list[dict]:
    """Who the client's leave is about: everybody on the roll, or the ones named whatever their status."""
    def query():
        q = (privileged_for(db).table("payroll_employees").select("id, name, status, joining_date, reports_to_employee_id")
             .eq("firm_id", firm_id).eq("client_id", client_id))
        return q.in_("id", employee_ids) if employee_ids is not None else q.eq("status", "active")
    return sorted(fetch_all(query, "id", label="leave.people", strict=True), key=lambda e: str(e.get("name") or "").casefold())


@dataclass
class Record:
    """Everything the balances of a client's people are worked out from."""
    kinds: list[dict]
    people: list[dict]
    requests: list[dict]
    openings: dict[tuple[str, str], dict[int, Decimal]]
    worked: dict[str, dict[int, Decimal]]
    sheets: dict[str, set[str]]

    def balance_of(self, kind: leave.Kind, person: dict, year: int, *, as_on: date, left: Optional[date] = None) -> Optional[leave.Balance]:
        who = str(person["id"])
        mine = [r for r in self.requests if str(r["employee_id"]) == who]
        worked_kinds = {str(k["id"]) for k in self.kinds if k.get("counts_as_worked")}
        taken: dict = defaultdict(Decimal)
        refused: dict = defaultdict(Decimal)
        counted: dict = defaultdict(Decimal)
        for r in mine:
            y = int(str(r["first_day"])[:4])
            paid = Decimal(str(r["days"])) - Decimal(str(r["unpaid_days"]))
            if r["status"] == "approved":
                taken[y] += paid if str(r["kind_id"]) == kind.id else 0
                counted[y] += paid if str(r["kind_id"]) in worked_kinds else 0
            elif r["status"] == "refused" and str(r["kind_id"]) == kind.id:
                refused[y] += Decimal(str(r["days"]))
        return leave.balance(kind, year, as_on=as_on, joined=_day(person.get("joining_date")), left=left,
                             openings=self.openings.get((who, kind.id), {}), taken=taken, refused=refused, worked=self.worked.get(who, {}), counted=counted)


def leave_record(db: Any, firm_id: str, client_id: str, *, employee_ids: Optional[list[str]] = None) -> Record:
    kinds, people = leave_kinds(db, firm_id, client_id), _people(db, firm_id, client_id, employee_ids)
    ids = [str(p["id"]) for p in people]
    openings: dict[tuple[str, str], dict[int, Decimal]] = defaultdict(dict)
    for o in fetch_all(lambda: privileged_for(db).table("payroll_leave_openings").select("id, employee_id, kind_id, year, days").eq("firm_id", firm_id)
                       .eq("client_id", client_id), "id", label="payroll_leave_openings", strict=True):
        openings[(str(o["employee_id"]), str(o["kind_id"]))][int(o["year"])] = Decimal(str(o["days"]))
    worked: dict[str, dict[int, Decimal]] = defaultdict(lambda: defaultdict(Decimal))
    sheets: dict[str, set[str]] = defaultdict(set)
    if ids and any(k["gives"] == "work" for k in kinds):
        for a in fetch_all_in(lambda: privileged_for(db).table("attendance").select("id, employee_id, year, month, days_present").eq("firm_id", firm_id),
                              "employee_id", ids, label="leave.worked"):
            worked[str(a["employee_id"])][int(a["year"])] += Decimal(str(a["days_present"]))
            sheets[str(a["employee_id"])].add(f"{int(a['year']):04d}-{int(a['month']):02d}")
    asked = _requests(db, firm_id, client_id)
    return Record(kinds, people, [r for r in asked if str(r["employee_id"]) in set(ids)], openings, worked, sheets)


def _number(days: Optional[Decimal]) -> Optional[float]:
    return None if days is None else float(days)


def _line(rec: Record, person: dict, year: int, as_on: date) -> list[dict]:
    out = []
    for row in rec.kinds:
        kind = leave.kind_of(row)
        b = rec.balance_of(kind, person, year, as_on=as_on) if kind.is_counted else None
        asked = sum((Decimal(str(r["days"])) for r in rec.requests if r["status"] == "asked" and str(r["kind_id"]) == kind.id
                     and str(r["employee_id"]) == str(person["id"]) and str(r["first_day"])[:4] == str(year)), Decimal(0))
        if not row["is_active"] and not (b and (b.taken or b.left)):
            continue
        why = b.given.why if b else None
        if kind.gives == "work" and b:
            missing = _months_with_no_sheet(rec, person, kind, year, as_on)
            why = " ".join(x for x in (why and why + ".", missing and f"No attendance is saved for {missing}, so those days are not counted.") if x) or None
        out.append({"kind_id": kind.id, "name": kind.name, "is_counted": kind.is_counted, "opening": _number(b.opening) if b else None,
                    "opening_recorded": year in rec.openings.get((str(person["id"]), kind.id), {}), "given": _number(b.given.days) if b else None,
                    "usable": _number(b.given.usable) if b else None, "taken": _number(b.taken) if b else None, "left": _number(b.left) if b else None,
                    "asked": float(asked), "why": why})
    return out


def _months_with_no_sheet(rec: Record, person: dict, kind: leave.Kind, year: int, as_on: date) -> str:
    joined = _day(person.get("joining_date"))
    first = max(kind.from_year * 100 + 1, joined.year * 100 + joined.month if joined else 0, year * 100 + 1)
    last = min(year * 100 + 12, as_on.year * 100 + as_on.month - 1)           # this month's sheet is not due yet
    months = [date(year, m - year * 100, 1) for m in range(first, last + 1)]
    return ", ".join(m.strftime("%B") for m in months if m.strftime("%Y-%m") not in rec.sheets.get(str(person["id"]), set()))


def _shown(r: dict, names: dict[str, str], kinds: dict[str, dict]) -> dict:
    return {"id": r["id"], "employee_id": r["employee_id"], "employee": names.get(str(r["employee_id"]), "An employee"), "kind_id": r["kind_id"],
            "kind": (kinds.get(str(r["kind_id"])) or {}).get("name") or "Leave", "first_day": r["first_day"], "last_day": r["last_day"], "from_midday": r["from_midday"],
            "until_midday": r["until_midday"], "days": float(r["days"]), "unpaid_days": float(r["unpaid_days"]), "reason": r["reason"], "status": r["status"],
            "asked_by_employee": r["asked_by_employee"], "decided_at": r["decided_at"], "decision_note": r["decision_note"],
            "decided_by_colleague": names.get(str(r.get("decided_by_employee_id") or ""))}


def leave_of_a_year(db: Any, firm_id: str, client_id: str, year: int, *, employee_ids: Optional[list[str]] = None) -> dict:
    """Each person's balance of each kind for the year, and every request of it."""
    rec = leave_record(db, firm_id, client_id, employee_ids=employee_ids)
    as_on = min(max(ist_today(), date(year, 1, 1)), date(year, 12, 31))
    names, kinds = {str(p["id"]): str(p.get("name") or "") for p in rec.people}, {str(k["id"]): k for k in rec.kinds}
    return {"year": year, "as_on": as_on.isoformat(),
            "people": [{"employee_id": p["id"], "name": p.get("name"), "reports_to_employee_id": p.get("reports_to_employee_id"),
                        "balances": _line(rec, p, year, as_on)} for p in rec.people],
            "requests": [_shown(r, names, kinds) for r in reversed(rec.requests) if str(r["first_day"])[:4] == str(year)]}


def save_leave_opening(db: Any, *, firm_id: str, client_id: str, employee_id: str, kind_id: str, year: int, days: Optional[Decimal], user_id: Optional[str]) -> dict:
    """What a person brought into a year. An empty answer takes the recorded figure away, and it is unknown (or what the year before carries) again."""
    kind = leave.kind_of(_kind(db, firm_id, client_id, kind_id))
    if not kind.is_counted or year < kind.from_year:
        raise HTTPException(status_code=422, detail=f"No balance of {kind.name} is kept for {year}.")
    svc = service_db_or_503("Saving a leave balance")
    if days is None:
        svc.table("payroll_leave_openings").delete().eq("firm_id", firm_id).eq("client_id", client_id).eq("employee_id", employee_id).eq("kind_id", kind_id).eq("year", year).execute()
        return {"days": None}
    try:
        brought = leave.in_halves(days, "What was brought forward")
    except leave.LeaveError as e:
        raise HTTPException(status_code=422, detail=str(e)) from e
    svc.table("payroll_leave_openings").upsert({"firm_id": firm_id, "client_id": client_id, "employee_id": employee_id, "kind_id": kind_id, "year": year, "days": str(brought),
                                                "updated_by": user_id, "updated_at": _now()}, on_conflict="employee_id,kind_id,year").execute()
    return {"days": float(brought)}


# ── asking and deciding ────────────────────────────────────────────────────

def _days_asked(db: Any, firm_id: str, client_id: str, kind: leave.Kind, asked: dict) -> list[tuple[date, Decimal]]:
    if not kind.half_days and (asked["from_midday"] or asked["until_midday"]):
        raise HTTPException(status_code=422, detail=f"{kind.name} is taken in whole days.")
    try:
        return leave.days_of(asked["first_day"], asked["last_day"], from_midday=asked["from_midday"], until_midday=asked["until_midday"],
                             weekly_off=set(leave_settings(db, firm_id, client_id)["weekly_off"]), holidays=set(leave_holidays(db, firm_id, client_id)),
                             holidays_inside_count=kind.holidays_inside_count)
    except leave.LeaveError as e:
        raise HTTPException(status_code=422, detail=str(e)) from e


def _in_service(person: dict, first: date) -> None:
    joined = _day(person.get("joining_date"))
    if joined and first < joined:
        raise HTTPException(status_code=422, detail=f"{person.get('name')} joined on {day_text(joined)}.")


def _no_other_leave(rec: Record, employee_id: str, asked: dict) -> None:
    a, b = leave.slots(asked["first_day"], asked["last_day"], from_midday=asked["from_midday"], until_midday=asked["until_midday"])
    for r in rec.requests:
        if str(r["employee_id"]) != str(employee_id) or r["status"] not in _LIVE:
            continue
        c, d = leave.slots(date.fromisoformat(str(r["first_day"])), date.fromisoformat(str(r["last_day"])), from_midday=r["from_midday"], until_midday=r["until_midday"])
        if c <= b and a <= d:
            raise HTTPException(status_code=409, detail=f"There is already leave from {day_text(str(r['first_day']))} to {day_text(str(r['last_day']))}, "
                                                        f"{'waiting to be decided' if r['status'] == 'asked' else 'approved'}. Withdraw or cancel it first.")


def _released_months(db: Any, firm_id: str, client_id: str, days: Iterable[date]) -> list[str]:
    months = sorted({d.isoformat()[:7] for d in days})
    runs = (privileged_for(db).table("payroll_runs").select("month, status").eq("firm_id", firm_id).eq("client_id", client_id).in_("month", months).execute().data) or [] if months else []
    return [date.fromisoformat(f"{str(r['month'])[:7]}-01").strftime("%B %Y") for r in runs if r["status"] in PAYROLL_RELEASED]


def _approved_as(db: Any, firm_id: str, client_id: str, rec: Record, person: dict, kind: leave.Kind, days: list[tuple[date, Decimal]],
                 unpaid: Optional[Decimal]) -> tuple[Decimal, list[list]]:
    """The part of a leave that is without pay, and each day as it is approved. Refused where the balance does not cover it and nobody said so."""
    asked, year = leave.total(days), days[0][0].year
    b = rec.balance_of(kind, person, year, as_on=max(ist_today(), days[0][0]))
    left = b.left if b else None
    short = leave.unpaid_needed(kind, asked, left)
    if unpaid is None:
        if short and kind.counts_as != leave.UNPAID:
            raise HTTPException(status_code=409, detail=leave.not_covered(str(person.get("name")), kind, asked, left or Decimal(0), short))
        unpaid = short
    try:
        unpaid = leave.in_halves(unpaid, "The part without pay", asked)
    except leave.LeaveError as e:
        raise HTTPException(status_code=422, detail=str(e)) from e
    if unpaid < short:
        raise HTTPException(status_code=409, detail=leave.not_covered(str(person.get("name")), kind, asked, left or Decimal(0), short))
    by_day = leave.paid_and_unpaid(days, unpaid)
    released = _released_months(db, firm_id, client_id, [d for d, _p, u in by_day if u])
    if released:
        raise HTTPException(status_code=409, detail=f"Payroll for {' and '.join(released)} is finalised, so days without pay cannot be put into it. Reverse the run first, or approve the leave with pay.")
    return unpaid, [[d.isoformat(), float(p), float(u)] for d, p, u in by_day]


def _who(rec: Record) -> dict:
    if not rec.people:
        raise HTTPException(status_code=404, detail="Employee not found")
    return rec.people[0]


def ask_for_leave(db: Any, *, firm_id: str, client_id: str, employee_id: str, kind_id: str, asked: dict, reason: Optional[str], approve: bool = False,
                  unpaid_days: Optional[Decimal] = None, note: Optional[str] = None, user_id: Optional[str] = None) -> dict:
    """One request. `approve` records leave the practice is told was given: it is asked for and approved in one row. `user_id` is None when the employee asks."""
    row = _kind(db, firm_id, client_id, kind_id)
    kind = leave.kind_of(row)
    if not row["is_active"]:
        raise HTTPException(status_code=409, detail=f"{kind.name} is switched off.")
    rec = leave_record(db, firm_id, client_id, employee_ids=[employee_id])
    person = _who(rec)
    _in_service(person, asked["first_day"])
    days = _days_asked(db, firm_id, client_id, kind, asked)
    _no_other_leave(rec, employee_id, asked)
    unpaid, by_day = _approved_as(db, firm_id, client_id, rec, person, kind, days, unpaid_days) if approve else (Decimal(0), [])
    try:
        return (service_db_or_503("Saving a leave").table("payroll_leave_requests").insert({
            "firm_id": firm_id, "client_id": client_id, "employee_id": employee_id, "kind_id": kind_id, "first_day": asked["first_day"].isoformat(),
            "last_day": asked["last_day"].isoformat(), "from_midday": asked["from_midday"], "until_midday": asked["until_midday"], "days": str(leave.total(days)),
            "unpaid_days": str(unpaid), "by_day": by_day, "reason": (reason or "").strip() or None, "status": "approved" if approve else "asked", "asked_by_employee": user_id is None,
            "decided_by": user_id if approve else None, "decided_at": _now() if approve else None, "decision_note": (note or "").strip() or None, "updated_by": user_id}).execute().data or [{}])[0]
    except Exception as e:
        # The database refuses a leave that overlaps another live one, for the two that were asked for at the same instant.
        if "LEAVE_OVERLAPS" in str(e):
            raise HTTPException(status_code=409, detail="There is already leave on some of these days.") from e
        raise


def leave_request(db: Any, firm_id: str, client_id: str, request_id: str) -> dict:
    found = (privileged_for(db).table("payroll_leave_requests").select("id, employee_id, kind_id, first_day, last_day, from_midday, until_midday, days, unpaid_days, by_day, status, "
             "decided_by, decided_by_employee_id, decided_at, decision_note, updated_by").eq("id", request_id).eq("firm_id", firm_id).eq("client_id", client_id).limit(1).execute().data) or []
    if not found:
        raise HTTPException(status_code=404, detail="That leave was not found.")
    return found[0]


def _move_leave(row: dict, to: str, *, firm_id: str, client_id: str, **changed: Any) -> dict:
    """Write a decision onto a row still standing as it was read. Whoever is second is told."""
    now = {**row, **changed}
    moved = (service_db_or_503("Deciding a leave").table("payroll_leave_requests").update({
        "status": to, "days": _text(now["days"]), "unpaid_days": _text(now["unpaid_days"]), "by_day": now["by_day"], "decided_by": now.get("decided_by"),
        "decided_by_employee_id": now.get("decided_by_employee_id"), "decided_at": now.get("decided_at"), "decision_note": now.get("decision_note"),
        "updated_by": now.get("updated_by"), "updated_at": _now(),
    }).eq("id", row["id"]).eq("firm_id", firm_id).eq("client_id", client_id).eq("status", row["status"]).execute().data) or []
    if not moved:
        raise HTTPException(status_code=409, detail="This leave has just been decided by somebody else. Read it again.")
    return moved[0]


def decide_leave(db: Any, *, firm_id: str, client_id: str, request_id: str, approve: bool, unpaid_days: Optional[Decimal], note: Optional[str], user_id: Optional[str] = None,
                 by_employee_id: Optional[str] = None) -> dict:
    row = leave_request(db, firm_id, client_id, request_id)
    if row["status"] != "asked":
        raise HTTPException(status_code=409, detail="This leave has already been decided or withdrawn.")
    change: dict[str, Any] = {"decided_by": user_id, "decided_by_employee_id": by_employee_id, "decided_at": _now(), "decision_note": (note or "").strip() or None,
                              "updated_by": user_id}
    if approve:
        kind = leave.kind_of(_kind(db, firm_id, client_id, str(row["kind_id"])))
        rec = leave_record(db, firm_id, client_id, employee_ids=[str(row["employee_id"])])
        asked = {"first_day": date.fromisoformat(str(row["first_day"])), "last_day": date.fromisoformat(str(row["last_day"])), "from_midday": row["from_midday"],
                 "until_midday": row["until_midday"]}
        days = _days_asked(db, firm_id, client_id, kind, asked)
        unpaid, by_day = _approved_as(db, firm_id, client_id, rec, _who(rec), kind, days, unpaid_days)
        change.update(days=leave.total(days), unpaid_days=unpaid, by_day=by_day)
    return _move_leave(row, "approved" if approve else "refused", firm_id=firm_id, client_id=client_id, **change)


def withdraw_leave(db: Any, *, firm_id: str, client_id: str, request_id: str, employee_id: str) -> dict:
    """The person who asked takes it back, while nobody has decided it."""
    row = leave_request(db, firm_id, client_id, request_id)
    if str(row["employee_id"]) != str(employee_id):
        raise HTTPException(status_code=404, detail="That leave was not found.")
    if row["status"] != "asked":
        raise HTTPException(status_code=409, detail="This leave has been decided. Ask whoever decides your leave to cancel it.")
    return _move_leave(row, "withdrawn", firm_id=firm_id, client_id=client_id)


def cancel_leave(db: Any, *, firm_id: str, client_id: str, request_id: str, note: Optional[str], user_id: Optional[str]) -> dict:
    """An approved leave that was not taken, or that was recorded wrongly. Its days go back to the balance."""
    row = leave_request(db, firm_id, client_id, request_id)
    if row["status"] != "approved":
        raise HTTPException(status_code=409, detail="Only an approved leave is cancelled.")
    released = _released_months(db, firm_id, client_id, [date.fromisoformat(d[0]) for d in row["by_day"] if d[2]])
    if released:
        raise HTTPException(status_code=409, detail=f"Payroll for {' and '.join(released)} is finalised with these days taken off the pay. Reverse the run first.")
    return _move_leave(row, "cancelled", firm_id=firm_id, client_id=client_id, decided_by=user_id, decided_at=_now(), decision_note=(note or "").strip() or None, updated_by=user_id)


# ── who decides ────────────────────────────────────────────────────────────

def save_reports_to(db: Any, *, firm_id: str, client_id: str, employee_id: str, reports_to: Optional[str]) -> dict:
    """The colleague who decides this person's leave in the employee portal. A circle is refused: two people would decide each other's."""
    if reports_to:
        above = {str(p["id"]): str(p.get("reports_to_employee_id") or "") for p in _people(db, firm_id, client_id)}
        if reports_to not in above:
            raise HTTPException(status_code=404, detail="Employee not found")
        seen, at = {employee_id}, reports_to
        while at:
            if at in seen:
                raise HTTPException(status_code=422, detail="These two would decide each other's leave. Choose somebody else.")
            seen.add(at)
            at = above.get(at, "")
    service_db_or_503("Saving who decides").table("payroll_employees").update({"reports_to_employee_id": reports_to or None}).eq("id", employee_id).eq("firm_id", firm_id).eq(
        "client_id", client_id).execute()
    return {"reports_to_employee_id": reports_to or None}


def team_of(db: Any, firm_id: str, client_id: str, employee_id: str) -> list[str]:
    """The people on the roll whose leave this employee decides."""
    return [str(p["id"]) for p in _people(db, firm_id, client_id) if str(p.get("reports_to_employee_id") or "") == str(employee_id)]


# ── the attendance sheet and leaving ───────────────────────────────────────

def _month_by_how_it_counts(rec: Record, month: str) -> dict[str, dict[str, Decimal]]:
    counts = {str(k["id"]): str(k["counts_as"]) for k in rec.kinds}
    out: dict[str, dict[str, Decimal]] = defaultdict(lambda: defaultdict(Decimal))
    for r in rec.requests:
        if r["status"] != "approved":
            continue
        for day, paid, unpaid in r["by_day"]:
            if str(day)[:7] == month:
                if paid:
                    out[str(r["employee_id"])][counts[str(r["kind_id"])]] += Decimal(str(paid))
                if unpaid:
                    out[str(r["employee_id"])][leave.UNPAID] += Decimal(str(unpaid))
    return out


def attendance_from_leave(db: Any, firm_id: str, client_id: str, month: str) -> dict:
    """The month's sheet as the calendar and the approved leave give it, for the CA to check and save. Nothing is written here."""
    rec, settings = leave_record(db, firm_id, client_id), leave_settings(db, firm_id, client_id)
    off, holidays = set(settings["weekly_off"]), set(leave_holidays(db, firm_id, client_id))
    working = leave.working_days(month, weekly_off=off, holidays=holidays, fixed=settings["month_days"])
    by_person = _month_by_how_it_counts(rec, month)
    year, number = int(month[:4]), int(month[5:])
    ids = [str(p["id"]) for p in rec.people]
    entered = {str(a["employee_id"]): a for a in fetch_all_in(
        lambda: privileged_for(db).table("attendance").select("id, employee_id, casual_leaves, sick_leaves, earned_leaves, other_leaves, lop_days").eq("firm_id", firm_id)
        .eq("year", year).eq("month", number), "employee_id", ids, label="leave.sheets")} if ids else {}
    lines, differences = [], []
    for p in rec.people:
        who = str(p["id"])
        line = leave.sheet_line(who, month, working=working, joined=_day(p.get("joining_date")), leave=by_person.get(who, {}))
        lines.append({"employee_id": who, "name": p.get("name"), "entered": who in entered, "days": line.days, "why": line.why})
        said = leave.differs_from_the_sheet(entered[who], by_person.get(who, {})) if who in entered else None
        if said:
            differences.append(f"{p.get('name')}: {said}.")
    return {"month": month, "working_days": working, "holidays": sorted(d.isoformat() for d in holidays if d.isoformat()[:7] == month), "lines": lines, "differences": differences,
            "waiting": sum(1 for r in rec.requests if r["status"] == "asked" and str(r["first_day"])[:7] <= month <= str(r["last_day"])[:7])}


def leave_owed_on_leaving(db: Any, firm_id: str, client_id: str, employee_id: str, left_on: date) -> list[dict]:
    """The days of each kind that is paid on leaving. Section 32(1)(vi) pays what the days worked have earned "even if such worker has not worked for the required
    period", so the days needed first are not asked here."""
    rec = leave_record(db, firm_id, client_id, employee_ids=[employee_id])
    person = _who(rec)
    out = []
    for row in rec.kinds:
        kind = leave.kind_of(row)
        if not (kind.is_counted and kind.paid_on_leaving):
            continue
        b = rec.balance_of(kind, person, left_on.year, as_on=left_on, left=left_on)
        if b is None:
            continue
        owed = None if b.opening is None else max(Decimal(0), b.opening + b.given.days - b.taken)
        missing = _months_with_no_sheet(rec, person, kind, left_on.year, left_on + timedelta(days=1)) if kind.gives == "work" else ""
        out.append({"kind": kind.name, "days": _number(owed), "why": "What was brought forward has not been recorded." if owed is None
                    else f"No attendance is saved for {missing}, so those days are not counted." if missing else None})
    return out

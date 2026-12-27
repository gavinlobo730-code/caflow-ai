"""A member's week of time is sent, approved and then kept as it is (POST-B-325; the rules are `domain/practice/timesheet`, the table is migration 924).

Every read and write of `timesheet_weeks` is on the server's own client, naming the firm: nobody signed in holds a privilege on it. A route has asked the
caller's permission first; whose week it is and whether they reach the clients in it is asked here.
"""
from __future__ import annotations

import logging
from datetime import date, datetime, timezone
from typing import Any, Mapping, Optional

from fastapi import HTTPException

from core import db_provider
from core.authz import effective_client_ids
from core.db_paging import fetch_all
from core.ist_clock import ist_date_of, ist_day_window, ist_today
from domain.day_text import day_text
from domain.practice import timesheet as rules
from repositories.notifications_repository import notifications_repo
from repositories.time_tracking_repository import time_tracking_repo
from repositories.user_repository import user_repo
from services import named_row_ownership
from services.audit_service import log_event

_logger = logging.getLogger("caflow.timesheets")

#: The most weeks waiting for approval that the approver's list names. Beyond it the list says it stopped.
WAITING_LIMIT = 200
CHANGED = "This week changed after you opened it. Open it again and decide on what it holds now."


def _db():
    return db_provider.privileged_for(db_provider.request_db_or_503("Timesheets are kept in the database, and this server is not connected to one."))


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _is_partner(user: Mapping[str, Any]) -> bool:
    return user.get("role") == "Partner"


def _row(db, firm_id: str, user_id: str, week_start: date) -> Optional[dict]:
    # `rows_of`: a member id that is not an id at all has no week, as one of another firm's has none.
    rows = named_row_ownership.rows_of(
        db.table("timesheet_weeks").select("id, user_id, week_start, status, submitted_at, decided_at, decided_by, note, minutes, billable_minutes, updated_at")
        .eq("firm_id", firm_id).eq("user_id", user_id).eq("week_start", week_start.isoformat()).limit(1))
    return rows[0] if rows else None


def _names(firm_id: str) -> dict[str, dict]:
    """Everybody, somebody since removed from the team included: their weeks and their decisions keep their name (POST-A-924)."""
    return {str(u["id"]): u for u in user_repo.find_all(firm_id=firm_id, include_removed=True) if u.get("id")}


def _name(people: Mapping[str, dict], user_id: Optional[str]) -> Optional[str]:
    person = people.get(str(user_id)) if user_id else None
    return (person.get("full_name") or person.get("email")) if person else None


# ── is this day's time kept? ─────────────────────────────────────────────────────────────────────────────────────────────────────────────────
def assert_time_may_change(user: Mapping[str, Any], member_id: Optional[str], *stamps: Optional[str]) -> None:
    """409 when any of these moments lies in a week of the member's that is sent or approved. The database's trigger holds the same; this says it first, in
    words for whoever is asking. No database (local development) holds no week."""
    db = db_provider.request_db_or_none()
    days = {ist_date_of(s) for s in stamps if s}
    days.discard(None)
    if db is None or not days or not member_id:
        return
    starts = sorted({rules.week_of(d).isoformat() for d in days if d})
    rows = (db_provider.privileged_for(db).table("timesheet_weeks").select("status").eq("firm_id", user["firm_id"]).eq("user_id", member_id)
            .in_("week_start", starts).execute().data) or []
    for row in rows:
        words = rules.kept_sentence(row.get("status"), own=str(member_id) == str(user.get("id")))
        if words:
            raise HTTPException(status_code=409, detail=words)


# ── the member's own week ────────────────────────────────────────────────────────────────────────────────────────────────────────────────────
def my_week(user: Mapping[str, Any], day: Optional[date]) -> dict:
    """The caller's own week holding `day` (India's today when none is given): its seven days, its totals and where it stands."""
    today = ist_today()
    start = rules.week_of(day or today)
    row = _row(_db(), user["firm_id"], user["id"], start)
    return _week_answer(user, user["id"], start, row, today, own=True)


def _entries(firm_id: str, user_id: str, start: date) -> list[dict]:
    """One member's entries of one week: what a person records in seven days. On the server's own client, because it is the member's own time on every
    client, one they are no longer assigned to included, and what is answered from it is minutes a day and never whose."""
    db = _db()
    first, end = ist_day_window(start.isoformat(), rules.last_day(start).isoformat())
    return fetch_all(lambda: (db.table("time_entries").select("id, user_id, client_id, started_at, ended_at, duration_minutes, is_billable, billable_rate_paise, hourly_rate_paise")
                              .eq("firm_id", firm_id).eq("user_id", user_id).gte("started_at", first).lt("started_at", end)), "id", label="timesheets.entries")


def _week_answer(user: Mapping[str, Any], member_id: str, start: date, row: Optional[dict], today: date, *, own: bool) -> dict:
    entries = _entries(user["firm_id"], member_id, start)
    total = rules.totals(entries, start, rules.last_day(start)).get(str(member_id)) or {}
    status = (row or {}).get("status") or rules.OPEN
    people = _names(user["firm_id"]) if (row or {}).get("decided_by") else {}
    problem = rules.submit_problem(start, today, status, int(total.get("running") or 0)) if own else None
    return {
        "week_start": start.isoformat(), "week_end": rules.last_day(start).isoformat(), "user_id": member_id,
        "status": status, "status_words": rules.WORDS[status], "kept": status in rules.KEPT,
        "submitted_at": (row or {}).get("submitted_at"), "decided_at": (row or {}).get("decided_at"),
        "decided_by_name": _name(people, (row or {}).get("decided_by")), "note": (row or {}).get("note"),
        "minutes": int(total.get("minutes") or 0), "billable_minutes": int(total.get("billable_minutes") or 0),
        "entries": int(total.get("entries") or 0), "running": int(total.get("running") or 0), "unpriced": int(total.get("unpriced") or 0),
        "days": rules.days(entries, start),
        "can_submit": own and problem is None, "why_not": problem, "can_take_back": own and status == rules.SUBMITTED,
    }


def submit(user: Mapping[str, Any], start: date) -> dict:
    """Send the caller's own week in."""
    db, today = _db(), ist_today()
    row = _row(db, user["firm_id"], user["id"], start)
    total = rules.totals(_entries(user["firm_id"], user["id"], start), start, rules.last_day(start)).get(str(user["id"])) or {}
    problem = rules.submit_problem(start, today, (row or {}).get("status"), int(total.get("running") or 0))
    if problem:
        raise HTTPException(status_code=409, detail=problem)
    stamp = _now()
    if row:
        # What an earlier approver said and counted goes: this is the week as it stands now.
        done = (db_provider.privileged_for(db).table("timesheet_weeks")
                .update({"status": rules.SUBMITTED, "submitted_at": stamp, "decided_at": None, "decided_by": None, "note": None, "minutes": None,
                         "billable_minutes": None, "updated_at": stamp})
                .eq("id", row["id"]).eq("firm_id", user["firm_id"]).in_("status", [rules.OPEN, rules.RETURNED]).execute().data) or []
    else:
        done = db_provider.privileged_for(db).table("timesheet_weeks").insert({
            "firm_id": user["firm_id"], "user_id": user["id"], "week_start": start.isoformat(), "status": rules.SUBMITTED, "submitted_at": stamp,
            "updated_at": stamp}).execute().data or []
    if not done:
        raise HTTPException(status_code=409, detail=CHANGED)
    _log(user, done[0], "submit", row, {"status": rules.SUBMITTED})
    return _week_answer(user, user["id"], start, done[0], today, own=True)


def take_back(user: Mapping[str, Any], start: date) -> dict:
    """Take the caller's own waiting week back, so its time can be changed again. An approved week is the approver's to send back."""
    db = _db()
    row = _row(db, user["firm_id"], user["id"], start)
    if (row or {}).get("status") != rules.SUBMITTED:
        raise HTTPException(status_code=409, detail=("This week is approved. Ask for it to be sent back." if (row or {}).get("status") == rules.APPROVED
                                                     else "This week is not waiting for approval."))
    assert row is not None
    done = (db_provider.privileged_for(db).table("timesheet_weeks").update({"status": rules.OPEN, "submitted_at": None, "note": None, "updated_at": _now()})
            .eq("id", row["id"]).eq("firm_id", user["firm_id"]).eq("status", rules.SUBMITTED).execute().data) or []
    if not done:
        raise HTTPException(status_code=409, detail=CHANGED)
    _log(user, done[0], "take_back", row, {"status": rules.OPEN})
    return _week_answer(user, user["id"], start, done[0], ist_today(), own=True)


# ── the approver's list ──────────────────────────────────────────────────────────────────────────────────────────────────────────────────────
def _totals(db, firm_id: str, start: date) -> dict[str, dict]:
    """Every member's finished time of one week, one row a member, summed by the database. The twin runs where the database is a test double."""
    first, end = ist_day_window(start.isoformat(), rules.last_day(start).isoformat())
    if db_provider.service_db_or_none() is not None:
        rows = db.rpc("timesheet_week_totals", {"p_firm": firm_id, "p_from": first, "p_to": end}).execute().data or []
        return {str(r["user_id"]): {**r, "client_ids": [str(c) for c in (r.get("client_ids") or [])]} for r in rows}
    return rules.totals(time_tracking_repo.find_all(firm_id=firm_id, date_from=start.isoformat(), date_to=rules.last_day(start).isoformat()), start, rules.last_day(start))


def _reaches_all(user: Mapping[str, Any], total: Mapping[str, Any]) -> bool:
    allowed = effective_client_ids(dict(user))
    return allowed is None or set(total.get("client_ids") or []) <= {str(c) for c in allowed}


def team_week(user: Mapping[str, Any], day: Optional[date]) -> dict:
    """Every active member's week holding `day`: where it stands and what it holds, those waiting first. A member who recorded time and has since left is
    listed too: their week still wants a decision."""
    db, firm_id, today = _db(), user["firm_id"], ist_today()
    start = rules.week_of(day or today)
    people = _names(firm_id)
    rows = {str(r["user_id"]): r for r in fetch_all(
        lambda: (db.table("timesheet_weeks").select("id, user_id, week_start, status, submitted_at, decided_at, decided_by, note, minutes, billable_minutes")
                 .eq("firm_id", firm_id).eq("week_start", start.isoformat())), "id", label="timesheets.week")}
    totals = _totals(db, firm_id, start)
    members = {i for i, p in people.items() if p.get("is_active") is not False and p.get("role") != "Client"} | {i for i in totals if i in people} | set(rows)
    out = []
    for member in members:
        row, total = rows.get(member) or {}, totals.get(member) or {}
        status = row.get("status") or rules.OPEN
        own = member == str(user.get("id"))
        reach = _reaches_all(user, total)
        asks = {"own": own, "is_partner": _is_partner(user), "reaches_every_client": reach}
        cannot_approve = rules.decision_problem("approve", status, None, **asks)
        cannot_return = rules.decision_problem("return", status, "a reason", **asks)
        out.append({
            "user_id": member, "name": _name(people, member) or "A former member", "own": own,
            "status": status, "status_words": rules.WORDS[status],
            "submitted_at": row.get("submitted_at"), "decided_at": row.get("decided_at"), "decided_by_name": _name(people, row.get("decided_by")),
            "note": row.get("note"),
            # Time on a client this person is not assigned to is a fact about that client; they are told there is some and not how much there is.
            "minutes": int(total.get("minutes") or 0) if reach else None, "billable_minutes": int(total.get("billable_minutes") or 0) if reach else None,
            "entries": int(total.get("entries") or 0) if reach else None, "unpriced": int(total.get("unpriced") or 0) if reach else None,
            "running": int(total.get("running") or 0),
            "can_approve": cannot_approve is None, "can_send_back": cannot_return is None,
            "why_not": cannot_approve if status == rules.SUBMITTED else None,
        })
    order = {rules.SUBMITTED: 0, rules.RETURNED: 1, rules.OPEN: 2, rules.APPROVED: 3}
    out.sort(key=lambda r: (order[r["status"]], str(r["name"]).lower(), r["user_id"]))
    waiting = (db.table("timesheet_weeks").select("week_start").eq("firm_id", firm_id).eq("status", rules.SUBMITTED)
               .order("week_start").order("id").limit(WAITING_LIMIT + 1).execute().data) or []
    counts: dict[str, int] = {}
    for w in waiting[:WAITING_LIMIT]:
        counts[str(w["week_start"])] = counts.get(str(w["week_start"]), 0) + 1
    return {"week_start": start.isoformat(), "week_end": rules.last_day(start).isoformat(), "is_this_week": start == rules.week_of(today), "members": out,
            "waiting": [{"week_start": k, "count": v} for k, v in sorted(counts.items())], "waiting_more": len(waiting) > WAITING_LIMIT}


def decide(user: Mapping[str, Any], member_id: str, start: date, decision: str, note: Optional[str], submitted_at: Optional[str]) -> dict:
    """Approve a member's week or send it back. `submitted_at` is the week the approver was looking at: one taken back and sent again since is another week."""
    db, firm_id = _db(), user["firm_id"]
    problem = rules.not_a_week(start)
    if problem:
        raise HTTPException(status_code=422, detail=problem)
    row = _row(db, firm_id, member_id, start)
    if not row:
        # The same words for a member of another firm and for a week nobody sent.
        raise HTTPException(status_code=404, detail="No week of theirs has been sent for approval on that date.")
    total = _totals(db, firm_id, start).get(str(member_id)) or {}
    problem = rules.decision_problem(decision, row.get("status"), note, own=str(member_id) == str(user.get("id")), is_partner=_is_partner(user),
                                     reaches_every_client=_reaches_all(user, total))
    if problem:
        raise HTTPException(status_code=409, detail=problem)
    if not submitted_at or ist_stamp(submitted_at) != ist_stamp(row.get("submitted_at")):
        raise HTTPException(status_code=409, detail=CHANGED)
    stamp, approve = _now(), decision == "approve"
    status, words = (rules.APPROVED, None) if approve else (rules.RETURNED, (note or "").strip())
    done = (db_provider.privileged_for(db).table("timesheet_weeks").update({
        "status": status, "note": words, "decided_at": stamp, "decided_by": user.get("id"), "updated_at": stamp,
        "minutes": int(total.get("minutes") or 0) if approve else None, "billable_minutes": int(total.get("billable_minutes") or 0) if approve else None})
            .eq("id", row["id"]).eq("firm_id", firm_id).eq("status", row["status"]).eq("submitted_at", row["submitted_at"]).execute().data) or []
    if not done:
        raise HTTPException(status_code=409, detail=CHANGED)
    _log(user, done[0], decision, row, done[0])
    _tell(user, member_id, start, decision, words)
    return {"user_id": member_id, "week_start": start.isoformat(), "status": status, "status_words": rules.WORDS[status]}


def ist_stamp(value: Any) -> Optional[datetime]:
    """One instant however it was spelled ("Z" or "+00:00"), so a stamp that made the round trip through the browser compares equal."""
    if not value:
        return None
    try:
        return datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        # Not an instant at all, so it is no week anybody opened: the caller answers that the week changed.
        return None


def _log(user: Mapping[str, Any], row: Mapping[str, Any], action: str, before: Optional[Mapping[str, Any]], after: Mapping[str, Any]) -> None:
    log_event(user["firm_id"], "timesheet_week", str(row.get("id")), action, actor_id=user.get("auth_user_id"), actor_email=user.get("email"),
              old_data={"status": before.get("status")} if before else None,
              new_data={k: after[k] for k in ("status", "note", "minutes", "billable_minutes") if after.get(k) is not None})


def _tell(user: Mapping[str, Any], member_id: str, start: date, decision: str, note: Optional[str]) -> None:
    """Tell the member what was decided. A bell that does not ring never undoes the decision. A Partner is not told of their own."""
    if str(member_id) == str(user.get("id")):
        return
    week = f"{day_text(start)} to {day_text(rules.last_day(start))}"
    who = user.get("full_name") or user.get("email") or "Your approver"
    try:
        notifications_repo.create({
            "firm_id": user["firm_id"], "user_id": member_id, "type": "timesheet", "severity": "low" if decision == "approve" else "medium",
            "title": "Your timesheet is approved" if decision == "approve" else "Your timesheet was sent back",
            "body": f"{who} approved your week {week}." if decision == "approve" else f"{who} sent back your week {week}: {note}",
            "action_url": f"/time?tab=week&week={start.isoformat()}", "metadata": {"entity_type": "timesheet_week", "week_start": start.isoformat()},
            "is_read": False, "is_archived": False,
        }, db=db_provider.service_db_or_none())
    except Exception:                                                                                       # noqa: BLE001 - said above
        _logger.warning("could not tell member %s about their week %s", member_id, start, exc_info=True)

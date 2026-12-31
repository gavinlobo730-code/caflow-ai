"""A schedule is listed, made, switched on or off and deleted through the API, and judged by the same rules the daily run and the Send
use (PRE-B-002, the sender's last part).

WHAT WAS WRONG
    The schedule rows (`scheduled_reports`) were written by the browser straight into the table under migration 261's role-aware
    policies. Nothing judged what was written: the report, the client and the recipients were whatever the screen sent, the recipient
    list was a stored array that row security cannot read inside, and a schedule switched on was never asked whether it could run. The
    preparing job and the Send each asked the rule later, so a bad row was refused a day or a month after it was saved, by which time
    the person who saved it had been told "Schedule created".

WHAT THIS MODULE DOES
    * `list_schedules` reads the firm's schedules the caller reaches (a schedule with no client is a firm row, as row security has
      always admitted it), with the client's name and, where the daily run will not prepare it, the rule's own sentence saying why.
    * `create_schedule` asks, in order: the client (`report_schedule.client_problem`), the schedule (`schedule_problems`, the create
      door's form) and the recipients (`resolve_recipients`, against the firm's active staff, the client's active portal contacts and
      the client's own email as they are now). Any problem refuses the whole schedule and names what to correct; nothing is written.
      The stored list is the normalised addresses the rule accepted, never the text as typed.
    * `set_active` switches a schedule off whatever it holds, and switches one ON only when the rule would prepare it: a schedule for
      a report the server makes no document of, with no client, or for a client that is archived or the practice's own, stays off and
      says why. Switching on moves `counting_since` to now (migration 791's trigger), so the slots from before are neither owed nor
      written down as missed.
    * `delete_schedule` deletes a schedule that has prepared nothing. One that has prepared a report is kept with what it prepared
      (migration 791: the run's key to its schedule does not cascade), and the refusal says to switch it off instead.

WHO, AND WHAT IS RECORDED
    The routes ask `report:write` (a Manager and above, migration 261's tier for this table) and whether the caller reaches the
    schedule's client; a schedule of a client they do not reach is answered with the words of one that does not exist. Writes go
    through the privileged client labelled with the person (`core.db_provider.privileged_for`), so the table's own audit trigger
    records them as that person, before and after.

WHAT IT DOES NOT DO
    It mails nothing and prepares nothing. It does not edit a schedule's report, client, frequency, day or recipients: a schedule is
    made, switched or deleted, as the screen has always offered.
"""
from __future__ import annotations

import logging
from typing import Any, Iterable, Mapping, Optional
from uuid import uuid4

from core.authz import within_client_scope
from core.db_paging import fetch_all
from domain.reporting import report_schedule as rs

logger = logging.getLogger("caflow.scheduled_report_schedules")

#: Every column the screen or a check reads, spelt out so the column check can read it.
SCHEDULE_COLUMNS = "id, client_id, report_type, frequency, recipients, day_of_month, is_active, created_at, counting_since"
_CLIENT_COLUMNS = "id, client_name, legal_name, " + ", ".join(rs.CLIENT_FIELDS)

NOT_FOUND = "Schedule not found."

#: Said when a schedule that has prepared a report is deleted. The screen holds no words of its own for it.
KEPT_WITH_ITS_REPORTS = ("This schedule has prepared reports, and it is kept so that they keep their schedule. Switch it off "
                         "instead: it then prepares nothing more.")


class ScheduleRefused(Exception):
    """A schedule action that is refused, with the HTTP status and the sentence the screen shows."""

    def __init__(self, status_code: int, sentence: str):
        super().__init__(sentence)
        self.status_code = status_code
        self.sentence = sentence


# ── reading ──────────────────────────────────────────────────────────────────────────────────────────────────────────

def _clients(db, firm_id: str, client_ids: Iterable[str]) -> dict[str, dict]:
    ids = sorted({str(c) for c in client_ids if c})
    if not ids:
        return {}
    rows = fetch_all(lambda: db.table("clients").select(_CLIENT_COLUMNS).eq("firm_id", firm_id).in_("id", ids),
                     label="scheduled_report_schedule_clients")
    return {str(r["id"]): r for r in rows}


def problem_of(row: Mapping, client: Optional[Mapping]) -> Optional[rs.Problem]:
    """Why the daily run will not prepare this schedule, apart from its switch, or None. The schedule's own problem comes first
    (it is what the run asks first); a schedule with a client is then asked about the client."""
    problem = rs.schedule_problem(row, check_active=False)
    if problem is not None or not row.get("client_id"):
        return problem
    return rs.client_problem(client)


def _view(row: Mapping, clients: Mapping[str, Mapping]) -> dict:
    client = clients.get(str(row.get("client_id"))) if row.get("client_id") else None
    kind = rs.kind_of(row.get("report_type"))
    problem = problem_of(row, client)
    return {
        "id": row.get("id"), "client_id": row.get("client_id"),
        "client_name": (client.get("client_name") or client.get("legal_name")) if client else None,
        "report_type": row.get("report_type"), "report_label": kind.label if kind else row.get("report_type"),
        "frequency": row.get("frequency"), "day_of_month": row.get("day_of_month"),
        "recipients": list(row.get("recipients") or []), "is_active": row.get("is_active") is True,
        "created_at": row.get("created_at"),
        "problem": problem.sentence if problem else None, "problem_code": problem.code if problem else None,
    }


def list_schedules(db, firm_id: str, *, allowed_client_ids: Optional[set[str]]) -> dict:
    """The firm's schedules the caller reaches, newest first, every one of them (a schedule past a cut could not be switched off)."""
    rows = fetch_all(lambda: db.table("scheduled_reports").select(SCHEDULE_COLUMNS).eq("firm_id", firm_id),
                     label="scheduled_reports_list")
    # `None` is every client of the firm; a schedule with no client is a firm row, as row security has always admitted it.
    rows = within_client_scope(rows, allowed_client_ids)
    rows.sort(key=lambda r: str(r.get("id")))
    rows.sort(key=lambda r: str(r.get("created_at") or ""), reverse=True)
    clients = _clients(db, firm_id, (r.get("client_id") for r in rows))
    return {"schedules": [_view(r, clients) for r in rows]}


def get_schedule(db, firm_id: str, schedule_id: str) -> dict:
    """One schedule of the firm, as stored, or `ScheduleRefused(404)`. The route asks whether the caller reaches its client."""
    rows = (db.table("scheduled_reports").select(SCHEDULE_COLUMNS).eq("firm_id", firm_id).eq("id", schedule_id).limit(1)
            .execute().data) or []
    if not rows:
        raise ScheduleRefused(404, NOT_FOUND)
    return rows[0]


def _client(db, firm_id: str, client_id: str) -> Optional[dict]:
    return _clients(db, firm_id, [client_id]).get(str(client_id))


# ── writing ──────────────────────────────────────────────────────────────────────────────────────────────────────────

def create_schedule(db, write_db, firm_id: str, *, client_id: str, report_type: Any, frequency: Any, day_of_month: Any,
                    recipients: Optional[list]) -> dict:
    """Make a schedule, switched on, after the client, the schedule and the recipients have each been judged. Any problem refuses
    the whole schedule (422, or 404 for a client the firm does not hold) and writes nothing. `db` reads, `write_db` writes."""
    from services.scheduled_report_send_service import people_for

    client = _client(db, firm_id, client_id)
    client_problem = rs.client_problem(client)
    if client_problem is not None:
        raise ScheduleRefused(404 if client_problem.code == "client_missing" else 422, client_problem.sentence)
    row = {"client_id": client_id, "report_type": report_type, "frequency": frequency, "day_of_month": day_of_month}
    problems = rs.schedule_problems(row, check_active=False)
    if problems:
        raise ScheduleRefused(422, " ".join(p.sentence for p in problems))
    staff, contacts, client_email = people_for(db, firm_id, client_id)
    judged = rs.resolve_recipients(recipients, staff=staff, contacts=contacts, client_email=client_email)
    if judged.problems:
        raise ScheduleRefused(422, " ".join(p.sentence for p in judged.problems))

    stored = {"id": str(uuid4()), "firm_id": firm_id, **row, "recipients": [r.address for r in judged.accepted],
              "is_active": True}
    written = (write_db.table("scheduled_reports").insert(stored).execute().data) or [stored]
    return _view({**stored, **written[0]}, {str(client_id): client or {}})


def set_active(db, write_db, firm_id: str, schedule: Mapping, *, on: bool) -> dict:
    """Switch a schedule on or off. Off is always allowed; on only where the daily run would prepare it, else 409 with the reason."""
    client = _client(db, firm_id, schedule["client_id"]) if schedule.get("client_id") else None
    if on:
        problem = problem_of(schedule, client)
        if problem is not None:
            raise ScheduleRefused(409, f"This schedule cannot be switched on. {problem.sentence}")
    rows = (write_db.table("scheduled_reports").update({"is_active": on})
            .eq("firm_id", firm_id).eq("id", str(schedule["id"])).execute().data) or []
    if not rows:
        raise ScheduleRefused(404, NOT_FOUND)
    clients = {str(schedule["client_id"]): client} if client else {}
    return _view({**schedule, **rows[0]}, clients)


def _has_runs(db, firm_id: str, schedule_id: str) -> bool:
    rows = (db.table("scheduled_report_runs").select("id").eq("firm_id", firm_id).eq("schedule_id", schedule_id).limit(1)
            .execute().data) or []
    return bool(rows)


def delete_schedule(db, write_db, firm_id: str, schedule: Mapping) -> dict:
    """Delete a schedule that has prepared nothing. One that has is kept (409, `KEPT_WITH_ITS_REPORTS`), and so is one a run was
    written for between the check and the delete: the database refuses that delete by its key, and the refusal says the same."""
    schedule_id = str(schedule["id"])
    if _has_runs(db, firm_id, schedule_id):
        raise ScheduleRefused(409, KEPT_WITH_ITS_REPORTS)
    try:
        rows = (write_db.table("scheduled_reports").delete().eq("firm_id", firm_id).eq("id", schedule_id).execute().data) or []
    except Exception as e:                                       # noqa: BLE001 - only the key's refusal is answered in words
        if "23503" in str(e) or "foreign key" in str(e).lower():
            raise ScheduleRefused(409, KEPT_WITH_ITS_REPORTS) from None
        raise
    if not rows:
        raise ScheduleRefused(404, NOT_FOUND)
    return {"id": schedule_id, "deleted": True}

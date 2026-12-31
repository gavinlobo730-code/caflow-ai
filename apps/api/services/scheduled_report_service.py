"""Prepares the scheduled reports that have fallen due, and keeps each one until a person sends it (PRE-B-002, the sender's second part).

WHAT THE OWNER DECIDED
    On 9 October and 30 November 2026: on the planned day the report is prepared as PDF and Excel into a ready-to-send list, a CA
    checks it and presses Send, and it goes from the practice's own mail. Nothing is mailed without that press. This module is the
    PREPARING half, which the daily run calls for every firm (`jobs/scheduled_reports_job.py`). Sending is a route a person calls and
    is not here; nothing in this module mails anybody.

WHAT ONE RUN DOES, FOR ONE FIRM
    * It reads the firm's schedules that are switched on, their clients and the periods already recorded, and asks the ONE rule
      (`domain/reporting/report_schedule.plan_for`) what each schedule owes today. A schedule the rule blocks (no client, a report
      the server makes no document of, a day that does not occur in every month) is counted with its reason and nothing is written:
      the list screen asks the same rule and shows the reason.
    * A client that is the practice's own record, deleted or archived is not run (`client_problem`), and is counted the same way.
    * Older slots that fell due with nothing prepared (the instance slept, the run failed) are written down as `missed`, each with the
      rule's sentence, so the gap shows instead of being silence.
    * The latest owed slot is prepared: the report is read ONCE and drawn as a PDF and a spreadsheet
      (`report_export_service.export_for_schedule`), the files are stored under the client's own folder through the one storage door
      (`core/storage_door`, `{firm}/{client}/scheduled-reports/{schedule}/{period}/`), and a `prepared` run row names them. A report
      that could not be made is written down as `prepare_failed` with the reason in words; a file over the mail limit is the same.
    * A period is recorded once: `scheduled_report_runs` is unique on (schedule, period), the insert ignores a row another worker
      wrote first, and a file's key is fixed by the schedule and the period, so a second worker overwrites the same object rather than
      leaving an orphan beside it.

WHAT IT DOES NOT DO
    It sends nothing, to anyone. It does not read the schedule's stored recipients: who may be mailed is judged by the send route, at
    the moment of sending (`report_schedule.resolve_recipients`). It does not prepare a period that has not ended, a slot before the
    schedule began counting (`scheduled_reports.counting_since`, migration 791), or more than one slot per schedule per day.
"""
from __future__ import annotations

import logging
from datetime import date
from typing import Any, Callable, Iterable, Mapping

from core.db_paging import fetch_all
from domain.reporting import report_schedule as rs

logger = logging.getLogger("caflow.scheduled_reports")

#: The statuses a run row may hold, in the order of migration 791's CHECK (a test holds the two identical).
PREPARED, PREPARE_FAILED, MISSED, SENDING, SENT, SEND_FAILED, DISMISSED = (
    "prepared", "prepare_failed", "missed", "sending", "sent", "send_failed", "dismissed")
RUN_STATUSES: tuple[str, ...] = (PREPARED, PREPARE_FAILED, MISSED, SENDING, SENT, SEND_FAILED, DISMISSED)

#: Where a prepared report's files are kept: the documents bucket, under the client's own folder.
BUCKET = "Documents"
FOLDER = "scheduled-reports"

_SCHEDULE_COLUMNS = "id, client_id, report_type, frequency, day_of_month, is_active, created_at, counting_since"
_CLIENT_COLUMNS = "id, " + ", ".join(rs.CLIENT_FIELDS)

#: Said where a report could not be made for a reason the export did not put into words. The detail goes to the log, not the screen.
_COULD_NOT_PREPARE = ("The report could not be prepared on its due day because the server failed while reading the books. "
                      "It is not tried again by itself; the same report can be downloaded from the client's Reports tab.")


def storage_folder_for(firm_id: str, client_id: str):
    """The storage door bound to this client's scheduled-report folder."""
    from core.storage_door import storage_folder
    return storage_folder(BUCKET, firm_id, client_id, FOLDER)


def file_key(firm_id: str, client_id: str, schedule_id: str, period_key: str, report_type: str, fmt: str) -> str:
    """The object key of one prepared file. Fixed by the schedule and the period, so preparing the same period twice writes the same
    object and never a second one."""
    return f"{firm_id}/{client_id}/{FOLDER}/{schedule_id}/{period_key}/{report_type}-{period_key}.{fmt}"


def _ids(rows: Iterable[Mapping], key: str) -> list[str]:
    return sorted({str(r[key]) for r in rows if r.get(key)})


def _run_row(firm_id: str, schedule: Mapping, slot: rs.Slot, status: str, **extra: Any) -> dict:
    p = slot.period
    return {
        "firm_id": firm_id, "schedule_id": schedule["id"], "client_id": schedule["client_id"],
        "report_type": schedule["report_type"], "period_key": p.key, "period_label": p.label,
        "period_start": p.start.isoformat(), "period_end": p.end.isoformat(), "due_on": slot.due_on.isoformat(),
        "status": status, **extra,
    }


def _record(db, rows: list[dict]) -> None:
    """Write run rows, leaving alone any (schedule, period) already recorded by another worker."""
    if rows:
        db.table("scheduled_report_runs").upsert(
            rows, on_conflict="schedule_id,period_key", ignore_duplicates=True).execute()


def _prepare(db, firm_id: str, schedule: Mapping, slot: rs.Slot, *, svc, store, now_iso: str) -> dict:
    """The prepared run row for one slot, or a `prepare_failed` one that says why. Never raises for the report's own reasons."""
    from services.report_export_service import ExportRefused, export_for_schedule
    kind = rs.kind_of(schedule["report_type"])
    if kind is None or kind.export_id is None:
        raise ValueError(f"no such report: {schedule['report_type']}")
    try:
        params = rs.export_params(schedule["report_type"], slot.period)
        made = export_for_schedule(kind.export_id, rs.ATTACHMENT_FORMATS, svc=svc, db=db, firm_id=firm_id,
                                   client_id=schedule["client_id"], params=params)
    except (ExportRefused, ValueError) as e:
        return _run_row(firm_id, schedule, slot, PREPARE_FAILED, problem=str(e))
    except Exception:
        logger.exception("scheduled report %s for %s could not be made", schedule["id"], slot.period.key)
        return _run_row(firm_id, schedule, slot, PREPARE_FAILED, problem=_COULD_NOT_PREPARE)

    for fmt, out in zip(rs.ATTACHMENT_FORMATS, made, strict=True):
        too_big = rs.size_problem(len(out.content))
        if too_big is not None:
            return _run_row(firm_id, schedule, slot, PREPARE_FAILED, problem=f"The {fmt.upper()} file is too large to mail. "
                                                                                + too_big.sentence)
    files = []
    try:
        for fmt, out in zip(rs.ATTACHMENT_FORMATS, made, strict=True):
            key = file_key(firm_id, schedule["client_id"], schedule["id"], slot.period.key, schedule["report_type"], fmt)
            store.upload(key, out.content, out.media_type, upsert=True)
            files.append({"format": fmt, "path": key, "filename": out.filename, "media_type": out.media_type,
                          "bytes": len(out.content)})
    except Exception:
        logger.exception("scheduled report %s for %s could not be stored", schedule["id"], slot.period.key)
        return _run_row(firm_id, schedule, slot, PREPARE_FAILED,
                        problem="The report was made but could not be stored, so there is nothing to send. It is not "
                                "tried again by itself; the same report can be downloaded from the client's Reports tab.")
    return _run_row(firm_id, schedule, slot, PREPARED, files=files, prepared_at=now_iso)


def prepare_due_for_firm(db, firm_id: str, *, today: date, svc, now_iso: str,
                         store_for: Callable[[str, str], Any] = storage_folder_for) -> dict:
    """Prepare what the firm's schedules owe today and write down what they missed. Returns counts for the run log.

    `today` is the IST day (the caller reads the clock); `now_iso` is the instant written as `prepared_at`; `svc` is a
    `ReportingService` over the firm's books; `store_for(firm, client)` returns the storage door for a client's folder."""
    summary: dict[str, Any] = {"schedules": 0, "prepared": 0, "missed": 0, "failed": 0, "blocked": 0, "blocked_reasons": {}}
    schedules = fetch_all(lambda: db.table("scheduled_reports").select(_SCHEDULE_COLUMNS)
                          .eq("firm_id", firm_id).eq("is_active", True), label="scheduled_reports")
    summary["schedules"] = len(schedules)
    if not schedules:
        return summary

    client_ids = _ids(schedules, "client_id")
    clients = {str(c["id"]): c for c in (fetch_all(
        lambda: db.table("clients").select(_CLIENT_COLUMNS).eq("firm_id", firm_id).in_("id", client_ids),
        label="scheduled_report_clients") if client_ids else [])}
    recorded: dict[str, set[str]] = {}
    for r in fetch_all(lambda: db.table("scheduled_report_runs").select("id, schedule_id, period_key")
                       .eq("firm_id", firm_id).in_("schedule_id", _ids(schedules, "id")), label="scheduled_report_runs"):
        recorded.setdefault(str(r["schedule_id"]), set()).add(r["period_key"])

    def blocked(code: str) -> None:
        summary["blocked"] += 1
        summary["blocked_reasons"][code] = summary["blocked_reasons"].get(code, 0) + 1

    for schedule in schedules:
        plan = rs.plan_for(schedule, today=today, recorded=recorded.get(str(schedule["id"]), set()))
        if plan.problem is not None:
            blocked(plan.problem.code)
            continue
        client_problem = rs.client_problem(clients.get(str(schedule["client_id"])))
        if client_problem is not None:
            blocked(client_problem.code)
            continue
        rows = [_run_row(firm_id, schedule, slot, MISSED, problem=rs.missed_sentence(slot)) for slot in plan.missed]
        summary["missed"] += len(rows)
        if plan.prepare is not None:
            row = _prepare(db, firm_id, schedule, plan.prepare, svc=svc,
                           store=store_for(firm_id, schedule["client_id"]), now_iso=now_iso)
            summary["prepared" if row["status"] == PREPARED else "failed"] += 1
            rows.append(row)
        _record(db, rows)
    return summary

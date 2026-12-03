"""Scheduled reports, prepared every morning for every firm (PRE-B-002), as a job of the daily scheduler sweep.

WHY THIS EXISTS
    A schedule says a client's report falls due on a day of the month. The owner decided that on that day the report is PREPARED, as
    PDF and Excel, into a list a CA checks before pressing Send (`services/scheduled_report_service.py` says what one run does).
    Nothing else prepares one, so without this job a schedule is a row that does nothing.

WHAT IT DOES NOT DO
    * It does not run for a firm someone deactivated (the memory job's rule, and its fail-open read).
    * It sends nothing to anyone. A prepared report waits for a person.
    * It does not raise for one schedule whose report could not be made: that run is written down as `prepare_failed` with the reason,
      counted, and the others are prepared.
"""
import logging
import os

from core import db_provider

logger = logging.getLogger("caflow.scheduled_reports_job")

_USE_MOCK = not os.environ.get("SUPABASE_URL")

_get_db = db_provider.service_db


def run_scheduled_reports_for_firm(firm_id: str) -> dict:
    """Prepare what one firm's schedules owe today and summarise the outcome."""
    from datetime import datetime, timezone

    from core.ist_clock import ist_today
    from jobs.memory_job import is_firm_active
    if _USE_MOCK:
        return {"skipped": "no database"}
    if not is_firm_active(firm_id):
        return {"skipped": "firm inactive"}

    from domain.reporting.service import ReportingService
    from domain.reporting.sources import SupabaseLedgerSource
    from services.scheduled_report_service import prepare_due_for_firm
    db = _get_db()
    # A job has no caller, so the source is unscoped by person; every read in it names the firm and the schedule's client.
    svc = ReportingService(SupabaseLedgerSource(db, None))
    summary = prepare_due_for_firm(db, firm_id, today=ist_today(), svc=svc,
                                   now_iso=datetime.now(timezone.utc).isoformat())
    logger.info("scheduled reports firm=%s %s", firm_id, summary)
    return summary

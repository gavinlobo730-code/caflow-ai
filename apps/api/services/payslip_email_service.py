"""The emails that tell a released run's employees their payslips are ready (POST-B-158).

`domain/payroll/payslip_email` is the rule (who is told, once per release, for how long). This is the glue: it reads the run, sends
through the practice's ONE mail door (`practice_mail_service.deliver`: the firm-wide switch first, then the address, then the record of
the send) and answers how a release's emails stand.

WHO IT IS FROM. The payslip is the employer's, so the mail carries the CLIENT's name and a reply reaches the client's own address
(practice_management-04), as an invoice mail does.

ONE SEND AT A TIME PER RUN. The release starts the send in the background and a person may press Send while it is running; the record of
a send is written as each mail is accepted, so two loops over one run could each see an employee as not yet told. `_RUNNING` lets the
first one finish and tells the second. It is held in this process, which is the one that sends today; the log's unique key is the second
guard.
"""
from __future__ import annotations

import logging
import os
import threading
from functools import partial
from typing import Optional

from core import db_provider
from core.db_paging import fetch_all
from core.ist_clock import ist_date_of, ist_today
from core.observability import capture_soft_failure
from core.urls import portal_login_url
from domain.payroll import payslip_email as rule
from domain.payroll.handoff import month_label
from domain.payroll.run_status import PAYROLL_RELEASED
from services import email_outbox_service, email_service, practice_mail_service as mail

_logger = logging.getLogger("caflow.payslip_email")
_USE_MOCK = not os.environ.get("SUPABASE_URL")
_db = db_provider.service_db

_RUNNING: set[str] = set()
_LOCK = threading.Lock()

SWITCHED_OFF = ("Email notices are switched off for this deployment, so no employee has been emailed. Every payslip is on the employee "
                "portal all the same.")
NOT_RELEASED = "This payroll run is not released, so there is no payslip to tell anybody about."
SENDING = "These emails are being sent now. Look again in a minute."


def _load(firm_id: str, run_id: str) -> Optional[dict]:
    """The run, its client, its payslips, their employees and this release's rows of the mail log. None when it is not a run of the
    firm; `run` alone when it is not released."""
    rows = (_db().table("payroll_runs").select("id, client_id, month, status, finalized_at")
            .eq("id", run_id).eq("firm_id", firm_id).limit(1).execute().data) or []
    if not rows:
        return None
    run = rows[0]
    if run.get("status") not in PAYROLL_RELEASED or not run.get("finalized_at"):
        return {"run": run}
    slips = fetch_all(lambda: _db().table("payroll_slips").select("id, employee_id").eq("run_id", run_id), "id",
                      label="payroll_slips.emails")
    ids = sorted({str(s["employee_id"]) for s in slips if s.get("employee_id")})
    employees: dict[str, dict] = {}
    for start in range(0, len(ids), 100):
        for e in (_db().table("payroll_employees")
                  .select("id, name, employee_code, email, portal_enabled, auth_user_id, payslip_email_enabled")
                  .eq("firm_id", firm_id).eq("client_id", run["client_id"]).in_("id", ids[start:start + 100]).execute().data) or []:
            employees[str(e["id"])] = e
    log = fetch_all(
        lambda: _db().table("practice_email_log").select("id, ref_id, tier, status").eq("firm_id", firm_id)
        .eq("event_type", rule.EVENT).eq("ref_type", rule.REF_TYPE).eq("tier", str(run["finalized_at"])),
        "id", label="practice_email_log.payslips")
    refused = email_outbox_service.suppressed_among(str(e.get("email") or "") for e in employees.values())
    return {"run": run, "employees": employees, "released_on": ist_date_of(run["finalized_at"]),
            "rows": rule.standing(slips, employees, log, release=str(run["finalized_at"]), refused=refused)}


def _why_not(loaded: dict, run_id: str) -> Optional[str]:
    """Why Send does nothing now, in words, or None."""
    if "rows" not in loaded:
        return NOT_RELEASED
    if not mail.mail_enabled():
        return SWITCHED_OFF
    if run_id in _RUNNING:
        return SENDING
    last = rule.last_day_to_send(loaded["released_on"])
    if ist_today() > last:
        return (f"The emails for a payroll run can be sent for {rule.SEND_WITHIN_DAYS} days after it is released, and for this one that "
                f"ended on {mail.pretty_date(last)}.")
    if not any(r["state"] in rule.TO_SEND for r in loaded["rows"]):
        return "There is nobody left to email for this payroll run."
    return None


def _view(loaded: dict, run_id: str) -> dict:
    rows = loaded.get("rows") or []
    counts: dict[str, int] = {}
    for r in rows:
        counts[r["state"]] = counts.get(r["state"], 0) + 1
    why_not = _why_not(loaded, run_id)
    released_on = loaded.get("released_on")
    return {"mail_on": mail.mail_enabled(), "released_on": released_on.isoformat() if released_on else None, "can_send": why_not is None,
            "why_not": why_not, "to_send": sum(1 for r in rows if r["state"] in rule.TO_SEND), "counts": counts, "rows": rows,
            "note": rule.WHAT_EMAILED_MEANS}


def standing(firm_id: str, run_id: str) -> Optional[dict]:
    """How the emails of a run's current release stand, employee by employee. None for a run that is not the firm's."""
    if _USE_MOCK:
        return _view({}, run_id)
    loaded = _load(firm_id, run_id)
    return None if loaded is None else _view(loaded, run_id)


def _employer(firm_id: str, client_id: str) -> tuple[str, Optional[str]]:
    rows = (_db().table("clients").select("client_name, legal_name, email").eq("id", client_id).eq("firm_id", firm_id).limit(1)
            .execute().data) or []
    row = rows[0] if rows else {}
    return (row.get("client_name") or row.get("legal_name") or "your employer"), (row.get("email") or None)


def _tell(employee: dict, employer: str, label: str, url: str, reply_to: Optional[str], _refs: list) -> bool:
    return email_service.send_payslip_ready(employee["email"], employee.get("name"), employer, label, url, sender_name=employer, reply_to=reply_to)


def send(firm_id: str, run_id: str) -> Optional[dict]:
    """Email every employee of the run's current release who is to be told and has not been, then answer how it stands. Sends nobody a
    second email for one release, so it is the first send and the retry alike. None for a run that is not the firm's."""
    if _USE_MOCK:
        return _view({}, run_id)
    loaded = _load(firm_id, run_id)
    if loaded is None:
        return None
    if _why_not(loaded, run_id) is not None:
        return _view(loaded, run_id)
    with _LOCK:
        if run_id in _RUNNING:
            return _view(loaded, run_id)
        _RUNNING.add(run_id)
    try:
        run = loaded["run"]
        employer, reply_to = _employer(firm_id, str(run["client_id"]))
        label, release, url = month_label(str(run["month"])), str(run["finalized_at"]), portal_login_url()
        for r in loaded["rows"]:
            if r["state"] not in rule.TO_SEND:
                continue
            employee = loaded["employees"][r["employee_id"]]
            # The day is the RELEASE's, not today's: it is in the send's key, so a retry tomorrow is the same mail and never a second one.
            mail.deliver(firm_id, rule.EVENT, {"email": employee["email"], "name": employee.get("name")},
                         [mail.Ref(rule.REF_TYPE, r["slip_id"], release)],
                         partial(_tell, employee, employer, label, url, reply_to),
                         day=loaded["released_on"], kind="employee")
    finally:
        with _LOCK:
            _RUNNING.discard(run_id)
    after = _load(firm_id, run_id)
    return _view(after if after is not None else loaded, run_id)


def announce_release(firm_id: str, run_id: str) -> None:
    """After a release, in the background. Never raises: the payroll is released whether or not a mail goes, and the run's own screen
    shows who has not been told."""
    try:
        if mail.mail_enabled():
            send(firm_id, run_id)
    except Exception as exc:                                    # noqa: BLE001
        _logger.warning("caflow.payslip_email: the emails of run %s could not be sent", run_id, exc_info=True)
        capture_soft_failure(exc, operation="payslip_email.announce_release", firm_id=firm_id)


def still_wanted(firm_id: str, address: str) -> bool:
    """Asked again as a queued mail is about to go, because it may have waited hours: does any employee of the firm with this address
    still use the portal and still want the email? One person may work for two of the firm's clients under one address."""
    if _USE_MOCK:
        return True
    rows = (_db().table("payroll_employees").select("id, email, portal_enabled, auth_user_id, payslip_email_enabled")
            .eq("firm_id", firm_id).ilike("email", address.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_"))
            .execute().data) or []
    return any(rule.reach(r) is None for r in rows)

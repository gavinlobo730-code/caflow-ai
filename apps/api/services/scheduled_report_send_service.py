"""A prepared scheduled report is listed, opened, sent when a person presses Send, or dismissed (PRE-B-002, the sender's third part).

WHAT THE OWNER DECIDED
    On 9 October and 30 November 2026: on its due day a scheduled report is PREPARED as PDF and Excel (`scheduled_report_service`,
    called by the daily run), a CA checks it and presses Send, and it goes from the practice's own mail. Nothing is mailed without
    that press. This module is everything after the preparing: the list of runs, opening a prepared file, the Send itself and
    putting a run aside.

WHAT A SEND DOES, IN THIS ORDER, AND WHY THE ORDER
    1. It reads the run in the caller's firm. The route has already asked whether the caller reaches the run's client.
    2. It refuses a run that is not waiting to be sent, in words that say what the run is instead.
    3. It asks the practice's mail switch (`practice_mail_service.mail_enabled`), the one firm-wide switch over the practice's own
       mail. Off, nothing is sent and the sentence says the files can still be opened here.
    4. It JUDGES THE RECIPIENTS AGAIN, now: the schedule's stored list unless the person chose a list at Send, through
       `report_schedule.resolve_recipients` against the firm's active staff, the client's active portal contacts and the client's
       own email as they are today. Any problem refuses the whole Send and names each address, because a report sent to some of
       the list and not the rest is a choice the person did not make. An address the mail service has reported as bouncing or
       complaining is refused the same way (`email_outbox_service.is_suppressed`).
    5. It reads the stored files back. A file that cannot be read refuses the Send; the run is untouched.
    6. Only then it CLAIMS the run: one conditional update moves it to `sending`, and it succeeds only from `prepared`,
       `send_failed`, or a `sending` whose claim is older than `SEND_LEASE` (a Send that died part-way). Two presses, or two
       people, get one Send and one refusal. Nothing before this step writes anything.
    7. It mails each recipient in turn, one message each, both files attached, from the practice's name with replies to the
       practice's address (the practice writing to its own client and staff, as the engagement letter does). Each message carries
       an idempotency key made of the run and the address, so a Send pressed again after a lost reply is answered by the provider
       with the first result rather than mailed twice (`[S]`, `email_service.transport`). An address the run has already reached
       (`sent_to`) is not mailed again.
    8. It records what happened: `sent` when every recipient was accepted, `send_failed` naming who was not, and `sent_to` holding
       every address the mail service accepted, kept across attempts. "Sent" is what the mail service said, never what was hoped.
       The audit log names the person as their sign-in id (the audit log's own rule).

WHAT IT DOES NOT DO
    It never runs by itself: there is no schedule, sweep or retry that calls `send_run`. It does not use the mail outbox, which
    carries no attachment and is for notices nobody waits on; a person who pressed Send is told at once whether it went, as with an
    invoice or a statement. It sends nothing a run did not prepare, and it does not prepare a report again.
"""
from __future__ import annotations

import html
import logging
from datetime import datetime, timedelta
from typing import Any, Callable, Mapping, Optional

from core import list_window
from core.db_paging import fetch_all
from domain.reporting import report_schedule as rs
from services import scheduled_report_service as prep

logger = logging.getLogger("caflow.scheduled_report_send")

#: How long a Send's claim holds. A Send mails at most `report_schedule.MAX_RECIPIENTS` people, each within 30 seconds, so a claim
#: older than this belongs to a Send that died part-way and may be taken again.
SEND_LEASE = timedelta(minutes=15)

#: How long a link to open a prepared file lasts.
SIGNED_URL_SECONDS = 300


def _runs_query(db, firm_id: str):
    """The firm's runs with every column a screen or a Send reads, spelt out so the column check can read it."""
    return db.table("scheduled_report_runs").select(
        "id, schedule_id, client_id, report_type, period_key, period_label, period_start, period_end, due_on, status, "
        "problem, files, prepared_at, send_started_at, sent_to, sent_by, sent_at, dismissed_by, dismissed_at, created_at"
    ).eq("firm_id", firm_id)


#: The runs a person can still act on, and the ones that are over.
SENDABLE = (prep.PREPARED, prep.SEND_FAILED)
DISMISSABLE = (prep.PREPARED, prep.PREPARE_FAILED, prep.MISSED, prep.SEND_FAILED)

NOT_FOUND = "Scheduled report not found."

#: What each state is called on the screen. The screen holds no words of its own for them.
STATUS_LABELS: dict[str, str] = {
    prep.PREPARED: "Ready to send", prep.PREPARE_FAILED: "Could not be prepared", prep.MISSED: "Missed",
    prep.SENDING: "Being sent", prep.SENT: "Sent", prep.SEND_FAILED: "Not sent to everyone", prep.DISMISSED: "Put aside",
}


class SendRefused(Exception):
    """A Send, an open or a dismissal that is refused, with the HTTP status and the sentence the screen shows."""

    def __init__(self, status_code: int, sentence: str):
        super().__init__(sentence)
        self.status_code = status_code
        self.sentence = sentence


# ── what a run looks like on the screen ────────────────────────────────────────────────────────────────────────────────

def _public_files(files: Any) -> list[dict]:
    """The files as the screen sees them: which format, what it is called, how large. The storage key stays on the server."""
    out = []
    for f in files if isinstance(files, list) else []:
        if isinstance(f, Mapping) and f.get("format"):
            out.append({"format": f["format"], "filename": f.get("filename"), "bytes": f.get("bytes")})
    return out


def _view(row: Mapping, client_names: Mapping[str, str]) -> dict:
    kind = rs.kind_of(row.get("report_type"))
    view = {k: row.get(k) for k in ("id", "schedule_id", "client_id", "report_type", "period_key", "period_label",
                                    "period_start", "period_end", "due_on", "status", "problem", "prepared_at",
                                    "send_started_at", "sent_at", "dismissed_at")}
    view["report_label"] = kind.label if kind else row.get("report_type")
    view["status_label"] = STATUS_LABELS.get(str(row.get("status")), str(row.get("status")))
    view["client_name"] = client_names.get(str(row.get("client_id")))
    view["files"] = _public_files(row.get("files"))
    view["sent_to"] = list(row.get("sent_to") or [])
    view["can_send"] = row.get("status") in SENDABLE
    view["can_dismiss"] = row.get("status") in DISMISSABLE
    return view


def _client_names(db, firm_id: str, client_ids: set[str]) -> dict[str, str]:
    if not client_ids:
        return {}
    rows = fetch_all(lambda: db.table("clients").select("id, client_name, legal_name").eq("firm_id", firm_id)
                     .in_("id", sorted(client_ids)), label="scheduled_report_run_clients")
    return {str(r["id"]): r.get("client_name") or r.get("legal_name") for r in rows}


def list_runs(db, firm_id: str, *, allowed_client_ids: Optional[set[str]], client_id: Optional[str] = None,
              statuses: Optional[list[str]] = None, limit: int = list_window.DEFAULT_LIST_LIMIT) -> dict:
    """The firm's runs, newest due date first, narrowed to the clients the caller reaches (`None` is every client of the firm, an
    empty set is none). A window of `limit`, with `has_more` when more exist."""
    if allowed_client_ids is not None and not allowed_client_ids:
        return {"runs": [], "has_more": False, "limit": limit}
    if allowed_client_ids is not None and client_id and client_id not in allowed_client_ids:
        return {"runs": [], "has_more": False, "limit": limit}
    q = _runs_query(db, firm_id)
    if client_id:
        q = q.eq("client_id", client_id)
    elif allowed_client_ids is not None:
        q = q.in_("client_id", sorted(allowed_client_ids))
    if statuses:
        q = q.in_("status", statuses)
    rows = q.order("due_on", desc=True).order("id").limit(list_window.probe(limit)).execute().data or []
    window, has_more = list_window.split(rows, limit)
    names = _client_names(db, firm_id, {str(r["client_id"]) for r in window if r.get("client_id")})
    return {"runs": [_view(r, names) for r in window], "has_more": has_more, "limit": limit}


def get_run(db, firm_id: str, run_id: str) -> dict:
    """One run of the firm, as stored, or `SendRefused(404)`. The route asks whether the caller reaches its client."""
    rows = _runs_query(db, firm_id).eq("id", run_id).limit(1).execute().data
    if not rows:
        raise SendRefused(404, NOT_FOUND)
    return rows[0]


def _stored_file(run: Mapping, fmt: str) -> dict:
    for f in run.get("files") or []:
        if isinstance(f, Mapping) and f.get("format") == fmt and f.get("path"):
            return dict(f)
    raise SendRefused(404, f"This scheduled report has no {str(fmt).upper()} file.")


def open_file(run: Mapping, fmt: str, *, firm_id: str, store_for: Callable[[str, str], Any] = prep.storage_folder_for) -> dict:
    """A short-lived link to one prepared file of a run the caller reaches."""
    f = _stored_file(run, fmt)
    signed = store_for(firm_id, str(run["client_id"])).create_signed_url(f["path"], SIGNED_URL_SECONDS)
    url = (signed.get("signedURL") or signed.get("signedUrl")) if isinstance(signed, Mapping) else None
    if not url:
        raise SendRefused(503, "The file could not be opened just now. Try again in a minute.")
    return {"url": url, "filename": f.get("filename"), "expires_in": SIGNED_URL_SECONDS}


# ── the Send ─────────────────────────────────────────────────────────────────────────────────────────────────────────────

def _not_waiting_sentence(status: Optional[str]) -> str:
    return {
        prep.SENDING: "This report is being sent now. Wait a minute and refresh the list.",
        prep.SENT: "This report has already been sent.",
        prep.DISMISSED: "This report was put aside, so it is not sent.",
        prep.PREPARE_FAILED: "This report could not be prepared, so there is nothing to send.",
        prep.MISSED: "This report was not prepared on its due day, so there is nothing to send.",
    }.get(status or "", "This report is not waiting to be sent.")


MAIL_OFF = ("The practice's own mail is switched off on this deployment, so nothing was sent. The prepared files can still be "
            "opened here and sent by hand.")


def people_for(db, firm_id: str, client_id: str) -> tuple[list[dict], list[dict], Optional[str]]:
    """(the firm's staff, the client's portal contacts, the client's own email): what `report_schedule` judges recipients
    against. Every row is read; the rule decides who is active."""
    # The two select lists are `report_schedule.STAFF_FIELDS` and `CONTACT_FIELDS` (with the contact's id), spelt out so the
    # column check can read them; a test holds them equal.
    staff = fetch_all(lambda: db.table("users").select("id, full_name, email, is_active, status, deleted_at")
                      .eq("firm_id", firm_id), label="scheduled_report_staff")
    contacts = fetch_all(lambda: db.table("client_portal_users").select("id, name, email, status")
                         .eq("firm_id", firm_id).eq("client_id", client_id), label="scheduled_report_contacts")
    client = (db.table("clients").select("id, email").eq("firm_id", firm_id).eq("id", client_id).limit(1)
              .execute().data or [{}])[0]
    return staff, contacts, client.get("email")


def _schedule_recipients(db, firm_id: str, schedule_id: str) -> list:
    rows = (db.table("scheduled_reports").select("id, recipients").eq("firm_id", firm_id).eq("id", schedule_id).limit(1)
            .execute().data) or []
    return list((rows[0] if rows else {}).get("recipients") or [])


def _ist_day(stamp: object) -> str:
    """The Indian day a stored instant fell on, as a person reads it ('5 November 2026'), or 'its due day' if unreadable."""
    from core.ist_clock import ist_date_of
    try:
        day = ist_date_of(stamp)
    except Exception:                                           # noqa: BLE001
        day = None
    return f"{day.day} {day.strftime('%B %Y')}" if day else "its due day"


def _mail(run: Mapping, client_name: Optional[str], practice_name: Optional[str]) -> tuple[str, str]:
    kind = rs.kind_of(run.get("report_type"))
    report = kind.label if kind else str(run.get("report_type"))
    who = client_name or "your client"
    subject = f"{report}, {run['period_label']}: {who}"
    sender = html.escape(practice_name or "your accountant")
    body = (f"<p>Please find attached the {html.escape(report)} of <strong>{html.escape(who)}</strong> for "
            f"{html.escape(str(run['period_label']))}, as a PDF and as an Excel workbook.</p>"
            f"<p>It was prepared from the books on {_ist_day(run.get('prepared_at'))} and shows them as they stood then.</p>"
            f"<p>Regards,<br/><strong>{sender}</strong></p>")
    return subject, body


def send_run(db, firm_id: str, run: Mapping, *, actor: Mapping, now: datetime, requested: Optional[list] = None,
             store_for: Callable[[str, str], Any] = prep.storage_folder_for,
             mail_enabled: Optional[Callable[[], bool]] = None,
             is_suppressed: Optional[Callable[[str], bool]] = None,
             send: Optional[Callable[..., tuple[bool, Optional[str]]]] = None,
             practice_sender: Optional[Callable[[str], tuple[Optional[str], Optional[str]]]] = None) -> dict:
    """Send one prepared run to its recipients, as the person `actor`, and say what came of it.

    The callables default to the real switch, suppression list, mail transport and practice details; a test passes its own."""
    from services import email_outbox_service, email_service, practice_mail_service
    mail_enabled = mail_enabled or practice_mail_service.mail_enabled
    is_suppressed = is_suppressed or email_outbox_service.is_suppressed
    send = send or email_service.send_with_attachments
    practice_sender = practice_sender or practice_mail_service.practice_sender

    status = run.get("status")
    if status not in SENDABLE and status != prep.SENDING:
        raise SendRefused(409, _not_waiting_sentence(status))
    if not mail_enabled():
        raise SendRefused(409, MAIL_OFF)

    client_id = str(run["client_id"])
    staff, contacts, client_email = people_for(db, firm_id, client_id)
    chosen = requested if requested is not None else _schedule_recipients(db, firm_id, str(run["schedule_id"]))
    judged = rs.resolve_recipients(chosen, staff=staff, contacts=contacts, client_email=client_email)
    if judged.problems:
        raise SendRefused(422, " ".join(p.sentence for p in judged.problems) + " Nothing was sent.")
    bouncing = [r.address for r in judged.accepted if is_suppressed(r.address)]
    if bouncing:
        raise SendRefused(422, f"The mail service has reported {', '.join(bouncing)} as bouncing or refusing mail, so the "
                               "report is not sent there. Choose other recipients. Nothing was sent.")

    store = store_for(firm_id, client_id)
    attachments = []
    try:
        for f in run.get("files") or []:
            attachments.append((store.download(f["path"]), f.get("filename") or f["path"].rsplit("/", 1)[-1]))
    except Exception:
        logger.exception("scheduled report run %s: a prepared file could not be read", run.get("id"))
        raise SendRefused(503, "The prepared files could not be read from storage just now, so nothing was sent. Try again "
                               "in a minute.") from None
    if not attachments:
        raise SendRefused(409, "This report has no prepared file to send.")

    claimed = _claim(db, firm_id, str(run["id"]), actor_id=actor.get("id"), now=now)
    if claimed is None:
        raise SendRefused(409, "Someone is sending this report now, or it has just been sent. Refresh the list.")

    names = _client_names(db, firm_id, {client_id})
    practice_name, practice_email = practice_sender(firm_id)
    subject, body = _mail(run, names.get(client_id), practice_name)
    reached = list(claimed.get("sent_to") or [])
    not_reached: list[str] = []
    for r in judged.accepted:
        if r.address in reached:
            continue
        ok, _message_id = send(r.address, subject, body, attachments, sender_name=practice_name, reply_to=practice_email,
                               idempotency_key=f"scheduled-report-{run['id']}-{r.address}")
        (reached if ok else not_reached).append(r.address)

    if not_reached:
        status = prep.SEND_FAILED
        problem: Optional[str] = (f"Not sent to {', '.join(not_reached)}: the mail service did not accept it. Press Send again "
                                  "to try those addresses; an address already reached is not mailed twice.")
        (db.table("scheduled_report_runs")
         .update({"status": status, "sent_to": reached, "problem": problem, "updated_at": now.isoformat()})
         .eq("firm_id", firm_id).eq("id", str(run["id"])).execute())
    else:
        status, problem = prep.SENT, None
        (db.table("scheduled_report_runs")
         .update({"status": status, "sent_to": reached, "sent_at": now.isoformat(), "problem": None,
                  "updated_at": now.isoformat()})
         .eq("firm_id", firm_id).eq("id", str(run["id"])).execute())
    _audit(firm_id, str(run["id"]), "scheduled_report.sent" if not not_reached else "scheduled_report.send_failed", actor,
           {"client_id": client_id, "period_key": run.get("period_key"), "report_type": run.get("report_type"),
            "reached": len(reached), "not_reached": len(not_reached)})
    return {"status": status, "sent_to": reached, "not_reached": not_reached, "problem": problem}


def _claim(db, firm_id: str, run_id: str, *, actor_id: Optional[str], now: datetime) -> Optional[dict]:
    """Move the run to `sending` if it is waiting to be sent, or its last claim has lapsed. The row, or None if somebody else holds
    it. Each of the two is one conditional statement, so two callers cannot both succeed: the second finds the status moved by the
    first, and a fresh `send_started_at`."""
    def runs():
        return (db.table("scheduled_report_runs")
                .update({"status": prep.SENDING, "send_started_at": now.isoformat(), "sent_by": actor_id,
                         "updated_at": now.isoformat()})
                .eq("firm_id", firm_id).eq("id", run_id))

    rows = runs().in_("status", list(SENDABLE)).execute().data or []
    if not rows:
        rows = runs().eq("status", prep.SENDING).lt("send_started_at", (now - SEND_LEASE).isoformat()).execute().data or []
    return rows[0] if rows else None


def dismiss_run(db, firm_id: str, run: Mapping, *, actor: Mapping, now: datetime) -> dict:
    """Put a run aside: it stays on the record, says who and when, and is not offered for sending."""
    if run.get("status") not in DISMISSABLE:
        raise SendRefused(409, _not_waiting_sentence(run.get("status")) if run.get("status") != prep.DISMISSED
                          else "This report was already put aside.")
    rows = (db.table("scheduled_report_runs")
            .update({"status": prep.DISMISSED, "dismissed_by": actor.get("id"), "dismissed_at": now.isoformat(),
                     "updated_at": now.isoformat()})
            .eq("firm_id", firm_id).eq("id", str(run["id"])).in_("status", list(DISMISSABLE)).execute().data) or []
    if not rows:
        raise SendRefused(409, "This report changed while you were looking at it. Refresh the list.")
    _audit(firm_id, str(run["id"]), "scheduled_report.dismissed", actor,
           {"client_id": str(run["client_id"]), "period_key": run.get("period_key"), "was": run.get("status")})
    return {"status": prep.DISMISSED}


def _audit(firm_id: str, run_id: str, action: str, actor: Mapping, metadata: dict) -> None:
    from services import audit_service
    audit_service.log_event(firm_id, "scheduled_report_run", run_id, action, actor_id=actor.get("auth_user_id"),
                            actor_email=actor.get("email"), metadata=metadata)

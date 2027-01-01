"""The practice's own mail — who gets it, whether they want it, and the record
that it went (practice_management-02 and -03).

`domain/practice_notices.py` decides the rule (the vocabulary, the defaults, the
dedupe key, the overdue cadence). `services/email_service.py` holds the wording
and the transport. This module is the glue between them and the database, and it
decides nothing statutory.

THE ONE DOOR IS `deliver`, AND IT NEVER RAISES. Every mail in this module goes
through it, so the four guarantees are stated once:

  1. a recipient with no usable address, or who has switched the event off, or
     who is no longer active, is skipped — and a skip is NOT recorded, because
     the log is the record of SENDS and "we did not send" is the absence of a row;
  2. a SWEEP mail is deduplicated against what was already SENT for the same
     (event, address, thing, tier, day), so a sweep run twice sends once — the
     two doors that bypass the scheduler's once-a-day flag included;
  3. a failed attempt is recorded (status `failed`, no dedupe key) and does not
     block a retry;
  4. nothing in here may stop the work that triggered it: assigning a task, or a
     client posting a message, must succeed whether or not the mail does.

WHO A MAIL IS FROM IS DECIDED BY WHO THE SENDER IS (practice_management-04).
A notice to STAFF goes from the product's own sender exactly as it always has —
`test_internal_notifications_are_unchanged` pins that. A notice to a client's
PORTAL CONTACT about the practice's own work (a document request, a message
from the accountant) is the practice writing to its own client, so it carries
the practice's name and a Reply-To that reaches it. Nothing here ever mails a
client's CUSTOMER: an invoice-type mail names the client and has its own path.

STORES. The service role is used and EVERY query carries `.eq("firm_id", …)`:
this module runs from the daily sweep, where there is no caller's JWT, and from
a portal CLIENT's request, whose JWT could not read `users`, `clients` or the
assignment table at all.
"""
from __future__ import annotations

import logging
import os
import uuid
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from typing import Callable, Iterable, Optional

from core.db_paging import fetch_all_in
from core.ist_clock import ist_today
from core.permissions import can_user, canonical_role
from core.urls import frontend_base
from domain import practice_notices as rules
from services import email_outbox_service, email_service
from core import db_provider

_logger = logging.getLogger("caflow.practice_mail")

_IN_CHUNK = 150
_DONE_TASK_STATUSES = frozenset({"completed", "cancelled"})

#: The values that switch the practice's own mail ON. Anything else, including
#: the variable being absent, an empty string, "false" and a typo, is OFF.
_SWITCH_ON = frozenset({"1", "true", "yes", "on"})


def mail_enabled() -> bool:
    """Whether this deployment sends the practice's own mail at all.

    `PRACTICE_MAIL_ENABLED` is OFF unless it is explicitly one of 1, true, yes
    or on (case and surrounding spaces ignored). It is read at CALL time, so
    changing it needs no code and a test can flip it. It is the one firm-wide
    switch over everything this module and `portal_notice_service` send: a
    notice to staff about a task or a deadline, and a mail to a
    client's portal contact about a document request or a message. Off is what
    the product did before that mail existed (an assignment made an in-app
    notification and nothing more), so switching it off removes a behaviour and
    does not break one.

    It does NOT touch the in-app notifications, which are always created, nor
    the sign-in, invite and engagement mail, which are other things.
    """
    return os.environ.get("PRACTICE_MAIL_ENABLED", "").strip().lower() in _SWITCH_ON


_db = db_provider.service_db


# ── preferences ──────────────────────────────────────────────────────────────

def chosen_preferences(firm_id: str, user_id: str) -> dict[str, bool]:
    """The person's EXPLICIT rows only: `{event_type: email_enabled}`."""
    if not user_id:
        return {}
    rows = (_db().table("user_notification_preferences")
            .select("event_type, email_enabled")
            .eq("firm_id", firm_id).eq("user_id", user_id).execute().data) or []
    return {r["event_type"]: bool(r["email_enabled"]) for r in rows
            if isinstance(r.get("event_type"), str)}


def effective_preferences(firm_id: str, user_id: str, role: Optional[str]) -> list[dict]:
    return rules.effective_preferences(chosen_preferences(firm_id, user_id), canonical_role(role))


def set_preference(firm_id: str, user_id: str, event_type: str, email_enabled: bool) -> dict:
    """Record one person's choice. An event outside the vocabulary is REFUSED
    (ValueError) rather than stored inert: the screen is served the vocabulary,
    so a request naming another one is a bug, not a preference."""
    if not rules.is_known_event(event_type):
        raise ValueError(
            f"{event_type!r} is not an event you can set a mail preference for "
            f"(one of: {', '.join(rules.EVENT_TYPES)}).")
    if not isinstance(email_enabled, bool):
        raise ValueError("email_enabled must be true or false.")
    now = datetime.now(timezone.utc).isoformat()
    row = {"firm_id": firm_id, "user_id": str(user_id), "event_type": event_type,
           "email_enabled": email_enabled, "updated_at": now}
    # The payload is written out at the call so `tests/_backend_query_parser` can
    # read its keys against the real schema; passing `row` by name would make this
    # write invisible to that check (its unreadable budget is exact).
    _db().table("user_notification_preferences").upsert(
        {"firm_id": firm_id, "user_id": str(user_id), "event_type": event_type,
         "email_enabled": email_enabled, "updated_at": now},
        on_conflict="user_id,event_type").execute()
    return row


# ── the record of sends ──────────────────────────────────────────────────────

@dataclass(frozen=True)
class Ref:
    """What a mail was ABOUT. `tier` tells two mails about one thing apart —
    a deadline's 7-day and 3-day notices are different mails."""
    ref_type: str
    ref_id: str
    tier: Optional[str] = None


def _sent_keys(firm_id: str, keys: list[str]) -> set[str]:
    """Which of these dedupe keys already have a SENT row."""
    if not keys:
        return set()
    found: set[str] = set()
    for i in range(0, len(keys), _IN_CHUNK):
        rows = (_db().table("practice_email_log").select("dedupe_key")
                .eq("firm_id", firm_id).eq("status", "sent")
                .in_("dedupe_key", keys[i:i + _IN_CHUNK]).execute().data) or []
        found |= {r["dedupe_key"] for r in rows if r.get("dedupe_key")}
    return found


def _record(firm_id: str, event_type: str, recipient: dict, email: str, kind: str,
            refs: list[Ref], day: date, status: str, keys: dict[Ref, str],
            detail: Optional[str] = None,
            log_ids: Optional[dict[Ref, str]] = None) -> None:
    if not refs:
        return
    # Every row carries an id the CALLER may have chosen. A queued mail (ops-21) is
    # recorded as `sent` the moment it is accepted for delivery and its outbox row
    # stores these ids, so a message that fails for good can flip exactly its own log
    # rows back to `failed`; for every other mail the id is just a fresh one, which is
    # what the column default would have produced.
    ids = {ref: str((log_ids or {}).get(ref) or uuid.uuid4()) for ref in refs}
    # ONE comprehension with the row written out in it, and the insert below takes
    # that comprehension rather than a name: `tests/_backend_query_parser` reads the
    # keys of a dict literal inside an insert's comprehension against the real
    # schema and cannot read a payload held in a variable.
    def rows():
        return [{
            "id": ids[ref],
            "firm_id": firm_id,
            "event_type": event_type,
            "recipient_kind": kind,
            "recipient_user_id": recipient.get("id") if kind == "staff" else None,
            "recipient_email": email,
            "ref_type": ref.ref_type,
            "ref_id": ref.ref_id,
            "tier": ref.tier,
            "sent_for_date": day.isoformat(),
            # Only a SENT row carries the key: a failed attempt must never block
            # the retry the unique index would otherwise forbid.
            "dedupe_key": keys.get(ref) if status == "sent" else None,
            "status": status,
            "detail": detail,
        } for ref in refs]

    try:
        _db().table("practice_email_log").insert([{
            "id": ids[ref],
            "firm_id": firm_id,
            "event_type": event_type,
            "recipient_kind": kind,
            "recipient_user_id": recipient.get("id") if kind == "staff" else None,
            "recipient_email": email,
            "ref_type": ref.ref_type,
            "ref_id": ref.ref_id,
            "tier": ref.tier,
            "sent_for_date": day.isoformat(),
            "dedupe_key": keys.get(ref) if status == "sent" else None,
            "status": status,
            "detail": detail,
        } for ref in refs]).execute()
    except Exception:                                           # noqa: BLE001
        # The mail has ALREADY gone. A unique-key collision here means another
        # run recorded the same send first, which is the dedupe doing its job;
        # any other failure is a record that was not kept, not a mail that was
        # not sent, and the work that triggered it must not fail over it.
        _logger.warning("caflow.practice_mail: could not record %d %s send(s) "
                        "for firm %s", len(refs), event_type, firm_id, exc_info=True)


def deliver(firm_id: str, event_type: str, recipient: dict, refs: list[Ref],
            send: Callable[[list[Ref]], bool], *, day: Optional[date] = None,
            kind: str = "staff", dedupe: bool = True) -> str:
    """Send ONE mail to ONE recipient about `refs`, honouring the rules above.

    `send` receives the refs that are still to be said — after deduplication —
    and returns whether the provider accepted the mail. Returns one of
    `sent`, `queued`, `failed`, `duplicate`, `skipped_no_address`,
    `skipped_inactive`, `skipped_preference`, `skipped_suppressed` or
    `skipped_switched_off`. NEVER RAISES.

    THE FIRM-WIDE SWITCH IS ASKED FIRST, before an address, a preference or the
    log: with it off nothing is sent, nothing is recorded (the log is the record
    of SENDS) and `send` is never called. Every mail this module and
    `portal_notice_service` send goes through here, which is what makes one
    check enough.

    AGAINST A DATABASE THE MAIL IS QUEUED, NOT POSTED (ops-21). `send` is run with
    `email_service._send` pointed at the outbox, so the provider is not called from
    the request thread: the message waits in `email_outbox` and the scheduler's
    minute tick (or the drain a queued mail starts) delivers it, with a retry and
    backoff. The result is `queued` — accepted for delivery, not delivered — and
    callers that count mails treat it as `sent`. The switch is asked AGAIN when the
    row is drained (a mail queued before somebody turned the practice's mail off is
    cancelled, not sent), and so is the person's own preference. With no database the mail is posted
    at once.
    """
    if not mail_enabled():
        return "skipped_switched_off"
    try:
        day = day or ist_today()
        email = str(recipient.get("email") or "").strip()
        if not email or "@" not in email:
            return "skipped_no_address"
        if kind == "staff":
            if recipient.get("is_active") is False:
                return "skipped_inactive"
            if not rules.wants_email(
                    event_type, chosen_preferences(firm_id, str(recipient.get("id") or ""))):
                return "skipped_preference"
        if email_outbox_service.is_suppressed(email):
            # A permanent bounce or a spam complaint, reported by the provider: mailing
            # it again changes nothing for the person and costs the shared sending
            # domain its reputation. Not recorded: the log is the record of SENDS.
            return "skipped_suppressed"
        keys: dict[Ref, str] = {}
        if dedupe:
            keys = {r: rules.dedupe_key(event_type, email, r.ref_id, r.tier, day)
                    for r in refs}
            already = _sent_keys(firm_id, list(keys.values()))
            refs = [r for r in refs if keys[r] not in already]
        if not refs:
            return "duplicate"
        if email_outbox_service.queueing_enabled():
            return _deliver_queued(firm_id, event_type, recipient, email, kind, refs,
                                   day, keys, send)
        try:
            ok = bool(send(refs))
            detail = None if ok else "the provider did not accept the mail"
        except Exception as exc:                                # noqa: BLE001
            ok, detail = False, f"{type(exc).__name__}"
            _logger.warning("caflow.practice_mail: %s send raised", event_type,
                            exc_info=True)
        status = "sent" if ok else "failed"
        _record(firm_id, event_type, recipient, email, kind, refs, day, status,
                keys, detail)
        return status
    except Exception:                                           # noqa: BLE001
        _logger.warning("caflow.practice_mail: %s delivery failed unexpectedly",
                        event_type, exc_info=True)
        return "failed"


def _deliver_queued(firm_id: str, event_type: str, recipient: dict, email: str, kind: str,
                    refs: list[Ref], day: date, keys: dict[Ref, str],
                    send: Callable[[list[Ref]], bool]) -> str:
    """The `deliver` path that puts the mail on the outbox (ops-21).

    The log rows are written HERE, after the mail is accepted, with ids chosen
    before it was: the outbox row keeps them, so a message that fails for good can
    flip exactly its own rows to `failed` and clear their dedupe keys, letting the
    next sweep try again. They are recorded as `sent` with the detail `queued for
    delivery` — `sent` because the dedupe index is on `sent` rows (a sweep run
    twice must queue once), the detail because that is all it is yet.
    """
    log_ids = {r: str(uuid.uuid4()) for r in refs}
    recipient_user_id = recipient.get("id") if kind == "staff" else None
    try:
        with email_outbox_service.capturing(
                firm_id=firm_id, event_type=event_type, recipient_kind=kind,
                recipient_user_id=str(recipient_user_id) if recipient_user_id else None,
                log_ids=list(log_ids.values())) as capture:
            ok = bool(send(refs))
        detail = None if ok else "the provider did not accept the mail"
    except Exception as exc:                                    # noqa: BLE001
        ok, detail = False, f"{type(exc).__name__}"
        capture = None
        _logger.warning("caflow.practice_mail: %s send raised", event_type, exc_info=True)
    if ok and capture is not None and capture.queued:
        _record(firm_id, event_type, recipient, email, kind, refs, day, "sent", keys,
                email_outbox_service.QUEUED_DETAIL, log_ids)
        email_outbox_service.kick()
        return "queued"
    # Not queued: the callback did not go through the transport (nothing to queue), the
    # outbox was not in this database and the mail was posted directly, or it failed.
    # Decide exactly as the direct path does.
    status = "sent" if ok else "failed"
    _record(firm_id, event_type, recipient, email, kind, refs, day, status, keys, detail)
    return status


def mark_not_delivered(firm_id: str, log_ids: Iterable[str], detail: str) -> int:
    """A message that was recorded as `sent` when it was queued never went.

    Flips its log rows to `failed` and CLEARS the dedupe key — the unique index is on
    sent rows, so leaving the key would stop the next sweep from trying again, which is
    the failure the outbox exists to end. Returns how many rows it changed; never raises
    (the outbox must finish its own bookkeeping whether or not this table answers)."""
    ids = [str(i) for i in log_ids if i]
    if not ids:
        return 0
    try:
        res = (_db().table("practice_email_log")
               .update({"status": "failed", "dedupe_key": None, "detail": detail})
               .eq("firm_id", firm_id).eq("status", "sent").in_("id", ids).execute())
        return len(res.data or [])
    except Exception:                                           # noqa: BLE001
        _logger.warning("caflow.practice_mail: could not mark %d queued log row(s) not delivered "
                        "for firm %s", len(ids), firm_id, exc_info=True)
        return 0


def recent_log(firm_id: str, user_id: str, limit: int = 50) -> list[dict]:
    """The mails sent to THIS person, newest first — "why did I not get it?"."""
    limit = max(1, min(int(limit), 200))
    return ((_db().table("practice_email_log")
             .select("id, event_type, ref_type, ref_id, tier, sent_for_date, status, created_at")
             .eq("firm_id", firm_id).eq("recipient_user_id", user_id)
             .order("created_at", desc=True).limit(limit).execute().data) or [])


# ── who and what a mail is about ─────────────────────────────────────────────

def _staff_member(firm_id: str, user_id: Optional[str]) -> Optional[dict]:
    if not user_id:
        return None
    from repositories.user_repository import user_repo
    try:
        return user_repo.find_by_id(str(user_id), firm_id=firm_id)
    except Exception:                                           # noqa: BLE001
        return None


def client_names(firm_id: str, client_ids: Iterable[str]) -> dict[str, str]:
    """id -> the client's display name, service role, firm-scoped."""
    wanted = sorted({str(c) for c in client_ids if c})
    if not wanted:
        return {}
    out: dict[str, str] = {}
    for i in range(0, len(wanted), _IN_CHUNK):
        rows = (_db().table("clients").select("id, client_name, legal_name")
                .eq("firm_id", firm_id).in_("id", wanted[i:i + _IN_CHUNK])
                .execute().data) or []
        for r in rows:
            out[str(r["id"])] = r.get("client_name") or r.get("legal_name") or "a client"
    return out


def practice_sender(firm_id: str) -> tuple[Optional[str], Optional[str]]:
    """(name, contact email) of the PRACTICE, each None where not recorded.

    The practice writing to its own client goes out under the practice's name
    and a reply reaches `firms.email` (migration 003, NOT NULL). A failed read
    or a blank value is None and the mail goes as the product's default sender
    rather than failing over a header.
    """
    try:
        r = (_db().table("firms").select("name, email").eq("id", firm_id)
             .limit(1).execute().data) or []
        row = r[0] if r else {}
        return (row.get("name") or None), (row.get("email") or None)
    except Exception:                                           # noqa: BLE001
        return None, None


def staff_for_client(firm_id: str, client_id: str) -> list[dict]:
    """Who a client's portal message should reach: the staff who HAVE the
    client (`who_has_a_client`, the same source core.authz scopes by) and,
    where nobody is assigned, the firm's Partners — a message must never land
    on nobody. Active people only.

    Service role, because the caller is a portal CLIENT: their JWT has no
    `users` row, so every one of these reads would come back empty under it.
    """
    rows = (_db().table("who_has_a_client").select("user_id").eq("firm_id", firm_id).eq("client_id", client_id).execute().data) or []
    ids = [r["user_id"] for r in rows]
    people = [p for p in (_staff_member(firm_id, i) for i in dict.fromkeys(ids))
              if p and p.get("is_active") is not False]
    if people:
        return people
    from repositories.user_repository import user_repo
    try:
        partners = user_repo.find_all(firm_id=firm_id, role="Partner")
    except Exception:                                           # noqa: BLE001
        partners = []
    return [p for p in partners if p.get("is_active") is not False]


def app_link(path: str) -> str:
    return f"{frontend_base()}{path}"


def pretty_date(d: object) -> str:
    """'2026-10-20' -> '20 Oct 2026'; anything unreadable is shown as it is."""
    try:
        return date.fromisoformat(str(d)[:10]).strftime("%d %b %Y")
    except ValueError:
        return str(d or "")


# ── task assigned (immediate) ────────────────────────────────────────────────

def task_assigned(task: dict, assignee: dict, assigned_by: Optional[dict]) -> str:
    """ONE mail to the new assignee when somebody else gives them a task.

    NOT when they give it to themselves: the person who just pressed the button
    does not need an email to say so. NOT deduplicated: an assignment is an
    event, and assigning the same task to the same person twice in a day is two
    events — what stops a double-click is that an unchanged assignee raises no
    event at the router at all.
    """
    try:
        if assigned_by and assigned_by.get("id") and assignee.get("id") \
                and str(assigned_by["id"]) == str(assignee["id"]):
            return "skipped_self"
        firm_id = task.get("firm_id") or assignee.get("firm_id")
        if not firm_id or not task.get("id"):
            return "skipped_no_firm"
        client = client_names(firm_id, [task.get("client_id")]).get(
            str(task.get("client_id")), "your client")
        due = task.get("due_date")
        return deliver(
            firm_id, "task_assigned", assignee,
            [Ref("task", str(task["id"]))],
            lambda _refs: email_service.send_task_assigned(
                str(assignee.get("email")), assignee.get("full_name") or "",
                task.get("title") or "A task", client, pretty_date(due) if due else None),
            dedupe=False)
    except Exception:                                           # noqa: BLE001
        _logger.warning("caflow.practice_mail: task_assigned failed", exc_info=True)
        return "failed"


# ── the compliance sweep ─────────────────────────────────────────────────────

_TIER_HEADING = {
    "overdue": "Overdue",
    "due_1": "Due tomorrow",
    "due_3": "Due in 3 days",
    "due_7": "Due in 7 days",
}
_TIER_ORDER = ("overdue", "due_1", "due_3", "due_7")


def send_deadline_mails(firm_id: str, batch: dict[str, list[dict]],
                        today: Optional[date] = None) -> dict:
    """One mail per recipient listing every obligation that reached a tier in
    this sweep. `batch` is `{user_id: [{record_id, tier, client_id, label,
    due_date}, ...]}`, built by `compliance_obligation_service.escalate`.

    Exactly one item reads as the single-obligation notice
    (`email_service.send_compliance_due_soon`); several read as a digest.
    """
    today = today or ist_today()
    tally: dict[str, int] = {}
    names = client_names(firm_id, [i.get("client_id") for items in batch.values() for i in items])
    for user_id, items in batch.items():
        person = _staff_member(firm_id, user_id)
        if not person:
            continue
        by_ref = {Ref("compliance_record", str(i["record_id"]), i["tier"]): i for i in items}

        def send(refs: list[Ref], person=person, by_ref=by_ref) -> bool:
            todo = [by_ref[r] for r in refs]
            to = str(person.get("email"))
            if len(todo) == 1:
                i = todo[0]
                return email_service.send_compliance_due_soon(
                    to, names.get(str(i.get("client_id")), "a client"),
                    i.get("label") or "A compliance obligation", pretty_date(i.get("due_date")))
            groups = []
            for tier in _TIER_ORDER:
                lines = [f"{names.get(str(i.get('client_id')), 'a client')} — "
                         f"{i.get('label')} (due {pretty_date(i.get('due_date'))})"
                         for i in todo if i["tier"] == tier]
                if lines:
                    groups.append((_TIER_HEADING[tier], lines))
            return email_service.send_attention_digest(
                to, person.get("full_name") or "",
                f"{len(todo)} compliance deadlines need attention",
                "These obligations have reached a reminder point:", groups,
                link=app_link("/deadlines"))

        status = deliver(firm_id, "compliance_deadline", person, list(by_ref), send, day=today)
        tally[status] = tally.get(status, 0) + 1
    return tally


# ── the task sweeps ──────────────────────────────────────────────────────────

def _assignee_of(task: dict) -> Optional[str]:
    """`tasks` carries BOTH `assigned_to` and `assignee_id` (migration 424
    repointed both at `users`) and the API writes only the first, so a reader
    that asks one misses rows the other holds."""
    return task.get("assigned_to") or task.get("assignee_id") or None


def _recently_mailed(firm_id: str, event_type: str, today: date) -> dict[tuple[str, str], date]:
    """{(address, ref_id): latest day a SENT mail covered it} within the window
    an overdue reminder is held back for."""
    since = (today - timedelta(days=rules.OVERDUE_RENOTIFY_DAYS)).isoformat()
    from core.db_paging import fetch_all
    rows = fetch_all(
        lambda: _db().table("practice_email_log")
        .select("id, recipient_email, ref_id, sent_for_date")
        .eq("firm_id", firm_id).eq("event_type", event_type)
        .eq("status", "sent").gte("sent_for_date", since),
        label="practice_mail_service.recently_mailed")
    out: dict[tuple[str, str], date] = {}
    for r in rows:
        key = (str(r.get("recipient_email") or "").strip().lower(), str(r.get("ref_id")))
        d = rules.latest([out.get(key), r.get("sent_for_date")])
        if d is not None:
            out[key] = d
    return out


def _past_due(tasks: list[dict], today: date) -> list[dict]:
    """The open tasks whose day has gone by."""
    return [t for t in tasks if str(t.get("due_date") or "")[:10] and str(t["due_date"])[:10] < today.isoformat()
            and (t.get("status") or "") not in _DONE_TASK_STATUSES]


def _reach_of(firm_id: str) -> Callable[[dict, Optional[str]], bool]:
    """Whether a person can open a client, asked once for each pair in a sweep. A read that fails answers "no": nothing is mailed that nobody checked."""
    reach: dict[tuple[str, str], bool] = {}

    def can_open(person: dict, client_id: Optional[str]) -> bool:
        key = (str(person["id"]), str(client_id or ""))
        if key not in reach:
            try:
                from core.authz import member_reaches_client
                reach[key] = bool(member_reaches_client(person, client_id, firm_id))
            except Exception as exc:                            # noqa: BLE001
                from core.observability import capture_soft_failure
                capture_soft_failure(exc, operation="practice_mail.overdue_reach", firm_id=firm_id)
                reach[key] = False
        return reach[key]
    return can_open


def send_overdue_task_mails(firm_id: str, tasks: list[dict],
                            today: Optional[date] = None) -> dict:
    """One mail per ASSIGNEE listing their overdue tasks, then a reminder each
    week while they stay open — never daily, which is the shape of the
    forty-one-days-running bug the obligation sweep had to be repaired for."""
    today = today or ist_today()
    overdue: dict[str, list[dict]] = {}
    for t in _past_due(tasks, today):
        who = _assignee_of(t)
        if who:
            overdue.setdefault(str(who), []).append(t)
    if not overdue:
        return {}
    mailed = _recently_mailed(firm_id, "task_overdue", today)
    # The mail names the client, so it goes only for a task whose client the assignee can open (POST-A-451): a task that
    # still names somebody the firm's assignments have since kept from the client is theirs on the list, not in their inbox.
    can_open = _reach_of(firm_id)
    left_out: list[tuple[str, str]] = []
    kept: dict[str, list[dict]] = {}
    members: dict[str, dict] = {}
    for user_id, mine in overdue.items():
        person = _staff_member(firm_id, user_id)
        if not person:
            continue
        members[user_id] = person
        ok = [t for t in mine if can_open(person, t.get("client_id"))]
        left_out += [(user_id, str(t["id"])) for t in mine if t not in ok]
        if ok:
            kept[user_id] = ok
    if left_out:
        _logger.info("caflow.practice_mail: overdue task mail left out for people who cannot open the client: %s", left_out)
    names = client_names(firm_id, [t.get("client_id") for ts in kept.values() for t in ts])
    tally: dict[str, int] = {}
    for user_id, mine in kept.items():
        person = members[user_id]
        email = str(person.get("email") or "").strip().lower()
        due_now = [t for t in mine if rules.overdue_reminder_is_due(
            mailed.get((email, str(t["id"]))), today)]
        if not due_now:
            continue
        by_ref = {Ref("task", str(t["id"]), "overdue"): t for t in due_now}

        def send(refs: list[Ref], person=person, by_ref=by_ref) -> bool:
            todo = sorted((by_ref[r] for r in refs), key=lambda t: str(t.get("due_date")))
            to = str(person.get("email"))
            if len(todo) == 1:
                t = todo[0]
                return email_service.send_task_overdue(
                    to, person.get("full_name") or "", t.get("title") or "A task",
                    names.get(str(t.get("client_id")), "a client"), pretty_date(t.get("due_date")))
            lines = [f"{t.get('title')} — {names.get(str(t.get('client_id')), 'a client')} "
                     f"(was due {pretty_date(t.get('due_date'))})" for t in todo]
            return email_service.send_attention_digest(
                to, person.get("full_name") or "",
                f"{len(todo)} of your tasks are overdue",
                "These tasks assigned to you are past their due date:",
                [("Overdue", lines)], link=app_link("/tasks"))

        status = deliver(firm_id, "task_overdue", person, list(by_ref), send, day=today)
        tally[status] = tally.get(status, 0) + 1
    return tally


def _already_told(firm_id: str, task_ids: list[str]) -> set[tuple[str, str, str]]:
    """(address, task, tier) of every mail a manager has been sent about these tasks."""
    rows = fetch_all_in(
        lambda: _db().table("practice_email_log").select("id, recipient_email, ref_id, tier")
        .eq("firm_id", firm_id).eq("event_type", "team_task_overdue").eq("status", "sent"),
        "ref_id", task_ids, label="practice_mail_service.already_told")
    return {(str(r.get("recipient_email") or "").strip().lower(), str(r.get("ref_id")), str(r.get("tier"))) for r in rows}


def send_team_overdue_mails(firm_id: str, tasks: list[dict], today: Optional[date] = None) -> dict:
    """One mail to each MANAGER listing the overdue tasks somebody else holds, or nobody does, the first time each is found overdue (POST-A-976, the owner's yes of 1-1-2027).

    WHO. The Managers who can open the task's client and may read tasks. A Partner is told only where there is no such Manager: in a practice without Managers
    the Partner is who manages the work. The person who holds the task has a mail of their own and is not told twice.
    ONCE. A task is told once for the day it was due. Given a new date it is a new fact, told again only if that day passes too. Nothing repeats weekly: the
    reminder is the assignee's, and a list of other people's work that comes back every week is one nobody reads."""
    today = today or ist_today()
    overdue = _past_due(tasks, today)
    if not overdue:
        return {}
    from repositories.user_repository import user_repo
    from services.user_permission_service import overrides_for
    people = {str(p["id"]): p for p in user_repo.find_all(firm_id=firm_id) if p.get("id")}
    seniors = [p for p in people.values() if p.get("is_active") is not False and canonical_role(p.get("role")) in ("Manager", "Partner")]
    seniors = [p for p in seniors if can_user({**p, "permission_overrides": overrides_for(_db(), firm_id, str(p["id"]))}, "task", "read")]
    can_open = _reach_of(firm_id)
    to_tell: dict[str, list[dict]] = {}
    for t in overdue:
        reached = [p for p in seniors if can_open(p, t.get("client_id"))]
        managers = [p for p in reached if canonical_role(p.get("role")) == "Manager"]
        for p in managers or reached:
            if str(p["id"]) != str(_assignee_of(t)):
                to_tell.setdefault(str(p["id"]), []).append(t)
    if not to_tell:
        return {}
    told = _already_told(firm_id, sorted({str(t["id"]) for ts in to_tell.values() for t in ts}))
    names = client_names(firm_id, [t.get("client_id") for ts in to_tell.values() for t in ts])

    def line(t: dict) -> str:
        holder = people.get(str(_assignee_of(t) or ""))
        who = (holder.get("full_name") or "a member of the team") if holder else "nobody" if not _assignee_of(t) else "somebody no longer on the team"
        of = f" — {names.get(str(t['client_id']), 'a client')}" if t.get("client_id") else ""
        return f"{t.get('title') or 'A task'}{of} (was due {pretty_date(t.get('due_date'))}), assigned to {who}"

    tally: dict[str, int] = {}
    for user_id, theirs in to_tell.items():
        person = people[user_id]
        email = str(person.get("email") or "").strip().lower()
        by_ref = {ref: t for t in theirs for ref in [Ref("task", str(t["id"]), f"overdue {str(t['due_date'])[:10]}")] if (email, ref.ref_id, str(ref.tier)) not in told}
        if not by_ref:
            continue

        def send(refs: list[Ref], person=person, by_ref=by_ref) -> bool:
            todo = sorted((by_ref[r] for r in refs), key=lambda t: str(t.get("due_date")))
            one = len(todo) == 1
            return email_service.send_attention_digest(
                str(person.get("email")), person.get("full_name") or "",
                "A task in your team is overdue" if one else f"{len(todo)} tasks in your team are overdue",
                "This task is past its due date:" if one else "These tasks are past their due date:",
                [("Overdue", [line(t) for t in todo])], link=app_link("/tasks"))

        status = deliver(firm_id, "team_task_overdue", person, list(by_ref), send, day=today)
        tally[status] = tally.get(status, 0) + 1
    return tally


def tell_people_what_is_overdue(firm_id: str) -> dict:
    """The nightly look at the firm's open tasks: each person is mailed their own overdue ones, and a manager those of other people the first time. Nothing is read
    while the practice's own mail is switched off."""
    if not mail_enabled():
        return {"mailed": 0}
    from repositories.task_repository import task_repo
    tasks = task_repo.find_all(firm_id=firm_id, status=None)
    own, team = send_overdue_task_mails(firm_id, tasks), send_team_overdue_mails(firm_id, tasks)
    return {"mailed": own.get("sent", 0), **own, **({"managers": team} if team else {})}

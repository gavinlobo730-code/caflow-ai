"""A firm is deleted permanently only after it was asked for, waited 24 hours, and was confirmed again (POST-B-350).

WHAT THE OWNER DECIDED (30 November and 3 December 2026)
    A fresh authenticator code and the firm's name typed, both checked by the server; then a 24-hour wait with a cancel; and when the
    24 hours are up nothing is wiped by itself: an administrator confirms once more, and only that confirmation wipes. A second
    approver once a second platform administrator exists.

WHAT THIS MODULE HOLDS
    * `request`: the typed name must be the firm's own name, exactly, apart from spaces around it; one request waits for a firm at a
      time. The request records who asked and when the wait ends (`wipe_after`, 24 hours on, which migration 792's CHECK also holds).
    * `cancel`: any platform administrator cancels a waiting request; it records who and when.
    * `confirm`: refused before the wait is over (the sentence says when, in IST); refused unless the name is typed again; refused to
      the administrator who asked while another administrator exists (with one administrator, that one confirms, after the wait). The
      purge itself is the caller's (`routers/platform`), handed in, so this module decides WHETHER and the router does it.
    * THE DELETE RUNS IN STEPS, IN THE BACKGROUND (POST-A-700, migration 822). A confirmation claims the request (`running`) and
      hands it to the caller to carry out; the database does the work a few steps a call, each well inside its time limit, and
      records how far it got, which the list shows. `finished` records `wiped` with what was removed; `stopped` records what
      happened in words: a delete that stopped before anything was removed goes back to `waiting` (the firm is whole), and one that
      stopped part-way is `failed`, with how far it got, and may be carried on (`confirm` again, the name typed, no second wait). A
      `running` request with no step for two minutes (the server restarted under it) may be carried on the same way.
    * A CONFIRMED DELETE WAITS THIRTY MINUTES (POST-A-701, migration 824). A first confirmation after the 24 hours no longer begins the
      delete: it records the confirmation and `erase_after`, thirty minutes on (`scheduled`), the caller mails the firm's people, and the
      delete may still be cancelled. Once `erase_after` has passed, `begin` claims it (`running`, only from `scheduled`, so a cancel that
      won the race wins) and hands it to the caller as a confirmation used to. A scheduled request whose time has passed with nothing
      begun (the server restarted under it) is begun by the same confirmation, the name typed again.
    * The fresh code is the route's (`require_platform_admin_mfa`, a code entered in the last few minutes), for the request, the
      cancel and the confirmation alike.

WHAT IT DOES NOT DO
    Nothing here CONFIRMS a request by itself: no job, sweep or timer does. The one timer is the router's, which begins a delete an
    administrator has already confirmed, once its thirty minutes are up. It never deletes a firm whose request was not confirmed.
"""
from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any, Callable, Mapping, Optional

from core.ist_clock import IST
from domain.money_text import group_indian

#: How long a request waits before it may be confirmed. Migration 792's CHECK holds the same figure.
WAIT = timedelta(hours=24)

#: How long a confirmed delete waits, and may be cancelled, before it begins. Migration 824's CHECK holds the same figure.
ERASE_WINDOW = timedelta(minutes=30)

#: The statuses of a request that is still open: one a firm at a time (migration 824's index holds the same four).
OPEN = ("waiting", "scheduled", "running", "failed")
#: The statuses a request may be cancelled from: before anything has begun.
CANCELLABLE = ("waiting", "scheduled")

#: A running delete with no step for this long has stopped (the server restarted under it), and may be carried on.
STALE_AFTER = timedelta(minutes=2)

NOT_FOUND = "Permanent-delete request not found."
NAME_MISMATCH = ("The name typed is not this firm's name. Type the firm's name exactly as it is shown, to confirm which firm is to "
                 "be deleted.")
ONE_WAITING = ("A permanent delete of this firm has already been asked for and is still open. Confirm, carry on with or cancel "
               "that one; nothing is deleted until it is confirmed after its wait.")
UNDER_WAY = "This delete is under way; the list shows how far it has got."
SCHEDULED = ("This delete is confirmed and will begin at {when}; it can still be cancelled until then. Nothing has been deleted.")
NOTHING_DELETED = ("The delete stopped before anything was removed: the firm and its data are as they were, and its people were not "
                   "signed out. Confirm the delete again to try once more.")
SAME_ADMIN = ("You asked for this permanent delete, so another platform administrator must confirm it. Nothing has been deleted.")

# Every read below names its columns in a literal: `tests/test_backend_columns_exist_pg.py` checks each `.select()` against the real
# schema and cannot read a name built elsewhere, so a shared constant would be a reference nobody checks.


class PurgeStopped(Exception):
    """A delete that stopped before its last step: whether any step had deleted anything, and how far it got."""

    def __init__(self, deleted_any: bool, progress: Optional[Mapping] = None):
        super().__init__("the permanent delete stopped before its last step")
        self.deleted_any = bool(deleted_any)
        self.progress = dict(progress or {})


def part_deleted(progress: Mapping) -> str:
    """What a delete that stopped part-way has done and has not, and what to press."""
    done, total = int(progress.get("steps_done") or 0), int(progress.get("steps_total") or 0)
    rows = int(progress.get("rows_deleted") or 0)
    return (f"The delete stopped part-way, after {done} of {total} steps and {group_indian(str(rows))} rows removed. What those steps "
            "removed is gone; the rest of the firm's data is still in the database, and its people can no longer sign in to it. "
            "Press Carry on with the delete to finish it from where it stopped.")


class PurgeRefused(Exception):
    """A request, cancel or confirmation that is refused, with the HTTP status and the sentence the page shows."""

    def __init__(self, status_code: int, sentence: str):
        super().__init__(sentence)
        self.status_code = status_code
        self.sentence = sentence


def name_matches(typed: object, firm_name: object) -> bool:
    """The firm's own name, exactly, apart from spaces around it. Case counts: two firms may differ only by it."""
    return isinstance(typed, str) and isinstance(firm_name, str) and bool(firm_name.strip()) and typed.strip() == firm_name.strip()


def ist_words(instant: datetime) -> str:
    """An instant as a person reads it in India: '4 December 2026, 20:30 IST'."""
    local = instant.astimezone(IST)
    return f"{local.day} {local.strftime('%B %Y')}, {local.strftime('%H:%M')} IST"


def _parse(stamp: object) -> Optional[datetime]:
    if isinstance(stamp, datetime):
        return stamp
    if isinstance(stamp, str) and stamp:
        return datetime.fromisoformat(stamp.replace("Z", "+00:00"))
    return None


def _stale(row: Mapping, *, now: datetime) -> bool:
    last = _parse(row.get("last_step_at")) or _parse(row.get("confirmed_at"))
    return row.get("status") == "running" and last is not None and now - last > STALE_AFTER


def _state_words(row: Mapping, *, now: datetime) -> str:
    """The request's state as the list says it."""
    status, progress = row.get("status"), row.get("progress") or {}
    done, total = int(progress.get("steps_done") or 0), int(progress.get("steps_total") or 0)
    if status == "waiting":
        wipe_after = _parse(row.get("wipe_after"))
        said = f"Can be confirmed from {ist_words(wipe_after)}." if wipe_after else "Waiting."
        return f"{row['failure']} {said}" if row.get("failure") else said
    if status == "scheduled":
        erase_after = _parse(row.get("erase_after"))
        if erase_after and now >= erase_after:
            return (f"Confirmed by {row.get('confirmed_by_email') or 'an administrator'}; due to begin at {ist_words(erase_after)} and "
                    "not begun yet. Press Begin the delete to start it now, or cancel it.")
        when = ist_words(erase_after) if erase_after else "thirty minutes after the confirmation"
        return (f"Confirmed by {row.get('confirmed_by_email') or 'an administrator'}. The firm will be erased at {when} unless it is "
                "cancelled before then; its people have been told.")
    if status == "running" and _stale(row, now=now):
        return (f"The delete stopped part-way: no step for over two minutes, after {done} of {total} steps. Press Carry on with "
                "the delete to finish it from where it stopped.")
    if status == "running":
        return f"Deleting: {done} of {total} steps done." if total else "Deleting: planning the steps."
    if status == "failed":
        return row.get("failure") or part_deleted(progress)
    return {"wiped": "Deleted permanently.", "cancelled": "Cancelled."}.get(str(status), str(status))


def _view(row: Mapping, *, now: datetime) -> dict:
    wipe_after = _parse(row.get("wipe_after"))
    waiting = row.get("status") == "waiting"
    progress = row.get("progress") or {}
    erase_after = _parse(row.get("erase_after"))
    scheduled = row.get("status") == "scheduled"
    return {
        "id": row.get("id"), "firm_id": row.get("target_firm_id"), "firm_name": row.get("firm_name"),
        "status": row.get("status"), "requested_by": row.get("requested_by_email"), "requested_at": row.get("requested_at"),
        "wipe_after": row.get("wipe_after"), "wipe_after_words": ist_words(wipe_after) if wipe_after else None,
        "can_confirm_now": bool(waiting and wipe_after and now >= wipe_after),
        "erase_after": row.get("erase_after"), "erase_after_words": ist_words(erase_after) if erase_after else None,
        "can_cancel": row.get("status") in CANCELLABLE,
        "can_begin_now": bool(scheduled and erase_after and now >= erase_after),
        "can_carry_on": row.get("status") == "failed" or _stale(row, now=now),
        "under_way": row.get("status") == "running" and not _stale(row, now=now),
        "state_words": _state_words(row, now=now), "failure": row.get("failure"),
        "progress": {k: progress.get(k) for k in ("steps_done", "steps_total", "rows_deleted")},
        "cancelled_by": row.get("cancelled_by_email"), "cancelled_at": row.get("cancelled_at"),
        "confirmed_by": row.get("confirmed_by_email"), "confirmed_at": row.get("confirmed_at"),
    }


def admin_count(db) -> int:
    """The administrators who can confirm: those the platform pages would let in, not every address on the list."""
    from services.platform_admins import administrators_who_can_act
    return administrators_who_can_act(db)


def get(db, request_id: str) -> dict:
    rows = (db.table("platform_purge_requests")
            .select("id, target_firm_id, firm_name, requested_by_auth_id, requested_by_email, requested_at, wipe_after, status, "
                    "cancelled_by_email, cancelled_at, confirmed_by_email, confirmed_at, outcome, progress, last_step_at, failure, "
                    "erase_after, sign_ins")
            .eq("id", request_id).limit(1).execute().data or [])
    if not rows:
        raise PurgeRefused(404, NOT_FOUND)
    return rows[0]


def list_requests(db, *, now: datetime, recent: int = 20) -> dict:
    """The requests still open (waiting, scheduled, under way or stopped part-way), oldest first, and the most recent that ended, newest
    first."""
    still_open = (db.table("platform_purge_requests")
                  .select("id, target_firm_id, firm_name, requested_by_auth_id, requested_by_email, requested_at, wipe_after, "
                          "status, cancelled_by_email, cancelled_at, confirmed_by_email, confirmed_at, outcome, progress, "
                          "last_step_at, failure, erase_after")
                  .in_("status", list(OPEN))
                  .order("requested_at").order("id").execute().data or [])
    ended = (db.table("platform_purge_requests")
             .select("id, target_firm_id, firm_name, requested_by_auth_id, requested_by_email, requested_at, wipe_after, status, "
                     "cancelled_by_email, cancelled_at, confirmed_by_email, confirmed_at, outcome, progress, last_step_at, failure, "
                     "erase_after")
             .in_("status", ["cancelled", "wiped"])
             .order("requested_at", desc=True).order("id").limit(recent).execute().data or [])
    return {"open": [_view(r, now=now) for r in still_open], "ended": [_view(r, now=now) for r in ended]}


def request(db, firm: Mapping, *, admin: Mapping, typed_name: object, now: datetime) -> dict:
    """Ask for a firm to be deleted permanently. Nothing is deleted; the request waits 24 hours and may be cancelled."""
    if not name_matches(typed_name, firm.get("name")):
        raise PurgeRefused(422, NAME_MISMATCH)
    still_open = (db.table("platform_purge_requests").select("id").eq("target_firm_id", str(firm["id"])).in_("status", list(OPEN))
                  .limit(1).execute().data or [])
    if still_open:
        raise PurgeRefused(409, ONE_WAITING)
    row = {"target_firm_id": str(firm["id"]), "firm_name": firm.get("name"), "requested_by_auth_id": admin.get("auth_user_id"),
           "requested_by_email": admin.get("email"), "requested_at": now.isoformat(), "wipe_after": (now + WAIT).isoformat(),
           "status": "waiting"}
    try:
        made = db.table("platform_purge_requests").insert(row).execute().data or [row]
    except Exception as e:                                       # noqa: BLE001 - only the one-waiting index is answered in words
        if "uq_platform_purge_requests_one_open_per_firm" in str(e) or "23505" in str(e):
            raise PurgeRefused(409, ONE_WAITING) from None
        raise
    return _view({**row, **made[0]}, now=now)


def cancel(db, request_id: str, *, admin: Mapping, now: datetime) -> dict:
    """Cancel a waiting request, or a confirmed one in its thirty minutes (POST-A-701). It stays on the record with who cancelled it and
    when (and, for a confirmed one, who confirmed it)."""
    row = get(db, request_id)
    if row.get("status") not in CANCELLABLE:
        raise PurgeRefused(409, "This delete has begun or ended, so there is nothing to cancel.")
    rows = (db.table("platform_purge_requests")
            .update({"status": "cancelled", "cancelled_by_auth_id": admin.get("auth_user_id"),
                     "cancelled_by_email": admin.get("email"), "cancelled_at": now.isoformat()})
            .eq("id", request_id).eq("status", str(row.get("status"))).execute().data or [])
    if not rows:
        raise PurgeRefused(409, "This request changed while you were looking at it. Refresh the page.")
    return _view({**row, **rows[0]}, now=now)


def may_confirm(db, row: Mapping, *, admin: Mapping, typed_name: object, now: datetime) -> str:
    """Every refusal a confirmation can meet, in the order a person can do something about it. Answers "start" for a waiting request
    after its wait, "begin" for a confirmed delete whose thirty minutes have passed with nothing begun, or "resume" for a delete that
    stopped part-way (failed, or running with no step for two minutes); the last two need the name typed again and no second wait.
    Raises PurgeRefused otherwise."""
    status = row.get("status")
    if status == "scheduled":
        erase_after = _parse(row.get("erase_after"))
        if erase_after is None or now < erase_after:
            raise PurgeRefused(409, SCHEDULED.format(when=ist_words(erase_after) if erase_after else "its time"))
        if not name_matches(typed_name, row.get("firm_name")):
            raise PurgeRefused(422, NAME_MISMATCH)
        return "begin"
    if status == "running" and not _stale(row, now=now):
        raise PurgeRefused(409, UNDER_WAY)
    if status == "failed" or (status == "running" and _stale(row, now=now)):
        if not name_matches(typed_name, row.get("firm_name")):
            raise PurgeRefused(422, NAME_MISMATCH)
        return "resume"
    if status != "waiting":
        raise PurgeRefused(409, "This request is no longer waiting, so it cannot be confirmed.")
    wipe_after = _parse(row.get("wipe_after"))
    if wipe_after is None or now < wipe_after:
        when = ist_words(wipe_after) if wipe_after else "its 24 hours are up"
        raise PurgeRefused(409, f"This request is still in its 24-hour wait and can be confirmed from {when}. Nothing has been "
                                "deleted.")
    if not name_matches(typed_name, row.get("firm_name")):
        raise PurgeRefused(422, NAME_MISMATCH)
    if admin_count(db) >= 2 and str(admin.get("auth_user_id")) == str(row.get("requested_by_auth_id")):
        raise PurgeRefused(403, SAME_ADMIN)
    return "start"


def confirm(db, request_id: str, *, admin: Mapping, typed_name: object, now: datetime,
            prepare: Callable[[Mapping], Any], start: Callable[[Mapping, Any, bool], None],
            scheduled: Callable[[Mapping], None]) -> dict:
    """Confirm a waiting request after its wait, begin a confirmed one whose thirty minutes have passed, or carry on a delete that
    stopped part-way.

    A FIRST confirmation SCHEDULES the delete (POST-A-701): it records who confirmed it and when, and `erase_after` thirty minutes on,
    moving the request only from `waiting` (so a second confirmation that raced the first records nothing), then calls
    `scheduled(row)` (the router mails the firm's people and sets a timer that calls `begin`). Nothing is deleted, and the request can
    still be cancelled. A confirmation of a scheduled request whose time has passed with nothing begun begins it at once, through
    `begin`; one of a delete that stopped part-way carries it on, as before."""
    row = get(db, request_id)
    how = may_confirm(db, row, admin=admin, typed_name=typed_name, now=now)
    if how == "start":
        # The columns are written out in the call, so the column guard reads each of them (tests/test_backend_columns_exist_pg.py).
        by, email, at, due = admin.get("auth_user_id"), admin.get("email"), now.isoformat(), (now + ERASE_WINDOW).isoformat()
        rows = (db.table("platform_purge_requests").update({
                    "status": "scheduled", "confirmed_by_auth_id": by, "confirmed_by_email": email, "confirmed_at": at,
                    "erase_after": due, "failure": None})
                .eq("id", request_id).eq("status", "waiting").execute().data or [])
        if not rows:
            raise PurgeRefused(409, "This request changed while you were looking at it. Refresh the page.")
        made = {**row, **rows[0], "status": "scheduled", "confirmed_by_auth_id": by, "confirmed_by_email": email,
                "confirmed_at": at, "erase_after": due, "failure": None}
        scheduled(made)
        return _view(made, now=now) | {"scheduled": True}
    if how == "begin":
        return begin(db, request_id, now=now, prepare=prepare, start=start)
    claim = {"status": "running", "failure": None, "last_step_at": now.isoformat()}
    rows = (db.table("platform_purge_requests").update(claim)
            .eq("id", request_id).eq("status", str(row.get("status"))).execute().data or [])
    if not rows:
        raise PurgeRefused(409, "This request changed while you were looking at it. Refresh the page.")
    claimed = {**row, **rows[0], **claim}
    start(claimed, None, True)
    return _view(claimed, now=now) | {"started": True}


def begin(db, request_id: str, *, now: datetime, prepare: Callable[[Mapping], Any],
          start: Callable[[Mapping, Any, bool], None]) -> dict:
    """Begin a scheduled delete whose thirty minutes have passed (the router's timer, or a confirmation after a restart).

    CLAIMED first (`running`, moved only from `scheduled` and only once `erase_after` has passed, so a cancel that came first wins and
    nothing is begun early). Then `prepare(row)` (the router reads the firm's sign-ins and marks its people as closed); a `prepare` that
    raises gives the request back (`waiting`, the confirmation cleared) and the error goes on: nothing was deleted. Then
    `start(row, prepared, False)` carries the delete out."""
    row = get(db, request_id)
    erase_after = _parse(row.get("erase_after"))
    if row.get("status") != "scheduled" or erase_after is None or now < erase_after:
        raise PurgeRefused(409, "This delete is not due to begin, or was cancelled.")
    stamp = now.isoformat()
    rows = (db.table("platform_purge_requests").update({"status": "running", "failure": None, "last_step_at": stamp})
            .eq("id", request_id).eq("status", "scheduled").lte("erase_after", stamp).execute().data or [])
    if not rows:
        raise PurgeRefused(409, "This delete is not due to begin, or was cancelled.")
    claimed = {**row, **rows[0], "status": "running", "failure": None, "last_step_at": stamp}
    try:
        prepared = prepare(claimed)
    except Exception:
        give_back(db, request_id, failure=None)
        raise
    start(claimed, prepared, False)
    return _view(claimed, now=now) | {"started": True}


def due(db, *, now: datetime) -> list[dict]:
    """Every scheduled request, with when it is due: the timers the router sets again after a restart."""
    return (db.table("platform_purge_requests").select("id, erase_after, confirmed_by_auth_id, confirmed_by_email")
            .eq("status", "scheduled").order("erase_after").execute().data or [])


def keep_sign_ins(db, request_id: str, sign_ins: list[dict]) -> None:
    """Hold the firm's sign-ins on the request while the delete runs (its rows are gone once it has)."""
    db.table("platform_purge_requests").update({"sign_ins": sign_ins}).eq("id", request_id).execute()


def forget_sign_ins(db, request_id: str) -> None:
    """Clear them once the people are told and their accounts removed: the record of a purge keeps no address of those it removed."""
    db.table("platform_purge_requests").update({"sign_ins": None}).eq("id", request_id).execute()


def give_back(db, request_id: str, *, failure: Optional[str]) -> None:
    """Return a running request to waiting, its confirmation cleared: nothing of the firm was deleted."""
    (db.table("platform_purge_requests")
     .update({"status": "waiting", "confirmed_by_auth_id": None, "confirmed_by_email": None, "confirmed_at": None,
              "erase_after": None, "sign_ins": None, "failure": failure})
     .eq("id", request_id).eq("status", "running").execute())


def finished(db, request_id: str, *, outcome: Mapping) -> None:
    """Record a delete whose every step is done: `wiped`, with what was removed."""
    (db.table("platform_purge_requests").update({"status": "wiped", "outcome": dict(outcome or {}), "failure": None})
     .eq("id", request_id).eq("status", "running").execute())


def stopped(db, request_id: str, *, deleted_any: bool, progress: Mapping) -> str:
    """Record a delete that stopped before its last step, in words: back to `waiting` when nothing was removed, `failed` with how far
    it got when something was. Answers the sentence recorded."""
    if not deleted_any:
        give_back(db, request_id, failure=NOTHING_DELETED)
        return NOTHING_DELETED
    sentence = part_deleted(progress)
    (db.table("platform_purge_requests").update({"status": "failed", "failure": sentence})
     .eq("id", request_id).eq("status", "running").execute())
    return sentence

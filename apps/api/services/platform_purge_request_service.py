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
      purge itself is the caller's (`routers/platform._purge`), handed in, so this module decides WHETHER and the router does it; the
      request then records `wiped` with what was removed, and a purge that fails leaves it waiting (the firm is whole).
    * The fresh code is the route's (`require_platform_admin_mfa`, a code entered in the last few minutes), for the request, the
      cancel and the confirmation alike.

WHAT IT DOES NOT DO
    Nothing here runs by itself: no job, sweep or timer confirms a request. It never deletes a firm whose request is not waiting.
"""
from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any, Callable, Mapping, Optional

from core.ist_clock import IST

#: How long a request waits before it may be confirmed. Migration 792's CHECK holds the same figure.
WAIT = timedelta(hours=24)

NOT_FOUND = "Permanent-delete request not found."
NAME_MISMATCH = ("The name typed is not this firm's name. Type the firm's name exactly as it is shown, to confirm which firm is to "
                 "be deleted.")
ONE_WAITING = ("A permanent delete of this firm has already been asked for and is waiting. Confirm or cancel that one; nothing "
               "is deleted until it is confirmed after its wait.")
SAME_ADMIN = ("You asked for this permanent delete, so another platform administrator must confirm it. Nothing has been deleted.")

# Every read below names its columns in a literal: `tests/test_backend_columns_exist_pg.py` checks each `.select()` against the real
# schema and cannot read a name built elsewhere, so a shared constant would be a reference nobody checks.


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


def _view(row: Mapping, *, now: datetime) -> dict:
    wipe_after = _parse(row.get("wipe_after"))
    waiting = row.get("status") == "waiting"
    return {
        "id": row.get("id"), "firm_id": row.get("target_firm_id"), "firm_name": row.get("firm_name"),
        "status": row.get("status"), "requested_by": row.get("requested_by_email"), "requested_at": row.get("requested_at"),
        "wipe_after": row.get("wipe_after"), "wipe_after_words": ist_words(wipe_after) if wipe_after else None,
        "can_confirm_now": bool(waiting and wipe_after and now >= wipe_after),
        "cancelled_by": row.get("cancelled_by_email"), "cancelled_at": row.get("cancelled_at"),
        "confirmed_by": row.get("confirmed_by_email"), "confirmed_at": row.get("confirmed_at"),
    }


def admin_count(db) -> int:
    return len(db.table("platform_admins").select("auth_user_id").execute().data or [])


def get(db, request_id: str) -> dict:
    rows = (db.table("platform_purge_requests")
            .select("id, target_firm_id, firm_name, requested_by_auth_id, requested_by_email, requested_at, wipe_after, status, "
                    "cancelled_by_email, cancelled_at, confirmed_by_email, confirmed_at, outcome")
            .eq("id", request_id).limit(1).execute().data or [])
    if not rows:
        raise PurgeRefused(404, NOT_FOUND)
    return rows[0]


def list_requests(db, *, now: datetime, recent: int = 20) -> dict:
    """The requests that are waiting, oldest first, and the most recent that ended, newest first."""
    waiting = (db.table("platform_purge_requests")
               .select("id, target_firm_id, firm_name, requested_by_auth_id, requested_by_email, requested_at, wipe_after, status, "
                       "cancelled_by_email, cancelled_at, confirmed_by_email, confirmed_at, outcome")
               .eq("status", "waiting")
               .order("requested_at").order("id").execute().data or [])
    ended = (db.table("platform_purge_requests")
             .select("id, target_firm_id, firm_name, requested_by_auth_id, requested_by_email, requested_at, wipe_after, status, "
                     "cancelled_by_email, cancelled_at, confirmed_by_email, confirmed_at, outcome")
             .neq("status", "waiting")
             .order("requested_at", desc=True).order("id").limit(recent).execute().data or [])
    return {"waiting": [_view(r, now=now) for r in waiting], "ended": [_view(r, now=now) for r in ended]}


def request(db, firm: Mapping, *, admin: Mapping, typed_name: object, now: datetime) -> dict:
    """Ask for a firm to be deleted permanently. Nothing is deleted; the request waits 24 hours and may be cancelled."""
    if not name_matches(typed_name, firm.get("name")):
        raise PurgeRefused(422, NAME_MISMATCH)
    waiting = (db.table("platform_purge_requests").select("id").eq("target_firm_id", str(firm["id"])).eq("status", "waiting")
               .limit(1).execute().data or [])
    if waiting:
        raise PurgeRefused(409, ONE_WAITING)
    row = {"target_firm_id": str(firm["id"]), "firm_name": firm.get("name"), "requested_by_auth_id": admin.get("auth_user_id"),
           "requested_by_email": admin.get("email"), "requested_at": now.isoformat(), "wipe_after": (now + WAIT).isoformat(),
           "status": "waiting"}
    try:
        made = db.table("platform_purge_requests").insert(row).execute().data or [row]
    except Exception as e:                                       # noqa: BLE001 - only the one-waiting index is answered in words
        if "uq_platform_purge_requests_one_waiting_per_firm" in str(e) or "23505" in str(e):
            raise PurgeRefused(409, ONE_WAITING) from None
        raise
    return _view({**row, **made[0]}, now=now)


def cancel(db, request_id: str, *, admin: Mapping, now: datetime) -> dict:
    """Cancel a waiting request. It stays on the record with who cancelled it and when."""
    row = get(db, request_id)
    if row.get("status") != "waiting":
        raise PurgeRefused(409, "This request is no longer waiting, so there is nothing to cancel.")
    rows = (db.table("platform_purge_requests")
            .update({"status": "cancelled", "cancelled_by_auth_id": admin.get("auth_user_id"),
                     "cancelled_by_email": admin.get("email"), "cancelled_at": now.isoformat()})
            .eq("id", request_id).eq("status", "waiting").execute().data or [])
    if not rows:
        raise PurgeRefused(409, "This request changed while you were looking at it. Refresh the page.")
    return _view({**row, **rows[0]}, now=now)


def may_confirm(db, row: Mapping, *, admin: Mapping, typed_name: object, now: datetime) -> None:
    """Every refusal a confirmation can meet, in the order a person can do something about it. Raises PurgeRefused or returns."""
    if row.get("status") != "waiting":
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


def confirm(db, request_id: str, *, admin: Mapping, typed_name: object, now: datetime,
            purge: Callable[[str], dict]) -> dict:
    """Confirm a waiting request after its wait, and carry it out: `purge(firm_id)` deletes the firm (the router's own purge) and
    answers what it removed. The request then records `wiped` with that answer. A purge that raises leaves the request WAITING and
    the error goes to the route: the purge is one database transaction (`platform_purge_firm`), so a failure leaves the firm whole,
    and the administrator can confirm again without a second day's wait. (Migration 792 allows a `failed` status for the day a purge
    can fail part-way; nothing writes it today.) The status is moved only from `waiting`, so a second confirmation that raced the
    first records nothing over it."""
    row = get(db, request_id)
    may_confirm(db, row, admin=admin, typed_name=typed_name, now=now)
    who = {"confirmed_by_auth_id": admin.get("auth_user_id"), "confirmed_by_email": admin.get("email"),
           "confirmed_at": now.isoformat()}
    removed: Any = purge(str(row["target_firm_id"]))
    rows = (db.table("platform_purge_requests").update({**who, "status": "wiped", "outcome": removed or {}})
            .eq("id", request_id).eq("status", "waiting").execute().data or [])
    return _view({**row, **(rows[0] if rows else {**who, "status": "wiped"})}, now=now) | {"removed": removed}

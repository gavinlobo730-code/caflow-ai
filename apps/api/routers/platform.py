"""
Platform Admin API — /api/platform.

Cross-tenant visibility + control for the PracticeSync owner. Every endpoint is
gated by the platform_admins allowlist (require_platform_admin), uses the
service-role DB client (intentionally bypassing firm RLS), and audits every
mutation. This router is intentionally NOT part of firm RBAC.

Scope: list firms + stats, view a firm + its users, suspend / unsuspend, SOFT delete,
and a PERMANENT delete, which is asked for, waits 24 hours and is carried out only when an
administrator confirms it (POST-B-350): irreversible, behind a typed firm name and a fresh
authenticator code each time. No billing, impersonation, or cross-firm data editing. Its one
caller is the separate administration site (apps/platform-admin): the product's own platform
page left it on 24-12-2026 (POST-B-351).

CLOSING A FIRM SIGNS ITS PEOPLE OUT (POST-A-482, POST-A-499). Suspend and soft delete change
`firms.is_active` / `deleted_at`, which the API reads (`core/auth`: "Firm suspended",
"Firm unavailable") a few seconds later, and ALSO stamp `users.sessions_revoked_at` for
every member of the firm, so a token the person already holds is refused 401 even after
the firm is reopened (`core/auth_time` says why `iat` alone would not hold). Unsuspending
does not undo it: people sign in again. A PERMANENT delete stamps nothing, because it deletes
the members' `users` rows, which is where that stamp lives: it writes a row in
`closed_account_markers` (migration 772) for each member BEFORE the purge, and `core/auth`
answers a session older than the marker from that row.
"""
from typing import cast
import logging
import threading
import time
from datetime import datetime, timezone
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from models.common import api_response
from middleware.platform_auth import require_platform_admin, require_platform_admin_mfa, is_platform_admin
from core.supabase_client import get_service_supabase
from services.audit_service import log_event
from services import platform_notice
from services import platform_purge_request_service as purge_requests
from services import firm_closure_notice

router = APIRouter(prefix="/api/platform", tags=["platform"])
_logger = logging.getLogger("caflow.platform")


class SuspendBody(BaseModel):
    reason: str


def _end_sessions(db, firm_id: str) -> int:
    """Stamp `sessions_revoked_at` on every member of the firm, through the service client and naming the firm, and
    return how many were stamped. Raises on a failed write: a closure that leaves the people signed in has not done
    what it says."""
    now = datetime.now(timezone.utc).isoformat()
    res = db.table("users").update({"sessions_revoked_at": now}).eq("firm_id", firm_id).execute()
    # The list of who is signed in where (POST-A-486) is told too, so a closed firm's people are not listed as signed in for forty
    # minutes. Best-effort: the stamp above is what ends the sessions, and before migration 765 is applied there is no such table.
    try:
        db.table("login_sessions").update({"ended_at": now, "ended_how": "forced"}).eq("firm_id", firm_id).is_("ended_at", "null").execute()
    except Exception:                                    # noqa: BLE001
        logging.getLogger("caflow.platform").warning("could not close the session rows of firm %s", firm_id, exc_info=True)
    return len(res.data or [])


def _mark_closed_accounts(db, firm_id: str) -> list[str]:
    """Write a marker for every member of the firm BEFORE it is purged, and return whose (POST-A-499).

    The purge deletes the members' `users` rows, which is where `sessions_revoked_at` lives, and leaves the sign-in accounts: a person
    who held a session then reached "User not found in firm" and the new-practice wizard, signed out of nothing and told nothing. The
    marker survives the row: `core/auth.get_current_user` reads it on that path and answers a session that began before it 403 "Firm
    unavailable", which the browser turns into a sign-out and a sentence. A platform administrator is left out, because their access to
    the platform page survives the purge of their own firm by design (`purge_firm`'s docstring). Raises when the markers cannot be
    written: a purge that leaves its people sent to the wizard has not done what the screen says, so the firm is left whole instead."""
    members = db.table("users").select("auth_user_id").eq("firm_id", firm_id).execute().data or []
    people = {str(m["auth_user_id"]): m for m in members if m.get("auth_user_id")}          # one per sign-in account
    if not people:
        return []
    admins = db.table("platform_admins").select("auth_user_id").in_("auth_user_id", sorted(people)).execute().data or []
    admin_ids = {str(a["auth_user_id"]) for a in admins}
    to_mark = [m for i, m in people.items() if i not in admin_ids]
    if not to_mark:
        return []
    now = datetime.now(timezone.utc).isoformat()
    # The payload is written out at the call, naming the SIGN-IN id each member row carries: the backend's schema guard reads a payload
    # only when it is a literal at the call, and the person-column guard reads which kind of id the column is given from this value.
    db.table("closed_account_markers").upsert(
        [{"auth_user_id": m["auth_user_id"], "closed_at": now, "closed_how": "firm_purged"} for m in to_mark],
        on_conflict="auth_user_id").execute()
    return [str(m["auth_user_id"]) for m in to_mark]


def _unmark_closed_accounts(db, auth_user_ids: list[str]) -> None:
    """Take back the markers of a purge that did not happen, best effort (POST-A-499).

    A marker says "this account's firm was permanently deleted at this instant", and a purge that failed after the markers were
    written has made that false. It is read only for an account with no member row, so a leftover would mislabel a person removed from
    their firm later as someone whose firm was deleted; this removes it, and logs rather than raises when it cannot, because the
    failure that matters is the purge's, which is re-raised by the caller."""
    if not auth_user_ids:
        return
    try:
        db.table("closed_account_markers").delete().in_("auth_user_id", auth_user_ids).execute()
    except Exception:                                    # noqa: BLE001 — logged; the purge's own failure is what the caller raises
        _logger.exception("could not take back the closed-account markers of a purge that failed (%d accounts)", len(auth_user_ids))


def _count(db, table: str, **eq) -> int:
    """How many rows match; a value of None asks for the rows where that column holds nothing."""
    q = db.table(table).select("id", count="exact").limit(1)
    for k, v in eq.items():
        q = q.is_(k, None) if v is None else q.eq(k, v)
    return q.execute().count or 0


#: Who is in a firm: somebody removed from its team is not (POST-A-924).
_IN_THE_FIRM = {"deleted_at": None}


def _firm_status(firm: dict) -> str:
    if firm.get("deleted_at"):
        return "deleted"
    return "active" if firm.get("is_active", True) else "suspended"


# ─── Identity / gating ───────────────────────────────────────────────────────
@router.get("/me")
def me(ctx: dict = Depends(is_platform_admin)):
    """UI gating — non-failing; returns whether the caller is a platform admin."""
    return api_response(True, {"is_platform_admin": ctx.get("is_platform_admin", False),
                               "second_factor_needed": ctx.get("second_factor_needed", False)})


# ─── Stats ───────────────────────────────────────────────────────────────────
@router.get("/stats")
def stats(_admin: dict = Depends(require_platform_admin)):
    """The figures at the top of the platform page. A deleted firm (its records are kept) is counted on its own and in nothing else: the
    total, the people and the clients are those of the firms that are there."""
    db = get_service_supabase()
    firms = db.table("firms").select("id, is_active, deleted_at").execute().data or []
    here = [f for f in firms if not f.get("deleted_at")]
    gone = [f["id"] for f in firms if f.get("deleted_at")]
    active = sum(1 for f in here if f.get("is_active", True))
    return api_response(True, {
        "total_firms": len(here),
        "active_firms": active,
        "suspended_firms": len(here) - active,
        "deleted_firms": len(gone),
        "total_users": _count(db, "users", **_IN_THE_FIRM) - sum(_count(db, "users", firm_id=i, **_IN_THE_FIRM) for i in gone),
        "total_clients": _count(db, "clients", is_internal=False) - sum(_count(db, "clients", is_internal=False, firm_id=i) for i in gone),
    })


# ─── Firms ───────────────────────────────────────────────────────────────────
@router.get("/firms")
def list_firms(_admin: dict = Depends(require_platform_admin)):
    db = get_service_supabase()
    firms = (db.table("firms").select("id, name, created_at, is_active, deleted_at")
             .order("created_at", desc=True).execute().data or [])
    out = []
    for f in firms:
        out.append({
            "id": f["id"],
            "name": f.get("name"),
            "created_at": f.get("created_at"),
            "users": _count(db, "users", firm_id=f["id"], **_IN_THE_FIRM),
            "clients": _count(db, "clients", firm_id=f["id"], is_internal=False),
            "status": _firm_status(f),
        })
    return api_response(True, out)


@router.get("/firms/{firm_id}")
def firm_detail(firm_id: str, _admin: dict = Depends(require_platform_admin)):
    db = get_service_supabase()
    firm = db.table("firms").select("*").eq("id", firm_id).maybe_single().execute().data
    if not firm:
        raise HTTPException(status_code=404, detail="Firm not found")
    return api_response(True, {
        "id": firm["id"],
        "name": firm.get("name"),
        "email": firm.get("email"),
        "created_at": firm.get("created_at"),
        "status": _firm_status(firm),
        "users": _count(db, "users", firm_id=firm_id, **_IN_THE_FIRM),
        "clients": _count(db, "clients", firm_id=firm_id, is_internal=False),
    })


@router.get("/firms/{firm_id}/users")
def firm_users(firm_id: str, _admin: dict = Depends(require_platform_admin)):
    db = get_service_supabase()
    rows = (db.table("users").select("full_name, email, role, is_active")
            .eq("firm_id", firm_id).is_("deleted_at", None).order("role").execute().data or [])
    return api_response(True, [{
        "name": r.get("full_name"),
        "email": r.get("email"),
        "role": r.get("role"),
        "status": "active" if r.get("is_active", True) else "inactive",
    } for r in rows])


# ─── What has been done on the platform pages (POST-B-351) ────────────────────
@router.get("/activity")
def activity(_admin: dict = Depends(require_platform_admin)):
    """The last fifty platform sign-ins and actions, newest first, from `platform_audit`: what the mails said, kept
    where the platform pages can show it, so a sign-in nobody remembers is seen on the page as well as in the inbox."""
    db = get_service_supabase()
    rows = (db.table("platform_audit").select("action, firm_name, actor_email, metadata, created_at")
            .order("created_at", desc=True).order("id", desc=True).limit(50).execute().data or [])
    return api_response(True, [{
        "action": r.get("action"),
        "firm_name": r.get("firm_name"),
        "by": r.get("actor_email"),
        "address": (r.get("metadata") or {}).get("address"),
        "mailed": (r.get("metadata") or {}).get("mailed"),
        "at": r.get("created_at"),
    } for r in rows])


# ─── Suspend / unsuspend / soft-delete ──────────────────────────────────────
@router.post("/firms/{firm_id}/suspend")
def suspend_firm(firm_id: str, body: SuspendBody,
                 admin: dict = Depends(require_platform_admin_mfa)):
    if not body.reason or not body.reason.strip():
        raise HTTPException(status_code=400, detail="A reason is required to suspend a firm.")
    db = get_service_supabase()
    firm = db.table("firms").select("id, name, is_active").eq("id", firm_id).maybe_single().execute().data
    if not firm:
        raise HTTPException(status_code=404, detail="Firm not found")
    # The sessions are ended FIRST: a stamp that fails then leaves the firm open and the request refused, to be tried again,
    # and not a closed firm with people still signed in and no audit row (found by the independent review of this change).
    signed_out = _end_sessions(db, firm_id)
    db.table("firms").update({"is_active": False}).eq("id", firm_id).execute()
    log_event(firm_id, "firm", firm_id, "platform_suspend",
              actor_id=admin.get("auth_user_id"), actor_email=admin.get("email"),
              metadata={"reason": body.reason.strip(), "sessions_ended": signed_out})
    platform_notice.later(platform_notice.note_action, admin, "platform_suspend", firm_id, firm.get("name"),
                              f"Reason given: {body.reason.strip()}. {platform_notice.signed_out_words(signed_out)}")
    return api_response(True, {"firm_id": firm_id, "status": "suspended", "sessions_ended": signed_out})


@router.post("/firms/{firm_id}/unsuspend")
def unsuspend_firm(firm_id: str, admin: dict = Depends(require_platform_admin_mfa)):
    """Open a suspended firm again. It asks for a fresh authenticator code like the suspension it undoes: letting a firm's people back in is
    as much a decision as shutting them out."""
    db = get_service_supabase()
    firm = db.table("firms").select("id, name, deleted_at").eq("id", firm_id).maybe_single().execute().data
    if not firm:
        raise HTTPException(status_code=404, detail="Firm not found")
    if firm.get("deleted_at"):
        raise HTTPException(status_code=409, detail="Cannot unsuspend a deleted firm.")
    db.table("firms").update({"is_active": True}).eq("id", firm_id).execute()
    log_event(firm_id, "firm", firm_id, "platform_unsuspend",
              actor_id=admin.get("auth_user_id"), actor_email=admin.get("email"))
    platform_notice.later(platform_notice.note_action, admin, "platform_unsuspend", firm_id, firm.get("name"))
    return api_response(True, {"firm_id": firm_id, "status": "active"})


@router.delete("/firms/{firm_id}")
def soft_delete_firm(firm_id: str, admin: dict = Depends(require_platform_admin_mfa)):
    db = get_service_supabase()
    firm = db.table("firms").select("id, name").eq("id", firm_id).maybe_single().execute().data
    if not firm:
        raise HTTPException(status_code=404, detail="Firm not found")
    # SOFT delete only — records are preserved. Sessions first, for the reason in suspend_firm.
    signed_out = _end_sessions(db, firm_id)
    db.table("firms").update({
        "deleted_at": datetime.now(timezone.utc).isoformat(),
        "is_active": False,
    }).eq("id", firm_id).execute()
    log_event(firm_id, "firm", firm_id, "platform_delete",
              actor_id=admin.get("auth_user_id"), actor_email=admin.get("email"),
              metadata={"sessions_ended": signed_out})
    platform_notice.later(platform_notice.note_action, admin, "platform_delete", firm_id, firm.get("name"),
                              platform_notice.signed_out_words(signed_out))
    return api_response(True, {"firm_id": firm_id, "status": "deleted", "sessions_ended": signed_out})


#: The most calls one delete may make to the database before it is called stopped: far more than a firm's steps need.
_MOST_STEP_CALLS = 20000


def _spawn(fn) -> None:
    """Run a permanent delete in the background, so the confirmation answers at once and the page shows its progress. Tests run it in
    place."""
    threading.Thread(target=fn, daemon=True, name="platform-purge").start()


def _mark_for_purge(db, firm_id: str) -> list[str]:
    """Before anything of a firm is deleted, mark its people as closed (POST-A-499), and answer whose markers were written. A firm
    that is not there is a 404 and a marker that cannot be written a 503 in words; either way nothing is deleted."""
    firm = db.table("firms").select("id, name").eq("id", firm_id).maybe_single().execute().data
    if not firm:
        raise HTTPException(status_code=404, detail="Firm not found")
    try:
        return _mark_closed_accounts(db, firm_id)
    except Exception as exc:                             # noqa: BLE001 — logged here; the firm is left whole and the person told
        _logger.exception("could not mark the members of firm %s as closed; the purge was not run", firm_id)
        raise HTTPException(status_code=503, detail=(
            "The firm's people could not be marked as closed just now, so nothing was deleted. Please try again in a moment.")) from exc


def _purge_steps(db, firm_id: str, firm_name: object, admin: dict, request_id: str, *, marked: list[str],
                 resume: bool = False) -> dict:
    """Carry out a permanent delete a few steps at a time (POST-A-700, migration 822): `platform_purge_firm_step` is called until it
    says every step is done, each call one transaction well inside the database's time limit, recording on the request how far it
    got. Removes the firm and ALL of its data (users rows, clients, every firm-scoped table and the rows that hang from them), with
    foreign keys and triggers off inside each step, as migration 817's single call did. Auth login accounts are intentionally left
    intact (so the platform admin's own access survives purging their firm).

    A step that fails raises PurgeStopped, saying whether any step had deleted anything; when none had, the markers written for this
    delete are taken back, because the firm is whole. Once every step is done the firm's stored files are removed, the owner told and
    the platform audit row written; none of those raises, because the firm is gone either way and the request must say so."""
    last: dict = {"deleted_any": resume}
    try:
        for _ in range(_MOST_STEP_CALLS):
            last = dict(db.rpc("platform_purge_firm_step", {"p_request_id": request_id}).execute().data or {})
            if last.get("done"):
                break
        else:
            raise RuntimeError("the permanent delete did not finish in the most calls allowed")
    except Exception as exc:
        deleted = bool(resume or last.get("deleted_any"))
        if not deleted:
            _unmark_closed_accounts(db, marked)          # the firm is still whole, so nobody of it is "closed"
        raise purge_requests.PurgeStopped(deleted, last) from exc
    removed = {k: last.get(k) for k in ("firm_id", "clients_deleted", "users_deleted", "dependent_rows_deleted")}
    # The firm's stored files, which the steps name and leave to the storage door (migration 817, POST-A-694). Removed after every
    # database step committed, so a failed delete never leaves records pointing at files that are gone; a file that could not be
    # removed is counted, logged and recorded below, never reported as removed.
    files_removed, files_left = _remove_stored_files(firm_id, last.get("files") or [])
    removed["files_removed"], removed["files_not_removed"] = files_removed, files_left
    platform_notice.later(platform_notice.note_action, admin, "platform_purge", firm_id, firm_name,
                          f"{len(marked)} people were told their firm is closed.", record=False)
    # Durable platform-level audit, written AFTER the delete so it is not swept away with the firm's own audit rows.
    try:
        db.table("platform_audit").insert({
            "action": "platform_purge",
            "target_firm_id": firm_id,
            "firm_name": firm_name,
            "actor_auth_user_id": admin.get("auth_user_id"),
            "actor_email": admin.get("email"),
            "metadata": {**removed, "people_marked_closed": len(marked), "purge_request_id": request_id},
        }).execute()
    except Exception:                                    # noqa: BLE001 — logged; the firm is gone and the request records it
        _logger.exception("the platform audit row of the purge of firm %s could not be written", firm_id)
        removed["audit_not_written"] = True
    return {"firm_id": firm_id, "status": "purged", "removed": removed, "people_marked_closed": len(marked)}


def _purge(db, firm_id: str, admin: dict, request_id: str) -> dict:
    """PERMANENT (hard) delete — irreversible, in place: the people marked, then every step. The confirmation route does the same in
    two halves (the marking while the person waits, the steps in the background). Gated by aal2 (require_platform_admin_mfa) at the
    route.

    A PURGE ENDS ITS PEOPLE'S SESSIONS BY A MARKER, NOT A STAMP (POST-A-499). The sessions of a closed firm end by a stamp on the
    member's `users` row, and this deletes those rows, so before the purge each member gets a row in `closed_account_markers`
    (migration 772), which survives it. A session that began before the purge is then answered 403 "Firm unavailable" and the
    browser signs the person out and says the firm is closed; a sign-in made after it is not refused, so the person may start a new
    practice with the same login. Platform administrators are not marked. If the markers cannot be written the purge does not run."""
    firm = db.table("firms").select("id, name").eq("id", firm_id).maybe_single().execute().data
    marked = _mark_for_purge(db, firm_id)
    return _purge_steps(db, firm_id, (firm or {}).get("name"), admin, request_id, marked=marked)


#: How often the timer of a scheduled delete looks again (so a cancel is seen and a restart costs at most this much of the wait).
_SCHEDULE_TICK_SECONDS = 15


def _tell_the_firm(firm_id: str, make, firm_name: str, when_words: str) -> None:
    """Mail everyone with a sign-in in the firm (POST-A-701). Never raises: a mail is not a lock."""
    try:
        everyone = firm_closure_notice.people(get_service_supabase(), firm_id)
        firm_closure_notice.tell(everyone, make, firm_name, when_words)
    except Exception:                                    # noqa: BLE001 — logged; the delete's own steps do not wait on mail
        _logger.exception("the people of firm %s could not be told by mail", firm_id)


def _prepare_delete(db, row) -> list[str]:
    """Just before a delete begins: hold the firm's sign-ins on the request (who is told when it is done, whose account is removed),
    then mark its people as closed (POST-A-499). Raises when the markers cannot be written, and the request is given back."""
    firm_id = str(row["target_firm_id"])
    everyone = firm_closure_notice.people(db, firm_id)
    purge_requests.keep_sign_ins(db, str(row["id"]), [p.__dict__ for p in everyone])
    return _mark_for_purge(db, firm_id)


def _after_scheduling(row: dict, admin: dict) -> None:
    """A delete was just confirmed (POST-A-701): tell the firm's people it is erased in thirty minutes, then wait those minutes."""
    _tell_the_firm(str(row["target_firm_id"]), firm_closure_notice.scheduled_mail, str(row.get("firm_name") or ""),
                   purge_requests.ist_words(cast(datetime, purge_requests._parse(row.get("erase_after")))))
    _wait_then_begin(str(row["id"]), admin)


def _wait_then_begin(request_id: str, admin: dict) -> None:
    """The one timer: wait until the confirmed delete's `erase_after`, looking again every few seconds so a cancel ends the wait, then
    begin it in place. A delete that was cancelled, or begun by somebody else, is left alone."""
    db = get_service_supabase()
    while True:
        try:
            row = purge_requests.get(db, request_id)
        except Exception:                                # noqa: BLE001 — logged; the list shows a due delete with a Begin button
            _logger.exception("the timer of permanent-delete request %s could not read it", request_id)
            return
        if row.get("status") != "scheduled":
            return
        erase_after = purge_requests._parse(row.get("erase_after"))
        now = datetime.now(timezone.utc)
        if erase_after is not None and now >= erase_after:
            break
        time.sleep(_SCHEDULE_TICK_SECONDS)
    try:
        purge_requests.begin(db, request_id, now=datetime.now(timezone.utc), prepare=lambda r: _prepare_delete(db, r),
                             start=lambda r, marked, resume: _carry_out(dict(r), admin, marked or [], resume))
    except purge_requests.PurgeRefused:
        return                                           # cancelled at the last moment, or begun elsewhere
    except Exception:                                    # noqa: BLE001 — logged; the request was given back, nothing was deleted
        _logger.exception("the scheduled permanent delete %s could not begin", request_id)


def resume_scheduled_deletes() -> int:
    """After a restart: set the timer again for every confirmed delete still in its thirty minutes (or past them), so a confirmed
    delete is not left waiting on a timer that died with the process. Called from the boot thread; answers how many."""
    try:
        rows = purge_requests.due(get_service_supabase(), now=datetime.now(timezone.utc))
    except Exception:                                    # noqa: BLE001 — logged; the list still offers Begin once it is due
        _logger.exception("the scheduled permanent deletes could not be read at boot")
        return 0
    for row in rows:
        admin = {"auth_user_id": row.get("confirmed_by_auth_id"), "email": row.get("confirmed_by_email")}
        _spawn(lambda rid=str(row["id"]), who=admin: _wait_then_begin(rid, who))
    return len(rows)


def _tell_closed_and_remove_sign_ins(db, request_id: str, firm_name: str) -> dict:
    """After a delete is done (POST-A-701): remove every sign-in tied to the firm that opens nothing else, tell each person, and clear
    the sign-ins held on the request. Never raises: the firm is gone either way."""
    try:
        held = purge_requests.get(db, request_id).get("sign_ins") or []
        everyone = [firm_closure_notice.Person(**p) for p in held if isinstance(p, dict) and p.get("auth_user_id")]
        to_remove, kept = firm_closure_notice.sign_ins_to_remove(db, everyone)
        removed, not_removed = firm_closure_notice.remove_sign_ins(db, to_remove)
        done_words = purge_requests.ist_words(datetime.now(timezone.utc))
        keep = set(kept)
        firm_closure_notice.tell([p for p in everyone if p.auth_user_id not in keep], firm_closure_notice.closed_mail, firm_name,
                                 done_words, sign_in_kept=False)
        firm_closure_notice.tell([p for p in everyone if p.auth_user_id in keep], firm_closure_notice.closed_mail, firm_name,
                                 done_words, sign_in_kept=True)
        purge_requests.forget_sign_ins(db, request_id)
        return {"sign_ins_removed": removed, "sign_ins_not_removed": not_removed, "sign_ins_kept": len(kept)}
    except Exception:                                    # noqa: BLE001 — logged; the delete has committed
        _logger.exception("the people of a deleted firm could not all be told, or their sign-ins removed")
        return {"sign_ins_not_handled": True}


def _carry_out(row: dict, admin: dict, marked: list[str], resume: bool) -> None:
    """The background half of a confirmation: every step, then the request records how it ended, in words (POST-A-700), and the
    firm's people are told and their sign-ins removed (POST-A-701)."""
    db = get_service_supabase()
    request_id, firm_id = str(row["id"]), str(row["target_firm_id"])
    try:
        out = _purge_steps(db, firm_id, row.get("firm_name"), admin, request_id, marked=marked or [], resume=resume)
        out["removed"].update(_tell_closed_and_remove_sign_ins(db, request_id, str(row.get("firm_name") or "")))
        purge_requests.finished(db, request_id, outcome=out["removed"])
    except purge_requests.PurgeStopped as stop:
        _logger.exception("the permanent delete of firm %s stopped before its last step", firm_id)
        purge_requests.stopped(db, request_id, deleted_any=stop.deleted_any, progress=stop.progress)
    except Exception:                                    # noqa: BLE001 — logged; the request says the delete stopped
        _logger.exception("the permanent delete of firm %s stopped", firm_id)
        purge_requests.stopped(db, request_id, deleted_any=resume, progress={})


def _remove_stored_files(firm_id: str, files: list) -> tuple[int, int]:
    """Remove a purged firm's stored files, which `platform_purge_firm` names (migration 817): (removed, not removed).

    Each key goes through the storage door bound to the two-folder place its layout puts it in (`core/storage_door.py`), never a door
    on the whole firm: a client's folder in the firm (`{firm}/{client}/...`, the documents and the year-end packs), the firm's logo
    folder (`logos/{firm}/...`) and a client's shared-report folder (`shared_reports/{client}/...`, for the firm's clients the purge
    read). A key in none of them is not removed and is counted, because the door would refuse it and a guess at its folder could reach
    somebody else's. A batch the storage service refuses is counted and logged, and the purge it follows stands: the records are gone
    either way, and the count says what is left to clear."""
    from core.storage_door import storage_folder
    groups: dict[tuple[str, str, str, str], list[str]] = {}
    left = 0
    for f in files:
        bucket, name = str((f or {}).get("bucket") or ""), str((f or {}).get("name") or "")
        parts = name.split("/")
        if len(parts) > 2 and parts[0] == firm_id and parts[1]:
            place = (bucket, "client", firm_id, parts[1])
        elif len(parts) > 2 and parts[0] == "logos" and parts[1] == firm_id:
            place = (bucket, "logos", "logos", firm_id)
        elif len(parts) > 2 and parts[0] == "shared_reports" and parts[1]:
            place = (bucket, "shared", "shared_reports", parts[1])
        else:
            left += 1
            continue
        groups.setdefault(place, []).append(name)
    gone = 0
    for (bucket, _kind, first, second), names in groups.items():
        for i in range(0, len(names), 100):
            batch = names[i:i + 100]
            try:
                storage_folder(bucket, first, second).remove(batch)
                gone += len(batch)
            except Exception:                            # noqa: BLE001 — counted and logged; the purge has already committed
                left += len(batch)
                _logger.exception("could not remove %d stored files of purged firm %s from %s", len(batch), firm_id, bucket)
    return gone, left


# ─── Permanent delete: asked for, a 24-hour wait, confirmed again (POST-B-350) ──
class PurgeNameBody(BaseModel):
    #: The firm's name, typed: the server compares it with the firm's own, so a page cannot be the only check.
    firm_name: str


def _purge_refused(e: purge_requests.PurgeRefused) -> HTTPException:
    return HTTPException(status_code=e.status_code, detail=e.sentence)


@router.post("/firms/{firm_id}/purge-requests")
def request_purge(firm_id: str, body: PurgeNameBody, admin: dict = Depends(require_platform_admin_mfa)):
    """Ask for a firm to be deleted permanently. A fresh authenticator code (the dependency) and the firm's name typed (here) are
    both checked by the server. NOTHING IS DELETED: the request waits 24 hours, may be cancelled, and is carried out only when an
    administrator confirms it after the wait."""
    db = get_service_supabase()
    firm = db.table("firms").select("id, name").eq("id", firm_id).maybe_single().execute().data
    if not firm:
        raise HTTPException(status_code=404, detail="Firm not found")
    try:
        made = purge_requests.request(db, firm, admin=admin, typed_name=body.firm_name, now=datetime.now(timezone.utc))
    except purge_requests.PurgeRefused as e:
        raise _purge_refused(e) from None
    platform_notice.later(platform_notice.note_action, admin, "platform_purge_requested", firm_id, firm.get("name"),
                          f"It can be confirmed from {made['wipe_after_words']}; it may be cancelled before then.")
    # POST-A-701: everyone with a sign-in in the firm is told now, with the exact time and what to download first.
    _spawn(lambda: _tell_the_firm(firm_id, firm_closure_notice.requested_mail, str(firm.get("name") or ""), made["wipe_after_words"]))
    return api_response(True, made)


@router.get("/purge-requests")
def list_purge_requests(_admin: dict = Depends(require_platform_admin)):
    """The permanent deletes waiting, with when each may be confirmed, and the ones that ended most recently."""
    return api_response(True, purge_requests.list_requests(get_service_supabase(), now=datetime.now(timezone.utc)))


@router.post("/purge-requests/{request_id}/cancel")
def cancel_purge_request(request_id: str, admin: dict = Depends(require_platform_admin_mfa)):
    """Cancel a waiting permanent delete. It stays on the record with who cancelled it and when."""
    db = get_service_supabase()
    try:
        out = purge_requests.cancel(db, request_id, admin=admin, now=datetime.now(timezone.utc))
    except purge_requests.PurgeRefused as e:
        raise _purge_refused(e) from None
    platform_notice.later(platform_notice.note_action, admin, "platform_purge_cancelled", out.get("firm_id"), out.get("firm_name"))
    return api_response(True, out)


@router.post("/purge-requests/{request_id}/confirm")
def confirm_purge_request(request_id: str, body: PurgeNameBody, admin: dict = Depends(require_platform_admin_mfa)):
    """Carry out a permanent delete: only after its 24-hour wait, only with a fresh code and the firm's name typed again, and, once a
    second platform administrator exists, only by an administrator who did not ask for it. Nothing confirms a request by itself.

    The firm's people are marked as closed while the person waits (a failure there is said now, and nothing is deleted); the delete
    itself then runs in the background in steps (POST-A-700), and this answers at once with the request `running`. The list shows how
    far it has got, and how it ended. A delete that stopped part-way is carried on by the same confirmation, the name typed again."""
    db = get_service_supabase()
    try:
        out = purge_requests.confirm(
            db, request_id, admin=admin, typed_name=body.firm_name, now=datetime.now(timezone.utc),
            prepare=lambda row: _prepare_delete(db, row),
            start=lambda row, marked, resume: _spawn(lambda: _carry_out(dict(row), admin, marked or [], resume)),
            scheduled=lambda row: _spawn(lambda: _after_scheduling(dict(row), admin)))
    except purge_requests.PurgeRefused as e:
        raise _purge_refused(e) from None
    return api_response(True, out)

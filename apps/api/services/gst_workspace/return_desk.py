"""What every GST return shares: its due day, who may see and approve it, how one is revised in place, and the list of what was filed."""

from __future__ import annotations


import logging
from typing import Optional
from fastapi import HTTPException
from core.authz import assert_client_access, can_access_client
from core.exceptions import refusal_sentence
from core.permissions import can_user
from core import db_provider
from core.ist_clock import ist_today
from services.audit_service import log_event
from domain.gst import return_period
from services.period_validation_service import period_validation_service
from domain.compliance import dates_in_force
from services.compliance_engine import iff_due_date, gst_state_category, gst_period_month_in_quarter, MONTHLY, QUARTERLY
from services.gst_filing_record_service import FiledDateRefused, checked_filed_date
from services.filing_demo.common import filing_simulation_enabled
from services.gst_workspace import return_state

_logger = logging.getLogger("caflow.gst_workspace")


# ── Helpers ───────────────────────────────────────────────────────────────────
# R3.1: these used to hand-roll the same CGST §37/§39 due-date arithmetic
# services/compliance_engine.py already computes canonically (and every other
# caller of due dates already uses) — now thin string<->date adapters over it.
def _gstr1_due_date(period: str, frequency: str = MONTHLY, state_code: Optional[str] = None) -> str:
    """CGST Act §37 with Rule 59 — 11th of the following month, or the 13th of
    the month after the QUARTER for a QRMP filer; a recorded extension moves it
    (domain/compliance/dates_in_force, POST-A-624)."""
    mm, yyyy = int(period[:2]), int(period[2:])
    return dates_in_force.gstr1(yyyy, mm, frequency, state_code).isoformat()


def _gstr3b_due_date(period: str, frequency: str = MONTHLY,
                     state_code: Optional[str] = None) -> str:
    """CGST Act §39 with Rule 61 — 20th of the following month, or the 22nd/24th
    of the month after the quarter for a QRMP filer, by state; a recorded
    extension moves it (POST-A-624)."""
    mm, yyyy = int(period[:2]), int(period[2:])
    return dates_in_force.gstr3b(yyyy, mm, frequency, state_code).isoformat()


def _gst_regime(client_id: str, firm_id: str) -> dict:
    """What filing regime this client is on, and everything that follows from it.

    clients.gst_filing_frequency has existed since migration 001 and was
    settable on the client form, but no code read it: every client was quoted
    the monthly 11th and 20th. A QRMP filer's GSTR-1 is due the 13th of the
    month after the QUARTER and their GSTR-3B the 22nd or 24th by state, and
    they owe PMT-06 challans a monthly filer does not. §47 charges Rs 50 a day
    for filing late, so quoting the wrong date is not a display bug.

    `state_category` is null when the client has no state_code. That is not an
    error to swallow: the quarterly GSTR-3B date genuinely cannot be determined
    without it, so the date returned is the EARLIER of the two and the screen
    is told to present it as assumed.
    """
    from repositories.client_repository import client_repo
    try:
        c = client_repo.find_by_id(client_id, firm_id=firm_id) or {}
    except Exception:  # noqa: BLE001
        c = {}
    freq = (c.get("gst_filing_frequency") or MONTHLY).strip().lower()
    if freq not in (MONTHLY, QUARTERLY):
        freq = MONTHLY
    return {
        "frequency": freq,
        "state_code": c.get("state_code"),
        "state_category": gst_state_category(c.get("state_code")) if freq == QUARTERLY else None,
    }


# ── Client-assignment scope (M2) ──────────────────────────────────────────────
# Same shape as tds_workspace, and the same two answers. This router already
# called assert_client_access on its four POST bodies (task #231); every
# endpoint taking its client from a QUERY PARAMETER and every one addressed by
# a ROW id was unguarded.
#
#   * Endpoints that NAME a client get `assert_client_access` (404), placed
#     BEFORE the `try` — every handler here ends in a bare `except Exception`
#     that would otherwise turn the refusal into a generic failure.
#
#   * Endpoints addressed by a ROW id go through `_visible_or_none`, so a row of
#     somebody else's client comes back down the router's own not-found path and
#     reads exactly as a missing one.
def _visible_or_none(current_user: dict, rec: Optional[dict]) -> Optional[dict]:
    """`rec` if the caller may see its client, otherwise None."""
    if rec is None:
        return None
    if not can_access_client(current_user, rec.get("client_id")):
        return None
    return rec


def _existing_return(current_user: dict, table: str, 
                     client_id: str, period: str, gstin: str) -> Optional[dict]:
    """The return already on file for this (client, period, REGISTRATION), if any.

    Both save endpoints need it for the same two reasons: to revise a draft in
    place rather than colliding with the unique index, and to refuse a change to
    one that has been filed.

    THE GSTIN IS PART OF THE KEY (GST-20, migration 390). It was not, and could
    not have been: `UNIQUE (client_id, period)` on both tables meant a client
    with two registrations could hold only one month's return between them. With
    the key narrowed, a lookup that still matched on (client, period) alone
    would find the OTHER registration's return and revise it — silently
    replacing one state's figures with another's, which is worse than the
    collision it replaced. Not defaulted: a caller that has not decided which
    registration it means has not decided what it is saving.
    """
    wanted = (gstin or "").strip().upper()
    from core.supabase_client import get_supabase
    rows = (get_supabase().table(table).select("*")
            .eq("firm_id", current_user["firm_id"])
            .eq("client_id", client_id).eq("period", period)
            .eq("gstin", wanted)
            .limit(1).execute().data) or []
    return rows[0] if rows else None


def _load_return_or_none(current_user: dict, table: str, 
                         return_id: str) -> Optional[dict]:
    """Read a GST return the caller may see, or None.

    The two status endpoints had NO read at all — they fired the UPDATE and used
    whatever came back. There is no way to check a client that way: by the time
    the row is in hand the return has already been moved to "submitted". So the
    read is added, and the refusal happens before the write.
    """
    from core.supabase_client import get_supabase
    rows = (get_supabase().table(table).select("*")
            .eq("id", return_id).eq("firm_id", current_user.get("firm_id"))
            .execute().data)
    rec = rows[0] if rows else None
    return _visible_or_none(current_user, rec)


#: A return in either of these states changes only in the hands of someone who may approve GST returns. Migration
#: 491 asks the DATABASE the same question with the same `my_permission` pair, so a direct call with a caller's own
#: sign-in is refused too; the route says it first, in words, rather than meeting a bare policy error or, for an
#: UPDATE or DELETE, a quiet zero rows. (POST-A-223.)
_NEEDS_AN_APPROVER = ("ca_approved", "submitted")


def _return_writer():
    """The client that writes a GST return row (POST-A-619, 12-12-2026, IST): the server's privileged client carrying the
    signed-in person for the row-level edit log (core.db_provider.privileged_for, migration 547), so no write leans on the
    signed-in role's grant on gstr1_returns or gstr3b_returns, which a later migration takes away. Every writer keeps its own
    firm filter, its permission check and the approver-only rule (`_approval_needed_to_change`), which is what migration 491's
    policy duplicated."""
    from core.supabase_client import get_supabase
    return db_provider.privileged_for(get_supabase())


def _approval_needed_to_change(current_user: dict, rec: Optional[dict]) -> Optional[str]:
    """The refusal for a caller who may compute but not approve, about a return that has been approved or filed;
    None when nothing stops them. Per person (`can_user`), so a Partner's grid decision counts here as it does
    in the database."""
    if not rec or (rec.get("status") or "draft") not in _NEEDS_AN_APPROVER:
        return None
    if can_user(current_user, "gst", "approve"):
        return None
    return ("This return has been approved or filed, so only someone who may approve GST returns can change, "
            "reopen, recompute or delete it.")


def _revise_in_place(current_user: dict, existing: dict, record: dict) -> None:
    """Turn `record` into the REVISION of `existing`: the same row, the status it had, and an approval of the earlier
    figures voided (new figures are not the ones that were approved, as in a recompute). Raises 403 for a caller who
    may compute but not approve, about a return that has been approved. One place for both saves, so the two cannot
    drift."""
    refusal = _approval_needed_to_change(current_user, existing)
    if refusal:
        raise HTTPException(status_code=403, detail=refusal)
    record["id"] = existing["id"]
    record["status"] = existing.get("status") or "draft"
    if record["status"] == "ca_approved":
        record["status"] = "draft"
        record["ca_approved_by"] = None
        record["ca_approved_at"] = None
    record.pop("created_at", None)
_NOT_CHANGED = "The return was not changed. Check that you may approve GST returns."


def _close_the_obligation(current_user: dict, obligation_type: str, rec: dict,
                          filed_date: Optional[str], arn: Optional[str],
                          frequency: Optional[str] = None) -> dict:
    """Close the compliance obligation a return recorded as filed stands for, and say what happened (POST-A-254).

    NEVER FAILS THE FILING: the return is filed and the CA has said so. Whatever stops the obligation closing comes
    back in the answer for the screen to show, and goes to the error reporter, so a failure is seen twice and lost
    never.
    """
    from core.observability import capture_soft_failure
    from core.supabase_client import get_supabase
    from services import gst_return_closes_obligation as closes
    firm_id = current_user["firm_id"]
    try:
        return closes.close_for_filed_return(
            get_supabase(), firm_id=firm_id, client_id=rec.get("client_id") or "",
            obligation_type=obligation_type, period=rec.get("period") or "", frequency=frequency,
            filed_date=filed_date, arn=arn, actor=current_user,
            may_write_compliance=can_user(current_user, "compliance", "write"))
    except Exception as exc:                                    # noqa: BLE001
        capture_soft_failure(exc, operation="gst_workspace.close_the_obligation",
                             firm_id=firm_id, client_id=rec.get("client_id"))
        return {"state": "not_closed", "closed": False, "obligation_id": None,
                "message": "The return is recorded as filed, but the compliance calendar could not be updated just now. "
                           "Mark the obligation filed from Compliance."}


def _answered_with_the_obligation(current_user: dict, obligation_type: str, rec: dict, status: str,
                                  filed_date: Optional[str], arn: Optional[str], reg) -> dict:
    """`rec`, plus what became of the compliance obligation when the status is the move to submitted (POST-A-264).
    Any other status is answered as it always was."""
    if status != "submitted":
        return rec
    return {**rec, "compliance_obligation": _close_the_obligation(
        current_user, obligation_type, rec, filed_date, arn, reg.filing_frequency if reg else None)}


def _filed_date_or_refusal(status: str, firm_id: str, filing_type: str,
                           filed_date: Optional[str], rec: dict):
    """(date, refusal, registration) for a return about to be marked submitted.
    Any other status files nothing and is not judged: (None, None, None).

    PRE-A-007. The date a return was filed on is the CA's statement, never the
    clock's: `record_filing` used to fall back to today, so a return filed on
    the portal on the 11th and recorded on the 14th was stamped the 14th, and
    that is the date the period lock quotes and the s.37(3)/39(9)/16(4)
    correction window is measured from.

    It is asked HERE, before the status moves, and not left to `record_filing`:
    the call to that function sits in a `try` that logs and carries on (the
    return IS filed; failing the request would leave the CA unable to record
    reality), so a refusal raised inside it would be swallowed after the status
    had already moved to submitted, leaving a return Filed with no `filings` row
    and so no lock. A refusal is returned as a sentence, in the envelope every
    other refusal in these two routes uses.

    The registration is resolved once and handed back, because its filing
    frequency decides whether the period the date is judged against is a month
    or a QRMP quarter (Rule 61A with the proviso to CGST s.39(1)), and the
    filing record that follows needs the same answer. None with no database, which
    has no registrations table."""
    if status != "submitted":
        return None, None, None
    reg = None
    from core.supabase_client import get_supabase
    reg = return_state._registration_for(get_supabase(), firm_id, rec)
    try:
        filed = checked_filed_date(
            filing_type, filed_date, period=rec.get("period") or "",
            frequency=(reg.filing_frequency if reg else None),
            registrations=((reg,) if reg else ()))
    except FiledDateRefused as e:
        return None, e.sentence, reg
    return filed, None, reg


def _registration_refusal(status: str, firm_id: str, rec: dict) -> Optional[str]:
    """GST-20: the sentence refusing an approval or a filing under a GSTIN this
    client no longer holds, or None.

    The return's own GSTIN must still be one this client holds before a CA
    rubber-stamps it. save_gstr3b already refuses this at save time, but a
    registration recorded in error and corrected afterwards, or a return written
    before that check existed, would otherwise reach approval/filing unchecked.
    Same registrations service the compute paths use; its sentence is handed
    back for update_gstr3b_status to refuse with, rather than the generic message there.
    (Moved out of that function unchanged, because it may not grow: the lint
    ratchet holds a function already over the complexity limit to its size.)"""
    if status not in ("ca_approved", "submitted"):
        return None
    from core.supabase_client import get_supabase
    from services import client_gst_registration_service as regs
    try:
        regs.resolve(get_supabase(), firm_id, rec.get("client_id") or "",
                     rec.get("gstin") or None)
    except HTTPException as e:
        return refusal_sentence(e)
    return None


# ── Endpoints ─────────────────────────────────────────────────────────────────

def gst_dashboard(*, client_id: str, current_user: dict):
    """GST filing dashboard with upcoming due dates."""
    assert_client_access(current_user, client_id)
    try:
        firm_id = current_user["firm_id"]
        today = ist_today()
        current_period = f"{today.month:02d}{today.year}"
        regime = _gst_regime(client_id, firm_id)

        from core.supabase_client import get_supabase
        sb = get_supabase()
        gstr1_list = sb.table("gstr1_returns").select("*").eq("firm_id", firm_id).eq("client_id", client_id).execute().data or []
        gstr3b_list = sb.table("gstr3b_returns").select("*").eq("firm_id", firm_id).eq("client_id", client_id).execute().data or []

        return {
            "gstr1_returns": gstr1_list,
            "gstr3b_returns": gstr3b_list,
            "regime": regime,
            # WHAT THIS BUILD CAN ACTUALLY DO.
            # The "Preview filing (demo)" button used to render unconditionally
            # and error on click when ENABLE_FILING_SIMULATION was off — a dead
            # control, which is exactly the fault the health badge was fixed for
            # a day earlier. A capability the server does not have should not be
            # offered by the screen; the server is the only thing that knows.
            "capabilities": {
                "filing_simulation": filing_simulation_enabled(),
                # Stated so no screen ever has to infer it. Real filing needs
                # GSP registration and does not exist; see CLAUDE.md.
                "real_filing": False,
            },
            "upcoming_due_dates": {
                "gstr1": _gstr1_due_date(current_period, regime["frequency"], regime["state_code"]),
                "gstr3b": _gstr3b_due_date(current_period, regime["frequency"],
                                           regime["state_code"]),
                # Rule 61A: a QRMP filer still pays monthly by challan for the
                # first two months of the quarter. Null in month 3, and for a
                # monthly filer, because nothing is due — not because it is
                # unknown.
                "pmt06": (_pmt06.isoformat()
                          if regime["frequency"] == QUARTERLY
                          and (_pmt06 := dates_in_force.pmt06(int(current_period[2:]), int(current_period[:2]),
                                                              regime["state_code"])) is not None
                          else None),
                # Optional (Rule 59(2)), offered so the recipient's ITC does not
                # wait a quarter. Reported as a date, never as an obligation.
                "iff_optional": (_iff.isoformat()
                                 if regime["frequency"] == QUARTERLY
                                 and (_iff := iff_due_date(int(current_period[2:]), int(current_period[:2])))
                                 else None),
                "month_in_quarter": (gst_period_month_in_quarter(int(current_period[:2]))
                                     if regime["frequency"] == QUARTERLY else None),
                "current_period": current_period,
            },
        }
    except Exception as exc:
        _logger.exception("gst_dashboard error")
        raise HTTPException(status_code=500, detail="Unable to complete GST operation. Please try again.") from exc


def _latest_first(rows):
    """Latest period first, the order a CA reads a filing history in. The id breaks a tie so a window never repeats or
    skips a row between two requests."""
    return sorted(rows, key=lambda r: (return_period.chronological_key(r.get("period")), str(r.get("id") or "")),
                  reverse=True)


def _ranked(rows):
    """Each row with `period_order`, the integer a screen merging GSTR-1 and GSTR-3B sorts by (copies; a mock store's
    own dicts are not touched)."""
    return [{**r, "period_order": return_period.chronological_rank(r.get("period"))} for r in rows]


# The four reads behind a window, each a LITERAL table with its firm filter in the same chain: a table named by a
# variable is invisible to the firm-scope reader and to the column check, which is why this is four small functions
# and not one that takes a table name.
def _gstr1_keys(sb, firm_id: str, client_id: str, *, return_type=None, status=None):
    q = sb.table("gstr1_returns").select("id, period").eq("firm_id", firm_id).eq("client_id", client_id)
    if return_type:
        q = q.eq("return_type", return_type)
    return q.eq("status", status) if status else q


def _gstr1_rows(sb, firm_id: str, client_id: str, ids: list):
    return (sb.table("gstr1_returns").select("*").eq("firm_id", firm_id).eq("client_id", client_id)
            .in_("id", ids).execute().data)


def _gstr3b_keys(sb, firm_id: str, client_id: str, *, status=None):
    q = sb.table("gstr3b_returns").select("id, period").eq("firm_id", firm_id).eq("client_id", client_id)
    return q.eq("status", status) if status else q


def _gstr3b_rows(sb, firm_id: str, client_id: str, ids: list):
    return (sb.table("gstr3b_returns").select("*").eq("firm_id", firm_id).eq("client_id", client_id)
            .in_("id", ids).execute().data)


def _window_of_returns(keys, rows_of, offset: int, limit: int, label: str):
    """(the rows of one window of a client's returns, latest period first; how many the client has).

    Two reads, because the answer is a window and not the table: every row's `id` and `period` (a few dozen a year,
    and no payload), put in order here, then the full rows of just the window by id. The first version read every
    full row, payloads included, and discarded all but the window; a return's payload grows with the client's volume.
    `keys()` builds the first read (with whatever filters the caller wants) and `rows_of(ids)` fetches the window.
    """
    from core.db_paging import fetch_all

    ordered = _latest_first(fetch_all(keys, "id", label=label))
    ids = [r["id"] for r in ordered[offset:offset + limit]]
    if not ids:
        return [], len(ordered)
    by_id = {r["id"]: r for r in (rows_of(ids) or [])}
    return [by_id[i] for i in ids if i in by_id], len(ordered)


def list_returns(*, client_id: str, return_type: Optional[str], limit: int, offset: int, current_user: dict):
    """List all GST returns (GSTR-1 + GSTR-3B) for a client.

    Omitting return_type keeps the historical behaviour (every row of the
    shared store, GSTR-9 drafts included) for any caller relying on it.
    """
    # Unit tests call this function directly, where an omitted parameter is
    # FastAPI's truthy Query default object, not None — normalise so a direct
    # call without the argument behaves like an HTTP request without it.
    if not isinstance(return_type, str):
        return_type = None
    assert_client_access(current_user, client_id)
    try:
        firm_id = current_user["firm_id"]
        from core.supabase_client import get_supabase
        sb = get_supabase()
        # Ordered and windowed here and not by the database's `.range()`, which on an unordered query returned the
        # rows in physical order: each status change rewrites the row and moves it to the end, so a return list
        # showed April after November the moment either was approved. The page size is applied to the ANSWER.
        g1, n1 = _window_of_returns(
            lambda: _gstr1_keys(sb, firm_id, client_id, return_type=return_type),
            lambda ids: _gstr1_rows(sb, firm_id, client_id, ids),
            offset, limit, "gst_workspace.returns.gstr1")
        g3b, n3b = _window_of_returns(
            lambda: _gstr3b_keys(sb, firm_id, client_id),
            lambda ids: _gstr3b_rows(sb, firm_id, client_id, ids),
            offset, limit, "gst_workspace.returns.gstr3b")

        # The totals are the client's, not the page's: a screen that shows `limit` rows must be able to say "of N".
        return {"gstr1": _ranked(g1), "gstr3b": _ranked(g3b),
                                   "gstr1_total": n1, "gstr3b_total": n3b}
    except Exception as exc:
        raise HTTPException(status_code=500, detail="Unable to complete GST operation. Please try again.") from exc


def _keep_built_return(current_user: dict, table: str, label: str,
                       client_id: str, record: dict) -> dict:
    """Keep a return the server has just built from the books as the period's draft, and say which row it is in
    (POST-A-619, 12-12-2026, IST). The browser used to write this row itself over PostgREST after asking the server to
    build it, so rbac() and the per-person grid never ran on the save of the draft a return is approved and filed from.

    The same rules as the API's other saves, because it IS one: a filed return is refused (CGST s.37(3) and s.39(9): a
    correction is declared in a later period), an approved one changes only in the hands of someone who may approve GST
    returns and its approval of the earlier figures is voided (`_revise_in_place`), and a period in a year the firm has
    locked is refused by the validator the plain save asks."""
    firm_id = current_user["firm_id"]
    period = record["period"]
    period_validation_service.validate_posting_date(firm_id, f"{period[2:]}-{period[:2]}-01")
    existing = _existing_return(current_user, table, client_id, period, record["gstin"])
    if existing:
        if existing.get("status") == "submitted":
            raise HTTPException(
                status_code=422,
                detail=f"{label} for {period} has already been filed and cannot be changed. "
                       "Corrections are declared as an amendment in a later return.")
        kept_status = record["status"]
        _revise_in_place(current_user, existing, record)
        # A rebuild states the return's figures afresh, so its status is what THESE figures earn (a GSTR-1 with no
        # errors and no gaps is validated), not what the earlier ones had; `_revise_in_place` has already voided any
        # approval and refused a caller who may not touch an approved return.
        record["status"] = kept_status
    sb = _return_writer()
    if table == "gstr1_returns":
        if existing:
            (sb.table("gstr1_returns").update(record).eq("id", record["id"]).eq("firm_id", firm_id)
             .eq("client_id", client_id).execute())
        else:
            sb.table("gstr1_returns").insert(record).execute()
    else:
        if existing:
            (sb.table("gstr3b_returns").update(record).eq("id", record["id"]).eq("firm_id", firm_id)
             .eq("client_id", client_id).execute())
        else:
            sb.table("gstr3b_returns").insert(record).execute()
    log_event(firm_id, f"{table[:-8]}_return", record["id"], "update" if existing else "create",
              actor_id=current_user.get("auth_user_id"),
              old_data={"status": existing.get("status")} if existing else None,
              new_data={"period": period, "gstin": record["gstin"], "status": record["status"]})
    return {"id": record["id"], "status": record["status"], "revised": bool(existing)}


def filing_history(*, client_id: str, limit: int, offset: int, current_user: dict):
    """List filed returns (status=submitted) with ARN and filing date."""
    assert_client_access(current_user, client_id)
    try:
        firm_id = current_user["firm_id"]
        from core.supabase_client import get_supabase
        sb = get_supabase()
        # The same ordered window as the return list: an unordered `.range()` gave a client with more filed returns
        # than the window an arbitrary slice of them, in the order the rows happened to be stored.
        g1, n1 = _window_of_returns(
            lambda: _gstr1_keys(sb, firm_id, client_id, status="submitted"),
            lambda ids: _gstr1_rows(sb, firm_id, client_id, ids),
            offset, limit, "gst_workspace.filing_history.gstr1")
        g3b, n3b = _window_of_returns(
            lambda: _gstr3b_keys(sb, firm_id, client_id, status="submitted"),
            lambda ids: _gstr3b_rows(sb, firm_id, client_id, ids),
            offset, limit, "gst_workspace.filing_history.gstr3b")

        return {"gstr1_filed": _ranked(g1), "gstr3b_filed": _ranked(g3b),
                                   "gstr1_filed_total": n1, "gstr3b_filed_total": n3b}
    except Exception as exc:
        raise HTTPException(status_code=500, detail="Unable to complete GST operation. Please try again.") from exc

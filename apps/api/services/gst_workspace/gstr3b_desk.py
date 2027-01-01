"""GSTR-3B (CGST Act s.39): kept as a draft, built from the books, approved, recorded as filed, and worked again."""

from __future__ import annotations


import uuid
import logging
from datetime import datetime
from typing import Optional
from fastapi import HTTPException
from domain.day_text import day_text
from core.authz import assert_client_access
from core.permissions import can_user
from domain.validators import validate_gstin
from services.audit_service import log_event
from services.timeline_service import timeline_service
from domain.gst import credit_ledger, return_period
from services.period_validation_service import period_validation_service
from services.gst_filing_record_service import FILING_TYPE_GSTR3B, record_filing, return_status_patch
from domain.money_text import rupees_paise
from models.gst_from_books import FromBooksRequest
from services.gst_from_books import books_returns
from models.gst_workspace_requests import SaveGSTR3BRequest, UpdateStatusRequest
from services.gst_workspace import return_desk, return_state

_logger = logging.getLogger("caflow.gst_workspace")


_NO_STATEMENT = ("This return does not say what the electronic credit ledger held when its period opened, so the cash figure on it cannot be "
                 "relied on. Compute the return from the books again and save that.")


def _cash_payable(cash_paise, net_tax_paise) -> int:
    """The challan figure, falling back to the set-off residual.

    Migration 339 added `cash_payable_paise` with a DEFAULT 0, and rows saved
    before it have never carried one. 0 there means "not stated", not "nothing
    to pay" — so the fallback states the figure that WAS recorded rather than
    reporting a zero challan for every historic return.

    A backfill is deliberately not attempted: recomputing the set-off would run
    it against books that may have moved since the return was saved, which
    would silently restate a filed period.
    """
    cash = int(cash_paise or 0)
    return cash if cash > 0 else int(net_tax_paise or 0)


def _write_gstr3b_status(firm_id: str, return_id: str, patch: dict) -> Optional[dict]:
    """The GSTR-3B twin of `_write_gstr1_status`."""
    rows = return_desk._return_writer().table("gstr3b_returns").update(patch).eq("id", return_id).eq("firm_id", firm_id).execute().data
    return rows[0] if rows else None


def save_gstr3b(*, body: SaveGSTR3BRequest, current_user: dict):
    """Save GSTR-3B return as draft. CGST Act §39."""
    try:
        firm_id = current_user["firm_id"]
        # task #231 audit finding: same client_id ownership gap as save_gstr1.
        assert_client_access(current_user, body.client_id)
        gstin = body.gstin.strip().upper()
        err = validate_gstin(gstin)
        if err:
            raise HTTPException(status_code=422, detail=err)

        # GST-20: a well-formed GSTIN is not necessarily one this CLIENT
        # holds. The GSTR-9/GSTR-9C/IFF compute paths in this file already
        # refuse a GSTIN the client does not hold by resolving it through
        # client_gst_registration_service before building anything off it;
        # this save path only ever checked the checksum, so a CA could save a
        # GSTR-3B under a registration belonging to somebody else — correctable
        # afterwards only by an amendment inside the s.37(3) window.
        from core.supabase_client import get_supabase
        from services import client_gst_registration_service as regs
        regs.resolve(get_supabase(), firm_id, body.client_id, gstin)

        period_date = f"{body.period[2:]}-{body.period[:2]}-01"
        period_validation_service.validate_posting_date(firm_id, period_date)

        record = {
            "id": str(uuid.uuid4()),
            "firm_id": firm_id,
            "client_id": body.client_id,
            "period": body.period,
            "gstin": gstin,
            "payload_json": body.payload_json,
            "summary_json": body.summary_json,
            "tax_liability_paise": body.tax_liability_paise,
            "itc_claimed_paise": body.itc_claimed_paise,
            "net_tax_paise": body.net_tax_paise,
            # Migration 339. Stored beside the set-off residual rather than
            # instead of it: the two are different facts, and a reader has to be
            # able to tell a return carrying reverse charge from one where the
            # credit simply ran out.
            "rcm_cash_paise": body.rcm_cash_paise,
            "cash_payable_paise": _cash_payable(body.cash_payable_paise, body.net_tax_paise),
            "status": "draft",
            "created_at": datetime.utcnow().isoformat(),
        }

        # THE CREDIT LEDGER THIS RETURN OPENED WITH AND LEFT (gst-06). Stored so
        # the NEXT return's opening can be this one's closing. Refused where the
        # statement is not whole, or where its closing date is not the end of the
        # window this return covers — the chain looks the previous return up by
        # that exact date, so a wrong one would orphan or mis-chain every return
        # after it.
        #
        # And refused where the opening balance was not known (POST-A-998), or the
        # statement is not there at all: the cash figure beside it would then rest
        # on a balance nobody gave.
        if body.credit_ledger is None:
            raise HTTPException(status_code=422, detail=_NO_STATEMENT)
        try:
            record.update(credit_ledger.statement_columns(body.credit_ledger))
        except credit_ledger.CreditLedgerError as e:
            raise HTTPException(status_code=422, detail=str(e)) from e
        _reg = regs.resolve(get_supabase(), firm_id, body.client_id, gstin)
        try:
            _window = return_period.resolve(body.period, _reg.filing_frequency)
        except ValueError as e:
            raise HTTPException(status_code=422, detail=str(e)) from e
        if record["credit_closing_as_of"] != _window.end:
            raise HTTPException(
                status_code=422,
                detail=f"The credit-ledger statement is dated "
                       f"{day_text(record['credit_closing_as_of'])}, but the return for "
                       f"{_window.key} ends on {day_text(_window.end)}. Compute the return "
                       "again and save that.")

        # One return per (client, period) — the table says so (UNIQUE, migration
        # 036), and so does the law: there is one GSTR-3B for a month. So a second
        # save is a REVISION of the draft, not a new return, and the insert that
        # used to happen here failed the unique constraint and surfaced as
        # "Unable to complete GST operation. Please try again."
        #
        # Once submitted it freezes. A GST return cannot be revised (CGST §37);
        # corrections are declared in a later period's amendment tables. A
        # payload that could still change after filing would also make the
        # exception report compare the books against a moving target.
        existing = return_desk._existing_return(current_user, "gstr3b_returns", 
                                    body.client_id, body.period, gstin)
        if existing:
            if existing.get("status") == "submitted":
                raise HTTPException(
                    status_code=422,
                    detail=f"GSTR-3B for {body.period} has already been filed and cannot be "
                           "changed. Corrections are declared as an amendment in a later return.")
            return_desk._revise_in_place(current_user, existing, record)

        from core.supabase_client import get_supabase
        sb = return_desk._return_writer()
        if existing:
            sb.table("gstr3b_returns").update(record).eq("id", record["id"]).eq("firm_id", firm_id).execute()
        else:
            sb.table("gstr3b_returns").insert(record).execute()

        log_event(firm_id, "gstr3b_return", record["id"], "create",
                  actor_id=current_user.get("auth_user_id"), new_data=record)
        return record
    except HTTPException:
        # period_validation_service's locked-FY rejection (CGST §39) carries a real,
        # actionable message the CA needs — collapsing it into "Please try again" is
        # actively misleading, since retrying identical input will never succeed.
        raise
    except Exception as exc:
        raise HTTPException(status_code=500, detail="Unable to complete GST operation. Please try again.") from exc


def build_and_keep_gstr3b(*, req: FromBooksRequest, current_user: dict):
    """Build GSTR-3B from the books and keep it as the period's draft, in one request (POST-A-619).

    The figures are the server's own build (`/api/gst/gstr3b/from-books`, called here, not repeated); nothing the
    browser sends becomes a figure. The answer is that build, plus `saved` naming the row it is kept in.

    A RETURN WITH NO SET-OFF IS SHOWN AND NOT KEPT (POST-A-998): while the credit ledger's opening balance is not
    recorded there is no cash figure to keep, `saved` is None and `not_kept` says what to record.

    # CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT
    """
    # Asked here as well as inside the build, so this door states its own client scope (the build asks it again).
    assert_client_access(current_user, req.client_id)
    data = books_returns.gstr3b_from_books_endpoint(req=req, current_user=current_user)
    not_kept = credit_ledger.why_there_is_no_set_off(data)
    if not_kept:
        return {**data, "saved": None, "not_kept": not_kept}
    net = (data.get("working") or {}).get("net_payable") or {}
    now = datetime.utcnow().isoformat()
    record = {
        "id": str(uuid.uuid4()),
        "firm_id": current_user["firm_id"],
        "client_id": req.client_id,
        # The period the BUILD answers, never the one asked for (GST-11): a QRMP registration's return is keyed on its
        # quarter's first month.
        "period": data.get("period") or req.period,
        "gstin": (data.get("gstin") or "").strip().upper(),
        "payload_json": data.get("payload"),
        "summary_json": data.get("working"),
        "validation_errors": data.get("validation_warnings") or [],
        "tax_liability_paise": int(data.get("tax_liability_paise") or 0),
        "itc_claimed_paise": int(data.get("itc_claimed_paise") or 0),
        "net_tax_paise": int(data.get("net_tax_paise") or 0),
        "net_igst_paise": net.get("igst_paise"),
        "net_cgst_paise": net.get("cgst_paise"),
        "net_sgst_paise": net.get("sgst_paise"),
        "rcm_cash_paise": int(data.get("rcm_cash_paise") or 0),
        "cash_payable_paise": _cash_payable(data.get("cash_payable_paise"), int(data.get("net_tax_paise") or 0)),
        "status": "draft",
        "ca_approved_by": None,
        "ca_approved_at": None,
        "created_at": now,
        "updated_at": now,
    }
    # The credit ledger this return opened with and left (gst-06), whole or not at all (POST-A-360): a block missing a
    # part leaves whatever the row already records, never half a ledger or a zero, as the browser's save did. The build
    # answers it for its own window, so its closing date is that window's end by construction.
    try:
        record.update(credit_ledger.statement_columns(data.get("credit_ledger")))
    except credit_ledger.CreditLedgerError as e:
        _logger.warning("GSTR-3B %s for client %s kept without its credit-ledger columns: %s", record["period"],
                        req.client_id, e)
    saved = return_desk._keep_built_return(current_user, "gstr3b_returns", "GSTR-3B", req.client_id, record)
    return {**data, "saved": saved, "not_kept": None}


def get_gstr3b(*, return_id: str, current_user: dict):
    """Get GSTR-3B return by ID."""
    try:
        firm_id = current_user["firm_id"]
        from core.supabase_client import get_supabase
        rows = get_supabase().table("gstr3b_returns").select("*").eq("id", return_id).eq("firm_id", firm_id).execute().data
        rec = rows[0] if rows else None
        rec = return_desk._visible_or_none(current_user, rec)
        if not rec:
            raise HTTPException(status_code=404, detail="Not found")

        return rec
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=500, detail="Unable to complete GST operation. Please try again.") from exc


def _refuse_a_gstr3b_status_request_on_its_face(body: UpdateStatusRequest) -> None:
    """Refuse what is wrong with a GSTR-3B status request on its face (the status and the CA's confirmation), or return.
    Moved out of `update_gstr3b_status` unchanged when its refusals became error statuses (POST-A-033), which took it
    past the complexity limit. The permission is asked in the route itself, where a reader of the route sees it."""
    allowed = {"draft", "validated", "ca_approved", "submitted"}
    if body.status not in allowed:
        raise HTTPException(status_code=422, detail=f"Invalid status. Allowed: {allowed}")

    # CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT
    if body.status in ("ca_approved", "submitted") and not body.ca_approved:
        raise HTTPException(status_code=422, detail="Explicit ca_approved=true required for ca_approved/submitted status. CA must confirm.")


def update_gstr3b_status(*, return_id: str, body: UpdateStatusRequest, current_user: dict):
    """
    Update GSTR-3B status: draft → validated → ca_approved.
    # CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT to GSTN.
    """
    try:
        firm_id = current_user["firm_id"]
        _refuse_a_gstr3b_status_request_on_its_face(body)

        # CGST Act §39: only Manager+ can approve/submit a GSTR-3B return —
        # ca_approved=true alone is a caller-supplied flag, not proof of role. Per person: see update_gstr1_status.
        if body.status in ("ca_approved", "submitted") and not can_user(current_user, "gst", "approve"):
            raise HTTPException(status_code=403, detail="Only someone who may approve GST returns can approve or submit a GST return.")

        # Read first. Moving a return to "submitted" is the write this router
        # exists to gate (CGST §37/§39) — a check that happens after it has
        # already moved is not a check.
        existing = return_desk._load_return_or_none(current_user, "gstr3b_returns", return_id)
        if existing is None:
            raise HTTPException(status_code=404, detail="Not found")
        # PRE-A-007: the date it was filed on the portal is the CA's to state
        # and is refused before anything moves, ahead of the more expensive
        # checks below.
        filed_date, refusal, _reg = return_desk._filed_date_or_refusal(
            body.status, firm_id, FILING_TYPE_GSTR3B, body.filed_date, existing)
        # GST-20 follows, and only when the date was acceptable. Moving an approved or filed return to ANY status,
        # draft included, is a reopening, and it is the first thing asked.
        approval = return_desk._approval_needed_to_change(current_user, existing)
        if approval:
            raise HTTPException(status_code=403, detail=approval)
        refusal = refusal or return_desk._registration_refusal(body.status, firm_id, existing)
        if refusal:
            raise HTTPException(status_code=422, detail=refusal)

        # ── The books may have moved since this return was computed ──────────
        #
        # A CA computes April, saves it, then corrects an invoice. The saved
        # figures now describe a period that no longer exists, and nothing said
        # so. Approval is the CA stating these figures are right, so approval is
        # where that has to be caught.
        #
        # Only ca_approved is blocked. "submitted" is NOT: it records something
        # that already happened on the portal, and refusing to let a CA write
        # down reality — because our copy drifted — would be the wrong failure.
        # A stale submitted return is reported instead, in stale_at_submission,
        # so the difference is on the record rather than lost.
        stale_state = None
        if body.status in ("ca_approved", "submitted"):
            try:
                stale_state = return_state._staleness(existing, return_state._books_now(current_user, existing))
            except Exception:  # noqa: BLE001
                # A comparison that cannot be made must not block a CA from
                # recording a filing. Logged, not swallowed silently.
                _logger.exception("staleness check failed for gstr3b %s", return_id)

        if (body.status == "ca_approved" and stale_state and stale_state["stale"]
                and not body.acknowledge_stale):
            d = stale_state["differences"]
            parts = ", ".join(
                f"{k.replace('_paise', '').replace('_', ' ')} "
                f"{rupees_paise(v['saved_paise'])} -> {rupees_paise(v['books_paise'])}"
                for k, v in d.items())
            raise HTTPException(status_code=409, detail="The books have changed since this return was computed, so these "
                f"figures no longer match them ({parts}). Recompute it before "
                "approving, or delete it and compute again.")

        # Record WHAT was filed, not merely that the status moved. submitted_at,
        # the approver and the ARN are columns migration 036 created and nothing
        # had ever written; the exception report and the period lock both read
        # what lands here.
        patch = return_status_patch(
            body.status, actor_id=current_user.get("id"), arn=body.arn,
            now_iso=datetime.utcnow().isoformat(),
        )
        rec = _write_gstr3b_status(firm_id, return_id, patch)
        if rec is None:
            raise HTTPException(status_code=409, detail=return_desk._NOT_CHANGED)

        # The filings row. This is what journal_period_lock_reason (migration
        # 266) reads to refuse an edit inside a filed period — and until now
        # nothing anywhere wrote that table, so the lock could never fire.
        if body.status == "submitted":
            from core.supabase_client import get_supabase
            try:
                _db = get_supabase()
                # See the GSTR-1 path above — a QRMP quarter locks three months.
                record_filing(
                    _db, firm_id=firm_id,
                    client_id=rec.get("client_id") or "",
                    filing_type=FILING_TYPE_GSTR3B, period=rec.get("period") or "",
                    filed_date=filed_date, arn=body.arn,
                    frequency=(_reg.filing_frequency if _reg else None),
                    registrations=((_reg,) if _reg else ()),
                    # WHAT WAS PAID, not what the set-off left. §49(4) with
                    # §2(82) makes reverse-charge tax payable in cash on top of
                    # the residual, so net_tax_paise is smaller than the challan
                    # for any return carrying 3.1(d) — and this row is meant to
                    # be the evidence of what was filed.
                    tax_payable_paise=_cash_payable(rec.get("cash_payable_paise"),
                                                    rec.get("net_tax_paise")),
                    summary=rec.get("summary_json"),
                )
            except Exception:
                # The return IS filed; the CA marked it so. Failing the request
                # now would leave them unable to record reality. Log loudly —
                # the missing row means the period lock will not bite for this
                # return until it is written.
                _logger.exception(
                    "filings row not written for %s %s/%s — the period lock will "
                    "not cover this return", FILING_TYPE_GSTR3B, rec.get("client_id"), rec.get("period"))

        filed_stale = stale_state if body.status == "submitted" and stale_state and stale_state["stale"] else None
        if filed_stale:
            _logger.warning(
                "gstr3b %s submitted while its figures differ from the books: %s",
                return_id, filed_stale["differences"])

        log_event(firm_id, "gstr3b_return", return_id, "status_change",
                  actor_id=current_user.get("auth_user_id"),
                  new_data={"status": body.status},
                  metadata=({"stale_at_submission": filed_stale["differences"]}
                            if filed_stale else None))
        if body.status == "submitted":
            timeline_service.log_timeline_event(
                client_id=rec.get("client_id", ""), firm_id=firm_id,
                financial_year="", category="gst", event_type="gstr3b_filed",
                title=f"GSTR-3B filed for {rec.get('period', '')}",
            )
        # Reported, not hidden: what was filed differs from what the books now
        # say, and the CA should see that on the screen they filed from.
        out = {**rec, "stale_at_submission": filed_stale["differences"] if filed_stale else None}
        return return_desk._answered_with_the_obligation(
            current_user, "GSTR3B", out, body.status, filed_date, body.arn, _reg)
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=500, detail="Unable to complete GST operation. Please try again.") from exc


def recompute_gstr3b(*, return_id: str, dry_run: bool, current_user: dict):
    """Re-derive a saved GSTR-3B from the books as they stand now.

    dry_run=true (the default) answers "have the books moved since this was
    saved, and by how much" without touching the row. The default is the
    read-only one deliberately: a CA asking whether a figure is still right
    should never have that question change the figure.

    # CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT
    """
    rec = return_desk._load_return_or_none(current_user, "gstr3b_returns", return_id)
    if rec is None:
        raise HTTPException(status_code=404, detail="Not found")

    fresh = return_state._books_now(current_user, rec)
    state = return_state._staleness(rec, fresh)

    if dry_run:
        return {**state, "written": False,
                                   "period": rec.get("period")}

    # Recomputing voids an approval, which is the approver's to void.
    refusal = return_desk._approval_needed_to_change(current_user, rec)
    if refusal:
        raise HTTPException(status_code=403, detail=refusal)

    if (rec.get("status") or "draft") not in return_state._DELETABLE_STATUSES:
        raise HTTPException(status_code=409, detail="This return is submitted. A filed return's figures are fixed — a "
            "correction is declared in a later period's return "
            "(CGST §39(9)), not by rewriting what was filed.")
    # Nothing is written over the kept figures while the books cannot give the cash one (POST-A-998).
    if state["not_comparable"]:
        raise HTTPException(status_code=409, detail=state["not_comparable"])
    # Written as a literal rather than built into a variable and passed in.
    # tests/_backend_query_parser reads the keys of an inline dict and checks
    # every one against the real schema; `.update(patch)` with a Name hides all
    # nine, so a column renamed underneath this would fail in production. Same
    # lesson as the dynamic table name a few lines up, and as _customer_names.
    # The credit ledger this return now opens with and leaves (gst-06). Recomputing
    # re-reads the opening, so the closing the NEXT return chains from has to move
    # with it — leaving the old figures would chain a stale balance forward.
    _credit = credit_ledger.statement_columns(fresh.get("credit_ledger"))
    return_desk._return_writer().table("gstr3b_returns").update({
        "tax_liability_paise": int(fresh.get("tax_liability_paise") or 0),
        "itc_claimed_paise": int(fresh.get("itc_claimed_paise") or 0),
        "net_tax_paise": int(fresh.get("net_tax_paise") or 0),
        "credit_opening_igst_paise": _credit["credit_opening_igst_paise"],
        "credit_opening_cgst_paise": _credit["credit_opening_cgst_paise"],
        "credit_opening_sgst_paise": _credit["credit_opening_sgst_paise"],
        "credit_opening_cess_paise": _credit["credit_opening_cess_paise"],
        "credit_closing_igst_paise": _credit["credit_closing_igst_paise"],
        "credit_closing_cgst_paise": _credit["credit_closing_cgst_paise"],
        "credit_closing_sgst_paise": _credit["credit_closing_sgst_paise"],
        "credit_closing_cess_paise": _credit["credit_closing_cess_paise"],
        "credit_closing_as_of": _credit["credit_closing_as_of"],
        "credit_opening_source": _credit["credit_opening_source"],
        "payload_json": fresh.get("payload"),
        "summary_json": fresh.get("working"),
        "updated_at": datetime.utcnow().isoformat(),
        # Recomputing changes what the return says, so any approval of the
        # earlier figures no longer applies to it.
        "status": "draft",
        "ca_approved_by": None,
        "ca_approved_at": None,
    }).eq("id", return_id).eq("firm_id", current_user["firm_id"]).execute()
    written = {k: int(fresh.get(k) or 0) for k in return_state._COMPARED}
    log_event(
        firm_id=current_user["firm_id"], entity_type="gstr3b_returns",
        entity_id=return_id, action="recompute", actor_id=current_user.get("auth_user_id"),
        actor_email=current_user.get("email"),
        old_data={k: rec.get(k) for k in return_state._COMPARED},
        new_data=written,
        metadata={"period": rec.get("period"), "was_stale": state["stale"]},
    )
    return {**state, "written": True,
                               "period": rec.get("period"),
                               "status": "draft"}

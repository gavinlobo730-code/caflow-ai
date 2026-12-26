"""
Read the challans and returns FORM GST ITC-04 is derived from, and record a
return (GST-30).

`domain/gst/itc_04.py` is the rule and the reasoning. This module is the reads
and the one write, and it carries the same discipline as the rest of the sales
cycle:

  * EVERY READ AND WRITE CARRIES `.eq("firm_id", …)` — the service-role key
    bypasses RLS, so that filter is the isolation control and not a convenience;
  * EVERY SELECT LIST AND INSERT PAYLOAD IS WRITTEN OUT AT ITS CALL SITE, never
    shared through a name. `tests/test_backend_columns_exist_pg.py` resolves no
    variable and its budget of unreadable ones is exact, so a shared constant
    here is a select the schema check cannot see — on a brand-new table, where
    a typo survives longest;
  * NOTHING IS PAGED BY HAND (`core.db_paging`), and what crosses the wire is
    proportional to the ANSWER: one client's job-work challans for the year, the
    returns in it, and what is outstanding — read through the partial index
    migration 392 built for exactly that — rather than every challan the client
    ever raised.

IT POSTS NOTHING AND TOUCHES NO STOCK. A return of goods sent for job work is
not a supply and moves no journal; ITC-04 is furnished on the portal by the
principal. # CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT.
"""
from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Optional

from fastapi import HTTPException

from core.db_paging import fetch_all, fetch_all_in
from core.ist_clock import fy_bounds, ist_today
from domain.gst import delivery_challan as dc
from domain.gst import itc_04 as itc
from services import delivery_challan_writes as challan_writes


def _dedupe(rows: list[dict]) -> list[dict]:
    seen: dict[str, dict] = {}
    for r in rows:
        seen.setdefault(str(r["id"]), r)
    return list(seen.values())


def _preceding_year_turnover(db, firm_id: str, client_id: str, fy_start: str) -> Optional[int]:
    """The aggregate turnover recorded for the PRECEDING financial year, or None.

    It decides Rule 45(3)'s period (`itc_04_period`: above Rs 5 crore half-
    yearly, otherwise the financial year). None is a third state and is never
    0: a client who turned over nothing and a client nobody recorded are
    different answers, and the second leaves the period unchosen.
    """
    from services.client_gst_turnover_service import turnover_governing_period
    # NOT wrapped in a broad `except`: a failed read turned into None would say
    # "nobody recorded a turnover", which is a different fact from "the read
    # failed" — and the endpoint failing loudly is what the panel already words.
    return turnover_governing_period(db, firm_id, client_id, fy_start)


def statement(db, firm_id: str, client_id: str, financial_year: str,
              *, window: Optional[str] = None,
              as_at: Optional[date] = None) -> dict:
    """The ITC-04 working for one client and financial year.

    With no `window`, the windows of every reading are listed with how many rows
    each would carry — and NONE is chosen (see the domain module). With one, its
    Table 4 and Table 5A rows come back too. What is still outstanding, and the
    s.143 date for it, is always returned: it is a fact about today and not
    about a window.
    """
    as_at = as_at or ist_today()
    fy_start, fy_end = fy_bounds(financial_year)
    chosen = None
    if window:
        chosen = itc.find_window(financial_year, window)
        if chosen is None:
            raise ValueError(
                f"{window!r} is not a window of financial year {financial_year}. "
                "Use one of the keys listed under `readings`.")

    # 1. Job-work challans SENT in the year.
    in_year = fetch_all(
        lambda: db.table("delivery_challans").select(
            "id, document_no, document_date, reason, status, goods_kind, "
            "received_back_on, extended_to, consignee_name, consignee_gstin, "
            "place_of_supply, is_inter_state")
        .eq("firm_id", firm_id).eq("client_id", client_id)
        .eq("reason", dc.REASON_JOB_WORK).in_("status", list(itc.SENT_STATUSES))
        .gte("document_date", fy_start).lte("document_date", fy_end),
        key="id", label="itc_04.challans")

    # 2. Returns that came back in the year (the challan may be an earlier year's). Live lots only (a retracted one is not on the statement).
    returns = challan_writes.read_live_lots(lambda live: fetch_all(
        lambda: challan_writes.live_only(db.table("delivery_challan_returns").select(
            "id, challan_id, challan_line_id, returned_on, quantity_returned, "
            "quantity_lost_or_wasted, job_worker_challan_no, job_worker_challan_date, "
            "nature_of_job_work, lot_kind, other_worker_name, other_worker_gstin, "
            "other_worker_state_code, supply_invoice_no, supply_invoice_date")
        .eq("firm_id", firm_id).eq("client_id", client_id), live)
        .gte("returned_on", fy_start).lte("returned_on", fy_end),
        key="id", label="itc_04.returns"))

    # 3. What is STILL OUT, whatever year it left in. The partial index from
    #    migration 392 (`idx_delivery_challans_outstanding`) is this predicate.
    outstanding = fetch_all(
        lambda: db.table("delivery_challans").select(
            "id, document_no, document_date, reason, status, goods_kind, "
            "received_back_on, extended_to, consignee_name, consignee_gstin, "
            "place_of_supply, is_inter_state")
        .eq("firm_id", firm_id).eq("client_id", client_id)
        .eq("reason", dc.REASON_JOB_WORK).eq("status", "issued")
        .is_("received_back_on", "null")
        .lte("document_date", as_at.isoformat()),
        key="id", label="itc_04.outstanding")

    challans = _dedupe(in_year + outstanding)
    known = {str(c["id"]) for c in challans}

    # 4. The ORIGINAL challan of a return that is not already loaded.
    missing = {str(r["challan_id"]) for r in returns} - known
    if missing:
        challans = _dedupe(challans + fetch_all_in(
            lambda: db.table("delivery_challans").select(
                "id, document_no, document_date, reason, status, goods_kind, "
                "received_back_on, extended_to, consignee_name, consignee_gstin, "
                "place_of_supply, is_inter_state")
            .eq("firm_id", firm_id).eq("client_id", client_id),
            "id", missing, key="id", label="itc_04.original_challans"))

    # 5. Every return of an outstanding challan, whenever it came back.
    owed = {str(c["id"]) for c in outstanding}
    if owed:
        returns = _dedupe(returns + challan_writes.read_live_lots(lambda live: fetch_all_in(
            lambda: challan_writes.live_only(db.table("delivery_challan_returns").select(
                "id, challan_id, challan_line_id, returned_on, quantity_returned, "
                "quantity_lost_or_wasted, job_worker_challan_no, "
                "job_worker_challan_date, nature_of_job_work, lot_kind, other_worker_name, "
                "other_worker_gstin, other_worker_state_code, supply_invoice_no, supply_invoice_date")
            .eq("firm_id", firm_id).eq("client_id", client_id), live),
            "challan_id", owed, key="id", label="itc_04.outstanding_returns")))

    # A challan whose status says the goods are back and which records no day is judged on EVERY lot recorded against it (POST-A-422): the year's read above would miss the lots dated in another
    # year and name a challan that is fully itemised. One whose s.143 period has ended is judged on every lot too (POST-C-043): what came back in time may have done so in another year. Nothing is
    # read unless there is one.
    no_day = {str(c["id"]) for c in challans if itc.is_received_back_without_a_day(c)}
    judged_whole = no_day | {str(c["id"]) for c in challans if itc.ran_out(c, as_at.isoformat())} - owed
    every_lot = returns
    if judged_whole:
        every_lot = _dedupe(returns + challan_writes.read_live_lots(lambda live: fetch_all_in(
            lambda: challan_writes.live_only(db.table("delivery_challan_returns").select(
                "id, challan_id, challan_line_id, returned_on, quantity_returned, "
                "quantity_lost_or_wasted, job_worker_challan_no, "
                "job_worker_challan_date, nature_of_job_work, lot_kind, other_worker_name, "
                "other_worker_gstin, other_worker_state_code, supply_invoice_no, supply_invoice_date")
            .eq("firm_id", firm_id).eq("client_id", client_id), live),
            "challan_id", judged_whole, key="id", label="itc_04.every_lot")))

    aato = _preceding_year_turnover(db, firm_id, client_id, fy_start)
    period = dc.itc_04_period(aato, financial_year)

    lines = fetch_all_in(
        lambda: db.table("delivery_challan_lines").select(
            "id, challan_id, line_order, description, hsn_sac, quantity, unit, "
            "taxable_amount_paise, gst_rate_percent")
        .eq("firm_id", firm_id).eq("client_id", client_id),
        "challan_id", {str(c["id"]) for c in challans}, key="id",
        label="itc_04.lines")

    out = {
        "client_id": client_id,
        "financial_year": financial_year,
        "as_of": as_at.isoformat(),
        # Rule 45(3): chosen from the preceding year's recorded turnover, or both
        # readings shown where none is recorded (an unrecorded turnover is not nil).
        "period": {
            **period,
            "preceding_year_aato_paise": aato,
            "verified": itc.VERIFIED,
        },
        "readings": itc.window_counts(challans, lines, returns, financial_year,
                                      chosen=period["cadence"]),
        "selected_window": chosen.as_dict() if chosen else None,
        "table_4": None,
        "table_5a": None,
        "table_5b": None,
        "table_5c": None,
        # Still with the job worker TODAY, with the s.143 date for the balance.
        "outstanding": itc.balances(challans, lines, returns, as_at.isoformat()),
        # s.143(3)/(4) with Rule 45(4): the goods on these challans that were not back, and not supplied, in time.
        "deemed_supplies": itc.deemed_supplies(challans, lines, every_lot, as_at.isoformat()),
        "gaps": itc.statement_gaps([g for g in [itc.received_back_without_a_day_gap(
            itc.received_back_without_a_day(challans, lines, every_lot))] if g]),
        "nothing_is_filed": True,
        "verified": itc.VERIFIED,
        "ca_review_required": True,   # CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT
    }
    if chosen is not None:
        out["table_4"] = itc.table_4(challans, lines, chosen)
        out["table_5a"] = itc.table_5a(challans, lines, returns, chosen)
        out["table_5b"] = itc.table_5b(challans, lines, returns, chosen)
        out["table_5c"] = itc.table_5c(challans, lines, returns, chosen, _supply_invoices(db, firm_id, client_id, returns, chosen))
    return out


def _supply_invoices(db, firm_id: str, client_id: str, returns: list[dict], window: itc.Window) -> Optional[list[dict]]:
    """The client's issued sales invoices carrying the numbers the window's Table 5C lots name, or None where no lot names one."""
    numbers = {str(r.get("supply_invoice_no") or "").strip() for r in returns
               if itc.lot_kind(r) == itc.LOT_SUPPLIED and window.contains(r.get("returned_on"))} - {""}
    if not numbers:
        return None
    return fetch_all_in(
        lambda: db.table("client_sales_invoices").select("id, invoice_no, invoice_date")
        .eq("firm_id", firm_id).eq("client_id", client_id).neq("status", "draft").neq("status", "cancelled"),
        "invoice_no", numbers, key="id", label="itc_04.supply_invoices")


def _another_worker_problem(challan: dict, payload: dict) -> Optional[str]:
    """Why a lot said to be back from another job worker is not: the worker it names is the one the goods were sent to."""
    named = payload.get("other_worker_gstin")
    if payload.get("lot_kind") == itc.LOT_OTHER_WORKER and named and named == str(challan.get("consignee_gstin") or "").strip().upper():
        return (f"{named} is the job worker the goods were sent to on challan {challan.get('document_no')}, so this is not another job worker. "
                "Record it as goods back from the same job worker.")
    return None


def record_return(db, firm_id: str, client_id: str, challan_id: str, payload: dict,
                  actor_id: Optional[str] = None) -> dict:
    """Record one lot of goods sent for job work: back from the job worker, back from another one, or supplied from a job worker's premises.

    REFUSED, each in its own words and never clamped:
      * a line this client's challans do not hold (one fixed message — the
        response is not an existence oracle for another client's documents);
      * a challan that is not a job-work movement that has actually left
        (a draft has not, a cancelled one never did, and one already marked
        wholly received back has nothing left to return);
      * a date before the goods were sent, or in the future;
      * more than was sent — returned plus lost or wasted can never exceed the
        quantity on the line.

    When the returns have brought EVERY line of the challan back to nil the
    same database call stamps `received_back_on` and the status (migration 585,
    in the transaction that records the lot), on the latest day any lot came back:
    the whole-challan amendment door writes the same two columns in a statement of
    its own, so the two stop the s.143 clock the same way.
    """
    not_found = HTTPException(status_code=404,
                              detail="That challan line was not found for this client.")
    ln = (db.table("delivery_challan_lines").select(
        "id, challan_id, quantity, description")
        .eq("firm_id", firm_id).eq("client_id", client_id)
        .eq("id", payload["challan_line_id"]).limit(1).execute().data) or []
    # The path's challan must be the line's OWN: a mismatch is reported as the
    # same "not found" as a line that is not there, so neither is an oracle.
    if not ln or str(ln[0].get("challan_id")) != str(challan_id):
        raise not_found
    line = ln[0]
    ch = (db.table("delivery_challans").select(
        "id, client_id, document_no, document_date, reason, status, received_back_on, order_id, consignee_gstin")
        .eq("firm_id", firm_id).eq("client_id", client_id)
        .eq("id", line["challan_id"]).limit(1).execute().data) or []
    if not ch:
        raise not_found
    challan = ch[0]

    if str(challan.get("reason")) != dc.REASON_JOB_WORK:
        raise HTTPException(status_code=422, detail=(
            "Only goods sent for JOB WORK are returned on ITC-04. This challan was "
            "issued for another reason, whose own clock (if any) is stopped on the "
            "challan itself."))
    if challan.get("received_back_on") or str(challan.get("status")) == "received_back":
        raise HTTPException(status_code=409, detail=(
            f"Challan {challan.get('document_no')} is marked wholly received back "
            "— there is nothing left on it to return."))
    if str(challan.get("status")) != "issued":
        raise HTTPException(status_code=409, detail=dc.not_issued_sentence(challan.get("document_no"), challan.get("status")))

    returned_on = date.fromisoformat(str(payload["returned_on"])[:10])
    sent_on = date.fromisoformat(str(challan["document_date"])[:10])
    problem = dc.goods_back_problem(sent_on, returned_on, ist_today())
    if problem:
        raise HTTPException(status_code=422, detail=problem)
    # The job worker's own challan travels with the goods: not later than the day they came back (the box only hinted it; a date after it was stored).
    worker_challan_on = payload.get("job_worker_challan_date")
    problem = itc.job_worker_challan_problem(
        date.fromisoformat(str(worker_challan_on)[:10]) if worker_challan_on else None, returned_on)
    if problem:
        raise HTTPException(status_code=422, detail=problem)

    problem = _another_worker_problem(challan, payload)
    if problem:
        raise HTTPException(status_code=422, detail=problem)

    already = challan_writes.read_live_lots(lambda live: (challan_writes.live_only(db.table("delivery_challan_returns").select(
        "id, quantity_returned, quantity_lost_or_wasted")
        .eq("firm_id", firm_id).eq("client_id", client_id), live)
        .eq("challan_line_id", line["id"]).execute().data) or [])
    sent = Decimal(str(line.get("quantity") or 0))
    back = sum((Decimal(str(r.get("quantity_returned") or 0)) for r in already), Decimal(0))
    lost = sum((Decimal(str(r.get("quantity_lost_or_wasted") or 0)) for r in already), Decimal(0))
    now_back = Decimal(str(payload.get("quantity_returned") or 0))
    now_lost = Decimal(str(payload.get("quantity_lost_or_wasted") or 0))
    room = sent - back - lost
    if now_back + now_lost > room:
        raise HTTPException(status_code=409, detail=(
            f"{line.get('description')}: {sent:.3f} were sent, {back:.3f} have come "
            f"back and {lost:.3f} are recorded lost or wasted, so at most {room:.3f} "
            f"more can be recorded. A return is refused rather than trimmed — the "
            f"quantity on the line is what the job worker was sent."))

    # THE LOT AND THE STAMP ARE ONE TRANSACTION (POST-A-419, migration 585). The lot was inserted and then, when every line had come back, the challan was stamped received back in a second request:
    # a cancel between the two left a lot on a challan not marked back, and two lots that each fitted the line and not together both passed the check above. The function takes the challan's
    # lock first, asks the same things again, inserts the lot and stamps the challan on the latest day any lot came back, all in the one call. The checks above stay: they give the sentences.
    lot = {
        "returned_on": returned_on.isoformat(),
        "quantity_returned": str(now_back),
        "quantity_lost_or_wasted": str(now_lost),
        "job_worker_challan_no": payload.get("job_worker_challan_no"),
        "job_worker_challan_date": payload.get("job_worker_challan_date"),
        "nature_of_job_work": payload.get("nature_of_job_work"),
        "lot_kind": payload.get("lot_kind") or itc.LOT_SAME_WORKER,
        "other_worker_name": payload.get("other_worker_name"),
        "other_worker_gstin": payload.get("other_worker_gstin"),
        "other_worker_state_code": payload.get("other_worker_state_code"),
        "supply_invoice_no": payload.get("supply_invoice_no"),
        "supply_invoice_date": payload.get("supply_invoice_date"),
        "notes": payload.get("notes"),
        "created_by": actor_id,
        "challan_line_id": line["id"],
    }
    done = challan_writes.record_lot(db, firm_id, client_id, str(challan["id"]), lot, document_no=challan.get("document_no"))
    row = done.get("lot") or {}
    stamped = bool(done.get("challan_marked_received_back"))
    if stamped:
        # A challan marked received back delivers nothing against the order it names (POST-A-421): the order is derived again, as the amendment door does when it makes the same status.
        from services import sales_cycle_service
        sales_cycle_service.order_follows_goods_back(db, firm_id, challan.get("order_id"))

    return {**row, "challan_marked_received_back": stamped}


def retract_lot(db, firm_id: str, client_id: str, challan_id: str, lot_id: str, reason: str, actor_id: Optional[str] = None) -> dict:
    """Retract a lot recorded on FORM GST ITC-04 by mistake (POST-A-418, migration 651): a soft delete that keeps the row, the day, the person and the reason.

    The lot must be a live lot of THIS client's challan (one fixed 404 otherwise, as the record door answers: neither is an oracle for another client's documents). The database function
    takes the challan's lock, retracts, and puts a challan the lots had marked received back to issued with no back day when the live lots no longer bring every line back; the order the
    challan names is derived again when it did. WHAT IT DOES NOT ASK: whether the period's ITC-04 has been filed. The product records no ITC-04 filing (it is furnished on the portal by the
    principal), so there is nothing to ask and the screen says so. # CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT
    """
    why = (reason or "").strip()
    if not why:
        raise HTTPException(status_code=422, detail="Say why the lot is being retracted: the reason is kept with it.")
    ch = (db.table("delivery_challans").select("id, document_no, order_id, reason")
          .eq("firm_id", firm_id).eq("client_id", client_id).eq("id", challan_id).limit(1).execute().data) or []
    if not ch:
        raise HTTPException(status_code=404, detail="That challan was not found for this client.")
    done = challan_writes.retract_lot(db, firm_id, client_id, challan_id, lot_id, why, actor_id, document_no=ch[0].get("document_no"))
    if done.get("challan_back_to_issued"):
        from services import sales_cycle_service
        sales_cycle_service.order_follows_goods_back(db, firm_id, ch[0].get("order_id"))
    return {**(done.get("lot") or {}), "challan_back_to_issued": bool(done.get("challan_back_to_issued"))}

"""What is owed on a day for goods that have arrived and are not billed, worked out and recorded (POST-B-210). The rule is `domain/purchases/goods_accrual.py`.

EACH TIME IT IS RECORDED IS A RUN. The first posts the whole figure on the day and takes it back the next. A later one, after a bill was found or a price corrected, posts
only the change from the runs before it, the way the exchange-rate revaluation does (`domain/currency/fx_revaluation_service.py`), so nothing in the books is rewritten.
Taking a figure back altogether is a run whose figure is nothing.

A RUN THAT STOPPED HALF WAY IS FINISHED FIRST. The entry of the day and the one that takes it back are two postings. If the second did not go in, the figure would stay in
the books for good, so the run is kept as unfinished, the screen says so, and the next recording completes it before anything else.
"""
from __future__ import annotations

import logging
from datetime import date, timedelta
from decimal import Decimal
from typing import Any, Mapping, Optional

from fastapi import HTTPException

from core.db_paging import fetch_all, fetch_all_in
from core.ist_clock import ist_today
from domain.accounting import control_accounts as C
from domain.accounting import journal_source
from domain.currency import currency_service
from domain.day_text import day_text
from domain.money_sentence import rupee_text
from domain.purchases import goods_accrual as G
from domain.purchases.order_cycle import to_decimal
from domain.tds.provisions import provision
from services import named_row_ownership, period_lock_service, stock_position_service
from services.audit_service import log_event
from services.phase2_journal_service import phase2_journal_service
from services.purchase_cycle_service import quantity_text

_logger = logging.getLogger("caflow.goods_accrual")
OWED = "owed"

HOW_IT_WORKS = ("What has arrived and is not billed is owed for on the day the books are drawn up to: they are kept on accrual basis (Companies Act section 128(1); AS 1). "
                "It is recorded on that day and taken back the next, so the bill is booked in full when it comes.")
NO_CREDIT_YET = "GST is left out, because its credit waits for the supplier's invoice (CGST Act section 16(2)(a)). Where an order says the credit is blocked, the tax is part of the cost."
STALE = "What has arrived and is not billed has changed since this was recorded. Record it again and only the change is posted."


def _next_day(day: str) -> str:
    return (date.fromisoformat(day) + timedelta(days=1)).isoformat()


# ── Reads ────────────────────────────────────────────────────────────────────

def _arrived(db: Any, firm_id: str, client_id: str, as_at: str) -> list[dict]:
    return db.rpc("goods_received_not_billed", {"p_firm_id": firm_id, "p_client_id": client_id, "p_as_at": as_at}).execute().data or []


def _stock(db: Any, firm_id: str, client_id: str, as_at: str, rows: list[dict]) -> tuple[dict, dict]:
    """(each stock item's quantity on the day, each stock item's own unit), for the items the rows name."""
    items = sorted({str(r["service_catalogue_id"]) for r in rows if r.get("service_catalogue_id")})
    if not items:
        return {}, {}
    goods = {str(r["id"]): r.get("unit") for r in fetch_all_in(
        lambda: db.table("service_catalogue").select("id, unit, kind").eq("firm_id", firm_id).eq("client_id", client_id).eq("kind", "good"),
        "id", items, label="goods_accrual.items")}
    held = stock_position_service.position(db, firm_id, client_id, as_at)["items"] if goods else []
    return {str(r["service_catalogue_id"]): to_decimal(r.get("qty_units")) for r in held}, goods


def _runs(db: Any, firm_id: str, client_id: str, as_at: Optional[str] = None) -> list[dict]:
    def read():
        q = (db.table("goods_accruals").select("id, as_at, run_no, total_paise, journal_entry_id, reversal_entry_id, finished, made_at")
             .eq("firm_id", firm_id).eq("client_id", client_id))
        return q.eq("as_at", as_at) if as_at else q
    return sorted(fetch_all(read, label="goods_accrual.runs"), key=lambda r: (str(r["as_at"]), int(r["run_no"])))


def _recorded_lines(db: Any, firm_id: str, run_id: str) -> list[dict]:
    return sorted(fetch_all(lambda: db.table("goods_accrual_lines").select(
        "id, line_no, order_line_id, receipt_line_id, document_no, description, quantity, rate_paise, currency, exchange_rate, value_paise, blocked_tax_paise, goes_to, account_id")
        .eq("firm_id", firm_id).eq("accrual_id", run_id), label="goods_accrual.lines"), key=lambda r: int(r["line_no"]))


def _said_before(lines: list[dict]) -> tuple[dict[str, G.Answer], dict[str, Decimal]]:
    """What the last run was told: the price of a delivery nobody ordered, the ledger of what is not stock, and each currency's rate."""
    answers = {str(ln["order_line_id"] or ln["receipt_line_id"]): G.Answer(rate_paise=int(ln["rate_paise"]) if ln["receipt_line_id"] else None,
                                                                           account_id=str(ln["account_id"]) if ln["goes_to"] == G.COST else None)
               for ln in lines if ln["order_line_id"] or ln["receipt_line_id"]}
    return answers, {str(ln["currency"]): to_decimal(ln["exchange_rate"]) for ln in lines if ln["exchange_rate"]}


def _ledgers(db: Any, firm_id: str, client_id: str, working: G.Working) -> dict[str, str]:
    """The product's own ledgers this figure needs, and no others: a client that keeps no stock is not asked for a cost of goods sold."""
    asked = {p.goes_to for r in working.rows for p in r.parts if not (p.goes_to == G.COST and p.account_id)} | {OWED}
    return {name: phase2_journal_service._find_account(db, firm_id, client_id, ledger.pattern, system_key=ledger.key)
            for name, ledger in ((G.HELD, C.GOODS_BILL_AWAITED), (G.SOLD, C.COGS), (G.COST, C.PURCHASES), (OWED, C.GOODS_NOT_INVOICED)) if name in asked}


def _work_out(db: Any, firm_id: str, client_id: str, as_at: str, answers: Mapping[str, G.Answer], rates: Mapping[str, Decimal]) -> G.Working:
    rows = _arrived(db, firm_id, client_id, as_at)
    on_hand, stocked = _stock(db, firm_id, client_id, as_at, rows)
    # The rate a person types is for one whole unit of the currency; the amounts are in its hundredths, or its whole units where it has none (the yen).
    scaled = {ccy: rate * 100 / 10 ** currency_service.minor_unit(db, ccy) for ccy, rate in rates.items()}
    return G.work_out(rows, answers=answers, rates=scaled, on_hand=on_hand, stocked=stocked)


def _notes(working: G.Working, as_at: str) -> list[str]:
    notes = [HOW_IT_WORKS, NO_CREDIT_YET, *working.notes]
    named = sorted({str(r.row["vendor_name"]) for r in working.rows if r.row.get("tds_applicable") and r.row.get("vendor_name") and not r.gap})
    if named:
        notes.append(f"Tax is deducted at source from {', '.join(named)}. A sum credited to any account, whatever it is called, is treated as credited to the supplier "
                     f"({provision('credit_to_any_account', event_date=date.fromisoformat(as_at))}), so whether tax is due on this figure now is for you to decide. "
                     "Nothing is deducted here.")
    return notes


def _row_for_the_screen(owed: G.Owed, rates: Mapping[str, Decimal]) -> dict:
    row = owed.row
    return {"key": owed.key, "ordered": bool(row.get("order_line_id")), "receipt_id": row.get("receipt_id"), "document_no": row.get("document_no"),
            "vendor_id": row.get("vendor_id"), "vendor_name": row.get("vendor_name"), "description": row.get("description"), "unit": row.get("unit"),
            "received": quantity_text(to_decimal(row.get("received"))), "billed": quantity_text(to_decimal(row.get("billed"))), "unbilled": quantity_text(owed.quantity),
            "last_received_on": row.get("last_received_on"), "rate_paise": owed.rate_paise, "currency": row.get("currency") or "INR",
            "exchange_rate": str(rates[str(row["currency"])]) if owed.exchange_rate is not None else None, "amount_paise": owed.amount_paise, "gap": owed.gap,
            "parts": [{"goes_to": p.goes_to, "says": G.GOES_TO[p.goes_to], "quantity": quantity_text(p.quantity), "value_paise": p.value_paise,
                       "blocked_tax_paise": p.blocked_tax_paise, "account_id": p.account_id} for p in owed.parts]}


def _same(working: G.Working, recorded: list[dict]) -> bool:
    def told(rows):
        return sorted((str(k), str(g), int(v), int(t)) for k, g, v, t in rows)
    return told((r.key, p.goes_to, p.value_paise, p.blocked_tax_paise) for r in working.rows for p in r.parts) == \
        told((ln["order_line_id"] or ln["receipt_line_id"] or "", ln["goes_to"], ln["value_paise"], ln["blocked_tax_paise"]) for ln in recorded)


def _days(db: Any, firm_id: str, client_id: str) -> list[dict]:
    """The days something is recorded for, the latest first, each with its runs: an entry in the ledger names its run, and the screen opens that day."""
    days: dict[str, list[str]] = {}
    for run in _runs(db, firm_id, client_id):
        days.setdefault(str(run["as_at"]), []).append(str(run["id"]))
    return [{"as_at": day, "runs": days[day]} for day in sorted(days, reverse=True)]


def goods_owed_view(db: Any, firm_id: str, client_id: str, as_at: str, answers: Mapping[str, G.Answer], rates: Mapping[str, Decimal]) -> dict:
    """The working as at a day, beside what stands in the books for it."""
    runs = _runs(db, firm_id, client_id, as_at)
    standing = runs[-1] if runs else None
    recorded = _recorded_lines(db, firm_id, str(standing["id"])) if standing else []
    before, rates_before = _said_before(recorded)
    told = {**before, **{k: a for k, a in answers.items()}}
    all_rates = {**rates_before, **rates}
    working = _work_out(db, firm_id, client_id, as_at, told, all_rates)
    return {
        "as_at": as_at, "taken_back_on": _next_day(as_at), "rows": [_row_for_the_screen(r, all_rates) for r in working.rows], "total_paise": working.total_paise,
        "gaps": list(working.gaps), "notes": _notes(working, as_at), "currencies": sorted({str(r.row.get("currency")) for r in working.rows} - {"INR"}),
        "standing": {"total_paise": int(standing["total_paise"]), "run_no": standing["run_no"], "finished": bool(standing["finished"]), "made_at": standing.get("made_at"),
                     "journal_entry_id": standing.get("journal_entry_id"), "reversal_entry_id": standing.get("reversal_entry_id")} if standing else None,
        "changed": STALE if standing and int(standing["total_paise"]) and not _same(working, recorded) else None,
        "days": _days(db, firm_id, client_id), "ca_review_required": True}


# ── Recording it ─────────────────────────────────────────────────────────────

def _in_the_books(db: Any, firm_id: str, runs: list[dict]) -> dict[str, int]:
    """What the runs before have posted on the day, ledger by ledger: read from their entries, which are what the books hold."""
    entries = [str(r["journal_entry_id"]) for r in runs if r.get("journal_entry_id")]
    out: dict[str, int] = {}
    # The entries were read under the firm just above; a line carries its entry and no firm.
    for ln in fetch_all_in(lambda: db.table("journal_lines").select("id, journal_entry_id, account_id, debit_paise, credit_paise"), "journal_entry_id", entries,
                           label="goods_accrual.posted") if entries else []:
        out[str(ln["account_id"])] = out.get(str(ln["account_id"]), 0) + int(ln.get("debit_paise") or 0) - int(ln.get("credit_paise") or 0)
    return {a: v for a, v in out.items() if v}


def _finish(db: Any, firm_id: str, client_id: str, run: dict, actor: dict) -> None:
    """The entry that takes the figure back the next day, and the run marked finished. Asked again after a failure, it finds the one already posted."""
    entry = str(run["journal_entry_id"])
    there = db.table("journal_entries").select("id").eq("firm_id", firm_id).eq("reversal_of", entry).limit(1).execute().data
    back = str(there[0]["id"]) if there else phase2_journal_service.reverse_entry(
        db, firm_id=firm_id, entry_id=entry, reversal_date=_next_day(str(run["as_at"])), created_by=actor.get("id"),
        narration=f"Goods received and not billed on {day_text(str(run['as_at']))}, taken back")
    db.table("goods_accruals").update({"reversal_entry_id": back, "finished": True}).eq("id", run["id"]).eq("firm_id", firm_id).eq("client_id", client_id).execute()


def _reference(run: Mapping) -> str:
    """The entry's own number, which one run of one day has and no other."""
    return f"GRNI-{str(run['as_at'])}-{run['run_no']}"


def _finish_what_stopped(db: Any, firm_id: str, client_id: str, as_at: str, actor: dict) -> None:
    """A run that stopped half way is finished before another begins. Where it stopped before keeping its entry's id, the entry is found by its reference; one that
    posted nothing is taken out, so that the books and the runs never tell two figures."""
    for run in _runs(db, firm_id, client_id, as_at):
        if run["finished"]:
            continue
        entry = run.get("journal_entry_id")
        if not entry:
            posted = (db.table("journal_entries").select("id").eq("firm_id", firm_id).eq("client_id", client_id).eq("reference_no", _reference(run)).eq("entry_date", as_at)
                      .limit(1).execute().data)
            if not posted:
                db.table("goods_accruals").delete().eq("id", run["id"]).eq("firm_id", firm_id).eq("client_id", client_id).execute()
                continue
            entry = posted[0]["id"]
            db.table("goods_accruals").update({"journal_entry_id": entry}).eq("id", run["id"]).eq("firm_id", firm_id).eq("client_id", client_id).execute()
        _finish(db, firm_id, client_id, {**run, "journal_entry_id": entry}, actor)


def _refuse_a_day_it_cannot_go_on(db: Any, firm_id: str, client_id: str, as_at: str) -> None:
    if date.fromisoformat(as_at) > ist_today():
        raise HTTPException(status_code=422, detail="That day has not come yet, so what will have arrived by then is not known.")
    for day in (as_at, _next_day(as_at)):
        period_lock_service.assert_not_closed(db, firm_id, client_id, day)


def _ledger_of(part: G.Part, ledgers: Mapping[str, str]) -> str:
    return part.account_id if part.goes_to == G.COST and part.account_id else ledgers[part.goes_to]


def _keep_the_lines(db: Any, run: dict, working: G.Working, ledgers: Mapping[str, str], rates: Mapping[str, Decimal]) -> None:
    parts = [(owed, part) for owed in working.rows for part in owed.parts]
    if parts:
        db.table("goods_accrual_lines").insert([{
            "firm_id": run["firm_id"], "client_id": run["client_id"], "accrual_id": run["id"], "line_no": n, "order_line_id": owed.row.get("order_line_id"),
            "receipt_line_id": owed.row.get("receipt_line_id"), "document_no": owed.row.get("document_no"), "description": str(owed.row.get("description") or "Goods received"),
            "quantity": str(part.quantity), "rate_paise": owed.rate_paise or 0, "currency": owed.row.get("currency") or "INR",
            "exchange_rate": str(rates[str(owed.row["currency"])]) if owed.exchange_rate is not None else None, "value_paise": part.value_paise,
            "blocked_tax_paise": part.blocked_tax_paise, "goes_to": part.goes_to, "account_id": _ledger_of(part, ledgers),
        } for n, (owed, part) in enumerate(parts, start=1)]).execute()


def _claim_the_run(db: Any, row: dict) -> dict:
    """The run's own row, taken before anything is posted: two people recording the same day cannot both be the next run."""
    try:
        return (db.table("goods_accruals").insert({
            "firm_id": row["firm_id"], "client_id": row["client_id"], "as_at": row["as_at"], "run_no": row["run_no"], "total_paise": row["total_paise"],
            "finished": False, "made_by": row["made_by"]}).execute().data or [])[0]
    except Exception as e:
        if "23505" in str(getattr(e, "code", "")) or "duplicate key" in str(e):
            raise HTTPException(status_code=409, detail="Somebody else has just recorded this day. Open it again to see their figure.") from e
        raise


def _post(db: Any, firm_id: str, client_id: str, run: dict, moved: Mapping[str, int], owed_account: str, actor: dict) -> str:
    day = str(run["as_at"])
    lines = [{"account_id": a, "debit_paise": max(v, 0), "credit_paise": max(-v, 0),
              "narration": "Owed for goods received and not billed" if a == owed_account else "Goods received, bill not yet come"} for a, v in moved.items()]
    return phase2_journal_service._create_journal(
        db=db, firm_id=firm_id, client_id=client_id, entry_date=day, reference_no=_reference(run), entry_type="Journal", lines=lines, is_posted=True,
        narration=f"Goods received and not billed on {day_text(day)} (accrual basis: Companies Act s.128(1), AS 1)"
                  + (", corrected" if int(run["run_no"]) > 1 else ""),
        source_type=journal_source.GOODS_ACCRUAL, source_id=str(run["id"]), created_by=actor.get("id"))


def record_goods_owed(db: Any, firm_id: str, client_id: str, as_at: str, answers: Mapping[str, G.Answer], rates: Mapping[str, Decimal], actor: dict, *, nothing: bool = False) -> dict:
    """Record what is owed on the day, or, with `nothing`, take back what was. # CA REVIEW REQUIRED: a CA presses this for a day they name; nothing runs it by itself."""
    _refuse_a_day_it_cannot_go_on(db, firm_id, client_id, as_at)
    _finish_what_stopped(db, firm_id, client_id, as_at, actor)
    runs = _runs(db, firm_id, client_id, as_at)
    before, rates_before = _said_before(_recorded_lines(db, firm_id, str(runs[-1]["id"]))) if runs else ({}, {})
    all_rates = {**rates_before, **rates}
    working = G.Working(()) if nothing else _work_out(db, firm_id, client_id, as_at, {**before, **answers}, all_rates)
    ledgers = _ledgers(db, firm_id, client_id, working)
    _ledgers_are_the_clients(db, firm_id, client_id, answers)
    target = G.by_ledger(((_ledger_of(p, ledgers), p.amount_paise) for r in working.rows for p in r.parts), ledgers[OWED])
    moved = G.change(target, _in_the_books(db, firm_id, runs))
    if not moved:
        raise HTTPException(status_code=409, detail=("The books already hold this figure for the day, so there is nothing to post." if runs else
                                                     "Nothing that had arrived by this day is waiting for its bill at a known price, so there is nothing to record."))
    run = _claim_the_run(db, {"firm_id": firm_id, "client_id": client_id, "as_at": as_at, "run_no": int(runs[-1]["run_no"]) + 1 if runs else 1,
                      "total_paise": working.total_paise, "made_by": actor.get("id")})
    try:
        _keep_the_lines(db, run, working, ledgers, all_rates)
        entry = _post(db, firm_id, client_id, run, moved, ledgers[OWED], actor)
    except Exception:
        db.table("goods_accruals").delete().eq("id", run["id"]).eq("firm_id", firm_id).eq("client_id", client_id).execute()
        raise
    db.table("goods_accruals").update({"journal_entry_id": entry}).eq("id", run["id"]).eq("firm_id", firm_id).eq("client_id", client_id).execute()
    _finish(db, firm_id, client_id, {**run, "journal_entry_id": entry}, actor)
    log_event(firm_id, "goods_accrual", str(run["id"]), "record", actor_id=actor.get("auth_user_id"), actor_email=actor.get("email"),
              new_data={"client_id": client_id, "as_at": as_at, "run_no": run["run_no"], "total_paise": working.total_paise, "journal_entry_id": entry})
    said = (f"{rupee_text(working.total_paise)} is recorded as owed on {day_text(as_at)} and taken back on {day_text(_next_day(as_at))}." if working.total_paise else
            f"Nothing stands as owed on {day_text(as_at)} any more.")
    return {**goods_owed_view(db, firm_id, client_id, as_at, {}, {}), "ledgers": ledger_choices(db, firm_id, client_id), "said": said}


def _ledgers_are_the_clients(db: Any, firm_id: str, client_id: str, answers: Mapping[str, G.Answer]) -> None:
    named = sorted({a.account_id for a in answers.values() if a.account_id})
    if not named:
        return
    there = {str(r["id"]) for r in fetch_all_in(
        lambda: db.table("chart_of_accounts").select("id").eq("firm_id", firm_id).or_(f"client_id.eq.{client_id},client_id.is.null").eq("is_active", True)
        .in_("account_type", ["Expense", "Asset"]), "id", named, label="goods_accrual.ledgers")}
    if set(named) - there:
        raise HTTPException(status_code=422, detail="A ledger chosen for a cost is not one of this client's active cost or asset ledgers.")


def billed_on(db: Any, firm_id: str, client_id: str, receipt_id: str, bill_id: Optional[str], actor: dict) -> dict:
    """Which bill a delivery nobody ordered was billed on, or that nobody has said."""
    if bill_id is None:
        db.table("goods_receipts_billed").delete().eq("receipt_id", receipt_id).eq("firm_id", firm_id).eq("client_id", client_id).execute()
        return {"receipt_id": receipt_id, "bill_id": None}
    named_row_ownership.purchase_bill_is_the_clients(db, firm_id, client_id, bill_id)
    receipt, bill = (t[0] if t else {} for t in (
        db.table("goods_receipt_notes").select("id, vendor_id").eq("firm_id", firm_id).eq("client_id", client_id).eq("id", receipt_id).limit(1).execute().data,
        db.table("purchase_bills").select("id, vendor_id, status").eq("firm_id", firm_id).eq("client_id", client_id).eq("id", bill_id).limit(1).execute().data))
    if str(receipt.get("vendor_id")) != str(bill.get("vendor_id")):
        raise HTTPException(status_code=422, detail="That bill is another supplier's.")
    if bill.get("status") == "cancelled":
        raise HTTPException(status_code=422, detail="That bill is cancelled, so it bills nothing.")
    db.table("goods_receipts_billed").upsert({"receipt_id": receipt_id, "firm_id": firm_id, "client_id": client_id, "bill_id": bill_id, "said_by": actor.get("id")},
                                             on_conflict="receipt_id").execute()
    return {"receipt_id": receipt_id, "bill_id": bill_id}


def ledger_choices(db: Any, firm_id: str, client_id: str) -> list[dict]:
    """The ledgers a cost that is not stock may go to: this client's active cost and asset ledgers, its own first."""
    rows = fetch_all(lambda: db.table("chart_of_accounts").select("id, account_code, account_name, account_type, client_id").eq("firm_id", firm_id)
                     .or_(f"client_id.eq.{client_id},client_id.is.null").eq("is_active", True).in_("account_type", ["Expense", "Asset"]), label="goods_accrual.choices")
    return [{"id": r["id"], "name": r["account_name"], "code": r.get("account_code")}
            for r in sorted(rows, key=lambda r: (r["account_type"] != "Expense", r.get("client_id") is None, str(r["account_name"]).lower()))]



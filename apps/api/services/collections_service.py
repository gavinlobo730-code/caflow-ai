"""
Collections & AR (Amendment v1.1 §3.1, Batch 4) — a thin read/sweep layer over
the internal client's sales invoices + receipts. Partner-only (G1) at the router.

Approved model:
- Aging is DUE-DATE based: days_overdue = today - reference_date, where
  reference_date = invoice.due_date else invoice_date + credit_days.
- Overdue is DERIVED + denormalised (is_overdue / days_overdue / aging_bucket).
  Payment status is never mutated. paid invoices are never overdue.
- TDS deducted on firm fees is captured on the receipt (tds_paise); once an
  invoice is settled (cash + TDS), its outstanding is 0 and it leaves AR.

Owns no ledger/GST logic — reuses client_sales_invoices, the receipts engine,
internal_client_service, and timeline_service.
"""
import os
import logging
from datetime import date, datetime, timezone, timedelta
from typing import Optional

from services.internal_client_service import get_internal_client_id
from services.email_service import GENERIC_SEND_FAILURE_MESSAGE
from domain.reporting.party_advances import aging_bucket as _shared_aging_bucket
from core.ist_clock import ist_today
from domain.money_sentence import rupee_whole_text
from core.db_paging import fetch_all, fetch_all_in
from core import db_provider
from core.db_provider import privileged_for
from core.observability import capture_soft_failure

_USE_MOCK = not os.environ.get("SUPABASE_URL")
_logger = logging.getLogger("caflow.collections")

DEFAULT_CREDIT_DAYS = 30          # fallback when invoice.due_date is absent
REMINDER_INTERVAL_DAYS = 7        # collections reminder cadence (anti-spam)
_OPEN_STATUSES = ("issued", "partially_paid")


_db = db_provider.request_db


def _today() -> date:
    return ist_today()


def reference_due_date(inv: dict, credit_days: int = DEFAULT_CREDIT_DAYS) -> Optional[date]:
    """due_date when present, else invoice_date + the invoice's OWN snapshotted
    credit_days (preferred) or the supplied fallback. Invoices created after the
    credit-terms snapshot always carry due_date, so this fallback only applies to
    older rows."""
    if inv.get("due_date"):
        try:
            return date.fromisoformat(str(inv["due_date"])[:10])
        except ValueError as unreadable:
            # A DATE column that does not read as a date is damage: the invoice falls back to its date plus its credit days below,
            # and the log says the stored due date was not used (POST-A-021).
            capture_soft_failure(unreadable, operation="collections.due_date_unreadable", invoice_id=inv.get("id"))
    cd = inv.get("credit_days")
    eff_credit_days = int(cd) if cd is not None else credit_days
    if inv.get("invoice_date"):
        try:
            return date.fromisoformat(str(inv["invoice_date"])[:10]) + timedelta(days=eff_credit_days)
        except (ValueError, TypeError) as unreadable:
            # The invoice date is a DATE column and the credit days an integer: one that does not read is damage, said as the due
            # date's is above. There is then no reference date at all (None), and the invoice is not aged by a guessed one (POST-A-505).
            capture_soft_failure(unreadable, operation="collections.invoice_date_unreadable", invoice_id=inv.get("id"))
            return None
    return None


# One implementation, in domain/reporting/party_advances — this module, the
# customer statement and the vendor statement each carried an identical private
# copy, which is three places for one rule to drift in. Re-exported under the
# name this module has always used so its callers are unchanged.
aging_bucket = _shared_aging_bucket


def assess_invoice(inv: dict, today: Optional[date] = None,
                   credit_days: int = DEFAULT_CREDIT_DAYS) -> dict:
    """Return collections metadata for one invoice (pure; no I/O)."""
    today = today or _today()
    # Net outstanding = (total + debit notes) − cash/TDS settled (paid_paise) −
    # credit notes applied (credited_paise). TDS is correctly part of paid_paise
    # (settlement incl. §194 TDS); credit/debit notes must also move AR so aging
    # ties to the invoice sub-ledger (M13, CGST Act §34).
    outstanding = (int(inv.get("total_paise", 0))
                   + int(inv.get("debit_note_paise", 0) or 0)
                   - int(inv.get("paid_paise", 0))
                   - int(inv.get("credited_paise", 0) or 0))
    ref = reference_due_date(inv, credit_days)
    # NEVER NEGATIVE (PRE-A-010). `today - ref` is negative for an invoice that
    # is not yet due, and this value is persisted by `sweep_overdue` into
    # client_sales_invoices.days_overdue (migration 077: NOT NULL DEFAULT 0, no
    # CHECK), shown by the sales screen as "(Nd overdue)" and passed to the
    # client by the portal's safe_invoice - so -12 read "-12d overdue" to all
    # three. A count of days LATE has no negative: "not yet due" is
    # `is_overdue` false and the `not_due` bucket, which the clamp leaves as it
    # was (aging_bucket treats <= 0 as not_due, as the statement services'
    # `max(days, 0)` already assumed). `is_overdue` stays the only overdue flag.
    days_overdue = max((today - ref).days, 0) if ref else 0
    is_open = inv.get("status") in _OPEN_STATUSES and outstanding > 0
    is_overdue = bool(is_open and days_overdue > 0)
    return {
        "outstanding_paise": max(outstanding, 0),
        "days_overdue": days_overdue if is_open else 0,
        "is_overdue": is_overdue,
        "aging_bucket": aging_bucket(days_overdue) if is_open else None,
    }


def _open_invoices(firm_id: str, internal_id: Optional[str]) -> list[dict]:
    """The firm's OWN fee ledger — open invoices to the internal practice client.

    AN ABSENT SCOPE IS NOT "EVERY CLIENT". `internal_id` is
    `firms.internal_client_id`, and migration 074's own comment calls a NULL one
    an "unprovisioned firm" — a contemplated state, live on one of the two firms
    in production on 18-09-2026. This used to apply the id as `if internal_id:`,
    so an unprovisioned firm lost the client filter entirely and all three
    callers — the overdue sweep, the aging report and `send_overdue_reminders` —
    ran over every client's customer invoices, against this module's own header
    ("a thin read/sweep layer over the internal client's sales invoices") and
    all three of their docstrings.

    That was not harmless: `send_overdue_reminders` advanced `reminder_count`,
    and `email_service.send_payment_reminder_to_customer` escalates its tone on
    that number, so two real client invoices reached `reminder_count = 5` with
    ZERO reminders ever emailed — the next genuine send would have opened as a
    final demand to a customer never contacted. Migration 405 repairs those rows
    and splits the counters.

    An unprovisioned firm has an EMPTY fee ledger, so the answer is `[]`. That
    costs nothing that was working: measured before changing it, the PROVISIONED
    firm's 5,659 client invoices carried zero `is_overdue`, zero `aging_bucket`
    and zero `days_overdue` — correctly scoped, they had never been swept — and
    the sales screen's `isOverdueForUi` has always carried a due-date fallback
    for exactly that reason.

    MOCK MODE IS DIFFERENT AND THE DIFFERENCE IS REAL, not a leak of the same
    bug. `internal_client_service.get_internal_client_id` returns None
    unconditionally when there is no `SUPABASE_URL`, so mock mode cannot express
    an internal client at all and `MOCK_SALES_INVOICES` *is* the fee ledger.
    Two different facts wearing one `None`: "this firm has no fee ledger" and
    "this deployment has no such concept". They are told apart here, once.
    """
    if _USE_MOCK:
        from routers.sales_invoices import MOCK_SALES_INVOICES
        return [i for i in MOCK_SALES_INVOICES
                if i.get("firm_id") == firm_id
                and (internal_id is None or i.get("client_id") == internal_id)
                and i.get("status") in _OPEN_STATUSES
                and (int(i.get("total_paise", 0)) + int(i.get("debit_note_paise", 0) or 0)
                     - int(i.get("paid_paise", 0)) - int(i.get("credited_paise", 0) or 0)) > 0]
    if not internal_id:
        return []
    def make_q():
        # outstanding_paise is a generated column (migration 278) carrying exactly
        # the formula below — total + debit notes − paid − credited. Filtering on it
        # here keeps the fetch proportional to the number of invoices still owing
        # rather than to every issued/partially_paid invoice in the fee ledger
        # (CLAUDE.md, "Reporting performance"). The Python filter after the fetch is
        # retained: it is what mock mode and older test doubles run on.
        # client_id unconditionally: the guard above has already answered [] for
        # a firm with no fee ledger, so there is no longer a branch in which
        # this predicate is dropped.
        return (_db().table("client_sales_invoices").select("*")
                .eq("firm_id", firm_id).eq("client_id", internal_id)
                .in_("status", list(_OPEN_STATUSES))
                .gt("outstanding_paise", 0))
    rows = fetch_all(make_q)
    # Same outstanding formula as assess_invoice — a "partially_paid" invoice
    # whose debit note is the only thing still owed (paid_paise == total_paise)
    # must not be silently dropped from the sweep/aging/reminder pipeline.
    return [r for r in rows
            if int(r.get("total_paise", 0)) + int(r.get("debit_note_paise", 0) or 0)
               - int(r.get("paid_paise", 0)) - int(r.get("credited_paise", 0) or 0) > 0]


def sweep_overdue(firm_id: str, today: Optional[date] = None) -> dict:
    """Recompute + persist is_overdue / days_overdue / aging_bucket for open
    internal-client invoices. Idempotent; safe to run daily."""
    today = today or _today()
    internal_id = get_internal_client_id(firm_id)
    updated = 0
    for inv in _open_invoices(firm_id, internal_id):
        m = assess_invoice(inv, today)
        if _USE_MOCK:
            inv.update({"is_overdue": m["is_overdue"], "days_overdue": m["days_overdue"],
                        "aging_bucket": m["aging_bucket"]})
        else:
            privileged_for(_db()).table("client_sales_invoices").update({
                "is_overdue": m["is_overdue"], "days_overdue": m["days_overdue"],
                "aging_bucket": m["aging_bucket"],
            }).eq("id", inv["id"]).eq("firm_id", firm_id).eq("client_id", internal_id).execute()
        updated += 1
    return {"swept": updated}


#: The most invoices one ageing bucket LISTS (POST-A-099). The bucket's count and total stay the whole bucket's, and a list cut here says
#: so (`truncated`), most overdue first, so what is cut is what is least late.
BUCKET_LIST_CAP = 100


def _customer_names(firm_id: str, customer_ids: list[str]) -> Optional[dict[str, str]]:
    """{customer id: name} for the fee ledger's customers, or None when the read failed (the names are then unknown, never blank)."""
    if not customer_ids:
        return {}
    if _USE_MOCK:
        try:
            from routers.customers import MOCK_CUSTOMERS
        except ImportError:                                            # pragma: no cover
            return None
        return {c["id"]: c.get("name") for c in MOCK_CUSTOMERS if c.get("firm_id") == firm_id and c.get("id") in customer_ids}
    try:
        rows = fetch_all_in(lambda: _db().table("customers").select("id,name").eq("firm_id", firm_id),
                            "id", customer_ids, label="collections.ar_aging.customers")
    except Exception as exc:                                           # noqa: BLE001
        capture_soft_failure(exc, operation="collections.ar_aging.customers_unread")
        return None
    return {r["id"]: r.get("name") for r in rows}


def ar_aging(firm_id: str, today: Optional[date] = None, *, with_invoices: bool = False) -> dict:
    """AR aging across the internal client's open invoices (paise + counts per bucket).

    With `with_invoices`, each bucket also LISTS its invoices (POST-A-099): number, customer, the day the ageing runs from, days overdue
    and what is still owed, most overdue first (and so soonest due first in `not_due`, where every row is 0 days overdue), at most
    BUCKET_LIST_CAP per bucket with `truncated` saying when the list stopped. The
    figures are the same reading the totals are made of (`assess_invoice` over `_open_invoices`), so a bucket's list adds up to its
    total whenever it is not truncated. A customer whose name could not be read is `customer_name: None` and `customer_names_read`
    says why, so the screen can say "not read" rather than show a blank.
    """
    today = today or _today()
    internal_id = get_internal_client_id(firm_id)
    order = ("not_due", "0-30", "31-60", "61-90", "90+")
    buckets = {b: {"paise": 0, "count": 0} for b in order}
    listed: dict[str, list[dict]] = {b: [] for b in order}
    total_outstanding = 0
    overdue_paise = 0
    overdue_count = 0
    for inv in _open_invoices(firm_id, internal_id):
        m = assess_invoice(inv, today)
        b = m["aging_bucket"] or "not_due"
        buckets[b]["paise"] += m["outstanding_paise"]
        buckets[b]["count"] += 1
        total_outstanding += m["outstanding_paise"]
        if m["is_overdue"]:
            overdue_paise += m["outstanding_paise"]
            overdue_count += 1
        if with_invoices:
            ref = reference_due_date(inv)
            listed[b].append({
                "id": inv.get("id"),
                "invoice_no": inv.get("invoice_no"),
                "customer_id": inv.get("customer_id"),
                "invoice_date": str(inv.get("invoice_date") or "")[:10] or None,
                # The day the ageing is measured from: the invoice's due date, or its date plus its credit days where it has none.
                "ageing_from": ref.isoformat() if ref else None,
                "days_overdue": m["days_overdue"],
                "outstanding_paise": m["outstanding_paise"],
            })
    out = {
        "buckets": buckets,
        "total_outstanding_paise": total_outstanding,
        "overdue_paise": overdue_paise,
        "overdue_count": overdue_count,
    }
    if not with_invoices:
        return out
    names = _customer_names(firm_id, sorted({i["customer_id"] for rows in listed.values() for i in rows if i["customer_id"]}))
    invoices_by_bucket = {}
    for b in order:
        rows = sorted(listed[b], key=lambda i: (-int(i["days_overdue"] or 0), i["ageing_from"] or "", str(i["invoice_no"] or ""),
                                                str(i["id"] or "")))
        for i in rows:
            i["customer_name"] = (names or {}).get(i["customer_id"]) if names is not None else None
        invoices_by_bucket[b] = {"invoices": rows[:BUCKET_LIST_CAP], "truncated": len(rows) > BUCKET_LIST_CAP}
    out["invoices_by_bucket"] = invoices_by_bucket
    out["customer_names_read"] = names is not None
    out["list_cap"] = BUCKET_LIST_CAP
    return out


def _collected_and_tds(firm_id: str, internal_id: Optional[str],
                       date_from: Optional[str], date_to: Optional[str]) -> tuple[int, int]:
    """(cash collected, TDS receivable captured) from receipts in the window."""
    if _USE_MOCK:
        from routers.receipts import MOCK_RECEIPTS
        rows = [r for r in MOCK_RECEIPTS if r.get("firm_id") == firm_id
                and (internal_id is None or r.get("client_id") == internal_id)]
    else:
        def make_q():
            q = _db().table("receipts").select("id,amount_paise,tds_paise,receipt_date").eq("firm_id", firm_id)
            if internal_id:
                q = q.eq("client_id", internal_id)
            if date_from:
                q = q.gte("receipt_date", date_from)
            if date_to:
                q = q.lte("receipt_date", date_to)
            return q
        rows = fetch_all(make_q)
    if _USE_MOCK:
        if date_from:
            rows = [r for r in rows if str(r.get("receipt_date", "")) >= date_from]
        if date_to:
            rows = [r for r in rows if str(r.get("receipt_date", "")) <= date_to]
    cash = sum(int(r.get("amount_paise", 0)) for r in rows)
    tds = sum(int(r.get("tds_paise", 0)) for r in rows)
    return cash, tds


def dashboard(firm_id: str, date_from: Optional[str] = None, date_to: Optional[str] = None,
              today: Optional[date] = None) -> dict:
    """Firm Collections/AR dashboard KPIs (Partner-only). Operational metrics only;
    DSO/realization (Revenue Intelligence, FR-RI) are deferred to Phase 13+."""
    internal_id = get_internal_client_id(firm_id)
    aging = ar_aging(firm_id, today)
    cash, tds = _collected_and_tds(firm_id, internal_id, date_from, date_to)
    # top overdue clients (by outstanding) via billing_schedules.client_id mapping
    return {
        "total_receivable_paise": aging["total_outstanding_paise"],
        "aging": aging["buckets"],
        "overdue_paise": aging["overdue_paise"],
        "overdue_count": aging["overdue_count"],
        "tds_receivable_paise": tds,
        "collected_cash_paise": cash,
        "period": {"from": date_from, "to": date_to},
    }


# The window the collection-days figure is measured over. A rolling year, not the
# financial year: a firm in April has no settled invoices of its own year yet and
# the figure would read "unknown" for the month a partner most wants it.
COLLECTION_WINDOW_DAYS = 365


def fee_ledger_provisioned(firm_id: str) -> bool:
    """Whether this firm HAS a fee ledger to measure.

    `firms.internal_client_id` is NULL for an unprovisioned firm (migration 074
    calls it a contemplated state), and `_open_invoices` answers `[]` for one.
    That is "there is no ledger", which a dashboard must not render as "nobody
    owes the practice anything". Mock mode has no internal client at all and
    `MOCK_SALES_INVOICES` IS the fee ledger there, so it counts as provisioned —
    the same two-facts-one-None distinction `_open_invoices` records.
    """
    if _USE_MOCK:
        return True
    return bool(get_internal_client_id(firm_id))


def average_days_to_collect(firm_id: str, today: Optional[date] = None,
                            window_days: int = COLLECTION_WINDOW_DAYS) -> dict:
    """How long the practice's own fee invoices took to be paid, from receipts.

    `domain/billing/collection_days` is the rule (paise-weighted, per
    allocation, `None` where nothing settled). This fetches its input, bounded
    to the receipts dated inside the window — the answer is one number, so the
    read is proportional to a year of the practice's own receipts rather than to
    its whole history, and each step is paged (`fetch_all`) or chunked
    (`fetch_all_in`) because PostgREST truncates a response at ~1000 rows
    without saying so.

    FIRM-LEVEL, NOT CLIENT-SCOPED, like every other function in this module: the
    fee ledger is the practice's own and the router that serves it is
    Partner-only (G1). A caller who is not a Partner must not be handed it; the
    executive dashboard withholds it for them rather than narrowing it.
    """
    from domain.billing.collection_days import average_days_to_collect as rule

    today = today or _today()
    since = (today - timedelta(days=window_days)).isoformat()
    internal_id = get_internal_client_id(firm_id)

    if _USE_MOCK:
        from services.receipt_service import MOCK_RECEIPTS, MOCK_RECEIPT_ALLOCATIONS
        from routers.sales_invoices import MOCK_SALES_INVOICES
        receipts = {r["id"]: r for r in MOCK_RECEIPTS
                    if r.get("firm_id") == firm_id
                    and (internal_id is None or r.get("client_id") == internal_id)
                    and str(r.get("receipt_date", ""))[:10] >= since}
        invoices = {i["id"]: i for i in MOCK_SALES_INVOICES if i.get("firm_id") == firm_id}
        allocs = [a for a in MOCK_RECEIPT_ALLOCATIONS if a.get("receipt_id") in receipts]
    else:
        if not internal_id:
            # No fee ledger: nothing to measure. An unscoped receipts read here
            # would average EVERY client's receipts into the practice's figure.
            return {**rule([]).as_dict(), "window_days": window_days}
        db = _db()
        receipts = {r["id"]: r for r in fetch_all(
            lambda: (db.table("receipts").select("id,receipt_date")
                     .eq("firm_id", firm_id).eq("client_id", internal_id)
                     .gte("receipt_date", since)),
            label="collections.receipts")}
        # receipt_allocations carries no firm_id of its own (migration 050): it
        # is scoped through the receipts above, which are firm- AND client-
        # filtered, so no allocation of another firm's can be named here.
        allocs = fetch_all_in(
            lambda: (db.table("receipt_allocations")
                     .select("id,receipt_id,sales_invoice_id,allocated_paise,is_voided")),
            "receipt_id", list(receipts), label="collections.allocations")
        invoices = {i["id"]: i for i in fetch_all_in(
            lambda: (db.table("client_sales_invoices").select("id,invoice_date")
                     .eq("firm_id", firm_id)),
            "id", sorted({a["sales_invoice_id"] for a in allocs
                          if a.get("sales_invoice_id")}),
            label="collections.invoices")}

    rows = [{
        "allocated_paise": a.get("allocated_paise"),
        "is_voided": a.get("is_voided"),
        "receipt_date": (receipts.get(a.get("receipt_id")) or {}).get("receipt_date"),
        "invoice_date": (invoices.get(a.get("sales_invoice_id")) or {}).get("invoice_date"),
    } for a in allocs]
    return {**rule(rows).as_dict(), "window_days": window_days}


def executive_snapshot(firm_id: str, today: Optional[date] = None) -> dict:
    """The practice's own receivables position, for the Executive Dashboard.

    Composed from the two functions above and nothing else — `ar_aging` is
    already the Collections screen's own figure, so the dashboard's "outstanding
    invoices" and that screen's "total receivable" are one number by
    construction, not two that agree today.

    `available` False is the honest answer for a firm with no fee ledger. The
    dashboard used to render that as `outstanding_invoices: 0`.
    """
    if not fee_ledger_provisioned(firm_id):
        return {
            "available": False,
            "reason": ("This practice has no fee ledger yet — its own client has "
                       "not been provisioned, so there are no fee invoices to "
                       "total."),
        }
    aging = ar_aging(firm_id, today)
    collected = average_days_to_collect(firm_id, today)
    return {
        "available": True,
        "reason": None,
        "outstanding_invoices": sum(b["count"] for b in aging["buckets"].values()),
        "outstanding_amount_paise": aging["total_outstanding_paise"],
        "overdue_invoices": aging["overdue_count"],
        "overdue_amount_paise": aging["overdue_paise"],
        "avg_collection_days": collected["days"],
        "collection_basis": {
            "window_days": collected["window_days"],
            "allocations": collected["allocations"],
            "skipped": collected["skipped"],
            "settled_paise": collected["settled_paise"],
        },
    }


def flag_overdue_for_internal_followup(firm_id: str, today: Optional[date] = None) -> dict:
    """FLAG overdue fee invoices for the practice's own attention. SENDS NOTHING.

    `jobs/scheduler.py`'s own header has always called this "internal reminder
    logging (no email)" and that is exactly what it does: it writes a timeline
    entry and advances a counter. No email_service function is reached from
    here, and a test asserts that on the code rather than on this sentence.

    WHY IT HAS ITS OWN COUNTER (migration 405). It used to advance
    `reminder_count` / `last_reminded_at`, which are the columns
    `_dispatch_invoice_reminder` writes AFTER a real send — and
    `email_service.send_payment_reminder_to_customer` ESCALATES ITS TONE on that
    number: 1 is a friendly reminder, 2 is "Second reminder", 3 or more is
    "Final reminder ... significantly overdue". So every night this ran it spent
    a number the customer never received, and the first genuine email would have
    opened as a final demand. Production carried two such invoices at
    `reminder_count = 5` against zero reminder deliveries.

    THE CADENCE GATE THEREFORE READS ITS OWN COLUMN. Reading the emailed one cut
    both ways: a real send suppressed the internal note for a week, and an
    internal note suppressed a real send.

    AND IT SAYS WHAT HAPPENED. The timeline entry used to be headed "Payment
    Reminder Sent" and read "Reminder #5 for invoice X" — a false statement in
    the client's own timeline about a message nobody received.
    """
    from services.timeline_service import timeline_service
    today = today or _today()
    internal_id = get_internal_client_id(firm_id)
    cutoff = datetime.now(timezone.utc) - timedelta(days=REMINDER_INTERVAL_DAYS)
    flagged = 0
    for inv in _open_invoices(firm_id, internal_id):
        m = assess_invoice(inv, today)
        if not m["is_overdue"]:
            continue
        last = inv.get("last_internal_followup_at")
        if last:
            try:
                if datetime.fromisoformat(str(last).replace("Z", "+00:00")) > cutoff:
                    continue  # flagged recently — skip (anti-spam)
            except ValueError as unreadable:
                # The last follow-up's stamp does not read: the invoice is flagged as if it had none, and the log says why (POST-A-021).
                capture_soft_failure(unreadable, operation="collections.followup_stamp_unreadable", firm_id=firm_id,
                                     invoice_id=inv.get("id"))
        now_iso = datetime.now(timezone.utc).isoformat()
        count = int(inv.get("internal_followup_count", 0) or 0) + 1
        if _USE_MOCK:
            inv.update({"last_internal_followup_at": now_iso,
                        "internal_followup_count": count})
        else:
            privileged_for(_db()).table("client_sales_invoices").update({
                "last_internal_followup_at": now_iso,
                "internal_followup_count": count,
            }).eq("id", inv["id"]).eq("firm_id", firm_id).eq("client_id", inv.get("client_id")).execute()
        try:
            timeline_service.log(
                inv.get("client_id", ""), "ai", "Flagged for Collections Follow-up",
                f"Internal note #{count} for invoice {inv.get('invoice_no','')} "
                f"({rupee_whole_text(m['outstanding_paise'])} overdue {m['days_overdue']}d). "
                f"Nothing was sent to the customer.",
                "warning", firm_id=firm_id,
                entity_type="sales_invoice", entity_id=inv.get("id"),
                amount_paise=m["outstanding_paise"],
            )
        except Exception as swallowed:
            capture_soft_failure(swallowed, operation="collections.followup_timeline", firm_id=firm_id, invoice_id=inv.get('id'))
        flagged += 1
    return {"invoices_flagged_for_followup": flagged}


# ── Phase 4.2 — Customer-facing payment reminders (collections only) ──────────
# These send the CUSTOMER an overdue-payment reminder email (with the invoice PDF)
# and record the send in invoice_deliveries (kind='reminder'). They are purely
# informational: NO journal, NO statement, NO GST/cash-flow impact. Distinct from
# flag_overdue_for_internal_followup() above, which is the practice's internal
# fee-collections sweep (timeline-only, Partner dashboard) and emails nobody.
#
# THESE TWO ARE THE ONLY WRITERS OF THE TWO PAIRS OF COLUMNS AND THE PAIRS DO NOT
# CROSS (migration 405): _dispatch_invoice_reminder owns reminder_count /
# last_reminded_at, the sweep owns internal_followup_count /
# last_internal_followup_at. They shared one pair until 18-09-2026, which put a
# number on an email nobody had received -- and send_payment_reminder_to_customer
# escalates its tone on that number, so three sweep nights turned the customer's
# FIRST contact into a final demand.

# Only attach_pdf remains. enabled/interval_days/max_reminders governed the
# automatic bulk cadence run (run_due_reminders), removed entirely: it looped
# every open invoice unbounded and, on any firm with a large enough overdue
# backlog, could never finish in one pass — starving every job scheduled after
# it in the nightly sweep, for that firm, every single day. The manual,
# CA-initiated single-invoice send (send_invoice_reminder, below) is the only
# way a reminder goes out now; attach_pdf is the one setting it still reads.
REMINDER_DEFAULTS = {"attach_pdf": True}


def reminder_settings(firm_id: str, db=None) -> dict:
    """Per-firm reminder policy (currently just attach_pdf). Falls back to defaults."""
    if _USE_MOCK:
        return dict(REMINDER_DEFAULTS)
    db = db or _db()
    try:
        rows = db.table("reminder_settings").select("*").eq("firm_id", firm_id).limit(1).execute().data or []
        if rows:
            return {"attach_pdf": bool(rows[0].get("attach_pdf", True))}
    except Exception as swallowed:
        capture_soft_failure(swallowed, operation="collections.reminder_settings", firm_id=firm_id)
    return dict(REMINDER_DEFAULTS)


def update_reminder_settings(firm_id: str, fields: dict, db=None) -> dict:
    db = db or _db()
    payload = {k: v for k, v in fields.items() if k == "attach_pdf" and v is not None}
    payload["firm_id"] = firm_id
    payload["updated_at"] = datetime.now(timezone.utc).isoformat()
    privileged_for(db).table("reminder_settings").upsert(payload, on_conflict="firm_id").execute()
    return reminder_settings(firm_id, db=db)


def _customer_for(db, firm_id: str, customer_id: Optional[str]) -> dict:
    if not customer_id:
        return {}
    try:
        rows = (db.table("customers").select("id,name,email")
                .eq("id", customer_id).eq("firm_id", firm_id).limit(1).execute().data or [])
        return rows[0] if rows else {}
    except Exception:  # pragma: no cover
        return {}


def _client_supplier(db, firm_id: str, client_id) -> dict:
    """The CLIENT row a mail to their customer is written from — name and contact.

    ONE read serves the name in the body and the From display name and Reply-To
    on the header (practice_management-04), because a reminder sweep sends many
    of these and every extra read is a Singapore-to-Mumbai round trip. A missing
    client, or a read that fails, is an empty dict: the mail then carries the
    neutral word and the default sender, never the practice's.
    """
    if not db or not client_id:
        return {}
    try:
        return (db.table("clients").select("legal_name, client_name, email")
                .eq("id", client_id).eq("firm_id", firm_id)
                .maybe_single().execute()).data or {}
    except Exception:                       # noqa: BLE001 — see the docstring
        return {}


def _client_supplier_name(db, firm_id: str, client_id, supplier: Optional[dict] = None) -> str:
    """The name the CLIENT supplies under, for a mail to their customer.

    `legal_name` first, then `client_name` — the preference
    `invoice_pdf_service._client_party(legal_name_first=True)` applies to the
    invoice this reminder attaches, so the covering mail agrees with the
    document. A failure falls back to a neutral word rather than to the
    practice's name: no name at all is better than the wrong party's.

    `supplier` is the row `_client_supplier` already read, when the caller has
    one, so the name and the Reply-To do not cost two reads.
    """
    row = supplier if supplier is not None else _client_supplier(db, firm_id, client_id)
    return row.get("legal_name") or row.get("client_name") or "Your supplier"


def client_name_on_mails(db, firm_id: str, client_id) -> str:
    """The name a reminder to a client's customer is written in, for a screen that shows the mail before it goes (POST-B-087)."""
    return _client_supplier_name(db, firm_id, client_id)


def _dispatch_invoice_reminder(db, firm_id: str, inv: dict, customer: dict,
                               reminder_number: int, actor_id: Optional[str] = None,
                               attach_pdf: bool = True, manual: bool = False) -> bool:
    """Send ONE customer reminder, record the delivery, and on success advance
    last_reminded_at / reminder_count. Returns True on send success."""
    from services.email_service import send_payment_reminder_to_customer
    from services.invoice_pdf_service import get_sales_invoice_pdf
    from services.timeline_service import timeline_service

    to_email = (customer or {}).get("email")
    if not to_email:
        return False
    m = assess_invoice(inv)
    invoice_id = inv["id"]

    pdf_bytes = pdf_name = None
    if attach_pdf:
        try:
            pdf_bytes, pdf_name = get_sales_invoice_pdf(invoice_id, firm_id)
        except Exception as e:  # best-effort — still send the reminder text
            _logger.warning("Reminder PDF generation failed for %s: %s", invoice_id, e)

    delivery_id = None
    try:
        # Written with the privileged client (POST-A-008, the payment and delivery records), under the invoice's own firm and client.
        d = (privileged_for(db).table("invoice_deliveries").insert({
            "firm_id": firm_id, "client_id": inv.get("client_id"), "invoice_id": invoice_id,
            "kind": "reminder", "sent_to": to_email, "sent_by_id": actor_id, "status": "sending",
        }).execute().data or [{}])[0]
        delivery_id = d.get("id")
    except Exception as swallowed:
        capture_soft_failure(swallowed, operation="collections.delivery_log_insert", firm_id=firm_id, invoice_id=invoice_id)

    # WHOSE INVOICE IS OVERDUE — the CLIENT's, not the practice's (no finding;
    # found building SALES-13). A reminder demands payment, and naming the CA
    # practice on a mail to the client's own customer misstates who is owed.
    # `_client_supplier_name` applies the same `legal_name` preference the PDF
    # this mail attaches already uses.
    #
    # The same client row gives the From display name and the Reply-To
    # (practice_management-04): a customer answering a reminder is talking to
    # the SUPPLIER. The display name is applied only where the client HAS a
    # name — the neutral "Your supplier" is body text, never a header — and a
    # client with no address on record sets no Reply-To at all.
    supplier = _client_supplier(db, firm_id, inv.get("client_id"))
    firm_name = _client_supplier_name(db, firm_id, inv.get("client_id"), supplier=supplier)
    success, provider = send_payment_reminder_to_customer(
        to=to_email, customer_name=(customer or {}).get("name") or "Customer",
        firm_name=firm_name, invoice_no=inv.get("invoice_no", ""),
        invoice_date=str(inv.get("invoice_date", ""))[:10],
        due_date=str(inv["due_date"])[:10] if inv.get("due_date") else None,
        outstanding_paise=m["outstanding_paise"], reminder_number=reminder_number,
        pdf_bytes=pdf_bytes, pdf_filename=pdf_name,
        sender_name=supplier.get("legal_name") or supplier.get("client_name"),
        reply_to=supplier.get("email"))

    now_iso = datetime.now(timezone.utc).isoformat()
    if delivery_id:
        upd = {"status": "sent" if success else "failed"}
        if provider:
            upd["provider_message_id"] = provider
        if success:
            upd["sent_at"] = now_iso
        else:
            upd["error_message"] = GENERIC_SEND_FAILURE_MESSAGE
        try:
            privileged_for(db).table("invoice_deliveries").update(upd).eq("id", delivery_id).eq(
                "firm_id", firm_id).eq("client_id", inv.get("client_id")).execute()
        except Exception as swallowed:
            capture_soft_failure(swallowed, operation="collections.delivery_log_update", firm_id=firm_id, invoice_id=invoice_id, delivery_id=delivery_id)

    if success:
        try:
            privileged_for(db).table("client_sales_invoices").update({
                "last_reminded_at": now_iso, "reminder_count": reminder_number,
            }).eq("id", invoice_id).eq("firm_id", firm_id).eq("client_id", inv.get("client_id")).execute()
        except Exception as swallowed:
            capture_soft_failure(swallowed, operation="collections.reminder_counter", firm_id=firm_id, invoice_id=invoice_id)
        try:
            timeline_service.log(inv.get("client_id", ""), "ai", "Payment Reminder Emailed",
                                 f"Reminder #{reminder_number}{' (manual)' if manual else ''} for "
                                 f"invoice {inv.get('invoice_no', '')} emailed to {to_email}", "warning",
                                 firm_id=firm_id, entity_type="sales_invoice", entity_id=invoice_id,
                                 amount_paise=m["outstanding_paise"])
        except Exception as swallowed:
            capture_soft_failure(swallowed, operation="collections.reminder_timeline", firm_id=firm_id, invoice_id=invoice_id)
        try:
            from services.audit_service import log_event
            log_event(firm_id, "sales_invoice", invoice_id, "reminder_sent", actor_id=actor_id,
                      new_data={"reminder_number": reminder_number, "sent_to": to_email, "manual": manual},
                      metadata={"source": "payment_reminder"})
        except Exception as swallowed:
            capture_soft_failure(swallowed, operation="collections.reminder_audit", firm_id=firm_id, invoice_id=invoice_id)
    return success


def send_invoice_reminder(firm_id: str, invoice_id: str, actor_id: Optional[str] = None,
                          db=None) -> dict:
    """Manual single-invoice reminder (CA-initiated). Allowed for any OVERDUE
    invoice; bypasses the automatic cadence/cap but never sends before due."""
    from fastapi import HTTPException
    db = db or _db()
    rows = (db.table("client_sales_invoices").select("*")
            .eq("id", invoice_id).eq("firm_id", firm_id).limit(1).execute().data or [])
    inv = rows[0] if rows else None
    if not inv:
        raise HTTPException(status_code=404, detail="Invoice not found.")
    if not assess_invoice(inv)["is_overdue"]:
        raise HTTPException(status_code=422,
                            detail="Invoice is not overdue — reminders are for overdue invoices only.")
    customer = _customer_for(db, firm_id, inv.get("customer_id"))
    if not customer.get("email"):
        raise HTTPException(status_code=422, detail="Customer has no email address on file.")
    s = reminder_settings(firm_id, db=db)
    number = int(inv.get("reminder_count", 0)) + 1
    if not _dispatch_invoice_reminder(db, firm_id, inv, customer, number, actor_id=actor_id,
                                      attach_pdf=s["attach_pdf"], manual=True):
        raise HTTPException(status_code=502, detail="Reminder email could not be sent.")
    return {"sent": True, "to": customer["email"], "reminder_number": number}


def invoice_reminder_history(firm_id: str, invoice_id: str, db=None) -> list[dict]:
    db = db or _db()
    return (db.table("invoice_deliveries").select("*")
            .eq("firm_id", firm_id).eq("invoice_id", invoice_id).eq("kind", "reminder")
            .order("created_at", desc=True).execute().data or [])

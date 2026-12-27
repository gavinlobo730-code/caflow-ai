"""
Billing Orchestration (Amendment v1.1 §3.1) — a THIN service over the existing
accounting/Sales/GST engines. It owns NO ledger or GST logic: it materialises
billing_schedules into draft sales invoices in the internal client's books by
calling the existing Sales engine (routers.sales_invoices.create_invoice), and
tracks AR status from the existing receipts engine.

Design guarantees (Batch 3):
- REUSE, not reinvent: GST + invoice insert come from the Sales engine; the
  journal is posted by the existing issue path (phase2_journal_service). No
  second GST/accounting implementation is introduced.
- Idempotent / replay-safe / duplicate-safe: at most one invoice per
  (billing_schedule, period). Enforced by an existence check (fast path) AND the
  authoritative UNIQUE index uq_client_sales_invoices_billing_run (migration 075).
- Traceable: every generated invoice carries billing_schedule_id + billing_period;
  the originating practice client is billing_schedules.client_id; the linked
  customer is the invoice customer_id (client_firm_customer_links, G3).
- Partner-only (G1): billing endpoints require the Partner/Owner role.
- CA-confirm gate: generation produces a DRAFT; despatch/posting happens only on
  the existing draft->issue transition (reused), which is Partner-gated for the
  internal client.
"""
import os
import uuid
import logging
from datetime import date, datetime, timezone
from typing import Optional

from fastapi import HTTPException

# SalesInvoiceLineIn, not the shared InvoiceLineIn: SalesInvoiceIn.lines is
# typed to the sales-invoice line, which is the one that may carry a
# §15(3)(a) discount. See models/invoices.SalesInvoiceLineIn for why the
# credit and debit notes deliberately cannot.
from models.invoices import SalesInvoiceIn, SalesInvoiceLineIn
from services.internal_client_service import get_internal_client_id
from services.numbering import draft_placeholder_invoice_no
from core.ist_clock import ist_today
from domain import recurrence
from domain.billing import practice_sac, time_rate
from core import db_provider
from core.db_provider import privileged_for

_USE_MOCK = not os.environ.get("SUPABASE_URL")
_logger = logging.getLogger("caflow.billing")

# The SAC on a fee line is the one a Partner chose for the schedule (`billing_schedules.sac_code`, POST-A-606); there is no
# constant. `domain/billing/practice_sac.py` holds the codes and says why there is no default.

# In-memory stores (mock mode only) — mirrors the convention in sales_invoices.py.
MOCK_BILLING_SCHEDULES: list[dict] = []
MOCK_CLIENT_LINKS: list[dict] = []


_db = db_provider.request_db


def _today_iso() -> str:
    return ist_today().isoformat()


# ── Period + cadence helpers ─────────────────────────────────────────────────

def period_for(cadence: str, run_date: Optional[str]) -> str:
    """Deterministic period label for idempotency (one invoice per schedule/period)."""
    d = date.fromisoformat(run_date) if run_date else ist_today()
    if cadence == "monthly":
        return f"{d.year}-{d.month:02d}"
    if cadence == "quarterly":
        return f"{d.year}-Q{(d.month - 1) // 3 + 1}"
    if cadence == "annual":
        start = d.year if d.month >= 4 else d.year - 1  # Indian FY
        return f"{start}-{str(start + 1)[2:]}"
    return "ONCE"  # one_time


#: The cadence engine's name for each billing cadence. Billing keeps its own vocabulary ("annual"); the arithmetic is
#: `domain/recurrence`, the one engine recurring invoices and journals use (POST-A-215).
_RECURRENCE_FREQUENCY = {"monthly": "monthly", "quarterly": "quarterly", "annual": "yearly"}


def next_run_after(cadence: str, current: Optional[str], anchor: Optional[str] = None) -> Optional[str]:
    """Next run date after a generated period (None for one_time → schedule closes).

    Month ends CLAMP AGAINST THE ANCHOR, the day the schedule began on, and not against the previous run: a retainer that
    starts on the 31st runs 31 Oct, 30 Nov, 31 Dec, 31 Jan, 28 Feb. This used to cap the day at 28 and step from the previous
    date, so it ran on the 28th from the first short month on. A schedule with no anchor (one made before migration 511 and
    never edited) is measured from `current`, which is no worse than before.
    """
    frequency = _RECURRENCE_FREQUENCY.get(cadence)
    if frequency is None:
        return None
    base = date.fromisoformat(current) if current else ist_today()
    start = date.fromisoformat(str(anchor)[:10]) if anchor else base
    return recurrence.next_occurrence(frequency, start, after=base).isoformat()


# ── Guardrail G3 — one customer per practice client (idempotent) ─────────────

def ensure_customer_link(firm_id: str, practice_client_id: str, internal_client_id: str) -> str:
    """Return the internal-client customer id linked to this practice client,
    creating the customer + link on first use. The UNIQUE(firm_id, client_id) on
    client_firm_customer_links is the authoritative single-link guarantee (G3)."""
    if _USE_MOCK:
        for lk in MOCK_CLIENT_LINKS:
            if lk["firm_id"] == firm_id and lk["client_id"] == practice_client_id:
                return lk["internal_customer_id"]
        cust_id = str(uuid.uuid4())
        MOCK_CLIENT_LINKS.append({
            "id": str(uuid.uuid4()), "firm_id": firm_id,
            "client_id": practice_client_id, "internal_customer_id": cust_id,
        })
        return cust_id

    db = _db()
    existing = (
        db.table("client_firm_customer_links")
        .select("internal_customer_id")
        .eq("firm_id", firm_id).eq("client_id", practice_client_id).limit(1).execute()
    )
    if existing.data:
        cust_id = existing.data[0]["internal_customer_id"]
        _refresh_the_customer_snapshot(db, firm_id, practice_client_id, internal_client_id, cust_id)
        return cust_id

    # task #230 audit finding: defense-in-depth twin of the router's
    # assert_client_access(body.client_id) guard — this read was previously
    # unscoped by firm_id, so ANY client id (including another firm's) would
    # resolve here and its real PAN/GSTIN would be copied into a customer row
    # in THIS firm's books. Scoped to the caller's own firm; a client that
    # doesn't belong to this firm must fail loud, not silently fall back to
    # "Client" with blank identifiers.
    pc = (
        db.table("clients").select("client_name, gstin, pan, state_code")
        .eq("id", practice_client_id).eq("firm_id", firm_id).limit(1).execute()
    )
    if not pc.data:
        raise HTTPException(status_code=404,
                            detail="Billing schedule's client not found for this firm.")
    pcd = pc.data[0]
    cust = privileged_for(db).table("customers").insert({
        "firm_id": firm_id,
        "client_id": internal_client_id,           # customer lives in the internal client's books
        "name": pcd.get("client_name") or "Client",
        "gstin": pcd.get("gstin"),
        "pan": pcd.get("pan"),
        "state_code": pcd.get("state_code"),
    }).execute()
    cust_id = cust.data[0]["id"]
    try:
        db.table("client_firm_customer_links").insert({
            "firm_id": firm_id, "client_id": practice_client_id, "internal_customer_id": cust_id,
        }).execute()
        return cust_id
    except Exception as e:  # unique(firm_id, client_id) race — another link won
        _logger.warning("customer-link race for client %s: %s", practice_client_id, e)
        privileged_for(db).table("customers").update({"is_active": False}).eq("id", cust_id).execute()
        again = (
            db.table("client_firm_customer_links").select("internal_customer_id")
            .eq("firm_id", firm_id).eq("client_id", practice_client_id).limit(1).execute()
        )
        if again.data:
            return again.data[0]["internal_customer_id"]
        raise


#: The columns of the practice's customer that are a copy of the client's own record, each by the name the client carries it under.
_SNAPSHOT_FIELDS = (("name", "client_name", "Client"), ("gstin", "gstin", None), ("pan", "pan", None), ("state_code", "state_code", None))


def _refresh_the_customer_snapshot(db, firm_id: str, practice_client_id: str, internal_client_id: str, cust_id: str) -> None:
    """Bring the practice's customer back in line with the client's record, so a fee invoice is raised on the client's CURRENT name,
    GSTIN, PAN and state (POST-A-216). The customer was a snapshot taken at first use and never refreshed, so a client that changed its
    name or registered for GST was billed under what it was called the day it was first billed.

    The client's record is the truth: a GSTIN or PAN the client no longer carries is cleared on the customer. Only the columns that
    differ are written, on the customer of THIS firm and the practice's own client (the privileged client has no row security), and a
    refresh that cannot be made never blocks the billing run: the invoice is raised on what the customer holds and the failure is
    reported."""
    from core.observability import capture_soft_failure
    try:
        pc = (db.table("clients").select("client_name, gstin, pan, state_code")
              .eq("id", practice_client_id).eq("firm_id", firm_id).limit(1).execute().data or [])
        cust = (db.table("customers").select("name, gstin, pan, state_code")
                .eq("id", cust_id).eq("firm_id", firm_id).eq("client_id", internal_client_id).limit(1).execute().data or [])
        if not pc or not cust:
            return
        changes = {}
        for column, source, fallback in _SNAPSHOT_FIELDS:
            wanted = pc[0].get(source) or fallback
            if (cust[0].get(column) or None) != (wanted or None):
                changes[column] = wanted
        if changes:
            (privileged_for(db).table("customers").update(changes)
             .eq("id", cust_id).eq("firm_id", firm_id).eq("client_id", internal_client_id).execute())
    except Exception as exc:  # noqa: BLE001 - reported below; billing goes on
        capture_soft_failure(exc, operation="billing.refresh_customer_snapshot", firm_id=firm_id, client_id=practice_client_id)


# ── Idempotency lookup ───────────────────────────────────────────────────────

def _find_generated(firm_id: str, schedule_id: str, period: str) -> Optional[dict]:
    if _USE_MOCK:
        from routers.sales_invoices import MOCK_SALES_INVOICES
        for inv in MOCK_SALES_INVOICES:
            if inv.get("billing_schedule_id") == schedule_id and inv.get("billing_period") == period:
                return inv
        return None
    res = (
        _db().table("client_sales_invoices").select("*")
        .eq("firm_id", firm_id).eq("billing_schedule_id", schedule_id)
        .eq("billing_period", period).limit(1).execute()
    )
    return res.data[0] if res.data else None


def _stamp_billing_fields(firm_id: str, invoice: dict, schedule_id: str, period: str) -> dict:
    """Attach traceability to a freshly-created invoice. The UNIQUE index is the
    authoritative duplicate backstop; on conflict we drop the just-created draft
    and return the invoice that won."""
    fields = {"billing_schedule_id": schedule_id, "billing_period": period, "source": "billing"}
    if _USE_MOCK:
        invoice.update(fields)
        return invoice
    invoice_id = invoice["id"]
    try:
        upd = (privileged_for(_db()).table("client_sales_invoices").update(fields)
               .eq("id", invoice_id).eq("firm_id", firm_id).eq("client_id", invoice.get("client_id")).execute())
        return upd.data[0] if upd.data else {**invoice, **fields}
    except Exception as e:  # unique(billing_schedule_id, billing_period) race
        _logger.warning("duplicate billing run for schedule %s period %s: %s", schedule_id, period, e)
        # remove the orphan draft (no journal posted yet) and return the winner
        # The FK column is sales_invoice_id, not invoice_id. As written this
        # raised 42703, so the recovery path never reached the two statements
        # below it: the orphan draft invoice was left behind AND the caller got
        # an "unknown column" error instead of the winning invoice.
        # The lines carry no firm of their own; `invoice_id` is the draft this very call created for the firm's own practice client.
        privileged_for(_db()).table("client_sales_invoice_lines").delete().eq("sales_invoice_id", invoice_id).execute()
        (privileged_for(_db()).table("client_sales_invoices").delete()
         .eq("id", invoice_id).eq("firm_id", firm_id).eq("client_id", invoice.get("client_id")).execute())
        winner = _find_generated(firm_id, schedule_id, period)
        if winner:
            return winner
        raise


# ── Generation ───────────────────────────────────────────────────────────────

def generate_for_schedule(firm_id: str, schedule: dict, current_user: dict,
                          period: Optional[str] = None) -> dict:
    """Idempotently generate a DRAFT sales invoice for one schedule/period.
    Returns {invoice, period, created, idempotent}."""
    internal_id = get_internal_client_id(firm_id)
    if not internal_id and not _USE_MOCK:
        raise HTTPException(status_code=409,
                            detail="Provision the firm's practice (internal client) before billing.")
    cadence = schedule.get("cadence", "monthly")
    period = period or period_for(cadence, schedule.get("next_run_date"))

    existing = _find_generated(firm_id, schedule["id"], period)
    if existing:
        # A draft for THIS run's period is already on file. If the schedule is still sitting on the run date that period
        # belongs to, the advance after the earlier generation never happened (the invoice was stamped and the schedule
        # update then failed), and returning here without advancing left the schedule due for ever, counted "skipped" by
        # every run. Advance it. A period asked for explicitly that is NOT the schedule's own current period is a re-read
        # of an old one and moves nothing.
        if period == period_for(cadence, schedule.get("next_run_date")):
            _advance_schedule(firm_id, schedule, cadence)
        return {"invoice": existing, "period": period, "created": False, "idempotent": True}

    # No code, no draft: the code is the Partner's choice for the kind of service billed, and a draft under a guessed one would
    # carry it into GSTR-1 (POST-A-606). Asked before the customer link, which is a write.
    sac_code = (schedule.get("sac_code") or "").strip()
    if practice_sac.sac_problem(sac_code):
        raise HTTPException(status_code=409, detail=practice_sac.NEEDS_A_CODE)

    internal_id = internal_id or "mock-internal"
    customer_id = ensure_customer_link(firm_id, schedule["client_id"], internal_id)

    line = SalesInvoiceLineIn(
        service_catalogue_id=schedule["service_id"],
        description=schedule.get("description") or "Professional fees",
        hsn_sac=sac_code, quantity=1,
        rate_paise=int(schedule["amount_paise"]),
        gst_rate_percent=float(schedule.get("gst_rate", 18) or 0),
        is_service=True,
    )
    inv_in = SalesInvoiceIn(
        client_id=internal_id, customer_id=customer_id,
        # Sales invoice numbering is fully manual (no CA present in an
        # unattended billing run) — a placeholder the CA must replace with
        # the real invoice number before Issue. See draft_placeholder_invoice_no.
        invoice_no=draft_placeholder_invoice_no(),
        invoice_date=_today_iso(),
        due_date=schedule.get("due_date"), lines=[line],
        notes=f"Auto-generated from billing schedule {schedule['id']} for {period}",
    )

    # REUSE the Sales engine (GST + insert + timeline + mock/DB paths).
    from routers.sales_invoices import create_invoice
    resp = create_invoice(inv_in, current_user)
    if not resp.get("success"):
        raise HTTPException(status_code=500, detail=resp.get("error") or "Invoice generation failed")
    invoice = _stamp_billing_fields(firm_id, resp["data"], schedule["id"], period)

    _advance_schedule(firm_id, schedule, cadence)
    return {"invoice": invoice, "period": period, "created": True, "idempotent": False}


def _advance_schedule(firm_id: str, schedule: dict, cadence: str) -> None:
    nxt = next_run_after(cadence, schedule.get("next_run_date"), schedule.get("anchor_date"))
    updates = {"next_run_date": nxt}
    if nxt is None:  # one_time schedule completes after a single run
        updates["is_active"] = False
    if _USE_MOCK:
        schedule.update(updates)
        return
    # The server's own client (POST-A-879): the schedule was read under the firm and its client asked for by the route.
    (privileged_for(_db()).table("billing_schedules").update(updates)
     .eq("id", schedule["id"]).eq("firm_id", firm_id).eq("client_id", schedule["client_id"]).execute())


# ── Schedules ────────────────────────────────────────────────────────────────

def list_schedules(firm_id: str, active_only: bool = False) -> list[dict]:
    if _USE_MOCK:
        out = [s for s in MOCK_BILLING_SCHEDULES if s["firm_id"] == firm_id]
        return [s for s in out if s.get("is_active", True)] if active_only else out
    q = _db().table("billing_schedules").select("*").eq("firm_id", firm_id)
    if active_only:
        q = q.eq("is_active", True)
    return q.order("next_run_date").execute().data or []


def get_schedule(firm_id: str, schedule_id: str) -> Optional[dict]:
    if _USE_MOCK:
        return next((s for s in MOCK_BILLING_SCHEDULES
                     if s["id"] == schedule_id and s["firm_id"] == firm_id), None)
    res = (_db().table("billing_schedules").select("*")
           .eq("id", schedule_id).eq("firm_id", firm_id).limit(1).execute())
    return res.data[0] if res.data else None


def create_schedule(firm_id: str, data: dict, created_by: Optional[str]) -> dict:
    payload = {
        "firm_id": firm_id,
        "client_id": data["client_id"],
        "arrangement": data["arrangement"],
        "service_id": data.get("service_id"),
        "sac_code": data.get("sac_code"),
        "amount_paise": int(data["amount_paise"]),
        "gst_rate": float(data.get("gst_rate", 18) or 0),
        "cadence": data["cadence"],
        "next_run_date": data.get("next_run_date") or _today_iso(),
        "is_active": data.get("is_active", True),
        # The signed letter that agreed this fee, when the Partner named one (migration 880). A link: no fee is ever taken from it.
        "engagement_letter_id": data.get("engagement_letter_id") or None,
        "created_by": created_by,
    }
    # The cadence is measured from the day the schedule starts on (migration 511).
    payload["anchor_date"] = payload["next_run_date"]
    if not _USE_MOCK:
        # `billing_schedules.service_id` is a global foreign key: a service of another firm pinned that firm's service as in use (POST-A-353).
        from services import named_row_ownership
        named_row_ownership.service_is_the_practices(_db(), firm_id, payload["service_id"])
        named_row_ownership.signed_letter_is_the_clients(_db(), firm_id, payload["client_id"], payload["engagement_letter_id"])
    if _USE_MOCK:
        payload["id"] = str(uuid.uuid4())
        payload["created_at"] = datetime.now(timezone.utc).isoformat()
        MOCK_BILLING_SCHEDULES.append(payload)
        return payload
    # The INSERT names its columns in a LITERAL so
    # tests/test_backend_columns_exist_pg.py can check every one against the
    # real schema — a payload passed by name is invisible to it, and a wrong
    # key does not fail one column: PostgREST rejects the whole row with
    # PGRST204. `update_schedule` cannot do this (a PATCH's key set is
    # variable), so it closes the chain from the other end instead: its
    # `editable` tuple is asserted to be a subset of these names.
    return privileged_for(_db()).table("billing_schedules").insert({
        "firm_id": payload["firm_id"],
        "client_id": payload["client_id"],
        "arrangement": payload["arrangement"],
        "service_id": payload["service_id"],
        "sac_code": payload["sac_code"],
        "amount_paise": payload["amount_paise"],
        "gst_rate": payload["gst_rate"],
        "cadence": payload["cadence"],
        "next_run_date": payload["next_run_date"],
        "anchor_date": payload["anchor_date"],
        "is_active": payload["is_active"],
        "engagement_letter_id": payload["engagement_letter_id"],
        "created_by": payload["created_by"],
    }).execute().data[0]


def update_schedule(firm_id: str, schedule_id: str, data: dict,
                    actor_id: Optional[str] = None, db=None, *, client_id: str) -> Optional[dict]:
    """Change a schedule in place. Returns None when there is no such schedule
    for this firm, so the router can 404 rather than silently succeeding.

    WHY THIS EXISTS. There was no update path at all — create, list, get,
    generate and run, and nothing to change a fee with. A retainer whose fee
    goes up is the ordinary case, and without this the only way to record it
    was a second schedule, which then bills the client twice.

    ONLY THE FIELDS A CA CHANGES. `client_id` is not among them: moving a
    schedule to another client would silently re-point every invoice already
    generated against it, and `_find_generated`'s idempotency key is
    (schedule, period) — so the new client's first period would be treated as
    already billed. Raise a new schedule for a new client.
    """
    # NOT `description` or `due_date`. `BillingScheduleIn` accepts both and
    # `billing_schedules` HAS NEITHER COLUMN (migration 073, unchanged since):
    # create_schedule silently drops them, and `generate_for_schedule` then
    # reads `schedule.get("description")` / `.get("due_date")` and always finds
    # None — so every generated invoice line says "Professional fees" and
    # carries no due date. That is a pre-existing gap and adding the columns is
    # a migration; what must not happen here is WRITING them, because
    # PostgREST rejects the whole row on an unknown key (PGRST204) — so a CA
    # editing a fee and typing a description would have the fee change fail
    # silently. `test_every_updatable_field_is_a_column_the_create_path_writes`
    # holds this list to the columns create_schedule actually writes.
    editable = ("arrangement", "cadence", "amount_paise", "gst_rate",
                "service_id", "sac_code", "next_run_date", "is_active", "engagement_letter_id")
    fields = {k: data[k] for k in editable if k in data and data[k] is not None}
    # The one field an edit may take away: sent as null (or ""), the schedule names no letter.
    if "engagement_letter_id" in data:
        fields["engagement_letter_id"] = data["engagement_letter_id"] or None
    if "amount_paise" in fields:
        fields["amount_paise"] = int(fields["amount_paise"])
    if "gst_rate" in fields:
        fields["gst_rate"] = float(fields["gst_rate"])
    if "is_active" in fields:
        fields["is_active"] = bool(fields["is_active"])
    if "next_run_date" in fields:
        # Editing the next run date by hand re-bases the schedule: the new date is the day it is measured from now.
        fields["anchor_date"] = fields["next_run_date"]
    # The filter above is `is not None`, NOT truthiness, and that is the whole
    # point: `is_active: False` and `amount_paise: 0` are real values a caller
    # means, and `if data[k]` would silently drop both — the first making it
    # impossible to pause a retainer at all.
    if not fields:
        return get_schedule(firm_id, schedule_id)

    # `db` is injectable so the DATABASE branch below can be exercised without
    # one: it is the only statement of the firm filter that mock mode cannot
    # reach, and a negative control that deleted it passed the whole suite.
    # Same convention recurring_invoice_service states for the same reason.
    if _USE_MOCK and db is None:
        row = next((s for s in MOCK_BILLING_SCHEDULES
                    if s["id"] == schedule_id and s["firm_id"] == firm_id), None)
        if row is None:
            return None
        row.update(fields)
        row["updated_at"] = datetime.now(timezone.utc).isoformat()
        return row

    if "service_id" in fields:
        # Asked only when the service CHANGES: the retainer screen sends the stored one back on every edit, and a schedule that already names
        # a service must still have its fee edited (POST-A-353).
        from services import named_row_ownership
        handle = db or _db()
        stored = (handle.table("billing_schedules").select("service_id").eq("id", schedule_id).eq("firm_id", firm_id).limit(1).execute().data or [{}])[0]
        if str(stored.get("service_id") or "") != str(fields["service_id"]):
            named_row_ownership.service_is_the_practices(handle, firm_id, fields["service_id"])
    if fields.get("engagement_letter_id"):
        from services import named_row_ownership
        handle = db or _db()
        whose = (handle.table("billing_schedules").select("client_id").eq("id", schedule_id).eq("firm_id", firm_id).limit(1).execute().data or [{}])[0]
        named_row_ownership.signed_letter_is_the_clients(handle, firm_id, whose.get("client_id"), fields["engagement_letter_id"])
    fields["updated_at"] = datetime.now(timezone.utc).isoformat()
    # ONE mechanism, not two. The `.eq("firm_id", …)` on the UPDATE is what
    # scopes this — a schedule belonging to another firm matches no row, so
    # `res.data` is empty and the caller gets None. A `get_schedule` pre-check
    # would say the same thing a round trip earlier and, being the only
    # statement of the rule that mock mode cannot reach, would go untested:
    # a negative control that deleted it passed the whole suite.
    # `client_id` is the client the route asserted: the server's own client answers to no row policy, so the write names it (POST-A-879).
    res = (privileged_for(db or _db()).table("billing_schedules").update(fields)
           .eq("id", schedule_id).eq("firm_id", firm_id).eq("client_id", client_id).execute())
    return res.data[0] if res.data else None


def preview_due(firm_id: str, as_of: Optional[str] = None) -> list[dict]:
    """Active schedules whose next_run_date is due, with the period that would be
    generated and whether an invoice already exists (idempotent preview, no writes)."""
    as_of = as_of or _today_iso()
    due = []
    for s in list_schedules(firm_id, active_only=True):
        nrd = s.get("next_run_date")
        if nrd and nrd <= as_of:
            period = period_for(s.get("cadence", "monthly"), nrd)
            existing = _find_generated(firm_id, s["id"], period)
            due.append({
                "schedule_id": s["id"], "client_id": s["client_id"],
                "cadence": s.get("cadence"), "amount_paise": s.get("amount_paise"),
                "period": period, "already_generated": bool(existing),
                # No draft is made for it until a Partner chooses its code (POST-A-606).
                "needs_code": not existing and bool(practice_sac.sac_problem(s.get("sac_code"))),
            })
    return due


# ── Batch 5: billable / cost-rate capture + unbilled-work visibility ─────────
# This module captures and shows rates; it computes no margin. `users.cost_rate_paise` — what an hour of a member's
# time costs the practice — IS read by one computation, `/api/analytics/profitability` (POST-B-321), through
# `cost_rates_by_user` below: cost is that rate times the hours the member recorded, and a member with no rate is
# unknown there, never zero. It is not what an hour BILLS at, which is `default_billable_rate_paise`.

MOCK_COST_RATES: dict = {}   # mock-mode staff cost rates {user_id: paise}


def group_unbilled(entries: list[dict]) -> dict:
    """Group billable, not-yet-billed time entries by client and by work item.
    Pure: filters is_billable AND billed_invoice_id IS NULL. No cost, no margin.

    The same assembler the database path uses (`fold_unbilled`), so the in-memory
    answer and the SQL function's cannot be two answers: work with no rate is the
    `no_rate` section and adds nothing to any value."""
    answer = time_rate.fold_unbilled(time_rate.group_unbilled_entries(entries))
    answer["no_rate"]["entries"] = [
        {k: e.get(k) for k in ("id", "user_id", "client_id", "task_id", "description",
                               "started_at", "duration_minutes", "engagement_id")}
        for e in entries
        if (g := time_rate.entry_group(e)) is not None and not g["priced"]
    ][:time_rate.NO_RATE_LIST_LIMIT]
    return answer


def unbilled_work(firm_id: str, client_id: Optional[str] = None) -> dict:
    """Unbilled-work view: billable, not-yet-billed time grouped by client and
    work item with its billable value (integer paise), and — apart — the time that
    has no rate.

    THE TOTAL IS AGGREGATED WHERE THE ROWS ARE (`public.unbilled_time_summary`,
    migration 451). This used to read every unbilled entry with `.select("*")`:
    proportional to the work and capped silently at ~1000 rows, so a busy firm's
    total came back short by whatever the cap removed, with no error.
    """
    if _USE_MOCK:
        return group_unbilled([])
    db = _db()
    params: dict = {"p_firm_id": firm_id}
    if client_id:
        params["p_client_id"] = client_id
    groups = db.rpc("unbilled_time_summary", params).execute().data or []
    answer = time_rate.fold_unbilled(groups)
    if answer["no_rate"]["count"]:
        q = (db.table("time_entries")
             .select("id, user_id, client_id, task_id, description, started_at, "
                     "duration_minutes, engagement_id")
             .eq("firm_id", firm_id).eq("is_billable", True)
             .is_("billed_invoice_id", "null")
             .is_("billable_rate_paise", "null").is_("hourly_rate_paise", "null")
             .gt("duration_minutes", 0)
             .order("started_at", desc=True).limit(time_rate.NO_RATE_LIST_LIMIT))
        if client_id:
            q = q.eq("client_id", client_id)
        entries = q.execute().data or []
        names = _staff_names(firm_id, {e.get("user_id") for e in entries})
        answer["no_rate"]["entries"] = [
            {**e, "user_name": names.get(str(e.get("user_id")))} for e in entries]
    return answer


def _staff_names(firm_id: str, user_ids: set) -> dict:
    """id -> name for the people on a short list. Service role: under the
    caller's own JWT `users` shows them only themselves."""
    wanted = sorted({str(u) for u in user_ids if u})
    if not wanted:
        return {}
    from core.supabase_client import get_service_supabase
    rows = (get_service_supabase().table("users").select("id, full_name, email")
            .eq("firm_id", firm_id).in_("id", wanted).execute().data) or []
    return {str(r["id"]): r.get("full_name") or r.get("email") for r in rows}


def cost_rates_by_user(firm_id: str) -> dict[str, Optional[int]]:
    """`{user_id: cost rate in whole paise, or None}` for every member of the firm: what profitability prices an hour at.

    None is "nobody has said what an hour of this person costs" and is not 0. The privileged client, naming the firm,
    for `list_staff_cost_rates`'s reason: `users` shows a signed-in caller their own row only. Read in keyset pages,
    because a figure is built from it."""
    from core.db_paging import fetch_all
    from domain.practice import profitability
    if _USE_MOCK:
        return profitability.clean_cost_rates(MOCK_COST_RATES)
    rows = fetch_all(
        lambda: db_provider.service_db().table("users").select("id, cost_rate_paise").eq("firm_id", firm_id),
        key="id", label="staff cost rates",
    )
    return profitability.clean_cost_rates({r["id"]: r.get("cost_rate_paise") for r in rows})


def list_staff_cost_rates(firm_id: str) -> list[dict]:
    """Staff cost rates (partner-visible), one row per member: `id`, `full_name`, `role`, `is_active`, `cost_rate_paise`
    (None when nobody has said). The same keys in mock and live mode: the mock used to answer `user_id` where the
    database answers `id`, so a screen written against one would have shown nothing against the other."""
    if _USE_MOCK:
        return [{"id": uid, "full_name": None, "role": None, "is_active": True, "cost_rate_paise": rate}
                for uid, rate in MOCK_COST_RATES.items()]
    # The privileged client, naming the firm: `users` shows a signed-in caller their own row only (migrations 153 and 506),
    # so read as the caller this listed one person, the Partner asking, as though that were the firm's staff. The route has
    # asked billing:read and the statement is pinned to the caller's firm.
    rows = (db_provider.service_db().table("users").select("id, full_name, role, is_active, cost_rate_paise")
            .eq("firm_id", firm_id).is_("deleted_at", None).execute().data or [])
    return rows


def set_staff_cost_rate(firm_id: str, user_id: str, cost_rate_paise: Optional[int]) -> dict:
    """Set a staff member's cost rate (integer paise, or None to clear)."""
    if cost_rate_paise is not None and int(cost_rate_paise) < 0:
        raise HTTPException(status_code=422, detail="cost_rate_paise must be non-negative")
    if _USE_MOCK:
        MOCK_COST_RATES[user_id] = cost_rate_paise
        return {"user_id": user_id, "cost_rate_paise": cost_rate_paise}
    # THE PRIVILEGED CLIENT, deliberately (ledger POST-A-320): migration 153 left the signed-in role UPDATE on `users.full_name`
    # and nothing else (migration 194 undid that and 246 granted it again, so the grant that stands is 246's), so under the caller's own sign-in (USE_USER_JWT, the production default) this update was refused with
    # 42501 for everyone, a Partner included, while a double accepted it. The route (`rbac("billing", "write")`) has already
    # decided who may set a rate, and the statement names the firm, so the privileged client takes nothing the policy gave.
    # `time_rates_service`, this function's sibling for the billable rate, does the same.
    row = (db_provider.service_db().table("users").update({"cost_rate_paise": cost_rate_paise})
           .eq("id", user_id).eq("firm_id", firm_id).execute())
    if not row.data:
        # a member of another firm, or no member at all: the update matched nothing, and saying the rate was set would be a lie
        raise HTTPException(status_code=404, detail="No such member in this firm.")
    # the same two fields the mock returns, and no more: the privileged client hands back the whole `users` row
    return {"user_id": user_id, "cost_rate_paise": row.data[0].get("cost_rate_paise")}


# `mark_time_entries_billed` WAS HERE AND IS GONE (POST-B-194). Nothing called it, it marked an entry whether or not it was
# already billed, and it counted its attempts as rows. Marking is `time_billing_service._claim` now: one statement that
# takes only entries still unbilled, compared with what was asked for.


def run_due(firm_id: str, current_user: dict, as_of: Optional[str] = None) -> dict:
    """Generate drafts for all due schedules. Idempotent: already-generated
    schedules are skipped (counted separately)."""
    as_of = as_of or _today_iso()
    generated, skipped, needs_code = [], [], []
    for s in list_schedules(firm_id, active_only=True):
        nrd = s.get("next_run_date")
        if not (nrd and nrd <= as_of):
            continue
        period = period_for(s.get("cadence", "monthly"), nrd)
        if practice_sac.sac_problem(s.get("sac_code")) and not _find_generated(firm_id, s["id"], period):
            # Named, not skipped in silence, and NOT advanced: the schedule stays due, so the period is billed once a Partner chooses
            # its code (POST-A-606).
            needs_code.append({"schedule_id": s["id"], "client_id": s.get("client_id"), "period": period,
                               "reason": practice_sac.NEEDS_A_CODE})
            continue
        result = generate_for_schedule(firm_id, s, current_user)
        (generated if result["created"] else skipped).append({
            "schedule_id": s["id"], "period": result["period"],
            "invoice_id": result["invoice"].get("id"),
        })
    return {"generated": generated, "skipped": skipped, "needs_code": needs_code,
            "generated_count": len(generated), "skipped_count": len(skipped), "needs_code_count": len(needs_code)}

"""
Income Tax Computation Workspace — snapshot management, disallowances, deductions, losses.
IT Act 1961 — Sections 40A(3), 43B, 80C–80JJAA, 72 (carry-forward of losses).

# CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT to Income Tax Portal
"""
from __future__ import annotations

import json
import logging
import os
from datetime import datetime, timezone
from typing import Optional
from uuid import uuid4
from core import db_provider
from core.db_provider import privileged_for
from core.ist_clock import fy_bounds
from domain.day_text import day_text

_logger = logging.getLogger("caflow.tax.workspace")
_USE_MOCK = not os.environ.get("SUPABASE_URL")

_MOCK_SNAPSHOTS: dict[str, dict] = {}
_MOCK_DISALLOWANCES: dict[str, dict] = {}
_MOCK_DEDUCTIONS: dict[str, dict] = {}
_MOCK_LOSSES: dict[str, dict] = {}

# How many times a snapshot save re-reads the version after losing a race to
# another save for the same client and year. Five concurrent savers is far past
# anything a practice does; past it the caller's 409 is the honest answer.
_SNAPSHOT_VERSION_ATTEMPTS = 5


_supabase = db_provider.request_db


# Income figures persisted as first-class snapshot columns. The insert used to
# spread the caller's raw `income` dict as top-level columns — any unknown key
# (a typo, a new frontend field) made the whole insert fail with an unknown-
# column error. Only these keys become columns (migration 156 defines them);
# everything else remains available inside computation_json, which stores the
# full computation result anyway.
_INCOME_COLUMNS = frozenset({
    "gross_salary_paise",
    "business_income_paise",
    "other_income_paise",
    "total_disallowances_paise",
    "advance_tax_paid_paise",
    "tds_deducted_paise",
    "taxable_income_paise",
    "tax_liability_paise",
    "net_payable_paise",
    "is_refund",
})


def _income_columns(income: dict) -> dict:
    return {k: v for k, v in (income or {}).items() if k in _INCOME_COLUMNS}


# ── Snapshots ─────────────────────────────────────────────────────────────────

def save_computation_snapshot(
    firm_id: str,
    client_id: str,
    financial_year: str,
    assessment_year: str,
    regime: str,
    income: dict,
    computation_result: dict,
    created_by: str,
    notes: str | None = None,
) -> dict:
    """
    Create an immutable versioned computation snapshot.
    Each save increments the version — old snapshots are never mutated.
    """
    if _USE_MOCK:
        existing = [
            s for s in _MOCK_SNAPSHOTS.values()
            if s["firm_id"] == firm_id and s["client_id"] == client_id
            and s["financial_year"] == financial_year
        ]
        version = len(existing) + 1
        snap = {
            "id": str(uuid4()),
            "firm_id": firm_id,
            "client_id": client_id,
            "financial_year": financial_year,
            "assessment_year": assessment_year,
            "version": version,
            "regime": regime,
            **income,
            "computation_json": computation_result,
            "status": "draft",
            "notes": notes,
            "created_by": created_by,
            "created_at": datetime.now(timezone.utc).isoformat(),
        }
        _MOCK_SNAPSHOTS[snap["id"]] = snap
        return snap

    sb = _supabase()
    base = {
        "firm_id": firm_id,
        "client_id": client_id,
        "financial_year": financial_year,
        "assessment_year": assessment_year,
        "regime": regime,
        **_income_columns(income),
        "computation_json": computation_result,
        "status": "draft",
        "notes": notes,
        "created_by": created_by,
    }
    # The version is read and then written, so two saves for the same client
    # and year at the same moment read the same maximum. The database is the
    # referee — migration 319 declares UNIQUE (firm_id, client_id,
    # financial_year, version) — so the loser gets a 23505 and NOT a duplicate
    # row. What used to happen next was a 409 telling the CA to press Save
    # again; what happens now is that the loser reads the new maximum and
    # writes the next version itself, which is all the CA would have done.
    # ONLY a unique violation is retried: any other failure would fail the
    # same way again, and retrying it would hide it behind a delay.
    from core.exceptions import _sqlstate
    last_error: Exception | None = None
    for _attempt in range(_SNAPSHOT_VERSION_ATTEMPTS):
        existing = sb.table("tax_computation_snapshots").select("version").eq(
            "firm_id", firm_id
        ).eq("client_id", client_id).eq("financial_year", financial_year).execute()
        version = (max((r["version"] for r in existing.data), default=0) + 1) if existing.data else 1
        row = {**base, "version": version}
        try:
            res = sb.table("tax_computation_snapshots").insert(row).execute()
        except Exception as exc:                                  # noqa: BLE001
            if _sqlstate(exc) != "23505":
                raise
            last_error = exc
            continue
        return res.data[0] if res.data else row
    # Every attempt lost its race. Hand the last unique violation to the
    # caller, whose 409 ("another snapshot was saved at the same moment") is
    # the honest answer for a save that was contended this many times.
    assert last_error is not None
    raise last_error


def list_snapshots(firm_id: str, client_id: str, financial_year: str) -> list[dict]:
    if _USE_MOCK:
        return [
            s for s in _MOCK_SNAPSHOTS.values()
            if s["firm_id"] == firm_id and s["client_id"] == client_id
            and s["financial_year"] == financial_year
        ]
    sb = _supabase()
    res = sb.table("tax_computation_snapshots").select("*").eq(
        "firm_id", firm_id
    ).eq("client_id", client_id).eq("financial_year", financial_year).order(
        "version", desc=True
    ).execute()
    return res.data or []


def get_snapshot(firm_id: str, snapshot_id: str) -> Optional[dict]:
    """Fetch a single snapshot by id, scoped to firm_id. Used by the router
    to resolve the snapshot's client before checking assignment scope."""
    if _USE_MOCK:
        s = _MOCK_SNAPSHOTS.get(snapshot_id)
        return s if s and s.get("firm_id") == firm_id else None
    sb = _supabase()
    res = sb.table("tax_computation_snapshots").select("*").eq(
        "id", snapshot_id
    ).eq("firm_id", firm_id).execute()
    return res.data[0] if res.data else None


def review_snapshot(firm_id: str, snapshot_id: str, reviewed_by: str) -> dict:
    """Mark snapshot as reviewed. IT Act — CA must review before filing."""
    if _USE_MOCK:
        if snapshot_id in _MOCK_SNAPSHOTS:
            _MOCK_SNAPSHOTS[snapshot_id]["status"] = "reviewed"
            _MOCK_SNAPSHOTS[snapshot_id]["reviewed_by"] = reviewed_by
            _MOCK_SNAPSHOTS[snapshot_id]["reviewed_at"] = datetime.now(timezone.utc).isoformat()
        return _MOCK_SNAPSHOTS.get(snapshot_id, {})
    sb = _supabase()
    res = sb.table("tax_computation_snapshots").update({
        "status": "reviewed",
        "reviewed_by": reviewed_by,
        "reviewed_at": datetime.now(timezone.utc).isoformat(),
    }).eq("id", snapshot_id).eq("firm_id", firm_id).execute()
    return res.data[0] if res.data else {}


# ── Disallowances ─────────────────────────────────────────────────────────────

def create_disallowance(
    firm_id: str,
    client_id: str,
    financial_year: str,
    section: str,
    description: str,
    amount_paise: int,
    created_by: str,
    auto_detected: bool = False,
    evidence_document_id: str | None = None,
    journal_entry_id: str | None = None,
    notes: str | None = None,
) -> dict:
    """
    IT Act Section 40A(3): cash payments >₹10,000.
    IT Act Section 43B: statutory liabilities (PF/ESI/GST/Bonus) allowed only on actual payment.
    """
    if _USE_MOCK:
        row: dict = {
            "id": str(uuid4()),
            "firm_id": firm_id,
            "client_id": client_id,
            "financial_year": financial_year,
            "section": section,
            "description": description,
            "amount_paise": amount_paise,
            "auto_detected": auto_detected,
            "evidence_document_id": evidence_document_id,
            "journal_entry_id": journal_entry_id,
            "notes": notes,
            "status": "pending",
            "created_by": created_by,
            "created_at": datetime.now(timezone.utc).isoformat(),
        }
        _MOCK_DISALLOWANCES[row["id"]] = row
        return row

    sb = _supabase()
    row = {
        "firm_id": firm_id,
        "client_id": client_id,
        "financial_year": financial_year,
        "section": section,
        "description": description,
        "amount_paise": amount_paise,
        "auto_detected": auto_detected,
        "evidence_document_id": evidence_document_id,
        "journal_entry_id": journal_entry_id,
        "notes": notes,
        "status": "pending",
        "created_by": created_by,
    }
    res = sb.table("tax_disallowances").insert(row).execute()
    return res.data[0] if res.data else row


def list_disallowances(firm_id: str, client_id: str, financial_year: str) -> list[dict]:
    if _USE_MOCK:
        return [
            d for d in _MOCK_DISALLOWANCES.values()
            if d["firm_id"] == firm_id and d["client_id"] == client_id
            and d["financial_year"] == financial_year
        ]
    sb = _supabase()
    res = sb.table("tax_disallowances").select("*").eq("firm_id", firm_id).eq(
        "client_id", client_id
    ).eq("financial_year", financial_year).order("created_at", desc=True).execute()
    return res.data or []


def get_disallowance(firm_id: str, disallowance_id: str) -> Optional[dict]:
    """Fetch a single disallowance by id, scoped to firm_id. Used by the
    router to resolve the disallowance's client before checking assignment
    scope."""
    if _USE_MOCK:
        d = _MOCK_DISALLOWANCES.get(disallowance_id)
        return d if d and d.get("firm_id") == firm_id else None
    sb = _supabase()
    res = sb.table("tax_disallowances").select("*").eq(
        "id", disallowance_id
    ).eq("firm_id", firm_id).execute()
    return res.data[0] if res.data else None


def update_disallowance_status(
    firm_id: str, disallowance_id: str, status: str
) -> dict:
    """Accept or reject a disallowance — requires CA review."""
    if _USE_MOCK:
        if disallowance_id in _MOCK_DISALLOWANCES:
            _MOCK_DISALLOWANCES[disallowance_id]["status"] = status
        return _MOCK_DISALLOWANCES.get(disallowance_id, {})
    sb = _supabase()
    res = sb.table("tax_disallowances").update({"status": status}).eq(
        "id", disallowance_id
    ).eq("firm_id", firm_id).execute()
    return res.data[0] if res.data else {}


def auto_detect_40a3(firm_id: str, client_id: str, financial_year: str, created_by: str) -> list[dict]:
    """IT Act §40A(3): surface cash payments for the CA to review.

    §40A(3) disallows expenditure where the payment — or the AGGREGATE of
    payments made to a person in a day — exceeds ₹10,000 otherwise than by
    account-payee cheque, draft or electronic mode.

    WHAT THIS RETURNS, AND WHAT IT DOES NOT DECIDE
        The scan reads the CREDIT side of cash accounts (money leaving; a cash
        payment credits cash) aggregated per day per counterparty account. It
        used to read the debit side, which is money coming IN — so it produced
        the client's cash RECEIPTS as though they were disallowable payments,
        and never surfaced a single real one. See migration 288.

        The ledger carries no party dimension, so "aggregate paid to a person
        in a day" is not derivable; the per-day-per-counterparty-account total
        is the closest honest proxy and is what the amount reflects. Rule 6DD
        exempts a long list of payments (banking companies, government where
        legal tender is required, a producer for agricultural produce, a
        village without banking facilities, and more), and the second proviso
        raises the limit to ₹35,000 for plying, hiring or leasing goods
        carriages — all facts about the payee that no ledger scan can settle.

        So every row created here is a CANDIDATE for CA review, recorded with
        status pending, never a determination. The CA accepts or rejects it.

    Only the year asked for is read: the database function answers for the whole ledger, so another year's payment used to be recorded as this
    year's. And a payment already on the year's list is not added again, whatever the CA decided about it (POST-A-162).
    """
    LIMIT_PAISE = 1_000_000  # ₹10,000 = 1,000,000 paise
    if _USE_MOCK:
        return []  # No mock ledger data

    sb = _supabase()
    cash_entries = sb.rpc("get_cash_payments_above_threshold", {
        "p_firm_id": firm_id,
        "p_client_id": client_id,
        "p_threshold_paise": LIMIT_PAISE,
    }).execute()

    start, end = fy_bounds(financial_year)
    held = {(d.get("journal_entry_id"), d.get("description")) for d in list_disallowances(firm_id, client_id, financial_year) if d.get("auto_detected")}
    created = []
    if cash_entries.data:
        for entry in cash_entries.data:
            if not start <= str(entry.get("entry_date"))[:10] <= end:
                continue
            count = int(entry.get("entry_count") or 1)
            account = entry.get("counterparty_account") or "Unallocated"
            if count > 1:
                # Name the aggregation, so a CA seeing a figure larger than any
                # single voucher knows why it is larger.
                description = (
                    f"Cash payments to {account} on {day_text(entry.get('entry_date'))} "
                    f"— {count} vouchers aggregated (§40A(3) applies to the "
                    f"day's total paid to one person)"
                )
            else:
                description = (
                    f"Cash payment: {entry.get('narration') or account}"
                )
            if (entry.get("journal_entry_id"), description) in held:
                continue
            d = create_disallowance(
                firm_id=firm_id,
                client_id=client_id,
                financial_year=financial_year,
                section="40A(3)",
                description=description,
                amount_paise=entry.get("amount_paise", 0),
                created_by=created_by,
                auto_detected=True,
                journal_entry_id=entry.get("journal_entry_id"),
            )
            created.append(d)
    return created


# ── Deduction Claims ──────────────────────────────────────────────────────────

def create_deduction_claim(
    firm_id: str,
    client_id: str,
    financial_year: str,
    section: str,
    claimed_amount_paise: int,
    created_by: str,
    sub_head: str | None = None,
    evidence_document_id: str | None = None,
    notes: str | None = None,
) -> dict:
    if _USE_MOCK:
        row: dict = {
            "id": str(uuid4()),
            "firm_id": firm_id,
            "client_id": client_id,
            "financial_year": financial_year,
            "section": section,
            "sub_head": sub_head,
            "claimed_amount_paise": claimed_amount_paise,
            "allowed_amount_paise": claimed_amount_paise,
            "evidence_document_id": evidence_document_id,
            "notes": notes,
            "status": "pending",
            "created_by": created_by,
            "created_at": datetime.now(timezone.utc).isoformat(),
        }
        _MOCK_DEDUCTIONS[row["id"]] = row
        return row

    sb = _supabase()
    row = {
        "firm_id": firm_id,
        "client_id": client_id,
        "financial_year": financial_year,
        "section": section,
        "sub_head": sub_head,
        "claimed_amount_paise": claimed_amount_paise,
        "allowed_amount_paise": claimed_amount_paise,
        "evidence_document_id": evidence_document_id,
        "notes": notes,
        "status": "pending",
        "created_by": created_by,
    }
    res = privileged_for(sb).table("tax_deduction_claims").insert(row).execute()
    return res.data[0] if res.data else row


def list_deduction_claims(firm_id: str, client_id: str, financial_year: str) -> list[dict]:
    if _USE_MOCK:
        return [
            d for d in _MOCK_DEDUCTIONS.values()
            if d["firm_id"] == firm_id and d["client_id"] == client_id
            and d["financial_year"] == financial_year
        ]
    sb = _supabase()
    res = sb.table("tax_deduction_claims").select("*").eq("firm_id", firm_id).eq(
        "client_id", client_id
    ).eq("financial_year", financial_year).order("section").execute()
    return res.data or []


# ── Brought Forward Losses ────────────────────────────────────────────────────

def create_bf_loss(
    firm_id: str,
    client_id: str,
    assessment_year: str,
    loss_type: str,
    original_amount_paise: int,
    expiry_assessment_year: str | None,
    created_by: str,
    source_itr_ack: str | None = None,
    notes: str | None = None,
) -> dict:
    """One row of the register. The last assessment year is `loss_carry_forward`'s to derive, and is None for a loss
    that never expires (s.32(2), s.73A; migration 871 holds that)."""
    if _USE_MOCK:
        row: dict = {
            "id": str(uuid4()),
            "firm_id": firm_id,
            "client_id": client_id,
            "assessment_year": assessment_year,
            "loss_type": loss_type,
            "original_amount_paise": original_amount_paise,
            "utilized_amount_paise": 0,
            "remaining_amount_paise": original_amount_paise,
            "expiry_assessment_year": expiry_assessment_year,
            "is_expired": False,
            "source_itr_ack": source_itr_ack,
            "notes": notes,
            "created_by": created_by,
            "created_at": datetime.now(timezone.utc).isoformat(),
        }
        _MOCK_LOSSES[row["id"]] = row
        return row

    sb = _supabase()
    row = {
        "firm_id": firm_id,
        "client_id": client_id,
        "assessment_year": assessment_year,
        "loss_type": loss_type,
        "original_amount_paise": original_amount_paise,
        "utilized_amount_paise": 0,
        "remaining_amount_paise": original_amount_paise,
        "expiry_assessment_year": expiry_assessment_year,
        "source_itr_ack": source_itr_ack,
        "notes": notes,
        "created_by": created_by,
    }
    res = sb.table("brought_forward_losses").insert(row).execute()
    return res.data[0] if res.data else row


def list_bf_losses(firm_id: str, client_id: str) -> list[dict]:
    if _USE_MOCK:
        return [
            l for l in _MOCK_LOSSES.values()
            if l["firm_id"] == firm_id and l["client_id"] == client_id
        ]
    sb = _supabase()
    res = sb.table("brought_forward_losses").select("*").eq("firm_id", firm_id).eq(
        "client_id", client_id
    ).order("assessment_year").execute()
    return res.data or []


def get_bf_loss(firm_id: str, loss_id: str) -> Optional[dict]:
    """Fetch a single brought-forward-loss row by id, scoped to firm_id.
    Used by the router to resolve the loss's client before checking
    assignment scope. Deliberately NOT .single(): Supabase's real .single()
    raises (PGRST116) rather than returning no data on zero rows, which would
    turn a routine 404 into an unhandled 500. A lookup that may find nothing
    is .maybe_single(), and
    tests/test_a_lookup_that_may_find_nothing_does_not_use_single.py holds
    that for the tree."""
    if _USE_MOCK:
        l = _MOCK_LOSSES.get(loss_id)
        return l if l and l.get("firm_id") == firm_id else None
    sb = _supabase()
    res = sb.table("brought_forward_losses").select("*").eq(
        "id", loss_id
    ).eq("firm_id", firm_id).execute()
    return res.data[0] if res.data else None


def bf_loss_reads_as(before: dict, now: dict) -> bool:
    """Whether a loss record still reads as it did when a change to it was worked out: its two totals AND its entries.

    The totals alone missed a correction that swaps one entry for another of the same size (POST-A-368, item 3): the totals do not move, so a
    second correction worked out from the first reading was written over the first one's entries. A reading that never held the entries (the
    key is absent: a narrow select) is compared on the totals alone, as before; both readers select every column, and a test says so."""
    return ((now.get("utilized_amount_paise"), now.get("remaining_amount_paise"))
            == (before.get("utilized_amount_paise"), before.get("remaining_amount_paise"))
            and ("utilisations" not in before or (now.get("utilisations") or {}) == (before.get("utilisations") or {})))


def bf_loss_entries_text(before: dict) -> str:
    """The entries a loss record held when a change to it was worked out, as the one compact, ordered JSON text the write's filter names
    (postgrest-py sends a string as it is, so what the database is asked is a known string and a test can run exactly it)."""
    held = before.get("utilisations")
    return json.dumps(dict(held) if isinstance(held, dict) else {}, separators=(",", ":"), sort_keys=True)


def store_bf_loss_assessment(firm_id: str, loss_id: str, before: dict, assessed_amount_paise: int | None,
                             assessment_order_reference: str | None) -> bool:
    """Write the loss as assessed and the order that assessed it (migration 856, POST-A-367), only while the record still holds the
    assessment it held when the request was read, so two people correcting it at once cannot overwrite each other unseen. Both are
    set together or cleared together (the table's own check holds them so). A write that matches no row returns False."""
    columns = {"assessed_amount_paise": assessed_amount_paise, "assessment_order_reference": assessment_order_reference}
    if _USE_MOCK:
        loss = _MOCK_LOSSES.get(loss_id)
        if not loss or loss.get("firm_id") != firm_id:
            return False
        if (loss.get("assessed_amount_paise"), loss.get("assessment_order_reference")) != (
                before.get("assessed_amount_paise"), before.get("assessment_order_reference")):
            return False
        loss.update(columns)
        return True
    sb = _supabase()
    query = sb.table("brought_forward_losses").update({
        "assessed_amount_paise": assessed_amount_paise, "assessment_order_reference": assessment_order_reference,
    }).eq("id", loss_id).eq("firm_id", firm_id)
    # Each column named outright, so the column guard can read the query (a name chosen in a loop is invisible to it).
    held_amount, held_order = before.get("assessed_amount_paise"), before.get("assessment_order_reference")
    query = query.is_("assessed_amount_paise", "null") if held_amount is None else query.eq("assessed_amount_paise", held_amount)
    query = (query.is_("assessment_order_reference", "null") if held_order is None
             else query.eq("assessment_order_reference", held_order))
    res = query.execute()
    return bool(res.data)


def store_bf_loss_use(firm_id: str, loss_id: str, before: dict, columns: dict) -> bool:
    """Write the three columns `loss_utilisation.after_filing` returns, only while the row still reads as it did when they were worked out.

    "Reads as it did" is the two totals (which a hand entry, a take-back and a filing all move, and which the database's own checks
    `chk_remaining_consistency` and `chk_utilized_lte_original` hold together) AND the entries themselves, so an entry swapped for another of
    the same size by a concurrent write is seen too (POST-A-368). The entries are compared as JSON by containment both ways (`cs` and `cd`,
    jsonb `@>` and `<@`), which together are equality for an object of scalar-valued entries. A write that matches no row returns False and
    writes nothing: the caller says so and leaves the record as it was."""
    if _USE_MOCK:
        loss = _MOCK_LOSSES.get(loss_id)
        if not loss or loss.get("firm_id") != firm_id:
            return False
        if not bf_loss_reads_as(before, loss):
            return False
        loss.update(columns)
        return True
    sb = _supabase()
    query = sb.table("brought_forward_losses").update(columns).eq("id", loss_id).eq("firm_id", firm_id).eq(
        "utilized_amount_paise", before.get("utilized_amount_paise")
    ).eq("remaining_amount_paise", before.get("remaining_amount_paise"))
    if "utilisations" in before:
        entries = bf_loss_entries_text(before)
        query = query.contains("utilisations", entries).contained_by("utilisations", entries)
    res = query.execute()
    return bool(res.data)

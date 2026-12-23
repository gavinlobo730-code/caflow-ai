"""Reclaimable ITC reversals and their reclaims — GSTR-3B 4(B)(2) and 4(D)(1).

THE FOUR RULE REVERSALS CAN BE PREPARED IN ONE STEP (POST-B-101, the owner's decision of 30-11-2026)
    `services/itc_reversal_entry_service` prepares the journal of a Rule 37, 37A, 42 or 43 reversal, posts it when the CA clicks Post,
    through the manual journal's own door, and registers it here with `record_reversal`. This module still posts nothing.

WHY IT REGISTERS A JOURNAL RATHER THAN POSTING ONE
    CLAUDE.md: one posting kernel, no alternative paths. Giving credit back is
    a real movement — a credit to GST Input — and that posting already has a
    home: the CA raises it as a manual journal like any other entry.

    What was missing was never a way to POST the reversal. It was a way to say
    WHAT IT WAS. A journal crediting GST Input could be a Rule 37 reversal, a
    cancelled bill, or a plain correction, and the return has to tell them
    apart. So a register row points at an already-posted journal and classifies
    it, and cannot drift from the ledger because it never writes to it.

THE INTEGRITY CHECK, AND WHY IT IS THE POINT
    A register row is a figure on a filed return. If it could claim more than
    the journal behind it actually moved, the return would declare a reversal
    the ledger does not support — and the books-vs-ledger reconciliation would
    be comparing a number against itself, because the same register would feed
    both sides. So every row is checked against the GST Input movement on its
    own journal, and refused if it exceeds it.

PERMANENT REVERSALS BELONG HERE TOO — BUT ONLY THE ONES WITH NO DOCUMENT
    This once refused Rules 38, 42, 43 and §17(5) outright, on the grounds that
    Table 4(B)(1) is derived from the documents. That is true of a cancelled
    purchase and FALSE of a stock write-off (INV-06): the supply happened, the
    credit was taken, and what changed is that the goods were destroyed. There
    is no document to derive it from, so a §17(5)(h) reversal posted to the GL
    reached no box on the return at all, and the prepared return claimed credit
    the books had already given back.

    So the register now carries both, and `reclaimable` (generated from the
    reason, migration 362) says which box: 4(B)(2) when true, 4(B)(1) when
    false. A permanent reversal can never be reclaimed into 4(D)(1) — refused
    here AND by a trigger, because re-availing a §17(5) reversal is claiming
    credit the Act permanently denies.

    A CANCELLED BILL IS STILL NOT REGISTERED. `gstr3b_from_books` derives it,
    and registering it as well would declare the same reversal twice.
"""
from __future__ import annotations

import logging
from typing import Optional
from core.db_paging import fetch_all
from domain.gst import tax_control_accounts
from domain.money_sentence import rupee_text
from core.db_provider import privileged_for

_logger = logging.getLogger("caflow.itc_register")

RECLAIMABLE_REASONS = ("rule_37", "rule_37a", "section_16_2b",
                       "section_16_2c", "other")

# Absolute in nature and not reclaimable — Circular 170/02/2022-GST. These go
# to Table 4(B)(1) and never appear in 4(D)(1).
PERMANENT_REASONS = ("section_17_5_h", "section_17_5_other",
                     "rule_38", "rule_42", "rule_43")

ALL_REASONS = RECLAIMABLE_REASONS + PERMANENT_REASONS


def is_reclaimable(reason_code: str) -> bool:
    """Which box this ground belongs in. Mirrors the generated column of
    migration 362 — one rule, stated in SQL for the stored row and here for the
    in-memory sources that have no generated columns."""
    return reason_code in RECLAIMABLE_REASONS

_HEADS = ("igst_paise", "cgst_paise", "sgst_paise", "cess_paise")


class ITCRegisterError(ValueError):
    """A register row that would misstate a return. Never swallowed."""


def _amounts(src: dict) -> dict:
    return {h: int(src.get(h) or 0) for h in _HEADS}


def _total(a: dict) -> int:
    return sum(a[h] for h in _HEADS)


def _gave_back(net_credit_paise: int) -> str:
    """What a journal did to GST Input, said for a REVERSAL (which needs it to have given credit back). The net is signed: a journal
    that debits GST Input (takes credit) nets negative, and "gives back minus ₹90.00" would read as nonsense."""
    if net_credit_paise > 0:
        return f"gives back {rupee_text(net_credit_paise)} of input tax"
    if net_credit_paise < 0:
        return f"gives back no input tax (it takes {rupee_text(-net_credit_paise)} of credit)"
    return "gives back no input tax"


def _took_back(net_debit_paise: int) -> str:
    """The same for a RECLAIM, which needs the journal to have taken credit back (a debit to GST Input)."""
    if net_debit_paise > 0:
        return f"takes back {rupee_text(net_debit_paise)} of input tax"
    if net_debit_paise < 0:
        return f"takes back no input tax (it gives back {rupee_text(-net_debit_paise)} of credit)"
    return "takes back no input tax"


def ledgers_open_to_the_client(db, firm_id: str, client_id: str) -> list[dict]:
    """The accounts an entry of this client may use: its own, and the firm-level ones. Every page of them, because a ledger past the first
    page would read as one the client does not have."""
    return fetch_all(lambda: db.table("chart_of_accounts")
                     .select("id, client_id, account_code, account_name, account_type, system_account_key, is_active")
                     .eq("firm_id", firm_id).or_(f"client_id.eq.{client_id},client_id.is.null"), key="id", label="itc register: chart")


def _gst_input_credit_on(db, firm_id: str, client_id: str, journal_entry_id: str, *, with_cess: bool = False) -> int:
    """Net CREDIT to GST Input on one posted journal, in paise.

    Credit to an asset is the direction that gives input tax back, so a
    reversal shows here as a positive number. A journal that debits GST Input
    (taking credit) nets negative and can never support a reversal row.

    WHICH ledgers those are is `tax_control_accounts`' one rule, the GSTR-3B
    tie-out's: every input ledger the chart keeps, one for all heads or one for
    each (POST-B-176), by key and by name only where none is keyed.
    """
    coa = ledgers_open_to_the_client(db, firm_id, client_id)
    in_ids = tax_control_accounts.output_and_input_ids(coa)[1]
    # THE CESS HAS A LEDGER OF ITS OWN (`gst_cess_input`), so a reversal that carries cess is supported by what both moved. Counting the
    # tax ledgers alone refused every reversal with cess in it, although its journal credited the cess ledger.
    if with_cess:
        in_ids = in_ids | {c["id"] for c in coa if c.get("system_account_key") == tax_control_accounts.CESS_INPUT_KEY}
    if not in_ids:
        raise ITCRegisterError(
            "No GST Input account found for this client, so a reversal cannot "
            "be checked against the ledger. Set up the chart of accounts first.")

    lines = (db.table("journal_lines")
             .select("account_id, debit_paise, credit_paise")
             .eq("journal_entry_id", journal_entry_id).execute().data) or []
    return sum(int(l.get("credit_paise") or 0) - int(l.get("debit_paise") or 0)
               for l in lines if l.get("account_id") in in_ids)


def _posted_journal(db, firm_id: str, client_id: str, journal_entry_id: str) -> dict:
    rows = (db.table("journal_entries")
            .select("id, firm_id, client_id, is_posted, entry_date, reference_no")
            .eq("id", journal_entry_id).eq("firm_id", firm_id).limit(1)
            .execute().data) or []
    if not rows:
        raise ITCRegisterError("Journal entry not found for this firm.")
    je = rows[0]
    if je.get("client_id") != client_id:
        raise ITCRegisterError("That journal belongs to a different client.")
    if not je.get("is_posted"):
        raise ITCRegisterError(
            "A draft journal cannot support a return figure — post it first.")
    return je


def _existing_for_journal(db, firm_id: str, journal_entry_id: str) -> Optional[dict]:
    rows = (db.table("itc_reversal_register").select("id")
            .eq("firm_id", firm_id).eq("journal_entry_id", journal_entry_id)
            .limit(1).execute().data) or []
    return rows[0] if rows else None


def record_reversal(db, firm_id: str, client_id: str, *, journal_entry_id: str,
                    period: str, reason_code: str, amounts: dict,
                    purchase_bill_id: Optional[str] = None,
                    notes: Optional[str] = None,
                    supplier_gstin: Optional[str] = None,
                    availed_in_fy: Optional[str] = None,
                    actor_id: Optional[str] = None) -> dict:
    """Classify a posted journal as a Table 4(B) reversal.

    `supplier_gstin` and `availed_in_fy` (migration 873) say which supplier and which year a Rule 37A reversal answers, so the report can
    tell what of that supplier's credit has gone back already.

    `reason_code` decides the box: a reclaimable ground is 4(B)(2), a permanent
    one is 4(B)(1). Both are declared; only the reclaimable one can ever come
    back through 4(D)(1).

    # CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT. This records a decision the CA
    # has already made and posted; it files nothing.
    """
    if reason_code not in ALL_REASONS:
        raise ITCRegisterError(
            f"{reason_code!r} is not a ground this register knows. A reversal "
            "with no statutory ground is a figure on a return nobody can "
            "defend.")
    amt = _amounts(amounts)
    if _total(amt) <= 0:
        raise ITCRegisterError("A reversal of nothing is not a declaration.")

    _posted_journal(db, firm_id, client_id, journal_entry_id)
    # THE BILL THE REVERSAL IS FILED AGAINST IS THIS CLIENT'S (POST-A-338).
    from services import named_row_ownership
    named_row_ownership.purchase_bill_is_the_clients(db, firm_id, client_id, purchase_bill_id)
    if _existing_for_journal(db, firm_id, journal_entry_id):
        raise ITCRegisterError(
            "That journal is already registered. Declaring one posting twice "
            "would double the reversal on the return.")

    moved = _gst_input_credit_on(db, firm_id, client_id, journal_entry_id, with_cess=amt["cess_paise"] > 0)
    if _total(amt) > moved:
        raise ITCRegisterError(
            f"The journal {_gave_back(moved)}; this row "
            f"declares {rupee_text(_total(amt))}. A return figure the ledger does not "
            "support is the one thing this register exists to prevent.")

    # The dict is written INLINE, with every key a string literal, so
    # tests/_backend_query_parser can read the column names and check them
    # against the real schema. Building it in a variable and passing
    # .insert(row) hides all of them — the parser sees a Name — and these are
    # the columns that carry figures onto a filed return.
    # Written with the privileged client (POST-A-008, the GST working tables): the route asked the person's gst permission and the client.
    return (privileged_for(db).table("itc_reversal_register").insert({
        "firm_id": firm_id,
        "client_id": client_id,
        "journal_entry_id": journal_entry_id,
        "kind": "reversal",
        "reason_code": reason_code,
        "period": period,
        # Explicit, not left to the column default: the CHECK constraint ties
        # kind to this column, so a reversal states that it releases nothing
        # rather than relying on NULL arriving by omission.
        "reverses_id": None,
        "purchase_bill_id": purchase_bill_id,
        "supplier_gstin": supplier_gstin,
        "availed_in_fy": availed_in_fy,
        "notes": notes,
        "created_by": actor_id,
        "igst_paise": amt["igst_paise"],
        "cgst_paise": amt["cgst_paise"],
        "sgst_paise": amt["sgst_paise"],
        "cess_paise": amt["cess_paise"],
    }).execute().data or [{}])[0]


def outstanding_for(db, firm_id: str, client_id: str, reversal_id: str) -> dict:
    """What of one reversal has not yet been reclaimed, per head.

    THE REVERSAL MUST BE THIS CLIENT'S (POST-A-352). A reversal id alone names a row of any client of the firm, and a reclaim
    registered against another client's reversal would be counted against the wrong client's credit; the route proved the caller may
    act on the client they SENT. A reversal of another client answers in the words a missing one does. `client_id` has no default."""
    rows = (db.table("itc_reversal_register").select("*")
            .eq("firm_id", firm_id).eq("client_id", client_id).eq("id", reversal_id).limit(1)
            .execute().data) or []
    if not rows:
        raise ITCRegisterError("Reversal not found.")
    rev = rows[0]
    if rev.get("kind") != "reversal":
        raise ITCRegisterError("That row is a reclaim, not a reversal.")
    claimed = (db.table("itc_reversal_register").select("*")
               .eq("firm_id", firm_id).eq("client_id", client_id).eq("reverses_id", reversal_id)
               .execute().data) or []
    out = _amounts(rev)
    for c in claimed:
        for h in _HEADS:
            out[h] -= int(c.get(h) or 0)
    return out


def record_reclaim(db, firm_id: str, client_id: str, *, journal_entry_id: str,
                   period: str, reverses_id: str, amounts: dict,
                   notes: Optional[str] = None,
                   actor_id: Optional[str] = None) -> dict:
    """Classify a posted journal as a Table 4(D)(1) reclaim of an earlier 4(B)(2).

    # CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT.
    """
    amt = _amounts(amounts)
    if _total(amt) <= 0:
        raise ITCRegisterError("A reclaim of nothing is not a declaration.")

    _posted_journal(db, firm_id, client_id, journal_entry_id)
    if _existing_for_journal(db, firm_id, journal_entry_id):
        raise ITCRegisterError("That journal is already registered.")

    parent = (db.table("itc_reversal_register").select("reason_code, kind")
              .eq("firm_id", firm_id).eq("client_id", client_id).eq("id", reverses_id).limit(1)
              .execute().data) or []
    if parent and not is_reclaimable(str(parent[0].get("reason_code") or "")):
        raise ITCRegisterError(
            f"A {parent[0].get('reason_code')} reversal is permanent — its "
            "credit cannot be reclaimed in Table 4(D)(1). Re-availing it would "
            "claim credit the Act denies outright.")

    left = outstanding_for(db, firm_id, client_id, reverses_id)
    over = [h for h in _HEADS if amt[h] > left[h]]
    if over:
        raise ITCRegisterError(
            "This reclaims more than was reversed: "
            + ", ".join(f"{h.removesuffix('_paise').upper()} {rupee_text(amt[h])} > {rupee_text(left[h])}" for h in over)
            + ". Credit can only come back once.")

    # A reclaim TAKES credit again, so its journal debits GST Input — the
    # opposite sign to a reversal.
    moved = -_gst_input_credit_on(db, firm_id, client_id, journal_entry_id, with_cess=amt["cess_paise"] > 0)
    if _total(amt) > moved:
        raise ITCRegisterError(
            f"The journal {_took_back(moved)}; this row "
            f"declares {rupee_text(_total(amt))}.")

    return (privileged_for(db).table("itc_reversal_register").insert({
        "firm_id": firm_id,
        "client_id": client_id,
        "journal_entry_id": journal_entry_id,
        "kind": "reclaim",
        "reason_code": "other",
        "period": period,
        "reverses_id": reverses_id,
        "notes": notes,
        "created_by": actor_id,
        "igst_paise": amt["igst_paise"],
        "cgst_paise": amt["cgst_paise"],
        "sgst_paise": amt["sgst_paise"],
        "cess_paise": amt["cess_paise"],
    }).execute().data or [{}])[0]


def _less_reclaims(db, firm_id: str, reversals: list[dict]) -> dict:
    """What these reversals gave back, per head, less what has been taken again since."""
    out = {h: sum(int(r.get(h) or 0) for r in reversals) for h in _HEADS}
    ids = [r["id"] for r in reversals]
    for i in range(0, len(ids), 200):
        taken = (db.table("itc_reversal_register").select("igst_paise, cgst_paise, sgst_paise, cess_paise")
                 .eq("firm_id", firm_id).in_("reverses_id", ids[i:i + 200]).execute().data) or []
        for r in taken:
            for h in _HEADS:
                out[h] -= int(r.get(h) or 0)
    return out


def rule_37a_reversed_by_supplier(db, firm_id: str, client_id: str, financial_year: str) -> dict[str, dict]:
    """`{supplier GSTIN: heads}` already given back under Rule 37A for credit availed in this year (POST-B-101)."""
    rows = fetch_all(lambda: db.table("itc_reversal_register").select("id, supplier_gstin, igst_paise, cgst_paise, sgst_paise, cess_paise")
                     .eq("firm_id", firm_id).eq("client_id", client_id).eq("kind", "reversal").eq("reason_code", "rule_37a")
                     .eq("availed_in_fy", financial_year), key="id", label="itc register: rule 37A")
    by_supplier: dict[str, list[dict]] = {}
    for r in rows:
        if r.get("supplier_gstin"):
            by_supplier.setdefault(str(r["supplier_gstin"]), []).append(r)
    return {gstin: _less_reclaims(db, firm_id, rs) for gstin, rs in by_supplier.items()}


def reversed_by_bill(db, firm_id: str, bill_ids: list[str]) -> dict[str, dict]:
    """`{purchase bill id: heads}` already given back on these bills, whatever the ground, less what has been taken again. The bills are
    the caller's own scoped rows, of one client or of the firm's."""
    by_bill: dict[str, list[dict]] = {}
    for i in range(0, len(bill_ids), 200):
        rows = (db.table("itc_reversal_register").select("id, purchase_bill_id, igst_paise, cgst_paise, sgst_paise, cess_paise")
                .eq("firm_id", firm_id).eq("kind", "reversal").in_("purchase_bill_id", bill_ids[i:i + 200]).execute().data) or []
        for r in rows:
            by_bill.setdefault(str(r["purchase_bill_id"]), []).append(r)
    return {bill: _less_reclaims(db, firm_id, rs) for bill, rs in by_bill.items()}


def reversed_in_a_period(db, firm_id: str, client_id: str, period: str, reason_code: str) -> dict:
    """What one return already carries under one ground, per head."""
    rows = (db.table("itc_reversal_register").select("id, igst_paise, cgst_paise, sgst_paise, cess_paise")
            .eq("firm_id", firm_id).eq("client_id", client_id).eq("kind", "reversal").eq("reason_code", reason_code)
            .eq("period", period).execute().data) or []
    return _less_reclaims(db, firm_id, rows)


def for_period(db, firm_id: str, client_id: str, period: str) -> dict:
    """The register rows a GSTR-3B for `period` has to declare."""
    return for_periods(db, firm_id, client_id, [period])


def for_periods(db, firm_id: str, client_id: str, periods: list[str]) -> dict:
    """The register rows a GSTR-3B covering these MMYYYY periods has to declare.

    ONE period for a monthly filer and THREE for a QRMP quarter (Rule 61A):
    a row is registered against the MMYYYY of the return it is declared in, and
    a quarterly return declares every month of its quarter, so asking for one
    of the three would leave the other two's reversals off a filed return
    (GST-11).

    `.in_` over the NAMED periods and never a range. MMYYYY is TEXT and sorts
    wrong — '042025' > '032026' — which is the same reason `gstr9_service`
    names its twelve one by one.
    """
    keys = [str(p) for p in periods if p]
    rows = fetch_all(lambda: db.table("itc_reversal_register").select("*")
        .eq("firm_id", firm_id).eq("client_id", client_id).in_("period", keys))
    reversals = [r for r in rows if r.get("kind") == "reversal"]
    reclaims = [r for r in rows if r.get("kind") == "reclaim"]
    # SPLIT BY BOX, not by whether the row happens to carry the generated
    # column: the in-memory sources have no generated columns, so the reason is
    # what decides, through the one function that mirrors migration 362.
    permanent = [r for r in reversals
                 if not is_reclaimable(str(r.get("reason_code") or ""))]
    reclaimable = [r for r in reversals
                   if is_reclaimable(str(r.get("reason_code") or ""))]

    def _sum(rs):
        return {h: sum(int(r.get(h) or 0) for r in rs) for h in _HEADS}

    return {
        # The period a monthly caller asked for, unchanged. A quarter names all
        # three under `periods` rather than picking one of them to stand for the
        # return.
        "period": keys[0] if len(keys) == 1 else "",
        "periods": keys,
        # Kept: every caller before INV-06 read `reversals` as 4(B)(2), and it
        # still is — `permanent_reversals` is the box that had no route at all.
        "reversals": reclaimable,               # -> Table 4(B)(2)
        "permanent_reversals": permanent,       # -> Table 4(B)(1)
        "reclaims": reclaims,                   # -> Table 4(D)(1)
        "reversal_totals": _sum(reclaimable),
        "permanent_reversal_totals": _sum(permanent),
        "reclaim_totals": _sum(reclaims),
        "ca_review_required": True,
    }

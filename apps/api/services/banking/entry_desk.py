"""The queue a person works: each open line with the entry drafted for it, passed one at a time or together."""

from fastapi import HTTPException
from typing import Optional
from core.authz import assert_client_access
from models.banking import EntriesRedraftIn, EntriesPassReadyIn, PassEntryIn
from services.bank_matching_service import bank_matching_service
from services.bank_entry_service import bank_entry_service
from core import db_provider
from services.banking import bank_scope, line_desk, rule_desk

_db = db_provider.request_db


# ─── Bank entries (migration 322, docs/architecture/09-bank-entries.md) ──────
# A statement line becomes a voucher; the draft is on the row; the CA passes
# ready drafts in bulk and answers the rest. These read stored columns — the
# pools are read by redraft, in chunks, and by the detail of ONE line.
_ENTRY_STATES = "^(to_do|needs_you|proposed|ready|covered|passed|set_aside|all)$"


def list_entries(*, client_id: str, state: str, bank_account_id: Optional[str], limit: int, offset: int, q: Optional[str], tds_pending: bool,
                 current_user: dict):
    """One page of entries in a state, with the total. `to_do` is everything
    still needing anyone (needs_you + proposed + ready)."""
    assert_client_access(current_user, client_id)
    db = _db()
    rows, total = bank_entry_service.list_entries(
        db, current_user["firm_id"], client_id, state=state, limit=limit, offset=offset,
        q_text=q, bank_account_id=bank_account_id, tds_pending=tds_pending)
    return {
        "rows": rows, "total": total, "limit": limit, "offset": offset,
        "ledger_order": bank_matching_service.ledger_order(db, current_user["firm_id"], client_id),
    }


def entry_counts(*, client_id: str, bank_account_id: Optional[str], current_user: dict):
    """One number per state, plus undrafted (the screen redrafts while it is
    non-zero) and trusted_pending (the screen passes these with a progress
    bar). SQL counts, never a scan."""
    assert_client_access(current_user, client_id)
    db = _db()
    return bank_entry_service.counts(
        db, current_user["firm_id"], client_id, bank_account_id=bank_account_id)


def unmatched_count(*, client_id: str, current_user: dict):
    """How many of the client's bank lines have no match yet (`match_status` is
    `unmatched`), over every account: the figure on the accounting dashboard's
    "Unmatched Bank Txns" tile. NOT the Entries tab's `to_do`, which counts by
    entry state; the tile has always meant the stored match status.

    It lives here, behind `rbac("banking", "read")`, because the dashboard used
    to count the table from the browser, and since migration 524 that read
    answers a person whose Banking is blocked with ZERO ROWS: a count of 0, on a
    tile that reads as "every line is matched". The permission map the browser
    decided from is resolved at sign-in and on each token refresh, so a person
    blocked since then still passed it; this route asks the grid on the request,
    and a refusal reaches the tile as a dash, never a zero."""
    assert_client_access(current_user, client_id)
    db = _db()
    return {"unmatched": bank_entry_service.unmatched_count(
        db, current_user["firm_id"], client_id)}


def get_entry(*, txn_id: str, current_user: dict):
    """The one line the CA opened: the row, live document candidates, the
    payee's history with its evidence, and any transfer counterpart."""
    db = _db()
    bank_scope._assert_txn_scope(db, current_user, txn_id)
    return bank_entry_service.get_entry(db, current_user["firm_id"], txn_id)


def redraft_entries(*, data: EntriesRedraftIn, current_user: dict):
    """Propose for one chunk of open lines and say how many remain. Writes
    proposals only — nothing posts, nothing is matched, nothing is paired."""
    assert_client_access(current_user, data.client_id)
    db = _db()
    return bank_entry_service.redraft(
        db, current_user["firm_id"], data.client_id, limit=data.limit,
        stale_before=data.stale_before, txn_ids=data.transaction_ids)


def pass_ready_entries(*, data: EntriesPassReadyIn, current_user: dict):
    """One chunk of "Pass N ready". Every line comes back with its outcome; a
    refused line carries the refusal on the row and is not retried by the
    next chunk. With only_trusted, each line passes as the person who trusted
    its rule, not as the caller.
    CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT
    """
    assert_client_access(current_user, data.client_id)
    db = _db()
    passed = bank_entry_service.pass_ready(
        db, current_user["firm_id"], data.client_id, limit=data.limit,
        only_trusted=data.only_trusted, bank_account_id=data.bank_account_id,
        txn_ids=data.transaction_ids,
        batch_gst=None if data.only_trusted else {"rate": data.gst_rate_bps, "interstate": bool(data.is_interstate)},
        actor_id=current_user.get("id"), actor_auth_id=current_user.get("auth_user_id"))
    if passed.get("rules_not_posting"):       # the reason names a colleague's status; the run summary keeps it, a caller gets this
        passed["rules_not_posting"] = [{"rule_id": x["rule_id"], "reason": rule_desk._why_a_trusted_rule_waits(x.get("code"))}
                                       for x in passed["rules_not_posting"]]
    return passed


def pass_entry(*, txn_id: str, data: Optional[PassEntryIn] = None, current_user: dict):
    """Pass ONE line: apply THE DRAFT ON THE ROW and post it through the one
    posting path. A PROPOSED draft may be passed here — the click is the CA
    accepting it — but never in bulk.

    THE ONLY THING THIS DOOR TAKES FROM THE CALLER IS THE GST TREATMENT.
    `PassEntryIn` carries `gst_rate_bps` and `is_interstate` and no account
    fields, so the counter account, the bank account and a transfer's
    destination all come from the draft `bank_entry_service` wrote. An earlier
    wording here said "or the CA's own coding", which this signature cannot
    express and which made `POST /transactions/{id}/post` — the door that CAN
    take a coding — read as a duplicate of this one. It is not: accepting a
    machine proposal and coding a line yourself are two different acts, and
    only the first has a screen. See THE-PLAN Phase 3.
    CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT
    """
    db = _db()
    bank_scope._assert_txn_scope(db, current_user, txn_id)
    out = bank_entry_service.pass_entry(
        db, current_user["firm_id"], txn_id,
        actor_id=current_user.get("id"), actor_auth_id=current_user.get("auth_user_id"),
        gst_rate_bps=data.gst_rate_bps if data else None,
        is_interstate=bool(data.is_interstate) if data else False,
        gst_facts=line_desk._gst_facts(data) if data else None)
    if out["status"] == "failed":
        # One line, one click: the refusal is the response, not a row in a list.
        raise HTTPException(status_code=422, detail=out["reason"])
    return out


def resolve_tds_decision(*, txn_id: str, current_user: dict):
    """Record that a person answered the withholding question on this line.

    D19, migration 413. A trusted rule marked `flags_tds_decision` passes a
    line with nobody watching and stamps `tds_decision_needed`; this is how
    that question is closed.

    IT TAKES NO BODY, and that is the feature rather than an omission: it
    records that somebody LOOKED, never what they decided. A section or a rate
    here would be migration 404's refusal — a rule may not carry a TDS
    treatment — undone at the other end of the same flow. Where tax is to be
    withheld the CA raises it where TDS is raised.
    """
    db = _db()
    bank_scope._assert_txn_scope(db, current_user, txn_id)
    return bank_entry_service.resolve_tds_decision(
        db, current_user["firm_id"], txn_id, current_user.get("id"))

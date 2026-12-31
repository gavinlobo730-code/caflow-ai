"""One line of a bank statement: what it settles, whose it is, how it is split, and what it is set aside for."""

import logging
from fastapi import HTTPException
from typing import Optional
from services.audit_service import log_event
from core.authz import assert_client_access, effective_client_ids
from core.observability import capture_soft_failure
from models.banking import (
    TransactionAccountIn, MatchIn, BankMatchMultiIn, BankCostCentreIn, BankMemoIn, BankSplitsIn, BankPayeeIn, ForeignBankEntryIn,
    ReturnedChequeIn, BankTransferPairIn, BankBatchIn, BankTieIn,
)
from services.banking_service import banking_service
from services.bank_matching_service import bank_matching_service
from services.bank_posting_service import bank_posting_service
from services.bank_register_service import bank_register_service
from services.bank_split_service import bank_split_service
from services.bank_payee_service import bank_payee_service
from services import bank_cost_centre_service, bank_memo_service, cheque_return_service, foreign_bank_entry_service
from services.bank_transfer_service import bank_transfer_service
from services.bank_batch_service import bank_batch_service
from services.bank_candidate_search_service import bank_candidate_search_service
from core import db_provider
from core.query_day import query_day
from services.banking import bank_scope

_logger = logging.getLogger("caflow.banking")
_db = db_provider.request_db
_service_db = db_provider.service_db_or_none


# ─── Transactions ─────────────────────────────────────────────────────────────

def list_transactions(*, statement_id: Optional[str], client_id: Optional[str], match_status: Optional[str], date_from: Optional[str], date_to:
                      Optional[str], min_amount_paise: Optional[int], max_amount_paise: Optional[int], current_user: dict):
    """List bank transactions with date / amount / account filters (B.1, Part E)."""
    # The caller's access to a named client is asked before the days are judged (POST-A-380); `_scope_rows` asks it again of the rows read.
    if client_id:
        assert_client_access(current_user, client_id)
    date_from = query_day(date_from, "date_from")
    date_to = query_day(date_to, "date_to")
    db = _db()
    rows = banking_service.list_transactions(
        db, current_user["firm_id"], statement_id=statement_id,
        client_id=client_id, match_status=match_status,
        date_from=date_from, date_to=date_to,
        min_amount_paise=min_amount_paise, max_amount_paise=max_amount_paise,
        allowed_client_ids=effective_client_ids(current_user),
    )
    return bank_scope._scope_rows(current_user, client_id, rows)


def worth_a_look(*, client_id: str, from_date: str, to_date: str, bank_account_id: Optional[str], current_user: dict):
    """Posted bank lines carrying a reason for a partner to look, worst first.

    `domain/banking/exceptions.py` decides which and why;
    `services/bank_exception_service.py` gathers what the rules need. This
    endpoint decides nothing.

    READ-ONLY AND ADVISORY. Nothing here blocks or reverses a posting — the
    owner's decision of 17-09-2026, and the domain module's own argument: a
    platform should not hold a CA's books hostage to a threshold it invented,
    and raising a flag is not blocking a posting. Each exception carries the
    rules' own `blocking` so the screen can say a rule WOULD stop this if
    anything did; nothing acts on it.

    THE PERIOD IS REQUIRED, not defaulted. The subjects are one period's posted
    lines and the ledger behind them is unbounded, so an optional period is how
    a report comes to read the whole ledger — the BANK-07 shape.
    """
    assert_client_access(current_user, client_id)
    db = _db()
    from_date = query_day(from_date, "from_date", required=True)
    to_date = query_day(to_date, "to_date", required=True)
    try:
        from services import bank_exception_service
        return bank_exception_service.review_list(
            db, current_user["firm_id"], client_id,
            from_date=from_date, to_date=to_date, bank_account_id=bank_account_id)
    except HTTPException:
        raise
    except Exception as e:
        _logger.error("worth_a_look: %s", e)
        capture_soft_failure(e, operation="bank_worth_a_look")
        raise HTTPException(status_code=500, detail="Unable to build the review list.") from e


# ─── Bank register (Tier 1.1) ────────────────────────────────────────────────
# Declared before /transactions/{txn_id} — FastAPI matches in declaration order,
# and a parameterised route above this would swallow the static path.
def bank_register(*, bank_account_id: str, client_id: Optional[str], date_from: Optional[str], date_to: Optional[str], status: str, q: Optional[str],
                  sort: str, desc: bool, limit: int, offset: int, current_user: dict):
    """The ledger view of ONE bank account: every line the bank sent, in bank
    order, with the running balance after each and its cleared status.

    Read-only. Posted journals are immutable in this system, so corrections are
    reversals made in the journal — a register that offered an edit box would be
    promising something the ledger refuses.

    The running balance is computed over the whole account before filtering, so
    a filtered view still shows each line's TRUE balance rather than one
    restarted from the filter boundary. `view_opening_balance_paise` is the
    balance immediately before the first row returned, which is what makes a
    filtered register add up on screen.
    """
    if client_id:
        assert_client_access(current_user, client_id)
    db = _db()
    # The account is the thing asked for, and `client_id` is optional, so the account's OWN client is what is checked. Until the
    # API read with the privileged client the assignment policy on the bank tables answered an unassigned caller with a 404 here;
    # naming an account of someone else's client and naming no client of one's own must not read it now.
    bank_scope._assert_row_scope(db, current_user, "bank_accounts", bank_account_id, "Bank account")
    date_from = query_day(date_from, "date_from")
    date_to = query_day(date_to, "date_to")
    return bank_register_service.register(
        db, current_user["firm_id"], bank_account_id, client_id=client_id,
        date_from=date_from, date_to=date_to, status=status, q=q,
        sort=sort, desc=desc, limit=limit, offset=offset,
    )


def transaction_candidate_search(*, txn_id: str, q: Optional[str], date_from: Optional[str], date_to: Optional[str], min_amount_paise: Optional[int],
                                 max_amount_paise: Optional[int], entity_type: Optional[str], party_id: Optional[str], limit: int, offset: int,
                                 current_user: dict):
    """Find other matches (B.1.6) — the candidate list with the amount band lifted.

    /suggestions ranks the best five WITHIN a band; this searches everything the
    direction permits, so a CA who knows the invoice number can reach it. Read
    only — choosing a result still goes through /match.

    """
    db = _db()
    bank_scope._assert_txn_scope(db, current_user, txn_id)
    date_from = query_day(date_from, "date_from")
    date_to = query_day(date_to, "date_to")
    return bank_candidate_search_service.search(
        db, current_user["firm_id"], txn_id,
        q=q, date_from=date_from, date_to=date_to,
        min_amount_paise=min_amount_paise, max_amount_paise=max_amount_paise,
        entity_type=entity_type, party_id=party_id, limit=limit, offset=offset)


def match_transaction(*, txn_id: str, data: MatchIn, current_user: dict):
    """Accept a suggestion / manually link a transaction to an entity (B.2.5).
    Linkage only — does NOT post a journal (that is Phase B.3)."""
    db = _db()
    bank_scope._assert_txn_scope(db, current_user, txn_id)
    return bank_matching_service.match(
        db, current_user["firm_id"], txn_id, data.matched_entity_type,
        data.matched_entity_id, category=data.category,
        actor_id=current_user.get("id"), actor_auth_id=current_user.get("auth_user_id"))


def unmatch_transaction(*, txn_id: str, current_user: dict):
    """Reject a suggestion / clear a manual match (B.2.5).

    NOT the way to undo a POSTED transaction — bank_matching_service.unmatch
    refuses one, deliberately. Use /undo, which reverses the journal and
    un-settles the document as well. The screen's Undo button pointed here for
    a long time and 409'd on every click.
    """
    db = _db()
    bank_scope._assert_txn_scope(db, current_user, txn_id)
    return bank_matching_service.unmatch(db, current_user["firm_id"], txn_id)


def undo_transaction(*, txn_id: str, current_user: dict):
    """Put a posted transaction back in the queue.

    Reverses its journal (append-only — the original entry is never touched),
    gives the settled invoice or bill back what this line paid off, and takes
    back any credit an overpayment granted. The row returns to `matched` when a
    document is still linked, because undoing the POSTING is not undoing the
    CA's identification of which invoice it was.
    """
    db = _db()
    bank_scope._assert_txn_scope(db, current_user, txn_id)
    return bank_posting_service.undo(
        db, current_user["firm_id"], txn_id,
        actor_id=current_user.get("id"), actor_auth_id=current_user.get("auth_user_id"))


def match_transaction_multi(*, txn_id: str, data: BankMatchMultiIn, current_user: dict):
    """Multi-invoice bank allocation: match ONE bank transaction to MULTIPLE
    sales invoices (a credit transaction) or purchase bills (a debit
    transaction) in a single settlement. Unlike /match (linkage only, posts
    nothing), this immediately creates the settling receipt/purchase_payment
    and posts its journal — the CA's submission of the allocation split IS the
    explicit confirmation, mirroring how recording a receipt/payment from the
    Sales/Purchases pages is itself a single-step action."""
    db = _db()
    bank_scope._assert_txn_scope(db, current_user, txn_id)
    result = bank_posting_service.match_and_settle_multi(
        db, current_user["firm_id"], txn_id, data.entity_type,
        [a.model_dump() for a in data.allocations],
        reference_no=data.reference_no, notes=data.notes, tds_paise=data.tds_paise,
        currency=data.currency, exchange_rate=data.exchange_rate,
        actor=current_user,
    )
    return result


def tie_candidates(*, txn_id: str, current_user: dict):
    """The ledger entries already in the books that this bank line could be (POST-A-660): a salary payment, an asset paid for,
    a journal. Each moved this bank account by exactly the line's amount, in its direction, within a week, and is no other
    line's. Writes nothing."""
    db = _db()
    bank_scope._assert_txn_scope(db, current_user, txn_id)
    from services import bank_tie_service
    return bank_tie_service.candidates(db, current_user["firm_id"], txn_id)


def tie_transaction(*, txn_id: str, data: BankTieIn, current_user: dict):
    """Tie this bank line to the ledger entry that already moved the bank for it (POST-A-660). Posts NO journal: the line is
    marked in the books against the entry that is there, so the bank can be reconciled without booking the money twice. Undo
    unties it and reverses nothing."""
    db = _db()
    bank_scope._assert_txn_scope(db, current_user, txn_id)
    from services import bank_tie_service
    return bank_tie_service.tie(db, current_user["firm_id"], txn_id, data.journal_entry_id, current_user)


def set_transaction_account(*, txn_id: str, data: TransactionAccountIn, current_user: dict):
    """Map a transaction to a GL account (status → matched). Does not post.

    With `derive_category`, the category is derived from that account rather
    than asked for separately — the ledger-first path the Categorize screen
    uses. See domain/banking/account_category for what is derived and, more
    importantly, for the guarantee that the counter leg still posts to exactly
    the account chosen.
    """
    db = _db()
    bank_scope._assert_txn_scope(db, current_user, txn_id)
    return banking_service.set_account(
        db, current_user["firm_id"], txn_id, data.account_id,
        derive_category=data.derive_category)


def ignore_transaction(*, txn_id: str, current_user: dict):
    db = _db()
    bank_scope._assert_txn_scope(db, current_user, txn_id)
    return banking_service.ignore(db, current_user["firm_id"], txn_id)


def unignore_transaction(*, txn_id: str, current_user: dict):
    """Undo an ignore — the transaction returns to the work queue."""
    db = _db()
    bank_scope._assert_txn_scope(db, current_user, txn_id)
    return banking_service.unignore(db, current_user["firm_id"], txn_id)


# ─── Posting Engine (B.3) ─────────────────────────────────────────────────────

def batch_exclude(*, data: BankBatchIn, current_user: dict):
    """Exclude several transactions at once (Tier 1.7). Per-row outcomes.
    A posted transaction cannot be excluded — hiding a line that is on the books
    is the opposite of what exclusion means."""
    db = _db()
    bank_scope._assert_txn_batch_scope(db, current_user, data.transaction_ids)
    return bank_batch_service.set_excluded(
        db, current_user["firm_id"], data.transaction_ids, True,
        actor_id=current_user.get("auth_user_id"))


def batch_include(*, data: BankBatchIn, current_user: dict):
    """Bring several excluded transactions back into the queue (Tier 1.7)."""
    db = _db()
    bank_scope._assert_txn_batch_scope(db, current_user, data.transaction_ids)
    return bank_batch_service.set_excluded(
        db, current_user["firm_id"], data.transaction_ids, False,
        actor_id=current_user.get("auth_user_id"))


def pair_transfer(*, txn_id: str, data: BankTransferPairIn, current_user: dict):
    """Confirm that two bank lines are one transfer (Tier 1.5).

    `txn_id` is the PRIMARY side — the outflow, which will carry the journal.
    The counterpart is recorded as part of the same movement and never produces
    a journal of its own.
    """
    db = _db()
    bank_scope._assert_txn_scope(db, current_user, txn_id)
    # BOTH sides are the caller's to touch: the function below checks the firm and that the two belong to one
    # client, and is executable by the service role only, so the caller's own reach is asked here.
    bank_scope._assert_txn_scope(db, current_user, data.counterpart_id)
    return bank_transfer_service.pair(
        db, current_user["firm_id"], txn_id, data.counterpart_id,
        actor_id=current_user.get("id"), actor_auth_id=current_user.get("auth_user_id"), rpc_db=_service_db() or db)


def unpair_transfer(*, txn_id: str, current_user: dict):
    """Undo a transfer pairing. Refused once the transfer has been posted —
    reverse the journal first. Idempotent when nothing is paired."""
    db = _db()
    bank_scope._assert_txn_scope(db, current_user, txn_id)
    return bank_transfer_service.unpair(
        db, current_user["firm_id"], txn_id,
        actor_auth_id=current_user.get("auth_user_id"), rpc_db=_service_db() or db)


def set_transaction_payee(*, txn_id: str, data: BankPayeeIn, current_user: dict):
    """Name who the money went to or came from (Tier 1.3).

    Optionally links a customer or vendor, which makes the Tier 1.4 history
    lookup exact rather than name-based. Sending an empty name clears the payee
    and any link together.
    """
    db = _db()
    bank_scope._assert_txn_scope(db, current_user, txn_id)
    return bank_payee_service.set_payee(
        db, current_user["firm_id"], txn_id,
        payee_name=data.payee_name, payee_type=data.payee_type, payee_id=data.payee_id,
        actor_id=current_user.get("auth_user_id"),
    )


def preview_foreign_entry(*, bank_account_id: str, data: ForeignBankEntryIn, current_user: dict):
    """What recording this transaction on a foreign-currency account would post (POST-A-617). Writes nothing."""
    db = _db()
    bank_scope._assert_bank_account_scope(db, current_user, bank_account_id)
    return foreign_bank_entry_service.preview(db, current_user["firm_id"], bank_account_id, data.model_dump())


def record_foreign_entry(*, bank_account_id: str, data: ForeignBankEntryIn, current_user: dict):
    """Record one transaction on a foreign-currency account at the day's rate, with the exchange difference where rupees moved on the other
    side (POST-A-617; AS 11, paragraphs 9 and 13)."""
    db = _db()
    bank_scope._assert_bank_account_scope(db, current_user, bank_account_id)
    result = foreign_bank_entry_service.record(db, current_user["firm_id"], bank_account_id, data.model_dump(), actor=current_user)
    log_event(current_user.get("firm_id", ""), "journal_entry", result["journal_entry_id"], "create",
              actor_id=current_user.get("auth_user_id"), actor_email=current_user.get("email"), new_data=result,
              metadata={"source": "foreign_bank_entry", "bank_account_id": bank_account_id})
    return result


def returned_cheque_candidates(*, txn_id: str, current_user: dict):
    """The cheques this statement line could be the return of (POST-B-234). It names receipts, payments and their parties, so it asks
    accounting beside banking."""
    db = _db()
    bank_scope._assert_txn_scope(db, current_user, txn_id)
    return cheque_return_service.candidates(db, current_user["firm_id"], txn_id)


def record_returned_cheque(*, txn_id: str, data: ReturnedChequeIn, current_user: dict):
    """This line is the bank returning a cheque (POST-B-234): undo the receipt or payment on the line's day and tie the line to the entry
    that undid it. It reverses a settlement, so it asks what a reversal asks, and it codes a bank line, so it asks that too."""
    db = _db()
    bank_scope._assert_txn_scope(db, current_user, txn_id)
    result = cheque_return_service.return_from_line(
        db, current_user["firm_id"], txn_id, kind=data.kind, document_id=data.document_id, reason=data.reason, actor=current_user)
    log_event(
        current_user.get("firm_id", ""), {"receipt": "receipt", "payment": "purchase_payment"}.get(data.kind, "bank_transaction"),
        data.document_id, "cheque_returned", actor_id=current_user.get("auth_user_id"), actor_email=current_user.get("email"),
        new_data=result)
    return result


def set_transaction_memo(*, txn_id: str, data: BankMemoIn, current_user: dict):
    """Keep the CA's own words beside the bank's, and say whether the voucher takes them (POST-B-229). Allowed on a line already in the
    books, where it changes the note and never the voucher."""
    db = _db()
    bank_scope._assert_txn_scope(db, current_user, txn_id)
    return bank_memo_service.set_memo(
        db, current_user["firm_id"], txn_id, memo=data.memo, use_as_narration=data.use_as_narration, actor=current_user)


def set_bank_transaction_cost_centre(*, txn_id: str, data: BankCostCentreIn, current_user: dict):
    """Say which cost centre the other side of a bank line belongs to, before the line is passed (POST-A-965)."""
    db = _db()
    bank_scope._assert_txn_scope(db, current_user, txn_id)
    return bank_cost_centre_service.set_line_cost_centre(db, current_user["firm_id"], txn_id, data.cost_centre_id, actor=current_user)


def get_transaction_splits(*, txn_id: str, current_user: dict):
    """A transaction's split allocation, plus what is still unallocated (Tier 1.2)."""
    db = _db()
    bank_scope._assert_txn_scope(db, current_user, txn_id)
    return bank_split_service.get(db, current_user["firm_id"], txn_id)


def replace_transaction_splits(*, txn_id: str, data: BankSplitsIn, current_user: dict):
    """Allocate one bank line across several GL accounts (Tier 1.2).

    The splits must sum EXACTLY to what the bank moved — there is no rounding
    plug and no auto-balancing. An empty list clears the split and returns the
    transaction to an ordinary single-account posting.

    Refused once a journal exists: that journal is immutable (migration 251), so
    editing the splits under it would leave the ledger and its explanation
    disagreeing. Reverse the journal first.
    """
    db = _db()
    bank_scope._assert_txn_scope(db, current_user, txn_id)
    return bank_split_service.replace(
        db, current_user["firm_id"], txn_id,
        [s.model_dump() for s in data.splits],
        actor_id=current_user.get("auth_user_id"),
    )


def gst_facts_vocabulary(*, current_user: dict):
    """What the posting drawer offers for a bank line that carries GST (POST-A-615): the clauses of CGST Act s.17(5), each in the
    Act's words, and GSTR-3B Table 3.2's three recipients. Served so the drawer holds no copy of either."""
    from domain.gst.bank_charge_gst import BLOCKED_CLAUSES, RECIPIENT_CLASSES
    return {
        "blocked_clauses": [{"key": k, "label": v} for k, v in BLOCKED_CLAUSES.items()],
        "recipient_classes": [{"key": k, "label": v} for k, v in RECIPIENT_CLASSES.items()],
    }


def _gst_facts(data) -> dict:
    """The s.17(5) clause and the Table 3.2 place and recipient a posting names (POST-A-615); the posting service says whether they
    fit the line."""
    return {"blocked_clause": data.gst_credit_blocked_clause, "place_of_supply": data.gst_place_of_supply,
            "recipient_class": data.gst_recipient_class}

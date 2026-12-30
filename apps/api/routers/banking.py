"""
Banking & Reconciliation router.

Phase B.0: a THIN HTTP layer over the banking domain service. All mutations
(import, account mapping, posting, ignore) are delegated to
services.banking_service — the single source of banking business logic. The
frontend calls these endpoints instead of writing to Supabase directly.

Columns use the canonical model (transaction_date, match_status).

IMPORTANT: posting is explicit and human-initiated — never auto-post.
CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT
"""
import json
import logging
from fastapi import (APIRouter, Depends, HTTPException, Path, Query, UploadFile,
                     File, Form)
from fastapi.responses import Response
from typing import Annotated, Optional

from models.clearable import patch_dict
from models.answers import answers
from models.banking_answers import BankLineCostCentre
from models.common import api_response
from services import bank_erasure
from services.audit_service import audited, log_event
from services.named_row_ownership import bank_account_is_the_clients, customer_is_the_clients, vendor_is_the_clients
from core.authz import assert_client_access, effective_client_ids, filter_by_client
from core.observability import capture_soft_failure, capture_posting_failure
from core.list_window import MAX_LIST_LIMIT, split
from core.db_paging import fetch_all
from core.db_provider import privileged_for
from services import personal_data_access

_logger = logging.getLogger("caflow.banking")


def _sync_opening_balances(db, firm_id: str, client_id: str, actor_id) -> bool:
    """Idempotently regenerate the client's opening-balance journal after a bank
    opening balance changes. Returns True on success, False on failure (caller
    rolls back). The reporting engine is unchanged — only the trigger moved here.

    actor_id MUST be the internal public.users.id (journal_entries.created_by FKs
    to users.id), never the Supabase auth id.

    SCOPED to the bank leg. Unscoped, saving a bank account recomputed AR and AP
    too, and on a live client that silently reversed 40.54 lakh of opening Trade
    Payables out of the GL because the vendor masters carried zero. A bank screen
    has no business reconciling payables."""
    try:
        from services.opening_balance_service import post_opening_balances, BANK
        post_opening_balances(firm_id, client_id, created_by=actor_id,
                              scope=frozenset({BANK}))
        return True
    except Exception as e:
        _logger.error("bank opening-balance sync failed: %s", e)
        return False
from models.banking import (
    BankAccountIn, BankAccountUpdateIn, StatementImportIn,
    TransactionAccountIn, PostBankTxnIn, MatchingRuleIn, MatchingRuleUpdateIn,
    CategorizeIn, MatchIn, BankMatchMultiIn, BankCostCentreIn, BankMemoIn, BankSplitsIn, BankPayeeIn,
    ForeignBankEntryIn, ReturnedChequeIn,
    BankTransferPairIn, BankBatchIn, BankAttachmentIn, BankAttachmentRemoveIn,
    ReconciliationCreateIn, ReconciliationUpdateIn, ReconciliationAdjustmentIn,
    ReconcileItemsIn,
    ReconciliationReopenIn, EntriesRedraftIn, EntriesPassReadyIn, PassEntryIn, BankTieIn,
)
from core.permissions import can_user, rbac
from services.banking_service import banking_service
from services.bank_matching_service import bank_matching_service
from services.bank_posting_service import bank_posting_service
from services.bank_reconciliation_service import bank_reconciliation_service
from services.bank_register_service import bank_register_service
from services.bank_split_service import bank_split_service
from services.bank_payee_service import bank_payee_service
from services import bank_cost_centre_service, bank_memo_service, cheque_return_service, foreign_bank_entry_service
from services.bank_transfer_service import bank_transfer_service
from services.bank_batch_service import bank_batch_service
from services.bank_candidate_search_service import bank_candidate_search_service
from services.bank_entry_service import bank_entry_service, REDRAFT_CHUNK
from services.trusted_rule_authority import WAITING_SENTENCE
from domain.banking import file_hash, StatementParseError, PdfPasswordError
from domain.banking.normalizer import OFX_EXTENSIONS, parse_statement_detailed, unread_sentence
from domain.banking.tie_out import statement_check, totals_agreement
from domain.banking import account_kind, ofx
from domain.banking.register import opening_balance_gap, OPENING_DATE_REQUIRED
from domain.banking import vision
from domain.banking import rules as bank_rules
from services import statement_vision
from domain.ai import gateway
from middleware import rate_limit
from domain.banking.normalizer import (
    balance_agreement, header_fingerprint, inspect_statement, validate_mapping,
)
from services import bank_column_mapping_service as column_mappings
from core.uploads import read_limited
from core import db_provider
from core.query_day import query_day

# Defensive upload cap (bank statements are small; protects the parser/DB).
_MAX_UPLOAD_BYTES = 10 * 1024 * 1024

#: An empty BRS bucket, for the mock-mode reply. Spelled out rather than left
#: out: a missing key is not the same answer as an empty one, and the frontend
#: would read `undefined` in demo mode only — the kind of gap a customer finds
#: rather than a test.
_EMPTY_BRS_BUCKET = {"items": [], "total_paise": 0, "count": 0, "listed": 0}

# EVERY banking route also asks `banking:read`, and asks it FIRST (a router-level dependency runs before a route's own). Migration 524 makes
# the database answer ZERO ROWS to a person whose Banking read a Partner has blocked; the services below read with the API's privileged
# client since POST-A-339 (no row security, so the door is now the ONLY place this tier is asked: this dependency and each route's own).
# Before that they read under the caller's own sign-in, and a person left with `banking:write` or `banking:approve` and no read passed
# their route's guard and then met a 404, a "0 changed" that read as success, or (on an insert, which asks for the new row back and so
# meets the read policy too) a database refusal worded as a server fault. Refusing at the door says what is wrong, in the words every
# other refusal uses (POST-A-219's finalise-tier rule for payroll is the precedent).
# `tests/test_a_banking_route_also_asks_for_banking_read.py` holds it over the route table.
router = APIRouter(prefix="/api/banking", tags=["banking"], dependencies=[Depends(rbac("banking", "read"))])


_db = db_provider.request_db_or_none
# Two reads that must see the whole firm and return a fact, never a row: the delete check's payroll probe (see
# `_delete_blockers`: the caller's own sign-in cannot see payroll rows unless they hold payroll:read, and a probe that cannot
# see the answer must not say "nothing there") and the next free bank-account ledger code (`_next_bank_account_code`).
_service_db = db_provider.service_db_or_none


def _scope_rows(current_user: dict, client_id: Optional[str], rows: list) -> list:
    """M2 assignment scoping for the "all clients" list endpoints below: when a
    specific client is requested the caller must actually be allowed to see it
    (assert_client_access); when no client is specified (firm-wide view), narrow
    the result set to the caller's assigned clients instead of returning every
    client in the firm's banking data to an Executive/Reviewer who isn't
    assigned to all of them."""
    if client_id:
        assert_client_access(current_user, client_id)
        return rows
    return filter_by_client(current_user, rows)


def _assert_row_scope(db, current_user: dict, table: str, row_id: str, label: str) -> str:
    """M2 assignment scoping for the endpoints below that are addressed by ROW ID.

    `core.authz` makes only the **Partner** firm-wide (`_FIRMWIDE_ROLES`); a
    Manager, Executive or Reviewer sees only the clients in
    `user_client_assignments`. Endpoints that take a `client_id` parameter
    enforce that with `assert_client_access` / `_scope_rows`. Endpoints addressed
    by a row id have no `client_id` in the request, so they used to check
    `firm_id` and stop — which let a transaction or reconciliation id belonging
    to another manager's client straight through, on reads AND on writes
    (`/post` writes a journal into that client's books).

    The row id is the only thing standing between the two, and ids leak: they
    appear in URLs, in exports, in support threads. Firm scoping is not the same
    control as assignment scoping and cannot substitute for it.

    404 for both "no such row" and "not your client" — existence is not
    disclosed, matching `assert_client_access`'s own choice.

    Returns the row's client_id so a caller that needs it does not re-read.
    """
    rows = (privileged_for(db).table(table).select("client_id")
            .eq("id", row_id).eq("firm_id", current_user["firm_id"])
            .limit(1).execute().data) or []
    if not rows:
        raise HTTPException(status_code=404, detail=f"{label} not found.")
    assert_client_access(current_user, rows[0].get("client_id"), detail=f"{label} not found.")
    return rows[0].get("client_id")


def _assert_bank_account_scope(db, current_user: dict, bank_account_id: str) -> str:
    return _assert_row_scope(db, current_user, "bank_accounts", bank_account_id, "Bank account")


def _assert_txn_scope(db, current_user: dict, txn_id: str) -> str:
    return _assert_row_scope(db, current_user, "bank_transactions", txn_id, "Bank transaction")


def _assert_statement_scope(db, current_user: dict, statement_id: str) -> str:
    return _assert_row_scope(db, current_user, "bank_statements", statement_id, "Statement")


def _assert_recon_scope(db, current_user: dict, recon_id: str) -> str:
    return _assert_row_scope(db, current_user, "bank_reconciliations", recon_id, "Reconciliation")


def _assert_txn_batch_scope(db, current_user: dict, txn_ids: list) -> None:
    """Same rule for the batch endpoints, which name their rows in the BODY.

    These were missed by the first sweep because it looked for `{…_id}` in the
    path, and a list of ids in a JSON body matches nothing in a path. Found by
    tests/test_router_client_scope.py, which walks the registered routes rather
    than pattern-matching their URLs.

    Every DISTINCT client in the batch is checked BEFORE any row is touched.
    Per-row checking would let the rows before the first refusal land — and a
    batch endpoint is exactly where one foreign id would be slipped in among
    fifty legitimate ones. One read for the whole batch, not one per row.
    """
    ids = [i for i in (txn_ids or []) if i]
    if not ids:
        return
    rows = (privileged_for(db).table("bank_transactions").select("client_id")
            .in_("id", ids).eq("firm_id", current_user["firm_id"])
            .execute().data) or []
    for client_id in sorted({r.get("client_id") for r in rows if r.get("client_id")}):
        assert_client_access(current_user, client_id)


def _guard_foreign_bank_currency(db, firm_id: str, client_id: Optional[str], currency: str) -> None:
    """Allow a non-INR bank account ONLY when multi-currency is active for this client
    (env + firm entitlement + client enablement) and the currency is in the ISO master.
    Fail-safe: any missing gate ⇒ rejected, so INR stays the only option by default."""
    from domain.currency import resolve_currency_policy, currency_service
    firm = (db.table("firms").select("id, multi_currency_entitled")
            .eq("id", firm_id).limit(1).execute().data or [None])[0]
    client = (db.table("clients").select("id, functional_currency, multi_currency_enabled")
              .eq("id", client_id).eq("firm_id", firm_id).limit(1).execute().data or [None])[0] if client_id else None
    if not resolve_currency_policy(firm, client).active:
        raise HTTPException(status_code=422,
                            detail="Multi-currency is not enabled for this client — foreign-currency bank accounts are unavailable.")
    if not currency_service.get_currency(db, currency):
        raise HTTPException(status_code=422, detail=f"Unsupported currency: {currency}.")


def _bank_ledger_conflict(db, firm_id: str, client_id: str, coa_account_id: str,
                          exclude_account_id: Optional[str] = None) -> Optional[str]:
    """The bank account already using this ledger, if any.

    Two bank accounts sharing one chart-of-accounts row makes per-bank
    reconciliation meaningless — "does the ledger agree with the statement" has no
    answer when the ledger is the sum of two statements — and collapses them into a
    single balance-sheet line. Caught here rather than left to be discovered at
    Reconcile."""
    if not coa_account_id:
        return None
    q = (privileged_for(db).table("bank_accounts").select("id, bank_name, account_no")
         .eq("firm_id", firm_id).eq("client_id", client_id)
         .eq("coa_account_id", coa_account_id))
    for row in (q.execute().data or []):
        if exclude_account_id and row.get("id") == exclude_account_id:
            continue
        return f"{row.get('bank_name')} (····{str(row.get('account_no') or '')[-4:]})"
    return None


def _ledger_problem(db, firm_id: str, client_id: Optional[str], coa_account_id: str) -> Optional[str]:
    """Why this chart row cannot be the linked ledger of a bank account of this client, or None (POST-A-492).

    It must exist, be this client's own or a firm-level one (never another client's), and be a ledger a bank can sit on
    (`account_kind.ledger_problem_for_a_bank`: an asset or a liability, and not a cash ledger). Read with the privileged
    client after the caller's right to the client has been asserted by the route."""
    rows = (privileged_for(db).table("chart_of_accounts").select("id, client_id, account_type, account_subtype, is_active")
            .eq("firm_id", firm_id).eq("id", coa_account_id).limit(1).execute().data or [])
    row = rows[0] if rows else None
    if not row or (row.get("client_id") and str(row["client_id"]) != str(client_id)):
        return "That ledger account was not found for this client. Choose another, or let a new one be created."
    if row.get("is_active") is False:
        return "That ledger account is not active. Choose another, or let a new one be created."
    return account_kind.ledger_problem_for_a_bank(row.get("account_type"), row.get("account_subtype"))


def _next_bank_account_code(db, firm_id: str) -> str:
    """The next free 4-digit code in the bank block (1101 upwards).

    Scanned across the WHOLE firm, not one client. Since migration 819 (POST-B-337) a
    client's own ledger may repeat another client's code and may not repeat a
    firm-level one's, so the whole firm is more than this needs; it is kept because a
    code free across the firm is free for this client too, and two clients' bank
    ledgers on different codes read more plainly in a firm-wide report.

    And so it is read with a client that SEES the whole firm, whatever it is handed: `chart_of_accounts` is
    assignment-scoped (and its rows of the practice's own internal client are hidden from everyone but a Partner), so read as
    the caller a member assigned to some clients saw only their clients' ledgers and the firm-level ones, proposed a code
    another client's ledger already held, and every retry of `_ensure_bank_ledger` proposed the same one. The caller has been
    authorised by the route and what comes back is a code; the INSERT of the ledger stays on the caller's own client. Without
    a privileged client (mock mode, a test double) the one it was handed is all there is. Read in keyset pages, because
    PostgREST cuts a response at about a thousand rows without saying so and a code missed there is a code proposed twice."""
    rows = fetch_all(lambda: (_service_db() or db).table("chart_of_accounts").select("id, account_code")
                     .eq("firm_id", firm_id), key="id", label="bank account codes")
    used = set()
    for r in rows:
        code = str(r.get("account_code") or "").strip()
        if code.isdigit():
            used.add(int(code))
    n = 1101
    while n in used:
        n += 1
    return str(n)


def _bank_account_type(db, firm_id: str, bank_account_id: Optional[str]) -> Optional[str]:
    """This account's own type, or None when it cannot be read.

    None takes the ORDINARY path, which is the safe direction: a card whose
    type could not be read imports with un-mirrored balances and its own
    balance check then says so loudly, where a bank account wrongly treated as
    a card would silently invert every figure on a statement that was right.
    """
    if not db or not bank_account_id:
        return None
    try:
        row = (privileged_for(db).table("bank_accounts").select("id, account_type")
               .eq("id", bank_account_id).eq("firm_id", firm_id)
               .limit(1).execute().data or [None])[0]
    except Exception:  # noqa: BLE001 — an unreadable account must not stop the parse
        _logger.warning("could not read the type of bank account %s", bank_account_id)
        return None
    return (row or {}).get("account_type")


def ledger_shape_for_bank(account_type: Optional[str]) -> tuple[str, str]:
    """(account_type, account_subtype) for a bank account's own ledger.

    MOVED to `domain/banking/account_kind` by BANK-21, which needed the same
    answer for a credit card and needed it beside the sign rule rather than in
    a router. Re-exported under the old name so existing imports still work —
    the same shape `routers/fixed_assets` uses for Schedule II Part C.
    """
    return account_kind.ledger_shape_for(account_type)


def _ensure_bank_ledger(db, firm_id: str, client_id: str, bank_name: str,
                        account_no: str, account_type: Optional[str] = None) -> Optional[str]:
    """Create a chart-of-accounts row dedicated to one bank account, and return it.

    Every bank account needs its own ledger. Left to the CA it is a step that gets
    skipped — the Ledger Account field defaults to "not linked", and picking an
    existing bank row silently merges two banks into one balance. So the account is
    created here, named for the bank and the last four digits, the way QuickBooks
    and Xero do it.

    Returns None if creation fails; the caller then saves the bank account
    unlinked rather than refusing the save outright. An unlinked account is
    recoverable by editing it; a lost form is not.

    Retried because a client's own name must be unique among its own accounts and
    must not repeat a firm-level account's (migration 819). One client re-adding an
    account after deactivating it produces the same "HDFC Bank — 7890" again; two
    clients banking at the same branch no longer collide (they did under the
    firm-wide keys of migration 015). Each attempt re-reads the codes and
    disambiguates the name."""
    _typ, _sub = ledger_shape_for_bank(account_type)
    base = account_kind.new_ledger_name(bank_name, account_no)
    for attempt in range(1, 6):
        name = base if attempt == 1 else f"{base} ({attempt})"
        try:
            row = (privileged_for(db).table("chart_of_accounts").insert({
                "firm_id": firm_id, "client_id": client_id,
                "account_code": _next_bank_account_code(db, firm_id),
                "account_name": name[:120],
                "account_type": _typ, "account_subtype": _sub, "is_active": True,
            }).execute().data or [{}])[0]
            if row.get("id"):
                return row["id"]
        except Exception as e:  # noqa: BLE001
            _logger.warning("ledger account %r for bank %s not created (attempt %d): %s",
                            name, bank_name, attempt, e)
    _logger.error("could not create a ledger account for bank %s — saving it unlinked",
                  bank_name)
    return None


# What stops a bank account being deleted outright, in the order a CA would care
# about. bank_statements / bank_reconciliations / payroll_runs each FK to
# bank_accounts with NO ACTION, so Postgres would refuse anyway — but refusing
# with a 500 is not an answer, and the fourth condition has no FK behind it at
# all: journal lines point at the CHART account, not the bank account, so a
# delete would leave posted money in the GL with nothing to attribute it to.
_DELETE_BLOCKERS = (
    ("statements",      "bank statements have been imported for it"),
    ("reconciliations", "it has been reconciled"),
    ("payroll",         "payroll has been paid from it"),
    ("ledger",          "its ledger account carries posted journal entries"),
)


def _delete_blockers(db, firm_id: str, client_id: str,
                     accounts: list[dict]) -> tuple[dict[str, list[str]],
                                                    dict[str, str | None]]:
    """({bank_account_id: [referential reasons]}, {bank_account_id: newest
    statement_to}).

    A fixed four queries whatever the number of accounts (CLAUDE.md, "Reporting
    performance") — the answer is one short list per account, so the reads are
    keyed by the account ids rather than scanning what they point at.

    The statements probe now selects `statement_to` alongside the key, which
    costs no extra round trip and is what dates the retention duty: a statement
    is the voucher for the entries posted off it, and the NEWEST one is held
    longest (services/bank_erasure.py).
    """
    ids = [a["id"] for a in accounts if a.get("id")]
    coa_by_account = {a["id"]: a.get("coa_account_id") for a in accounts if a.get("id")}
    coa_ids = [c for c in coa_by_account.values() if c]
    out: dict[str, list[str]] = {i: [] for i in ids}
    latest: dict[str, str | None] = {i: None for i in ids}
    if not ids:
        return out, latest

    def _rows(table: str, col: str, values: list[str], extra: str = "") -> list[dict]:
        if not values:
            return []
        try:
            select = f"{col}, {extra}" if extra else col
            return (privileged_for(db).table(table).select(select).in_(col, values).execute().data or [])
        except Exception as e:  # noqa: BLE001 — an unreadable table blocks the delete
            _logger.error("delete-check on %s failed: %s", table, e)
            # Unreadable means BLOCKED, not clear. The date stays None, so the
            # refusal falls back to the referential sentence rather than
            # inventing a statutory date from a query that did not answer.
            return [{col: v} for v in values]

    def _accounts_that_paid_payroll() -> set:
        """Which of these accounts has a payroll run paid from it. Its own function, and always firm-scoped, because
        it reads through a DIFFERENT client from the other probes (see the comment at its use)."""
        try:
            reader = _service_db() or db
            rows = (reader.table("payroll_runs").select("paid_from_account_id")
                    .eq("firm_id", firm_id).in_("paid_from_account_id", ids).execute().data or [])
            return {r.get("paid_from_account_id") for r in rows}
        except Exception as e:  # noqa: BLE001 — unreadable means BLOCKED, as for every other probe here
            _logger.error("delete-check on payroll_runs failed: %s", e)
            return set(ids)

    statements = _rows("bank_statements", "bank_account_id", ids, "statement_to")
    for row in statements:
        aid, end = row.get("bank_account_id"), row.get("statement_to")
        if aid in latest and end and (latest[aid] is None or str(end) > str(latest[aid])):
            latest[aid] = str(end)[:10]

    hits = {
        "statements":      {r.get("bank_account_id") for r in statements},
        "reconciliations": {r.get("bank_account_id") for r in
                            _rows("bank_reconciliations", "bank_account_id", ids)},
        # Read through the SERVICE client, for the one fact this check needs (is there a payroll run paid from
        # this account) and nothing else: since migration 485 the caller's own sign-in sees payroll rows only
        # with payroll:read, so an Executive deleting a mistaken bank account would get an empty answer here,
        # be told the account is deletable, and meet a bare foreign-key refusal. The caller's access to the
        # client was checked by the route before this runs, and the read is scoped to the firm and to ids the
        # route already vouched for. Where no service client is configured (mock mode) the same db is used.
        "payroll":         _accounts_that_paid_payroll(),
        "ledger":          {r.get("account_id") for r in
                            _rows("journal_lines", "account_id", coa_ids)},
    }
    for aid in ids:
        for key, reason in _DELETE_BLOCKERS:
            probe = coa_by_account.get(aid) if key == "ledger" else aid
            if probe and probe in hits[key]:
                out[aid].append(reason)
    return out, latest


def _ledger_is_disposable(db, firm_id: str, coa_account_id: str,
                          bank_account_id: str) -> bool:
    """Whether the bank's ledger account can go with it.

    Only when nothing anywhere points at it and it looks like one this app
    created for a bank — subtype Bank. A chart account a CA built by hand is
    never removed as a side effect of deleting a bank account; it is simply left
    where it is."""
    if not coa_account_id:
        return False
    row = (db.table("chart_of_accounts").select("id, account_subtype")
           .eq("id", coa_account_id).eq("firm_id", firm_id).limit(1).execute().data or [{}])[0]
    if (row.get("account_subtype") or "") != "Bank":
        return False
    for table, col in (("journal_lines", "account_id"),
                       ("bank_transactions", "account_id"),
                       ("bank_transaction_splits", "account_id"),
                       ("bank_matching_rules", "suggested_account_id"),
                       ("chart_of_accounts", "parent_id")):
        try:
            if (privileged_for(db).table(table).select(col).eq(col, coa_account_id)
                  .limit(1).execute().data or []):
                return False
        except Exception as e:  # noqa: BLE001 — cannot prove it is unused ⇒ keep it
            _logger.warning("ledger-disposability check on %s failed: %s", table, e)
            return False
    others = (privileged_for(db).table("bank_accounts").select("id")
              .eq("firm_id", firm_id).eq("coa_account_id", coa_account_id)
              .execute().data or [])
    return all(o.get("id") == bank_account_id for o in others)


def _annotate_accounts(db, firm_id: str, rows: list[dict]) -> list[dict]:
    """Stamp each bank account with what the list has to say about it: the
    ledger it posts to, and any setup gap that makes its figures untrustworthy.

    The account list used to say only "Linked", which answers the wrong question.
    Now that every bank has its own ledger, WHICH ledger is what ties the row to
    a line on the balance sheet — and it is what makes a refused delete
    actionable, since "its ledger account carries posted journal entries" is only
    useful if you can see which account that is.

    One extra query for the whole list, keyed by the ids already in hand."""
    coa_ids = list({r["coa_account_id"] for r in rows if r.get("coa_account_id")})
    coa: dict[str, dict] = {}
    if coa_ids:
        try:
            coa = {c["id"]: c for c in (
                db.table("chart_of_accounts").select("id, account_code, account_name")
                  .eq("firm_id", firm_id).in_("id", coa_ids).execute().data or [])}
        except Exception as e:  # noqa: BLE001 — a name is a nicety, the list is not
            _logger.warning("could not resolve bank ledger names: %s", e)
    for r in rows:
        c = coa.get(r.get("coa_account_id")) or {}
        r["ledger_account_code"] = c.get("account_code")
        r["ledger_account_name"] = c.get("account_name")
        # BANK-27. An opening balance with no as-at date makes this account's
        # running balance wrong by the total of everything dated before the
        # figure was struck — see domain/banking/register.opening_balance_gap.
        # Said on the ROW because that is where the CA fixes it; the Bank Book
        # says the same thing beside the balance it affects.
        r["opening_balance_gap"] = opening_balance_gap(
            r.get("opening_balance_paise"), r.get("opening_balance_date"))
        # BANK-21. The store holds LEDGER sign — positive is a debit balance —
        # so a credit card's opening balance is negative there. The CA typed
        # what the statement says, an amount OWED, and that is what comes back.
        # Every other account type is the identity.
        r["opening_balance_paise"] = account_kind.to_statement_sign(
            r.get("account_type"), r.get("opening_balance_paise"))
        r["balance_label"] = account_kind.balance_label(r.get("account_type"))
    return rows


# ─── Bank Accounts ────────────────────────────────────────────────────────────

@router.get("/account-types")
def list_bank_account_types(
    current_user: dict = Depends(rbac("banking", "read")),
):
    """The kinds of bank account this product supports, and what each one is.

    Served so the form holds no second copy of the vocabulary. It is not
    cosmetic: the type decides whether the account's ledger is an ASSET or a
    LIABILITY and, for a credit card, which way up its balance reads — so a
    picker offering a value the engine has never heard of would create an
    account with the wrong ledger (BANK-21).
    """
    return api_response(True, {
        "account_types": [{
            "value": t,
            "ledger_account_type": account_kind.ledger_shape_for(t)[0],
            "ledger_account_subtype": account_kind.ledger_shape_for(t)[1],
            "owed_to_the_bank": account_kind.is_owed_to_the_bank(t),
            "balance_label": account_kind.balance_label(t),
        } for t in account_kind.ACCOUNT_TYPES],
    })


@router.get("/accounts")
def list_bank_accounts(
    client_id: str = Query(...),
    # A bare default, not Query(False, ...): the routers in this codebase are also
    # called directly from tests, and a Query() instance is truthy — which would
    # silently return deactivated accounts to every caller that omitted the flag.
    include_inactive: bool = False,
    current_user: dict = Depends(rbac("banking", "read")),
):
    """The client's bank accounts, active only unless asked otherwise.

    include_inactive exists because filtering unconditionally made a deactivated
    account UNREACHABLE: the account list renders inactive rows (greyed, with an
    "inactive" chip, Edit still offered) but never received one, and the
    deactivation dialog promised "you can reactivate it later by editing it" —
    which nothing in the UI could do. Worse, a deactivated account keeps its
    opening balance in the GL, exactly as it should, so its money stayed on the
    balance sheet with no visible account to attribute it to."""
    assert_client_access(current_user, client_id)
    db = _db()
    if not db:
        return api_response(True, [])
    q = (privileged_for(db).table("bank_accounts").select("*")
         .eq("firm_id", current_user["firm_id"]).eq("client_id", client_id))
    if not include_inactive:
        q = q.eq("is_active", True)
    rows = q.order("bank_name").execute().data or []
    return api_response(True, _annotate_accounts(db, current_user["firm_id"], rows))


@router.get("/accounts/ledger-choices")
def bank_ledger_choices(
    client_id: str = Query(...),
    account_id: Optional[str] = Query(None, description="The account being edited: its own ledger stays on the list"),
    bank_name: str = Query("", description="With account_no, names the ledger a new account would get"),
    account_no: str = Query(""),
    current_user: dict = Depends(rbac("banking", "read")),
):
    """The ledgers a bank account of this client may be linked to, and the name a new one would be given (POST-A-492).

    The form used to read the whole chart and offer every asset and liability ledger, "Cash in Hand" among them, and said
    nothing of the ledger it would create if none was picked. The rule for what a bank can sit on is
    `account_kind.ledger_problem_for_a_bank`, applied HERE and not in the browser: this client's own and firm-level ledgers,
    never another bank account's (one ledger per bank), never a cash ledger. The account being edited keeps its own current
    ledger on the list whatever it is, so the form can show what is on file."""
    assert_client_access(current_user, client_id)
    db = _db()
    new_name = account_kind.new_ledger_name(bank_name, account_no) or None
    if not db:
        return api_response(True, {"ledgers": [], "new_ledger_name": new_name})
    firm_id = current_user["firm_id"]
    taken = {str(a["coa_account_id"]): str(a["id"]) for a in
             (privileged_for(db).table("bank_accounts").select("id, coa_account_id")
              .eq("firm_id", firm_id).eq("client_id", client_id).execute().data or [])
             if a.get("coa_account_id")}
    rows = fetch_all(lambda: (privileged_for(db).table("chart_of_accounts")
                              .select("id, account_code, account_name, account_type, account_subtype")
                              .eq("firm_id", firm_id).eq("is_active", True)
                              .or_(f"client_id.eq.{client_id},client_id.is.null")),
                     key="id", label="the ledgers a bank account may use")
    ledgers = []
    for c in sorted(rows, key=lambda x: (str(x.get("account_code") or ""), str(x.get("id")))):
        owner = taken.get(str(c["id"]))
        own_current = bool(account_id) and owner == str(account_id)
        if own_current or (owner is None and not account_kind.ledger_problem_for_a_bank(c.get("account_type"), c.get("account_subtype"))):
            ledgers.append({k: c.get(k) for k in ("id", "account_code", "account_name", "account_type", "account_subtype")})
    return api_response(True, {"ledgers": ledgers, "new_ledger_name": new_name})


@router.post("/accounts")
def create_bank_account(
    data: BankAccountIn,
    current_user: dict = Depends(rbac("banking", "write")),
):
    assert_client_access(current_user, data.client_id)
    db = _db()
    if not db:
        return api_response(True, {"id": "mock-id", **data.model_dump()})
    firm_id = current_user["firm_id"]
    payload = {"firm_id": firm_id, **data.model_dump()}
    # BANK-21. The CA types what the statement says. A CREDIT CARD statement
    # states the amount OWED as a positive figure where the ledger holds a
    # credit balance, so it is stored negated — and then everything downstream
    # (the register's running total, the opening-balance journal, the
    # reconciliation) is one sign convention with no per-path knowledge. Every
    # other account type is the identity.
    payload["opening_balance_paise"] = account_kind.to_ledger_sign(
        payload.get("account_type"), payload.get("opening_balance_paise"))
    # Multi-Currency Phase 5 — resolve the account currency. None ⇒ let the column
    # default to INR (byte-for-byte today's). A non-INR currency is allowed ONLY when
    # multi-currency is active for this client and the code is in the ISO master.
    cur = payload.pop("currency", None)
    if cur and cur != "INR":
        _guard_foreign_bank_currency(db, firm_id, payload.get("client_id"), cur)
        payload["currency"] = cur
    elif cur == "INR":
        payload["currency"] = "INR"
    # One ledger per bank. A ledger already spoken for is refused; an unlinked
    # account gets one created for it rather than defaulting to "not linked",
    # which is how two banks ended up sharing 1101 and showing as one line.
    chosen_coa = payload.get("coa_account_id")
    if chosen_coa:
        taken = _bank_ledger_conflict(db, firm_id, payload["client_id"], chosen_coa)
        if taken:
            raise HTTPException(
                status_code=422,
                detail=f"That ledger account is already linked to {taken}. Each bank "
                       f"account needs its own ledger, or their balances merge into one "
                       f"line and neither can be reconciled.")
        unsuitable = _ledger_problem(db, firm_id, payload["client_id"], chosen_coa)
        if unsuitable:
            raise HTTPException(status_code=422, detail=unsuitable)
    else:
        # The new ledger is inserted as the CALLER, so the chart's own gate (`accounting:write`, Executive and above since POST-B-349)
        # applies to it: a member without it may add a bank account but not create a chart row, and used to be saved unlinked without a word;
        # said now, before anything is tried (found by the independent review of the change that stopped saving unlinked).
        if not can_user(current_user, "accounting", "write"):
            raise HTTPException(
                status_code=422,
                detail="Adding a bank account also creates its ledger, which needs someone with write access to Accounting. Ask them "
                       "to add it, or choose an existing bank ledger for it.")
        payload["coa_account_id"] = _ensure_bank_ledger(
            db, firm_id, payload["client_id"], payload["bank_name"],
            payload["account_no"], payload.get("account_type"))
        # POST-A-492. An account that was meant to get a ledger of its own and did not is NOT saved unlinked and said nothing
        # about: its postings would fall back and its balance would sit nowhere. The form stays open with its fields, so
        # nothing typed is lost, and the sentence says what to do.
        if not payload["coa_account_id"]:
            raise HTTPException(
                status_code=422,
                detail="A ledger for this bank account could not be created, so the account was not saved. Try again, "
                       "or pick an existing bank ledger for it.")

    row = privileged_for(db).table("bank_accounts").insert(payload).execute()
    account = (row.data or [{}])[0]
    account = dict(account)
    account["opening_balance_paise"] = account_kind.to_statement_sign(
        account.get("account_type"), account.get("opening_balance_paise"))
    # Auto-sync opening balances to the GL (no manual post). Roll back on failure.
    if int(payload.get("opening_balance_paise") or 0) != 0 and payload.get("client_id"):
        if not _sync_opening_balances(db, current_user["firm_id"], payload["client_id"],
                                      current_user.get("id")):
            try:
                if account.get("id"):
                    privileged_for(db).table("bank_accounts").delete().eq("id", account["id"]).eq("firm_id", current_user["firm_id"]).execute()
            except Exception as swallowed:
                capture_posting_failure(swallowed, operation="bank_account.create_rollback", firm_id=current_user['firm_id'], account_id=account.get('id'))
            raise HTTPException(status_code=500, detail="Unable to save bank account. Please try again.")
    return api_response(True, account)


@router.patch("/accounts/{account_id}")
def update_bank_account(
    account_id: str,
    data: BankAccountUpdateIn,
    current_user: dict = Depends(rbac("banking", "write")),
):
    db = _db()
    # POST-A-399: an IFSC the request sent empty is a clear (written NULL); every other null still reads "not sent".
    update = patch_dict(data)
    if not db:
        return api_response(True, update)
    firm_id = current_user["firm_id"]
    prior = (privileged_for(db).table("bank_accounts").select("*")
             .eq("id", account_id).eq("firm_id", firm_id).limit(1).execute().data or [None])[0]
    # A MISSING account (or one the caller's row security hides) is the same 404 as one in a client they may not reach. The guard
    # used to read `or [{}]` and then assert access to the client of an empty row, which is None and passes, so a PATCH of an
    # account that was not there answered success with nothing saved, and the scope was proven only by the UPDATE finding nothing.
    if not prior:
        raise HTTPException(status_code=404, detail="Bank account not found.")
    assert_client_access(current_user, prior.get("client_id"), detail="Bank account not found.")
    # BANK-21. The sign the CA typed is the STATEMENT's, and the type it is
    # read against is the one this PATCH leaves the account in — a PATCH may
    # carry a new opening balance, a new account_type, or both, and reading
    # the stored type while the request changes it would store the figure
    # under the old convention.
    effective_type = update.get("account_type", prior.get("account_type"))
    if "opening_balance_paise" in update:
        update["opening_balance_paise"] = account_kind.to_ledger_sign(
            effective_type, update["opening_balance_paise"])
    # RE-SIGNING AN EXISTING BALANCE WHEN THE TYPE ITSELF CHANGES. Turning a
    # current account into a card (or back) flips which way its stored figure
    # is meant to read, and leaving it would silently invert the opening
    # balance of an account whose statement nobody re-read.
    elif (update.get("account_type")
          and account_kind.is_credit_card(update["account_type"])
             != account_kind.is_credit_card(prior.get("account_type"))):
        update["opening_balance_paise"] = -int(prior.get("opening_balance_paise") or 0)
    if update.get("coa_account_id"):
        taken = _bank_ledger_conflict(db, firm_id, prior.get("client_id"),
                                      update["coa_account_id"], exclude_account_id=account_id)
        if taken:
            raise HTTPException(
                status_code=422,
                detail=f"That ledger account is already linked to {taken}. Each bank "
                       f"account needs its own ledger, or their balances merge into one "
                       f"line and neither can be reconciled.")
        # Only when the link CHANGES: an account already on a ledger this rule would refuse can still be edited otherwise.
        if update["coa_account_id"] != prior.get("coa_account_id"):
            unsuitable = _ledger_problem(db, firm_id, prior.get("client_id"), update["coa_account_id"])
            if unsuitable:
                raise HTTPException(status_code=422, detail=unsuitable)
    # BANK-27, on the MERGED state. BankAccountUpdateIn cannot see it: a PATCH
    # carries only what changed, so "set a non-zero opening balance" on an
    # account whose stored date is null looks valid field by field and lands
    # the very pair the model refuses at creation. (The date is not in the
    # model's CLEARABLE set, so a null for it still reads "not sent" and it
    # cannot be CLEARED through here at all, which is why only the balance
    # side needs merging.)
    if opening_balance_gap(update.get("opening_balance_paise", prior.get("opening_balance_paise")),
                           update.get("opening_balance_date") or prior.get("opening_balance_date")):
        raise HTTPException(status_code=422, detail=OPENING_DATE_REQUIRED)
    row = (privileged_for(db).table("bank_accounts").update(update)
           .eq("id", account_id).eq("firm_id", firm_id).execute())
    account = (row.data or [{}])[0]
    # Auto-sync opening balances only when the opening balance actually changed.
    if int(account.get("opening_balance_paise") or 0) != int(prior.get("opening_balance_paise") or 0):
        client_id = account.get("client_id") or prior.get("client_id")
        if client_id and not _sync_opening_balances(db, firm_id, client_id, current_user.get("id")):
            try:
                privileged_for(db).table("bank_accounts").update({k: prior.get(k) for k in update.keys()}).eq("id", account_id).eq("firm_id", firm_id).execute()
            except Exception as swallowed:
                capture_posting_failure(swallowed, operation="bank_account.update_rollback", firm_id=firm_id, account_id=account_id)
            raise HTTPException(status_code=500, detail="Unable to save bank account. Please try again.")
    account = dict(account)
    account["opening_balance_paise"] = account_kind.to_statement_sign(
        account.get("account_type"), account.get("opening_balance_paise"))
    return api_response(True, account)


@router.get("/accounts/deletable")
def bank_accounts_deletable(
    client_id: str = Query(...),
    current_user: dict = Depends(rbac("banking", "read")),
):
    """Which of the client's bank accounts can be permanently deleted, and what
    is stopping the rest.

    Separate from the account list so the pickers that call it stay one query.
    The management table asks for this as well and uses it to decide whether to
    offer Delete at all — an action that would fail is worse than no action."""
    assert_client_access(current_user, client_id)
    db = _db()
    if not db:
        return api_response(True, {})
    firm_id = current_user["firm_id"]
    accounts = (privileged_for(db).table("bank_accounts").select("id, coa_account_id")
                .eq("firm_id", firm_id).eq("client_id", client_id).execute().data or [])
    blockers, latest = _delete_blockers(db, firm_id, client_id, accounts)
    # `reason` is the SAME sentence the DELETE would refuse with. The panel used
    # to build its own from blocked_by in the browser, which meant two wordings
    # of one refusal and neither of them naming a statute.
    return api_response(True, {
        aid: {
            "deletable": not reasons,
            "blocked_by": reasons,
            "reason": (bank_erasure.refusal(reasons, latest_statement_end=latest.get(aid))
                       if reasons else None),
        }
        for aid, reasons in blockers.items()
    })


@router.delete("/accounts/{account_id}")
def delete_bank_account(
    account_id: str,
    current_user: dict = Depends(rbac("banking", "write")),
):
    """Permanently delete a bank account that has no footprint.

    WHY THIS EXISTS AND WHY IT IS NARROW
        Deactivation is right for an account that was real and is now closed:
        its statements, reconciliations and opening balance are the audit trail,
        and removing the account they belong to would falsify it. It is the wrong
        answer for an account created five minutes ago with a mistyped number,
        which deactivation leaves greyed in the list forever.

        So this deletes only what has no history at all — nothing imported,
        nothing reconciled, no payroll, and not a single posted journal line on
        its ledger. In that state there is no audit trail to protect, because
        nothing ever happened.

    Its ledger account goes with it when nothing anywhere references it and it
    is one this app created for a bank. A chart account built by hand is left
    alone; the response says which happened.

    WHEN IT REFUSES, IT NAMES THE LAW
        A bank statement is the voucher for every receipt and payment posted off
        it, and Companies Act s. 128(5) requires the vouchers relevant to any
        entry kept for eight financial years. So the 409 says which statute,
        whose duty it is and the date it lapses, from the newest statement's
        own period — not "bank statements have been imported for it", which
        names nothing and never ends. services/bank_erasure.py writes it."""
    db = _db()
    if not db:
        return api_response(True, {"deleted": True, "mock": True})
    firm_id = current_user["firm_id"]
    account = (privileged_for(db).table("bank_accounts").select("*")
               .eq("id", account_id).eq("firm_id", firm_id).limit(1).execute().data or [None])[0]
    if not account:
        raise HTTPException(status_code=404, detail="Bank account not found.")
    assert_client_access(current_user, account.get("client_id"), detail="Bank account not found.")

    # Re-checked server-side. The client asked /deletable to decide what to show;
    # it is not what decides whether the row goes.
    blockers, latest = _delete_blockers(db, firm_id, account.get("client_id"), [account])
    reasons = blockers.get(account_id, [])
    if reasons:
        raise HTTPException(
            status_code=409,
            detail=bank_erasure.refusal(
                reasons, latest_statement_end=latest.get(account_id)))

    coa_id = account.get("coa_account_id")
    drop_ledger = _ledger_is_disposable(db, firm_id, coa_id, account_id)
    privileged_for(db).table("bank_accounts").delete().eq("id", account_id).eq("firm_id", firm_id).execute()
    ledger_removed = False
    if drop_ledger:
        try:
            privileged_for(db).table("chart_of_accounts").delete().eq("id", coa_id).eq("firm_id", firm_id).execute()
            ledger_removed = True
        except Exception as e:  # noqa: BLE001 — the bank account is already gone
            _logger.warning("bank ledger %s left in place after deleting account %s: %s",
                            coa_id, account_id, e)
    _logger.info("Deleted bank account %s (%s) for client %s; ledger %s",
                 account_id, account.get("bank_name"), account.get("client_id"),
                 "removed" if ledger_removed else "kept")
    return api_response(True, {"deleted": True, "ledger_account_removed": ledger_removed})


@router.get("/accounts/{account_id}/balance")
def bank_account_balance(
    account_id: str,
    client_id: str = Query(...),
    current_user: dict = Depends(rbac("banking", "read")),
):
    """Current balance of one bank account (Multi-Currency Phase 5). Always returns the
    authoritative base (INR) balance; for a foreign-currency account it also returns the
    foreign balance, both DERIVED from posted journal lines (no stored balance)."""
    assert_client_access(current_user, client_id)
    db = _db()
    if not db:
        return api_response(True, {"account_id": account_id, "currency": "INR",
                                   "base_balance_paise": 0, "foreign_balance_minor": None})
    firm_id = current_user["firm_id"]
    acct = (privileged_for(db).table("bank_accounts").select("id, currency, coa_account_id, bank_name, account_no")
            .eq("id", account_id).eq("firm_id", firm_id).eq("client_id", client_id)
            .limit(1).execute().data or [None])[0]
    if not acct:
        raise HTTPException(status_code=404, detail="Bank account not found for this client.")
    cur = (acct.get("currency") or "INR").upper()
    base = foreign = 0
    if acct.get("coa_account_id"):
        from services.fx_reporting_service import _account_foreign_and_base
        foreign, base = _account_foreign_and_base(db, firm_id, client_id, acct["coa_account_id"], cur)
    return api_response(True, {
        "account_id": account_id, "bank_name": acct.get("bank_name"), "account_no": acct.get("account_no"),
        "currency": cur, "base_currency": "INR", "base_balance_paise": base,
        "foreign_balance_minor": (foreign if cur != "INR" else None),
    })


# ─── Statements ───────────────────────────────────────────────────────────────

# Image formats a photographed statement arrives as. A scan is usually a PDF;
# a phone photo is not, and the parsers have no extension to dispatch on.
_IMAGE_MIME = {".jpg": "image/jpeg", ".jpeg": "image/jpeg",
               ".png": "image/png", ".webp": "image/webp"}


def _statement_refusal(e: StatementParseError) -> HTTPException:
    """The 422 for a file that could not be read.

    A refusal ABOUT THE PASSWORD carries its `code` beside the sentence, in the
    `{message, code}` shape the totals refusal already uses, so the import dialog
    can ask for the password (or ask again) without matching on wording. Every
    other parse failure stays the plain string it always was. The message is a
    constant — see normalizer.PdfPasswordError — so nothing the caller typed is
    ever echoed back.
    """
    if isinstance(e, PdfPasswordError):
        return HTTPException(status_code=422,
                             detail={"message": str(e), "code": e.code})
    return HTTPException(status_code=422, detail=str(e))


def _unread_as_answered(unread) -> dict:
    """The two keys every statement answer carries for the rows that could not be read (POST-A-551): each row as the bank printed it,
    and the one sentence that names them (None when there is none). One function, so the import, its refusal and the check of a column
    mapping cannot word it three ways."""
    return {"unread_rows": [u.to_dict() for u in unread], "unread_note": unread_sentence(unread)}


def _read_statement_file(filename: str, content: bytes, mapping, *,
                         allow_vision: bool, has_balances: bool,
                         rate_key: Optional[tuple] = None,
                         pdf_password: Optional[str] = None):
    """(transactions, source_format, used_vision, printed_totals, unread_rows, names_account) for an upload.

    `names_account` is an OFX file's own reading, which says whose statement it is (`_refuse_another_accounts_file`); None otherwise.

    `unread_rows` are the rows of a CSV, a workbook or a text PDF that look like transactions and could not be read (a date or
    an amount that is not one, POST-A-551); a statement read by a model has none to name, because nothing there is a cell.

    `printed_totals` is the "Grand Total" row the bank printed on the statement,
    when it printed one — the evidence, already inside the file, that every line
    was read. It comes off the SAME pass as the transactions; see
    normalizer.parse_statement_detailed for why it cannot be picked up later.
    A statement read by a vision model has none: what comes back is a model's
    reading, so its own totals would be evidence for itself.

    THE ORDER MATTERS. The deterministic parsers are tried first and always: a
    text PDF must never be sent to a model just because a model is available,
    because a parse from real characters beats a reading of pixels and costs
    nothing. Vision is only for what genuinely cannot be parsed — a scan or a
    photograph — and only when the CA has asked for it.

    WHY A SCAN IS NEVER IMPORTED UNVERIFIED
        A scan read with nothing checking it is a model's word for 300 numbers
        that nobody will read. So SOMETHING has to verify the arithmetic, and
        there are now two candidates: the totals the statement prints on itself,
        and the two balances the CA types.

        The totals are tried FIRST, from the last page alone, by a separate call
        that is shown no transactions and can only transcribe or decline
        (vision.read_printed_totals). If that finds nothing and no balances were
        given, the upload is refused THERE — one page-sized call in, rather than
        twenty — which keeps almost all of the "refuse before you spend" this
        used to get by demanding the balances up front, while no longer
        demanding them from the CA whose statement states its own totals.

        What is NOT relaxed is the outcome: `statement_check` has to come back
        verified or the import is refused. See upload_statement.
    """
    name = (filename or "").lower().strip()
    ext = name[name.rfind("."):] if "." in name else ""
    is_image = ext in _IMAGE_MIME

    if not is_image:
        try:
            parsed = parse_statement_detailed(filename or "", content, mapping,
                                              pdf_password=pdf_password)
            fmt = ext[1:] if ext in (".pdf", ".xlsx", *OFX_EXTENSIONS) else "csv"
            return parsed.transactions, fmt, False, parsed.printed_totals, parsed.unread_rows, parsed.names_account
        except StatementParseError as e:
            # Only a PDF with no readable text is a candidate for the model. A
            # malformed CSV is a malformed CSV and a picture will not help — and
            # neither will a locked PDF: it is refused for its PASSWORD, which no
            # model can supply and which must never be sent to one.
            if isinstance(e, PdfPasswordError) or not (
                    name.endswith(".pdf") and "scanned" in str(e).lower()):
                raise
            if not allow_vision:
                raise StatementParseError(
                    "This PDF is a scan — there is no text in it to read. It can "
                    "be read with AI instead: turn that on for this upload. If "
                    "the statement does not print its own totals you will also "
                    "be asked for the opening and closing balances, which is "
                    "how the figures get checked.") from e

    if not allow_vision:
        raise StatementParseError(
            "A photographed statement can be read with AI. Turn that on for "
            "this upload. If the statement does not print its own totals you "
            "will also be asked for the opening and closing balances, which is "
            "how the figures get checked.")
    if not statement_vision.available():
        raise StatementParseError(
            "Reading a scanned statement is not configured on this deployment. "
            "Upload the CSV or Excel export instead.")

    # The model is about to be used. An upload is a model call ONLY here — a CSV or
    # a text PDF never reaches this line — so the limit is asked at this point and
    # not on every upload, and it is asked BEFORE the pages are rasterised: a scan
    # can be up to twenty images a call, the dearest thing this product sends.
    if rate_key is not None:
        rate_limit.enforce("vision", *rate_key)
    images = ([content] if is_image
              else vision.page_images(content, password=pdf_password))
    mime = _IMAGE_MIME.get(ext, "image/png")

    # WHO the model calls are for (ai-04): `statement_vision.call` has the fixed
    # `ModelCall` signature, so the firm and the user travel as a scope rather
    # than as an argument every fake in the statement tests would have to learn.
    with gateway.usage_scope(
            firm_id=(rate_key[0] if rate_key else None),
            user_id=(rate_key[1] if rate_key else None),
            feature="statement_scan"):
        # The last page, on its own, before anything else is read: that is where
        # a statement prints its totals, and this call is shown no transactions
        # so it cannot produce a figure by adding them up.
        printed = vision.read_printed_totals(
            images[-1], call_model=statement_vision.call, mime=mime)
        if printed is None and not has_balances:
            # One call in, not twenty. Nothing could check this reading.
            raise StatementParseError(
                "This scan does not print its own totals, so there is nothing to "
                "check the reading against. Give the opening and closing balances "
                "printed on the statement and upload it again — they are what "
                "proves every line was read.")

        txns = vision.read_statement(images, call_model=statement_vision.call, mime=mime)
    return txns, ("image" if is_image else "pdf-scan"), True, printed, (), None


def _refuse_another_accounts_file(db, firm_id: str, client_id: str, bank_account_id: str, says) -> None:
    """An OFX file carries its account's number and currency (POST-B-242). One that belongs to another account is refused before a line
    is stored: the lines would otherwise post to the wrong bank ledger, in words that look right."""
    if says is None or not db:
        return
    row = (privileged_for(db).table("bank_accounts").select("id, account_no, currency")
           .eq("id", bank_account_id).eq("firm_id", firm_id).eq("client_id", client_id).limit(1).execute().data or [None])[0]
    if not row:
        return                      # the import refuses an account that is not this client's, in its own words
    refusal = ofx.account_mismatch(says.account_no, row.get("account_no")) or ofx.currency_mismatch(says.currency, row.get("currency"))
    if refusal:
        raise HTTPException(status_code=422, detail=refusal)


def _stated_balance(says) -> dict:
    """The balance an OFX file states, with its day: shown beside the import to be compared, and proof of nothing by itself, because no
    opening balance comes with it. None for any other file."""
    if says is None or says.stated_balance_paise is None:
        return {"stated_balance": None}
    return {"stated_balance": {"balance_paise": says.stated_balance_paise, "on": says.stated_balance_on}}


@router.post("/statements/import")
def import_statement(
    data: StatementImportIn,
    current_user: dict = Depends(rbac("banking", "write")),
):
    """Store an already-parsed statement and its lines. (File parsing is Phase B.1.)"""
    assert_client_access(current_user, data.client_id)
    db = _db()
    if not db:
        return api_response(True, {"statement_id": "mock-id", "imported": len(data.rows)})
    result = banking_service.import_statement(
        db, current_user["firm_id"], data.client_id, data.bank_name,
        data.account_number, [r.model_dump() for r in data.rows],
        bank_account_id=data.bank_account_id,
        actor_id=current_user.get("auth_user_id"),
    )
    return api_response(True, result)


def _layout_for(db, firm_id: str, bank_account_id: str, column_mapping: Optional[str], filename: str, content: bytes,
                pdf_password: Optional[str]) -> tuple[Optional[dict], str]:
    """(the column layout to read this file by, where it came from). A mapping the CA supplied for THIS upload wins; otherwise one saved
    earlier for this account and this exact header layout; otherwise nothing, and detect_format decides as it always has."""
    if column_mapping:
        try:
            return json.loads(column_mapping), "supplied"
        except (TypeError, ValueError) as _cause:
            raise HTTPException(
                status_code=422,
                detail="column_mapping must be a JSON object of column positions.") from _cause
    if not (db and bank_account_id):
        return None, "detected"
    try:
        headers = inspect_statement(filename, content, pdf_password=pdf_password)["headers"]
        saved = column_mappings.find_mapping(db, firm_id, bank_account_id, header_fingerprint(headers))
    except StatementParseError:
        saved = None            # unreadable file — the parse will say so
    if not saved:
        return None, "detected"
    # "saved_firm" when the layout was recorded against a DIFFERENT account of this firm — same header fingerprint, someone else's
    # client. Reported distinctly rather than as this account's own settled mapping, because the two are different claims.
    return saved.get("mapping"), "saved" if saved.get("match_scope") != "firm" else "saved_firm"


@router.post("/statements/upload")
def upload_statement(
    file: UploadFile = File(...),
    client_id: str = Form(...),
    bank_name: str = Form("Bank"),
    account_number: Optional[str] = Form(None),
    # REQUIRED (BANK-22) — see models.banking.StatementImportIn for why an
    # unlinked statement is a statement nothing downstream can place.
    bank_account_id: str = Form(...),
    column_mapping: Optional[str] = Form(None),
    save_mapping: bool = Form(False),
    opening_balance_paise: Optional[int] = Form(None),
    closing_balance_paise: Optional[int] = Form(None),
    allow_vision: bool = Form(False),
    acknowledge_totals_mismatch: Optional[str] = Form(None),
    # The password of a LOCKED PDF (accounting-23). A FORM field and never a query
    # parameter: a query string is written to every access log between the
    # browser and this process, a multipart body is not. It is passed to the one
    # open of this file and nowhere else — not stored, not logged, not in any
    # message, not sent to a model. See normalizer.PdfPasswordError.
    # `Annotated[..., Form()] = None` and NOT `Form(None)`: a route called as a
    # function (the suites do) gets a `Form(None)` default as the Form OBJECT —
    # truthy, and not a password — which the PDF library then tried to use as one.
    pdf_password: Annotated[Optional[str], Form()] = None,
    current_user: dict = Depends(rbac("banking", "write")),
):
    """Upload a CSV/XLSX/PDF/OFX bank statement, or a scan of one. Parsing + normalization + dedup happen
    SERVER-SIDE (Banking B.1) — the browser sends the raw file only. Returns the
    counts of imported and duplicate-skipped transactions.

    THE STATEMENT'S OWN TOTALS, CHECKED WITHOUT BEING ASKED
        Most Indian statements end with their own "Grand Total" of withdrawals
        and deposits. Where one is found the parse is summed against it before
        anything is written, so the strongest check in the import happens on
        every upload of such a file with nothing typed in. `totals_check` in the
        response says whether it ran and what it found.

    THE TIE-OUT, AND WHY IT ALSO BLOCKS
        Give it the opening and closing balances PRINTED ON THE STATEMENT and it
        checks `opening + credits - debits == closing` too. The two are not
        substitutes: the totals row cannot say whether this file is the whole
        period, and the balances cannot be had for free. Either failing refuses
        the import — see domain/banking/tie_out.py. The balances stay optional,
        because most existing callers do not send them and a statement that
        prints its own totals no longer needs them; `verified` says whether
        anything at all confirmed the parse, so an unchecked import and a
        checked one cannot read the same.

    EXCEPT ON A SCAN, WHERE ONE OF THEM IS REQUIRED
        `allow_vision` lets a scanned or photographed statement be read by a
        vision model, and there the arithmetic is not advisory: the import is
        refused unless `verified` comes back true. Either piece of evidence will
        do — a statement that prints its own totals needs nothing typed in, and
        one that does not still needs the balances. The totals are read from the
        last page by a SEPARATE call that is shown no transactions, so they
        cannot be a sum of the reading being checked (domain/banking/vision.py).
        A deterministic parse is always tried first and a text PDF never reaches
        the model.

    AND ONE WAY PAST THE TOTALS, WHICH IS WRITTEN DOWN
        `acknowledge_totals_mismatch` is a reason — at least ten characters —
        for importing although the statement's own totals row disagreed with the
        lines read from it. It exists because that was the one refusal with no
        way past: the evidence comes out of the file, so a CA who knows the
        bank's row is not comparable (it carries a brought-forward line, or the
        export is a filtered view) could do nothing but edit the statement by
        hand, which destroys the evidence and leaves nothing checked at all.

        It is narrow on purpose. It clears ONLY the printed-totals refusal,
        never the tie-out — those balances were typed into this same request, so
        a CA who does not want that check simply does not type them. The import
        does not come back `verified`, the reason is stored on the statement row
        beside the two differences it excused (migration 354), it is written to
        the audit log and to the client's timeline, and it is refused outright
        on a scan, where nothing but the model read the file.
    """
    assert_client_access(current_user, client_id)
    # Bounded read: at most _MAX_UPLOAD_BYTES + 1 bytes ever reach memory. It
    # used to read the whole body and then compare its length (SECURITY-PRIVACY-20).
    content = read_limited(file, _MAX_UPLOAD_BYTES, message="File too large (max 10 MB).")
    if not content:
        raise HTTPException(status_code=400, detail="Uploaded file is empty.")
    db = _db()

    mapping, mapping_source = _layout_for(db, current_user["firm_id"], bank_account_id, column_mapping, file.filename or "", content, pdf_password)

    has_balances = (opening_balance_paise is not None
                    and closing_balance_paise is not None)
    try:
        txns, fmt, used_vision, printed, unread, says = _read_statement_file(
            file.filename or "", content, mapping,
            allow_vision=allow_vision, has_balances=has_balances,
            rate_key=(current_user.get("firm_id") or "", current_user.get("id")),
            pdf_password=pdf_password)
    except StatementParseError as e:
        raise _statement_refusal(e) from e
    except gateway.ProviderFailed as e:
        # The vision model did not answer. The gateway has already retried and
        # tried any configured fallback; the CA is told the classified sentence
        # and the status that goes with it (504 for a timeout), as on every other
        # AI route — not a 422 that reads as "your file is wrong".
        raise HTTPException(status_code=e.http_status, detail=e.sentence) from e
    _refuse_another_accounts_file(db, current_user["firm_id"], client_id, bank_account_id, says)

    # ── BANK-21: a card statement states its balances the other way up ──────
    # A card statement's "total amount due" is a positive figure where the
    # ledger holds a credit balance, so every balance READ OFF IT is mirrored
    # here — once, before anything looks at one. That is the whole of the
    # difference: the DEBIT and CREDIT columns need nothing, because a purchase
    # is money out of the card account in exactly the sense posting_map means,
    # and Dr Expense / Cr Card is already what comes out.
    #
    # It has to happen BEFORE `statement_check`, which REFUSES the import when
    # `opening + credits - debits != closing`. On a card statement in its own
    # sign that is never true, so a file that adds up perfectly would be
    # refused — see domain/banking/account_kind for the worked figures.
    txns, opening_balance_paise, closing_balance_paise = account_kind.mirror_imported_statement(
        _bank_account_type(db, current_user["firm_id"], bank_account_id),
        txns, opening_balance_paise, closing_balance_paise)

    # BEFORE anything is written. balance_agreement is computed after the import
    # and is advisory; this one decides whether the import happens at all, so it
    # has to run first — reporting "it does not add up" beside rows that are
    # already in the ledger would be a finding nobody can act on.
    ack_reason = (acknowledge_totals_mismatch or "").strip()
    if ack_reason and len(ack_reason) < 10:
        raise HTTPException(
            status_code=422,
            detail="Give a reason of at least 10 characters for importing a "
                   "statement whose own totals do not agree with it.")
    if ack_reason and used_vision:
        # A scan has nothing else that read the file. On the deterministic path
        # the CA can open the CSV and see the rows the parser saw; on this one
        # the only reading IS the thing whose arithmetic failed, so overriding
        # it would be accepting a model's word against the statement's own.
        raise HTTPException(
            status_code=422,
            detail="A scanned statement cannot be imported over a totals "
                   "mismatch — the only reading of the file is the one that "
                   "does not add up. Import it as a CSV or XLSX instead.")
    check = statement_check(txns, opening_paise=opening_balance_paise,
                            closing_paise=closing_balance_paise, printed=printed,
                            totals_mismatch_acknowledged=bool(ack_reason))
    if ack_reason and not check["acknowledged"]:
        # A reason typed against nothing. Storing it would put an explanation on
        # the record for a check that passed — and a box that can be ticked when
        # it does not apply is a box people tick out of habit.
        raise HTTPException(
            status_code=422,
            detail="There is nothing to acknowledge: this statement's own "
                   "totals were not checked, or they agree with the lines read "
                   "from it. Import it without a note.")
    # Rows that look like transactions and could not be read (POST-A-551). They are in none of the figures below, so a
    # refusal that says "the lines do not add up" names them: without that the CA is sent to the column mapping, or to
    # the bank, for a row this reader left out.
    named = _unread_as_answered(unread)
    if check["refusal"]:
        # A dict, so a screen can offer the way past without matching on the
        # wording of a sentence written for a human. lib/api errorMessage()
        # already flattens {message: ...} for display.
        raise HTTPException(status_code=422, detail={
            "message": check["refusal"] + (f" {named['unread_note']}" if named["unread_note"] else ""),
            "code": check["refusal_code"], "unread_rows": named["unread_rows"]})
    if used_vision and not check["verified"]:
        # Belt and braces, and deliberately kept. Between them the two refusals
        # above should already cover this path — _read_statement_file refuses a
        # scan that nothing COULD check, and `refusal` refuses one that a check
        # rejected — so what is left here is "verified is false for some third
        # reason". That is unreachable today. It stays because the invariant is
        # the point: a scan is never imported unverified, whatever route the
        # code takes to get here, and the arithmetic decides it rather than the
        # fact that a model sounded sure.
        raise HTTPException(
            status_code=422,
            detail="A scanned statement is only accepted when its figures add "
                   "up to what the statement itself says — either its own "
                   "totals, or the opening and closing balances printed on it.")

    if not db:
        # Mock mode returns the same SHAPE as the real path. Omitting
        # column_source/balance_check here would leave the frontend reading
        # undefined in demo mode only — the kind of gap that is found by a
        # customer rather than by a test.
        return api_response(True, {"statement_id": "mock-id", "imported": len(txns),
                                   "duplicates_skipped": 0, "total_rows": len(txns),
                                   "column_source": mapping_source,
                                   "balance_check": balance_agreement(txns),
                                   "tie_out": check["tie_out"],
                                   "totals_check": check["totals_check"],
                                   "verified": check["verified"],
                                   "verification_gap": check["gap"],
                                   "totals_mismatch_acknowledged": check["acknowledged"],
                                   **named, **_stated_balance(says),
                                   "read_with_ai": used_vision})
    file_meta = {
        "file_name": file.filename, "file_size_bytes": len(content),
        "source_format": fmt, "file_hash": file_hash(content),
    }
    acknowledgement = None
    if check["acknowledged"]:
        tot = check["totals_check"]
        acknowledgement = {
            "reason": ack_reason,
            "debit_difference_paise": tot["debit_difference_paise"],
            "credit_difference_paise": tot["credit_difference_paise"],
            # public.users.id — the INTERNAL user id, because the column FKs
            # users(id) (CLAUDE.md). current_user carries both, and this module
            # already has one scar from passing auth_user_id to a column that
            # wanted the other: the column-mapping save below.
            "by": current_user.get("id"),
        }
    result = banking_service.import_normalized(
        db, current_user["firm_id"], client_id, bank_name, account_number, txns,
        bank_account_id=bank_account_id, actor_id=current_user.get("auth_user_id"),
        file_meta=file_meta, totals_acknowledgement=acknowledgement,
    )

    # The mapping is saved only AFTER the import succeeded, and only when asked.
    # Saving a mapping that then failed to import would teach the account a
    # layout that does not work, and apply it silently to the next upload.
    if save_mapping and mapping and bank_account_id:
        try:
            headers = inspect_statement(file.filename or "", content,
                                        pdf_password=pdf_password)["headers"]
            column_mappings.save_mapping(
                db, current_user["firm_id"], client_id, bank_account_id,
                headers, mapping,
                # public.users.id — the INTERNAL user id. current_user carries
                # BOTH, and created_by FKs the internal one (CLAUDE.md). Passing
                # auth_user_id here failed the FK on every save, and the failure
                # was swallowed into mapping_saved=False: the statement imported,
                # the layout was silently not learned, and the next month asked
                # again.
                actor_id=current_user.get("id"))
            result["mapping_saved"] = True
        except (StatementParseError, Exception) as e:            # noqa: BLE001
            # The statement is already in. Failing the whole upload because the
            # convenience could not be stored would be the wrong trade.
            _logger.warning("column mapping not saved for account %s: %s",
                            bank_account_id, e)
            result["mapping_saved"] = False

    # Say which way the columns were read. "detected" and "saved" look identical
    # in the resulting data, and a CA who has just mapped a bank should be able
    # to see that the mapping is what was used.
    result["column_source"] = mapping_source
    result["balance_check"] = balance_agreement(txns)
    # Always present, whether they verified anything or named themselves a gap.
    # An unchecked import and a checked one must not look the same to the
    # caller, and `verified` is the one field that says which this was without
    # the caller having to reason about two checks that answer different
    # questions.
    result["tie_out"] = check["tie_out"]
    result["totals_check"] = check["totals_check"]
    result["verified"] = check["verified"]
    result["verification_gap"] = check["gap"]
    result["totals_mismatch_acknowledged"] = check["acknowledged"]
    # What was NOT read, beside what was: a row with a figure in it that could not be read as a transaction is not in
    # `imported`, and an import that says "42 imported" over a file of 43 has to say which one is missing (POST-A-551).
    result.update(named)
    result.update(_stated_balance(says))
    # Say when a model read the statement. A CA reviewing these lines later is
    # entitled to know they came off a picture rather than a file, and the
    # source_format on the statement row records the same thing durably.
    result["read_with_ai"] = used_vision
    # Propose for what just landed — one chunk, so the upload stays fast; the
    # screen keeps redrafting while counts.undrafted is non-zero, then passes
    # the trusted-rule drafts with a progress bar (09-bank-entries.md).
    try:
        result["entries"] = bank_entry_service.redraft(
            db, current_user["firm_id"], client_id, limit=REDRAFT_CHUNK)
    except Exception as e:                                        # noqa: BLE001
        # The statement is in. A failed proposal costs the screen one extra
        # redraft call, not the import.
        _logger.warning("post-import redraft failed for client %s: %s", client_id, e)
        result["entries"] = {"drafted": 0, "changed": 0, "remaining": None}
    return api_response(True, result)



# ─── Statement column mapping (audit Tier 3.2) ───────────────────────────────

@router.post("/statements/inspect")
def inspect_statement_file(
    file: UploadFile = File(...),
    client_id: str = Form(...),
    bank_account_id: Optional[str] = Form(None),
    pdf_password: Annotated[Optional[str], Form()] = None,      # accounting-23 — see upload_statement
    current_user: dict = Depends(rbac("banking", "write")),
):
    """Show a statement's header row and first rows so a CA can map the columns.

    This is the way past 'Unsupported bank statement format'. Nothing is stored
    and nothing is parsed into transactions — the file is here precisely because
    parsing it failed, so anything needing a working mapping comes after the CA
    supplies one.

    When the account already has a mapping for this exact header layout it is
    returned as `saved_mapping`, so the CA sees what will be used rather than
    being asked the same question twice.
    """
    assert_client_access(current_user, client_id)
    # The account is read by id and firm alone below, so it has to be THIS client's before anything is read from it: a saved layout
    # is another client's record, and naming that client's account here would hand it over (POST-A-353).
    db = _db()
    if db and bank_account_id:
        bank_account_is_the_clients(db, current_user["firm_id"], client_id, bank_account_id)
    # Bounded read: at most _MAX_UPLOAD_BYTES + 1 bytes ever reach memory. It
    # used to read the whole body and then compare its length (SECURITY-PRIVACY-20).
    content = read_limited(file, _MAX_UPLOAD_BYTES, message="File too large (max 10 MB).")
    if not content:
        raise HTTPException(status_code=400, detail="Uploaded file is empty.")
    try:
        info = inspect_statement(file.filename or "", content, pdf_password=pdf_password)
    except StatementParseError as e:
        raise _statement_refusal(e) from e

    saved = (column_mappings.find_mapping(db, current_user["firm_id"], bank_account_id,
                                          info["header_fingerprint"])
             if db and bank_account_id else None)
    info["saved_mapping"] = saved.get("mapping") if saved else None
    info["saved_mapping_id"] = saved.get("id") if saved else None
    # "account" | "firm" | None — see bank_column_mapping_service.find_mapping.
    info["saved_mapping_scope"] = saved.get("match_scope") if saved else None
    return api_response(True, info)


@router.post("/statements/preview")
def preview_statement_with_mapping(
    file: UploadFile = File(...),
    client_id: str = Form(...),
    column_mapping: str = Form(...),
    pdf_password: Annotated[Optional[str], Form()] = None,      # accounting-23 — see upload_statement
    current_user: dict = Depends(rbac("banking", "write")),
):
    """Parse with the CA's mapping and show what it produces — WITHOUT importing.

    This is the safety net that replaces the column-label check an explicit
    mapping deliberately skips. Two things are returned and both matter: the
    parsed rows, so a human can see that the dates are dates and the money is
    the right way round; and `balance_check`, which tests the parse against the
    bank's OWN running balance. A mapping with debit and credit swapped parses
    perfectly and inverts the client's entire cash position — no label check
    would catch that, and the balance arithmetic catches it on the first row.
    """
    assert_client_access(current_user, client_id)
    # Bounded read: at most _MAX_UPLOAD_BYTES + 1 bytes ever reach memory. It
    # used to read the whole body and then compare its length (SECURITY-PRIVACY-20).
    content = read_limited(file, _MAX_UPLOAD_BYTES, message="File too large (max 10 MB).")
    if not content:
        raise HTTPException(status_code=400, detail="Uploaded file is empty.")
    try:
        mapping = json.loads(column_mapping)
    except (TypeError, ValueError) as _cause:
        raise HTTPException(status_code=422,
                            detail="column_mapping must be a JSON object of column positions.") from _cause
    try:
        info = inspect_statement(file.filename or "", content, pdf_password=pdf_password)
        validate_mapping(mapping, len(info["headers"]))
        parsed = parse_statement_detailed(file.filename or "", content, mapping,
                                          pdf_password=pdf_password)
        txns = parsed.transactions
    except StatementParseError as e:
        raise _statement_refusal(e) from e

    return api_response(True, {
        "headers": info["headers"],
        "total_rows": info["total_rows"],
        "parsed_count": len(txns),
        # A row the mapping cannot read is skipped by _rows_to_txns, quietly and
        # for good reasons (totals lines, sub-headers). Reporting the gap turns
        # "quietly" into a number a CA can judge: 3 of 200 is a footer, 180 of
        # 200 is a wrong date column.
        "skipped_count": max(0, info["total_rows"] - len(txns)),
        # ...and the skipped rows that are NOT a footer: a row with a description and a figure whose date or amount could
        # not be read. Named, with the cell as printed, so the CA can correct the file or the mapping before importing
        # (POST-A-551).
        **_unread_as_answered(parsed.unread_rows),
        "rows": [{
            "transaction_date": t.transaction_date,
            "description": t.description,
            "reference_no": t.reference_no,
            "debit_paise": t.debit_paise,
            "credit_paise": t.credit_paise,
            "balance_paise": t.balance_paise,
        } for t in txns[:20]],
        "balance_check": balance_agreement(txns),
        # What the bank printed about itself, when it printed anything. The
        # preview is where a CA judges a mapping before importing under it, and
        # a mapping whose parse does not sum to the statement's own totals is
        # wrong however plausible the twenty rows above look.
        "totals_check": totals_agreement(txns, parsed.printed_totals),
    })


@router.get("/statements/column-mappings")
def list_column_mappings(
    client_id: Optional[str] = Query(None),
    bank_account_id: Optional[str] = Query(None),
    limit: int = Query(100, ge=1, le=MAX_LIST_LIMIT),
    current_user: dict = Depends(rbac("banking", "read")),
):
    """Saved column mappings, so a CA can see and correct what a bank taught us: a window of the newest, and whether older exist.

    `has_more` is the read's (one row more than the window is asked for) and not what is left after the caller's client scope
    removed rows; a failed read is an error, never an empty list."""
    if client_id:
        assert_client_access(current_user, client_id)
    db = _db()
    rows = column_mappings.list_mappings(db, current_user["firm_id"],
                                         client_id=client_id,
                                         bank_account_id=bank_account_id,
                                         limit=limit,
                                         allowed_client_ids=effective_client_ids(current_user))
    window, has_more = split(rows, limit)
    mappings = _scope_rows(current_user, client_id, window)
    return api_response(True, {
        "mappings": mappings,
        "returned": len(mappings),
        "has_more": has_more,
        "limit": limit,
        "max_limit": MAX_LIST_LIMIT,
    })


@router.delete("/statements/column-mappings/{mapping_id}")
@audited("bank_statement_column_mapping", "delete")
def delete_column_mapping(
    mapping_id: str = Path(...),
    current_user: dict = Depends(rbac("banking", "write")),
):
    """Forget a mapping. The next upload of that layout asks again.

    Scoped like every other row-addressed banking endpoint: resolve the row
    inside the firm, check the caller may reach its client, and 404 for both
    'no such row' and 'not your client' so the status cannot be used to probe
    which ids exist.
    """
    db = _db()
    if not db:
        return api_response(True, {"deleted": True})
    rows = (privileged_for(db).table("bank_statement_column_mappings").select("id, client_id")
            .eq("firm_id", current_user["firm_id"]).eq("id", mapping_id)
            .limit(1).execute().data) or []
    if not rows:
        raise HTTPException(status_code=404, detail="Column mapping not found.")
    assert_client_access(current_user, rows[0].get("client_id"), detail="Column mapping not found.")
    ok = column_mappings.delete_mapping(db, current_user["firm_id"], mapping_id)
    return api_response(True, {"deleted": ok})



@router.get("/statements")
def list_statements(
    client_id: Optional[str] = Query(None),
    current_user: dict = Depends(rbac("banking", "read")),
):
    db = _db()
    if not db:
        return api_response(True, [])
    rows = banking_service.list_statements(db, current_user["firm_id"], client_id,
                                           allowed_client_ids=effective_client_ids(current_user))
    return api_response(True, _scope_rows(current_user, client_id, rows))


@router.delete("/statements/{statement_id}")
def delete_statement(
    statement_id: str = Path(...),
    current_user: dict = Depends(rbac("banking", "write")),
):
    """Undo a mis-imported statement (BANK-06).

    The wrong file, the wrong client, the wrong month. Until this there was no
    way back: the only DELETE in this router was for a saved column mapping, so
    a statement imported by mistake stayed in the register for ever, and its
    lines kept surfacing in the match queue.

    WHY THIS IS A HARD DELETE AND NOT A SOFT ONE
        The whole point is to import the RIGHT file afterwards, and the import
        dedupes on a unique (client_id, import_hash) — see
        banking_service._existing_hashes. Rows left behind under a deleted_at
        would silently skip every line of the re-import, which is the failure
        this endpoint exists to end. So the statement and its lines go, and the
        audit_log keeps the whole of both.

    WHY ONLY AN UNTOUCHED STATEMENT
        A statement is the VOUCHER for every receipt and payment posted off it
        — Companies Act s. 128(5) reaches it expressly, which is why
        services/bank_erasure.py refuses to delete a bank account that has one.
        A statement nothing has been posted, matched, ignored or reconciled
        from is not yet the voucher for any entry: it is an import. That is the
        line, and it is drawn on the LINES rather than on the file.
    """
    db = _db()
    if not db:
        return api_response(True, {"statement_id": statement_id, "deleted": True})

    # Row-addressed with no client_id in the request, so the mount guard never
    # fires — the same helper every other row-addressed endpoint here uses.
    _assert_statement_scope(db, current_user, statement_id)
    statement = (privileged_for(db).table("bank_statements").select("*")
                 .eq("firm_id", current_user["firm_id"]).eq("id", statement_id)
                 .limit(1).execute().data)[0]

    # EVERY line, in keyset pages: this read is the only thing that decides whether the statement can still go, and PostgREST cuts a
    # response at about a thousand rows without saying so, so a posted line past the thousandth was not seen and the statement and
    # all its lines, the posted one included, were deleted.
    txns = fetch_all(lambda: (privileged_for(db).table("bank_transactions").select("*")
                              .eq("firm_id", current_user["firm_id"]).eq("statement_id", statement_id)),
                     key="id", label="statement lines")

    posted = [t for t in txns if t.get("match_status") == "posted" or t.get("posted_journal_id")]
    decided = [t for t in txns if t.get("match_status") in ("matched", "ignored")]
    reconciled = [t for t in txns if t.get("reconciliation_id")]

    if posted or decided or reconciled:
        parts = []
        if posted:
            parts.append(f"{len(posted)} already posted to the ledger")
        if reconciled:
            parts.append(f"{len(reconciled)} in a completed reconciliation")
        if decided:
            parts.append(f"{len(decided)} matched or ignored")
        raise HTTPException(
            status_code=422,
            detail=("This statement can no longer be removed as a mis-import: "
                    + ", ".join(parts) + ". A statement lines have been posted "
                    "off is the voucher for those entries (Companies Act "
                    "s. 128(5)) — reverse the journals and unmatch the lines "
                    "first, or leave it and import the right file alongside it."))

    # The WHOLE statement and every line, before either goes — the log is what
    # is immutable, not the row (migrations 275/276's rule for a journal).
    log_event(
        current_user["firm_id"], "bank_statement", statement_id, "delete",
        actor_id=current_user.get("auth_user_id"), actor_email=current_user.get("email"),
        old_data=dict(statement),
        metadata={"transactions": txns, "transaction_count": len(txns)},
    )

    # bank_transactions FK to bank_statements ON DELETE CASCADE (migration 006),
    # so the lines go with the header; deleted explicitly first so a database
    # without the cascade cannot leave them orphaned and still matchable.
    privileged_for(db).table("bank_transactions").delete().eq(
        "firm_id", current_user["firm_id"]).eq("statement_id", statement_id).execute()
    privileged_for(db).table("bank_statements").delete().eq(
        "firm_id", current_user["firm_id"]).eq("id", statement_id).execute()

    return api_response(True, {
        "statement_id": statement_id,
        "deleted": True,
        "transactions_removed": len(txns),
    })


# ─── Transactions ─────────────────────────────────────────────────────────────

@router.get("/transactions")
def list_transactions(
    statement_id: Optional[str] = Query(None),
    client_id: Optional[str] = Query(None),
    match_status: Optional[str] = Query(None),
    date_from: Optional[str] = Query(None),
    date_to: Optional[str] = Query(None),
    min_amount_paise: Optional[int] = Query(None),
    max_amount_paise: Optional[int] = Query(None),
    current_user: dict = Depends(rbac("banking", "read")),
):
    """List bank transactions with date / amount / account filters (B.1, Part E)."""
    # The caller's access to a named client is asked before the days are judged (POST-A-380); `_scope_rows` asks it again of the rows read.
    if client_id:
        assert_client_access(current_user, client_id)
    date_from = query_day(date_from, "date_from")
    date_to = query_day(date_to, "date_to")
    db = _db()
    if not db:
        return api_response(True, [])
    rows = banking_service.list_transactions(
        db, current_user["firm_id"], statement_id=statement_id,
        client_id=client_id, match_status=match_status,
        date_from=date_from, date_to=date_to,
        min_amount_paise=min_amount_paise, max_amount_paise=max_amount_paise,
        allowed_client_ids=effective_client_ids(current_user),
    )
    return api_response(True, _scope_rows(current_user, client_id, rows))


@router.get("/worth-a-look")
def worth_a_look(
    client_id: str = Query(..., description="The client whose bank is being reviewed."),
    from_date: str = Query(..., description="Period start, YYYY-MM-DD. REQUIRED."),
    to_date: str = Query(..., description="Period end, YYYY-MM-DD. REQUIRED."),
    bank_account_id: Optional[str] = Query(None),
    current_user: dict = Depends(rbac("banking", "read")),
):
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
    if not db:
        # Mock mode has no statements to review. An empty `flagged` with no gap
        # would read as "reviewed and clean", which is a stronger claim than
        # mock mode can make — the `probe_near_duplicates` bargain.
        return api_response(True, {
            "from_date": from_date, "to_date": to_date,
            "bank_account_id": bank_account_id, "reviewed_count": 0,
            "flagged": [], "gaps": [{"code": "not_checked",
                                     "message": "No bank data is available here."}],
            "policy": {}})
    try:
        from services import bank_exception_service
        return api_response(True, bank_exception_service.review_list(
            db, current_user["firm_id"], client_id,
            from_date=from_date, to_date=to_date, bank_account_id=bank_account_id))
    except HTTPException:
        raise
    except Exception as e:
        _logger.error("worth_a_look: %s", e)
        capture_soft_failure(e, operation="bank_worth_a_look")
        raise HTTPException(status_code=500, detail="Unable to build the review list.") from e


# ─── Bank register (Tier 1.1) ────────────────────────────────────────────────
# Declared before /transactions/{txn_id} — FastAPI matches in declaration order,
# and a parameterised route above this would swallow the static path.

@router.get("/register")
def bank_register(
    bank_account_id: str = Query(..., description="The bank account to show the register for"),
    client_id: Optional[str] = Query(None),
    date_from: Optional[str] = Query(None),
    date_to: Optional[str] = Query(None),
    status: str = Query("all", pattern="^(all|uncleared|pending|reconciled|unposted)$"),
    q: Optional[str] = Query(None, description="Search narration, reference or category"),
    sort: str = Query("date", pattern="^(date|amount|description|balance|cleared)$"),
    desc: bool = Query(False),
    limit: int = Query(200, ge=1, le=1000),
    offset: int = Query(0, ge=0),
    current_user: dict = Depends(rbac("banking", "read")),
):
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
    if not db:
        return api_response(True, {
            "account": None, "lines": [], "summary": {}, "divergence": None,
            "view_opening_balance_paise": 0, "filtered_count": 0, "total_count": 0,
            "limit": limit, "offset": offset, "sort": sort, "desc": desc,
        })
    # The account is the thing asked for, and `client_id` is optional, so the account's OWN client is what is checked. Until the
    # API read with the privileged client the assignment policy on the bank tables answered an unassigned caller with a 404 here;
    # naming an account of someone else's client and naming no client of one's own must not read it now.
    _assert_row_scope(db, current_user, "bank_accounts", bank_account_id, "Bank account")
    date_from = query_day(date_from, "date_from")
    date_to = query_day(date_to, "date_to")
    return api_response(True, bank_register_service.register(
        db, current_user["firm_id"], bank_account_id, client_id=client_id,
        date_from=date_from, date_to=date_to, status=status, q=q,
        sort=sort, desc=desc, limit=limit, offset=offset,
    ))


# ─── Matching & Categorization (B.2) ──────────────────────────────────────────
@router.get("/transactions/{txn_id}/suggestions")
def transaction_suggestions(
    txn_id: str,
    current_user: dict = Depends(rbac("banking", "read")),
):
    """Ranked match suggestions with confidence (B.2.1). Suggestions only — no posting."""
    db = _db()
    if not db:
        return api_response(True, {"transaction_id": txn_id, "suggestions": []})
    _assert_txn_scope(db, current_user, txn_id)
    return api_response(True, bank_matching_service.suggestions(db, current_user["firm_id"], txn_id))


@router.get("/transactions/{txn_id}/candidate-search")
def transaction_candidate_search(
    txn_id: str,
    q: Optional[str] = Query(None, max_length=120),
    date_from: Optional[str] = Query(None),
    date_to: Optional[str] = Query(None),
    min_amount_paise: Optional[int] = Query(None, ge=0),
    max_amount_paise: Optional[int] = Query(None, ge=0),
    entity_type: Optional[str] = Query(None, max_length=40),
    party_id: Optional[str] = Query(None, max_length=64),
    limit: int = Query(25, ge=1, le=100),
    offset: int = Query(0, ge=0),
    current_user: dict = Depends(rbac("banking", "read")),
):
    """Find other matches (B.1.6) — the candidate list with the amount band lifted.

    /suggestions ranks the best five WITHIN a band; this searches everything the
    direction permits, so a CA who knows the invoice number can reach it. Read
    only — choosing a result still goes through /match.

    """
    db = _db()
    if not db:
        return api_response(True, {"transaction_id": txn_id, "results": [], "total": 0})
    _assert_txn_scope(db, current_user, txn_id)
    date_from = query_day(date_from, "date_from")
    date_to = query_day(date_to, "date_to")
    return api_response(True, bank_candidate_search_service.search(
        db, current_user["firm_id"], txn_id,
        q=q, date_from=date_from, date_to=date_to,
        min_amount_paise=min_amount_paise, max_amount_paise=max_amount_paise,
        entity_type=entity_type, party_id=party_id, limit=limit, offset=offset))


@router.post("/transactions/{txn_id}/categorize")
def categorize_transaction(
    txn_id: str,
    data: CategorizeIn,
    current_user: dict = Depends(rbac("banking", "write")),
):
    """Set a controlled category (B.2.2). No free-form categories."""
    db = _db()
    if not db:
        return api_response(True, {"id": txn_id, "category": data.category})
    _assert_txn_scope(db, current_user, txn_id)
    return api_response(True, bank_matching_service.categorize(
        db, current_user["firm_id"], txn_id, data.category))


@router.post("/transactions/{txn_id}/match")
def match_transaction(
    txn_id: str,
    data: MatchIn,
    current_user: dict = Depends(rbac("banking", "write")),
):
    """Accept a suggestion / manually link a transaction to an entity (B.2.5).
    Linkage only — does NOT post a journal (that is Phase B.3)."""
    db = _db()
    if not db:
        return api_response(True, {"id": txn_id, "match_status": "matched"})
    _assert_txn_scope(db, current_user, txn_id)
    return api_response(True, bank_matching_service.match(
        db, current_user["firm_id"], txn_id, data.matched_entity_type,
        data.matched_entity_id, category=data.category,
        actor_id=current_user.get("id"), actor_auth_id=current_user.get("auth_user_id")))


@router.post("/transactions/{txn_id}/unmatch")
def unmatch_transaction(
    txn_id: str,
    current_user: dict = Depends(rbac("banking", "write")),
):
    """Reject a suggestion / clear a manual match (B.2.5).

    NOT the way to undo a POSTED transaction — bank_matching_service.unmatch
    refuses one, deliberately. Use /undo, which reverses the journal and
    un-settles the document as well. The screen's Undo button pointed here for
    a long time and 409'd on every click.
    """
    db = _db()
    if not db:
        # Was `return api_response(True, ...)`: a mock-mode success that touched
        # nothing. It made the whole suite pass over an Undo button that could
        # never work in production, which is exactly the failure a mock is
        # supposed to surface. It now runs the real service against the
        # in-memory source like every other endpoint here.
        return api_response(True, {"id": txn_id, "match_status": "unmatched",
                                   "note": "mock mode — no database"})
    _assert_txn_scope(db, current_user, txn_id)
    return api_response(True, bank_matching_service.unmatch(db, current_user["firm_id"], txn_id))


@router.post("/transactions/{txn_id}/undo")
def undo_transaction(
    txn_id: str,
    current_user: dict = Depends(rbac("banking", "write")),
):
    """Put a posted transaction back in the queue.

    Reverses its journal (append-only — the original entry is never touched),
    gives the settled invoice or bill back what this line paid off, and takes
    back any credit an overpayment granted. The row returns to `matched` when a
    document is still linked, because undoing the POSTING is not undoing the
    CA's identification of which invoice it was.
    """
    db = _db()
    if not db:
        raise HTTPException(status_code=503,
                            detail="Undo needs the database — it reverses a journal.")
    _assert_txn_scope(db, current_user, txn_id)
    return api_response(True, bank_posting_service.undo(
        db, current_user["firm_id"], txn_id,
        actor_id=current_user.get("id"), actor_auth_id=current_user.get("auth_user_id")))


@router.post("/transactions/{txn_id}/match-multi")
def match_transaction_multi(
    txn_id: str,
    data: BankMatchMultiIn,
    current_user: dict = Depends(rbac("banking", "write")),
):
    """Multi-invoice bank allocation: match ONE bank transaction to MULTIPLE
    sales invoices (a credit transaction) or purchase bills (a debit
    transaction) in a single settlement. Unlike /match (linkage only, posts
    nothing), this immediately creates the settling receipt/purchase_payment
    and posts its journal — the CA's submission of the allocation split IS the
    explicit confirmation, mirroring how recording a receipt/payment from the
    Sales/Purchases pages is itself a single-step action."""
    db = _db()
    if not db:
        return api_response(True, {"id": txn_id, "match_status": "posted"})
    _assert_txn_scope(db, current_user, txn_id)
    result = bank_posting_service.match_and_settle_multi(
        db, current_user["firm_id"], txn_id, data.entity_type,
        [a.model_dump() for a in data.allocations],
        reference_no=data.reference_no, notes=data.notes, tds_paise=data.tds_paise,
        currency=data.currency, exchange_rate=data.exchange_rate,
        actor=current_user,
    )
    return api_response(True, result)


@router.get("/transactions/{txn_id}/entries-that-moved-it")
def tie_candidates(
    txn_id: str,
    current_user: dict = Depends(rbac("banking", "read")),
):
    """The ledger entries already in the books that this bank line could be (POST-A-660): a salary payment, an asset paid for,
    a journal. Each moved this bank account by exactly the line's amount, in its direction, within a week, and is no other
    line's. Writes nothing."""
    db = _db()
    if not db:
        return api_response(True, {"transaction_id": txn_id, "entries": [], "has_more": False})
    _assert_txn_scope(db, current_user, txn_id)
    from services import bank_tie_service
    return api_response(True, bank_tie_service.candidates(db, current_user["firm_id"], txn_id))


@router.post("/transactions/{txn_id}/tie")
def tie_transaction(
    txn_id: str,
    data: BankTieIn,
    current_user: dict = Depends(rbac("banking", "write")),
):
    """Tie this bank line to the ledger entry that already moved the bank for it (POST-A-660). Posts NO journal: the line is
    marked in the books against the entry that is there, so the bank can be reconciled without booking the money twice. Undo
    unties it and reverses nothing."""
    db = _db()
    if not db:
        return api_response(True, {"id": txn_id, "match_status": "posted", "tied": True})
    _assert_txn_scope(db, current_user, txn_id)
    from services import bank_tie_service
    return api_response(True, bank_tie_service.tie(db, current_user["firm_id"], txn_id, data.journal_entry_id, current_user))


@router.patch("/transactions/{txn_id}")
def set_transaction_account(
    txn_id: str,
    data: TransactionAccountIn,
    current_user: dict = Depends(rbac("banking", "write")),
):
    """Map a transaction to a GL account (status → matched). Does not post.

    With `derive_category`, the category is derived from that account rather
    than asked for separately — the ledger-first path the Categorize screen
    uses. See domain/banking/account_category for what is derived and, more
    importantly, for the guarantee that the counter leg still posts to exactly
    the account chosen.
    """
    db = _db()
    if not db:
        return api_response(True, {"id": txn_id, "match_status": "matched", "account_id": data.account_id})
    _assert_txn_scope(db, current_user, txn_id)
    return api_response(True, banking_service.set_account(
        db, current_user["firm_id"], txn_id, data.account_id,
        derive_category=data.derive_category))


@router.post("/transactions/{txn_id}/ignore")
def ignore_transaction(
    txn_id: str,
    current_user: dict = Depends(rbac("banking", "write")),
):
    db = _db()
    if not db:
        return api_response(True, {"id": txn_id, "match_status": "ignored"})
    _assert_txn_scope(db, current_user, txn_id)
    return api_response(True, banking_service.ignore(db, current_user["firm_id"], txn_id))


@router.post("/transactions/{txn_id}/unignore")
def unignore_transaction(
    txn_id: str,
    current_user: dict = Depends(rbac("banking", "write")),
):
    """Undo an ignore — the transaction returns to the work queue."""
    db = _db()
    if not db:
        return api_response(True, {"id": txn_id, "match_status": "unmatched"})
    _assert_txn_scope(db, current_user, txn_id)
    return api_response(True, banking_service.unignore(db, current_user["firm_id"], txn_id))


# ─── Posting Engine (B.3) ─────────────────────────────────────────────────────
@router.post("/transactions/batch-exclude")
def batch_exclude(
    data: BankBatchIn,
    current_user: dict = Depends(rbac("banking", "write")),
):
    """Exclude several transactions at once (Tier 1.7). Per-row outcomes.
    A posted transaction cannot be excluded — hiding a line that is on the books
    is the opposite of what exclusion means."""
    db = _db()
    if not db:
        return api_response(True, {"results": [], "applied": 0, "skipped": 0,
                                   "failed": 0, "total": 0})
    _assert_txn_batch_scope(db, current_user, data.transaction_ids)
    return api_response(True, bank_batch_service.set_excluded(
        db, current_user["firm_id"], data.transaction_ids, True,
        actor_id=current_user.get("auth_user_id")))


@router.post("/transactions/batch-include")
def batch_include(
    data: BankBatchIn,
    current_user: dict = Depends(rbac("banking", "write")),
):
    """Bring several excluded transactions back into the queue (Tier 1.7)."""
    db = _db()
    if not db:
        return api_response(True, {"results": [], "applied": 0, "skipped": 0,
                                   "failed": 0, "total": 0})
    _assert_txn_batch_scope(db, current_user, data.transaction_ids)
    return api_response(True, bank_batch_service.set_excluded(
        db, current_user["firm_id"], data.transaction_ids, False,
        actor_id=current_user.get("auth_user_id")))


@router.get("/transactions/{txn_id}/attachments")
def list_transaction_attachments(
    txn_id: str,
    current_user: dict = Depends(rbac("banking", "read")),
):
    """Supporting documents on a bank transaction (Tier 1.8)."""
    db = _db()
    if not db:
        return api_response(True, {"transaction_id": txn_id, "attachments": []})
    _assert_txn_scope(db, current_user, txn_id)
    return api_response(True, bank_batch_service.list_attachments(
        db, current_user["firm_id"], txn_id))


@router.post("/transactions/{txn_id}/attachments")
def add_transaction_attachment(
    txn_id: str,
    data: BankAttachmentIn,
    current_user: dict = Depends(rbac("banking", "write")),
):
    """Attach a receipt, invoice or cheque image to a bank line (Tier 1.8).

    Either a pasted link, which must be http or https — a javascript: or data:
    URL stored here and rendered as a link is stored XSS, so the scheme
    vocabulary is closed rather than sanitised — or a file already uploaded to
    the firm's document store, by its document id. An uploaded document is
    NEVER stored as a url: the store's link is signed and expires within the
    hour, so a fresh one is minted when someone opens it.
    """
    db = _db()
    if not db:
        return api_response(True, {"transaction_id": txn_id, "attachments": []})
    _assert_txn_scope(db, current_user, txn_id)
    return api_response(True, bank_batch_service.add_attachment(
        db, current_user["firm_id"], txn_id, data.name, data.url, data.document_id,
        actor_id=current_user.get("auth_user_id")))


# POST rather than DELETE: the URL to remove is a body, and DELETE-with-a-body
# is unevenly supported by proxies and clients. A distinct path says the same
# thing without relying on that.
@router.post("/transactions/{txn_id}/attachments/remove")
def remove_transaction_attachment(
    txn_id: str,
    data: BankAttachmentRemoveIn,
    current_user: dict = Depends(rbac("banking", "write")),
):
    """Detach a document. Removing one already gone is not an error — the list
    ends up in the state the caller asked for."""
    db = _db()
    if not db:
        return api_response(True, {"transaction_id": txn_id, "attachments": []})
    _assert_txn_scope(db, current_user, txn_id)
    return api_response(True, bank_batch_service.remove_attachment(
        db, current_user["firm_id"], txn_id, data.url, data.document_id,
        actor_id=current_user.get("auth_user_id")))
@router.post("/transactions/{txn_id}/transfer-pair")
def pair_transfer(
    txn_id: str,
    data: BankTransferPairIn,
    current_user: dict = Depends(rbac("banking", "write")),
):
    """Confirm that two bank lines are one transfer (Tier 1.5).

    `txn_id` is the PRIMARY side — the outflow, which will carry the journal.
    The counterpart is recorded as part of the same movement and never produces
    a journal of its own.
    """
    db = _db()
    if not db:
        return api_response(True, {"transaction_id": txn_id, "is_paired": True})
    _assert_txn_scope(db, current_user, txn_id)
    # BOTH sides are the caller's to touch: the function below checks the firm and that the two belong to one
    # client, and is executable by the service role only, so the caller's own reach is asked here.
    _assert_txn_scope(db, current_user, data.counterpart_id)
    return api_response(True, bank_transfer_service.pair(
        db, current_user["firm_id"], txn_id, data.counterpart_id,
        actor_id=current_user.get("id"), actor_auth_id=current_user.get("auth_user_id"), rpc_db=_service_db() or db))


@router.delete("/transactions/{txn_id}/transfer-pair")
def unpair_transfer(
    txn_id: str,
    current_user: dict = Depends(rbac("banking", "write")),
):
    """Undo a transfer pairing. Refused once the transfer has been posted —
    reverse the journal first. Idempotent when nothing is paired."""
    db = _db()
    if not db:
        return api_response(True, {"transaction_id": txn_id, "is_paired": False})
    _assert_txn_scope(db, current_user, txn_id)
    return api_response(True, bank_transfer_service.unpair(
        db, current_user["firm_id"], txn_id,
        actor_auth_id=current_user.get("auth_user_id"), rpc_db=_service_db() or db))


@router.put("/transactions/{txn_id}/payee")
def set_transaction_payee(
    txn_id: str,
    data: BankPayeeIn,
    current_user: dict = Depends(rbac("banking", "write")),
):
    """Name who the money went to or came from (Tier 1.3).

    Optionally links a customer or vendor, which makes the Tier 1.4 history
    lookup exact rather than name-based. Sending an empty name clears the payee
    and any link together.
    """
    db = _db()
    if not db:
        return api_response(True, {"id": txn_id, **data.model_dump()})
    _assert_txn_scope(db, current_user, txn_id)
    return api_response(True, bank_payee_service.set_payee(
        db, current_user["firm_id"], txn_id,
        payee_name=data.payee_name, payee_type=data.payee_type, payee_id=data.payee_id,
        actor_id=current_user.get("auth_user_id"),
    ))


@router.post("/accounts/{bank_account_id}/foreign-entries/preview")
def preview_foreign_entry(
    bank_account_id: str,
    data: ForeignBankEntryIn,
    current_user: dict = Depends(rbac("banking", "read")),
):
    """What recording this transaction on a foreign-currency account would post (POST-A-617). Writes nothing."""
    db = _db()
    if not db:
        raise HTTPException(status_code=503, detail="A foreign-currency entry needs the database, which holds the currency and its rates.")
    _assert_bank_account_scope(db, current_user, bank_account_id)
    return api_response(True, foreign_bank_entry_service.preview(db, current_user["firm_id"], bank_account_id, data.model_dump()))


@router.post("/accounts/{bank_account_id}/foreign-entries")
def record_foreign_entry(
    bank_account_id: str,
    data: ForeignBankEntryIn,
    current_user: dict = Depends(rbac("banking", "write")),
):
    """Record one transaction on a foreign-currency account at the day's rate, with the exchange difference where rupees moved on the other
    side (POST-A-617; AS 11, paragraphs 9 and 13)."""
    db = _db()
    if not db:
        raise HTTPException(status_code=503, detail="A foreign-currency entry needs the database, which holds the currency and its rates.")
    _assert_bank_account_scope(db, current_user, bank_account_id)
    result = foreign_bank_entry_service.record(db, current_user["firm_id"], bank_account_id, data.model_dump(), actor=current_user)
    log_event(current_user.get("firm_id", ""), "journal_entry", result["journal_entry_id"], "create",
              actor_id=current_user.get("auth_user_id"), actor_email=current_user.get("email"), new_data=result,
              metadata={"source": "foreign_bank_entry", "bank_account_id": bank_account_id})
    return api_response(True, result)


@router.get("/transactions/{txn_id}/returned-cheque-candidates", dependencies=[Depends(rbac("accounting", "read"))])
def returned_cheque_candidates(
    txn_id: str,
    current_user: dict = Depends(rbac("banking", "read")),
):
    """The cheques this statement line could be the return of (POST-B-234). It names receipts, payments and their parties, so it asks
    accounting beside banking."""
    db = _db()
    if not db:
        return api_response(True, {"transaction_id": txn_id, "cheques": []})
    _assert_txn_scope(db, current_user, txn_id)
    return api_response(True, cheque_return_service.candidates(db, current_user["firm_id"], txn_id))


@router.post("/transactions/{txn_id}/returned-cheque", dependencies=[Depends(rbac("accounting", "approve"))])
def record_returned_cheque(
    txn_id: str,
    data: ReturnedChequeIn,
    current_user: dict = Depends(rbac("banking", "write")),
):
    """This line is the bank returning a cheque (POST-B-234): undo the receipt or payment on the line's day and tie the line to the entry
    that undid it. It reverses a settlement, so it asks what a reversal asks, and it codes a bank line, so it asks that too."""
    db = _db()
    if not db:
        raise HTTPException(status_code=503, detail="Recording a returned cheque needs the database: it reverses an entry.")
    _assert_txn_scope(db, current_user, txn_id)
    result = cheque_return_service.return_from_line(
        db, current_user["firm_id"], txn_id, kind=data.kind, document_id=data.document_id, reason=data.reason, actor=current_user)
    log_event(
        current_user.get("firm_id", ""), {"receipt": "receipt", "payment": "purchase_payment"}.get(data.kind, "bank_transaction"),
        data.document_id, "cheque_returned", actor_id=current_user.get("auth_user_id"), actor_email=current_user.get("email"),
        new_data=result)
    return api_response(True, result)


@router.put("/transactions/{txn_id}/memo")
def set_transaction_memo(
    txn_id: str,
    data: BankMemoIn,
    current_user: dict = Depends(rbac("banking", "write")),
):
    """Keep the CA's own words beside the bank's, and say whether the voucher takes them (POST-B-229). Allowed on a line already in the
    books, where it changes the note and never the voucher."""
    db = _db()
    if not db:
        return api_response(True, {"id": txn_id, "memo": data.memo, "memo_is_narration": data.use_as_narration, "note": None})
    _assert_txn_scope(db, current_user, txn_id)
    return api_response(True, bank_memo_service.set_memo(
        db, current_user["firm_id"], txn_id, memo=data.memo, use_as_narration=data.use_as_narration, actor=current_user))


@router.put("/transactions/{txn_id}/cost-centre", responses=answers(BankLineCostCentre))
def set_bank_transaction_cost_centre(
    txn_id: str,
    data: BankCostCentreIn,
    current_user: dict = Depends(rbac("banking", "write")),
):
    """Say which cost centre the other side of a bank line belongs to, before the line is passed (POST-A-965)."""
    db = _db()
    if not db:
        return api_response(True, {"id": txn_id, "cost_centre_id": data.cost_centre_id})
    _assert_txn_scope(db, current_user, txn_id)
    return api_response(True, bank_cost_centre_service.set_line_cost_centre(db, current_user["firm_id"], txn_id, data.cost_centre_id, actor=current_user))


@router.get("/transactions/{txn_id}/splits")
def get_transaction_splits(
    txn_id: str,
    current_user: dict = Depends(rbac("banking", "read")),
):
    """A transaction's split allocation, plus what is still unallocated (Tier 1.2)."""
    db = _db()
    if not db:
        return api_response(True, {"transaction_id": txn_id, "splits": [], "is_split": False})
    _assert_txn_scope(db, current_user, txn_id)
    return api_response(True, bank_split_service.get(db, current_user["firm_id"], txn_id))


@router.put("/transactions/{txn_id}/splits")
def replace_transaction_splits(
    txn_id: str,
    data: BankSplitsIn,
    current_user: dict = Depends(rbac("banking", "write")),
):
    """Allocate one bank line across several GL accounts (Tier 1.2).

    The splits must sum EXACTLY to what the bank moved — there is no rounding
    plug and no auto-balancing. An empty list clears the split and returns the
    transaction to an ordinary single-account posting.

    Refused once a journal exists: that journal is immutable (migration 251), so
    editing the splits under it would leave the ledger and its explanation
    disagreeing. Reverse the journal first.
    """
    db = _db()
    if not db:
        return api_response(True, {"transaction_id": txn_id,
                                   "splits": [s.model_dump() for s in data.splits]})
    _assert_txn_scope(db, current_user, txn_id)
    return api_response(True, bank_split_service.replace(
        db, current_user["firm_id"], txn_id,
        [s.model_dump() for s in data.splits],
        actor_id=current_user.get("auth_user_id"),
    ))


@router.post("/transactions/{txn_id}/posting-preview")
def posting_preview(
    txn_id: str,
    data: PostBankTxnIn,
    current_user: dict = Depends(rbac("banking", "read")),
):
    """Proposed balanced journal + settlement effect — NO writes (review drawer)."""
    db = _db()
    if not db:
        return api_response(True, {"transaction_id": txn_id, "lines": []})
    _assert_txn_scope(db, current_user, txn_id)
    return api_response(True, bank_posting_service.preview(
        db, current_user["firm_id"], txn_id, bank_account_id=data.bank_account_id,
        account_id=data.account_id, to_bank_account_id=data.to_bank_account_id,
        gst_rate_bps=data.gst_rate_bps, is_interstate=data.is_interstate, gst_facts=_gst_facts(data)))


@router.get("/gst-facts")
def gst_facts_vocabulary(current_user: dict = Depends(rbac("banking", "read"))):
    """What the posting drawer offers for a bank line that carries GST (POST-A-615): the clauses of CGST Act s.17(5), each in the
    Act's words, and GSTR-3B Table 3.2's three recipients. Served so the drawer holds no copy of either."""
    from domain.gst.bank_charge_gst import BLOCKED_CLAUSES, RECIPIENT_CLASSES
    return api_response(True, {
        "blocked_clauses": [{"key": k, "label": v} for k, v in BLOCKED_CLAUSES.items()],
        "recipient_classes": [{"key": k, "label": v} for k, v in RECIPIENT_CLASSES.items()],
    })


def _gst_facts(data) -> dict:
    """The s.17(5) clause and the Table 3.2 place and recipient a posting names (POST-A-615); the posting service says whether they
    fit the line."""
    return {"blocked_clause": data.gst_credit_blocked_clause, "place_of_supply": data.gst_place_of_supply,
            "recipient_class": data.gst_recipient_class}


@router.post("/transactions/{txn_id}/post")
def post_transaction(
    txn_id: str,
    data: PostBankTxnIn,
    current_user: dict = Depends(rbac("banking", "write")),
):
    """
    Explicitly post a bank transaction to the ledger (B.3.2): category → balanced
    journal (shared engine) → settlement. Idempotent (one journal per transaction).
    Human-initiated only; refuses a locked financial year.

    Supplying gst_rate_bps splits a tax-INCLUSIVE bank charge into its taxable
    value and input GST (CGST Act s.16). The rate and the inter-state flag come
    from this request — a matching rule may prefill them in the drawer, but the
    person clicking Post is the one asserting them.
    CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT
    """
    db = _db()
    if not db:
        return api_response(True, {"id": txn_id, "match_status": "posted", "posted_journal_id": "mock-je"})
    _assert_txn_scope(db, current_user, txn_id)
    return api_response(True, bank_posting_service.post(
        db, current_user["firm_id"], txn_id,
        bank_account_id=data.bank_account_id, account_id=data.account_id,
        to_bank_account_id=data.to_bank_account_id,
        # journal_entries.created_by FKs to public.users.id, not the Supabase
        # auth id — passing auth_user_id here made every bank post fail with
        # journal_entries_created_by_fkey. The auth id goes to audit_log only.
        actor_id=current_user.get("id"),
        actor_auth_id=current_user.get("auth_user_id"),
        gst_rate_bps=data.gst_rate_bps, is_interstate=data.is_interstate, gst_facts=_gst_facts(data),
    ))


# ─── Bank entries (migration 322, docs/architecture/09-bank-entries.md) ──────
# A statement line becomes a voucher; the draft is on the row; the CA passes
# ready drafts in bulk and answers the rest. These read stored columns — the
# pools are read by redraft, in chunks, and by the detail of ONE line.

_ENTRY_STATES = "^(to_do|needs_you|proposed|ready|covered|passed|set_aside|all)$"


@router.get("/entries")
def list_entries(
    client_id: str = Query(...),
    state: str = Query("to_do", pattern=_ENTRY_STATES),
    bank_account_id: Optional[str] = Query(None),
    # 1000, not 200: DataTable's shared "rows per page" control
    # (components/ui/data-table.tsx PAGE_SIZES) offers up to 1000, and this
    # was the one screen capped below that. Picking 1000 in the Entries
    # toolbar sent limit=1000 straight into a 422 "Input should be less than
    # or equal to 200" — a plain validation error, but the screen has no
    # request-level error copy, so it rendered as the same "Something went
    # wrong" card a real 500 does. The other server-paged screen
    # (GET /accounting/ledger) already allows 1000; this endpoint's per-row
    # work (kind_for, narration parsing, one chunked splits query, GST
    # eligibility) is no heavier, so there is no reason for a lower ceiling.
    limit: int = Query(50, ge=1, le=1000),
    offset: int = Query(0, ge=0),
    q: Optional[str] = Query(None, max_length=200),
    # D19. Not a ninth `state`: a flagged line is `passed`, so this is a
    # question ABOUT a passed line rather than a state it can be in, and the
    # service replaces the state filter rather than ANDing with it — see
    # list_entries, where the reason lives.
    tds_pending: bool = Query(False),
    current_user: dict = Depends(rbac("banking", "read")),
):
    """One page of entries in a state, with the total. `to_do` is everything
    still needing anyone (needs_you + proposed + ready)."""
    assert_client_access(current_user, client_id)
    db = _db()
    if not db:
        return api_response(True, {"rows": [], "total": 0, "limit": limit, "offset": offset,
                                   "ledger_order": []})
    rows, total = bank_entry_service.list_entries(
        db, current_user["firm_id"], client_id, state=state, limit=limit, offset=offset,
        q_text=q, bank_account_id=bank_account_id, tds_pending=tds_pending)
    return api_response(True, {
        "rows": rows, "total": total, "limit": limit, "offset": offset,
        "ledger_order": bank_matching_service.ledger_order(db, current_user["firm_id"], client_id),
    })


@router.get("/entries/counts")
def entry_counts(
    client_id: str = Query(...),
    bank_account_id: Optional[str] = Query(None),
    current_user: dict = Depends(rbac("banking", "read")),
):
    """One number per state, plus undrafted (the screen redrafts while it is
    non-zero) and trusted_pending (the screen passes these with a progress
    bar). SQL counts, never a scan."""
    assert_client_access(current_user, client_id)
    db = _db()
    if not db:
        return api_response(True, {s: 0 for s in
                                   ("needs_you", "proposed", "ready", "covered", "passed",
                                    "set_aside", "to_do", "undrafted", "trusted_pending",
                                    "tds_decision_pending")})
    return api_response(True, bank_entry_service.counts(
        db, current_user["firm_id"], client_id, bank_account_id=bank_account_id))


@router.get("/unmatched-count")
def unmatched_count(
    client_id: str = Query(...),
    current_user: dict = Depends(rbac("banking", "read")),
):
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
    if not db:
        return api_response(True, {"unmatched": 0})
    return api_response(True, {"unmatched": bank_entry_service.unmatched_count(
        db, current_user["firm_id"], client_id)})


@router.get("/entries/{txn_id}")
def get_entry(
    txn_id: str,
    current_user: dict = Depends(rbac("banking", "read")),
):
    """The one line the CA opened: the row, live document candidates, the
    payee's history with its evidence, and any transfer counterpart."""
    db = _db()
    if not db:
        return api_response(True, {"id": txn_id, "suggestions": [], "history": None})
    _assert_txn_scope(db, current_user, txn_id)
    return api_response(True, bank_entry_service.get_entry(db, current_user["firm_id"], txn_id))


@router.post("/entries/redraft")
def redraft_entries(
    data: EntriesRedraftIn,
    current_user: dict = Depends(rbac("banking", "write")),
):
    """Propose for one chunk of open lines and say how many remain. Writes
    proposals only — nothing posts, nothing is matched, nothing is paired."""
    assert_client_access(current_user, data.client_id)
    db = _db()
    if not db:
        return api_response(True, {"drafted": 0, "changed": 0, "remaining": 0,
                                   "stale_before": data.stale_before})
    return api_response(True, bank_entry_service.redraft(
        db, current_user["firm_id"], data.client_id, limit=data.limit,
        stale_before=data.stale_before, txn_ids=data.transaction_ids))


@router.post("/entries/pass-ready")
def pass_ready_entries(
    data: EntriesPassReadyIn,
    current_user: dict = Depends(rbac("banking", "write")),
):
    """One chunk of "Pass N ready". Every line comes back with its outcome; a
    refused line carries the refusal on the row and is not retried by the
    next chunk. With only_trusted, each line passes as the person who trusted
    its rule, not as the caller.
    CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT
    """
    assert_client_access(current_user, data.client_id)
    db = _db()
    if not db:
        return api_response(True, {"passed": 0, "failed": 0, "skipped": 0, "remaining": 0,
                                   "results": []})
    passed = bank_entry_service.pass_ready(
        db, current_user["firm_id"], data.client_id, limit=data.limit,
        only_trusted=data.only_trusted, bank_account_id=data.bank_account_id,
        txn_ids=data.transaction_ids,
        batch_gst=None if data.only_trusted else {"rate": data.gst_rate_bps, "interstate": bool(data.is_interstate)},
        actor_id=current_user.get("id"), actor_auth_id=current_user.get("auth_user_id"))
    if passed.get("rules_not_posting"):       # the reason names a colleague's status; the run summary keeps it, a caller gets this
        passed["rules_not_posting"] = [{"rule_id": x["rule_id"], "reason": _why_a_trusted_rule_waits(x.get("code"))}
                                       for x in passed["rules_not_posting"]]
    return api_response(True, passed)


@router.post("/transactions/{txn_id}/pass")
def pass_entry(
    txn_id: str,
    data: Optional[PassEntryIn] = None,
    current_user: dict = Depends(rbac("banking", "write")),
):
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
    if not db:
        return api_response(True, {"transaction_id": txn_id, "status": "passed",
                                   "reason": "mock", "posted_journal_id": "mock-je"})
    _assert_txn_scope(db, current_user, txn_id)
    out = bank_entry_service.pass_entry(
        db, current_user["firm_id"], txn_id,
        actor_id=current_user.get("id"), actor_auth_id=current_user.get("auth_user_id"),
        gst_rate_bps=data.gst_rate_bps if data else None,
        is_interstate=bool(data.is_interstate) if data else False,
        gst_facts=_gst_facts(data) if data else None)
    if out["status"] == "failed":
        # One line, one click: the refusal is the response, not a row in a list.
        raise HTTPException(status_code=422, detail=out["reason"])
    return api_response(True, out)


@router.post("/transactions/{txn_id}/tds-decision/resolve")
def resolve_tds_decision(
    txn_id: str,
    current_user: dict = Depends(rbac("banking", "write")),
):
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
    if not db:
        return api_response(True, {"transaction_id": txn_id, "already_resolved": False,
                                   "tds_decision_resolved_at": None,
                                   "tds_decision_resolved_by": None})
    _assert_txn_scope(db, current_user, txn_id)
    return api_response(True, bank_entry_service.resolve_tds_decision(
        db, current_user["firm_id"], txn_id, current_user.get("id")))


# ─── Reconciliation Engine (B.4) ──────────────────────────────────────────────

@router.post("/reconciliations")
def create_reconciliation(
    data: ReconciliationCreateIn,
    current_user: dict = Depends(rbac("banking", "write")),
):
    """Open a reconciliation session for a bank account + statement period (B.4.1)."""
    assert_client_access(current_user, data.client_id)
    db = _db()
    if not db:
        return api_response(True, {"id": "mock-recon", **data.model_dump()})
    return api_response(True, bank_reconciliation_service.create_session(
        db, current_user["firm_id"], data.client_id, data.bank_account_id,
        data.statement_start_date, data.statement_end_date,
        opening_balance_paise=data.opening_balance_paise,
        closing_balance_paise=data.closing_balance_paise,
        actor_id=current_user.get("auth_user_id")))


@router.get("/reconciliations")
def list_reconciliations(
    client_id: Optional[str] = Query(None),
    bank_account_id: Optional[str] = Query(None),
    current_user: dict = Depends(rbac("banking", "read")),
):
    db = _db()
    if not db:
        return api_response(True, [])
    rows = bank_reconciliation_service.list_sessions(db, current_user["firm_id"], client_id, bank_account_id,
                                                     allowed_client_ids=effective_client_ids(current_user))
    return api_response(True, _scope_rows(current_user, client_id, rows))


# NOTE: must be declared BEFORE /reconciliations/{recon_id} — FastAPI matches in
# declaration order, and the parameterised route would otherwise swallow this
# path and try to look up a session called "opening-suggestion".
@router.get("/reconciliations/opening-suggestion")
def reconciliation_opening_suggestion(
    client_id: str = Query(...),
    bank_account_id: str = Query(...),
    current_user: dict = Depends(rbac("banking", "read")),
):
    """Where a new reconciliation for this account should start (B.4.1).

    Returns the closing balance the last completed reconciliation tied out to,
    plus whether the books still agree with it — the beginning-balance mismatch
    check. Read-only; opens nothing.
    """
    assert_client_access(current_user, client_id)
    db = _db()
    if not db:
        return api_response(True, {
            "bank_account_id": bank_account_id, "source": "bank_account_opening",
            "previous_reconciliation": None, "completed_count": 0,
            "suggested_opening_paise": 0, "reconciled_book_balance_paise": 0,
            "mismatch_paise": 0, "matches": True,
        })
    return api_response(True, bank_reconciliation_service.opening_suggestion(
        db, current_user["firm_id"], client_id, bank_account_id))


@router.get("/reconciliations/{recon_id}")
def get_reconciliation(
    recon_id: str,
    current_user: dict = Depends(rbac("banking", "read")),
):
    """Session header + live tie-out summary + counts."""
    db = _db()
    if not db:
        return api_response(True, {"id": recon_id})
    _assert_recon_scope(db, current_user, recon_id)
    return api_response(True, bank_reconciliation_service.get_session(
        db, current_user["firm_id"], recon_id))


@router.patch("/reconciliations/{recon_id}")
def update_reconciliation(
    recon_id: str,
    data: ReconciliationUpdateIn,
    current_user: dict = Depends(rbac("banking", "write")),
):
    """Adjust the opening/closing balance (rejected once completed).

    The documented adjustment is NOT settable here — see
    PUT /reconciliations/{id}/adjustment, which is Manager+ and needs a reason.
    A body still carrying `adjustments_paise` is rejected by the model rather
    than ignored: silently dropping it would show the CA a figure that never
    landed.
    """
    db = _db()
    if not db:
        return api_response(True, {"id": recon_id, **data.model_dump(exclude_none=True)})
    _assert_recon_scope(db, current_user, recon_id)
    return api_response(True, bank_reconciliation_service.update_session(
        db, current_user["firm_id"], recon_id, data.model_dump(exclude_none=True),
        actor_id=current_user.get("auth_user_id")))


@router.get("/reconciliations/{recon_id}/brs")
def reconciliation_statement(
    recon_id: str,
    current_user: dict = Depends(rbac("banking", "read")),
):
    """The two-sided Bank Reconciliation Statement (BANK-04).

        Balance as per Cash Book
          add  cheques issued but not yet presented
          less cheques/deposits banked but not yet credited
          add  amounts credited by the bank, not yet in the books
          less amounts debited by the bank, not yet in the books
          = Balance as per Pass Book

    Distinct from /report, which is the tie-out: every row THERE is a statement
    line, and that is the right shape for the WORK of reconciling. This is the
    DOCUMENT, and it reads the book side too — which nothing in this module did
    before, so a cheque issued and entered but not presented had no row anywhere
    in the product.

    Computed by public.bank_reconciling_items (migration 356) where there is a
    database, and by domain/banking/brs.py in mock mode, held identical by
    tests/test_brs_sql_parity_pg.py.
    """
    db = _db()
    if not db:
        return api_response(True, {"reconciliation": {"id": recon_id},
                                   "book_balance_paise": 0,
                                   "unpresented_cheques": _EMPTY_BRS_BUCKET,
                                   "deposits_in_transit": _EMPTY_BRS_BUCKET,
                                   "bank_credits_not_in_books": _EMPTY_BRS_BUCKET,
                                   "bank_debits_not_in_books": _EMPTY_BRS_BUCKET,
                                   "computed_bank_balance_paise": 0,
                                   "statement_balance_paise": 0,
                                   "difference_paise": 0, "agrees": True, "gap": None})
    _assert_recon_scope(db, current_user, recon_id)
    return api_response(True, bank_reconciliation_service.brs(
        db, current_user["firm_id"], recon_id))


@router.put("/reconciliations/{recon_id}/adjustment")
def set_reconciliation_adjustment(
    recon_id: str,
    data: ReconciliationAdjustmentIn,
    current_user: dict = Depends(rbac("banking", "approve")),
):
    """Record — or clear — the documented difference the reconciled lines do not
    explain. MANAGER+ , and a reason is mandatory for any non-zero figure.

    WHY IT HAS ITS OWN ROUTE AND ITS OWN TIER (BANK-05)

    This is the one figure in the module that can force a period to tie out, and
    completing a period freezes a snapshot that is rendered as a certified "Bank
    Reconciliation Statement". It used to ride on the generic PATCH under
    rbac("banking", "write") as a bare integer: no reason, no audit row, nothing
    printed on the document. An Executive who could not find a ₹47,300
    difference could type it in and complete the period, and nobody reading the
    PDF afterwards could tell what the ₹47,300 was.

    rbac("banking", "approve") is the Manager tier core/permissions.py has
    defined for signing off a reconciliation since it was written, and which no
    router referenced at all until this one. The reason, the author, the audit
    row, the timeline warning and the line on the PDF are in
    bank_reconciliation_service.set_adjustment; migration 355 backs the pairing
    with a CHECK so no other write path can leave a plug unexplained.
    """
    db = _db()
    if not db:
        return api_response(True, {"id": recon_id,
                                   "adjustments_paise": data.adjustments_paise,
                                   "adjustments_reason": data.reason})
    _assert_recon_scope(db, current_user, recon_id)
    return api_response(True, bank_reconciliation_service.set_adjustment(
        db, current_user["firm_id"], recon_id, data.adjustments_paise, data.reason,
        actor_id=current_user.get("auth_user_id"),
        # public.users.id — the column FKs users(id), not the auth id (CLAUDE.md).
        actor_internal_id=current_user.get("id")))


# `GET /reconciliations/{recon_id}/items` WAS DELETED HERE (25-09-2026, D21's
# shape). It was byte-identical to `/reconciliations/{recon_id}/report` below —
# the same `_assert_recon_scope`, the same
# `bank_reconciliation_service.report(db, firm_id, recon_id)`, the same payload
# — and the Reconcile screen calls `/report`. Two read paths for one fact is
# what this codebase refuses everywhere else, and the one nobody could reach is
# the one with no users to break. Its mock branch differed (it answered three
# empty lists where `/report` answers a reconciliation stub), which is the only
# way the two could ever have disagreed, and is a reason to remove it rather
# than a reason to keep it.


@router.post("/reconciliations/{recon_id}/reconcile")
def reconcile_items(
    recon_id: str,
    data: ReconcileItemsIn,
    current_user: dict = Depends(rbac("banking", "write")),
):
    """Manually reconcile posted transactions — explicit human confirmation (B.4.2).
    No automatic reconciliation."""
    db = _db()
    if not db:
        return api_response(True, {"id": recon_id, "reconciled": data.transaction_ids})
    _assert_recon_scope(db, current_user, recon_id)
    return api_response(True, bank_reconciliation_service.reconcile(
        db, current_user["firm_id"], recon_id, data.transaction_ids,
        actor_id=current_user.get("auth_user_id")))


@router.post("/reconciliations/{recon_id}/unreconcile")
def unreconcile_items(
    recon_id: str,
    data: ReconcileItemsIn,
    current_user: dict = Depends(rbac("banking", "write")),
):
    """Manually unreconcile transactions (B.4.2)."""
    db = _db()
    if not db:
        return api_response(True, {"id": recon_id, "unreconciled": data.transaction_ids})
    _assert_recon_scope(db, current_user, recon_id)
    return api_response(True, bank_reconciliation_service.unreconcile(
        db, current_user["firm_id"], recon_id, data.transaction_ids,
        actor_id=current_user.get("auth_user_id")))


@router.post("/reconciliations/{recon_id}/complete")
def complete_reconciliation(
    recon_id: str,
    current_user: dict = Depends(rbac("banking", "write")),
):
    """Finalize the reconciliation. Allowed only when the balance ties out; the
    session becomes immutable afterwards (B.4.1/B.4.3)."""
    db = _db()
    if not db:
        return api_response(True, {"id": recon_id, "status": "completed"})
    _assert_recon_scope(db, current_user, recon_id)
    return api_response(True, bank_reconciliation_service.complete(
        db, current_user["firm_id"], recon_id, actor_id=current_user.get("auth_user_id")))


@router.post("/reconciliations/{recon_id}/preview")
def preview_reconciliation(
    recon_id: str,
    data: ReconcileItemsIn,
    current_user: dict = Depends(rbac("banking", "read")),
):
    """The tie-out as if these transactions were also reconciled (B.4 / 2.4).

    READ-ONLY — nothing is reconciled. Computed by the same tie-out the real
    reconcile uses, so the preview can never disagree with the result.
    """
    db = _db()
    if not db:
        return api_response(True, {"reconciliation_id": recon_id, "selected_count": 0})
    _assert_recon_scope(db, current_user, recon_id)
    return api_response(True, bank_reconciliation_service.preview(
        db, current_user["firm_id"], recon_id, data.transaction_ids))


@router.get("/reconciliations/{recon_id}/history")
def reconciliation_history(
    recon_id: str,
    current_user: dict = Depends(rbac("banking", "read")),
):
    """Every certification this session has carried, newest first (B.4 / 2.7).

    A session completed, reopened and completed again froze a snapshot each
    time; only the current one lives on `snapshot`, the rest in reopen_history.
    """
    db = _db()
    if not db:
        return api_response(True, {"reconciliation_id": recon_id,
                                   "current": None, "superseded": [], "reopen_count": 0})
    _assert_recon_scope(db, current_user, recon_id)
    return api_response(True, bank_reconciliation_service.history(
        db, current_user["firm_id"], recon_id))


@router.get("/reconciliations/{recon_id}/report.pdf")
def reconciliation_report_pdf(
    recon_id: str,
    current_user: dict = Depends(rbac("banking", "read")),
):
    """The reconciliation statement as a PDF (B.4 / 2.6).

    For a COMPLETED session this serves the FROZEN snapshot — the figures the CA
    certified. A PDF that recomputed live would be a different document from the
    one that was signed off.
    """
    db = _db()
    if not db:
        raise HTTPException(status_code=503, detail="Database unavailable.")
    recon_client = _assert_recon_scope(db, current_user, recon_id)
    from services.bank_reconciliation_pdf_service import get_reconciliation_pdf
    pdf_bytes, filename = get_reconciliation_pdf(db, current_user["firm_id"], recon_id)
    # Who took the bank's lines away is kept (POST-B-008): recorded before the file leaves, or the file is not sent.
    personal_data_access.record(current_user, kind="bank", what="a bank reconciliation statement (PDF)",
                                route="/api/banking/reconciliations/{recon_id}/report.pdf", client_id=recon_client,
                                record_type="bank_reconciliation", record_id=recon_id)
    return Response(
        content=pdf_bytes, media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'})


@router.post("/reconciliations/{recon_id}/reopen")
def reopen_reconciliation(
    recon_id: str,
    data: ReconciliationReopenIn,
    current_user: dict = Depends(rbac("accounting", "approve")),
):
    """Undo a completion so a certified period can be corrected.

    PARTNER ONLY — rbac("accounting", "approve") is the same gate as posting a
    journal and setting a year lock, which is the right company for undoing a
    signed-off reconciliation. A substantive reason is required, the action is
    audit-logged and put on the client timeline, and the frozen snapshot is
    preserved in reopen_history rather than overwritten.
    """
    db = _db()
    if not db:
        return api_response(True, {"id": recon_id, "status": "in_progress"})
    _assert_recon_scope(db, current_user, recon_id)
    return api_response(True, bank_reconciliation_service.reopen(
        db, current_user["firm_id"], recon_id, data.reason,
        actor_id=current_user.get("auth_user_id")))


@router.get("/reconciliations/{recon_id}/report")
def reconciliation_report(
    recon_id: str,
    current_user: dict = Depends(rbac("banking", "read")),
):
    """Full backend-driven reconciliation report (B.4.4)."""
    db = _db()
    if not db:
        return api_response(True, {"reconciliation": {"id": recon_id}})
    _assert_recon_scope(db, current_user, recon_id)
    return api_response(True, bank_reconciliation_service.report(
        db, current_user["firm_id"], recon_id))


@router.get("/reconciliations/{recon_id}/report.csv")
def reconciliation_report_csv(
    recon_id: str,
    current_user: dict = Depends(rbac("banking", "read")),
):
    """CSV export of the reconciliation report (B.4.4). Returns a file download."""
    db = _db()
    csv_text = ""
    if db:
        recon_client = _assert_recon_scope(db, current_user, recon_id)
        csv_text = bank_reconciliation_service.report_csv(
            db, current_user["firm_id"], recon_id)
        personal_data_access.record(current_user, kind="bank", what="a bank reconciliation statement (CSV)",
                                    route="/api/banking/reconciliations/{recon_id}/report.csv", client_id=recon_client,
                                    record_type="bank_reconciliation", record_id=recon_id)
    return Response(
        content=csv_text, media_type="text/csv",
        headers={"Content-Disposition": f'attachment; filename="reconciliation-{recon_id}.csv"'})


# ─── Matching rules (Phase B.2.3) ─────────────────────────────────────────────
#
# A rule annotates the work queue with a suggested category / counter account /
# narration. It NEVER posts and never writes to a transaction on its own — the
# CA accepts the suggestion. Precedence is creation order (bank_matching_service
# orders by created_at), so the first rule that fires wins.


def _rule_or_404(db, firm_id: str, rule_id: str) -> dict:
    """Fetch a rule scoped to the caller's firm. 404 rather than 403 for a rule
    belonging to another firm — the caller learns nothing about its existence."""
    res = (privileged_for(db).table("bank_matching_rules").select("*")
           .eq("id", rule_id).eq("firm_id", firm_id).execute())
    rows = res.data or []
    if not rows:
        raise HTTPException(status_code=404, detail="Matching rule not found.")
    return rows[0]


@router.get("/rules")
def list_rules(
    client_id: str = Query(...),
    current_user: dict = Depends(rbac("banking", "read")),
):
    """Every rule for the client — INACTIVE ONES INCLUDED. The rules screen has
    to show a deactivated rule to let anyone reactivate it; the queue applies its
    own is_active filter (bank_matching_service.queue), so nothing is applied
    that shouldn't be. Ordered by PRECEDENCE — priority, then created_at — which
    is the order domain.banking.rules.by_precedence evaluates them in, so the
    screen shows which rule wins rather than merely when it was written."""
    assert_client_access(current_user, client_id)
    db = _db()
    if not db:
        return api_response(True, [])
    res = (privileged_for(db).table("bank_matching_rules").select("*")
           .eq("firm_id", current_user["firm_id"]).eq("client_id", client_id)
           .order("priority").order("created_at").execute())
    rules = res.data or []
    # A trusted rule whose person can no longer let it post is NOT passing, and the screen must not say it is (POST-A-339). The
    # specific reason names a colleague's status and goes to the run summary; the screen gets the neutral sentence. A trusted rule
    # that does not say its GST waits too, and says that (POST-A-496).
    waiting = bank_entry_service.waiting_rule_ids(db, current_user["firm_id"], client_id) if any(
        x.get("is_trusted") for x in rules) else {}
    # Every rule that books money out to an expense ledger and says nothing about GST says so, trusted or not (POST-A-496): its
    # lines wait for a person until it does.
    kinds = bank_entry_service.account_types(db, current_user["firm_id"], [x.get("suggested_account_id") for x in rules])
    out = []
    for x in rules:
        if x.get("id") in waiting:
            x = {**x, "trusted_waiting": True, "trusted_waiting_reason": _why_a_trusted_rule_waits(waiting[x["id"]])}
        if bank_rules.rule_owes_a_gst_answer(x, kinds.get(x.get("suggested_account_id"))):
            x = {**x, "gst_answer_needed": True, "gst_answer_reason": bank_rules.GST_UNSTATED_ON_THE_RULE}
        out.append(x)
    return api_response(True, out)


def _why_a_trusted_rule_waits(code: Optional[str]) -> str:
    """The sentence a caller is shown for a trusted rule that is not passing: its GST is not stated (POST-A-496), or else the
    neutral one about the person who trusted it (the specific reason names a colleague's status)."""
    return bank_rules.GST_UNSTATED_SWEEP if code == bank_rules.GST_UNSTATED_CODE else WAITING_SENTENCE


# Fields of MatchingRuleIn that mean "not stated" when None and whose column is
# NOT NULL DEFAULT. PostgREST inserts exactly the keys it is sent, so a JSON null
# is written as NULL and the default never applies; the key is left out instead.
# Migration 413 made `flags_tds_decision` NOT NULL DEFAULT false and the model
# kept `Optional[bool] = None` (so PATCH can tell "leave it" from "set it"):
# every create that did not send the flag -- every API caller, the demo seeder
# included; the rules screen always sends it -- answered 400 "A required value
# was missing". The same class as routers/clients._OMITTED_WHEN_NOT_STATED.
_RULE_KEYS_OMITTED_WHEN_NOT_STATED = ("flags_tds_decision",)


def _rule_fields(data: MatchingRuleIn) -> dict:
    """What POST /api/banking/rules writes of the request: its fields, less any
    that were not stated and whose column has a default. Returned as a spread
    source, not as the whole row, so the insert below stays a dict literal that
    tests/test_backend_columns_exist_pg.py can read the column names of."""
    fields = data.model_dump()
    for key in _RULE_KEYS_OMITTED_WHEN_NOT_STATED:
        if fields.get(key) is None:
            fields.pop(key, None)
    return fields


@router.post("/rules")
def create_rule(
    data: MatchingRuleIn,
    current_user: dict = Depends(rbac("banking", "write")),
):
    assert_client_access(current_user, data.client_id)
    # BANK-11 step 3 — before the mock short-circuit, so the refusal is the same
    # in both modes. The model has already checked the TYPE; this is the PAIR.
    _refuse_an_unresolvable_party(data.model_dump())
    db = _db()
    if not db:
        return api_response(True, {"id": "mock-id", **data.model_dump()})
    # POST-A-373 — the party is asked when the rule is SAVED, not once for every line it is later applied to.
    _refuse_a_party_that_is_not_the_clients(db, current_user["firm_id"], data.model_dump())
    _refuse_a_rule_that_does_not_say_its_gst(db, current_user["firm_id"], data.model_dump())
    row = privileged_for(db).table("bank_matching_rules").insert(
        {"firm_id": current_user["firm_id"], **_rule_fields(data)}
    ).execute()
    # A new rule may cover lines already drafted from history or nothing.
    # Mark them for re-proposal; the screen redrafts in chunks on its next load.
    bank_entry_service.mark_stale(db, current_user["firm_id"], data.client_id)
    return api_response(True, (row.data or [{}])[0])


@router.patch("/rules/{rule_id}")
def update_rule(
    rule_id: str,
    data: MatchingRuleUpdateIn,
    current_user: dict = Depends(rbac("banking", "write")),
):
    """Edit a rule, or toggle it with {"is_active": false}. Only the supplied
    fields change. client_id is NOT editable — moving a rule between clients
    would silently re-target every suggestion it has ever made."""
    db = _db()
    # POST-A-399. The rule form sends an emptied box as null (a narration phrase, an amount bound, the proposed ledger, category, narration or
    # GST rate), and the route read its body with `exclude_none`, so none of them could be taken away while the screen said "Rule saved".
    # `patch_dict` writes NULL for the fields MatchingRuleUpdateIn names in CLEARABLE; every other null still reads "not sent".
    if not db:
        return api_response(True, {"id": rule_id, **patch_dict(data)})
    rule = _rule_or_404(db, current_user["firm_id"], rule_id)
    assert_client_access(current_user, rule["client_id"])
    fields = patch_dict(data)
    # TRUSTED is the one place the product acts without a click (migration
    # 322, 09-bank-entries.md). Promoting needs banking.approve — a Manager or
    # Partner — and records WHO, because that person is the journal's
    # created_by for everything the rule passes. An Executive may write a
    # rule; only someone answerable for the books may let it post. Demoting
    # needs no more than editing the rule, and clears the record.
    if "is_trusted" in fields:
        if fields["is_trusted"]:
            from core.permissions import can_user
            if not can_user(current_user, "banking", "approve"):      # the per-person grid, as the sweep asks it
                raise HTTPException(
                    status_code=403,
                    detail="Only someone with Banking approval can let a rule pass entries by itself.")
            if not (rule.get("suggested_account_id") or fields.get("suggested_account_id")):
                raise HTTPException(
                    status_code=422,
                    detail="A trusted rule must name a ledger — it cannot pass an entry without one.")
            fields["trusted_by"] = current_user.get("id")
            fields["trusted_at"] = _now_iso()
        else:
            fields["trusted_by"] = None
            fields["trusted_at"] = None
    # An EXPLICIT null clears a CLEARABLE field (the GST rate among them: a rule stamped 18% by mistake would otherwise keep proposing an
    # input credit forever, and 0 is NOT the escape hatch, it positively means "this charge carries no GST"); an omitted one still means
    # "leave it".
    if not fields:
        return api_response(True, rule)
    # A TRUSTED rule must keep naming a ledger, which only promotion used to ask: emptying the ledger box of one is refused (POST-A-399).
    if "suggested_account_id" in fields and not fields["suggested_account_id"] and fields.get("is_trusted", rule.get("is_trusted")):
        raise HTTPException(status_code=422, detail=(
            "A trusted rule must name a ledger — it cannot pass an entry without one. Stop trusting the rule first, or choose a ledger."))
    _refuse_a_cleared_rule_that_no_longer_holds(rule, fields)
    # The GST-rate/account pairing can only be judged against the MERGED rule —
    # the model sees the patch alone, and "rate supplied, account already stored"
    # is perfectly valid. Same rule as MatchingRuleIn and migration 254's CHECK:
    # a rate with no account to code the ex-tax amount to cannot be posted.
    merged = {**rule, **fields}
    if merged.get("suggested_gst_rate_bps") is not None and not merged.get("suggested_account_id"):
        raise HTTPException(
            status_code=422,
            detail=("A GST rate needs a ledger to code the amount to — "
                    "the split books the ex-tax amount there."))
    _refuse_an_unresolvable_party(merged)
    # POST-A-496 — asked when this edit changes what the rule books or how (its ledger, its GST, the direction it covers) or lets it
    # pass by itself: a rule stored before the question existed stays editable otherwise (a name, a priority, a switch off), and
    # its lines wait for a person meanwhile, so nothing posts without the answer.
    if any(k in fields for k in ("suggested_account_id", "suggested_gst_rate_bps", "txn_type")) or fields.get("is_trusted"):
        _refuse_a_rule_that_does_not_say_its_gst(db, current_user["firm_id"], merged)
    # POST-A-373 — only when this edit names a party: a rule whose stored party has since been deleted must still be editable (its name, its
    # ledger, its switch), and the day it is applied the line simply carries no tag, as before.
    if "payee_type" in fields or "payee_id" in fields:
        _refuse_a_party_that_is_not_the_clients(db, current_user["firm_id"], merged)
    row = (privileged_for(db).table("bank_matching_rules").update(fields)
           .eq("id", rule_id).eq("firm_id", current_user["firm_id"]).execute())
    # What the rule proposes may have changed; what it is trusted to do has not
    # changed which lines it covers, so only a payload edit re-proposes.
    # BANK-11: `priority`, `match_field`, `match_operator` and
    # `description_patterns` all change WHICH lines this rule covers or which
    # rule wins, so each of them re-proposes for the same reason the pattern
    # does. Leaving them out would show the CA an old draft under a new rule.
    # BANK-11 step 3 — the party travels on the draft, so changing it changes
    # what a CA is shown and has to re-propose like every other payload field.
    if any(k in fields for k in ("description_pattern", "description_patterns",
                                 "amount_min_paise", "amount_max_paise",
                                 "txn_type", "priority", "match_field", "match_operator",
                                 "suggested_account_id", "suggested_category",
                                 "suggested_gst_rate_bps", "suggested_is_interstate",
                                 "payee_type", "payee_id", "is_active",
                                 # D19 — the flag travels on the draft, so
                                 # turning it on or off changes what the CA is
                                 # shown and has to re-propose like the party.
                                 "flags_tds_decision")):
        bank_entry_service.mark_stale(db, current_user["firm_id"], rule["client_id"])
    return api_response(True, (row.data or [{}])[0])


def _refuse_a_cleared_rule_that_no_longer_holds(rule: dict, fields: dict) -> None:
    """A clear is judged against the MERGED rule by the create door's own shape (POST-A-399).

    Taking a box away can leave a rule the create door would never have accepted: no condition at all (it would fire on every line, and a
    trusted one would post them), nothing proposed, or a GST rate with no ledger. (A TRUSTED rule keeping its ledger is asked in
    `update_rule` itself, the one edit-side reader of the trusted flag.) Asked when the edit clears something or changes a condition, so a rule stored before a check existed stays editable otherwise.
    """
    # Asked when the edit clears something OR changes a condition (an emptied list of patterns, a type set back to "any"): either can leave
    # the rule with nothing to fire on (found by the independent review of POST-A-399's slice 4).
    touches_a_condition = any(k in fields for k in ("description_pattern", "description_patterns", "amount_min_paise", "amount_max_paise", "txn_type"))
    if not (touches_a_condition or any(v is None for k, v in fields.items() if k in MatchingRuleUpdateIn.CLEARABLE)):
        return
    from types import SimpleNamespace
    from models.banking import _validate_rule_shape
    merged = {**rule, **fields}
    keys = ("description_pattern", "description_patterns", "amount_min_paise", "amount_max_paise", "txn_type", "suggested_category",
            "suggested_account_id", "suggested_narration", "suggested_gst_rate_bps")
    try:
        _validate_rule_shape(SimpleNamespace(**{k: merged.get(k) for k in keys}))
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from None


def _refuse_a_rule_that_does_not_say_its_gst(db, firm_id: str, rule: dict) -> None:
    """A rule that books money out to an expense ledger is saved only with its GST answer: a rate, or 0 for "carries none"
    (POST-A-496, the owner's answer (a) of 29-11-2026). Judged on the MERGED rule on an edit, for the GST pairing's reason above."""
    account_id = rule.get("suggested_account_id")
    if not account_id or rule.get("suggested_gst_rate_bps") is not None:
        return
    kind = bank_entry_service.account_types(db, firm_id, [account_id]).get(account_id)
    if bank_rules.rule_owes_a_gst_answer(rule, kind):
        raise HTTPException(status_code=422, detail=bank_rules.GST_UNSTATED_ON_THE_RULE)


def _refuse_an_unresolvable_party(rule: dict) -> None:
    """BANK-11 step 3, migration 404's CHECK said at the door.

    Judged on the MERGED rule for the GST pairing's reason: the model sees one
    patch, and "id supplied, type already stored" is perfectly valid. Both
    directions are refused because both produce a tag nothing can apply —
    `bank_payee_service.apply_rule_party` would silently drop it, and a rule
    that silently does nothing is worse than one that refuses to be saved.
    """
    from domain.banking.rules import PAYEE_TYPES_WITH_AN_ID
    ptype = (rule.get("payee_type") or "").strip().lower()
    pid = rule.get("payee_id") or None
    if pid and ptype not in PAYEE_TYPES_WITH_AN_ID:
        raise HTTPException(
            status_code=422,
            detail="A linked party must be a customer or a vendor. Use 'other' for a "
                   "party that is neither — it tags a name and no link.")
    if ptype in PAYEE_TYPES_WITH_AN_ID and not pid:
        raise HTTPException(
            status_code=422,
            detail=f"Choose the {ptype} this rule tags, or tag the party as 'other'.")


def _refuse_a_party_that_is_not_the_clients(db, firm_id: str, rule: dict) -> None:
    """POST-A-373 — a rule that tags a customer or a supplier names one of ITS OWN client's, asked when the rule is saved.

    The rule's create and update models check the pair's shape and nothing more, so a rule could be saved naming a party of another client
    (or of nobody) and failed later, once for every line it was applied to, with the failure swallowed as a soft one. The question is the one
    every other named row is asked (`services/named_row_ownership`): a party that is not this client's, one of another firm's and an invented
    id are all "That customer was not found." (404), so the answer does not say which it was. Nothing is asked of a rule that names no party
    or tags one as 'other' (a name and no link), and `_refuse_an_unresolvable_party` has already refused a type without an id and an id
    without a type.
    """
    ptype = (rule.get("payee_type") or "").strip().lower()
    pid = rule.get("payee_id") or None
    if not pid:
        return
    if ptype == "customer":
        customer_is_the_clients(db, firm_id, rule["client_id"], pid)
    elif ptype == "vendor":
        vendor_is_the_clients(db, firm_id, rule["client_id"], pid)


def _now_iso() -> str:
    from datetime import datetime, timezone
    return datetime.now(timezone.utc).isoformat()


@router.delete("/rules/{rule_id}")
def delete_rule(
    rule_id: str,
    current_user: dict = Depends(rbac("banking", "write")),
):
    """Remove a rule outright.

    THE DOCSTRING USED TO SAY a rule "has never written anything to the ledger,
    so there is nothing to preserve". That stopped being true when migration
    322 made a rule TRUSTABLE: a trusted rule passes entries by itself and
    `bank_entry_service` stamps `posted_by_rule_id` on every line it posted
    (`created_by = trusted_by`). So a rule can be the recorded reason a journal
    exists, and `ON DELETE SET NULL` means deleting it silently erases that
    reason from every one of those lines (BANK-12).

    Three things follow, and none of them is "refuse":
      * a rule that HAS posted is only deletable by someone who could have
        trusted it in the first place — `banking.approve`, a Manager or
        Partner. An Executive may write a rule; only someone answerable for
        the books may erase why a line posted.
      * the deletion is written to `audit_log` with the count, because after
        the delete nothing else records that the rule existed.
      * the response says how many lines lost their attribution, so a screen
        can say it rather than reporting a silent success.

    To keep a rule for later, deactivate it instead (PATCH is_active=false).
    """
    db = _db()
    if not db:
        return api_response(True, {"id": rule_id, "deleted": True, "posted_lines": 0})
    rule = _rule_or_404(db, current_user["firm_id"], rule_id)
    assert_client_access(current_user, rule["client_id"])

    # The partial index on posted_by_rule_id (migration 322) makes this cheap,
    # and `count="exact"` with `limit(1)` asks the database for the number
    # rather than shipping the rows to count them here.
    #
    # AN UNREADABLE COUNT IS "UNKNOWN", NEVER ZERO (POST-A-342). It was zero, and the count decides whether an Executive may delete the
    # rule, so a failed read let the deletion through exactly where it is meant to be refused. Deleting is irreversible
    # (`ON DELETE SET NULL` erases the record of why each line posted), a retry is not, so a person who could not delete a rule that
    # posted lines is refused with a sentence until the count can be taken. Someone who may delete it whatever the count says is not
    # held up, and the audit entry and the answer then say the count was not known.
    posted: Optional[int] = None
    try:
        resp = (privileged_for(db).table("bank_transactions").select("id", count="exact")
                .eq("firm_id", current_user["firm_id"])
                .eq("posted_by_rule_id", rule_id).limit(1).execute())
        counted = getattr(resp, "count", None)
        if counted is None:
            raise ValueError("the response carried no count")      # a missing Content-Range is unknown, not zero
        posted = int(counted)
    except Exception as exc:                                       # noqa: BLE001 — reported; see above
        from core.observability import capture_soft_failure
        capture_soft_failure(exc, operation="banking.delete_rule.count", firm_id=current_user["firm_id"], rule_id=rule_id)

    from core.permissions import can_user
    may_delete_a_rule_that_posted = can_user(current_user, "banking", "approve")
    if posted is None and not may_delete_a_rule_that_posted:
        raise HTTPException(
            status_code=503,
            detail=("Could not check whether this rule has posted bank lines, and deleting one that has erases the record of why "
                    "they posted, so nothing was deleted. Try again in a moment, or ask someone with Banking approval, or deactivate the "
                    "rule instead."))
    if posted and not may_delete_a_rule_that_posted:
        raise HTTPException(
            status_code=403,
            detail=(f"This rule posted {posted} bank line{'s' if posted != 1 else ''} by "
                    f"itself, and deleting it erases the record of why they posted. "
                    f"Only someone with Banking approval can delete it — or deactivate it instead."))

    (privileged_for(db).table("bank_matching_rules").delete()
     .eq("id", rule_id).eq("firm_id", current_user["firm_id"]).execute())
    # AFTER the delete, because there is nothing left to read afterwards: the
    # whole rule goes into the audit entry, not merely its id.
    log_event(
        current_user["firm_id"], "bank_matching_rule", rule_id, "delete",
        actor_id=current_user.get("auth_user_id"), actor_email=current_user.get("email"),
        old_data={**rule, "posted_lines_at_delete": posted},
    )
    return api_response(True, {"id": rule_id, "deleted": True, "posted_lines": posted})

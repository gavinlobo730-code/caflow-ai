"""A client's bank accounts: added, changed, taken away, each tied to one ledger of its own."""

import logging
from fastapi import HTTPException
from typing import Optional
from models.clearable import patch_dict
from services import bank_erasure, opening_balance_service
from core.authz import assert_client_access
from core.observability import capture_posting_failure
from core.db_paging import fetch_all
from core.db_provider import privileged_for
from models.banking import BankAccountIn, BankAccountUpdateIn
from core.permissions import can_user
from domain.banking import account_kind
from domain.banking.register import opening_balance_gap, OPENING_DATE_REQUIRED
from core import db_provider

_logger = logging.getLogger("caflow.banking")
_db = db_provider.request_db
# Two reads that must see the whole firm and return a fact, never a row: the delete check's payroll probe (see
# `_delete_blockers`: the caller's own sign-in cannot see payroll rows unless they hold payroll:read, and a probe that cannot
# see the answer must not say "nothing there") and the next free bank-account ledger code (`_next_bank_account_code`).
_service_db = db_provider.service_db_or_none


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
        opening_balance_service.post_opening_balances(firm_id, client_id, created_by=actor_id,
                                                      scope=frozenset({opening_balance_service.BANK}))
        return True
    except Exception as e:
        _logger.error("bank opening-balance sync failed: %s", e)
        return False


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
    a privileged client (a test double) the one it was handed is all there is. Read in keyset pages, because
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
    if not bank_account_id:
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
        # route already vouched for. Where no service client is configured the same db is used.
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

def list_bank_account_types(*, current_user: dict):
    """The kinds of bank account this product supports, and what each one is.

    Served so the form holds no second copy of the vocabulary. It is not
    cosmetic: the type decides whether the account's ledger is an ASSET or a
    LIABILITY and, for a credit card, which way up its balance reads — so a
    picker offering a value the engine has never heard of would create an
    account with the wrong ledger (BANK-21).
    """
    return {
        "account_types": [{
            "value": t,
            "ledger_account_type": account_kind.ledger_shape_for(t)[0],
            "ledger_account_subtype": account_kind.ledger_shape_for(t)[1],
            "owed_to_the_bank": account_kind.is_owed_to_the_bank(t),
            "balance_label": account_kind.balance_label(t),
        } for t in account_kind.ACCOUNT_TYPES],
    }


def list_bank_accounts(*, client_id: str, include_inactive: bool = False, current_user: dict):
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
    q = (privileged_for(db).table("bank_accounts").select("*")
         .eq("firm_id", current_user["firm_id"]).eq("client_id", client_id))
    if not include_inactive:
        q = q.eq("is_active", True)
    rows = q.order("bank_name").execute().data or []
    return _annotate_accounts(db, current_user["firm_id"], rows)


def bank_ledger_choices(*, client_id: str, account_id: Optional[str], bank_name: str, account_no: str, current_user: dict):
    """The ledgers a bank account of this client may be linked to, and the name a new one would be given (POST-A-492).

    The form used to read the whole chart and offer every asset and liability ledger, "Cash in Hand" among them, and said
    nothing of the ledger it would create if none was picked. The rule for what a bank can sit on is
    `account_kind.ledger_problem_for_a_bank`, applied HERE and not in the browser: this client's own and firm-level ledgers,
    never another bank account's (one ledger per bank), never a cash ledger. The account being edited keeps its own current
    ledger on the list whatever it is, so the form can show what is on file."""
    assert_client_access(current_user, client_id)
    db = _db()
    new_name = account_kind.new_ledger_name(bank_name, account_no) or None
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
    return {"ledgers": ledgers, "new_ledger_name": new_name}


def create_bank_account(*, data: BankAccountIn, current_user: dict):
    assert_client_access(current_user, data.client_id)
    db = _db()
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
    opening_balance_service.refuse_an_undated_opening(db, firm_id, data.client_id, payload["opening_balance_paise"], payload.get("opening_balance_date"))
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
    return account


def update_bank_account(*, account_id: str, data: BankAccountUpdateIn, current_user: dict):
    db = _db()
    # POST-A-399: an IFSC the request sent empty is a clear (written NULL); every other null still reads "not sent".
    update = patch_dict(data)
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
    opening_balance_service.ask_the_day_of_a_changed_opening(db, firm_id, update, prior)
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
    return account


def bank_accounts_deletable(*, client_id: str, current_user: dict):
    """Which of the client's bank accounts can be permanently deleted, and what
    is stopping the rest.

    Separate from the account list so the pickers that call it stay one query.
    The management table asks for this as well and uses it to decide whether to
    offer Delete at all — an action that would fail is worse than no action."""
    assert_client_access(current_user, client_id)
    db = _db()
    firm_id = current_user["firm_id"]
    accounts = (privileged_for(db).table("bank_accounts").select("id, coa_account_id")
                .eq("firm_id", firm_id).eq("client_id", client_id).execute().data or [])
    blockers, latest = _delete_blockers(db, firm_id, client_id, accounts)
    # `reason` is the SAME sentence the DELETE would refuse with. The panel used
    # to build its own from blocked_by in the browser, which meant two wordings
    # of one refusal and neither of them naming a statute.
    return {
        aid: {
            "deletable": not reasons,
            "blocked_by": reasons,
            "reason": (bank_erasure.refusal(reasons, latest_statement_end=latest.get(aid))
                       if reasons else None),
        }
        for aid, reasons in blockers.items()
    }


def delete_bank_account(*, account_id: str, current_user: dict):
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
    return {"deleted": True, "ledger_account_removed": ledger_removed}

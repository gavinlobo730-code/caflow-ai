"""
Ledger data sources.

A LedgerSource yields a tenant-scoped LedgerSnapshot. The projection/report
code is pure and DB-agnostic, so:
  - SupabaseLedgerSource queries the real production tables (prod path), and
  - InMemoryLedgerSource is fed fixtures (unit tests / no-DB environments).

SECURITY: reports run under the service-role key, which bypasses RLS. Every
Supabase query here MUST filter firm_id AND client_id explicitly.
"""
from __future__ import annotations

import logging
import time
from abc import ABC, abstractmethod
from concurrent.futures import ThreadPoolExecutor
from typing import Optional
from core.db_paging import fetch_all, fetch_all_in

from .cash_flow import NO_FACTS, CapitalPayment, CashFlowFacts, _classify_activity, _funds_kind
from .model import (
    Account, Bill, CreditNote, Invoice, JournalEntry, JournalLine,
    LedgerSnapshot, Payment, Receipt, ReceiptAllocation,
)

_logger = logging.getLogger("caflow.reporting.source")

# Bounded worker pool for read-only Supabase fetches — used by _base() to run its
# independent top-level table fetches concurrently. (_fetch_all itself now pages
# sequentially by keyset; see its docstring for why.) httpx.Client (which
# supabase-py/postgrest-py wrap) is documented thread-safe for concurrent
# requests, so sharing one client instance across these workers is safe; each
# fetch here is a read with no shared mutable state beyond that.
_MAX_PARALLEL_FETCHES = 6


def _in_range(d: str, start: Optional[str], end: Optional[str]) -> bool:
    if start and d < start:
        return False
    if end and d > end:
        return False
    return True


def _is_missing_column_error(err: Exception, column: str) -> bool:
    """
    True when a PostgREST/Supabase error indicates `column` does not exist yet
    (i.e. migration 092 has not been applied). Requires the column name AND a
    not-found signal so unrelated failures (network, auth) are never swallowed.
    """
    s = str(err).lower()
    return column.lower() in s and any(
        marker in s for marker in
        ("does not exist", "could not find", "schema cache", "42703", "pgrst204")
    )


class LedgerSource(ABC):
    """A ledger a report may read.

    THE SOURCE HOLDS THE SCOPE, NOT EACH CALL (ACC-17).
        `client_id=None` means "every client", and for a Partner that is right —
        `_FIRMWIDE_ROLES` is `{Role.PARTNER}` (core/authz.py), so a Partner sees
        the whole practice by definition. For anyone else it was wrong: an
        Executive or a Manager assigned to three clients who omitted `client_id`
        got the consolidated trial balance, P&L, balance sheet and cash flow of
        every client in the firm. Intra-firm only — `firm_id` was always applied
        — but "All Clients" on the Schedule III screen is a real control a real
        staff member can press.

        `allowed_client_ids` is that caller's assignment scope, from
        `core.authz.effective_client_ids`: None means no restriction (a
        firm-wide role, or mock mode, which has no assignments to enforce), and
        a set means every read is confined to it.

        It lives on the SOURCE and not on each method because a source is built
        per request from the caller's own scope, and because a fetch added later
        gets the rule for free. Threading it through nine methods instead would
        make forgetting it possible, which is how this became a finding.
    """

    @abstractmethod
    def snapshot(self, firm_id: str, client_id: Optional[str],
                 start_date: Optional[str], end_date: Optional[str]) -> LedgerSnapshot:
        ...

    def cash_flow_facts(self, firm_id: str, client_id: Optional[str], accounts: dict[str, Account],
                        bank_ids: frozenset[str]) -> CashFlowFacts:
        """What the cash flow statement needs besides the entries: which bills became fixed assets, the payments against them, and the
        entries that restated a foreign-currency bank balance."""
        return NO_FACTS


class InMemoryLedgerSource(LedgerSource):
    """Builds a snapshot from in-memory fixtures (tests / mock)."""

    def __init__(self, *, accounts, entries, invoices=None, receipts=None,
                 allocations=None, credit_notes=None, bills=None, payments=None,
                 allowed_client_ids: Optional[set] = None, facts: CashFlowFacts = NO_FACTS):
        self.allowed_client_ids = allowed_client_ids
        self._facts = facts
        self._accounts = {a.id: a for a in accounts}
        self._entries = list(entries)
        self._invoices = list(invoices or [])
        self._receipts = list(receipts or [])
        self._allocations = list(allocations or [])
        self._credit_notes = list(credit_notes or [])
        self._bills = list(bills or [])
        self._payments = list(payments or [])

    def cash_flow_facts(self, firm_id, client_id, accounts, bank_ids) -> CashFlowFacts:
        return self._facts

    def snapshot(self, firm_id, client_id, start_date, end_date) -> LedgerSnapshot:
        def scoped(e: JournalEntry) -> bool:
            if e.firm_id != firm_id:
                return False
            if client_id is not None:
                return e.client_id == client_id
            # No client named: every client this caller may read. `None` means
            # no restriction — see LedgerSource's docstring.
            return (self.allowed_client_ids is None
                    or e.client_id in self.allowed_client_ids)

        scoped_entries = [e for e in self._entries if scoped(e)]
        entries_by_id = {e.id: e for e in scoped_entries}
        in_range = [e for e in scoped_entries if _in_range(e.entry_date, start_date, end_date)]

        allocations_by_receipt: dict[str, list[ReceiptAllocation]] = {}
        for a in self._allocations:
            allocations_by_receipt.setdefault(a.receipt_id, []).append(a)

        invoices = {i.id: i for i in self._invoices}
        bills = {b.id: b for b in self._bills}

        return LedgerSnapshot(
            accounts=dict(self._accounts),
            entries_in_range=in_range,
            entries_by_id=entries_by_id,
            invoices=invoices,
            allocations_by_receipt=allocations_by_receipt,
            credit_notes=list(self._credit_notes),
            bills=bills,
            receipt_by_journal={r.journal_entry_id: r for r in self._receipts if r.journal_entry_id},
            payment_by_journal={p.journal_entry_id: p for p in self._payments if p.journal_entry_id},
            invoice_by_journal={i.journal_entry_id: i for i in self._invoices if i.journal_entry_id},
            bill_by_journal={b.journal_entry_id: b for b in self._bills if b.journal_entry_id},
            creditnote_by_journal={c.journal_entry_id: c for c in self._credit_notes if c.journal_entry_id},
        )


class SupabaseLedgerSource(LedgerSource):
    """Queries the production tables. Always firm_id + client_id scoped."""

    # Base columns always present. system_account_key (migration 092) and
    # reversal_of (migration 055) are added later and probed for separately, so
    # reports run whether or not those migrations have been applied.
    _BASE_ACCOUNT_COLS = ("id, account_code, account_name, account_type, "
                      "account_subtype, schedule_iii_mapping")
    # source_type / source_id (migration 104) ride in the BASE list rather than
    # behind a probe like reversal_of and the FX memo: 104 predates every
    # snapshot this codebase compares against, and the ledger's drill-through is
    # the only reader — a probe would mean the link silently vanishing on the one
    # deployment where the column is missing, which is indistinguishable from an
    # entry that has no document. A genuinely absent column fails loudly instead.
    _ENTRY_SCALAR_COLS = ("id, entry_date, client_id, firm_id, entry_type, "
                          "reference_no, voucher_no, narration, created_at, "
                          "source_type, source_id")
    _BASE_LINE_COLS = "account_id, debit_paise, credit_paise"
    # Multi-Currency Phase 5: optional per-line FX memo (migration 147). Probed for
    # separately (like system_account_key / reversal_of) so reports run whether or
    # not the multi-currency migrations have been applied; base amounts above are
    # always authoritative.
    _LINE_CURRENCY_COLS = "txn_currency, txn_debit, txn_credit, exchange_rate"
    # Entries are PAGED (audit C6): PostgREST's ~1000-row cap on the top-level
    # journal_entries query silently truncated the ledger for any client with >1000
    # posted entries, corrupting TB/BS/P&L with no error. Lines stay embedded per
    # entry (a bounded handful each), so only the top-level fetch needs paging.
    _PAGE = 1000

    def __init__(self, db, allowed_client_ids: Optional[set] = None):
        self.db = db
        # The caller's assignment scope for the life of this source. See
        # LedgerSource's docstring for why it lives here and not on each call.
        self.allowed_client_ids = allowed_client_ids
        # None = not yet probed; True/False once the table has been read. Makes
        # reports work whether or not migrations 092 / 055 have run — deployment
        # order between those migrations and this code no longer matters.
        self._has_system_key: bool | None = None
        self._has_reversal_of: bool | None = None
        self._has_line_currency: bool | None = None   # journal_lines FX memo (migration 147)
        # Per-request memo of the (date-independent) base fetch, keyed by
        # (firm_id, client_id). A fresh source is created per request, so this only
        # dedupes repeated fetches WITHIN one request (e.g. cash_flow calls
        # snapshot() 3× with different date windows; a reports bundle calls it once
        # per report) — never across requests, so there is no staleness risk.
        self._base_cache: dict[tuple[str, Optional[str]], dict] = {}

    def _scope(self, q, client_id):
        """Apply the CLIENT scope to a query whose firm_id the caller has set.

        A named client wins — `assert_client_access` has already established the
        caller may read it. With no client named, the read is confined to the
        caller's assigned set, or unrestricted where there is none.

        `.in_` with an EMPTY set is deliberate rather than guarded away: a
        caller assigned no clients should see nothing, and turning that into "no
        filter" would be the exact inversion this fix exists to remove.
        """
        if client_id:
            return q.eq("client_id", client_id)
        if self.allowed_client_ids is not None:
            return q.in_("client_id", sorted(self.allowed_client_ids))
        return q

    def _base(self, firm_id, client_id) -> dict:
        """Fetch (once per request) all tenant-scoped rows the reports need. Only the
        entry date-window differs between report calls, so everything here is cached
        and snapshot() just re-applies the date filter.

        The 7 top-level fetches below are independent reads (only _allocations
        depends on one of them — receipts — so it runs after). They used to run
        one after another; for a client with a large ledger that was N sequential
        HTTP round trips to Supabase before a single number could be computed.
        Running them concurrently turns that into ~1 round trip's worth of
        wall-clock time. A failure in any fetch still fails _base() the same way
        it always did — .result() re-raises."""
        key = (firm_id, client_id)
        cached = self._base_cache.get(key)
        if cached is not None:
            return cached

        # Timed because a report that takes a minute in production is currently
        # unattributable. /api/accounting/cash-flow was measured at 53-57s for a
        # client with 12,836 entries and 32,936 lines, while
        # /api/accounting/profit-loss on the same client and page took 2.35s —
        # and both go through this same fetch, so the obvious explanation (this
        # is the cost) does not actually account for the difference.
        #
        # Two models were built for that gap from reading the code, and neither
        # survived the data. Rather than optimise on a third guess, log where
        # the time goes: the next occurrence says which fetch, for how long, and
        # over how many rows, instead of leaving it to inference.
        started = time.monotonic()

        with ThreadPoolExecutor(max_workers=_MAX_PARALLEL_FETCHES) as ex:
            f_accounts     = ex.submit(self._accounts, firm_id, client_id)
            f_entries      = ex.submit(self._entries, firm_id, client_id)
            f_invoices     = ex.submit(self._invoices, firm_id, client_id)
            f_receipts     = ex.submit(self._receipts, firm_id, client_id)
            f_credit_notes = ex.submit(self._credit_notes, firm_id, client_id)
            f_bills        = ex.submit(self._bills, firm_id, client_id)
            f_payments     = ex.submit(self._payments, firm_id, client_id)

            accounts     = f_accounts.result()
            entries_by_id = f_entries.result()
            invoices     = f_invoices.result()
            receipts     = f_receipts.result()
            credit_notes = f_credit_notes.result()
            bills        = f_bills.result()
            payments     = f_payments.result()

        data = {
            "accounts": accounts,
            "entries_by_id": entries_by_id,
            "invoices": invoices,
            "receipts": receipts,
            "allocations_by_receipt": self._allocations(list(receipts.keys())),
            "credit_notes": credit_notes,
            "bills": bills,
            "payments": payments,
        }
        elapsed = time.monotonic() - started
        # INFO, not DEBUG: this is the number anyone diagnosing a slow report
        # needs first, and a level nobody enables in production is a measurement
        # nobody has. One line per request, so it cannot become noise.
        _logger.info(
            "reporting._base firm=%s client=%s took=%.2fs entries=%d accounts=%d "
            "invoices=%d bills=%d receipts=%d payments=%d",
            firm_id, client_id, elapsed, len(entries_by_id), len(accounts),
            len(invoices), len(bills), len(receipts), len(payments),
        )
        self._base_cache[key] = data
        return data

    def snapshot(self, firm_id, client_id, start_date, end_date) -> LedgerSnapshot:
        b = self._base(firm_id, client_id)
        entries_by_id = b["entries_by_id"]
        in_range = [e for e in entries_by_id.values() if _in_range(e.entry_date, start_date, end_date)]
        in_range.sort(key=lambda e: e.entry_date)

        invoices = b["invoices"]
        receipts = b["receipts"]
        credit_notes = b["credit_notes"]
        bills = b["bills"]
        payments = b["payments"]

        return LedgerSnapshot(
            accounts=b["accounts"],
            entries_in_range=in_range,
            entries_by_id=entries_by_id,
            invoices=invoices,
            allocations_by_receipt=b["allocations_by_receipt"],
            credit_notes=credit_notes,
            bills=bills,
            receipt_by_journal={r.journal_entry_id: r for r in receipts.values() if r.journal_entry_id},
            payment_by_journal={p.journal_entry_id: p for p in payments if p.journal_entry_id},
            invoice_by_journal={i.journal_entry_id: i for i in invoices.values() if i.journal_entry_id},
            bill_by_journal={b2.journal_entry_id: b2 for b2 in bills.values() if b2.journal_entry_id},
            creditnote_by_journal={c.journal_entry_id: c for c in credit_notes if c.journal_entry_id},
        )

    # ── scoped fetches ────────────────────────────────────────────────────────

    def _accounts(self, firm_id, client_id) -> dict[str, Account]:
        def run(select_cols: str):
            q = self.db.table("chart_of_accounts").select(select_cols).eq("firm_id", firm_id)
            # `chart_of_accounts.client_id` NULL is a FIRM-LEVEL account, which
            # every client of that firm may legitimately post to — so it is
            # included whichever way the scope narrows, and _scope (which does
            # not know that) is not the helper for this one.
            if client_id:
                q = q.or_(f"client_id.eq.{client_id},client_id.is.null")
            elif self.allowed_client_ids is not None:
                ids = ",".join(sorted(self.allowed_client_ids))
                q = q.or_(f"client_id.in.({ids}),client_id.is.null") if ids else q.is_("client_id", "null")
            return q.execute().data or []

        rows = None
        # Use system_account_key when present; tolerate its absence pre-migration.
        if self._has_system_key is not False:
            try:
                rows = run(self._BASE_ACCOUNT_COLS + ", system_account_key")
                self._has_system_key = True
            except Exception as e:  # noqa: BLE001 — re-raised unless it's the missing column
                if not _is_missing_column_error(e, "system_account_key"):
                    raise
                self._has_system_key = False
                _logger.warning(
                    "chart_of_accounts.system_account_key not found — falling back to "
                    "name-based control-account resolution until migration 092 is applied."
                )
        if rows is None:
            rows = run(self._BASE_ACCOUNT_COLS)

        return {
            r["id"]: Account(
                id=r["id"], code=r.get("account_code", ""), name=r.get("account_name", ""),
                type=r.get("account_type", ""), subtype=r.get("account_subtype"),
                schedule_iii_mapping=r.get("schedule_iii_mapping"),
                # .get() yields None when the column is absent → resolver name fallback.
                system_key=r.get("system_account_key"),
            )
            for r in rows
        }

    def _fetch_all(self, make_query, key: str = "id", max_retries: int = 3,
                   stats: Optional[dict] = None) -> list[dict]:
        """Fetch EVERY matching row via KEYSET (cursor) paging over `key`, so results
        are never silently capped at PostgREST's ~1000-row limit (audit C6).
        `make_query` must return a fresh builder with NO order of its own (the
        shared pager orders by `key`; an order here too was sent as `id,id`), and
        its select MUST include `key` so the next page's cursor can be read from
        the last row. The read is STRICT: a page cap or a row without the key
        raises rather than returning part of the ledger to a financial statement.

        KEYSET, not OFFSET — this is the fix for the report timeout (2026-07-18).
        With OFFSET, page k must re-scan (and, because journal_lines is embedded,
        RE-RUN the per-row line-aggregate for) all k*_PAGE preceding rows, so
        paging the whole ledger is O(entries^2): for a 12.8k-entry client the embed
        aggregate ran ~91k times instead of ~12.8k, and the deep pages tripped the
        database statement timeout (pg_stat_statements showed this exact query at
        mean 3.2s / max 8.0s). Keyset makes every page a bounded `WHERE key > :cursor
        ... LIMIT _PAGE` seek that touches only its own _PAGE rows regardless of
        depth, so total work is linear and no single page can time out. The partial
        index idx_journal_entries_firm_client_posted_id (migration 229) serves the
        (firm_id, client_id, id) seek directly.

        Paging is sequential (each cursor comes from the previous page's last row),
        which also cuts the concurrent DB load that the old 6-wide offset batch
        added to the contention. End-of-data is a short page (< _PAGE) — the
        genuine signal, NEVER an assumed PostgREST row count, which can be
        unreliable alongside an embedded relation and would silently truncate a
        financial report rather than just be slow.

        `stats`: optional out-parameter, filled with {"pages", "rows", "seconds"}.
        Page COUNT is the number that matters when a report is slow — this pages
        sequentially by design (see above), so wall-clock is roughly pages ×
        round-trip, and "is it a big query or a lot of small ones?" is otherwise
        unanswerable from the outside. Costs nothing when not passed."""
        started = time.monotonic()
        # The shared pager (POST-A-045), with this source's page size and its retry: confirmed in production, for a client with 12k+
        # posted entries one page hit a transient PostgREST 500 while every other page, and the SAME page moments later, succeeded, and
        # before the retry that one failure aborted the whole report, which the screen rendered as "no posted journal entries"
        # (indistinguishable from an empty ledger). `core.db_paging._read_page` asks a failed page again, up to `max_retries` times in
        # all, with the back-off this method used to carry, and raises the last failure.
        counted: dict = {}
        out = fetch_all(make_query, key, label="reporting.ledger_source", stats=counted, page_size=self._PAGE, retries=max_retries,
                        strict=True)
        if stats is not None:
            stats["pages"] = counted.get("pages", 0)
            stats["rows"] = len(out)
            stats["seconds"] = time.monotonic() - started
        return out

    def _entries(self, firm_id, client_id, date_from: Optional[str] = None,
                 date_to: Optional[str] = None, account_id: Optional[str] = None,
                 stats: Optional[dict] = None) -> dict[str, JournalEntry]:
        """Posted, non-deleted entries for a tenant. date_from/date_to (inclusive
        entry_date bounds) are used by the passbook read path to pull only the one
        or two partial edge months it needs; unbounded (the default) is the full
        history the legacy report path and the backfill use.

        account_id (optional): restrict to entries that TOUCH this one account, with
        only that account's lines embedded (an INNER-join filter on journal_lines).
        The per-account ledger uses this to read a fraction of the ledger instead of
        the client's entire posted history — builders.ledger filters by account_id
        anyway, so the result is identical, just far cheaper."""
        def entry_cols(with_rev: bool, with_ccy: bool) -> str:
            line_cols = self._BASE_LINE_COLS + ((", " + self._LINE_CURRENCY_COLS) if with_ccy else "")
            # !inner → only parent entries that HAVE a line for `account_id`; the
            # embed filter below also trims the embedded lines to that account.
            embed = f"journal_lines!inner({line_cols})" if account_id else f"journal_lines({line_cols})"
            cols = self._ENTRY_SCALAR_COLS + f", {embed}"
            return cols + (", reversal_of" if with_rev else "")

        def make_q(with_rev: bool, with_ccy: bool):
            q = (self.db.table("journal_entries").select(entry_cols(with_rev, with_ccy))
                 .eq("firm_id", firm_id).eq("is_posted", True).is_("deleted_at", "null"))
            q = self._scope(q, client_id)
            if account_id:
                q = q.eq("journal_lines.account_id", account_id)   # embedded-resource filter
            if date_from:
                q = q.gte("entry_date", date_from)
            if date_to:
                q = q.lte("entry_date", date_to)
            return q   # no order here: the shared pager orders by the key it seeks on (id)

        # Probe reversal_of (migration 055) and the FX line memo (migration 147)
        # independently; on a missing column, disable that probe and retry. This
        # tolerates ANY subset of those additive migrations being applied, so the
        # ledger runs everywhere and only gains foreign visibility where the columns
        # exist (base amounts are always read).
        want_rev = self._has_reversal_of is not False
        want_ccy = self._has_line_currency is not False
        rows = None
        while rows is None:
            try:
                rows = self._fetch_all(lambda want_rev=want_rev, want_ccy=want_ccy: make_q(want_rev, want_ccy), stats=stats)
                if want_rev:
                    self._has_reversal_of = True
                if want_ccy:
                    self._has_line_currency = True
            except Exception as e:  # noqa: BLE001 — re-raised unless it's a known missing column
                if want_ccy and any(_is_missing_column_error(e, c) for c in
                                    ("txn_currency", "txn_debit", "txn_credit", "exchange_rate")):
                    self._has_line_currency = False
                    want_ccy = False
                    _logger.warning(
                        "journal_lines FX columns not found — General Ledger shows base "
                        "(INR) only until multi-currency migration 147 is applied."
                    )
                elif want_rev and _is_missing_column_error(e, "reversal_of"):
                    self._has_reversal_of = False
                    want_rev = False
                    _logger.warning(
                        "journal_entries.reversal_of not found — treating all entries as "
                        "non-reversals until migration 055 is applied."
                    )
                else:
                    raise

        out: dict[str, JournalEntry] = {}
        for r in rows:
            lines = tuple(
                JournalLine(
                    l["account_id"], int(l.get("debit_paise", 0) or 0),
                    int(l.get("credit_paise", 0) or 0),
                    # Optional foreign memo — None for INR / un-migrated rows.
                    txn_currency=l.get("txn_currency"),
                    txn_debit=(int(l["txn_debit"]) if l.get("txn_debit") is not None else None),
                    txn_credit=(int(l["txn_credit"]) if l.get("txn_credit") is not None else None),
                    exchange_rate=(str(l["exchange_rate"]) if l.get("exchange_rate") is not None else None),
                )
                for l in (r.get("journal_lines") or [])
            )
            out[r["id"]] = JournalEntry(
                id=r["id"], entry_date=r["entry_date"], client_id=r.get("client_id", ""),
                firm_id=r.get("firm_id", ""), entry_type=r.get("entry_type", ""),
                # .get() yields None when the column is absent → entry treated as non-reversal.
                lines=lines, reversal_of=r.get("reversal_of"),
                reference_no=r.get("reference_no"), voucher_no=r.get("voucher_no"), narration=r.get("narration"),
                created_at=r.get("created_at"),
                # The document behind the entry — read by builders.ledger only.
                source_type=r.get("source_type"),
                source_id=(str(r["source_id"]) if r.get("source_id") is not None else None),
            )
        if stats is not None:
            # journal_lines rides along EMBEDDED in each entry row, so the line
            # count — not the entry count — is what the response actually
            # carried. A client with few entries but many lines each costs the
            # same as one with many entries, and only this number shows it.
            stats["lines"] = sum(len(e.lines) for e in out.values())
        return out

    # ── The cash flow statement's own facts (the fallback's; the SQL function reads them itself) ──

    def _capital_entries(self, firm_id, client_id) -> dict[str, str]:
        """The entries that moved a bill's cost to a fixed asset or to work in progress, each with its bill."""
        rows = self._fetch_all(lambda: self._scope(
            self.db.table("fixed_assets").select("id, purchase_bill_id, journal_entry_id")
                .eq("firm_id", firm_id).eq("acquisition_mode", "from_bill").is_("deleted_at", "null"), client_id))
        rows += self._fetch_all(lambda: self._scope(
            self.db.table("cwip_additions").select("id, purchase_bill_id, journal_entry_id")
                .eq("firm_id", firm_id).eq("acquisition_mode", "from_bill").is_("deleted_at", "null"), client_id))
        return {r["journal_entry_id"]: r["purchase_bill_id"] for r in rows if r.get("journal_entry_id") and r.get("purchase_bill_id")}

    def _capital_cost(self, firm_id, client_id, accounts, bank_ids) -> dict[str, dict[str, int]]:
        """By bill, then by the asset's ledger: how much of the bill became a fixed asset, read from the ledger."""
        asset_ledgers = [aid for aid, a in accounts.items()
                         if aid not in bank_ids and _classify_activity(a) == "investing" and _funds_kind(a) is None]
        # The ledgers are this firm's own, and only this client's bills are looked up below, so a line of another client on a shared ledger
        # is read and belongs to no bill here.
        lines = fetch_all_in(
            lambda: self.db.table("journal_lines").select("id, journal_entry_id, account_id, debit_paise, credit_paise"),
            "account_id", asset_ledgers, label="reporting.cash_flow.asset_lines")
        bill_of = self._capital_entries(firm_id, client_id)
        own = fetch_all_in(
            lambda: self._scope(self.db.table("purchase_bills").select("id, journal_entry_id").eq("firm_id", firm_id), client_id),
            "journal_entry_id", {ln["journal_entry_id"] for ln in lines}, label="reporting.cash_flow.bills_by_entry")
        bill_of.update({b["journal_entry_id"]: b["id"] for b in own})
        cost: dict[str, dict[str, int]] = {}
        for ln in lines:
            bill = bill_of.get(ln["journal_entry_id"])
            if bill:
                held = cost.setdefault(bill, {})
                held[ln["account_id"]] = held.get(ln["account_id"], 0) + int(ln.get("debit_paise") or 0) - int(ln.get("credit_paise") or 0)
        kept = {bill: {a: p for a, p in held.items() if p > 0} for bill, held in cost.items()}
        return {bill: held for bill, held in kept.items() if held}

    def _capital_payments(self, firm_id, client_id, bill_ids) -> tuple[CapitalPayment, ...]:
        """The live payments against those bills, in both shapes a payment records its bills in."""
        shared = fetch_all_in(lambda: self.db.table("purchase_payment_allocations").select("id, purchase_payment_id"),
                              "purchase_bill_id", bill_ids, label="reporting.cash_flow.shares_of_bills")

        def payments_where(column: str, values) -> list[dict]:
            return fetch_all_in(
                lambda: self._scope(self.db.table("purchase_payments").select(
                    "id, journal_entry_id, purchase_bill_id, amount_paise, discount_paise, is_reversed").eq("firm_id", firm_id), client_id),
                column, values, label="reporting.cash_flow.payments")

        rows = payments_where("purchase_bill_id", bill_ids) + payments_where("id", {a["purchase_payment_id"] for a in shared})
        payments = {p["id"]: p for p in rows if p.get("journal_entry_id") and not p.get("is_reversed")}
        split: dict[str, list[tuple[str, int]]] = {}
        for a in fetch_all_in(
                lambda: self.db.table("purchase_payment_allocations")
                    .select("id, purchase_payment_id, purchase_bill_id, allocated_paise, is_voided"),
                "purchase_payment_id", payments, label="reporting.cash_flow.shares_of_payments"):
            if not a.get("is_voided"):
                split.setdefault(a["purchase_payment_id"], []).append((a["purchase_bill_id"], int(a["allocated_paise"] or 0)))
        out = []
        for pid, p in payments.items():
            if pid in split:
                whole = int(p.get("amount_paise") or 0) + int(p.get("discount_paise") or 0)
                out.append(CapitalPayment(p["journal_entry_id"], whole, tuple(split[pid])))
            elif p.get("purchase_bill_id"):
                out.append(CapitalPayment(p["journal_entry_id"], 1, ((p["purchase_bill_id"], 1),)))
        return tuple(out)

    def cash_flow_facts(self, firm_id, client_id, accounts, bank_ids) -> CashFlowFacts:
        cost = self._capital_cost(firm_id, client_id, accounts, bank_ids)
        bills = fetch_all_in(
            lambda: self._scope(self.db.table("purchase_bills").select("id, total_paise").eq("firm_id", firm_id), client_id),
            "id", cost, label="reporting.cash_flow.bill_prices")
        restated = self._fetch_all(lambda: self._scope(
            self.db.table("fx_revaluations").select("id, journal_entry_id, reversal_entry_id")
                .eq("firm_id", firm_id).eq("item_type", "bank"), client_id))
        return CashFlowFacts(
            capital_cost=cost, bill_price={b["id"]: int(b.get("total_paise") or 0) for b in bills},
            payments=self._capital_payments(firm_id, client_id, cost),
            revaluations=frozenset(r[k] for r in restated for k in ("journal_entry_id", "reversal_entry_id") if r.get(k)))

    # ── Passbook read path (reporting perf) ────────────────────────────────────
    def fetch_buckets(self, firm_id, client_id,
                      stats: Optional[dict] = None) -> dict[tuple[str, str], tuple[int, int]]:
        """Read a client's monthly buckets from account_period_balances — the
        small, time-bounded table that replaces replaying all history. Keys are
        ('account_id', 'YYYY-MM-01') to match balance_cache.build_buckets."""
        rows = self._fetch_all(lambda: (
            self.db.table("account_period_balances")
            .select("id, account_id, period_month, debit_paise, credit_paise")
            .eq("firm_id", firm_id).eq("client_id", client_id)
        ), stats=stats)
        return {
            (r["account_id"], str(r["period_month"])[:10]):
                (int(r.get("debit_paise", 0) or 0), int(r.get("credit_paise", 0) or 0))
            for r in rows
        }

    def fetch_edge_month_entries(self, firm_id, client_id, start, end) -> list[JournalEntry]:
        """Fetch the raw posted entries for ONLY the partial edge months of a
        window — the month of `start` when it isn't the 1st, and the month of
        `end` when it isn't the month's last day. These are the months the whole-
        month buckets can't represent exactly, so the passbook replays them from
        raw. At most two calendar months regardless of history depth; empty for a
        month-aligned window (a financial year, a calendar month, a quarter)."""
        from .balance_cache import _is_month_first, _is_month_last  # local: avoid cycle at import

        def _month_bounds(iso_date: str) -> tuple[str, str]:
            import calendar as _cal
            y, m = int(iso_date[:4]), int(iso_date[5:7])
            return f"{y:04d}-{m:02d}-01", f"{y:04d}-{m:02d}-{_cal.monthrange(y, m)[1]:02d}"

        ranges: list[tuple[str, str]] = []
        if start is not None and not _is_month_first(start):
            ranges.append(_month_bounds(start))
        if end is not None and not _is_month_last(end):
            eb = _month_bounds(end)
            if eb not in ranges:
                ranges.append(eb)
        out: list[JournalEntry] = []
        for mfrom, mto in ranges:
            out.extend(self._entries(firm_id, client_id, date_from=mfrom, date_to=mto).values())
        return out

    def _invoices(self, firm_id, client_id) -> dict[str, Invoice]:
        def make_q():
            q = self.db.table("client_sales_invoices").select(
                "id, total_paise, journal_entry_id").eq("firm_id", firm_id)
            q = self._scope(q, client_id)
            return q
        # Paged (task #221, same audit C6 class as _entries): unpaged, this
        # silently dropped invoices past PostgREST's ~1000-row cap for any
        # client with a large sales history, corrupting cash-basis revenue
        # recognition and the Cash Flow Statement's entry classification.
        rows = self._fetch_all(make_q)
        return {r["id"]: Invoice(r["id"], int(r.get("total_paise", 0) or 0),
                                 r.get("journal_entry_id")) for r in rows}

    def _receipts(self, firm_id, client_id) -> dict[str, Receipt]:
        def make_q():
            q = self.db.table("receipts").select(
                "id, amount_paise, tds_paise, journal_entry_id").eq("firm_id", firm_id)
            q = self._scope(q, client_id)
            return q
        rows = self._fetch_all(make_q)
        return {r["id"]: Receipt(r["id"], r.get("journal_entry_id"),
                                 int(r.get("amount_paise", 0) or 0),
                                 int(r.get("tds_paise", 0) or 0)) for r in rows}

    def _allocations(self, receipt_ids) -> dict[str, list[ReceiptAllocation]]:
        out: dict[str, list[ReceiptAllocation]] = {}
        if not receipt_ids:
            return out
        # Chunked (PostgREST .in_() with thousands of receipt ids risks the
        # request URL/payload limit) AND paged per chunk (task #221) — a client
        # with many multi-invoice receipts can have >1000 allocation rows even
        # with far fewer receipts.
        all_rows: list[dict] = []
        for i in range(0, len(receipt_ids), 200):
            chunk = receipt_ids[i:i + 200]

            def make_q(chunk=chunk):
                return (self.db.table("receipt_allocations")
                        .select("id, receipt_id, sales_invoice_id, allocated_paise, taken_back_on")
                        .in_("receipt_id", chunk))
            all_rows.extend(self._fetch_all(make_q))
        for r in all_rows:
            if r.get("taken_back_on"):
                continue                # the invoice is open by it again, and the money is the customer's advance (POST-A-969)
            out.setdefault(r["receipt_id"], []).append(ReceiptAllocation(
                r["receipt_id"], r["sales_invoice_id"], int(r.get("allocated_paise", 0) or 0)))
        return out

    def _credit_notes(self, firm_id, client_id) -> list[CreditNote]:
        def make_q():
            q = self.db.table("credit_notes").select(
                "id, sales_invoice_id, journal_entry_id").eq("firm_id", firm_id)
            q = self._scope(q, client_id)
            return q
        rows = self._fetch_all(make_q)
        return [CreditNote(r["id"], r.get("sales_invoice_id"), r.get("journal_entry_id")) for r in rows]

    def _bills(self, firm_id, client_id) -> dict[str, Bill]:
        def make_q():
            q = self.db.table("purchase_bills").select(
                "id, total_paise, journal_entry_id").eq("firm_id", firm_id)
            q = self._scope(q, client_id)
            return q
        rows = self._fetch_all(make_q)
        return {r["id"]: Bill(r["id"], int(r.get("total_paise", 0) or 0),
                              r.get("journal_entry_id")) for r in rows}

    def _payments(self, firm_id, client_id) -> list[Payment]:
        def make_q():
            q = self.db.table("purchase_payments").select(
                "id, purchase_bill_id, amount_paise, journal_entry_id").eq("firm_id", firm_id)
            q = self._scope(q, client_id)
            return q
        rows = self._fetch_all(make_q)
        return [Payment(r["id"], r.get("purchase_bill_id"), r.get("journal_entry_id"),
                        int(r.get("amount_paise", 0) or 0)) for r in rows]

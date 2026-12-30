"""
ReportingService — single backend entry point for Trial Balance, P&L and
Balance Sheet on BOTH accrual and cash bases.

Accrual and cash are computed by identical builder code over the same scoped
ledger; only the line stream differs (cash runs the CashBasisProjector). This
removes the prior split-brain where accrual read live data and cash read a mock.

Compliance: IT Act §145 / §44AA (method of accounting), Companies Act §128
(accrual for statutory accounts). Cash basis is management reporting only and
never affects GST returns (CGST Act) or any filing calculation.
"""
from __future__ import annotations

import logging
import time
from contextlib import contextmanager
from datetime import date, datetime, timedelta
from typing import Iterator, Optional, cast

from core.db_paging import fetch_all
from core.env import env_or_default
from core.ist_clock import fy_bounds, ist_fy_label, ist_today

from . import balance_cache
from . import builders
from . import schedule_iii as schedule_iii_builder
from .model import ProjectedLine
from .projector import CashBasisProjector
from .resolver import AccountResolver
from .sources import InMemoryLedgerSource, LedgerSource, SupabaseLedgerSource

_logger = logging.getLogger("caflow.reporting.service")


def _passbook_mode() -> str:
    """Reporting passbook rollout switch (env REPORTING_PASSBOOK_MODE):
      off    — legacy full-history replay only.
      shadow — serve the legacy result, ALSO compute via the passbook and compare,
               logging any mismatch. Proves equivalence on real traffic with no
               user-facing risk before flipping.
      on     — serve the fast passbook result (falling back to legacy if the fast
               path errors, so a missing/stale cache degrades to slow, never wrong).
    Applies to ACCRUAL Trial Balance / P&L / Balance Sheet AND the Cash Flow
    Statement, and only when the report is scoped to ONE client (the buckets are
    per-client — see _passbook_applicable). Cash basis and the ledger drill-down
    always use the legacy engine.

    Cash Flow joined the list later than the other three: it uses the buckets
    only for opening and closing cash (cumulative per-account sums as of a date,
    which is exactly what a bucket is), while the statement body still reads raw
    posted entries — now bounded to the reporting window instead of all history.

    DEFAULTS TO "on": the buckets are backfilled + trigger-maintained and were
    verified paise-identical to the raw ledger, and the legacy fall-back makes
    "on" safe. The default lives here (not only in render.yaml) because the host's
    blueprint does not auto-apply env-var changes — a code default deploys
    reliably, whereas the env var would sit unapplied. Tests force "off" via
    conftest (their fake DBs have no buckets); an explicit env var still wins."""
    m = env_or_default("REPORTING_PASSBOOK_MODE", "on").lower()
    return m if m in ("off", "shadow", "on") else "on"


def _log_shadow_mismatch(ctx: tuple, legacy_out: dict, fast_out: dict) -> None:
    diffs = {
        k: {"legacy": legacy_out.get(k), "fast": fast_out.get(k)}
        for k in (set(legacy_out) | set(fast_out))
        if isinstance(legacy_out.get(k), int) and legacy_out.get(k) != fast_out.get(k)
    }
    _logger.error("PASSBOOK SHADOW MISMATCH %s — top-level int diffs=%s "
                  "(also check line-level rows)", ctx, diffs or "none-at-top-level")


def _fy_start(today: date | None = None) -> str:
    today = today or ist_today()
    return date(today.year if today.month >= 4 else today.year - 1, 4, 1).isoformat()


def _day_before(iso: str) -> str:
    from datetime import timedelta
    return (date.fromisoformat(iso[:10]) - timedelta(days=1)).isoformat()


def _preceding_period(start: str, end: str) -> tuple[str, str]:
    """The immediately preceding reporting period — Schedule III General
    Instructions para 5's "corresponding amounts".

    A period of the same LENGTH ending the day before this one starts, rather
    than "the same dates a year earlier". They are the same thing for a full
    financial year, and they are not for a stub period: a company incorporated
    in November has a first reporting period of five months, and its
    comparative — once it has one — is the five months before, not twelve.
    """
    s = date.fromisoformat(start[:10])
    e = date.fromisoformat(end[:10])
    p_end = s - timedelta(days=1)
    p_start = p_end - (e - s)
    return p_start.isoformat(), p_end.isoformat()


def _has_any_amount(pl: dict, bs: dict) -> bool:
    """Whether a period has anything in it at all.

    A client's first year on the platform has a preceding period of all zeros,
    and presenting that as a comparative column asserts the business had nil
    against every caption last year. Para 5 excepts the first financial
    statements after incorporation, and this is the same case.
    """
    for group in ("revenue", "operating_expenses", "cost_of_sales"):
        if any(ln.get("amount_paise") for ln in pl.get(group, {}).get("lines", [])):
            return True
    for key in ("assets", "liabilities", "equity"):
        for section in bs.get(key, []):
            if any(ln.get("balance_paise") for ln in section.get("lines", [])):
                return True
    return False


@contextmanager
def _timed(sink: dict, name: str) -> Iterator[None]:
    """Record a phase's wall-clock into `sink`. `finally`, so a phase that raises
    still records what it spent before failing — a timing that vanishes on the
    error path is missing exactly when it is most wanted."""
    started = time.monotonic()
    try:
        yield
    finally:
        sink[name] = time.monotonic() - started


def _bank_total(lines, bank_ids) -> int:
    """Cash/bank balance (integer paise — never float) from a projected line
    stream. One function so the legacy replay and the passbook path cannot drift
    on the summation itself; only the line SOURCE differs between them, which is
    what test_cash_flow_passbook_equivalence pins."""
    return sum(l.debit_paise - l.credit_paise for l in lines if l.account_id in bank_ids)


class ReportingService:
    def __init__(self, source: LedgerSource):
        self.source = source
        # Per-instance memo for the "All Clients" passbook path (see
        # _firm_wide_accounts_and_buckets): a fresh ReportingService is built
        # per request, and schedule_iii() alone calls profit_loss/balance_sheet
        # up to FOUR times (current + prior period) for the same firm, so this
        # keeps the client-scope resolution and bucket sum to one read per
        # request rather than one per call.
        self._firm_wide_cache: dict[str, tuple[dict, dict]] = {}

    def _lines(self, snapshot, basis: str) -> list[ProjectedLine]:
        if basis == "cash":
            resolver = AccountResolver(snapshot.accounts)
            return CashBasisProjector(snapshot, resolver).project()
        # Accrual: the posted ledger as-is.
        return [
            ProjectedLine(ln.account_id, ln.debit_paise, ln.credit_paise)
            for entry in snapshot.entries_in_range
            for ln in entry.lines
        ]

    # ── Passbook (fast accrual) plumbing ───────────────────────────────────────
    def _passbook_applicable(self, basis: str, client_id: Optional[str]) -> bool:
        """
        client_id is REQUIRED, and its absence is not a detail — it was a
        wrong-numbers bug.

        account_period_balances.client_id is NOT NULL, so the buckets are
        strictly per-client, and fetch_buckets filters .eq("client_id", ...).
        A firm-wide report (client_id=None — every router here treats that as
        "all clients", and _entries/_accounts honour it by simply not filtering)
        therefore matched NO buckets and produced a report of ZEROES, while the
        legacy replay for the same request returned the real figures.

        Silently, too: an empty bucket set raises nothing, so _serve's fallback
        never fired and "on" mode served the empty result as if it were the
        answer. Found by testing firm-wide Trial Balance against its own legacy
        path — 0 versus 138000 on the fixtures.

        Serving a firm-wide report from per-client buckets would mean summing
        every client's buckets, which is a different query and a different
        correctness argument. Until someone needs it, the honest gate is to fall
        back to the replay: slower for a report nothing in the app currently
        asks for, and right.
        """
        return (basis == "accrual" and client_id is not None
                and _passbook_mode() != "off"
                and isinstance(self.source, SupabaseLedgerSource))

    def _passbook_lines(self, firm_id, client_id, start, end, buckets):
        """ProjectedLines for [start, end] from ALREADY-FETCHED buckets plus at
        most two partial edge months. Split out from _passbook_accrual_lines so a
        caller needing two different windows (cash flow: opening and closing cash)
        pays for the bucket read once — and, more importantly, so both windows go
        through exactly the same arithmetic."""
        edge = self._ledger().fetch_edge_month_entries(firm_id, client_id, start, end)
        return balance_cache.project_lines(buckets, start, end, edge)

    def _passbook_accrual_lines(self, firm_id, client_id, start, end):
        """Accrual accounts + ProjectedLines for [start, end] read from the
        passbook (small buckets + at most two edge months) instead of the full
        posted history."""
        accounts = self._ledger()._accounts(firm_id, client_id)
        buckets = self._ledger().fetch_buckets(firm_id, client_id)
        return accounts, self._passbook_lines(firm_id, client_id, start, end, buckets)

    # ── Passbook, "All Clients" (sweep-accounting-hub-2-06) ─────────────────────
    def _firm_wide_passbook_applicable(self, basis: str) -> bool:
        """Whether an 'All Clients' accrual report (client_id=None) may sum
        account_period_balances across every client the caller may read,
        instead of the legacy path replaying every one of those clients' whole
        posted history — the read CLAUDE.md's Reporting Performance section
        forbids, and the one the Schedule III 'All Clients' view hit directly:
        FOUR full-history replays (P&L, Balance Sheet, and their prior-period
        comparatives), one per every client in the firm, on every load.

        Deliberately a SEPARATE gate from _passbook_applicable rather than
        relaxing its `client_id is not None` requirement: that gate is read by
        trial_balance, period_net_by_account, cash_flow and multi_year_trend
        too, and those still call fetch_buckets/`_accounts` with a single
        concrete client_id — teaching THEM client_id=None would ask
        fetch_buckets to filter `.eq("client_id", None)`, which is the exact
        bug test_passbook_firm_wide_scope.py exists to keep closed. Only
        profit_loss/balance_sheet gained the firm-wide aggregate, because
        schedule_iii is the only caller asking for one."""
        return (basis == "accrual" and _passbook_mode() != "off"
                and isinstance(self.source, SupabaseLedgerSource))

    def _ledger(self) -> SupabaseLedgerSource:
        """The source, where one of the two gates above has said it is the real ledger (or the caller has just asked)."""
        return cast(SupabaseLedgerSource, self.source)

    def _firm_wide_buckets(self, firm_id: str) -> dict[tuple[str, str], tuple[int, int]]:
        """Every account_period_balances row for this firm, restricted to the
        caller's own assignment scope where the source carries one
        (`self.source.allowed_client_ids` — an Executive or Manager) and left
        unrestricted where it does not (a firm-wide role, e.g. a Partner — see
        core.authz.effective_client_ids and LedgerSource's own docstring),
        summed per (account_id, period_month) — ONE bounded, paged read
        (core.db_paging.fetch_all, never a private re-implementation) rather
        than one query per client, because account_period_balances.client_id
        is NOT NULL (migration 227) and every one of the firm's own buckets a
        Partner may see is exactly the buckets matching `firm_id` alone.

        SUMMED rather than merged on (account_id, period_month) alone:
        chart_of_accounts allows a firm-level account (client_id IS NULL
        there) that several of the firm's clients post to, so two clients can
        each hold their own bucket for the same account and the same month —
        two real amounts of activity, not a collision to resolve one way."""
        source = self._ledger()
        db, allowed = source.db, source.allowed_client_ids

        def make_query():
            q = (db.table("account_period_balances")
                 .select("id, account_id, period_month, debit_paise, credit_paise")
                 .eq("firm_id", firm_id))
            if allowed is not None:
                q = q.in_("client_id", sorted(allowed))
            return q

        rows = fetch_all(make_query, label="reporting.schedule_iii_all_clients")
        out: dict[tuple[str, str], tuple[int, int]] = {}
        for r in rows:
            key = (r["account_id"], str(r["period_month"])[:10])
            d, c = out.get(key, (0, 0))
            out[key] = (d + int(r.get("debit_paise", 0) or 0),
                       c + int(r.get("credit_paise", 0) or 0))
        return out

    def _firm_wide_accounts_and_buckets(self, firm_id: str) -> tuple[dict, dict]:
        """Accounts + summed buckets for every client this caller may read,
        memoized per firm for the life of this ReportingService instance — see
        the memo's own docstring on __init__ for why that matters here."""
        cached = self._firm_wide_cache.get(firm_id)
        if cached is not None:
            return cached
        result = (self._ledger()._accounts(firm_id, None), self._firm_wide_buckets(firm_id))
        self._firm_wide_cache[firm_id] = result
        return result

    def _firm_wide_passbook_lines(self, firm_id: str, start: Optional[str], end: str):
        """Accounts + ProjectedLines for [start, end], summed across every
        client this caller may read, from the passbook — the firm-wide twin of
        _passbook_accrual_lines."""
        accounts, buckets = self._firm_wide_accounts_and_buckets(firm_id)
        return accounts, self._passbook_lines(firm_id, None, start, end, buckets)

    def _serve(self, ctx: tuple, fast, legacy):
        """Route a report through the passbook according to the rollout mode.
        `on` serves fast (legacy fallback on error); `shadow` serves legacy but
        computes fast and compares."""
        mode = _passbook_mode()
        if mode == "on":
            try:
                return fast()
            except Exception as e:  # a missing/stale cache must degrade to slow, never wrong
                _logger.error("passbook fast path failed %s — falling back to legacy: %s", ctx, e)
                return legacy()
        legacy_out = legacy()          # shadow: the trusted result is what we serve
        try:
            fast_out = fast()
            if fast_out != legacy_out:
                _log_shadow_mismatch(ctx, legacy_out, fast_out)
        except Exception as e:  # shadow compute must never affect the served result
            _logger.error("passbook shadow compute failed %s: %s", ctx, e)
        return legacy_out

    #: Why a cash-basis trial balance cannot be struck for a PERIOD. Named
    #: rather than silently ignored: a caller who asked for one year and got
    #: every year would have no way to tell.
    CASH_PERIOD_GAP = (
        "A cash-basis trial balance is shown inception-to-date. The cash view is "
        "produced by transforming the whole ledger — a receipt in this period "
        "settles an invoice raised in another, and the transformation spans both "
        "— so it cannot be split into an opening balance and a period's movement "
        "without counting those settlements twice. Switch to accrual for a "
        "period trial balance."
    )

    def trial_balance(self, firm_id: str, client_id: Optional[str],
                      as_of_date: Optional[str], basis: str = "accrual",
                      start_date: Optional[str] = None) -> dict:
        """Inception-to-date, or — with `start_date` — a period trial balance.

        ACC-08. Without a start every line since the books began is summed, which
        is right for the balance-sheet accounts and wrong for the Profit and Loss
        ones, and stays wrong for ever because this product posts no closing
        entries. See builders.trial_balance for what the period form does and why
        it needs a brought-forward row.

        TWO WINDOWS, ONE FETCH. The opening figures come from [inception,
        start), the movement from [start, as_of], and on the fast path both are
        projected from the SAME bucket read — which is what `_passbook_lines`
        was split out of `_passbook_accrual_lines` to allow (its docstring names
        cash flow's opening-and-closing cash as the first such caller). Adding a
        period must not add a Mumbai round trip to a report that already has
        one.
        """
        as_of = as_of_date or ist_today().isoformat()
        # Cash basis cannot answer a period — see CASH_PERIOD_GAP. Dropped to
        # None HERE, once, so neither path below has to remember.
        gap = self.CASH_PERIOD_GAP if (start_date and basis == "cash") else None
        start = None if gap else start_date
        opening_end = _day_before(start) if start else None

        def with_gap(out: dict) -> dict:
            if gap:
                out["period_gap"] = gap
            return out

        def legacy():
            snap = self.source.snapshot(firm_id, client_id, start, as_of)
            opening = (self.source.snapshot(firm_id, client_id, None, opening_end)
                       if start else None)
            # Project the lines FIRST — before copying snap.accounts. On cash
            # basis, CashBasisProjector registers a synthetic control account
            # (e.g. "__advance_to_vendors__") into snap.accounts as a SIDE
            # EFFECT of projecting, via _ensure_synthetic, whenever the chart
            # has no real one. `accounts = dict(snap.accounts)` used to run
            # BEFORE this call, so the copy handed to the builder never saw
            # the synthetic account get registered, and builders._acc's own
            # fallback for an unknown id (name=account_id) rendered the row
            # under the raw sentinel "__advance_to_vendors__" instead of
            # "Advance to Vendors". profit_loss/balance_sheet never had this:
            # both pass snap.accounts straight through rather than copying it,
            # so Python's left-to-right argument evaluation already ran the
            # projection (and its registration) before that argument is read.
            lines = self._lines(snap, basis)
            opening_lines = self._lines(opening, basis) if opening else None
            # The windowed snapshot's account map can miss an account that only
            # moved BEFORE the period; the opening one carries it.
            accounts = dict(snap.accounts)
            if opening:
                accounts = {**opening.accounts, **accounts}
            return with_gap(builders.trial_balance(
                lines, accounts, as_of, basis,
                opening_lines=opening_lines,
                start_date=start))

        if not self._passbook_applicable(basis, client_id):
            return legacy()

        def fast():
            accounts = self._ledger()._accounts(firm_id, client_id)
            buckets = self._ledger().fetch_buckets(firm_id, client_id)
            lines = self._passbook_lines(firm_id, client_id, start, as_of, buckets)
            opening_lines = (self._passbook_lines(firm_id, client_id, None, opening_end, buckets)
                             if start else None)
            return with_gap(builders.trial_balance(
                lines, accounts, as_of, "accrual",
                opening_lines=opening_lines, start_date=start))

        return self._serve(("trial_balance", firm_id, client_id, as_of, start), fast, legacy)

    def period_net_by_account(self, firm_id: str, client_id: Optional[str],
                              windows: list[tuple[str, str, str]],
                              basis: str = "accrual") -> dict:
        """Net movement per account for SEVERAL windows, from ONE bucket read.

        `windows` is [(label, start_iso, end_iso), ...]; the answer is
        {"accounts": {id: {code, name, type, subtype}},
         "net_paise": {label: {account_id: debit - credit}}}.

        WHY THIS EXISTS RATHER THAN N CALLS TO `trial_balance`. Budget-vs-actual
        wants the same accounts over the four quarters of a financial year.
        Four `trial_balance` calls would fetch the chart four times and the
        buckets four times — eight Singapore-to-Mumbai round trips for one
        screen — and `trial_balance`'s own docstring already states the rule
        this follows: "Adding a period must not add a Mumbai round trip to a
        report that already has one." Cash flow was the first caller to need
        two windows off one fetch, which is why `_passbook_lines` was split out
        of `_passbook_accrual_lines`; this is the same seam, used for N.

        WHAT CROSSES THE WIRE IS THE ANSWER, NOT THE LEDGER. The buckets are
        `account_period_balances` (migrations 227/228) — one row per account
        per month — so a client with 12,836 journal entries costs the same as
        one with ten. The browser used to do this itself, reading `journal_lines`
        joined to `journal_entries` once per quarter with no paging: PostgREST
        caps a response at ~1000 rows and reports nothing when it does, so on
        any real client every actual was silently truncated and every variance
        wrong (ACC-06).

        THE WINDOWS MUST BE MONTH-ALIGNED for the fast path to be exact, and
        the four quarters of an Indian financial year are — `core.ist_clock.
        fy_quarters` says so in its own docstring. A window that is not simply
        costs an edge-month replay, which `_passbook_lines` already handles, so
        this is a performance property and not a correctness one.
        """
        def net_from(lines) -> dict[str, int]:
            out: dict[str, int] = {}
            for ln in lines:
                out[ln.account_id] = (out.get(ln.account_id, 0)
                                      + ln.debit_paise - ln.credit_paise)
            return out

        def described(accounts: dict) -> dict:
            return {aid: {"account_code": a.code, "account_name": a.name,
                          "account_type": a.type, "account_subtype": a.subtype}
                    for aid, a in accounts.items()}

        def legacy():
            accounts: dict = {}
            nets: dict[str, dict[str, int]] = {}
            for label, start, end in windows:
                snap = self.source.snapshot(firm_id, client_id, start, end)
                # Later windows must not drop an account only the first saw.
                accounts = {**accounts, **snap.accounts}
                nets[label] = net_from(self._lines(snap, basis))
            return {"accounts": described(accounts), "net_paise": nets}

        if not self._passbook_applicable(basis, client_id):
            return legacy()

        def fast():
            accounts = self._ledger()._accounts(firm_id, client_id)
            buckets = self._ledger().fetch_buckets(firm_id, client_id)
            nets = {
                label: net_from(
                    self._passbook_lines(firm_id, client_id, start, end, buckets))
                for label, start, end in windows
            }
            return {"accounts": described(accounts), "net_paise": nets}

        return self._serve(("period_net_by_account", firm_id, client_id,
                            tuple(w[0] for w in windows)), fast, legacy)

    def ledger(self, firm_id: str, client_id: Optional[str], account_id: str,
               start_date: Optional[str] = None, end_date: Optional[str] = None,
               limit: Optional[int] = None, offset: int = 0) -> dict:
        """Per-account general ledger (accrual, posted-only). Opening balance
        carries forward from before `start`.

        PAGED, when a limit is given and there is a database. Restricting the
        fetch to one account already helped, but the drill-down still returned
        every line of it: measured on production, Trade Receivables for one
        client is 5,659 rows and 44 ms of Postgres. The database was never the
        cost — moving 5,659 rows to Singapore, walking them in Python and
        rendering them all was, to answer a question the reader satisfies with
        twenty.

        A ledger is the case CLAUDE.md's two prescribed shapes do not cover: its
        answer genuinely IS one row per transaction, so account_period_balances
        cannot serve it. What it can be is paged — and the running balance has
        to survive that, since row 101's depends on rows 1..100. public.
        account_ledger_page runs the window over the account's whole history and
        slices afterwards.

        builders.ledger remains the implementation for anything without a
        database — mock mode, local dev, the in-memory source the unit suite
        runs on — and tests/test_account_ledger_sql_parity_pg.py runs every
        scenario through both and asserts they are identical, so the two cannot
        drift.
        """
        start = start_date or _fy_start()
        end = end_date or ist_today().isoformat()

        def fallback() -> dict:
            # Read ONLY this account's posted entries (all dates — the opening
            # balance needs history strictly before `start`), not the client's
            # ENTIRE ledger. builders.ledger filters by account_id anyway, so the
            # result is identical, just far cheaper.
            if isinstance(self.source, SupabaseLedgerSource):
                accounts = self.source._accounts(firm_id, client_id)
                entries = self.source._entries(firm_id, client_id, account_id=account_id)
                return builders.ledger(entries, accounts, account_id, start, end)
            snap = self.source.snapshot(firm_id, client_id, start, end)
            return builders.ledger(snap.entries_by_id, snap.accounts, account_id, start, end)

        db = getattr(self.source, "db", None)
        if db is None or not client_id or limit is None:
            # No database (in-memory source), a firm-wide ledger, or a caller
            # that wants the whole thing: the function is per-client and paged,
            # and an unpaged caller is served by the builder exactly as before.
            return fallback()

        try:
            res = db.rpc("account_ledger_page", {
                "p_firm": firm_id, "p_client": client_id, "p_account": account_id,
                "p_start": start, "p_end": end,
                "p_limit": int(limit), "p_offset": int(offset),
            }).execute()
            out = getattr(res, "data", None)
            if not isinstance(out, dict) or "lines" not in out:
                # Anything but the whole document is a failure, not a thin
                # answer to render.
                raise ValueError(
                    f"account_ledger_page returned {type(out).__name__}, not a ledger")
            return out
        except Exception as e:
            _logger.error(
                "account_ledger_page failed (%s %s %s %s..%s) — falling back to the "
                "Python builder: %s", firm_id, client_id, account_id, start, end, e)
            return fallback()

    def day_book(self, firm_id: str, client_id: str,
                 start_date: Optional[str] = None, end_date: Optional[str] = None,
                 *, newest_first: bool = False, limit: Optional[int] = None,
                 offset: int = 0, source: Optional[str] = None) -> dict:
        """One page of the Day Book: every POSTED entry of one client in a window, each with its debit
        and credit totals, and what the whole window holds (POST-A-091).

        THE SCREEN AND THE FILE ASK THIS AND NOTHING ELSE. The Day Book screen used to read
        `journal_entries` with every entry's lines embedded, in the browser, so a second reader inside
        an export would have let the file and the screen disagree. `public.day_book_page` (migration
        517) cuts the page in the database and sums each entry's lines there, so the lines never cross
        the wire; `builders.day_book` is the identical rule for the in-memory source, and
        `tests/test_day_book_sql_parity_pg.py` holds the two identical.

        WITH A DATABASE THERE IS NO FALLBACK. The ledger falls back to its Python builder when its
        function fails, which costs one account's entries; a Day Book fallback would read the client's
        whole window of entries and their lines, which is the read this function exists to remove, and
        it would do it silently. A failure is raised, and the caller says so.
        """
        start = start_date or _fy_start()
        end = end_date or ist_today().isoformat()
        db = getattr(self.source, "db", None)
        if db is None:
            snap = self.source.snapshot(firm_id, client_id, start, end)
            return builders.day_book(snap.entries_by_id, start, end,
                                     newest_first=newest_first, limit=limit, offset=offset, source=source)
        if limit is None:
            raise ValueError("A Day Book is read a page at a time; a limit is required.")
        try:
            args = {
                "p_firm": firm_id, "p_client": client_id,
                "p_start": start, "p_end": end,
                "p_newest_first": bool(newest_first),
                "p_limit": int(limit), "p_offset": int(offset),
            }
            # The kind of document is sent only when one is asked for, so a plain Day Book is answered by either
            # definition of the function while a deploy and migration 821 land.
            if source is not None:
                args["p_source"] = source
            res = db.rpc("day_book_page", args).execute()
        except Exception as e:
            _logger.error("day_book_page failed (%s %s %s..%s): %s", firm_id, client_id, start, end, e)
            raise
        out = getattr(res, "data", None)
        if not isinstance(out, dict) or "entries" not in out:
            raise ValueError(f"day_book_page returned {type(out).__name__}, not a Day Book page")
        return out

    def profit_loss(self, firm_id: str, client_id: Optional[str],
                    start_date: Optional[str], end_date: Optional[str],
                    basis: str = "accrual") -> dict:
        start = start_date or _fy_start()
        end = end_date or ist_today().isoformat()

        def legacy():
            snap = self.source.snapshot(firm_id, client_id, start, end)
            return builders.profit_loss(self._lines(snap, basis), snap.accounts, start, end, basis)

        if client_id is None:
            # "All Clients" — sweep-accounting-hub-2-06. Summed buckets, not a
            # full-history replay of every client in the firm. See
            # _firm_wide_passbook_applicable for why this is not simply
            # `_passbook_applicable` with its client_id check relaxed.
            if not self._firm_wide_passbook_applicable(basis):
                return legacy()

            def fast_all_clients():
                accounts, lines = self._firm_wide_passbook_lines(firm_id, start, end)
                return builders.profit_loss(lines, accounts, start, end, "accrual")

            return self._serve(("profit_loss_all_clients", firm_id, start, end),
                               fast_all_clients, legacy)

        if not self._passbook_applicable(basis, client_id):
            return legacy()

        def fast():
            accounts, lines = self._passbook_accrual_lines(firm_id, client_id, start, end)
            return builders.profit_loss(lines, accounts, start, end, "accrual")

        return self._serve(("profit_loss", firm_id, client_id, start, end), fast, legacy)

    def balance_sheet(self, firm_id: str, client_id: Optional[str],
                      as_of_date: Optional[str], basis: str = "accrual") -> dict:
        as_of = as_of_date or ist_today().isoformat()

        def legacy():
            snap = self.source.snapshot(firm_id, client_id, None, as_of)
            return builders.balance_sheet(self._lines(snap, basis), snap.accounts, as_of, basis)

        if client_id is None:
            # "All Clients" — see profit_loss's own comment above.
            if not self._firm_wide_passbook_applicable(basis):
                return legacy()

            def fast_all_clients():
                accounts, lines = self._firm_wide_passbook_lines(firm_id, None, as_of)
                return builders.balance_sheet(lines, accounts, as_of, "accrual")

            return self._serve(("balance_sheet_all_clients", firm_id, as_of),
                               fast_all_clients, legacy)

        if not self._passbook_applicable(basis, client_id):
            return legacy()

        def fast():
            accounts, lines = self._passbook_accrual_lines(firm_id, client_id, None, as_of)
            return builders.balance_sheet(lines, accounts, as_of, "accrual")

        return self._serve(("balance_sheet", firm_id, client_id, as_of), fast, legacy)

    def schedule_iii(self, firm_id: str, client_id: Optional[str],
                     fy_start: Optional[str], fy_end: Optional[str]) -> dict:
        """Companies Act 2013 Schedule III (Division I) presentation of the P&L
        (for the year) and Balance Sheet (as at year-end). Statutory statements
        must use accrual (Companies Act §128), so basis is fixed to accrual — the
        cash-basis management view is intentionally not offered here. The P&L and
        BS amounts come from the same reporting engine as every other report;
        schedule_iii only groups them into the statutory captions.

        `client_id=None` is "All Clients" (a firm-wide role's own screen
        control — see _reporting_service in routers/accounting.py). Below,
        profit_loss/balance_sheet each run FOUR TIMES for it (current period,
        prior period, both statements) — sweep-accounting-hub-2-06 found this
        replaying every client's ENTIRE posted history four times over, which
        both breaches CLAUDE.md's Reporting Performance rule and routinely
        exceeded the frontend's request timeout. Both methods now sum
        account_period_balances across the caller's own client scope instead
        (see _firm_wide_passbook_applicable); nothing here changed to make
        that happen — it lives entirely in profit_loss/balance_sheet."""
        start = fy_start or _fy_start()
        end = fy_end or ist_today().isoformat()
        pl = self.profit_loss(firm_id, client_id, start, end, basis="accrual")
        bs = self.balance_sheet(firm_id, client_id, end, basis="accrual")

        # The comparative column, which Schedule III General Instructions para 5
        # makes mandatory for all items including notes — the statements were
        # produced with one column until this was added, and a one-column
        # balance sheet is not a Schedule III balance sheet.
        #
        # It costs a second P&L and a second balance sheet, and both are served
        # from account_period_balances (migrations 227/228) rather than from the
        # ledger, so the second column costs what the first one does. Nothing
        # here scales with transaction volume.
        #
        # An EMPTY preceding period is treated as no preceding period, which is
        # what it is: a client's first year on the platform would otherwise be
        # given a column of zeros asserting the business had nil against every
        # caption last year. That is para 5's own exception for a company's
        # first financial statements after incorporation.
        p_start, p_end = _preceding_period(start, end)
        prior_pl = self.profit_loss(firm_id, client_id, p_start, p_end, basis="accrual")
        prior_bs = self.balance_sheet(firm_id, client_id, p_end, basis="accrual")
        if not _has_any_amount(prior_pl, prior_bs):
            return schedule_iii_builder.build_schedule_iii(pl, bs, start, end, None, None, None, None)

        return schedule_iii_builder.build_schedule_iii(
            pl, bs, start, end, prior_pl, prior_bs, p_start, p_end)

    def multi_year_trend(self, firm_id: str, client_id: Optional[str],
                         fy_labels: list[str]) -> dict:
        """N financial years of Schedule III captions and ratios, side by side.

        WHY THIS IS NOT N CALLS TO schedule_iii()
            It would be the obvious implementation and it is the wrong one. On
            the passbook path every report starts by fetching the client's whole
            bucket set — the same rows for every year — and schedule_iii now
            computes its preceding year too, so five years would be twenty
            passbook reads of one table. This fetches the accounts and the
            buckets ONCE and projects each year's window from them in memory.

            That is possible because a financial year is MONTH-ALIGNED: 1 April
            to 31 March needs no partial edge month, so fetch_edge_month_entries
            returns without a query (see its own docstring). The whole trend,
            however many years, is two round trips.

        THE LEGACY PATH HOLDS THE SAME LINE, and it has to
            "Passbook off" is not a niche: it is mock mode, local dev, and every
            deployment that has not turned the buckets on. Calling profit_loss()
            and balance_sheet() per year there would be TWO snapshots a year, and
            a balance-sheet snapshot is already unbounded (None..as_of) — so ten
            years would be twenty full-history fetches to answer one question.

            It takes ONE snapshot instead, over (None .. the latest year end),
            and slices it per year in memory. That is the same rows the LAST
            year's balance sheet needed on its own, so the whole trend costs what
            one year of it cost. The slice is a date comparison on entry_date
            because the trend is accrual-only, where a projected line is just the
            posted line — no cash projection to redo per window.
        """
        from . import trend as trend_builder

        if not fy_labels:
            return trend_builder.build([], [])

        def passbook_projector():
            accounts = self._ledger()._accounts(firm_id, client_id)
            buckets = self._ledger().fetch_buckets(firm_id, client_id)

            def one_year(start: str, end: str) -> tuple[dict, dict]:
                pl_lines = self._passbook_lines(firm_id, client_id, start, end, buckets)
                bs_lines = self._passbook_lines(firm_id, client_id, None, end, buckets)
                return (builders.profit_loss(pl_lines, accounts, start, end, "accrual"),
                        builders.balance_sheet(bs_lines, accounts, end, "accrual"))
            return one_year

        def replay_projector():
            latest_end = max(fy_bounds(fy)[1] for fy in fy_labels)
            snap = self.source.snapshot(firm_id, client_id, None, latest_end)
            accounts = snap.accounts
            history = sorted(snap.entries_in_range, key=lambda e: e.entry_date)

            def flatten(entries) -> list[ProjectedLine]:
                return [ProjectedLine(ln.account_id, ln.debit_paise, ln.credit_paise)
                        for entry in entries for ln in entry.lines]

            def one_year(start: str, end: str) -> tuple[dict, dict]:
                upto = [e for e in history if e.entry_date <= end]
                within = [e for e in upto if e.entry_date >= start]
                return (builders.profit_loss(flatten(within), accounts, start, end, "accrual"),
                        builders.balance_sheet(flatten(upto), accounts, end, "accrual"))
            return one_year

        # Same contract as _serve's: a missing or stale passbook degrades to the
        # slow path, never to a wrong or a short document.
        if self._passbook_applicable("accrual", client_id):
            try:
                one_year = passbook_projector()
            except Exception as e:                              # noqa: BLE001
                _logger.error("trend: passbook read failed for %s/%s — falling back to "
                              "the replay: %s", firm_id, client_id, e)
                one_year = replay_projector()
        else:
            one_year = replay_projector()

        years: list[tuple[str, dict, dict]] = []
        unreadable: list[str] = []
        for fy in fy_labels:
            start, end = fy_bounds(fy)
            try:
                pl, bs = one_year(start, end)
            except Exception as e:                              # noqa: BLE001
                # One unreadable year must not lose the other four — but it is
                # reported as UNREADABLE, not as a year with nothing in it. The
                # two look identical from here and mean opposite things to a CA.
                _logger.error("trend: %s unavailable for %s/%s: %s", fy, firm_id, client_id, e)
                unreadable.append(fy)
                continue
            if trend_builder.has_records(trend_builder.components_of(pl, bs)):
                years.append((fy, pl, bs))

        return trend_builder.build(years, list(fy_labels), unreadable,
                                   latest_period_label=self._latest_period_label(
                                       firm_id, client_id, years))

    def _latest_period_label(self, firm_id: str, client_id: Optional[str],
                             years: list[tuple[str, dict, dict]]) -> Optional[str]:
        """"year to date to 15 Sep 2026" when the trend's RIGHTMOST column is a
        financial year still in progress, or None.

        `years` is chronological, so the latest is `years[-1]`. Comparing its
        movement against the year before it is the same apples-to-oranges
        problem ratios.py's own docstring names (apex-accounting-reports-20):
        a part year sits beside four full ones with nothing saying so.
        """
        if not years:
            return None
        latest_fy = years[-1][0]
        if latest_fy != ist_fy_label():
            return None
        db = getattr(self.source, "db", None)
        if db is None:
            return None
        from services.ledger_span_service import ledger_span
        start, _end = fy_bounds(latest_fy)
        scoped = [client_id] if client_id else None
        last = ledger_span(db, firm_id, scoped).get("last_entry_date")
        if not last or last < start:
            return None
        return "year to date to " + datetime.strptime(last, "%Y-%m-%d").strftime("%d %b %Y")

    def cash_flow_statement(self, firm_id: str, client_id: Optional[str],
                            start_date: Optional[str], end_date: Optional[str],
                            basis: str = "accrual") -> dict:
        """
        AS-3 Cash Flow Statement (indirect), Companies Act 2013 Schedule III.

        Investing & financing follow the ACTUAL cash legs of posted entries that
        touch fixed-asset / loan / equity accounts; operating is the residual,
        presented as the indirect reconciliation (net profit + depreciation
        add-back − non-operating items ± working capital). Non-cash entries
        (depreciation, year-end closing) are excluded — they have no cash leg.

        A cash flow statement is intrinsically actual-cash, so investing/financing
        and the cash totals are basis-invariant; the operating reconciliation uses
        the accrual P&L. `basis` is accepted for API symmetry and echoed only.
        Opening and closing cash are computed INDEPENDENTLY from the ledger, so the
        reconciliation is a real check, not a tautology.

        WHY THIS ONE HAS A PASSBOOK PATH TOO (reporting perf)
            Everything above computes what it needs from the ledger; only the
            SHAPE of the read differs. Trial Balance, P&L and Balance Sheet have
            been served from the passbook since it was turned on, so they stopped
            calling source.snapshot() — and this statement was left as the only
            report still doing an UNBOUNDED full-history fetch. Measured in
            production on a client with 12,836 entries / 32,936 lines:
            profit-loss 2.15s, trial-balance 2.06s, cash-flow 54.34s. Same
            client, same request, same nominal code path.

            What this needs is narrower than what that fetch returns:
              * entries only within [start, end] — the classification of cash
                legs and the indirect reconciliation are period quantities, so
                the fetch can be date-bounded instead of "all history";
              * opening and closing cash — cumulative per-account sums as of a
                date, which is precisely what the passbook's monthly buckets
                hold, and exactly the quantity Trial Balance already serves from
                them;
              * nothing at all from invoices / bills / receipts / payments /
                credit notes / allocations. Six of _base()'s seven fetches (and
                its chunked, serial allocations tail) are dead weight here: the
                statement reads raw posted entries, never the cash-basis
                projector, on either basis.

            Opening and closing cash stay INDEPENDENT of the statement body, so
            the reconciliation remains a real check rather than a tautology.
            _serve() keeps the same safety as the other three: a fast path that
            errors degrades to the legacy replay, never to a wrong number.
        """
        start = start_date or _fy_start()
        end = end_date or ist_today().isoformat()

        def legacy():
            period_snap = self.source.snapshot(firm_id, client_id, start, end)
            bank_ids = AccountResolver(period_snap.accounts).bank_ids
            opening_cash = self._cash_balance(firm_id, client_id, _day_before(start), "accrual")
            closing_cash = self._cash_balance(firm_id, client_id, end, "accrual")
            return builders.cash_flow(
                period_snap.entries_in_range, period_snap.accounts, bank_ids,
                start, end, opening_cash, closing_cash, basis,
                self.source.cash_flow_facts(firm_id, client_id, period_snap.accounts, bank_ids),
            )

        # "accrual" is passed literally, not `basis`: this statement computes the
        # same numbers either way (see the docstring) — legacy reads raw posted
        # entries and hardcodes "accrual" for both cash balances — so the
        # accrual-only passbook is applicable whatever the caller asked for.
        def passbook():
            # Timed per phase because "cash flow takes 14 seconds" is not a
            # diagnosis, and guessing at which phase owns those seconds is how
            # three wrong models got built. The first two blamed fetches that
            # turned out to be cached; the third blamed the full-history replay
            # and produced a change worth about one second, because the period
            # entries fetch — the one thing this statement genuinely cannot
            # avoid — was always the cost. This line settles it with numbers.
            t: dict[str, float] = {}
            entry_stats: dict[str, int] = {}
            bucket_stats: dict[str, int] = {}
            overall = time.monotonic()

            with _timed(t, "accounts"):
                accounts = self._ledger()._accounts(firm_id, client_id)
            bank_ids = AccountResolver(accounts).bank_ids
            with _timed(t, "buckets"):
                buckets = self._ledger().fetch_buckets(firm_id, client_id, stats=bucket_stats)

            def cash_as_of(as_of: str) -> int:
                return _bank_total(
                    self._passbook_lines(firm_id, client_id, None, as_of, buckets), bank_ids)

            # Sorted by entry_date over an id-ordered fetch, which is what the
            # legacy snapshot does — same list, same order, from a bounded read.
            with _timed(t, "entries"):
                entries = sorted(
                    self._ledger()._entries(firm_id, client_id, date_from=start, date_to=end,
                                         stats=entry_stats).values(),
                    key=lambda e: e.entry_date,
                )
            # Separately timed: these replay at most two partial edge months, so
            # on a month-aligned window (a financial year — what the dashboard
            # asks for) they should be pure arithmetic over already-fetched
            # buckets and cost nothing. If they ever do not, the window is ragged
            # or the passbook is being re-read, and this says which.
            with _timed(t, "opening"):
                opening_cash = cash_as_of(_day_before(start))
            with _timed(t, "closing"):
                closing_cash = cash_as_of(end)
            with _timed(t, "facts"):
                facts = self.source.cash_flow_facts(firm_id, client_id, accounts, bank_ids)
            with _timed(t, "build"):
                out = builders.cash_flow(
                    entries, accounts, bank_ids, start, end,
                    opening_cash, closing_cash, basis, facts,
                )

            _logger.info(
                "reporting.cash_flow firm=%s client=%s window=%s..%s took=%.2fs — "
                "accounts=%.2fs(%d) buckets=%.2fs(%d rows/%d pages) "
                "entries=%.2fs(%d entries/%d lines/%d pages) "
                "opening=%.2fs closing=%.2fs facts=%.2fs build=%.2fs",
                firm_id, client_id, start, end, time.monotonic() - overall,
                t["accounts"], len(accounts),
                t["buckets"], bucket_stats.get("rows", 0), bucket_stats.get("pages", 0),
                t["entries"], entry_stats.get("rows", 0), entry_stats.get("lines", 0),
                entry_stats.get("pages", 0),
                t["opening"], t["closing"], t["facts"], t["build"],
            )
            return out

        def fallback():
            """Exactly what ran before migration 277 — the bounded fetch and the
            Python builder, or the full replay where the passbook does not
            apply. Kept as the degradation target rather than deleted: this is a
            statutory report, the SQL path is new, and _serve's contract is that
            a fast path which errors produces a SLOW answer, never a wrong one.

            The _serve call is kept INSIDE it, unchanged, so the passbook keeps
            its own rollout modes and its own degrade-to-legacy guarantee. A
            stale bucket still makes the report slow rather than making it
            raise — which is what test_a_broken_fast_path_degrades_to_legacy_
            not_to_a_wrong_number checks, and what moving the passbook out from
            under _serve would have quietly broken."""
            if not self._passbook_applicable("accrual", client_id):
                return legacy()
            return self._serve(("cash_flow", firm_id, client_id, start, end), passbook, legacy)

        # ── The statement, computed in the database (migration 277) ───────────
        # The passbook made the fetch narrower; it could not make it small,
        # because AS-3 classification needs each entry's legs TOGETHER and a
        # monthly per-account bucket has thrown that pairing away. So the fetch
        # still scaled with the ledger: 32,936 line rows for a 12,836-entry
        # client, in 13 sequential PostgREST pages from Mumbai to Singapore, to
        # produce an answer about thirty rows long. Over that client's full
        # history it could not finish inside lib/api's 45-second abort at all.
        #
        # public.cash_flow_report does the classification where the rows already
        # are and returns the finished document. One row instead of 32,936.
        #
        # builders.cash_flow remains the implementation for anything without a
        # database — mock mode, local dev, the in-memory source the unit suite
        # runs on — and tests/test_cash_flow_sql_parity_pg.py runs every scenario
        # through both and asserts they are identical, so the two cannot drift.
        db = getattr(self.source, "db", None)
        if db is None or not client_id:
            # No database (in-memory source), or a firm-wide report: the function
            # is per-client, exactly as the passbook is.
            return fallback()

        def sql():
            res = db.rpc("cash_flow_report", {
                "p_firm": firm_id, "p_client": client_id,
                "p_start": start, "p_end": end,
            }).execute()
            out = getattr(res, "data", None)
            if not isinstance(out, dict) or "operating_reconciliation" not in out:
                # Anything but the whole document is a failure, not a thin
                # answer to render. _serve turns this into the fallback.
                raise ValueError(f"cash_flow_report returned {type(out).__name__}, not a statement")
            if basis == "cash":
                out["basis"] = "cash"   # echoed for API symmetry, as builders does
            return out

        # NOT routed through _serve: that is the passbook's rollout machinery,
        # gated on REPORTING_PASSBOOK_MODE. Turning the passbook off — which the
        # test suite does, because its fake databases have no buckets — must not
        # also turn off the SQL statement, and shadow mode must keep comparing
        # the two paths it was built to compare. This gets its own guard.
        try:
            return sql()
        except Exception as e:
            _logger.error(
                "cash_flow_report failed (%s %s %s..%s) — falling back to the "
                "Python builder: %s", firm_id, client_id, start, end, e)
            return fallback()

    def _cash_balance(self, firm_id: str, client_id: Optional[str],
                      as_of: str, basis: str) -> int:
        """Cumulative cash/bank balance (integer paise) as of a date, same basis
        stream as the report. Cash legs are basis-invariant, so accrual and cash
        agree; computing on the requested basis keeps the tie-out exact."""
        snap = self.source.snapshot(firm_id, client_id, None, as_of)
        return _bank_total(self._lines(snap, basis), AccountResolver(snap.accounts).bank_ids)


def mock_ledger_source(allowed_client_ids: Optional[set] = None) -> InMemoryLedgerSource:
    """
    Build a LedgerSource from the legacy in-memory seed (accounting_service)
    for dev/demo and no-DB environments. The seed has no sales/purchase
    documents, so cash basis equals accrual there (honest: with no allocation
    data, nothing can be reclassified) while still exercising the real engine.

    `allowed_client_ids` is accepted so the caller's scope is threaded the same
    way on both sources. In practice `core.authz.effective_client_ids` returns
    None in mock mode — there are no assignments to enforce without a database —
    so this is the shape being consistent rather than a control doing work.
    """
    from domain.accounting_service import MOCK_ACCOUNTS, MOCK_JOURNAL_ENTRIES
    from .model import Account, JournalEntry, JournalLine

    accounts = [
        Account(id=a["id"], code=a.get("account_code", ""), name=a.get("account_name", ""),
                type=a.get("account_type", ""), subtype=a.get("account_subtype"))
        for a in MOCK_ACCOUNTS
    ]
    entries = []
    for e in MOCK_JOURNAL_ENTRIES:
        if e.get("status") != "posted":
            continue
        lines = tuple(
            JournalLine(ln["account_id"], int(ln.get("debit_paise", 0)), int(ln.get("credit_paise", 0)))
            for ln in e["lines"]
        )
        entries.append(JournalEntry(
            id=e["id"], entry_date=e["entry_date"], client_id=e.get("client_id", ""),
            firm_id=e.get("firm_id", ""), entry_type=e.get("entry_type", ""), lines=lines,
            reference_no=e.get("reference_no"), voucher_no=e.get("voucher_no"), narration=e.get("narration"),
            # The demo seed carries no documents, so most of these are None and
            # the ledger's drill-through offers nothing — which is the honest
            # answer, not a defect: there is no invoice to open.
            source_type=e.get("source_type"),
            source_id=(str(e["source_id"]) if e.get("source_id") is not None else None),
        ))
    return InMemoryLedgerSource(accounts=accounts, entries=entries,
                                allowed_client_ids=allowed_client_ids)

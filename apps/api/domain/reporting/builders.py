"""
Report builders — turn a stream of ProjectedLines into Trial Balance, P&L and
Balance Sheet payloads. Shared by both accrual and cash bases so the two are
computed by identical code over the same source (only the line stream differs).

Response shapes are byte-compatible with the legacy accounting_service so the
frontend and existing consumers need no change. Integer paise throughout.
"""
from __future__ import annotations

from typing import Optional

from core.ist_clock import ist_today
from .model import Account, JournalEntry, ProjectedLine
from .resolver import AccountResolver
from .schedule_iii import classify, presentation_readings


def _caption(a) -> tuple[str | None, str]:
    """One account's Schedule III caption and how it was arrived at.

    A named helper rather than an inline call because both the P&L and the
    Balance Sheet need it and a second spelling is how the UI came to carry its
    own pl_bucket that forgot Cost of Sales.
    """
    return classify(a.type, a.subtype, a.schedule_iii_mapping)


def _acc(accounts: dict[str, Account], aid: str) -> Account:
    return accounts.get(aid) or Account(id=aid, code="", name=aid, type="")


def ledger(entries_by_id: dict[str, JournalEntry], accounts: dict[str, Account],
           account_id: str, start: Optional[str], end: Optional[str]) -> dict:
    """Per-account general ledger with opening / running / closing balances.

    Each row also carries the DOCUMENT behind its entry — `source_type` and
    `source_id`, journal_entries' own columns since migration 104, vocabulary in
    `domain/accounting/journal_source`. Emitted for the ledger alone: every
    aggregation report ignores them, and the SQL twin
    `public.account_ledger_page` emits the same two keys.

    Accrual, posted-only (the source already filters is_posted + deleted_at). The
    opening balance is the cumulative debit−credit for the account STRICTLY before
    `start`, so the running balance carries forward across periods (the previous
    browser implementation wrongly restarted at zero each year). `entries_by_id`
    is the full posted history for the tenant. Balances are signed integer paise
    (debit-positive); is_debit reflects the side. Order: entry_date, then
    created_at, then id — deterministic for same-day and backdated entries.
    """
    acct = accounts.get(account_id)
    hits = [(e, ln) for e in entries_by_id.values()
            for ln in e.lines if ln.account_id == account_id]
    hits.sort(key=lambda el: (el[0].entry_date, el[0].created_at or "", el[0].id))

    opening = 0
    in_range: list[tuple[JournalEntry, object]] = []
    for e, ln in hits:
        if start and e.entry_date < start:
            opening += ln.debit_paise - ln.credit_paise
        elif end and e.entry_date > end:
            continue                          # after the window — excluded from this view
        else:
            in_range.append((e, ln))

    running = opening
    total_debit = total_credit = 0
    rows = []
    has_foreign = False
    for e, ln in in_range:
        running += ln.debit_paise - ln.credit_paise
        total_debit += ln.debit_paise
        total_credit += ln.credit_paise
        row = {
            "entry_id": e.id,
            "entry_date": e.entry_date,
            "reference_no": e.reference_no,
            "voucher_no": e.voucher_no,
            "narration": e.narration,
            "debit_paise": ln.debit_paise,
            "credit_paise": ln.credit_paise,
            "running_balance_paise": running,
            "is_debit": running >= 0,
            # WHICH DOCUMENT this line came from, so the row can be opened
            # (ACC-22). Always present, `null` where the entry carries none —
            # an absent key and a null would look the same to the browser, and
            # "posted before this path stamped a source" is a real answer the
            # screen has to render as "no document", not as a broken link.
            "source_type": e.source_type,
            "source_id": e.source_id,
        }
        # Multi-Currency Phase 5 — optional transaction-currency visibility. Emitted
        # ONLY for genuinely foreign lines, so an INR-only ledger is byte-for-byte
        # unchanged. The base paise above stay authoritative (they drive the running
        # balance and every aggregate report); these are display memo only.
        if getattr(ln, "is_foreign", False):
            has_foreign = True
            row["txn_currency"] = (ln.txn_currency or "").upper()
            row["txn_debit_minor"] = int(ln.txn_debit or 0)
            row["txn_credit_minor"] = int(ln.txn_credit or 0)
            if ln.exchange_rate is not None:
                row["exchange_rate"] = str(ln.exchange_rate)
        rows.append(row)

    out = {
        "account_id": account_id,
        "account_code": acct.code if acct else "",
        "account_name": acct.name if acct else "",
        "account_type": acct.type if acct else "",
        "start_date": start,
        "end_date": end,
        "opening_balance_paise": opening,
        "opening_is_debit": opening >= 0,
        "closing_balance_paise": running,
        "closing_is_debit": running >= 0,
        "total_debit_paise": total_debit,
        "total_credit_paise": total_credit,
        "lines": rows,
    }
    # A single presence flag lets the frontend show a currency column only when it
    # matters; absent (falsy) for INR-only accounts, so nothing changes for them.
    if has_foreign:
        out["has_foreign_lines"] = True
    return out


#: The most entries one Day Book page may carry. `public.day_book_page` clamps to the same figure.
DAY_BOOK_MAX_PAGE = 1000


def day_book(entries_by_id: dict[str, JournalEntry], start: Optional[str], end: Optional[str],
             newest_first: bool = False, limit: Optional[int] = None, offset: int = 0,
             source: Optional[str] = None) -> dict:
    """One page of the Day Book: the POSTED entries of one client in a window, each with its debit and
    credit totals, plus what the WHOLE window holds (entry count, totals, and which documents the entries
    came from).

    This is the no-database twin of `public.day_book_page` (migration 517), kept for mock mode and local
    development, where there is no SQL function, and held identical to it by
    `tests/test_day_book_sql_parity_pg.py`. The rule is the function's: only posted, live entries (the
    source already filters `is_posted` and `deleted_at`), both ends of the window inclusive, ordered by
    entry date, then the moment the entry was recorded, then its id, and reversed as a whole for
    `newest_first`. Strings compare as code points, which is what the function's `COLLATE "C"` makes of them.

    `limit` None means "the whole window", which only a caller with no database may ask for. `source`, when
    given, lists and adds up only the entries that came from that kind of document (migration 821), while
    `sources` still counts every kind in the window so the choice can always be offered.
    """
    rows = []
    for e in entries_by_id.values():
        if start and e.entry_date < start:
            continue
        if end and e.entry_date > end:
            continue
        rows.append(e)
    rows.sort(key=lambda e: (e.entry_date, e.created_at or "", e.id))

    def _entry(e: JournalEntry) -> dict:
        return {
            "entry_id": e.id,
            "entry_date": e.entry_date,
            "reference_no": e.reference_no,
            "voucher_no": e.voucher_no,
            "narration": e.narration,
            "entry_type": e.entry_type,
            # Both keys ALWAYS present and null where the entry carries none, as on the ledger.
            "source_type": e.source_type,
            "source_id": e.source_id,
            "debit_paise": sum(int(ln.debit_paise) for ln in e.lines),
            "credit_paise": sum(int(ln.credit_paise) for ln in e.lines),
        }

    shaped = [_entry(e) for e in rows]
    by_source: dict[Optional[str], int] = {}
    for r in shaped:
        by_source[r["source_type"]] = by_source.get(r["source_type"], 0) + 1
    sources = [{"source_type": k, "entries": by_source[k]}
               for k in sorted(by_source, key=lambda k: (k is None, k or ""))]
    if source is not None:
        shaped = [r for r in shaped if r["source_type"] == source]

    ordered = list(reversed(shaped)) if newest_first else shaped
    off = max(int(offset or 0), 0)
    if limit is None:
        page = ordered[off:]
        applied = None
    else:
        applied = min(max(int(limit), 1), DAY_BOOK_MAX_PAGE)
        page = ordered[off:off + applied]
    return {
        "start_date": start,
        "end_date": end,
        "entries": page,
        "total_entries": len(shaped),
        "total_debit_paise": sum(r["debit_paise"] for r in shaped),
        "total_credit_paise": sum(r["credit_paise"] for r in shaped),
        "sources": sources,
        "source": source,
        "newest_first": bool(newest_first),
        "limit": applied,
        "offset": off,
    }


#: The id of the row a PERIOD trial balance needs and the ledger does not hold.
#: Not an account — computed here, like balance_sheet's "__retained__", and for
#: the same reason: this product deliberately posts no closing entries, so the
#: prior years' result exists only as a derivation.
SURPLUS_BROUGHT_FORWARD_ID = "__surplus_bf__"
SURPLUS_BROUGHT_FORWARD_NAME = "Surplus brought forward"


def trial_balance(lines: list[ProjectedLine], accounts: dict[str, Account],
                  as_of_date: str | None, basis: str,
                  *, opening_lines: list[ProjectedLine] | None = None,
                  start_date: str | None = None) -> dict:
    """The trial balance as at `as_of_date`.

    WITHOUT `start_date` this is inception-to-date and unchanged: one net
    closing balance per account, on its normal side.

    WITH `start_date` it becomes a PERIOD trial balance — opening, the period's
    own movement, and closing — and that is ACC-08. The inception-to-date form
    is right for the balance sheet accounts and wrong for the Profit and Loss
    ones: a CA who picks FY 2026-27 is asking what this year sold, and was
    shown every year's sales added together. Nothing corrects that over time,
    because this product never posts closing entries — `year_end_financial_
    service` DERIVES cumulative profit into Reserves and Surplus instead, so
    the income and expense accounts carry their whole history for ever.

    WHY A SYNTHETIC ROW IS REQUIRED, and why this is not just a narrower
    window. Balance-sheet accounts must still close cumulatively — a balance
    IS what has accumulated — while the P&L accounts show one year. Those two
    do not add up: without closing entries, Σ(balance-sheet net) equals the
    cumulative profit, so listing this year's P&L beside them leaves the trial
    balance out by exactly the PRIOR years' result. `Surplus brought forward`
    carries that figure, and a trial balance that did not show it would either
    not balance or would hide a real number. It is the same derivation
    `balance_sheet` already makes for "__retained__", and it is self-correcting
    for a firm that closes its own books by hand: such an entry moves the
    profit out of the P&L accounts and into equity, so the derived figure falls
    by exactly what posted equity rises by.
    """
    totals: dict[str, dict] = {}

    def row_for(account_id: str) -> dict:
        row = totals.get(account_id)
        if row is None:
            a = _acc(accounts, account_id)
            row = {
                "account_id": account_id,
                "account_code": a.code,
                "account_name": a.name,
                "account_type": a.type,
                "total_debit_paise": 0,
                "total_credit_paise": 0,
                "net_paise": 0,
            }
            totals[account_id] = row
        return row

    for ln in lines:
        row = row_for(ln.account_id)
        row["total_debit_paise"] += ln.debit_paise
        row["total_credit_paise"] += ln.credit_paise

    periodic = start_date is not None
    opening_net: dict[str, int] = {}
    if periodic:
        for ln in opening_lines or []:
            row_for(ln.account_id)          # an account that only moved BEFORE the period
            opening_net[ln.account_id] = (opening_net.get(ln.account_id, 0)
                                          + ln.debit_paise - ln.credit_paise)

    tb_lines, grand_dr, grand_cr = [], 0, 0
    for row in totals.values():
        period_dr = row["total_debit_paise"]
        period_cr = row["total_credit_paise"]
        movement = period_dr - period_cr

        if not periodic:
            net = movement
            row["net_paise"] = net
            # Drop net-zero accounts — netted, not gross, so equal offsetting
            # debit/credit turnover (e.g. a fully-reversed entry, or A/R fully
            # transformed away in cash basis) doesn't leave a phantom balance.
            if net == 0:
                continue
        else:
            a = _acc(accounts, row["account_id"])
            is_pl = a.is_income or a.is_expense
            # A P&L account's opening is presented as NIL: its prior movement
            # is not lost, it is carried in the brought-forward row below,
            # which is where a closed set of books would have put it.
            opening = 0 if is_pl else opening_net.get(row["account_id"], 0)
            net = opening + movement
            row["opening_debit_paise"] = opening if opening > 0 else 0
            row["opening_credit_paise"] = -opening if opening < 0 else 0
            row["period_debit_paise"] = period_dr
            row["period_credit_paise"] = period_cr
            row["net_paise"] = net
            # An account that moved and came back to nil is DROPPED only when
            # nothing happened to it at all. It closes at zero, but a CA
            # reading a period trial balance is asking what moved, and a row
            # with ₹10,00,000 through it and a nil closing is exactly the row
            # they want to see. (The inception-to-date form above has no
            # turnover column to show, which is why it still drops on net.)
            if net == 0 and period_dr == 0 and period_cr == 0:
                continue

        # Trial Balance shows each account's net closing balance on its
        # normal side, never gross turnover mirrored on both columns.
        row["total_debit_paise"] = net if net > 0 else 0
        row["total_credit_paise"] = -net if net < 0 else 0
        tb_lines.append(row)
        grand_dr += row["total_debit_paise"]
        grand_cr += row["total_credit_paise"]

    if periodic:
        # Σ over the P&L accounts of their opening net is (prior expenses −
        # prior income) — a CREDIT when the prior years made a profit, which
        # is the side a surplus belongs on.
        bf = sum(net for aid, net in opening_net.items()
                 if (_acc(accounts, aid).is_income or _acc(accounts, aid).is_expense))
        if bf != 0:
            row = {
                "account_id": SURPLUS_BROUGHT_FORWARD_ID,
                "account_code": "",
                "account_name": SURPLUS_BROUGHT_FORWARD_NAME,
                "account_type": "Equity",
                "opening_debit_paise": bf if bf > 0 else 0,
                "opening_credit_paise": -bf if bf < 0 else 0,
                "period_debit_paise": 0,
                "period_credit_paise": 0,
                "net_paise": bf,
                "total_debit_paise": bf if bf > 0 else 0,
                "total_credit_paise": -bf if bf < 0 else 0,
            }
            tb_lines.append(row)
            grand_dr += row["total_debit_paise"]
            grand_cr += row["total_credit_paise"]

    tb_lines.sort(key=lambda x: x["account_code"])
    diff = grand_dr - grand_cr
    out = {
        "as_of_date": as_of_date or ist_today().isoformat(),
        "lines": tb_lines,
        "total_debit_paise": grand_dr,
        "total_credit_paise": grand_cr,
        "is_balanced": diff == 0,
        "difference_paise": diff,
    }
    if periodic:
        out["start_date"] = start_date
    if basis == "cash":
        out["basis"] = "cash"
    return out


def profit_loss(lines: list[ProjectedLine], accounts: dict[str, Account],
                start_date: str, end_date: str, basis: str) -> dict:
    resolver = AccountResolver(accounts)
    income: dict[str, int] = {}
    cogs: dict[str, int] = {}
    expense: dict[str, int] = {}
    for ln in lines:
        a = _acc(accounts, ln.account_id)
        if a.is_income:
            income[ln.account_id] = income.get(ln.account_id, 0) + ln.credit_paise - ln.debit_paise
        elif resolver.is_cogs(ln.account_id):
            cogs[ln.account_id] = cogs.get(ln.account_id, 0) + ln.debit_paise - ln.credit_paise
        elif a.is_expense:
            expense[ln.account_id] = expense.get(ln.account_id, 0) + ln.debit_paise - ln.credit_paise

    def section(label: str, totals: dict[str, int]) -> dict:
        rows = []
        for aid, amt in totals.items():
            if amt == 0:
                continue
            a = _acc(accounts, aid)
            # schedule_iii_caption is the authoritative Schedule III (Companies Act
            # 2013, Part II) line caption for this account, computed by the SAME
            # pl_bucket() the /schedule-iii endpoint uses — the single source of
            # truth for this classification (CLAUDE.md: zero business logic in the
            # frontend). Previously this comment said the grouping "is done in the
            # UI" — the UI (apps/web .../accounting/page.tsx) had its OWN copy of
            # pl_bucket() that independently forgot to look at Cost of Sales lines,
            # which is exactly how the P&L tab silently dropped Cost of Goods Sold
            # even after the backend Schedule III endpoint was fixed (task,
            # 2026-07-25). account_type/subtype/code are still included as raw,
            # inspectable presentation hints.
            rows.append({
                "account_id": aid,
                "account_name": a.name,
                "account_code": a.code,
                "account_type": a.type,
                "account_subtype": a.subtype,
                # The CA's own schedule_iii_mapping outranks the subtype scan
                # (ACC-10). `schedule_iii_basis` says WHICH decided — "mapping",
                # "subtype" or "residual" — so a statement can report how many
                # balances are on an "Other" line because nobody chose rather
                # than because somebody did. See schedule_iii.classify.
                "schedule_iii_mapping": a.schedule_iii_mapping,
                "schedule_iii_caption": _caption(a)[0],
                "schedule_iii_basis": _caption(a)[1],
                "amount_paise": amt,
            })
        rows.sort(key=lambda x: x["account_name"])
        return {"label": label, "lines": rows, "total_paise": sum(v for v in totals.values())}

    revenue = section("Revenue", income)
    cost_of_sales = section("Cost of Sales", cogs)
    opex = section("Operating Expenses", expense)
    gross_profit = revenue["total_paise"] - cost_of_sales["total_paise"]
    out = {
        "start_date": start_date,
        "end_date": end_date,
        "revenue": revenue,
        "cost_of_sales": cost_of_sales,
        "gross_profit_paise": gross_profit,
        "operating_expenses": opex,
        "net_profit_paise": gross_profit - opex["total_paise"],
    }
    if basis == "cash":
        out["basis"] = "cash"
    return out


# ── Cash Flow Statement (AS-3 / Companies Act 2013 Schedule III) ──────────────
#
# Classification uses STRUCTURED chart fields only — account_type,
# account_subtype and system_account_key — never the free-text account name
# (mirrors the resolver's key-first architecture). Cash & cash-equivalent
# accounts are identified by the caller (AccountResolver.bank_ids) and excluded
# here. system_account_key is authoritative for control accounts; subtype
# disambiguates fixed assets / loans which carry no system key.

# Control-account keys that are always operating working-capital items.
_OPERATING_KEYS = frozenset({
    "ar", "ap", "gst_input", "gst_output", "gst_cgst", "gst_sgst", "gst_igst",
    "tds_payable", "tds_receivable", "advance_customer", "advance_vendor",
})


#: An Asset ledger is INVESTING where its subtype says so in one of these words. AS 3 paragraph 15(a) and (b): cash paid to acquire
#: and received from disposing of "fixed assets (including intangibles)", which "include those relating to capitalized research and
#: development costs and self-constructed fixed assets" (stored, accounting-standards/as-3-15-18-23-from-the-2021-rules.txt). So an
#: intangible and capital work in progress are here (POST-A-348), and so are the words by which `schedule_iii` puts a hand-typed
#: subtype under Property, Plant and Equipment, or the balance sheet would show a fixed asset whose purchase was operating.
#: "work in progress" alone is NOT here: goods in process are inventory. `public.cash_flow_report` holds the same list (migration
#: 858), and tests/test_cash_flow_statement.py holds the two together.
INVESTING_ASSET_WORDS = (
    "fixed", "investment", "non-current", "non current",
    "intangible", "goodwill", "software", "capital work", "cwip", "under construction",
    "tangible", "plant", "machinery", "furniture", "building", "vehicle",
)

#: A Liability ledger is FINANCING where its subtype says so in one of these words: a borrowing, and money a company took for shares it has
#: not issued yet, AS 3 paragraph 17(a)'s "cash proceeds from issuing shares or other similar instruments" (POST-A-595). The SQL holds the
#: same list (migration 867), and the same test holds the two together.
FINANCING_LIABILITY_WORDS = (
    "loan", "borrow", "long-term", "long term", "non-current", "non current",
    "share application", "application money", "share warrant",
)


def _classify_activity(a: Account) -> str:
    """Map a non-cash account to an AS-3 activity: operating | investing | financing.

    Uses account_type + account_subtype + system_account_key (controlled fields),
    never the account name. Cash/bank accounts are handled by the caller.
    """
    if a.system_key in _OPERATING_KEYS:
        return "operating"
    sub = (a.subtype or "").strip().lower()
    if a.type == "Asset":
        # Non-current / capital assets → investing; current assets → operating.
        if any(t in sub for t in INVESTING_ASSET_WORDS):
            return "investing"
        return "operating"
    if a.type == "Equity":
        return "financing"
    if a.type == "Liability":
        # Borrowings, long-term liabilities and money taken for shares → financing; current → operating.
        if any(t in sub for t in FINANCING_LIABILITY_WORDS):
            return "financing"
        return "operating"
    # Revenue / Income / Expense → operating (the profit-derived cash).
    return "operating"


def _activity_of_entry(lines, accounts, bank_ids) -> str:
    """Classify a CASH-touching journal entry by its non-cash legs.
    Investing wins over financing wins over operating (an entry touching a fixed
    asset is an investing transaction regardless of any P&L leg, so disposal
    proceeds land in investing and the gain/loss is not shown as operating cash)."""
    acts = {
        _classify_activity(_acc(accounts, l.account_id))
        for l in lines if l.account_id not in bank_ids
    }
    if "investing" in acts:
        return "investing"
    if "financing" in acts:
        return "financing"
    return "operating"


def _attribute(acc_totals: dict, nonbank, accounts: dict, activity: str, cash: int) -> None:
    """Attribute an entry's cash to the most material counterpart account of its
    activity (e.g. disposal proceeds shown against the fixed-asset account)."""
    candidates = [l for l in nonbank
                  if _classify_activity(_acc(accounts, l.account_id)) == activity] or list(nonbank)
    if not candidates:
        return
    # account_id is the tiebreak, not list position. max() returns the FIRST
    # maximum, so on two legs of equal magnitude this used to depend on the order
    # PostgREST happened to return embedded lines in — which is not a defined
    # order, and differs from the one migration 277's SQL can produce. Both sides
    # now sort on (magnitude, account_id) so they agree and neither depends on
    # how the rows arrived. Nothing changes on an entry with no tie.
    key = max(candidates, key=lambda l: (l.debit_paise + l.credit_paise, l.account_id)).account_id
    acc_totals[key] = acc_totals.get(key, 0) + cash


def _non_operating_pl(nonbank, accounts: dict) -> int:
    """Net P&L recognised in a non-operating (investing/financing) entry — i.e.
    gain (+) / loss (−) on disposal. credit−debit so a gain is positive."""
    total = 0
    for l in nonbank:
        a = _acc(accounts, l.account_id)
        if a.is_income or a.is_expense:
            total += l.credit_paise - l.debit_paise
    return total


def cash_flow(entries: list, accounts: dict[str, Account],
              bank_ids: frozenset[str], start_date: str, end_date: str,
              opening_cash_paise: int, closing_cash_paise: int, basis: str) -> dict:
    """
    AS-3 Cash Flow Statement (Companies Act 2013 Schedule III).

    Method (correct AS-3, not naive movement classification):
      • Investing & Financing — the ACTUAL cash legs of entries that touch a
        fixed-asset / loan / equity account (so a disposal shows full proceeds in
        investing, never the gain in operating).
      • Operating — the residual cash, presented as the INDIRECT reconciliation:
        net profit + depreciation add-back − non-operating gains ± working capital.
      • Non-cash entries (depreciation, year-end closing, accruals — no bank leg)
        are EXCLUDED from every section.
      • An OPENING entry (entry_type == "Opening", or source_type == "Opening" —
        services/opening_balance_service.py) is a POSITION, never a period FLOW,
        whatever legs it carries. Excluded whole from every section AND the
        reconciliation; its bank legs go into opening cash instead. See the
        exclusion below for why a cash-bearing one cannot be caught by the
        equity guard that handles the non-cash case.

    Reconciliation is meaningful, not tautological:
      O + I + F == net cash change == (independent) closing − opening cash, AND
      the operating indirect breakdown ties to operating cash.
    Integer paise throughout — never float.
    """
    inv_acc: dict[str, int] = {}
    fin_acc: dict[str, int] = {}
    operating_cash = 0
    investing_cash = 0
    financing_cash = 0
    non_operating_pl = 0          # gain(+)/loss(−) on disposal etc.
    net_profit = 0               # accrual P&L for the period (excl. closing entries)
    depreciation = 0             # non-cash add-back
    working_capital = 0          # Δ operating current assets/liabilities
    non_cash_excluded = 0
    total_cash = 0
    opening_fold = 0              # cash legs of OPENING entries — folded into opening cash

    for e in entries:
        elines = e.lines
        cash = sum(l.debit_paise - l.credit_paise for l in elines if l.account_id in bank_ids)

        # ── Opening entries are a POSITION, not a FLOW (apex-accounting-reports-03) ──
        # A brought-forward balance dated inside the reporting window (a client
        # onboarded mid-year, or an opening entry redated to fall in this FY) can
        # carry a real bank leg alongside its non-cash ones — e.g. Dr Bank + Dr
        # Trade Payables / Cr Opening Balance Equity. The equity guard below only
        # catches a NON-cash entry (`cash == 0 and has_equity`); this one has
        # cash != 0, so it fell straight through as an ordinary operating-period
        # entry. Its Trade Payables leg then landed in working_capital while its
        # cash — classified by `_activity_of_entry`, which picks financing over
        # operating the moment any leg touches equity — went to FINANCING in
        # full, so the indirect reconciliation carried a movement the actual
        # cash sections never saw. `operating_reconciles` came back false by
        # exactly that leg (a live client was short by ₹40,54,000), and there was
        # no way to express "the books are fine, the STATEMENT's own shape can't
        # hold this row" other than failing the tie-out.
        #
        # So an Opening entry is excluded here, in full, before any
        # classification runs — never just the equity leg — and its cash is
        # folded into opening_cash_paise below, which is where a position
        # belongs. `closing_cash_paise` needs no adjustment: it already sums
        # every bank leg up to `end_date` independently of entry_type, so it
        # already carries this entry's cash correctly; only `opening_cash_paise`
        # was missing it, because the entry is dated ON OR AFTER `start_date`
        # and so never reached the ledger's own opening balance.
        if e.entry_type == "Opening" or e.source_type == "Opening":
            opening_fold += cash
            continue
        total_cash += cash
        nonbank = [l for l in elines if l.account_id not in bank_ids]

        # ── Cash sections (actual cash legs) ──────────────────────────────────
        if cash != 0:
            activity = _activity_of_entry(elines, accounts, bank_ids)
            if activity == "investing":
                investing_cash += cash       # MEDIUM-3: full proceeds / cost to investing
                _attribute(inv_acc, nonbank, accounts, "investing", cash)
                non_operating_pl += _non_operating_pl(nonbank, accounts)
            elif activity == "financing":
                financing_cash += cash
                _attribute(fin_acc, nonbank, accounts, "financing", cash)
                non_operating_pl += _non_operating_pl(nonbank, accounts)
            else:
                operating_cash += cash
        else:
            non_cash_excluded += 1           # MEDIUM-4/5: non-cash entry excluded from cash flow

        # ── Operating-reconciliation inputs (HIGH-1) ─────────────────────────
        # A NON-CASH entry touching EQUITY is a position entry, not a flow of the
        # period, and is excluded whole. AS-3 keeps non-cash transactions out of
        # the statement entirely (they are disclosed separately), and every entry
        # of this shape is one: opening balances brought forward, the year-end
        # close moving P&L into retained earnings, reserve transfers, drawings
        # taken in kind.
        #
        # This used to require a P&L leg as well — `has_equity and has_pl` — and
        # so caught only the year-end close. OPENING BALANCES have no P&L leg and
        # went straight through, with consequences that were invisible on an
        # annual statement:
        #
        #   Dr Opening Balance Equity / Cr Inventory, dated 1 April. The equity
        #   leg is classified FINANCING, so working_capital skips it; there is no
        #   bank leg, so financing_cash never sees it either. The INVENTORY leg is
        #   operating and IS counted. The indirect reconciliation is then short by
        #   exactly the equity movement, and `operating_reconciles` is false.
        #
        # Found on a live client whose Q1 was out by ₹40,54,000 in one direction
        # and Q2 by the same amount in the other — opening balances posted on
        # 1 April and corrected in July. The full year netted to zero and showed
        # a green tick; only splitting the year into quarters made it visible.
        # For an ordinary client, whose opening balances are never reversed, the
        # ANNUAL statement is wrong too and nothing cancels it.
        #
        # Scoped to equity deliberately. The broader rule — exclude any non-cash
        # entry touching a non-operating account — would take depreciation with
        # it: Dr Depreciation / Cr Accumulated Depreciation is non-cash and its
        # credit leg is a fixed asset, so the add-back below would stop happening.
        # Equity is the leg that has no home in either the cash sections or
        # working capital; a fixed asset paid for in kind already nets out,
        # because neither of its legs is counted.
        has_equity = any(_acc(accounts, l.account_id).type == "Equity" for l in nonbank)
        if cash == 0 and has_equity:
            continue
        for l in nonbank:
            a = _acc(accounts, l.account_id)
            if a.is_income or a.is_expense:
                net_profit += l.credit_paise - l.debit_paise         # P&L: credit-positive
                if a.is_expense and (a.subtype or "").strip().lower() == "depreciation":
                    depreciation += l.debit_paise - l.credit_paise   # non-cash add-back
            elif _classify_activity(a) == "operating":
                working_capital += l.credit_paise - l.debit_paise    # Δ operating WC

    # Fold any in-window Opening entries' cash into opening_cash_paise — the
    # caller computed it independently of entry_type (a cumulative bank balance
    # as of the day before `start_date`), so an Opening entry dated ON or AFTER
    # `start_date` was never part of it. closing_cash_paise needs no matching
    # adjustment: it is cumulative through `end_date` and already includes it.
    opening_cash_paise = opening_cash_paise + opening_fold

    operating_profit = net_profit - non_operating_pl                 # strip disposal gain/loss
    # Meaningful cross-check (HIGH-2): the indirect operating reconciliation must
    # tie to the residual operating cash — catches any mis-classification.
    operating_reconciles = (operating_profit + depreciation + working_capital) == operating_cash

    def acct_section(label: str, totals: dict[str, int]) -> dict:
        rows = []
        for aid, amt in totals.items():
            if amt == 0:
                continue
            a = _acc(accounts, aid)
            rows.append({
                "account_id": aid, "account_code": a.code, "account_name": a.name,
                "account_type": a.type, "account_subtype": a.subtype, "amount_paise": amt,
            })
        rows.sort(key=lambda x: x["account_code"])
        return {"label": label, "lines": rows, "total_paise": sum(totals.values())}

    # Operating section presented as the indirect reconciliation.
    op_lines = [{
        "account_id": "__net_profit__", "account_code": "", "account_name": "Net profit for the period",
        "account_type": "", "account_subtype": None, "amount_paise": net_profit,
    }]
    adjust = depreciation - non_operating_pl
    if adjust:
        op_lines.append({
            "account_id": "__noncash__", "account_code": "",
            "account_name": "Add back: depreciation & non-operating items",
            "account_type": "", "account_subtype": None, "amount_paise": adjust,
        })
    if working_capital:
        op_lines.append({
            "account_id": "__wc__", "account_code": "",
            "account_name": "Changes in working capital",
            "account_type": "", "account_subtype": None, "amount_paise": working_capital,
        })
    operating = {"label": "Cash from Operating Activities", "lines": op_lines, "total_paise": operating_cash}
    investing = acct_section("Cash from Investing Activities", inv_acc)
    financing = acct_section("Cash from Financing Activities", fin_acc)

    net_change = operating_cash + investing_cash + financing_cash
    reconciles = (
        net_change == total_cash                                   # every cash entry classified
        and (closing_cash_paise - opening_cash_paise) == net_change  # ties to ledger cash balances
        and operating_reconciles                                   # indirect == residual (not tautological)
    )
    out = {
        "start_date": start_date,
        "end_date": end_date,
        "operating": operating,
        "investing": investing,
        "financing": financing,
        "net_change_paise": net_change,
        "opening_cash_paise": opening_cash_paise,
        "closing_cash_paise": closing_cash_paise,
        "reconciles": reconciles,
        "non_cash_excluded_count": non_cash_excluded,
        "operating_reconciliation": {
            "net_profit_paise": net_profit,
            "non_operating_adjust_paise": -non_operating_pl,   # remove gains / add back losses
            "depreciation_addback_paise": depreciation,
            "working_capital_change_paise": working_capital,
            "net_cash_operating_paise": operating_cash,
            "ties_out": operating_reconciles,
        },
    }
    if basis == "cash":
        out["basis"] = "cash"
    return out


def balance_sheet(lines: list[ProjectedLine], accounts: dict[str, Account],
                  as_of_date: str | None, basis: str) -> dict:
    balances: dict[str, int] = {}
    for ln in lines:
        balances[ln.account_id] = balances.get(ln.account_id, 0) + ln.debit_paise - ln.credit_paise

    def lines_for(atype_pred) -> list[dict]:
        result = []
        for aid, net in balances.items():
            a = _acc(accounts, aid)
            if not atype_pred(a):
                continue
            bal = net if a.type == "Asset" else -net  # assets debit-positive; L/E credit-positive
            if bal != 0:
                result.append({
                    "account_id": aid,
                    "account_name": a.name,
                    "account_code": a.code,
                    "account_type": a.type,
                    "account_subtype": a.subtype,
                    # See the P&L section above — same rule, same reason.
                    "schedule_iii_mapping": a.schedule_iii_mapping,
                    "schedule_iii_caption": _caption(a)[0],
                    "schedule_iii_basis": _caption(a)[1],
                    "balance_paise": bal,
                })
        result.sort(key=lambda x: x["account_name"])
        return result

    def sect(label: str, rows: list[dict]) -> dict:
        return {"label": label, "lines": rows, "total_paise": sum(r["balance_paise"] for r in rows)}

    assets = [sect("Assets", lines_for(lambda a: a.type == "Asset"))]
    total_assets = sum(s["total_paise"] for s in assets)

    liabilities = [sect("Liabilities", lines_for(lambda a: a.type == "Liability"))]
    total_liab = sum(s["total_paise"] for s in liabilities)

    equity_rows = lines_for(lambda a: a.type == "Equity")
    income_net = sum(-net for aid, net in balances.items() if _acc(accounts, aid).is_income)
    expense_net = sum(net for aid, net in balances.items() if _acc(accounts, aid).is_expense)
    net_profit = income_net - expense_net
    if net_profit != 0:
        equity_rows.append({
            "account_id": "__retained__",
            "account_name": "Retained Earnings / Net Profit",
            "account_code": "",
            "account_type": "Equity",
            "account_subtype": "Reserves & Surplus",
            # Not an account and so not mappable: this row is computed, and
            # Reserves & Surplus is where Schedule III puts it. "mapping"
            # because the decision is made here, deliberately, not fallen into.
            "schedule_iii_mapping": None,
            "schedule_iii_caption": "Reserves and surplus",
            "schedule_iii_basis": "mapping",
            "balance_paise": net_profit,
        })
    equity = [sect("Equity", equity_rows)]
    total_equity = sum(s["total_paise"] for s in equity)

    total_le = total_liab + total_equity
    out = {
        "as_of_date": as_of_date or ist_today().isoformat(),
        "assets": assets,
        "liabilities": liabilities,
        "equity": equity,
        "total_assets_paise": total_assets,
        "total_liabilities_equity_paise": total_le,
        "is_balanced": (total_assets - total_le) == 0,
        # The placements that are a reading, said on the statement (POST-A-726 point (11)); empty where there are none.
        "readings": presentation_readings([ln for s in liabilities for ln in s["lines"]]),
    }
    if basis == "cash":
        out["basis"] = "cash"
    return out

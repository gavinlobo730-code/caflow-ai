"use client";

import { useEffect, useState, useCallback } from "react";
import { useRouter } from "next/navigation";
import { RefreshCw } from "lucide-react";
import { DataTable } from "@/components/ui/data-table";
import { AccountLookup } from "@/components/lookups/AccountLookup";
import { type Column, type FilterDef } from "@/lib/table/types";
import ReportExportButtons from "@/components/accounting/ReportExportButtons";
import { api } from "@/lib/api";
import { cachedReport, reportKey } from "@/lib/accounting/reportCache";
import { documentTarget, noRouteReason, sourceLabel } from "@/lib/accounting/sourceDocument";
import { TableSkeleton } from "@/components/ui/skeleton";
import { formatDate } from "@/lib/dates/format";
import { PartyBreakdown } from "@/components/accounting/PartyBreakdown";
import { fyDateRange } from "@/lib/accounting/statementShapes";
import { DrCr } from "@/components/ui/drcr";
import { objectWithLists } from "@/lib/api/shape";
import { Modal } from "@/components/ui/modal";
import { DateInput } from "@/components/ui/date-input";
import { EntryNumber } from "@/components/accounting/books/EntryNumber";
import { citedAs } from "@/lib/accounting/entryNumber";
import { type Account, type LedgerLine, type LedgerView, fmt } from "@/components/accounting/books/shared";
import { EditAccountModal } from "@/components/accounting/books/AccountModals";

/** An account's ledger, opened from the Chart of Accounts or from a line of a statement. Moved out of the client Accounting page unchanged (the owner's decision of 11-12-2026, IST: a report opens in Reports). */

// ── Ledger Drill-Down Overlay ────────────────────────────────────────────────
// QuickBooks-style: click an amount/account on Trial Balance, P&L, or the
// Balance Sheet and this opens on top with that account's full ledger. Its
// account switcher and date range are entirely local state, seeded once on
// open from the report's FY — closing it never touches the tab, FY, or basis
// toggle underneath, so the report is exactly as it was left.

// Matches the API's default. Big enough that most windows are one page, small
// enough that the browser is never laying out thousands of rows.
const LEDGER_PAGE_SIZE = 100;

export function LedgerDrillDown({
  accounts, clientId, financialYear, initialAccountId, onClose, onAccountUpdated, inline = false, onAccountChange, accountsCurrent = true,
}: {
  accounts: Account[];
  clientId: string;
  financialYear: string;
  initialAccountId: string;
  onClose: () => void;
  /** ACC-30: re-fetches the chart after an edit, so a renamed account's new
   *  name reaches this modal (via the `accounts` prop) and the Chart of
   *  Accounts table behind it, without either holding a second copy. */
  onAccountUpdated: () => void;
  /** Drawn in the page rather than over it: Reports' ledger of any account (the owner's rule of 11-12-2026, IST, that a
   *  report opens inside Reports). It reads only, so the account's Edit is not offered there. */
  inline?: boolean;
  /** Told the account chosen, so Reports can keep it in the address (POST-A-707): a ledger of one account is then a link,
   *  a new tab and a report saved under "My reports". */
  onAccountChange?: (accountId: string) => void;
  /** False while the chart in `accounts` is the cached one painted before the real read lands (POST-A-124): an account is not
   *  edited from a list that may not be current, so Edit waits for it. */
  accountsCurrent?: boolean;
}) {
  const router = useRouter();
  const [accountId, setAccountId] = useState(initialAccountId);
  const [editing, setEditing] = useState(false);
  const fyRange = fyDateRange(financialYear);
  const [startDate, setStartDate] = useState(fyRange.start);
  const [endDate, setEndDate] = useState(fyRange.end);
  const [ledger, setLedger] = useState<LedgerView | null>(null);
  // PAGED. Trade Receivables for one production client is 5,659 lines; sending
  // them all cost ~2 MB and a table nobody scrolls, to answer a question the
  // reader satisfies with twenty. The running balance on a paged row is still
  // the one it would have had unpaged — the window is computed in SQL over the
  // account's whole history and only then sliced.
  const [page, setPage] = useState(0);
  // The reader chooses this, through the table's own "Rows per page". It used
  // to be a constant with the table's control sitting uselessly beside it.
  const [pageSize, setPageSize] = useState(LEDGER_PAGE_SIZE);
  const [loading, setLoading] = useState(false);
  // Distinguishes "backend call failed" from "account genuinely has no posted
  // activity in this window" — matches TrialBalance/ProfitAndLoss/BalanceSheet
  // (audit M17): a large ledger's per-account fetch can fail/timeout, and
  // silently rendering that as "no transactions" would misreport a real account
  // as bookless instead of surfacing a retryable error.
  const [loadFailed, setLoadFailed] = useState(false);

  // The backend reporting engine computes opening/running/closing balances —
  // the browser only fetches and renders (Phase 3.4: no accounting math in React).
  const load = useCallback(async (force?: boolean) => {
    if (!accountId || !clientId || clientId === "_placeholder") { setLedger(null); setLoadFailed(false); return; }
    setLoading(true);
    try {
      const res = (await cachedReport(
        // The page is part of the key: without it every page would serve page
        // one from the cache.
        reportKey([clientId, "ledger", accountId, startDate, endDate,
                   String(page), String(pageSize)]),
        () => api.accounting.ledger({
          client_id: clientId, account_id: accountId, start_date: startDate, end_date: endDate,
          limit: String(pageSize), offset: String(page * pageSize),
        }),
        { force },
      )) as { success: boolean; data: LedgerView | null };
      if (res.success && res.data) {
        setLedger(objectWithLists<LedgerView>(res.data, "lines"));
        setLoadFailed(false);
      } else {
        // res.success===false only ever comes from a backend error path — a
        // genuinely empty account still returns success=true with empty lines.
        setLedger(null);
        setLoadFailed(true);
      }
    } catch {
      setLedger(null);
      setLoadFailed(true);
    } finally { setLoading(false); }
  }, [clientId, accountId, startDate, endDate, page, pageSize]);

  useEffect(() => { load(); }, [load]);
  // A different account or window is a different ledger — page one of it.
  useEffect(() => { setPage(0); }, [accountId, startDate, endDate]);

  // The ledger is the shared dialog (POST-A-130) and the account editor is a shared dialog over it: the shared stack gives Escape to the
  // top one alone, so the key listener the hand-built ledger kept for that is gone.

  // The side is the SERVER's (`is_debit` on the ledger page), not the sign's:
  // a bank overdraft is a credit balance on an asset ledger.
  const bal = (paise: number, isDebit: boolean) => <DrCr paise={paise} isDebit={isDebit} quiet />;
  const hasActivity = !!ledger && (ledger.lines.length > 0 || ledger.opening_balance_paise !== 0);
  const accountName = ledger?.account_name ?? accounts.find((a) => a.id === accountId)?.account_name ?? "";
  // ACC-30: the full row, for the Edit action — `accounts` is the same list
  // fed by the parent's loadAccounts, so this is never a second fetch.
  const selectedAccount = accounts.find((a) => a.id === accountId) ?? null;

  // Ledger line columns. Money is paise → right-aligned via `fmt` (formatPaise).
  // The running balance is the backend's authoritative per-row figure — sorting
  // reorders rows but never recomputes it (Phase 3.4: no accounting math in React).
  const ledgerColumns: Column<LedgerLine>[] = [
    { key: "entry_date", header: "Date", accessor: (l) => l.entry_date, sortable: true, sticky: true, hideable: false, width: "7rem",
      render: (l) => <span className="text-ps-label whitespace-nowrap">{formatDate(l.entry_date)}</span> },
    { key: "narration", header: "Particulars", accessor: (l) => l.narration ?? "", searchable: true,
      render: (l) => <span className="text-ps-body">{l.narration ?? "—"}</span> },
    { key: "reference_no", header: "Voucher / ref", accessor: (l) => citedAs(l.voucher_no, l.reference_no), searchable: true,
      render: (l) => <EntryNumber voucherNo={l.voucher_no} referenceNo={l.reference_no} /> },
    { key: "debit", header: "Debit", accessor: (l) => l.debit_paise, sortable: true, align: "right",
      exportValue: (l) => l.debit_paise / 100,
      render: (l) => <span className="font-mono text-ps-body">{fmt(l.debit_paise)}</span> },
    { key: "credit", header: "Credit", accessor: (l) => l.credit_paise, sortable: true, align: "right",
      exportValue: (l) => l.credit_paise / 100,
      render: (l) => <span className="font-mono text-ps-body">{fmt(l.credit_paise)}</span> },
    // NOT sortable: a running balance is only meaningful in chronological (entry_date)
    // order — sorting rows by it would display a nonsensical, non-progressive sequence.
    { key: "running_balance", header: "Balance", accessor: (l) => l.running_balance_paise, sortable: false, align: "right",
      exportValue: (l) => l.running_balance_paise / 100,
      render: (l) => <span className={`font-mono font-semibold text-ps-ink`}>{bal(l.running_balance_paise, l.is_debit)}</span> },
    // ACC-22. The document behind the row, and whether it opens. A row that
    // does NOT open says why on hover rather than being silently inert — the
    // three causes are different facts (no source recorded, no screen shows
    // that document, the source names no row) and a CA acts on each
    // differently.
    { key: "source", header: "Source", accessor: (l) => sourceLabel(l.source_type), width: "10rem",
      exportValue: (l) => sourceLabel(l.source_type),
      render: (l) => {
        const target = documentTarget(clientId, l);
        if (target) {
          return <span className="text-link group-hover:underline whitespace-nowrap">{target.label} ↗</span>;
        }
        const why = noRouteReason(l);
        return <span className="text-ps-hint whitespace-nowrap" title={why || undefined}>{sourceLabel(l.source_type)}</span>;
      } },
  ];

  const ledgerFilters: FilterDef<LedgerLine>[] = [
    { key: "entry_date", label: "Date", type: "dateRange", accessor: (l) => l.entry_date },
  ];

  const body = (
      <>
        <div className="pb-3 border-b border-ps-border flex items-end gap-3 flex-wrap">
          <div className="w-64">
            <label className="block text-3xs font-medium text-ps-hint mb-1">Account</label>
            <AccountLookup
              accounts={accounts}
              value={accountId}
              onChange={(id: string) => { setAccountId(id); onAccountChange?.(id); }}
              placeholder="— Choose account —"
              ariaLabel="Select account"
            />
          </div>
          <div>
            <label className="block text-3xs font-medium text-ps-hint mb-1">From</label>
            <DateInput aria-label="Ledger from" value={startDate} onChange={(v) => setStartDate(v)}
              className="px-2.5 py-[7px] text-xs border border-ps-border rounded-lg focus:outline-none focus:ring-2 focus:ring-brand" />
          </div>
          <div>
            <label className="block text-3xs font-medium text-ps-hint mb-1">To</label>
            <DateInput aria-label="Ledger to" anchor={startDate || null} notBefore={startDate || null} value={endDate} onChange={(v) => setEndDate(v)}
              className="px-2.5 py-[7px] text-xs border border-ps-border rounded-lg focus:outline-none focus:ring-2 focus:ring-brand" />
          </div>
          <button onClick={() => { setStartDate(fyRange.start); setEndDate(fyRange.end); }} className="text-xs text-link hover:underline pb-1.5">
            Reset to FY {financialYear}
          </button>
          {loading && <RefreshCw size={13} className="animate-spin text-ps-hint mb-1.5" />}
          {/* The WHOLE window, not the page on screen: the server reads it
              through the same paged ledger function, a thousand lines at a
              time, and refuses to print one that does not foot (accounting-16). */}
          <div className="ml-auto pb-0.5">
            <ReportExportButtons report="ledger" clientId={clientId} formats={["pdf", "xlsx"]}
              params={{ account_id: accountId, start_date: startDate, end_date: endDate }}
              disabled={!accountId || loading || !ledger || !hasActivity} />
          </div>
        </div>

        <div>
          {!accountId ? (
            <div className="text-center py-10 text-ps-hint text-sm">Choose an account to view its ledger.</div>
          ) : !loading && ledger && hasActivity ? (
            <div className="space-y-3">
              {/* Opening / Closing are backend-computed context — kept outside the
                  table so search/sort/pagination never repositions them. */}
              <div className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-ps-border bg-ps-bg px-4 py-2 text-xs text-ps-label">
                <span>Opening Balance</span>
                <span className="font-mono font-semibold text-ps-body">{bal(ledger.opening_balance_paise, ledger.opening_is_debit)}</span>
              </div>

              <DataTable
                data={ledger.lines}
                columns={ledgerColumns}
                filters={ledgerFilters}
                getRowId={(l) => l.entry_id}
                // ACC-22 — the drill-through. A row with a document opens it;
                // a row without one does nothing, which is why the Source
                // column carries the reason rather than the click.
                onRowClick={(l) => {
                  const target = documentTarget(clientId, l);
                  if (target) router.push(target.href);
                }}
                // A row with no document is not clickable — no pointer, no
                // click. A third of a real ledger's rows are like that (an
                // entry posted before its path stamped a source), and a row
                // that invites a click and does nothing is worse than an inert
                // one that says why in its Source cell.
                rowClickable={(l) => documentTarget(clientId, l) !== null}
                rowClassName={(l) => (documentTarget(clientId, l) ? "group" : "")}
                searchPlaceholder="Search narration or reference…"
                initialSort={{ key: "entry_date", dir: "asc" }}
                // ONE pager, and it moves the server. These rows are a slice —
                // the table cannot see the other 1,178, so paging them locally
                // was a control that did nothing.
                serverPaged={{
                  total: ledger.total_lines ?? ledger.lines.length,
                  offset: page * pageSize,
                  pageSize,
                  busy: loading,
                  onChange: ({ offset, pageSize: size }) => {
                    setPageSize(size);
                    setPage(Math.floor(offset / size));
                  },
                }}
                exportFilename="ledger"
                persistKey="accounting.ledger"
                emptyTitle="No transactions"
                emptyDescription="No posted transactions for this account in the selected range."
              />

              {/* Opening, closing and both totals describe the WINDOW, not the
                  page — a footer that summed only the visible rows would be a
                  different document, and would change under the reader as they
                  paged. */}
              <div className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-ps-border bg-ps-bg px-4 py-2.5 text-xs font-semibold text-ps-body">
                <span>Closing Balance</span>
                <span className="flex items-center gap-4 font-mono">
                  <span className="text-ps-label">Dr {fmt(ledger.total_debit_paise)}</span>
                  <span className="text-ps-label">Cr {fmt(ledger.total_credit_paise)}</span>
                  <span className="text-ps-ink">{bal(ledger.closing_balance_paise, ledger.closing_is_debit)}</span>
                </span>
              </div>
            </div>
          ) : !loading ? (
            loadFailed ? (
              <div className="text-center py-10">
                <p className="text-sm text-state-problem font-medium mb-2">Couldn&apos;t load this ledger — the request failed or timed out.</p>
                <button disabled={loading} onClick={() => load(true)} className="disabled:opacity-40 text-xs px-3 py-1.5 border border-ps-border rounded-lg hover:bg-ps-bg text-ps-body">Retry</button>
              </div>
            ) : (
              <div className="text-center py-10 text-ps-hint text-sm">No posted transactions for this account in the selected range.</div>
            )
          ) : (
            <TableSkeleton cols={6} rows={6} />
          )}

          {/* WHO this balance is with (ACC-13's other half), beneath the
              ledger that says WHICH DOCUMENT each row came from (ACC-22).
              Same drawer deliberately: a CA reconciling Trade Receivables
              needs both answers at once, and a separate screen is what made
              the control account and the Customer Statement two places that
              could disagree with nobody noticing. Keyed on the account so
              switching account refetches. */}
          {accountId ? (
            <div className="mt-6 border-t border-ps-border pt-5">
              <PartyBreakdown
                key={accountId}
                clientId={clientId}
                accountId={accountId}
                accountName={accountName}
                asOf={endDate}
              />
            </div>
          ) : null}
        </div>
      </>
  );

  if (inline) return <div className="space-y-3">{body}</div>;
  return (
    <Modal title={accountName || "Ledger"} maxWidthClass="max-w-5xl" onClose={onClose}
      note={<>
        Account ledger
        {selectedAccount && (
          <button
            onClick={() => setEditing(true)}
            disabled={!accountsCurrent}
            title={accountsCurrent ? undefined : "Waiting for the current chart of accounts"}
            className="ml-3 text-xs text-link hover:underline disabled:cursor-wait disabled:opacity-60"
          >
            Edit
          </button>
        )}
      </>}>
        {body}

      {editing && selectedAccount && (
        <EditAccountModal
          account={selectedAccount}
          onClose={() => setEditing(false)}
          onSaved={onAccountUpdated}
        />
      )}
    </Modal>
  );
}

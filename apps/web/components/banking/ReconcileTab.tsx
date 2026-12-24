"use client";
// Reconcile (BRS) tab — sessions, manual reconcile, tie-out, report
//
// Moved verbatim out of app/clients/[id]/bank/page.tsx on 2026-09-03, when
// the bank module was rebuilt around ENTRIES (docs/architecture/09-bank-entries.md).
// The 4,964-line page was the reason small changes went unreviewed; each tab
// is its own file now. Behaviour here is unchanged by the move.

import { useEffect, useState, useCallback } from "react";
import { CheckCircle, FileText, Download } from "lucide-react";
import { paiseFromRupeeInput } from "@/lib/money/rupeeInput";
import { api } from "@/lib/api";
import { StatementSkeleton, LoadingRegion, SkeletonText } from "@/components/ui/skeleton";

import { fmt } from "@/components/banking/shared";
import { objectOrNull, objectWithLists } from "@/lib/api/shape";
import { Button } from "@/components/ui/button";
import { Modal } from "@/components/ui/modal";
import { formatDate } from "@/lib/dates/format";
import { DateInput } from "@/components/ui/date-input";
import { useDateProblems } from "@/lib/dates/useDateProblems";
import { usePermissions } from "@/lib/auth/AuthContext";
import { statusWords } from "@/lib/text/statusWords";

// ── Bank Reconciliation ────────────────────────────────────────────────────

// ── Bank Reconciliation (B.4) — sessions, manual reconcile, tie-out, report ──
// Fully backend-driven: the browser renders the session tie-out and item buckets
// and triggers explicit reconcile / unreconcile / complete actions. No accounting
// math happens here. Posting/categorization live in their own tabs — this is the
// statement-vs-book reconciliation only.

interface ReconSummary {
  opening_balance_paise: number; deposits_paise: number; withdrawals_paise: number;
  adjustments_paise: number; reconciled_book_balance_paise: number;
  statement_closing_balance_paise: number; difference_paise: number; reconciles: boolean;
}
interface ReconSession {
  id: string; bank_account_id: string; account_no: string | null;
  statement_start_date: string; statement_end_date: string;
  opening_balance_paise: number; closing_balance_paise: number; adjustments_paise: number;
  /** WHAT the adjustment is. Mandatory whenever the figure is non-zero
   *  (migration 355) — an unexplained plug on a certified reconciliation is
   *  worth nothing to the partner reviewing it. */
  adjustments_reason?: string | null;
  adjustments_set_at?: string | null;
  status: "open" | "in_progress" | "completed"; completed_at: string | null;
  /** Reopen provenance (Tier 2.5). A reopened period is a fact about the books. */
  reopen_count?: number;
  reopened_at?: string | null;
  reopen_reason?: string | null;
}
/** Beginning-balance suggestion + mismatch check (backend computes all of it). */
interface OpeningSuggestion {
  bank_account_id: string;
  /** Where it came from: the last completed reconciliation, or — if there has
   *  never been one — the bank account's own opening balance. */
  source: "previous_reconciliation" | "bank_account_opening";
  previous_reconciliation: {
    reconciliation_id: string; period_end: string;
    closing_balance_paise: number; completed_at: string | null;
  } | null;
  completed_count: number;
  suggested_opening_paise: number;
  /** The books' own record of everything reconciled so far. Equal to the
   *  suggestion unless something changed after a session was completed. */
  reconciled_book_balance_paise: number;
  mismatch_paise: number;
  matches: boolean;
}
interface ReconSummary {
  opening_balance_paise: number; deposits_paise: number; withdrawals_paise: number;
  adjustments_paise: number; reconciled_book_balance_paise: number;
  statement_closing_balance_paise: number; difference_paise: number; reconciles: boolean;
}
/** Tie-out as if the selected transactions were also reconciled (Tier 2.4). */
interface ReconPreview {
  reconciliation_id: string; selected_count: number; ineligible_ids: string[];
  current: ReconSummary; projected: ReconSummary; would_tie_out: boolean;
}
/** Prior certifications of one session (Tier 2.7). */
interface ReconHistory {
  reconciliation_id: string; status: string; reopen_count: number;
  current: { completed_at: string | null; completed_by: string | null;
             summary: ReconSummary | null; ties_out: boolean } | null;
  superseded: {
    completed_at: string | null; completed_by: string | null;
    superseded_at: string | null; superseded_by: string | null;
    reason: string | null; summary: ReconSummary | null; ties_out: boolean;
  }[];
}
/** One reconciling item — a book entry the bank has not seen, or a bank line
 *  the books have not. */
interface BrsItem {
  id: string; date: string; reference_no: string | null;
  particulars: string; amount_paise: number; source: "book" | "bank";
}
/** Totals are exact over every row; `items` is capped at `listed` of `count`,
 *  because on an account nobody has ever reconciled every book entry is a
 *  reconciling item. */
interface BrsBucket {
  items: BrsItem[]; total_paise: number; count: number; listed: number;
}
/** The two-sided Bank Reconciliation Statement (BANK-04) — the DOCUMENT, as
 *  against `ReconReport`, which is the tie-out. Computed server-side by
 *  public.bank_reconciling_items; nothing here recomputes it. */
interface Brs {
  reconciliation: ReconSession;
  book_balance_paise: number;
  unpresented_cheques: BrsBucket;
  deposits_in_transit: BrsBucket;
  bank_credits_not_in_books: BrsBucket;
  bank_debits_not_in_books: BrsBucket;
  computed_bank_balance_paise: number;
  statement_balance_paise: number | null;
  difference_paise: number | null;
  agrees: boolean | null;
  gap: string | null;
  /** Whether this is the certified document frozen at completion, or a live
   *  computation. A period completed before this existed gets a live one. */
  frozen: boolean;
}
interface ReconLine {
  id: string; transaction_date: string; description: string; reference_no: string | null;
  debit_paise: number; credit_paise: number; posted_journal_id: string | null;
  exception_reason: string | null;
}
interface ReconReport {
  reconciliation: ReconSession; summary: ReconSummary; ties_out: boolean;
  reconciled: ReconLine[]; unreconciled: ReconLine[]; exceptions: ReconLine[];
  /** BANK-23 — in the period, on the statement, and not in the books. Optional
   *  because a session completed before BANK-23 serves a frozen snapshot (F2)
   *  that has no such key, and a certified report never recomputes. */
  not_passed?: ReconLine[];
  counts: { reconciled: number; unreconciled: number; exceptions: number; not_passed?: number };
  /** On a completed period: the lines dated in it that it does not include and that were imported or posted after it was completed
   *  (POST-A-692), with the server's sentence. Absent on an open period, and on an older server. */
  added_after_completion?: { count: number; deposits_paise: number; withdrawals_paise: number; sentence?: string } | null;
}

/** The buckets that are NOT a work list on this screen. Exceptions belong to
 *  another session; not-passed lines have no journal to reconcile, so there is
 *  nothing here to tick — the answer is Bank › Entries. Both therefore hide the
 *  checkboxes and the action bar, and the one place that decides it is here so
 *  a third read-only bucket cannot be added and forgotten. */
const READ_ONLY_VIEWS = ["exceptions", "not_passed"] as const;
type ReconView = "unreconciled" | "reconciled" | "exceptions" | "not_passed";
const isReadOnlyView = (v: ReconView) => (READ_ONLY_VIEWS as readonly string[]).includes(v);

/**
 * A reconciliation figure as typed → integer paise, or null if it is not an
 * amount. The callers below refuse rather than submit a null.
 *
 * This was `Math.round(parseFloat(s || "0") * 100)`, and a bank reconciliation
 * is the one screen where a silently coerced number is guaranteed not to be
 * noticed: the whole point is that the statement and the ledger agree, so an
 * opening balance read as ₹1 instead of ₹1,25,000 presents as a difference to
 * chase rather than as a typo to correct.
 */
const toPaise = (s: string): number | null => paiseFromRupeeInput(s || "0");

/** The message shown when one of them is not an amount. One wording, because
 *  all three fields are the same kind of mistake. */
const NOT_AN_AMOUNT = "Enter the amount in rupees, e.g. 125000 or 125000.50 (commas only where an amount is usually grouped, as in 1,25,000).";

export function BankReconciliation({ clientId, onGoToEntries }: {
  clientId: string;
  /** Switch the page to Entries, focused on this bank account. Optional so the
   *  component still renders standalone; when absent the not-passed bucket
   *  still LISTS the lines, which is the part that cannot be done elsewhere. */
  onGoToEntries?: (bankAccountId: string) => void;
}) {
  const [sessions, setSessions] = useState<ReconSession[]>([]);
  const [selectedId, setSelectedId] = useState<string>("");
  const [report, setReport] = useState<ReconReport | null>(null);
  const [loading, setLoading] = useState(true);
  const [loadingReport, setLoadingReport] = useState(false);
  const [busy, setBusy] = useState(false);
  const [showNew, setShowNew] = useState(false);
  const [view, setView] = useState<ReconView>("unreconciled");
  const [sel, setSel] = useState<Record<string, boolean>>({});
  const [error, setError] = useState<string | null>(null);
  const [bankAccounts, setBankAccounts] = useState<{ id: string; bank_name: string; account_no: string }[]>([]);
  const [form, setForm] = useState({ bank_account_id: "", start: "", end: "", opening: "", closing: "" });
  // Unreadable text in a statement date holds the save and says which date: the box hands up "" for it, the same as a blank box.
  const dates = useDateProblems();
  // Where this account's next reconciliation should start, fetched as soon as an
  // account is picked. The opening balance is not a matter of opinion — it is
  // the closing balance the last completed reconciliation tied out to, and it is
  // already stored in that session's frozen snapshot. Typing it by hand meant a
  // typo produced a reconciliation that tied out perfectly to the wrong number.
  const [opening, setOpening] = useState<OpeningSuggestion | null>(null);
  const [openingLoading, setOpeningLoading] = useState(false);
  const [reopening, setReopening] = useState(false);
  const [reopenReason, setReopenReason] = useState("");
  // Reopening a completed reconciliation asks `accounting` `approve`, a Partner's alone; the button was offered to everyone who
  // can reconcile and answered a 403 (POST-A-455).
  const { can: canDo, resolved: permissionsRead } = usePermissions();
  const mayReopen = canDo("accounting", "approve");
  // Setting an adjustment asks `banking` `approve`, a Manager's and above; the box and its Apply were drawn to an Executive and
  // came back a 403 (POST-A-455).
  const mayAdjust = canDo("banking", "approve");
  const [lineSearch, setLineSearch] = useState("");
  const [lineSort, setLineSort] = useState<"date" | "-date" | "amount" | "-amount">("date");
  // The tie-out AS IF the current selection were reconciled. Computed on the
  // server by the same tie-out the real reconcile uses — a second copy of that
  // formula in the browser is exactly the drift this codebase has paid for
  // before, so the round trip is the point rather than a compromise.
  const [projection, setProjection] = useState<ReconPreview | null>(null);
  const [showHistory, setShowHistory] = useState(false);
  const [history, setHistory] = useState<ReconHistory | null>(null);
  const [adj, setAdj] = useState("");
  const [adjReason, setAdjReason] = useState("");
  const [brs, setBrs] = useState<Brs | null>(null);
  // The statement that did not answer is not one that was never built: the server says "no ledger account is linked" inside a successful
  // answer, so a request that failed is told apart and the panel says so instead of vanishing (POST-A-515 (d)).
  const [brsFailed, setBrsFailed] = useState(false);
  const [showBrs, setShowBrs] = useState(false);

  const loadSessions = useCallback(async () => {
    if (!clientId || clientId === "_placeholder") return;
    setLoading(true);
    try {
      const res = (await api.banking.reconciliations.list({ client_id: clientId })) as { success: boolean; data: ReconSession[] };
      if (!res.success) throw new Error("Couldn't load reconciliation sessions.");
      setSessions(res.data ?? []);
      setError(null);
    } catch (e) {
      setSessions([]);
      setError(e instanceof Error ? e.message : "Couldn't load reconciliation sessions.");
    } finally {
      setLoading(false);
    }
  }, [clientId]);

  const loadBankAccounts = useCallback(async () => {
    try {
      const res = (await api.banking.listBankAccounts({ client_id: clientId })) as { success: boolean; data: { id: string; bank_name: string; account_no: string }[] };
      if (res.success) setBankAccounts(res.data ?? []);
    } catch { /* non-blocking */ }
  }, [clientId]);

  useEffect(() => { loadSessions(); loadBankAccounts(); }, [loadSessions, loadBankAccounts]);

  const loadReport = useCallback(async (id: string) => {
    setLoadingReport(true); setSel({}); setError(null);
    try {
      // report() and brs() are two independent reads of the same session, so
      // they fire together rather than the tie-out waiting on the document as
      // well — this was the serial staircase behind the slow-load finding.
      // brs() is caught on its own, same as before: it needs a ledger account
      // linked to the bank account and says so when there is none, which must
      // not take the reconciling screen down with it.
      const [res, b] = await Promise.all([
        api.banking.reconciliations.report(id) as Promise<{ success: boolean; data: ReconReport }>,
        (api.banking.reconciliations.brs(id) as Promise<{ success: boolean; data: Brs }>)
          .catch(() => ({ success: false, data: null as unknown as Brs })),
      ]);
      if (!res.success) throw new Error("Couldn't load the reconciliation report.");
      // The screen reads `report.reconciliation.status`, `report.summary.*` and `report.counts.*` (POST-A-360): a report without them is
      // no report, and is said to be one this screen cannot read rather than thrown on at the first read.
      const shaped = objectWithLists<ReconReport>(res.data, "reconciled", "unreconciled", "exceptions");
      if (!shaped || !objectOrNull(shaped.reconciliation) || !objectOrNull(shaped.summary) || !objectOrNull(shaped.counts)) {
        throw new Error("The reconciliation report came back in a shape this screen cannot read.");
      }
      setReport(shaped);
      setAdj(((shaped.reconciliation.adjustments_paise || 0) / 100).toFixed(2));
      setAdjReason(shaped.reconciliation.adjustments_reason || "");
      setBrs(b.success ? b.data : null);
      setBrsFailed(!b.success);
    } catch (e) {
      setReport(null);
      setError(e instanceof Error ? e.message : "Couldn't load the reconciliation report.");
    } finally {
      setLoadingReport(false);
    }
  }, []);
  useEffect(() => { if (selectedId) loadReport(selectedId); else setReport(null); }, [selectedId, loadReport]);

  async function refresh() { await loadReport(selectedId); await loadSessions(); }

  // Fetch the suggestion when the account changes, and prefill the field with
  // it. The CA can still overwrite it — this is a default, not a lock.
  useEffect(() => {
    if (!showNew || !form.bank_account_id || !clientId || clientId === "_placeholder") {
      setOpening(null);
      return;
    }
    let cancelled = false;
    setOpeningLoading(true);
    (async () => {
      try {
        const res = (await api.banking.reconciliations.openingSuggestion({
          client_id: clientId, bank_account_id: form.bank_account_id,
        })) as { success: boolean; data: OpeningSuggestion };
        if (cancelled || !res.success) return;
        setOpening(res.data);
        setForm((f) => ({ ...f, opening: (res.data.suggested_opening_paise / 100).toFixed(2) }));
      } catch {
        if (!cancelled) setOpening(null);   // non-blocking: the field stays manual
      } finally {
        if (!cancelled) setOpeningLoading(false);
      }
    })();
    return () => { cancelled = true; };
  }, [showNew, form.bank_account_id, clientId]);

  async function createSession() {
    setError(null);
    if (dates.first) { dates.refuseWith(setError); return; }
    if (!form.bank_account_id || !form.start || !form.end) { setError("Bank account and statement dates are required."); return; }
    // The end box only HINTS when it is before the start (a hint is not a problem), so the window came to the server reversed and was refused
    // there as "Value error, statement_end_date must not precede statement_start_date."
    if (form.end < form.start) { setError("Statement end: it is before the statement start."); return; }
    const opening = toPaise(form.opening);
    const closing = toPaise(form.closing);
    if (opening === null || closing === null) { setError(NOT_AN_AMOUNT); return; }
    setBusy(true);
    try {
      const res = (await api.banking.reconciliations.create({
        client_id: clientId, bank_account_id: form.bank_account_id,
        statement_start_date: form.start, statement_end_date: form.end,
        opening_balance_paise: opening, closing_balance_paise: closing,
      })) as { success: boolean; data: ReconSession; error: string | null };
      if (res.success) { setShowNew(false); setForm({ bank_account_id: "", start: "", end: "", opening: "", closing: "" }); await loadSessions(); setSelectedId(res.data.id); }
      else setError(res.error ?? "Could not open reconciliation.");
    } catch (e) { setError(e instanceof Error ? e.message : "Could not open reconciliation."); }
    finally { setBusy(false); }
  }

  // Debounced so ticking through a list is one request at the end of a burst,
  // not one per checkbox.
  // Derived here rather than from the `completed` / `selectedIds` consts below,
  // which are declared after the hooks.
  const selectionKey = Object.keys(sel).filter((k) => sel[k]).sort().join(",");
  const isCompleted = report?.reconciliation.status === "completed";
  useEffect(() => {
    if (!selectedId || isCompleted || view !== "unreconciled" || selectionKey === "") {
      setProjection(null);
      return;
    }
    let cancelled = false;
    const timer = setTimeout(async () => {
      try {
        const res = (await api.banking.reconciliations.preview(selectedId, selectionKey.split(","))) as
          { success: boolean; data: ReconPreview };
        if (!cancelled && res.success) setProjection(objectWithLists<ReconPreview>(res.data, "ineligible_ids"));
      } catch {
        if (!cancelled) setProjection(null);   // non-blocking: the indicator just hides
      }
    }, 250);
    return () => { cancelled = true; clearTimeout(timer); };
  }, [selectedId, isCompleted, view, selectionKey]);

  const loadHistory = useCallback(async () => {
    if (!selectedId) return;
    try {
      const res = (await api.banking.reconciliations.history(selectedId)) as
        { success: boolean; data: ReconHistory };
      if (res.success) setHistory(objectWithLists<ReconHistory>(res.data, "superseded"));
    } catch { setHistory(null); }
  }, [selectedId]);
  useEffect(() => { if (showHistory) loadHistory(); }, [showHistory, loadHistory]);
  useEffect(() => { setShowHistory(false); setHistory(null); setLineSearch(""); }, [selectedId]);

  /** Leave the Reopen dialog without reopening: what was typed and anything it was told go with it. */
  function closeReopen() { setReopening(false); setReopenReason(""); setError(null); }

  async function doReopen() {
    setBusy(true); setError(null);
    try {
      const res = (await api.banking.reconciliations.reopen(selectedId, reopenReason.trim())) as
        { success: boolean; error?: string | null };
      if (!res.success) { setError(res.error ?? "Could not reopen this reconciliation."); return; }
      setReopening(false); setReopenReason("");
      await refresh();
    } catch (e) {
      // A non-Partner gets a 403 here — surface it rather than failing silently.
      setError(e instanceof Error ? e.message : "Could not reopen this reconciliation.");
    } finally { setBusy(false); }
  }

  async function act(fn: () => Promise<unknown>) {
    setBusy(true); setError(null);
    try {
      const res = (await fn()) as { success: boolean; error: string | null };
      if (res && res.success === false) setError(res.error ?? "Action failed.");
      await refresh();
      // The action completed — clear the row selection. Reconciled rows move to
      // a different view, so keeping their ids selected just leaves a stale
      // "N selected" count counting ghosts. (A thrown error below keeps the
      // selection for a retry.) Mirrors the shared DataTable behavior.
      setSel({});
    } catch (e) { setError(e instanceof Error ? e.message : "Action failed."); }
    finally { setBusy(false); }
  }

  const completed = report?.reconciliation.status === "completed";
  const selectedIds = Object.keys(sel).filter((k) => sel[k]);

  // Filter / sort over the loaded lines. Pure presentation — matching text and
  // ordering rows is not accounting, so it stays in the browser. Every figure
  // shown still comes from the backend.
  const lines = (() => {
    const rows = report ? [...(report[view] ?? [])] : [];
    const q = lineSearch.trim().toLowerCase();
    const filtered = q
      ? rows.filter((t) =>
          (t.description || "").toLowerCase().includes(q) ||
          (t.reference_no || "").toLowerCase().includes(q) ||
          String(t.transaction_date).includes(q))
      : rows;
    const dir = lineSort.startsWith("-") ? -1 : 1;
    const key = lineSort.replace(/^-/, "");
    return filtered.sort((a, b) => {
      if (key === "amount") {
        const av = (a.credit_paise || 0) - (a.debit_paise || 0);
        const bv = (b.credit_paise || 0) - (b.debit_paise || 0);
        return (av - bv) * dir;
      }
      return String(a.transaction_date).localeCompare(String(b.transaction_date)) * dir;
    });
  })();
  const statusBadge = (s: string) => s === "completed" ? "bg-state-ready-surface text-state-ready" : s === "in_progress" ? "bg-state-attention-surface text-state-attention" : "bg-ps-muted text-ps-label";

  return (
    <div className="space-y-4 max-w-4xl mx-auto">
      {/* Session selector */}
      <div className="bg-white rounded-xl border border-ps-border p-4 flex items-end gap-3 flex-wrap shadow-sm">
        <div className="flex-1 min-w-[240px]">
          <label className="block text-xs font-medium text-ps-label mb-1.5">Reconciliation session</label>
          {loading ? (
            <LoadingRegion label="Loading reconciliation sessions">
              <div className="h-9 bg-ps-bg rounded animate-pulse" />
            </LoadingRegion>
          ) : (
            <select aria-label="Reconciliation session" value={selectedId} onChange={(e) => setSelectedId(e.target.value)} className="w-full px-3 py-2 text-sm border border-ps-border rounded-lg focus:outline-none focus:ring-2 focus:ring-brand">
              <option value="">— Select a reconciliation —</option>
              {sessions.map((s) => <option key={s.id} value={s.id}>{formatDate(s.statement_start_date)} → {formatDate(s.statement_end_date)} · {s.account_no ?? "account"} · {statusWords(s.status)}</option>)}
            </select>
          )}
        </div>
        <button onClick={() => { setShowNew((v) => !v); setSelectedId(""); setError(null); }} className="text-xs px-3 py-2 border border-ps-border rounded-lg hover:bg-ps-bg text-ps-label">
          {showNew ? "Cancel" : "New Reconciliation"}
        </button>
      </div>

      {error && <p role="alert" className="text-xs text-state-problem bg-state-problem-surface border border-state-problem-border rounded-lg p-3">{error}</p>}

      {/* New session form */}
      {showNew && (
        <div className="bg-white rounded-xl border border-ps-border p-4 space-y-3 shadow-sm">
          <p className="text-xs font-semibold text-ps-body">Open a reconciliation</p>
          <div className="grid grid-cols-2 gap-3 max-sm:grid-cols-1">
            <label className="block col-span-2 max-sm:col-span-1">
              <span className="text-2xs font-medium text-ps-label">Bank account</span>
              <select value={form.bank_account_id} onChange={(e) => setForm((f) => ({ ...f, bank_account_id: e.target.value }))} className="mt-1 w-full px-2 py-1.5 text-xs border border-ps-border rounded focus:outline-none focus:ring-1 focus:ring-brand">
                <option value="">— Select bank account —</option>
                {bankAccounts.map((b) => <option key={b.id} value={b.id}>{b.bank_name} · {b.account_no}</option>)}
              </select>
            </label>
            <label htmlFor="recon-start" className="block"><span className="text-2xs font-medium text-ps-label">Statement start</span>
              <DateInput id="recon-start" value={form.start} onChange={(iso) => setForm((f) => ({ ...f, start: iso }))}
                onStateChange={dates.watch("start", "Statement start")}
                className="mt-1 w-full px-2 py-1.5 text-xs border border-ps-border rounded focus:outline-none focus:ring-1 focus:ring-brand" /></label>
            <label htmlFor="recon-end" className="block"><span className="text-2xs font-medium text-ps-label">Statement end</span>
              {/* The end belongs on or after the start, so a short form is read on that side of it (lib/dates/typedDate notBefore). */}
              <DateInput id="recon-end" value={form.end} onChange={(iso) => setForm((f) => ({ ...f, end: iso }))}
                onStateChange={dates.watch("end", "Statement end")} anchor={form.start || undefined} notBefore={form.start || undefined}
                className="mt-1 w-full px-2 py-1.5 text-xs border border-ps-border rounded focus:outline-none focus:ring-1 focus:ring-brand" /></label>
            <label className="block"><span className="text-2xs font-medium text-ps-label">Opening balance (₹)</span>
              <input type="number" step="0.01" value={form.opening} onChange={(e) => setForm((f) => ({ ...f, opening: e.target.value }))} placeholder="0.00" className="mt-1 w-full px-2 py-1.5 text-xs border border-ps-border rounded text-right focus:outline-none focus:ring-1 focus:ring-brand" /></label>
            <label className="block"><span className="text-2xs font-medium text-ps-label">Closing balance (₹)</span>
              <input type="number" step="0.01" value={form.closing} onChange={(e) => setForm((f) => ({ ...f, closing: e.target.value }))} placeholder="0.00" className="mt-1 w-full px-2 py-1.5 text-xs border border-ps-border rounded text-right focus:outline-none focus:ring-1 focus:ring-brand" /></label>
          </div>

          {/* Where the opening balance came from, and whether the books agree. */}
          {openingLoading && <p className="text-3xs text-ps-hint">Looking up the previous reconciliation…</p>}
          {opening && !openingLoading && (
            <>
              <p className="text-3xs text-ps-hint">
                {opening.source === "previous_reconciliation" && opening.previous_reconciliation ? (
                  <>Carried forward from the reconciliation completed to {formatDate(opening.previous_reconciliation.period_end)} — closing {fmt(opening.suggested_opening_paise)}.</>
                ) : (
                  <>First reconciliation for this account — starting from its opening balance of {fmt(opening.suggested_opening_paise)}.</>
                )}
              </p>
              {!opening.matches && (
                <div className="rounded-lg border border-state-attention-border bg-state-attention-surface px-3 py-2">
                  <p className="text-2xs font-semibold text-state-attention">
                    Beginning balance doesn&apos;t match the books
                  </p>
                  <p className="text-3xs text-state-attention mt-1">
                    The last completed reconciliation closed at {fmt(opening.suggested_opening_paise)}, but the
                    books&apos; own record of everything reconciled so far comes to{" "}
                    {fmt(opening.reconciled_book_balance_paise)} — a difference of{" "}
                    <strong>{fmt(Math.abs(opening.mismatch_paise))}</strong>. Something changed after that
                    reconciliation was completed: a transaction un-reconciled, an adjustment altered, or a
                    posted journal reversed.
                  </p>
                  <p className="text-3xs text-state-attention mt-1">
                    You can still open this period — but the difference will follow you into it, so it is
                    worth finding first.
                  </p>
                </div>
              )}
            </>
          )}

          <Button variant="plain" size="none" onClick={createSession} disabled={busy} className="text-xs px-4 py-1.5 bg-gold text-brand-dark rounded hover:bg-gold-hover disabled:opacity-50">Open Reconciliation</Button>
        </div>
      )}

      {/* Selected session */}
      {selectedId && (loadingReport ? <StatementSkeleton sections={1} rowsPerSection={4} /> : report && (
        <>
          {/* Tie-out summary (cash-flow style reconciles flag) */}
          <div className="bg-white rounded-xl border border-ps-border p-4 space-y-3 shadow-sm">
            <div className="flex items-center justify-between">
              <p className="text-xs font-semibold text-ps-body">Balance tie-out</p>
              <span className={`text-3xs px-2 py-0.5 rounded-full font-medium ${statusBadge(report.reconciliation.status)}`}>{report.reconciliation.status}</span>
            </div>
            <div className="grid grid-cols-2 gap-x-6 gap-y-1 text-xs font-mono">
              <Row label="Opening balance" paise={report.summary.opening_balance_paise} />
              <Row label="+ Deposits (reconciled)" paise={report.summary.deposits_paise} />
              <Row label="− Withdrawals (reconciled)" paise={report.summary.withdrawals_paise} />
              <Row label="± Adjustments" paise={report.summary.adjustments_paise} />
              {report.summary.adjustments_paise !== 0 && (
                // The figure alone is what BANK-05 is about. Beside it on the
                // screen, beside it on the PDF.
                <p className="col-span-2 -mt-0.5 text-2xs font-sans text-ps-label pl-3">
                  {report.reconciliation.adjustments_reason || "No reason recorded."}
                </p>
              )}
              <Row label="= Reconciled book balance" paise={report.summary.reconciled_book_balance_paise} strong />
              <Row label="Statement closing balance" paise={report.summary.statement_closing_balance_paise} strong />
            </div>
            <div className={`flex items-center justify-between rounded-lg px-3 py-2 ${report.ties_out ? "bg-state-ready-surface" : "bg-state-problem-surface"}`}>
              <span className={`text-xs font-medium flex items-center gap-1.5 ${report.ties_out ? "text-money-in" : "text-money-out"}`}>
                {report.ties_out ? <><CheckCircle size={14} /> Statement ties out to the book balance</> : <>Difference {fmt(Math.abs(report.summary.difference_paise))} — does not tie out</>}
              </span>
            </div>

            {/* THE DOCUMENT (BANK-04). Everything above is the tie-out — every
                row of it a STATEMENT line, which is the right shape for the WORK
                of reconciling. This is what an accountant means by a BRS, and
                what an auditor asks for: it reads the BOOK side too, so a cheque
                issued and entered but not yet presented finally has a row.
                Collapsed by default because the tie-out is what the CA works
                against day to day. */}
            {brsFailed && (
              <p role="status" className="text-2xs text-state-attention bg-state-attention-surface border border-state-attention-border rounded px-3 py-2">
                The Bank Reconciliation Statement could not be read, so it is not shown. It is not blank; open this reconciliation again to read it.
              </p>
            )}
            {brs && (
              <div className="border border-ps-border rounded-lg">
                <button
                  onClick={() => setShowBrs((v) => !v)}
                  className="w-full flex items-center justify-between px-3 py-2 text-xs font-medium text-ps-body hover:bg-ps-bg"
                >
                  <span>Bank Reconciliation Statement{brs.frozen ? " (as certified)" : ""}</span>
                  <span className="text-ps-label">{showBrs ? "Hide" : "Show"}</span>
                </button>
                {showBrs && (
                  <div className="px-3 pb-3 space-y-1 text-xs font-mono">
                    <Row label="Balance as per Cash Book (books)" paise={brs.book_balance_paise} strong />
                    <BrsBucketRows label="Add: cheques issued but not yet presented"
                                   bucket={brs.unpresented_cheques} />
                    <BrsBucketRows label="Less: deposits banked but not yet credited"
                                   bucket={brs.deposits_in_transit} />
                    <BrsBucketRows label="Add: credited by the bank, not in the books"
                                   bucket={brs.bank_credits_not_in_books} />
                    <BrsBucketRows label="Less: debited by the bank, not in the books"
                                   bucket={brs.bank_debits_not_in_books} />
                    <Row label="= Balance as per Pass Book (bank)"
                         paise={brs.computed_bank_balance_paise} strong />
                    {brs.statement_balance_paise !== null && (
                      <>
                        <Row label="Balance per the statement" paise={brs.statement_balance_paise} />
                        <div className={`mt-1 rounded px-2 py-1.5 font-sans text-2xs ${brs.agrees ? "bg-state-ready-surface text-state-ready" : "bg-state-problem-surface text-state-problem"}`}>
                          {brs.agrees
                            ? "The books reconcile to the statement."
                            : `Unexplained difference ${fmt(Math.abs(brs.difference_paise ?? 0))} — something is neither in the books nor accounted for above.`}
                        </div>
                      </>
                    )}
                    {brs.gap && (
                      <p className="font-sans text-2xs text-state-attention bg-state-attention-surface border border-state-attention-border rounded px-2 py-1.5">
                        {brs.gap}
                      </p>
                    )}
                  </div>
                )}
              </div>
            )}

            {/* An adjustment is the one figure here that can force a period to
                tie out, and completing freezes a certified PDF. So it asks what
                it IS, refuses a non-zero figure without one (the server and a
                DB CHECK refuse it too), and is offered only to someone who may
                set one, because the server answers 403 to anyone else. */}
            {!completed && permissionsRead && !mayAdjust && (
              <p className="text-3xs text-ps-hint pt-1">
                Recording an adjustment needs permission to approve bank reconciliations, so the box is not shown to you. An adjustment
                already recorded is in the figures above, with its reason.
              </p>
            )}
            {!completed && mayAdjust && (
              <div className="pt-1 space-y-1.5">
                <div className="flex items-center gap-2">
                  <span className="text-2xs text-ps-label">Adjustment (₹)</span>
                  <input aria-label="Adjustment (₹)" type="number" step="0.01" value={adj} onChange={(e) => setAdj(e.target.value)} className="w-28 px-2 py-1 text-xs border border-ps-border rounded text-right focus:outline-none focus:ring-1 focus:ring-brand" />
                  <input aria-label="What the adjustment is"
                    type="text" value={adjReason} onChange={(e) => setAdjReason(e.target.value)}
                    placeholder="What is it? e.g. bank charges debited 31 Mar, not yet in the books"
                    className="flex-1 min-w-0 px-2 py-1 text-xs border border-ps-border rounded focus:outline-none focus:ring-1 focus:ring-brand"
                  />
                  <button
                    onClick={() => {
                      const paise = toPaise(adj);
                      if (paise === null) { setError(NOT_AN_AMOUNT); return; }
                      const reason = adjReason.trim();
                      if (paise !== 0 && reason.length < 10) {
                        setError("Say what this adjustment is, in at least 10 characters. "
                                 + "It is printed on the reconciliation.");
                        return;
                      }
                      act(() => api.banking.reconciliations.setAdjustment(
                        selectedId, paise, paise === 0 ? null : reason));
                    }}
                    disabled={busy}
                    className="text-2xs px-2 py-1 border border-ps-border rounded hover:bg-ps-bg text-ps-label"
                  >Apply</button>
                </div>
                <p className="text-3xs text-ps-hint">
                  The reason is printed on the reconciliation. Set the figure to 0 to remove an adjustment.
                </p>
              </div>
            )}
            <div className="flex items-center gap-2 pt-1 border-t border-ps-border">
              <button onClick={() => api.banking.reconciliations.exportCsv(selectedId)} className="text-xs px-3 py-1.5 border border-ps-border rounded hover:bg-ps-bg text-ps-label flex items-center gap-1.5"><Download size={12} /> CSV</button>
              {/* The document a CA actually hands to a client or an auditor.
                  For a completed session it renders the FROZEN snapshot. */}
              <button onClick={() => api.banking.reconciliations.exportPdf(selectedId)} className="text-xs px-3 py-1.5 border border-ps-border rounded hover:bg-ps-bg text-ps-label flex items-center gap-1.5"><FileText size={12} /> PDF</button>
              <button onClick={() => setShowHistory((v) => !v)} className="text-xs px-3 py-1.5 border border-ps-border rounded hover:bg-ps-bg text-ps-label">
                {showHistory ? "Hide history" : "History"}
              </button>
              {!completed && (
                <button onClick={() => act(() => api.banking.reconciliations.complete(selectedId))} disabled={busy || !report.ties_out} title={report.ties_out ? "" : "Reconcile until the statement ties out"} className="text-xs px-4 py-1.5 bg-state-ready text-white rounded hover:bg-state-ready/90 disabled:opacity-50 disabled:cursor-not-allowed ml-auto">Complete Reconciliation</button>
              )}
              {completed && (
                <>
                  <span className="text-2xs text-money-in ml-auto flex items-center gap-1"><CheckCircle size={12} /> Completed {report.reconciliation.completed_at ? formatDate(String(report.reconciliation.completed_at)) : ""} · locked</span>
                  {/* The deliberate escape hatch, and a Partner's alone: it is offered only to someone the route admits. */}
                  {mayReopen && (
                    <button onClick={() => setReopening(true)} disabled={busy}
                      className="text-2xs px-2.5 py-1 border border-ps-border rounded hover:bg-ps-bg text-ps-label">
                      Reopen…
                    </button>
                  )}
                </>
              )}
            </div>

            {/* A completed period whose month gained lines afterwards no longer covers every line of it (POST-A-692): the frozen
                report stays as it was certified, and the server says what has happened since. */}
            {completed && (report.added_after_completion?.count ?? 0) > 0 && report.added_after_completion?.sentence && (
              <p role="status" className="text-xs text-state-attention bg-state-attention-surface border border-state-attention-border rounded px-3 py-2">
                {report.added_after_completion.sentence}{mayReopen ? "" : " A Partner can reopen it."}
              </p>
            )}

            {/* A period that has been reopened is a fact about the books, so it
                stays visible on the session rather than only in the audit log. */}
            {(report.reconciliation.reopen_count ?? 0) > 0 && (
              <p className="text-3xs text-state-attention bg-state-attention-surface border border-state-attention-border rounded px-3 py-2">
                Reopened {report.reconciliation.reopen_count}
                {report.reconciliation.reopen_count === 1 ? " time" : " times"}
                {report.reconciliation.reopened_at ? ` · last on ${formatDate(String(report.reconciliation.reopened_at))}` : ""}
                {report.reconciliation.reopen_reason ? ` — “${report.reconciliation.reopen_reason}”` : ""}
              </p>
            )}
          </div>

          {reopening && (
            // The shared dialog (POST-A-130): named, modal, Tab kept inside, focus given back. Its close (Escape, a click beside it, its ×)
            // and its Cancel are held while the reopening is being recorded.
            <Modal title="Reopen this reconciliation" maxWidthClass="max-w-md" onClose={() => { if (!busy) closeReopen(); }}
              note={<>{formatDate(report.reconciliation.statement_start_date)} → {formatDate(report.reconciliation.statement_end_date)}</>}
              footer={<>
                <button disabled={busy} onClick={closeReopen}
                  className="text-xs px-4 py-2 border border-ps-border rounded-lg hover:bg-ps-bg disabled:opacity-40">Cancel</button>
                <Button variant="plain" size="none" onClick={doReopen} disabled={busy || reopenReason.trim().length < 10}
                  className="text-xs px-4 py-2 bg-state-attention text-white rounded-lg hover:bg-state-attention/90 disabled:opacity-40">
                  {busy ? "Reopening…" : "Reopen"}
                </Button>
              </>}>
                  <p className="text-2xs text-ps-label">
                    This undoes a completed period so it can be corrected. The report as it was
                    certified is kept, the change is recorded against your name, and the period must
                    tie out again before it can be completed. Reconciled transactions stay reconciled
                    — untick whatever was wrong after reopening.
                  </p>
                  <label className="block">
                    <span className="text-2xs font-medium text-ps-label">Reason *</span>
                    <textarea value={reopenReason} onChange={(e) => setReopenReason(e.target.value)} rows={3}
                      placeholder="e.g. April rent was reconciled into March by mistake"
                      className="mt-1 w-full px-2 py-1.5 text-xs border border-ps-border rounded focus:outline-none focus:ring-1 focus:ring-brand" />
                    <span className="text-3xs text-ps-hint">At least 10 characters — this goes into the audit trail.</span>
                  </label>
                  {error && <p role="alert" className="text-xs text-state-problem bg-state-problem-surface rounded px-3 py-2">{error}</p>}
            </Modal>
          )}

          {/* Prior certifications (Tier 2.7). A session can be completed,
              reopened and completed again; only the newest snapshot lives on the
              session, the rest are preserved in reopen_history. */}
          {showHistory && (
            <div className="bg-white rounded-xl border border-ps-border p-4 space-y-2 shadow-sm">
              <p className="text-xs font-semibold text-ps-body">Certification history</p>
              {!history ? (
                <LoadingRegion label="Loading the certification history"><SkeletonText lines={3} /></LoadingRegion>
              ) : !history.current && history.superseded.length === 0 ? (
                <p className="text-2xs text-ps-hint">
                  This reconciliation has never been completed, so there is nothing certified yet.
                </p>
              ) : (
                <div className="divide-y divide-ps-border">
                  {history.current && (
                    <div className="py-2 flex items-start justify-between gap-3">
                      <div className="min-w-0">
                        <p className="text-2xs font-medium text-ps-ink">
                          Current certification
                          <span className="ml-2 text-3xs px-1.5 py-0.5 rounded-full bg-state-ready-surface text-state-ready">in force</span>
                        </p>
                        <p className="text-3xs text-ps-hint mt-0.5">
                          Completed {formatDate(String(history.current.completed_at ?? ""))}
                        </p>
                      </div>
                      <span className="text-2xs font-mono shrink-0">
                        {history.current.summary ? fmt(history.current.summary.statement_closing_balance_paise) : "—"}
                      </span>
                    </div>
                  )}
                  {history.superseded.map((h, i) => (
                    <div key={i} className="py-2 flex items-start justify-between gap-3">
                      <div className="min-w-0">
                        <p className="text-2xs font-medium text-ps-label">
                          Superseded certification
                          <span className="ml-2 text-3xs px-1.5 py-0.5 rounded-full bg-ps-muted text-ps-label">replaced</span>
                        </p>
                        <p className="text-3xs text-ps-hint mt-0.5">
                          Completed {formatDate(String(h.completed_at ?? ""))} · reopened{" "}
                          {formatDate(String(h.superseded_at ?? ""))}
                          {h.reason ? ` — “${h.reason}”` : ""}
                        </p>
                      </div>
                      <span className="text-2xs font-mono text-ps-label shrink-0">
                        {h.summary ? fmt(h.summary.statement_closing_balance_paise) : "—"}
                      </span>
                    </div>
                  ))}
                </div>
              )}
            </div>
          )}

          {/* Item buckets + find/sort. A long statement is unusable without
              them — hunting one ₹4,500 line in 300 rows is the actual work. */}
          <div className="flex flex-wrap items-center gap-2">
            <div className="flex gap-1 bg-ps-muted p-1 rounded-lg w-fit">
              {([["unreconciled", "Unreconciled", report.counts.unreconciled], ["reconciled", "Reconciled", report.counts.reconciled], ["exceptions", "Exceptions", report.counts.exceptions], ["not_passed", "Not yet passed", report.counts.not_passed ?? 0]] as const).map(([id, label, n]) => (
                <button key={id} onClick={() => { setView(id); setSel({}); }} className={`px-3 py-1.5 rounded-md text-xs font-medium transition-colors ${view === id ? "bg-white text-ps-ink shadow-sm" : "text-ps-label hover:text-ps-body"}`}>{label} ({n})</button>
              ))}
            </div>
            <input
              value={lineSearch} onChange={(e) => setLineSearch(e.target.value)}
              placeholder="Find description, reference or date…"
              aria-label="Filter reconciliation lines"
              className="flex-1 min-w-[180px] px-2 py-1.5 text-xs border border-ps-border rounded focus:outline-none focus:ring-1 focus:ring-brand" />
            <select value={lineSort} onChange={(e) => setLineSort(e.target.value as typeof lineSort)}
              aria-label="Sort reconciliation lines"
              className="px-2 py-1.5 text-xs border border-ps-border rounded focus:outline-none focus:ring-1 focus:ring-brand">
              <option value="date">Date ↑</option>
              <option value="-date">Date ↓</option>
              <option value="amount">Amount ↑</option>
              <option value="-amount">Amount ↓</option>
            </select>
          </div>
          {lineSearch.trim() && (
            <p className="text-3xs text-ps-hint">
              Showing {lines.length} of {(report[view] ?? []).length} — filtering hides rows, it does not
              exclude them from the tie-out.
            </p>
          )}

          {!completed && !isReadOnlyView(view) && selectedIds.length > 0 && (
            <div className="flex flex-wrap items-center gap-2">
              {view === "unreconciled"
                ? <button onClick={() => act(() => api.banking.reconciliations.reconcile(selectedId, selectedIds))} disabled={busy} className="text-xs px-4 py-1.5 bg-gold text-brand-dark rounded hover:bg-gold-hover disabled:opacity-50">Reconcile {selectedIds.length} selected</button>
                : <button onClick={() => act(() => api.banking.reconciliations.unreconcile(selectedId, selectedIds))} disabled={busy} className="text-xs px-4 py-1.5 border border-ps-border rounded hover:bg-ps-bg text-ps-label">Unreconcile {selectedIds.length} selected</button>}

              {/* Live difference: what the tie-out becomes if you commit this
                  selection. Answers "am I nearly there?" before the commit,
                  instead of reconcile → look → unreconcile → try again. */}
              {projection && (
                <span className={`text-2xs px-2.5 py-1 rounded-lg border font-mono ${
                  projection.would_tie_out
                    ? "bg-state-ready-surface border-state-ready-border text-state-ready"
                    : "bg-ps-bg border-ps-border text-ps-label"}`}>
                  {projection.would_tie_out
                    ? "Ties out if reconciled ✓"
                    : <>Difference would be {fmt(Math.abs(projection.projected.difference_paise))}
                        <span className="text-ps-hint"> (now {fmt(Math.abs(projection.current.difference_paise))})</span></>}
                </span>
              )}
              {projection && (projection.ineligible_ids ?? []).length > 0 && (
                <span className="text-3xs text-state-attention">
                  {projection.ineligible_ids.length} selected line(s) can&apos;t be reconciled here.
                </span>
              )}
            </div>
          )}

          {/* BANK-23. Shown above the list rather than as an empty state,
              because when it is non-empty it is the ANSWER to "why doesn't this
              tie out" — these lines are on the statement and not in the books,
              so the reconciled book balance is short by exactly their net.
              Nothing on this screen can fix them: there is no journal here to
              reconcile, which is why the bucket has no checkboxes. */}
          {view === "not_passed" && lines.length > 0 && (
            <div className="bg-state-attention-surface border border-state-attention-border rounded-xl px-4 py-3 space-y-1">
              <p className="text-xs font-semibold text-state-attention">
                These lines are on the statement and not yet in the books
              </p>
              <p className="text-2xs text-state-attention">
                Each one is part of the bank&apos;s balance for this period and none of
                them is part of yours, so the difference above includes them. Pass
                them — or set them aside — under Bank › Entries, then come back.
                The reconciliation cannot be completed while any remain.
              </p>
              {onGoToEntries && report.reconciliation.bank_account_id && (
                <button
                  onClick={() => onGoToEntries(report.reconciliation.bank_account_id)}
                  className="text-2xs font-medium text-state-attention underline underline-offset-2 hover:text-state-attention/80">
                  Open Entries for this account →
                </button>
              )}
            </div>
          )}

          {lines.length === 0 ? (
            <div className="bg-white rounded-xl border border-ps-border p-8 text-center text-xs text-ps-hint shadow-sm">
              {view === "not_passed"
                ? "Every statement line in this period is in the books."
                : `No ${view} transactions.`}
            </div>
          ) : (
            <div className="bg-white rounded-xl border border-ps-border overflow-hidden divide-y divide-ps-border shadow-sm">
              {lines.map((t) => (
                <label key={t.id} className="flex items-center gap-3 px-4 py-2.5 hover:bg-ps-bg cursor-pointer">
                  {!completed && !isReadOnlyView(view) && (
                    <input type="checkbox" checked={!!sel[t.id]} onChange={(e) => setSel((m) => ({ ...m, [t.id]: e.target.checked }))} className="shrink-0" />
                  )}
                  <div className="min-w-0 flex-1">
                    <p className="text-xs font-medium text-ps-ink truncate">{t.description}</p>
                    <p className="text-3xs text-ps-hint">{formatDate(t.transaction_date)} · {t.reference_no ?? ""}{t.exception_reason ? ` · ⚠ ${t.exception_reason}` : ""}</p>
                  </div>
                  <div className="shrink-0 text-right font-mono">
                    {t.credit_paise > 0 ? <span className="text-xs text-money-in">{fmt(t.credit_paise)} Cr</span> : <span className="text-xs text-money-out">{fmt(t.debit_paise)} Dr</span>}
                  </div>
                </label>
              ))}
            </div>
          )}
        </>
      ))}

      {!selectedId && !showNew && !loading && (
        <div className="text-center py-12 text-ps-hint text-sm">
          {sessions.length === 0 ? "No reconciliations yet. Click “New Reconciliation” to begin." : "Select a reconciliation to view its tie-out."}
        </div>
      )}
    </div>
  );
}

/** One side of the Bank Reconciliation Statement: its total, then the items
 *  that make it up. An empty bucket renders nothing — "Add: cheques issued but
 *  not yet presented ₹0.00" is noise on a statement where there are none.
 *
 *  The cap is stated rather than hidden: a truncated list that read as complete
 *  would be worse than a long one, and the TOTAL is exact either way. */
function BrsBucketRows({ label, bucket }: { label: string; bucket: BrsBucket }) {
  if (!bucket?.count) return null;
  return (
    <>
      <Row label={`${label} (${bucket.count})`} paise={bucket.total_paise} />
      {bucket.items.map((it) => (
        <div key={it.id} className="flex items-center justify-between text-ps-hint pl-4">
          <span className="font-sans text-3xs truncate pr-2" title={it.particulars}>
            {formatDate(it.date)} · {it.particulars}
            {it.reference_no ? ` · ${it.reference_no}` : ""}
          </span>
          <span className="text-3xs">{fmt(it.amount_paise)}</span>
        </div>
      ))}
      {bucket.listed < bucket.count && (
        <p className="font-sans text-3xs text-ps-hint pl-4">
          … and {bucket.count - bucket.listed} more, included in the total above.
        </p>
      )}
    </>
  );
}

function Row({ label, paise, strong }: { label: string; paise: number; strong?: boolean }) {
  return (
    <div className={`flex items-center justify-between ${strong ? "text-ps-ink font-semibold border-t border-ps-border pt-1" : "text-ps-label"}`}>
      <span className="font-sans text-2xs">{label}</span>
      <span>{fmt(paise)}</span>
    </div>
  );
}


"use client";
/**
 * Entries — the working list of the bank module.
 *
 * The design is docs/architecture/09-bank-entries.md. In one paragraph: a
 * statement line becomes a voucher (Receipt / Payment / Contra — decided by
 * direction, never chosen); the machine writes its best proposal ONTO the line
 * with a grade and a reason; the CA passes the ready ones in one click and
 * answers the rest. Nothing on this screen decides anything: the state is a
 * stored column the database maintains, the draft is a stored proposal, and
 * every verb is one endpoint.
 *
 * WHAT REPLACED WHAT
 *   For review / Categorized / Excluded  ->  one list with three filters —
 *                                            To do · Passed · Set aside — and,
 *                                            under To do, one line of text:
 *                                            "173 to do — 128 ready · 12
 *                                            proposed · 33 need you", each part
 *                                            clickable to narrow the list
 *   Accounts tab, Bank Book tab          ->  Import statement and Accounts on
 *                                            this toolbar (setup, not a step);
 *                                            Bank Book under Reports (a report,
 *                                            not a step). Three tabs, one
 *                                            working screen — 2026-09-03, after
 *                                            first use of the five-tab version
 *   Apply suggestions                    ->  gone. Every line is always drafted;
 *                                            the draft is visible on the row.
 *   Set ledger / Record / Match / Add    ->  Pass (one verb), Book under… (the
 *                                            ledger), Answer (open the line)
 *
 * WHY THE LONG JOBS ARE LOOPS HERE
 *   Proposing for three thousand lines and passing three hundred are both too
 *   long for one request. The server does a chunk and says what remains; this
 *   screen keeps calling and shows the progress. No job table, no polling of
 *   a status — the loop IS the status.
 */
import { bankEntryHref, usePanelAddressById } from "@/lib/navigation/panelAddress";
import Link from "next/link";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { tdsDecisionPending } from "@/lib/banking/tdsDecision";
import { BookOpen, CheckCircle, Landmark, Loader2, Paperclip, RotateCcw, Sparkles, Undo2, Upload } from "lucide-react";
import { api, type EntryListState, type EntryState } from "@/lib/api";
import { DataTable } from "@/components/ui/data-table";
import type { BulkAction, Column } from "@/lib/table/types";
import { AccountLookup } from "@/components/lookups/AccountLookup";
import { commonNarrationPattern, MIN_PATTERN_LENGTH } from "@/lib/banking/narrationPattern";
import { useToast } from "@/components/ui/use-toast";
import { type Account, type BankAccount, fmt, GST_RATE_OPTIONS } from "@/components/banking/shared";
import { EntryDetailModal } from "@/components/banking/EntryDetailModal";
import { Modal } from "@/components/ui/modal";
import { BankAccounts, BankImportModal } from "@/components/banking/AccountsPanel";
import { Button } from "@/components/ui/button";
import { EmptyStateAction, EmptyStateActions } from "@/components/ui/empty-state-action";
import { Input, Select } from "@/components/ui/field";
import { formatDate } from "@/lib/dates/format";
import { WhichGst } from "@/components/gst/WhichGst";

// ── the row, as the server sends it ─────────────────────────────────────────

export interface Entry {
  id: string; transaction_date: string; description: string; reference_no: string | null;
  debit_paise: number; credit_paise: number; match_status: string;
  category: string | null; account_id: string | null;
  matched_entity_type: string | null; matched_entity_id: string | null;
  /** The number the matched document is known by — INV-042, not its uuid.
   *  Resolved server-side, one query per document type on the page. Null when
   *  nothing is matched, or for a "manual" match, which has no document. */
  matched_document_no: string | null;
  posted_journal_id: string | null;
  transfer_pair_id: string | null; transfer_is_primary: boolean | null;
  payee_name: string | null; payee_type: string | null; payee_id: string | null;
  has_splits: boolean; is_split?: boolean; split_count?: number;
  /** Supporting documents kept against this line. A stored document has a
   *  document_id and NO url — the store's link expires, so one is minted when
   *  it is opened. A pasted link has a url and no id. */
  attachments?: { name: string; url?: string | null; document_id?: string | null }[];
  splits?: { account_id: string; amount_paise: number; narration: string | null; cost_centre_id?: string | null }[];
  /** The cost centre of the ledger the line is passed to (POST-A-965). */
  cost_centre_id?: string | null;
  /** The CA's own words on the line, and whether the voucher takes them (POST-B-229). */
  memo?: string | null; memo_is_narration?: boolean;
  /** The day the bank returned the cheque this line was, its entry reversed that day (POST-B-234). */
  cheque_returned_on?: string | null;
  /** Receipt / Payment / Contra — decided by the line, never chosen. */
  kind: "receipt" | "payment" | "contra";
  /** Maintained by the database. The browser never computes it. */
  entry_state: EntryState;
  draft_source: "rule" | "document" | "history" | "transfer" | "challan" | "loan_instalment" | null;
  draft_grade: "ready" | "proposed" | null;
  draft_label: string | null; draft_reason: string | null;
  /** D19, migration 413. `draft_flags_tds_decision` is what a rule PROPOSED;
   *  `tds_decision_needed` is the recorded fact stamped when the line was
   *  actually passed, and `tds_decision_resolved_at` is null while it is
   *  outstanding. Three states, not two — "never flagged" and "flagged and
   *  dealt with" are different answers to the question s.201 proceedings ask. */
  draft_flags_tds_decision?: boolean | null;
  tds_decision_needed?: boolean | null;
  tds_decision_resolved_at?: string | null;
  draft_account_id: string | null; draft_category: string | null;
  draft_entity_type: string | null; draft_entity_id: string | null;
  draft_rule_id: string | null; draft_gst_rate_bps: number | null; draft_is_interstate: boolean;
  draft_error: string | null; drafted_at: string | null;
  posted_by_rule_id: string | null;
  gst_allowed?: boolean;
  /** Whether what the line is booked to can be a cost centre's, by the rule the entry is made by (POST-A-965): not what a party owes, the GST account or another bank. */
  centre_allowed?: boolean;
  /** POST-A-496: the draft books money out to an expense ledger and says nothing about GST, so the line is passed only with an
   *  answer, from its own screen or a bulk pass that asks for one. */
  gst_answer_needed?: boolean;
  parsed?: { channel: string | null; utr: string | null; vpa: string | null;
             counterparty: string | null; ifsc: string | null;
             cheque_no: string | null; summary: string } | null;
}

interface Counts {
  needs_you: number; proposed: number; ready: number; covered: number; passed: number;
  set_aside: number; to_do: number; undrafted: number; trusted_pending: number;
  /** D19 — lines a rule flagged for a withholding decision that nobody has
   *  answered. Not a state: a flagged line is `passed`. Optional for the
   *  window in which the frontend is deployed ahead of its backend, where an
   *  absent key must read as nothing outstanding rather than as NaN. */
  tds_decision_pending: number;
}

const ZERO: Counts = { needs_you: 0, proposed: 0, ready: 0, covered: 0, passed: 0,
                       set_aside: 0, to_do: 0, undrafted: 0, trusted_pending: 0,
                       tds_decision_pending: 0 };

/** The three filters: still to do, done, set aside — the three states a
 *  statement line is in as far as the person clearing it is concerned. Passed
 *  counts the covered side of a transfer with it (the server lists them
 *  together): it has no journal of its own, but it is done. The working
 *  states under To do are NOT chips — see WORKING. Six chips made the CA
 *  classify their own queue before they could work it. */
const CHIPS: { id: EntryListState; label: string; count: (c: Counts) => number }[] = [
  { id: "to_do",     label: "To do",     count: (c) => c.to_do },
  { id: "passed",    label: "Passed",    count: (c) => c.passed + c.covered },
  { id: "set_aside", label: "Set aside", count: (c) => c.set_aside },
];

/** The working states, as one line of text under To do — "128 ready · 12
 *  proposed · 33 need you" — in the order a CA clears them: what passes in
 *  one click, then what needs a look, then what needs an answer. Each part
 *  narrows the list to that state; the row already carries the colour. */
const WORKING: { id: EntryState; key: keyof Counts; word: (n: number) => string }[] = [
  { id: "ready",     key: "ready",     word: (n) => `${n} ready` },
  { id: "proposed",  key: "proposed",  word: (n) => `${n} proposed` },
  { id: "needs_you", key: "needs_you", word: (n) => `${n} need${n === 1 ? "s" : ""} you` },
];

const KIND_LABEL = { receipt: "Receipt", payment: "Payment", contra: "Contra" } as const;

const STATE_STYLE: Record<EntryState, string> = {
  needs_you: "bg-state-attention-surface text-state-attention border-state-attention-border",
  proposed:  "bg-state-working-surface text-state-working border-state-working-border",
  ready:     "bg-state-ready-surface text-state-ready border-state-ready-border",
  covered:   "bg-state-done-surface text-state-done border-state-done-border",
  passed:    "bg-state-done-surface text-state-done border-state-done-border",
  set_aside: "bg-state-done-surface text-state-done border-state-done-border",
};
const STATE_LABEL: Record<EntryState, string> = {
  needs_you: "Needs you", proposed: "Proposed", ready: "Ready", covered: "Covered",
  passed: "Passed", set_aside: "Set aside",
};

const PER_PAGE = 50;
const PASS_CHUNK = 50;
const REDRAFT_CHUNK = 100;

type Progress = { label: string; done: number; total: number | null } | null;

/** A line a bulk pass held for want of a GST answer, as the server names it. */
interface HeldLine { id: string; category: string | null; money_in: boolean }
const heldKey = (l: HeldLine) => `${l.category ?? "Other"}|${l.money_in ? "in" : "out"}`;
const heldLabel = (l: HeldLine) => `${l.category ?? "Other"}, money ${l.money_in ? "in" : "out"}`;
/** The ids per request of a pass that names them: a request's address has a length. */
const IDS_PER_REQUEST = 100;

/** A kind is answered once its rate is, and where there is tax which GST it is (POST-A-998). */
const isAnswered = (c: { rate: string; interstate: boolean | null } | undefined): boolean => !!c && c.rate !== "" && (c.rate === "0" || c.interstate !== null);

export function EntriesTab({ clientId, accounts, focusBankAccountId, openDoc }: {
  clientId: string;
  accounts: Account[];
  /** BANK-23 — a bank account the Reconcile tab has sent the CA here to clear.
   *  Applied once when it arrives, never on every render: it is a handoff, not
   *  a lock, so the CA can change the picker straight afterwards. */
  focusBankAccountId?: string;
  /** ACC-22 — the bank transaction a ledger drill-through arrived at. */
  openDoc?: string | null;
}) {
  const { toast } = useToast();
  const [state, setState] = useState<EntryListState>("to_do");
  /** D19 — narrow the list to lines still waiting on a withholding decision.
   *  Its own piece of state rather than a ninth `EntryListState`, because the
   *  server REPLACES the state filter with it (a flagged line is always
   *  `passed`, so ANDing the two answers empty every time) — so the two are
   *  not alternatives in one union, they are different questions. */
  const [tdsPending, setTdsPending] = useState(false);
  const [showImport, setShowImport] = useState(false);
  const [showAccounts, setShowAccounts] = useState(false);
  const [bankAccounts, setBankAccounts] = useState<BankAccount[]>([]);
  const [bankAccountId, setBankAccountId] = useState(focusBankAccountId ?? "");

  // The handoff from Reconcile (BANK-23). Keyed on the value, so arriving with a
  // new account re-focuses and arriving with the same one does not fight a
  // picker the CA has since changed. An empty string is "no handoff".
  useEffect(() => {
    if (focusBankAccountId) setBankAccountId(focusBankAccountId);
  }, [focusBankAccountId]);
  const [counts, setCounts] = useState<Counts>(ZERO);
  const [rows, setRows] = useState<Entry[]>([]);
  const [total, setTotal] = useState(0);
  const [page, setPage] = useState(0);
  const [pageSize, setPageSize] = useState(PER_PAGE);
  const [search, setSearch] = useState("");
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [ledgerOrder, setLedgerOrder] = useState<string[]>([]);
  const [progress, setProgress] = useState<Progress>(null);
  const [detailId, setDetailId] = useState<string | null>(null);
  // POST-A-588: each row carries its entry's own address (`?tab=entries&entry=<id>`), so a middle-click, a Ctrl or Cmd-click or
  // "Open link in new tab" opens that entry's detail in a new tab; an address naming an entry opens it once the list is first read.
  const [firstReadDone, setFirstReadDone] = useState(false);
  useEffect(() => { if (!loading) setFirstReadDone(true); }, [loading]);
  usePanelAddressById("entry", { ready: firstReadDone, openId: detailId, open: setDetailId });
  const [bookUnder, setBookUnder] = useState<Entry[] | null>(null);
  const [bookAccountId, setBookAccountId] = useState("");
  const [bookBusy, setBookBusy] = useState(false);
  const [rulePrompt, setRulePrompt] = useState<{ pattern: string; accountId: string; direction: "debit" | "credit" | "any" } | null>(null);
  const [ruleSaving, setRuleSaving] = useState(false);
  // POST-A-489. Lines a bulk pass HELD because the person has not said what GST is inside them (the server keeps each on its row
  // as a standing error and names them on the pass's last chunk). The answer is asked ONCE PER KIND of line (a category and a
  // direction), never one for all: an expense, a loan instalment and a salary line are not alike, and one rate for all would put
  // input credit on the two that are not supplies. "No GST" (0) is an answer; no choice is preselected; a kind left unanswered
  // stays held.
  const [gstAsk, setGstAsk] = useState<HeldLine[] | null>(null);
  const [gstChoices, setGstChoices] = useState<Record<string, { rate: string; interstate: boolean | null }>>({});
  // One action at a time: every button that starts work waits for whichever
  // is already running. Guarding each on its own flag alone let two fire at
  // once, and the second could act on what the first was still changing.
  const actionInFlight = bookBusy || ruleSaving;
  const busyRef = useRef(false);

  const accountName = useCallback((id: string | null | undefined) => {
    if (!id) return "";
    const a = accounts.find((x) => x.id === id);
    return a ? a.account_name : "Unknown ledger";
  }, [accounts]);

  /** The GL ledgers this client's OWN bank and cash accounts post to.
   *
   *  A bank line booked to the ledger its own statement belongs to produces
   *  Dr Bank X / Cr Bank X. That BALANCES, which is why nothing downstream used
   *  to catch it: the posting kernel's double-entry assertion is satisfied, the
   *  bank balance stays right because the pair nets to zero, and the line is
   *  marked posted and leaves the queue — with nothing classified. Once posted
   *  it is immutable and can only be undone by an append-only reversal.
   *
   *  The server refuses it now (domain/banking/posting_map.build_lines and
   *  splits.build_split_lines). This keeps it off the picker so the refusal is
   *  a thing a CA never has to read.
   *
   *  Every own account, not just the statement's, because moving money between
   *  two of them is a CONTRA — it has its own category, its own builder and its
   *  own destination field, and coding it as an ordinary two-leg posting is the
   *  same mistake wearing a different account id. */
  const ownLedgerIds = useMemo(
    () => new Set(bankAccounts.map((b) => b.coa_account_id).filter(Boolean) as string[]),
    [bankAccounts]);

  /** The chart ordered by what THIS client actually codes to, most used first
   *  — the server's ledger_order, applied to the picker.
   *
   *  It orders, and filters exactly one thing: the client's own bank and cash
   *  ledgers, for the reason above. */
  const orderedAccounts = useMemo(() => {
    const pickable = accounts.filter((a) => !ownLedgerIds.has(a.id));
    if (ledgerOrder.length === 0) return pickable;
    const rank = new Map(ledgerOrder.map((id, i) => [id, i]));
    return [...pickable].sort((a, b) =>
      (rank.get(a.id) ?? Number.MAX_SAFE_INTEGER) - (rank.get(b.id) ?? Number.MAX_SAFE_INTEGER));
  }, [accounts, ledgerOrder, ownLedgerIds]);

  const acct = bankAccountId ? { bank_account_id: bankAccountId } : {};

  /** apex-bank-assets-inventory-08. Three independent effects fire on mount —
   *  one loads rows, one loads counts, and a third calls `settle()`, which
   *  itself calls `loadCounts()` again at its own top — so a page opening on
   *  an already-settled account (nothing undrafted, nothing trusted-pending)
   *  still asked for the counts twice within the same tick. `inflightRef`
   *  shares the one request between them: a second call arriving before the
   *  first has resolved gets back the SAME promise instead of firing a second
   *  one. This changes nothing about WHEN either effect runs — settle stays
   *  triggered by its own effect, pinned to `[clientId]` alone, exactly as
   *  before (see settle's own docstring) — only how many requests go out. */
  const inflightCountsRef = useRef<Promise<Counts> | null>(null);
  const loadCounts = useCallback(async () => {
    if (inflightCountsRef.current) return inflightCountsRef.current;
    const promise = (async () => {
      const res = (await api.banking.entries.counts({ client_id: clientId, ...acct })) as
        { success: boolean; data: Partial<Counts> | null };
      // ZERO first: a backend that does not yet send `tds_decision_pending`
      // would otherwise make it undefined, and `undefined > 0` is false but
      // `{counts.tds_decision_pending}` renders nothing where a number belongs.
      const merged = { ...ZERO, ...(res.data ?? {}) };
      if (res.success) setCounts(merged);
      return merged;
    })();
    inflightCountsRef.current = promise;
    try {
      return await promise;
    } finally {
      inflightCountsRef.current = null;
    }
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [clientId, bankAccountId]);

  /** `quiet` keeps the rows on screen while they are re-read.
   *
   *  The shared table swaps its whole body for a skeleton whenever `loading`
   *  is true (AsyncBoundary in components/ui/data-table.tsx), which is right
   *  when there is nothing to show yet and wrong when there is: after a write
   *  the rows ARE on screen — one of them just changed — so blanking all
   *  thirteen into grey bars for the round trip reads as the page breaking
   *  rather than as one line updating. A first load, and a change of filter,
   *  page or search, still shows the skeleton: there the content genuinely is
   *  not there yet. */
  const loadRows = useCallback(async (opts?: { quiet?: boolean }) => {
    if (!opts?.quiet) setLoading(true);
    try {
      const res = (await api.banking.entries.list({
        client_id: clientId, state, limit: String(pageSize), offset: String(page * pageSize),
        ...(search ? { q: search } : {}), ...acct,
        ...(tdsPending ? { tds_pending: "true" } : {}),
      })) as { success: boolean; data: { rows: Entry[]; total: number; ledger_order: string[] } };
      if (!res.success) throw new Error("Couldn't load the entries.");
      setRows(res.data.rows ?? []);
      setTotal(res.data.total ?? 0);
      setLedgerOrder(res.data.ledger_order ?? []);
      setLoadError(null);
    } catch (e) {
      setRows([]); setTotal(0);
      setLoadError(e instanceof Error ? e.message : "Couldn't load the entries.");
    } finally {
      setLoading(false);
    }
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [clientId, state, page, pageSize, search, bankAccountId, tdsPending]);

  /** Every caller of this is "something was written, catch up" — never a
   *  first load — so the rows stay put while they are re-read. */
  const reload = useCallback(async () => {
    await Promise.all([loadCounts(), loadRows({ quiet: true })]);
  }, [loadCounts, loadRows]);

  /** The active bank accounts — the account filter, and what a statement can
   *  be imported against. Reloaded after anything the Accounts panel does. */
  const loadBankAccounts = useCallback(async () => {
    if (!clientId || clientId === "_placeholder") return;
    try {
      const r = (await api.banking.listBankAccounts({ client_id: clientId })) as { success: boolean; data: BankAccount[] };
      setBankAccounts(r.success ? (r.data ?? []).filter((a) => a.is_active) : []);
    } catch {
      setBankAccounts([]);
    }
  }, [clientId]);

  useEffect(() => { loadBankAccounts(); }, [loadBankAccounts]);

  useEffect(() => { if (clientId && clientId !== "_placeholder") loadRows(); }, [loadRows, clientId]);

  /** The counts follow the ACCOUNT, and nothing else: they are per-state
   *  totals for the whole account, so paging, searching or switching chip
   *  cannot change them. loadCounts is memoised on exactly (clientId,
   *  bankAccountId), so this fires once per account change — one small
   *  request, not the settle sweep. Without it the chips kept whichever
   *  account's numbers were loaded last, and a filtered screen read "13 to do"
   *  over another account's empty list. */
  useEffect(() => {
    if (clientId && clientId !== "_placeholder") loadCounts().catch(() => { /* the chips keep their last honest value */ });
  }, [loadCounts, clientId]);

  /** Propose for every undrafted line, then pass what the trusted rules
   *  drafted — both in chunks with progress. Runs on open and after an
   *  import, and never twice at once — see settleRef below for why the
   *  trigger is pinned to clientId rather than to this function's identity. */
  const settle = useCallback(async () => {
    if (busyRef.current || !clientId || clientId === "_placeholder") return;
    busyRef.current = true;
    // apex-bank-assets-inventory-08. The trailing reload() used to run
    // unconditionally in `finally`, so even a settle() that found nothing
    // undrafted and nothing trusted-pending still re-fetched both the counts
    // and the rows — a second full refetch of a screen that had not changed.
    let changedSomething = false;
    try {
      let c = await loadCounts();
      if (c.undrafted > 0) {
        changedSomething = true;
        let done = 0; const totalToDo = c.undrafted;
        setProgress({ label: "Proposing entries", done, total: totalToDo });
        for (let i = 0; i < 200; i++) {
          const r = (await api.banking.entries.redraft({ client_id: clientId, limit: REDRAFT_CHUNK })) as
            { data: { drafted: number; remaining: number } };
          done += r.data.drafted;
          setProgress({ label: "Proposing entries", done, total: totalToDo });
          if (r.data.drafted === 0 || r.data.remaining === 0) break;
        }
        c = await loadCounts();
      }
      if (c.trusted_pending > 0) {
        const n = await passLoop({ only_trusted: true, label: "Passing trusted-rule entries", total: c.trusted_pending });
        if (n.passed > 0) {
          changedSomething = true;
          toast({ title: `${n.passed} passed by trusted rules`,
                                 description: n.failed ? `${n.failed} refused — the reason is on each line.` : undefined });
        }
      }
    } catch (e) {
      toast({ title: "Couldn't finish proposing", description: e instanceof Error ? e.message : String(e), variant: "destructive" });
    } finally {
      setProgress(null);
      busyRef.current = false;
      if (changedSomething) await reload();
    }
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [clientId, loadCounts, reload]);

  /** settle's own identity is rebuilt on every filter change — it closes
   *  over loadCounts and reload, which close over bankAccountId, state, page,
   *  search. If the effect below depended on `settle` directly, switching the
   *  bank-account filter (or paging, or searching) would re-run the WHOLE
   *  propose-and-pass-trusted pipeline, not just re-fetch the rows: two
   *  loadCounts calls and a redraft/pass sweep on every click of the account
   *  dropdown, layered on top of the fetch loadRows already does for the same
   *  filter change. That is exactly the burst that produced a transient 500 in
   *  production — several requests landing on the API and the database pool
   *  at once for one user action. `settle` belongs on open only, so the
   *  effect below is pinned to clientId; settleRef keeps it calling the
   *  current closure (current bankAccountId etc.) without RE-RUNNING on every
   *  closure it captures. */
  const settleRef = useRef(settle);
  useEffect(() => { settleRef.current = settle; }, [settle]);
  useEffect(() => {
    if (clientId && clientId !== "_placeholder") settleRef.current();
  }, [clientId]);

  /** An import finished, or an account was added, edited or deactivated:
   *  the account list may differ, and new lines want proposing for at once —
   *  the CA should not have to close the panel and press Propose. */
  const afterSetupChange = useCallback(async () => {
    await loadBankAccounts();
    await settle();
  }, [loadBankAccounts, settle]);

  async function passLoop(opts: { only_trusted?: boolean; transaction_ids?: string[]; label: string; total: number | null;
                                  gst?: { rate: number; interstate: boolean } }) {
    let passed = 0, failed = 0, skipped = 0, withGst = 0;
    let unanswered: HeldLine[] = [];          // named by the pass's LAST chunk: every line held in its scope
    setProgress({ label: opts.label, done: 0, total: opts.total });
    for (let i = 0; i < 400; i++) {
      const r = (await api.banking.entries.passReady({
        client_id: clientId, limit: PASS_CHUNK, only_trusted: opts.only_trusted,
        transaction_ids: opts.transaction_ids, ...acct,
        gst_rate_bps: opts.gst?.rate, is_interstate: opts.gst?.interstate,
      })) as { data: { passed: number; failed: number; skipped: number; remaining: number; with_gst?: number; gst_unanswered?: HeldLine[] } };
      passed += r.data.passed; failed += r.data.failed; skipped += r.data.skipped; withGst += r.data.with_gst ?? 0;
      if (r.data.gst_unanswered) unanswered = r.data.gst_unanswered;
      setProgress({ label: opts.label, done: passed + failed + skipped, total: opts.total });
      if (r.data.remaining === 0 || (r.data.passed + r.data.failed + r.data.skipped) === 0) break;
    }
    return { passed, failed, skipped, withGst, unanswered };
  }

  /** What a bulk pass says it did, and the question it still owes: lines that can carry GST and have no answer. */
  function reportPass(n: { passed: number; failed: number; withGst: number; unanswered: HeldLine[]; openEach?: number }, base: string) {
    const parts = [
      n.withGst ? `${n.withGst} with GST` : "",
      n.failed ? `${n.failed} refused — each says why on its line.` : "",
      n.unanswered.length ? `${n.unanswered.length} can carry GST and wait for your answer.` : "",
      n.openEach ? `${n.openEach} proposed without their GST — open each one to state it and pass it.` : "",
    ].filter(Boolean);
    toast({ title: `${n.passed} passed`, description: parts.length ? parts.join(" ") : (base || undefined), variant: n.failed ? "destructive" : undefined });
    if (n.unanswered.length) { setGstChoices({}); setGstAsk(n.unanswered); }
  }

  /** Pass the kinds the person has answered, each with its own answer; the kinds left alone stay held and stay in the dialog. */
  async function passWithGstAnswers() {
    if (!gstAsk || busyRef.current) return;
    const answered = [...new Set(gstAsk.map(heldKey))].filter((k) => isAnswered(gstChoices[k]));
    if (!answered.length) return;
    busyRef.current = true;
    let passed = 0, failed = 0, withGst = 0;
    try {
      for (const k of answered) {
        const ids = gstAsk.filter((l) => heldKey(l) === k).map((l) => l.id);
        const rate = Number(gstChoices[k].rate);
        for (let at = 0; at < ids.length; at += IDS_PER_REQUEST) {
          const batch = ids.slice(at, at + IDS_PER_REQUEST);
          const n = await passLoop({ transaction_ids: batch, label: "Passing with the GST you stated", total: batch.length,
                                     gst: { rate, interstate: rate > 0 && gstChoices[k].interstate === true } });
          passed += n.passed; failed += n.failed; withGst += n.withGst;
        }
      }
      const left = gstAsk.filter((l) => !answered.includes(heldKey(l)));
      setGstAsk(left.length ? left : null);
      reportPass({ passed, failed, withGst, unanswered: left }, "Passed with the GST you stated.");
    } catch (e) {
      toast({ title: "Pass stopped", description: e instanceof Error ? e.message : String(e), variant: "destructive" });
    } finally {
      setProgress(null); busyRef.current = false; await reload();
    }
  }

  async function passAllReady() {
    if (busyRef.current) return;
    busyRef.current = true;
    try {
      const n = await passLoop({ label: "Passing ready entries", total: counts.ready });
      reportPass(n, "All ready entries are in the books.");
    } catch (e) {
      toast({ title: "Pass stopped", description: e instanceof Error ? e.message : String(e), variant: "destructive" });
    } finally {
      setProgress(null); busyRef.current = false; await reload();
    }
  }

  /** Pass ONE line from its row. A proposed draft may be passed this way —
   *  the click is the CA accepting it. A refusal is a toast, and the row
   *  carries it. */
  async function passOne(t: Entry) {
    // A line the CA coded that can carry GST is passed from its own screen, where the GST control is (POST-A-489): a pass from
    // the row states nothing, and the whole debit would be booked to the expense with the input credit lost.
    if (t.gst_allowed) { setDetailId(t.id); return; }
    try {
      await api.banking.entries.pass(t.id);
      toast({ title: `Passed as a ${KIND_LABEL[t.kind]}` });
    } catch (e) {
      toast({ title: "Not passed", description: e instanceof Error ? e.message : String(e), variant: "destructive" });
    }
    await reload();
  }

  async function undoOne(t: Entry) {
    try {
      await api.banking.undoPost(t.id);
      toast({ title: "Undone", description: "The journal is reversed and the line is back to do." });
    } catch (e) {
      toast({ title: "Couldn't undo", description: e instanceof Error ? e.message : String(e), variant: "destructive" });
    }
    await reload();
  }

  async function restoreOne(t: Entry) {
    try { await api.banking.unignoreTransaction(t.id); }
    catch (e) { toast({ title: "Couldn't restore", description: e instanceof Error ? e.message : String(e), variant: "destructive" }); }
    await reload();
  }

  // ── the entry column: what this line IS or is about to become ─────────────

  function entryText(t: Entry): { main: string; sub: string | null; tone: "solid" | "draft" | "ask" | "error" } {
    const kind = KIND_LABEL[t.kind];
    if (t.entry_state === "set_aside") return { main: `${kind} · set aside`, sub: null, tone: "draft" };
    if (t.entry_state === "covered") return { main: `${kind} · with its paying side`, sub: null, tone: "draft" };
    // What the CA coded — or what was passed — outranks any proposal.
    if (t.is_split || t.has_splits) {
      const legs = (t.splits ?? []).map((s) => `${accountName(s.account_id)} ${fmt(s.amount_paise)}`).join(" · ");
      return { main: `${kind} · split across ${t.split_count ?? t.splits?.length ?? "several"} ledgers`, sub: legs || null, tone: "solid" };
    }
    if (t.transfer_pair_id) return { main: `Contra · ${t.transfer_is_primary ? "to" : "from"} own account`, sub: null, tone: "solid" };
    if (t.matched_entity_id) {
      // The NUMBER first: "against an invoice" is the same sentence for every
      // matched line on the page, and tells a CA nothing about which one.
      const noun = t.matched_entity_type === "sales_invoice" ? "invoice"
        : t.matched_entity_type === "purchase_bill" ? "bill"
        : (t.matched_entity_type ?? "document").replace("_", " ");
      const doc = t.matched_document_no
        ? `against ${noun} ${t.matched_document_no}`
        : t.matched_entity_type === "sales_invoice" ? "against an invoice"
          : t.matched_entity_type === "purchase_bill" ? "against a bill"
          : `against a ${noun}`;
      return { main: `${kind} · ${t.draft_label && t.draft_source === "document" ? t.draft_label : doc}`, sub: null, tone: "solid" };
    }
    if (t.account_id) return { main: `${kind} · ${accountName(t.account_id)}`, sub: t.category && t.category !== "Other" ? t.category : null, tone: "solid" };
    if (t.category && ["Customer Payment", "Vendor Payment", "GST Payment"].includes(t.category)) {
      return { main: `${kind} · ${t.category}`, sub: "on account", tone: "solid" };
    }
    if (t.draft_error) return { main: t.draft_error, sub: t.draft_label ? `proposed: ${t.draft_label}` : null, tone: "error" };
    if (t.draft_source) {
      const gst = t.draft_gst_rate_bps ? ` · ${t.draft_is_interstate ? "IGST" : "GST"} ${t.draft_gst_rate_bps / 100}%` : "";
      return { main: `${kind} · ${t.draft_label ?? ""}${gst}`, sub: t.draft_reason, tone: t.draft_grade === "ready" ? "draft" : "ask" };
    }
    return { main: t.kind === "receipt" ? "From whom, or which ledger?" : t.kind === "payment" ? "To whom, or which ledger?" : "Which other account?", sub: null, tone: "ask" };
  }

  const columns: Column<Entry>[] = [
    {
      key: "transaction_date", header: "Date", width: "6.5rem", sortable: true, hideable: false,
      accessor: (t) => t.transaction_date,
      render: (t) => <span className="text-ps-label whitespace-nowrap tabular-nums">{formatDate(t.transaction_date)}</span>,
    },
    {
      key: "description", header: "Bank narration", sortable: true, searchable: true, hideable: false,
      accessor: (t) => t.parsed?.counterparty || t.description,
      render: (t) => (
        <div className="min-w-0">
        <div className="flex items-center gap-1.5 min-w-0">
          <span className="truncate text-ps-ink" title={[t.description, t.parsed?.utr ? `UTR ${t.parsed.utr}` : null, t.parsed?.cheque_no ? `Cheque ${t.parsed.cheque_no}` : null].filter(Boolean).join("\n")}>
            {t.parsed?.counterparty || t.description}
          </span>
          {t.parsed?.channel && (
            <span className="shrink-0 text-3xs px-1 py-0.5 rounded bg-ps-muted text-ps-label">{t.parsed.channel}</span>
          )}
          {(t.attachments?.length ?? 0) > 0 && (
            <Paperclip size={11} className="shrink-0 text-ps-hint"
              aria-label={`${t.attachments!.length} supporting document${t.attachments!.length === 1 ? "" : "s"}`} />
          )}
          {/* D19. A trusted rule posts this line with nobody watching; the chip
              is the only thing that says a withholding question was left open.
              VISIBLE TEXT rather than an icon, because tax not deducted
              disallows 30% of the payment under IT Act s.40(a)(ia) and surfaces
              in an assessment, not on a screen — so this must survive a
              printed list and a screenshot, which a tooltip does not.

              PENDING only: a line somebody has already settled is not a
              question, and leaving the chip on would train the CA to ignore it.

              `text-3xs` (10px), NOT the `text-3xs` the channel chip beside
              it uses: the type ratchet refused the arbitrary value — correctly
              — and the fix is the token, not a raised budget. */}
          {tdsDecisionPending(t) && (
            <span className="shrink-0 text-3xs px-1 py-0.5 rounded bg-state-attention-surface text-state-attention font-medium"
              title="A rule passed this line and flagged it: someone has to decide the TDS. The rule never picks a section or a rate.">
              TDS?
            </span>
          )}
        </div>
          {t.memo && <p className="truncate text-3xs text-ps-label" title={t.memo}>{t.memo}</p>}
          {t.cheque_returned_on && <p className="text-3xs text-state-attention">Cheque returned {formatDate(t.cheque_returned_on)}</p>}
        </div>
      ),
    },
    {
      // THE column the old screen lacked: what this line is, or is about to
      // become. Solid for an answer, grey for a ready proposal, amber for a
      // question, red for a refusal. The reason sits under it.
      key: "entry", header: "Entry", sortable: false, hideable: false,
      accessor: (t) => entryText(t).main,
      render: (t) => {
        const e = entryText(t);
        const cls = e.tone === "solid" ? "text-ps-ink font-medium"
          : e.tone === "draft" ? "text-ps-body"
          : e.tone === "ask" ? "text-state-attention"
          : "text-money-out";
        return (
          <div className="min-w-0">
            <p className={`truncate text-xs ${cls}`} title={e.main}>{e.main}</p>
            {e.sub && <p className="truncate text-3xs text-ps-hint" title={e.sub}>{e.sub}</p>}
          </div>
        );
      },
    },
    {
      key: "spent", header: "Spent", width: "7.5rem", align: "right", sortable: true,
      accessor: (t) => t.debit_paise, exportValue: (t) => t.debit_paise / 100,
      render: (t) => <span className="font-mono text-money-out">{t.debit_paise > 0 ? fmt(t.debit_paise) : ""}</span>,
    },
    {
      key: "received", header: "Received", width: "7.5rem", align: "right", sortable: true,
      accessor: (t) => t.credit_paise, exportValue: (t) => t.credit_paise / 100,
      render: (t) => <span className="font-mono text-money-in">{t.credit_paise > 0 ? fmt(t.credit_paise) : ""}</span>,
    },
    {
      key: "state", header: "Status", width: "6.5rem", sortable: true,
      accessor: (t) => STATE_LABEL[t.entry_state],
      render: (t) => (
        <span className={`inline-block text-3xs px-1.5 py-0.5 rounded border ${STATE_STYLE[t.entry_state]}`}
          title={t.posted_by_rule_id ? "Passed by a trusted rule" : undefined}>
          {STATE_LABEL[t.entry_state]}{t.posted_by_rule_id ? " · rule" : ""}
        </span>
      ),
    },
  ];

  /** ONE control per row, in the last cell. Pass on a line that can be
   *  passed; Answer opens the line when it cannot; Undo and Restore on the
   *  lines that are done or set aside. */
  const actionCell = (t: Entry) => {
    const stop = (e: React.MouseEvent) => e.stopPropagation();
    if (t.entry_state === "passed") {
      return <Button variant="plain" size="none" onClick={(e) => { stop(e); return undoOne(t); }} className="text-2xs px-2.5 py-1 border border-ps-border rounded-md text-ps-label hover:bg-ps-bg inline-flex items-center gap-1"><Undo2 size={11} /> Undo</Button>;
    }
    if (t.entry_state === "set_aside") {
      return <Button variant="plain" size="none" onClick={(e) => { stop(e); return restoreOne(t); }} className="text-2xs px-2.5 py-1 border border-ps-border rounded-md text-ps-label hover:bg-ps-bg inline-flex items-center gap-1"><RotateCcw size={11} /> Restore</Button>;
    }
    if (t.entry_state === "covered") return <span className="text-3xs text-ps-hint">—</span>;
    const canPass = t.entry_state === "ready" || (t.entry_state === "proposed" && t.draft_source !== "document");
    if (canPass) {
      return <Button variant="plain" size="none" onClick={(e) => { stop(e); return passOne(t); }}
        title={t.entry_state === "proposed" ? "Accept the proposal and pass it" : "Pass this entry into the books"}
        className={`text-2xs px-2.5 py-1 rounded-md font-medium ${t.entry_state === "ready" ? "bg-state-ready text-white hover:bg-state-ready/90" : "bg-gold text-brand-dark hover:bg-gold-hover"}`}>Pass</Button>;
    }
    return <button onClick={(e) => { stop(e); setDetailId(t.id); }}
      className="text-2xs px-2.5 py-1 rounded-md font-medium text-state-attention bg-state-attention-surface border border-state-attention-border hover:bg-state-attention-hover">Answer</button>;
  };

  // ── bulk ─────────────────────────────────────────────────────────────────

  const open = (t: Entry) => ["needs_you", "proposed", "ready"].includes(t.entry_state);

  const bulkActions: BulkAction<Entry>[] = [
    {
      id: "pass", label: "Pass selected", icon: <CheckCircle size={13} />,
      appliesTo: (sel) => sel.some((t) => t.entry_state === "ready" || t.entry_state === "proposed"),
      run: async (sel) => {
        const ready = sel.filter((t) => t.entry_state === "ready").map((t) => t.id);
        // A proposal that books money out to an expense ledger and says nothing about GST is passed from its own screen, where the
        // GST is asked (POST-A-496); a pass from here would state nothing, and the server refuses it.
        const proposedAll = sel.filter((t) => t.entry_state === "proposed" && t.draft_source !== "document");
        const proposed = proposedAll.filter((t) => !t.gst_answer_needed);
        const openEach = proposedAll.length - proposed.length;
        let passed = 0, failed = 0, withGst = 0;
        let unanswered: HeldLine[] = [];
        if (busyRef.current) return;
        busyRef.current = true;
        try {
          if (ready.length) {
            const n = await passLoop({ transaction_ids: ready, label: "Passing selected", total: ready.length });
            passed += n.passed; failed += n.failed; withGst += n.withGst; unanswered = n.unanswered;
          }
          for (const t of proposed) {
            try { await api.banking.entries.pass(t.id); passed += 1; } catch { failed += 1; }
          }
        } finally { setProgress(null); busyRef.current = false; }
        reportPass({ passed, failed, withGst, unanswered, openEach }, "");
        await reload();
      },
    },
    {
      id: "book", label: "Book under…", appliesTo: (sel) => sel.some(open),
      run: (sel) => { setBookUnder(sel.filter(open)); setBookAccountId(""); },
    },
    {
      id: "aside", label: "Set aside", appliesTo: (sel) => sel.some(open),
      run: async (sel) => { await api.banking.batchExclude(sel.filter(open).map((t) => t.id)); await reload(); },
    },
    {
      id: "restore", label: "Restore", appliesTo: (sel) => sel.some((t) => t.entry_state === "set_aside"),
      run: async (sel) => { await api.banking.batchInclude(sel.filter((t) => t.entry_state === "set_aside").map((t) => t.id)); await reload(); },
    },
    {
      // D19. A BULK action rather than a row control: the action cell is one
      // control per row and a passed line's is Undo, which is the right one
      // to keep — a line whose withholding is unanswered may also be a line
      // posted to the wrong ledger. The workflow this serves is the filter
      // above: narrow to the waiting lines, tick the ones you have dealt
      // with, mark them.
      //
      // The label says DECIDED and not "clear" or "dismiss": it records that
      // a person looked, and nothing about what they concluded. Tax actually
      // to be withheld is raised where TDS is raised — a rule may not carry a
      // section or a rate (migration 404) and neither may this.
      id: "tds-decided", label: "TDS decided",
      appliesTo: (sel) => sel.some(tdsDecisionPending),
      confirm: "Record that the TDS on the selected lines has been decided? This says someone looked — it withholds nothing and posts nothing.",
      run: async (sel) => {
        const waiting = sel.filter(tdsDecisionPending);
        let n = 0, failed = 0;
        for (const t of waiting) {
          try { await api.banking.entries.resolveTdsDecision(t.id); n += 1; } catch { failed += 1; }
        }
        toast({ title: `${n} marked decided`,
                description: failed ? `${failed} could not be recorded.` : undefined,
                variant: failed ? "destructive" : undefined });
        await reload();
      },
    },
    {
      id: "undo", label: "Undo", appliesTo: (sel) => sel.some((t) => t.entry_state === "passed"),
      confirm: "Reverse the journals of the selected passed entries and put the lines back to do?",
      run: async (sel) => {
        let n = 0;
        // A line that could not be undone is said with the server's reason for the first of them (POST-A-515): "3 undone" alone left the
        // person to work out which of five had stayed and why.
        const refused: string[] = [];
        for (const t of sel.filter((x) => x.entry_state === "passed")) {
          try { await api.banking.undoPost(t.id); n += 1; } catch (e) { refused.push(e instanceof Error ? e.message : String(e)); }
        }
        toast({ title: `${n} undone`,
                description: refused.length ? `${refused.length} could not be undone: ${refused[0]}` : undefined,
                variant: n === 0 && refused.length ? "destructive" : undefined });
        await reload();
      },
    },
  ];

  async function applyBookUnder() {
    if (!bookUnder || !bookAccountId) return;
    setBookBusy(true);
    let n = 0;
    // The lines that were refused are counted AND the server's reason for the first of them is said (POST-A-515): "3 lines booked" alone left
    // the person to work out which of five had stayed and why.
    const refused: string[] = [];
    try {
      for (const t of bookUnder) {
        try { await api.banking.setTransactionAccount(t.id, { account_id: bookAccountId, derive_category: true }); n += 1; }
        catch (e) { refused.push(e instanceof Error ? e.message : String(e)); }
      }
      const ready = n ? "They are Ready — pass them when you are. A line that can carry GST will ask what is inside it when you pass it." : "";
      const stayed = refused.length ? `${refused.length} could not be booked: ${refused[0]}` : "";
      toast({ title: `${n} line${n === 1 ? "" : "s"} booked under ${accountName(bookAccountId)}`,
              description: [ready, stayed].filter(Boolean).join(" ") || undefined,
              variant: n === 0 && refused.length ? "destructive" : undefined });
      // Offer to keep this decision as a rule when the lines share a phrase.
      const pattern = commonNarrationPattern(bookUnder.map((t) => t.description));
      if (n >= 2 && pattern && pattern.length >= MIN_PATTERN_LENGTH) {
        const ways = new Set(bookUnder.map((t) => (t.credit_paise > 0 ? "credit" : "debit")));
        setRulePrompt({ pattern, accountId: bookAccountId, direction: ways.size > 1 ? "any" : ways.has("credit") ? "credit" : "debit" });
      }
    } finally {
      setBookBusy(false); setBookUnder(null); await reload();
    }
  }

  async function createRuleFromPrompt() {
    if (!rulePrompt) return;
    setRuleSaving(true);
    try {
      await api.banking.rules.create({
        client_id: clientId, rule_name: `Book “${rulePrompt.pattern}” under ${accountName(rulePrompt.accountId)}`,
        description_pattern: rulePrompt.pattern, txn_type: rulePrompt.direction, suggested_account_id: rulePrompt.accountId,
      });
      toast({ title: "Rule saved", description: "Lines with that phrase will arrive proposed. Make it trusted in Rules to pass them without a click." });
      setRulePrompt(null);
      await settle();
    } catch (e) {
      toast({ title: "Couldn't save the rule", description: e instanceof Error ? e.message : String(e), variant: "destructive" });
    } finally { setRuleSaving(false); }
  }

  // ── render ───────────────────────────────────────────────────────────────

  /** Which chip is lit: a working state narrows To do, so To do stays lit. */
  const filter: EntryListState = WORKING.some((w) => w.id === state) ? "to_do" : state;

  /** Nothing in ANY state — so there are no lines here at all, rather than
   *  lines that have all been dealt with. The two want different words: an
   *  account that has been added but never imported from is the first case,
   *  and telling that CA every line is "passed or set aside" is a false
   *  statement about books they have not started. */
  const noLinesAtAll = counts.to_do + counts.passed + counts.covered + counts.set_aside === 0;

  return (
    <div className="space-y-3">
      {/* The three filters, setup on the right, and the one primary action. */}
      <div className="flex flex-wrap items-center gap-2">
        <div className="flex flex-wrap gap-1 bg-ps-muted rounded-lg p-1" role="tablist" aria-label="Entry state">
          {CHIPS.map((c) => (
            <button key={c.id} role="tab" aria-selected={filter === c.id}
              onClick={() => { setState(c.id); setPage(0); }}
              className={`px-2.5 py-1 text-xs rounded-md whitespace-nowrap ${filter === c.id ? "bg-white text-ps-ink shadow-sm font-medium" : "text-ps-label hover:text-ps-body"}`}>
              {c.label} <span className={`ml-1 tabular-nums ${filter === c.id ? "text-ps-body" : "text-ps-label"}`}>{c.count(counts)}</span>
            </button>
          ))}
        </div>
        {bankAccounts.length > 1 && (
          <Select value={bankAccountId} onChange={(e) => { setBankAccountId(e.target.value); setPage(0); }}
            aria-label="Bank account" size="sm" className="w-auto">
            <option value="">All accounts</option>
            {bankAccounts.map((b) => <option key={b.id} value={b.id}>{b.bank_name} · {b.account_no.slice(-4)}</option>)}
          </Select>
        )}
        <div className="ml-auto flex items-center gap-2 max-md:flex-wrap">
          <button onClick={() => setShowAccounts(true)} title="Bank accounts and imported statements"
            className="text-xs px-2 py-1.5 text-ps-label hover:text-ps-body inline-flex items-center gap-1.5">
            <Landmark size={12} /> Accounts
          </button>
          <Link href={`/clients/${clientId}/reports/bank-book`} 
            title="The bank ledger with a running balance — under Reports"
            className="text-xs px-2 py-1.5 text-ps-label hover:text-ps-body inline-flex items-center gap-1.5">
            <BookOpen size={12} /> Bank Book
          </Link>
          <button onClick={() => (bankAccounts.length === 0 ? setShowAccounts(true) : setShowImport(true))}
            disabled={!!progress}
            title={bankAccounts.length === 0 ? "Add a bank account first" : "Import a statement (.csv, .xlsx, .pdf, .ofx or .qfx) for one of the bank accounts"}
            className="text-xs px-3 py-1.5 border border-ps-border rounded-lg text-ps-label hover:bg-ps-bg disabled:opacity-40 inline-flex items-center gap-1.5">
            <Upload size={12} /> Import statement
          </button>
          <Button variant="plain" size="none" onClick={settle} disabled={!!progress} title="Propose again for every line nobody has proposed for yet"
            className="text-xs px-3 py-1.5 border border-ps-border rounded-lg text-ps-label hover:bg-ps-bg disabled:opacity-40 inline-flex items-center gap-1.5">
            <Sparkles size={12} /> Propose
          </Button>
          <Button variant="plain" size="none" onClick={passAllReady} disabled={!!progress || counts.ready === 0}
            title={counts.ready ? "Pass every Ready entry into the books" : "Nothing is ready to pass"}
            className="text-xs px-3 py-1.5 rounded-lg font-medium text-white bg-state-ready hover:bg-state-ready/90 disabled:opacity-40 inline-flex items-center gap-1.5">
            <CheckCircle size={13} /> Pass {counts.ready} ready
          </Button>
        </div>
      </div>

      {/* Under To do, the working states as one line — each part narrows the
          list to that state; the lit one is bold, and clicking it again widens. */}
      {filter === "to_do" && counts.to_do > 0 && (
        <p className="text-xs text-ps-label" role="group" aria-label="Working states">
          <span className="font-medium text-ps-ink tabular-nums">{counts.to_do} to do</span>
          <span className="text-ps-hint"> — </span>
          {WORKING.filter((w) => counts[w.key] > 0).map((w, i) => (
            <span key={w.id}>
              {i > 0 && <span className="text-ps-hint"> · </span>}
              <button onClick={() => { setState(state === w.id ? "to_do" : w.id); setPage(0); }}
                aria-pressed={state === w.id}
                className={`tabular-nums underline decoration-dotted underline-offset-2 hover:text-ps-ink ${state === w.id ? "font-semibold text-ps-ink" : ""}`}>
                {w.word(counts[w.key])}
              </button>
            </span>
          ))}
          {state !== "to_do" && <span className="text-ps-hint"> · showing only these</span>}
        </p>
      )}

      {/* D19. A separate line from the working states above, and not a chip
          beside To do / Passed / Set aside, because it is not a state a line
          is IN: these lines are already passed and in the books. What is
          outstanding is the withholding question a trusted rule asked on the
          way past, which nobody has answered.

          SHOWN ONLY WHEN THERE IS SOMETHING TO SHOW. A permanent "0 waiting"
          row teaches the CA to stop reading it, and an ignored prompt is
          worse than no prompt — the chip's own reason. */}
      {counts.tds_decision_pending > 0 && (
        <p className="text-xs text-state-attention" role="group" aria-label="TDS decisions">
          <button onClick={() => { setTdsPending((v) => !v); setPage(0); }}
            aria-pressed={tdsPending}
            className={`tabular-nums underline decoration-dotted underline-offset-2 hover:text-ps-ink ${tdsPending ? "font-semibold text-ps-ink" : ""}`}>
            {counts.tds_decision_pending} line{counts.tds_decision_pending === 1 ? "" : "s"} waiting on a TDS decision
          </button>
          <span className="text-ps-hint">
            {" "}— a rule passed {counts.tds_decision_pending === 1 ? "it" : "them"} and flagged the withholding for a person.
            {tdsPending ? " Showing only these." : ""}
          </span>
        </p>
      )}

      {progress && (
        <div className="bg-white border border-ps-border rounded-xl px-4 py-2.5 flex items-center gap-3 shadow-sm" role="status">
          <Loader2 size={14} className="animate-spin text-brand" />
          <p className="text-xs text-ps-body">
            {progress.label}… <span className="tabular-nums">{progress.done}{progress.total != null ? ` of ${progress.total}` : ""}</span>
          </p>
          {progress.total ? (
            <div className="flex-1 h-1.5 bg-ps-muted rounded-full overflow-hidden">
              <div className="h-full bg-brand transition-all" style={{ width: `${Math.min(100, Math.round((progress.done / progress.total) * 100))}%` }} />
            </div>
          ) : null}
        </div>
      )}

      {rulePrompt && (
        <div className="bg-ps-hover border border-brand-light rounded-xl px-4 py-3 space-y-2">
          <p className="text-xs text-brand-dark">
            Those lines all contain <span className="font-mono">{rulePrompt.pattern}</span>. Keep this as a rule{rulePrompt.direction === "any" ? "" : rulePrompt.direction === "debit" ? " for money going out" : " for money coming in"}, so the next ones arrive proposed?
          </p>
          <div className="flex items-center gap-2">
            <Input aria-label="Text the rule looks for in the narration" value={rulePrompt.pattern} disabled={ruleSaving}
              onChange={(e) => setRulePrompt((r) => (r ? { ...r, pattern: e.target.value } : r))}
              size="sm" className="font-mono border-brand-light min-w-[16rem] flex-1 px-2 py-1 w-auto" />
            <Button variant="plain" size="none" onClick={createRuleFromPrompt} disabled={actionInFlight} className="text-xs px-3 py-1.5 rounded-lg font-medium text-brand-dark bg-gold hover:bg-gold-hover disabled:opacity-40">{ruleSaving ? "Saving…" : "Create rule"}</Button>
            <button onClick={() => setRulePrompt(null)} disabled={ruleSaving} className="text-xs px-3 py-1.5 border border-ps-border rounded-lg text-ps-label hover:bg-white">Not now</button>
          </div>
        </div>
      )}

      <DataTable
        data={rows}
        columns={columns}
        getRowId={(t) => t.id}
        highlightRowId={openDoc ?? null}
        loading={loading}
        error={loadError}
        onRetry={reload}
        searchPlaceholder="Search narration, reference or payee…"
        persistKey="bank.entries.v1"
        emptyTitle={noLinesAtAll ? "No statements imported yet" : state === "to_do" ? "Nothing to do" : "Nothing here"}
        emptyDescription={
          noLinesAtAll
            ? `${bankAccountId ? "This account has" : "This client has"} no bank lines yet — import a statement and they arrive here, proposed for.`
            : state === "to_do"
              ? "Every line on this account is passed or set aside. Import a statement to continue."
              : "No entries in this state."}
        emptyAction={
          noLinesAtAll || state === "to_do" ? (
            <EmptyStateActions>
              <EmptyStateAction requires={["banking", "write"]} icon={<Upload size={14} />} label="Import statement"
                onClick={() => (bankAccounts.length === 0 ? setShowAccounts(true) : setShowImport(true))} />
            </EmptyStateActions>
          ) : undefined
        }
        rowClassName={(t) => t.entry_state === "ready" ? "bg-state-ready-surface hover:bg-state-ready-hover" : t.entry_state === "needs_you" && t.draft_error ? "bg-state-problem-surface/40" : ""}
        onRowClick={(t) => setDetailId(t.id)}
        rowHref={(t) => bankEntryHref(clientId, t.id)}
        rowActions={actionCell}
        bulkActions={bulkActions}
        serverPaged={{
          total, offset: page * pageSize, pageSize, busy: loading, search,
          onSearchChange: (q) => { setSearch(q); setPage(0); },
          onChange: ({ offset, pageSize: size }) => { setPageSize(size); setPage(Math.floor(offset / size)); },
        }}
      />
      <p className="text-3xs text-ps-hint text-center">
        A line is a Receipt, a Payment or a Contra — the bank decides which. Click a line to answer it; Pass puts it in the books; Undo takes it back out.
      </p>

      {bookUnder && (
        <Modal title={`Book ${bookUnder.length} line${bookUnder.length === 1 ? "" : "s"} under…`} maxWidthClass="max-w-md" onClose={() => { if (!bookBusy) setBookUnder(null); }}>
          <AccountLookup accounts={orderedAccounts} value={bookAccountId} onChange={setBookAccountId} ariaLabel="Ledger" placeholder="Choose a ledger…" />
          <p className="text-3xs text-ps-hint">The lines become Ready with this ledger; nothing is passed until you pass it. Where a line can carry GST, passing asks what GST is inside it, once for the lines you pass together.</p>
          <div className="flex justify-end gap-2">
            <button onClick={() => setBookUnder(null)} disabled={bookBusy} className="text-xs px-3 py-1.5 border border-ps-border rounded-lg text-ps-label hover:bg-ps-bg">Cancel</button>
            <Button variant="plain" size="none" onClick={applyBookUnder} disabled={actionInFlight || !bookAccountId} className="text-xs px-3 py-1.5 rounded-lg font-medium text-brand-dark bg-gold hover:bg-gold-hover disabled:opacity-40">{bookBusy ? "Booking…" : "Book under"}</Button>
          </div>
        </Modal>
      )}

      {gstAsk && (() => {
        const groups = [...new Map(gstAsk.map((l) => [heldKey(l), l])).values()];
        const count = (k: string) => gstAsk.filter((l) => heldKey(l) === k).length;
        const anyAnswered = groups.some((g) => isAnswered(gstChoices[heldKey(g)]));
        return (
          <Modal title={`GST on ${gstAsk.length} line${gstAsk.length === 1 ? "" : "s"}`} maxWidthClass="max-w-lg"
                 onClose={() => { if (!busyRef.current) setGstAsk(null); }}>
            <p className="text-xs text-ps-body">
              These lines were coded by you and can carry GST, and nothing says what is inside the amount. Passing without an answer
              would book the whole amount to the ledger and lose the credit on a payment (CGST Act s.16), or leave the tax on a receipt
              undeclared (s.9). Say what is inside each kind below; &ldquo;no GST&rdquo; is an answer. A kind you leave alone stays held.
            </p>
            <div className="space-y-3">
              {groups.map((g) => {
                const k = heldKey(g);
                const choice = gstChoices[k] ?? { rate: "", interstate: null };
                return (
                  <div key={k} className="border border-ps-border rounded-lg px-3 py-2 space-y-1.5">
                    <p className="text-xs font-medium text-ps-ink">{heldLabel(g)} <span className="text-ps-hint font-normal">· {count(k)} line{count(k) === 1 ? "" : "s"}</span></p>
                    <div className="flex items-center gap-3 flex-wrap">
                      <Select aria-label={`GST inside the ${heldLabel(g)} lines`} value={choice.rate}
                        onChange={(e) => setGstChoices((c) => ({ ...c, [k]: { ...choice, rate: e.target.value } }))}
                        size="sm" className="w-auto">
                        <option value="">Choose…</option>
                        {GST_RATE_OPTIONS.map((o) => <option key={o.value} value={o.value}>{o.label}</option>)}
                      </Select>
                      {choice.rate !== "" && choice.rate !== "0" && (
                        <WhichGst label={`Which GST is inside the ${heldLabel(g)} lines`} value={choice.interstate}
                          onChange={(interstate) => setGstChoices((c) => ({ ...c, [k]: { ...choice, interstate } }))} />
                      )}
                    </div>
                  </div>
                );
              })}
            </div>
            <p className="text-3xs text-ps-hint">To give one line its own rate, leave its kind and open the line.</p>
            <div className="flex justify-end gap-2">
              <button onClick={() => setGstAsk(null)} className="text-xs px-3 py-1.5 border border-ps-border rounded-lg text-ps-label hover:bg-ps-bg">Not now — I&apos;ll open each</button>
              <Button variant="plain" size="none" onClick={passWithGstAnswers} disabled={!anyAnswered || progress !== null}
                className="text-xs px-3 py-1.5 rounded-lg font-medium text-brand-dark bg-gold hover:bg-gold-hover disabled:opacity-40">
                {progress ? "Passing…" : "Pass the kinds I have answered"}
              </Button>
            </div>
          </Modal>
        );
      })()}

      {showImport && (
        <BankImportModal
          clientId={clientId}
          accounts={bankAccounts}
          onClose={() => setShowImport(false)}
          onImported={() => { setShowImport(false); return afterSetupChange(); }}
          onManageAccounts={() => { setShowImport(false); setShowAccounts(true); }}
        />
      )}

      {/* The Accounts panel: setup, not a step. The shared dialog (POST-A-130): named, modal, Tab kept inside, focus given back. The
          panel's own dialogs (add an account, import a statement) are shared dialogs too and open over it; Escape or a click beside one
          closes that one alone. */}
      {showAccounts && (
        <Modal title="Bank accounts and statements" maxWidthClass="max-w-5xl" onClose={() => setShowAccounts(false)}
          note="Add an account once; import a statement when the bank sends one. New lines are proposed for the moment an import finishes.">
          <BankAccounts clientId={clientId} ledgers={accounts} onChanged={afterSetupChange} />
        </Modal>
      )}

      {detailId && (
        <EntryDetailModal
          clientId={clientId}
          txnId={detailId}
          // The row this page already holds. The modal renders from it at once
          // and treats GET /entries/{id} as an enrichment, so a slow or failed
          // detail fetch can never leave the CA looking at an empty box.
          initial={rows.find((r) => r.id === detailId)}
          accounts={orderedAccounts}
          onClose={() => setDetailId(null)}
          onChanged={reload}
        />
      )}
    </div>
  );
}

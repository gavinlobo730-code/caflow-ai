"use client";
/**
 * One entry, opened. Everything a line can be asked lives here; the row asks
 * nothing (docs/architecture/09-bank-entries.md).
 *
 * TOP: what this line is about to become — the draft with its reason, or the
 * CA's own coding — and the Pass button. Then the answers a CA can give,
 * largest first: the ledger, the document, a split, a transfer, the payee,
 * and the history evidence. Last: what the bank actually sent.
 *
 * Every control calls an endpoint that already existed; this modal adds no
 * second way to do anything. The live candidates, history and transfer
 * counterpart come from GET /entries/{id} — fetched for the ONE line that is
 * open, not for every row on the page.
 *
 * THAT FETCH IS AN ENRICHMENT, NEVER A GATE. The list already holds the whole
 * row, and it is passed in as `initial`: what the line IS, what it will become,
 * the ledger picker, the GST control, Split, Set aside, Undo and Pass all read
 * fields the row carries, so they render the instant the modal opens. Only
 * four things need the server — ranked document candidates, the payee's
 * history, a suggested payee, and a transfer counterpart — and each says for
 * itself whether it is still coming.
 *
 * This modal used to render nothing but the word "Loading…" until that one
 * request came back, and offered no retry and no error when it did not: a slow
 * or failed response left the CA looking at an empty box with the line's own
 * answer sitting unused in the list behind it. An enrichment must never be
 * able to hide the thing it enriches.
 */
import { useCallback, useEffect, useRef, useState, type ReactNode } from "react";
import { ExternalLink, Paperclip, Search, Split } from "lucide-react";
import { sameFileNotice } from "@/lib/documents/sameFile";
import { api } from "@/lib/api";
import { BankLineGstFacts, NO_FACTS, gstFactsBody, type BankLineGstFactsValue } from "@/components/banking/BankLineGstFacts";
import { UploadProgress } from "@/components/ui/upload-progress";
import type { UploadProgress as BytesSent } from "@/lib/api/uploadWithProgress";
import { AccountLookup } from "@/components/lookups/AccountLookup";
import { BankLineMemo } from "@/components/banking/BankLineMemo";
import { BankLineCostCentre } from "@/components/banking/BankLineCostCentre";
import { useCostCentres } from "@/components/journal/LineCostCentre";
import { ReturnedChequeFromLine } from "@/components/banking/ReturnedChequeFromLine";
import { SplitAcrossLedgersModal } from "@/components/banking/SplitAcrossLedgersModal";
import { MultiInvoiceMatchModal, type SettlePrefill } from "@/components/banking/SettleDocumentsModal";
import { FindMatchModal, type CandidateResult } from "@/components/banking/FindMatchModal";
import { useToast } from "@/components/ui/use-toast";
import {
  type Account, type QueueTxn, type MatchSuggestion, fmt, gstWhy, GST_WHY_LONG, GST_RATE_OPTIONS,
} from "@/components/banking/shared";
import type { Entry } from "@/components/banking/EntriesTab";
import { Button } from "@/components/ui/button";
import { Select } from "@/components/ui/field";
import { Modal } from "@/components/ui/modal";
import { formatDate } from "@/lib/dates/format";
import { LoadingRegion, SkeletonText } from "@/components/ui/skeleton";

interface EntryDetail extends Entry {
  suggestions: MatchSuggestion[];
  history: {
    account_id: string | null; category: string | null; times_seen: number; total_seen: number;
    is_unanimous: boolean; summary: string;
    alternatives: { account_id: string | null; category: string | null; times: number }[];
  } | null;
  suggested_payee: { payee_name: string; payee_type: "customer" | "vendor" | "other"; payee_id: string | null;
                     source: "matched_party" | "narration" } | null;
  transfer_candidate: { primary_id: string; counterpart_id: string; amount_paise: number;
                        confidence: "high" | "medium" | "low"; is_unambiguous: boolean; summary: string } | null;
}

const KIND_LABEL = { receipt: "Receipt", payment: "Payment", contra: "Contra" } as const;

/** The legacy modals take the queue's row shape; an entry carries everything
 *  they read, under the same names, plus fields they never look at. */
function asQueueTxn(t: EntryDetail): QueueTxn {
  return {
    ...t,
    balance_paise: 0,
    suggested_category: t.draft_category, needs_review: false,
    suggested_account_id: t.draft_account_id, suggested_narration: null, suggested_by_rule: null,
    suggested_gst_rate_bps: t.draft_gst_rate_bps, suggested_is_interstate: t.draft_is_interstate,
    suggestions: t.suggestions, history: t.history, suggested_payee: t.suggested_payee,
    is_split: t.is_split ?? t.has_splits,
  } as unknown as QueueTxn;
}

/** The row the list already holds, as a detail with the four server-only
 *  parts left empty. They are absent, not "none found" — see `enrich`. */
function fromRow(row: Entry): EntryDetail {
  return { ...row, suggestions: [], history: null, suggested_payee: null, transfer_candidate: null };
}

/** What a line can be linked to that its own screen has already put in the books (`domain.banking.tie.IN_THE_BOOKS_TYPES`). */
const IN_THE_BOOKS = new Set(["receipt", "purchase_payment", "journal_entry"]);

export function EntryDetailModal({ clientId, txnId, initial, accounts, onClose, onChanged }: {
  clientId: string; txnId: string; initial?: Entry | null; accounts: Account[];
  onClose: () => void; onChanged: () => Promise<void> | void;
}) {
  const { toast } = useToast();
  const costCentres = useCostCentres(clientId);
  const [t, setT] = useState<EntryDetail | null>(() => (initial ? fromRow(initial) : null));
  const [error, setError] = useState<string | null>(null);
  /** Where the server-only parts are up to. `initial` is read ONCE, at mount,
   *  through a ref: the list re-renders on every reload and a prop in the
   *  dependency list would restart the fetch each time. */
  const [enrich, setEnrich] = useState<"loading" | "ready" | "failed">("loading");
  const [enrichError, setEnrichError] = useState<string | null>(null);
  const openedWithRow = useRef(!!initial);
  /** Which in-flight write is the current one — a second pick before the
   *  first answers must not be overwritten by the first's reply. */
  const writeSeq = useRef(0);
  const [busy, setBusy] = useState(false);
  // Named for what it holds. GST_RATE_OPTIONS carries basis points (1800 for
  // 18%), so this select's value is already in the unit the payload wants —
  // which is why Number() on it is a cast and not a rupee conversion.
  const [gstRateBps, setGstRateBps] = useState<string>("");
  const [interstate, setInterstate] = useState(false);
  // The s.17(5) clause and the Table 3.2 facts (POST-A-615): sent only when somebody said.
  const [gstFacts, setGstFacts] = useState<BankLineGstFactsValue>(NO_FACTS);
  const [splitMode, setSplitMode] = useState<"ledgers" | "documents" | null>(null);
  const [prefill, setPrefill] = useState<SettlePrefill | null>(null);
  const [finding, setFinding] = useState(false);
  const [uploading, setUploading] = useState(false);
  const [sent, setSent] = useState<BytesSent | null>(null);
  const fileRef = useRef<HTMLInputElement>(null);

  const attachments = t?.attachments ?? [];

  /** Put the file in the client's documents, then attach it to this line
   *  BY ITS ID. The store's own link is signed and expires within the hour,
   *  so it is never what gets stored — see domain/banking/attachments.py. */
  async function attachFile(file: File) {
    setUploading(true);
    try {
      const form = new FormData();
      form.append("file", file);
      form.append("client_id", clientId);
      form.append("doc_type", "Other");
      const kept = (await api.clientDocuments.upload(form, setSent)).data;
      const documentId = kept?.document?.id;
      if (!documentId) throw new Error("The file uploaded but came back without an id.");
      await api.banking.attachments.add(txnId, { name: file.name, document_id: documentId });
      await load();
      void Promise.resolve(onChanged()).catch(() => { /* the list re-reads on its own next */ });
      const same = sameFileNotice(kept?.same_file_as);
      toast({ title: `${file.name} attached`, description: same ? `${same.title}. ${same.description}` : undefined });
    } catch (e) {
      toast({ title: "Couldn't attach that file",
              description: e instanceof Error ? e.message : String(e), variant: "destructive" });
    } finally {
      setSent(null);
      setUploading(false);
      if (fileRef.current) fileRef.current.value = "";   // the same file again must re-fire change
    }
  }

  /** A stored document has no link until it is asked for — mint one now. */
  async function openAttachment(a: { url?: string | null; document_id?: string | null }) {
    if (a.url) { window.open(a.url, "_blank", "noopener,noreferrer"); return; }
    if (!a.document_id) return;
    try {
      const url = (await api.clientDocuments.downloadUrl(a.document_id)).data?.download_url;
      if (!url) throw new Error("That document has no stored file to open.");
      window.open(url, "_blank", "noopener,noreferrer");
    } catch (e) {
      toast({ title: "Couldn't open that document",
              description: e instanceof Error ? e.message : String(e), variant: "destructive" });
    }
  }

  const accountName = (id: string | null | undefined) => {
    if (!id) return "";
    const a = accounts.find((x) => x.id === id);
    return a ? a.account_name : "Unknown ledger";
  };

  const load = useCallback(async () => {
    setEnrich("loading");
    setEnrichError(null);
    try {
      const res = (await api.banking.entries.get(txnId)) as { success: boolean; data: EntryDetail };
      if (!res.success || !res.data) throw new Error("Couldn't load this entry.");
      setT(res.data);
      setError(null);
      setGstRateBps(res.data.draft_gst_rate_bps != null ? String(res.data.draft_gst_rate_bps) : "");
      setInterstate(!!res.data.draft_is_interstate);
      setGstFacts(NO_FACTS);
      setEnrich("ready");
    } catch (e) {
      const message = e instanceof Error ? e.message : "Couldn't load this entry.";
      setEnrichError(message);
      setEnrich("failed");
      // Only a modal with NOTHING to show becomes an error page. Opened from
      // the list, the row is already on screen and every control that does not
      // need the server still works — so the failure is a banner, not a wall.
      if (!openedWithRow.current) setError(message);
    }
  }, [txnId]);

  useEffect(() => { load(); }, [load]);

  /** A write that genuinely changes what this line COULD be — a document
   *  linked or unlinked, a split, a transfer paired — so the candidates and
   *  the history behind it are re-read.
   *
   *  The list behind the modal is told, but NOT waited for: its counts and
   *  rows are two more round trips to Mumbai, and nothing the CA does next
   *  depends on them having landed.
   */
  async function act(label: string, fn: () => Promise<unknown>) {
    setBusy(true);
    try {
      await fn();
      await load();
      void Promise.resolve(onChanged()).catch(() => { /* the list re-reads on its own next */ });
      return true;
    } catch (e) {
      toast({ title: label, description: e instanceof Error ? e.message : String(e), variant: "destructive" });
      return false;
    } finally {
      setBusy(false);
    }
  }

  /** A write whose RESPONSE already says what changed, so nothing is re-read.
   *
   *  Picking a ledger cost FOUR sequential round trips to Mumbai — the write,
   *  a full re-read of this line, then the list's counts and its rows — with
   *  every control disabled until the last one landed. Only the write is
   *  needed. banking_service.set_account returns account_id, category and
   *  gst_allowed for exactly this purpose, and says so at the return: "so the
   *  screen can patch that one line instead of refetching the page". None of
   *  what the re-read is expensive for — the ranked document candidates, the
   *  payee history, the transfer scan — can change because somebody chose a
   *  ledger.
   *
   *  So the line changes on the click, the server's answer confirms or
   *  corrects it, and a refusal puts back exactly what was there before.
   */
  async function patch(label: string, optimistic: Partial<EntryDetail>,
                       fn: () => Promise<unknown>) {
    const before = t;
    const seq = ++writeSeq.current;
    setT((cur) => (cur ? { ...cur, ...optimistic } : cur));
    try {
      const res = (await fn()) as { data?: Partial<EntryDetail> } | undefined;
      // A later pick has already replaced this one: its answer is the truth.
      if (seq !== writeSeq.current) return true;
      if (res?.data) setT((cur) => (cur ? { ...cur, ...res.data } : cur));
      void Promise.resolve(onChanged()).catch(() => { /* as above */ });
      return true;
    } catch (e) {
      if (seq === writeSeq.current) setT(before);
      toast({ title: label, description: e instanceof Error ? e.message : String(e), variant: "destructive" });
      return false;
    }
  }

  if (error) {
    return (
      <Shell onClose={onClose} title="Entry">
        <p className="text-sm text-state-problem">{error}</p>
      </Shell>
    );
  }
  if (!t) {
    // Reached only when the modal was opened without the row (no `initial`).
    return <Shell onClose={onClose} title="Entry"><LoadingRegion label="Loading the entry"><SkeletonText lines={3} /></LoadingRegion></Shell>;
  }

  const passed = t.entry_state === "passed";
  const aside = t.entry_state === "set_aside";
  const covered = t.entry_state === "covered";
  const editable = !passed && !aside && !covered;
  const amount = t.credit_paise > 0 ? t.credit_paise : t.debit_paise;
  const isSplit = t.is_split ?? t.has_splits;
  const coded = Boolean(t.account_id || t.matched_entity_id || isSplit || t.transfer_pair_id
    || ["Customer Payment", "Vendor Payment", "GST Payment"].includes(t.category ?? ""));
  const canPass = editable && (coded || (t.draft_source && !(t.draft_source === "document" && t.draft_grade !== "ready")));

  const summary = (): { text: string; sub: string | null } => {
    const kind = KIND_LABEL[t.kind];
    if (isSplit) return { text: `${kind} · split across ${t.split_count ?? t.splits?.length ?? "several"} ledgers`,
                          sub: (t.splits ?? []).map((s) => `${accountName(s.account_id)} ${fmt(s.amount_paise)}`).join(" · ") };
    if (t.transfer_pair_id) return { text: `Contra · ${t.transfer_is_primary ? "paying side — this one carries the journal" : "receiving side — passes with the paying side"}`, sub: null };
    if (t.matched_entity_id) {
      const noun = t.matched_entity_type?.replace("_", " ") ?? "a document";
      return { text: `${kind} · against ${noun}${t.matched_document_no ? ` ${t.matched_document_no}` : ""}`,
               sub: t.draft_source === "document" ? t.draft_label : null };
    }
    // "Other" is the derivation's word for "an ordinary ledger", not a fact
    // about this line — the list suppresses it and so does this.
    if (t.account_id) return { text: `${kind} · ${accountName(t.account_id)}`,
                               sub: t.category && t.category !== "Other" ? t.category : null };
    if (t.category && ["Customer Payment", "Vendor Payment", "GST Payment"].includes(t.category)) return { text: `${kind} · ${t.category} (on account)`, sub: null };
    if (t.draft_source) return { text: `${kind} · ${t.draft_label ?? ""}`, sub: t.draft_reason };
    return { text: t.kind === "receipt" ? "From whom, or which ledger?" : t.kind === "payment" ? "To whom, or which ledger?" : "Which other account?", sub: null };
  };
  const s = summary();

  const splitModeSwitch = (
    <div className="inline-flex rounded-lg border border-ps-border overflow-hidden" role="tablist" aria-label="What to split this line across">
      {([["ledgers", "Across ledgers"], ["documents", t.credit_paise > 0 ? "Across invoices" : "Across bills"]] as const).map(([mode, label]) => (
        <button key={mode} type="button" role="tab" aria-selected={splitMode === mode} onClick={() => setSplitMode(mode)}
          className={`text-xs px-3 py-1.5 font-medium ${splitMode === mode ? "bg-brand text-white" : "bg-white text-ps-label hover:bg-ps-bg"}`}>
          {label}
        </button>
      ))}
    </div>
  );

  /** A short match goes to the settlement modal with the party, the document
   *  and the shortfall already filled — linking it whole would under-settle
   *  the document by whatever the customer withheld. */
  /** The line is that entry's money: nothing is posted, and Undo unties it. */
  const tieTo = (journalEntryId: string) =>
    act("Couldn't tie this line to that entry", () => api.banking.tie(t.id, { journal_entry_id: journalEntryId }));

  const openSettle = (from?: MatchSuggestion | CandidateResult) => {
    setPrefill(from && from.party_id
      ? { partyId: from.party_id, docId: from.matched_entity_id, tdsPaise: from.difference_paise }
      : null);
    setSplitMode("documents");
  };

  async function pass() {
    const body = t!.gst_allowed && gstRateBps !== ""
      ? { gst_rate_bps: Number(gstRateBps), is_interstate: interstate, ...(gstRateBps !== "0" ? gstFactsBody(gstFacts) : {}) }
      : undefined;
    const ok = await act("Not passed", () => api.banking.entries.pass(t!.id, body));
    if (ok) { toast({ title: `Passed as a ${KIND_LABEL[t!.kind]}` }); onClose(); }
  }

  return (
    <Shell onClose={onClose} title={t.parsed?.counterparty || t.description}
      note={<>{formatDate(t.transaction_date)} · <span className="font-mono">{fmt(amount)}</span> {t.credit_paise > 0 ? "received" : "spent"} · {KIND_LABEL[t.kind]}</>}
      footer={
        <>
          {editable && (
            <button onClick={() => act("Couldn't set aside", () => api.banking.ignoreTransaction(t.id)).then((ok) => ok && onClose())} disabled={busy}
              className="text-2xs text-ps-hint hover:text-ps-label hover:underline mr-auto disabled:opacity-50">Set aside</button>
          )}
          {aside && (
            <button onClick={() => act("Couldn't restore", () => api.banking.unignoreTransaction(t.id))} disabled={busy}
              className="text-xs px-3 py-1.5 border border-ps-border rounded-lg text-ps-label hover:bg-ps-bg mr-auto">Restore</button>
          )}
          {passed && (
            <button onClick={() => act("Couldn't undo", () => api.banking.undoPost(t.id)).then((ok) => ok && onClose())} disabled={busy}
              className="text-xs px-3 py-1.5 border border-state-problem-border text-state-problem rounded-lg hover:bg-state-problem-hover mr-auto">Undo</button>
          )}
          <button onClick={onClose} className="text-xs px-3 py-1.5 border border-ps-border rounded-lg hover:bg-ps-bg text-ps-label">Close</button>
          {editable && (
            <Button variant="plain" size="none" onClick={pass} disabled={busy || !canPass}
              title={canPass ? "Pass this entry into the books" : t.draft_source === "document" ? "Settle it from the document below" : "Choose a ledger or a document first"}
              className="text-xs px-4 py-1.5 rounded-lg font-medium text-white bg-state-ready hover:bg-state-ready/90 disabled:opacity-40 disabled:cursor-not-allowed">
              {busy ? "…" : "Pass"}
            </Button>
          )}
        </>
      }>

      {/* The four server-only parts could not be fetched. Everything the row
          carries is still here and still works, so this is a banner with a way
          to try again — never the whole body replaced by an error. */}
      {enrich === "failed" && (
        <div className="rounded-lg border border-state-attention-border bg-state-attention-surface px-3 py-2 flex items-start gap-2">
          <p className="text-2xs text-state-attention flex-1 min-w-0">
            Couldn&apos;t load this line&apos;s suggested documents, payee and history
            {enrichError ? `: ${enrichError}` : "."} Everything else on this line is
            here — the ledger, GST, split and Pass all work.
          </p>
          <button onClick={load} className="text-2xs px-2.5 py-1 border border-state-attention-border bg-white text-state-attention rounded-lg hover:bg-state-attention-hover shrink-0">
            Try again
          </button>
        </div>
      )}

      {/* ── what it becomes ── */}
      <section className={`rounded-lg px-3 py-2.5 border ${t.draft_error ? "border-state-problem-border bg-state-problem-surface/50" : coded ? "border-state-ready-border bg-state-ready-surface/50" : t.draft_source ? "border-ps-border bg-ps-bg" : "border-state-attention-border bg-state-attention-surface/50"}`}>
        <p className="text-3xs uppercase tracking-wide text-ps-hint mb-0.5">
          {passed ? "Passed" : aside ? "Set aside" : covered ? "Covered" : coded ? "Will pass as" : t.draft_source ? (t.draft_grade === "ready" ? "Proposed — ready" : "Proposed — your call") : "Needs you"}
          {t.posted_by_rule_id ? " · by a trusted rule" : ""}
        </p>
        <p className="text-sm font-medium text-ps-ink">{s.text}</p>
        {s.sub && <p className="text-2xs text-ps-label mt-0.5">{s.sub}</p>}
        {t.cheque_returned_on && (
          <p className="text-2xs text-state-attention mt-0.5">The bank returned this cheque on {formatDate(t.cheque_returned_on)}. Its entry is reversed that day.</p>
        )}
        {t.draft_error && <p className="text-2xs text-money-out mt-1">Last pass refused: {t.draft_error}</p>}
      </section>

      {/* ── the ledger and GST ── */}
      {editable && !isSplit && !t.transfer_pair_id && (
        <section className="space-y-2">
          <div>
            <label className="block text-2xs font-medium text-ps-label mb-1">Book under</label>
            <AccountLookup accounts={accounts} value={t.account_id ?? ""} disabled={busy} ariaLabel="Ledger"
              placeholder={t.draft_account_id ? `Proposed: ${accountName(t.draft_account_id)}` : "Choose a ledger…"}
              onChange={(id) => id && patch("Couldn't book under that ledger",
                { account_id: id, match_status: "matched" },
                () => api.banking.setTransactionAccount(t.id, { account_id: id, derive_category: true }))} />
          </div>
          <div>
            <label className="block text-2xs font-medium text-ps-label mb-1">GST inside this amount</label>
            {t.gst_allowed ? (
              <div className="flex items-center gap-3 flex-wrap">
                <Select value={gstRateBps} disabled={busy} onChange={(e) => setGstRateBps(e.target.value)}
                  aria-label={t.credit_paise > 0 ? "Output GST on this receipt" : "Input GST on this payment"}
                  size="sm" className="w-auto">
                  <option value="">No GST split</option>
                  {GST_RATE_OPTIONS.map((o) => <option key={o.value} value={o.value}>{o.label}</option>)}
                </Select>
                {gstRateBps !== "" && gstRateBps !== "0" && (
                  <label className="flex items-center gap-1.5 text-xs text-ps-label">
                    <input type="checkbox" disabled={busy} checked={interstate} onChange={(e) => setInterstate(e.target.checked)} className="h-3.5 w-3.5 rounded border-ps-disabled" />
                    IGST (inter-state)
                  </label>
                )}
                <span className="text-3xs text-ps-hint">{t.credit_paise > 0 ? "Output tax owed — CGST Act s.9" : "Input credit claimed — CGST Act s.16"}</span>
                {gstRateBps !== "" && gstRateBps !== "0" && (
                  <BankLineGstFacts isReceipt={t.credit_paise > 0} interstate={interstate} disabled={busy} value={gstFacts}
                    onChange={setGstFacts} />
                )}
                {t.gst_answer_needed && (
                  <p className="w-full text-3xs text-state-attention">
                    The rule or the history that proposed this does not say what GST is inside the amount. Choose the rate, or
                    &ldquo;0% — no GST&rdquo; if it carries none, before you pass it.
                  </p>
                )}
              </div>
            ) : (
              <p className="text-2xs text-ps-hint">{GST_WHY_LONG[gstWhy(asQueueTxn(t))] ?? "Not available on this line."}</p>
            )}
          </div>
        </section>
      )}

      {/* ── the document ── */}
      {editable && !isSplit && !t.transfer_pair_id && (
        <section className="space-y-1.5">
          <p className="text-2xs font-medium text-ps-label">{t.credit_paise > 0 ? "Invoice" : "Bill"} this settles</p>
          {t.matched_entity_id ? (
            <div className="flex items-center gap-2 flex-wrap">
              <p className="text-xs text-ps-body">
                Linked to {t.matched_entity_type?.replace("_", " ")}
                {t.matched_document_no ? <span className="font-medium"> {t.matched_document_no}</span> : null}.
                {IN_THE_BOOKS.has(t.matched_entity_type ?? "") && " It is already in the books, so passing this line ties it to that entry and posts nothing."}
              </p>
              <button onClick={() => act("Couldn't unlink", () => api.banking.unmatch(t.id))} disabled={busy}
                className="text-2xs px-2.5 py-1 border border-state-problem-border text-state-problem rounded-lg hover:bg-state-problem-hover">Unlink</button>
            </div>
          ) : (
            <>
              {enrich === "loading" && t.suggestions.length === 0 && (
                <p className="text-2xs text-ps-hint">Looking for {t.credit_paise > 0 ? "invoices" : "bills"} that match this amount…</p>
              )}
              {t.suggestions.length > 0 && (
                <ul className="divide-y divide-ps-border border border-ps-border rounded-lg overflow-hidden">
                  {t.suggestions.slice(0, 5).map((sg) => (
                    <li key={sg.matched_entity_id} className="flex items-center gap-2 px-3 py-1.5">
                      <div className="min-w-0 flex-1">
                        <p className="text-xs text-ps-body truncate">{sg.label}</p>
                        <p className="text-3xs text-ps-hint">
                          {fmt(sg.amount_paise)} · {sg.reasons.join(", ")}
                          {sg.difference_paise > 0 && <span className="text-state-attention"> · short by {fmt(sg.difference_paise)}{sg.tds_rate_bps ? ` (TDS ${sg.tds_rate_bps / 100}%?)` : ""}</span>}
                        </p>
                      </div>
                      {sg.journal_entry_id ? (
                        <button onClick={() => tieTo(sg.journal_entry_id!)} title="Already in the books: tying posts nothing"
                          disabled={busy} className="text-2xs px-2.5 py-1 border border-state-ready-border bg-state-ready-surface text-state-ready rounded-lg hover:bg-state-ready-hover shrink-0">Tie</button>
                      ) : sg.difference_paise > 0 ? (
                        <button onClick={() => openSettle(sg)} disabled={busy} className="text-2xs px-2.5 py-1 border border-state-attention-border bg-state-attention-surface text-state-attention rounded-lg hover:bg-state-attention-hover shrink-0">Settle…</button>
                      ) : (
                        <button onClick={() => act("Couldn't link", () => api.banking.matchEntity(t.id, { matched_entity_type: sg.matched_entity_type, matched_entity_id: sg.matched_entity_id }))}
                          disabled={busy} className="text-2xs px-2.5 py-1 border border-state-ready-border bg-state-ready-surface text-state-ready rounded-lg hover:bg-state-ready-hover shrink-0">Link</button>
                      )}
                    </li>
                  ))}
                </ul>
              )}
              <div className="flex items-center gap-2 flex-wrap">
                <button onClick={() => setFinding(true)} disabled={busy}
                  className="inline-flex items-center gap-1.5 text-xs px-3 py-1.5 border border-ps-disabled bg-white rounded-lg hover:bg-ps-muted text-ps-body font-medium disabled:opacity-50">
                  <Search size={13} /> Find the {t.credit_paise > 0 ? "invoice" : "bill"}
                </button>
                <button onClick={() => setSplitMode("ledgers")} disabled={busy}
                  title={`Allocate this line across several ledgers, across several ${t.credit_paise > 0 ? "invoices" : "bills"}, or record TDS withheld on it`}
                  className="inline-flex items-center gap-1.5 text-xs px-3 py-1.5 border border-ps-disabled bg-white rounded-lg hover:bg-ps-muted text-ps-body font-medium disabled:opacity-50">
                  <Split size={13} /> Split across several
                </button>
              </div>
            </>
          )}
        </section>
      )}

      {/* ── a split already made ── */}
      {isSplit && (
        <section className="flex items-start gap-2 flex-wrap">
          <p className="text-2xs text-ps-label min-w-0">Split across <span className="text-ps-body">{(t.splits ?? []).map((sp) => `${accountName(sp.account_id)} ${fmt(sp.amount_paise)}`).join(" · ")}</span></p>
          {editable && <button onClick={() => setSplitMode("ledgers")} disabled={busy} className="text-3xs px-2 py-0.5 border border-ps-border rounded hover:bg-white text-ps-label shrink-0">Edit the split</button>}
        </section>
      )}

      {/* ── a cheque the bank returned (POST-B-234): only on a line nobody has coded ── */}
      {editable && !coded && (
        <ReturnedChequeFromLine txnId={t.id} disabled={busy} onDone={(what) => {
          toast({ title: what });
          void Promise.resolve(onChanged()).catch(() => { /* the list re-reads on its own next */ });
          onClose();
        }} />
      )}

      {/* ── transfer ── */}
      {editable && (t.transfer_pair_id || t.transfer_candidate) && (
        <section className="flex items-center gap-2 flex-wrap">
          {t.transfer_pair_id ? (
            <>
              <p className="text-2xs text-ps-label">{t.transfer_is_primary ? "Paying side of a transfer — this one carries the journal." : "Receiving side of a transfer — the paying side carries the journal."}</p>
              <button onClick={() => act("Couldn't unpair", () => api.banking.unpairTransfer(t.id))} disabled={busy} className="text-3xs px-2 py-0.5 border border-ps-border rounded hover:bg-white text-ps-label">Not a transfer</button>
            </>
          ) : t.transfer_candidate ? (
            <>
              <p className="text-2xs text-ps-label">Looks like a transfer between own accounts: <span className="text-ps-body">{t.transfer_candidate.summary}</span></p>
              <button onClick={() => act("Couldn't confirm the transfer", () => api.banking.pairTransfer(t.transfer_candidate!.primary_id, t.transfer_candidate!.counterpart_id))}
                disabled={busy} className="text-2xs px-2.5 py-1 border border-brand-light bg-ps-hover text-brand rounded-lg hover:bg-brand-light">Confirm transfer</button>
            </>
          ) : null}
        </section>
      )}

      {/* ── payee and history ── */}
      {editable && (
        <section className="space-y-1.5 border-l-2 border-ps-border pl-3">
          {t.payee_name ? (
            <div className="flex items-center gap-2">
              <p className="text-3xs text-ps-hint min-w-0 truncate">Payee <span className="text-ps-body">{t.payee_name}</span>{t.payee_type ? <span className="text-ps-hint"> ({t.payee_type})</span> : null}</p>
              <button onClick={() => act("Couldn't clear the payee", () => api.banking.setPayee(t.id, { payee_name: "" }))} disabled={busy} className="text-3xs text-ps-hint hover:text-state-problem hover:underline shrink-0">Clear payee</button>
            </div>
          ) : t.suggested_payee ? (
            <div className="flex items-center gap-2">
              <p className="text-3xs text-ps-hint min-w-0 truncate">Payee looks like <span className="text-ps-body font-medium">{t.suggested_payee.payee_name}</span><span className="text-ps-hint"> ({t.suggested_payee.source === "narration" ? "from the narration" : "from the matched party"})</span></p>
              <button onClick={() => act("Couldn't confirm the payee", () => api.banking.setPayee(t.id, { payee_name: t.suggested_payee!.payee_name, payee_type: t.suggested_payee!.payee_type, payee_id: t.suggested_payee!.payee_id ?? undefined }))}
                disabled={busy} className="text-3xs px-2 py-0.5 border border-ps-border rounded hover:bg-white text-ps-label shrink-0">Confirm payee</button>
            </div>
          ) : null}
          {t.history && !t.account_id && !isSplit && (
            <div className="flex items-center gap-2">
              <p className="text-3xs text-ps-hint min-w-0 truncate">
                <span className={t.history.is_unanimous ? "text-state-ready" : "text-state-attention"}>{t.history.summary}</span>
                {t.history.account_id ? ` · ${accountName(t.history.account_id)}` : ""}
                {t.history.alternatives.length > 0 && <span className="text-ps-hint"> (also {t.history.alternatives.map((a) => `${accountName(a.account_id)} ×${a.times}`).join(", ")})</span>}
              </p>
              {t.history.account_id && (
                <button onClick={() => act("Couldn't apply", () => api.banking.setTransactionAccount(t.id, { account_id: t.history!.account_id!, derive_category: true }))}
                  disabled={busy} className="text-3xs px-2 py-0.5 border border-state-ready-border bg-state-ready-surface text-state-ready rounded hover:bg-state-ready-hover shrink-0">Book like last time</button>
              )}
            </div>
          )}
        </section>
      )}

      {!covered && !isSplit && !t.matched_entity_id && !t.transfer_pair_id && t.kind !== "contra" && t.centre_allowed !== false && (
        <BankLineCostCentre centres={costCentres} txnId={t.id} value={t.cost_centre_id ?? null} posted={passed}
          onSaved={(id) => { setT((cur) => cur && { ...cur, cost_centre_id: id }); void Promise.resolve(onChanged()).catch(() => { /* the list re-reads on its own next */ }); }} />
      )}

      {/* ── the CA's own words (POST-B-229) ── keyed on what the server holds, so a re-read shows the stored memo */}
      {!covered && (
        <BankLineMemo key={`${t.id}:${t.memo ?? ""}:${String(t.memo_is_narration ?? false)}`} txnId={t.id} memo={t.memo ?? null}
          isNarration={t.memo_is_narration ?? false} posted={passed}
          onSaved={() => { void Promise.resolve(onChanged()).catch(() => { /* the list re-reads on its own next */ }); }} />
      )}

      {/* ── supporting documents ──
          The receipt or vendor bill that justifies the coding. A line that
          already settles an invoice or a bill does NOT need one: that document
          is in the books with its own copy, and a second one here is a
          duplicate nobody will keep in step. The case this exists for is an
          expense with no bill on file — bank charges, petty cash, anything
          booked straight to a ledger. */}
      <section className="space-y-1.5">
        <p className="text-2xs font-medium text-ps-label">Supporting documents</p>

        {attachments.length > 0 && (
          <ul className="divide-y divide-ps-border border border-ps-border rounded-lg overflow-hidden">
            {attachments.map((a) => (
              <li key={a.document_id ?? a.url} className="flex items-center gap-2 px-3 py-1.5">
                <Paperclip size={12} className="text-ps-hint shrink-0" />
                <button onClick={() => openAttachment(a)}
                  className="text-xs text-ps-body truncate min-w-0 flex-1 text-left hover:text-brand hover:underline inline-flex items-center gap-1">
                  <span className="truncate">{a.name}</span>
                  <ExternalLink size={10} className="shrink-0 text-ps-hint" />
                </button>
                {editable && (
                  <button onClick={() => act("Couldn't remove that document",
                      () => api.banking.attachments.remove(t.id,
                        a.document_id ? { document_id: a.document_id } : { url: a.url ?? "" }))}
                    disabled={busy}
                    className="text-3xs text-ps-hint hover:text-state-problem hover:underline shrink-0">Remove</button>
                )}
              </li>
            ))}
          </ul>
        )}

        {editable && (
          <div className="flex items-center gap-2 flex-wrap">
            <input aria-label="File to attach to this entry" ref={fileRef} type="file" className="hidden"
              onChange={(e) => { const f = e.target.files?.[0]; if (f) attachFile(f); }} />
            <button onClick={() => fileRef.current?.click()} disabled={busy || uploading}
              className="inline-flex items-center gap-1.5 text-xs px-3 py-1.5 border border-ps-disabled bg-white rounded-lg hover:bg-ps-muted text-ps-body font-medium disabled:opacity-50">
              <Paperclip size={13} /> {uploading ? "Attaching…" : "Attach a file"}
            </button>
            {t.matched_entity_id ? (
              <span className="text-3xs text-ps-hint">
                This line settles {t.matched_document_no ?? "a document"}, which is already on file with its own copy.
              </span>
            ) : attachments.length === 0 ? (
              <span className="text-3xs text-ps-hint">The receipt or bill behind this line, if there is no document for it in the books. It is also kept in the client&apos;s documents.</span>
            ) : null}
          </div>
        )}
        {sent && <UploadProgress progress={sent} what="the file" />}
      </section>

      {/* ── what the bank sent ── */}
      <section>
        <p className="text-3xs uppercase tracking-wide text-ps-hint mb-0.5">Bank narration</p>
        <p className="text-3xs text-ps-label break-words select-text font-mono leading-relaxed">{t.description}</p>
        {/* THE IDENTIFIERS, AND A CHEQUE HAS ONLY ONE (BANK-28). A cheque line
            carries no UTR and usually no reference on the row, so before this
            it showed a bank narration and nothing at all beneath it — while
            `domain/banking/narration` had parsed the leaf number all along and
            `describe()` had put it in the summary nobody rendered. The leaf
            number is how a bookkeeper tells one cheque from the next.

            `reference_no` still WINS where the CA recorded one: it is what a
            person typed about this line, and the parse is a reading of what the
            bank printed. The cheque number fills the gap rather than replacing
            an answer, and is dropped where it merely repeats the reference. */}
        {(() => {
          const cheque = t.parsed?.cheque_no
            ? (t.reference_no === t.parsed.cheque_no ? null : `Cheque ${t.parsed.cheque_no}`)
            : null;
          const bits = [
            t.parsed?.utr ? `UTR ${t.parsed.utr}` : null,
            t.reference_no && t.reference_no !== t.parsed?.utr ? t.reference_no : null,
            cheque,
            t.parsed?.vpa,
            t.parsed?.ifsc,
          ].filter(Boolean);
          return bits.length > 0 ? (
            <p className="text-3xs text-ps-hint break-words select-text mt-0.5">
              {bits.join(" · ")}
            </p>
          ) : null;
        })()}
      </section>

      {splitMode === "ledgers" && (
        <SplitAcrossLedgersModal centres={costCentres} txnId={t.id} description={t.description} amountPaise={amount} isCredit={t.credit_paise > 0}
          accounts={accounts} modeSwitch={splitModeSwitch}
          onClose={() => { setSplitMode(null); setPrefill(null); }}
          onDone={async () => { setSplitMode(null); setPrefill(null); await load(); void Promise.resolve(onChanged()).catch(() => {}); }} />
      )}
      {splitMode === "documents" && (
        <MultiInvoiceMatchModal txn={asQueueTxn(t)} clientId={clientId} prefill={prefill} modeSwitch={splitModeSwitch}
          onClose={() => { setSplitMode(null); setPrefill(null); }}
          onDone={async () => { setSplitMode(null); setPrefill(null); await load(); void Promise.resolve(onChanged()).catch(() => {}); onClose(); }} />
      )}
      {finding && (
        <FindMatchModal txn={asQueueTxn(t)} onClose={() => setFinding(false)}
          onPicked={async (r) => {
            const ok = await act("Couldn't link this document", () => api.banking.matchEntity(t.id, { matched_entity_type: r.matched_entity_type, matched_entity_id: r.matched_entity_id }));
            if (ok) setFinding(false);
          }}
          onSettle={(r) => { setFinding(false); openSettle(r); }}
          onTie={async (journalEntryId) => { if (await tieTo(journalEntryId)) setFinding(false); }} />
      )}
    </Shell>
  );
}

/** The dialog around one entry: the SHARED Modal (POST-A-128), so it has a role, a name, Escape, focus in and back, a Tab trap and a page lock,
 *  and the three dialogs it opens from inside itself (split, settle, find a match) stack over it, so one Escape closes only the top one. */
function Shell({ title, note, footer, onClose, children }: {
  title: string; note?: ReactNode; footer?: ReactNode; onClose: () => void; children: ReactNode;
}) {
  return (
    <Modal title={title} note={note} footer={footer} onClose={onClose} maxWidthClass="max-w-xl">
      <div className="space-y-4">{children}</div>
    </Modal>
  );
}

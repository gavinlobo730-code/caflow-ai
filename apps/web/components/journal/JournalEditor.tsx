"use client";

/**
 * Journal entry editor — create, view and correct, on its own page.
 *
 * It has three shapes, decided entirely by what the backend says about the
 * entry rather than by anything worked out here:
 *
 *   NEW        blank form; Save Draft or Post Entry.
 *   DRAFT      nothing is on the books yet, so everything is editable; Save
 *              Draft or Post Entry.
 *   POSTED     the entry is in the ledger. Whether it may still be corrected
 *              is `editable`/`lock_reason` off the GET, which come from
 *              journal_period_lock_reason — the same database function the
 *              write path enforces with. When it is open the CA gets Save
 *              Correction; when it is not, the form is read-only and the
 *              reason is shown, because "GSTR-3B covering this date was filed
 *              on 18 Jul 2026" tells them what to do next and a disabled
 *              button does not.
 *
 * WHY A POSTED ENTRY IS EDITABLE AT ALL
 *     The proviso to Rule 3(1) of the Companies (Accounts) Rules 2014 requires
 *     an edit log of each change made in the books of account, which presumes
 *     changes happen. What ends the right is the CA locking the year or a
 *     return being filed for the period. See migration 266.
 *
 * NO BUSINESS LOGIC LIVES HERE. The balance check below is input validation so
 * the CA is not made to round-trip to learn their entry does not balance; the
 * authority is post_journal_atomic and edit_posted_journal, which check again
 * in integer paise and refuse. The same goes for the period lock: this screen
 * only renders what the backend resolved.
 */
import { KeptDocuments } from "@/components/documents/KeptDocuments";
import { documentsToSend, type KeptDocument } from "@/lib/documents/keptDocuments";
import { useEffect, useMemo, useState } from "react";
import { Plus } from "lucide-react";
import { AccountLookup } from "@/components/lookups/AccountLookup";
import { NarrationTemplatePicker } from "@/components/journal/NarrationTemplatePicker";
import { QuickAddLedger } from "@/components/journal/QuickAddLedger";
import { Button } from "@/components/ui/button";
import { confirmDialog } from "@/components/ui/confirm-dialog";
import { DateInput } from "@/components/ui/date-input";
import { DraftOffer } from "@/components/ui/draft-offer";
import { citedAs } from "@/lib/accounting/entryNumber";
import { hasChanges, useUnsavedChanges } from "@/lib/invoices/dirtyState";
import { useSingleFlight } from "@/lib/async/useSingleFlight";
import { useDateProblems } from "@/lib/dates/useDateProblems";
import { useUnsentDraft } from "@/lib/drafts/useUnsentDraft";
import {
  applyJournalDraft, validateJournalDraft, type JournalDraftFields,
} from "@/lib/journal/journalDraft";
import { afterEnter, afterTab, balancingLeg, isAmountless } from "@/lib/journal/lineFlow";
import { namesToSend, partyKindOf, settlingSide, type PartyAccounts, type PartyKind } from "@/lib/journal/lineParty";
import { LineParty, useJournalParties } from "@/components/journal/LineParty";
import { LineCostCentre, useCostCentres } from "@/components/journal/LineCostCentre";
import { objectOrNull } from "@/lib/api/shape";
import { isDuplicateLineKey, isMacPlatform, withCopyAfter } from "@/lib/ui/duplicateLineKey";
import { paiseFromRupeeInput, rupeeInputFromPaise } from "@/lib/money/rupeeInput";
// The totals are a RENDERING, not an input: Indian grouping (D6) from the one
// authority, the same one the Journal list reads. `rupeeInputFromPaise` is the
// form an <input> takes back, so it groups nothing (₹100000.00).
import { formatPaise } from "@/lib/money/format";
import { todayIstISO } from "@/lib/dates/format";
import { api, type JournalEntryDetail, type JournalLineIO } from "@/lib/api";
import { recentFirst, useRecentPartyIds } from "@/lib/lookups/recentParties";
import { mainAction } from "@/lib/keys/onScreen";

export const ENTRY_TYPES = [
  "Journal", "Sales", "Purchase", "Payment", "Receipt", "Contra", "Opening",
] as const;

export interface EditorAccount {
  id: string;
  account_code: string;
  account_name: string;
  account_type: string;
  is_active?: boolean;
}

/**
 * A line as the form holds it. Amounts stay as the TYPED STRING, not a number:
 * parsing on every keystroke would fight the CA mid-entry ("12." is not yet an
 * amount but is on its way to being one), and it is the only way to tell "0.00"
 * apart from text that does not parse at all.
 */
interface FormLine {
  key: string;
  account_id: string;
  debit: string;
  credit: string;
  narration: string;
  /** The customer or supplier the line is for, and the invoice or bill it settles (lib/journal/lineParty). */
  party_id: string;
  settles_id: string;
  /** A correction replaces every line, so a department not sent back is lost. */
  cost_centre_id: string;
}

let lineSeq = 0;
const newLine = (): FormLine => ({
  key: `l${lineSeq++}`, account_id: "", debit: "", credit: "", narration: "", party_id: "", settles_id: "", cost_centre_id: "",
});

function toFormLines(lines: JournalLineIO[] | undefined): FormLine[] {
  const rows = (lines ?? []).map((l) => ({
    key: `l${lineSeq++}`,
    account_id: l.account_id ?? "",
    debit: l.debit_paise ? rupeeInputFromPaise(l.debit_paise) : "",
    credit: l.credit_paise ? rupeeInputFromPaise(l.credit_paise) : "",
    narration: l.narration ?? "",
    party_id: l.customer_id ?? l.vendor_id ?? "",
    settles_id: l.settles_invoice_id ?? l.settles_bill_id ?? "",
    cost_centre_id: l.cost_centre_id ?? "",
  }));
  while (rows.length < 2) rows.push(newLine());
  return rows;
}

/** The line of the entry as the server gave it that named this party (and document), for the words to show them in. */
function readLine(entry: JournalEntryDetail | null, line: { party_id: string; settles_id: string }): JournalLineIO | undefined {
  if (!line.party_id) return undefined;
  const same = (entry?.lines ?? []).filter((l) => (l.customer_id ?? l.vendor_id) === line.party_id);
  return same.find((l) => (l.settles_invoice_id ?? l.settles_bill_id ?? "") === line.settles_id) ?? same[0];
}

/** Whether somebody the entry already named was a customer or a supplier, for a save made before the two accounts could be read. */
function kindAsRead(entry: JournalEntryDetail | null, partyId: string): PartyKind | null {
  const read = readLine(entry, { party_id: partyId, settles_id: "" });
  return read ? (read.customer_id ? "customer" : "vendor") : null;
}

export type JournalSaveMode = "draft" | "post" | "correct";

export interface JournalEditorProps {
  accounts: EditorAccount[];
  /** The client the entry belongs to. Present, the account box offers to create
   *  a ledger that is missing (accounting-08); absent, it offers no such row — a ledger
   *  has to be created FOR somebody, and guessing the scope is what the Chart of
   *  Accounts screen's firm-wide checkbox exists to avoid. It also scopes the
   *  unsent draft kept in this tab, so one client's half-typed entry is never
   *  offered into another's. */
  clientId?: string;
  /** null in create mode; otherwise the entry as the backend returned it. */
  existing: JournalEntryDetail | null;
  saving?: boolean;
  /** Server-side failure to show verbatim — its wording is written for the CA. */
  serverError?: string | null;
  /**
   * RETURN THE PROMISE, and resolve it `true` only when the entry was SAVED.
   * The editor hands that promise to its buttons, which hold a repeat-click
   * guard until it settles (components/ui/button.tsx) — an `onSave` that
   * returns nothing leaves Post Entry open to a second click on the same tick,
   * and one that resolves `true` on a refusal would delete the CA's draft.
   */
  onSave: (mode: JournalSaveMode, payload: {
    entry_date: string; entry_type: string; reference_no: string;
    narration: string; lines: JournalLineIO[];
    attachments: KeptDocument[];
  }) => void | boolean | Promise<boolean | void>;
  onCancel: () => void;
  /**
   * Whether this person may put the entry on the books: Post Entry on a new entry or a saved draft, and Save Correction on an entry
   * already posted. Both posting routes ask `accounting` `write` and then the firm's rule (POST-A-456): where the firm has a Partner
   * approve every manual journal, only someone who may approve posts or corrects a posted entry, and everyone else saves a draft for
   * Approvals. The page passes the server's answer for this person. Omitted, the buttons are offered.
   */
  mayPost?: boolean;
  /** The sentence saying the firm's rule could not be read (Post is then offered and the server decides); null when it was read. */
  postRuleNote?: string | null;
  /**
   * Whether this person may write to the books at all: Save Draft, Save Correction and a new entry's Post Entry ask
   * `accounting` `write`, and an Executive's `accounting` is read only. Without it the entry is shown to read, with a
   * sentence saying so (POST-A-455). Omitted, the form is editable.
   */
  mayWrite?: boolean;
}

export function JournalEditor({
  accounts, clientId, existing, saving = false, serverError = null, onSave, onCancel, mayPost = true, postRuleNote = null, mayWrite = true,
}: JournalEditorProps) {
  const isNew = existing === null;
  const isPosted = !!existing?.is_posted;
  // A reversed entry is finished: its correction already exists as the reversal.
  const lockReason = existing?.is_reversed
    ? "This entry has been reversed, so it can no longer be edited."
    : existing?.lock_reason ?? null;
  const locked = !isNew && lockReason !== null;
  // A person who may not write to the books is shown the entry to read, the same as a locked one is; so is an entry on the books
  // to someone the firm's rule does not let change one (POST-A-456).
  const postedHeldForApproval = isPosted && mayWrite && !mayPost;
  const readOnly = locked || !mayWrite || postedHeldForApproval;
  /* ACC-25, second half. The documents are a DRAFT-only edit and the control
     has to say so rather than accept a link the PATCH will refuse.
     `prevent_posted_journal_modification` lets a posted entry's header change
     only inside `journal_edit_in_progress()`, which only `edit_posted_journal`
     sets — and that function rewrites LINES and carries no attachments. So a
     posted entry is read-only here even when it is otherwise editable, which
     is a DIFFERENT state from `readOnly` (a locked period or a filed return
     freezes everything). */
  const attachmentsReadOnly = readOnly || isPosted;

  const [entryDate, setEntryDate] = useState(existing?.entry_date ?? todayIstISO());
  const [entryType, setEntryType] = useState(existing?.entry_type ?? "Journal");
  const [referenceNo, setReferenceNo] = useState(existing?.reference_no ?? "");
  const [narration, setNarration] = useState(existing?.narration ?? "");
  const [lines, setLines] = useState<FormLine[]>(() =>
    existing ? toFormLines(existing.lines) : [newLine(), newLine()]);
  // ACC-25 — the supporting documents. `journal_entries.attachments` has
  // existed since migration 138 and the kernel writes whatever it is handed;
  // nothing on this screen ever sent one, so the reason for a coding lived in
  // somebody's email and was lost when they moved on.
  //
  // A link, or a file in the client's documents named by its id (POST-A-163): `KeptDocuments` draws them, and the server is what refuses a link
  // that is not http or https and a file that is not this client's.
  const [attachments, setAttachments] = useState<KeptDocument[]>(() => documentsToSend(existing?.attachments ?? []));
  const [linkNotAdded, setLinkNotAdded] = useState(false);
  const [localError, setLocalError] = useState<string | null>(null);
  // A date typed as text that is not a date reads as blank to the form, so the
  // save has to be told which it was (frontend_ux-19).
  const dates = useDateProblems();

  // One guard over Save Draft, Post Entry and Save Correction: two of them
  // pressed on the same tick are two vouchers, and `disabled={saving}` — React
  // state — takes a render to reach the DOM (frontend_ux-09).
  const { flight } = useSingleFlight();

  // ── Unsaved changes (frontend_ux-23) ──────────────────────────────────────
  // The fields as TYPED, and what a freshly opened form of this entry holds.
  const draftFields: JournalDraftFields = {
    entryDate, entryType, referenceNo, narration,
    lines: lines.map((l) => ({
      account_id: l.account_id, debit: l.debit, credit: l.credit, narration: l.narration,
      party_id: l.party_id, settles_id: l.settles_id, cost_centre_id: l.cost_centre_id,
    })),
    attachments,
  };
  const [pristine] = useState<JournalDraftFields>(() => ({
    entryDate: existing?.entry_date ?? todayIstISO(),
    entryType: existing?.entry_type ?? "Journal",
    referenceNo: existing?.reference_no ?? "",
    narration: existing?.narration ?? "",
    lines: (existing ? toFormLines(existing.lines) : [newLine(), newLine()]).map((l) => ({
      account_id: l.account_id, debit: l.debit, credit: l.credit, narration: l.narration,
      party_id: l.party_id, settles_id: l.settles_id, cost_centre_id: l.cost_centre_id,
    })),
    attachments: documentsToSend(existing?.attachments ?? []),
  }));
  const dirty = !readOnly && hasChanges(pristine, draftFields);
  // A link the CA has typed and not yet added is unsent work too, though a draft does not keep it.
  const { confirmLeave } = useUnsavedChanges(
    (dirty || linkNotAdded) && !saving,
    undefined, confirmDialog,
  );
  const draft = useUnsentDraft<JournalDraftFields>({
    kind: "journal", clientId, entityId: existing?.id ?? "new",
    fields: draftFields, dirty, validate: validateJournalDraft, enabled: !readOnly,
  });
  const [restoreNote, setRestoreNote] = useState<string | null>(null);

  function restoreDraft() {
    const offered = draft.restore();
    if (!offered) return;
    const { fields, accountsDropped } = applyJournalDraft(
      offered, new Set(accounts.map((a) => a.id)), ENTRY_TYPES);
    setEntryDate(fields.entryDate);
    setEntryType(fields.entryType);
    setReferenceNo(fields.referenceNo);
    setNarration(fields.narration);
    const restored = fields.lines.map((l) => ({ key: `l${lineSeq++}`, ...l }));
    while (restored.length < 2) restored.push(newLine());
    setLines(restored);
    // A posted entry's documents are read-only (ACC-25): a restore must not
    // carry links the server would refuse.
    if (!attachmentsReadOnly) setAttachments(fields.attachments);
    setLocalError(null);
    setRestoreNote(accountsDropped > 0
      ? `${accountsDropped} account${accountsDropped === 1 ? "" : "s"} in the draft ${accountsDropped === 1 ? "is" : "are"} no longer in this client's chart — pick ${accountsDropped === 1 ? "it" : "them"} again.`
      : null);
  }

  // Every amount parsed once, exactly, in integer paise. `null` marks a cell
  // whose text is not an amount — surfaced as a per-line error rather than
  // being folded into 0, which would let an unbalanced entry look balanced.
  const parsed = useMemo(() => lines.map((l) => ({
    debit: paiseFromRupeeInput(l.debit),
    credit: paiseFromRupeeInput(l.credit),
  })), [lines]);

  const hasUnparseable = parsed.some((p) => p.debit === null || p.credit === null);
  const totalDebit = parsed.reduce((s, p) => s + (p.debit ?? 0), 0);
  const totalCredit = parsed.reduce((s, p) => s + (p.credit ?? 0), 0);
  const isBalanced = !hasUnparseable && totalDebit > 0 && totalDebit === totalCredit;

  // ── accounting-08: the three quick wins ──────────────────────────────────────────
  // (1) A ledger created from inside the voucher. The accounts the page loaded
  // plus the ones made here, so a new one is selectable at once without the
  // page having to reload the chart.
  const [created, setCreated] = useState<EditorAccount[]>([]);
  const allAccounts = useMemo(
    () => [...accounts, ...created.filter((c) => !accounts.some((a) => a.id === c.id))],
    [accounts, created]);
  // The accounts this client put on its newest manual journals go to the top of every line's picker (POST-A-155); nothing is
  // pre-selected. Not read for an entry that cannot be changed: it has no picker to order.
  const recentAccountIds = useRecentPartyIds(api.accounting.recentJournalAccounts, clientId, !readOnly);
  const recentAccounts = useMemo(() => recentFirst(recentAccountIds, allAccounts), [recentAccountIds, allAccounts]);
  // Which accounts take a customer or a supplier, as the server resolves them, and the client's lists once a line stands on one of the two
  // (POST-B-180). While the accounts are unknown no line offers it, and one that already names somebody still sends them back.
  const [partyAccounts, setPartyAccounts] = useState<PartyAccounts | null>(null);
  useEffect(() => {
    if (!clientId) return;
    let current = true;
    api.accounting.journalParties(clientId)
      .then((res) => { if (current) setPartyAccounts(objectOrNull<{ accounts: PartyAccounts }>(res.data)?.accounts ?? null); })
      .catch(() => { /* the lines are entered without naming anybody, as they were before; the server refuses nothing for it */ });
    return () => { current = false; };
  }, [clientId]);
  const kindOf = (accountId: string) => partyKindOf(accountId, partyAccounts);
  const costCentres = useCostCentres(clientId);
  const customers = useJournalParties(clientId, "customer", !readOnly && lines.some((l) => kindOf(l.account_id) === "customer"));
  const vendors = useJournalParties(clientId, "vendor", !readOnly && lines.some((l) => kindOf(l.account_id) === "vendor"));

  // Which line asked for it, by KEY and not by position, so removing a line
  // while the dialog is open cannot send the new ledger to the wrong one.
  const [quickAdd, setQuickAdd] = useState<{ name: string; lineKey: string } | null>(null);

  // (2) Which line's Account cell to focus once the row exists. Set by "Add
  // line" and by Enter, consumed after the render that created the row — the
  // element does not exist until then.
  const [pendingFocus, setPendingFocus] = useState<string | null>(null);
  useEffect(() => {
    if (!pendingFocus) return;
    document.getElementById(`je-account-${pendingFocus}`)?.focus();
    setPendingFocus(null);
  }, [pendingFocus, lines]);

  function setLine(idx: number, patch: Partial<FormLine>) {
    setLines((prev) => prev.map((l, i) => (i === idx ? { ...l, ...patch } : l)));
  }

  /** Picking an account on a line that has no amount yet offers the amount that
   *  would balance the entry, on the side it is short of. A line the CA has
   *  already put a figure on is theirs and is never touched. */
  function pickAccount(idx: number, accountId: string) {
    setLines((prev) => prev.map((l, i) => {
      if (i !== idx) return l;
      const leg = accountId && isAmountless(l) ? balancingLeg(prev, idx) : null;
      // Somebody named on Trade Receivables is nobody on another account.
      const moved = kindOf(accountId) !== kindOf(l.account_id) ? { party_id: "", settles_id: "" } : {};
      return { ...l, ...moved, account_id: accountId, ...(leg ? { [leg.side]: leg.amount } : {}) };
    }));
  }

  /** Choosing a document on a line with no amount yet offers what is open on it, on the side that settles it. */
  function pickDocument(idx: number, kind: PartyKind, settlesId: string, outstandingPaise: number | null) {
    setLines((prev) => prev.map((l, i) => (i !== idx ? l : {
      ...l, settles_id: settlesId,
      ...(settlesId && outstandingPaise && isAmountless(l) ? { [settlingSide(kind)]: rupeeInputFromPaise(outstandingPaise) } : {}),
    })));
  }

  /** Append a line. It arrives carrying the balancing leg when the entry is out
   *  of balance and blank when it is not, and focus goes to its Account cell. */
  function addLine() {
    const line = newLine();
    const leg = balancingLeg(lines);
    if (leg) line[leg.side] = leg.amount;
    setLines((prev) => [...prev, line]);
    setPendingFocus(line.key);
  }

  /** Ctrl+D (Command+D on a Mac) copies the line the person is on: the account, both amounts and the narration, placed right after it, with
   *  focus on the copy's Account cell. It is the spreadsheet's fill-down, so the entry is out of balance by the copied amount until the CA
   *  edits it, which the editor already says and the server would refuse to post (lib/ui/duplicateLineKey has the key and why). */
  function onRowKeyDown(e: React.KeyboardEvent, idx: number) {
    if (readOnly || !isDuplicateLineKey(e, isMacPlatform())) return;
    e.preventDefault();
    const copy = newLine();
    setLines((prev) => withCopyAfter(prev, idx, (l) => ({ ...l, key: copy.key, settles_id: "" })));
    setPendingFocus(copy.key);
  }

  /** Enter finishes a line: on to the next one, or — on the last, while the
   *  entry still does not balance — a new one. See lib/journal/lineFlow. */
  function onLineEnter(e: React.KeyboardEvent, idx: number) {
    if (e.key !== "Enter" || e.shiftKey || e.ctrlKey || e.metaKey || e.altKey || readOnly) return;
    e.preventDefault();
    const next = afterEnter(idx, lines.length, isBalanced);
    if (next.kind === "focus") setPendingFocus(lines[next.row].key);
    else if (next.kind === "add") addLine();
  }

  /** Tab from the last line's narration adds the next line while the entry is out of balance (lib/journal/lineFlow `afterTab`), so a
   *  hand that tabs, as a Tally-trained one does, finishes an entry without reaching for the Add line button. Anything else about the
   *  key is the narration cell's Enter rule. */
  function onNarrationKeyDown(e: React.KeyboardEvent, idx: number) {
    if (e.key === "Tab" && !e.shiftKey && !e.ctrlKey && !e.metaKey && !e.altKey && !readOnly
        && afterTab(idx, lines.length, isBalanced).kind === "add") {
      e.preventDefault();
      addLine();
      return;
    }
    onLineEnter(e, idx);
  }

  /** A line carries one side or the other, never both — typing in one clears the other. */
  function setAmount(idx: number, side: "debit" | "credit", raw: string) {
    const other = side === "debit" ? "credit" : "debit";
    const paise = paiseFromRupeeInput(raw);
    setLine(idx, { [side]: raw, ...(paise ? { [other]: "" } : {}) } as Partial<FormLine>);
  }

  function buildPayload() {
    const out: JournalLineIO[] = [];
    lines.forEach((l, i) => {
      const debit = parsed[i].debit ?? 0;
      const credit = parsed[i].credit ?? 0;
      if (!l.account_id || (debit === 0 && credit === 0)) return;
      out.push({
        account_id: l.account_id,
        debit_paise: debit,
        credit_paise: credit,
        narration: l.narration.trim() || undefined,
        ...(l.cost_centre_id ? { cost_centre_id: l.cost_centre_id } : {}),
        ...namesToSend(kindOf(l.account_id) ?? kindAsRead(existing, l.party_id), l.party_id, l.settles_id),
      });
    });
    return {
      entry_date: entryDate,
      entry_type: entryType,
      reference_no: referenceNo.trim(),
      narration: narration.trim(),
      lines: out,
      attachments,
    };
  }

  /** Returns the save's promise so the button that called it can hold its
   *  guard until it settles. */
  function handleSave(mode: JournalSaveMode): Promise<void> | void {
    setLocalError(null);
    if (dates.first) { dates.refuseWith(setLocalError); return; }
    if (hasUnparseable) { setLocalError("One of the amounts isn't a number. Check the highlighted cells."); return; }
    if (!narration.trim()) { setLocalError("Narration is required."); return; }
    if (linkNotAdded) { setLocalError("A document link is typed and not added. Press Add link, or clear the two boxes."); return; }
    if (!isBalanced) { setLocalError("Debits must equal credits before saving."); return; }
    const payload = buildPayload();
    if (payload.lines.length < 2) { setLocalError("At least 2 lines with an account and an amount are required."); return; }
    return Promise.resolve(onSave(mode, payload)).then((saved) => {
      // Only a SAVE clears the draft. A refusal (a locked year, an entry the
      // server reads differently) leaves the CA's typing where it was.
      if (saved === true) draft.clear();
    });
  }

  async function handleLeave() {
    if (await confirmLeave()) onCancel();
  }

  const title = isNew ? "New Journal Entry"
    : isPosted ? `Journal Entry ${citedAs(existing?.voucher_no, existing?.reference_no)}`.trim()
    : `Draft Journal Entry ${existing?.reference_no ?? ""}`.trim();

  const field = "w-full px-3 py-1.5 text-sm border border-ps-border rounded-lg focus:outline-none focus:ring-2 focus:ring-brand disabled:bg-ps-bg disabled:text-ps-label";

  return (
    <div className="space-y-5 max-w-3xl mx-auto">
      <div className="flex items-center justify-between">
        <div className="flex items-center gap-2">
          <h2 className="text-sm font-semibold text-ps-ink">{title}</h2>
          {!isNew && (
            <span className={`px-2 py-0.5 rounded-full text-3xs font-medium ${
              isPosted ? "bg-state-ready-surface text-state-ready" : "bg-ps-muted text-ps-label"}`}>
              {isPosted ? "Posted" : "Draft"}
            </span>
          )}
        </div>
        <button onClick={handleLeave} className="text-xs text-ps-label hover:text-ps-body">
          Back to Journal
        </button>
      </div>

      {draft.offer && (
        <DraftOffer
          what="journal entry" savedAt={draft.offer.savedAt}
          onRestore={restoreDraft} onDiscard={draft.discard}
        />
      )}
      {restoreNote && (
        <p role="status" className="text-xs text-state-attention bg-state-attention-surface rounded px-3 py-2">
          {restoreNote}
        </p>
      )}

      {/* Why this cannot be changed — the sentence, not a disabled button. */}
      {!mayWrite && !locked && (
        <p role="status" className="text-xs text-ps-label bg-ps-bg rounded px-3 py-2">
          Your access to this client&apos;s accounting is read only, so this entry is shown to read and nothing on it can be
          saved or posted. Someone with write access to the books records and corrects journal entries.
        </p>
      )}
      {postedHeldForApproval && !locked && (
        <p role="status" className="text-xs text-ps-label bg-ps-bg rounded px-3 py-2">
          This firm has every manual journal approved before it posts, and you may not approve, so an entry on the books is shown to read
          here. Someone who may approve corrects it, or reverses it.
        </p>
      )}
      {postRuleNote && !readOnly && (
        <p role="status" className="text-xs text-ps-label bg-ps-bg rounded px-3 py-2">{postRuleNote}</p>
      )}
      {locked && (
        <div className="bg-state-attention-surface border border-state-attention-border rounded-lg px-4 py-3 space-y-1">
          <p className="text-sm text-ps-ink font-medium">This entry can no longer be edited.</p>
          <p className="text-xs text-state-attention">{lockReason}</p>
          <p className="text-xs text-state-attention">
            Correct it with a reversal, and an amendment in the next return.
          </p>
        </div>
      )}

      {/* Editing something already in the ledger is a different act from typing
          a new one, and the CA should know that before they start, not after. */}
      {isPosted && !readOnly && (
        <div className="bg-brand-surface border border-brand-light rounded-lg px-4 py-3">
          <p className="text-xs text-ps-ink">
            This entry is already posted to the ledger. Saving rewrites it and
            records the change — the previous figures stay in the audit log.
          </p>
        </div>
      )}

      <div className="bg-white rounded-xl border border-ps-border p-5 space-y-4 shadow-sm">
        {/* A phone shows the date and type side by side and the reference under them: three boxes in a row cut each one's
            words off (POST-B-280). */}
        <div className="grid grid-cols-3 gap-3 max-sm:grid-cols-2">
          <div>
            <label htmlFor="je-date" className="block text-xs font-medium text-ps-label mb-1">Date *</label>
            <DateInput id="je-date" value={entryDate} disabled={readOnly}
                       onChange={setEntryDate} onStateChange={dates.watch("entryDate", "Date")} className={field} />
          </div>
          <div>
            <label htmlFor="je-type" className="block text-xs font-medium text-ps-label mb-1">Type</label>
            <select id="je-type" value={entryType} disabled={readOnly}
                    onChange={(e) => setEntryType(e.target.value)} className={field}>
              {ENTRY_TYPES.map((t) => <option key={t}>{t}</option>)}
            </select>
          </div>
          <div className="max-sm:col-span-2">
            <label htmlFor="je-ref" className="block text-xs font-medium text-ps-label mb-1">Reference No.</label>
            {/* JNL-, not INV-: this is the journal editor, and an invoice
                number here invites a CA to type one, which then collides with
                the real invoice's reference in the kernel's dedup key
                (client + reference_no + entry_date). */}
            <input id="je-ref" value={referenceNo} disabled={readOnly} placeholder="JNL-001"
                   onChange={(e) => setReferenceNo(e.target.value)} aria-describedby={isPosted ? undefined : "je-ref-note"} className={field} />
            {!isPosted && <p id="je-ref-note" className="mt-1 text-3xs text-ps-hint">Posting gives the entry its voucher number.</p>}
          </div>
        </div>
        <div>
          <label htmlFor="je-narration" className="block text-xs font-medium text-ps-label mb-1">Narration *</label>
          <input id="je-narration" value={narration} disabled={readOnly}
                 placeholder="Being goods sold to ABC Ltd…"
                 onChange={(e) => setNarration(e.target.value)} className={field} />
          {/* POST-A-093 — the client's saved narrations: picking one fills the box, and the entry keeps the words it is saved with. */}
          {clientId && !readOnly && (
            <NarrationTemplatePicker clientId={clientId} narration={narration} onPick={setNarration} />
          )}
        </div>

        {/* SUPPORTING DOCUMENTS (ACC-25, POST-A-163). The receipt, the bill, the board note: what justifies the coding, which otherwise lives in
            somebody's email and is gone the day they leave. */}
        {clientId && (
          <KeptDocuments record="entry" clientId={clientId} value={attachments} onChange={setAttachments}
            readOnly={attachmentsReadOnly} onUnadded={setLinkNotAdded} draft={!isPosted && attachmentsReadOnly} />
        )}

        {/* Below 1024 pixels each line is a card, each box under its column's words (POST-B-280, the rule of the
            sales and purchase editors' lines in globals.css). */}
        <div className="overflow-x-auto">
          <table className="ps-stack w-full text-xs">
            <thead>
              <tr className="border-b border-ps-border text-ps-label bg-ps-bg">
                <th className="pb-2 text-left font-semibold">Account</th>
                <th className="pb-2 text-right font-semibold w-28">Debit (₹)</th>
                <th className="pb-2 text-right font-semibold w-28">Credit (₹)</th>
                <th className="pb-2 text-left font-semibold pl-3">Narration</th>
                <th className="pb-2 w-6" />
              </tr>
            </thead>
            <tbody className="divide-y divide-ps-border">
              {lines.map((line, idx) => {
                const bad = (side: "debit" | "credit") => parsed[idx][side] === null;
                const amountCls = (side: "debit" | "credit") =>
                  `w-full px-2 py-1 border rounded focus:outline-none focus:ring-1 text-right text-xs disabled:bg-ps-bg ${
                    bad(side) ? "border-state-problem focus:ring-state-problem bg-state-problem-surface" : "border-ps-border focus:ring-brand"}`;
                return (
                  <tr key={line.key} onKeyDown={(e) => onRowKeyDown(e, idx)}>
                    <td className="py-1.5 pr-2" data-stack="wide" data-label="Account">
                      <AccountLookup
                        accounts={allAccounts}
                        recent={recentAccounts}
                        value={line.account_id}
                        onChange={(id) => pickAccount(idx, id)}
                        id={`je-account-${line.key}`}
                        size="sm"
                        disabled={readOnly}
                        placeholder="— Select account —"
                        ariaLabel="Account"
                        onCreate={clientId && !readOnly
                          ? (name) => setQuickAdd({ name, lineKey: line.key })
                          : undefined}
                        createLabel={(q) => `Create ledger “${q}”…`}
                      />
                      {clientId && kindOf(line.account_id) && (
                        <LineParty
                          clientId={clientId}
                          kind={kindOf(line.account_id) as PartyKind}
                          parties={kindOf(line.account_id) === "customer" ? customers.parties : vendors.parties}
                          recent={kindOf(line.account_id) === "customer" ? customers.recent : vendors.recent}
                          problem={kindOf(line.account_id) === "customer" ? customers.problem : vendors.problem}
                          line={line}
                          partyName={readLine(existing, line)?.party_name}
                          settlesNo={readLine(existing, line)?.settles_no}
                          disabled={readOnly}
                          onParty={(id) => setLine(idx, { party_id: id, settles_id: "" })}
                          onSettles={(id, open) => pickDocument(idx, kindOf(line.account_id) as PartyKind, id, open)}
                        />
                      )}
                      <LineCostCentre centres={costCentres} value={line.cost_centre_id} disabled={readOnly} onChange={(id) => setLine(idx, { cost_centre_id: id })} />
                    </td>
                    <td className="py-1.5 px-2" data-label="Debit (₹)">
                      <input inputMode="decimal" value={line.debit} disabled={readOnly}
                             aria-invalid={bad("debit")} aria-label="Debit"
                             onChange={(e) => setAmount(idx, "debit", e.target.value)}
                             onFocus={(e) => e.currentTarget.select()}
                             onKeyDown={(e) => onLineEnter(e, idx)}
                             placeholder="0.00" className={amountCls("debit")} />
                    </td>
                    <td className="py-1.5 px-2" data-label="Credit (₹)">
                      <input inputMode="decimal" value={line.credit} disabled={readOnly}
                             aria-invalid={bad("credit")} aria-label="Credit"
                             onChange={(e) => setAmount(idx, "credit", e.target.value)}
                             onFocus={(e) => e.currentTarget.select()}
                             onKeyDown={(e) => onLineEnter(e, idx)}
                             placeholder="0.00" className={amountCls("credit")} />
                    </td>
                    <td className="py-1.5 pl-3" data-stack="wide" data-label="Narration">
                      <input value={line.narration} disabled={readOnly} placeholder="optional"
                             aria-label="Line narration"
                             onChange={(e) => setLine(idx, { narration: e.target.value })}
                             onKeyDown={(e) => onNarrationKeyDown(e, idx)}
                             className="w-full px-2 py-1 border border-ps-border rounded focus:outline-none focus:ring-1 focus:ring-brand text-xs disabled:bg-ps-bg" />
                    </td>
                    <td className="py-1.5 pl-1" data-stack="remove">
                      {!readOnly && lines.length > 2 && (
                        <button onClick={() => setLines((p) => p.filter((_, i) => i !== idx))}
                                aria-label="Remove line"
                                className="text-ps-hint hover:text-state-problem font-bold">×</button>
                      )}
                    </td>
                  </tr>
                );
              })}
            </tbody>
            <tfoot>
              <tr className="border-t border-ps-border text-xs font-semibold">
                <td className="pt-2 text-ps-label">Total</td>
                <td className="pt-2 text-right text-ps-body px-2">
                  {/* The headings are hidden below a laptop, so the total names its column there itself (POST-B-280). */}
                  <span className="lg:hidden font-normal text-ps-label">Debit </span>
                  {totalDebit > 0 ? formatPaise(totalDebit) : "—"}
                </td>
                <td className="pt-2 text-right text-ps-body px-2">
                  <span className="lg:hidden font-normal text-ps-label">Credit </span>
                  {totalCredit > 0 ? formatPaise(totalCredit) : "—"}
                </td>
                <td colSpan={2} className="pt-2 pl-3">
                  {hasUnparseable && <span className="text-state-problem text-3xs">Check the highlighted amounts</span>}
                  {!hasUnparseable && totalDebit > 0 && totalDebit !== totalCredit && (
                    <span className="text-state-problem text-3xs">
                      Difference: {formatPaise(Math.abs(totalDebit - totalCredit))}
                    </span>
                  )}
                  {isBalanced && <span className="text-state-ready text-3xs">✓ Balanced</span>}
                </td>
              </tr>
            </tfoot>
          </table>
        </div>

        {!readOnly && (
          <div className="flex flex-wrap items-center gap-x-4 gap-y-1">
            <button type="button" onClick={addLine}
                    className="text-xs text-link hover:underline flex items-center gap-1">
              <Plus size={12} /> Add line
            </button>
            <span className="text-3xs text-ps-hint print:hidden">Ctrl+D (⌘D on a Mac) copies the line you are on.</span>
          </div>
        )}

        {quickAdd && clientId && (
          <QuickAddLedger
            clientId={clientId}
            seedName={quickAdd.name}
            onClose={() => setQuickAdd(null)}
            onCreated={(account) => {
              setCreated((prev) => [...prev, account]);
              // Back to the SAME line, with the new ledger selected. A line that
              // was removed while the dialog was open simply is not found.
              const at = lines.findIndex((l) => l.key === quickAdd.lineKey);
              if (at >= 0) pickAccount(at, account.id);
              setQuickAdd(null);
            }}
          />
        )}

        {(localError || serverError) && (
          <p role="alert" className="text-xs text-state-problem bg-state-problem-surface rounded px-3 py-2">
            {localError || serverError}
          </p>
        )}

        {!readOnly && (
          <div className="flex gap-3 justify-end pt-1 max-sm:gap-2">
            <button onClick={handleLeave}
                    className="text-xs px-4 py-2 border border-ps-border rounded-lg hover:bg-ps-bg max-sm:px-3">
              Cancel
            </button>
            {isPosted ? (
              <Button variant="plain" size="none" flight={flight} {...mainAction()}
                      onClick={() => handleSave("correct")} disabled={saving || !isBalanced}
                      className="text-xs px-4 py-2 bg-gold text-brand-dark rounded-lg hover:bg-gold-hover disabled:opacity-40 max-sm:px-3">
                {saving ? "Saving…" : "Save Correction"}
              </Button>
            ) : (
              <>
                <Button variant="plain" size="none" flight={flight} {...(mayPost ? {} : mainAction())}
                        onClick={() => handleSave("draft")} disabled={saving || !isBalanced}
                        className="text-xs px-4 py-2 border border-ps-border rounded-lg hover:bg-ps-bg disabled:opacity-40 max-sm:px-3">
                  Save Draft
                </Button>
                {mayPost ? (
                  <Button variant="plain" size="none" flight={flight} {...mainAction()}
                          onClick={() => handleSave("post")} disabled={saving || !isBalanced}
                          className="text-xs px-4 py-2 bg-gold text-brand-dark rounded-lg hover:bg-gold-hover disabled:opacity-40 max-sm:px-3">
                    {saving ? "Saving…" : "Post Entry"}
                  </Button>
                ) : (
                  <p className="text-xs text-ps-label self-center">This firm has every manual journal approved before it posts, and you may not approve, so Post Entry is not shown to you: Save Draft, and the entry waits in the Approvals tab.</p>
                )}
              </>
            )}
          </div>
        )}
      </div>
    </div>
  );
}

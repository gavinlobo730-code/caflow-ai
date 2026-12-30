"use client";

/**
 * Opening balances, bill by bill (ACC-14).
 *
 * WHAT WAS MISSING
 *   `opening_balance_service` brings a client's opening position into the
 *   ledger as three aggregates — Trade Receivables, Trade Payables and each
 *   bank. That is right for the general ledger and useless for ageing, which is
 *   per document: every AR/AP ageing screen and the Schedule III ageing note
 *   (MCA G.S.R. 207(E) of 24-03-2021) bucket by the DUE DATE of each open
 *   document. A control-account total has no dates, so on day one the whole
 *   opening receivable ages to nothing.
 *
 * THIS SCREEN DECIDES NOTHING (CLAUDE.md). What may be recorded, what the
 * difference between the balance and its documents means, and the sentence that
 * describes it are all `domain/accounting/opening_documents.py`'s answers.
 */
import type { ImportCheck } from "@/lib/spreadsheet/importCheck";
import { EmptyStateAction, EmptyStateActions } from "@/components/ui/empty-state-action";
import { EmptyState } from "@/components/ui/states";
import { useCallback, useEffect, useMemo, useState } from "react";
import { arrayOrEmpty, objectWithLists } from "@/lib/api/shape";
import { Plus, AlertTriangle, Info, Check, Upload } from "lucide-react";
import {
  api,
  type DoubleOpening,
  type OpeningDocumentBulkResult,
  type OpeningDocumentKinds,
  type OpeningDocumentListing,
} from "@/lib/api";
import { paiseFromRupeeInput } from "@/lib/money/rupeeInput";
import { formatPaise } from "@/lib/money/format";
import { confirmDialog } from "@/components/ui/confirm-dialog";
import CsvImportModal from "@/components/LazyCsvImportModal";
import type { ImportMeta, ImportResult, ImportRow } from "@/components/CsvImportModal";
import {
  buildOpeningDocumentRows, openingDocumentCheckFrom, importOutcomeFrom, importSummarySentence,
  openingDocumentColumns,
} from "@/lib/accounting/openingDocumentImport";
import { Button } from "@/components/ui/button";
import { Drawer } from "@/components/ui/drawer";
import { DateInput } from "@/components/ui/date-input";
import { useDateProblems } from "@/lib/dates/useDateProblems";
import { formatDate } from "@/lib/dates/format";
import { LoadingRegion, SkeletonText } from "@/components/ui/skeleton";
import { usePermissions } from "@/lib/auth/AuthContext";
import TrialBalanceImport from "@/components/accounting/TrialBalanceImport";
import { ListSearch, NoMatchRow, SortTh } from "@/components/ui/list-tools";
import { useList } from "@/lib/table/useList";

type Kind = "receivable" | "payable";
type Msg = { type: "ok" | "err"; text: string } | null;

interface Party { id: string; name: string }

const BLANK = {
  party_id: "",
  document_no: "",
  document_date: "",
  due_date: "",
  amount: "",
};

// The one formatter (lib/money/format.ts). This screen used to write the same
// two-decimal Intl call out again, which prints a negative difference as
// "₹-25,000.00"; formatPaise prints it "-₹25,000.00", the way every other
// figure in the product reads (PRE-A-001).
const rupees = formatPaise;

export default function OpeningBalancesTab({ clientId }: { clientId: string }) {
  const [kind, setKind] = useState<Kind>("receivable");
  const [listing, setListing] = useState<OpeningDocumentListing | null>(null);
  const [kinds, setKinds] = useState<OpeningDocumentKinds | null>(null);
  const [parties, setParties] = useState<Party[]>([]);
  const [loading, setLoading] = useState(true);
  const [loadFailed, setLoadFailed] = useState(false);
  const [showForm, setShowForm] = useState(false);
  // The spreadsheet import (accounting-05). A trading client has hundreds of open
  // bills, and one drawer per bill is a week of typing.
  const [showImport, setShowImport] = useState(false);
  // The trial-balance importer posts this client's opening journal (POST-A-678: it was a firm page with a client picker).
  // Offered to someone who may write the books, which is what its import asks (screenAccess: accounting, write).
  const { can, resolved: permsResolved } = usePermissions();
  const canImportTb = !permsResolved || can("accounting", "write");
  const [showTb, setShowTb] = useState(false);
  const [form, setForm] = useState(BLANK);
  const [saving, setSaving] = useState(false);
  const [busyId, setBusyId] = useState<string | null>(null);
  /** Accounts the opening position was posted into TWICE — the masters and the
   *  trial-balance import are separate journal families and neither corrects
   *  the other. Read once for the client, not per side. */
  const [doubles, setDoubles] = useState<DoubleOpening[]>([]);
  const [msg, setMsg] = useState<Msg>(null);
  // `due_date: form.due_date || null` below would turn text that is not a date
  // into "no due date", so the save is refused over it instead (frontend_ux-19).
  const dates = useDateProblems();

  const busy = saving || busyId !== null;

  const load = useCallback(async () => {
    setLoading(true);
    try {
      const res = await api.openingDocuments.list(clientId, kind);
      if (!res.success || !res.data) throw new Error(res.error ?? "Couldn't read the opening documents.");
      setListing(objectWithLists<OpeningDocumentListing>(res.data, "documents"));
      setLoadFailed(false);
    } catch {
      // Not swallowed into an empty list: on this tab "none" reads as "nothing
      // to reconcile", which is the one answer that must not be guessed.
      setListing(null);
      setLoadFailed(true);
    } finally {
      setLoading(false);
    }
  }, [clientId, kind]);

  useEffect(() => { load(); }, [load]);

  useEffect(() => {
    let alive = true;
    api.openingDocuments.reconciliation(clientId)
      .then((r) => { if (alive && r.success && r.data) setDoubles(r.data.double_openings ?? []); })
      .catch(() => { if (alive) setDoubles([]); });
    return () => { alive = false; };
  }, [clientId]);

  useEffect(() => {
    let alive = true;
    api.openingDocuments.kinds()
      .then((r) => { if (alive && r.success && r.data) setKinds(objectWithLists<OpeningDocumentKinds>(r.data, "kinds")); })
      .catch(() => { /* the labels fall back to the two we render */ });
    return () => { alive = false; };
  }, []);

  // Deferred to when the Add-a-document drawer is actually open
  // (apex-accounting-reports-17): the full customers/vendors list exists
  // purely to fill the party picker inside that drawer, and most visits to
  // this tab never open it. Fetching it on every tab mount (and again on
  // every receivable/payable toggle) paid for a list the CA was never going
  // to see.
  useEffect(() => {
    if (!showForm) return;
    let alive = true;
    const fetcher: Promise<{ success: boolean; data?: { id: string; name: string }[] | null }> =
      kind === "receivable"
        ? api.customers.list(clientId)
        : api.vendors.list(clientId) as unknown as Promise<{ success: boolean; data?: { id: string; name: string }[] | null }>;
    fetcher
      .then((r) => {
        if (!alive || !r.success || !r.data) return;
        setParties(arrayOrEmpty<{ id: string; name: string }>(r.data).map((p) => ({ id: p.id, name: p.name })));
      })
      .catch(() => { if (alive) setParties([]); });
    return () => { alive = false; };
  }, [clientId, kind, showForm]);

  const partyLabel = kind === "receivable" ? "Customer" : "Vendor";
  const numberLabel = useMemo(
    () => kinds?.kinds?.find((k) => k.value === kind)?.number
      ?? (kind === "receivable" ? "Invoice number" : "Bill number"),
    [kinds, kind]);

  // The form is a drawer over the page, and the page's message line is BEHIND it: a refusal said there was drawn under the dimmed backdrop, away from
  // the box it is about. The refusal is shown inside the drawer, the page's line waits for the drawer to close, and opening or closing the drawer starts
  // it clean (a refusal must not outlive the form it was said about).
  function openForm() { setMsg(null); setForm(BLANK); setShowForm(true); }
  function closeForm() { setMsg(null); setShowForm(false); }

  async function handleSave() {
    if (dates.first) { dates.refuseWith(setMsg, (text) => ({ type: "err" as const, text })); return; }
    const paise = paiseFromRupeeInput(form.amount);
    if (paise === null || paise <= 0) {
      setMsg({ type: "err", text: "Enter the amount still outstanding at the opening date." });
      return;
    }
    setSaving(true);
    setMsg(null);
    try {
      const res = await api.openingDocuments.create({
        client_id: clientId,
        kind,
        party_id: form.party_id,
        document_no: form.document_no.trim(),
        document_date: form.document_date,
        due_date: form.due_date || null,
        outstanding_paise: paise,
      });
      if (!res.success) throw new Error(res.error ?? "Couldn't record the document.");
      setShowForm(false);
      setForm(BLANK);
      const moved = arrayOrEmpty<string>((res.data as { old_books_said?: string[] } | null)?.old_books_said);
      setMsg({ type: "ok", text: ["Recorded. It ages from its own date and posts no journal — the opening balance already carries it.", ...moved].join(" ") });
      await load();
    } catch (e) {
      setMsg({ type: "err", text: e instanceof Error ? e.message : "Couldn't record the document." });
    } finally {
      setSaving(false);
    }
  }

  async function checkBulkImport(rows: ImportRow[], meta?: ImportMeta): Promise<ImportCheck> {
    const res = await api.openingDocuments.bulkImport({ client_id: clientId, kind, rows: buildOpeningDocumentRows(rows, meta?.rowNumbers), dry_run: true });
    const data = res.success ? objectWithLists<OpeningDocumentBulkResult>(res.data, "rows", "reconciliation") : null;
    if (!data) throw new Error(res.error ?? "The server's answer could not be read.");
    return openingDocumentCheckFrom(data);
  }

  /**
   * The import dialog's `onImport`. It hands the rows to the server and reports
   * what the server decided; nothing is judged here. A throw is the dialog's to
   * show — it lands the user on its done step with the message rather than on a
   * spinner that never stops.
   */
  async function handleBulkImport(rows: ImportRow[], meta?: ImportMeta): Promise<ImportResult> {
    const res = await api.openingDocuments.bulkImport({
      client_id: clientId,
      kind,
      rows: buildOpeningDocumentRows(rows, meta?.rowNumbers),
    });
    if (!res.success) throw new Error(res.error ?? "The import did not complete.");
    const data = objectWithLists<OpeningDocumentBulkResult>(res.data, "rows", "reconciliation");
    if (!data) throw new Error("The server's answer to the import could not be read.");
    // What the CA reads once the dialog is closed: the party-by-party sentences
    // below are this client's reconciliation after the write, reloaded.
    setMsg({ type: "ok", text: [importSummarySentence(data, rupees), ...arrayOrEmpty<string>(data.old_books_said)].join(" ") });
    await load();
    return importOutcomeFrom(data);
  }

  async function handleRemove(id: string, no: string) {
    const ok = await confirmDialog({
      title: `Remove ${no}?`,
      message: "The opening balance on the party record does not change — this "
             + "removes only the breakup, so the amount stops ageing against "
             + "this document.",
      confirmLabel: "Remove",
      danger: true,
    });
    if (!ok) return;
    setBusyId(id);
    setMsg(null);
    try {
      const res = await api.openingDocuments.remove(id, clientId, kind);
      if (!res.success) throw new Error(res.error ?? "Couldn't remove the document.");
      await load();
    } catch (e) {
      setMsg({ type: "err", text: e instanceof Error ? e.message : "Couldn't remove the document." });
    } finally {
      setBusyId(null);
    }
  }

  const unreconciled = (listing?.reconciliation ?? []).filter((r) => !r.agrees);

  const list = useList(listing?.documents ?? [], {
    number: (d) => d.document_no,
    party: (d) => d.party_name,
    date: (d) => d.document_date,
    due: (d) => d.due_date,
    outstanding: (d) => d.outstanding_paise,
  });
  return (
    <div className="space-y-4">
      <div className="flex items-start justify-between gap-4 flex-wrap">
        <div>
          <h2 className="text-sm font-semibold text-ps-ink">Opening balances, bill by bill</h2>
          <p className="text-2xs text-ps-label mt-1 max-w-2xl">
            The opening balance on each customer and vendor is what the ledger
            carries. Ageing is per document, so record the invoices and bills
            still open at the opening date here — with the numbers and dates the
            other system used. Nothing is posted: this is the breakup of a
            balance the ledger already has.
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          {canImportTb && (
            <button type="button" onClick={() => setShowTb((v) => !v)} aria-expanded={showTb}
              className="px-3 py-1.5 text-xs border border-ps-border text-ps-body rounded-lg hover:bg-ps-bg flex items-center gap-1.5">
              <Upload size={13} /> {showTb ? "Close the trial balance import" : "Import a trial balance"}
            </button>
          )}
          <button onClick={() => setShowImport(true)} disabled={busy}
            className="px-3 py-1.5 text-xs border border-ps-border text-ps-body rounded-lg hover:bg-ps-bg disabled:opacity-50 flex items-center gap-1.5">
            <Upload size={13} /> Import from CSV / Excel
          </button>
          <button onClick={openForm} disabled={busy}
            className="px-3 py-1.5 text-xs bg-gold text-brand-dark rounded-lg hover:bg-gold-hover disabled:opacity-50 flex items-center gap-1.5">
            <Plus size={13} /> Add a document
          </button>
        </div>
      </div>

      {showTb && canImportTb && (
        <div className="rounded-lg border border-ps-border bg-white p-4">
          <TrialBalanceImport clientId={clientId} />
        </div>
      )}

      <div className="inline-flex rounded-lg bg-ps-muted p-0.5">
        {(["receivable", "payable"] as Kind[]).map((k) => (
          <button key={k} onClick={() => setKind(k)}
            className={`px-3 py-1.5 text-xs rounded-md transition-colors ${
              kind === k ? "bg-white text-ps-ink shadow-sm" : "text-ps-label hover:text-ps-body"}`}>
            {kinds?.kinds?.find((x) => x.value === k)?.label
              ?? (k === "receivable" ? "Receivable" : "Payable")}
          </button>
        ))}
      </div>

      {msg && !showForm && (
        <div className={`rounded-lg px-3 py-2 text-xs ${msg.type === "ok"
          ? "bg-state-ready-surface border border-state-ready-border text-state-ready"
          : "bg-state-problem-surface border border-state-problem-border text-state-problem"}`}>
          {msg.text}
        </div>
      )}

      {loadFailed && (
        <div className="bg-state-attention-surface border border-state-attention-border rounded-lg px-3 py-2 text-xs text-state-attention flex gap-2">
          <AlertTriangle size={13} className="shrink-0 mt-0.5" />
          <span>The opening documents could not be read, so nothing below is the whole of them. Reload before adding one.</span>
        </div>
      )}

      {listing && listing.old_books_until && (
        <p className="text-xs text-ps-body">
          The bills below stand where the vouchers of the old books leave them on {formatDate(listing.old_books_until)}: what they paid is off the list, and
          what they raised and is still unpaid is on it.
        </p>
      )}
      {listing && (
        <div className={`grid gap-3 ${listing.old_books_until ? "sm:grid-cols-2 lg:grid-cols-4" : "sm:grid-cols-3"}`}>
          {([
            ["Opening balance on the party records", listing.opening_balance_paise],
            ...(listing.old_books_until ? [["Moved by the old books' vouchers since", listing.moved_paise ?? 0]] : []),
            ["Documents recorded here", listing.documents_carried_paise ?? listing.documents_paise],
            ["Not broken up", listing.not_broken_up_paise ?? listing.opening_balance_paise - listing.documents_paise],
          ] as [string, number][]).map(([label, value]) => (
            <div key={label as string} className="border border-ps-border rounded-lg px-3 py-2">
              <p className="text-3xs text-ps-hint leading-tight">{label}</p>
              <p className="text-sm font-semibold text-ps-ink tabular-nums mt-0.5">
                {rupees(value as number)}
              </p>
            </div>
          ))}
        </div>
      )}

      {/* OPENED TWICE. The trial-balance import and the party masters post into
          separate journal families that never reconcile against each other, so
          a bank balance entered on the master AND carried on an imported trial
          balance is posted twice and the balance sheet is out by exactly it.
          Which of the two is the mistake is the CA's answer, so the panel shows
          both figures and offers no difference. */}
      {doubles.length > 0 && (
        <div className="bg-state-problem-surface border border-state-problem-border rounded-lg px-3 py-2 text-xs text-state-problem space-y-1">
          <p className="font-semibold flex items-center gap-1.5">
            <AlertTriangle size={12} /> {doubles.length}{" "}
            {doubles.length === 1 ? "account was" : "accounts were"} opened twice
          </p>
          {doubles.map((d) => <p key={d.account_id}>{d.sentence}</p>)}
          <p className="text-3xs text-state-problem/80 pt-0.5">
            Reverse whichever opening you did not mean. Nothing here is undone
            automatically — both postings are real journal entries.
          </p>
        </div>
      )}

      {/* THE DIFFERENCE, PARTY BY PARTY. The server's own sentence, verbatim:
          an ageing schedule that does not foot to its own control account is
          exactly the disclosure a reader would rely on. */}
      {unreconciled.length > 0 && (
        <div className="bg-state-attention-surface border border-state-attention-border rounded-lg px-3 py-2 text-xs text-state-attention space-y-1">
          <p className="font-semibold flex items-center gap-1.5">
            <Info size={12} /> {unreconciled.length} {unreconciled.length === 1 ? "party does" : "parties do"} not add up
          </p>
          {unreconciled.map((r) => <p key={r.party_id}>{r.sentence}</p>)}
        </div>
      )}
      {listing && unreconciled.length > 0 === false && listing.documents.length > 0 && (
        <div className="bg-state-ready-surface border border-state-ready-border rounded-lg px-3 py-2 text-xs text-state-ready flex gap-2">
          <Check size={13} className="shrink-0 mt-0.5" />
          <span>Every party&apos;s documents add up to {listing.old_books_until ? "what it owed or was owed then" : "its opening balance"}, so the ageing schedule foots to the control account.</span>
        </div>
      )}

      {loading ? (
        <LoadingRegion label="Loading the opening documents"><SkeletonText lines={4} /></LoadingRegion>
      ) : !listing || (listing.documents ?? []).length === 0 ? (
        <EmptyState
          className="py-8"
          title="No opening documents recorded"
          description="Until they are, the opening balance appears in the ledger and in no ageing bucket. Add each invoice or bill still open at the start, or import them from a file."
          action={
            <EmptyStateActions>
              <EmptyStateAction requires={["accounting", "write"]} icon={<Plus size={14} />} label="Add a document" onClick={openForm} disabled={busy} />
              <EmptyStateAction requires={["accounting", "write"]} icon={<Upload size={14} />} label="Import from CSV / Excel" variant="secondary" onClick={() => setShowImport(true)} disabled={busy} />
            </EmptyStateActions>
          }
        />
      ) : (
        <>
          <ListSearch list={list} label="Search the opening documents" />
          <div className="overflow-x-auto">
            <table className="w-full text-xs">
              <thead>
                <tr className="border-b border-ps-border text-ps-label text-left bg-ps-bg">
                  <SortTh list={list} by="number" className="py-2 font-semibold">{numberLabel}</SortTh>
                  <SortTh list={list} by="party" className="py-2 font-semibold">{partyLabel}</SortTh>
                  <SortTh list={list} by="date" className="py-2 font-semibold">Date</SortTh>
                  <SortTh list={list} by="due" className="py-2 font-semibold">Due</SortTh>
                  <SortTh list={list} by="outstanding" className="py-2 font-semibold text-right">Outstanding</SortTh>
                  <th className="py-2 font-semibold" />
                </tr>
              </thead>
              <tbody className="divide-y divide-ps-border">
                {list.rows.map((d) => (
                  <tr key={d.id}>
                    <td className="py-2 font-mono text-ps-ink">{d.document_no}</td>
                    <td className="py-2 text-ps-body">{d.party_name ?? "—"}</td>
                    <td className="py-2 text-ps-label">{formatDate(d.document_date)}</td>
                    <td className="py-2 text-ps-label">{formatDate(d.due_date)}</td>
                    <td className="py-2 text-right tabular-nums">{rupees(d.outstanding_paise)}</td>
                    <td className="py-2 text-right">
                      <Button variant="plain" size="none" onClick={() => handleRemove(d.id, d.document_no)} disabled={busy}
                        className="px-2 py-1 text-2xs text-ps-hint hover:text-state-problem disabled:opacity-40">
                        Remove
                      </Button>
                    </td>
                  </tr>
                ))}

                <NoMatchRow list={list} span={6} />
              </tbody>
            </table>
          </div>
        </>
      )}

      {showImport && (
        <CsvImportModal
          title={`Import opening ${kind === "receivable" ? "invoices" : "bills"}`}
          columns={openingDocumentColumns(kind)}
          templateFilename={`opening-${kind === "receivable" ? "invoices" : "bills"}-template.csv`}
          onCheck={checkBulkImport}
          onImport={handleBulkImport}
          onClose={() => setShowImport(false)}
          skippedHeading="Already recorded — skipped, so uploading the same file again adds nothing:"
        />
      )}

      {kinds?.section_194_aggregate && kind === "payable" && (
        <p className="text-3xs text-ps-hint leading-tight max-w-2xl">
          {kinds.section_194_aggregate}
        </p>
      )}

      {showForm && (
        // The shared side sheet (POST-A-130): named, modal, Tab kept inside, focus given back. Its close (Escape, a click beside it, its ×)
        // is held while the document is being recorded.
        <Drawer open title={<span className="font-sans">Add an opening {kind === "receivable" ? "invoice" : "bill"}</span>}
          ariaLabel={`Add an opening ${kind === "receivable" ? "invoice" : "bill"}`}
          onClose={() => { if (!saving) closeForm(); }}>
          <div className="flex min-h-[calc(100%-3rem)] flex-col">
            <div className="flex-1 px-5 py-4 space-y-4">
              <label className="text-xs block">
                <span className="block text-ps-body font-medium mb-1">{partyLabel} *</span>
                <select value={form.party_id}
                  onChange={(e) => setForm((f) => ({ ...f, party_id: e.target.value }))}
                  className="w-full px-2.5 py-1.5 border border-ps-border rounded-lg">
                  <option value="">Select…</option>
                  {parties.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}
                </select>
              </label>

              <label className="text-xs block">
                <span className="block text-ps-body font-medium mb-1">{numberLabel} *</span>
                <input value={form.document_no}
                  onChange={(e) => setForm((f) => ({ ...f, document_no: e.target.value }))}
                  className="w-full px-2.5 py-1.5 border border-ps-border rounded-lg font-mono" />
                <span className="block text-3xs text-ps-hint mt-1 leading-tight">
                  The number the other system issued. It is not part of this
                  client&apos;s own series and no gap is reported against it.
                </span>
              </label>

              <div className="grid grid-cols-2 gap-3 max-sm:grid-cols-1">
                <label className="text-xs block">
                  <span className="block text-ps-body font-medium mb-1">Document date *</span>
                  <DateInput id="opening-doc-date" value={form.document_date}
                    onChange={(iso) => setForm((f) => ({ ...f, document_date: iso }))}
                    onStateChange={dates.watch("document_date", "Document date")}
                    className="w-full px-2.5 py-1.5 border border-ps-border rounded-lg" />
                </label>
                <label className="text-xs block">
                  <span className="block text-ps-body font-medium mb-1">Due date</span>
                  <DateInput id="opening-doc-due" value={form.due_date}
                    onChange={(iso) => setForm((f) => ({ ...f, due_date: iso }))}
                    onStateChange={dates.watch("due_date", "Due date")}
                    anchor={form.due_date || form.document_date} notBefore={form.document_date}
                    className="w-full px-2.5 py-1.5 border border-ps-border rounded-lg" />
                </label>
              </div>

              <label className="text-xs block">
                <span className="block text-ps-body font-medium mb-1">Still outstanding *</span>
                <input value={form.amount} inputMode="decimal"
                  onChange={(e) => setForm((f) => ({ ...f, amount: e.target.value }))}
                  placeholder="0.00"
                  className="w-full px-2.5 py-1.5 border border-ps-border rounded-lg text-right tabular-nums" />
                <span className="block text-3xs text-ps-hint mt-1 leading-tight">
                  What is still open at the opening date, not the document&apos;s
                  original value. A document already settled by then is not part
                  of the opening balance.
                </span>
              </label>
            </div>

            {msg?.type === "err" && (
              <p role="alert" className="mx-5 mb-3 rounded-lg px-3 py-2 text-xs bg-state-problem-surface border border-state-problem-border text-state-problem">{msg.text}</p>
            )}
            <div className="sticky bottom-0 bg-white px-5 py-3 border-t border-ps-border flex items-center justify-between">
              <p className="text-3xs text-ps-hint max-w-[14rem] leading-tight">
                No journal is posted. The tax on this document was declared where
                it was issued.
              </p>
              <div className="flex gap-2">
                <button disabled={saving} onClick={closeForm}
                  className="px-3 py-1.5 text-xs border border-ps-border rounded-lg hover:bg-ps-bg disabled:opacity-50">
                  Cancel
                </button>
                <Button variant="plain" size="none" onClick={handleSave} disabled={saving}
                  className="px-3 py-1.5 text-xs bg-gold text-brand-dark rounded-lg hover:bg-gold-hover disabled:opacity-50">
                  {saving ? "Saving…" : "Record"}
                </Button>
              </div>
            </div>
          </div>
        </Drawer>
      )}
    </div>
  );
}

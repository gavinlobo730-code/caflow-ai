"use client";

/**
 * SalesCreditNoteViewDrawer — read-only detail view + status-gated action
 * bar for a Sales Credit Note, mirroring SalesDebitNoteViewDrawer's shape.
 * No Cancel/reversal action here (deliberately absent platform-wide for
 * notes — CGST Act §34: correct with a fresh note, not a reversal) and no
 * attachment section (the Sales Invoice baseline has none either).
 */
import { useState, useEffect, useCallback } from "react";
import { Pencil, Trash2, CheckCircle, BookOpen, Clock, ChevronDown, ChevronUp, AlertCircle, Copy } from "lucide-react";
import { Drawer } from "@/components/ui/drawer";
import { RecordPapers } from "@/components/documents/RecordPapers";
import { PaperPdfButton } from "@/components/documents/PaperPdfButton";
import { LineCentreName, useCentresOf } from "@/components/journal/LineCostCentre";
import { OwnCurrencyFigures, asBilled } from "@/components/documents/OwnCurrency";
import { NoteInTheBooks } from "@/components/documents/NoteInTheBooks";
import { api } from "@/lib/api";
import { Button } from "@/components/ui/button";
import { apiGet, getAuthToken, fmt } from "@/lib/invoices/shared";
import { formatDateTime } from "@/lib/services/formatting";
import type { SalesCreditNoteDetail } from "@/components/sales/SalesCreditNoteEditor";
import { goodsReturnedWords } from "@/lib/inventory/goodsReturned";
import { Skeleton, TableSkeleton, TimelineSkeleton, LoadingRegion, SkeletonText } from "@/components/ui/skeleton";
import { arrayOrEmpty, objectOrNull, objectWithLists } from "@/lib/api/shape";
import {
  ACTIVITY_NOT_YET_ASKED, activityItems, activityStatusOf, documentActivityUrl, emptyActivityLine, readDocumentActivity,
  type ActivityItem, type ActivityStatus,
} from "@/lib/documents/activity";
import { ActivityNote } from "@/components/documents/ActivityNote";
import { NoteIrn } from "@/components/gst/IrnRecordSection";
import { statusWords } from "@/lib/text/statusWords";
import type { Data } from "@/lib/api/contract";
import { formatDate } from "@/lib/dates/format";

const CN_STATUS_BADGE: Record<string, string> = {
  draft: "bg-ps-muted text-ps-label",
  issued: "bg-state-working-surface text-state-working",
  // A cancelled note is a settled fact, not a failure: `done`, the way a cancelled
  // invoice and a cancelled bill are drawn. It was red-600 on red-100, which read as
  // an error and was under 4.5:1 at this size.
  cancelled: "bg-state-done-surface text-state-done",
};


function DetailRow({ label, value, mono }: { label: string; value: string; mono?: boolean }) {
  return (
    <div className="flex items-start justify-between gap-3">
      <span className="text-xs text-ps-hint flex-shrink-0">{label}</span>
      <span className={`text-xs min-w-0 text-ps-body text-right ${mono ? "font-mono break-all" : "break-words"}`}>{value}</span>
    </div>
  );
}

/** One action in a drawer's action bar. It is a `<Button>` and not a raw `<button>` because EVERY caller hands it a
 *  write that posts something (Issue and Receive post a journal, Delete removes a draft), and the repeat-click
 *  guard lives in Button: a raw button here let two clicks in one tick send two requests. `onClick` is typed
 *  `() => unknown` so that the caller's promise reaches the guard. */
function Action({ children, onClick, icon, primary, danger }: {
  children: React.ReactNode; onClick: () => unknown; icon: React.ReactNode; primary?: boolean; danger?: boolean;
}) {
  const cls = primary ? "bg-gold text-brand-dark hover:bg-gold-hover border-gold"
    : danger ? "border-ps-border text-state-problem hover:bg-state-problem-hover"
    : "border-ps-border text-ps-label hover:bg-ps-bg";
  return (
    <Button variant="plain" size="none" icon={icon} onClick={onClick}
      className={`text-xs px-3 py-1.5 rounded-lg border flex items-center gap-1 disabled:opacity-60 ${cls}`}>
      {children}
    </Button>
  );
}

export function SalesCreditNoteViewDrawer({
  cnId, clientId, customerName, onClose, onEdit, onIssue, onDelete, onDuplicate,
}: {
  cnId: string;
  clientId: string;
  /** Resolved by the caller from its own customers list. */
  customerName: string;
  onClose: () => void;
  onEdit: (cnId: string) => void;
  /** "Issue" — the caller POSTs /credit-notes/{id}/issue and reloads its list. */
  onIssue: (cn: SalesCreditNoteDetail) => unknown;
  onDelete: (cn: SalesCreditNoteDetail) => void;
  /** "Duplicate" — hands the full loaded note to the caller, which stashes it
   * via lib/sales/salesCreditNoteDuplicateSeed and opens the New Credit Note route. */
  onDuplicate: (cn: SalesCreditNoteDetail) => void;
}) {
  const [cn, setCn] = useState<SalesCreditNoteDetail | null>(null);
  const centres = useCentresOf(clientId, cn?.lines);
  const [activity, setActivity] = useState<ActivityItem[]>([]);
  const [activityStatus, setActivityStatus] = useState<ActivityStatus>(ACTIVITY_NOT_YET_ASKED);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(false);

  const [showJournal, setShowJournal] = useState(false);
  const [journal, setJournal] = useState<Data<"GET /api/accounting/journal/{entry_id}"> | null>(null);
  const [journalLoading, setJournalLoading] = useState(false);

  const load = useCallback(async () => {
    setLoading(true);
    setError(false);
    try {
      const token = await getAuthToken();
      const [d, tl] = await Promise.all([
        apiGet(`/api/credit-notes/${cnId}`, token),
        apiGet(documentActivityUrl(clientId, "credit_note", cnId), token),
      ]);
      if (!d.success || !d.data) { setError(true); return; }
      // The payload is not its fields until something checks: `objectOrNull`
      // answers whether `data` is the right KIND of thing, and the nested list
      // is narrowed HERE, once, rather than at each of its reads — `{}` passes
      // straight through `objectOrNull`, so `cn.lines.map(...)` would still throw.
      const parsed = objectOrNull<SalesCreditNoteDetail>(d.data);
      setCn(parsed ? { ...parsed, lines: arrayOrEmpty<SalesCreditNoteDetail["lines"][number]>(parsed.lines) } : null);
      // The server narrowed the read to this document (entity_type + entity_id) and said whether older entries exist;
      // a read that failed is said so and is never drawn as an empty history.
      const act = readDocumentActivity(tl, "credit_note", cnId);
      setActivity(act ? activityItems(act.rows) : []);
      setActivityStatus(activityStatusOf(act));
    } catch {
      setError(true);
    } finally {
      setLoading(false);
    }
  }, [cnId, clientId]);

  useEffect(() => { load(); }, [load]);

  async function openJournal() {
    const next = !showJournal;
    setShowJournal(next);
    if (next && !journal && cn?.journal_entry_id) {
      setJournalLoading(true);
      try {
        const token = await getAuthToken();
        // The document's own journal_entry_id, straight to the real, DB-backed
        // single-entry endpoint (GET /api/accounting/journal/{id}) — not a
        // date-windowed LIST search. GET /api/accounting/journal (the list
        // route) reads MOCK_JOURNAL_ENTRIES only, in every deployment, so it
        // always came back with zero rows here (apex-sales-purchases-01).
        const r = await apiGet<Data<"GET /api/accounting/journal/{entry_id}">>(`/api/accounting/journal/${cn.journal_entry_id}`, token);
        // `{}` is truthy, so a bare `r.data as JournalEntry` would pass an
        // `if (!journal)` guard straight through and then throw on
        // `journal.lines.map(...)` — objectWithLists both kind-checks `data`
        // and guarantees `lines` is a real array either way.
        setJournal(r.success ? objectWithLists(r.data, "lines") : null);
      } catch {
        // Best-effort — the drill-through just stays empty.
      } finally {
        setJournalLoading(false);
      }
    }
  }

  const isDraft = cn?.status === "draft";
  const posted = !!cn?.journal_entry_id;
  const isInterstate = !!cn?.is_interstate;

  return (
    <Drawer open onClose={onClose} title={cn ? (cn.credit_note_no || "Credit Note") : "Credit Note"} widthClass="sm:max-w-lg">
      {loading ? (
        <LoadingRegion label="Loading the credit note" className="p-5 space-y-5">
          <div className="flex items-start justify-between gap-2">
            <div className="space-y-2">
              <Skeleton className="h-4 w-32" />
              <Skeleton className="h-2.5 w-24" />
            </div>
            <div className="space-y-2">
              <Skeleton className="h-4 w-20" />
              <Skeleton className="h-2.5 w-24" />
            </div>
          </div>
          <TableSkeleton cols={6} rows={3} bare className="rounded-lg border border-ps-border" />
          <TimelineSkeleton rows={3} />
        </LoadingRegion>
      ) : error || !cn ? (
        <div className="p-8 text-center">
          <AlertCircle size={28} className="mx-auto mb-3 text-state-problem" />
          <p className="text-sm font-semibold text-ps-body">Couldn&apos;t load this credit note</p>
          <button onClick={load} className="mt-3 text-xs px-3 py-1.5 border border-ps-border rounded-lg hover:bg-ps-bg">Retry</button>
        </div>
      ) : (
        <div className="p-5 space-y-5">
          {/* ── Header ──────────────────────────────────────────────────── */}
          <section className="space-y-2.5">
            <div className="flex items-start justify-between gap-2">
              <div className="min-w-0">
                <p className="text-sm font-semibold text-ps-ink truncate">{customerName || "—"}</p>
                <p className="text-3xs text-ps-hint">{isInterstate ? "Inter-state · IGST" : "Intra-state · CGST+SGST"}</p>
              </div>
              <div className="text-right flex-shrink-0">
                <p className="text-base font-semibold text-ps-ink font-mono">{fmt(cn.total_paise ?? 0)}</p>
                <p className="text-3xs text-ps-hint">Credit note total</p>
              </div>
            </div>

            <div className="flex flex-wrap items-center gap-1.5">
              <span className={`px-2 py-0.5 rounded-full text-3xs font-medium ${CN_STATUS_BADGE[cn.status] ?? "bg-ps-muted text-ps-label"}`}>
                {statusWords(cn.status)}
              </span>
            </div>

            <div className="grid grid-cols-2 gap-x-4 gap-y-1.5 pt-1">
              <DetailRow label="CN date" value={formatDate(cn.credit_note_date)} />
              <DetailRow label="Against invoice" value={cn.sales_invoice_id ? cn.document_no || "Yes" : "None"} />
              <DetailRow label="Reason" value={cn.reason ?? "—"} />
              {cn.goods_returned != null && <DetailRow label="Goods returned" value={goodsReturnedWords(cn.goods_returned)} />}
              <DetailRow label="Notes" value={cn.notes ?? "—"} />
            </div>

            {/* CGST §34(2), measured against the ORIGINAL SUPPLY's financial
                year — the server derives it on every read, so it keeps saying
                so long after the toast that first said it has gone. Amber, not
                red: the note is a lawful commercial credit; what it cannot do
                is reduce output tax. */}
            {cn.section_34_2_warning && (
              <p className="mt-2 rounded-lg border border-state-attention-border bg-state-attention-surface px-2.5 py-2 text-2xs leading-relaxed text-state-attention">
                {cn.section_34_2_warning}
              </p>
            )}
          </section>

          <NoteInTheBooks kind="credit_note" note={cn} onApplied={load} />

          {/* ── Action bar (status-gated) ───────────────────────────────── */}
          <div className="flex flex-wrap gap-2 pt-1">
            <Action onClick={() => onEdit(cn.id)} icon={<Pencil size={12} />}>Edit</Action>
            {isDraft && <Action primary onClick={() => onIssue(cn)} icon={<CheckCircle size={12} />}>Issue</Action>}
            <Action onClick={() => onDuplicate(cn)} icon={<Copy size={12} />}>Duplicate</Action>
            {!isDraft && <PaperPdfButton save={() => api.notePdf.credit(cn.id)} />}
            {isDraft && <Action danger onClick={() => onDelete(cn)} icon={<Trash2 size={12} />}>Delete</Action>}
          </div>

          {/* ── Line items ──────────────────────────────────────────────── */}
          <section>
            <h4 className="text-xs font-semibold text-ps-body mb-2">Line items</h4>
            <div className="overflow-x-auto border border-ps-border rounded-lg">
              <table className="w-full text-2xs">
                <thead>
                  <tr className="text-ps-label border-b border-ps-border bg-ps-bg">
                    <th className="px-2 py-1.5 text-left font-semibold">Description</th>
                    <th className="px-2 py-1.5 text-left font-semibold">HSN/SAC</th>
                    <th className="px-2 py-1.5 text-right font-semibold">Qty</th>
                    <th className="px-2 py-1.5 text-left font-semibold">Unit</th>
                    <th className="px-2 py-1.5 text-right font-semibold">Rate</th>
                    <th className="px-2 py-1.5 text-right font-semibold">GST%</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-ps-border">
                  {cn.lines.map((l, i) => (
                    <tr key={l.id ?? i}>
                      <td className="px-2 py-1.5 text-ps-body">{l.description}<LineCentreName centres={centres} id={l.cost_centre_id} /></td>
                      <td className="px-2 py-1.5 font-mono text-ps-label">{l.hsn_sac || "—"}</td>
                      <td className="px-2 py-1.5 text-right text-ps-body">{l.charge_kind ? "—" : l.quantity}</td>
                      <td className="px-2 py-1.5 text-ps-label">{l.unit || "—"}</td>
                      <td className="px-2 py-1.5 text-right font-mono text-ps-body">{asBilled(cn, l.rate_paise)}</td>
                      <td className="px-2 py-1.5 text-right text-ps-body">{l.gst_rate_bps / 100}%</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </section>

          <OwnCurrencyFigures d={cn} what="The note" />

          {/* ── GST breakdown ───────────────────────────────────────────── */}
          <section className="space-y-1.5">
            <h4 className="text-xs font-semibold text-ps-body">GST</h4>
            <DetailRow label="Taxable value" value={fmt(cn.taxable_amount_paise ?? 0)} />
            {isInterstate ? (
              <DetailRow label="IGST" value={fmt(cn.igst_paise ?? 0)} />
            ) : (
              <>
                <DetailRow label="CGST" value={fmt(cn.cgst_paise ?? 0)} />
                <DetailRow label="SGST" value={fmt(cn.sgst_paise ?? 0)} />
              </>
            )}
            {/* Its own row, never folded into the GST heads (Compensation Act s.11(2) proviso; migration 615). */}
            {Number(cn.cess_paise ?? 0) > 0 && <DetailRow label="Compensation cess" value={fmt(Number(cn.cess_paise))} />}
          </section>

          {/* ── The note's own IRN record (POST-A-067) ─────────────────────── */}
          {cn.status === "issued" && cn.credit_note_no && (
            <NoteIrn clientId={clientId} kind="credit_note" note={{ id: cn.id, number: cn.credit_note_no, date: cn.credit_note_date }} />
          )}

          {/* ── Accounting / View Journal drill-through ─────────────────── */}
          <section className="space-y-2">
            <div className="flex items-center justify-between">
              <h4 className="text-xs font-semibold text-ps-body">Accounting</h4>
              {posted && (
                <button onClick={openJournal} className="text-2xs text-link hover:underline flex items-center gap-1">
                  <BookOpen size={11} /> View Journal {showJournal ? <ChevronUp size={11} /> : <ChevronDown size={11} />}
                </button>
              )}
            </div>
            <DetailRow label="Posting status" value={posted ? "Posted" : "Not posted"} />
            <DetailRow label="Journal entry" value={cn.journal_entry_id ?? "—"} mono />
            {showJournal && (
              <div className="border border-ps-border rounded-lg p-2 bg-ps-bg">
                {journalLoading ? (
                  <LoadingRegion label="Loading the journal"><SkeletonText lines={2} className="py-2" /></LoadingRegion>
                ) : journal?.lines?.length ? (
                  <div className="ps-table-scroll">
                    <table className="w-full text-2xs">
                      <thead><tr className="text-ps-label bg-ps-bg"><th className="text-left font-semibold py-1">Account</th><th className="text-right font-semibold">Debit</th><th className="text-right font-semibold">Credit</th></tr></thead>
                      <tbody>
                        {journal.lines.map((jl, i) => (
                          <tr key={i} className="border-t border-ps-border">
                            <td className="py-1 text-ps-body">{jl.account_name ?? jl.account_id ?? "—"}</td>
                            <td className="py-1 text-right font-mono">{jl.debit_paise ? fmt(jl.debit_paise) : ""}</td>
                            <td className="py-1 text-right font-mono">{jl.credit_paise ? fmt(jl.credit_paise) : ""}</td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                ) : (
                  <p className="text-2xs text-ps-hint py-1">Journal {cn.journal_entry_id} — line detail unavailable here.</p>
                )}
              </div>
            )}
          </section>

          {/* ── Papers kept with the note (POST-A-736) ─────────────────── */}
          <section className="space-y-2">
            <RecordPapers kind="credit-note" recordId={cn.id} />
          </section>

          {/* ── Activity timeline ───────────────────────────────────────── */}
          <section className="space-y-2">
            <h4 className="text-xs font-semibold text-ps-body flex items-center gap-1"><Clock size={11} /> Activity</h4>
            {activity.length === 0 ? (
              <p className="text-xs text-ps-hint">{emptyActivityLine(activityStatus)}</p>
            ) : (
              <ol className="space-y-2 border-l border-ps-border pl-3">
                {activity.map((a, i) => (
                  <li key={i} className="relative">
                    <span className="absolute -left-[15px] top-1 h-1.5 w-1.5 rounded-full bg-ps-border-strong" />
                    <p className="text-2xs text-ps-body">{a.title}</p>
                    {a.detail && <p className="text-3xs text-ps-hint">{a.detail}</p>}
                    <p className="text-3xs text-ps-hint">{formatDateTime(a.at)}</p>
                  </li>
                ))}
              </ol>
            )}
            <ActivityNote status={activityStatus} />
          </section>
        </div>
      )}
    </Drawer>
  );
}

"use client";

/**
 * DebitNoteViewDrawer — read-only detail view + status-gated action bar for
 * a Purchase Debit Note, mirroring PurchaseBillViewDrawer's shape. No
 * Cancel/reversal action here (deliberately absent platform-wide for notes —
 * CGST Act §34: correct with a fresh note, not a reversal) and no Record
 * Payment (a debit note isn't itself something you pay).
 */
import { useState, useEffect, useCallback } from "react";
import { Pencil, Trash2, CheckCircle, Paperclip, BookOpen, Clock, Loader2, ChevronDown, ChevronUp, AlertCircle, Copy } from "lucide-react";
import { Drawer } from "@/components/ui/drawer";
import { Button } from "@/components/ui/button";
import { apiGet, getAuthToken, fmt } from "@/lib/invoices/shared";
import { formatDateTime } from "@/lib/services/formatting";
import type { DebitNoteDetail } from "@/components/purchases/DebitNoteEditor";
import { goodsReturnedWords } from "@/lib/inventory/goodsReturned";
import { Skeleton, TableSkeleton, TimelineSkeleton, LoadingRegion, SkeletonText } from "@/components/ui/skeleton";
import { LineCentreName, useCentresOf } from "@/components/journal/LineCostCentre";
import { OwnCurrencyFigures, asBilled } from "@/components/documents/OwnCurrency";
import { NoteInTheBooks } from "@/components/documents/NoteInTheBooks";
import { arrayOrEmpty, objectOrNull, objectWithLists } from "@/lib/api/shape";
import {
  ACTIVITY_NOT_YET_ASKED, activityItems, activityStatusOf, documentActivityUrl, emptyActivityLine, readDocumentActivity,
  type ActivityItem, type ActivityStatus,
} from "@/lib/documents/activity";
import { ActivityNote } from "@/components/documents/ActivityNote";
import { statusWords } from "@/lib/text/statusWords";
import type { Data } from "@/lib/api/contract";
import { formatDate } from "@/lib/dates/format";

const DN_STATUS_BADGE: Record<string, string> = {
  draft: "bg-ps-muted text-ps-label",
  issued: "bg-state-working-surface text-state-working",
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

export function DebitNoteViewDrawer({
  dnId, clientId, vendorName, onClose, onEdit, onIssue, onDelete, onDuplicate,
}: {
  dnId: string;
  clientId: string;
  /** Resolved by the caller from its own vendors list. */
  vendorName: string;
  onClose: () => void;
  onEdit: (dnId: string) => void;
  /** "Issue" — the caller POSTs /debit-notes/{id}/issue and reloads its list. */
  onIssue: (dn: DebitNoteDetail) => unknown;
  onDelete: (dn: DebitNoteDetail) => void;
  /** "Duplicate" — hands the full loaded note to the caller, which stashes it
   * via lib/purchases/debitNoteDuplicateSeed and opens the New Debit Note route. */
  onDuplicate: (dn: DebitNoteDetail) => void;
}) {
  const [dn, setDn] = useState<DebitNoteDetail | null>(null);
  const centres = useCentresOf(clientId, dn?.lines);
  const [activity, setActivity] = useState<ActivityItem[]>([]);
  const [activityStatus, setActivityStatus] = useState<ActivityStatus>(ACTIVITY_NOT_YET_ASKED);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(false);

  const [showJournal, setShowJournal] = useState(false);
  const [journal, setJournal] = useState<Data<"GET /api/accounting/journal/{entry_id}"> | null>(null);
  const [journalLoading, setJournalLoading] = useState(false);
  const [attachmentLoading, setAttachmentLoading] = useState(false);

  const load = useCallback(async () => {
    setLoading(true);
    setError(false);
    try {
      const token = await getAuthToken();
      const [d, tl] = await Promise.all([
        apiGet(`/api/debit-notes/${dnId}`, token),
        apiGet(documentActivityUrl(clientId, "debit_note", dnId), token),
      ]);
      if (!d.success || !d.data) { setError(true); return; }
      // The payload is not its fields until something checks: `objectOrNull`
      // answers whether `data` is the right KIND of thing, and the nested list
      // is narrowed HERE, once, rather than at each of its reads — `{}` passes
      // straight through `objectOrNull`, so `dn.lines.map(...)` would still throw.
      const parsed = objectOrNull<DebitNoteDetail>(d.data);
      setDn(parsed ? { ...parsed, lines: arrayOrEmpty<DebitNoteDetail["lines"][number]>(parsed.lines) } : null);
      // The server narrowed the read to this document (entity_type + entity_id) and said whether older entries exist;
      // a read that failed is said so and is never drawn as an empty history.
      const act = readDocumentActivity(tl, "debit_note", dnId);
      setActivity(act ? activityItems(act.rows) : []);
      setActivityStatus(activityStatusOf(act));
    } catch {
      setError(true);
    } finally {
      setLoading(false);
    }
  }, [dnId, clientId]);

  useEffect(() => { load(); }, [load]);

  async function openJournal() {
    const next = !showJournal;
    setShowJournal(next);
    if (next && !journal && dn?.journal_entry_id) {
      setJournalLoading(true);
      try {
        const token = await getAuthToken();
        // The document's own journal_entry_id, straight to the real, DB-backed
        // single-entry endpoint (GET /api/accounting/journal/{id}) — not a
        // date-windowed LIST search. GET /api/accounting/journal (the list
        // route) reads MOCK_JOURNAL_ENTRIES only, in every deployment, so it
        // always came back with zero rows here (apex-sales-purchases-01).
        const r = await apiGet<Data<"GET /api/accounting/journal/{entry_id}">>(`/api/accounting/journal/${dn.journal_entry_id}`, token);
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

  async function handleViewAttachment() {
    if (!dn) return;
    setAttachmentLoading(true);
    try {
      const token = await getAuthToken();
      const r = await apiGet(`/api/debit-notes/${dn.id}/document-url`, token);
      const url = (r.data as { url?: string } | null)?.url;
      if (!r.success || !url) throw new Error(r.error ?? "No attachment available");
      window.open(url, "_blank");
    } catch {
      // Best-effort — no toast plumbing on this drawer; silently no-ops on failure.
    } finally {
      setAttachmentLoading(false);
    }
  }

  const isDraft = dn?.status === "draft";
  const posted = !!dn?.journal_entry_id;
  const isInterstate = !!dn?.is_interstate;

  return (
    <Drawer open onClose={onClose} title={dn ? (dn.debit_note_no || "Debit Note") : "Debit Note"} widthClass="sm:max-w-lg">
      {loading ? (
        <LoadingRegion label="Loading the debit note" className="p-5 space-y-5">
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
      ) : error || !dn ? (
        <div className="p-8 text-center">
          <AlertCircle size={28} className="mx-auto mb-3 text-state-problem" />
          <p className="text-sm font-semibold text-ps-body">Couldn&apos;t load this debit note</p>
          <button onClick={load} className="mt-3 text-xs px-3 py-1.5 border border-ps-border rounded-lg hover:bg-ps-bg">Retry</button>
        </div>
      ) : (
        <div className="p-5 space-y-5">
          {/* ── Header ──────────────────────────────────────────────────── */}
          <section className="space-y-2.5">
            <div className="flex items-start justify-between gap-2">
              <div className="min-w-0">
                <p className="text-sm font-semibold text-ps-ink truncate">{vendorName || "—"}</p>
                <p className="text-3xs text-ps-hint">{isInterstate ? "Inter-state · IGST" : "Intra-state · CGST+SGST"}</p>
              </div>
              <div className="text-right flex-shrink-0">
                <p className="text-base font-semibold text-ps-ink font-mono">{fmt(dn.total_paise ?? 0)}</p>
                <p className="text-3xs text-ps-hint">Debit note total</p>
              </div>
            </div>

            <div className="flex flex-wrap items-center gap-1.5">
              <span className={`px-2 py-0.5 rounded-full text-3xs font-medium ${DN_STATUS_BADGE[dn.status] ?? "bg-ps-muted text-ps-label"}`}>
                {statusWords(dn.status)}
              </span>
              {dn.is_reverse_charge && (
                <>
                  <span className="text-ps-border">·</span>
                  <span className="px-1.5 py-0.5 rounded-full text-3xs font-medium bg-state-attention-surface text-state-attention border border-state-attention-border">RCM</span>
                </>
              )}
              {dn.document_url && (
                <>
                  <span className="text-ps-border">·</span>
                  <span className="inline-flex items-center gap-1 px-1.5 py-0.5 rounded-full text-3xs font-medium bg-ps-bg text-ps-hint border border-ps-border">
                    <Paperclip size={9} /> Attached
                  </span>
                </>
              )}
            </div>

            <div className="grid grid-cols-2 gap-x-4 gap-y-1.5 pt-1">
              <DetailRow label="DN date" value={formatDate(dn.debit_note_date)} />
              <DetailRow label="Against bill" value={dn.purchase_bill_id ? dn.document_no || "Yes" : "None"} />
              <DetailRow label="Reason" value={dn.reason ?? "—"} />
              {dn.goods_returned != null && <DetailRow label="Goods returned" value={goodsReturnedWords(dn.goods_returned)} />}
              <DetailRow label="Notes" value={dn.notes ?? "—"} />
            </div>
          </section>

          <NoteInTheBooks kind="debit_note" note={dn} onApplied={load} />

          {/* ── Action bar (status-gated) ───────────────────────────────── */}
          <div className="flex flex-wrap gap-2 pt-1">
            <Action onClick={() => onEdit(dn.id)} icon={<Pencil size={12} />}>Edit</Action>
            {isDraft && <Action primary onClick={() => onIssue(dn)} icon={<CheckCircle size={12} />}>Issue</Action>}
            <Action onClick={() => onDuplicate(dn)} icon={<Copy size={12} />}>Duplicate</Action>
            {isDraft && <Action danger onClick={() => onDelete(dn)} icon={<Trash2 size={12} />}>Delete</Action>}
            {dn.document_url && (
              <Action onClick={handleViewAttachment} icon={attachmentLoading ? <Loader2 size={12} className="animate-spin" /> : <Paperclip size={12} />}>
                View Attachment
              </Action>
            )}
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
                  {dn.lines.map((l, i) => (
                    <tr key={l.id ?? i}>
                      <td className="px-2 py-1.5 text-ps-body">{l.description}<LineCentreName centres={centres} id={l.cost_centre_id} /></td>
                      <td className="px-2 py-1.5 font-mono text-ps-label">{l.hsn_sac || "—"}</td>
                      <td className="px-2 py-1.5 text-right text-ps-body">{l.quantity}</td>
                      <td className="px-2 py-1.5 text-ps-label">{l.unit || "—"}</td>
                      <td className="px-2 py-1.5 text-right font-mono text-ps-body">{asBilled(dn, l.rate_paise)}</td>
                      <td className="px-2 py-1.5 text-right text-ps-body">{l.gst_rate_bps / 100}%</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </section>

          <OwnCurrencyFigures d={dn} what="The note" />

          {/* ── GST breakdown ───────────────────────────────────────────── */}
          <section className="space-y-1.5">
            <h4 className="text-xs font-semibold text-ps-body">GST</h4>
            <DetailRow label="Taxable value" value={fmt(dn.taxable_amount_paise ?? 0)} />
            {isInterstate ? (
              <DetailRow label="IGST" value={fmt(dn.igst_paise ?? 0)} />
            ) : (
              <>
                <DetailRow label="CGST" value={fmt(dn.cgst_paise ?? 0)} />
                <DetailRow label="SGST" value={fmt(dn.sgst_paise ?? 0)} />
              </>
            )}
            {/* Its own row, never folded into the GST heads (Compensation Act s.11(2) proviso; migration 615). */}
            {Number(dn.cess_paise ?? 0) > 0 && <DetailRow label="Compensation cess" value={fmt(Number(dn.cess_paise))} />}
          </section>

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
            <DetailRow label="Journal entry" value={dn.journal_entry_id ?? "—"} mono />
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
                  <p className="text-2xs text-ps-hint py-1">Journal {dn.journal_entry_id} — line detail unavailable here.</p>
                )}
              </div>
            )}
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

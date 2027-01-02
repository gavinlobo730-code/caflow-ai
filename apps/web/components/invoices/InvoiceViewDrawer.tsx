"use client";

/**
 * InvoiceViewDrawer — the Invoice HUB (Batch 4). Turns the read-only view into the
 * operational hub for an issued invoice by SURFACING existing capabilities (no new
 * backend logic): rich header + three independent status groups (financial /
 * delivery / compliance), a status-gated action bar, an inline journal drill-through,
 * an activity timeline, and Record-Payment / Create-Credit-Note actions that reuse
 * the existing receipts and credit-notes endpoints.
 */
import { PaymentAccountPicker } from "@/components/banking/PaymentAccountPicker";
import { paiseFromRupeeInput } from "@/lib/money/rupeeInput";
import { LineCentreName, useCentresOf } from "@/components/journal/LineCostCentre";
import { isAbroad, OwnCurrencyFigures, asBilled } from "@/components/documents/OwnCurrency";
import { objectWithLists } from "@/lib/api/shape";
import { errorMessage } from "@/lib/api";
import { failureSentence, fetchBounded, plainFailure } from "@/lib/api/failureSentence";
import { useState, useEffect, useCallback } from "react";
import {
  CheckCircle, Download, Pencil, Send, Trash2, Copy, CreditCard, FilePlus2,
  BookOpen, Clock, Loader2, ChevronDown, ChevronUp, AlertCircle, Mail,
} from "lucide-react";
import { Drawer } from "@/components/ui/drawer";
import { Modal as ModalShell } from "@/components/ui/modal";
import { formatDateTime } from "@/lib/services/formatting";
import { diffDaysISO } from "@/lib/sales/dateMath";
import { termLabelForDays } from "@/lib/sales/paymentTerms";
import { InvoiceHubSkeleton } from "@/components/invoices/InvoiceEditorSkeleton";

// Receipt payment modes — must match the receipts.payment_mode CHECK constraint
// (migration 050, widened by 161: bank/cash/cheque/upi/neft/rtgs/online).
const PAYMENT_MODE_OPTIONS = ["bank", "cash", "cheque", "upi", "neft", "rtgs", "online"] as const;
import {
  API, apiGet, apiCall, getAuthToken, fmt, STATUS_BADGE, DELIVERY_STATUS_LABEL,
  type InvoiceDetail, type InvoiceDelivery, type SalesInvoice,
} from "@/lib/invoices/shared";
import {
  availableActions, deliverySummary, complianceSummary, buildActivity,
  type TimelineItem,
} from "@/lib/invoices/hub";
import { CompliancePanel } from "@/components/invoices/CompliancePanel";
import { SavedCessNotice } from "@/components/invoices/CessInForceNotice";
import { RateListNotes } from "@/components/gst/RateListNotes";
import { SavedClassificationNotice, SavedDocumentNotice, SavedOperatorNotice } from "@/components/invoices/ClassificationNotice";
import { INVOICE_RECORDS_WINDOW, recordsReadNote, recordsUrl } from "@/lib/einvoice/invoiceRecords";
import { readWindow } from "@/lib/lists/readWindow";
import { formatDate, todayIstISO } from "@/lib/dates/format";
import { Button } from "@/components/ui/button";
import { GoodsReturnedChoice } from "@/components/inventory/GoodsReturnedChoice";
import type { GoodsReturned } from "@/lib/inventory/goodsReturned";
import { useNamesGoods } from "@/lib/inventory/useNamesGoods";
import { DateInput } from "@/components/ui/date-input";
import { Input, Select, Textarea } from "@/components/ui/field";
import { useDateProblems } from "@/lib/dates/useDateProblems";
import {
  complianceTimelineItems, type EInvoiceRecord, type EWayRecord,
} from "@/lib/invoices/compliance";
import {
  ACTIVITY_NOT_YET_ASKED, activityStatusOf, documentActivityUrl, emptyActivityLine, readDocumentActivity,
  type ActivityStatus,
} from "@/lib/documents/activity";
import { ActivityNote } from "@/components/documents/ActivityNote";
import { LoadingRegion, SkeletonText } from "@/components/ui/skeleton";
import { useSaveKey } from "@/lib/api/saveKey";
import { chargeLabel } from "@/lib/invoices/charges";
import { KeptDocuments } from "@/components/documents/KeptDocuments";
import type { Body, Data } from "@/lib/api/contract";

const fmtDateTime = formatDateTime;

async function viewInvoicePdf(invoiceId: string): Promise<void> {
  const token = await getAuthToken();
  const res = await fetchBounded(`${API}/api/sales-invoices/${invoiceId}/pdf`, {
    headers: { Authorization: `Bearer ${token}` },
  }, "read");
  // the server's own sentence for a refusal (POST-A-410); a body that stops half way is a request that got no answer too
  if (!res.ok) throw new Error(await errorMessage(res));
  const blob = await res.blob().catch((e: unknown) => { throw plainFailure(e, "read"); });
  const url = URL.createObjectURL(blob);
  window.open(url, "_blank");
  setTimeout(() => URL.revokeObjectURL(url), 60_000);
}

function DetailRow({ label, value, mono }: { label: string; value: string; mono?: boolean }) {
  return (
    <div className="flex items-start justify-between gap-3">
      <span className="text-xs text-ps-hint shrink-0">{label}</span>
      <span className={`text-xs min-w-0 text-ps-body text-right ${mono ? "font-mono break-all" : "break-words"}`}>{value}</span>
    </div>
  );
}


export function InvoiceViewDrawer({
  invoiceId,
  clientId,
  onClose,
  onEdit,
  onIssue,
  onSend,
  onDelete,
  onDuplicate,
  onPaymentLink,
  onChanged,
  onToast,
}: {
  invoiceId: string;
  clientId: string;
  onClose: () => void;
  onEdit: (inv: SalesInvoice) => void;
  onIssue: (id: string) => unknown;
  onSend: (inv: SalesInvoice) => void;
  onDelete: (inv: SalesInvoice) => void;
  onDuplicate: (inv: InvoiceDetail) => void;
  onPaymentLink: (inv: SalesInvoice) => void;
  /** Called after a payment/credit-note is recorded so the caller reloads its list. */
  onChanged: () => void;
  onToast: (msg: string, type: "success" | "error") => void;
}) {
  const [inv, setInv] = useState<InvoiceDetail | null>(null);
  const centres = useCentresOf(clientId, inv?.lines);
  const [deliveries, setDeliveries] = useState<InvoiceDelivery[]>([]);
  const [einvoiceRecords, setEinvoiceRecords] = useState<EInvoiceRecord[]>([]);
  const [ewayRecords, setEwayRecords] = useState<EWayRecord[]>([]);
  const [recordsNote, setRecordsNote] = useState<string | null>(null);
  const [activity, setActivity] = useState<TimelineItem[]>([]);
  const [activityStatus, setActivityStatus] = useState<ActivityStatus>(ACTIVITY_NOT_YET_ASKED);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(false);

  const [showJournal, setShowJournal] = useState(false);
  const [journal, setJournal] = useState<Data<"GET /api/accounting/journal/{entry_id}"> | null>(null);
  const [journalLoading, setJournalLoading] = useState(false);
  const [payOpen, setPayOpen] = useState(false);
  const [cnOpen, setCnOpen] = useState(false);
  const [dnOpen, setDnOpen] = useState(false);

  const load = useCallback(async () => {
    setLoading(true);
    setError(false);
    try {
      const token = await getAuthToken();
      const [d, del, tl] = await Promise.all([
        apiGet<Data<"GET /api/sales-invoices/{invoice_id}">>(`/api/sales-invoices/${invoiceId}`, token),
        apiGet(`/api/sales-invoices/${invoiceId}/deliveries`, token),
        apiGet(documentActivityUrl(clientId, "sales_invoice", invoiceId), token),
      ]);
      if (!d.success || !d.data) { setError(true); return; }
      const detail: InvoiceDetail = d.data;
      const dels = (del.data as InvoiceDelivery[]) ?? [];
      setInv(detail);
      setDeliveries(dels);

      // Compliance records only matter once a document exists (issued+).
      let eiRecs: EInvoiceRecord[] = [];
      let ewRecs: EWayRecord[] = [];
      setRecordsNote(null);
      if (detail.status !== "draft") {
        // THIS INVOICE'S OWN records, in a window (POST-A-263): the drawer used to read every record the client had and
        // look for its invoice among them, which grew with the client's history and was cut silently at the row cap.
        const ask = { salesInvoiceId: invoiceId, limit: INVOICE_RECORDS_WINDOW };
        const [ei, ew] = await Promise.all([
          apiGet(recordsUrl("einvoice", clientId, ask), token),
          apiGet(recordsUrl("eway-bill", clientId, ask), token),
        ]);
        const eiWin = ei.success ? readWindow<EInvoiceRecord>(ei.data, "records", INVOICE_RECORDS_WINDOW) : null;
        const ewWin = ew.success ? readWindow<EWayRecord>(ew.data, "records", INVOICE_RECORDS_WINDOW) : null;
        eiRecs = eiWin?.rows ?? [];
        ewRecs = ewWin?.rows ?? [];
        setEinvoiceRecords(eiRecs);
        setEwayRecords(ewRecs);
        // A read that did not come back whole is said; an empty panel beside it would read as "none prepared".
        setRecordsNote(recordsReadNote(eiWin, ewWin));
      }

      // One merged, newest-first activity feed: lifecycle + deliveries + the
      // invoice's own compliance events (IRN / E-Way generated / cancelled).
      const compItems: TimelineItem[] = complianceTimelineItems(invoiceId, eiRecs, ewRecs)
        .map((c) => ({ at: c.at, title: c.title, detail: c.detail, kind: "compliance" as const }));
      // The server narrowed the read to this invoice and said whether older entries exist; a failed read is said so.
      const act = readDocumentActivity(tl, "sales_invoice", invoiceId);
      setActivity(buildActivity(invoiceId, act?.rows ?? [], dels, compItems));
      setActivityStatus(activityStatusOf(act));
    } catch {
      setError(true);
    } finally {
      setLoading(false);
    }
  }, [invoiceId, clientId]);

  useEffect(() => { load(); }, [load]);

  async function openJournal() {
    const next = !showJournal;
    setShowJournal(next);
    if (next && !journal && inv?.journal_entry_id) {
      setJournalLoading(true);
      try {
        const token = await getAuthToken();
        // The document's own journal_entry_id, straight to the real, DB-backed
        // single-entry endpoint (GET /api/accounting/journal/{id}) — not a
        // date-windowed LIST search. GET /api/accounting/journal (the list
        // route) reads MOCK_JOURNAL_ENTRIES only, in every deployment, so it
        // always came back with zero rows here (apex-sales-purchases-01).
        const r = await apiGet<Data<"GET /api/accounting/journal/{entry_id}">>(`/api/accounting/journal/${inv.journal_entry_id}`, token);
        // `{}` is truthy, so a bare `r.data as JournalEntry` would pass an
        // `if (!journal)` guard straight through and then throw on
        // `journal.lines.map(...)` — objectWithLists both kind-checks `data`
        // and guarantees `lines` is a real array either way.
        setJournal(r.success ? objectWithLists(r.data, "lines") : null);
      } catch {
        onToast("Unable to load the journal entry", "error");
      } finally {
        setJournalLoading(false);
      }
    }
  }

  async function handleViewPdf() {
    try { await viewInvoicePdf(invoiceId); }
    catch (e) { onToast(failureSentence(e, "Unable to open PDF", "read"), "error"); }
  }

  const customerName = inv?.customers?.name ?? "—";
  // (total + debit_note_paise) - paid - credited: issued credit/debit notes
  // both move the receivable (CGST Act §34), so a corrected invoice shows the
  // true balance and Record Payment doesn't pre-fill an amount the backend
  // would reject as exceeding (or understating) what's actually outstanding.
  const outstanding = inv ? (inv.total_paise + (inv.debit_note_paise ?? 0)) - (inv.paid_paise ?? 0) - (inv.credited_paise ?? 0) : 0;
  const posted = !!inv?.journal_entry_id;
  const del = deliverySummary(deliveries);
  const compliance = inv ? complianceSummary(inv.id, einvoiceRecords, ewayRecords) : { irn: null, ewayBill: null };
  const actions = inv ? availableActions(inv.status) : null;

  const summary: SalesInvoice | null = inv ? {
    id: inv.id, invoice_no: inv.invoice_no, invoice_date: inv.invoice_date,
    due_date: inv.due_date, customer_id: inv.customer_id, customer_name: customerName,
    taxable_paise: inv.taxable_amount_paise, gst_paise: inv.total_gst_paise,
    total_paise: inv.total_paise, paid_paise: inv.paid_paise, status: inv.status,
    supply_state_code: inv.supply_state_code, is_interstate: inv.is_interstate,
  } : null;

  return (
    <Drawer open onClose={onClose} title={inv ? inv.invoice_no : "Invoice"} widthClass="sm:max-w-lg">
      {loading ? (
        <InvoiceHubSkeleton />
      ) : error || !inv ? (
        <div className="p-8 text-center">
          <AlertCircle size={28} className="mx-auto mb-3 text-state-problem" />
          <p className="text-sm font-semibold text-ps-body">Couldn&apos;t load this invoice</p>
          <button onClick={load} className="mt-3 text-xs px-3 py-1.5 border border-ps-border rounded-lg hover:bg-ps-bg">Retry</button>
        </div>
      ) : (
        <div className="p-5 space-y-5">
          {/* ── Rich header ─────────────────────────────────────────────── */}
          <section className="space-y-2.5">
            <div className="flex items-start justify-between gap-2">
              <div className="min-w-0">
                <p className="text-sm font-semibold text-ps-ink truncate">{customerName}</p>
                <p className="text-3xs text-ps-hint">{inv.is_interstate ? "Inter-state · IGST" : "Intra-state · CGST+SGST"}</p>
              </div>
              <div className="text-right shrink-0">
                <p className="text-base font-semibold text-ps-ink font-mono">{fmt(inv.total_paise)}</p>
                <p className="text-3xs text-ps-hint">Grand total</p>
              </div>
            </div>

            {/* Three independent status groups */}
            <div className="flex flex-wrap items-center gap-1.5">
              <span className={`px-2 py-0.5 rounded-full text-3xs font-medium ${STATUS_BADGE[inv.status] ?? "bg-ps-muted text-ps-label"}`}>
                {inv.status.replace("_", " ")}
              </span>
              {inv.status !== "draft" && (
                <>
                  <span className="text-ps-border">·</span>
                  <Badge tone={del.sent ? "green" : "muted"}><Mail size={9} /> {del.sent ? "Sent" : "Not sent"}</Badge>
                  {/* No "Viewed" badge: nothing measures whether the client's customer opened an invoice (open tracking
                      would record a third party's activity, which needs a consented design), and a badge that always
                      reads "—" reads as a broken feature (POST-B-201). */}
                  <span className="text-ps-border">·</span>
                  <Badge tone={compliance.irn ? "blue" : "muted"}>IRN {compliance.irn ? "✓" : "—"}</Badge>
                  <Badge tone={compliance.ewayBill ? "blue" : "muted"}>E-Way {compliance.ewayBill ? "✓" : "—"}</Badge>
                </>
              )}
            </div>

            <div className="grid grid-cols-2 gap-x-4 gap-y-1.5 pt-1">
              <DetailRow label="Invoice date" value={formatDate(inv.invoice_date)} />
              <DetailRow label="Due date" value={formatDate(inv.due_date)} />
              <DetailRow label="Outstanding" value={fmt(outstanding)} />
              {inv.tcs_kind && <DetailRow label="TCS in the total" value={fmt(inv.tcs_paise ?? 0)} />}
              {(() => {
                const days = inv.credit_days ?? (inv.due_date ? diffDaysISO(inv.invoice_date, inv.due_date) : null);
                return <DetailRow label="Terms" value={days == null ? "—" : termLabelForDays(days)} />;
              })()}
              <DetailRow label="Reference / PO no." value={inv.reference_no ?? "—"} />
              <DetailRow label="Notes" value={inv.notes ?? "—"} />
            </div>
          </section>

          {/* ── Action bar (status-gated) ───────────────────────────────── */}
          {actions && (
            <div className="flex flex-wrap gap-2 pt-1">
              {actions.edit && summary && <Action onClick={() => onEdit(summary)} icon={<Pencil size={12} />}>Edit</Action>}
              {/* Issued invoice: opens the same full-page editor in its locked
                  mode (soft fields editable, amount/tax/customer frozen with an
                  inline Credit-Note reason) — parity with the Purchase Bill
                  drawer, replacing the old cramped Edit-Details modal. */}
              {actions.editDetails && summary && <Action onClick={() => onEdit(summary)} icon={<Pencil size={12} />}>Edit Details</Action>}
              {actions.issue && <Action primary onClick={() => onIssue(inv.id)} icon={<CheckCircle size={12} />}>Issue</Action>}
              {actions.delete && summary && <Action danger onClick={() => onDelete(summary)} icon={<Trash2 size={12} />}>Delete</Action>}
              {actions.recordPayment && !isAbroad(inv) && <Action primary onClick={() => setPayOpen(true)} icon={<CreditCard size={12} />}>Record Payment</Action>}
              {actions.send && summary && <Action onClick={() => onSend(summary)} icon={<Send size={12} />}>{del.sent ? "Resend Email" : "Send Email"}</Action>}
              {actions.paymentLink && summary && <Action onClick={() => onPaymentLink(summary)} icon={<CreditCard size={12} />}>Payment Link</Action>}
              {actions.creditNote && <Action onClick={() => setCnOpen(true)} icon={<FilePlus2 size={12} />}>Credit Note</Action>}
              {/* Debit Note — the increase-side mirror of Credit Note (CGST Act
                  §34(3)): the customer was undercharged and now owes more. */}
              {actions.debitNote && <Action onClick={() => setDnOpen(true)} icon={<FilePlus2 size={12} />}>Debit Note</Action>}
              {actions.duplicate && <Action onClick={() => onDuplicate(inv)} icon={<Copy size={12} />}>Duplicate</Action>}
              {actions.pdf && <Action onClick={handleViewPdf} icon={<Download size={12} />}>PDF</Action>}
            </div>
          )}

          {/* ── Line items ──────────────────────────────────────────────── */}
          <SavedCessNotice notice={inv.cess_notice} />
          <RateListNotes on={inv.invoice_date} lines={inv.lines} />
          <SavedClassificationNotice notice={inv.classification_notice} />
          <SavedDocumentNotice notice={inv.document_notice} />
          <SavedOperatorNotice notice={inv.operator_notice} />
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
                    <th className="px-2 py-1.5 text-right font-semibold">Amount</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-ps-border">
                  {inv.lines.map((l, i) => (
                    <tr key={l.id ?? i}>
                      <td className="px-2 py-1.5 text-ps-body">
                        {l.description}
                        {l.charge_kind && <span className="block text-3xs text-ps-hint">{chargeLabel(l.charge_kind)}, taxed as the line it goes with</span>}
                        <LineCentreName centres={centres} id={l.cost_centre_id} />
                      </td>
                      <td className="px-2 py-1.5 font-mono text-ps-label">{l.hsn_sac || "—"}</td>
                      <td className="px-2 py-1.5 text-right text-ps-body">{l.charge_kind ? "—" : l.quantity}</td>
                      <td className="px-2 py-1.5 text-ps-label">{l.unit || "—"}</td>
                      <td className="px-2 py-1.5 text-right font-mono text-ps-body">{asBilled(inv, l.rate_paise)}</td>
                      <td className="px-2 py-1.5 text-right text-ps-body">{l.gst_rate_bps / 100}%</td>
                      <td className="px-2 py-1.5 text-right font-mono text-ps-ink">{asBilled(inv, l.line_total_paise)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </section>

          <OwnCurrencyFigures d={inv} what="The invoice" rest={[{ label: "Outstanding", value: asBilled(inv, Math.max(0, inv.txn_outstanding ?? 0)) }]}
            note="Record the money received for it under Receipts, which asks for the rate." />

          {(inv.attachments ?? []).length > 0 && (
            <KeptDocuments clientId={clientId} value={inv.attachments ?? []} onChange={() => { /* read-only here: a draft's are changed in its editor */ }} readOnly onUnadded={() => {}} draft={inv.status === "draft"} />
          )}

          {/* ── Accounting / View Journal drill-through ─────────────────── */}
          <section className="space-y-2">
            <div className="flex items-center justify-between">
              <h4 className="text-xs font-semibold text-ps-body">Accounting</h4>
              {posted && actions?.viewJournal && (
                <button onClick={openJournal} className="text-2xs text-link hover:underline flex items-center gap-1">
                  <BookOpen size={11} /> View Journal {showJournal ? <ChevronUp size={11} /> : <ChevronDown size={11} />}
                </button>
              )}
            </div>
            <DetailRow label="Posting status" value={posted ? "Posted" : "Not posted"} />
            <DetailRow label="Journal entry" value={inv.journal_entry_id ?? "—"} mono />
            <DetailRow label="Issued at" value={fmtDateTime(inv.issued_at)} />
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
                  <p className="text-2xs text-ps-hint py-1">Journal {inv.journal_entry_id} — line detail unavailable here.</p>
                )}
              </div>
            )}
          </section>

          {/* ── Delivery detail ─────────────────────────────────────────── */}
          {del.sent && (
            <section className="space-y-2">
              <h4 className="text-xs font-semibold text-ps-body">Delivery</h4>
              <DetailRow label="Email status" value={(del.lastStatus ? DELIVERY_STATUS_LABEL[del.lastStatus] ?? del.lastStatus : "—")} />
              <DetailRow label="Sent to" value={del.lastSentTo ?? "—"} />
              <DetailRow label="Sent at" value={fmtDateTime(del.lastSentAt)} />
              {del.attempts > 1 && <p className="text-3xs text-ps-hint">{del.attempts} delivery attempts</p>}
            </section>
          )}

          {/* ── GST compliance (IRN / E-Way workflows) ──────────────────── */}
          {inv.status !== "draft" && recordsNote && (
            <p className="text-xs text-state-attention" role="status">{recordsNote}</p>
          )}
          {inv.status !== "draft" && (
            <CompliancePanel
              invoice={inv}
              clientId={clientId}
              einvoiceRecords={einvoiceRecords}
              ewayRecords={ewayRecords}
              onChanged={load}
              onToast={onToast}
            />
          )}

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
                    <p className="text-3xs text-ps-hint">{fmtDateTime(a.at)}</p>
                  </li>
                ))}
              </ol>
            )}
            <ActivityNote status={activityStatus} />
          </section>
        </div>
      )}

      {payOpen && inv && (
        <RecordPaymentModal
          invoice={inv}
          clientId={clientId}
          outstanding={outstanding}
          onClose={() => setPayOpen(false)}
          onDone={() => { setPayOpen(false); onToast(`Payment recorded for ${inv.invoice_no}`, "success"); onChanged(); load(); }}
          onError={(m) => onToast(m, "error")}
        />
      )}
      {cnOpen && inv && (
        <CreateCreditNoteModal
          invoice={inv}
          clientId={clientId}
          onClose={() => setCnOpen(false)}
          onDone={(cnNo) => { setCnOpen(false); onToast(`Credit note ${cnNo} created (draft)`, "success"); onChanged(); }}
          onError={(m) => onToast(m, "error")}
        />
      )}
      {dnOpen && inv && (
        <CreateSalesDebitNoteModal
          invoice={inv}
          clientId={clientId}
          onClose={() => setDnOpen(false)}
          onDone={(dnNo) => { setDnOpen(false); onToast(`Debit note ${dnNo} created (draft)`, "success"); onChanged(); }}
          onError={(m) => onToast(m, "error")}
        />
      )}
    </Drawer>
  );
}

// ── Small presentational helpers ────────────────────────────────────────────
function Badge({ children, tone, title }: { children: React.ReactNode; tone: "green" | "blue" | "muted"; title?: string }) {
  const cls = tone === "green" ? "bg-state-ready-surface text-state-ready border-state-ready-border"
    : tone === "blue" ? "bg-brand-surface text-brand border-brand-light"
    : "bg-ps-bg text-ps-hint border-ps-border";
  return <span title={title} className={`inline-flex items-center gap-1 px-1.5 py-0.5 rounded-full text-3xs font-medium border ${cls}`}>{children}</span>;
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

// ── Record Payment (reuses POST /api/receipts) ──────────────────────────────
function RecordPaymentModal({ invoice, clientId, outstanding, onClose, onDone, onError }: {
  invoice: InvoiceDetail; clientId: string; outstanding: number;
  onClose: () => void; onDone: () => void; onError: (m: string) => void;
}) {
  // The key this form sends with its save (POST-B-279): a second press after a lost answer makes no second receipt.
  const saveKey = useSaveKey();
  const today = todayIstISO();
  const [amount, setAmount] = useState(String(outstanding / 100));
  const [date, setDate] = useState(today);
  const [mode, setMode] = useState("");
  // Which of the client's accounts took the money. It was never asked here, so the receipt went to the general Bank ledger with no word of it.
  const [receivedInto, setReceivedInto] = useState("");
  const [reference, setReference] = useState("");
  const [saving, setSaving] = useState(false);
  // A date typed as text that is not a date reads as blank; the save has to
  // know which it was (frontend_ux-19).
  const dates = useDateProblems();

  async function submit() {
    if (dates.first) { onError(dates.first); return; }
    const amountPaise = paiseFromRupeeInput(amount);
    if (amountPaise === null) {
      onError("Enter the amount in rupees, e.g. 125000 or 125000.50 (commas only where an amount is usually grouped, as in 1,25,000).");
      return;
    }
    if (amountPaise <= 0) { onError("Enter a valid amount."); return; }
    if (amountPaise > outstanding) { onError("Amount exceeds the outstanding balance."); return; }
    if (!mode) { onError("Choose how the money was received: the mode."); return; }
    setSaving(true);
    try {
      const token = await getAuthToken();
      // Reuses the single receipt engine; the allocation settles THIS invoice.
      const r = await apiCall("/api/receipts/", "POST", {
        client_id: clientId,
        customer_id: invoice.customer_id,
        receipt_date: date,
        amount_paise: amountPaise,
        payment_mode: mode,
        reference_no: reference.trim() || undefined,
        bank_account_id: receivedInto || undefined,
        allocations: [{ sales_invoice_id: invoice.id, allocated_paise: amountPaise }],
      } satisfies Body<"POST /api/receipts/">, token, { saveKey: saveKey.current() });
      if (!r.success) throw new Error(r.error ?? "Failed to record payment");
      saveKey.renew();
      onDone();
    } catch (e) {
      onError(e instanceof Error ? e.message : "Failed to record payment");
    } finally {
      setSaving(false);
    }
  }

  return (
    <ModalShell title={`Record Payment — ${invoice.invoice_no}`} onClose={onClose}>
      <Field label="Amount (₹)"><Input type="number" min="0" step="0.01" value={amount} onChange={(e) => setAmount(e.target.value)} size="sm" /></Field>
      <p className="text-3xs text-ps-hint -mt-2">Outstanding {fmt(outstanding)}</p>
      <Field label="Date"><DateInput value={date} onChange={setDate} onStateChange={dates.watch("date", "Payment date")} aria-label="Payment date" size="sm" /></Field>
      <Field label="Mode">
        <Select value={mode} onChange={(e) => setMode(e.target.value)} size="sm">
          <option value="">Choose</option>
          {PAYMENT_MODE_OPTIONS.map((m) => <option key={m} value={m}>{m}</option>)}
        </Select>
      </Field>
      <Field label="Reference (optional)"><Input value={reference} onChange={(e) => setReference(e.target.value)} placeholder="UTR / cheque no." size="sm" /></Field>
      <PaymentAccountPicker clientId={clientId} value={receivedInto} onChange={setReceivedInto} label="Deposited Into" paymentMode={mode} />
      <ModalActions onClose={onClose} onSubmit={submit} saving={saving} label="Record Payment" />
    </ModalShell>
  );
}

// ── Create Credit Note (reuses POST /api/credit-notes) ──────────────────────
function CreateCreditNoteModal({ invoice, clientId, onClose, onDone, onError }: {
  invoice: InvoiceDetail; clientId: string;
  onClose: () => void; onDone: (cnNo: string) => void; onError: (m: string) => void;
}) {
  const today = todayIstISO();
  const [date, setDate] = useState(today);
  const [reason, setReason] = useState("");
  const [saving, setSaving] = useState(false);
  // POST-A-620: one key for every press of Save on this document, renewed only after the server saved it.
  const saveKey = useSaveKey();
  // Did the goods come back? (POST-A-378) Asked only when a line's item is a good, and not required to save a DRAFT: the server refuses to issue a note that names goods and has not said.
  const [goodsReturned, setGoodsReturned] = useState<GoodsReturned>(null);
  const namesGoods = useNamesGoods(clientId, invoice.lines.map((l) => l.service_catalogue_id));
  // A date typed as text that is not a date reads as blank; the save has to
  // know which it was (frontend_ux-19).
  const dates = useDateProblems();

  async function submit() {
    if (dates.first) { onError(dates.first); return; }
    // Re-entrancy guard, belt-and-braces alongside ModalActions' own
    // `disabled={saving}`: a fast double-click can fire this handler twice
    // before React re-renders the button disabled, and POST
    // /api/credit-notes/ has no server-side idempotency check — a genuine
    // second click is a genuine second credit note.
    if (saving) return;
    setSaving(true);
    try {
      const token = await getAuthToken();
      // Full-value credit note against the invoice (draft) — copies its lines and
      // links via sales_invoice_id; reuses the credit-note engine (CGST Act §34).
      const lines = invoice.lines.map((l) => ({
        description: l.description,
        hsn_sac: l.hsn_sac ?? "",
        quantity: l.quantity,
        unit: l.unit ?? undefined,
        rate_paise: l.rate_paise,
        gst_rate_percent: (l.gst_rate_bps ?? 0) / 100,
        // Mandatory on every line (InvoiceLineIn.require_service_catalogue_id,
        // migration 206) — forwarded from the source invoice line, else the
        // credit note POST 422s. Also the link that lets the credit note
        // reverse the right product's stock.
        service_catalogue_id: l.service_catalogue_id ?? undefined,
        charge_kind: l.charge_kind ?? undefined,
      }));
      const r = await apiCall("/api/credit-notes/", "POST", {
        client_id: clientId,
        customer_id: invoice.customer_id,
        credit_note_date: date,
        lines,
        sales_invoice_id: invoice.id,
        is_interstate: invoice.is_interstate,
        // CreditNoteIn's field is named `reason` (matches the credit_notes.reason
        // DB column and every sibling note type) — a stray `notes` key here would
        // be silently dropped by pydantic parsing and the reason would never save.
        reason: reason.trim() || undefined,
        goods_returned: namesGoods && goodsReturned !== null ? goodsReturned : undefined,
      } satisfies Body<"POST /api/credit-notes/">, token, { saveKey: saveKey.current() });
      if (!r.success) throw new Error(r.error ?? "Failed to create credit note");
      saveKey.renew();
      const data = r.data as { credit_note_no?: string; cn_no?: string } | null;
      onDone(data?.credit_note_no ?? data?.cn_no ?? "");
    } catch (e) {
      onError(e instanceof Error ? e.message : "Failed to create credit note");
    } finally {
      setSaving(false);
    }
  }

  return (
    <ModalShell title={`Credit Note — ${invoice.invoice_no}`} onClose={onClose}>
      <p className="text-2xs text-ps-label">Creates a full-value <strong>draft</strong> credit note copying this invoice&apos;s lines. Adjust or issue it from the Credit Notes tab.</p>
      <Field label="Credit note date"><DateInput value={date} onChange={setDate} onStateChange={dates.watch("date", "Credit note date")} aria-label="Credit note date" size="sm" /></Field>
      <Field label="Reason / notes"><Textarea value={reason} onChange={(e) => setReason(e.target.value)} rows={2} placeholder="Reason for the credit note" size="sm" /></Field>
      {namesGoods && <GoodsReturnedChoice kind="credit_note" value={goodsReturned} onChange={setGoodsReturned} />}
      <ModalActions onClose={onClose} onSubmit={submit} saving={saving} label="Create Credit Note" />
    </ModalShell>
  );
}

// ── Create Sales Debit Note (reuses POST /api/sales-debit-notes) ────────────
// The increase-side mirror of CreateCreditNoteModal (CGST Act §34(3)): the
// customer was undercharged on this invoice and now owes more.
function CreateSalesDebitNoteModal({ invoice, clientId, onClose, onDone, onError }: {
  invoice: InvoiceDetail; clientId: string;
  onClose: () => void; onDone: (dnNo: string) => void; onError: (m: string) => void;
}) {
  const today = todayIstISO();
  const [date, setDate] = useState(today);
  const [reason, setReason] = useState("");
  const [saving, setSaving] = useState(false);
  // POST-A-620: one key for every press of Save on this document, renewed only after the server saved it.
  const saveKey = useSaveKey();
  // A date typed as text that is not a date reads as blank; the save has to
  // know which it was (frontend_ux-19).
  const dates = useDateProblems();

  async function submit() {
    if (dates.first) { onError(dates.first); return; }
    // Re-entrancy guard, belt-and-braces alongside ModalActions' own
    // `disabled={saving}`: a fast double-click can fire this handler twice
    // before React re-renders the button disabled, and
    // POST /api/sales-debit-notes/ has no server-side idempotency check — a
    // genuine second click is a genuine second debit note.
    if (saving) return;
    setSaving(true);
    try {
      const token = await getAuthToken();
      // Full-value debit note against the invoice (draft) — copies its lines and
      // links via sales_invoice_id; reuses the sales-debit-note engine (§34(3)).
      const lines = invoice.lines.map((l) => ({
        description: l.description,
        hsn_sac: l.hsn_sac ?? "",
        quantity: l.quantity,
        unit: l.unit ?? undefined,
        rate_paise: l.rate_paise,
        gst_rate_percent: (l.gst_rate_bps ?? 0) / 100,
        service_catalogue_id: l.service_catalogue_id ?? undefined,
        charge_kind: l.charge_kind ?? undefined,
      }));
      const r = await apiCall("/api/sales-debit-notes/", "POST", {
        client_id: clientId,
        customer_id: invoice.customer_id,
        debit_note_date: date,
        lines,
        sales_invoice_id: invoice.id,
        is_interstate: invoice.is_interstate,
        reason: reason.trim() || undefined,
      } satisfies Body<"POST /api/sales-debit-notes/">, token, { saveKey: saveKey.current() });
      if (!r.success) throw new Error(r.error ?? "Failed to create debit note");
      saveKey.renew();
      const data = r.data as { debit_note_no?: string } | null;
      onDone(data?.debit_note_no ?? "");
    } catch (e) {
      onError(e instanceof Error ? e.message : "Failed to create debit note");
    } finally {
      setSaving(false);
    }
  }

  return (
    <ModalShell title={`Debit Note — ${invoice.invoice_no}`} onClose={onClose}>
      <p className="text-2xs text-ps-label">Creates a full-value <strong>draft</strong> debit note copying this invoice&apos;s lines — for when the customer was undercharged and owes more. Adjust or issue it from the Debit Notes tab (CGST Act §34(3)).</p>
      <Field label="Debit note date"><DateInput value={date} onChange={setDate} onStateChange={dates.watch("date", "Debit note date")} aria-label="Debit note date" size="sm" /></Field>
      <Field label="Reason / notes"><Textarea value={reason} onChange={(e) => setReason(e.target.value)} rows={2} placeholder="Reason for the debit note" size="sm" /></Field>
      <ModalActions onClose={onClose} onSubmit={submit} saving={saving} label="Create Debit Note" />
    </ModalShell>
  );
}
function Field({ label, children }: { label: string; children: React.ReactNode }) {
  return <label className="block space-y-1"><span className="block text-xs font-medium text-ps-label">{label}</span>{children}</label>;
}
/** `onSubmit` is the modal's async save. It is handed to the Button, which holds a
 *  repeat click until the promise it returns settles (frontend_ux-09). */
function ModalActions({ onClose, onSubmit, saving, label }: { onClose: () => void; onSubmit: () => unknown; saving: boolean; label: string }) {
  return (
    <div className="flex justify-end gap-2 pt-1">
      <button onClick={onClose} disabled={saving} className="text-xs px-3 py-1.5 border border-ps-border rounded-lg hover:bg-ps-bg disabled:opacity-50">Cancel</button>
      <Button variant="plain" size="none" spinner={false} onClick={onSubmit} disabled={saving} className="text-xs px-3.5 py-1.5 bg-gold text-brand-dark rounded-lg hover:bg-gold-hover disabled:opacity-50 inline-flex items-center gap-1.5">
        {saving && <Loader2 size={12} className="animate-spin" />} {label}
      </Button>
    </div>
  );
}

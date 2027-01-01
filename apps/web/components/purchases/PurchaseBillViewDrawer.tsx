"use client";

/**
 * PurchaseBillViewDrawer — read-only detail view + status-gated action bar for
 * a purchase bill, giving Purchase Bills the same "View details" capability
 * Sales Invoices already has (InvoiceViewDrawer). Scoped to what's actually
 * useful here: this app has no purchase-side equivalent of e-invoice/e-way
 * compliance or a delivery/send flow (those are outward-supply concepts),
 * and Record Payment already has its own home on the Payments tab — so this
 * stays a header + action bar + line items + TDS/accounting + activity feed,
 * not a byte-for-byte port of the sales hub.
 */
import { paiseFromRupeeInput } from "@/lib/money/rupeeInput";
import { PaymentAccountPicker } from "@/components/banking/PaymentAccountPicker";
import { useState, useEffect, useCallback } from "react";
import { Pencil, Trash2, CheckCircle, Paperclip, BookOpen, Clock, Loader2, ChevronDown, ChevronUp, AlertCircle, Copy, Ban, CreditCard, FilePlus2, GitCompare } from "lucide-react";
import { Drawer } from "@/components/ui/drawer";
import { Modal as ModalShell } from "@/components/ui/modal";
import { apiGet, apiCall, getAuthToken, fmt } from "@/lib/invoices/shared";
import { formatDateTime } from "@/lib/services/formatting";
import { termLabelForDays } from "@/lib/sales/paymentTerms";
import { diffDaysISO } from "@/lib/sales/dateMath";
import { invoiceDay } from "@/lib/purchases/lateBill";
import type { PurchaseBillDetail } from "@/lib/purchases/billDetail";
import { SavedCessNotice } from "@/components/invoices/CessInForceNotice";
import { RateListNotes } from "@/components/gst/RateListNotes";
import { FormSkeleton, TableSkeleton, LoadingRegion, SkeletonText } from "@/components/ui/skeleton";

import { formatDate, todayIstISO } from "@/lib/dates/format";
import { LineCentreName, useCentresOf } from "@/components/journal/LineCostCentre";
import { isAbroad, OwnCurrencyFigures, asBilled } from "@/components/documents/OwnCurrency";
import { arrayOrEmpty, objectOrNull, objectWithLists } from "@/lib/api/shape";
import {
  ACTIVITY_NOT_YET_ASKED, activityItems, activityStatusOf, documentActivityUrl, emptyActivityLine, readDocumentActivity,
  type ActivityItem, type ActivityStatus,
} from "@/lib/documents/activity";
import { ActivityNote } from "@/components/documents/ActivityNote";
import { Button } from "@/components/ui/button";
import { DateInput } from "@/components/ui/date-input";
import { Input, Select, Textarea } from "@/components/ui/field";
import { useDateProblems } from "@/lib/dates/useDateProblems";
import { GoodsReturnedChoice } from "@/components/inventory/GoodsReturnedChoice";
import type { GoodsReturned } from "@/lib/inventory/goodsReturned";
import { useNamesGoods } from "@/lib/inventory/useNamesGoods";
import { useSaveKey } from "@/lib/api/saveKey";
import { blockedCreditPayload } from "@/lib/purchases/noteBlockedCredit";
import type { Body, Data } from "@/lib/api/contract";
// Vendor-payment modes — must match the purchase_payments.payment_mode CHECK
// constraint (migration 050, widened by 161: bank/cash/cheque/upi/neft/rtgs/
// online). Identical to the sales-side receipt modes.
const PAYMENT_MODE_OPTIONS = ["bank", "cash", "cheque", "upi", "neft", "rtgs", "online"] as const;

const PB_STATUS_BADGE: Record<string, string> = {
  draft: "bg-ps-muted text-ps-label",
  received: "bg-state-working-surface text-state-working",
  partially_paid: "bg-state-attention-surface text-state-attention",
  paid: "bg-state-ready-surface text-state-ready",
  cancelled: "bg-state-done-surface text-state-done",
};


function DetailRow({ label, value, mono }: { label: string; value: string; mono?: boolean }) {
  return (
    <div className="flex items-start justify-between gap-3">
      <span className="text-xs text-ps-hint shrink-0">{label}</span>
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

export function PurchaseBillViewDrawer({
  billId,
  clientId,
  vendorName,
  onClose,
  onEdit,
  onReceive,
  onDelete,
  onDuplicate,
  onCancelBill,
  onChanged,
  onToast,
}: {
  billId: string;
  clientId: string;
  /** Resolved by the caller from its own vendors list (get_purchase_bill
   * doesn't embed a vendor join) — avoids a second round trip here. */
  vendorName: string;
  onClose: () => void;
  onEdit: (billId: string) => void;
  onReceive: (billId: string) => unknown;
  onDelete: (bill: PurchaseBillDetail) => void;
  /** "Duplicate" — hands the full loaded bill to the caller, which stashes it
   * via lib/purchases/duplicateSeed and opens the New Bill route. */
  onDuplicate: (bill: PurchaseBillDetail) => void;
  /** "Cancel Bill" — received bills only (drafts are deleted instead). The
   * caller confirms and POSTs /purchase-bills/{id}/cancel, which reverses the
   * posted journal and the inventory stock-in. */
  /** Absent for a person who may not cancel a bill (`accounting` `approve`, a Partner's alone): Cancel Bill is not drawn. */
  onCancelBill?: (bill: PurchaseBillDetail) => void;
  /** Called after a vendor payment or debit note is recorded so the caller
   * reloads its list (the bill's paid_paise / status may have changed). */
  onChanged: () => void;
  onToast: (msg: string, type: "success" | "error") => void;
}) {
  const [bill, setBill] = useState<PurchaseBillDetail | null>(null);
  const centres = useCentresOf(clientId, bill?.lines);
  const [activity, setActivity] = useState<ActivityItem[]>([]);
  const [activityStatus, setActivityStatus] = useState<ActivityStatus>(ACTIVITY_NOT_YET_ASKED);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(false);

  const [showJournal, setShowJournal] = useState(false);
  const [journal, setJournal] = useState<Data<"GET /api/accounting/journal/{entry_id}"> | null>(null);
  const [journalLoading, setJournalLoading] = useState(false);
  const [attachmentLoading, setAttachmentLoading] = useState(false);
  const [payOpen, setPayOpen] = useState(false);
  const [dnOpen, setDnOpen] = useState(false);
  const [cnOpen, setCnOpen] = useState(false);

  const load = useCallback(async () => {
    setLoading(true);
    setError(false);
    try {
      const token = await getAuthToken();
      const [d, tl] = await Promise.all([
        apiGet<Data<"GET /api/purchase-bills/{bill_id}">>(`/api/purchase-bills/${billId}`, token),
        apiGet(documentActivityUrl(clientId, "purchase_bill", billId), token),
      ]);
      if (!d.success || !d.data) { setError(true); return; }
      // The payload is not its fields until something checks: `objectOrNull`
      // answers whether `data` is the right KIND of thing, and the nested list
      // is narrowed HERE, once, rather than at each of its reads — `{}` passes
      // straight through `objectOrNull`, so `bill.lines.map(...)` would still throw.
      const parsed = objectOrNull<PurchaseBillDetail>(d.data);
      setBill(parsed ? { ...parsed, lines: arrayOrEmpty<PurchaseBillDetail["lines"][number]>(parsed.lines) } : null);
      // The server narrowed the read to this document (entity_type + entity_id) and said whether older entries exist;
      // a read that failed is said so and is never drawn as an empty history.
      const act = readDocumentActivity(tl, "purchase_bill", billId);
      setActivity(act ? activityItems(act.rows) : []);
      setActivityStatus(activityStatusOf(act));
    } catch {
      setError(true);
    } finally {
      setLoading(false);
    }
  }, [billId, clientId]);

  useEffect(() => { load(); }, [load]);

  async function openJournal() {
    const next = !showJournal;
    setShowJournal(next);
    if (next && !journal && bill?.journal_entry_id) {
      setJournalLoading(true);
      try {
        const token = await getAuthToken();
        // The document's own journal_entry_id, straight to the real, DB-backed
        // single-entry endpoint (GET /api/accounting/journal/{id}) — not a
        // date-windowed LIST search. GET /api/accounting/journal (the list
        // route) reads MOCK_JOURNAL_ENTRIES only, in every deployment, so it
        // always came back with zero rows here (apex-sales-purchases-01).
        const r = await apiGet<Data<"GET /api/accounting/journal/{entry_id}">>(`/api/accounting/journal/${bill.journal_entry_id}`, token);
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

  /** apex-sales-purchases-03: same window.history.replaceState convention the
   * page's own tab-sync effect already reacts to (ACC-22's ?tab=&doc=) — a
   * static export has no real client-side navigation, so this only needs the
   * address bar and the page's own tab state to agree. ?matchBill= is a
   * transient hand-off PurchaseCycleTab reads once and strips, not a
   * durable deep link like ?doc=. */
  function matchAgainstOrder(billId: string) {
    const p = new URLSearchParams(window.location.search);
    p.set("tab", "purchase-cycle");
    p.set("matchBill", billId);
    window.history.replaceState(null, "", `${window.location.pathname}?${p.toString()}`);
    onClose();
  }

  async function handleViewAttachment() {
    if (!bill) return;
    setAttachmentLoading(true);
    try {
      const token = await getAuthToken();
      const r = await apiGet(`/api/purchase-bills/${bill.id}/document-url`, token);
      const url = (r.data as { url?: string } | null)?.url;
      if (!r.success || !url) throw new Error(r.error ?? "No attachment available");
      window.open(url, "_blank");
    } catch (e) {
      onToast(e instanceof Error ? e.message : "Unable to open the attachment", "error");
    } finally {
      setAttachmentLoading(false);
    }
  }

  const isDraft = bill?.status === "draft";
  const isCancelled = bill?.status === "cancelled";
  const posted = !!bill?.journal_entry_id;
  // (net_payable + credit_note_paise) − paid − debited: issued debit notes
  // reduce the payable and issued purchase credit notes increase it (CGST Act
  // §34) — matches purchase_payments._claim_bill_outstanding plus the §34(3)
  // term, so a corrected bill shows the true balance and Record Payment
  // doesn't pre-fill an amount the backend would reject.
  const outstanding = bill
    ? (bill.net_payable_paise ?? bill.total_paise ?? 0) + (bill.credit_note_paise ?? 0) - (bill.paid_paise ?? 0) - (bill.debited_paise ?? 0)
    : 0;
  const isInterstate = !!bill?.is_interstate;

  return (
    <Drawer open onClose={onClose} title={bill ? (bill.bill_no || "Purchase Bill") : "Purchase Bill"} widthClass="sm:max-w-lg">
      {loading ? (
        <div className="p-4 sm:p-6 space-y-5">
          {/* Header detail fields, then the line-items table */}
          <FormSkeleton fields={6} />
          <TableSkeleton cols={7} rows={4} />
        </div>
      ) : error || !bill ? (
        <div className="p-8 text-center">
          <AlertCircle size={28} className="mx-auto mb-3 text-state-problem" />
          <p className="text-sm font-semibold text-ps-body">Couldn&apos;t load this purchase bill</p>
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
              <div className="text-right shrink-0">
                <p className="text-base font-semibold text-ps-ink font-mono">{fmt(bill.total_paise ?? 0)}</p>
                <p className="text-3xs text-ps-hint">Grand total</p>
              </div>
            </div>

            <div className="flex flex-wrap items-center gap-1.5">
              <span className={`px-2 py-0.5 rounded-full text-3xs font-medium ${PB_STATUS_BADGE[bill.status] ?? "bg-ps-muted text-ps-label"}`}>
                {bill.status.replace("_", " ")}
              </span>
              {bill.is_reverse_charge && (
                <>
                  <span className="text-ps-border">·</span>
                  <span className="px-1.5 py-0.5 rounded-full text-3xs font-medium bg-state-attention-surface text-state-attention border border-state-attention-border">RCM</span>
                </>
              )}
              {bill.document_url && (
                <>
                  <span className="text-ps-border">·</span>
                  <span className="inline-flex items-center gap-1 px-1.5 py-0.5 rounded-full text-3xs font-medium bg-ps-bg text-ps-hint border border-ps-border">
                    <Paperclip size={9} /> Attached
                  </span>
                </>
              )}
            </div>

            <div className="grid grid-cols-2 gap-x-4 gap-y-1.5 pt-1">
              <DetailRow label="Bill date" value={formatDate(invoiceDay(bill))} />
              {bill.supplier_invoice_date && <DetailRow label="Date in our books" value={formatDate(bill.bill_date)} />}
              <DetailRow label="Due date" value={formatDate(bill.due_date)} />
              <DetailRow label="Outstanding" value={fmt(outstanding)} />
              {(() => {
                const days = bill.credit_days ?? (bill.due_date ? diffDaysISO(invoiceDay(bill), bill.due_date) : null);
                return <DetailRow label="Terms" value={days == null ? "—" : termLabelForDays(days)} />;
              })()}
              <DetailRow label="Vendor invoice no." value={bill.bill_no || "—"} />
              <DetailRow label="Our reference" value={bill.our_reference ?? "—"} />
              <DetailRow label="Notes" value={bill.notes ?? "—"} />
            </div>
          </section>

          {/* ── Action bar (status-gated) ───────────────────────────────── */}
          {!isCancelled && (
            <div className="flex flex-wrap gap-2 pt-1">
              {/* Edit is available for any non-cancelled bill — a draft gets
                  the full editor, a received/partially-paid/paid bill opens
                  the same editor scoped to its soft fields only (our
                  reference, notes, payment terms, due date, attachment); see
                  PurchaseBillEditor's isLocked handling. */}
              <Action onClick={() => onEdit(bill.id)} icon={<Pencil size={12} />}>Edit</Action>
              {isDraft && <Action primary onClick={() => onReceive(bill.id)} icon={<CheckCircle size={12} />}>Receive</Action>}
              {/* Record Payment — parity with the Sales drawer: a vendor
                  payment is recorded straight from the bill rather than only
                  on the Payments tab. Received/partially-paid bills with an
                  outstanding balance only (a draft isn't posted; a paid bill
                  has nothing left to settle). */}
              {(bill.status === "received" || bill.status === "partially_paid") && outstanding > 0 && !isAbroad(bill) && (
                <Action primary onClick={() => setPayOpen(true)} icon={<CreditCard size={12} />}>Record Payment</Action>
              )}
              {/* Debit Note — the AP mirror of the Sales drawer's Credit Note:
                  correct a received bill's amount/quantity/item by issuing a
                  Debit Note (CGST Act §34) instead of editing the frozen bill. */}
              {!isDraft && <Action onClick={() => setDnOpen(true)} icon={<FilePlus2 size={12} />}>Debit Note</Action>}
              {/* Credit Note — the increase-side mirror of Debit Note (CGST Act
                  §34(3)): the vendor undercharged us and we now owe more. */}
              {!isDraft && <Action onClick={() => setCnOpen(true)} icon={<FilePlus2 size={12} />}>Credit Note</Action>}
              <Action onClick={() => onDuplicate(bill)} icon={<Copy size={12} />}>Duplicate</Action>
              {isDraft && <Action danger onClick={() => onDelete(bill)} icon={<Trash2 size={12} />}>Delete</Action>}
              {/* Received + unpaid only: the backend deletes drafts instead, and
                  refuses to cancel a bill with payments (reverse those first). */}
              {bill.status === "received" && (bill.paid_paise ?? 0) === 0 && onCancelBill && (
                <Action danger onClick={() => onCancelBill(bill)} icon={<Ban size={12} />}>Cancel Bill</Action>
              )}
              {bill.document_url && (
                <Action onClick={handleViewAttachment} icon={attachmentLoading ? <Loader2 size={12} className="animate-spin" /> : <Paperclip size={12} />}>
                  View Attachment
                </Action>
              )}
              {/* apex-sales-purchases-03: opens the Purchase Cycle tab's
                  three-way match with THIS bill already picked, instead of the
                  CA copying its id and pasting it into a raw text box there.
                  Reuses the ?tab= deep-link the page already syncs from (ACC-22)
                  rather than a prop threaded through PurchaseBills/PurchasesPage
                  — ?matchBill= is read once by PurchaseCycleTab on the way in. */}
              <Action onClick={() => matchAgainstOrder(bill.id)} icon={<GitCompare size={12} />}>
                Match against order
              </Action>
            </div>
          )}

          {/* ── Line items ──────────────────────────────────────────────── */}
          <SavedCessNotice notice={bill.cess_notice} />
          <RateListNotes on={bill.supplier_invoice_date ?? bill.bill_date} lines={bill.lines} />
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
                  {bill.lines.map((l, i) => (
                    <tr key={l.id ?? i}>
                      <td className="px-2 py-1.5 text-ps-body">{l.description}<LineCentreName centres={centres} id={l.cost_centre_id} /></td>
                      <td className="px-2 py-1.5 font-mono text-ps-label">{l.hsn_sac || "—"}</td>
                      <td className="px-2 py-1.5 text-right text-ps-body">{l.quantity}</td>
                      <td className="px-2 py-1.5 text-ps-label">{l.unit || "—"}</td>
                      <td className="px-2 py-1.5 text-right font-mono text-ps-body">{asBilled(bill, l.rate_paise)}</td>
                      <td className="px-2 py-1.5 text-right text-ps-body">{l.gst_rate_bps / 100}%</td>
                      <td className="px-2 py-1.5 text-right font-mono text-ps-ink">
                        {l.line_total_paise != null ? asBilled(bill, l.line_total_paise) : "—"}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </section>

          <OwnCurrencyFigures d={bill} what="The bill" rest={[{ label: "Outstanding", value: asBilled(bill, Math.max(0, bill.txn_outstanding ?? 0)) }]}
            note="Record what you pay for it under Payments, which asks for the rate." />

          {/* ── GST / TDS breakdown ─────────────────────────────────────── */}
          <section className="space-y-1.5">
            <h4 className="text-xs font-semibold text-ps-body">GST &amp; TDS</h4>
            <DetailRow label="Taxable value" value={fmt(bill.taxable_amount_paise ?? 0)} />
            {isInterstate ? (
              <DetailRow label="IGST" value={fmt(bill.igst_paise ?? 0)} />
            ) : (
              <>
                <DetailRow label="CGST" value={fmt(bill.cgst_paise ?? 0)} />
                <DetailRow label="SGST" value={fmt(bill.sgst_paise ?? 0)} />
              </>
            )}
            {(bill.tds_paise ?? 0) > 0 && (
              <DetailRow
                label={`TDS ${bill.tds_section ? `§${bill.tds_section}` : ""}${bill.tds_rate_bps ? ` @ ${(bill.tds_rate_bps / 100).toFixed(1)}%` : ""}`}
                value={fmt(bill.tds_paise ?? 0)}
              />
            )}
            {!!bill.round_off_paise && <DetailRow label="Round-off on the supplier's bill" value={fmt(bill.round_off_paise)} />}
            <DetailRow label="Net payable" value={fmt(bill.net_payable_paise ?? bill.total_paise ?? 0)} />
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
            <DetailRow label="Journal entry" value={bill.journal_entry_id ?? "—"} mono />
            <DetailRow label="Received at" value={bill.received_at ? formatDateTime(bill.received_at) : "—"} />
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
                  <p className="text-2xs text-ps-hint py-1">Journal {bill.journal_entry_id} — line detail unavailable here.</p>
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

      {payOpen && bill && (
        <RecordVendorPaymentModal
          bill={bill}
          clientId={clientId}
          outstanding={outstanding}
          onClose={() => setPayOpen(false)}
          onDone={() => { setPayOpen(false); onToast(`Payment recorded for ${bill.bill_no || "bill"}`, "success"); onChanged(); load(); }}
          onError={(m) => onToast(m, "error")}
        />
      )}
      {dnOpen && bill && (
        <CreateDebitNoteModal
          bill={bill}
          clientId={clientId}
          onClose={() => setDnOpen(false)}
          onDone={(dnNo) => { setDnOpen(false); onToast(`Debit note ${dnNo} created (draft)`, "success"); onChanged(); }}
          onError={(m) => onToast(m, "error")}
        />
      )}
      {cnOpen && bill && (
        <CreatePurchaseCreditNoteModal
          bill={bill}
          clientId={clientId}
          onClose={() => setCnOpen(false)}
          onDone={(cnNo) => { setCnOpen(false); onToast(`Credit note ${cnNo} created (draft)`, "success"); onChanged(); }}
          onError={(m) => onToast(m, "error")}
        />
      )}
    </Drawer>
  );
}

// ── Record Vendor Payment (reuses POST /api/purchase-payments) ──────────────
// Parity with the Sales drawer's RecordPaymentModal. The TDS was already
// deducted at the bill stage (IT Act §194) — this settles the NET payable, so
// the outstanding shown here is net_payable_paise − paid_paise.
function RecordVendorPaymentModal({ bill, clientId, outstanding, onClose, onDone, onError }: {
  bill: PurchaseBillDetail; clientId: string; outstanding: number;
  onClose: () => void; onDone: () => void; onError: (m: string) => void;
}) {
  // The key this form sends with its save (POST-B-279): a second press after a lost answer makes no second payment.
  const saveKey = useSaveKey();
  const today = todayIstISO();
  const [amount, setAmount] = useState(String(outstanding / 100));
  const [date, setDate] = useState(today);
  const [mode, setMode] = useState("");
  const [reference, setReference] = useState("");
  // ACC-03 — the second vendor-payment door, and it had no account either.
  const [payFromAccountId, setPayFromAccountId] = useState("");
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
    if (!mode) { onError("Choose how the money was paid: the mode."); return; }
    setSaving(true);
    try {
      const token = await getAuthToken();
      // Reuses the single vendor-payment engine; the link settles THIS bill.
      const r = await apiCall("/api/purchase-payments", "POST", {
        client_id: clientId,
        vendor_id: bill.vendor_id,
        payment_date: date,
        amount_paise: amountPaise,
        payment_mode: mode,
        reference_no: reference.trim() || undefined,
        purchase_bill_id: bill.id,
        // ACC-03 — see components/banking/PaymentAccountPicker. Without it the
        // resolver falls through to the firm's generic Bank ledger.
        bank_account_id: payFromAccountId || undefined,
      } satisfies Body<"POST /api/purchase-payments">, token, { saveKey: saveKey.current() });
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
    <ModalShell title={`Record Payment — ${bill.bill_no || "Purchase Bill"}`} onClose={onClose}>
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
      <PaymentAccountPicker
        clientId={clientId}
        value={payFromAccountId}
        onChange={setPayFromAccountId}
        label="Paid From"
        paymentMode={mode}
      />
      <ModalActions onClose={onClose} onSubmit={submit} saving={saving} label="Record Payment" />
    </ModalShell>
  );
}

// ── Create Debit Note (reuses POST /api/debit-notes) ────────────────────────
// AP mirror of the Sales drawer's CreateCreditNoteModal. A full-value DRAFT
// debit note copying the bill's lines, linked via purchase_bill_id; the CA
// adjusts or issues it from the Debit Notes tab (CGST Act §34).
function CreateDebitNoteModal({ bill, clientId, onClose, onDone, onError }: {
  bill: PurchaseBillDetail; clientId: string;
  onClose: () => void; onDone: (dnNo: string) => void; onError: (m: string) => void;
}) {
  const today = todayIstISO();
  const [date, setDate] = useState(today);
  const [reason, setReason] = useState("");
  const [saving, setSaving] = useState(false);
  // POST-A-620: one key for every press of Save on this document, renewed only after the server saved it.
  const saveKey = useSaveKey();
  // Did the goods go back to the supplier? (POST-A-378) Asked only when a line's item is a good, and not required to save a DRAFT: the server refuses to issue a note that names goods and has not said.
  const [goodsReturned, setGoodsReturned] = useState<GoodsReturned>(null);
  const namesGoods = useNamesGoods(clientId, bill.lines.map((l) => l.service_catalogue_id));
  // A date typed as text that is not a date reads as blank; the save has to
  // know which it was (frontend_ux-19).
  const dates = useDateProblems();

  async function submit() {
    if (dates.first) { onError(dates.first); return; }
    setSaving(true);
    try {
      const token = await getAuthToken();
      const lines = bill.lines.map((l) => ({
        description: l.description,
        hsn_sac: l.hsn_sac ?? "",
        quantity: l.quantity,
        rate_paise: l.rate_paise,
        gst_rate_percent: (l.gst_rate_bps ?? 0) / 100,
        service_catalogue_id: l.service_catalogue_id ?? undefined,
        unit: l.unit ?? undefined,
        cess_rate_bps: l.cess_rate_bps ?? undefined,
        cess_specific_paise_per_unit: l.cess_specific_paise_per_unit ?? undefined,
        // The bill's own mark: a return against a blocked line takes back no credit, because none was claimed.
        ...blockedCreditPayload(l),
      }));
      const r = await apiCall("/api/debit-notes/", "POST", {
        client_id: clientId,
        vendor_id: bill.vendor_id,
        debit_note_date: date,
        lines,
        purchase_bill_id: bill.id,
        is_interstate: !!bill.is_interstate,
        is_reverse_charge: !!bill.is_reverse_charge,
        reason: reason.trim() || undefined,
        goods_returned: namesGoods && goodsReturned !== null ? goodsReturned : undefined,
      } satisfies Body<"POST /api/debit-notes/">, token, { saveKey: saveKey.current() });
      if (!r.success) throw new Error(r.error ?? "Failed to create debit note");
      saveKey.renew();
      const data = r.data as { debit_note_no?: string; dn_no?: string } | null;
      onDone(data?.debit_note_no ?? data?.dn_no ?? "");
    } catch (e) {
      onError(e instanceof Error ? e.message : "Failed to create debit note");
    } finally {
      setSaving(false);
    }
  }

  return (
    <ModalShell title={`Debit Note — ${bill.bill_no || "Purchase Bill"}`} onClose={onClose}>
      <p className="text-2xs text-ps-label">Creates a full-value <strong>draft</strong> debit note copying this bill&apos;s lines. Adjust or issue it from the Debit Notes tab (CGST Act §34).</p>
      <Field label="Debit note date"><DateInput value={date} onChange={setDate} onStateChange={dates.watch("date", "Debit note date")} aria-label="Debit note date" size="sm" /></Field>
      <Field label="Reason / notes"><Textarea value={reason} onChange={(e) => setReason(e.target.value)} rows={2} placeholder="Reason for the debit note (return, rate correction…)" size="sm" /></Field>
      {namesGoods && <GoodsReturnedChoice kind="debit_note" value={goodsReturned} onChange={setGoodsReturned} />}
      <ModalActions onClose={onClose} onSubmit={submit} saving={saving} label="Create Debit Note" />
    </ModalShell>
  );
}

// ── Create Purchase Credit Note (reuses POST /api/purchase-credit-notes) ────
// The increase-side mirror of CreateDebitNoteModal (CGST Act §34(3)): the
// vendor undercharged us on this bill and we now owe more.
function CreatePurchaseCreditNoteModal({ bill, clientId, onClose, onDone, onError }: {
  bill: PurchaseBillDetail; clientId: string;
  onClose: () => void; onDone: (cnNo: string) => void; onError: (m: string) => void;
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
    setSaving(true);
    try {
      const token = await getAuthToken();
      const lines = bill.lines.map((l) => ({
        description: l.description,
        hsn_sac: l.hsn_sac ?? "",
        quantity: l.quantity,
        rate_paise: l.rate_paise,
        gst_rate_percent: (l.gst_rate_bps ?? 0) / 100,
        service_catalogue_id: l.service_catalogue_id ?? undefined,
        unit: l.unit ?? undefined,
        cess_rate_bps: l.cess_rate_bps ?? undefined,
        cess_specific_paise_per_unit: l.cess_specific_paise_per_unit ?? undefined,
        // The bill's own mark: a return against a blocked line takes back no credit, because none was claimed.
        ...blockedCreditPayload(l),
      }));
      const r = await apiCall("/api/purchase-credit-notes/", "POST", {
        client_id: clientId,
        vendor_id: bill.vendor_id,
        credit_note_date: date,
        lines,
        purchase_bill_id: bill.id,
        is_interstate: !!bill.is_interstate,
        is_reverse_charge: !!bill.is_reverse_charge,
        reason: reason.trim() || undefined,
      } satisfies Body<"POST /api/purchase-credit-notes/">, token, { saveKey: saveKey.current() });
      if (!r.success) throw new Error(r.error ?? "Failed to create credit note");
      saveKey.renew();
      const data = r.data as { credit_note_no?: string } | null;
      onDone(data?.credit_note_no ?? "");
    } catch (e) {
      onError(e instanceof Error ? e.message : "Failed to create credit note");
    } finally {
      setSaving(false);
    }
  }

  return (
    <ModalShell title={`Credit Note — ${bill.bill_no || "Purchase Bill"}`} onClose={onClose}>
      <p className="text-2xs text-ps-label">Creates a full-value <strong>draft</strong> credit note copying this bill&apos;s lines — for when the vendor undercharged us and we owe more. Adjust or issue it from the Credit Notes tab (CGST Act §34(3)).</p>
      <Field label="Credit note date"><DateInput value={date} onChange={setDate} onStateChange={dates.watch("date", "Credit note date")} aria-label="Credit note date" size="sm" /></Field>
      <Field label="Reason / notes"><Textarea value={reason} onChange={(e) => setReason(e.target.value)} rows={2} placeholder="Reason for the credit note" size="sm" /></Field>
      <ModalActions onClose={onClose} onSubmit={submit} saving={saving} label="Create Credit Note" />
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

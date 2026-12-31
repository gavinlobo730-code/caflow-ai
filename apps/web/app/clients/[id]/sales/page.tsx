"use client";

import { FigureTile } from "@/components/ui/figure-tile";
import Link from "next/link";
import { rowMenuAt, type RowMenuPlace } from "@/lib/ui/rowMenuPosition";
import { useState, useEffect, useCallback, useMemo, useRef } from "react";
import { useTabInView } from "@/lib/ui/tabInView";
import { Plus, CheckCircle, Upload, Send, Clock, Pencil, Trash2, Eye, Loader2, AlertTriangle, CreditCard, Copy, MoreHorizontal } from "lucide-react";
import { useClientNav, getCurrentFinancialYear } from "@/lib/workspace/ClientNavContext";
import { getSupabaseClient } from "@/lib/supabase/client";
import { selectAll } from "@/lib/supabase/selectAll";
import { formatPaise, formatDateTime } from "@/lib/services/formatting";
import { DataTable, exportSelectedAction } from "@/components/ui/data-table";
import { Skeleton, TableSkeleton, TransactionListSkeleton, LoadingRegion, SkeletonText } from "@/components/ui/skeleton";
import type { Column, FilterDef } from "@/lib/table/types";
import { bulkStockSentence, issuedMessage, stockEffectSummary } from "@/lib/documents/stockEffect";
import { mapWithConcurrency } from "@/lib/table/concurrency";
import { CustomerLookup } from "@/components/lookups/CustomerLookup";
import CsvImportModal from "@/components/LazyCsvImportModal";
import { RatesIncludeGstChoice } from "@/components/invoices/RatesIncludeGstChoice";
import type { ImportRow, ReferenceResolver } from "@/components/CsvImportModal";
import { openedAt } from "@/lib/accounting/sourceDocument";
import { buildSalesInvoices, SALES_INVOICE_IMPORT_COLUMNS } from "@/lib/invoices/importMapping";
import PeriodPicker from "@/components/PeriodPicker";
import { resolvePeriodRange, periodOptionLabel, type PeriodMode } from "@/lib/dates/periods";
import { LazyInvoiceViewDrawer } from "@/components/documents/LazyDocumentDrawers";
import { UnfinishedInvoicesPanel } from "@/components/invoices/UnfinishedInvoicesPanel";
import { LazyCustomerFormModal, LazyProductServiceFormModal } from "@/components/documents/LazyImportForms";
import { type ServiceCatalogueItem } from "@/lib/catalogue/service";
import { useRouter, useSearchParams } from "next/navigation";
import { newInvoiceHref, editInvoiceHref, invoiceDrawerHref } from "@/lib/invoices/workspaceNav";
import { writeDuplicateSeed } from "@/lib/invoices/duplicateSeed";
import { apiCall, apiGet, getAuthToken, fmt, STATUS_BADGE, DELIVERY_STATUS_LABEL, type InvoiceDelivery, type InvoiceDetail, outstandingOf, type Customer, type SalesInvoice, type InvoiceStatus, HELD_DIALOG_MS } from "@/lib/invoices/shared";
import { usePermissions } from "@/lib/auth/AuthContext";



import { Callout } from "@/components/ui/callout";
import { RowMenu } from "@/components/ui/row-menu";
import { Modal } from "@/components/ui/modal";
import { objectWithLists } from "@/lib/api/shape";
import { readOnlinePayment } from "@/lib/payments/onlinePayment";
import { RemindersSent } from "@/components/invoices/RemindersSent";
import { Button } from "@/components/ui/button";
import { EmptyStateAction, EmptyStateActions } from "@/components/ui/empty-state-action";
import { Input } from "@/components/ui/field";
import { formatDate, todayIstISO } from "@/lib/dates/format";
import dynamic from "next/dynamic";
import { Toast, type SalesTab } from "@/components/sales/salesShared";
import { statusWords } from "@/lib/text/statusWords";
import { usePaintedList } from "@/lib/cache/paintedList";
import { PaintedListNote } from "@/components/ui/painted-list-note";
import type { Body } from "@/lib/api/contract";

// Each is loaded only when it is opened (POST-A-133): it was part of the page's first load, whichever of them a person came for.
const SalesCycleTab = dynamic(() => import("@/components/sales/SalesCycleTab"), {
  ssr: false, loading: () => <LoadingRegion label="Opening the sales cycle"><SkeletonText lines={4} /></LoadingRegion>,
});
const OverdueInterestPanel = dynamic(() => import("@/components/sales/OverdueInterestPanel"), {
  ssr: false, loading: () => <LoadingRegion label="Opening overdue interest"><SkeletonText lines={4} /></LoadingRegion>,
});
const PostDatedChequesPanel = dynamic(() => import("@/components/banking/PostDatedChequesPanel"), {
  ssr: false, loading: () => <LoadingRegion label="Opening the cheques"><SkeletonText lines={4} /></LoadingRegion>,
});
const InvoiceLookPanel = dynamic(() => import("@/components/sales/InvoiceLookPanel"), {
  ssr: false, loading: () => <LoadingRegion label="Opening how invoices look"><SkeletonText lines={4} /></LoadingRegion>,
});
/** Every tab but the first two loads when it is opened (POST-A-133): their code is not part of the page's first load, and a
 * tab whose code is on its way says so, as every other read here does. */
const RecurringInvoices = dynamic(() => import("@/components/sales/RecurringInvoices"), {
  ssr: false, loading: () => <LoadingRegion label="Opening recurring invoices"><SkeletonText lines={4} /></LoadingRegion>,
});
const Customers = dynamic(() => import("@/components/sales/SalesCustomers"), {
  ssr: false, loading: () => <LoadingRegion label="Opening customers"><SkeletonText lines={4} /></LoadingRegion>,
});
const Receipts = dynamic(() => import("@/components/sales/SalesReceipts"), {
  ssr: false, loading: () => <LoadingRegion label="Opening receipts"><SkeletonText lines={4} /></LoadingRegion>,
});
const CreditNotes = dynamic(() => import("@/components/sales/SalesCreditNotes"), {
  ssr: false, loading: () => <LoadingRegion label="Opening credit notes"><SkeletonText lines={4} /></LoadingRegion>,
});
const SalesDebitNotes = dynamic(() => import("@/components/sales/SalesDebitNotesTab"), {
  ssr: false, loading: () => <LoadingRegion label="Opening debit notes"><SkeletonText lines={4} /></LoadingRegion>,
});
// ── Types ──────────────────────────────────────────────────────────────────

const TABS: { id: SalesTab; label: string }[] = [
  // SALES-21 — the cycle BEFORE the invoice. First, because that is the
  // order the documents are raised in.
  { id: "sales-cycle", label: "Quotes, Orders & Challans" },
  { id: "invoices", label: "Sales Invoices" },
  { id: "recurring", label: "Recurring" },
  { id: "customers", label: "Customers" },
  { id: "receipts", label: "Receipts" },
  { id: "credit-notes", label: "Credit Notes" },
  { id: "debit-notes", label: "Debit Notes" },
  // accounting-22 — what overdue customers owe in interest, as a worklist. Last: it
  // reads the invoices and receipts above it and posts nothing.
  { id: "interest", label: "Overdue Interest" },
  // accounting-21 — cheques received, dated ahead. A memorandum: nothing is in the
  // books until a due cheque is converted into a receipt.
  { id: "post-dated-cheques", label: "Post-dated Cheques" },
  { id: "invoice-look", label: "Invoice Look" },
];


// ── Helpers ────────────────────────────────────────────────────────────────

/** Money formatter — paise → ₹ string (CGST Act §15: all amounts in Indian rupees).
 * Delegates to the shared formatter; it preserves the sign, so a negative amount
 * (e.g. an over-credit) never renders as positive (audit M15). */



/** Format an ISO timestamp for display, or "—" when absent (shared formatter). */
const fmtDateTime = formatDateTime;

/**
 * Whether to surface the "Remind" affordance for an invoice. The authoritative
 * overdue/aging computation is server-side (collections sweep stores is_overdue);
 * the due-date fallback here is presentation-only so the button appears even
 * before the next sweep. The send itself is gated and re-validated by the backend
 * (it rejects anything not actually overdue), so no money logic lives here.
 */
function isOverdueForUi(inv: SalesInvoice): boolean {
  if (inv.status !== "issued" && inv.status !== "partially_paid") return false;
  if (outstandingOf(inv) <= 0) return false;
  if (inv.is_overdue) return true;
  if (inv.due_date) return inv.due_date < todayIstISO();
  return false;
}

/**
 * Open the GST tax-invoice PDF in a new tab. The endpoint requires a Bearer
 * token, so we fetch with auth and open a blob URL (a plain window.open would
 * drop the Authorization header). Backend-generated PDF — no logic here.
 */

/**
 * Compute GST on invoice lines (paise arithmetic only — never floating point).
 * CGST Act §9: CGST+SGST for intra-state, IGST for inter-state.
 */

// CGST Act Schedule — all notified rates

function LoadingSkeleton() {
  return (
    <LoadingRegion label="Loading sales" className="flex flex-col h-full overflow-hidden" noticeClassName="px-6">
      <div className="flex-shrink-0 px-4 sm:px-6 pt-5 pb-0">
        <Skeleton className="h-8 w-96 rounded-lg" />
      </div>
      <div className="flex-1 px-4 sm:px-6 pb-6 pt-4">
        <TableSkeleton cols={6} rows={5} />
      </div>
    </LoadingRegion>
  );
}

// ── Main Page ──────────────────────────────────────────────────────────────

export default function SalesPage() {
  const { clientId } = useClientNav();
  // ONE financial year for this page, owned by this page.
  //
  // It used to come from a selector in the client header, which meant the
  // Invoices tab's own period filter read "Last Financial Year (FY 2025-26)"
  // while the header above it read "FY 2026-27" — two controls, both correct,
  // describing different periods, over one table of rows. The pickers below
  // all write to this one value, so a tab can never disagree with the header
  // (there is none) or with another tab.
  const [financialYear, setFinancialYear] = useState(getCurrentFinancialYear());
  const [tab, setTab] = useState<SalesTab>("invoices");
  // On a phone the tab strip scrolls; keep the open tab in view (the strip moves, never the page).
  const tabStrip = useRef<HTMLDivElement>(null);
  useTabInView(tabStrip, tab);
  // ACC-22 — a ledger row's drill-through arrives as ?tab=<id>&doc=<uuid>. The
  // tab is validated against this screen's own TABS rather than trusted, and
  // the document id is passed down so the list can ring the row. Read in an
  // effect from window.location.search, the way ?cust= below already is: this
  // page is a static export, so nothing may touch `window` during render.
  const [openDoc, setOpenDoc] = useState<string | null>(null);
  // Reactive, not mount-only: a same-route drill-through (e.g. from the
  // ledger) changes only the query string and does not remount this page, so
  // reading window.location.search once on mount misses it — the tab stays
  // wherever it was and the address bar disagrees with the screen.
  // apex-sales-purchases-09: this used to depend on the whole useSearchParams()
  // OBJECT, whose reference changes on EVERY query-string write in this page —
  // opening a document, changing a filter, a cross-tab navigation — not only a
  // change to ?tab=. So any of those unrelated writes re-ran this effect, read
  // whatever ?tab= happened to still say (often stale — see navigateTo below)
  // and snapped the visible tab back to it. Depending on the PARAMETER VALUES
  // instead means the effect only re-fires when tab or doc actually changes.
  const tabDeepLinkParams = useSearchParams();
  const tabParam = tabDeepLinkParams.get("tab");
  const docParam = tabDeepLinkParams.get("doc");
  useEffect(() => {
    const { tab: t, doc } = openedAt(tabDeepLinkParams.toString());
    if (t && TABS.some((x) => x.id === t)) setTab(t as SalesTab);
    setOpenDoc(doc);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [tabParam, docParam]);
  // Customer statements are a report and open in Reports since 11-12-2026 (IST), the owner's decision that a report opens
  // there only: an old link or bookmark to this tab goes to the report.
  const statementsRouter = useRouter();
  useEffect(() => {
    if (tabParam === "statements" && clientId && clientId !== "_placeholder") {
      statementsRouter.replace(`/clients/${clientId}/reports?report=customer-statements`);
    }
  }, [tabParam, clientId, statementsRouter]);

  // Cross-tab navigation (e.g. Customers → "View Invoices" / "View Ledger").
  // The target customer is stashed in the URL (?cust=) and the tab switches;
  // the destination tab hydrates its customer filter from that param on mount.
  // The ?tab= param is set/deleted here too (matching selectTab below) so the
  // address bar never drifts from the visible tab — a stale ?tab= is exactly
  // what the effect above used to snap back to. ?doc= is transient to the tab
  // that opened it and is dropped on any navigation away from it.
  function navigateTo(target: SalesTab, custId?: string) {
    const p = new URLSearchParams(window.location.search);
    if (custId) p.set("cust", custId);
    if (target === "invoices") p.delete("tab"); else p.set("tab", target);
    p.delete("doc");
    p.delete("note"); // a note's address belongs to the list that opened it (POST-A-588)
    const qs = p.toString();
    window.history.replaceState(null, "", `${window.location.pathname}${qs ? `?${qs}` : ""}`);
    setTab(target);
  }

  // A manual tab click, unlike navigateTo above, never touched the URL, so a
  // refresh always landed back on the default tab even though the effect
  // above already restores ?tab= on load. Same window.history.replaceState
  // pattern as navigateTo — this page is a static export, so a real
  // navigation (router.push) would be a full reload rather than a state
  // change, and this only needs the address bar to agree with the screen.
  // "invoices" is the initial state (the tab a bare URL lands on), so it's
  // left off the URL rather than written as ?tab=invoices — the mount effect
  // above already falls back to it when no (or an unrecognised) tab param
  // is present.
  function selectTab(target: SalesTab) {
    const p = new URLSearchParams(window.location.search);
    if (target === "invoices") p.delete("tab");
    else p.set("tab", target);
    p.delete("doc");
    p.delete("note"); // a note's address belongs to the list that opened it (POST-A-588)
    const qs = p.toString();
    window.history.replaceState(null, "", `${window.location.pathname}${qs ? `?${qs}` : ""}`);
    setTab(target);
  }

  // accounting-22 — a prepared interest draft opens on the Invoices tab, ringed, the
  // way a ledger row's drill-through does: ?doc= is the one deep-link
  // convention, and the default tab is left off the URL.
  function openInvoice(invoiceId: string) {
    const p = new URLSearchParams(window.location.search);
    p.delete("tab");
    p.set("doc", invoiceId);
    window.history.replaceState(null, "", `${window.location.pathname}?${p.toString()}`);
    setOpenDoc(invoiceId);
    setTab("invoices");
  }

  if (!clientId || clientId === "_placeholder") return <LoadingSkeleton />;

  return (
    <div className="flex flex-col h-full overflow-hidden">
      {/* Sub-tab bar */}
      <div ref={tabStrip} className="flex-shrink-0 overflow-x-auto px-4 sm:px-6 pt-5 pb-0">
        <div className="flex gap-0.5 bg-ps-muted rounded-lg p-1 w-fit">
          {TABS.map((t) => (
            <button
              key={t.id} data-active={tab === t.id}
              onClick={() => selectTab(t.id)}
              className={`px-3 py-1.5 text-xs font-medium rounded-md transition-colors whitespace-nowrap ${
                tab === t.id
                  ? "bg-white text-ps-ink shadow-sm"
                  : "text-ps-label hover:text-ps-body"
              }`}
            >
              {t.label}
            </button>
          ))}
        </div>
      </div>

      <div className="flex-1 overflow-y-auto px-4 sm:px-6 pb-6 pt-4 min-h-0">
        {tab === "sales-cycle" && (
          <SalesCycleTab clientId={clientId} />
        )}
        {tab === "invoices" && (
          <>
            {/* POST-A-092: drafts already in the ledger and issued invoices with no entry. Says nothing when the books and the list agree. */}
            <UnfinishedInvoicesPanel clientId={clientId} onOpenInvoice={openInvoice} />
            <SalesInvoices clientId={clientId} financialYear={financialYear} onFinancialYearChange={setFinancialYear} openDoc={openDoc} />
          </>
        )}
        {tab === "recurring" && (
          <RecurringInvoices clientId={clientId} />
        )}
        {tab === "customers" && (
          <Customers clientId={clientId} onNavigate={navigateTo} />
        )}
        {tab === "receipts" && (
          <Receipts clientId={clientId} financialYear={financialYear} onFinancialYearChange={setFinancialYear} openDoc={openDoc} />
        )}
        {tab === "credit-notes" && (
          <CreditNotes clientId={clientId} financialYear={financialYear} onFinancialYearChange={setFinancialYear} openDoc={openDoc} />
        )}
        {tab === "debit-notes" && (
          <SalesDebitNotes clientId={clientId} financialYear={financialYear} onFinancialYearChange={setFinancialYear} openDoc={openDoc} />
        )}
        {tab === "interest" && (
          <OverdueInterestPanel clientId={clientId} onOpenInvoice={openInvoice} />
        )}
        {tab === "post-dated-cheques" && (
          <PostDatedChequesPanel clientId={clientId} direction="received" />
        )}
        {tab === "invoice-look" && <InvoiceLookPanel clientId={clientId} />}
      </div>
    </div>
  );
}

// ── Sales Invoices Tab ─────────────────────────────────────────────────────

function SalesInvoices({
  clientId,
  financialYear,
  onFinancialYearChange,
  openDoc,
}: {
  clientId: string;
  financialYear: string;
  onFinancialYearChange: (fy: string) => void;
  /** ACC-22 — the document a ledger drill-through arrived at, ringed in the
   *  table below. Null when the screen was opened any other way. */
  openDoc?: string | null;
}) {
  const [invoices, setInvoices] = useState<SalesInvoice[]>([]);
  const [customers, setCustomers] = useState<Customer[]>([]);
  // Voiding an issued invoice asks `accounting` `approve`, a Partner's alone, while deleting a draft asks `accounting`
  // `write`; the one bulk action did both for everyone and the voids came back refused (POST-A-455).
  const mayVoid = usePermissions().can("accounting", "approve");
  // Client's own Product/Service catalogue — only needed for the CSV import's
  // "resolve missing references" step (product_service column). The manual
  // editor loads this itself via ServiceCataloguePicker.
  const [services, setServices] = useState<ServiceCatalogueItem[]>([]);
  const [loading, setLoading] = useState(true);
  const router = useRouter();
  const [showImport, setShowImport] = useState(false);
  // Whether the file's rates include GST (POST-A-587). Before GST unless the person says otherwise.
  const [importRatesIncludeGst, setImportRatesIncludeGst] = useState(false);
  const [toast, setToast] = useState<{ msg: string; type: "success" | "error" | "warning" } | null>(null);
  const toastTimer = useRef<ReturnType<typeof setTimeout> | null>(null);
  const [sendModal, setSendModal] = useState<{ invoice: SalesInvoice; customerEmail: string | null } | null>(null);
  const [remindModal, setRemindModal] = useState<{ invoice: SalesInvoice; customerEmail: string | null } | null>(null);
  const [deliveryModal, setDeliveryModal] = useState<{ invoice: SalesInvoice; deliveries: InvoiceDelivery[] } | null>(null);
  const [paymentModal, setPaymentModal] = useState<SalesInvoice | null>(null);

  // Detail drawer (deep-linked via ?invoice=) / delete
  const [detailId, setDetailId] = useState<string | null>(null);
  const [deleteTarget, setDeleteTarget] = useState<SalesInvoice | null>(null);
  const [issuingId, setIssuingId] = useState<string | null>(null);
  // Row overflow menu — everything except the draft row's one-click "Issue"
  // lives here so the actions column reads as one button, not a strip of
  // mixed icon/text buttons. Anchored to the viewport (mirrors the Customers
  // tab's own menu below) since the table scrolls/clips an in-flow dropdown.
  const [menu, setMenu] = useState<({ id: string } & RowMenuPlace) | null>(null);
  function openMenuFor(e: React.MouseEvent, inv: SalesInvoice) {
    setMenu({ id: inv.id, ...rowMenuAt(e, 192) });
  }

  // FY / date-window selector that SCOPES THE SERVER QUERY (which rows load).
  // Client-side search/sort/status/amount/date filtering is owned by DataTable
  // below (persisted via persistKey). The FY window + customer scope stay here
  // (the FY selector renders in the table toolbar; the customer scope is also
  // seeded from ?cust= for cross-tab "View Invoices" navigation).
  const [customerFilter, setCustomerFilter] = useState<string>("all");
  const [periodMode, setPeriodMode] = useState<PeriodMode>("this_fy");
  const [customFrom, setCustomFrom] = useState("");
  const [customTo, setCustomTo] = useState("");

  // Summary stats
  const [stats, setStats] = useState({ outstanding: 0, issued: 0, paid: 0 });
  // True when the LAST invoice fetch failed (thrown OR a non-null PostgREST
  // error from selectAll, which never throws) rather than genuinely finding no
  // invoices — otherwise a failed load renders identically to an empty FY:
  // "No invoices" + ₹0 summary tiles (audit M17).
  const [loadFailed, setLoadFailed] = useState(false);

  // ── URL state: hydrate the FY window + customer scope once on mount, then
  // mirror them back. (Search/sort/filters now persist via the DataTable.) ───
  useEffect(() => {
    const p = new URLSearchParams(window.location.search);
    if (p.get("cust")) setCustomerFilter(p.get("cust")!);
    if (p.get("period")) setPeriodMode(p.get("period") as PeriodMode);
    if (p.get("from")) setCustomFrom(p.get("from")!);
    if (p.get("to")) setCustomTo(p.get("to")!);
    // Deep-link: ?invoice=<id> opens the View drawer directly (refresh-safe).
    if (p.get("invoice")) setDetailId(p.get("invoice"));
    // One-shot success feedback after the editor saves/issues/sends (Batch 3):
    // ?flash=<msg> → toast, then strip the param so a refresh doesn't repeat it.
    const flash = p.get("flash");
    if (flash) {
      // A flash that is a warning (the editor issued an invoice whose stock was not all recorded) is shown as one.
      showToast(flash, p.get("flashKind") === "warning" ? "warning" : "success");
      p.delete("flash");
      p.delete("flashKind");
      const qs = p.toString();
      window.history.replaceState(null, "", qs ? `${window.location.pathname}?${qs}` : window.location.pathname);
    }
  }, []);

  useEffect(() => {
    const p = new URLSearchParams(window.location.search);
    const set = (k: string, v: string, def: string) => (v && v !== def ? p.set(k, v) : p.delete(k));
    set("cust", customerFilter, "all");
    set("period", periodMode, "this_fy");
    set("from", periodMode === "custom" ? customFrom : "", "");
    set("to", periodMode === "custom" ? customTo : "", "");
    // Mirror the open detail drawer as ?invoice=<id> for deep-linking.
    if (detailId) p.set("invoice", detailId); else p.delete("invoice");
    const qs = p.toString();
    window.history.replaceState(null, "", qs ? `${window.location.pathname}?${qs}` : window.location.pathname);
  }, [customerFilter, periodMode, customFrom, customTo, detailId]);

  // The date window that scopes the server query (FY-aware).
  const range = useMemo(
    () => resolvePeriodRange(periodMode, financialYear, { from: customFrom, to: customTo }),
    [periodMode, customFrom, customTo, financialYear],
  );

  const { paintedFrom, read: readPainted } = usePaintedList();
  const load = useCallback(async () => {
    setLoading(true);
    setLoadFailed(false);
    // The period's invoices as they were last read are drawn at once and the real read always follows (POST-A-124). Any change this tab makes empties what
    // was remembered, so a list is never painted from before it.
    let latest = true; // a read overtaken by a later one leaves the flag to it
    try {
      const outcome = await readPainted(["invoices", clientId, range.start, range.end], async () => {
        const supabase = getSupabaseClient();
        const [{ data: invData, error: invError }, { data: custData }, { data: servicesData }] = await Promise.all([
          selectAll(() => supabase
            .from("client_sales_invoices")
            .select(
              "id, invoice_no, invoice_date, due_date, customer_id, taxable_amount_paise, total_gst_paise, total_paise, paid_paise, outstanding_paise, status, supply_state_code, is_interstate, is_overdue, days_overdue, reminder_count, last_reminded_at, customers(name)"
            )
            .eq("client_id", clientId)
            .is("deleted_at", null)
            .gte("invoice_date", range.start)
            .lte("invoice_date", range.end)
            .order("invoice_date", { ascending: false })
            .order("id")),
          selectAll(() => supabase
            .from("customers")
            .select("id, name, gstin, state_code, pan, tan, email, phone, city, state, opening_balance_paise, credit_days, is_active")
            .eq("client_id", clientId)
            .eq("is_active", true)
            .order("name")
            .order("id")),
          // Direct Supabase, not api.serviceCatalogue.list() — that endpoint's
          // relevance/recency ranking only matters for ServiceCataloguePicker's
          // typeahead; this list drives the CSV import's product_service
          // resolver, which just needs the WHOLE active catalogue (matches
          // purchases/page.tsx's identical direct fetch for the same purpose).
          selectAll(() => supabase
            .from("service_catalogue")
            .select("id, name, description, hsn_sac, gst_rate_bps, default_rate_paise, unit, kind, is_active")
            .eq("client_id", clientId)
            .eq("is_active", true)
            .order("name")
            .order("id")),
        ]);
        // selectAll swallows the PostgREST error into { data: [], error } and
        // never throws — surface it so a failed fetch isn't mistaken for an
        // empty period (audit M17). Only the invoice list drives this tab's
        // rows + summary; the customer/service pickers degrade independently.
        if (invError) throw invError;
        const mapped: SalesInvoice[] = ((invData ?? []) as unknown as Array<
          { id: string; invoice_no: string; invoice_date: string; due_date: string | null;
            customer_id: string; taxable_amount_paise: number; total_gst_paise: number;
            total_paise: number; paid_paise: number; outstanding_paise: number | null;
            status: string; supply_state_code: string | null;
            is_interstate: boolean; is_overdue: boolean | null; days_overdue: number | null;
            reminder_count: number | null; last_reminded_at: string | null;
            customers: { name: string } | null }
        >).map((r) => ({
          id: r.id,
          invoice_no: r.invoice_no,
          invoice_date: r.invoice_date,
          due_date: r.due_date,
          customer_id: r.customer_id,
          customer_name: r.customers?.name ?? "—",
          taxable_paise: r.taxable_amount_paise,
          gst_paise: r.total_gst_paise,
          total_paise: r.total_paise,
          paid_paise: r.paid_paise,
          outstanding_paise: r.outstanding_paise ?? undefined,
          status: r.status as InvoiceStatus,
          supply_state_code: r.supply_state_code,
          is_interstate: r.is_interstate,
          is_overdue: r.is_overdue ?? false,
          // A count of days LATE has no negative. The sweep wrote one for an
          // invoice not yet due until PRE-A-010 and nothing rewrote those rows,
          // so a stored -12 must not reach "(-12d overdue)" below (the server
          // clamps at the writer; this is the read-side backstop for old rows).
          days_overdue: Math.max(r.days_overdue ?? 0, 0),
          reminder_count: r.reminder_count ?? 0,
          last_reminded_at: r.last_reminded_at,
        }));
        return { invoices: mapped, customers: (custData as Customer[]) ?? [], services: (servicesData as ServiceCatalogueItem[]) ?? [] };
      }, ({ invoices: rows, customers: people, services: items }) => {
        setServices(items);
        setInvoices(rows);
        setCustomers(people);
        setLoading(false);

        // Summary. OUTSTANDING IS WHAT IS STILL OWING, not what was billed
        // (SALES-05): this summed the GROSS total of every issued and
        // partially-paid invoice, so ₹10,00,000 billed with ₹8,00,000 collected
        // and ₹50,000 credited read as ₹10,00,000 owing instead of ₹1,50,000, and
        // every partial payment made the tile worse. `outstanding_paise` is a
        // generated column (migration 278) — total + debit notes − paid −
        // credited — so it cannot drift from its parts the way a subtraction in
        // the browser did.
        //
        // Issued stays GROSS on purpose: it is "what was billed" for the
        // period, which is what the word means. Paid used to sum only the
        // GROSS total of FULLY paid invoices (apex-sales-purchases-08), so a
        // partially-paid invoice — real cash the client actually collected —
        // contributed nothing at all; it now sums the cash actually received
        // (`paid_paise`) across both paid and partially-paid invoices.
        let outstanding = 0, issued = 0, paid = 0;
        for (const inv of rows) {
          if (inv.status === "issued" || inv.status === "partially_paid") outstanding += outstandingOf(inv);
          if (inv.status === "issued" || inv.status === "partially_paid" || inv.status === "paid") issued += inv.total_paise;
          if (inv.status === "paid" || inv.status === "partially_paid") paid += inv.paid_paise ?? 0;
        }
        setStats({ outstanding, issued, paid });
      });
      latest = outcome.latest;
      if (!latest) return;
      if (outcome.error) {
        // Never leave the failure looking like an empty FY: clear the rows (unless the last list is up, which says it may not be current), drop
        // the ₹0 tiles behind the "—" placeholder, and flag the retry banner.
        if (!outcome.painted) {
          setInvoices([]);
          setStats({ outstanding: 0, issued: 0, paid: 0 });
        }
        setLoadFailed(true);
      }
    } finally {
      if (latest) setLoading(false);
    }
  }, [clientId, range, readPainted]);

  useEffect(() => { load(); }, [load]);

  // Customer scope is a toolbar control (also seeded from ?cust= for cross-tab
  // navigation), so it pre-filters the rows the DataTable then searches/sorts.
  const scoped = useMemo(
    () => (customerFilter === "all" ? invoices : invoices.filter((inv) => inv.customer_id === customerFilter)),
    [invoices, customerFilter],
  );

  async function issueInvoice(id: string) {
    if (issuingId) return; // already posting one — the button is disabled, but a
    // programmatic double-call (e.g. the detail drawer's onIssue) shouldn't race it.
    setIssuingId(id);
    try {
      // CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT
      const token = await getAuthToken();
      const result = await apiCall(`/api/sales-invoices/${id}/issue`, "POST", undefined, token, { timeoutMs: HELD_DIALOG_MS });
      if (!result.success) throw new Error(result.error ?? "Failed to issue invoice");
      // POST-A-092: the server says on this response when the invoice's stock effect was not all recorded.
      const issued = issuedMessage("Invoice issued successfully", result.data);
      showToast(issued.text, issued.type);
      load();
    } catch (err) {
      showToast(err instanceof Error ? err.message : "Error issuing invoice", "error");
    } finally {
      setIssuingId(null);
    }
  }

  function openEdit(inv: SalesInvoice) {
    // Navigate to the dedicated Edit route. Deliberately does NOT call
    // setDetailId(null) first: that state change re-runs the ?invoice=
    // URL-sync effect below (window.history.replaceState), which was racing
    // this router.push() and interrupting Next's in-flight background fetch
    // for the edit route's data — the fetch would reject, and with no
    // .catch() on the service worker's fallback path (see public/sw.js) that
    // became an uncaught error that silently aborted the navigation,
    // stranding the user back on the list. Leaving the drawer's own state
    // alone is harmless: navigating away unmounts this page (and the
    // drawer with it) regardless of whether detailId was ever cleared.
    router.push(editInvoiceHref(clientId, inv.id));
  }

  // Duplicate: QuickBooks-style — nothing is created server-side up front.
  // The source invoice is stashed (writeDuplicateSeed) and the New Invoice
  // route is opened; InvoiceEditor pre-fills its unsaved form from it (the
  // customer and line items, never the number/dates/payment state — those
  // start exactly like any other new invoice). The CA reviews, types their
  // own invoice number, and saves like normal; a colliding number surfaces
  // the SAME inline "already exists" error every manually-typed one does,
  // right there in the editor — never a surprise on a different screen.
  function handleDuplicate(inv: InvoiceDetail) {
    writeDuplicateSeed(inv);
    setDetailId(null);
    router.push(newInvoiceHref(clientId));
  }

  async function deleteInvoice(inv: SalesInvoice) {
    const token = await getAuthToken();
    const result = await apiCall(`/api/sales-invoices/${inv.id}`, "DELETE", undefined, token, { timeoutMs: HELD_DIALOG_MS });
    if (!result.success) throw new Error(result.error ?? "Failed to delete invoice");
    showToast(`Invoice ${inv.invoice_no} deleted`, "success");
    setDeleteTarget(null);
    load();
  }

  async function sendInvoice(inv: SalesInvoice, toEmail: string, isResend: boolean) {
    const token = await getAuthToken();
    const to = { to_email: toEmail || null };
    const result = isResend
      ? await apiCall(`/api/sales-invoices/${inv.id}/resend`, "POST", to satisfies Body<"POST /api/sales-invoices/{invoice_id}/resend">, token, { timeoutMs: HELD_DIALOG_MS })
      : await apiCall(`/api/sales-invoices/${inv.id}/send`, "POST", to satisfies Body<"POST /api/sales-invoices/{invoice_id}/send">, token, { timeoutMs: HELD_DIALOG_MS });
    if (!result.success) throw new Error(result.error ?? "Failed to send invoice");
    showToast(`Invoice ${inv.invoice_no} sent to ${toEmail}`, "success");
    setSendModal(null);
  }

  // Bulk "Delete / Void" — per row, does the CORRECT operation for its status:
  // a draft is truly deleted (DELETE, existing endpoint); anything issued is
  // VOIDED (POST .../cancel, existing endpoint) — that reverses the posted
  // journal but keeps the invoice number on record (CGST Rule 46(b): an
  // issued number must stay explainable, never just vanish). One warning
  // covers both, since from the CA's point of view it's the same "make this
  // invoice go away" action; only the mechanism differs underneath.
  async function bulkDeleteOrVoid(selected: SalesInvoice[]): Promise<boolean> {
    const token = await getAuthToken();
    let deleted = 0, voided = 0;
    const failures: string[] = [];
    await Promise.all(selected.map(async (inv) => {
      try {
        if (inv.status === "draft") {
          const result = await apiCall(`/api/sales-invoices/${inv.id}`, "DELETE", undefined, token);
          if (!result.success) throw new Error(result.error ?? "delete failed");
          deleted++;
        } else if (inv.status === "cancelled") {
          failures.push(`${inv.invoice_no}: already voided`);
        } else if (!mayVoid) {
          failures.push(`${inv.invoice_no}: voiding an issued invoice needs permission to approve accounting entries`);
        } else {
          const result = await apiCall(`/api/sales-invoices/${inv.id}/cancel`, "POST", undefined, token);
          if (!result.success) throw new Error(result.error ?? "void failed");
          voided++;
        }
      } catch (e) {
        failures.push(`${inv.invoice_no}: ${e instanceof Error ? e.message : "failed"}`);
      }
    }));
    const parts: string[] = [];
    if (deleted) parts.push(`${deleted} draft${deleted !== 1 ? "s" : ""} deleted`);
    if (voided) parts.push(`${voided} invoice${voided !== 1 ? "s" : ""} voided`);
    if (failures.length) parts.push(`${failures.length} failed (${failures.slice(0, 3).join("; ")}${failures.length > 3 ? "…" : ""})`);
    showToast(parts.join(", ") || "Nothing to do", failures.length ? "error" : "success");
    if (deleted || voided) load();
    return failures.length === 0;
  }

  // Bulk Send — same per-invoice guard as the single "Send" row action (no
  // sending a draft/cancelled invoice, and no email on file is a per-row
  // skip, not a hard stop for the rest of the batch).
  // Every email these two send carries a generated PDF, so they are the HEAVIEST
  // bulk actions on this screen — and this one ran an unbounded Promise.all
  // while bulkIssueInvoices, directly below, caps at 8 and its own comment says
  // why. Same cap here now, for the same reason.
  async function bulkSendInvoices(selected: SalesInvoice[]): Promise<boolean> {
    const token = await getAuthToken();
    const failures: string[] = [];
    const results = await mapWithConcurrency(selected, 8, async (inv): Promise<boolean> => {
      if (inv.status === "draft" || inv.status === "cancelled") {
        failures.push(`${inv.invoice_no}: cannot send a ${inv.status} invoice`);
        return false;
      }
      const cust = customers.find((c) => c.id === inv.customer_id);
      if (!cust?.email) {
        failures.push(`${inv.invoice_no}: no email on file`);
        return false;
      }
      try {
        const result = await apiCall(`/api/sales-invoices/${inv.id}/send`, "POST", { to_email: cust.email } satisfies Body<"POST /api/sales-invoices/{invoice_id}/send">, token);
        if (!result.success) throw new Error(result.error ?? "send failed");
        return true;
      } catch (e) {
        failures.push(`${inv.invoice_no}: ${e instanceof Error ? e.message : "failed"}`);
        return false;
      }
    });
    const sent = results.filter(Boolean).length;
    const summary = failures.length
      ? `${sent} sent, ${failures.length} failed (${failures.slice(0, 3).join("; ")}${failures.length > 3 ? "…" : ""})`
      : `${sent} invoice${sent !== 1 ? "s" : ""} sent`;
    showToast(summary, failures.length ? "error" : "success");
    return failures.length === 0;
  }

  // SALES-23's remaining half. The single-invoice reminder (openRemind, below)
  // has been the ONLY customer-facing sender with a real caller, so chasing a
  // month's overdue invoices meant opening the row menu once per invoice.
  //
  // MANUAL, NEVER A CADENCE. An automated customer-facing reminder run is an
  // owner decision already taken the other way — email is a feature and the CA
  // presses the button — so this is a bulk action on rows the CA selected and
  // nothing schedules it. The nightly collections job flags the practice's own
  // fee invoices internally and emails nobody (migration 405).
  //
  // Only OVERDUE invoices are sent: POST /remind re-validates that server-side
  // and 422s otherwise, so non-overdue rows are skipped HERE with a reason
  // rather than turned into a wall of 422s — the shape bulkIssueInvoices uses
  // for non-draft rows. isOverdueForUi is the same predicate the row menu uses
  // to decide whether to offer Remind at all, so what is offered in bulk and
  // what is offered per row cannot disagree.
  async function bulkRemindInvoices(selected: SalesInvoice[]): Promise<boolean> {
    const token = await getAuthToken();
    const overdue = selected.filter(isOverdueForUi);
    const skipped = selected.length - overdue.length;

    type RemindResult = { ok: true } | { ok: false; reason: string };
    const results: RemindResult[] = await mapWithConcurrency(overdue, 8, async (inv): Promise<RemindResult> => {
      const cust = customers.find((c) => c.id === inv.customer_id);
      if (!cust?.email) return { ok: false, reason: "no email on file" };
      try {
        const result = await apiCall(`/api/sales-invoices/${inv.id}/remind`, "POST", undefined, token);
        if (result.success) return { ok: true };
        return { ok: false, reason: result.error ?? "Failed to send reminder" };
      } catch (e) {
        return { ok: false, reason: e instanceof Error ? e.message : "Failed to send reminder" };
      }
    });

    const sent = results.filter((r) => r.ok).length;
    const failures = results.filter((r): r is { ok: false; reason: string } => !r.ok);

    if (sent > 0) load();   // reminder_count and last_reminded_at both move

    const parts: string[] = [];
    if (sent > 0) parts.push(`${sent} reminder${sent === 1 ? "" : "s"} sent`);
    if (skipped > 0) parts.push(`${skipped} skipped (not overdue)`);
    if (failures.length > 0) {
      const reasons = Array.from(new Set(failures.map((f) => f.reason)));
      parts.push(`${failures.length} failed (${reasons.join("; ")})`);
    }
    showToast(
      parts.length > 0 ? `${parts.join(", ")}.` : "No overdue invoices selected.",
      (skipped > 0 || failures.length > 0) ? "error" : "success",
    );
    return skipped === 0 && failures.length === 0;
  }

  // Bulk issue over the DataTable's selected rows. POST
  // /api/sales-invoices/{id}/issue is draft-only on the backend — loop per
  // row, at most 8 in flight at once (mapWithConcurrency) so a large import
  // batch doesn't exhaust the browser's connection pool the way an unbounded
  // Promise.all would (see the Purchase Bills tab's handleBulkReceive, the
  // pattern this mirrors). Non-draft rows are skipped client-side rather
  // than sent to the backend to 422.
  async function bulkIssueInvoices(selected: SalesInvoice[]): Promise<boolean> {
    const token = await getAuthToken();
    const draftRows = selected.filter((inv) => inv.status === "draft");
    const skipped = selected.length - draftRows.length;

    type IssueResult = { ok: true; data: unknown } | { ok: false; reason: string };
    const results: IssueResult[] = await mapWithConcurrency(draftRows, 8, async (inv): Promise<IssueResult> => {
      try {
        const result = await apiCall(`/api/sales-invoices/${inv.id}/issue`, "POST", undefined, token);
        if (result.success) return { ok: true, data: result.data };
        return { ok: false, reason: result.error ?? "Failed to issue invoice" };
      } catch (e) {
        return { ok: false, reason: e instanceof Error ? e.message : "Failed to issue invoice" };
      }
    });

    const issued = results.filter((r) => r.ok).length;
    const failures = results.filter((r): r is { ok: false; reason: string } => !r.ok);
    const failed = failures.length;

    if (issued > 0) load();

    const parts: string[] = [];
    if (issued > 0) parts.push(`${issued} issued`);
    if (skipped > 0) parts.push(`${skipped} skipped (not draft)`);
    if (failed > 0) {
      const reasons = Array.from(new Set(failures.map((f) => f.reason)));
      parts.push(`${failed} failed (${reasons.join("; ")})`);
    }
    // POST-A-092: an invoice that issued but did not record all of its stock effect is counted and one sentence is shown.
    const stock = bulkStockSentence(stockEffectSummary(results.flatMap((r) => (r.ok ? [r.data] : []))));
    const text = parts.length > 0 ? `${parts.join(", ")}.` : "No draft invoices selected.";
    showToast(stock ? `${text} ${stock}` : text, (skipped > 0 || failed > 0) ? "error" : stock ? "warning" : "success");
    return skipped === 0 && failed === 0;
  }

  function openSend(inv: SalesInvoice) {
    const cust = customers.find((c) => c.id === inv.customer_id);
    setSendModal({ invoice: inv, customerEmail: cust?.email ?? null });
  }

  function openRemind(inv: SalesInvoice) {
    const cust = customers.find((c) => c.id === inv.customer_id);
    setRemindModal({ invoice: inv, customerEmail: cust?.email ?? null });
  }

  // Manual overdue-payment reminder. Collections-only: the backend emails the
  // customer (invoice PDF attached) and records the send; it posts no journal
  // and re-validates that the invoice is actually overdue. Throws on failure so
  // the modal surfaces the error; reloads to refresh reminder_count on success.
  async function remindInvoice(inv: SalesInvoice) {
    const token = await getAuthToken();
    const result = await apiCall(`/api/sales-invoices/${inv.id}/remind`, "POST", undefined, token, { timeoutMs: HELD_DIALOG_MS });
    if (!result.success) throw new Error(result.error ?? "Failed to send reminder");
    showToast(`Payment reminder sent for ${inv.invoice_no}`, "success");
    setRemindModal(null);
    load();
  }

  async function loadAndShowDeliveries(inv: SalesInvoice) {
    try {
      const token = await getAuthToken();
      const result = await apiGet(`/api/sales-invoices/${inv.id}/deliveries`, token);
      const deliveries = (result.data as InvoiceDelivery[]) ?? [];
      setDeliveryModal({ invoice: inv, deliveries });
    } catch {
      showToast("Failed to load delivery history", "error");
    }
  }

  function showToast(msg: string, type: "success" | "error" | "warning") {
    setToast({ msg, type });
    // A warning carries a sentence to read (what stock did not record), so it stays longer than a confirmation. The previous
    // toast's timer is cleared, or it would wipe this one when it fires.
    if (toastTimer.current) clearTimeout(toastTimer.current);
    toastTimer.current = setTimeout(() => setToast(null), type === "warning" ? 15000 : 4000);
  }

  /**
   * Bulk-import handler for the CSV/XLSX modal. Maps flat rows → grouped invoices
   * via the pure buildSalesInvoices() mapper, then creates them all in ONE request
   * via /api/sales-invoices/bulk (same _create_invoice_core logic the manual form's
   * single-create endpoint uses — no parallel invoice logic, just no per-row network
   * round-trip). Returns a per-invoice success/error report.
   */
  async function handleImport(rows: ImportRow[]): Promise<{ imported: number; errors: string[]; notes?: string[] }> {
    const { invoices: built, errors } = buildSalesInvoices(rows, clientId, customers, services);
    if (built.length === 0) return { imported: 0, errors };
    const token = await getAuthToken();

    let imported = 0;
    const notes: string[] = [];
    const result = await apiCall("/api/sales-invoices/bulk", "POST", { invoices: built, rates_include_gst: importRatesIncludeGst } satisfies Body<"POST /api/sales-invoices/bulk">, token);
    if (result.success) {
      const data = result.data as {
        created: { invoice_no: string; lines?: unknown[] }[];
        errors: { invoice_no: string; error: string }[];
        notes?: { invoice_no: string; note: string }[];
      };
      for (const n of data.notes ?? []) notes.push(n.note);
      for (const inv of data.created) {
        imported += Array.isArray(inv.lines) ? inv.lines.length : 0; // count line-rows so the totals match the upload
      }
      for (const e of data.errors) {
        errors.push(`Invoice "${e.invoice_no}": ${e.error}`);
      }
    } else {
      errors.push(result.error ?? "Bulk import failed");
    }

    if (imported > 0) load();
    return { imported, errors, notes };
  }

  // "Resolve missing references" step (Sales Invoice Import Alignment) — a row
  // naming a customer or product/service that doesn't exist yet for this
  // client gets a "+ Add" action opening the SAME creation dialog the rest of
  // the app uses, right inside the import modal. Fresh closures over
  // customers/services every render, so a newly-created record immediately
  // drops out of the "missing" list — see ReferenceResolver's contract.
  const importResolvers: ReferenceResolver[] = [
    {
      column: "customer",
      label: "Customers",
      isKnown: (name) => customers.some((c) => c.name.trim().toLowerCase() === name.trim().toLowerCase()),
      renderCreate: (name, onDone) => (
        <LazyCustomerFormModal
          clientId={clientId}
          existing={null}
          seedName={name}
          onClose={onDone}
          onSaved={(customer) => { setCustomers((prev) => [...prev, customer]); onDone(); }}
        />
      ),
    },
    {
      column: "product_service",
      label: "Products & Services",
      isKnown: (name) => services.some((s) => s.name.trim().toLowerCase() === name.trim().toLowerCase()),
      renderCreate: (name, onDone) => (
        <LazyProductServiceFormModal
          clientId={clientId}
          existing={null}
          seedName={name}
          onClose={onDone}
          onSaved={(item) => { setServices((prev) => [...prev, item]); onDone(); }}
          onError={(msg) => showToast(msg, "error")}
          onNotice={(msg) => showToast(msg, "warning")}
        />
      ),
    },
  ];

  // ── DataTable columns / filters (client-side over the loaded FY window) ────
  const columns: Column<SalesInvoice>[] = useMemo(() => [
    { key: "invoice_no", header: "Invoice No", accessor: (i) => i.invoice_no, searchable: true, sortable: true, sticky: true, hideable: false,
      render: (i) => <span className="font-mono font-medium text-ps-ink">{i.invoice_no}</span> },
    { key: "invoice_date", header: "Date", accessor: (i) => i.invoice_date, sortable: true,
      render: (i) => <span className="text-ps-label whitespace-nowrap">{formatDate(i.invoice_date)}</span> },
    { key: "customer_name", header: "Customer", accessor: (i) => i.customer_name ?? "", searchable: true,
      render: (i) => <span className="text-ps-body">{i.customer_name}</span> },
    { key: "taxable_paise", header: "Taxable", accessor: (i) => i.taxable_paise, align: "right", exportValue: (i) => formatPaise(i.taxable_paise),
      render: (i) => <span className="font-mono text-ps-body">{fmt(i.taxable_paise)}</span> },
    { key: "gst_paise", header: "GST", accessor: (i) => i.gst_paise, align: "right", exportValue: (i) => formatPaise(i.gst_paise),
      render: (i) => <span className="font-mono text-ps-body">{fmt(i.gst_paise)}</span> },
    { key: "total_paise", header: "Total", accessor: (i) => i.total_paise, sortable: true, align: "right", exportValue: (i) => formatPaise(i.total_paise),
      render: (i) => <span className="font-mono font-semibold text-ps-ink">{fmt(i.total_paise)}</span> },
    // WHAT THE INVOICE STILL OWES (SALES-26). The list showed Total and
    // nothing else, so the one question a CA asks of a sales register — "who
    // owes me what" — could not be answered from it: a ₹5,00,000 invoice with
    // ₹4,90,000 received looked identical to an untouched one. Migration 278
    // made `outstanding_paise` a GENERATED column (total + debit notes − paid −
    // credited) precisely so this would cost nothing; no sales screen read it.
    { key: "outstanding_paise", header: "Balance", accessor: (i) => i.outstanding_paise ?? 0,
      sortable: true, align: "right",
      exportValue: (i) => formatPaise(i.outstanding_paise ?? 0),
      render: (i) => {
        const bal = i.outstanding_paise ?? 0;
        return (
          <span className={`font-mono ${bal > 0
            ? (isOverdueForUi(i) ? "text-state-problem font-semibold" : "text-ps-ink")
            : "text-ps-hint"}`}>
            {bal > 0 ? fmt(bal) : "—"}
          </span>
        );
      } },
    { key: "due_date", header: "Due", accessor: (i) => i.due_date ?? "", sortable: true,
      render: (i) => (
        <span className={`whitespace-nowrap ${isOverdueForUi(i) ? "text-state-problem font-medium" : "text-ps-label"}`}>
          {formatDate(i.due_date)}
          {isOverdueForUi(i) && (i.days_overdue ?? 0) > 0 ? <span className="ml-1 text-3xs">({i.days_overdue}d)</span> : null}
        </span>
      ) },
    { key: "status", header: "Status", accessor: (i) => i.status, sortable: true,
      render: (i) => (
        <span className={`px-1.5 py-0.5 rounded-full text-3xs font-medium ${STATUS_BADGE[i.status] ?? "bg-ps-muted text-ps-label"}`}>
          {i.status.replace("_", " ")}
        </span>
      ) },
  ], []);

  const filters: FilterDef<SalesInvoice>[] = useMemo(() => [
    { key: "status", label: "Status", type: "select", accessor: (i) => i.status, options: [
      { value: "draft", label: "Draft" },
      { value: "issued", label: "Issued" },
      { value: "partially_paid", label: "Partially paid" },
      { value: "paid", label: "Paid" },
      { value: "cancelled", label: "Cancelled" },
    ] },
    { key: "invoice_date", label: "Invoice date", type: "dateRange", accessor: (i) => i.invoice_date },
    { key: "total_paise", label: "Total", type: "amountRange", accessor: (i) => i.total_paise },
  ], []);

  return (
    <div className="space-y-4 max-w-ps-data mx-auto">
      {toast && <Toast msg={toast.msg} type={toast.type} />}

      {sendModal && (
        <SendInvoiceModal
          invoice={sendModal.invoice}
          defaultEmail={sendModal.customerEmail}
          onSend={(email) => sendInvoice(sendModal.invoice, email, false)}
          onClose={() => setSendModal(null)}
        />
      )}

      {remindModal && (
        <RemindInvoiceModal
          invoice={remindModal.invoice}
          customerEmail={remindModal.customerEmail}
          onConfirm={() => remindInvoice(remindModal.invoice)}
          onClose={() => setRemindModal(null)}
        />
      )}

      {deliveryModal && (
        <DeliveryHistoryModal
          invoice={deliveryModal.invoice}
          deliveries={deliveryModal.deliveries}
          onResend={(email) => {
            setDeliveryModal(null);
            setSendModal({ invoice: deliveryModal.invoice, customerEmail: email || null });
          }}
          onClose={() => setDeliveryModal(null)}
        />
      )}

      {deleteTarget && (
        <DeleteInvoiceModal
          invoice={deleteTarget}
          onConfirm={() => deleteInvoice(deleteTarget)}
          onClose={() => setDeleteTarget(null)}
        />
      )}

      {paymentModal && (
        <PaymentLinkModal invoice={paymentModal} onClose={() => setPaymentModal(null)} />
      )}

      {detailId && (
        <LazyInvoiceViewDrawer
          invoiceId={detailId}
          clientId={clientId}
          onClose={() => setDetailId(null)}
          onEdit={(inv) => openEdit(inv)}
          onIssue={(id) => { setDetailId(null); return issueInvoice(id); }}
          onSend={(inv) => { setDetailId(null); openSend(inv); }}
          onDelete={(inv) => { setDetailId(null); setDeleteTarget(inv); }}
          onDuplicate={(inv) => handleDuplicate(inv)}
          onPaymentLink={(inv) => setPaymentModal(inv)}
          onChanged={load}
          onToast={showToast}
        />
      )}

      {/* Summary cards: stacked on a phone, where three abreast left each figure wider than its tile (POST-A-131). */}
      <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
        {/* The query is scoped to the selected period (invoice_date between
            range.from and range.to), so these tiles are the PERIOD's figures
            and not the client's whole receivable/turnover. The label used to
            say "This FY" unconditionally (apex-sales-purchases-08), so
            picking "All Time" or "Last FY" still showed a tile headed "This
            FY" over the figure for whatever period was actually selected —
            wrong twice, once by omission and once by name. */}
        <SummaryCard label={`Outstanding — ${periodOptionLabel(periodMode, financialYear)}`} value={loadFailed ? "—" : fmt(stats.outstanding)} color="amber" />
        <SummaryCard label={`Issued — ${periodOptionLabel(periodMode, financialYear)}`} value={loadFailed ? "—" : fmt(stats.issued)} color="blue" />
        <SummaryCard label={`Paid — ${periodOptionLabel(periodMode, financialYear)}`} value={loadFailed ? "—" : fmt(stats.paid)} color="green" />
      </div>

      {/* Header */}
      <div className="flex items-center justify-between">
        <p className="text-xs font-semibold text-ps-body">
          {invoices.length} invoice{invoices.length !== 1 ? "s" : ""} in this period
        </p>
        <div className="flex gap-2">
          <button
            onClick={() => setShowImport(true)}
            className="flex items-center gap-1.5 text-xs border border-ps-border text-ps-label px-3 py-1.5 rounded-lg hover:bg-ps-bg"
          >
            <Upload size={12} /> Import
          </button>
          <Link href={newInvoiceHref(clientId)}
            className="flex items-center gap-1.5 text-xs bg-gold text-brand-dark px-3 py-1.5 rounded-lg hover:bg-gold-hover">
            <Plus size={12} /> New Invoice
          </Link>
        </div>
      </div>

      {/* Bulk import (CSV / XLSX) — reuses the existing create endpoint */}
      {showImport && (
        <CsvImportModal
          title="Import Sales Invoices"
          columns={SALES_INVOICE_IMPORT_COLUMNS}
          templateFilename="sales-invoices-template.csv"
          onImport={handleImport}
          onClose={() => setShowImport(false)}
          resolvers={importResolvers}
          uploadOptions={<RatesIncludeGstChoice id="sales-import-rates" value={importRatesIncludeGst} onChange={setImportRatesIncludeGst} kind="invoice" />}
        />
      )}

      {/* Row overflow menu — View/Edit/Delete/Send/Remind/Deliveries/Pay link,
          everything except a draft's own visible "Issue" button. */}
      {menu && (() => {
        const inv = scoped.find((x) => x.id === menu.id);
        if (!inv) return null;
        return (
          <RowMenu place={menu} widthClass="w-48" onClose={() => setMenu(null)}>
              <button onClick={() => { setMenu(null); setDetailId(inv.id); }}
                className="w-full flex items-center gap-2 px-3 py-2 text-left hover:bg-ps-bg text-ps-body">
                <Eye size={13} /> View details
              </button>
              {inv.status === "draft" && (
                <>
                  <button onClick={() => { setMenu(null); openEdit(inv); }}
                    className="w-full flex items-center gap-2 px-3 py-2 text-left hover:bg-ps-bg text-ps-body">
                    <Pencil size={13} /> Edit draft
                  </button>
                  <div className="my-1 border-t border-ps-border" />
                  <button onClick={() => { setMenu(null); setDeleteTarget(inv); }}
                    className="w-full flex items-center gap-2 px-3 py-2 text-left hover:bg-state-problem-hover text-state-problem">
                    <Trash2 size={13} /> Delete draft
                  </button>
                </>
              )}
              {inv.status !== "draft" && inv.status !== "cancelled" && (
                <>
                  {/* Row-menu parity with Purchases' own "Edit" entry (shown for
                      every non-cancelled status there) — this was missing here,
                      leaving no way to reach the locked editor's soft-field edits
                      (reference, notes, terms, due date, line units) except via
                      the drawer's own "Edit Details" button. */}
                  <button onClick={() => { setMenu(null); openEdit(inv); }}
                    className="w-full flex items-center gap-2 px-3 py-2 text-left hover:bg-ps-bg text-ps-body">
                    <Pencil size={13} /> Edit Details
                  </button>
                  <button onClick={() => { setMenu(null); openSend(inv); }}
                    className="w-full flex items-center gap-2 px-3 py-2 text-left hover:bg-ps-bg text-ps-body">
                    <Send size={13} /> Send
                  </button>
                  {isOverdueForUi(inv) && (
                    <button
                      onClick={() => { setMenu(null); openRemind(inv); }}
                      title={inv.last_reminded_at
                        ? `Last reminded ${fmtDateTime(inv.last_reminded_at)} · ${inv.reminder_count ?? 0} sent`
                        : "Send an overdue-payment reminder"}
                      className="w-full flex items-center gap-2 px-3 py-2 text-left hover:bg-ps-bg text-state-attention"
                    >
                      <AlertTriangle size={13} /> Remind{inv.reminder_count ? ` (${inv.reminder_count})` : ""}
                    </button>
                  )}
                  <button onClick={() => { setMenu(null); loadAndShowDeliveries(inv); }}
                    className="w-full flex items-center gap-2 px-3 py-2 text-left hover:bg-ps-bg text-ps-body">
                    <Clock size={13} /> Delivery history
                  </button>
                  {(inv.status === "issued" || inv.status === "partially_paid") && (
                    <button onClick={() => { setMenu(null); setPaymentModal(inv); }}
                      className="w-full flex items-center gap-2 px-3 py-2 text-left hover:bg-ps-bg text-ps-body">
                      <CreditCard size={13} /> Pay link
                    </button>
                  )}
                </>
              )}
          </RowMenu>
        );
      })()}

      <PaintedListNote from={paintedFrom} failed={loadFailed} />
      {/* Table — shared DataTable (search, sort, filters, pagination, export, prefs) */}
      <DataTable
        data={scoped}
        columns={columns}
        filters={filters}
        getRowId={(i) => i.id}
        highlightRowId={openDoc ?? null}
        loading={loading}
        onRefresh={load}
        searchPlaceholder="Search invoice no. or customer…"
        initialSort={{ key: "invoice_date", dir: "desc" }}
        exportFilename="sales-invoices"
        persistKey="sales.invoices"
        emptyTitle="No invoices in this period"
        emptyDescription="Nothing is dated in this period. Raise an invoice, or bring in the ones you already have from a CSV file or a Tally export."
        emptyAction={
          <EmptyStateActions>
            <EmptyStateAction requires={["accounting", "write"]} icon={<Plus size={14} />} label="New Invoice"
              href={newInvoiceHref(clientId)} />
            <EmptyStateAction requires={["accounting", "write"]} variant="secondary" icon={<Upload size={14} />} label="Import from CSV"
              onClick={() => setShowImport(true)} />
            <EmptyStateAction requires={["accounting", "approve"]} variant="secondary" label="Migrate from Tally" href="/migration" />
          </EmptyStateActions>
        }
        error={loadFailed ? "Couldn't load invoices — the request failed or timed out." : null}
        onRetry={load}
        onRowClick={(inv) => setDetailId(inv.id)}
        // The invoice's own address (POST-A-588): a middle-click or a Ctrl-click opens its drawer in a new tab.
        rowHref={(inv) => invoiceDrawerHref(clientId, inv.id)}
        bulkActions={[
          {
            id: "issue",
            label: "Issue draft(s)",
            icon: <CheckCircle size={13} />,
            confirm: "Issue the selected draft invoices? This posts a journal entry for each and cannot be undone.",
            run: bulkIssueInvoices,
          },
          mayVoid ? {
            id: "delete-void",
            label: "Delete / Void",
            icon: <Trash2 size={13} />,
            variant: "danger",
            confirm: "Delete the selected draft invoices and void the selected issued invoices? Voiding reverses the accounting entry but keeps the invoice number on record. This cannot be undone.",
            run: bulkDeleteOrVoid,
          } : {
            id: "delete-void",
            label: "Delete draft(s)",
            icon: <Trash2 size={13} />,
            variant: "danger",
            appliesTo: (rows: SalesInvoice[]) => rows.some((r) => r.status === "draft"),
            confirm: "Delete the selected draft invoices? Voiding an issued invoice needs permission to approve accounting entries, so any issued invoice in the selection is left as it is.",
            run: bulkDeleteOrVoid,
          },
          {
            id: "send",
            label: "Send",
            icon: <Send size={13} />,
            confirm: "Email the selected invoices to their customers?",
            run: bulkSendInvoices,
          },
          {
            id: "remind",
            label: "Remind",
            icon: <AlertTriangle size={13} />,
            // Names the escalation, because the tone of each email depends on
            // how many that customer has already had: the third and later read
            // as a final demand (email_service.send_payment_reminder_to_customer).
            confirm: "Email an overdue-payment reminder to the customers of the selected invoices? "
              + "Invoices that are not overdue are skipped. Each customer's third and later reminder "
              + "is worded as a final notice.",
            run: bulkRemindInvoices,
          },
          exportSelectedAction("sales-invoices-selected.csv", columns),
        ]}
        toolbarExtra={
          <div className="flex flex-wrap items-center gap-2">
            <div className="w-[180px]">
              <CustomerLookup
                customers={customers}
                value={customerFilter === "all" ? "" : customerFilter}
                onChange={(id) => setCustomerFilter(id || "all")}
                clearable
                size="sm"
                placeholder="All customers"
                ariaLabel="Filter by customer"
              />
            </div>
            <PeriodPicker
              mode={periodMode}
              onModeChange={setPeriodMode}
              financialYear={financialYear}
              onFinancialYearChange={onFinancialYearChange}
              customFrom={customFrom}
              customTo={customTo}
              onCustomFromChange={setCustomFrom}
              onCustomToChange={setCustomTo}
              ariaLabel="Date range"
            />
          </div>
        }
        rowActions={(inv) => (
          <div className="flex items-center justify-end gap-2">
            {inv.status === "draft" && (
              <Button variant="plain" size="none" spinner={false}
                onClick={() => issueInvoice(inv.id)}
                disabled={issuingId === inv.id}
                className="text-xs text-link hover:underline flex items-center gap-1 disabled:opacity-50 disabled:no-underline"
              >
                {issuingId === inv.id ? <Loader2 size={11} className="animate-spin" /> : <CheckCircle size={11} />} Issue
              </Button>
            )}
            <button
              onClick={(e) => openMenuFor(e, inv)}
              aria-haspopup="true" aria-expanded={menu?.id === inv.id}
              aria-label={`Actions for invoice ${inv.invoice_no}`}
              className="p-1 rounded hover:bg-ps-muted text-ps-label"
            >
              <MoreHorizontal size={16} />
            </button>
          </div>
        )}
      />
    </div>
  );
}

// ── Online Payment Link Modal (Phase 4.6) ──────────────────────────────────
// Generate / copy / send a hosted payment link and view payment history for an
// invoice. Pure presentation: outstanding, links and payments come from the
// server; the gateway never touches accounting (a verified capture creates the
// receipt server-side through the existing receipt engine).
//
// WHETHER A LINK MAY BE MADE IS THE SERVER'S ANSWER (PRE-B-002 part 2). `online_payment` says if a real gateway is
// set up and carries the words for when it is not ("Online payment is coming soon. ..."), `can_pay_online` says
// whether THIS invoice is one a link may be made for, and a link the server cannot stand behind arrives with no
// address and a `note`. Until a gateway is set up the modal shows the reason and offers no Generate, Copy or
// Email: the server refuses those calls with the same words in any case.

/** `displayed_status` is what the link is NOW, served by the API: a link still waiting to be paid whose expiry has passed reads "expired",
 *  because nothing stores that word. The stored `status` stands when the server sent none. */
interface PaymentLinkRow { id: string; short_url: string | null; amount_paise: number; status: string; displayed_status?: string; provider: string; created_at?: string; note?: string | null }
interface CustomerPaymentRow { id: string; amount_paise: number; status: string; provider: string; provider_payment_id: string | null; receipt_id: string | null; created_at?: string }
interface PaymentHistory {
  outstanding_paise: number; links: PaymentLinkRow[]; payments: CustomerPaymentRow[];
  online_payment?: unknown; can_pay_online?: boolean;
}

const PAY_STATUS_BADGE: Record<string, string> = {
  created: "bg-ps-muted text-ps-label", active: "bg-state-working-surface text-state-working",
  paid: "bg-state-ready-surface text-state-ready", captured: "bg-state-ready-surface text-state-ready",
  authorized: "bg-state-attention-surface text-state-attention", failed: "bg-state-problem-surface text-state-problem",
  refunded: "bg-state-done-surface text-state-done", expired: "bg-ps-muted text-ps-label",
  cancelled: "bg-state-done-surface text-state-done",
};

function PaymentLinkModal({ invoice, onClose }: { invoice: SalesInvoice; onClose: () => void }) {
  const [hist, setHist] = useState<PaymentHistory | null>(null);
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState<{ text: string; type: "success" | "error" } | null>(null);

  const load = useCallback(async () => {
    try {
      const token = await getAuthToken();
      const res = await apiGet(`/api/payments?invoice_id=${invoice.id}`, token);
      if (res.success) setHist(objectWithLists<PaymentHistory>(res.data, "links", "payments"));
      else setMsg({ text: res.error ?? "Could not load payments", type: "error" });
    } catch {
      setMsg({ text: "Could not load payments", type: "error" });
    }
  }, [invoice.id]);
  useEffect(() => { load(); }, [load]);

  // The server's answers, read once. Anything that is not clearly `available: true` means no control is offered.
  const online = readOnlinePayment(hist?.online_payment);
  const gatewayOn = online?.available === true;
  const canGenerate = gatewayOn && hist?.can_pay_online === true;

  async function generate() {
    // Held while the WRITE is out and let go when it returns; the re-read that follows is not a write (POST-A-395).
    setBusy(true); setMsg(null);
    let made = false;
    try {
      const token = await getAuthToken();
      const res = await apiCall("/api/payments/links", "POST", { invoice_id: invoice.id } satisfies Body<"POST /api/payments/links">, token, { timeoutMs: HELD_DIALOG_MS });
      if (!res.success) throw new Error(res.error ?? "Could not create link");
      setMsg({ text: "Payment link ready", type: "success" });
      made = true;
    } catch (e) { setMsg({ text: e instanceof Error ? e.message : "Could not create link", type: "error" }); }
    finally { setBusy(false); }
    if (made) await load();
  }

  async function copy(url: string | null) {
    if (!url) return;
    try { await navigator.clipboard.writeText(url); setMsg({ text: "Link copied to clipboard", type: "success" }); }
    catch { setMsg({ text: "Copy failed — select the link and copy manually", type: "error" }); }
  }

  async function send(linkId: string) {
    setBusy(true); setMsg(null);
    try {
      const token = await getAuthToken();
      const res = await apiCall(`/api/payments/links/${linkId}/send`, "POST", undefined, token, { timeoutMs: HELD_DIALOG_MS });
      if (!res.success) throw new Error(res.error ?? "Could not send");
      const d = res.data as { sent: boolean; to: string };
      setMsg({ text: d.sent ? `Payment link emailed to ${d.to}` : "Email not sent (check customer email / mail config)", type: d.sent ? "success" : "error" });
    } catch (e) { setMsg({ text: e instanceof Error ? e.message : "Could not send", type: "error" }); }
    finally { setBusy(false); }
  }

  return (
    <Modal title={`Online Payment · ${invoice.invoice_no}`} maxWidthClass="max-w-lg" onClose={() => { if (!busy) onClose(); }}>
        {gatewayOn && (
          <p className="text-2xs text-ps-hint mb-4">
            A verified payment posts a receipt automatically through the standard receipt workflow — no manual entry.
          </p>
        )}

        {msg && (
          <div className={`rounded-lg px-3 py-2 text-xs mb-3 ${msg.type === "success" ? "bg-state-ready-surface text-state-ready border border-state-ready-border" : "bg-state-problem-surface text-state-problem border border-state-problem-border"}`}>
            {msg.text}
          </div>
        )}

        <div className="flex items-center justify-between rounded-lg bg-ps-bg border border-ps-border px-3 py-2.5 mb-4">
          <div>
            <p className="text-3xs uppercase tracking-wide text-ps-hint">Outstanding</p>
            <p className="text-base font-semibold text-ps-ink font-mono">{hist ? fmt(hist.outstanding_paise) : "…"}</p>
          </div>
          {gatewayOn && (
            <Button variant="plain" size="none" onClick={generate} disabled={busy || !canGenerate || (hist?.outstanding_paise ?? 0) <= 0}
              className="flex items-center gap-1.5 text-xs bg-gold text-brand-dark px-3 py-2 rounded-lg hover:bg-gold-hover disabled:opacity-50">
              <CreditCard size={13} /> Generate Payment Link
            </Button>
          )}
        </div>

        {/* Not available: the server's headline and reason, once, in place of the buttons it replaces. */}
        {online && !gatewayOn && (
          <div className="mb-4">
            <Callout tone="note">
              <p className="font-medium">{[online.headline, online.reason].filter(Boolean).join(" ")}</p>
              {online.settings_to_check && online.settings_to_check.length > 0 && (
                <p className="mt-1">Settings to check: {online.settings_to_check.join(", ")}.</p>
              )}
            </Callout>
          </div>
        )}

        {/* Links */}
        <p className="text-2xs font-semibold text-ps-label uppercase tracking-wide mb-2">Payment Links</p>
        {!hist ? (
          <TransactionListSkeleton rows={2} />
        ) : hist.links.length === 0 ? (
          <p className="text-xs text-ps-hint mb-4">No payment links yet.</p>
        ) : (
          <div className="space-y-2 mb-4">
            {hist.links.map((l) => (
              <div key={l.id} className="border border-ps-border rounded-lg p-2.5 text-xs">
                <div className="flex items-center justify-between gap-2">
                  <span className="font-mono text-ps-body truncate">{l.short_url ?? "—"}</span>
                  <span className={`px-1.5 py-0.5 rounded-full text-3xs font-medium ${PAY_STATUS_BADGE[l.displayed_status ?? l.status] ?? "bg-ps-muted text-ps-label"}`}>{l.displayed_status ?? l.status}</span>
                </div>
                {/* A link the server cannot stand behind has no address and says why (`note`). */}
                {l.note && <p className="mt-1 text-2xs text-ps-hint">{l.note}</p>}
                <div className="flex items-center justify-between mt-1.5">
                  <span className="font-mono text-ps-label">{fmt(l.amount_paise)}</span>
                  {gatewayOn && l.short_url && (l.displayed_status ?? l.status) !== "expired" && (
                    <div className="flex items-center gap-3">
                      <button onClick={() => copy(l.short_url)} className="text-ps-label hover:text-brand flex items-center gap-1"><Copy size={11} /> Copy</button>
                      <Button variant="plain" size="none" onClick={() => send(l.id)} disabled={busy} className="text-brand hover:underline flex items-center gap-1 disabled:opacity-50"><Send size={11} /> Email</Button>
                    </div>
                  )}
                </div>
              </div>
            ))}
          </div>
        )}

        {/* Payment history / timeline */}
        <p className="text-2xs font-semibold text-ps-label uppercase tracking-wide mb-2">Payment History</p>
        {!hist || (hist.payments ?? []).length === 0 ? (
          <p className="text-xs text-ps-hint">No payments recorded yet.</p>
        ) : (
          <div className="space-y-2">
            {hist.payments.map((p) => (
              <div key={p.id} className="flex items-center justify-between border border-ps-border rounded-lg p-2.5 text-xs">
                <div>
                  <div className="font-mono text-ps-body">{fmt(p.amount_paise)}</div>
                  <div className="text-3xs text-ps-hint">{p.provider}{p.receipt_id ? " · receipt posted" : ""}{p.created_at ? ` · ${fmtDateTime(p.created_at)}` : ""}</div>
                </div>
                <span className={`px-1.5 py-0.5 rounded-full text-3xs font-medium ${PAY_STATUS_BADGE[p.status] ?? "bg-ps-muted text-ps-label"}`}>{statusWords(p.status)}</span>
              </div>
            ))}
          </div>
        )}

        <div className="flex justify-end mt-5 pt-4 border-t border-ps-border">
          <button disabled={busy} onClick={onClose} className="text-xs px-4 py-2 border border-ps-border rounded-lg hover:bg-ps-bg">Close</button>
        </div>
    </Modal>
  );
}

// ── Invoice Create Form ────────────────────────────────────────────────────

/** A customer's GST state code: explicit state_code, else the GSTIN's first 2 digits. */

// ── Send Invoice Modal ─────────────────────────────────────────────────────

function SendInvoiceModal({
  invoice,
  defaultEmail,
  onSend,
  onClose,
}: {
  invoice: SalesInvoice;
  defaultEmail: string | null;
  onSend: (email: string) => Promise<void>;
  onClose: () => void;
}) {
  const [email, setEmail] = useState(defaultEmail || "");
  const [sending, setSending] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    if (!email.trim()) { setError("Email address is required"); return; }
    setSending(true);
    setError(null);
    try {
      await onSend(email.trim());
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to send invoice");
    } finally {
      setSending(false);
    }
  }

  return (
    <Modal title={`Send Invoice ${invoice.invoice_no}`} maxWidthClass="max-w-md" onClose={() => { if (!sending) onClose(); }}>
        <form onSubmit={handleSubmit} className="space-y-4">
          <div>
            <label className="block text-xs font-medium text-ps-label mb-1">Recipient Email</label>
            <Input aria-label="Recipient Email"
              type="email"
              value={email}
              onChange={(e) => setEmail(e.target.value)}
              placeholder="customer@example.com"
              size="sm" className="px-3 py-2"
              autoFocus
            />
            {!defaultEmail && (
              <p className="text-3xs text-state-attention mt-1">
                No email on the customer record — enter the address to send.
              </p>
            )}
          </div>
          <p className="text-xs text-ps-label">
            A PDF of this invoice will be attached and sent by email.
          </p>
          {error && <Callout tone="problem">{error}</Callout>}
          <div className="flex gap-3 justify-end">
            <button disabled={sending}
              type="button"
              onClick={onClose}
              className="text-xs px-4 py-2 border border-ps-border rounded-lg hover:bg-ps-bg"
            >
              Cancel
            </button>
            <button
              type="submit"
              disabled={sending}
              className="text-xs px-4 py-2 bg-state-ready text-white rounded-lg hover:bg-state-ready/90 disabled:opacity-50 flex items-center gap-1.5"
            >
              {sending ? "Sending…" : <><Send size={11} /> Send Invoice</>}
            </button>
          </div>
        </form>
    </Modal>
  );
}

// ── Payment Reminder Modal (Phase 4.2) ─────────────────────────────────────

function RemindInvoiceModal({
  invoice,
  customerEmail,
  onConfirm,
  onClose,
}: {
  invoice: SalesInvoice;
  customerEmail: string | null;
  onConfirm: () => Promise<void>;
  onClose: () => void;
}) {
  const [sending, setSending] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const outstanding = outstandingOf(invoice);
  async function handleConfirm() {
    setSending(true);
    setError(null);
    try {
      await onConfirm();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to send reminder");
    } finally {
      setSending(false);
    }
  }

  return (
    <Modal title="Send Payment Reminder" maxWidthClass="max-w-md" onClose={() => { if (!sending) onClose(); }}>
        <div className="space-y-3 text-xs">
          <div className="rounded-lg bg-ps-bg border border-ps-border p-3 space-y-1">
            <div className="flex justify-between">
              <span className="text-ps-label">Invoice</span>
              <span className="font-mono font-medium text-ps-ink">{invoice.invoice_no}</span>
            </div>
            <div className="flex justify-between">
              <span className="text-ps-label">Outstanding</span>
              <span className="font-mono font-semibold text-ps-ink">{fmt(outstanding)}</span>
            </div>
            <div className="flex justify-between">
              <span className="text-ps-label">Due date</span>
              <span className="text-state-problem font-medium">
                {formatDate(invoice.due_date)}{(invoice.days_overdue ?? 0) > 0 ? ` (${invoice.days_overdue}d overdue)` : ""}
              </span>
            </div>
            <div className="flex justify-between">
              <span className="text-ps-label">Reminders sent</span>
              <span className="text-ps-body">{invoice.reminder_count ?? 0}</span>
            </div>
            <RemindersSent invoiceId={invoice.id} />
          </div>
          {customerEmail ? (
            <p className="text-ps-label">
              A reminder email — with the original invoice PDF attached — will be sent to{" "}
              <span className="font-medium text-ps-body">{customerEmail}</span>.
            </p>
          ) : (
            <p className="text-state-attention">
              No email on the customer record. Add one to the customer before sending a reminder.
            </p>
          )}
          <p className="text-3xs text-ps-hint">
            Reminders are a collections communication only — they do not change any accounting entry.
          </p>
          {error && <Callout tone="problem">{error}</Callout>}
        </div>
        <div className="flex gap-3 justify-end mt-4">
          <button disabled={sending}
            type="button"
            onClick={onClose}
            className="text-xs px-4 py-2 border border-ps-border rounded-lg hover:bg-ps-bg"
          >
            Cancel
          </button>
          {/* A Button for the reason above: two clicks in one tick were two reminder emails to the customer. */}
          <Button
            type="button" variant="plain" size="none" spinner={false}
            onClick={handleConfirm}
            disabled={sending || !customerEmail}
            className="text-xs px-4 py-2 bg-state-attention text-white rounded-lg hover:bg-state-attention/90 disabled:opacity-50 flex items-center gap-1.5"
          >
            {sending ? "Sending…" : <><AlertTriangle size={11} /> Send Reminder</>}
          </Button>
        </div>
    </Modal>
  );
}

// ── Delivery History Modal ─────────────────────────────────────────────────

const DELIVERY_STATUS_COLOR: Record<string, string> = {
  queued:  "bg-ps-muted text-ps-label",
  sending: "bg-state-working-surface text-state-working",
  sent:    "bg-state-ready-surface text-state-ready",
  failed:  "bg-state-problem-surface text-state-problem",
  bounced: "bg-state-attention-surface text-state-attention",
};

function DeliveryHistoryModal({
  invoice,
  deliveries,
  onResend,
  onClose,
}: {
  invoice: SalesInvoice;
  deliveries: InvoiceDelivery[];
  onResend: (email: string) => void;
  onClose: () => void;
}) {
  const lastEmail = deliveries[0]?.sent_to ?? "";

  return (
    <Modal title={`Delivery History — ${invoice.invoice_no}`} maxWidthClass="max-w-lg" onClose={onClose}>
        {deliveries.length === 0 ? (
          <p className="text-xs text-ps-hint text-center py-8">No delivery attempts yet.</p>
        ) : (
          <div className="space-y-2 max-h-72 overflow-y-auto pr-1">
            {deliveries.map((d) => (
              <div key={d.id} className="border border-ps-border rounded-lg p-3 text-xs">
                <div className="flex items-center justify-between">
                  <span className="text-ps-body font-medium flex items-center gap-1.5">
                    {d.sent_to}
                    {d.kind === "reminder" && (
                      <span className="px-1.5 py-0.5 rounded-full text-3xs font-medium bg-state-attention-surface text-state-attention">
                        Reminder
                      </span>
                    )}
                  </span>
                  <span
                    className={`px-1.5 py-0.5 rounded-full text-3xs font-medium ${
                      DELIVERY_STATUS_COLOR[d.status] ?? "bg-ps-muted text-ps-label"
                    }`}
                  >
                    {DELIVERY_STATUS_LABEL[d.status] ?? d.status}
                  </span>
                </div>
                <div className="flex items-center justify-between mt-1 text-ps-hint">
                  <span>{fmtDateTime(d.sent_at ?? d.created_at)}</span>
                  {d.sent_by_email && <span>by {d.sent_by_email}</span>}
                </div>
                {d.error_message && (
                  <p className="mt-1 text-state-problem text-3xs">{d.error_message}</p>
                )}
              </div>
            ))}
          </div>
        )}
        <div className="flex items-center justify-between mt-4 pt-4 border-t border-ps-border">
          <button
            onClick={() => onResend(lastEmail)}
            className="text-xs text-brand hover:underline flex items-center gap-1"
          >
            <Send size={11} /> Resend Invoice
          </button>
          <button
            onClick={onClose}
            className="text-xs px-4 py-2 border border-ps-border rounded-lg hover:bg-ps-bg"
          >
            Close
          </button>
        </div>
    </Modal>
  );
}

// ── Invoice Detail Drawer ────────────────────────────────────────────────────



// ── Delete Draft Confirmation ────────────────────────────────────────────────

function DeleteInvoiceModal({
  invoice,
  onConfirm,
  onClose,
}: {
  invoice: SalesInvoice;
  onConfirm: () => Promise<void>;
  onClose: () => void;
}) {
  const [deleting, setDeleting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function handle() {
    setDeleting(true); setError(null);
    try {
      await onConfirm();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to delete invoice");
    } finally {
      // The success path never lowered it, which only worked because
      // onConfirm() closes this dialog — a dependency this function should not
      // have to rely on.
      setDeleting(false);
    }
  }

  return (
    <Modal title="Delete draft invoice?" maxWidthClass="max-w-md" onClose={() => { if (!deleting) onClose(); }}>
        <div className="flex items-start gap-3 mb-4">
          <div className="p-2 rounded-full bg-state-problem-surface text-state-problem flex-shrink-0"><AlertTriangle size={16} /></div>
          <div>
            <p className="text-xs text-ps-label mt-1">
              <span className="font-mono">{invoice.invoice_no}</span> will be removed from your invoice
              list. Only drafts can be deleted — issued, partially-paid, paid and cancelled invoices are
              permanent records and are protected.
            </p>
          </div>
        </div>
        {error && <Callout tone="problem">{error}</Callout>}
        <div className="flex gap-3 justify-end">
          <button disabled={deleting} onClick={onClose} className="text-xs px-4 py-2 border border-ps-border rounded-lg hover:bg-ps-bg">Cancel</button>
          {/* A Button, not a raw <button>: `handle` AWAITS the caller's delete, which the same-file analysis
              cannot see, so a second click in the same tick sent a second DELETE. */}
          <Button
            variant="plain" size="none" spinner={false}
            onClick={handle}
            disabled={deleting}
            className="text-xs px-4 py-2 bg-state-problem text-white rounded-lg hover:bg-state-problem/90 disabled:opacity-50 flex items-center gap-1.5"
          >
            {deleting ? "Deleting…" : <><Trash2 size={12} /> Delete Draft</>}
          </Button>
        </div>
    </Modal>
  );
}

// ── Summary Card ───────────────────────────────────────────────────────────

function SummaryCard({
  label,
  value,
  color,
}: {
  label: string;
  value: string;
  color: "amber" | "blue" | "green" | "red" | "gray";
}) {
  // Design E1d's tile (POST-A-679): the colour word names the bar under the figure, and the figure keeps the one ink.
  const tone = { amber: "attention", blue: "working", green: "ready", red: "problem", gray: undefined } as const;
  return <FigureTile label={label} value={value} tone={tone[color]} />;
}

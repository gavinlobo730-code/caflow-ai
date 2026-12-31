"use client";

import { FigureTile } from "@/components/ui/figure-tile";
import Link from "next/link";
import { rowMenuAt, type RowMenuPlace } from "@/lib/ui/rowMenuPosition";
import { usePermissions } from "@/lib/auth/AuthContext";
import { useState, useEffect, useCallback, useMemo, useRef } from "react";
import { useTabInView } from "@/lib/ui/tabInView";
import { useRouter, useSearchParams } from "next/navigation";
import { Plus, Upload, AlertCircle, AlertTriangle, CheckCircle, Trash2, X, Paperclip, MoreHorizontal } from "lucide-react";
import { LazyPurchaseBillViewDrawer } from "@/components/documents/LazyDocumentDrawers";
import { billDrawerHref } from "@/lib/invoices/workspaceNav";
import { RcmDocumentPanel } from "@/components/purchases/RcmDocumentPanel";
import { SelfInvoicesToIssue } from "@/components/purchases/SelfInvoicesToIssue";
import { LandedCostPanel } from "@/components/purchases/LandedCostPanel";
import { BillUploadQueue } from "@/components/purchases/BillUploadQueue";
import { openedAt } from "@/lib/accounting/sourceDocument";
import type { PurchaseBillDetail } from "@/lib/purchases/billDetail";
import { invoiceDay } from "@/lib/purchases/lateBill";
import { writePurchaseBillDuplicateSeed } from "@/lib/purchases/duplicateSeed";
import { registerNotesFrom, dedupeRegisterNotes, type RegisterNote } from "@/lib/purchases/registerNotes";
import { bulkStockSentence, stockEffectProblem, stockEffectSummary, withMoreStockSentences } from "@/lib/documents/stockEffect";
import { StockEffectNotice } from "@/components/documents/StockEffectNotice";
import { confirmDialog } from "@/components/ui/confirm-dialog";
import { useClientNav, getCurrentFinancialYear } from "@/lib/workspace/ClientNavContext";
import { getSupabaseClient } from "@/lib/supabase/client";
import { selectAll } from "@/lib/supabase/selectAll";
import { DataTable, exportSelectedAction } from "@/components/ui/data-table";
import type { BulkAction, Column, FilterDef } from "@/lib/table/types";
import type { ServiceCatalogueItem } from "@/lib/catalogue/service";
import { LazyProductServiceFormModal } from "@/components/documents/LazyImportForms";
import CsvImportModal from "@/components/LazyCsvImportModal";
import { RatesIncludeGstChoice } from "@/components/invoices/RatesIncludeGstChoice";
import type { ImportRow, ReferenceResolver } from "@/components/CsvImportModal";
import { buildPurchaseBills, PURCHASE_BILL_IMPORT_COLUMNS, type NameRef, type PurchaseServiceRef } from "@/lib/imports/mappers";
import PeriodPicker from "@/components/PeriodPicker";
import { resolvePeriodRange, periodOptionLabel, type PeriodMode } from "@/lib/dates/periods";
import { mapWithConcurrency } from "@/lib/table/concurrency";
import { TableSkeleton, LoadingRegion, SkeletonText } from "@/components/ui/skeleton";


import { Callout } from "@/components/ui/callout";
import { RowMenu } from "@/components/ui/row-menu";
import { Modal } from "@/components/ui/modal";
import { Button } from "@/components/ui/button";
import { toast } from "@/components/ui/use-toast";
import { EmptyStateAction, EmptyStateActions } from "@/components/ui/empty-state-action";
import { formatDate } from "@/lib/dates/format";
import { apiCall, apiGet, getAuthToken, HELD_DIALOG_MS } from "@/lib/invoices/shared";
import dynamic from "next/dynamic";
import { fmt, STATUS_COLORS, type Vendor } from "@/components/purchases/purchasesShared";
import { statusWords } from "@/lib/text/statusWords";
import { usePaintedList } from "@/lib/cache/paintedList";
import { PaintedListNote } from "@/components/ui/painted-list-note";
import type { Body } from "@/lib/api/contract";

// Each is loaded only when it is opened (POST-A-133): it was part of the page's first load, whichever of them a person came for.
const BillsOfEntryTab = dynamic(() => import("@/components/purchases/BillsOfEntryTab").then((m) => m.BillsOfEntryTab), {
  ssr: false, loading: () => <LoadingRegion label="Opening the bills of entry"><SkeletonText lines={4} /></LoadingRegion>,
});
const PurchaseCycleTab = dynamic(() => import("@/components/purchases/PurchaseCycleTab"), {
  ssr: false, loading: () => <LoadingRegion label="Opening the purchase cycle"><SkeletonText lines={4} /></LoadingRegion>,
});
const PostDatedChequesPanel = dynamic(() => import("@/components/banking/PostDatedChequesPanel"), {
  ssr: false, loading: () => <LoadingRegion label="Opening the cheques"><SkeletonText lines={4} /></LoadingRegion>,
});
const RecurringBills = dynamic(() => import("@/components/purchases/RecurringBills").then((m) => m.RecurringBills), {
  ssr: false, loading: () => <LoadingRegion label="Opening recurring bills"><SkeletonText lines={4} /></LoadingRegion>,
});
/** The Vendors, Payments and two note tabs load when they are opened (POST-A-133): their code is not part of the page's first load,
 * and a tab whose code is on its way says so. */
const Vendors = dynamic(() => import("@/components/purchases/PurchaseVendors"), {
  ssr: false, loading: () => <LoadingRegion label="Opening vendors"><SkeletonText lines={4} /></LoadingRegion>,
});
const Payments = dynamic(() => import("@/components/purchases/PurchasePayments"), {
  ssr: false, loading: () => <LoadingRegion label="Opening payments"><SkeletonText lines={4} /></LoadingRegion>,
});
const DebitNotes = dynamic(() => import("@/components/purchases/PurchaseDebitNotesTab"), {
  ssr: false, loading: () => <LoadingRegion label="Opening debit notes"><SkeletonText lines={4} /></LoadingRegion>,
});
const PurchaseCreditNotes = dynamic(() => import("@/components/purchases/PurchaseCreditNotesTab"), {
  ssr: false, loading: () => <LoadingRegion label="Opening credit notes"><SkeletonText lines={4} /></LoadingRegion>,
});
const Msme43bh = dynamic(() => import("@/components/tax/Msme43bh"), {
  ssr: false, loading: () => <LoadingRegion label="Opening the §43B(h) working"><SkeletonText lines={4} /></LoadingRegion>,
});
// The page's request helpers are the invoice screens' (lib/invoices/shared): one place reads a refusal, and a request that gets no answer says the product's sentence
// (POST-A-410). This page held a copy that read a failed status its own way and called `fetch` itself.

type PurchaseTab = "purchase-cycle" | "bills" | "uploads" | "recurring" | "vendors" | "payments" | "debit-notes" | "credit-notes" | "bills-of-entry" | "post-dated-cheques" | "msme";
// `requires` is the pair a tab's own first read asks, so a person it would refuse is not offered it (as on the Accounting page).
const TABS: { id: PurchaseTab; label: string; requires?: readonly [string, string] }[] = [
  // PUR-25 — the cycle BEFORE the bill. First, because that is the order the
  // documents are raised in, and because the goods receipt is what CGST
  // s.16(2)(b) conditions the credit on.
  { id: "purchase-cycle", label: "Orders & Goods Receipts" },
  { id: "bills", label: "Purchase Bills" },
  { id: "uploads", label: "Upload bills" },
  { id: "recurring", label: "Recurring" },
  { id: "vendors", label: "Vendors" },
  { id: "payments", label: "Payments" },
  { id: "debit-notes", label: "Debit Notes" },
  { id: "credit-notes", label: "Credit Notes" },
  // PUR-18. Its own tab rather than a kind of purchase bill: a Bill of Entry
  // carries no reverse-charge liability, no CGST or SGST and no accounts
  // payable, and the duty is owed to customs rather than to the supplier.
  { id: "bills-of-entry", label: "Bills of Entry" },
  // The AP mirror of the Sales screen's Statements tab. `GET /api/vendors/
  // {id}/statement` had been built and reached by nobody.
  // accounting-21 — cheques issued, dated ahead. A memorandum: nothing is in the books
  // until a due cheque is converted into a payment.
  { id: "post-dated-cheques", label: "Post-dated Cheques" },
  // POST-A-678: the §43B(h) working is read from this client's purchase ledger, so it is here rather than a firm page with a
  // client picker. services/income_tax/other_deductions.py msme_section_43bh → rbac("income_tax", "compute").
  { id: "msme", label: "MSME §43B(h)", requires: ["income_tax", "compute"] },
];


// ── Main Page ──────────────────────────────────────────────────────────────

/** One persisted GSTR-2B match, as the Purchases tab reads it.
 *
 *  §16(2)(aa) makes input tax credit available only where the supplier has
 *  furnished the invoice in their outward return and it has been communicated
 *  to the recipient — GSTR-2B IS that communication. So "did the supplier file
 *  this bill" is not a reporting nicety; it decides whether the credit on this
 *  row may be claimed at all. */
interface Recon2BRow {
  purchase_bill_id: string | null;
  match_status: string;
  match_difference_paise: number;
  itc_available: string;
  itc_unavailable_reason: string;
  supplier_filed_on: string | null;
  return_period: string;
}

/** The word for a bill's GSTR-2B state, used by both the column and the filter
 *  so the two cannot disagree.
 *
 *  A bill with no reconciled row is "not reconciled", never "supplier has not
 *  filed": nobody has checked, and telling a CA a supplier defaulted on that
 *  basis is a phone call that costs them their credibility. "supplier has not
 *  filed" is a CONCLUSION and is only ever written by the matcher. */
function recon2BLabel(r: Recon2BRow | undefined, periodReconciled: boolean): string {
  if (!r) {
    // THE INFERENCE THAT MAKES THIS COLUMN WORTH HAVING. A bill the supplier
    // has not filed has NO 2B document, so it has no row here — the absence IS
    // the finding, but only once somebody has reconciled the period. Before
    // that the same absence means nobody checked, and the two must not read
    // the same.
    return periodReconciled ? "supplier has not filed" : "not reconciled";
  }
  if (r.itc_available === "N") return "ITC not available per 2B";
  if (r.match_status === "matched") return "matched";
  if (r.match_status === "amount_mismatch") return "amount mismatch";
  if (r.match_status === "missing_in_books") return "no bill in the books";
  return r.match_status;
}

/** The GSTR return period (MMYYYY) a bill dated `iso` belongs to. */
function periodOf(iso: string | null | undefined): string {
  const d = String(iso || "");
  return d.length >= 7 ? `${d.slice(5, 7)}${d.slice(0, 4)}` : "";
}

export default function PurchasesPage() {
  const { clientId } = useClientNav();
  // ONE financial year for this page, owned by this page — see the Sales page
  // for the two-controls-disagreeing failure this replaces. The Bills tab's
  // period filter and the plain year pickers on the other tabs all write here,
  // so switching year on one tab carries to the next instead of resetting.
  const [financialYear, setFinancialYear] = useState(getCurrentFinancialYear());
  const [tab, setTab] = useState<PurchaseTab>("bills");
  const { can: tabsCan, resolved: tabsResolved } = usePermissions();
  // On a phone the tab strip scrolls; keep the open tab in view (the strip moves, never the page).
  const tabStrip = useRef<HTMLDivElement>(null);
  useTabInView(tabStrip, tab);
  // ACC-22 — a ledger row's drill-through arrives as ?tab=<id>&doc=<uuid>. The
  // tab is validated against this screen's own TABS rather than trusted; the
  // document id rings the row. Read in an effect because this page is part of
  // a static export and may not touch `window` during render.
  const [openDoc, setOpenDoc] = useState<string | null>(null);
  // Reactive, not mount-only: a same-route drill-through (e.g. from the
  // ledger) changes only the query string and does not remount this page, so
  // reading window.location.search once on mount misses it — the tab stays
  // wherever it was and the address bar disagrees with the screen.
  // useSearchParams() re-renders this effect on every URL change, mount or not.
  // apex-sales-purchases-09: keyed on the searchParams OBJECT this used to
  // re-run on every unrelated query-string write elsewhere on the page and
  // snap the tab back to whatever ?tab= still said. Keyed on the tab/doc
  // VALUES instead, so it only re-fires when one of those actually changes.
  const tabDeepLinkParams = useSearchParams();
  const tabParam = tabDeepLinkParams.get("tab");
  const docParam = tabDeepLinkParams.get("doc");
  useEffect(() => {
    const { tab: t, doc } = openedAt(tabDeepLinkParams.toString());
    if (t && TABS.some((x) => x.id === t)) setTab(t as PurchaseTab);
    setOpenDoc(doc);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [tabParam, docParam]);
  // Supplier statements are a report and open in Reports since 11-12-2026 (IST), the owner's decision that a report opens
  // there only: an old link or bookmark to this tab goes to the report.
  const statementsRouter = useRouter();
  useEffect(() => {
    if (tabParam === "statements" && clientId && clientId !== "_placeholder") {
      statementsRouter.replace(`/clients/${clientId}/reports?report=supplier-statements`);
    }
  }, [tabParam, clientId, statementsRouter]);

  if (!clientId || clientId === "_placeholder") {
    return (
      <div className="px-4 sm:px-6 py-4">
        <TableSkeleton cols={9} rows={4} />
      </div>
    );
  }

  // A note's address (`?note=<id>`, POST-A-588) belongs to the list that opened it, so a tab change takes it out of the address and
  // the next tab's list does not read it.
  function selectTab(target: PurchaseTab) {
    const p = new URLSearchParams(window.location.search);
    if (p.has("note")) {
      p.delete("note");
      const qs = p.toString();
      window.history.replaceState(null, "", `${window.location.pathname}${qs ? `?${qs}` : ""}`);
    }
    setTab(target);
  }

  return (
    <div className="flex flex-col h-full overflow-hidden">
      <div ref={tabStrip} className="shrink-0 overflow-x-auto px-4 sm:px-6 pt-5 pb-0">
        <div className="flex gap-0.5 bg-ps-muted rounded-lg p-1 w-fit">
          {TABS.filter((t) => !t.requires || !tabsResolved || tabsCan(t.requires[0], t.requires[1])).map((t) => (
            <button
              key={t.id} data-active={tab === t.id}
              onClick={() => selectTab(t.id)}
              className={`px-3 py-1.5 text-xs font-medium rounded-md transition-colors whitespace-nowrap ${
                tab === t.id ? "bg-white text-ps-ink shadow-sm" : "text-ps-label hover:text-ps-body"
              }`}
            >
              {t.label}
            </button>
          ))}
        </div>
      </div>

      <div className="flex-1 overflow-y-auto px-4 sm:px-6 pb-6 pt-4 min-h-0">
        {tab === "bills" && <PurchaseBills clientId={clientId} financialYear={financialYear} onFinancialYearChange={setFinancialYear} openDoc={openDoc} />}
        {tab === "uploads" && <BillUploadQueue clientId={clientId} />}
        {tab === "recurring" && <RecurringBills clientId={clientId} />}
        {tab === "vendors" && <Vendors clientId={clientId} />}
        {tab === "payments" && <Payments clientId={clientId} financialYear={financialYear} onFinancialYearChange={setFinancialYear} openDoc={openDoc} />}
        {tab === "debit-notes" && <DebitNotes clientId={clientId} financialYear={financialYear} onFinancialYearChange={setFinancialYear} openDoc={openDoc} />}
        {tab === "credit-notes" && <PurchaseCreditNotes clientId={clientId} financialYear={financialYear} onFinancialYearChange={setFinancialYear} openDoc={openDoc} />}
        {tab === "purchase-cycle" && <PurchaseCycleTab clientId={clientId} />}
        {tab === "bills-of-entry" && <BillsOfEntryTab clientId={clientId} openDoc={openDoc} />}
        {tab === "post-dated-cheques" && <PostDatedChequesPanel clientId={clientId} direction="issued" />}
        {tab === "msme" && (
          // Reached by a link or a typed address by someone the tab is not offered to: say so rather than load and be refused.
          tabsResolved && !tabsCan("income_tax", "compute") ? (
            <p role="status" className="text-sm text-ps-label">
              The §43B(h) working is part of a tax computation, so it needs permission to compute income tax, which your access does not include.
            </p>
          ) : (
            <Msme43bh clientId={clientId} financialYear={financialYear} onFinancialYearChange={setFinancialYear} />
          )
        )}
      </div>
    </div>
  );
}

// ── Purchase Bills ─────────────────────────────────────────────────────────

interface PurchaseBillRow {
  id: string;
  bill_no: string | null;
  our_reference: string | null;
  bill_date: string;
  supplier_invoice_date?: string | null;
  due_date: string | null;
  vendor_id: string;
  vendors?: { name: string };
  taxable_amount_paise: number;
  total_gst_paise: number;
  tds_paise: number;
  net_payable_paise: number;
  outstanding_paise?: number | null;
  total_paise: number;
  status: string;
  is_ai_extracted: boolean;
  document_url: string | null;
}

function PurchaseBills({ clientId, financialYear, onFinancialYearChange, openDoc }: { clientId: string; financialYear: string; onFinancialYearChange: (fy: string) => void; openDoc?: string | null }) {
  // Cancelling a received bill asks `accounting` `approve`, a Partner's alone (POST-A-455): the row menu and the drawer
  // offer it only to someone who may.
  const { can } = usePermissions();
  const mayCancelBill = can("accounting", "approve");
  const mayWriteBooks = can("accounting", "write");
  const [bills, setBills] = useState<PurchaseBillRow[]>([]);
  const [vendors, setVendors] = useState<Vendor[]>([]);
  // What GSTR-2B says about each bill, keyed by bill id. Empty until the CA
  // has reconciled the period — and an ABSENT entry is not "not filed": it is
  // "not reconciled OR not filed", which is why the column says which.
  const [recon2B, setRecon2B] = useState<Record<string, Recon2BRow>>({});
  //: The periods a 2B has actually been reconciled for. Without it the tab
  //: cannot tell "the supplier did not file this" from "nobody has checked".
  const [reconciledPeriods, setReconciledPeriods] = useState<Set<string>>(new Set());
  // Client's own Product/Service catalogue — only needed for the CSV import's
  // "resolve missing references" step (product_service column), same role
  // this plays on the Sales Invoices tab.
  const [services, setServices] = useState<ServiceCatalogueItem[]>([]);
  const [loading, setLoading] = useState(true);
  // Distinguishes "the bills fetch failed" from "this period genuinely has no
  // bills" (audit M17) — a failed load must show a retryable error, not the same
  // ₹0 summary + "No purchase bills" empty state as an actually-empty period.
  const [loadFailed, setLoadFailed] = useState(false);
  const [showImport, setShowImport] = useState(false);
  // Whether the file's rates include GST (POST-A-587). Before GST unless the person says otherwise.
  const [importRatesIncludeGst, setImportRatesIncludeGst] = useState(false);
  const [msg, setMsg] = useState<{ type: "ok" | "err"; text: string } | null>(null);
  // What the TDS register could not establish on the bills just received
  // (PUR-14). Separate state from `msg` because it is not a failure and is
  // answered differently: the bill posted, and a fact only the CA holds is
  // missing. Same shape as payroll's runGaps.
  const [registerNotes, setRegisterNotes] = useState<RegisterNote[]>([]);
  // Bills received whose stock effect was not all recorded (POST-A-092). Not a failure and not a TDS gap, so its own panel.
  const [stockNotes, setStockNotes] = useState<string[]>([]);
  // A sentence names a document of the client it was shown for: switching client clears them.
  useEffect(() => { setStockNotes([]); }, [clientId]);
  const [receivingId, setReceivingId] = useState<string | null>(null);
  const router = useRouter();

  // One-shot success feedback after creating a bill on the dedicated create
  // page (mirrors the Sales Invoices tab's own ?flash= pattern) — read once
  // on mount, then strip the param so a refresh doesn't repeat the toast.
  useEffect(() => {
    const p = new URLSearchParams(window.location.search);
    const flash = p.get("flash");
    if (flash) {
      setMsg({ type: "ok", text: flash });
      p.delete("flash");
      const qs = p.toString();
      window.history.replaceState(null, "", qs ? `${window.location.pathname}?${qs}` : window.location.pathname);
    }
  }, []);

  // Date-window selector that SCOPES THE SERVER QUERY (which rows load) —
  // mirrors the Sales Invoices tab's own PeriodPicker.
  const [periodMode, setPeriodMode] = useState<PeriodMode>("this_fy");
  const [customFrom, setCustomFrom] = useState("");
  const [customTo, setCustomTo] = useState("");
  const range = useMemo(
    () => resolvePeriodRange(periodMode, financialYear, { from: customFrom, to: customTo }),
    [periodMode, customFrom, customTo, financialYear],
  );

  const { paintedFrom, read: readPainted } = usePaintedList();
  const load = useCallback(async () => {
    setLoading(true);
    setLoadFailed(false);
    const { start, end } = range;
    // The period's bills as they were last read are drawn at once and the real read always follows (POST-A-124). Any change this tab makes empties what was
    // remembered, so a list is never painted from before it.
    let latest = true; // a read overtaken by a later one leaves the flag to it
    try {
      const outcome = await readPainted(["bills", clientId, start, end], async () => {
        const supabase = getSupabaseClient();
        const [billsRes, vendorsRes, servicesRes, reconRes, doneRes] = await Promise.all([
          selectAll(() => supabase
            .from("purchase_bills")
            .select("*, vendors(name)")
            .eq("client_id", clientId)
            .is("deleted_at", null)
            .gte("bill_date", start)
            .lte("bill_date", end)
            .order("bill_date", { ascending: false })
            .order("id")),
          selectAll(() => supabase
            .from("vendors")
            .select("id, name, gstin, tds_applicable, tds_section, tds_rate_bps")
            .eq("client_id", clientId)
            .eq("is_active", true)
            .order("name")
            .order("id")),
          selectAll(() => supabase
            .from("service_catalogue")
            .select("id, name, description, hsn_sac, gst_rate_bps, purchase_price_paise, unit, kind, is_active")
            .eq("client_id", clientId)
            .eq("is_active", true)
            .order("name")
            .order("id")),
          // PUR-11: what GSTR-2B says about each of these bills. There was no way
          // to see, from this tab, that a specific bill was unmatched — so the one
          // purchase-side question a CA asks every month ("which of my client's
          // bills has the supplier not filed") had no answer here at all.
          //
          // A plain client-scoped read of the persisted reconciliation, like every
          // other read on this page: the MATCHING happens in apps/api.
          selectAll(() => supabase
            .from("gstr2a_records")
            .select("purchase_bill_id, match_status, match_difference_paise, "
                    + "itc_available, itc_unavailable_reason, supplier_filed_on, return_period")
            .eq("client_id", clientId)
            .not("purchase_bill_id", "is", null)
            .order("purchase_bill_id")),
          // WHICH PERIODS HAVE BEEN RECONCILED — a SEPARATE read, and it has to be.
          //
          // The set used to be derived from the rows above, which carry
          // `purchase_bill_id IS NOT NULL` and therefore only exist where a
          // document MATCHED a bill. So a client whose suppliers filed nothing
          // produced no rows, the period never entered the set, and every bill
          // read "not reconciled" — for precisely the client who needs chasing.
          // Migration 341 records the reconciliation itself.
          selectAll(() => supabase
            .from("gstr2b_reconciliations")
            .select("return_period")
            .eq("client_id", clientId)
            .order("return_period")),
        ]);
        // M17: a failed bills fetch — a thrown network error OR a non-null
        // PostgREST error — must surface as retryable, not read as an empty
        // period; otherwise a real book renders as ₹0 payable + "No purchase bills".
        if (billsRes.error) throw billsRes.error;
        return {
          bills: (billsRes.data as PurchaseBillRow[]) ?? [], vendors: (vendorsRes.data as Vendor[]) ?? [], services: (servicesRes.data as ServiceCatalogueItem[]) ?? [],
          recon: (reconRes.data as unknown as Recon2BRow[]) ?? [],
          reconciled: ((doneRes.data as unknown as { return_period: string }[]) ?? []).map((r) => r.return_period).filter(Boolean),
        };
      }, (last) => {
        setVendors(last.vendors);
        setRecon2B(Object.fromEntries(last.recon.filter((r) => r.purchase_bill_id).map((r) => [r.purchase_bill_id as string, r])));
        setReconciledPeriods(new Set(last.reconciled));
        setServices(last.services);
        setBills(last.bills);
        setLoading(false);
      });
      latest = outcome.latest;
      if (!latest) return;
      if (outcome.error) {
        if (!outcome.painted) setBills([]);
        setLoadFailed(true);
      }
    } finally {
      if (latest) setLoading(false);
    }
  }, [clientId, range, readPainted]);

  useEffect(() => { load(); }, [load]);

  async function handleReceive(billId: string) {
    if (receivingId) return; // already receiving one — avoid a double-submit race
    setReceivingId(billId);
    try {
      const token = await getAuthToken();
      // CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT
      const result = await apiCall(`/api/purchase-bills/${billId}/receive`, "POST", undefined, token, { timeoutMs: HELD_DIALOG_MS });
      if (!result.success) throw new Error(result.error ?? "Failed to receive purchase bill");
      setMsg({ type: "ok", text: "Purchase bill received" });
      // PUR-14. Receiving a bill writes its TDS deduction into the register,
      // and the register REPORTS what it could not establish — an unclassified
      // residency, missing 27Q identifiers, an unverified §195 rate, an undated
      // no-PE declaration, a Form 15CA not recorded, a deduction that is a
      // catch-up on the year's aggregate. Five gap codes have been computed on
      // every foreign-supplier bill since the register was written and NONE of
      // them has ever reached a screen: the response carried them and nothing
      // read it. A gap that only exists in a log is not a gap anybody acts on.
      setRegisterNotes(registerNotesFrom(result.data));
      const stock = stockEffectProblem(result.data);
      setStockNotes((shown) => withMoreStockSentences(shown, [stock]));
      setSelfInvoiceRound((n) => n + 1);
      load();
    } catch (err) {
      setMsg({ type: "err", text: err instanceof Error ? err.message : "Failed to receive purchase bill" });
    } finally {
      setReceivingId(null);
    }
  }

  // View drawer + row overflow menu (View details / Edit / Delete) — mirrors
  // the Sales Invoices tab's own menu pattern. Anchored to the viewport since
  // the table scrolls/clips an in-flow dropdown.
  const [detailId, setDetailId] = useState<string | null>(null);
  // POST-A-588: the open bill is kept in the address as ?bill=<id> (as the Sales list keeps ?invoice=), so a bill opened in a new tab,
  // reloaded or pasted opens its drawer. Read once on mount; mirrored after, leaving every other parameter as it was.
  useEffect(() => {
    const opened = new URLSearchParams(window.location.search).get("bill");
    if (opened && opened.trim()) setDetailId(opened.trim());
  }, []);
  useEffect(() => {
    const p = new URLSearchParams(window.location.search);
    if (detailId) p.set("bill", detailId); else p.delete("bill");
    const qs = p.toString();
    window.history.replaceState(null, "", qs ? `${window.location.pathname}?${qs}` : window.location.pathname);
  }, [detailId]);
  const [menu, setMenu] = useState<({ id: string } & RowMenuPlace) | null>(null);
  // The s.31(3)(f) / s.31(3)(g) panel. One piece of state for both kinds,
  // because the panel takes the kind and the server decides everything else.
  const [rcmDoc, setRcmDoc] = useState<
    { kind: "self_invoice"; billId: string } | { kind: "payment_voucher"; paymentId: string } | null
  >(null);
  /** Changes when a write may have changed which bills need a self-invoice, so that list is read again (POST-B-109). */
  const [selfInvoiceRound, setSelfInvoiceRound] = useState(0);
  // AS-2 par. 6 — what else the goods cost to get here. Offered on every
  // bill: whether a consignment carried freight is a fact about the bill,
  // not something the browser can read off a status.
  const [landedCostBillId, setLandedCostBillId] = useState<string | null>(null);
  const [deleteTarget, setDeleteTarget] = useState<PurchaseBillRow | PurchaseBillDetail | null>(null);
  function openMenuFor(e: React.MouseEvent, bill: PurchaseBillRow) {
    setMenu({ id: bill.id, ...rowMenuAt(e, 176) });
  }

  async function deleteBill(bill: PurchaseBillRow | PurchaseBillDetail) {
    const token = await getAuthToken();
    const result = await apiCall(`/api/purchase-bills/${bill.id}`, "DELETE", undefined, token, { timeoutMs: HELD_DIALOG_MS });
    if (!result.success) throw new Error(result.error ?? "Failed to delete purchase bill");
    setMsg({ type: "ok", text: `${bill.bill_no || "Purchase bill"} deleted` });
    setDeleteTarget(null);
    load();
  }

  // "Duplicate bill" — stash the full loaded detail and open New Bill, which
  // prefills from it (vendor, lines, RCM, notes; NOT the vendor invoice no.).
  // Same sessionStorage hand-off as Sales (lib/purchases/duplicateSeed).
  function duplicateBill(bill: PurchaseBillDetail) {
    writePurchaseBillDuplicateSeed(bill);
    setDetailId(null);
    router.push(`/clients/${clientId}/purchases/bills/new/edit`);
  }

  // Cancel a RECEIVED bill: reverses its posted journal and inventory stock-in
  // server-side (POST /cancel refuses drafts — those are deleted — and bills
  // with payments). Partner-only on the backend (accounting.approve).
  async function cancelBill(bill: PurchaseBillRow | PurchaseBillDetail) {
    const ok = await confirmDialog({
      title: `Cancel ${bill.bill_no || "this bill"}?`,
      message:
        "This reverses the bill's posted journal entry and returns its stock movements. " +
        "The bill stays on record as cancelled. This cannot be undone.",
      confirmLabel: "Cancel Bill",
      danger: true,
    });
    if (!ok) return;
    setDetailId(null);
    try {
      const token = await getAuthToken();
      const result = await apiCall(`/api/purchase-bills/${bill.id}/cancel`, "POST", undefined, token, { timeoutMs: HELD_DIALOG_MS });
      if (!result.success) throw new Error(result.error ?? "Failed to cancel purchase bill");
      setMsg({ type: "ok", text: `${bill.bill_no || "Purchase bill"} cancelled — journal and stock reversed` });
      setSelfInvoiceRound((n) => n + 1);
      load();
    } catch (err) {
      setMsg({ type: "err", text: err instanceof Error ? err.message : "Failed to cancel purchase bill" });
    }
  }

  // The "Documents" bucket is private — document_url on the bill is a
  // storage path, not a browser-openable URL — so mint a fresh signed URL
  // on demand rather than trying to open it directly.
  async function viewAttachment(billId: string) {
    try {
      const token = await getAuthToken();
      const result = await apiGet(`/api/purchase-bills/${billId}/document-url`, token);
      const url = (result.data as { url?: string } | null)?.url;
      if (result.success && url) {
        window.open(url, "_blank", "noopener,noreferrer");
      } else {
        setMsg({ type: "err", text: result.error || "Unable to open the attached invoice." });
      }
    } catch {
      setMsg({ type: "err", text: "Unable to open the attached invoice." });
    }
  }

  // Bulk receive over the DataTable's selected rows. POST
  // /api/purchase-bills/{id}/receive is draft-only on the backend (each row's
  // journal-posting/FY-lock validation runs server-side) — loop per row, at
  // most 8 in flight at once (mapWithConcurrency) so a mid-batch failure on
  // one bill (e.g. FY-lock 409) is safe and can't corrupt the rest. Firing
  // ALL rows at once via Promise.all used to be the plumbing here — fine for
  // a handful of rows, but a few hundred simultaneous POSTs (each doing a
  // journal + inventory write server-side) reliably exhausts the browser's
  // connection pool and a chunk of them come back "Failed to fetch" that
  // never even reached the backend. Non-draft rows are skipped client-side
  // (mirrors the single-row "Receive" rowAction's status === "draft" gate)
  // rather than sent to the backend to 422. Refresh only if at least one bill
  // was received, and keep the selection (return false) if anything was
  // skipped or failed so the user can see what's left.
  const handleBulkReceive = useCallback(async (rows: PurchaseBillRow[]): Promise<boolean> => {
    const token = await getAuthToken();
    const draftRows = rows.filter((b) => b.status === "draft");
    const skipped = rows.length - draftRows.length;

    type ReceiveResult = { ok: true; notes: RegisterNote[]; data: unknown } | { ok: false; reason: string };
    const results: ReceiveResult[] = await mapWithConcurrency(draftRows, 8, async (b): Promise<ReceiveResult> => {
      try {
        // CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT
        const result = await apiCall(`/api/purchase-bills/${b.id}/receive`, "POST", undefined, token);
        if (result.success) return { ok: true, notes: registerNotesFrom(result.data), data: result.data };
        return { ok: false, reason: result.error ?? "Failed to receive bill" };
      } catch (e) {
        return { ok: false, reason: e instanceof Error ? e.message : "Failed to receive bill" };
      }
    });

    const received = results.filter((r) => r.ok).length;
    // Every bill's register notes, deduplicated by vendor + sentence: a batch
    // of twenty bills to one unclassified supplier raises the same gap twenty
    // times, and twenty copies of one sentence is how a real warning gets
    // scrolled past.
    setRegisterNotes(dedupeRegisterNotes(
      results.flatMap((r) => (r.ok ? r.notes : []))));
    // POST-A-092: the panel names how many of the bills did not record all of their stock effect and shows the first sentence.
    const stockHead = bulkStockSentence(stockEffectSummary(results.flatMap((r) => (r.ok ? [r.data] : []))));
    if (stockHead) setStockNotes((shown) => withMoreStockSentences(shown, [stockHead]));
    const failures = results.filter((r): r is { ok: false; reason: string } => !r.ok);
    const failed = failures.length;

    if (received > 0) load();

    const parts: string[] = [];
    if (received > 0) parts.push(`${received} received`);
    if (skipped > 0) parts.push(`${skipped} skipped (not draft)`);
    if (failed > 0) {
      const reasons = Array.from(new Set(failures.map((f) => f.reason)));
      parts.push(`${failed} failed (${reasons.join("; ")})`);
    }
    const text = parts.length > 0 ? `${parts.join(", ")}.` : "No draft bills selected.";

    if (skipped > 0 || failed > 0) {
      setMsg({ type: "err", text });
      return false;
    }
    setMsg({ type: "ok", text });
    return true;
  }, [load]);

  // Bulk-delete over the DataTable's selected rows. DELETE /api/purchase-bills/{id}
  // is draft-only on the backend (received/partially-paid/paid/cancelled bills
  // are permanent records — soft-deleting one would strip its posted journal
  // from the books), so non-draft rows are skipped client-side (mirrors the
  // single-row "Delete draft" menu gate) rather than sent to 409. Loop per row,
  // at most 8 in flight at once (see handleBulkReceive above for why unbounded
  // Promise.all breaks down at large selection sizes); keep the selection
  // (return false) if anything was skipped or failed so the user can see
  // what's left. Parity with the Sales tab's bulk Delete/Void.
  const handleBulkDelete = useCallback(async (rows: PurchaseBillRow[]): Promise<boolean> => {
    const token = await getAuthToken();
    const draftRows = rows.filter((b) => b.status === "draft");
    const skipped = rows.length - draftRows.length;

    type DeleteResult = { ok: true } | { ok: false; reason: string };
    const results: DeleteResult[] = await mapWithConcurrency(draftRows, 8, async (b): Promise<DeleteResult> => {
      try {
        const result = await apiCall(`/api/purchase-bills/${b.id}`, "DELETE", undefined, token);
        if (result.success) return { ok: true };
        return { ok: false, reason: result.error ?? "Failed to delete bill" };
      } catch (e) {
        return { ok: false, reason: e instanceof Error ? e.message : "Failed to delete bill" };
      }
    });

    const deleted = results.filter((r) => r.ok).length;
    const failures = results.filter((r): r is { ok: false; reason: string } => !r.ok);
    const failed = failures.length;

    if (deleted > 0) load();

    const parts: string[] = [];
    if (deleted > 0) parts.push(`${deleted} deleted`);
    if (skipped > 0) parts.push(`${skipped} skipped (only drafts can be deleted)`);
    if (failed > 0) {
      const reasons = Array.from(new Set(failures.map((f) => f.reason)));
      parts.push(`${failed} failed (${reasons.join("; ")})`);
    }
    const text = parts.length > 0 ? `${parts.join(", ")}.` : "No draft bills selected.";

    if (skipped > 0 || failed > 0) {
      setMsg({ type: "err", text });
      return false;
    }
    setMsg({ type: "ok", text });
    return true;
  }, [load]);

  // Bulk-cancel over the DataTable's selected rows. POST /api/purchase-bills/
  // {id}/cancel is received-only on the backend (drafts are deleted, not
  // cancelled; bills with payments/debit/credit notes refuse) and reverses
  // the bill's posted journal + inventory stock-in — the only correct way to
  // undo a received bill, so this deliberately calls the SAME real endpoint
  // the single-row "Cancel" action uses rather than any local shortcut. Loop
  // per row, at most 8 in flight at once (see handleBulkReceive above for
  // why unbounded Promise.all breaks down at large selection sizes);
  // non-received rows are skipped client-side rather than sent to 422; keep
  // the selection (return false) if anything was skipped or failed.
  const handleBulkCancel = useCallback(async (rows: PurchaseBillRow[]): Promise<boolean> => {
    const token = await getAuthToken();
    const receivedRows = rows.filter((b) => b.status === "received");
    const skipped = rows.length - receivedRows.length;

    type CancelResult = { ok: true } | { ok: false; reason: string };
    const results: CancelResult[] = await mapWithConcurrency(receivedRows, 8, async (b): Promise<CancelResult> => {
      try {
        const result = await apiCall(`/api/purchase-bills/${b.id}/cancel`, "POST", undefined, token);
        if (result.success) return { ok: true };
        return { ok: false, reason: result.error ?? "Failed to cancel bill" };
      } catch (e) {
        return { ok: false, reason: e instanceof Error ? e.message : "Failed to cancel bill" };
      }
    });

    const cancelled = results.filter((r) => r.ok).length;
    const failures = results.filter((r): r is { ok: false; reason: string } => !r.ok);
    const failed = failures.length;

    if (cancelled > 0) load();

    const parts: string[] = [];
    if (cancelled > 0) parts.push(`${cancelled} cancelled`);
    if (skipped > 0) parts.push(`${skipped} skipped (not received)`);
    if (failed > 0) {
      const reasons = Array.from(new Set(failures.map((f) => f.reason)));
      parts.push(`${failed} failed (${reasons.join("; ")})`);
    }
    const text = parts.length > 0 ? `${parts.join(", ")}.` : "No received bills selected.";

    if (skipped > 0 || failed > 0) {
      setMsg({ type: "err", text });
      return false;
    }
    setMsg({ type: "ok", text });
    return true;
  }, [load]);

  /**
   * Bulk-import handler. Maps flat rows → grouped bills via buildPurchaseBills, then
   * creates them all in ONE request via /api/purchase-bills/bulk (same
   * _create_purchase_bill_core logic the manual form's single-create endpoint uses —
   * no parallel logic, just no per-row network round-trip). Bills land as drafts.
   * Vendors must already exist (referenced by name).
   */
  async function handleImport(rows: ImportRow[]): Promise<{ imported: number; errors: string[]; skipped?: number; skippedDetail?: string[]; notes?: string[] }> {
    const vendorRefs: NameRef[] = vendors.map((v) => ({ id: v.id, name: v.name }));
    const serviceRefs: PurchaseServiceRef[] = services.map((s) => ({
      id: s.id, name: s.name, description: s.description, hsn_sac: s.hsn_sac,
      gst_rate_bps: s.gst_rate_bps, purchase_price_paise: s.purchase_price_paise, unit: s.unit,
    }));
    const { bills: built, errors } = buildPurchaseBills(rows, clientId, vendorRefs, serviceRefs);
    if (built.length === 0) return { imported: 0, errors };
    const token = await getAuthToken();

    const payloads = built.map(({ ref, ...payload }) => { void ref; return payload; }); // drop the internal grouping key
    let imported = 0;
    const skippedDetail: string[] = [];
    const notes: string[] = [];
    const result = await apiCall("/api/purchase-bills/bulk", "POST", { bills: payloads, rates_include_gst: importRatesIncludeGst } satisfies Body<"POST /api/purchase-bills/bulk">, token);
    if (result.success) {
      const data = result.data as {
        created: { lines?: unknown[] }[];
        errors: { index: number; bill_no?: string; error: string }[];
        skipped?: { index: number; bill_no?: string; reason: string }[];
        notes?: { index: number; bill_no?: string; note: string }[];
      };
      for (const n of data.notes ?? []) notes.push(n.note);
      for (const bill of data.created) {
        imported += Array.isArray(bill.lines) ? bill.lines.length : 0;
      }
      for (const e of data.errors) {
        const label = e.bill_no || built[e.index]?.ref || "?";
        errors.push(`Bill "${label}": ${e.error}`);
      }
      // Bills already present (same vendor + bill number) — the backend's
      // duplicate guard, not a failure: re-uploading the same file (or a
      // retry after a dropped connection) must not double every bill.
      for (const s of data.skipped ?? []) {
        const label = s.bill_no || built[s.index]?.ref || "?";
        skippedDetail.push(`Bill "${label}": ${s.reason}`);
      }
    } else {
      errors.push(result.error ?? "Bulk import failed");
    }
    if (imported > 0) load();
    return { imported, errors, skipped: skippedDetail.length, skippedDetail, notes };
  }

  // apex-sales-purchases-07 / sweep-accounting-hub-1-02: the period tiles
  // summed total_paise over EVERY bill including CANCELLED ones, and
  // "Outstanding Payable" read net_payable_paise (excluding only paid and
  // cancelled, so a DRAFT still counted) rather than the GENERATED
  // outstanding_paise column, which alone accounts for partial payments and
  // credit/debit notes. `live` is what the period actually billed: a
  // cancelled document was never a supply, and a draft has not yet been
  // received (no journal posted) so it is not yet really a "bill".
  const live = bills.filter((b) => !["cancelled", "draft"].includes(b.status));
  const cancelledCount = bills.filter((b) => b.status === "cancelled").length;
  const totalPayable = live.filter((b) => b.status !== "paid")
    .reduce((s, b) => s + Number(b.outstanding_paise ?? b.net_payable_paise), 0);
  const totalThisFy = live.reduce((s, b) => s + b.total_paise, 0);

  // ── DataTable columns (money columns return integer paise, right-aligned) ────
  const billColumns: Column<PurchaseBillRow>[] = useMemo(() => [
    { key: "our_reference", header: "Our Ref", accessor: (b) => b.our_reference ?? "", searchable: true,
      render: (b) => <span className="font-mono text-3xs text-ps-label">{b.our_reference ?? "—"}</span> },
    { key: "bill_no", header: "Vendor Invoice", accessor: (b) => b.bill_no ?? "", searchable: true, cardTitle: true,
      render: (b) => (
        <span className="text-ps-label inline-flex items-center gap-1">
          {b.bill_no ?? "—"}
          {b.is_ai_extracted && <span className="text-3xs bg-state-attention-surface text-state-attention px-1 rounded">AI</span>}
          {b.document_url && (
            <button
              onClick={(e) => { e.stopPropagation(); viewAttachment(b.id); }}
              title="View attached invoice"
              aria-label="View attached invoice"
              className="text-ps-hint hover:text-link"
            >
              <Paperclip size={11} />
            </button>
          )}
        </span>
      ) },
    { key: "vendor", header: "Vendor", accessor: (b) => b.vendors?.name ?? "", searchable: true, sticky: true, hideable: false,
      render: (b) => <span className="font-medium text-ps-ink">{b.vendors?.name ?? "—"}</span> },
    { key: "bill_date", header: "Date", accessor: (b) => b.bill_date, sortable: true,
      render: (b) => <span className="text-ps-label">{formatDate(b.bill_date)}{b.supplier_invoice_date && <span className="block text-3xs text-ps-hint">bill of {formatDate(b.supplier_invoice_date)}</span>}</span> },
    { key: "taxable", header: "Taxable", accessor: (b) => b.taxable_amount_paise, align: "right",
      render: (b) => <span className="font-mono text-ps-body">{fmt(b.taxable_amount_paise)}</span> },
    { key: "gst", header: "GST", accessor: (b) => b.total_gst_paise, align: "right",
      render: (b) => <span className="font-mono text-ps-label">{fmt(b.total_gst_paise)}</span> },
    { key: "tds", header: "TDS", accessor: (b) => b.tds_paise, align: "right",
      render: (b) => <span className="font-mono text-brand">{b.tds_paise > 0 ? fmt(b.tds_paise) : "—"}</span> },
    { key: "net_payable", header: "Net Payable", accessor: (b) => b.net_payable_paise, sortable: true, align: "right",
      render: (b) => <span className="font-mono font-semibold text-ps-ink">{fmt(b.net_payable_paise)}</span> },
    { key: "status", header: "Status", accessor: (b) => b.status, sortable: true,
      render: (b) => (
        <span className={`px-1.5 py-0.5 rounded-full text-3xs font-medium ${STATUS_COLORS[b.status] ?? "bg-ps-muted text-ps-label"}`}>{statusWords(b.status)}</span>
      ) },
    // PUR-11. §16(2)(aa): the credit on this bill is available only where the
    // supplier has furnished the invoice and it has been communicated through
    // GSTR-2B. Until now this tab could not say whether they had.
    //
    // NOT RECONCILED and NOT FILED are shown differently on purpose. An absent
    // row means one of the two, and a column that printed the same thing for
    // both would tell a CA a supplier had defaulted when nobody had checked.
    { key: "gstr2b", header: "GSTR-2B",
      accessor: (b) => recon2BLabel(recon2B[b.id], reconciledPeriods.has(periodOf(invoiceDay(b)))),
      sortable: true,
      render: (b) => {
        const r = recon2B[b.id];
        if (!r) {
          return reconciledPeriods.has(periodOf(invoiceDay(b)))
            ? <span className="text-3xs text-state-problem" title="This period's GSTR-2B was reconciled and this bill is not in it — §16(2)(aa) holds the credit back until the supplier files.">supplier has not filed</span>
            : <span className="text-3xs text-ps-hint" title="No GSTR-2B has been reconciled for this bill's period. Upload it on the GST tab.">not reconciled</span>;
        }
        if (r.itc_available === "N") {
          return <span className="text-3xs text-state-attention" title={r.itc_unavailable_reason}>2B: ITC not available</span>;
        }
        if (r.match_status === "matched") {
          return <span className="text-3xs text-state-ready" title={r.supplier_filed_on ? `Supplier filed on ${r.supplier_filed_on}` : undefined}>matched</span>;
        }
        if (r.match_status === "amount_mismatch") {
          return <span className="text-3xs text-state-attention" title={`Books claim ${fmt(Math.abs(r.match_difference_paise))} ${r.match_difference_paise > 0 ? "more" : "less"} tax than 2B carries`}>amount mismatch</span>;
        }
        return <span className="text-3xs text-ps-label">{statusWords(r.match_status)}</span>;
      } },
    // `reconciledPeriods` is read at two accessors above and loads ASYNC — it
    // starts as an empty Set. Omitting it here built the columns once against
    // that empty Set and never rebuilt them, so every bill read "not
    // reconciled" for ever, however many 2Bs had been uploaded. The sibling
    // memo below has always carried it; this one was missed when ACC-22 added
    // the drill-through.
  ], [recon2B, reconciledPeriods]);

  const billFilters: FilterDef<PurchaseBillRow>[] = useMemo(() => [
    { key: "status", label: "Status", type: "select", accessor: (b) => b.status,
      options: Object.keys(STATUS_COLORS).map((s) => ({ value: s, label: statusWords(s) })) },
    { key: "vendor", label: "Vendor", type: "select", accessor: (b) => b.vendors?.name ?? "",
      options: vendors.map((v) => ({ value: v.name, label: v.name })) },
    { key: "bill_date", label: "Bill date", type: "dateRange", accessor: (b) => b.bill_date },
    { key: "net_payable", label: "Net payable", type: "amountRange", accessor: (b) => b.net_payable_paise },
    { key: "is_ai_extracted", label: "AI-extracted", type: "boolean", accessor: (b) => b.is_ai_extracted },
    // The filter a CA actually reaches for: show me the bills the supplier has
    // not filed, so I know how much credit to hold back this month.
    { key: "gstr2b", label: "GSTR-2B", type: "select",
      accessor: (b) => recon2BLabel(recon2B[b.id], reconciledPeriods.has(periodOf(invoiceDay(b)))),
      options: [
        { value: "matched", label: "Matched" },
        { value: "amount mismatch", label: "Amount mismatch" },
        { value: "ITC not available per 2B", label: "ITC not available per 2B" },
        { value: "supplier has not filed", label: "Supplier has not filed" },
        { value: "not reconciled", label: "Not reconciled" },
      ] },
  ], [vendors, recon2B, reconciledPeriods]);

  // ── DataTable bulk actions — receive is draft-only (non-draft rows are
  // skipped client-side); export just CSV-dumps the checked rows. "Cancel received" asks the bill's cancel route, which asks
  // `accounting` `approve` (a Partner's), so it is in the list only for someone it admits (POST-A-455). ─────────
  const bulkActions: BulkAction<PurchaseBillRow>[] = useMemo(() => ([
    {
      id: "receive",
      label: "Receive draft(s)",
      icon: <CheckCircle size={12} />,
      confirm: "Receive the selected draft purchase bills? This posts a journal entry for each and cannot be undone.",
      run: handleBulkReceive,
    },
    {
      id: "delete",
      label: "Delete draft(s)",
      icon: <Trash2 size={12} />,
      variant: "danger",
      confirm: "Delete the selected draft purchase bills? Only drafts are removed — received and later bills are protected.",
      run: handleBulkDelete,
    },
    {
      id: "cancel",
      label: "Cancel received",
      icon: <AlertTriangle size={12} />,
      variant: "danger",
      confirm: "Cancel the selected received purchase bills? This reverses each bill's posted journal entry and inventory stock-in. The bills stay on record as cancelled. This cannot be undone.",
      run: handleBulkCancel,
    },
    exportSelectedAction("purchase-bills-selected.csv", billColumns),
  ] satisfies BulkAction<PurchaseBillRow>[]).filter((a) => a.id !== "cancel" || mayCancelBill), [handleBulkReceive, handleBulkDelete, handleBulkCancel, billColumns, mayCancelBill]);

  // "Resolve missing references" step for the product_service import column —
  // mirrors the Sales Invoices tab's own importResolvers exactly. Reads
  // `services` fresh (not captured once), so a product created inline here
  // immediately drops out of the "missing" list — see ReferenceResolver's contract.
  const importResolvers: ReferenceResolver[] = [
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
          onError={(text) => setMsg({ type: "err", text })}
          onNotice={(text) => setStockNotes((shown) => withMoreStockSentences(shown, [text]))}
        />
      ),
    },
  ];

  return (
    <div className="space-y-4 max-w-ps-data mx-auto">
      {msg && (
        <div className={`flex items-center gap-2 px-4 py-3 rounded-lg text-sm ${msg.type === "ok" ? "bg-state-ready-surface text-state-ready" : "bg-state-problem-surface text-state-problem"}`}>
          {msg.type === "ok" ? <CheckCircle size={14} /> : <AlertCircle size={14} />}
          {msg.text}
          <button aria-label="Dismiss this message" onClick={() => setMsg(null)} className="ml-auto"><X size={13} /></button>
        </div>
      )}

      {/* PUR-14 — what the TDS register could not establish about the bills
          just received. NOT an error and deliberately not styled as one: the
          bill received, its journal posted and the register row was written.
          What is missing is a fact only the CA holds — a supplier's residency,
          a country and TIN for the 27Q deductee row, a date on a no-PE
          declaration, a Form 15CA. Left unfixed each one is a 26Q or 27Q that
          cannot be assembled at the quarter end, by which time the bill is
          months old.

          The last case is different and is why the wording comes from the
          backend rather than being written here: a deduction that is a CATCH-UP
          on the year's aggregate is CORRECT and looks wrong — tds_paise is not
          taxable x rate, because s.200 credits what earlier bills withheld and
          this one carries the balance. */}
      <SelfInvoicesToIssue clientId={clientId} round={selfInvoiceRound} onOpen={(billId) => setRcmDoc({ kind: "self_invoice", billId })} />
      <StockEffectNotice texts={stockNotes} onDismiss={() => setStockNotes([])} />
      {registerNotes.length > 0 && (
        <div className="rounded-lg border border-state-attention-border bg-state-attention-surface px-4 py-3">
          <div className="flex items-start gap-2">
            <AlertTriangle size={14} className="text-state-attention mt-0.5 shrink-0" />
            <div className="flex-1">
              <p className="text-sm font-medium text-ps-ink">
                Received. {registerNotes.length} thing{registerNotes.length === 1 ? "" : "s"} the
                TDS register could not establish:
              </p>
              <ul className="mt-1 space-y-0.5">
                {registerNotes.map((n, i) => (
                  <li key={i} className="text-xs text-state-attention">
                    {n.vendor ? <span className="font-medium">{n.vendor}: </span> : null}{n.text}
                  </li>
                ))}
              </ul>
              <p className="text-2xs text-state-attention mt-1.5">
                Nothing is blocked — the bill and its journal are posted. These decide which
                statement the deduction lands in and what its deductee row must carry, so they
                are cheaper to settle now than at the quarter end.
              </p>
            </div>
            <button aria-label="Dismiss these notes" onClick={() => setRegisterNotes([])} className="text-state-attention"><X size={13} /></button>
          </div>
        </div>
      )}


      {/* Summary strip */}
      <div className="grid grid-cols-2 lg:grid-cols-3 gap-3">
        {/* Design E1d's tile (POST-A-679): what is still owed carries the amber bar, the totals and the count carry none. */}
        <FigureTile label="Outstanding Payable (Selected Period)" value={loadFailed ? "—" : fmt(totalPayable)} tone="attention" />
        <FigureTile label="Total Bills (Selected Period)" value={loadFailed ? "—" : fmt(totalThisFy)} />
        <FigureTile
          label={`Bills in Selected Period${cancelledCount > 0 ? ` (+${cancelledCount} cancelled)` : ""}`}
          value={loadFailed ? "—" : live.length}
        />
      </div>

      <div className="flex justify-between items-center">
        <p className="text-xs font-semibold text-ps-body">Purchase Bills — {periodOptionLabel(periodMode, financialYear)}</p>
      </div>

      {showImport && (
        <CsvImportModal
          title="Import Purchase Bills"
          columns={PURCHASE_BILL_IMPORT_COLUMNS}
          templateFilename="purchase-bills-template.csv"
          onImport={handleImport}
          onClose={() => setShowImport(false)}
          resolvers={importResolvers}
          uploadOptions={<RatesIncludeGstChoice id="bill-import-rates" value={importRatesIncludeGst} onChange={setImportRatesIncludeGst} kind="bill" />}
        />
      )}

      <PaintedListNote from={paintedFrom} failed={loadFailed} />
      {/* Bills table — shared DataTable (search, sort, filters, pagination, export, prefs) */}
      <DataTable
        data={bills}
        columns={billColumns}
        filters={billFilters}
        getRowId={(b) => b.id}
        // POST-A-588: a row opens its bill, as an invoice row does, and carries the bill's address, so a middle-click or a Ctrl-click
        // opens the bill in a new tab.
        onRowClick={(b) => setDetailId(b.id)}
        rowHref={(b) => billDrawerHref(clientId, b.id)}
        highlightRowId={openDoc ?? null}
        loading={loading}
        error={loadFailed ? "Couldn't load purchase bills — the request failed or timed out." : null}
        onRetry={load}
        onRefresh={load}
        searchPlaceholder="Search by our ref, vendor invoice, or vendor…"
        initialSort={{ key: "bill_date", dir: "desc" }}
        exportFilename="purchase-bills"
        persistKey="purchases.bills"
        emptyTitle="No purchase bills"
        emptyDescription={`Nothing is dated in ${periodOptionLabel(periodMode, financialYear)}. Enter a supplier's bill, or bring in earlier ones from a CSV file or a Tally export.`}
        emptyAction={
          <EmptyStateActions>
            <EmptyStateAction requires={["accounting", "write"]} icon={<Plus size={14} />} label="New Bill"
              href={`/clients/${clientId}/purchases/bills/new/edit`} />
            <EmptyStateAction requires={["accounting", "write"]} variant="secondary" icon={<Upload size={14} />} label="Import from CSV"
              onClick={() => setShowImport(true)} />
            <EmptyStateAction requires={["accounting", "approve"]} variant="secondary" label="Migrate from Tally" href="/migration" />
          </EmptyStateActions>
        }
        toolbarExtra={
          <>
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
            {mayWriteBooks && (
              <button
                onClick={() => setShowImport(true)}
                className="flex items-center gap-1.5 text-xs border border-ps-border text-ps-label px-3 py-1.5 rounded-lg hover:bg-ps-bg"
              >
                <Upload size={12} /> Import
              </button>
            )}
            {mayWriteBooks && (
              <Link href={`/clients/${clientId}/purchases/bills/new/edit`}
                className="flex items-center gap-1.5 text-xs bg-gold text-brand-dark px-3 py-1.5 rounded-lg hover:bg-gold-hover">
                <Plus size={12} /> New Bill
              </Link>
            )}
          </>
        }
        bulkActions={bulkActions}
        rowActions={(b) => (
          <div className="flex items-center justify-end gap-2">
            {b.status === "draft" && (
              <Button variant="plain" size="none" onClick={() => handleReceive(b.id)} disabled={receivingId === b.id}
                className="text-xs text-link hover:underline flex items-center gap-1 disabled:opacity-50 disabled:no-underline">
                <CheckCircle size={11} /> {receivingId === b.id ? "Receiving…" : "Receive"}
              </Button>
            )}
            <button
              onClick={(e) => openMenuFor(e, b)}
              aria-haspopup="true" aria-expanded={menu?.id === b.id}
              aria-label={`Actions for bill ${b.bill_no || b.id}`}
              className="p-1 rounded hover:bg-ps-muted text-ps-label"
            >
              <MoreHorizontal size={16} />
            </button>
          </div>
        )}
      />

      {/* Row overflow menu — View details always; Edit for any non-cancelled
          bill (draft gets the full editor, received/partially-paid/paid
          gets the same editor scoped to its soft fields — see
          PurchaseBillEditor's isLocked handling); Delete for drafts only. */}
      {menu && (() => {
        const b = bills.find((x) => x.id === menu.id);
        if (!b) return null;
        return (
          <RowMenu place={menu} widthClass="w-44" onClose={() => setMenu(null)}>
              <button onClick={() => { setMenu(null); setDetailId(b.id); }}
                className="w-full flex items-center gap-2 px-3 py-2 text-left hover:bg-ps-bg text-ps-body">
                View details
              </button>
              {/* CGST Act s.31(3)(f). Offered on EVERY bill and never gated
                  here: whether the section reaches this one depends on the
                  supplier's registration, which the panel asks the server and
                  the browser must not decide. A bill it does not reach opens
                  the panel and is told why, which is the answer the CA needs. */}
              <button onClick={() => { setMenu(null); setRcmDoc({ kind: "self_invoice", billId: b.id }); }}
                className="w-full flex items-center gap-2 px-3 py-2 text-left hover:bg-ps-bg text-ps-body">
                Self-invoice (s.31(3)(f))
              </button>
              {/* AS-2 par. 6. Freight inward, insurance in transit and
                  non-creditable customs duty are part of what the stock cost;
                  the split has to be seen BEFORE the receipt, because the
                  journal it posts cannot be rewritten (migration 251). */}
              <button onClick={() => { setMenu(null); setLandedCostBillId(b.id); }}
                className="w-full flex items-center gap-2 px-3 py-2 text-left hover:bg-ps-bg text-ps-body">
                Landed costs
              </button>
              {b.status !== "cancelled" && (
                <button onClick={() => { setMenu(null); router.push(`/clients/${clientId}/purchases/bills/${b.id}/edit`); }}
                  className="w-full flex items-center gap-2 px-3 py-2 text-left hover:bg-ps-bg text-ps-body">
                  {b.status === "draft" ? "Edit draft" : "Edit"}
                </button>
              )}
              {b.status === "draft" && (
                <>
                  <div className="my-1 border-t border-ps-border" />
                  <button onClick={() => { setMenu(null); setDeleteTarget(b); }}
                    className="w-full flex items-center gap-2 px-3 py-2 text-left hover:bg-state-problem-hover text-state-problem">
                    Delete draft
                  </button>
                </>
              )}
              {b.status === "received" && mayCancelBill && (
                <>
                  <div className="my-1 border-t border-ps-border" />
                  <Button variant="plain" size="none" onClick={() => { setMenu(null); return cancelBill(b); }}
                    className="w-full flex items-center gap-2 px-3 py-2 text-left hover:bg-state-problem-hover text-state-problem">
                    Cancel bill
                  </Button>
                </>
              )}
          </RowMenu>
        );
      })()}

      {detailId && (
        <LazyPurchaseBillViewDrawer
          billId={detailId}
          clientId={clientId}
          vendorName={
            bills.find((b) => b.id === detailId)?.vendors?.name
            ?? vendors.find((v) => v.id === bills.find((b) => b.id === detailId)?.vendor_id)?.name
            ?? ""
          }
          onClose={() => setDetailId(null)}
          onEdit={(id) => router.push(`/clients/${clientId}/purchases/bills/${id}/edit`)}
          onReceive={(id) => { setDetailId(null); return handleReceive(id); }}
          onDelete={(bill) => { setDetailId(null); setDeleteTarget(bill); }}
          onDuplicate={duplicateBill}
          onCancelBill={mayCancelBill ? cancelBill : undefined}
          onChanged={load}
          // A toast above the drawer: the page's message line (setMsg) is drawn BEHIND the drawer's backdrop, so a refusal said there (a date, an amount,
          // the server's sentence) was away from the dialog it was about, and out of sight when the page was scrolled.
          onToast={(text, type) => toast({ title: text, variant: type === "success" ? "default" : "destructive" })}
        />
      )}

      {rcmDoc && (
        <RcmDocumentPanel
          clientId={clientId}
          kind={rcmDoc.kind}
          purchaseBillId={"billId" in rcmDoc ? rcmDoc.billId : undefined}
          purchasePaymentId={"paymentId" in rcmDoc ? rcmDoc.paymentId : undefined}
          onClose={() => setRcmDoc(null)}
          onIssued={() => { setSelfInvoiceRound((n) => n + 1); void load(); }}
        />
      )}

      {landedCostBillId && (
        <LandedCostPanel
          clientId={clientId}
          billId={landedCostBillId}
          onClose={() => setLandedCostBillId(null)}
          onChanged={load}
        />
      )}

      {deleteTarget && (
        <DeleteBillModal
          bill={deleteTarget}
          onConfirm={() => deleteBill(deleteTarget)}
          onClose={() => setDeleteTarget(null)}
        />
      )}
    </div>
  );
}

function DeleteBillModal({
  bill,
  onConfirm,
  onClose,
}: {
  bill: PurchaseBillRow | PurchaseBillDetail;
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
      setError(err instanceof Error ? err.message : "Failed to delete purchase bill");
    } finally {
      // The success path never lowered it, which only worked because
      // onConfirm() closes this dialog. If it ever stops doing that, Delete
      // stays disabled with no way to tell why.
      setDeleting(false);
    }
  }

  return (
    <Modal title="Delete draft purchase bill?" maxWidthClass="max-w-md" onClose={() => { if (!deleting) onClose(); }}>
        <div className="flex items-start gap-3 mb-4">
          <div className="p-2 rounded-full bg-state-problem-surface text-state-problem shrink-0"><AlertTriangle size={16} /></div>
          <div>
            <p className="text-xs text-ps-label mt-1">
              <span className="font-mono">{bill.bill_no || "This bill"}</span> will be removed from your purchase
              bill list. Only drafts can be deleted — received, partially-paid, paid and cancelled bills are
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

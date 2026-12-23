"use client";

import { paiseFromRupeeInput } from "@/lib/money/rupeeInput";
import { formatPaise } from "@/lib/money/format";
import { changedFields, formFor, type CorrectionForm } from "@/lib/fixedAssets/correction";
import { request } from "@/lib/api";
import { Fragment, useEffect, useState, useCallback, useRef } from "react";
import { useSearchParams } from "next/navigation";
import { Plus, RefreshCw, ChevronDown, ChevronRight, Trash2, TrendingDown, AlertCircle } from "lucide-react";
import { Modal } from "@/components/ui/modal";
import { Drawer } from "@/components/ui/drawer";
import { useClientNav, getCurrentFinancialYear } from "@/lib/workspace/ClientNavContext";
import FinancialYearPicker from "@/components/FinancialYearPicker";
import { getSupabaseClient } from "@/lib/supabase/client";
import { selectAll } from "@/lib/supabase/selectAll";
import { fetchActiveBankAccounts } from "@/lib/banking/activeBankAccounts";
import { TableSkeleton, LoadingRegion, SkeletonText } from "@/components/ui/skeleton";


import { formatDate, formatDateTime, formatMonthYear, todayIstISO } from "@/lib/dates/format";
import { fyRangeFor } from "@/lib/dates/periods";
import { CwipTab } from "@/components/fixed-assets/CwipTab";
import { VerificationTab } from "@/components/fixed-assets/VerificationTab";
import { OpeningRegisterImportButton } from "@/components/fixed-assets/OpeningRegisterImport";
import { AmortisationReclassification } from "@/components/fixed-assets/AmortisationReclassification";
import { AssetMovements } from "@/components/fixed-assets/AssetMovements";
import { IncomeTaxBlockField } from "@/components/fixed-assets/IncomeTaxBlockField";
import { OpeningCreditFields } from "@/components/fixed-assets/OpeningCreditFields";
import { RegisterLedgerTieOut } from "@/components/fixed-assets/RegisterLedgerTieOut";
import { ComponentOfField, withComponentsUnderTheirAsset } from "@/components/fixed-assets/AssetComponents";
import type { LifeState, RemainingLife, RemainingLifeYear, UnfinishedReversal } from "@/lib/fixedAssets/depreciationShapes";
import { openedAt } from "@/lib/accounting/sourceDocument";
import { PAYMENT_MODES, isCashMode } from "@/lib/payments/modes";
import { Callout, GapList } from "@/components/ui/callout";
import { arrayOrEmpty, objectWithLists } from "@/lib/api/shape";
import { Button } from "@/components/ui/button";
import { DateInput } from "@/components/ui/date-input";
import { useDateProblems } from "@/lib/dates/useDateProblems";
import { useUnsavedChanges } from "@/lib/invoices/dirtyState";
import { confirmDialog } from "@/components/ui/confirm-dialog";
import { omitKeys, useDirtyFields } from "@/lib/forms/useDirtyFields";
import { PageHeader } from "@/components/ui/page-header";
import { EmptyState } from "@/components/ui/states";
import { EmptyStateAction, EmptyStateActions } from "@/components/ui/empty-state-action";
import { istToday } from "@/lib/dateMath";
import { usePermissions } from "@/lib/auth/AuthContext";
import { explainMfaRefusal } from "@/lib/auth/mfaRefusal";
// NO local API base and no bare fetch. Every call on this screen used to be
// `fetch(`${API}/api/fixed-assets/...`, { credentials: "include" })`, and
// `credentials` carries a COOKIE — which this API does not read. core/auth.py
// accepts an Authorization header and nothing else, and every route in
// routers/fixed_assets.py is Depends(rbac("accounting", …)), so all seven
// calls answered 401 in production and the whole screen was dead. `request`
// from lib/api is the one client that attaches the Bearer token (and refreshes
// it once on a 401, and reads a refusal out of `detail`).

type FATab = "register" | "cwip" | "depreciation" | "disposal" | "verification" | "reports";

const TABS: { id: FATab; label: string }[] = [
  { id: "register",    label: "Asset Register" },
  { id: "cwip",        label: "Work in Progress" },
  { id: "depreciation",label: "Depreciation" },
  { id: "disposal",    label: "Disposal" },
  { id: "verification", label: "Physical Verification" },
  { id: "reports",     label: "Reports" },
];

interface Asset {
  id: string;
  asset_code?: string;
  asset_name: string;
  asset_category: string;
  location?: string;
  /** Who keeps it (migration 591); its history is the movement panel's. */
  custodian?: string | null;
  purchase_date: string;
  purchase_cost_paise: number;
  salvage_value_paise: number;
  depreciation_method: "WDV" | "SL";
  wdv_rate_percent?: number;
  useful_life_years?: number;
  accumulated_depreciation_paise: number;
  is_disposed: boolean;
  /** Set only where is_disposed. The Reports tab needs it to tell a
   *  disposal IN THE YEAR BEING REPORTED from every disposal ever
   *  recorded, which is what that panel used to show (FA-15). */
  disposal_date?: string | null;
  current_wdv_paise?: number;
  /** DERIVED IN THE BROWSER, and not a column — which is why it is not called
   *  `status`. `fixed_assets` has no status; this is computed from
   *  `is_disposed` and how far the accumulated depreciation has got.
   *
   *  The rename came from a guard: `test_frontend_status_values_match_the_check_pg`
   *  reads every status literal a screen uses and checks it against the CHECK
   *  constraints of the tables that screen reads. This page only started
   *  reading `purchase_bills` (for the FA-07 bill picker), and the moment it
   *  did, "disposed" and "fully_depreciated" began failing against that
   *  table's CHECK — correctly, because a reader cannot tell a browser label
   *  from a column value when both are spelled `status`. */
  lifecycle: "active" | "disposed" | "fully_depreciated";
  notes?: string;
  /** IT Act §32, not Schedule II — a different system, per BLOCK. Read here so
   *  the correction drawer shows what is already recorded rather than a blank
   *  that reads as "not set". */
  it_block_key?: string | null;
  put_to_use_date?: string | null;
  /** The asset this row is a significant part of (Schedule II para 4(a), POST-B-214, migration 825); null for a whole asset. */
  component_of?: string | null;
  /** An asset brought over, and the input credit on its purchase (POST-B-226): read here so the correction drawer shows what is recorded. */
  opening_position_date?: string | null;
  igst_paise?: number | null;
  cgst_paise?: number | null;
  sgst_paise?: number | null;
  itc_eligible?: boolean | null;
}

// fixed_assets has no status column (migration 025/054) — routers/
// fixed_assets.py never computes one either, only current_wdv_paise. Derive
// the display status the same way the backend's own "fully depreciated"
// check does (_compute_annual_depreciation: wdv_now <= salvage).
function assetLifecycle(a: Pick<Asset, "is_disposed" | "purchase_cost_paise" | "accumulated_depreciation_paise" | "salvage_value_paise">): Asset["lifecycle"] {
  if (a.is_disposed) return "disposed";
  const wdv = a.purchase_cost_paise - a.accumulated_depreciation_paise;
  return wdv <= a.salvage_value_paise ? "fully_depreciated" : "active";
}

// Companies Act 2013, Schedule II Part C — the categories and the useful LIVES
// the statute prescribes, served by GET /api/fixed-assets/categories and never
// held here.
//
// This page used to carry its own CATEGORIES list and its own WDV_RATES table.
// The backend carried an identical pair, and both were wrong in the same way:
// they were mostly INCOME TAX ACT block rates under a "Companies Act 2013 Sch
// II" label, with the correct ten-year figure sitting against Vehicles, which
// Schedule II gives eight years. Two copies of a statutory table is how that
// survives — so there is one now, in apps/api, and this is its shape.
interface ScheduleIIClass {
  label: string;
  /** null where Schedule II prescribes no life (intangibles, "Other", land). */
  useful_life_years: number | null;
  /** Derived from the life: R = 1 − (residual/cost)^(1/n). null where there is none. */
  wdv_rate_percent: number | null;
}

interface AssetCategory {
  category: string;
  depreciable: boolean;
  residual_value_cap_percent: number;
  classes: ScheduleIIClass[];
}

/** What one asset's range run did, as routers/fixed_assets.run_depreciation
 *  reports it. `reason` is the sentence the single-month endpoint would have
 *  raised — a locked period, an asset with no statutory rate, a fully
 *  depreciated one. A batch that says only "done" cannot be acted on. */
interface RunAssetResult {
  asset_id: string;
  asset_code: string | null;
  asset_name: string | null;
  months_posted: number;
  depreciation_paise: number;
  stopped_at: string | null;
  reason: string | null;
}

/** One call of the chunked run. `remaining_months` is non-zero only when the
 *  server's cap was hit, and the same request resumes from where it stopped. */
interface DepreciationRun {
  months_posted: number;
  depreciation_paise: number;
  assets_considered: number;
  assets: RunAssetResult[];
  remaining_months: number;
  chunk_limit: number;
}

/** A schedule row as routers/fixed_assets.py computes it — the charge, and the
 *  basis it was computed on. Nothing on this page recomputes any of it. */
interface ScheduleRow {
  asset_id: string;
  asset_code?: string | null;
  asset_name: string;
  asset_category: string;
  purchase_cost_paise: number;
  accumulated_paise: number;
  current_wdv_paise: number;
  annual_depreciation_paise: number;
  monthly_depreciation_paise: number;
  depreciation_method: "WDV" | "SL";
  salvage_value_paise: number;
  wdv_rate_percent?: number | null;
  useful_life_years?: number | null;
  depreciation_posted_through?: string | null;
  /** A reversal that claimed this asset and did not finish (POST-A-349), in the server's own words. `can_finish_now` is false while
   *  that reversal may still be running; the sentence says until when, in IST. */
  unfinished_reversal?: UnfinishedReversal | null;
  /** Set where the asset has no statutory basis for a charge — shown as a
   *  reason beside the zero, because a zero with no reason reads as "nothing
   *  to depreciate". */
  statutory_gap?: string | null;
}

/** What the create form says under the rate (or life) field. It repeats the
 *  class the backend served back to the CA — the life, the rate derived from
 *  it, and the residual cap it came from — and says plainly where Schedule II
 *  prescribes nothing. It computes no rate of its own. */
function scheduleIINote(cat: AssetCategory | undefined, cls: ScheduleIIClass | undefined, method: "WDV" | "SL"): string {
  if (!cat || !cls) return "Companies Act 2013, Schedule II Part C.";
  if (!cat.depreciable) {
    return `${cat.category} is not depreciated under Schedule II — there is no useful life to spread a cost over.`;
  }
  if (cls.useful_life_years == null) {
    return `Schedule II prescribes no useful life for ${cat.category}, so there is no rate to pre-fill — `
      + `record the ${method === "WDV" ? "rate" : "life"} the CA has determined. `
      + `Intangibles are amortised under AS 26 / Ind AS 38.`;
  }
  return `Schedule II Part C: ${cls.label} — ${cls.useful_life_years} years, which is `
    + `${cls.wdv_rate_percent}% on the written-down value at the `
    + `${cat.residual_value_cap_percent}% residual cap. Change it where the CA has `
    + `determined a different life.`;
}

/** The sentence out of a refusal. FastAPI answers with {"detail": "..."} and
 *  these details are written for the CA — "Depreciation for 2026-09 has not
 *  been posted". Swallowing them is what made a skipped month invisible. */
/** Every backend response is { success, data, error } (models/common.api_response); `detail` is FastAPI's own shape for a 4xx
 *  and rides along so refusalMessage can read either, the authenticator's refusal said as the set-up sentence. */
interface ApiEnvelope<T = unknown> { success: boolean; data?: T; error?: string; detail?: unknown }

function refusalMessage(body: { detail?: unknown; error?: unknown }, fallback: string): string {
  const detail = body?.detail ?? body?.error;
  if (typeof detail === "string" && detail.trim()) return explainMfaRefusal(detail.trim());
  return fallback;
}

// The one formatter (lib/money/format.ts). This page wrote its own with a MINIMUM
// of 0 decimals and a maximum of 2, so a cost of ₹5,83,333.30 printed
// "₹5,83,333.3" (and ₹5,83,333.00 as "₹5,83,333"), a column no one can add up by
// eye: D5 says two decimals, always (PRE-A-001). An absent figure is a dash.
function fmt(paise: number) {
  return formatPaise(paise);
}

// ── Main Page ──────────────────────────────────────────────────────────────

export default function FixedAssetsPage() {
  const { clientId } = useClientNav();
  // Was a read-only "FY 2026-27" pill fed by the header selector. It is now
  // the control itself: the badge always said which year the depreciation
  // below belonged to, but changing it meant leaving the page to do it.
  const [financialYear, setFinancialYear] = useState(getCurrentFinancialYear());
  const [tab, setTab] = useState<FATab>("register");
  // ACC-22 — a ledger row's drill-through arrives as ?tab=<id>&doc=<uuid>. All
  // four asset sources (acquisition, depreciation, disposal, and the two CWIP
  // ones) name a row on THIS screen, so the tab decides which list and the doc
  // rings the row. Read in an effect: static export, no `window` during render.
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
    if (t && TABS.some((x) => x.id === t)) setTab(t as FATab);
    setOpenDoc(doc);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [tabParam, docParam]);

  return (
    <div className="flex flex-col h-full bg-ps-bg">
      {/* Header */}
      <PageHeader
        title="Fixed Assets"
        subtitle="Companies Act 2013, Schedule II — WDV &amp; SL depreciation"
        actions={
          <FinancialYearPicker value={financialYear} onChange={setFinancialYear} />
        }
        className="bg-white border-b border-ps-border px-4 sm:px-6 py-4 shrink-0"
      />

      {/* Tabs */}
      <div className="bg-white border-b border-ps-border px-4 sm:px-6 shrink-0">
        <nav className="flex gap-0 ps-tabs">
          {TABS.map((t) => (
            <button
              key={t.id}
              onClick={() => setTab(t.id)}
              className={`px-4 py-3 text-xs font-medium border-b-2 transition-colors ${
                tab === t.id
                  ? "border-brand text-brand"
                  : "border-transparent text-ps-label hover:text-ps-ink"
              }`}
            >
              {t.label}
            </button>
          ))}
        </nav>
      </div>

      {/* Body */}
      <div className="flex-1 overflow-y-auto p-4 sm:p-6">
        {tab === "register"     && <RegisterTab    clientId={clientId} openDoc={openDoc} />}
        {/* Capital work-in-progress (FA-11a). The schedules are AS AT the end
            of the selected financial year — Schedule III's ageing is a
            reporting-date figure, and a project capitalised in June is work in
            progress in a 31 March note and a fixed asset in a September one. */}
        {tab === "cwip"         && <CwipTab clientId={clientId} openDoc={openDoc}
                                     asOf={fyRangeFor(financialYear).end} />}
        {tab === "depreciation" && <DepreciationTab clientId={clientId} />}
        {tab === "disposal"     && <DisposalTab     clientId={clientId} />}
        {/* The physical count of the assets, the audit's working paper (POST-A-112, migration 592). */}
        {tab === "verification" && <VerificationTab clientId={clientId} />}
        {tab === "reports"      && <AssetMovementTab clientId={clientId} financialYear={financialYear} />}
      </div>
    </div>
  );
}

// ── Asset Register ─────────────────────────────────────────────────────────

export function RegisterTab({ clientId, openDoc }:
    { clientId: string;
      /** ACC-22 — the asset a ledger drill-through arrived at. */
      openDoc?: string | null }) {
  // Every write on this register (add, import the opening register, correct, delete, post or reverse depreciation, dispose) asks
  // `accounting` `write`, a Manager's or a Partner's; the controls were drawn to an Executive, whose `accounting` is read only,
  // and came back refused (POST-A-455).
  const mayWriteBooks = usePermissions().can("accounting", "write");
  const [assets, setAssets] = useState<Asset[]>([]);
  const [loading, setLoading] = useState(true);
  // True when the LAST load failed (thrown/PostgREST error) rather than the
  // client genuinely having no assets — without this a failed load renders
  // identically to an empty register: "No assets" + Gross/Net Block ₹0 (M17).
  const [loadFailed, setLoadFailed] = useState(false);
  const [showAdd, setShowAdd] = useState(false);
  const [expanded, setExpanded] = useState<string | null>(null);
  const [correcting, setCorrecting] = useState<Asset | null>(null);
  const [deleting, setDeleting] = useState<Asset | null>(null);

  const load = useCallback(async () => {
    if (!clientId || clientId === "_placeholder") { setLoading(false); return; }
    setLoading(true);
    try {
      // Direct Supabase, not api.fixed-assets.list(): that endpoint is a client-scoped select (RLS enforces firm_id) of the
      // assets not disposed, plus one derived field (current_wdv_paise = cost less accumulated depreciation, worked out on
      // every read, see routers/fixed_assets.py:list_assets). No business logic here worth an extra backend hop for.
      const supabase = getSupabaseClient();
      const { data, error } = await selectAll(() => supabase
        .from("fixed_assets")
        .select("id, asset_code, asset_name, asset_category, location, custodian, purchase_date, purchase_cost_paise, salvage_value_paise, depreciation_method, wdv_rate_percent, useful_life_years, accumulated_depreciation_paise, is_disposed, notes, it_block_key, put_to_use_date, component_of, opening_position_date, igst_paise, cgst_paise, sgst_paise, itc_eligible")
        .eq("client_id", clientId)
        .eq("is_disposed", false)
        // SOFT-DELETED ASSETS ARE NOT ON THE REGISTER. The API excludes them everywhere; without this filter a deleted
        // asset stayed in the grid and its cost in the Gross Block, though the Delete dialog says it leaves the register.
        .is("deleted_at", null)
        .order("purchase_date", { ascending: false })
        .order("id"));
      // A non-null PostgREST error is a real failure, not an empty register.
      if (error) throw error;
      const rows = ((data as Omit<Asset, "current_wdv_paise" | "lifecycle">[]) ?? []).map((a) => ({
        ...a,
        current_wdv_paise: a.purchase_cost_paise - a.accumulated_depreciation_paise,
        lifecycle: assetLifecycle(a),
      }));
      setAssets(withComponentsUnderTheirAsset(rows));
      setLoadFailed(false);
    } catch {
      setAssets([]); setLoadFailed(true);
    } finally {
      // In a finally rather than after the catch: a throw from inside the catch
      // (or a `return` added inside the try later) would skip a trailing call
      // and leave this tab as a permanent skeleton.
      setLoading(false);
    }
  }, [clientId]);

  useEffect(() => { load(); }, [load]);

  const LIFECYCLE_BADGE: Record<string, string> = {
    active:             "bg-state-ready-surface text-state-ready",
    disposed:           "bg-state-problem-surface text-state-problem",
    fully_depreciated:  "bg-state-done-surface text-state-done",
  };

  // Summary stats
  const totalCost  = assets.reduce((s, a) => s + a.purchase_cost_paise, 0);
  const totalAccum = assets.reduce((s, a) => s + a.accumulated_depreciation_paise, 0);
  const totalWDV   = totalCost - totalAccum;

  return (
    <div className="space-y-4 max-w-ps-data mx-auto">
      {/* Summary cards */}
      <div className="grid grid-cols-3 gap-4 max-sm:grid-cols-1 max-sm:gap-2">
        {[
          // `loading` is checked FIRST and separately from `loadFailed`: on
          // every navigation to this tab, `assets` starts at `[]` before the
          // fetch resolves, and reading that as "0 assets, ₹0 Gross Block" is
          // indistinguishable from a client that genuinely has none — the
          // register with real assets in it flashed exactly that for however
          // long the fetch took, with nothing on screen saying it was still
          // loading.
          { label: "Gross Block", value: loading ? "…" : loadFailed ? "—" : fmt(totalCost), accent: "blue" },
          { label: "Accumulated Depreciation", value: loading ? "…" : loadFailed ? "—" : fmt(totalAccum), accent: "amber" },
          { label: "Net Block (WDV)", value: loading ? "…" : loadFailed ? "—" : fmt(totalWDV), accent: "green" },
        ].map((c) => (
          <div key={c.label} className="bg-white rounded-xl border border-ps-border px-5 py-4 shadow-sm">
            <p className="text-2xs text-ps-hint font-medium">{c.label}</p>
            <p className="text-lg font-bold text-ps-ink mt-1 font-mono">{c.value}</p>
          </div>
        ))}
      </div>

      {/* Table header */}
      <div className="flex items-center justify-between">
        {/* Blank while the register is being read: a count is not known until then, and the table below draws the placeholder
            (and the slow-server sentence) for the same read. */}
        <p className="text-xs font-semibold text-ps-body">
          {loading ? "\u00a0" : `${assets.length} asset${assets.length !== 1 ? "s" : ""}`}
        </p>
        <div className="flex gap-2">
          <button onClick={load} aria-label="Reload" title="Reload" className="p-1.5 rounded border border-ps-border hover:bg-ps-bg text-ps-label">
            <RefreshCw size={13} className={loading ? "animate-spin" : ""} />
          </button>
          {/* A migrated client's register, with the depreciation each asset
              already carries (accounting-18). Posts nothing to the ledger. */}
          {mayWriteBooks && (
            <>
              <OpeningRegisterImportButton clientId={clientId} onImported={load} />
              <button onClick={() => setShowAdd(true)} className="flex items-center gap-1.5 text-xs bg-gold text-brand-dark px-3 py-1.5 rounded-lg hover:bg-gold-hover">
                <Plus size={12} /> Add Asset
              </button>
            </>
          )}
        </div>
      </div>

      {loading ? (
        <TableSkeleton cols={11} rows={4} />
      ) : loadFailed ? (
        <div className="bg-white rounded-xl border border-ps-border text-center py-16 space-y-3 shadow-sm">
          <p className="text-sm text-state-problem font-medium">Couldn&apos;t load the asset register — the request failed or timed out.</p>
          <button onClick={load} className="text-xs px-3 py-1.5 border border-ps-border rounded-lg hover:bg-ps-bg text-ps-body">Retry</button>
        </div>
      ) : assets.length === 0 ? (
        <div className="bg-white rounded-xl border border-ps-border shadow-sm">
          <EmptyState
            icon={<TrendingDown size={32} />}
            title="No assets added yet"
            description="Record each fixed asset once: its cost, the date it was put to use and how it is depreciated. Depreciation, the asset register and the fixed-asset note are worked out from that."
            action={
              <EmptyStateActions>
                <EmptyStateAction requires={["accounting", "write"]} icon={<Plus size={14} />} label="Add Asset"
                  onClick={() => setShowAdd(true)} />
              </EmptyStateActions>
            }
          />
        </div>
      ) : (
        <div className="bg-white rounded-xl border border-ps-border overflow-hidden shadow-sm">
          <table className="w-full text-xs">
            <thead>
              <tr className="border-b border-ps-border text-ps-label bg-ps-bg">
                <th className="px-4 py-3 text-left font-semibold w-5"></th>
                <th className="px-2 py-3 text-left font-semibold">Code</th>
                <th className="px-3 py-3 text-left font-semibold">Asset Name</th>
                <th className="px-3 py-3 text-left font-semibold">Category</th>
                <th className="px-3 py-3 text-left font-semibold">Date</th>
                <th className="px-3 py-3 text-right font-semibold">Cost</th>
                <th className="px-3 py-3 text-right font-semibold">Accum Depn</th>
                <th className="px-3 py-3 text-right font-semibold">WDV</th>
                <th className="px-3 py-3 text-left font-semibold">Method</th>
                <th className="px-3 py-3 text-left font-semibold">Status</th>
                <th className="px-3 py-3 text-right font-semibold">Correct</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-ps-border">
              {assets.map((a) => (
                <>
                  <tr
                    key={a.id}
                    className={"hover:bg-ps-bg cursor-pointer" +
                      (openDoc && a.id === openDoc ? " bg-state-attention-surface ring-2 ring-inset ring-state-attention-border" : "")}
                    onClick={() => setExpanded(expanded === a.id ? null : a.id)}
                  >
                    <td className="px-4 py-2.5 text-ps-hint">
                      {expanded === a.id ? <ChevronDown size={12} /> : <ChevronRight size={12} />}
                    </td>
                    <td className="px-2 py-2.5 font-mono text-3xs text-ps-hint">{a.asset_code ?? "—"}</td>
                    <td className={`px-3 py-2.5 font-medium text-ps-ink${a.component_of ? " pl-7" : ""}`}>
                      {a.asset_name}
                      {a.component_of && (
                        <span className="block text-3xs font-normal text-ps-label">
                          Component of {assets.find((p) => p.id === a.component_of)?.asset_code ?? "another asset"}, depreciated over its own life
                        </span>
                      )}
                    </td>
                    <td className="px-3 py-2.5 text-ps-label">{a.asset_category}</td>
                    <td className="px-3 py-2.5 text-ps-label">{formatDate(a.purchase_date)}</td>
                    <td className="px-3 py-2.5 text-right font-mono text-ps-ink">{fmt(a.purchase_cost_paise)}</td>
                    <td className="px-3 py-2.5 text-right font-mono text-state-attention">{fmt(a.accumulated_depreciation_paise)}</td>
                    <td className="px-3 py-2.5 text-right font-mono font-semibold text-ps-ink">
                      {fmt(a.purchase_cost_paise - a.accumulated_depreciation_paise)}
                    </td>
                    <td className="px-3 py-2.5 text-ps-label">
                      {a.depreciation_method === "WDV"
                        ? `WDV ${a.wdv_rate_percent}%`
                        : `SL ${a.useful_life_years}yr`}
                    </td>
                    <td className="px-3 py-2.5">
                      <span className={`text-3xs px-1.5 py-0.5 rounded-full font-medium ${LIFECYCLE_BADGE[a.lifecycle] ?? "bg-ps-muted text-ps-label"}`}>
                        {a.lifecycle.replace("_", " ")}
                      </span>
                    </td>
                    {/* FA-10. Until this the register was final the moment it
                        was saved: a mistyped cost or a wrong category could
                        only be escaped by disposing at nil proceeds (which
                        books a fabricated loss) or by a database console. What
                        may actually be changed, and what has to be reversed
                        first, is decided by the SERVER — the refusal is shown
                        verbatim because it names the way out. */}
                    <td className="px-3 py-2.5 text-right whitespace-nowrap" onClick={e => e.stopPropagation()}>
                      {mayWriteBooks && (
                        <>
                          <button
                            onClick={() => setCorrecting(a)}
                            className="text-2xs text-link hover:underline"
                          >
                            Correct
                          </button>
                          <button
                            onClick={() => setDeleting(a)}
                            className="text-2xs text-state-problem hover:underline ml-3"
                          >
                            Delete
                          </button>
                        </>
                      )}
                    </td>
                  </tr>
                  {expanded === a.id && (
                    <tr key={`${a.id}-exp`} className="bg-ps-bg">
                      <td colSpan={11} className="px-8 py-3"><div>
                        <div className="grid grid-cols-4 gap-4 text-xs">
                          <div><span className="text-ps-hint">Location:</span> <span className="text-ps-ink">{a.location ?? "none recorded"}</span></div>
                          <div><span className="text-ps-hint">Kept by:</span> <span className="text-ps-ink">{a.custodian ?? "nobody named"}</span></div>
                          <div><span className="text-ps-hint">Salvage Value:</span> <span className="text-ps-ink font-mono">{fmt(a.salvage_value_paise)}</span></div>
                          <div><span className="text-ps-hint">Notes:</span> <span className="text-ps-ink">{a.notes ?? "—"}</span></div>
                        </div>
                        {/* Where it has been and who has kept it (POST-A-112): the server's history, and a move recorded with its date. */}
                        {/* The row takes the place and keeper the server answered with, in place: reading the whole register again would
                            swap the table for its loading state and take this panel, and what it just said, with it. */}
                        <AssetMovements assetId={a.id}
                          onMoved={(moved) => setAssets((rows) => rows.map((r) => (r.id === a.id
                            ? { ...r, location: moved.to_location ?? undefined, custodian: moved.to_custodian } : r)))} />
                      </div></td>
                    </tr>
                  )}
                </>
              ))}
            </tbody>
          </table>
        </div>
      )}

      {showAdd && <AddAssetDrawer clientId={clientId} wholeAssets={assets.filter((x) => !x.component_of)}
        onClose={() => setShowAdd(false)} onSaved={load} />}
      {correcting && (
        <CorrectAssetDrawer clientId={clientId} asset={correcting} onClose={() => setCorrecting(null)} onSaved={load}
          hasComponents={assets.some((c) => c.component_of === correcting.id)}
          wholeAssets={assets.filter((x) => !x.component_of && x.id !== correcting.id)} />
      )}
      {deleting && (
        <DeleteAssetDialog asset={deleting} onClose={() => setDeleting(null)} onSaved={load} />
      )}
    </div>
  );
}

// ── Correct an asset (FA-10) ────────────────────────────────────────────────
//
// The register was final the moment it was saved. A CA who typed ₹15,00,000 for
// ₹1,50,000, or picked the wrong category, had three ways out and all three
// were wrong: dispose at nil proceeds (a fabricated loss, and it first demands
// every unposted month be depreciated), reverse the journal through the generic
// accounting screen (the register then claims a cost the ledger no longer
// carries), or a database console.
//
// WHAT THIS SCREEN DOES NOT DECIDE
// Which fields may change, whether the acquisition journal has to be reversed
// and re-posted, whether the period is open, and whether a revised rate is
// prospective — every one of those is the server's. This form sends what was
// touched and shows the refusal verbatim, because the refusal names the way
// out ("reverse it a month at a time", "the year already carries…"). Nothing
// here recomputes a rate: the Schedule II table is served, never mirrored.

function CorrectAssetDrawer({ clientId, asset, onClose, onSaved, wholeAssets, hasComponents }:
    { clientId: string; asset: Asset; onClose: () => void; onSaved: () => void; wholeAssets: Asset[]; hasComponents: boolean }) {
  const [form, setForm] = useState<CorrectionForm>(() => formFor(asset));
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");
  // See AddAssetDrawer's submittingRef below: `disabled={saving}` alone lags
  // a genuinely back-to-back double dispatch by one render, and a correction
  // reverses and re-posts a real journal — twice, on the same typo fix, if
  // nothing guards it.
  const submittingRef = useRef(false);
  // UNSAVED TYPING (frontend_ux-23): a click on the backdrop or Cancel used to
  // throw a half-typed correction away, and a correction to a cost reverses and
  // re-posts a real journal. The form was opened from `asset`, so "dirty" is
  // simply what differs from it. A SUCCESSFUL save closes the drawer directly.
  const { dirty } = useDirtyFields(form);
  const { confirmLeave } = useUnsavedChanges(dirty && !saving, undefined, confirmDialog);
  // A save in flight holds the drawer open: Escape, the backdrop and Cancel are ignored until it answers, as the split, settle and match dialogs
  // ignore them (the shared dialogs' rule since POST-A-130). `confirmLeave` cannot hold it: it reads `dirty && !saving` and so resolves true,
  // without a question, the moment a save starts, and a drawer closed mid-request loses a refusal or, on success, closes the NEXT drawer.
  const leave = async () => { if (submittingRef.current) return; if (await confirmLeave()) onClose(); };

  const set = (k: keyof CorrectionForm, v: string) => setForm(f => ({ ...f, [k]: v }));

  async function save() {
    if (submittingRef.current) return;
    setError("");
    // Only what the CA actually CHANGED is sent, so the server can tell a
    // rename from a cost correction. Sending the whole form back would put
    // purchase_cost_paise in every request and reverse and re-post a real
    // acquisition journal for a typo in a name field. lib/fixedAssets/
    // correction.ts is that diff and the tests that hold it.
    const diff = changedFields(asset, form);
    if (!diff.ok) { setError(diff.error); return; }
    const body = diff.body;

    submittingRef.current = true;
    setSaving(true);
    try {
      const j = await request<ApiEnvelope>(`/api/fixed-assets/${asset.id}`, {
        method: "PATCH", body: JSON.stringify(body),
      });
      // This router may answer a refusal as HTTP 200 with success:false (it is
      // not yet converted, POST-A-033): an unchecked call would show "saved"
      // for a request the server declined.
      if (!j.success) throw new Error(refusalMessage(j, "Could not correct the asset."));
      onSaved(); onClose();
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : "Could not correct the asset.");
    } finally {
      submittingRef.current = false;
      setSaving(false);
    }
  }

  return (
    <Drawer open onClose={() => { if (!saving) (leave)(); }} ariaLabel={`Correct ${asset.asset_code ?? asset.asset_name}`} widthClass="sm:max-w-md">
      <div className="p-4 sm:p-6 space-y-4">
        <div>
          <h3 className="text-sm font-semibold text-ps-ink">Correct {asset.asset_code ?? asset.asset_name}</h3>
          <p className="text-2xs text-ps-hint mt-1">
            {asset.opening_position_date
              ? "Its cost and its accumulated depreciation are the opening balances', so they are not corrected here."
              : "A change to the cost reverses the acquisition journal and re-posts it."} A
            revised rate or life applies from the next financial year, never to a month already posted.
          </p>
        </div>

        {[
          { k: "asset_name" as const,        label: "Asset name" },
          { k: "location" as const,          label: "Location" },
          { k: "custodian" as const,         label: "Kept by" },
          { k: "purchase_cost_rs" as const,  label: "Purchase cost (₹)" },
          { k: "salvage_value_rs" as const,  label: "Salvage value (₹)" },
          { k: "wdv_rate_percent" as const,  label: "WDV rate (%)" },
          { k: "useful_life_years" as const, label: "Useful life (years)" },
          { k: "notes" as const,             label: "Notes" },
          // IT Act §32, not Schedule II: a fact with no GL consequence (the block below is the other).
          { k: "put_to_use_date" as const,   label: "Put to use on (§32, not the purchase date)" },
          { k: "reason" as const,            label: "Why (recorded on the audit trail)" },
        ].map(f => (
          <div key={f.k}>
            <label className="block text-2xs font-medium text-ps-label mb-1">{f.label}</label>
            <input aria-label={f.label}
              className="w-full border border-ps-border rounded-lg px-3 py-2 text-xs text-ps-ink focus:outline-none focus:ring-2 focus:ring-brand-light"
              value={form[f.k]}
              onChange={e => set(f.k, e.target.value)}
            />
          </div>
        ))}

        <IncomeTaxBlockField clientId={clientId} value={form.it_block_key} onFile={asset.it_block_key ?? ""} onChange={(v) => set("it_block_key", v)} />
        {asset.opening_position_date && <OpeningCreditFields form={form} set={set} />}
        <ComponentOfField value={form.component_of} onChange={(v) => set("component_of", v)} choices={wholeAssets}
          hasComponents={hasComponents} />

        {error && <Callout tone="problem">{error}</Callout>}

        <div className="flex gap-2 pt-2">
          <button disabled={saving} onClick={leave} className="flex-1 text-xs border border-ps-border rounded-lg py-2 text-ps-body hover:bg-ps-bg">Cancel</button>
          <Button variant="plain" size="none" onClick={save} disabled={saving} className="flex-1 text-xs bg-gold text-brand-dark rounded-lg py-2 hover:bg-gold-hover disabled:opacity-50">
            {saving ? "Saving…" : "Save correction"}
          </Button>
        </div>
      </div>
    </Drawer>
  );
}

// ── Delete an asset created by mistake (FA-10) ──────────────────────────────

function DeleteAssetDialog({ asset, onClose, onSaved }: { asset: Asset; onClose: () => void; onSaved: () => void }) {
  const [working, setWorking] = useState(false);
  const [error, setError] = useState("");

  async function remove() {
    setError(""); setWorking(true);
    try {
      const j = await request<ApiEnvelope>(`/api/fixed-assets/${asset.id}`, { method: "DELETE" });
      if (!j.success) throw new Error(refusalMessage(j, "Could not delete the asset."));
      onSaved(); onClose();
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : "Could not delete the asset.");
    } finally {
      setWorking(false);
    }
  }

  return (
    <Modal title={`Delete ${asset.asset_code ?? asset.asset_name}?`} onClose={() => { if (!working) onClose(); }}>
      <div className="flex gap-2">
        <Trash2 size={15} className="text-state-problem shrink-0 mt-0.5" />
        <p className="text-2xs text-ps-label">
          For an asset created by mistake. Its acquisition journal is reversed and the
          asset leaves the register — its code is kept so no later asset can take it.
          An asset with depreciation posted against it cannot be deleted; reverse the
          months first.
        </p>
      </div>

      {error && <Callout tone="problem">{error}</Callout>}

      <div className="flex gap-2">
        <button onClick={onClose} disabled={working} className="flex-1 text-xs border border-ps-border rounded-lg py-2 text-ps-body hover:bg-ps-bg disabled:opacity-50">Cancel</button>
        <Button variant="plain" size="none" onClick={remove} disabled={working} className="flex-1 text-xs bg-state-problem text-white rounded-lg py-2 hover:bg-state-problem/90 disabled:opacity-50">
          {working ? "Deleting…" : "Delete asset"}
        </Button>
      </div>
    </Modal>
  );
}

// ── Add Asset Drawer ────────────────────────────────────────────────────────

function AddAssetDrawer({ clientId, onClose, onSaved, wholeAssets }:
    { clientId: string; onClose: () => void; onSaved: () => void; wholeAssets: Asset[] }) {
  const [categories, setCategories] = useState<AssetCategory[]>([]);
  const [catsLoading, setCatsLoading] = useState(true);
  const [catsFailed, setCatsFailed] = useState(false);
  const [form, setForm] = useState({
    asset_name:            "",
    asset_category:        "",
    schedule_ii_class:     0,
    asset_code:            "",
    location:              "",
    custodian:             "",
    component_of:          "",
    purchase_date:         todayIstISO(),
    purchase_cost_paise:   "",
    salvage_value_paise:   "0",
    depreciation_method:   "WDV" as "WDV" | "SL",
    wdv_rate_percent:      "",
    useful_life_years:     "",
    notes:                 "",
    // ── FA-07: how it was acquired, and from whom ───────────────────────────
    // The backend has carried all of this since migration 343 — the model
    // refuses `from_bill` without a bill, `credit` without a vendor and tax
    // without an ITC answer, and the posting kernel writes a DIFFERENT credit
    // leg for each mode. No screen collected any of it, so every asset created
    // from the product defaulted to `paid` with no bank account, and a machine
    // bought on credit was booked as if cash had left the building.
    acquisition_mode:      "paid" as "paid" | "credit" | "from_bill",
    vendor_id:             "",
    purchase_bill_id:      "",
    bank_account_id:       "",
    payment_mode:          "bank",
    igst_paise:            "",
    cgst_paise:            "",
    sgst_paise:            "",
    // "" = not answered. The model REFUSES tax with no answer here, because
    // whether CGST Act §17(5) blocks the credit changes both the balance sheet
    // and the depreciable cost — blocked tax is capitalised and depreciates.
    itc_eligible:          "" as "" | "yes" | "no",
    itc_blocked_reason:    "",
    // "" = the CA has not said, and that is the honest default. CGST Rule 43
    // spreads the credit on a COMMON capital good over sixty months; an asset
    // used only for exempt supplies never had the credit and one used only for
    // taxable or zero-rated supplies keeps all of it. Guessing is unsafe both
    // ways, so an unanswered asset is reported as a gap in the Rule 43 working
    // rather than apportioned or left out silently.
    rule_43_use:           "" as "" | "common" | "exclusively_exempt" | "exclusively_taxable",
    // IT-09, migration 406. A TRI-STATE on the form, because "" is what an
    // asset arrives in and is a real third answer: the §32 working names an
    // unanswered addition rather than treating it as refused.
    additional_depreciation_eligible: "" as "" | "yes" | "no",
  });
  const [vendors, setVendors] = useState<{ id: string; name: string }[]>([]);
  const [bankAccounts, setBankAccounts] = useState<{ id: string; bank_name: string; account_no: string }[]>([]);
  const [bankAccountsUnreadable, setBankAccountsUnreadable] = useState(false);
  const [vendorBills, setVendorBills] = useState<{ id: string; bill_no: string | null; our_reference: string | null; bill_date: string | null }[]>([]);
  // A read of the vendor's bills that did not come is not a vendor with none (POST-A-527): the picker says so.
  const [vendorBillsUnread, setVendorBillsUnread] = useState(false);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");
  // `disabled={saving}` alone is not a submission guard: it only takes effect
  // once React re-renders and commits the DOM update, which happens AFTER
  // this handler returns (or suspends at its first await) — not before. Two
  // click events queued back to back (a stray duplicate dispatch, not a
  // deliberate double-click) both run before that commit lands, both read
  // `saving` as it was BEFORE either call, and both reach POST
  // /api/fixed-assets, which is exactly how one click produced two identical
  // assets with the full cost each. A ref has no such lag — it is read and
  // set on the same synchronous tick as the call itself, so the second of two
  // back-to-back invocations sees it already set and returns immediately.
  const submittingRef = useRef(false);
  // Text that is not a date reads as blank to the form (frontend_ux-19).
  const dates = useDateProblems();

  // UNSAVED TYPING (frontend_ux-23). Everything the person typed or picked — and
  // NOT the four fields the category list fills in when it arrives (category,
  // class, rate, life), or the drawer would be "dirty" the instant it finished
  // loading. The four are named and the rest is watched, so a field added to this
  // form later is guarded without anybody remembering to say so.
  const { dirty } = useDirtyFields(omitKeys(form, [
    "asset_category", "schedule_ii_class", "wdv_rate_percent", "useful_life_years",
  ]));
  const { confirmLeave } = useUnsavedChanges(dirty && !saving, undefined, confirmDialog);
  // A save in flight holds the drawer open: Escape, the backdrop and Cancel are ignored until it answers, as the split, settle and match dialogs
  // ignore them (the shared dialogs' rule since POST-A-130). `confirmLeave` cannot hold it: it reads `dirty && !saving` and so resolves true,
  // without a question, the moment a save starts, and a drawer closed mid-request loses a refusal or, on success, closes the NEXT drawer.
  const leave = async () => { if (submittingRef.current) return; if (await confirmLeave()) onClose(); };

  // Picking a category (or one of its Schedule II classes) pre-fills BOTH the
  // life and the rate from the same served row — they are one figure and its
  // derivation, so they can never be filled in from different places again.
  const applyClass = useCallback((cats: AssetCategory[], category: string, index: number) => {
    const cls = cats.find(c => c.category === category)?.classes[index];
    setForm(f => ({
      ...f,
      asset_category:    category,
      schedule_ii_class: index,
      // Left BLANK where Schedule II prescribes nothing (intangibles, "Other"):
      // the CA records what they determined, and the backend refuses the asset
      // rather than defaulting to a plausible number.
      wdv_rate_percent:  cls?.wdv_rate_percent != null ? String(cls.wdv_rate_percent) : "",
      useful_life_years: cls?.useful_life_years != null ? String(cls.useful_life_years) : "",
    }));
  }, []);

  const loadCategories = useCallback(async () => {
    setCatsLoading(true);
    try {
      const j = await request<ApiEnvelope<AssetCategory[]>>(`/api/fixed-assets/categories?client_id=${clientId}`);
      if (!j.success) throw new Error(refusalMessage(j, "Failed to load categories"));
      // A category without its list of classes keeps its place with none, and a payload that is not a list is no categories
      // (POST-A-149): the class picker reads `selected.classes.length`.
      const cats: AssetCategory[] = arrayOrEmpty<AssetCategory>(j.data)
        .filter((c) => c !== null && typeof c === "object")
        .map((c) => ({ ...c, classes: arrayOrEmpty(c.classes) }));
      setCategories(cats);
      setCatsFailed(cats.length === 0);
      if (cats.length) applyClass(cats, cats[0].category, 0);
    } catch {
      setCategories([]); setCatsFailed(true);
    } finally {
      setCatsLoading(false);
    }
  }, [clientId, applyClass]);

  useEffect(() => { loadCategories(); }, [loadCategories]);

  // The counterparties the acquisition can name. The vendors are read straight
  // from PostgREST like every other picker on this screen, and RLS is the access
  // control on that path (CLAUDE.md, "The frontend's second data path"); the
  // bank accounts are asked of the server (POST-A-010), which asks the caller's
  // Banking permission.
  useEffect(() => {
    if (!clientId || clientId === "_placeholder") return;
    (async () => {
      const sb = getSupabaseClient();
      const [v, b] = await Promise.all([
        selectAll(() => sb.from("vendors").select("id, name")
          .eq("client_id", clientId).eq("is_active", true).order("name").order("id")),
        fetchActiveBankAccounts(clientId).catch(() => null),
      ]);
      setVendors((v.data as { id: string; name: string }[]) ?? []);
      setBankAccounts(b ?? []);
      setBankAccountsUnreadable(b === null);
    })();
  }, [clientId]);

  // The bills THIS vendor has open. Scoped to the vendor because capitalising
  // somebody else's bill would reclassify cost out of a purchase the client
  // never made, and a flat list of every bill is how that happens.
  useEffect(() => {
    if (form.acquisition_mode !== "from_bill" || !form.vendor_id) { setVendorBills([]); setVendorBillsUnread(false); return; }
    let cancelled = false;
    (async () => {
      const supabaseForBills = getSupabaseClient();
      const { data, error } = await selectAll(() => supabaseForBills
        .from("purchase_bills")
        .select("id, bill_no, our_reference, bill_date")
        .eq("client_id", clientId).eq("vendor_id", form.vendor_id)
        .in("status", ["received", "partially_paid", "paid"])
        .order("bill_date", { ascending: false }).order("id"));
      // The pager hands a failure back as `error` and does not throw.
      if (!cancelled) { setVendorBillsUnread(!!error); setVendorBills(error ? [] : (data as typeof vendorBills) ?? []); }
    })();
    return () => { cancelled = true; };
  }, [clientId, form.acquisition_mode, form.vendor_id]);

  const selected = categories.find(c => c.category === form.asset_category);
  const selectedClass = selected?.classes[form.schedule_ii_class];

  async function save() {
    if (submittingRef.current) return;
    if (dates.first) { dates.refuseWith(setError, undefined, ""); return; }
    if (!form.asset_name || !form.purchase_cost_paise) { setError("Asset name and cost are required."); return; }
    if (!form.asset_category) { setError("Pick a category."); return; }
    // The field names still say _paise (they are the payload keys); what the CA
    // types into them is rupees, and this is what reads it exactly.
    const cost = paiseFromRupeeInput(form.purchase_cost_paise);
    const salvage = paiseFromRupeeInput(form.salvage_value_paise || "0");
    if (cost === null || salvage === null) {
      setError("Cost and salvage value must be amounts in rupees, e.g. 125000 or "
               + "125000.50 (commas only where an amount is usually grouped, as in 1,25,000).");
      return;
    }
    // The one parser, for the tax too (CLAUDE.md). Blank means nil, not NaN.
    const igst = paiseFromRupeeInput(form.igst_paise || "0");
    const cgst = paiseFromRupeeInput(form.cgst_paise || "0");
    const sgst = paiseFromRupeeInput(form.sgst_paise || "0");
    if (igst === null || cgst === null || sgst === null) {
      setError("GST amounts must be in rupees, e.g. 18000 or 18000.50 (commas only where an amount is usually grouped, as in 1,25,000).");
      return;
    }
    const taxTotal = igst + cgst + sgst;
    submittingRef.current = true;
    setSaving(true); setError("");
    try {
      const body = {
        client_id:             clientId,
        asset_name:            form.asset_name,
        component_of:          form.component_of || undefined,
        asset_category:        form.asset_category,
        asset_code:            form.asset_code || undefined,
        location:              form.location || undefined,
        custodian:             form.custodian.trim() || undefined,
        purchase_date:         form.purchase_date,
        // The cost is the depreciable base for the life of the asset: read it
        // wrong once and every Schedule II charge after it is wrong too.
        purchase_cost_paise:   cost,
        salvage_value_paise:   salvage,
        depreciation_method:   form.depreciation_method,
        // BOTH are sent whichever method is chosen: the life is what Schedule
        // II prescribes and the rate is derived from it, so storing only one
        // of them is what let the two drift apart. A blank field is sent as
        // absent, not as NaN — the backend then either fills in the Schedule
        // II default or refuses with the reason, which is the single place
        // that decision is made.
        wdv_rate_percent:      form.wdv_rate_percent.trim()  === "" ? undefined : Number(form.wdv_rate_percent),
        useful_life_years:     form.useful_life_years.trim() === "" ? undefined : Number(form.useful_life_years),
        notes:                 form.notes || undefined,
        // ── FA-07 ───────────────────────────────────────────────────────────
        // The mode decides the CREDIT leg, so it is always sent. The
        // counterparty fields are sent only where the mode names one: a
        // vendor_id riding along on a `paid` asset is a fact the entry does
        // not use and the register would then carry a payee for something
        // nobody is owed.
        acquisition_mode:      form.acquisition_mode,
        vendor_id:             form.acquisition_mode === "paid" ? undefined : (form.vendor_id || undefined),
        purchase_bill_id:      form.acquisition_mode === "from_bill" ? (form.purchase_bill_id || undefined) : undefined,
        bank_account_id:       form.acquisition_mode === "paid" && !isCashMode(form.payment_mode)
                                 ? (form.bank_account_id || undefined) : undefined,
        payment_mode:          form.acquisition_mode === "paid" ? form.payment_mode : undefined,
        igst_paise:            igst,
        cgst_paise:            cgst,
        sgst_paise:            sgst,
        // Sent only when there IS tax. The model refuses tax with no answer,
        // and sending an answer with no tax asserts a §17(5) judgement about
        // nothing.
        itc_eligible:          taxTotal > 0 && form.itc_eligible ? form.itc_eligible === "yes" : undefined,
        itc_blocked_reason:    taxTotal > 0 && form.itc_eligible === "no"
                                 ? (form.itc_blocked_reason || undefined) : undefined,
        // Sent only when answered. "" is not a use and the model would refuse
        // it; omitting leaves the column NULL, which is what "not classified"
        // means everywhere else this asset is read.
        rule_43_use:           form.rule_43_use || undefined,
        // `undefined` where nobody has answered, never false — the column is
        // nullable and NULL means unrecorded. Sending false would settle the
        // question with a shrug, which is the defect IT-09 closes.
        additional_depreciation_eligible:
          form.additional_depreciation_eligible === ""
            ? undefined
            : form.additional_depreciation_eligible === "yes",
      };
      if (body.wdv_rate_percent !== undefined && !Number.isFinite(body.wdv_rate_percent)) {
        setError("The WDV rate must be a percentage, e.g. 12.5."); return;  // the finally below lowers `saving`
      }
      if (body.useful_life_years !== undefined && !Number.isInteger(body.useful_life_years)) {
        setError("The useful life must be a whole number of years."); return;
      }
      const j = await request<ApiEnvelope>("/api/fixed-assets", { method: "POST", body: JSON.stringify(body) });
      if (!j.success) throw new Error(refusalMessage(j, "Failed to add asset"));
      onSaved(); onClose();
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : "Failed to save");
    } finally {
      submittingRef.current = false;
      setSaving(false);
    }
  }

  return (
    <Drawer open onClose={() => { if (!saving) (leave)(); }} ariaLabel="Add fixed asset" widthClass="sm:max-w-[440px]">
      <div className="flex min-h-full flex-col">
        <div className="px-4 sm:px-6 py-4 border-b border-ps-border flex items-center justify-between shrink-0">
          <h2 className="text-sm font-semibold text-ps-ink">Add Fixed Asset</h2>
          <button onClick={leave} disabled={saving} aria-label="Close" className="text-ps-hint hover:text-ps-ink disabled:opacity-50"><span className="text-lg">×</span></button>
        </div>

        <div className="flex-1 px-4 sm:px-6 py-5 space-y-4 text-xs">
          {error && <Callout tone="problem">{error}</Callout>}

          <Field label="Asset Name *">
            <input className={INPUT} value={form.asset_name} onChange={e => setForm(f => ({ ...f, asset_name: e.target.value }))} placeholder="e.g. Dell Laptop SN12345" />
          </Field>
          <div className="grid grid-cols-2 gap-3 max-sm:grid-cols-1">
            <Field label="Asset Code">
              <input className={INPUT} value={form.asset_code} onChange={e => setForm(f => ({ ...f, asset_code: e.target.value }))} placeholder="FA-001" />
            </Field>
            <Field label="Location">
              <input className={INPUT} value={form.location} onChange={e => setForm(f => ({ ...f, location: e.target.value }))} placeholder="Head Office" />
            </Field>
            <Field label="Kept by (optional)">
              <input className={INPUT} value={form.custodian} maxLength={200} onChange={e => setForm(f => ({ ...f, custodian: e.target.value }))} placeholder="Accounts department" />
            </Field>
          </div>
          <ComponentOfField value={form.component_of} onChange={(v) => setForm(f => ({ ...f, component_of: v }))} choices={wholeAssets}
            hasComponents={false} />
          {catsFailed && (
            <div className="bg-state-attention-surface border border-state-attention-border rounded-lg px-3 py-2 text-state-attention text-2xs flex items-center justify-between gap-3">
              {/* No fallback list: a category picked from a stale copy of the
                  Schedule is the defect this change removed. The form waits. */}
              <span>Couldn&apos;t load the Schedule II categories — the request failed or timed out.</span>
              <button onClick={loadCategories} className="shrink-0 px-2 py-1 border border-state-attention-border rounded hover:bg-state-attention-hover">Retry</button>
            </div>
          )}
          <Field label="Category">
            <select
              className={INPUT}
              value={form.asset_category}
              disabled={catsLoading || categories.length === 0}
              onChange={e => applyClass(categories, e.target.value, 0)}
            >
              {catsLoading && <option value="">Loading Schedule II categories…</option>}
              {!catsLoading && categories.length === 0 && <option value="">Unavailable</option>}
              {categories.map(c => <option key={c.category}>{c.category}</option>)}
            </select>
          </Field>
          {/* Schedule II gives several classes under one heading — a server is
              six years and a laptop three, a lorry on hire six and a company
              car eight. The CA picks; only the ordinary case is the default. */}
          {selected && (selected.classes ?? []).length > 1 && (
            <Field label="Schedule II class">
              <select
                className={INPUT}
                value={form.schedule_ii_class}
                onChange={e => applyClass(categories, form.asset_category, Number(e.target.value))}
              >
                {selected.classes.map((c, i) => (
                  <option key={c.label} value={i}>
                    {c.label}{c.useful_life_years ? ` — ${c.useful_life_years} years` : ""}
                  </option>
                ))}
              </select>
            </Field>
          )}
          <Field label="Purchase Date">
            <DateInput className={INPUT} value={form.purchase_date} onChange={iso => setForm(f => ({ ...f, purchase_date: iso }))} onStateChange={dates.watch("purchase_date", "Purchase date")} aria-label="Purchase date" />
          </Field>
          <div className="grid grid-cols-2 gap-3 max-sm:grid-cols-1">
            <Field label="Purchase Cost (₹) *">
              <input type="number" className={INPUT} value={form.purchase_cost_paise} onChange={e => setForm(f => ({ ...f, purchase_cost_paise: e.target.value }))} placeholder="100000" />
            </Field>
            <Field label="Salvage Value (₹)">
              <input type="number" className={INPUT} value={form.salvage_value_paise} onChange={e => setForm(f => ({ ...f, salvage_value_paise: e.target.value }))} placeholder="0" />
            </Field>
          </div>

          <Field label="Depreciation Method" group>
            <div className="flex gap-3">
              {(["WDV", "SL"] as const).map(m => (
                <label key={m} className="flex items-center gap-1.5 cursor-pointer">
                  <input type="radio" name="dep_method" value={m} checked={form.depreciation_method === m} onChange={() => setForm(f => ({ ...f, depreciation_method: m }))} />
                  <span className="text-ps-ink font-medium">{m === "WDV" ? "WDV (Written Down Value)" : "SL (Straight Line)"}</span>
                </label>
              ))}
            </div>
          </Field>

          {form.depreciation_method === "WDV" ? (
            <Field label="WDV Rate (% per year)">
              <input type="number" step="0.01" className={INPUT} value={form.wdv_rate_percent} onChange={e => setForm(f => ({ ...f, wdv_rate_percent: e.target.value }))} />
              <p className="text-3xs text-ps-hint mt-1">{scheduleIINote(selected, selectedClass, "WDV")}</p>
            </Field>
          ) : (
            <Field label="Useful Life (years)">
              <input type="number" className={INPUT} value={form.useful_life_years} onChange={e => setForm(f => ({ ...f, useful_life_years: e.target.value }))} />
              <p className="text-3xs text-ps-hint mt-1">{scheduleIINote(selected, selectedClass, "SL")}</p>
            </Field>
          )}

          {/* ── How it was acquired, and from whom (FA-07) ─────────────────
              The mode decides the CREDIT leg of the acquisition entry, and
              they are three different entries:

                paid      Dr asset / Cr the account the money actually left
                credit    Dr asset / Cr Trade Payables — the vendor IS owed
                from_bill Dr asset / Cr Purchases — a RECLASSIFICATION of a
                          bill that already posted, touching neither the
                          payable nor any cash

              Defaulting every asset to `paid` was not a neutral default: a
              machine bought on credit went in as if cash had left the
              building, and one already on a purchase bill went in TWICE. */}
          <div className="border-t border-ps-border pt-4 space-y-3">
            <p className="text-2xs font-semibold text-ps-body">How was it acquired?</p>
            <div className="space-y-1.5">
              {([
                ["paid",      "Paid for now", "Credits the bank or cash account the money left."],
                ["credit",    "On credit from a vendor", "Credits Trade Payables — the vendor is owed."],
                ["from_bill", "Already on a purchase bill", "Moves the cost out of purchases. Nothing else is posted."],
              ] as const).map(([mode, label, why]) => (
                <label key={mode} className="flex gap-2 items-start cursor-pointer">
                  <input
                    type="radio" name="acq_mode" value={mode} className="mt-0.5"
                    checked={form.acquisition_mode === mode}
                    onChange={() => setForm(f => ({ ...f, acquisition_mode: mode }))}
                  />
                  <span>
                    <span className="text-ps-ink font-medium">{label}</span>
                    <span className="block text-3xs text-ps-hint">{why}</span>
                  </span>
                </label>
              ))}
            </div>

            {form.acquisition_mode === "paid" && (
              <div className="grid grid-cols-2 gap-3 max-sm:grid-cols-1">
                <Field label="Payment Mode">
                  <select className={INPUT} value={form.payment_mode}
                          onChange={e => setForm(f => ({ ...f, payment_mode: e.target.value }))}>
                    {PAYMENT_MODES.map(m => <option key={m} value={m}>{m.toUpperCase()}</option>)}
                  </select>
                </Field>
                {/* Hidden for cash: it did not come out of a bank, and offering
                    an account is what makes a CA pick one and mis-post it. */}
                {!isCashMode(form.payment_mode) && (
                  <Field label="Paid from">
                    <select className={INPUT} value={form.bank_account_id}
                            onChange={e => setForm(f => ({ ...f, bank_account_id: e.target.value }))}>
                      <option value="">Select an account…</option>
                      {bankAccounts.map(b => (
                        <option key={b.id} value={b.id}>{b.bank_name} · {b.account_no}</option>
                      ))}
                    </select>
                    {bankAccountsUnreadable && (
                      <p className="mt-1 text-2xs text-state-attention">
                        This client&apos;s bank accounts could not be read, so none is listed. Nothing was chosen.
                      </p>
                    )}
                  </Field>
                )}
              </div>
            )}

            {form.acquisition_mode !== "paid" && (
              <Field label="Vendor *">
                <select className={INPUT} value={form.vendor_id}
                        onChange={e => setForm(f => ({ ...f, vendor_id: e.target.value, purchase_bill_id: "" }))}>
                  <option value="">Select a vendor…</option>
                  {vendors.map(v => <option key={v.id} value={v.id}>{v.name}</option>)}
                </select>
              </Field>
            )}

            {form.acquisition_mode === "from_bill" && (
              <Field label="Purchase Bill *">
                <select className={INPUT} value={form.purchase_bill_id}
                        disabled={!form.vendor_id}
                        onChange={e => setForm(f => ({ ...f, purchase_bill_id: e.target.value }))}>
                  <option value="">{form.vendor_id ? "Select a bill…" : "Pick the vendor first"}</option>
                  {vendorBills.map(b => (
                    <option key={b.id} value={b.id}>
                      {b.bill_no || b.our_reference || b.id.slice(0, 8)}
                      {b.bill_date ? ` · ${b.bill_date}` : ""}
                    </option>
                  ))}
                </select>
                {vendorBillsUnread && (
                  <p role="alert" className="text-3xs text-state-problem mt-1">
                    This vendor&apos;s bills could not be read, so none are listed. That is not a vendor with none: pick the vendor again.
                  </p>
                )}
                <p className="text-3xs text-ps-hint mt-1">
                  A bill can be capitalised once. Its cost moves out of purchases
                  into this asset; the payable is untouched.
                </p>
              </Field>
            )}
          </div>

          {/* ── GST on the acquisition, and whether it can be claimed ───────
              CGST Act §17(5) bars the credit on some purchases — a motor
              vehicle for personal carriage among them. The tax is still paid,
              so it is CAPITALISED into the asset's cost and DEPRECIATES rather
              than being claimed. That is why the question has to be answered
              rather than defaulted: it changes the balance sheet and every
              depreciation charge the asset will ever take. */}
          <div className="border-t border-ps-border pt-4 space-y-3">
            <p className="text-2xs font-semibold text-ps-body">GST on the purchase</p>
            <div className="grid grid-cols-3 gap-2 max-sm:grid-cols-1">
              <Field label="IGST (₹)">
                <input type="number" className={INPUT} value={form.igst_paise} placeholder="0"
                       onChange={e => setForm(f => ({ ...f, igst_paise: e.target.value }))} />
              </Field>
              <Field label="CGST (₹)">
                <input type="number" className={INPUT} value={form.cgst_paise} placeholder="0"
                       onChange={e => setForm(f => ({ ...f, cgst_paise: e.target.value }))} />
              </Field>
              <Field label="SGST (₹)">
                <input type="number" className={INPUT} value={form.sgst_paise} placeholder="0"
                       onChange={e => setForm(f => ({ ...f, sgst_paise: e.target.value }))} />
              </Field>
            </div>
            {(Number(form.igst_paise || 0) + Number(form.cgst_paise || 0)
              + Number(form.sgst_paise || 0)) > 0 && (
              <>
                <Field label="Is the input credit available? *" group>
                  <div className="space-y-1.5">
                    {([
                      ["yes", "Yes — claim it", "The tax goes to GST Input and is not depreciated."],
                      ["no",  "No — blocked under §17(5)", "The tax is added to the asset's cost and depreciates."],
                    ] as const).map(([v, label, why]) => (
                      <label key={v} className="flex gap-2 items-start cursor-pointer">
                        <input type="radio" name="itc_eligible" value={v} className="mt-0.5"
                               checked={form.itc_eligible === v}
                               onChange={() => setForm(f => ({ ...f, itc_eligible: v }))} />
                        <span>
                          <span className="text-ps-ink font-medium">{label}</span>
                          <span className="block text-3xs text-ps-hint">{why}</span>
                        </span>
                      </label>
                    ))}
                  </div>
                </Field>
                {form.itc_eligible === "no" && (
                  <Field label="Why is it blocked?">
                    <input className={INPUT} value={form.itc_blocked_reason}
                           placeholder="e.g. motor vehicle — §17(5)(a)"
                           onChange={e => setForm(f => ({ ...f, itc_blocked_reason: e.target.value }))} />
                  </Field>
                )}
                {/* IT Act §32(1)(iia) (IT-09). 20% of the actual cost of NEW
                    plant and machinery, on top of the ordinary §32 charge.
                    Offered on every asset because the ASSET half of the test
                    is what this form holds; the other half — whether the
                    assessee is engaged in manufacture, production or power —
                    is recorded once per client on the §32 screen, and the
                    server ANDs the two. A tick here at a client the section
                    does not reach claims nothing and is not an error. */}
                <Field label="New plant for §32(1)(iia) additional depreciation?">
                  <select className={INPUT} value={form.additional_depreciation_eligible}
                          onChange={e => setForm(f => ({ ...f, additional_depreciation_eligible: e.target.value as typeof f.additional_depreciation_eligible }))}>
                    <option value="">Not decided yet</option>
                    <option value="yes">Yes — new plant or machinery</option>
                    <option value="no">No</option>
                  </select>
                  <p className="mt-1 text-3xs text-ps-hint">
                    {form.additional_depreciation_eligible === "yes"
                      ? "This asserts the whole first proviso: not used by anybody before you installed it, not in office premises, residential accommodation or a guest house, not an office appliance or a road transport vehicle, and its whole cost is not allowed as a deduction in one year."
                      : form.additional_depreciation_eligible === "no"
                      ? "No additional depreciation is claimed on this asset."
                      : "Leave this until the CA has decided. The §32 working names an unanswered addition rather than refusing it — an unanswered asset is not a refused one, and 20% of cost is worth going back for."}
                  </p>
                </Field>

                {/* CGST Rule 43. Asked only where credit was CLAIMED — there is
                    nothing to apportion on tax §17(5) already blocked, and on an
                    asset carrying no tax at all. Deliberately not required: an
                    unanswered asset is named in the Rule 43 working, and a guess
                    either way costs somebody money. */}
                {form.itc_eligible === "yes" && (
                  <Field label="What is it used for? (CGST Rule 43)">
                    <select className={INPUT} value={form.rule_43_use}
                            onChange={e => setForm(f => ({ ...f, rule_43_use: e.target.value as typeof f.rule_43_use }))}>
                      <option value="">Not decided yet</option>
                      <option value="exclusively_taxable">Only taxable or export supplies — 43(1)(b)</option>
                      <option value="common">Both taxable and exempt — 43(1)(c)</option>
                      <option value="exclusively_exempt">Only exempt or non-business — 43(1)(a)</option>
                    </select>
                    <p className="mt-1 text-3xs text-ps-hint">
                      {form.rule_43_use === "common"
                        ? "One-sixtieth of this credit is apportioned by exempt turnover every month for five years, and added back to output tax."
                        : form.rule_43_use === "exclusively_exempt"
                        ? "No credit was available on this asset, so there is nothing to reverse."
                        : form.rule_43_use === "exclusively_taxable"
                        ? "The whole credit stands and Rule 43 never reaches this asset."
                        : "Leave this until the CA has decided. The Rule 43 working lists an unclassified asset rather than guessing — assuming it is common reverses credit §16(1) gives, assuming it is taxable leaves a shortfall Rule 43(1)(h) charges interest on."}
                    </p>
                  </Field>
                )}
              </>
            )}
          </div>

          <Field label="Notes">
            <textarea className={`${INPUT} h-16 resize-none`} value={form.notes} onChange={e => setForm(f => ({ ...f, notes: e.target.value }))} placeholder="Optional notes..." />
          </Field>
        </div>

        <div className="px-4 sm:px-6 py-4 border-t border-ps-border flex gap-3 shrink-0">
          <button disabled={saving} onClick={leave} className="flex-1 py-2 rounded-lg border border-ps-border text-xs text-ps-label hover:bg-ps-bg">Cancel</button>
          <Button variant="plain" size="none" onClick={save} disabled={saving} className="flex-1 py-2 rounded-lg bg-gold text-brand-dark text-xs font-medium hover:bg-gold-hover disabled:opacity-50">
            {saving ? "Saving…" : "Add Asset"}
          </Button>
        </div>
      </div>
    </Drawer>
  );
}

// ── Depreciation Tab ────────────────────────────────────────────────────────

/** An opened row: the projection once read, the server's refusal in its words, or a note that it is being read. */
function RemainingLifePanel({ state }: { state: LifeState | undefined }) {
  if (state?.state === "ok") return <RemainingLifeTable life={state.life} />;
  if (state?.state === "failed") return <p className="text-3xs text-state-problem" role="alert">{state.message}</p>;
  return <p className="text-3xs text-ps-hint" role="status">Working out the remaining life…</p>;
}

/** One asset's remaining-life projection, as the server worked it out: what the postings will charge each financial year until the
 *  asset is fully depreciated, where it starts and why it ends. Every figure is served; the total is the server's. */
function RemainingLifeTable({ life }: { life: RemainingLife }) {
  return (
    <div className="space-y-2">
      {life.start_note && <p className="text-3xs text-state-attention">{life.start_note}</p>}
      {life.years.length > 0 && (
        <div className="ps-table-scroll"><table className="w-full text-3xs">
          <caption className="text-left text-3xs text-ps-hint pb-1">
            What the monthly postings will charge from {formatMonthYear(life.starts_at)}, by financial year
          </caption>
          <thead className="text-left text-ps-label">
            <tr className="bg-ps-bg">
              <th scope="col" className="py-1 pr-3 font-semibold">Year</th>
              <th scope="col" className="py-1 pr-3 font-semibold">Months</th>
              <th scope="col" className="py-1 pr-3 text-right font-semibold">WDV before</th>
              <th scope="col" className="py-1 pr-3 text-right font-semibold">Depreciation</th>
              <th scope="col" className="py-1 text-right font-semibold">WDV after</th>
            </tr>
          </thead>
          <tbody>
            {life.years.map((y) => (
              <tr key={y.financial_year} className="border-t border-ps-border">
                <td className="py-1 pr-3 text-ps-ink">FY {y.financial_year}</td>
                <td className="py-1 pr-3 text-ps-label">
                  {y.months} ({formatMonthYear(y.first_month)} to {formatMonthYear(y.last_month)})
                </td>
                <td className="py-1 pr-3 text-right font-mono">{formatPaise(y.opening_wdv_paise)}</td>
                <td className="py-1 pr-3 text-right font-mono text-state-attention">{formatPaise(y.charge_paise)}</td>
                <td className="py-1 text-right font-mono">{formatPaise(y.closing_wdv_paise)}</td>
              </tr>
            ))}
          </tbody>
          <tfoot>
            <tr className="border-t border-ps-border font-semibold">
              <td className="py-1 pr-3" colSpan={3}>Charged in these years</td>
              <td className="py-1 pr-3 text-right font-mono text-state-attention">{formatPaise(life.total_paise)}</td>
              <td />
            </tr>
          </tfoot>
        </table></div>
      )}
      {life.end_note && <p className="text-3xs text-ps-label">{life.end_note}</p>}
    </div>
  );
}

export function DepreciationTab({ clientId }: { clientId: string }) {
  // Every write on this register (add, import the opening register, correct, delete, post or reverse depreciation, dispose) asks
  // `accounting` `write`, a Manager's or a Partner's; the controls were drawn to an Executive, whose `accounting` is read only,
  // and came back refused (POST-A-455).
  const mayWriteBooks = usePermissions().can("accounting", "write");
  const [rows, setRows] = useState<ScheduleRow[]>([]);
  const [loading, setLoading] = useState(true);
  // True when the LAST load failed (error/timeout / success:false) rather than
  // genuinely finding no assets — otherwise the charge tiles read ₹0 as if
  // there were simply nothing to depreciate (M17).
  const [loadFailed, setLoadFailed] = useState(false);
  const [posting, setPosting] = useState<string | null>(null);
  // Per-asset refusals, keyed by asset id. These used to be swallowed by an
  // empty catch, which is how a skipped month showed as nothing happening.
  const [errors, setErrors] = useState<Record<string, string>>({});
  /** FA-04. A WARNING, not a refusal: a first posting that starts later than
   *  the purchase month forecloses every month in between, and that is right
   *  for an asset brought over part-depreciated and wrong if it was acquired
   *  here. The server says which months and what to do; this is where the CA
   *  reads it, at the moment the choice has just been made. */
  const [notices, setNotices] = useState<Record<string, string>>({});
  // The asset whose remaining-life projection is open (POST-A-115), and what was read for it; one at a time keeps the table
  // readable, and a projection is asked for only when its row is opened.
  const [lifeOpen, setLifeOpen] = useState<string | null>(null);
  const [lives, setLives] = useState<Record<string, LifeState>>({});

  async function toggleLife(assetId: string) {
    if (lifeOpen === assetId) { setLifeOpen(null); return; }
    setLifeOpen(assetId);
    setLives((m) => ({ ...m, [assetId]: { state: "loading" } }));
    try {
      const j = await request<ApiEnvelope<RemainingLife>>(`/api/fixed-assets/${assetId}/remaining-life`);
      if (!j.success || !j.data) throw new Error(refusalMessage(j, "The projection could not be read."));
      const life = j.data;
      setLives((m) => ({ ...m, [assetId]: { state: "ok", life } }));
    } catch (e) {
      const message = e instanceof Error && e.message ? e.message : "The projection could not be read.";
      setLives((m) => ({ ...m, [assetId]: { state: "failed", message } }));
    }
  }
  const [period, setPeriod] = useState(() => {
    const now = istToday();
    return `${now.getFullYear()}-${String(now.getMonth() + 1).padStart(2, "0")}`;
  });
  // The range's other end. Defaults to the same month, so the familiar
  // "post this month for everything" is one click and one request.
  const [toPeriod, setToPeriod] = useState(period);
  const [running, setRunning] = useState(false);
  const [runError, setRunError] = useState<string | null>(null);
  const [runResult, setRunResult] = useState<{ months_posted: number; assets: RunAssetResult[] } | null>(null);

  const load = useCallback(async () => {
    if (!clientId || clientId === "_placeholder") { setLoading(false); return; }
    setLoading(true);
    try {
      // The SCHEDULE endpoint, not the plain asset list: the annual and
      // monthly charge are computed there, on the financial year's OPENING
      // written-down value (task #232). This tab used to recompute them in the
      // browser from the live, already-reduced accumulated depreciation — its
      // own copy of the rule, giving a different answer from the one the Post
      // button was about to write. Disposed assets are excluded server-side.
      const j = await request<ApiEnvelope<ScheduleRow[]>>(`/api/fixed-assets/depreciation-schedule?client_id=${clientId}`);
      if (!j.success) throw new Error(refusalMessage(j, "Failed to load"));
      setRows(j.data ?? []);
      setLoadFailed(false);
    } catch {
      setRows([]); setLoadFailed(true);
    } finally {
      // In a finally rather than after the catch: a throw from inside the catch
      // (or a `return` added inside the try later) would skip a trailing call
      // and leave this tab as a permanent skeleton.
      setLoading(false);
    }
  }, [clientId]);

  useEffect(() => { load(); }, [load]);

  async function postDepreciation(assetId: string) {
    setPosting(assetId);
    // Clear the previous refusal for this row before retrying, so a stale
    // sentence never sits under a request that has since succeeded.
    setErrors(e => Object.fromEntries(Object.entries(e).filter(([id]) => id !== assetId)));
    try {
      const j = await request<ApiEnvelope<{ foreclosure_notice?: string }>>(
        `/api/fixed-assets/${assetId}/depreciate`, {
          method: "POST",
          body: JSON.stringify({ period }),
        });
      if (!j.success) throw new Error(refusalMessage(j, "Failed to post depreciation."));
      const notice = j.data?.foreclosure_notice ?? "";
      setNotices(prev => {
        const next = { ...prev };
        if (notice) next[assetId] = notice; else delete next[assetId];
        return next;
      });
      await load();
    } catch (e: unknown) {
      // A refusal here NAMES what is wrong — a month skipped, a period locked,
      // an asset with no statutory rate. Showing it is the whole point.
      setErrors(prev => ({ ...prev, [assetId]: e instanceof Error ? e.message : "Failed to post depreciation." }));
    } finally {
      setPosting(null);
    }
  }

  async function reverseLastMonth(assetId: string, month: string) {
    // FA-10. The last month only, and the server enforces that — months come
    // off in the order they went on, because post_depreciation refuses any
    // month at or below the posted-through mark and a hole would be permanent.
    setPosting(assetId);
    setErrors(e => Object.fromEntries(Object.entries(e).filter(([id]) => id !== assetId)));
    try {
      const j = await request<ApiEnvelope>(
        `/api/fixed-assets/${assetId}/depreciation/${month}/reverse`, { method: "POST" });
      if (!j.success) throw new Error(refusalMessage(j, "Failed to reverse depreciation."));
      await load();
    } catch (e: unknown) {
      setErrors(prev => ({ ...prev, [assetId]: e instanceof Error ? e.message : "Failed to reverse depreciation." }));
    } finally {
      setPosting(null);
    }
  }

  async function runDepreciation() {
    // FA-04. This used to be a loop in the browser: one request per asset for
    // ONE month, so closing a year on a 200-asset register was 2,400 requests
    // from a tab. It is now one server-side run over a RANGE, which walks each
    // asset's unposted months in order and reports what it did — a whole year
    // in one call rather than a click per asset per month.
    //
    // Chunked and resumed here rather than sent as one enormous request:
    // `lib/api` aborts at 45 seconds and never retries, so the server stops at
    // its cap and says how many months are left.
    if (toPeriod < period) { setRunError("The last month cannot come before the first."); return; }
    setRunning(true); setRunError(null); setRunResult(null); setErrors({});
    const posted: RunAssetResult[] = [];
    let months = 0;
    try {
      for (let call = 0; call < 40; call++) {
        const j = await request<ApiEnvelope<DepreciationRun>>("/api/fixed-assets/run-depreciation", {
          method: "POST",
          body: JSON.stringify({ client_id: clientId, from_period: period, to_period: toPeriod }),
        });
        if (!j.success || !j.data) throw new Error(refusalMessage(j, "Could not run depreciation."));
        months += j.data.months_posted;
        for (const a of j.data.assets) {
          const seen = posted.find(p => p.asset_id === a.asset_id);
          if (seen) {
            seen.months_posted += a.months_posted;
            seen.depreciation_paise += a.depreciation_paise;
            seen.stopped_at = a.stopped_at; seen.reason = a.reason;
          } else { posted.push({ ...a }); }
        }
        // Nothing left, or nothing moving — stop either way. A run that posts
        // zero months and still reports work remaining would loop for ever.
        if (j.data.remaining_months === 0 || j.data.months_posted === 0) break;
      }
      setRunResult({ months_posted: months, assets: posted });
      await load();
    } catch (e: unknown) {
      setRunError(e instanceof Error ? e.message : "Could not run depreciation.");
    } finally {
      setRunning(false);
    }
  }

  const totalAnnual = rows.reduce((s, r) => s + r.annual_depreciation_paise, 0);
  // The sum of the server's monthly figures, not the total annual divided by
  // twelve: each asset's month takes its own share of its own year's figure,
  // in whole paise, so Σannual/12 is not what will actually be posted.
  const totalMonthly = rows.reduce((s, r) => s + r.monthly_depreciation_paise, 0);

  return (
    <div className="space-y-4 max-w-ps-data mx-auto">
      {/* POST-A-345. Hides itself when there is no intangible asset to move and none already moved. */}
      <AmortisationReclassification key={clientId} clientId={clientId} onChanged={load} />
      {/* Period + Post All, a write as a whole (not shown where it cannot post, nor in Reports); on a phone it wraps */}
      {mayWriteBooks && (
      <div className="bg-white rounded-xl border border-ps-border px-5 py-4 flex items-center justify-between shadow-sm max-sm:flex-col max-sm:items-stretch max-sm:gap-3">
        <div className="space-y-1">
          <p className="text-xs font-semibold text-ps-ink">Post Depreciation</p>
          <p className="text-2xs text-ps-hint">Posts journal entry: Dr Depreciation Expense / Cr Accumulated Depreciation (an intangible asset on its own ledger: Cr Accumulated Amortisation). Idempotent per period.</p>
        </div>
        <div className="flex items-center gap-3 max-sm:flex-wrap">
          <input aria-label="Depreciate from month" type="month"
            className="border border-ps-border rounded-lg px-3 py-1.5 text-xs text-ps-ink focus:outline-none focus:ring-2 focus:ring-brand-light"
            value={period}
            onChange={e => setPeriod(e.target.value)}
          />
          <span className="text-2xs text-ps-hint">to</span>
          <input aria-label="Depreciate up to month" type="month"
            className="border border-ps-border rounded-lg px-3 py-1.5 text-xs text-ps-ink focus:outline-none focus:ring-2 focus:ring-brand-light"
            value={toPeriod}
            onChange={e => setToPeriod(e.target.value)}
          />
          <Button variant="plain" size="none"
            onClick={runDepreciation}
            disabled={running}
            className="flex items-center gap-1.5 text-xs bg-gold text-brand-dark px-3 py-1.5 rounded-lg hover:bg-gold-hover disabled:opacity-50"
          >
            <TrendingDown size={12} /> {running ? "Running…" : "Run depreciation"}
          </Button>
        </div>
      </div>
      )}

      {runError && <Callout tone="problem">{runError}</Callout>}
      {runResult && (
        /* What the run DID, per asset. The browser loop reported nothing at
           all; a batch that says only "done" is the same defect with a nicer
           face, because the CA cannot tell which asset stopped and why. */
        <div className="bg-white rounded-xl border border-ps-border px-5 py-4 space-y-2 shadow-sm">
          <p className="text-xs font-semibold text-ps-ink">
            {runResult.months_posted === 0
              ? "Nothing left to post in that range."
              : `${runResult.months_posted} month${runResult.months_posted === 1 ? "" : "s"} posted.`}
          </p>
          {runResult.assets.filter(a => a.reason).length > 0 && (
            <ul className="space-y-1">
              {runResult.assets.filter(a => a.reason).map(a => (
                <li key={a.asset_id} className="text-2xs text-state-attention">
                  <span className="font-medium">{a.asset_code ?? a.asset_name}</span>
                  {a.months_posted > 0 && <> — {a.months_posted} posted, then</>} stopped at {formatDateTime(a.stopped_at)}: {a.reason}
                </li>
              ))}
            </ul>
          )}
        </div>
      )}

      {/* Summary */}
      <div className="grid grid-cols-2 gap-4">
        <div className="bg-white rounded-xl border border-ps-border px-5 py-4 shadow-sm">
          <p className="text-2xs text-ps-hint">Total Annual Depreciation</p>
          <p className="text-lg font-bold text-ps-ink font-mono mt-1">{loadFailed ? "—" : fmt(totalAnnual)}</p>
        </div>
        <div className="bg-white rounded-xl border border-ps-border px-5 py-4 shadow-sm">
          <p className="text-2xs text-ps-hint">Monthly Charge</p>
          <p className="text-lg font-bold text-ps-ink font-mono mt-1">{loadFailed ? "—" : fmt(totalMonthly)}</p>
        </div>
      </div>

      {/* Table */}
      {loading ? (
        <TableSkeleton cols={6} rows={3} />
      ) : loadFailed ? (
        <div className="bg-white rounded-xl border border-ps-border text-center py-16 space-y-3 shadow-sm">
          <p className="text-sm text-state-problem font-medium">Couldn&apos;t load assets — the request failed or timed out.</p>
          <button onClick={load} className="text-xs px-3 py-1.5 border border-ps-border rounded-lg hover:bg-ps-bg text-ps-body">Retry</button>
        </div>
      ) : rows.length === 0 ? (
        // apex-bank-assets-inventory-12b. The sibling Asset Register tab
        // already says this when there is nothing to show; this table had no
        // such branch and rendered a bare header over an empty body instead.
        <div className="bg-white rounded-xl border border-ps-border overflow-hidden shadow-sm">
          <p className="px-5 py-8 text-xs text-ps-hint text-center">
            No assets in the register for this client.
          </p>
        </div>
      ) : (
        <div className="bg-white rounded-xl border border-ps-border overflow-hidden shadow-sm">
          <table className="w-full text-xs">
            <thead>
              <tr className="border-b border-ps-border text-ps-label bg-ps-bg">
                <th className="px-4 py-3 text-left font-semibold">Asset</th>
                <th className="px-3 py-3 text-left font-semibold">Method</th>
                <th className="px-3 py-3 text-right font-semibold">Opening WDV</th>
                <th className="px-3 py-3 text-right font-semibold">Annual Depn</th>
                <th className="px-3 py-3 text-right font-semibold">Monthly Depn</th>
                <th className="px-3 py-3 text-left font-semibold">Action</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-ps-border">
              {rows.map((r) => (
                <Fragment key={r.asset_id}>
                <tr className="hover:bg-ps-bg align-top">
                  <td className="px-4 py-2.5 font-medium text-ps-ink">
                    {r.asset_name}
                    {r.depreciation_posted_through && (
                      <span className="block text-3xs text-ps-hint font-normal">
                        posted through {r.depreciation_posted_through}
                      </span>
                    )}
                    <Button variant="plain" size="none"
                      onClick={() => toggleLife(r.asset_id)}
                      aria-expanded={lifeOpen === r.asset_id}
                      aria-controls={`remaining-life-${r.asset_id}`}
                      className="mt-1 inline-flex items-center gap-1 text-3xs font-normal text-link hover:underline"
                    >
                      {lifeOpen === r.asset_id ? <ChevronDown className="h-3 w-3" aria-hidden /> : <ChevronRight className="h-3 w-3" aria-hidden />}
                      Remaining life
                    </Button>
                  </td>
                  <td className="px-3 py-2.5 text-ps-label">
                    {r.depreciation_method === "WDV" ? `WDV ${r.wdv_rate_percent ?? "—"}%` : `SL ${r.useful_life_years ?? "—"}yr`}
                  </td>
                  <td className="px-3 py-2.5 text-right font-mono text-ps-ink">{fmt(r.current_wdv_paise)}</td>
                  <td className="px-3 py-2.5 text-right font-mono text-state-attention">{fmt(r.annual_depreciation_paise)}</td>
                  <td className="px-3 py-2.5 text-right font-mono text-ps-label">{fmt(r.monthly_depreciation_paise)}</td>
                  <td className="px-3 py-2.5">
                    {r.statutory_gap ? (
                      // A zero with a reason beside it is not the same number
                      // as a zero: this asset has no statutory basis for a
                      // charge, so nothing is posted until a CA records one.
                      <span className="text-3xs text-state-attention">{r.statutory_gap}</span>
                    ) : r.annual_depreciation_paise > 0 && mayWriteBooks ? (
                      <>
                        <Button variant="plain" size="none"
                          onClick={() => postDepreciation(r.asset_id)}
                          disabled={posting === r.asset_id}
                          className="text-xs text-link hover:underline disabled:opacity-50"
                        >
                          {posting === r.asset_id ? "Posting…" : `Post ${period}`}
                        </Button>
                        {notices[r.asset_id] && (
                          <span className="block text-3xs text-state-attention mt-1 max-w-xs">{notices[r.asset_id]}</span>
                        )}
                        {errors[r.asset_id] && (
                          <span className="block text-3xs text-state-problem mt-1 max-w-xs">{errors[r.asset_id]}</span>
                        )}
                      </>
                    ) : r.annual_depreciation_paise > 0 ? null : (
                      <span className="text-3xs text-ps-hint">Fully depreciated</span>
                    )}
                    {r.unfinished_reversal ? (
                      // POST-A-349: a reversal claimed the register and did not
                      // finish, so its month's journal may still be on the
                      // ledger. The server says so and when it can be finished;
                      // the ordinary Reverse would be refused until it is.
                      <span className="block mt-1 max-w-xs" data-testid={`unfinished-reversal-${r.asset_id}`}>
                        <span className="block text-3xs text-state-attention">{r.unfinished_reversal.sentence}</span>
                        {r.unfinished_reversal.can_finish_now && mayWriteBooks && (
                          <Button variant="plain" size="none"
                            onClick={() => reverseLastMonth(r.asset_id, r.unfinished_reversal!.month)}
                            disabled={posting === r.asset_id}
                            className="block text-3xs text-state-problem hover:underline disabled:opacity-50 mt-1"
                          >
                            Finish reversing {r.unfinished_reversal.month}
                          </Button>
                        )}
                      </span>
                    ) : r.depreciation_posted_through && mayWriteBooks && (
                      // FA-10: a month posted on a wrong cost or a wrong rate
                      // had no way back. The refusal that names it — "reverse
                      // it a month at a time" — is only actionable because of
                      // this control.
                      <Button variant="plain" size="none"
                        onClick={() => reverseLastMonth(r.asset_id, r.depreciation_posted_through!)}
                        disabled={posting === r.asset_id}
                        className="block text-3xs text-state-problem hover:underline disabled:opacity-50 mt-1"
                      >
                        Reverse {r.depreciation_posted_through}
                      </Button>
                    )}
                  </td>
                </tr>
                {lifeOpen === r.asset_id && (
                  <tr className="bg-ps-bg/40">
                    <td colSpan={6} className="px-4 py-3" id={`remaining-life-${r.asset_id}`} data-testid={`remaining-life-${r.asset_id}`}>
                      <RemainingLifePanel state={lives[r.asset_id]} />
                    </td>
                  </tr>
                )}
                </Fragment>
              ))}
            </tbody>
          </table>
        </div>
      )}

      <div className="bg-state-attention-surface border border-state-attention-border rounded-xl px-4 py-3">
        <p className="text-xs font-semibold text-state-attention">CA Review Required</p>
        <p className="text-2xs text-state-attention mt-1">
          Depreciation journals are posted to the ledger after CA review. Rates follow <strong>Companies Act 2013, Schedule II</strong>.
          WDV rates are applied to the Written Down Value; SL rates to the original cost less salvage.
        </p>
      </div>
    </div>
  );
}

// ── Disposal Tab ────────────────────────────────────────────────────────────

/** The s.18(6) working the server sends, rendered and never re-derived. */
type Section186Heads = {
  cgst_paise: number; sgst_paise: number; igst_paise: number; total_paise: number;
};
type Section186Reading = {
  reading: string;
  elapsed: number;
  working: string;
  reduced_credit: Section186Heads;
  amount_payable: Section186Heads;
  basis: string;
  excess_over_tax_charged_paise: number;
};
type DisposalPreview = {
  wdv_at_disposal: number;
  gain_loss_paise: number;
  tax_charged_paise: number;
  depreciation_months_outstanding: string[];
  section_18_6: {
    applies: boolean;
    readings_agree: boolean;
    credit_taken: Section186Heads;
    tax_on_transaction_value: Section186Heads;
    tax_charged_paise: number;
    readings: Section186Reading[];
    caveats: string[];
    gaps: string[];
  } | null;
};

const RULE_LABEL: Record<string, string> = {
  rule_40_2: "Rule 40(2) — five points a quarter",
  rule_44_6: "Rule 44(6) — pro-rata over sixty months",
  transaction_value_only: "s.18(6) not reached",
};

function DisposalTab({ clientId }: { clientId: string }) {
  // Every write on this register (add, import the opening register, correct, delete, post or reverse depreciation, dispose) asks
  // `accounting` `write`, a Manager's or a Partner's; the controls were drawn to an Executive, whose `accounting` is read only,
  // and came back refused (POST-A-455).
  const { can: canDo, resolved: permissionsRead } = usePermissions();
  const mayWriteBooks = canDo("accounting", "write");
  const [assets, setAssets] = useState<Asset[]>([]);
  const [loading, setLoading] = useState(true);
  // True when the LAST load failed rather than genuinely finding no disposable
  // assets — otherwise a failed load reads as "No active assets" (M17).
  const [loadFailed, setLoadFailed] = useState(false);
  const [selected, setSelected] = useState<Asset | null>(null);
  const [proceeds, setProceeds] = useState("");
  // One parse, shared by the gain/loss shown on screen and the payload sent —
  // so the figure the CA reads before confirming is the one that is posted.
  const proceedsPaise = paiseFromRupeeInput(proceeds || "0");
  const [disposalDate, setDisposalDate] = useState(todayIstISO());
  const [disposing, setDisposing] = useState(false);
  const [error, setError] = useState("");
  // Text that is not a date reads as blank to the form (frontend_ux-19).
  const dates = useDateProblems();
  // WHAT THE DISPOSAL DID NOT CHARGE, which the server has always said and no
  // screen ever showed. The engine posts WHOLE months (Schedule II Note 3
  // makes the purchase month the single pro-rated exception), so the days
  // between the last month end and the disposal date carry no depreciation
  // and the gain is that much larger. `dispose` returns
  // `part_month_depreciation_not_charged` precisely so the CA is told —
  // `grep -rn part_month apps/web` returned nothing, so the figure was
  // computed, sent, and dropped on the floor. That is how FA-08 survived: the
  // WDV looked right.
  const [lastDisposal, setLastDisposal] = useState<{
    asset: string; gainLoss: number; partMonthUncharged: boolean;
  } | null>(null);
  // THE GST TREATMENT, WHICH THE CA STATES (FA-08b). A sale of a capital asset
  // is a supply and the disposal journal posted no tax line at all, so the tax
  // was never declared and nothing prompted the CA to raise a separate
  // invoice. None of these three is inferred: whether a disposal is a supply
  // turns on facts no ledger holds (a scrapping for nothing, a transfer whose
  // treatment turns on Schedule I), the rate on the sale is not necessarily
  // the rate the asset was bought at, and an asset bought locally may be sold
  // across a state border.
  const [isSupply, setIsSupply] = useState<"" | "yes" | "no">("");
  const [gstRateBps, setGstRateBps] = useState("");
  const [interstate, setInterstate] = useState(false);
  // What the server says this disposal would cost, BEFORE confirming — the
  // s.18(6) working included. Fetched rather than derived: the reduced-credit
  // limb is a statutory calculation and CLAUDE.md keeps those in apps/api.
  const [preview, setPreview] = useState<DisposalPreview | null>(null);

  const load = useCallback(async () => {
    if (!clientId || clientId === "_placeholder") { setLoading(false); return; }
    setLoading(true);
    try {
      // include_disposed defaults to false server-side — already-disposed
      // assets are excluded without needing a (nonexistent) status filter.
      const j = await request<ApiEnvelope<Asset[]>>(`/api/fixed-assets?client_id=${clientId}`);
      if (!j.success) throw new Error(j.error ?? "Failed to load");
      setAssets(j.data ?? []);
      setLoadFailed(false);
    } catch {
      setAssets([]); setLoadFailed(true);
    } finally {
      // In a finally rather than after the catch: a throw from inside the catch
      // (or a `return` added inside the try later) would skip a trailing call
      // and leave this tab as a permanent skeleton.
      setLoading(false);
    }
  }, [clientId]);

  useEffect(() => { load(); }, [load]);

  // The most recently FIRED preview request (incremented once the debounce
  // below has actually elapsed and a fetch is about to go out, not once per
  // keystroke). `clearTimeout` in the cleanup only cancels a timer that has
  // not fired YET — it cannot cancel a fetch already in flight, so typing
  // proceeds, then picking "yes" for is_supply, then picking a GST rate, each
  // more than 400ms apart, can leave the FIRST (GST-less) request still
  // pending when the LAST (GST-inclusive) one's response comes back. Network
  // timing is not FIFO, so the earlier, wrong answer can land after the
  // later, right one and silently overwrite it — the P&L panel showing a
  // no-GST loss when GST was in fact selected. Only the request that is
  // STILL the latest by the time it resolves may write `preview`.
  const latestPreviewRequest = useRef(0);

  // Debounced so typing an amount does not fire a request per keystroke. The
  // preview WRITES NOTHING — it is the same computation the disposal runs,
  // from the same module, so what is shown here is what gets posted.
  useEffect(() => {
    if (!selected) { setPreview(null); return; }
    const id = window.setTimeout(async () => {
      const requestId = ++latestPreviewRequest.current;
      const q = new URLSearchParams({
        proceeds_paise: String(proceedsPaise ?? 0),
        disposal_date: disposalDate,
        is_interstate: String(interstate),
      });
      if (gstRateBps) q.set("gst_rate_bps", gstRateBps);
      if (isSupply) q.set("is_supply", isSupply === "yes" ? "true" : "false");
      try {
        const j = await request<ApiEnvelope<DisposalPreview>>(
          `/api/fixed-assets/${selected.id}/disposal-preview?${q.toString()}`);
        // A newer request has since fired — this answer is for terms the
        // form no longer shows, and applying it would overwrite a preview
        // computed on what the CA actually has entered now.
        if (latestPreviewRequest.current !== requestId) return;
        setPreview(j.success ? (objectWithLists<DisposalPreview>(j.data, "depreciation_months_outstanding") ?? null) : null);
      } catch {
        // A failed preview must not block the disposal itself — the panel
        // falls back to the figures it can show without the server.
        if (latestPreviewRequest.current !== requestId) return;
        setPreview(null);
      }
    }, 400);
    return () => window.clearTimeout(id);
  }, [selected, proceedsPaise, disposalDate, gstRateBps, interstate, isSupply]);

  async function dispose() {
    if (!selected) return;
    if (dates.first) { dates.refuseWith(setError, undefined, ""); return; }
    if (proceedsPaise === null) {
      setError("Sale proceeds must be an amount in rupees, e.g. 125000 or "
               + "125000.50 (commas only where an amount is usually grouped, as in 1,25,000).");
      return;
    }
    setDisposing(true); setError("");
    try {
      // A refusal is a SENTENCE, and FastAPI puts it in `detail` — a 422 body
      // has no `error` key, so `j.error ?? "Failed"` showed the CA the word
      // "Failed" where the server had named the months of depreciation still
      // to post. `request` throws with errorMessage(res), which reads either
      // shape, so the non-2xx case is handled before this line.
      const j = await request<ApiEnvelope<{
        gain_loss_paise: number;
        part_month_depreciation_not_charged: boolean;
      }>>(`/api/fixed-assets/${selected.id}/dispose`, {
        method: "PATCH",
        body: JSON.stringify({
          disposal_date:         disposalDate,
          sale_proceeds_paise:   proceedsPaise as number,
          // Sent as null where the CA has not said, which the server names as
          // a gap. Defaulting either way would decide a statutory question by
          // omission.
          is_supply:             isSupply === "" ? null : isSupply === "yes",
          gst_rate_bps:          gstRateBps ? Number(gstRateBps) : null,
          is_interstate:         interstate,
        }),
      });
      if (!j.success) throw new Error(j.error ?? "Failed");
      setLastDisposal({
        asset: `${selected.asset_code} ${selected.asset_name}`.trim(),
        gainLoss: Number(j.data?.gain_loss_paise ?? 0),
        partMonthUncharged: Boolean(j.data?.part_month_depreciation_not_charged),
      });
      setSelected(null); setProceeds(""); setGstRateBps(""); setIsSupply("");
      setInterstate(false); setPreview(null); await load();
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : "Failed to dispose asset");
    }
    setDisposing(false);
  }

  return (
    <div className="space-y-4 max-w-ps-data mx-auto">
      {lastDisposal && (
        <div className="bg-white border border-ps-border rounded-xl px-4 py-3 space-y-1 shadow-sm">
          <p className="text-xs font-semibold text-ps-ink">
            {lastDisposal.asset} disposed —{" "}
            {lastDisposal.gainLoss >= 0 ? "gain" : "loss"}{" "}
            {fmt(Math.abs(lastDisposal.gainLoss))}
          </p>
          {lastDisposal.partMonthUncharged && (
            <p className="text-2xs text-state-attention">
              Part-month depreciation was NOT charged. Depreciation posts whole
              months — Schedule II Note 3 makes the purchase month the only
              pro-rated one — so the days between the last month end and the
              disposal date carry none, and this gain is that much larger.
            </p>
          )}
        </div>
      )}
      {permissionsRead && !mayWriteBooks && (
        <p className="text-xs text-ps-label">
          Recording a disposal needs write access to the books, so the Dispose button is not shown to you. The assets below are listed to read.
        </p>
      )}
      {mayWriteBooks && (
      <div className="bg-state-problem-surface border border-state-problem-border rounded-xl px-4 py-3 flex gap-2">
        <AlertCircle size={14} className="text-state-problem shrink-0 mt-0.5" />
        <div>
          <p className="text-xs font-semibold text-state-problem">Asset Disposal — CA Review Required</p>
          <p className="text-2xs text-state-problem mt-0.5">
            Disposal creates a journal entry: Dr Accumulated Depreciation (or Accumulated Amortisation, for an intangible asset on its own ledger) + Dr/Cr Bank / Cr Fixed Asset ± Profit/Loss on Disposal.
            This action cannot be undone. CA must review before confirming.
          </p>
        </div>
      </div>
      )}

      {loading ? (
        <TableSkeleton cols={5} rows={3} />
      ) : loadFailed ? (
        <div className="bg-white rounded-xl border border-ps-border text-center py-12 space-y-3 shadow-sm">
          <p className="text-sm text-state-problem font-medium">Couldn&apos;t load assets — the request failed or timed out.</p>
          <button onClick={load} className="text-xs px-3 py-1.5 border border-ps-border rounded-lg hover:bg-ps-bg text-ps-body">Retry</button>
        </div>
      ) : assets.length === 0 ? (
        <div className="bg-white rounded-xl border border-ps-border text-center py-12 shadow-sm">
          <p className="text-sm text-ps-label">No active assets available for disposal.</p>
        </div>
      ) : (
        <div className="bg-white rounded-xl border border-ps-border overflow-hidden shadow-sm">
          <table className="w-full text-xs">
            <thead>
              <tr className="border-b border-ps-border text-ps-label bg-ps-bg">
                <th className="px-4 py-3 text-left font-semibold">Asset</th>
                <th className="px-3 py-3 text-right font-semibold">Cost</th>
                <th className="px-3 py-3 text-right font-semibold">Accum Depn</th>
                <th className="px-3 py-3 text-right font-semibold">WDV</th>
                <th className="px-3 py-3 text-left font-semibold">Action</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-ps-border">
              {assets.map((a) => (
                <tr key={a.id} className={`hover:bg-ps-bg ${selected?.id === a.id ? "bg-state-problem-surface" : ""}`}>
                  <td className="px-4 py-2.5 font-medium text-ps-ink">{a.asset_name}</td>
                  <td className="px-3 py-2.5 text-right font-mono text-ps-ink">{fmt(a.purchase_cost_paise)}</td>
                  <td className="px-3 py-2.5 text-right font-mono text-state-attention">{fmt(a.accumulated_depreciation_paise)}</td>
                  <td className="px-3 py-2.5 text-right font-mono font-semibold text-ps-ink">
                    {fmt(a.purchase_cost_paise - a.accumulated_depreciation_paise)}
                  </td>
                  <td className="px-3 py-2.5">
                    {mayWriteBooks && (
                      <button
                        onClick={() => setSelected(selected?.id === a.id ? null : a)}
                        className="text-xs text-state-problem hover:underline flex items-center gap-1"
                      >
                        <Trash2 size={11} /> Dispose
                      </button>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      {selected && mayWriteBooks && (
        <div className="bg-white rounded-xl border border-state-problem-border px-5 py-5 space-y-4">
          <p className="text-xs font-semibold text-ps-ink">Dispose: {selected.asset_name}</p>
          {error && <Callout tone="problem">{error}</Callout>}
          <div className="grid grid-cols-2 gap-4 max-sm:grid-cols-1">
            <Field label="Disposal Date">
              <DateInput className={INPUT} value={disposalDate} onChange={setDisposalDate} onStateChange={dates.watch("disposalDate", "Disposal date")} aria-label="Disposal date" />
            </Field>
            <Field label="Sale Proceeds (₹)">
              <input type="number" className={INPUT} value={proceeds} onChange={e => setProceeds(e.target.value)} placeholder="0" />
            </Field>
          </div>
          {/* THE GST TREATMENT. All three are STATED — see the state above for
              why none of them can be inferred from the register. */}
          <div className="grid grid-cols-3 gap-4 max-sm:grid-cols-1">
            <Field label="Is this a supply?">
              <select className={INPUT} value={isSupply}
                      onChange={e => setIsSupply(e.target.value as "" | "yes" | "no")}>
                <option value="">Not stated</option>
                <option value="yes">Yes — sold for consideration</option>
                <option value="no">No — scrapped / written off</option>
              </select>
            </Field>
            <Field label="GST on the sale">
              <select className={INPUT} value={gstRateBps} disabled={isSupply === "no"}
                      onChange={e => setGstRateBps(e.target.value)}>
                <option value="">Not stated</option>
                <option value="0">No GST</option>
                <option value="500">5%</option>
                <option value="1200">12%</option>
                <option value="1800">18%</option>
                <option value="2800">28%</option>
              </select>
            </Field>
            <Field label="Head" group>
              <label className="flex items-center gap-2 text-xs text-ps-body h-[38px]">
                <input type="checkbox" checked={interstate} disabled={!gstRateBps || gstRateBps === "0"}
                       onChange={e => setInterstate(e.target.checked)} />
                Inter-state (IGST)
              </label>
            </Field>
          </div>
          <p className="text-2xs text-ps-hint -mt-2">
            Sale proceeds are the amount the buyer paid, GST included. The tax is
            worked out of it, so the P&amp;L below is measured on the value net of tax.
          </p>
          <div className="bg-ps-bg rounded-lg px-4 py-3 text-xs space-y-1">
            <div className="flex justify-between"><span className="text-ps-hint">WDV at disposal:</span><span className="font-mono text-ps-ink">{fmt(selected.purchase_cost_paise - selected.accumulated_depreciation_paise)}</span></div>
            <div className="flex justify-between"><span className="text-ps-hint">Sale proceeds (incl. GST):</span><span className="font-mono text-ps-ink">{proceedsPaise === null ? "—" : fmt(proceedsPaise)}</span></div>
            {(preview?.tax_charged_paise ?? 0) > 0 && (
              <div className="flex justify-between">
                <span className="text-ps-hint">Output tax on the transaction value (s.15):</span>
                <span className="font-mono text-ps-ink">−{fmt(preview!.tax_charged_paise)}</span>
              </div>
            )}
            <div className="flex justify-between border-t border-ps-border pt-1 mt-1">
              <span className="font-medium text-ps-ink">P&L on disposal:</span>
              {/* The SERVER's figure wherever it has answered — it nets the tax
                  the same way the journal does. The local fallback is the
                  no-GST case, which is the same arithmetic. */}
              <span className={`font-mono font-semibold ${
                (preview
                  ? preview.gain_loss_paise
                  : (proceedsPaise ?? 0) - (selected.purchase_cost_paise - selected.accumulated_depreciation_paise)
                ) >= 0 ? "text-state-ready" : "text-state-problem"
              }`}>
                {proceedsPaise === null
                  ? "—"
                  : fmt(preview
                        ? preview.gain_loss_paise
                        : proceedsPaise - (selected.purchase_cost_paise - selected.accumulated_depreciation_paise))}
              </span>
            </div>
          </div>

          {/* CGST Act s.18(6) — the HIGHER of the credit taken on the asset,
              reduced for the time it was held, and the tax on the transaction
              value. BOTH readings of the reduction rule are shown and neither
              is chosen: Rule 40(2) and Rule 44(6) give different figures,
              neither could be read against the Rules, and this is a sum the CA
              pays over. The server computes all of it; nothing here derives a
              rupee. */}
          {preview?.section_18_6?.applies && (
            <div className="rounded-lg border border-brand-light bg-brand-surface px-4 py-3 text-xs space-y-2">
              <p className="font-semibold text-ps-ink">
                CGST Act s.18(6) — the higher of the reduced credit and the tax on the sale
              </p>
              {preview.section_18_6.credit_taken.total_paise > 0 && (
                <div className="flex justify-between text-ps-ink">
                  <span>Input tax credit taken on this asset</span>
                  <span className="font-mono">{fmt(preview.section_18_6.credit_taken.total_paise)}</span>
                </div>
              )}
              <div className="ps-table-scroll"><table className="w-full text-2xs text-ps-ink">
                <tbody>
                  {preview.section_18_6.readings.map(r => (
                    <tr key={r.reading} className="align-top">
                      <td className="py-0.5 pr-2">{RULE_LABEL[r.reading] ?? r.reading}</td>
                      <td className="py-0.5 pr-2 text-brand">{r.working}</td>
                      <td className="py-0.5 text-right font-mono">
                        {fmt(r.amount_payable.total_paise)}
                        <span className="ml-1 text-brand">
                          ({r.basis === "reduced_credit" ? "reduced credit" : "tax on the sale"})
                        </span>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table></div>
              {!preview.section_18_6.readings_agree && (
                <p className="text-2xs text-brand border-t border-brand-light pt-1">
                  The two readings differ. The disposal posts the tax on the
                  transaction value only; the excess under whichever reading you
                  follow is raised separately.
                </p>
              )}
              {preview.section_18_6.caveats.map((c, i) => (
                <p key={i} className="text-2xs text-brand">{c}</p>
              ))}
              {preview.section_18_6.gaps.map((g, i) => (
                <p key={i} className="text-2xs text-state-attention">{g}</p>
              ))}
            </div>
          )}
          {(preview?.depreciation_months_outstanding?.length ?? 0) > 0 && (
            <p className="text-2xs text-state-attention">
              Depreciation for {preview!.depreciation_months_outstanding.join(", ")} has
              not been posted. The disposal will be refused until it is — the gain
              is computed from the written-down value.
            </p>
          )}
          <div className="flex gap-3">
            <button onClick={() => {
              setSelected(null); setProceeds(""); setGstRateBps("");
              setIsSupply(""); setInterstate(false); setPreview(null);
            }} className="flex-1 py-2 rounded-lg border border-ps-border text-xs text-ps-label">Cancel</button>
            <Button variant="plain" size="none" onClick={dispose} disabled={disposing} className="flex-1 py-2 rounded-lg bg-state-problem text-white text-xs font-medium hover:bg-state-problem/90 disabled:opacity-50">
              {disposing ? "Processing…" : "Confirm Disposal"}
            </Button>
          </div>
        </div>
      )}
    </div>
  );
}

// ── Reports Tab ─────────────────────────────────────────────────────────────
//
// THE FINANCIAL YEAR USED TO BE DECORATION (FA-15).
//     This tab takes a `financialYear` and, until now, used it in two string
//     literals: a tile subtitle and a table heading. Its only fetch was
//     `/api/fixed-assets/?include_disposed=true` — no year, and no route in
//     routers/fixed_assets.py accepted one — so "Assets by Category — FY
//     2025-26" was every asset the client had ever owned and "No disposals this
//     year." was printed over every disposal ever recorded. It then re-derived
//     the gross block and accumulated depreciation IN THE BROWSER from the
//     asset list, which is the frontend computing a Schedule III figure.
//
// WHAT IT SHOWS NOW
//     The MOVEMENT — opening, additions, deductions, closing — from
//     GET /api/fixed-assets/movement, which is the same
//     domain/reporting/fixed_asset_movement.py the year-end note reads
//     (FA-05). Schedule III Division I asks for a movement rather than a
//     snapshot precisely so this year's opening ties to last year's closing,
//     and a tab showing four closing figures cannot be checked against
//     anything.
//
// AND THE CAVEATS COME WITH IT
//     `statutory_gaps` is rendered, not dropped. Where the ledger's
//     depreciation for the year differs from what the register accounts for,
//     the server states the difference; showing the figures without the
//     sentence is how a CA comes to trust a number the note itself qualifies.

type MovementRow = {
  asset_class: string;
  opening_gross_paise: number; additions_paise: number; deductions_paise: number;
  closing_gross_paise: number; opening_accum_paise: number; charge_paise: number;
  accum_on_deductions_paise: number; closing_accum_paise: number;
  opening_net_paise: number; closing_net_paise: number;
};

type MovementResponse = {
  financial_year: string | null;
  classes: MovementRow[];
  totals: Omit<MovementRow, "asset_class">;
  posted_depreciation_paise: number | null;
  assets_considered?: number;
  statutory_gaps: string[];
};

export function AssetMovementTab({ clientId, financialYear }: { clientId: string; financialYear: string }) {
  const [assets, setAssets] = useState<Asset[]>([]);
  const [movement, setMovement] = useState<MovementResponse | null>(null);
  const [loading, setLoading] = useState(true);
  // True when the LAST load failed rather than genuinely finding no assets —
  // without it every figure here (Gross/Net Block, counts) reads ₹0 / 0 on a
  // failed load, indistinguishable from a client that holds no assets (M17).
  const [loadFailed, setLoadFailed] = useState(false);

  const load = useCallback(async () => {
    if (!clientId || clientId === "_placeholder") { setLoading(false); return; }
    setLoading(true);
    try {
      // Two reads, and they answer different questions. The MOVEMENT is the
      // year's figures and is computed on the server; the asset LIST is what
      // names the individual disposed and fully-depreciated assets, which a
      // per-class movement cannot.
      const [mv, list] = await Promise.all([
        request<ApiEnvelope<MovementResponse>>(
          `/api/fixed-assets/movement?client_id=${clientId}&financial_year=${encodeURIComponent(financialYear)}`),
        request<ApiEnvelope<Omit<Asset, "lifecycle">[]>>(
          `/api/fixed-assets?client_id=${clientId}&include_disposed=true`),
      ]);
      if (!mv.success) throw new Error(mv.error ?? "Failed to load the movement");
      if (!list.success) throw new Error(list.error ?? "Failed to load");
      setMovement(objectWithLists<MovementResponse>(mv.data, "classes") ?? null);
      const rows = ((list.data ?? []) as Omit<Asset, "lifecycle">[]).map((a) => ({ ...a, lifecycle: assetLifecycle(a) }));
      setAssets(withComponentsUnderTheirAsset(rows));
      setLoadFailed(false);
    } catch {
      setAssets([]); setMovement(null); setLoadFailed(true);
    } finally {
      // In a finally rather than after the catch: a throw from inside the catch
      // (or a `return` added inside the try later) would skip a trailing call
      // and leave this tab as a permanent skeleton.
      setLoading(false);
    }
  }, [clientId, financialYear]);

  useEffect(() => { load(); }, [load]);

  // The year's window, used ONLY to decide which disposals belong to the year
  // being reported. Every rupee figure on this tab comes from the server.
  const { start: fyStart, end: fyEnd } = fyRangeFor(financialYear);
  const disposedThisYear = assets.filter(
    a => a.lifecycle === "disposed" && a.disposal_date
         && a.disposal_date >= fyStart && a.disposal_date <= fyEnd);
  const fullyDep = assets.filter(a => a.lifecycle === "fully_depreciated");
  const heldAtClose = assets.filter(
    a => a.lifecycle !== "disposed" || (a.disposal_date ?? "") > fyEnd);

  const totals = movement?.totals;

  // Failed load: one banner in place of every zeroed tile/table below, so the
  // report is never mistaken for a client that genuinely holds no assets (M17).
  if (loadFailed) {
    return (
      <div className="space-y-5 max-w-ps-data mx-auto">
        <div className="bg-white rounded-xl border border-ps-border text-center py-16 space-y-3 shadow-sm">
          <p className="text-sm text-state-problem font-medium">Couldn&apos;t load the fixed-asset report — the request failed or timed out.</p>
          <button onClick={load} className="text-xs px-3 py-1.5 border border-ps-border rounded-lg hover:bg-ps-bg text-ps-body">Retry</button>
        </div>
      </div>
    );
  }

  return (
    <div className="space-y-5 max-w-ps-data mx-auto">
      {/* Summary — as at the CLOSE of the year being reported, not "now". */}
      <div className="grid grid-cols-4 gap-4 max-lg:grid-cols-2 max-sm:gap-2">
        {[
          { label: "Assets Held",    value: String(heldAtClose.length), sub: `at ${formatDate(fyEnd)}` },
          { label: "Gross Block",    value: fmt(totals?.closing_gross_paise ?? 0), sub: `at ${formatDate(fyEnd)}` },
          { label: "Accumulated Depn", value: fmt(totals?.closing_accum_paise ?? 0), sub: `at ${formatDate(fyEnd)}` },
          { label: "Net Block",      value: fmt(totals?.closing_net_paise ?? 0), sub: `FY ${financialYear}` },
        ].map(c => (
          <div key={c.label} className="bg-white rounded-xl border border-ps-border px-4 py-4 shadow-sm">
            <p className="text-2xs text-ps-hint">{c.label}</p>
            <p className="text-base max-sm:text-sm font-bold text-ps-ink mt-1 font-mono">{loading ? "…" : c.value}</p>
            {c.sub && <p className="text-3xs text-ps-hint mt-0.5">{c.sub}</p>}
          </div>
        ))}
      </div>

      {/* What the server could not vouch for. Above the table deliberately. */}
      <GapList gaps={movement?.statutory_gaps ?? []} tone="withheld"
               title="What this movement does not account for" />

      {/* The Schedule III movement */}
      <div className="bg-white rounded-xl border border-ps-border overflow-hidden shadow-sm">
        <div className="px-5 py-3 border-b border-ps-border">
          <p className="text-xs font-semibold text-ps-body">
            Movement in Fixed Assets — FY {movement?.financial_year ?? financialYear}
          </p>
          <p className="text-3xs text-ps-hint mt-0.5">
            Schedule III, Division I — gross block and depreciation, opening to closing.
          </p>
        </div>
        {loading ? (
          <TableSkeleton cols={7} rows={4} bare />
        ) : (movement?.classes?.length ?? 0) === 0 ? (
          <p className="px-5 py-8 text-xs text-ps-hint text-center">
            No assets in the register for this client.
          </p>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-xs">
              <thead><tr className="border-b border-ps-border text-ps-label bg-ps-bg">
                <th className="px-5 py-2.5 text-left font-semibold">Class</th>
                <th className="px-3 py-2.5 text-right font-semibold">Opening Gross</th>
                <th className="px-3 py-2.5 text-right font-semibold">Additions</th>
                <th className="px-3 py-2.5 text-right font-semibold">Deductions</th>
                <th className="px-3 py-2.5 text-right font-semibold">Closing Gross</th>
                <th className="px-3 py-2.5 text-right font-semibold">Charge</th>
                <th className="px-3 py-2.5 text-right font-semibold">Closing Depn</th>
                <th className="px-5 py-2.5 text-right font-semibold">Closing Net</th>
              </tr></thead>
              <tbody className="divide-y divide-ps-border">
                {(movement?.classes ?? []).map(c => (
                  <tr key={c.asset_class} className="hover:bg-ps-bg">
                    <td className="px-5 py-2.5 font-medium text-ps-ink whitespace-nowrap">{c.asset_class}</td>
                    <td className="px-3 py-2.5 text-right font-mono text-ps-label">{fmt(c.opening_gross_paise)}</td>
                    <td className="px-3 py-2.5 text-right font-mono text-state-ready">{c.additions_paise ? fmt(c.additions_paise) : "—"}</td>
                    <td className="px-3 py-2.5 text-right font-mono text-state-problem">{c.deductions_paise ? fmt(c.deductions_paise) : "—"}</td>
                    <td className="px-3 py-2.5 text-right font-mono text-ps-ink">{fmt(c.closing_gross_paise)}</td>
                    <td className="px-3 py-2.5 text-right font-mono text-state-attention">{c.charge_paise ? fmt(c.charge_paise) : "—"}</td>
                    <td className="px-3 py-2.5 text-right font-mono text-state-attention">{fmt(c.closing_accum_paise)}</td>
                    <td className="px-5 py-2.5 text-right font-mono font-semibold text-ps-ink">{fmt(c.closing_net_paise)}</td>
                  </tr>
                ))}
                {totals && (
                  <tr className="bg-ps-bg font-semibold">
                    <td className="px-5 py-2.5 text-ps-ink">Total</td>
                    <td className="px-3 py-2.5 text-right font-mono text-ps-ink">{fmt(totals.opening_gross_paise)}</td>
                    <td className="px-3 py-2.5 text-right font-mono text-ps-ink">{fmt(totals.additions_paise)}</td>
                    <td className="px-3 py-2.5 text-right font-mono text-ps-ink">{fmt(totals.deductions_paise)}</td>
                    <td className="px-3 py-2.5 text-right font-mono text-ps-ink">{fmt(totals.closing_gross_paise)}</td>
                    <td className="px-3 py-2.5 text-right font-mono text-ps-ink">{fmt(totals.charge_paise)}</td>
                    <td className="px-3 py-2.5 text-right font-mono text-ps-ink">{fmt(totals.closing_accum_paise)}</td>
                    <td className="px-5 py-2.5 text-right font-mono text-ps-ink">{fmt(totals.closing_net_paise)}</td>
                  </tr>
                )}
              </tbody>
            </table>
          </div>
        )}
        {movement?.posted_depreciation_paise != null && (
          <div className="px-5 py-2.5 border-t border-ps-border flex justify-between text-2xs">
            <span className="text-ps-hint">Depreciation posted to the ledger this year</span>
            <span className="font-mono text-ps-ink">{fmt(movement.posted_depreciation_paise)}</span>
          </div>
        )}
      </div>

      {/* Disposed in the year + fully depreciated */}
      <div className="grid grid-cols-2 gap-4">
        <div className="bg-white rounded-xl border border-ps-border px-5 py-4 shadow-sm">
          <p className="text-xs font-semibold text-ps-body mb-2">Disposed in FY {financialYear} ({disposedThisYear.length})</p>
          {disposedThisYear.length === 0 ? <p className="text-xs text-ps-hint">No disposals in this financial year.</p> : (
            <ul className="space-y-1">{disposedThisYear.slice(0, 5).map(a => (
              <li key={a.id} className="text-xs text-ps-label">{a.asset_name}<span className="text-ps-hint"> · {formatDate(a.disposal_date)}</span></li>
            ))}</ul>
          )}
        </div>
        <div className="bg-white rounded-xl border border-ps-border px-5 py-4 shadow-sm">
          <p className="text-xs font-semibold text-ps-body mb-2">Fully Depreciated ({fullyDep.length})</p>
          {fullyDep.length === 0 ? <p className="text-xs text-ps-hint">None fully depreciated.</p> : (
            <ul className="space-y-1">{fullyDep.slice(0, 5).map(a => <li key={a.id} className="text-xs text-ps-label">{a.asset_name}</li>)}</ul>
          )}
        </div>
      </div>

      <RegisterLedgerTieOut clientId={clientId} />
      <RegisterIntegrity clientId={clientId} />
    </div>
  );
}

// ── where the register disagrees with the ledger, or with Schedule II ────────
//
// GET /api/fixed-assets/register-integrity has existed and NO SCREEN CALLED IT.
// It is the whole of FA-02's remedy and three-quarters of FA-07's, and a
// finding the server computes and nothing displays is not a fixed defect —
// which is the rule CLAUDE.md states and the reason this panel exists.
//
// WHY IT REPORTS AND DOES NOT OFFER A FIX BUTTON
//     Every remedy here is a judgement. Repost the acquisition, delete the
//     duplicate, re-link the bill, correct the rate or disclose it — which one
//     is right depends on facts the ledger does not hold, and the endpoint
//     itself repairs nothing for the same reason.
//
// THE SCHEDULE II ONE IS NOT AN ERROR REPORT
//     Part A expressly permits a company to use a different useful life or
//     residual value, provided it is DISCLOSED in the accounts and justified.
//     So a rate off Part C's table may be somebody's judgement, and the copy
//     says "correct it or disclose it" rather than calling it wrong. The rows
//     that ARE wrong are the Income-tax Act block rates — Furniture at 10%
//     where Part C gives 25.89% — which under-depreciate for the asset's life.

type IntegrityFinding = {
  kind: string;
  asset_code?: string | null;
  asset_name?: string | null;
  asset_codes?: (string | null)[];
  asset_category?: string | null;
  field?: string;
  stored?: number;
  schedule_ii_prescribes?: number[];
  amount_paise?: number;
  // The ledger-side findings (a disposal with no entry, an entry with no asset) name the entry rather than the asset.
  reference_no?: string | null;
  entry_date?: string | null;
  what_it_means: string;
};

const FINDING_TITLE: Record<string, string> = {
  no_acquisition_journal: "No acquisition entry",
  bill_capitalised_more_than_once: "One bill capitalised twice",
  capitalised_from_a_bill_that_is_gone: "The bill behind this asset is gone",
  depreciation_basis_departs_from_schedule_ii: "Depreciation basis is off Schedule II",
  wdv_asset_has_no_stopping_point: "Depreciation here never stops",
  disposed_asset_has_no_disposal_journal: "Disposed, but no disposal entry",
  acquisition_journal_has_no_asset: "An acquisition entry with no asset behind it",
  intangible_amortisation_in_the_shared_ledger: "Amortisation is on the tangible line",
  accumulated_amortisation_ledger_disagrees_with_register: "The amortisation ledger is off the register",
};

function RegisterIntegrity({ clientId }: { clientId: string }) {
  const [state, setState] = useState<
    // `phase`, not `status`: this is where the FETCH has got to, not the state
    // of any record. Spelling it `status` made the guard above read "loading",
    // "error" and "ok" as database status values, which is exactly the
    // confusion it exists to catch.
    { phase: "loading" } |
    { phase: "error"; message: string } |
    { phase: "ok"; checked: number; findings: IntegrityFinding[]; notChecked: string[] }
  >({ phase: "loading" });

  const load = useCallback(async () => {
    if (!clientId || clientId === "_placeholder") return;
    setState({ phase: "loading" });
    try {
      const j = await request<ApiEnvelope<{ checked: number; findings: IntegrityFinding[]; not_checked?: string[] }>>(
        `/api/fixed-assets/register-integrity?client_id=${clientId}`);
      if (!j.success) throw new Error(j.error ?? "Failed to load");
      const d = j.data ?? { checked: 0, findings: [], not_checked: [] };
      setState({ phase: "ok", checked: d.checked ?? 0, findings: d.findings ?? [],
                 notChecked: Array.isArray(d.not_checked) ? d.not_checked : [] });
    } catch (e) {
      // An "all clear" and a failed load must not look the same. The endpoint
      // returns `checked` for exactly this reason — "no findings" over nothing
      // checked is a different statement — and a swallowed error here would
      // undo that on the screen.
      setState({ phase: "error", message: e instanceof Error ? e.message : "Could not check the register." });
    }
  }, [clientId]);

  useEffect(() => { load(); }, [load]);

  return (
    <div className="bg-white rounded-xl border border-ps-border px-5 py-4 space-y-3 shadow-sm">
      <div className="flex items-center justify-between gap-3">
        <div>
          <p className="text-xs font-semibold text-ps-body">Register integrity</p>
          <p className="text-2xs text-ps-hint">
            Where the register disagrees with the ledger, or with Schedule II Part C
          </p>
        </div>
        <button type="button" onClick={load}
          className="text-2xs text-ps-label hover:text-ps-ink underline underline-offset-2">
          Re-check
        </button>
      </div>

      {state.phase === "loading" && (
        <LoadingRegion label="Checking the register against the ledger"><SkeletonText lines={3} /></LoadingRegion>
      )}

      {state.phase === "error" && (
        <p className="text-xs text-state-problem bg-state-problem-surface border border-state-problem-border rounded-lg px-3 py-2">
          {state.message} — this is a failed check, not a clean register.
        </p>
      )}

      {state.phase === "ok" && state.findings.length === 0 && state.notChecked.length === 0 && (
        <p className="text-xs text-state-ready bg-state-ready-surface border border-state-ready-border rounded-lg px-3 py-2">
          {state.checked} asset{state.checked === 1 ? "" : "s"} checked, nothing to report.
        </p>
      )}

      {state.phase === "ok" && state.notChecked.length > 0 && (
        <p className="text-xs text-state-attention bg-state-attention-surface border border-state-attention-border rounded-lg px-3 py-2">
          {state.findings.length === 0 ? `${state.checked} asset${state.checked === 1 ? "" : "s"} checked, nothing to report, but: ` : ""}
          {state.notChecked.join(" ")}
        </p>
      )}

      {state.phase === "ok" && state.findings.length > 0 && (
        <>
          <p className="text-2xs text-ps-label">
            {state.findings.length} to look at, of {state.checked} asset
            {state.checked === 1 ? "" : "s"} checked. Nothing here has been changed —
            each one is a judgement only you can make.
          </p>
          <ul className="space-y-2">
            {state.findings.map((f, i) => (
              <li key={`${f.kind}-${f.asset_code ?? f.asset_codes?.join(",") ?? f.reference_no ?? i}-${i}`}
                  className="rounded-lg border border-state-attention-border bg-state-attention-surface px-3 py-2">
                <div className="flex items-start gap-2">
                  <AlertCircle size={12} className="text-state-attention mt-0.5 shrink-0" />
                  <div className="min-w-0">
                    <p className="text-2xs font-semibold text-state-attention">
                      {FINDING_TITLE[f.kind] ?? f.kind}
                      {f.asset_code ? ` — ${f.asset_code}` : ""}
                      {f.asset_codes?.length ? ` — ${f.asset_codes.filter(Boolean).join(", ")}` : ""}
                      {f.reference_no ? ` — ${f.reference_no}` : ""}
                    </p>
                    {f.asset_name && (
                      <p className="text-2xs text-state-attention">{f.asset_name}</p>
                    )}
                    {/* The sentence is composed on the SERVER, next to the rule
                        it states. Rendered, never rebuilt here. */}
                    <p className="text-2xs text-state-attention mt-0.5">{f.what_it_means}</p>
                    {f.field === "wdv_rate_percent" && f.schedule_ii_prescribes?.length ? (
                      <p className="text-3xs text-state-attention mt-0.5">
                        Stored {f.stored}% · Schedule II Part C prescribes{" "}
                        {f.schedule_ii_prescribes.join("%, ")}% for {f.asset_category}
                      </p>
                    ) : null}
                    {f.field === "useful_life_years" && f.schedule_ii_prescribes?.length ? (
                      <p className="text-3xs text-state-attention mt-0.5">
                        Stored {f.stored} years · Schedule II Part C prescribes{" "}
                        {f.schedule_ii_prescribes.join(", ")} for {f.asset_category}
                      </p>
                    ) : null}
                  </div>
                </div>
              </li>
            ))}
          </ul>
        </>
      )}
    </div>
  );
}

// ── Helpers ─────────────────────────────────────────────────────────────────

const INPUT = "w-full border border-ps-border rounded-lg px-3 py-1.5 text-xs text-ps-ink focus:outline-none focus:ring-2 focus:ring-brand-light bg-white";

// A label that WRAPS its control names it. This one used to draw the label BESIDE the control (no htmlFor, no id), so none of the 28 controls it
// held had a name. A group of radio buttons is labelled one by one and a label may not contain another label, so those three are named as a
// group instead (`group`).
function Field({ label, children, group }: { label: string; children: React.ReactNode; group?: boolean }) {
  const text = <span className="block text-2xs font-medium text-ps-label">{label}</span>;
  if (group) return <div role="group" aria-label={label} className="space-y-1">{text}{children}</div>;
  return <label className="block space-y-1">{text}{children}</label>;
}

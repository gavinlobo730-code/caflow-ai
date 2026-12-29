"use client";

import dynamic from "next/dynamic";
import { paiseFromRupeeInput } from "@/lib/money/rupeeInput";
import { changedFields, formFor, type CorrectionForm } from "@/lib/fixedAssets/correction";
import { request } from "@/lib/api";
import { useEffect, useState, useCallback, useRef } from "react";
import { useSearchParams } from "next/navigation";
import { Plus, RefreshCw, ChevronDown, ChevronRight, Trash2, TrendingDown } from "lucide-react";
import { Modal } from "@/components/ui/modal";
import { Drawer } from "@/components/ui/drawer";
import { useClientNav, getCurrentFinancialYear } from "@/lib/workspace/ClientNavContext";
import FinancialYearPicker from "@/components/FinancialYearPicker";
import { getSupabaseClient } from "@/lib/supabase/client";
import { selectAll } from "@/lib/supabase/selectAll";
import { fetchActiveBankAccounts } from "@/lib/banking/activeBankAccounts";
import { TableSkeleton, LoadingRegion, SkeletonText } from "@/components/ui/skeleton";


import { formatDate, todayIstISO } from "@/lib/dates/format";
import { fyRangeFor } from "@/lib/dates/periods";
import { CwipTab } from "@/components/fixed-assets/CwipTab";
import { VerificationTab } from "@/components/fixed-assets/VerificationTab";
import { OpeningRegisterImportButton } from "@/components/fixed-assets/OpeningRegisterImport";
import { AssetMovements } from "@/components/fixed-assets/AssetMovements";
import { AssetGstUse } from "@/components/fixed-assets/AssetGstUse";
import { AssetSplit } from "@/components/fixed-assets/AssetSplit";
import { IncomeTaxBlockField } from "@/components/fixed-assets/IncomeTaxBlockField";
import { OpeningCreditFields } from "@/components/fixed-assets/OpeningCreditFields";
import { ComponentOfField, withComponentsUnderTheirAsset } from "@/components/fixed-assets/AssetComponents";
import { openedAt } from "@/lib/accounting/sourceDocument";
import { PAYMENT_MODES, isCashMode } from "@/lib/payments/modes";
import { Callout } from "@/components/ui/callout";
import { arrayOrEmpty } from "@/lib/api/shape";
import { Button } from "@/components/ui/button";
import { AssetRowActions } from "@/components/fixed-assets/AssetRowActions";
import { DateInput } from "@/components/ui/date-input";
import { useDateProblems } from "@/lib/dates/useDateProblems";
import { useUnsavedChanges } from "@/lib/invoices/dirtyState";
import { confirmDialog } from "@/components/ui/confirm-dialog";
import { omitKeys, useDirtyFields } from "@/lib/forms/useDirtyFields";
import { PageHeader } from "@/components/ui/page-header";
import { EmptyState } from "@/components/ui/states";
import { EmptyStateAction, EmptyStateActions } from "@/components/ui/empty-state-action";
import { usePermissions } from "@/lib/auth/AuthContext";
import type { ApiEnvelope, Asset } from "@/components/fixed-assets/fixedAssetsShared";
import { INPUT, assetLifecycle, fmt, refusalMessage } from "@/components/fixed-assets/fixedAssetsShared";
import { ListSearch, NoMatchRow, SortTh } from "@/components/ui/list-tools";
import { useList } from "@/lib/table/useList";

/** Three tabs load when they are opened (POST-A-133): their code is no part of the screen's first load, and one on its way says so. */
const DepreciationTab = dynamic(() => import("@/components/fixed-assets/DepreciationTab").then((m) => m.DepreciationTab), {
  ssr: false, loading: () => <LoadingRegion label="Opening depreciation"><SkeletonText lines={4} /></LoadingRegion>,
});
const DisposalTab = dynamic(() => import("@/components/fixed-assets/DisposalTab").then((m) => m.DisposalTab), {
  ssr: false, loading: () => <LoadingRegion label="Opening disposals"><SkeletonText lines={4} /></LoadingRegion>,
});
const AssetMovementTab = dynamic(() => import("@/components/fixed-assets/AssetMovementTab").then((m) => m.AssetMovementTab), {
  ssr: false, loading: () => <LoadingRegion label="Opening the asset reports"><SkeletonText lines={4} /></LoadingRegion>,
});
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

/** What the create form says under the rate (or life) field. It repeats the
 *  class the backend served back to the CA — the life, the rate derived from
 *  it, and the residual cap it came from — and says plainly where Schedule II
 *  prescribes nothing. It computes no rate of its own. */
function scheduleIINote(cat: AssetCategory | undefined, cls: ScheduleIIClass | undefined, method: "WDV" | "SL"): string {
  if (!cat || !cls) return "Companies Act 2013, Schedule II Part C.";
  if (!cat.depreciable) {
    return `${cat.category} is not depreciated (AS 10 paragraph 60) — Schedule II lists no useful life for it.`;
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

  const list = useList(assets, {
    code: (a) => a.asset_code,
    name: (a) => a.asset_name,
    category: (a) => a.asset_category,
    bought: (a) => a.purchase_date,
    cost: (a) => a.purchase_cost_paise,
    accumulated: (a) => a.accumulated_depreciation_paise,
    wdv: (a) => a.purchase_cost_paise - a.accumulated_depreciation_paise,
    method: (a) => a.depreciation_method,
    status: (a) => a.lifecycle.replace("_", " "),
    where: (a) => `${a.location ?? ""} ${a.custodian ?? ""}`,
  });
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
          <ListSearch list={list} label="Search the asset register" />
          <table className="w-full text-xs">
            <thead>
              <tr className="border-b border-ps-border text-ps-label bg-ps-bg">
                <th className="px-4 py-3 text-left font-semibold w-5"></th>
                <SortTh list={list} by="code" className="px-2 py-3 text-left font-semibold">Code</SortTh>
                <SortTh list={list} by="name" className="px-3 py-3 text-left font-semibold">Asset Name</SortTh>
                <SortTh list={list} by="category" className="px-3 py-3 text-left font-semibold">Category</SortTh>
                <SortTh list={list} by="bought" className="px-3 py-3 text-left font-semibold">Date</SortTh>
                <SortTh list={list} by="cost" className="px-3 py-3 text-right font-semibold">Cost</SortTh>
                <SortTh list={list} by="accumulated" className="px-3 py-3 text-right font-semibold">Accum Depn</SortTh>
                <SortTh list={list} by="wdv" className="px-3 py-3 text-right font-semibold">WDV</SortTh>
                <SortTh list={list} by="method" className="px-3 py-3 text-left font-semibold">Method</SortTh>
                <SortTh list={list} by="status" className="px-3 py-3 text-left font-semibold">Status</SortTh>
                <th className="px-3 py-3 text-right font-semibold">Correct</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-ps-border">
              {list.rows.map((a) => (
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
                      <AssetRowActions asset={a} onCorrect={setCorrecting} onDelete={setDeleting} />
                    </td>
                  </tr>
                  {expanded === a.id && (
                    <tr key={`${a.id}-exp`} className="bg-ps-bg">
                      <td colSpan={11} className="px-8 py-3"><div>
                        <div className="grid grid-cols-4 gap-4 text-xs max-sm:grid-cols-1">
                          <div><span className="text-ps-hint">Location:</span> <span className="text-ps-ink">{a.location ?? "none recorded"}</span></div>
                          <div><span className="text-ps-hint">Kept by:</span> <span className="text-ps-ink">{a.custodian ?? "nobody named"}</span></div>
                          <div><span className="text-ps-hint">Salvage Value:</span> <span className="text-ps-ink font-mono">{fmt(a.salvage_value_paise)}</span></div>
                          <div><span className="text-ps-hint">Notes:</span> <span className="text-ps-ink">{a.notes ?? "—"}</span></div>
                        </div>
                        {/* A move (POST-A-112) is put on its row in place: a fresh read would swap the table, and this panel, for a loading state. */}
                        <AssetMovements assetId={a.id}
                          onMoved={(moved) => setAssets((rows) => rows.map((r) => (r.id === a.id
                            ? { ...r, location: moved.to_location ?? undefined, custodian: moved.to_custodian } : r)))} />
                        {(a.igst_paise ?? 0) + (a.cgst_paise ?? 0) + (a.sgst_paise ?? 0) > 0 && <AssetGstUse assetId={a.id} />}
                        <AssetSplit asset={a} onChanged={load} />
                      </div></td>
                    </tr>
                  )}
                </>
              ))}

              <NoMatchRow list={list} span={11} />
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
                      {b.bill_date ? ` · ${formatDate(b.bill_date)}` : ""}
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
                      ? "This asserts the whole second proviso: not used by anybody before you installed it, not in office premises, residential accommodation or a guest house, not an office appliance or a road transport vehicle, and its whole cost is not allowed as a deduction in one year."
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

/** Its own copy, as CwipTab has one: the rule that every box has a name reads the label around the box in the file that draws it. */
function Field({ label, children, group }: { label: string; children: React.ReactNode; group?: boolean }) {
  const text = <span className="block text-2xs font-medium text-ps-label">{label}</span>;
  if (group) return <div role="group" aria-label={label} className="space-y-1">{text}{children}</div>;
  return <label className="block space-y-1">{text}{children}</label>;
}

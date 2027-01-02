"use client";

/**
 * Inventory — stock register for kind='good' Product/Service catalogue items
 * (migration 188; costing engine in apps/api/services/inventory_service.py).
 * Most stock movements are written as a side effect of issuing a sales
 * invoice, receiving a purchase bill, issuing a credit/debit note, or
 * seeding an opening balance on the product form. The one exception is the
 * ledger drill-down's "Adjust Stock" action — a manual physical-count
 * correction, damage, theft, destruction or free-sample giveaway, with an
 * optional ITC reversal (CGST Act §17(5)(h)).
 *
 * Clicking a row opens that item's movement ledger, mirroring the Accounting
 * tab's ledger drill-down: its own date range, defaulting to the client's FY.
 */
import dynamic from "next/dynamic";
import { useCallback, useEffect, useRef, useState } from "react";
import { useSearchParams } from "next/navigation";
import { openedAt } from "@/lib/accounting/sourceDocument";
import { arrayOrEmpty, objectOrNull } from "@/lib/api/shape";
import { RefreshCw, AlertTriangle, ClipboardEdit, Loader2, TrendingDown, Boxes, Factory } from "lucide-react";
import { GroupedIndex, type IndexGroup } from "@/components/ui/grouped-index";
import { useClientNav, getCurrentFinancialYear } from "@/lib/workspace/ClientNavContext";
import { api, type NrvWritedownPreview } from "@/lib/api";
import { DataTable } from "@/components/ui/data-table";
import type { Column } from "@/lib/table/types";
import { formatServicePrice } from "@/lib/catalogue/service";
import { paiseFromRupeeInput, parseQuantity } from "@/lib/money/rupeeInput";
import { TableSkeleton, LoadingRegion, SkeletonText } from "@/components/ui/skeleton";
import { StockCountSheetPanel } from "@/components/inventory/StockCountSheet";
import { NOTHING_CHOSEN, WriteOffCredit, type WriteOffChoice } from "@/components/inventory/WriteOffCredit";
import { CostFormulaPanel } from "@/components/inventory/CostFormulaPanel";
import { UnrecordedStockPanel } from "@/components/inventory/UnrecordedStockPanel";
import { NrvReviewPanel } from "@/components/inventory/NrvReviewPanel";

import { daysBetweenLocalISO } from "@/lib/dateMath";
import { Callout } from "@/components/ui/callout";
import { stockItemHref, usePanelAddress } from "@/lib/navigation/panelAddress";
import { Button } from "@/components/ui/button";
import { Modal } from "@/components/ui/modal";
import { DateInput } from "@/components/ui/date-input";
import { Input, Select, Textarea } from "@/components/ui/field";
import type { StockPosition } from "@/lib/inventory/stockPosition";
import { useDateProblems } from "@/lib/dates/useDateProblems";
import { financialYearOfMonth } from "@/lib/dates/periods";
import { formatDate, todayIstISO } from "@/lib/dates/format";
import { usePermissions } from "@/lib/auth/AuthContext";

// Each is loaded only when it is opened (POST-A-133): it was part of the page's first load, whichever of them a person came for.
const LocationsAndBatches = dynamic(() => import("@/components/inventory/LocationsAndBatches").then((m) => m.LocationsAndBatches), {
  ssr: false, loading: () => <LoadingRegion label="Opening the places and lots"><SkeletonText lines={4} /></LoadingRegion>,
});
const StockAgeingPanel = dynamic(() => import("@/components/inventory/StockAgeing").then((m) => m.StockAgeingPanel), {
  ssr: false, loading: () => <LoadingRegion label="Opening the stock ageing"><SkeletonText lines={4} /></LoadingRegion>,
});
const ReorderPanel = dynamic(() => import("@/components/inventory/ReorderPanel").then((m) => m.ReorderPanel), {
  ssr: false, loading: () => <LoadingRegion label="Opening the reorder list"><SkeletonText lines={4} /></LoadingRegion>,
});
const BillsOfMaterialsPanel = dynamic(() => import("@/components/inventory/BillsOfMaterialsPanel").then((m) => m.BillsOfMaterialsPanel), {
  ssr: false, loading: () => <LoadingRegion label="Opening the bills of materials"><SkeletonText lines={4} /></LoadingRegion>,
});
const ProductionRunsPanel = dynamic(() => import("@/components/inventory/ProductionRunsPanel").then((m) => m.ProductionRunsPanel), {
  ssr: false, loading: () => <LoadingRegion label="Opening the production runs"><SkeletonText lines={4} /></LoadingRegion>,
});
interface StockItem {
  id: string;
  name: string;
  description: string | null;
  hsn_sac: string | null;
  unit: string | null;
  // Optional because the as-at-a-date register has no answer for it: whether
  // an item is archived TODAY is not a fact about 31 March, and folding a
  // today-fact into a dated statement is how a working paper misleads. The
  // Status column is dropped in that mode rather than guessed.
  is_active?: boolean | null;
  stock_qty_units: number | null;
  avg_cost_paise: number | null;
  stock_value_paise: number | null;
  // AS-AT MODE ONLY, and that is not an oversight (INV-04). "Last moved" is
  // MAX(movement_date) across the item's ledger, which only
  // public.stock_position_as_at computes — the current-position register reads
  // each item's CHAIN HEAD, and the chain is ordered by insertion, so its
  // movement_date is the date most recently ENTERED and not the latest date
  // stock actually moved. A backdated purchase makes the two differ, and
  // "days idle" computed off the wrong one is exactly the figure a CA would
  // act on. Undefined here rather than guessed; the columns are dropped in
  // current-position mode, the way Status is dropped in as-at mode.
  last_movement_date?: string | null;
  movements?: number | null;
}

interface StockLedgerLine {
  id: string;
  movement_date: string;
  movement_type: string;
  quantity_delta: string;
  unit_cost_paise: number;
  value_delta_paise: number;
  // What the DATABASE holds: the perpetual chain, in insertion order. Every
  // future movement's cost comes off these. Not what the Balance column shows.
  running_qty_units: string;
  running_avg_cost_paise: number;
  running_value_paise: number;
  // What the Balance column shows: the same deltas run forward IN THE ORDER
  // DISPLAYED, from the opening position. The two orders disagree the moment a
  // document is entered late, which is why the column used not to foot — see
  // apps/api/domain/reporting/stock_position.py.
  balance_qty_units: string;
  balance_value_paise: number;
  reference_no: string | null;
  source_type: string | null;
}


interface LedgerEdge { qty_units: string; value_paise: number; as_at: string | null }

function fyDateRange(fy: string): { start: string; end: string } {
  const [startYear] = fy.split("-");
  const y = parseInt(startYear, 10);
  return { start: `${y}-04-01`, end: `${y + 1}-03-31` };
}

const MOVEMENT_LABELS: Record<string, string> = {
  opening: "Opening Balance",
  purchase: "Purchase",
  sale: "Sale",
  sale_reversal: "Sale Reversal",
  purchase_reversal: "Purchase Reversal",
  sale_return: "Sales Return (Credit Note)",
  purchase_return: "Purchase Return (Debit Note)",
  adjustment: "Adjustment",
  nrv_writedown: "NRV Write-down",
  production_consumption: "Used in production",
  production_output: "Made in production",
};

// Reason taxonomy for a manual stock adjustment (models/inventory.py:
// ADJUSTMENT_REASONS). CGST Act §17(5)(h): ITC must be reversed for goods
// lost, stolen, destroyed, written off, or given away as free samples — the
// suggested default below is a starting point, never auto-applied; the CA
// always confirms (or overrides) the checkbox before this posts.
const ADJUSTMENT_REASONS: { value: string; label: string; direction: "increase" | "decrease" | "both"; suggestReverseItc: boolean }[] = [
  { value: "physical_count_shortage", label: "Physical count — shortage found", direction: "decrease", suggestReverseItc: true },
  { value: "physical_count_surplus", label: "Physical count — surplus found", direction: "increase", suggestReverseItc: false },
  { value: "damage", label: "Damaged (written off)", direction: "decrease", suggestReverseItc: true },
  { value: "theft_loss", label: "Theft / loss", direction: "decrease", suggestReverseItc: true },
  { value: "destroyed", label: "Destroyed (fire, expiry, etc.)", direction: "decrease", suggestReverseItc: true },
  { value: "free_sample", label: "Given away as a free sample", direction: "decrease", suggestReverseItc: true },
  { value: "other", label: "Other", direction: "both", suggestReverseItc: false },
];

/** True once an item has gone negative on hand with no cost ever recorded
 * against it (no opening balance, no purchase) — record_stock_out still
 * tracks the movement (services/inventory_service.py) rather than skip it
 * silently, but the Rs 0 cost is a real "unknown," not a computed zero. */
function isUntrackedOversold(i: { stock_qty_units: number | null; avg_cost_paise: number | null }): boolean {
  return (i.stock_qty_units ?? 0) < 0 && !(i.avg_cost_paise ?? 0);
}

/** Whole days between a movement date and the register's own as-at date.
 *
 *  null when the item has never moved — a different statement from "moved a
 *  very long time ago", and one that must not sort or export as a number.
 *
 *  `asAt` is required rather than defaulted to today: these columns exist only
 *  in as-at mode, so an empty one would mean the caller has changed and the
 *  honest answer is "cannot say", not a silently different question.
 *
 *  The subtraction is daysBetweenLocalISO's, not this file's. A hand-rolled
 *  millisecond division is a calendar-day count with neither side anchored to
 *  midnight, which is the defect the day-count sweep removed from thirteen
 *  places; scripts/a-day-count-comes-from-the-one-helper.test.ts caught this
 *  one being written. */
function daysIdle(lastMoved: string | null | undefined, asAt: string): number | null {
  if (!lastMoved || !asAt) return null;
  const days = daysBetweenLocalISO(String(lastMoved).slice(0, 10), asAt);
  return days === null ? null : Math.max(0, days);
}

function fmtQty(v: number | string | null | undefined): string {
  if (v == null) return "0";
  const n = typeof v === "string" ? parseFloat(v) : v;
  return Number.isInteger(n) ? String(n) : n.toFixed(3).replace(/\.?0+$/, "");
}

/** The sections of this page a link can name with `?tab=` (lib/accounting/sourceDocument): a ledger row of a production run
 *  opens the run in its panel. The page has no tabs of its own; this is what it answers to. */
// The page's sections, one at a time beside the list of them (POST-A-681, the owner's choice of 11-12-2026, IST): they used to
// be stacked in one long column. A section is `?tab=`, so a journal row's link (`?tab=production&doc=<run id>`) still opens
// the run it names.
const TABS = [
  { id: "register", label: "Stock register" },
  { id: "locations", label: "Locations and lots" },
  { id: "reorder", label: "Reorder levels" },
  { id: "ageing", label: "Stock ageing" },
  { id: "recipes", label: "Recipes" },
  { id: "production", label: "Production runs" },
] as const;
type InventorySection = (typeof TABS)[number]["id"];

/** The list of sections: what is held, and how goods are made. */
function inventoryIndex(clientId: string): IndexGroup[] {
  const href = (id: InventorySection) => `/clients/${clientId}/inventory?tab=${id}`;
  const entry = (id: InventorySection) => ({ id, label: TABS.find((t) => t.id === id)!.label, href: href(id) });
  return [
    { id: "stock", label: "Stock", icon: Boxes, entries: [entry("register"), entry("locations"), entry("reorder"), entry("ageing")] },
    { id: "making", label: "Making goods", icon: Factory, entries: [entry("recipes"), entry("production")] },
  ];
}

export default function InventoryPage() {
  const { clientId } = useClientNav();
  // A journal row's link (`?tab=production&doc=<run id>`) names a production run; the panel opens it.
  const deepLink = useSearchParams();
  const askedSection = deepLink.get("tab");
  const section: InventorySection = TABS.some((t) => t.id === askedSection) ? (askedSection as InventorySection) : "register";
  const [productionDoc, setProductionDoc] = useState<string | null>(null);
  // A journal row of a stock adjustment or a write-down (`?tab=register&doc=<movement id>`) names a movement: its item's ledger opens on it (POST-A-981).
  const [askedMovement, setAskedMovement] = useState<string | null>(null);
  const [shownMovement, setShownMovement] = useState<{ id: string; day: string } | null>(null);
  const [movementMiss, setMovementMiss] = useState("");
  // A movement is opened once: putting the item in the address changes the address this is read from, and closing the ledger would open it again.
  const openedMovement = useRef<string | null>(null);
  useEffect(() => {
    const { tab: t, doc } = openedAt(deepLink.toString());
    const tab = TABS.some((x) => x.id === t) ? t : null;
    setProductionDoc(tab === "production" ? doc : null);
    setAskedMovement(tab === "register" ? doc : null);
  }, [deepLink]);
  // Adjusting stock, writing it down to its realisable value and opening a physical count ask `accounting` `write`, a
  // Manager's or a Partner's; they were drawn to an Executive, whose `accounting` is read only, and came back refused (POST-A-455).
  const mayWriteBooks = usePermissions().can("accounting", "write");
  const [items, setItems] = useState<StockItem[]>([]);
  const [loading, setLoading] = useState(false);
  // True when the LAST load attempt failed (thrown/PostgREST error) rather than
  // genuinely finding no stock-tracked products — otherwise a failed load would
  // render identically to an empty book: "No stock-tracked products" + ₹0 (M17).
  const [loadFailed, setLoadFailed] = useState(false);
  // Whether a load has finished at least once (the first render has `loading` false before anything was asked).
  const [loadedOnce, setLoadedOnce] = useState(false);
  const [drillDown, setDrillDown] = useState<StockItem | null>(null);
  // INV-10. Adjust Stock and Write Down to NRV lived only inside the drill-down
  // header, so acting on a row meant opening it first — and the register is
  // where a CA reads the whole book and decides which rows need an entry. The
  // same two components are rendered from here; nothing about them changes.
  const [rowAction, setRowAction] = useState<{ item: StockItem; kind: "adjust" | "writedown" } | null>(null);
  // Empty = the CURRENT position, which is what this page has always shown.
  // A date switches it to the closing-stock statement as at that date — the
  // figure that ties to the Inventories line on the balance sheet. They are
  // genuinely different questions, so the subtitle says which one is on screen.
  const [asAt, setAsAt] = useState("");
  // INV-08. The physical count is ONE sheet, not a hundred adjustments. The
  // variance, its direction and whether a line may post are all the server's
  // answers — this page only opens the sheet and reloads the register after.
  const [countSessionId, setCountSessionId] = useState<string | null>(null);
  const [countError, setCountError] = useState("");
  // Opening a sheet is a server WRITE, so the button has to be disabled while
  // it is in flight. Migration 387 allows only one OPEN sheet per client per
  // date, so a double-click's second request would be refused at the
  // constraint rather than duplicating — but the CA would see a failure for a
  // click that worked.
  const [openingCount, setOpeningCount] = useState(false);
  const [nrvReviewOpen, setNrvReviewOpen] = useState(false);
  // apex-bank-assets-inventory-06. `load` fires again on every `asAt` change
  // with no request-sequencing at all, so switching the as-at date quickly —
  // click, click, click — let an earlier, SLOWER response land after a later,
  // faster one and overwrite it: whichever call happened to resolve LAST won,
  // regardless of which date it was actually answering. Bumped before every
  // fetch and captured locally, so a call whose sequence number has since been
  // superseded discards its own answer instead of applying it.
  const loadSeqRef = useRef(0);

  async function startCount() {
    if (!clientId || clientId === "_placeholder" || openingCount) return;
    setCountError("");
    setOpeningCount(true);
    try {
      // Reuse the OPEN sheet for this client if there is one. Migration 387
      // allows only one open sheet per client per date, and a second attempt
      // should reopen the CA's work rather than fail at the constraint.
      const list = await api.inventory.countSessions({ client_id: clientId });
      const existing = list.success
        ? (list.data ?? []).find((r) => r.status === "open")
        : undefined;
      if (existing) { setCountSessionId(existing.id); return; }
      const res = await api.inventory.openCountSession({
        client_id: clientId, count_date: asAt || undefined });
      if (!res.success || !res.data?.id) throw new Error(res.error ?? "Couldn't open a count sheet.");
      setCountSessionId(res.data.id);
    } catch (e) {
      setCountError(e instanceof Error ? e.message : "Couldn't open a count sheet.");
    } finally {
      setOpeningCount(false);
    }
  }

  const load = useCallback(async () => {
    if (!clientId || clientId === "_placeholder") return;
    // This call's own number. `isCurrent()` reads it back against the ref at
    // the moment a result is about to be APPLIED — never at the moment it was
    // fetched — so a call superseded while its request was in flight discards
    // its own answer instead of writing it under whatever date is on screen
    // by the time it resolves.
    const seq = ++loadSeqRef.current;
    const isCurrent = () => seq === loadSeqRef.current;
    setLoading(true);
    try {
      if (asAt) {
        const res = (await api.inventory.stockSummary({ client_id: clientId, as_of: asAt })) as {
          success: boolean; data: StockPosition | null;
        };
        if (!res.success || !res.data) throw new Error("load failed");
        if (!isCurrent()) return;
        // The element type is taken FROM `StockPosition` rather than spelled
        // here: a hand-written shape is a second description of the payload,
        // and it went wrong on the first attempt — it named two fields and the
        // map reads eight.
        setItems(arrayOrEmpty<StockPosition["items"][number]>(
          objectOrNull<{ items?: unknown }>(res.data)?.items,
        ).map((r) => ({
          id: r.service_catalogue_id,
          name: r.name,
          description: null,
          hsn_sac: r.hsn_sac,
          unit: r.unit,
          // is_active deliberately absent — see the type.
          stock_qty_units: parseFloat(r.qty_units),
          avg_cost_paise: r.avg_cost_paise,
          stock_value_paise: r.value_paise,
          last_movement_date: r.last_movement_date,
          movements: r.movements,
        })));
        setLoadFailed(false);
        return;
      }
      // api.inventory.items() (routers/inventory.py::list_stock_items) reads
      // stock_qty_units/avg_cost_paise/stock_value_paise straight off each
      // item's current inventory_stock_ledger row — the authoritative
      // running totals every posting chains from — rather than this page
      // recomputing qty * avg_cost itself, which re-rounds an already-
      // rounded average cost and drifts a few paise per item from the
      // ledger's exact value.
      const res = (await api.inventory.items({ client_id: clientId })) as {
        success: boolean; data: StockItem[] | null;
      };
      if (!res.success || !res.data) throw new Error("load failed");
      if (!isCurrent()) return;
      setItems(arrayOrEmpty(res.data));
      setLoadFailed(false);
    } catch {
      if (!isCurrent()) return;
      setItems([]);
      setLoadFailed(true);
    } finally {
      if (isCurrent()) setLoading(false);
      if (isCurrent()) setLoadedOnce(true);
    }
  }, [clientId, asAt]);

  useEffect(() => { load(); }, [load]);

  // POST-A-588: the item whose ledger is open is kept in the address as ?item=<id>, so a stock item opened in a new tab, reloaded
  // or pasted opens its ledger. Read once the register has been read; an item the register does not hold is said.
  const missingItem = useCallback(() =>
    "The stock item this address names is not in this client's stock register, so its ledger is not open.", []);
  const itemAddressMiss = usePanelAddress("item", {
    ready: loadedOnce && !loading && !loadFailed, rows: items, openId: drillDown?.id ?? null, open: setDrillDown,
    missing: missingItem,
  });

  const registerRead = loadedOnce && !loading && !loadFailed;
  useEffect(() => {
    if (!askedMovement || !registerRead || openedMovement.current === askedMovement) return;
    let live = true;
    void (async () => {
      const res = await api.inventory.movement(askedMovement, { client_id: clientId })
        .catch(() => { /* said below: the movement could not be read, so no ledger is open */ return null; });
      if (!live) return;
      openedMovement.current = askedMovement;
      const item = res?.success && res.data ? items.find((i) => i.id === res.data!.service_catalogue_id) : undefined;
      if (!item) {
        setMovementMiss(res?.success ? missingItem() : "The stock movement this entry was posted for could not be read, so its item's ledger is not open.");
        return;
      }
      setMovementMiss("");
      setShownMovement({ id: res!.data!.id, day: res!.data!.movement_date });
      setDrillDown(item);
    })();
    return () => { live = false; };
  }, [askedMovement, registerRead, clientId, items, missingItem]);

  if (!clientId || clientId === "_placeholder") {
    return (
      <div className="px-4 sm:px-6 py-4">
        <TableSkeleton cols={7} rows={4} />
      </div>
    );
  }

  const allColumns: Column<StockItem>[] = [
    { key: "name", header: "Product", accessor: (i) => i.name, searchable: true, sortable: true, sticky: true, hideable: false,
      render: (i) => <span className="font-medium text-ps-ink">{i.name}</span> },
    // On a phone's card: the product and its stock value on the first line, on hand, unit and average cost on the second,
    // the HSN and the status behind Details (the owner's phone check, 11-12-2026 IST).
    { key: "hsn_sac", header: "HSN", accessor: (i) => i.hsn_sac ?? "", searchable: true, card: "more",
      render: (i) => <span className="font-mono text-ps-label">{i.hsn_sac ?? "—"}</span> },
    { key: "unit", header: "Unit", accessor: (i) => i.unit ?? "",
      render: (i) => <span className="text-ps-label">{i.unit ?? "—"}</span> },
    { key: "stock_qty_units", header: "On Hand", accessor: (i) => i.stock_qty_units ?? 0, sortable: true, align: "right",
      render: (i) => {
        const qty = i.stock_qty_units ?? 0;
        return (
          <span className={`inline-flex items-center gap-1 font-mono font-semibold ${qty < 0 ? "text-state-problem" : "text-ps-body"}`}>
            {isUntrackedOversold(i) && (
              <AlertTriangle size={12} className="text-state-attention shrink-0"
                aria-label="Cost not established — sold before a purchase or opening balance was recorded" />
            )}
            {fmtQty(qty)}
          </span>
        );
      } },
    { key: "avg_cost_paise", header: "Avg Cost", accessor: (i) => i.avg_cost_paise ?? 0, sortable: true, align: "right",
      exportValue: (i) => (i.avg_cost_paise ?? 0) / 100,
      render: (i) => <span className="font-mono text-ps-label">{formatServicePrice(i.avg_cost_paise) || "—"}</span> },
    { key: "stock_value_paise", header: "Stock Value", accessor: (i) => i.stock_value_paise ?? 0, sortable: true, align: "right", card: "lead",
      exportValue: (i) => (i.stock_value_paise ?? 0) / 100,
      render: (i) => isUntrackedOversold(i) ? (
        <span className="text-3xs px-1.5 py-0.5 rounded-full font-medium bg-state-attention-surface text-state-attention"
          title="Cost not established — this item sold before it ever had a purchase or opening balance recorded. Enter one to start valuing its stock.">
          Cost unknown
        </span>
      ) : (
        <span className="font-mono font-semibold text-ps-ink">{formatServicePrice(i.stock_value_paise) || "₹0.00"}</span>
      ) },
    { key: "is_active", header: "Status", accessor: (i) => (i.is_active ? "active" : "archived"), card: "more",
      render: (i) => (
        <span className={`text-3xs px-1.5 py-0.5 rounded-full font-medium ${i.is_active ? "bg-state-ready-surface text-state-ready" : "bg-ps-muted text-ps-label"}`}>
          {i.is_active ? "Active" : "Archived"}
        </span>
      ) },
    // stopPropagation on both: the row itself opens the drill-down, and a click
    // that opened a modal AND a panel behind it is a click that did two things.
    { key: "actions", header: "", accessor: () => "", hideable: false, align: "right",
      render: (i) => (
        mayWriteBooks && <span className="flex items-center justify-end gap-2 whitespace-nowrap">
          <button
            onClick={(e) => { e.stopPropagation(); setRowAction({ item: i, kind: "adjust" }); }}
            className="text-2xs text-link hover:underline">Adjust</button>
          <button
            onClick={(e) => { e.stopPropagation(); setRowAction({ item: i, kind: "writedown" }); }}
            className="text-2xs text-link hover:underline">Write down</button>
        </span>
      ) },
  ];

  // INV-04. public.stock_position_as_at (migration 363) has returned
  // MAX(movement_date) and a movement count per item since it was written, and
  // this screen dropped both on the floor — so "which stock has not moved" was
  // computed, shipped across the wire and thrown away every time a CA opened
  // the dated register. Days idle is derived from the register's OWN as-at
  // date, not from today: a register as at 31 March that measured idleness
  // against September would describe a different year.
  const asAtColumns: Column<StockItem>[] = [
    { key: "last_movement_date", header: "Last Moved", accessor: (i) => i.last_movement_date ?? "", sortable: true,
      render: (i) => <span className="text-ps-label">{formatDate(i.last_movement_date)}</span> },
    { key: "days_idle", header: "Days Idle", accessor: (i) => daysIdle(i.last_movement_date, asAt) ?? -1,
      sortable: true, align: "right",
      exportValue: (i) => daysIdle(i.last_movement_date, asAt) ?? "",
      render: (i) => {
        const d = daysIdle(i.last_movement_date, asAt);
        if (d === null) {
          return (
            <span className="text-3xs text-ps-hint"
                  title="No movement on or before this date — the item has never received or issued stock in this book.">
              never moved
            </span>
          );
        }
        // 90 days is a prompt to look, not a rule. Nothing in the Act or in
        // Schedule III fixes a slow-moving threshold; AS 2 requires stock at
        // the lower of cost and net realisable value on the CA's own
        // judgement, so this colours a row and decides nothing.
        return <span className={`font-mono ${d >= 90 ? "text-state-attention font-semibold" : "text-ps-label"}`}>{d}</span>;
      } },
  ];

  // The as-at register has no Status to show — the item's archived flag is a
  // fact about today, not about the date asked for. It gains the two idleness
  // columns in exchange, which only the dated query can answer.
  // The as-at register also drops the row ACTIONS, and for a sharper reason
  // than Status: both modals read `item.stock_qty_units` and
  // `item.avg_cost_paise` and present them to the CA as what is on hand NOW
  // ("Currently N on hand", "Current average cost is ₹X/unit"). In as-at mode
  // those are the figures as at the chosen date, so the modal would state a
  // historical position as the current one and take an adjustment against it.
  const columns = asAt
    ? [...allColumns.filter((c) => c.key !== "is_active" && c.key !== "actions"), ...asAtColumns]
    : allColumns;

  const totalValue = items.reduce((s, i) => s + (i.stock_value_paise ?? 0), 0);

  // The as-at date is the register's, and the sections that read it with the register (where the stock is, what to buy and
  // how old it is) follow it, so the four agree. Recipes and production runs are not about a day.
  const datedSection = section === "register" || section === "locations" || section === "reorder" || section === "ageing";

  return (
    <div className="flex min-h-full flex-col lg:flex-row">
      <GroupedIndex title="Inventory" allLabel="All of Inventory" chooseLabel="Choose a section"
        groups={inventoryIndex(clientId)} activeId={section} />
      <div className="min-w-0 flex-1">
      <div className="px-4 sm:px-6 pt-5 pb-3 flex items-center justify-between max-md:flex-wrap max-md:gap-2">
        <div>
          <p className="text-sm font-semibold text-ps-ink">Inventory</p>
          <p className="text-xs text-ps-hint mt-0.5">
            {loadFailed
              ? "Couldn't load the stock register"
              : `${items.length} stock-tracked product${items.length !== 1 ? "s" : ""} · ${asAt ? `Closing value as at ${formatDate(asAt)}` : "Total value"} ${formatServicePrice(totalValue) || "₹0.00"}`}
          </p>
        </div>
        {/* On a phone: the date and Reload on one line, Physical count and NRV review side by side on the next (the owner's
            phone check, 11-12-2026 IST: four controls stacked one under another). A laptop keeps one row. */}
        {datedSection && <div className="flex items-end gap-3 max-md:flex-wrap max-sm:w-full max-sm:gap-2">
          <div className="max-sm:order-1 max-sm:min-w-0 max-sm:flex-1 max-sm:basis-[60%]">
            <label htmlFor="stock-as-at" className="block text-3xs font-medium text-ps-hint mb-1">
              As at
            </label>
            <DateInput id="stock-as-at" value={asAt} onChange={(v) => setAsAt(v)}
              size="sm" className="w-auto" />
          </div>
          {asAt ? (
            <button onClick={() => setAsAt("")} className="text-xs text-link hover:underline pb-2 max-sm:order-2">
              Show today
            </button>
          ) : null}
          {section === "register" && mayWriteBooks && <Button variant="plain" size="none" onClick={startCount} disabled={openingCount}
                  className="px-3 py-[7px] text-xs border border-brand-light text-brand hover:bg-brand-surface rounded-lg whitespace-nowrap disabled:opacity-50 max-sm:order-3 max-sm:flex-1">
            {openingCount ? "Opening…" : "Physical count"}
          </Button>}
          {/* The review measures each item on the stock held now, so it is offered only on the current register, as the row actions are. */}
          {/* POST-A-111: the review's Post is `rbac("accounting", "write")`, the pair `mayWriteBooks` asks. */}
          {section === "register" && !asAt && mayWriteBooks && (
            <Button variant="plain" size="none" onClick={() => setNrvReviewOpen(true)}
                    className="px-3 py-[7px] text-xs border border-ps-border text-ps-body rounded-lg hover:bg-ps-bg whitespace-nowrap max-sm:order-4 max-sm:flex-1">
              <TrendingDown size={12} className="inline mr-1" />NRV review
            </Button>
          )}
          <button onClick={load} aria-label="Reload" title="Reload" className="p-1.5 mb-0.5 rounded border border-ps-border hover:bg-ps-bg text-ps-label max-sm:order-2">
            <RefreshCw size={13} className={loading ? "animate-spin" : ""} />
          </button>
        </div>}
      </div>

      <div className="px-4 sm:px-6 pb-6">
        {section === "register" && (<>
        {/* INV-02 — AS-2 par. 16's cost formula. Above the register because
            it is what every value in it was computed on, and a CA reading a
            closing stock figure needs to know which formula produced it. */}
        <div className="mb-4">
          <CostFormulaPanel clientId={clientId} />
        </div>

        {/* POST-A-092 — documents issued with their stock effect incomplete. Above the register for the same reason as the formula:
            a closing stock figure read while a sale or a purchase is missing from it is a wrong figure. Silent when there are none. */}
        <UnrecordedStockPanel clientId={clientId} />

        {/* apex-bank-assets-inventory-11. The comments on the three panels
            below all say the register is what answers "what do I hold" and
            that they sit BELOW it — but the register itself used to be the
            LAST thing on the page, after all three. Moved here, immediately
            after the cost formula and before Locations and Batches, so the
            DOM order finally matches what those comments already assert. */}
        {itemAddressMiss && <Callout tone="attention">{itemAddressMiss}</Callout>}
        {movementMiss && <Callout tone="attention">{movementMiss}</Callout>}
        <DataTable
          data={items}
          columns={columns}
          getRowId={(i) => i.id}
          loading={loading}
          error={loadFailed ? "Couldn't load the stock register — the request failed or timed out." : null}
          onRetry={load}
          onRefresh={load}
          searchPlaceholder="Search by product name or HSN…"
          initialSort={{ key: "name", dir: "asc" }}
          exportFilename="inventory-stock-register"
          persistKey="inventory.items"
          emptyTitle="No stock-tracked products yet"
          emptyDescription="Mark a Product/Service as a Product (not Service) and give it an opening quantity to start tracking stock."
          onRowClick={(item) => setDrillDown(item)}
          // POST-A-588: a row carries its item's address, so a middle-click or a Ctrl-click opens its ledger in a new tab.
          rowHref={(item) => stockItemHref(clientId, item.id)}
        />
        </>)}

        {/* INV-03a — where the stock is and which lot it came from. Below the
            register rather than above it: the register is still the answer to
            "what do I hold", and this answers "where, and how long has it
            got". The as-at date is the register's own, so the two agree.
            `items` is this page's own already-fetched register — passed down
            rather than re-fetched, since apex-bank-assets-inventory-07 found
            this component independently calling api.inventory.items() again
            on every load, the same request this page had just made. */}
        {section === "locations" && (
        <div className="mb-4">
          <LocationsAndBatches clientId={clientId} asOf={asAt || todayIstISO()} items={items} />
        </div>
        )}

        {/* INV-04 — how long the units ON HAND have been held. Beside
            Locations and Batches rather than in the register's own columns,
            because it is six bands per item and the register is already wide;
            and BELOW it for the same reason that one sits below the register —
            "what do I hold" first, "how old is it" second. The as-at date is
            the register's own, so the three agree. */}
        {section === "ageing" && (
        <div className="mb-4">
          <StockAgeingPanel clientId={clientId} asOf={asAt || todayIstISO()} />
        </div>
        )}

        {/* INV-03 — what to buy. Beneath the ageing because the order of the
            three questions is "what do I hold", "how old is it", "what is
            short": the first two describe the register and this one is the
            only one that asks for an action. Renders nothing when the client
            keeps no goods. */}
        {section === "reorder" && (
        <div className="mb-4">
          <ReorderPanel clientId={clientId} asOf={asAt || todayIstISO()} />
        </div>
        )}

        {/* POST-B-217 — what each finished good is made of. Last, because it describes how goods are made rather than what is held,
            and it moves no stock: a recipe values nothing and posts nothing. The goods offered are this page's own register. */}
        {section === "recipes" && (
        <div className="mb-4">
          <BillsOfMaterialsPanel clientId={clientId} goods={items} />
        </div>
        )}
        {/* POST-B-217 — the runs that use those recipes: components out, finished goods in. A posted run reloads the register. */}
        {section === "production" && (
        <div className="mb-4">
          <ProductionRunsPanel clientId={clientId} goods={items} onPosted={load} openRunId={productionDoc} />
        </div>
        )}
      </div>
      </div>

      {countError && <Callout tone="problem">{countError}</Callout>}

      {countSessionId && (
        <StockCountSheetPanel
          clientId={clientId}
          sessionId={countSessionId}
          // The button is disabled while the sheet is being opened and so loses the focus; the dialog hands it back to the control the person
          // pressed (lib/ui/focusTrap, POST-A-568), so nothing here has to.
          onClose={() => setCountSessionId(null)}
          onPosted={load}
        />
      )}

      {nrvReviewOpen && (
        <NrvReviewPanel clientId={clientId} onClose={() => setNrvReviewOpen(false)} onPosted={load} />
      )}

      {drillDown && (
        <StockLedgerDrillDown clientId={clientId} item={drillDown} shown={shownMovement}
          onClose={() => { setDrillDown(null); setShownMovement(null); }} onAdjusted={load} />
      )}

      {rowAction?.kind === "adjust" && (
        <AdjustStockModal
          clientId={clientId}
          item={rowAction.item}
          onClose={() => setRowAction(null)}
          onSaved={() => { setRowAction(null); load(); }}
        />
      )}
      {rowAction?.kind === "writedown" && (
        <NrvWritedownModal
          clientId={clientId}
          item={rowAction.item}
          onClose={() => setRowAction(null)}
          onSaved={() => { setRowAction(null); load(); }}
        />
      )}
    </div>
  );
}

function StockLedgerDrillDown({
  clientId, item, shown, onClose, onAdjusted,
}: {
  clientId: string;
  item: StockItem;
  /** The movement a journal row sent the person to: the ledger opens on its year and rings it. */
  shown: { id: string; day: string } | null;
  onClose: () => void;
  onAdjusted: () => void;
}) {
  // Adjusting stock, writing it down to its realisable value and opening a physical count ask `accounting` `write`, a
  // Manager's or a Partner's; they were drawn to an Executive, whose `accounting` is read only, and came back refused (POST-A-455).
  const mayWriteBooks = usePermissions().can("accounting", "write");
  // The financial year here only SEEDS the from/to dates below, which the user
  // then edits freely — the date pair is the filter, and it is already on this
  // panel. So the seed is the year we are actually in, rather than one carried
  // over from a selector in the client header that this panel had no way to
  // show or change. One opened on a movement is seeded with the movement's year.
  const financialYear = shown ? financialYearOfMonth(shown.day.slice(0, 7)) : getCurrentFinancialYear();
  const fyRange = fyDateRange(financialYear);
  const [startDate, setStartDate] = useState(fyRange.start);
  const [endDate, setEndDate] = useState(fyRange.end);
  const [lines, setLines] = useState<StockLedgerLine[]>([]);
  // The position the Balance column runs forward FROM, and the one it arrives
  // at. Both come from the server's one rule (migration 363) rather than being
  // re-derived here — a browser copy of a balance is how the column stopped
  // footing in the first place.
  const [opening, setOpening] = useState<LedgerEdge | null>(null);
  const [closing, setClosing] = useState<LedgerEdge | null>(null);
  const [loading, setLoading] = useState(false);
  // Distinguishes "ledger fetch failed" from "no movements in this range" (M17):
  // success===false is a backend error path; an empty range still returns
  // success=true with an empty lines array.
  const [loadFailed, setLoadFailed] = useState(false);
  const [adjustOpen, setAdjustOpen] = useState(false);
  const [writedownOpen, setWritedownOpen] = useState(false);
  // A window whose To day is before its From day holds no days at all. It was read anyway, and the empty answer said the item had held its opening position throughout, for a range that
  // cannot exist; it is not read, and the panel says why. A blank or unreadable box is no bound (the box says so itself), so only two days in the wrong order are refused.
  const windowReversed = !!startDate && !!endDate && endDate < startDate;
  // Each read has its own number, and an answer is applied only while its number is still the latest, so a slower answer to an EARLIER window cannot land over the window on the boxes
  // (the register above has the same guard for its as-at day).
  const loadSeqRef = useRef(0);

  const load = useCallback(async () => {
    const seq = ++loadSeqRef.current;
    const isCurrent = () => seq === loadSeqRef.current;
    if (windowReversed) {
      setLines([]); setOpening(null); setClosing(null); setLoadFailed(false); setLoading(false);
      return;
    }
    setLoading(true);
    try {
      const res = (await api.inventory.ledger(item.id, { client_id: clientId, start_date: startDate, end_date: endDate })) as {
        success: boolean;
        data: { item: unknown; lines: StockLedgerLine[]; opening: LedgerEdge; closing: LedgerEdge } | null;
      };
      if (!isCurrent()) return;
      if (res.success && res.data) {
        setLines(arrayOrEmpty(objectOrNull<{ lines?: unknown }>(res.data)?.lines));
        setOpening(res.data.opening ?? null);
        setClosing(res.data.closing ?? null);
        setLoadFailed(false);
      } else {
        setLines([]);
        setOpening(null);
        setClosing(null);
        setLoadFailed(true);
      }
    } catch {
      if (!isCurrent()) return;
      setLines([]);
      setOpening(null);
      setClosing(null);
      setLoadFailed(true);
    } finally {
      if (isCurrent()) setLoading(false);
    }
  }, [clientId, item.id, startDate, endDate, windowReversed]);

  useEffect(() => { load(); }, [load]);
  const shownRow = useRef<HTMLTableRowElement | null>(null);
  useEffect(() => { shownRow.current?.scrollIntoView?.({ block: "center" }); }, [lines]);

  // The ledger is the shared dialog (POST-A-130), and the two dialogs it opens are shared dialogs drawn over it: the shared dialogs keep a
  // stack, so Escape and a click outside reach only the top one, and a dialog over a posting still in flight holds its own close. The key
  // listener the hand-built ledger kept for this (and the one its dialogs kept) is gone with the layers it worked round.
  return (
    <Modal title={item.name} note="Stock movement ledger" maxWidthClass="max-w-4xl" onClose={onClose}>
        {mayWriteBooks && (
          <div className="flex items-center justify-end gap-3">
            <button onClick={() => setAdjustOpen(true)}
              className="flex items-center gap-1.5 text-xs px-3 py-1.5 border border-ps-border rounded-lg hover:bg-ps-bg text-ps-label">
              <ClipboardEdit size={13} /> Adjust Stock
            </button>
            <button onClick={() => setWritedownOpen(true)}
              className="flex items-center gap-1.5 text-xs px-3 py-1.5 border border-ps-border rounded-lg hover:bg-ps-bg text-ps-label">
              <TrendingDown size={13} /> Write Down to NRV
            </button>
          </div>
        )}

        <div className="pb-3 border-b border-ps-border flex items-end gap-3 flex-wrap">
          <div>
            <label className="block text-3xs font-medium text-ps-hint mb-1">From</label>
            <DateInput aria-label="Stock ledger from" value={startDate} onChange={(v) => setStartDate(v)}
              size="sm" className="w-auto" />
          </div>
          <div>
            <label className="block text-3xs font-medium text-ps-hint mb-1">To</label>
            <DateInput aria-label="Stock ledger to" anchor={startDate || null} notBefore={startDate || null} value={endDate} onChange={(v) => setEndDate(v)}
              size="sm" className="w-auto" />
          </div>
          <button onClick={() => { setStartDate(fyRange.start); setEndDate(fyRange.end); }} className="text-xs text-link hover:underline pb-1.5">
            Reset to FY {financialYear}
          </button>
          {loading && <RefreshCw size={13} className="animate-spin text-ps-hint mb-1.5" />}
        </div>

        <div>
          {loading ? (
            <TableSkeleton cols={7} rows={4} />
          ) : windowReversed ? (
            <p role="alert" className="text-center py-10 text-sm text-state-problem">
              The To day is before the From day, so there is nothing to show. Put the two days in order.
            </p>
          ) : loadFailed ? (
            <div className="text-center py-10">
              <p className="text-sm text-state-problem font-medium mb-2">Couldn&apos;t load the stock ledger — the request failed or timed out.</p>
              <button onClick={load} className="text-xs px-3 py-1.5 border border-ps-border rounded-lg hover:bg-ps-bg text-ps-body">Retry</button>
            </div>
          ) : lines.length === 0 ? (
            <div className="text-center py-10 text-ps-hint text-sm">
              No stock movements for this item in the selected range.
              {/* Nothing MOVED is not the same as holding nothing. A range with
                  no movements still opened and closed on a position, and a CA
                  reconciling stock needs to see it rather than an empty box. */}
              {opening ? (
                <span className="block mt-2 text-ps-label">
                  Held {fmtQty(opening.qty_units)} throughout, valued at{" "}
                  {formatServicePrice(opening.value_paise) || "₹0.00"}.
                </span>
              ) : null}
            </div>
          ) : (
            <div className="ps-table-scroll">
              <table className="w-full text-xs">
                <thead>
                  <tr className="border-b border-ps-border text-ps-label bg-ps-bg">
                    <th className="px-3 py-2 text-left font-semibold">Date</th>
                    <th className="px-3 py-2 text-left font-semibold">Type</th>
                    <th className="px-3 py-2 text-left font-semibold">Reference</th>
                    <th className="px-3 py-2 text-right font-semibold">Qty Δ</th>
                    <th className="px-3 py-2 text-right font-semibold">Unit Cost</th>
                    <th className="px-3 py-2 text-right font-semibold">Balance Qty</th>
                    <th className="px-3 py-2 text-right font-semibold">Balance Value</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-ps-border">
                  {opening ? (
                    <tr className="bg-ps-bg">
                      <td className="px-3 py-2 text-ps-label whitespace-nowrap">{formatDate(opening.as_at)}</td>
                      <td className="px-3 py-2 text-ps-body font-medium" colSpan={2}>Opening Balance</td>
                      <td className="px-3 py-2" />
                      <td className="px-3 py-2" />
                      <td className="px-3 py-2 text-right font-mono font-semibold text-ps-body">{fmtQty(opening.qty_units)}</td>
                      <td className="px-3 py-2 text-right font-mono font-semibold text-ps-ink">{formatServicePrice(opening.value_paise) || "₹0.00"}</td>
                    </tr>
                  ) : null}
                  {lines.map((l) => {
                    const delta = parseFloat(l.quantity_delta);
                    return (
                      <tr key={l.id} ref={l.id === shown?.id ? shownRow : undefined}
                        className={l.id === shown?.id ? "bg-state-attention-surface ring-2 ring-inset ring-state-attention-border" : "hover:bg-ps-bg"}>
                        <td className="px-3 py-2 text-ps-label whitespace-nowrap">{formatDate(l.movement_date)}</td>
                        <td className="px-3 py-2 text-ps-body">{MOVEMENT_LABELS[l.movement_type] ?? l.movement_type}</td>
                        <td className="px-3 py-2 font-mono text-ps-hint">{l.reference_no ?? "—"}</td>
                        <td className={`px-3 py-2 text-right font-mono ${delta >= 0 ? "text-state-ready" : "text-state-problem"}`}>
                          {delta >= 0 ? "+" : ""}{fmtQty(delta)}
                        </td>
                        <td className="px-3 py-2 text-right font-mono text-ps-label">{formatServicePrice(l.unit_cost_paise) || "—"}</td>
                        {/* balance_*, NOT running_*: the stored running totals are
                            chained in insertion order, so beside a date-ordered
                            list they do not add up. See the interface above. */}
                        <td className="px-3 py-2 text-right font-mono font-semibold text-ps-body">{fmtQty(l.balance_qty_units)}</td>
                        <td className="px-3 py-2 text-right font-mono font-semibold text-ps-ink">{formatServicePrice(l.balance_value_paise) || "₹0.00"}</td>
                      </tr>
                    );
                  })}
                  {closing ? (
                    <tr className="bg-ps-bg border-t-2 border-ps-border">
                      <td className="px-3 py-2 text-ps-label whitespace-nowrap">{formatDate(closing.as_at)}</td>
                      <td className="px-3 py-2 text-ps-body font-medium" colSpan={2}>Closing Balance</td>
                      <td className="px-3 py-2" />
                      <td className="px-3 py-2" />
                      <td className="px-3 py-2 text-right font-mono font-semibold text-ps-body">{fmtQty(closing.qty_units)}</td>
                      <td className="px-3 py-2 text-right font-mono font-semibold text-ps-ink">{formatServicePrice(closing.value_paise) || "₹0.00"}</td>
                    </tr>
                  ) : null}
                </tbody>
              </table>
            </div>
          )}
        </div>

      {adjustOpen && (
        <AdjustStockModal
          clientId={clientId}
          item={item}
          onClose={() => setAdjustOpen(false)}
          onSaved={() => { setAdjustOpen(false); load(); onAdjusted(); }}
        />
      )}

      {writedownOpen && (
        <NrvWritedownModal
          clientId={clientId}
          item={item}
          onClose={() => setWritedownOpen(false)}
          onSaved={() => { setWritedownOpen(false); load(); onAdjusted(); }}
        />
      )}
    </Modal>
  );
}

function AdjustStockModal({
  clientId, item, onClose, onSaved,
}: {
  clientId: string;
  item: StockItem;
  onClose: () => void;
  onSaved: () => void;
}) {
  const today = todayIstISO();
  const [direction, setDirection] = useState<"" | "increase" | "decrease">("");   // a write-off and a surplus are opposite entries: asked (POST-A-998)
  const [quantity, setQuantity] = useState("");
  const [reason, setReason] = useState("");
  const [reverseItc, setReverseItc] = useState(false);   // follows the reason chosen
  const [adjustmentDate, setAdjustmentDate] = useState(today);
  const [referenceNo, setReferenceNo] = useState("");
  const [notes, setNotes] = useState("");
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  // Text that is not a date reads as blank to the form (frontend_ux-19).
  const dates = useDateProblems();
  // Which bills the lost goods came on (POST-B-223): the server proposes, a person may change it.
  const [choice, setChoice] = useState<WriteOffChoice>(NOTHING_CHOSEN);
  const givesBack = direction === "decrease" && reverseItc;
  const lost = parseQuantity(quantity);

  const reasonOptions = direction === "" ? [] : ADJUSTMENT_REASONS.filter((r) => r.direction === "both" || r.direction === direction);

  function onDirectionChange(next: "" | "increase" | "decrease") {
    setDirection(next);
    const stillValid = ADJUSTMENT_REASONS.find((r) => r.value === reason && (r.direction === "both" || r.direction === next));
    setReason(stillValid?.value ?? "");
    setReverseItc(next === "decrease" && (stillValid?.suggestReverseItc ?? false));
  }

  function onReasonChange(value: string) {
    setReason(value);
    const opt = ADJUSTMENT_REASONS.find((r) => r.value === value);
    setReverseItc(direction === "decrease" && (opt?.suggestReverseItc ?? false));
  }

  async function submit() {
    if (dates.first) { dates.refuseWith(setError); return; }
    if (direction === "") { setError("Say whether the stock went down or up."); return; }
    const qty = parseFloat(quantity);
    if (!(qty > 0)) { setError("Enter a quantity greater than 0."); return; }
    if (!reason) { setError("Choose the reason: it decides the entry, and whether the credit on the goods is given back."); return; }
    if (givesBack && choice.unreadable) { setError(choice.unreadable); return; }
    setSaving(true);
    setError(null);
    try {
      const result = (await api.inventory.adjust(item.id, {
        client_id: clientId,
        adjustment_date: adjustmentDate,
        quantity: qty,
        direction,
        reason,
        reverse_itc: givesBack,
        ...(givesBack ? { bills: choice.bills ?? undefined, itc_reversal_is_interstate: choice.interstate ?? undefined } : {}),
        reference_no: referenceNo.trim() || undefined,
        notes: notes.trim() || undefined,
      })) as { success: boolean; error: string | null };
      if (!result.success) throw new Error(result.error ?? "Failed to record the adjustment");
      onSaved();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Failed to record the adjustment");
    } finally {
      setSaving(false);
    }
  }

  return (
    // A shared dialog over the ledger's shared dialog: it is the top of the stack, so Escape and a click outside are its own, and its close
    // is held while its posting is out.
    <Modal title={`Adjust Stock — ${item.name}`} maxWidthClass="max-w-md" onClose={() => { if (!saving) onClose(); }}>
        <div className="space-y-3">
          <p className="text-2xs text-ps-hint">
            Currently {fmtQty(item.stock_qty_units)} on hand. This posts a journal entry immediately — review the details before saving.
          </p>

          <div className="grid grid-cols-2 gap-3 max-sm:grid-cols-1">
            <div>
              <label className="block text-xs font-medium text-ps-label mb-1">Direction</label>
              <Select aria-label="Direction" value={direction} onChange={(e) => onDirectionChange(e.target.value as "" | "increase" | "decrease")}
                size="sm">
                <option value="">Choose</option>
                <option value="decrease">Decrease (loss / write-off)</option>
                <option value="increase">Increase (surplus found)</option>
              </Select>
            </div>
            <div>
              <label className="block text-xs font-medium text-ps-label mb-1">Quantity *</label>
              <Input aria-label="Quantity" type="number" min="0.001" step="0.001" value={quantity} onChange={(e) => setQuantity(e.target.value)}
                placeholder="0" size="sm" />
            </div>
          </div>

          <div>
            <label className="block text-xs font-medium text-ps-label mb-1">Reason</label>
            <Select aria-label="Reason" value={reason} onChange={(e) => onReasonChange(e.target.value)}
              size="sm">
              <option value="">{direction === "" ? "Choose the direction first" : "Choose"}</option>
              {reasonOptions.map((r) => <option key={r.value} value={r.value}>{r.label}</option>)}
            </Select>
          </div>

          {direction === "decrease" && (
            <label className="flex items-start gap-2 text-xs text-ps-label bg-state-attention-surface border border-state-attention-border rounded-lg p-2.5 cursor-pointer">
              <input type="checkbox" checked={reverseItc} onChange={(e) => setReverseItc(e.target.checked)} className="mt-0.5 rounded" />
              <span>
                Reverse input tax credit (CGST Act §17(5)(h)): goods lost, stolen, destroyed, written off, or given away as gifts or samples.
              </span>
            </label>
          )}
          {givesBack && lost !== null && lost > 0 && <WriteOffCredit clientId={clientId} itemId={item.id} quantity={lost} choice={choice} onChoice={setChoice} />}

          <div className="grid grid-cols-2 gap-3 max-sm:grid-cols-1">
            <div>
              <label htmlFor="stock-adjust-date" className="block text-xs font-medium text-ps-label mb-1">Date *</label>
              <DateInput id="stock-adjust-date" value={adjustmentDate} onChange={setAdjustmentDate} onStateChange={dates.watch("adjustmentDate", "Date")}
                size="sm" />
            </div>
            <div>
              <label className="block text-xs font-medium text-ps-label mb-1">Reference</label>
              <Input aria-label="Reference" value={referenceNo} onChange={(e) => setReferenceNo(e.target.value)} placeholder="e.g. count sheet #"
                size="sm" />
            </div>
          </div>

          <div>
            <label className="block text-xs font-medium text-ps-label mb-1">Notes</label>
            <Textarea aria-label="Notes" value={notes} onChange={(e) => setNotes(e.target.value)} rows={2}
              placeholder="Details for the audit trail" size="sm" />
          </div>

          {error && <Callout tone="problem">{error}</Callout>}

          <div className="flex justify-end gap-2 pt-1">
            <button onClick={onClose} disabled={saving} className="text-xs px-3 py-1.5 border border-ps-border rounded-lg hover:bg-ps-bg disabled:opacity-50">Cancel</button>
            <Button variant="plain" size="none" spinner={false} onClick={submit} disabled={saving}
              className="text-xs px-3.5 py-1.5 bg-gold text-brand-dark rounded-lg hover:bg-gold-hover disabled:opacity-50 inline-flex items-center gap-1.5">
              {saving && <Loader2 size={12} className="animate-spin" />} Save Adjustment
            </Button>
          </div>
        </div>
    </Modal>
  );
}

function NrvWritedownModal({
  clientId, item, onClose, onSaved,
}: {
  clientId: string;
  item: StockItem;
  onClose: () => void;
  onSaved: () => void;
}) {
  const today = todayIstISO();
  const [nrvPerUnit, setNrvPerUnit] = useState("");
  const [writedownDate, setWritedownDate] = useState(today);
  const [referenceNo, setReferenceNo] = useState("");
  const [notes, setNotes] = useState("");
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  // Text that is not a date reads as blank to the form (frontend_ux-19).
  const dates = useDateProblems();

  // Through the one parser, and the comparison stays in paise. What was here
  // read the NRV with parseFloat and compared it against a cost divided back
  // to rupees — so "1,250" was ₹1, and the preview, the "no write-down needed"
  // notice and the posted figure all agreed on the wrong number.
  const nrvPaise = nrvPerUnit.trim() === "" ? null : paiseFromRupeeInput(nrvPerUnit.replace(/[\s₹]/g, ""));
  const qty = item.stock_qty_units ?? 0;

  // The amount this will write down is the SERVER'S, from the function that posts it (POST-A-134). This used to be
  // `Math.round((average cost - NRV) x quantity)` in binary floating point, from the rounded average cost, while the
  // server compares the exact carrying value with round-half-up(quantity x NRV): the notice could say nothing would
  // post where something did, or name an amount away from the posted one. Nothing here is computed. While the answer
  // is awaited, or if it fails, no figure is shown, and a failure does not stop the save (the server works the amount
  // out again when it posts).
  const [preview, setPreview] = useState<{
    status: "idle" | "loading" | "ready" | "failed";
    data: NrvWritedownPreview | null;
  }>({ status: "idle", data: null });
  useEffect(() => {
    if (nrvPaise === null || nrvPaise < 0) {
      setPreview({ status: "idle", data: null });
      return;
    }
    let current = true;
    setPreview({ status: "loading", data: null });
    const timer = setTimeout(async () => {
      try {
        const res = await api.inventory.writedownPreview(item.id, { client_id: clientId, nrv_per_unit_paise: nrvPaise });
        if (!current) return;
        setPreview(res.success && res.data ? { status: "ready", data: res.data } : { status: "failed", data: null });
      } catch {
        if (current) setPreview({ status: "failed", data: null });
      }
    }, 300);
    return () => { current = false; clearTimeout(timer); };
  }, [nrvPaise, item.id, clientId]);

  async function submit() {
    if (dates.first) { dates.refuseWith(setError); return; }
    if (nrvPaise === null || nrvPaise < 0) { setError("Enter a valid net realisable value per unit."); return; }
    setSaving(true);
    setError(null);
    try {
      const result = (await api.inventory.writedown(item.id, {
        client_id: clientId,
        writedown_date: writedownDate,
        nrv_per_unit_paise: nrvPaise,
        reference_no: referenceNo.trim() || undefined,
        notes: notes.trim() || undefined,
      })) as { success: boolean; data: unknown; error: string | null };
      if (!result.success) throw new Error(result.error ?? "Failed to record the write-down");
      onSaved();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Failed to record the write-down");
    } finally {
      setSaving(false);
    }
  }

  return (
    // A shared dialog over the ledger's shared dialog: it is the top of the stack, so Escape and a click outside are its own, and its close
    // is held while its posting is out.
    <Modal title={`Write Down to NRV — ${item.name}`} maxWidthClass="max-w-md" onClose={() => { if (!saving) onClose(); }}>
        <div className="space-y-3">
          <p className="text-2xs text-ps-hint">
            AS-2 / Ind AS 2 / ICDS-II: inventory must be carried at the lower of cost or net realisable value. Quantity
            never changes — only the recorded value. Current average cost is {formatServicePrice(item.avg_cost_paise) || "₹0.00"}/unit
            on {fmtQty(qty)} units on hand.
          </p>

          <div className="grid grid-cols-2 gap-3 max-sm:grid-cols-1">
            <div>
              <label className="block text-xs font-medium text-ps-label mb-1">Net realisable value / unit (₹) *</label>
              <Input aria-label="Net realisable value / unit (₹)" type="text" inputMode="decimal" value={nrvPerUnit} onChange={(e) => setNrvPerUnit(e.target.value)}
                placeholder="0.00" size="sm" />
            </div>
            <div>
              <label htmlFor="writedown-date" className="block text-xs font-medium text-ps-label mb-1">Date *</label>
              <DateInput id="writedown-date" value={writedownDate} onChange={setWritedownDate} onStateChange={dates.watch("writedownDate", "Date")}
                size="sm" />
            </div>
          </div>

          {nrvPerUnit.trim() !== "" && nrvPaise === null ? (
            <p className="text-xs text-state-problem bg-state-problem-surface border border-state-problem-border rounded-lg p-2.5">
              That isn&apos;t an amount — enter rupees per unit, like 120 or 120.50.
            </p>
          ) : preview.status === "loading" ? (
            <p className="text-xs text-ps-label bg-ps-bg border border-ps-border rounded-lg p-2.5">
              Working out the write-down…
            </p>
          ) : preview.status === "failed" ? (
            <p className="text-xs text-ps-label bg-ps-bg border border-ps-border rounded-lg p-2.5">
              The write-down could not be previewed just now. You can still save: the amount is worked out when it posts.
            </p>
          ) : preview.status === "ready" && preview.data ? (
            preview.data.needed ? (
              <p className="text-xs text-state-attention bg-state-attention-surface border border-state-attention-border rounded-lg p-2.5">
                This writes down inventory value by {formatServicePrice(preview.data.write_down_paise)}, from{" "}
                {formatServicePrice(preview.data.carrying_value_paise)} to {formatServicePrice(preview.data.new_value_paise) || "₹0.00"}.
              </p>
            ) : !preview.data.has_stock ? (
              <p className="text-xs text-ps-label bg-ps-bg border border-ps-border rounded-lg p-2.5">
                This item has no stock on hand — nothing to write down; nothing will be posted.
              </p>
            ) : (
              <p className="text-xs text-ps-label bg-ps-bg border border-ps-border rounded-lg p-2.5">
                NRV × the quantity on hand is not below the carrying value ({formatServicePrice(preview.data.carrying_value_paise)})
                — no write-down needed; nothing will be posted.
              </p>
            )
          ) : null}

          <div>
            <label className="block text-xs font-medium text-ps-label mb-1">Reference</label>
            <Input aria-label="Reference" value={referenceNo} onChange={(e) => setReferenceNo(e.target.value)} placeholder="e.g. valuation note #"
              size="sm" />
          </div>

          <div>
            <label className="block text-xs font-medium text-ps-label mb-1">Notes</label>
            <Textarea aria-label="Notes" value={notes} onChange={(e) => setNotes(e.target.value)} rows={2}
              placeholder="Basis for the NRV estimate" size="sm" />
          </div>

          {error && <Callout tone="problem">{error}</Callout>}

          <div className="flex justify-end gap-2 pt-1">
            <button onClick={onClose} disabled={saving} className="text-xs px-3 py-1.5 border border-ps-border rounded-lg hover:bg-ps-bg disabled:opacity-50">Cancel</button>
            <Button variant="plain" size="none" spinner={false} onClick={submit} disabled={saving}
              className="text-xs px-3.5 py-1.5 bg-gold text-brand-dark rounded-lg hover:bg-gold-hover disabled:opacity-50 inline-flex items-center gap-1.5">
              {saving && <Loader2 size={12} className="animate-spin" />} Save Write-down
            </Button>
          </div>
        </div>
    </Modal>
  );
}

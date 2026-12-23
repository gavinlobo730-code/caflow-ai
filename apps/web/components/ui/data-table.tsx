"use client";
import * as React from "react";
import Link from "next/link";
import { paiseFromRupeeInput, rupeeInputFromPaise } from "@/lib/money/rupeeInput";
import {
  ArrowDown,
  ArrowUp,
  ChevronDown,
  ChevronsUpDown,
  Columns3,
  Download,
  Loader2,
  RefreshCw,
  Search,
  X,
} from "lucide-react";
import { cn } from "@/lib/utils";
import { AsyncBoundary, EmptyState } from "@/components/ui/states";
import { TableSkeleton } from "@/components/ui/skeleton";
import { SavedFilters } from "@/components/ui/saved-filters";
import { useDataTable } from "@/lib/table/useDataTable";
import { storageKey } from "@/lib/table/useTablePreferences";
import { emptyKind, FILTERED_EMPTY } from "@/lib/table/emptyKind";
import { confirmDialog } from "@/components/ui/confirm-dialog";
import { DateInput } from "@/components/ui/date-input";
import { toCsv } from "@/lib/table/process";
import { cardRoles, cardTitleKey } from "@/lib/table/cardTitle";
import { isFromInteractiveControl, rowKeyAction, stepIndex } from "@/lib/table/rowKeyboard";
import type { BulkAction, Column, FilterDef, SortState } from "@/lib/table/types";
// The CSV writer MOVED to `lib/export/csv.ts`, which is now the one place a
// CSV is written — the BOM, the escaping and the anchor. Re-exported under
// the old name below because eleven screens import it from here, and a
// rename is a change to eleven files that says nothing about what was wrong.
import { downloadCsv } from "@/lib/export/csv";

// 1000 matches lib/supabase/selectAll's own page size — the largest page a
// caller can pick still corresponds to exactly one fetched page of data, so
// picking it never requires more data than what's already loaded client-side.
const PAGE_SIZES = [25, 50, 100, 250, 1000];

/**
 * The drag handle on a header's right edge.
 *
 * WHY IT MEASURES THE <th> RATHER THAN TRACKING A NUMBER
 *   A column with no saved width has no number to add a delta to — its width
 *   comes from the column definition or from the browser's own table layout.
 *   Reading the real rendered width on mousedown means the first drag starts
 *   from where the column actually IS, instead of jumping to a guess.
 *
 * Double-click gives the column its default back, which is the way out of a
 * layout someone has dragged into a mess.
 *
 * Pointer events (not mouse) so it works on a trackpad and a touch screen, and
 * capture so a fast drag that leaves the handle keeps resizing.
 */
function ColumnResizer({
  columnKey, onResize, onReset,
}: {
  columnKey: string;
  onResize: (key: string, px: number) => void;
  onReset: (key: string) => void;
}) {
  const start = React.useRef<{ x: number; w: number } | null>(null);

  const onPointerDown = (e: React.PointerEvent<HTMLSpanElement>) => {
    // The header is often a sort control; a drag must never also sort it.
    e.preventDefault();
    e.stopPropagation();
    const th = e.currentTarget.closest("th");
    if (!th) return;
    start.current = { x: e.clientX, w: th.getBoundingClientRect().width };
    e.currentTarget.setPointerCapture(e.pointerId);
  };

  const onPointerMove = (e: React.PointerEvent<HTMLSpanElement>) => {
    if (!start.current) return;
    onResize(columnKey, start.current.w + (e.clientX - start.current.x));
  };

  const end = (e: React.PointerEvent<HTMLSpanElement>) => {
    if (!start.current) return;
    start.current = null;
    try { e.currentTarget.releasePointerCapture(e.pointerId); } catch { /* already released */ }
  };

  return (
    <span
      role="separator"
      aria-orientation="vertical"
      aria-label={`Resize the ${columnKey} column`}
      title="Drag to resize · double-click to reset"
      onPointerDown={onPointerDown}
      onPointerMove={onPointerMove}
      onPointerUp={end}
      onPointerCancel={end}
      onDoubleClick={(e) => { e.stopPropagation(); onReset(columnKey); }}
      onClick={(e) => e.stopPropagation()}
      className="absolute top-0 right-0 h-full w-1.5 cursor-col-resize select-none
                 hover:bg-brand-light active:bg-brand touch-none max-sm:hidden"
    />
  );
}

export interface DataTableProps<T> {
  data: T[];
  columns: Column<T>[];
  getRowId: (row: T) => string;
  filters?: FilterDef<T>[];
  loading?: boolean;
  error?: string | null;
  onRetry?: () => void;
  onRefresh?: () => void;
  searchPlaceholder?: string;
  initialSort?: SortState | null;
  initialPageSize?: number;
  /** Default filter values applied until the user changes them (then persisted). */
  initialFilters?: Record<string, import("@/lib/table/types").FilterValue>;
  pageSizes?: number[];
  bulkActions?: BulkAction<T>[];
  /** Enables "Export CSV" of the current filtered view (all matching rows). */
  exportFilename?: string;
  stickyHeader?: boolean;
  persistKey?: string;
  /** Offer named filters, kept in this browser beside the list's last ones (POST-A-142). Needs `persistKey`, and a list whose rows are all
   *  here: a server-paged one searches elsewhere. The map names a filter the list has at other times and not now. */
  savedFilters?: Readonly<Record<string, string>>;
  emptyTitle?: string;
  emptyDescription?: string;
  emptyAction?: React.ReactNode;
  /** Trailing per-row actions column. */
  rowActions?: (row: T) => React.ReactNode;
  onRowClick?: (row: T) => void;
  /**
   * Which rows `onRowClick` actually applies to. Default: all of them.
   *
   * ACC-22 needed it: a ledger row opens the document behind its entry, and an
   * entry posted before its path stamped a source has none. Without this the
   * whole table showed a pointer cursor and every row invited a click, a third
   * of which did nothing — and the tint cannot be fixed from `rowClassName`,
   * because `cn` is tailwind-merge and the built-in `cursor-pointer` is applied
   * after it.
   */
  rowClickable?: (row: T) => boolean;
  /**
   * Where a row lives, as an address (POST-A-588). Given, the row's first cell is a real link to it, so a middle-click, a Ctrl-click,
   * a Cmd-click or "Open link in new tab" opens the row in a new tab, and a middle-click or a Ctrl/Cmd-click anywhere on the row does
   * the same. A plain click still does what `onRowClick` does (open the drawer, go to the page), so nothing a person already does
   * changes. Null for a row that has no address.
   */
  rowHref?: (row: T) => string | null | undefined;
  /** Extra toolbar controls (e.g. a financial-year selector). */
  toolbarExtra?: React.ReactNode;
  /** Per-row classes — a status tint, say. Returning "" keeps the default. */
  rowClassName?: (row: T) => string;
  /**
   * ACC-22 — the row a deep link arrived at, ringed and scrolled into view.
   *
   * ONE mechanism rather than a bespoke opener per list: every list here
   * already has `getRowId`, and a drill-through that has to teach each screen
   * its own way to "open" a document is a dozen conventions to keep in step.
   * A row that is filtered or paged out is simply not found — nothing is
   * forced into view and no filter is cleared, because a deep link must not
   * silently change what the reader is looking at.
   */
  highlightRowId?: string | null;
  /**
   * A full-width detail row rendered under `row` while it is expanded, and the
   * predicate that says which rows are. Returning null renders nothing.
   *
   * Kept OUT of the row's own cells deliberately: a disclosure inside a <td>
   * either stretches that column or clips, and a table whose row heights move
   * with their content stops being a table you can run your eye down.
   */
  expandedRow?: (row: T) => React.ReactNode;
  isExpanded?: (row: T) => boolean;
  /** Set when `data` is ONE SERVER PAGE rather than the whole set.
   *
   *  Without it a server-paged caller gets TWO pagers: this component's, which
   *  can only re-slice the rows that already arrived, and the caller's own. The
   *  inner "Rows per page" then silently does nothing — picking 1000 when the
   *  server sent 100 re-slices 100 rows into one page of 100 and the screen
   *  does not move. That is what shipped on the account-ledger drill-down.
   *
   *  Given this, the table stops sub-paginating (it cannot see the other pages
   *  anyway) and its footer drives the SERVER instead, so there is exactly one
   *  pager and its page-size control is real. */
  serverPaged?: ServerPaging;
}

export interface ServerPaging {
  /** Rows in the whole result, not on this page — what the count is drawn from. */
  total: number;
  offset: number;
  pageSize: number;
  onChange: (next: { offset: number; pageSize: number }) => void;
  /** Disables the controls while a page is in flight. */
  busy?: boolean;
  /**
   * The current server-side search term, and how to change it.
   *
   * REQUIRED for a searchable server-paged table, and the reason is the same
   * one `serverPaged` exists for: this component's own search filters `data`,
   * which here is ONE PAGE. A box that searched fifty of three hundred lines
   * and returned nothing would look exactly like "no match" — a wrong answer,
   * not a slow one. Given this, the box drives the server and the local
   * filter is switched off.
   */
  search?: string;
  onSearchChange?: (q: string) => void;
}


export { downloadCsv };

/**
 * A ready-made "Export selected" bulk action — reuses the same CSV export
 * the toolbar's own "Export" button uses (see `exportFilename`), just scoped
 * to the checked rows instead of the whole filtered view. Drop it straight
 * into `bulkActions`:
 *   bulkActions={[...myActions, exportSelectedAction("invoices.csv", columns)]}
 */
export function exportSelectedAction<T>(filename: string, columns: Column<T>[]): BulkAction<T> {
  return {
    id: "export-selected",
    label: "Export selected",
    icon: <Download size={13} />,
    run: (selected) => { downloadCsv(filename, toCsv(selected, columns)); },
  };
}

const btn =
  "inline-flex items-center gap-1.5 rounded-lg border border-ps-border bg-white px-2.5 py-1.5 text-xs font-medium text-ps-label transition-colors hover:bg-ps-bg disabled:opacity-50";

export function DataTable<T>({
  data,
  columns,
  getRowId,
  filters = [],
  loading = false,
  error = null,
  onRetry,
  onRefresh,
  searchPlaceholder = "Search…",
  initialSort = null,
  initialPageSize = 50,
  serverPaged,
  initialFilters,
  pageSizes = PAGE_SIZES,
  bulkActions,
  exportFilename,
  stickyHeader = true,
  persistKey,
  savedFilters,
  emptyTitle = "No records",
  emptyDescription,
  emptyAction,
  rowActions,
  onRowClick,
  rowHref,
  rowClickable,
  toolbarExtra,
  rowClassName,
  highlightRowId,
  expandedRow,
  isExpanded,
}: DataTableProps<T>) {
  // A server page is shown WHOLE: pageSize 0 means "all rows, one page"
  // (lib/table/process.paginate), so the component never sub-slices a slice.
  const t = useDataTable<T>({
    data, columns, filters, getRowId, initialSort,
    initialPageSize: serverPaged ? 0 : initialPageSize,
    initialFilters, persistKey,
  });
  // ACC-22 — bring the deep-linked row into view once, when it first renders.
  // Keyed on `highlightRowId` rather than on the element: a re-render from
  // sorting or paging must not yank the reader's scroll position back.
  const highlightRef = React.useRef<HTMLTableRowElement | null>(null);
  React.useEffect(() => {
    if (!highlightRowId) return;
    highlightRef.current?.scrollIntoView({ block: "center", behavior: "smooth" });
  }, [highlightRowId]);
  const hasSearch = columns.some((c) => c.searchable);
  const hasBulk = Boolean(bulkActions && bulkActions.length);
  const selectAllId = React.useId();
  // Which bulk action (by id) is currently running — disables the whole bar
  // so a second click can't fire mid-run, and shows a spinner on that button.
  const [runningActionId, setRunningActionId] = React.useState<string | null>(null);

  // Debounced search box. With serverPaged.onSearchChange it drives the SERVER
  // — filtering `data` would search one page and call the rest "no match".
  const serverSearch = serverPaged?.onSearchChange;
  const [q, setQ] = React.useState(serverSearch ? (serverPaged?.search ?? "") : t.prefs.search);
  React.useEffect(() => {
    if (!serverSearch) setQ(t.prefs.search);
  }, [t.prefs.search, serverSearch]);
  React.useEffect(() => {
    const id = setTimeout(() => {
      if (serverSearch) {
        if (q !== (serverPaged?.search ?? "")) serverSearch(q);
      } else if (q !== t.prefs.search) {
        t.setSearch(q);
      }
    }, 250);
    return () => clearTimeout(id);
  }, [q]); // eslint-disable-line react-hooks/exhaustive-deps

  // A date box that holds text it could not read has already told its parent "no date" and is never told again when the parent clears to "":
  // the value is the same, so nothing differs. Clear therefore remounts the filter boxes (POST-A-126; the contract in components/ui/date-input.tsx).
  const [clearedTimes, setClearedTimes] = React.useState(0);
  const clearAll = () => { t.clearFilters(); setQ(""); setClearedTimes((n) => n + 1); };

  const { page } = t;
  const colSpan = t.visibleColumns.length + (hasBulk ? 1 : 0) + (rowActions ? 1 : 0);
  // The column a phone's card is titled with (`table.ps-cards` in globals.css).
  const titleKey = cardTitleKey(t.visibleColumns);
  // What every other column is on that card: the main figure beside the title, a short line under it, or behind Details
  // (lib/table/cardTitle's cardRoles; the owner's phone check, 11-12-2026 IST). Rows whose Details are open, by id.
  const roles = cardRoles(t.visibleColumns);
  const hasMore = [...roles.values()].includes("more");
  const [cardsOpen, setCardsOpen] = React.useState<ReadonlySet<string>>(() => new Set());
  const toggleCard = (id: string) => setCardsOpen((prev) => {
    const next = new Set(prev);
    if (next.has(id)) next.delete(id); else next.add(id);
    return next;
  });
  const start = page.total === 0 ? 0 : (page.page - 1) * t.prefs.pageSize + 1;
  const end = t.prefs.pageSize <= 0 ? page.total : Math.min(page.page * t.prefs.pageSize, page.total);

  const align = (a?: string) => (a === "right" ? "text-right" : a === "center" ? "text-center" : "text-left");

  // ── A clickable row is operable from the keyboard (frontend_ux-16) ─────────
  // The rule is lib/table/rowKeyboard.ts; this only carries it to the DOM.
  /** A click on the row's OWN cells opens it. One that began on a link, button
   *  or input inside it is that control's click, not the row's — opening the
   *  document AND following the link is two actions from one gesture. */
  const openRow = (e: React.MouseEvent<HTMLTableRowElement>, row: T) => {
    if (isFromInteractiveControl(e.target as Element, e.currentTarget)) return;
    // A Ctrl-click or a Cmd-click on a row with an address opens it in a new tab, as it would on a link (POST-A-588).
    const href = rowHref?.(row);
    if (href && (e.ctrlKey || e.metaKey)) { window.open(href, "_blank", "noopener"); return; }
    onRowClick!(row);
  };
  /** A middle-click anywhere on a row with an address opens it in a new tab (POST-A-588). On the first cell's link the browser
   *  does it itself, so this answers the rest of the row only. */
  const openRowInNewTab = (e: React.MouseEvent<HTMLTableRowElement>, row: T) => {
    if (e.button !== 1 || isFromInteractiveControl(e.target as Element, e.currentTarget)) return;
    const href = rowHref?.(row);
    if (!href) return;
    e.preventDefault();
    window.open(href, "_blank", "noopener");
  };
  const onRowKeyDown = (e: React.KeyboardEvent<HTMLTableRowElement>, row: T) => {
    const action = rowKeyAction({
      key: e.key, ctrlKey: e.ctrlKey, metaKey: e.metaKey, altKey: e.altKey,
      defaultPrevented: e.defaultPrevented, fromRow: e.target === e.currentTarget,
    });
    if (!action) return;
    // Space would scroll the page and an arrow would scroll the table's wrapper.
    e.preventDefault();
    if (action === "activate") { onRowClick!(row); return; }
    const rows = Array.from(
      e.currentTarget.parentElement?.querySelectorAll<HTMLTableRowElement>("tr[data-row-clickable]") ?? []);
    rows[stepIndex(rows.indexOf(e.currentTarget), rows.length, action)]?.focus();
  };

  return (
    <div className="space-y-3">
      {/* ── Toolbar ─────────────────────────────────────────────────────── */}
      <div className="flex flex-wrap items-center gap-2">
        {/* The search box RUNS THE LINE, up to whatever sits on the right. It
            was a 14rem box with a lane of empty toolbar beside it, which reads
            as a minor control — and on this screen it is not one: with no
            picker on the row, narrowing to a run of similar lines and coding
            them together is the way a statement gets worked, and search is how
            you narrow. min-w so it still looks like a field when filters and
            buttons crowd the row on a laptop. */}
        {hasSearch && (
          // On a phone the box may be narrower, so Columns, Export and Refresh (icons only there) share its line (the
          // owner's phone check, 11-12-2026 IST: the list's controls stacked one under another).
          <div className="relative min-w-[14rem] flex-1 max-sm:min-w-[9rem]">
            <Search size={13} className="pointer-events-none absolute left-2.5 top-1/2 -translate-y-1/2 text-ps-hint" />
            <input
              value={q}
              onChange={(e) => setQ(e.target.value)}
              placeholder={searchPlaceholder}
              aria-label="Search"
              className="w-full rounded-lg border border-ps-border bg-white py-1.5 pl-8 pr-7 text-xs text-ps-body placeholder:text-ps-hint focus:border-ps-hint focus:outline-none"
            />
            {q && (
              <button aria-label="Clear search" onClick={() => setQ("")} className="absolute right-2 top-1/2 -translate-y-1/2 text-ps-hint hover:text-ps-label">
                <X size={13} />
              </button>
            )}
          </div>
        )}

        {filters.map((f) => (
          <FilterControl key={`${f.key}-${clearedTimes}`} def={f} value={t.prefs.filters[f.key]} onChange={(v) => t.setFilter(f.key, v)} />
        ))}

        {/* A server-paged table keeps its search on the server's side of the line (`serverPaged.search`), so "is a search in
            force" is asked of THAT, not of the local preference, and clearing it goes through `setQ("")` into the debounce
            above: `clearFilters` alone left the server still filtering while the page read as cleared (POST-A-146). */}
        {(t.activeFilterCount > 0 || (serverSearch ? serverPaged?.search : t.prefs.search)) && (
          <button
            type="button"
            onClick={clearAll}
            className="text-xs font-medium text-ps-label underline-offset-2 hover:underline max-sm:px-1 max-sm:py-1.5"
          >
            Clear
          </button>
        )}

        {/* No ml-auto: the search above takes the slack now, and two elements
            both claiming the free space fight over it. It wraps, so on a phone a
            screen's own extra controls do not push Columns and Export past the
            window's edge (POST-A-131). */}
        <div className="flex flex-wrap items-center gap-2">
          {toolbarExtra}
          {savedFilters && persistKey && !serverPaged && (
            <SavedFilters storageKey={storageKey(`${persistKey}.saved`)} now={t.prefs} defs={filters} labels={savedFilters} buttonClass={btn}
              onUse={(view) => { t.applyView(view); setQ(view.search); setClearedTimes((n) => n + 1); }} />
          )}
          <ColumnVisibility columns={columns} hidden={t.prefs.hiddenColumns} onToggle={t.toggleColumn} />
          {exportFilename && (
            <button
              className={btn}
              onClick={() => downloadCsv(exportFilename, toCsv(t.filtered, t.visibleColumns))}
              // A table showing a read error holds the rows of an EARLIER read, or none: they are not exported as this one (POST-A-464).
              disabled={page.total === 0 || !!error}
              title="Export the current filtered view to CSV"
            >
              <Download size={13} /> <span className="max-sm:sr-only">Export</span>
            </button>
          )}
          {onRefresh && (
            <button className={btn} onClick={onRefresh} aria-label="Refresh">
              <RefreshCw size={13} className={loading ? "animate-spin" : ""} />
            </button>
          )}
        </div>
      </div>

      {/* ── Bulk action bar ─────────────────────────────────────────────── */}
      {hasBulk && t.selectedRows.length > 0 && (
        <div className="flex flex-wrap items-center gap-2 rounded-lg border border-brand-light bg-brand-surface px-3 py-2 text-xs">
          <span className="font-semibold text-brand-dark">
            {!t.allFilteredSelected
              ? `${t.selectedRows.length} selected`
              // "All N matching rows" is only TRUE when the table holds every
              // matching row. Under serverPaged it holds ONE PAGE — pageSize 0
              // makes processRows report that page as the whole result, so
              // allFilteredSelected goes true at fifty of three hundred and the
              // bar claimed to have selected all three hundred. A bulk Record
              // or Exclude then ran on a sixth of what the sentence promised.
              : serverPaged && serverPaged.total > t.selectedRows.length
                ? `All ${t.selectedRows.length} on this page selected`
                : `All ${t.selectedRows.length} matching rows selected`}
          </span>
          {/* The rest of the matches are on other pages, and a bulk action can
              only act on rows the table is holding — selectedRows filters
              `data`, so an id from a page that is not loaded reaches no action.
              So this does not fake a cross-page selection: it brings the rest
              onto ONE page, and the reader ticks select-all again knowing what
              they have. Capped at the largest page size offered, because that
              is the largest page one fetch corresponds to. */}
          {serverPaged && t.allFilteredSelected && serverPaged.total > t.selectedRows.length && (
            <button
              disabled={serverPaged.busy}
              onClick={() => serverPaged.onChange({
                offset: 0,
                pageSize: Math.min(PAGE_SIZES[PAGE_SIZES.length - 1], serverPaged.total),
              })}
              className="font-medium text-brand underline hover:text-brand-dark disabled:opacity-40"
            >
              {serverPaged.total > PAGE_SIZES[PAGE_SIZES.length - 1]
                ? `Show the first ${PAGE_SIZES[PAGE_SIZES.length - 1]} of ${serverPaged.total} on one page`
                : `Show all ${serverPaged.total} on one page`}
            </button>
          )}
          {/* Every row on this page is checked, but there are more matching rows
              beyond it — offer the deliberate, explicit way to select them all
              instead of leaving the user to click "select all" page by page
              (which silently accumulates a confusing multi-page selection).
              Client-paged tables only: there `data` really is every match. */}
          {!serverPaged && t.allOnPageSelected && !t.allFilteredSelected && t.page.total > t.page.rows.length && (
            <button
              onClick={t.selectAllFiltered}
              className="font-medium text-brand underline hover:text-brand-dark"
            >
              Select all {t.page.total} matching rows
            </button>
          )}
          <div className="ml-auto flex flex-wrap items-center gap-2">
            {bulkActions!
              // Only what this selection can actually do — see BulkAction.appliesTo.
              .filter((a) => !a.appliesTo || a.appliesTo(t.selectedRows))
              // Nor is a selection of them (POST-A-464).
              .filter((a) => !(error && a.id === "export-selected"))
              .map((a) => (
              <button
                key={a.id}
                disabled={runningActionId !== null}
                onClick={async () => {
                  if (a.confirm && !(await confirmDialog({ message: a.confirm, danger: a.variant === "danger" }))) return;
                  setRunningActionId(a.id);
                  try {
                    // Once the action COMPLETES, the selection is consumed —
                    // always clear it. Leaving the successfully-processed rows
                    // selected (e.g. drafts that were just bulk-issued) is
                    // confusing and reads as "nothing happened". The action's
                    // own toast/report is the source of truth for what was
                    // skipped or failed, not the lingering selection. A THROWN
                    // error is different — the action crashed rather than
                    // completing, so the selection is left intact for a retry.
                    await a.run(t.selectedRows);
                    t.clearSelection();
                  } catch (e) {
                    console.error(`Bulk action "${a.id}" failed:`, e);
                  } finally {
                    setRunningActionId(null);
                  }
                }}
                className={cn(
                  "inline-flex items-center gap-1.5 rounded-lg px-2.5 py-1.5 font-medium transition-colors disabled:cursor-not-allowed disabled:opacity-50",
                  a.variant === "danger"
                    ? "border border-state-problem-border bg-white text-state-problem hover:bg-state-problem-hover"
                    : "border border-brand-light bg-white text-brand hover:bg-ps-hover",
                )}
              >
                {runningActionId === a.id ? <Loader2 size={13} className="animate-spin" /> : a.icon} {a.label}
              </button>
            ))}
            <button onClick={t.clearSelection} disabled={runningActionId !== null} className="text-ps-label hover:text-brand disabled:opacity-50" aria-label="Clear selection">
              <X size={14} />
            </button>
          </div>
        </div>
      )}

      {/* ── Table ───────────────────────────────────────────────────────── */}
      <AsyncBoundary
        loading={loading}
        error={error}
        isEmpty={page.total === 0}
        onRetry={onRetry}
        skeleton={<TableSkeleton rows={8} cols={Math.min(colSpan || 4, 6)} />}
        empty={
          <div className="rounded-xl border border-ps-border bg-white shadow-sm">
            {emptyKind({
              rowCount: data.length,
              serverPaged: Boolean(serverPaged),
              activeFilterCount: t.activeFilterCount,
              // A server-paged table keeps its search on the server's side of the line.
              search: serverSearch ? (serverPaged?.search ?? "") : t.prefs.search,
            }) === "filtered" ? (
              <EmptyState
                title={FILTERED_EMPTY.title}
                description={FILTERED_EMPTY.description}
                action={
                  <button
                    type="button"
                    // setQ("") reaches a server-side search through the debounce above;
                    // clearFilters alone would leave the server still filtering.
                    onClick={clearAll}
                    className="inline-flex items-center justify-center rounded-lg border border-ps-border bg-white px-4 py-2 text-sm font-medium text-ps-label transition-colors hover:bg-ps-bg"
                  >
                    {FILTERED_EMPTY.clearLabel}
                  </button>
                }
              />
            ) : (
              <EmptyState title={emptyTitle} description={emptyDescription} action={emptyAction} />
            )}
          </div>
        }
      >
        <div className="overflow-x-auto rounded-xl border border-ps-border bg-white shadow-sm">
          {/* Below 640 pixels each row is a card and the sortable headings are a row of
              buttons (`table.ps-cards` in globals.css); the data-* marks say which cell
              is which. Nothing here applies at a wider width. */}
          <table className="w-full text-xs ps-cards"
            data-compact=""
            data-bulk={hasBulk || undefined}
            data-sortable={t.visibleColumns.some((c) => c.sortable) || undefined}>
            <thead className={cn(stickyHeader && "sticky top-0 z-10", "bg-ps-bg")}>
              <tr className="border-b border-ps-border text-ps-label bg-ps-bg">
                {hasBulk && (
                  <th className="w-8 px-3 py-3" data-card="select">
                    <input
                      id={selectAllId}
                      type="checkbox"
                      aria-label="Select all on this page"
                      checked={t.allOnPageSelected}
                      onChange={t.toggleAllOnPage}
                      className="cursor-pointer accent-brand"
                    />
                    <label htmlFor={selectAllId} className="sm:hidden cursor-pointer font-semibold">Select all</label>
                  </th>
                )}
                {t.visibleColumns.map((c) => {
                  const active = t.state.sort?.key === c.key;
                  return (
                    <th
                      key={c.key}
                      scope="col"
                      data-sortable={c.sortable || undefined}
                      aria-sort={active ? (t.state.sort!.dir === "asc" ? "ascending" : "descending") : "none"}
                      style={t.state.columnWidths[c.key]
                        ? { width: `${t.state.columnWidths[c.key]}px`,
                            minWidth: `${t.state.columnWidths[c.key]}px` }
                        : (c.width ? { width: c.width } : undefined)}
                      className={cn(
                        "relative px-3 py-3 font-semibold", align(c.align),
                        c.sticky && "sticky left-0 bg-ps-bg",
                        c.sortable && "cursor-pointer select-none hover:text-ps-label",
                        c.headerClassName,
                      )}
                      onClick={c.sortable ? () => t.toggleSort(c.key) : undefined}
                    >
                      <span className={cn("inline-flex items-center gap-1", c.align === "right" && "flex-row-reverse")}>
                        {c.header}
                        {c.sortable && (active
                          ? (t.state.sort!.dir === "asc" ? <ArrowUp size={11} /> : <ArrowDown size={11} />)
                          : <ChevronsUpDown size={11} className="text-ps-disabled" />)}
                      </span>
                      <ColumnResizer
                        columnKey={c.key}
                        onResize={t.setColumnWidth}
                        onReset={t.resetColumnWidth}
                      />
                    </th>
                  );
                })}
                {rowActions && <th className="px-3 py-3 text-right font-semibold">Actions</th>}
              </tr>
            </thead>
            <tbody className="divide-y divide-ps-border">
              {page.rows.map((row) => {
                const id = getRowId(row);
                const sel = t.isSelected(row);
                const lit = Boolean(highlightRowId) && id === highlightRowId;
                const clickable = Boolean(onRowClick) && (rowClickable?.(row) ?? true);
                const open = Boolean(expandedRow && isExpanded?.(row));
                const detail = open ? expandedRow!(row) : null;
                return (
                  <React.Fragment key={id}>
                  <tr
                    data-open={cardsOpen.has(id) || undefined}
                    ref={lit ? highlightRef : undefined}
                    className={cn("hover:bg-ps-bg", rowClassName?.(row),
                                  sel && "bg-brand-surface", clickable && "cursor-pointer",
                                  // A row you can open is a row you can Tab to, and the
                                  // ring says which one (frontend_ux-16). Inset, because
                                  // the table sits in an `overflow-x-auto` wrapper that
                                  // would clip an outer ring on the first and last row.
                                  clickable && "focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-brand",
                                  lit && "bg-state-attention-surface ring-2 ring-inset ring-state-attention-border")}
                    tabIndex={clickable ? 0 : undefined}
                    data-row-clickable={clickable ? "true" : undefined}
                    onClick={clickable ? (e) => openRow(e, row) : undefined}
                    onAuxClick={rowHref ? (e) => openRowInNewTab(e, row) : undefined}
                    onKeyDown={clickable ? (e) => onRowKeyDown(e, row) : undefined}
                  >
                    {hasBulk && (
                      <td className="px-3 py-2" data-card="select" onClick={(e) => e.stopPropagation()}>
                        <input
                          type="checkbox"
                          aria-label="Select row"
                          checked={sel}
                          onChange={() => t.toggleRow(row)}
                          className="cursor-pointer accent-brand"
                        />
                      </td>
                    )}
                    {t.visibleColumns.map((c, i) => {
                      const content = c.render ? c.render(row) : String(c.accessor(row) ?? "");
                      const href = i === 0 ? rowHref?.(row) : null;
                      const title = c.key === titleKey;
                      const role = roles.get(c.key);
                      return (
                        <td
                          key={c.key}
                          data-card={title ? "title" : role}
                          data-label={title ? undefined : c.header || undefined}
                          className={cn("px-3 py-2 text-ps-body", align(c.align), c.sticky && "sticky left-0 bg-white", c.className)}
                        >
                          {href ? (
                            // The row's address as a real link (POST-A-588): a plain click keeps doing what the row does, so it is
                            // the row's own click, and any other click is the browser's (a new tab, a copied address).
                            <Link href={href} className="text-inherit no-underline hover:underline"
                              onClick={(e) => {
                                if (e.button !== 0 || e.ctrlKey || e.metaKey || e.shiftKey || e.altKey || !onRowClick) return;
                                e.preventDefault();
                                e.stopPropagation();
                                onRowClick(row);
                              }}>
                              {content}
                            </Link>
                          ) : content}
                          {title && hasMore && (
                            // A phone's card shows its title, main figure and three details; the rest is one tap away. Below
                            // 640 pixels only (`sm:hidden`), so a laptop's table has no extra control in it.
                            <button type="button" className="ps-card-more sm:hidden" aria-expanded={cardsOpen.has(id)}
                              onClick={(e) => { e.stopPropagation(); toggleCard(id); }}
                              onKeyDown={(e) => e.stopPropagation()}>
                              <span className="sr-only">{cardsOpen.has(id) ? "Hide details" : "Show details"}</span>
                              <ChevronDown size={15} aria-hidden className={cardsOpen.has(id) ? "rotate-180" : undefined} />
                            </button>
                          )}
                        </td>
                      );
                    })}
                    {rowActions && (
                      <td className="px-3 py-2 text-right" data-card="actions" onClick={(e) => e.stopPropagation()}>
                        {rowActions(row)}
                      </td>
                    )}
                  </tr>
                  {/* The detail row, full width beneath its own row. Clicks are
                      stopped here: it holds controls of its own, and bubbling
                      into onRowClick would collapse the thing being used. */}
                  {detail != null && (
                    <tr className={cn("bg-ps-bg", rowClassName?.(row))} data-card="detail">
                      <td colSpan={colSpan} className="px-3 pb-3 pt-1"
                          onClick={(e) => e.stopPropagation()}><div>
                        {detail}
                      </div></td>
                    </tr>
                  )}
                  </React.Fragment>
                );
              })}
            </tbody>
          </table>
        </div>
      </AsyncBoundary>

      {/* ── Pagination footer ───────────────────────────────────────────── */}
      {/* SERVER-PAGED: one pager, and it moves the server. The rows on screen
          are a slice the component cannot see past, so paging or resizing them
          locally would be a control that does nothing. */}
      {serverPaged ? (
        serverPaged.total > 0 && (
          <div className="flex flex-wrap items-center justify-between gap-2 text-xs text-ps-label">
            <div className="flex items-center gap-2">
              <span>Rows per page</span>
              <select
                value={serverPaged.pageSize}
                disabled={serverPaged.busy}
                onChange={(e) => serverPaged.onChange({
                  // Back to the first page: the reader's current offset is
                  // meaningless once the page size changes under it.
                  offset: 0, pageSize: Number(e.target.value),
                })}
                className="rounded-lg border border-ps-border bg-white px-2 py-1 text-ps-label disabled:opacity-50"
                aria-label="Rows per page"
              >
                {pageSizes.map((n) => (
                  <option key={n} value={n}>{n}</option>
                ))}
              </select>
            </div>
            <div className="flex items-center gap-3">
              <span>
                {serverPaged.offset + 1}–
                {Math.min(serverPaged.offset + serverPaged.pageSize, serverPaged.total)}
                {" of "}{serverPaged.total}
              </span>
              <div className="flex items-center gap-1">
                <button className={btn}
                  disabled={serverPaged.busy || serverPaged.offset <= 0}
                  onClick={() => serverPaged.onChange({
                    offset: Math.max(serverPaged.offset - serverPaged.pageSize, 0),
                    pageSize: serverPaged.pageSize,
                  })}>Prev</button>
                <span className="px-1">
                  Page {Math.floor(serverPaged.offset / serverPaged.pageSize) + 1}
                  {" / "}{Math.max(1, Math.ceil(serverPaged.total / serverPaged.pageSize))}
                </span>
                <button className={btn}
                  disabled={serverPaged.busy
                    || serverPaged.offset + serverPaged.pageSize >= serverPaged.total}
                  onClick={() => serverPaged.onChange({
                    offset: serverPaged.offset + serverPaged.pageSize,
                    pageSize: serverPaged.pageSize,
                  })}>Next</button>
              </div>
            </div>
          </div>
        )
      ) : page.total > 0 && (
        <div className="flex flex-wrap items-center justify-between gap-2 text-xs text-ps-label">
          <div className="flex items-center gap-2">
            <span>Rows per page</span>
            <select
              value={t.prefs.pageSize}
              onChange={(e) => t.setPageSize(Number(e.target.value))}
              className="rounded-lg border border-ps-border bg-white px-2 py-1 text-ps-label"
              aria-label="Rows per page"
            >
              {pageSizes.map((n) => (
                <option key={n} value={n}>{n}</option>
              ))}
            </select>
          </div>
          <div className="flex items-center gap-3">
            <span>{start}–{end} of {page.total}</span>
            <div className="flex items-center gap-1">
              <button className={btn} disabled={page.page <= 1} onClick={() => t.setPage(page.page - 1)}>Prev</button>
              <span className="px-1">Page {page.page} / {page.pageCount}</span>
              <button className={btn} disabled={page.page >= page.pageCount} onClick={() => t.setPage(page.page + 1)}>Next</button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}

// ── Filter controls ──────────────────────────────────────────────────────────
function FilterControl<T>({
  def,
  value,
  onChange,
}: {
  def: FilterDef<T>;
  value: unknown;
  onChange: (v: import("@/lib/table/types").FilterValue) => void;
}) {
  const sel = "rounded-lg border border-ps-border bg-white px-2 py-1.5 text-xs text-ps-label focus:border-ps-hint focus:outline-none";
  const num = "w-24 rounded-lg border border-ps-border bg-white px-2 py-1.5 text-xs text-ps-label focus:border-ps-hint focus:outline-none";

  if (def.type === "select") {
    return (
      <select aria-label={def.label} className={sel} value={(value as string) ?? ""} onChange={(e) => onChange(e.target.value)}>
        <option value="">{def.label}: All</option>
        {def.options.map((o) => (
          <option key={o.value} value={o.value}>{o.label}</option>
        ))}
      </select>
    );
  }
  if (def.type === "boolean") {
    const v = value == null ? "" : value ? "true" : "false";
    return (
      <select aria-label={def.label} className={sel} value={v} onChange={(e) => onChange(e.target.value === "" ? null : e.target.value === "true")}>
        <option value="">{def.label}: All</option>
        <option value="true">{def.trueLabel ?? "Yes"}</option>
        <option value="false">{def.falseLabel ?? "No"}</option>
      </select>
    );
  }
  if (def.type === "dateRange") {
    const v = (value as { from?: string; to?: string }) ?? {};
    return (
      // On a phone the two boxes share the row and shrink to it; a box's own width ran the second one past the window's edge (POST-A-131).
      <span className="flex w-full items-center gap-1 sm:inline-flex sm:w-auto" title={def.label}>
        <DateInput aria-label={`${def.label} from`} wrapperClassName="flex-1 sm:flex-none" className={`${sel} w-full sm:w-auto`} value={v.from ?? ""} onChange={(iso) => onChange({ ...v, from: iso })} />
        <span className="text-ps-disabled">–</span>
        <DateInput aria-label={`${def.label} to`} wrapperClassName="flex-1 sm:flex-none" className={`${sel} w-full sm:w-auto`} anchor={v.from || null} notBefore={v.from || null} value={v.to ?? ""} onChange={(iso) => onChange({ ...v, to: iso })} />
      </span>
    );
  }
  // amountRange — UI in rupees, stored in paise. Through the one parser:
  // Math.round(Number(s) * 100) made "1,25,000" a NaN bound, and a NaN
  // compares false against everything, so the filter silently returned no rows
  // rather than saying it could not read the figure. Text it cannot read is
  // left as "no bound" instead.
  const v = (value as { min?: number; max?: number }) ?? {};
  const toPaise = (s: string) => {
    if (s.trim() === "") return undefined;
    const p = paiseFromRupeeInput(s.replace(/[\s₹]/g, ""));
    return p === null ? undefined : p;
  };
  const toRupees = (p?: number) => (p == null ? "" : rupeeInputFromPaise(p));
  return (
    <span className="inline-flex items-center gap-1 max-sm:flex max-sm:w-full" title={`${def.label} (₹)`}>
      <input type="number" inputMode="decimal" placeholder={`${def.label} min ₹`} aria-label={`${def.label} minimum`} className={cn(num, "max-sm:w-auto max-sm:min-w-0 max-sm:flex-1")} value={toRupees(v.min)} onChange={(e) => onChange({ ...v, min: toPaise(e.target.value) })} />
      <span className="text-ps-disabled">–</span>
      <input type="number" inputMode="decimal" placeholder="max ₹" aria-label={`${def.label} maximum`} className={cn(num, "max-sm:w-auto max-sm:min-w-0 max-sm:flex-1")} value={toRupees(v.max)} onChange={(e) => onChange({ ...v, max: toPaise(e.target.value) })} />
    </span>
  );
}

// ── Column visibility menu ───────────────────────────────────────────────────
function ColumnVisibility<T>({
  columns,
  hidden,
  onToggle,
}: {
  columns: Column<T>[];
  hidden: string[];
  onToggle: (key: string) => void;
}) {
  const hideable = columns.filter((c) => c.hideable !== false);
  if (hideable.length === 0) return null;
  return (
    <details className="relative">
      <summary className={cn(btn, "cursor-pointer list-none")}>
        <Columns3 size={13} /> <span className="max-sm:sr-only">Columns</span>
      </summary>
      {/* Under the button's right edge; on a phone, across the window, because right-aligned to a button near the left it opened
          past the window's left edge (POST-A-131). */}
      <div className="absolute right-0 z-20 mt-1 w-52 rounded-lg border border-ps-border bg-white p-1.5 shadow-lg max-sm:fixed max-sm:inset-x-4 max-sm:w-auto">
        {hideable.map((c) => (
          <label key={c.key} className="flex cursor-pointer items-center gap-2 rounded-md px-2 py-1.5 text-xs text-ps-label hover:bg-ps-bg">
            <input type="checkbox" checked={!hidden.includes(c.key)} onChange={() => onToggle(c.key)} className="cursor-pointer accent-brand" />
            {c.header}
          </label>
        ))}
      </div>
    </details>
  );
}

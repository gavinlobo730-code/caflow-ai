"use client";
import * as React from "react";
import { Check, ChevronsUpDown, Loader2, Plus, Search, X } from "lucide-react";
import { cn } from "@/lib/utils";
import { useCombobox } from "@/lib/combobox/useCombobox";
import { drawn } from "@/lib/combobox/match";
import type { ComboboxCore } from "@/lib/combobox/types";
import { listPosition, listWidth, type ListPlace } from "@/lib/ui/rowMenuPosition";

/**
 * Shared searchable combobox — a drop-in, accessible replacement for a long
 * <select>. One component, two data modes (identical UI):
 *   • sync   — pass `options`; search/rank runs client-side.
 *   • async  — pass `fetchOptions`; a debounced server search backs it.
 *
 * Trigger looks like the app's select field; opening reveals a search box + a
 * WAI-ARIA listbox with keyboard navigation, rich rows, recent-first, loading/
 * empty/error states and an optional "+ Create" row. Entity wrappers
 * (CustomerLookup, VendorLookup, …) are thin id-string-controlled adapters.
 */
export interface ComboboxProps<T> extends ComboboxCore<T> {
  value: T | T[] | null;
  onChange: (v: T | T[] | null) => void;
  multiple?: boolean;
  /** Sync data source (already loaded). */
  options?: T[];
  /** Async data source (debounced server search). Takes precedence when set. */
  fetchOptions?: (query: string) => Promise<T[]>;
  /** Shown before typing (recent / frequent / favourites). */
  recent?: T[];
  /**
   * True while the caller's own `recent` fetch is still in flight. Without
   * this, opening the picker before that fetch resolves shows `recent` as an
   * empty array indistinguishable from "genuinely nothing here" — the panel
   * asserts `emptyText` (e.g. "No Product/Service Found") even though data
   * exists and is simply still loading (most visible on a cold backend
   * start). Wire this to the same loading flag the caller uses for its
   * `recent` fetch so the panel shows a neutral loading state instead of a
   * false negative.
   */
  recentLoading?: boolean;
  /**
   * Set when the caller's own `recent` fetch failed (network error, timeout,
   * or an app-level failure response) — as opposed to genuinely resolving
   * with zero rows. Without this, a failed fetch is indistinguishable from
   * "this client really has nothing yet": the caller's own try/catch has no
   * way to signal the difference, so the panel would show the same
   * `emptyText` either way — reading as a false "nothing exists" instead of
   * an honest, retryable failure. Reuses the exact same error+Retry UI
   * already shown for a failed in-flight search.
   */
  recentError?: string | null;
  /** Retries the caller's `recent` fetch — required whenever `recentError` can be set. */
  onRetryRecent?: () => void;
  debounceMs?: number;
  minChars?: number;
  /** Enable the "+ Create …" row; receives the current query. */
  onCreate?: (label: string) => void | Promise<void>;
  createLabel?: (q: string) => string;
  /**
   * When set, the "+ Create …" action is also offered in the empty-results
   * panel BEFORE the user types anything (e.g. a brand-new client with no
   * Product/Service catalogue yet) — not just after a no-match search.
   * Without this, `onCreate` only surfaces once the query is non-empty, so
   * an entirely empty list would otherwise show no way in at all.
   */
  emptyCreateLabel?: string;
  /**
   * QuickBooks-style create placement: when true (and `onCreate` is set),
   * the "+ Create" row is ALWAYS the first selectable row in the list —
   * pinned above every result, regardless of query state, loading, or
   * error — instead of only appearing after a query with no exact match
   * (the default everywhere this isn't set). Uses the same label priority
   * as the empty-state affordance: `emptyCreateLabel` if set, else
   * `createLabel(query)`. Not meant for a lookup whose create action needs
   * a typed seed (e.g. HsnLookup's "add this code to your library") —
   * pinning it before anything is typed wouldn't make sense there.
   */
  pinCreateAtTop?: boolean;
  placeholder?: string;
  searchPlaceholder?: string;
  disabled?: boolean;
  /** Accessible label (associate an external <label> via `id` too). */
  ariaLabel?: string;
  id?: string;
  /** Extra classes for the trigger button. */
  className?: string;
  size?: "sm" | "md";
  /** Show a clear (×) affordance on the trigger (single-select). */
  clearable?: boolean;
  emptyText?: string;
  /** Custom row renderer (defaults to label + secondary). */
  renderOption?: (o: T, ctx: { selected: boolean }) => React.ReactNode;
  /**
   * Custom trigger content when a single value is selected (e.g. a compact
   * colored chip instead of the plain label). Ignored while nothing is
   * selected or in multi-select mode — the default label/placeholder always
   * renders then. The trigger button itself (click/keyboard/ARIA) is
   * unchanged; only the content inside it is swapped.
   */
  renderTrigger?: (o: T) => React.ReactNode;
  /**
   * "spacious" widens the popup and gives rows more room (taller max-height,
   * more padding, full-text wrapping instead of truncation) for a lookup
   * meant to be scanned like a command palette rather than a short <select>
   * replacement. Defaults to the original compact sizing everywhere it isn't
   * passed, so existing callers (CustomerLookup, StateLookup, …) are unaffected.
   */
  panelDensity?: "compact" | "spacious";
  /**
   * "plain" strips the field-style chrome (border, background, chevron) so
   * the trigger reads as inline text plus an action (e.g. a "Change" chip
   * via `renderTrigger`) rather than a <select>-like control — used for the
   * Sales Invoice HSN/SAC cell, which auto-fills from the Product/Service
   * pick and should not look like an always-open dropdown. Defaults to
   * "field", the original styling, everywhere it isn't passed.
   */
  chrome?: "field" | "plain";
}

/** Imperative handle for callers that need to move focus onto a Combobox
 * from outside (e.g. spreadsheet-style Tab navigation creating a new invoice
 * row and focusing its Product/Service picker). Ref-forwarding only — no
 * other imperative surface is exposed. */
export interface ComboboxHandle {
  focus: () => void;
}

const SIZE = {
  sm: "px-2 py-1 text-xs",
  md: "px-3 py-1.5 text-xs",
} as const;

// Matches the popup's former min-w-[16rem]/[26rem] Tailwind classes, now
// applied in JS alongside the trigger's own width (see updateCoords below).
const DENSITY_MIN_WIDTH_PX = { compact: 256, spacious: 416 } as const;
/** The list's tallest height in each density: `max-h-64` and `max-h-[28rem]` on the results below, in pixels. */
const DENSITY_LIST_MAX_PX = { compact: 256, spacious: 448 } as const;
/** The search box a plain picker draws inside its panel, above the results. */
const PLAIN_SEARCH_PX = 40;

function ComboboxInner<T>(props: ComboboxProps<T>, ref: React.ForwardedRef<ComboboxHandle>) {
  const {
    value,
    onChange,
    multiple = false,
    options,
    fetchOptions,
    recent,
    recentLoading = false,
    recentError = null,
    onRetryRecent,
    debounceMs,
    minChars,
    onCreate,
    createLabel,
    emptyCreateLabel,
    pinCreateAtTop = false,
    placeholder = "Select…",
    searchPlaceholder = "Search…",
    disabled,
    ariaLabel,
    id,
    className,
    size = "md",
    clearable = false,
    emptyText = "No matches",
    renderOption,
    renderTrigger,
    panelDensity = "compact",
    chrome = "field",
    getOptionId,
    getLabel,
    getSecondary,
    getSearchFields,
  } = props;
  const plain = chrome === "plain";

  const reactId = React.useId();
  const baseId = id ?? reactId;
  const listboxId = `${baseId}-listbox`;
  const inputId = `${baseId}-input`;

  const [open, setOpen] = React.useState(false);
  const wrapRef = React.useRef<HTMLDivElement>(null);
  const triggerRef = React.useRef<HTMLButtonElement>(null);
  const inputRef = React.useRef<HTMLInputElement>(null);
  const listRef = React.useRef<HTMLDivElement>(null);

  React.useImperativeHandle(ref, () => ({
    // triggerRef is null while chrome="field" is open (the button is
    // replaced by the inline input then) — fall back to inputRef so an
    // external caller's focus() still lands on whichever control is visible.
    focus: () => (triggerRef.current ?? inputRef.current)?.focus(),
  }), []);

  const combo = useCombobox<T>({
    options,
    fetchOptions,
    recent,
    getOptionId,
    getLabel,
    getSecondary,
    getSearchFields,
    onCreate,
    debounceMs,
    minChars,
  });
  const { query, setQuery, results: found, loading, error, highlighted, setHighlighted, showCreate, retry } = combo;
  const { rows: results, more } = React.useMemo(() => drawn(found), [found]);

  // Before the query reaches minChars, `results` is just `recent` (see
  // useCombobox) — so while the caller's own recent-fetch is still in
  // flight, treat it exactly like an in-flight search for display purposes
  // (loading text/spinner, no premature "+ Create"/emptyText).
  const showingRecent = !!fetchOptions && query.trim().length < (minChars ?? 1);
  const recentPending = showingRecent && recentLoading;
  const busy = loading || recentPending;
  // Same treatment for a failed recent-fetch: surface it through the exact
  // same error+Retry UI as a failed search, rather than falling through to
  // the empty-state branch where it would read as "genuinely nothing here".
  const displayError = error ?? (showingRecent ? recentError : null);
  const doRetry = showingRecent && recentError ? onRetryRecent : retry;

  // QuickBooks-style: when pinCreateAtTop, "+ Create" is ALWAYS the first
  // selectable row, with results listed below it, instead of only
  // surfacing after a query with no exact match (the legacy bottom-row
  // behaviour, kept as-is for every other caller).
  const createPinned = pinCreateAtTop && !!onCreate;
  const bottomCreateVisible = !createPinned && showCreate;
  const hasCreateRow = createPinned || bottomCreateVisible;
  const resultOffset = createPinned ? 1 : 0;
  const createIdx = createPinned ? 0 : results.length;
  const navigableResultsCount = displayError ? 0 : results.length;

  // Selection helpers (works for single value or an array).
  const selectedArr: T[] = React.useMemo(
    () =>
      multiple
        ? Array.isArray(value) ? value : []
        : value != null && !Array.isArray(value) ? [value] : [],
    [multiple, value],
  );
  const selectedIds = new Set(selectedArr.map(getOptionId));
  const isSel = (o: T) => selectedIds.has(getOptionId(o));

  const triggerLabel = React.useMemo(() => {
    if (multiple) {
      if (selectedArr.length === 0) return "";
      if (selectedArr.length === 1) return getLabel(selectedArr[0]);
      return `${selectedArr.length} selected`;
    }
    return selectedArr[0] ? getLabel(selectedArr[0]) : "";
  }, [multiple, selectedArr, getLabel]);

  // useCombobox resets `highlighted` to 0 whenever `results` changes — for a
  // pinned create row that's index 0, the create row itself, so pressing
  // Enter right after typing a match would open the create flow instead of
  // picking the obvious top result. Override to the first REAL result once
  // any exist; leave it on the pinned row (0) when there are none.
  React.useEffect(() => {
    if (createPinned && results.length > 0) setHighlighted(resultOffset);
  }, [createPinned, results, resultOffset, setHighlighted]);

  // ── open / close / focus / click-away ──────────────────────────────────────
  const close = React.useCallback(() => {
    setOpen(false);
    setQuery("");
  }, [setQuery]);
  // A choice made, or Escape pressed, leaves the search box that had focus and the closed picker's button takes its place: without this
  // focus fell to the page (POST-A-128). A hand that Tabs and types, as the journal and bill editors are meant to be driven, lost its
  // place after every account. NOT done for a click away: that person has put focus somewhere on purpose.
  const restoreFocus = React.useRef(false);
  React.useLayoutEffect(() => {
    if (open || !restoreFocus.current) return;
    restoreFocus.current = false;
    triggerRef.current?.focus();
  }, [open]);

  React.useEffect(() => {
    if (!open) return;
    inputRef.current?.focus();
    const onDown = (e: MouseEvent) => {
      if (wrapRef.current && !wrapRef.current.contains(e.target as Node)) close();
    };
    document.addEventListener("mousedown", onDown);
    return () => document.removeEventListener("mousedown", onDown);
  }, [open, close]);

  // Keep the highlighted row scrolled into view.
  React.useEffect(() => {
    if (!open) return;
    const el = listRef.current?.querySelector<HTMLElement>(`[data-idx="${highlighted}"]`);
    el?.scrollIntoView({ block: "nearest" });
  }, [highlighted, open, results]);

  // The popup is positioned via fixed coordinates computed from the trigger's
  // own bounding rect, NOT CSS `absolute` relative to the trigger's DOM
  // parent — a plain `absolute` popup gets clipped (and forces a stray
  // scrollbar) by any scrollable ancestor, e.g. the invoice line-items
  // table's own `overflow-x-auto` wrapper. `position: fixed` escapes that
  // clipping entirely (its containing block is the viewport, not the
  // scrolling ancestor) as long as no ancestor sets transform/filter/
  // perspective, which none here do.
  //
  // Where: under the box, or ABOVE it when the box is near the foot of the window, by the rule the row menus use
  // (`lib/ui/rowMenuPosition.listPosition`, POST-A-471). Drawn always under the box, a picker near the foot of a 720-pixel window ran its
  // list off the window and its rows could not be reached. The list's height is capped at the room on the side it opens, so it scrolls
  // inside itself rather than past the window's edge. The room asked for is the list's own tallest height (its `max-h` below, plus the
  // search box a plain picker carries in the panel).
  const [coords, setCoords] = React.useState<(ListPlace & { width: number }) | null>(null);
  const updateCoords = React.useCallback(() => {
    const r = wrapRef.current?.getBoundingClientRect();
    if (!r) return;
    const width = listWidth(r.width, DENSITY_MIN_WIDTH_PX[panelDensity], window.innerWidth);
    const room = DENSITY_LIST_MAX_PX[panelDensity] + (plain ? PLAIN_SEARCH_PX : 0);
    setCoords({ ...listPosition(r, width, { width: window.innerWidth, height: window.innerHeight }, room), width });
  }, [panelDensity, plain]);
  React.useLayoutEffect(() => {
    if (!open) { setCoords(null); return; }
    updateCoords();
    // Reposition on resize and on scroll of ANY ancestor (capture:true —
    // scroll doesn't bubble), so the popup tracks the trigger instead of
    // drifting out of place while it's open.
    window.addEventListener("resize", updateCoords);
    document.addEventListener("scroll", updateCoords, true);
    return () => {
      window.removeEventListener("resize", updateCoords);
      document.removeEventListener("scroll", updateCoords, true);
    };
  }, [open, updateCoords]);

  const commit = React.useCallback(
    (o: T) => {
      if (multiple) {
        const exists = selectedIds.has(getOptionId(o));
        const next = exists
          ? selectedArr.filter((s) => getOptionId(s) !== getOptionId(o))
          : [...selectedArr, o];
        onChange(next);
        setQuery("");
        inputRef.current?.focus();
      } else {
        onChange(o);
        restoreFocus.current = true;
        close();
      }
    },
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [multiple, selectedArr, onChange, getOptionId, close, setQuery],
  );

  const doCreate = React.useCallback(async () => {
    if (!onCreate) return;
    await onCreate(query.trim());
    if (!multiple) close();
    else setQuery("");
  }, [onCreate, query, multiple, close, setQuery]);

  const onKeyDown = (e: React.KeyboardEvent<HTMLInputElement>) => {
    const last = (createPinned ? resultOffset + navigableResultsCount : navigableResultsCount + (bottomCreateVisible ? 1 : 0)) - 1;
    switch (e.key) {
      case "ArrowDown":
        e.preventDefault();
        setHighlighted(Math.min(highlighted + 1, Math.max(0, last)));
        break;
      case "ArrowUp":
        e.preventDefault();
        setHighlighted(Math.max(highlighted - 1, 0));
        break;
      case "Home":
        e.preventDefault();
        setHighlighted(0);
        break;
      case "End":
        e.preventDefault();
        setHighlighted(Math.max(0, last));
        break;
      case "Enter":
        e.preventDefault();
        if (hasCreateRow && highlighted === createIdx) void doCreate();
        else if (results[highlighted - resultOffset]) commit(results[highlighted - resultOffset]);
        break;
      case "Escape":
        e.preventDefault();
        restoreFocus.current = true;
        close();
        break;
      case "Tab":
        // Commit the highlighted option, then let focus move on: the button the picker closes into takes focus first, so the browser's own
        // Tab goes to the NEXT control after it and not from a search box that has just been removed.
        if (results[highlighted - resultOffset] && !multiple) {
          commit(results[highlighted - resultOffset]);
        } else {
          restoreFocus.current = true;
          close();
        }
        break;
    }
  };

  const openMenu = () => {
    if (disabled) return;
    setOpen(true);
  };

  const clear = (e: React.MouseEvent) => {
    e.stopPropagation();
    onChange(multiple ? [] : null);
  };

  const defaultCreateLabel = (q: string) => `Create “${q}”`;

  // Shared aria-activedescendant target for whichever input is currently on
  // screen (the inline field-mode input, or the plain-mode panel's own).
  // Checked create-row-first (not results-first): for a pinned row, index 0
  // IS the create row, and `results[0 - resultOffset]` would otherwise
  // wrongly try `results[-1]` before this branch ever got a chance.
  const activeDescendant = hasCreateRow && highlighted === createIdx
    ? `${baseId}-create`
    : results[highlighted - resultOffset]
      ? `${baseId}-opt-${highlighted - resultOffset}`
      : undefined;

  // field-mode + open: the trigger IS the search box (see the JSX below), so
  // the button never coexists with it — no toggle-to-close case to handle.
  const showInlineInput = !plain && open;

  return (
    <div ref={wrapRef} className="relative">
      {/* Trigger. chrome="field" (the default) merges the trigger and the
          search box into ONE control: clicking it turns it directly into a
          live text input right in place, so there is never a second,
          separate search box to notice and click into — typing starts
          immediately and the results drop down below this same box.
          chrome="plain" (the compact invoice-line "Change" chip) keeps the
          original click-to-open-a-panel design: it's a deliberately minimal
          override action on an already-filled line, not a primary search
          field, so turning it into a wide inline input would misrepresent
          it as more prominent than it's meant to be. */}
      {showInlineInput ? (
        <div
          className={cn(
            "flex w-full items-center gap-2 rounded-lg border border-brand bg-white ring-2 ring-brand",
            SIZE[size],
            className,
          )}
        >
          <Search size={13} className="flex-shrink-0 text-ps-hint" />
          <input
            ref={inputRef}
            id={baseId}
            role="combobox"
            aria-expanded="true"
            aria-controls={listboxId}
            aria-autocomplete="list"
            aria-activedescendant={activeDescendant}
            aria-label={ariaLabel}
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            onKeyDown={onKeyDown}
            placeholder={searchPlaceholder}
            autoComplete="off"
            className="w-full min-w-0 bg-transparent text-xs text-ps-body placeholder:text-ps-hint focus:outline-none"
          />
          {busy && <Loader2 size={13} className="flex-shrink-0 animate-spin text-ps-hint" />}
        </div>
      ) : (
        <button
          type="button"
          ref={triggerRef}
          id={baseId}
          disabled={disabled}
          aria-haspopup="listbox"
          aria-expanded={open}
          aria-label={ariaLabel}
          onClick={() => (open ? close() : openMenu())}
          onKeyDown={(e) => {
            if (!open && (e.key === "ArrowDown" || e.key === "Enter")) {
              e.preventDefault();
              openMenu();
            }
          }}
          className={cn(
            "items-center gap-2 text-left text-ps-body transition-colors focus:outline-none disabled:cursor-not-allowed disabled:text-ps-hint",
            plain
              ? "inline-flex rounded focus:ring-1 focus:ring-brand"
              : cn("flex w-full justify-between rounded-lg border border-ps-border bg-white focus:ring-2 focus:ring-brand disabled:bg-ps-bg", SIZE[size]),
            className,
          )}
        >
          <span
            className={cn(
              "truncate",
              !triggerLabel && (plain ? "text-3xs font-medium text-brand" : "text-ps-hint"),
            )}
          >
            {!multiple && selectedArr[0] && renderTrigger
              ? renderTrigger(selectedArr[0])
              : triggerLabel || placeholder}
          </span>
          {!plain && (
            <span className="flex flex-shrink-0 items-center gap-1">
              {clearable && !multiple && selectedArr.length > 0 && !disabled && (
                <span
                  role="button"
                  tabIndex={-1}
                  aria-label="Clear"
                  onClick={clear}
                  className="rounded p-0.5 text-ps-disabled hover:text-state-problem"
                >
                  <X size={13} />
                </span>
              )}
              <ChevronsUpDown size={13} className="text-ps-hint" />
            </span>
          )}
        </button>
      )}

      {open && coords && (
        <div
          style={{ position: "fixed", top: coords.top, bottom: coords.bottom, left: coords.left, width: coords.width, maxHeight: coords.maxHeight }}
          data-opens={coords.bottom !== undefined ? "up" : "down"}
          className="z-40 flex flex-col overflow-hidden rounded-lg border border-ps-border bg-white shadow-lg"
        >
          {/* Search box — only for chrome="plain", whose trigger stays a
              static button/chip even while open (see above), so its search
              box still lives here, inside the panel, exactly as before. */}
          {plain && (
            <div className="flex items-center gap-2 border-b border-ps-border px-2.5 py-2 focus-within:ring-2 focus-within:ring-inset focus-within:ring-brand">
              <Search size={13} className="flex-shrink-0 text-ps-hint" />
              <input aria-label={ariaLabel ? `Search ${ariaLabel}` : (searchPlaceholder ?? "Search")}
                ref={inputRef}
                id={inputId}
                role="combobox"
                aria-expanded="true"
                aria-controls={listboxId}
                aria-autocomplete="list"
                aria-activedescendant={activeDescendant}
                value={query}
                onChange={(e) => setQuery(e.target.value)}
                onKeyDown={onKeyDown}
                placeholder={searchPlaceholder}
                autoComplete="off"
                className="w-full bg-transparent text-xs text-ps-body placeholder:text-ps-hint focus:outline-none"
              />
              {busy && <Loader2 size={13} className="flex-shrink-0 animate-spin text-ps-hint" />}
            </div>
          )}

          {/* Results */}
          <div
            ref={listRef}
            id={listboxId}
            role="listbox"
            aria-label={ariaLabel}
            className={cn("min-h-0 flex-1 overflow-y-auto py-1", panelDensity === "spacious" ? "max-h-[28rem]" : "max-h-64")}
          >
            {/* Pinned "+ Create" row (QuickBooks-style): always the first
                row, above everything else — unaffected by loading/error/
                empty state, so there's always something actionable on
                screen even while results are still loading. */}
            {createPinned && (
              <div
                id={`${baseId}-create`}
                data-idx={createIdx}
                role="option"
                aria-selected={false}
                onMouseDown={(e) => e.preventDefault()}
                onMouseEnter={() => setHighlighted(createIdx)}
                onClick={() => void doCreate()}
                className={cn(
                  "flex cursor-pointer items-center gap-1.5 border-b border-ps-border px-3 py-1.5 text-xs text-brand",
                  highlighted === createIdx ? "bg-brand-surface" : "hover:bg-ps-bg",
                )}
              >
                <Plus size={13} className="flex-shrink-0" />
                <span className="truncate">{emptyCreateLabel ?? (createLabel ?? defaultCreateLabel)(query.trim())}</span>
              </div>
            )}

            {displayError ? (
              <div className="px-3 py-3 text-center text-2xs text-state-problem">
                {displayError}.{" "}
                <button type="button" onClick={doRetry} className="underline hover:text-state-problem">
                  Retry
                </button>
              </div>
            ) : results.length === 0 && (busy || !bottomCreateVisible) ? (
              <div className="px-3 py-3 text-center text-2xs text-ps-hint">
                <p>{busy ? "Loading…" : emptyText}</p>
                {/* Offered before typing when emptyCreateLabel is set (an
                    entirely empty list, e.g. a new client's catalogue), or
                    once a query exists even below minChars — either way,
                    onCreate must never be reachable ONLY via a 2+ character
                    search with no visible entry point. Suppressed while a
                    search is still in flight (recent-fetch OR a typed query's
                    debounced search) so it never flashes a "create new"
                    affordance for an item that already exists and simply
                    hasn't loaded yet — `showCreate` itself goes true the
                    instant 2+ characters are typed (it only checks the
                    STALE/empty `asyncResults` from before this keystroke),
                    so without this gate the create row renders every time,
                    on every search, for the entire round-trip, regardless of
                    whether the real match is about to arrive. Also skipped
                    entirely when createPinned — the pinned row above already
                    covers it, so this would just be a duplicate. */}
                {!createPinned && !busy && onCreate && (emptyCreateLabel != null || query.trim().length > 0) && (
                  <button
                    type="button"
                    onMouseDown={(e) => e.preventDefault()}
                    onClick={() => void doCreate()}
                    className="mt-2 inline-flex items-center gap-1 text-xs font-medium text-link hover:text-link-hover"
                  >
                    <Plus size={13} className="flex-shrink-0" />
                    {emptyCreateLabel ?? (createLabel ?? defaultCreateLabel)(query.trim())}
                  </button>
                )}
              </div>
            ) : (
              <>
                {results.map((o, i) => {
                  const idx = i + resultOffset;
                  const selected = isSel(o);
                  const active = idx === highlighted;
                  return (
                    <div
                      key={getOptionId(o)}
                      id={`${baseId}-opt-${i}`}
                      data-idx={idx}
                      role="option"
                      aria-selected={selected}
                      onMouseDown={(e) => e.preventDefault()}
                      onMouseEnter={() => setHighlighted(idx)}
                      onClick={() => commit(o)}
                      className={cn(
                        "flex cursor-pointer items-center justify-between gap-2",
                        panelDensity === "spacious" ? "px-3.5 py-2.5" : "px-3 py-1.5",
                        active ? "bg-brand-surface" : "hover:bg-ps-bg",
                      )}
                    >
                      {renderOption ? (
                        renderOption(o, { selected })
                      ) : (
                        <span className="min-w-0">
                          <span className="block truncate text-xs text-ps-ink">{getLabel(o)}</span>
                          {getSecondary?.(o) && (
                            <span className="block truncate text-3xs text-ps-hint">
                              {getSecondary(o)}
                            </span>
                          )}
                        </span>
                      )}
                      {selected && <Check size={13} className="flex-shrink-0 text-brand" />}
                    </div>
                  );
                })}
                {more > 0 && (
                  <p className="border-t border-ps-border px-3 py-2 text-center text-2xs text-ps-label" data-more={more}>
                    {more.toLocaleString("en-IN")} more. Type part of the name to find one.
                  </p>
                )}

                {bottomCreateVisible && (
                  <div
                    id={`${baseId}-create`}
                    data-idx={createIdx}
                    role="option"
                    aria-selected={false}
                    onMouseDown={(e) => e.preventDefault()}
                    onMouseEnter={() => setHighlighted(createIdx)}
                    onClick={() => void doCreate()}
                    className={cn(
                      "flex cursor-pointer items-center gap-1.5 border-t border-ps-border px-3 py-1.5 text-xs text-brand",
                      highlighted === createIdx ? "bg-brand-surface" : "hover:bg-ps-bg",
                    )}
                  >
                    <Plus size={13} className="flex-shrink-0" />
                    <span className="truncate">{(createLabel ?? defaultCreateLabel)(query.trim())}</span>
                  </div>
                )}
              </>
            )}
          </div>
        </div>
      )}
    </div>
  );
}

// React.forwardRef erases the generic <T> on a plain assignment; cast back to
// a generic call signature so existing `<Combobox<Foo> .../>` call sites
// (with or without a ref) keep their per-caller type inference.
export const Combobox = React.forwardRef(ComboboxInner) as <T>(
  props: ComboboxProps<T> & { ref?: React.ForwardedRef<ComboboxHandle> },
) => React.ReactElement | null;

"use client";

/**
 * Products & Services management — the ONE reusable UI (list, search, sort,
 * filter, bulk-select, create/edit/archive/delete). There is no standalone
 * page for it; it only ever slides in as a half-screen overlay (backdrop +
 * close affordance) from ServiceCataloguePicker's "+ Add Product/Service"
 * row on a Sales Invoice line, so a CA who wants to browse/create/edit/
 * archive/delete products never has to leave the invoice they're drafting.
 *
 * `onPick`, when provided, adds a click-to-select affordance on top of the
 * normal management actions (row click selects; the Edit/Archive/Delete
 * buttons still work independently — DataTable's actions column already
 * stops click propagation). Omit it for pure management.
 */
import { Button } from "@/components/ui/button";
import { useState, useEffect, useCallback, useRef, useMemo } from "react";
import { Plus, Pencil, Archive, RotateCcw, Trash2, BookMarked, Upload, X } from "lucide-react";
import { api, type ApiResp } from "@/lib/api/index";
import { confirmDialog } from "@/components/ui/confirm-dialog";
import { ProductServiceFormModal } from "@/components/catalogue/ProductServiceFormModal";
import {
  formatServiceRate, formatServicePrice, formatServiceKind, type ServiceCatalogueItem,
} from "@/lib/catalogue/service";
import { RatesOutOfDate } from "@/components/gst/RatesOutOfDate";
import CsvImportModal from "@/components/LazyCsvImportModal";
import type { ImportRow } from "@/components/CsvImportModal";
import { Modal } from "@/components/ui/modal";
import { Drawer } from "@/components/ui/drawer";
import { buildServices, SERVICE_IMPORT_COLUMNS } from "@/lib/imports/mappers";
import { DataTable, exportSelectedAction } from "@/components/ui/data-table";
import type { Column, FilterDef } from "@/lib/table/types";
import { PageHeader } from "@/components/ui/page-header";
import { DateInput } from "@/components/ui/date-input";
import { useDateProblems, useDateRefusal } from "@/lib/dates/useDateProblems";
import { EmptyStateAction, EmptyStateActions } from "@/components/ui/empty-state-action";

// Generous, not enforced by the API — but a ceiling either way, so whether it
// was reached has to be visible rather than silently shortening the table.
const CATALOGUE_FETCH_LIMIT = 500;

export function ProductServiceManagerPanel({
  clientId,
  onClose,
  onPick,
}: {
  clientId: string;
  /** The panel's own close button + backdrop click. */
  onClose: () => void;
  /** When set, picking a row (click, or its own affordance) hands the item
   * back to the caller — used by ServiceCataloguePicker so the invoice line
   * gets auto-filled exactly like a normal search result. */
  onPick?: (item: ServiceCatalogueItem) => void;
}) {
  const [items, setItems] = useState<ServiceCatalogueItem[]>([]);
  const [capped, setCapped] = useState(false);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(false);
  const [editing, setEditing] = useState<ServiceCatalogueItem | "new" | null>(null);
  // Import is a two-step flow: first capture ONE opening-balance "as of"
  // date for the whole file (an opening-stock import is a single conversion
  // event, not N independent ones — see handleImport), then the normal
  // upload/preview/import CsvImportModal.
  const [importStep, setImportStep] = useState<"closed" | "date" | "csv">("closed");
  const [openingBalanceDate, setOpeningBalanceDate] = useState("");
  // The one date the whole file's opening stock is "as of". A blank one defaults to the client's financial-year start, so text that is not
  // a date would have dated every opening balance in the file to a day nobody chose: Continue refuses it in the date's own sentence (frontend_ux-19).
  const openingDates = useDateProblems();
  const openingRefusal = useDateRefusal(openingDates.first);
  const [toast, setToast] = useState<{ msg: string; kind: "success" | "error" | "warning" } | null>(null);
  // This row's request is in flight. These handlers had no loading state at
  // all, so the button was never disabled and a second click sent it again.
  const [rowBusy, setRowBusy] = useState(false);
  const toastTimer = useRef<ReturnType<typeof setTimeout> | null>(null);

  function showToast(msg: string, kind: "success" | "error" | "warning") {
    setToast({ msg, kind });
    if (toastTimer.current) clearTimeout(toastTimer.current);
    // A warning carries a sentence to read (what the save did not do), so it stays longer than a confirmation.
    toastTimer.current = setTimeout(() => setToast(null), kind === "warning" ? 15000 : 3500);
  }

  // Whole catalogue, once per client — DataTable owns search/sort/filter/
  // pagination over it client-side (SMB scale; matches every other roster).
  const load = useCallback(async () => {
    if (!clientId || clientId === "_placeholder") return;
    setLoading(true);
    setError(false);
    try {
      const res = (await api.serviceCatalogue.list(clientId, {
        include_archived: true,
        limit: CATALOGUE_FETCH_LIMIT,
      })) as ApiResp<ServiceCatalogueItem[]>;
      if (!res.success) { setError(true); return; }
      setItems(res.data ?? []);
      // A ceiling that is reached silently makes the table's "of N" the cap
      // rather than the count. Same detection the Relationships registry uses.
      setCapped((res.data ?? []).length >= CATALOGUE_FETCH_LIMIT);
    } catch {
      setError(true);
    } finally {
      setLoading(false);
    }
  }, [clientId]);

  useEffect(() => { load(); }, [load]);

  async function setActive(item: ServiceCatalogueItem, is_active: boolean) {
    setRowBusy(true);
    try {
    try {
      const res = (await api.serviceCatalogue.update(item.id, { is_active })) as ApiResp<unknown>;
      if (!res.success) throw new Error(res.error ?? "Update failed");
      showToast(`${item.name} ${is_active ? "restored" : "archived"}`, "success");
      load();
    } catch (e) {
      showToast(e instanceof Error ? e.message : "Update failed", "error");
    }
  } finally { setRowBusy(false); }
  }

  // Permanent delete — the backend only allows this when the item has never
  // been linked to a real, non-draft/cancelled invoice/bill/note line, and
  // has no inventory stock movement history; otherwise it rejects with
  // success:false and a message pointing at Archive instead, which we
  // surface via the same error toast rather than a generic failure.
  async function deleteItem(item: ServiceCatalogueItem) {
    setRowBusy(true);
    try {
    const ok = await confirmDialog({
      message: `Permanently delete "${item.name}"? This cannot be undone.`,
      danger: true,
    });
    if (!ok) return;
    try {
      const res = (await api.serviceCatalogue.delete(item.id)) as ApiResp<unknown>;
      if (!res.success) throw new Error(res.error ?? "Delete failed");
      showToast(`${item.name} deleted`, "success");
      load();
    } catch (e) {
      showToast(e instanceof Error ? e.message : "Delete failed", "error");
    }
  } finally { setRowBusy(false); }
  }

  // Bulk actions mirror the Customers tab's pattern (sales/page.tsx): no
  // pre-check GET — the backend re-validates on every call, so a blocked row
  // is just reported as a failure rather than fetched twice. Skips rows
  // already in the target state (e.g. archiving an already-archived row)
  // rather than erroring on them.
  async function bulkArchive(selected: ServiceCatalogueItem[]): Promise<boolean> {
    const targets = selected.filter((s) => s.is_active);
    let archived = 0;
    const failures: string[] = [];
    await Promise.all(targets.map(async (s) => {
      try {
        const res = (await api.serviceCatalogue.update(s.id, { is_active: false })) as ApiResp<unknown>;
        if (!res.success) throw new Error(res.error ?? "failed");
        archived++;
      } catch (e) {
        failures.push(`${s.name}: ${e instanceof Error ? e.message : "failed"}`);
      }
    }));
    const skipped = selected.length - targets.length;
    const parts: string[] = [];
    if (archived) parts.push(`${archived} archived`);
    if (skipped) parts.push(`${skipped} already archived`);
    if (failures.length) parts.push(`${failures.length} failed (${failures.slice(0, 3).join("; ")}${failures.length > 3 ? "…" : ""})`);
    showToast(parts.join(", ") || "Nothing to do", failures.length ? "error" : "success");
    if (archived) load();
    return failures.length === 0;
  }

  async function bulkRestore(selected: ServiceCatalogueItem[]): Promise<boolean> {
    const targets = selected.filter((s) => !s.is_active);
    let restored = 0;
    const failures: string[] = [];
    await Promise.all(targets.map(async (s) => {
      try {
        const res = (await api.serviceCatalogue.update(s.id, { is_active: true })) as ApiResp<unknown>;
        if (!res.success) throw new Error(res.error ?? "failed");
        restored++;
      } catch (e) {
        failures.push(`${s.name}: ${e instanceof Error ? e.message : "failed"}`);
      }
    }));
    const skipped = selected.length - targets.length;
    const parts: string[] = [];
    if (restored) parts.push(`${restored} restored`);
    if (skipped) parts.push(`${skipped} already active`);
    if (failures.length) parts.push(`${failures.length} failed (${failures.slice(0, 3).join("; ")}${failures.length > 3 ? "…" : ""})`);
    showToast(parts.join(", ") || "Nothing to do", failures.length ? "error" : "success");
    if (restored) load();
    return failures.length === 0;
  }

  async function bulkDelete(selected: ServiceCatalogueItem[]): Promise<boolean> {
    let deleted = 0;
    const failures: string[] = [];
    await Promise.all(selected.map(async (s) => {
      try {
        const res = (await api.serviceCatalogue.delete(s.id)) as ApiResp<unknown>;
        if (!res.success) throw new Error(res.error ?? "failed");
        deleted++;
      } catch (e) {
        failures.push(`${s.name}: ${e instanceof Error ? e.message : "failed"}`);
      }
    }));
    const summary = failures.length
      ? `${deleted} deleted, ${failures.length} failed (${failures.slice(0, 3).join("; ")}${failures.length > 3 ? "…" : ""})`
      : `${deleted} item${deleted !== 1 ? "s" : ""} deleted`;
    showToast(summary, failures.length ? "error" : "success");
    if (deleted) load();
    return failures.length === 0;
  }

  /** Bulk-import products/services through /api/service-catalogue/bulk — one
   *  request for the whole file instead of one POST per row. Only Name is
   *  mandatory; everything else (kind, category, HSN/SAC, GST rate, prices,
   *  notes) is optional, matching the single-create form. */
  async function handleImport(
    rows: ImportRow[]
  ): Promise<{ imported: number; errors: string[]; skipped: number; skippedDetail: string[] }> {
    const { records, errors } = buildServices(rows, clientId);
    if (records.length === 0) return { imported: 0, errors, skipped: 0, skippedDetail: [] };

    let imported = 0;
    let skipped = 0;
    const skippedDetail: string[] = [];
    const res = (await api.serviceCatalogue.bulkCreate(records, openingBalanceDate)) as ApiResp<{
      created: unknown[];
      duplicates: { name?: string }[];
      errors: { name?: string; error: string }[];
      // What the server did NOT do about the opening stock the file asked for (POST-A-092): its own sentence, shown as written.
      opening_stock?: { message: string | null };
    }>;
    if (res.success && res.data) {
      imported = res.data.created.length;
      for (const d of res.data.duplicates) {
        skipped++;
        skippedDetail.push(`"${d.name ?? "?"}" already exists — skipped`);
      }
      for (const e of res.data.errors) {
        errors.push(`"${e.name ?? "?"}": ${e.error}`);
      }
      // The products were created; their opening stock may not have been. The server says which, and the screen does not
      // reword it or count it, so a stock list that did not land is never read as "imported".
      if (res.data.opening_stock?.message) errors.push(res.data.opening_stock.message);
    } else {
      errors.push(res.error ?? "Bulk import failed");
    }

    if (imported > 0) load();
    return { imported, errors, skipped, skippedDetail };
  }

  function handlePick(item: ServiceCatalogueItem, opts?: { stayOpen?: boolean }) {
    if (!onPick) return;
    onPick(item);
    // Fire-and-forget usage bump, same as ServiceCataloguePicker's direct
    // search-result pick — keeps recent/frequent ranking accurate regardless
    // of whether the CA picked via the fast dropdown or this panel.
    api.serviceCatalogue.recordUsed(item.id).catch(() => { /* a usage count nobody waits for; the pick itself has already been made */ });
    // A product created from an invoice or bill line is handed to that line and the panel closes, which would take the panel's own toast
    // with it: when the server has a sentence about the opening stock that was not recorded, the panel stays open so it can be read.
    if (!opts?.stayOpen) onClose();
  }

  // ── DataTable columns / filters ───────────────────────────────────────────
  const columns: Column<ServiceCatalogueItem>[] = useMemo(() => [
    { key: "name", header: "Name", accessor: (s) => s.name, searchable: true, sortable: true, sticky: true, hideable: false,
      render: (s) => (
        <div>
          <p className="font-medium text-ps-ink">
            {s.name}
            <span className="ml-2 text-3xs uppercase tracking-wide text-ps-hint">{formatServiceKind(s.kind)}</span>
            {!s.is_active && <span className="ml-2 text-3xs uppercase tracking-wide text-ps-hint">archived</span>}
          </p>
          {s.description && <p className="text-2xs text-ps-hint truncate max-w-[280px]">{s.description}</p>}
        </div>
      ) },
    { key: "hsn_sac", header: "SAC/HSN", accessor: (s) => s.hsn_sac ?? "", searchable: true,
      render: (s) => <span className="font-mono text-ps-label">{s.hsn_sac || "—"}</span> },
    // Stock on hand — kind='good' only (migration 188). A service row shows
    // "—", never 0, since a service was never stock-tracked to begin with.
    { key: "stock_qty_units", header: "Stock", accessor: (s) => (s.kind === "good" ? s.stock_qty_units ?? 0 : 0), sortable: true, align: "right",
      render: (s) => {
        if (s.kind !== "good") return <span className="text-ps-hint">—</span>;
        const qty = s.stock_qty_units ?? 0;
        const label = Number.isInteger(qty) ? String(qty) : qty.toFixed(3).replace(/\.?0+$/, "");
        return <span className={`font-mono ${qty < 0 ? "text-state-problem" : "text-ps-body"}`}>{label}</span>;
      } },
    { key: "gst_rate_bps", header: "GST", accessor: (s) => s.gst_rate_bps ?? 0, sortable: true, align: "right",
      render: (s) => <span className="text-ps-body">{formatServiceRate(s.gst_rate_bps) || "—"}</span> },
    { key: "default_rate_paise", header: "Selling price", accessor: (s) => s.default_rate_paise ?? 0, sortable: true, align: "right",
      render: (s) => <span className="font-mono text-ps-body">{formatServicePrice(s.default_rate_paise) || "—"}</span> },
  ], []);

  const filters: FilterDef<ServiceCatalogueItem>[] = useMemo(() => [
    { key: "is_active", label: "Status", type: "select", accessor: (s) => (s.is_active ? "active" : "inactive"), options: [
      { value: "active", label: "Active" },
      { value: "inactive", label: "Archived" },
    ] },
  ], []);

  const body = (
    <div className="space-y-5">
      {toast && (
        <div className={`fixed top-4 right-4 z-[70] max-w-sm px-4 py-2 rounded-lg text-sm shadow-lg ${toast.kind === "success" ? "bg-state-ready text-white" : toast.kind === "warning" ? "bg-state-attention-surface border border-state-attention-border text-state-attention" : "bg-state-problem text-white"}`}>
          {toast.msg}
        </div>
      )}

      <PageHeader
        icon={<BookMarked size={18} className="text-brand" />}
        title="Products &amp; Services"
        subtitle={onPick
              ? "Search, pick, or manage this client's billing presets without leaving the invoice."
              : "Reusable billing presets for this client. Products (kind='good') also track stock and moving-average cost — see the Inventory tab for full ledger detail."}
        actions={
          <div className="flex items-center gap-2">
            <button
              type="button"
              onClick={() => { setOpeningBalanceDate(""); openingRefusal.clear(); setImportStep("date"); }}
              className="flex items-center gap-1.5 text-sm border border-ps-border text-ps-label px-3.5 py-2 rounded-lg hover:bg-ps-bg whitespace-nowrap"
            >
              <Upload size={15} /> Import
            </button>
            <button
              type="button"
              onClick={() => setEditing("new")}
              className="flex items-center gap-1.5 text-sm bg-gold text-brand-dark px-3.5 py-2 rounded-lg hover:bg-gold-hover whitespace-nowrap"
            >
              <Plus size={15} /> New Product/Service
            </button>
          </div>
        }
      />

      {/* The ceiling was reached: the table below is a PREFIX of the catalogue
          and its "of N" is the cap, not the count. */}
      {capped && (
        <div className="rounded-lg border border-state-attention-border bg-state-attention-surface px-3 py-2 text-xs text-state-attention">
          Showing the first {CATALOGUE_FETCH_LIMIT} items — there may be more.
          Search to narrow the list.
        </div>
      )}

      {!loading && (
        <RatesOutOfDate load={() => api.serviceCatalogue.rateCheck(clientId)} asked={items}
          nameOf={(id) => items.find((i) => i.id === id)?.name ?? null} onOpen={(id) => setEditing(items.find((i) => i.id === id) ?? null)} />
      )}

      {/* Table — shared DataTable (search, sort, filters, pagination, export, bulk-select) */}
      <DataTable
        data={items}
        columns={columns}
        filters={filters}
        getRowId={(s) => s.id}
        loading={loading}
        error={error ? "Couldn't load Products & Services" : null}
        onRetry={load}
        onRefresh={load}
        searchPlaceholder="Search by name, SAC/HSN or description…"
        initialSort={{ key: "name", dir: "asc" }}
        initialFilters={{ is_active: "active" }}
        exportFilename="products-services"
        persistKey="products-services"
        emptyTitle="No products or services yet"
        emptyAction={
          <EmptyStateActions>
            <EmptyStateAction requires={["accounting", "write"]} label="Create the first one"
              onClick={() => setEditing("new")} />
          </EmptyStateActions>
        }
        onRowClick={onPick ? handlePick : undefined}
        bulkActions={[
          {
            id: "archive",
            label: "Archive",
            icon: <Archive size={13} />,
            confirm: "Archive the selected products/services? They will no longer appear in the invoice picker. Existing invoices are unaffected and this can be undone.",
            run: bulkArchive,
          },
          {
            id: "restore",
            label: "Restore",
            icon: <RotateCcw size={13} />,
            run: bulkRestore,
          },
          {
            id: "delete-permanent",
            label: "Delete permanently",
            icon: <Trash2 size={13} />,
            variant: "danger",
            confirm: "Permanently delete the selected products/services? Any item still in use (an invoice, bill, note, or with stock history) will be skipped. This cannot be undone.",
            run: bulkDelete,
          },
          exportSelectedAction("products-services-selected.csv", columns),
        ]}
        rowActions={(s) => (
          <div className="flex items-center justify-end gap-1">
            {onPick && (
              <button type="button" onClick={(e) => { e.stopPropagation(); handlePick(s); }} className="px-2 py-1 text-2xs font-medium text-brand hover:bg-brand-surface rounded" aria-label={`Select ${s.name}`}>
                Select
              </button>
            )}
            <button type="button" onClick={() => setEditing(s)} className="p-1.5 text-ps-label hover:text-brand hover:bg-brand-surface rounded" aria-label="Edit"><Pencil size={14} /></button>
            {s.is_active ? (
              <Button variant="plain" size="none" spinner={false} type="button" disabled={rowBusy} onClick={() => setActive(s, false)} className="p-1.5 text-ps-label hover:text-state-attention hover:bg-state-attention-hover rounded" aria-label="Archive"><Archive size={14} /></Button>
            ) : (
              <Button variant="plain" size="none" spinner={false} type="button" disabled={rowBusy} onClick={() => setActive(s, true)} className="p-1.5 text-ps-label hover:text-state-ready hover:bg-state-ready-surface rounded" aria-label="Restore"><RotateCcw size={14} /></Button>
            )}
            <Button variant="plain" size="none" spinner={false} type="button" disabled={rowBusy} onClick={() => deleteItem(s)} className="p-1.5 text-ps-label hover:text-state-problem hover:bg-state-problem-hover rounded" aria-label="Delete"><Trash2 size={14} /></Button>
          </div>
        )}
      />

      {editing && (
        <ProductServiceFormModal
          clientId={clientId}
          existing={editing === "new" ? null : editing}
          onClose={() => setEditing(null)}
          onSaved={(item) => {
            setEditing(null);
            showToast(`${item.name} ${editing === "new" ? "created" : "updated"}`, "success");
            load();
            // A fresh create in picker mode is almost always meant for THIS
            // line — hand it straight back, same as the old create-only flow.
            if (onPick && editing === "new") handlePick(item, { stayOpen: Boolean(item.opening_stock?.message) });
          }}
          onError={(msg) => showToast(msg, "error")}
          onNotice={(msg) => showToast(msg, "warning")}
        />
      )}

      {importStep === "date" && (
        <Modal title="Opening stock date" onClose={() => setImportStep("closed")} maxWidthClass="max-w-md">
          <p className="text-sm text-ps-label">
            If your file sets opening stock (quantity/value) for any products, what date is that stock <strong>as of</strong>?
            This is when the stock existed — not today, or whenever you happen to be importing. Leave blank to default to your client&apos;s financial-year start.
          </p>
          <label className="block space-y-1">
            <span className="block text-xs font-medium text-ps-label">Opening balance as of (optional)</span>
            <DateInput
              id="catalogue-import-opening-date"
              autoFocus
              value={openingBalanceDate}
              onChange={setOpeningBalanceDate}
              onStateChange={openingDates.watch("opening", "Opening balance as of")}
              className="w-full px-3 py-1.5 text-sm border border-ps-border rounded-lg focus:outline-none focus:ring-2 focus:ring-brand"
            />
          </label>
          <p className="text-xs text-ps-hint">No opening stock in this file? Leave this blank and continue — it&apos;s ignored for rows with no opening quantity/value.</p>
          {openingRefusal.shown && <p role="alert" className="text-xs text-state-problem">{openingRefusal.shown}</p>}
          <div className="flex justify-end gap-2 pt-1">
            <button type="button" onClick={() => setImportStep("closed")} className="text-sm px-3.5 py-1.5 border border-ps-border rounded-lg hover:bg-ps-bg">Cancel</button>
            <button type="button"
              onClick={() => {
                if (openingDates.first) { openingRefusal.refuse(); return; }
                openingRefusal.clear();
                setImportStep("csv");
              }}
              className="text-sm px-4 py-1.5 bg-gold text-brand-dark rounded-lg hover:bg-gold-hover">Continue</button>
          </div>
        </Modal>
      )}

      {importStep === "csv" && (
        <CsvImportModal
          title="Import Products & Services"
          columns={SERVICE_IMPORT_COLUMNS}
          templateFilename="products-services-template.csv"
          onImport={handleImport}
          onClose={() => setImportStep("closed")}
        />
      )}
    </div>
  );

  // A side sheet from the right, and the shared one (POST-A-130): it has a name a screen reader announces, keeps Tab inside, closes on
  // Escape and on a click beside it, holds the page behind it still and gives focus back to the picker that opened it. The hand-built
  // layer this replaces did the click beside it and nothing else.
  //
  // DRAWN IN <body> (the shared sheet is), because a host may render this picker INSIDE its own <form> — /practice/billing does, around
  // the new-schedule fields — and a button in a form's DOM subtree is that form's submit button unless it says otherwise. Enter in the
  // create dialog's Name field then submitted the OUTER form, whose default button was this panel's Close: the panel vanished and nothing
  // was saved, while clicking Create also submitted the host's schedule. `type="button"` on every button here is the second half; the
  // body is what covers the ones this file does not own (DataTable's toolbar, the CSV import dialog). React events still bubble through
  // the React tree, so a host's onClick handlers see these clicks exactly as before — only native form submission stops.
  //
  // A dialog opened from here (the product form, the opening-stock date, the import, a confirmation) is drawn above this sheet whatever
  // its own level (`lib/ui/inBody`), and Escape reaches only the one on top (`lib/ui/overlayStack`).
  //
  // HELD WHILE A ROW'S REQUEST IS OUT. Archive, Restore and Delete answer in this sheet's own notice; closed before the answer, a refusal
  // was shown nowhere. So Escape, a click beside the sheet and its close button wait for the answer.
  const close = () => { if (!rowBusy) onClose(); };
  return (
    <Drawer open onClose={close} ariaLabel="Products and Services" widthClass="sm:max-w-3xl">
      <div className="relative min-h-full bg-ps-bg p-4 sm:p-6 pt-14">
        <button
          type="button"
          onClick={close}
          disabled={rowBusy}
          aria-label="Close"
          className="absolute right-4 top-4 rounded-lg p-1.5 text-ps-hint hover:bg-white hover:text-ps-body disabled:opacity-40"
        >
          <X size={18} />
        </button>
        {body}
      </div>
    </Drawer>
  );
}

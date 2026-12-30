"use client";

/**
 * The client Sales screen's Credit Notes tab, in a file of its own and loaded when the tab is opened (POST-A-133). Moved unchanged
 * from `app/clients/[id]/sales/page.tsx`.
 */
import { noteHref, usePanelAddress } from "@/lib/navigation/panelAddress";
import { Callout } from "@/components/ui/callout";
import Link from "next/link";
import { rowMenuAt, type RowMenuPlace } from "@/lib/ui/rowMenuPosition";
import { useState, useEffect, useCallback, useMemo, useRef } from "react";
import { Plus, CheckCircle, Upload, Trash2, Loader2, MoreHorizontal } from "lucide-react";
import FinancialYearPicker from "@/components/FinancialYearPicker";
import { getSupabaseClient } from "@/lib/supabase/client";
import { selectAll } from "@/lib/supabase/selectAll";
import { formatPaise } from "@/lib/services/formatting";
import { DataTable, exportSelectedAction } from "@/components/ui/data-table";
import type { Column, FilterDef } from "@/lib/table/types";
import { bulkStockNotMovedSentence, bulkStockSentence, joinSentences, stockEffectProblem, stockEffectSummary, stockNotMovedSentence } from "@/lib/documents/stockEffect";
import { mapWithConcurrency } from "@/lib/table/concurrency";
import CsvImportModal from "@/components/LazyCsvImportModal";
import { RatesIncludeGstChoice } from "@/components/invoices/RatesIncludeGstChoice";
import { importNotesOf, noteCreatePath } from "@/lib/imports/noteImport";
import type { ImportRow } from "@/components/CsvImportModal";
import { buildSalesCreditNotes, SALES_CREDIT_NOTE_IMPORT_COLUMNS, type SalesServiceRef } from "@/lib/imports/mappers";
import { SalesCreditNoteViewDrawer } from "@/components/sales/SalesCreditNoteViewDrawer";
import type { SalesCreditNoteDetail } from "@/components/sales/SalesCreditNoteEditor";
import { writeSalesCreditNoteDuplicateSeed } from "@/lib/sales/salesCreditNoteDuplicateSeed";
import { type ServiceCatalogueItem } from "@/lib/catalogue/service";
import { useRouter } from "next/navigation";
import { apiCall, getAuthToken, fmt, STATUS_BADGE, type Customer, HELD_DIALOG_MS } from "@/lib/invoices/shared";
import { confirmDialog } from "@/components/ui/confirm-dialog";
import { RowMenu } from "@/components/ui/row-menu";
import { Button } from "@/components/ui/button";
import { EmptyStateAction, EmptyStateActions } from "@/components/ui/empty-state-action";
import { formatDate } from "@/lib/dates/format";
import { Toast, fyRange, CreditNote, lookupOriginalInvoices } from "@/components/sales/salesShared";
import { statusWords } from "@/lib/text/statusWords";
import type { Body } from "@/lib/api/contract";

// ── Credit Notes Tab ───────────────────────────────────────────────────────

export default function CreditNotes({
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
  const router = useRouter();
  const [creditNotes, setCreditNotes] = useState<CreditNote[]>([]);
  const [customers, setCustomers] = useState<Customer[]>([]);
  // Client's own Product/Service catalogue, needed only for the CSV import's
  // product_service resolver. apex-sales-purchases-10: this used to ALSO load
  // the full (unpaged-in-spirit, not-FY-scoped) invoice list on every mount of
  // this tab purely to resolve an import's invoice_no column — for a client
  // with thousands of invoices, opening an empty Credit Notes tab paged the
  // whole invoice table. handleImport below fetches only the numbers the
  // uploaded rows actually reference, right before building the notes.
  const [services, setServices] = useState<ServiceCatalogueItem[]>([]);
  const [showImport, setShowImport] = useState(false);
  const [loading, setLoading] = useState(true);
  // True when the LAST credit-note fetch failed (thrown OR a non-null PostgREST
  // error from selectAll, which never throws) rather than genuinely finding no
  // credit notes — otherwise a failed load reads as an empty FY (audit M17).
  const [loadFailed, setLoadFailed] = useState(false);
  const [toast, setToast] = useState<{ msg: string; type: "success" | "error" | "warning" } | null>(null);
  const toastTimer = useRef<ReturnType<typeof setTimeout> | null>(null);
  const [issuingId, setIssuingId] = useState<string | null>(null);
  const [menu, setMenu] = useState<({ id: string } & RowMenuPlace) | null>(null);
  const [detailId, setDetailId] = useState<string | null>(null);

  const load = useCallback(async () => {
    setLoading(true);
    setLoadFailed(false);
    const supabase = getSupabaseClient();
    const { start, end } = fyRange(financialYear);

    try {
      const [{ data: cnData, error: cnError }, { data: custData }, { data: servicesData }] = await Promise.all([
        selectAll(() => supabase
          .from("credit_notes")
          .select(
            "id, credit_note_no, credit_note_date, customer_id, sales_invoice_id, reason, taxable_amount_paise, cgst_paise, sgst_paise, igst_paise, total_paise, status, customers(name), client_sales_invoices(invoice_no)"
          )
          .eq("client_id", clientId)
          .gte("credit_note_date", start)
          .lte("credit_note_date", end)
          .order("credit_note_date", { ascending: false })
          .order("id")),
        selectAll(() => supabase
          .from("customers")
          .select("id, name, gstin, state_code, pan, tan, email, phone, city, state, opening_balance_paise, credit_days, is_active")
          .eq("client_id", clientId)
          .eq("is_active", true)
          .order("name")
          .order("id")),
        selectAll(() => supabase
          .from("service_catalogue")
          .select("id, name, description, hsn_sac, gst_rate_bps, default_rate_paise, unit, kind, is_active")
          .eq("client_id", clientId)
          .eq("is_active", true)
          .order("name")
          .order("id")),
      ]);
      // selectAll returns the PostgREST error without throwing — surface it so
      // a failed fetch isn't rendered as an empty FY (audit M17).
      if (cnError) throw cnError;
      setServices((servicesData as ServiceCatalogueItem[]) ?? []);

      const mapped: CreditNote[] = ((cnData ?? []) as unknown as Array<
        { id: string; credit_note_no: string; credit_note_date: string; customer_id: string;
          sales_invoice_id: string | null; reason: string; taxable_amount_paise: number;
          cgst_paise: number; sgst_paise: number; igst_paise: number; total_paise: number;
          status: string; customers: { name: string } | null;
          client_sales_invoices: { invoice_no: string } | null }
      >).map((r) => ({
        id: r.id,
        credit_note_no: r.credit_note_no,
        credit_note_date: r.credit_note_date,
        customer_id: r.customer_id,
        customer_name: r.customers?.name ?? "—",
        original_invoice_id: r.sales_invoice_id ?? null,
        original_invoice_no: r.client_sales_invoices?.invoice_no ?? null,
        reason: r.reason,
        taxable_paise: r.taxable_amount_paise,
        gst_paise: r.cgst_paise + r.sgst_paise + r.igst_paise,
        total_paise: r.total_paise,
        status: r.status as "draft" | "issued" | "cancelled",
      }));

      setCreditNotes(mapped);
      setCustomers((custData as Customer[]) ?? []);
    } catch {
      setCreditNotes([]);
      setLoadFailed(true);
    } finally {
      setLoading(false);
    }
  }, [clientId, financialYear]);

  // POST-A-588: each row carries its note's own address (`?tab=credit-notes&note=<id>`), so a middle-click, a Ctrl or Cmd-click or
  // "Open link in new tab" opens that note's drawer in a new tab, and an address naming a note opens it once the list is read.
  const missingNote = useCallback(() =>
    `The credit note this address names is not in the list for FY ${financialYear}: it may be dated in another financial year (choose it above), or it was deleted. Nothing is open.`,
    [financialYear]);
  const openNote = useCallback((row: { id: string }) => setDetailId(row.id), []);
  const noteAddressMiss = usePanelAddress("note", {
    ready: !loading && !loadFailed, rows: creditNotes, openId: detailId,
    open: openNote, missing: missingNote,
  });

  useEffect(() => { load(); }, [load]);

  function showToast(msg: string, type: "success" | "error" | "warning") {
    setToast({ msg, type });
    if (toastTimer.current) clearTimeout(toastTimer.current);
    toastTimer.current = setTimeout(() => setToast(null), type === "warning" ? 15000 : 4000);
  }

  /** Bulk-import handler for the CSV/XLSX modal. Maps flat rows → grouped
   * Sales Credit Notes via buildSalesCreditNotes, then POSTs each note once
   * through the existing create endpoint — same draft-then-issue path as a
   * manually created note; nothing is auto-issued. */
  // Whether the file's rates include GST (POST-A-587 (2)); each note's route works them back on the server when they do.
  const [importRatesIncludeGst, setImportRatesIncludeGst] = useState(false);

  async function handleImport(rows: ImportRow[]): Promise<{ imported: number; errors: string[]; notes: string[] }> {
    const originalInvoices = await lookupOriginalInvoices(clientId, rows);
    const { notes, errors } = buildSalesCreditNotes(rows, clientId, customers, originalInvoices, services as SalesServiceRef[]);
    if (notes.length === 0) return { imported: 0, errors, notes: [] };
    const token = await getAuthToken();
    let imported = 0;
    const workedBack: string[] = [];
    for (const note of notes) {
      const result = await apiCall(noteCreatePath("/api/credit-notes/", importRatesIncludeGst), "POST", note satisfies Body<"POST /api/credit-notes/">, token);
      if (result.success) workedBack.push(...importNotesOf(result.data));
      if (result.success) imported += 1;
      else errors.push(result.error ?? "Bulk import failed");
    }
    if (imported > 0) load();
    return { imported, errors, notes: workedBack };
  }

  function openMenuFor(e: React.MouseEvent, cn: CreditNote) {
    setMenu({ id: cn.id, ...rowMenuAt(e, 176) });
  }

  async function issueCreditNote(id: string) {
    if (issuingId) return;
    setIssuingId(id);
    try {
      const token = await getAuthToken();
      const result = await apiCall(`/api/credit-notes/${id}/issue`, "POST", undefined, token, { timeoutMs: HELD_DIALOG_MS });
      if (!result.success) throw new Error(result.error ?? "Failed to issue credit note");
      // CGST §34(2), decided by the server against the ORIGINAL SUPPLY's
      // financial year. Issuing is the moment the reduction reaches the ledger
      // and the return, so a note drafted inside the window and issued outside
      // it is caught here. It is still issued — the section bars the tax
      // adjustment, not the document — and the drawer keeps saying so.
      const lateNote = (result.data as { section_34_2_warning?: string | null } | null)?.section_34_2_warning;
      // POST-A-092: and the stock the returned goods should have gone back into, when that was not all recorded.
      const stock = stockEffectProblem(result.data);
      // POST-A-378: and the server's own sentence when the CA said no goods came back, so stock was left alone on purpose (it is no problem, so the toast stays a success).
      const left = stockNotMovedSentence(result.data);
      showToast(joinSentences(["Credit note issued", lateNote, stock, left]), lateNote || stock ? "warning" : "success");
      load();
    } catch (err) {
      showToast(err instanceof Error ? err.message : "Error issuing credit note", "error");
    } finally {
      setIssuingId(null);
    }
  }

  async function deleteCreditNote(cn: CreditNote | SalesCreditNoteDetail) {
    const ok = await confirmDialog({
      title: `Delete ${cn.credit_note_no || "this credit note"}?`,
      message: "This cannot be undone.",
      confirmLabel: "Delete",
      danger: true,
    });
    if (!ok) return;
    setDetailId(null);
    try {
      const token = await getAuthToken();
      const result = await apiCall(`/api/credit-notes/${cn.id}`, "DELETE", undefined, token, { timeoutMs: HELD_DIALOG_MS });
      if (!result.success) throw new Error(result.error ?? "Failed to delete credit note");
      showToast(`${cn.credit_note_no || "Credit note"} deleted`, "success");
      load();
    } catch (err) {
      showToast(err instanceof Error ? err.message : "Failed to delete credit note", "error");
    }
  }

  // "Duplicate credit note" — stash the full loaded detail and open New
  // Credit Note, which prefills from it. Same sessionStorage hand-off as
  // Sales Debit Note (lib/sales/salesCreditNoteDuplicateSeed).
  function duplicateCreditNote(cn: SalesCreditNoteDetail) {
    writeSalesCreditNoteDuplicateSeed(cn);
    setDetailId(null);
    router.push(`/clients/${clientId}/sales/credit-notes/new/edit`);
  }

  // Bulk delete — draft-only (backend rejects issued/applied credit notes
  // with a 422, CGST Act §34: once issued they've already reduced the
  // original invoice's outstanding balance and there is no cancel/void path
  // for credit notes, unlike sales invoices).
  async function bulkDeleteCreditNotes(selected: CreditNote[]): Promise<boolean> {
    const token = await getAuthToken();
    let deleted = 0;
    const failures: string[] = [];
    await Promise.all(selected.map(async (cn) => {
      try {
        const result = await apiCall(`/api/credit-notes/${cn.id}`, "DELETE", undefined, token);
        if (!result.success) throw new Error(result.error ?? "failed");
        deleted++;
      } catch (e) {
        failures.push(`${cn.credit_note_no}: ${e instanceof Error ? e.message : "failed"}`);
      }
    }));
    const summary = failures.length
      ? `${deleted} deleted, ${failures.length} skipped (${failures.slice(0, 3).join("; ")}${failures.length > 3 ? "…" : ""})`
      : `${deleted} credit note${deleted !== 1 ? "s" : ""} deleted`;
    showToast(summary, failures.length ? "error" : "success");
    if (deleted) load();
    return failures.length === 0;
  }

  // Bulk issue over the DataTable's selected rows. POST /api/credit-notes/{id}/issue
  // is draft-only on the backend — loop per row, at most 8 in flight at once
  // (mapWithConcurrency), mirroring the Purchase Bills tab's handleBulkReceive.
  // Non-draft rows are skipped client-side rather than sent to 422.
  async function bulkIssueCreditNotes(selected: CreditNote[]): Promise<boolean> {
    const token = await getAuthToken();
    const draftRows = selected.filter((cn) => cn.status === "draft");
    const skipped = selected.length - draftRows.length;

    type IssueResult = { ok: true; data: unknown } | { ok: false; reason: string };
    const results: IssueResult[] = await mapWithConcurrency(draftRows, 8, async (cn): Promise<IssueResult> => {
      try {
        const result = await apiCall(`/api/credit-notes/${cn.id}/issue`, "POST", undefined, token);
        if (result.success) return { ok: true, data: result.data };
        return { ok: false, reason: result.error ?? "Failed to issue credit note" };
      } catch (e) {
        return { ok: false, reason: e instanceof Error ? e.message : "Failed to issue credit note" };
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
    // POST-A-092: as for invoices, a credit note whose returned goods did not all go back into stock is counted.
    const stock = bulkStockSentence(stockEffectSummary(results.flatMap((r) => (r.ok ? [r.data] : []))));
    // POST-A-378: how many were issued with stock left alone on purpose (the CA said no goods came back).
    const left = bulkStockNotMovedSentence(results.flatMap((r) => (r.ok ? [r.data] : [])), "credit_note");
    const text = parts.length > 0 ? `${parts.join(", ")}.` : "No draft credit notes selected.";
    const said = [stock, left].filter((p): p is string => Boolean(p)).join(" ");
    showToast(said ? `${text} ${said}` : text, (skipped > 0 || failed > 0) ? "error" : stock ? "warning" : "success");
    return skipped === 0 && failed === 0;
  }

  // ── DataTable columns / filters ───────────────────────────────────────────
  const columns: Column<CreditNote>[] = useMemo(() => [
    { key: "credit_note_no", header: "CN No", accessor: (cn) => cn.credit_note_no, searchable: true, sortable: true, sticky: true, hideable: false,
      render: (cn) => <span className="font-mono font-medium text-ps-ink">{cn.credit_note_no}</span> },
    { key: "credit_note_date", header: "Date", accessor: (cn) => cn.credit_note_date, sortable: true,
      render: (cn) => <span className="text-ps-label whitespace-nowrap">{formatDate(cn.credit_note_date)}</span> },
    { key: "customer_name", header: "Customer", accessor: (cn) => cn.customer_name ?? "", searchable: true,
      render: (cn) => <span className="text-ps-body">{cn.customer_name}</span> },
    { key: "original_invoice_no", header: "Orig. Invoice", accessor: (cn) => cn.original_invoice_no ?? "",
      render: (cn) => <span className="font-mono text-ps-label">{cn.original_invoice_no ?? "—"}</span> },
    { key: "reason", header: "Reason", accessor: (cn) => cn.reason, searchable: true,
      render: (cn) => <span className="block max-w-[120px] truncate text-ps-label">{cn.reason}</span> },
    { key: "total_paise", header: "Total", accessor: (cn) => cn.total_paise, sortable: true, align: "right", exportValue: (cn) => formatPaise(cn.total_paise),
      render: (cn) => <span className="font-mono font-semibold text-ps-ink">{fmt(cn.total_paise)}</span> },
    { key: "status", header: "Status", accessor: (cn) => cn.status, sortable: true,
      render: (cn) => (
        <span className={`px-1.5 py-0.5 rounded-full text-3xs font-medium ${STATUS_BADGE[cn.status] ?? "bg-ps-muted text-ps-label"}`}>
          {statusWords(cn.status)}
        </span>
      ) },
  ], []);

  const filters: FilterDef<CreditNote>[] = useMemo(() => [
    { key: "status", label: "Status", type: "select", accessor: (cn) => cn.status, options: [
      { value: "draft", label: "Draft" },
      { value: "issued", label: "Issued" },
      { value: "cancelled", label: "Cancelled" },
    ] },
  ], []);

  return (
    <div className="space-y-4 max-w-ps-data mx-auto">
      {toast && <Toast msg={toast.msg} type={toast.type} />}

      <div className="flex items-center justify-between">
        <p className="text-xs font-semibold text-ps-body">
          {creditNotes.length} credit note{creditNotes.length !== 1 ? "s" : ""} in FY {financialYear}
        </p>
      </div>

      {/* Row overflow menu — View details always; Edit for any note (draft
          gets the full editor, issued gets the same editor scoped to notes
          only — see SalesCreditNoteEditor's isLocked handling); Delete for
          drafts only. No Cancel — a credit note has no reversal path,
          deliberately (CGST Act §34: correct with a fresh note). */}
      {menu && (() => {
        const c = creditNotes.find((x) => x.id === menu.id);
        if (!c) return null;
        return (
          <RowMenu place={menu} widthClass="w-44" onClose={() => setMenu(null)}>
              <button onClick={() => { setMenu(null); setDetailId(c.id); }}
                className="w-full flex items-center gap-2 px-3 py-2 text-left hover:bg-ps-bg text-ps-body">
                View details
              </button>
              <button onClick={() => { setMenu(null); router.push(`/clients/${clientId}/sales/credit-notes/${c.id}/edit`); }}
                className="w-full flex items-center gap-2 px-3 py-2 text-left hover:bg-ps-bg text-ps-body">
                {c.status === "draft" ? "Edit draft" : "Edit"}
              </button>
              {c.status === "draft" && (
                <>
                  <div className="my-1 border-t border-ps-border" />
                  <Button variant="plain" size="none" onClick={() => { setMenu(null); return deleteCreditNote(c); }}
                    className="w-full flex items-center gap-2 px-3 py-2 text-left hover:bg-state-problem-hover text-state-problem">
                    Delete draft
                  </Button>
                </>
              )}
          </RowMenu>
        );
      })()}

      {detailId && (
        <SalesCreditNoteViewDrawer
          cnId={detailId}
          clientId={clientId}
          customerName={
            creditNotes.find((c) => c.id === detailId)?.customer_name
            ?? customers.find((c) => c.id === creditNotes.find((x) => x.id === detailId)?.customer_id)?.name
            ?? ""
          }
          onClose={() => setDetailId(null)}
          onEdit={(id) => router.push(`/clients/${clientId}/sales/credit-notes/${id}/edit`)}
          onIssue={(c) => { setDetailId(null); return issueCreditNote(c.id); }}
          onDelete={deleteCreditNote}
          onDuplicate={duplicateCreditNote}
        />
      )}

      {/* Bulk import (CSV / XLSX) — reuses the existing create endpoint */}
      {showImport && (
        <CsvImportModal
          title="Import Credit Notes"
          columns={SALES_CREDIT_NOTE_IMPORT_COLUMNS}
          templateFilename="credit_notes_template"
          onImport={handleImport}
          onClose={() => setShowImport(false)}
          uploadOptions={<RatesIncludeGstChoice id="sales-credit-note-import-rates" value={importRatesIncludeGst} onChange={setImportRatesIncludeGst} kind="sales-note" />}
        />
      )}

      {/* Table — shared DataTable (search, sort, filters, pagination, export, prefs) */}
      {noteAddressMiss && <Callout tone="attention">{noteAddressMiss}</Callout>}
      <DataTable
        data={creditNotes}
        columns={columns}
        filters={filters}
        getRowId={(cn) => cn.id}
        onRowClick={(cn) => setDetailId(cn.id)}
        rowHref={(cn) => noteHref(clientId, "sales", "credit-notes", cn.id)}
        highlightRowId={openDoc ?? null}
        loading={loading}
        onRefresh={load}
        searchPlaceholder="Search CN no., customer, or reason…"
        initialSort={{ key: "credit_note_date", dir: "desc" }}
        exportFilename="credit-notes"
        persistKey="sales.credit-notes"
        emptyTitle={`No credit notes in FY ${financialYear}`}
        emptyDescription="A credit note reduces what a customer owes after an invoice has been raised: a return, a later discount, an overbilling put right (CGST Act §34)."
        emptyAction={
          <EmptyStateActions>
            <EmptyStateAction requires={["accounting", "write"]} icon={<Plus size={14} />} label="Create Credit Note"
              href={`/clients/${clientId}/sales/credit-notes/new/edit`} />
            <EmptyStateAction requires={["accounting", "write"]} variant="secondary" icon={<Upload size={14} />} label="Import from CSV"
              onClick={() => setShowImport(true)} />
          </EmptyStateActions>
        }
        error={loadFailed ? "Couldn't load credit notes — the request failed or timed out." : null}
        onRetry={load}
        toolbarExtra={
          <>
            <FinancialYearPicker value={financialYear} onChange={onFinancialYearChange} />
            <button
              onClick={() => setShowImport(true)}
              className="flex items-center gap-1.5 text-xs border border-ps-border text-ps-label px-3 py-1.5 rounded-lg hover:bg-ps-bg"
            >
              <Upload size={12} /> Import
            </button>
            <Link href={`/clients/${clientId}/sales/credit-notes/new/edit`}
              className="flex items-center gap-1.5 text-xs bg-gold text-brand-dark px-3 py-1.5 rounded-lg hover:bg-gold-hover">
              <Plus size={12} /> Create Credit Note
            </Link>
          </>
        }
        bulkActions={[
          {
            id: "issue",
            label: "Issue draft(s)",
            icon: <CheckCircle size={13} />,
            confirm: "Issue the selected draft credit notes? This posts a journal entry for each and cannot be undone.",
            run: bulkIssueCreditNotes,
          },
          {
            id: "delete",
            label: "Delete draft(s)",
            icon: <Trash2 size={13} />,
            variant: "danger",
            confirm: "Delete the selected draft credit notes? Issued credit notes will be skipped. This cannot be undone.",
            run: bulkDeleteCreditNotes,
          },
          exportSelectedAction("credit-notes-selected.csv", columns),
        ]}
        rowActions={(cn) => (
          <div className="flex items-center justify-end gap-2">
            {cn.status === "draft" && (
              <Button variant="plain" size="none" spinner={false}
                onClick={() => issueCreditNote(cn.id)}
                disabled={issuingId === cn.id}
                className="text-xs text-link hover:underline flex items-center gap-1 disabled:opacity-50 disabled:no-underline"
              >
                {issuingId === cn.id ? <Loader2 size={11} className="animate-spin" /> : <CheckCircle size={11} />} Issue
              </Button>
            )}
            <button
              onClick={(e) => openMenuFor(e, cn)}
              aria-haspopup="true" aria-expanded={menu?.id === cn.id}
              aria-label={`Actions for credit note ${cn.credit_note_no || cn.id}`}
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

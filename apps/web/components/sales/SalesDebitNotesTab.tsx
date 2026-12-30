"use client";

/**
 * The client Sales screen's Debit Notes tab (CGST Act s.34(3)), in a file of its own and loaded when the tab is opened (POST-A-133). Moved unchanged
 * from `app/clients/[id]/sales/page.tsx`.
 */
import { noteHref, usePanelAddress } from "@/lib/navigation/panelAddress";
import { Callout } from "@/components/ui/callout";
import Link from "next/link";
import { rowMenuAt, type RowMenuPlace } from "@/lib/ui/rowMenuPosition";
import { useState, useEffect, useCallback, useMemo } from "react";
import { Plus, CheckCircle, Upload, Trash2, Loader2, MoreHorizontal } from "lucide-react";
import FinancialYearPicker from "@/components/FinancialYearPicker";
import { getSupabaseClient } from "@/lib/supabase/client";
import { selectAll } from "@/lib/supabase/selectAll";
import { formatPaise } from "@/lib/services/formatting";
import { DataTable, exportSelectedAction } from "@/components/ui/data-table";
import type { Column, FilterDef } from "@/lib/table/types";
import { mapWithConcurrency } from "@/lib/table/concurrency";
import CsvImportModal from "@/components/LazyCsvImportModal";
import { RatesIncludeGstChoice } from "@/components/invoices/RatesIncludeGstChoice";
import { importNotesOf, noteCreatePath } from "@/lib/imports/noteImport";
import type { ImportRow } from "@/components/CsvImportModal";
import { buildSalesDebitNotes, SALES_DEBIT_NOTE_IMPORT_COLUMNS, type SalesServiceRef } from "@/lib/imports/mappers";
import { SalesDebitNoteViewDrawer } from "@/components/sales/SalesDebitNoteViewDrawer";
import type { SalesDebitNoteDetail } from "@/components/sales/SalesDebitNoteEditor";
import { writeSalesDebitNoteDuplicateSeed } from "@/lib/sales/salesDebitNoteDuplicateSeed";
import { type ServiceCatalogueItem } from "@/lib/catalogue/service";
import { useRouter } from "next/navigation";
import { apiCall, getAuthToken, fmt, STATUS_BADGE, type Customer, HELD_DIALOG_MS } from "@/lib/invoices/shared";
import { confirmDialog } from "@/components/ui/confirm-dialog";
import { RowMenu } from "@/components/ui/row-menu";
import { Button } from "@/components/ui/button";
import { EmptyStateAction, EmptyStateActions } from "@/components/ui/empty-state-action";
import { formatDate } from "@/lib/dates/format";
import { Toast, fyRange, SalesDebitNote, lookupOriginalInvoices } from "@/components/sales/salesShared";
import { statusWords } from "@/lib/text/statusWords";
import type { Body } from "@/lib/api/contract";

// ── Sales Debit Notes (CGST Act §34(3) — undercharge correction) ───────────
// The increase-side mirror of CreditNotes/CreditNoteForm above: a customer
// was undercharged on the original invoice and now owes more. Same shape,
// same flow, just pointed at /api/sales-debit-notes and the opposite ledger
// direction (a debit note DEBITS — increases — the customer's receivable).

export default function SalesDebitNotes({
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
  const [debitNotes, setDebitNotes] = useState<SalesDebitNote[]>([]);
  const [customers, setCustomers] = useState<Customer[]>([]);
  // See CreditNotes' identical fetch above — same import-only purpose. The
  // invoice register itself is resolved lazily in handleImport, not loaded
  // here — see lookupOriginalInvoices.
  const [services, setServices] = useState<ServiceCatalogueItem[]>([]);
  const [showImport, setShowImport] = useState(false);
  const [loading, setLoading] = useState(true);
  // True when the LAST debit-note fetch failed (thrown OR a non-null PostgREST
  // error from selectAll, which never throws) rather than genuinely finding no
  // debit notes — otherwise a failed load reads as an empty FY (audit M17).
  const [loadFailed, setLoadFailed] = useState(false);
  const [toast, setToast] = useState<{ msg: string; type: "success" | "error" } | null>(null);
  const [issuingId, setIssuingId] = useState<string | null>(null);
  const [menu, setMenu] = useState<({ id: string } & RowMenuPlace) | null>(null);
  const [detailId, setDetailId] = useState<string | null>(null);

  const load = useCallback(async () => {
    setLoading(true);
    setLoadFailed(false);
    const supabase = getSupabaseClient();
    const { start, end } = fyRange(financialYear);

    try {
      const [{ data: dnData, error: dnError }, { data: custData }, { data: servicesData }] = await Promise.all([
        selectAll(() => supabase
          .from("sales_debit_notes")
          .select(
            "id, debit_note_no, debit_note_date, customer_id, sales_invoice_id, reason, taxable_amount_paise, cgst_paise, sgst_paise, igst_paise, total_paise, status, customers(name), client_sales_invoices(invoice_no)"
          )
          .eq("client_id", clientId)
          .gte("debit_note_date", start)
          .lte("debit_note_date", end)
          .order("debit_note_date", { ascending: false })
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
      if (dnError) throw dnError;
      setServices((servicesData as ServiceCatalogueItem[]) ?? []);

      const mapped: SalesDebitNote[] = ((dnData ?? []) as unknown as Array<
        { id: string; debit_note_no: string; debit_note_date: string; customer_id: string;
          sales_invoice_id: string | null; reason: string; taxable_amount_paise: number;
          cgst_paise: number; sgst_paise: number; igst_paise: number; total_paise: number;
          status: string; customers: { name: string } | null;
          client_sales_invoices: { invoice_no: string } | null }
      >).map((r) => ({
        id: r.id,
        debit_note_no: r.debit_note_no,
        debit_note_date: r.debit_note_date,
        customer_id: r.customer_id,
        customer_name: r.customers?.name ?? "—",
        original_invoice_id: r.sales_invoice_id ?? null,
        original_invoice_no: r.client_sales_invoices?.invoice_no ?? null,
        reason: r.reason,
        taxable_paise: r.taxable_amount_paise,
        gst_paise: r.cgst_paise + r.sgst_paise + r.igst_paise,
        total_paise: r.total_paise,
        status: r.status as "draft" | "issued",
      }));

      setDebitNotes(mapped);
      setCustomers((custData as Customer[]) ?? []);
    } catch {
      setDebitNotes([]);
      setLoadFailed(true);
    } finally {
      setLoading(false);
    }
  }, [clientId, financialYear]);

  // POST-A-588: each row carries its note's own address (`?tab=debit-notes&note=<id>`), so a middle-click, a Ctrl or Cmd-click or
  // "Open link in new tab" opens that note's drawer in a new tab, and an address naming a note opens it once the list is read.
  const missingNote = useCallback(() =>
    `The debit note this address names is not in the list for FY ${financialYear}: it may be dated in another financial year (choose it above), or it was deleted. Nothing is open.`,
    [financialYear]);
  const openNote = useCallback((row: { id: string }) => setDetailId(row.id), []);
  const noteAddressMiss = usePanelAddress("note", {
    ready: !loading && !loadFailed, rows: debitNotes, openId: detailId,
    open: openNote, missing: missingNote,
  });

  useEffect(() => { load(); }, [load]);

  function showToast(msg: string, type: "success" | "error") {
    setToast({ msg, type });
    setTimeout(() => setToast(null), 4000);
  }

  /** Bulk-import handler — mirrors CreditNotes.handleImport, pointed at Sales
   * Debit Notes (POST /api/sales-debit-notes/). */
  // Whether the file's rates include GST (POST-A-587 (2)); each note's route works them back on the server when they do.
  const [importRatesIncludeGst, setImportRatesIncludeGst] = useState(false);

  async function handleImport(rows: ImportRow[]): Promise<{ imported: number; errors: string[]; notes: string[] }> {
    const originalInvoices = await lookupOriginalInvoices(clientId, rows);
    const { notes, errors } = buildSalesDebitNotes(rows, clientId, customers, originalInvoices, services as SalesServiceRef[]);
    if (notes.length === 0) return { imported: 0, errors, notes: [] };
    const token = await getAuthToken();
    let imported = 0;
    const workedBack: string[] = [];
    for (const note of notes) {
      const result = await apiCall(noteCreatePath("/api/sales-debit-notes/", importRatesIncludeGst), "POST", note satisfies Body<"POST /api/sales-debit-notes/">, token);
      if (result.success) workedBack.push(...importNotesOf(result.data));
      if (result.success) imported += 1;
      else errors.push(result.error ?? "Bulk import failed");
    }
    if (imported > 0) load();
    return { imported, errors, notes: workedBack };
  }

  function openMenuFor(e: React.MouseEvent, dn: SalesDebitNote) {
    setMenu({ id: dn.id, ...rowMenuAt(e, 176) });
  }

  async function issueDebitNote(id: string) {
    if (issuingId) return;
    setIssuingId(id);
    try {
      const token = await getAuthToken();
      const result = await apiCall(`/api/sales-debit-notes/${id}/issue`, "POST", undefined, token, { timeoutMs: HELD_DIALOG_MS });
      if (!result.success) throw new Error(result.error ?? "Failed to issue debit note");
      showToast("Debit note issued", "success");
      load();
    } catch (err) {
      showToast(err instanceof Error ? err.message : "Error issuing debit note", "error");
    } finally {
      setIssuingId(null);
    }
  }

  async function deleteSalesDebitNote(dn: SalesDebitNote | SalesDebitNoteDetail) {
    const ok = await confirmDialog({
      title: `Delete ${dn.debit_note_no || "this debit note"}?`,
      message: "This cannot be undone.",
      confirmLabel: "Delete",
      danger: true,
    });
    if (!ok) return;
    setDetailId(null);
    try {
      const token = await getAuthToken();
      const result = await apiCall(`/api/sales-debit-notes/${dn.id}`, "DELETE", undefined, token, { timeoutMs: HELD_DIALOG_MS });
      if (!result.success) throw new Error(result.error ?? "Failed to delete debit note");
      showToast(`${dn.debit_note_no || "Debit note"} deleted`, "success");
      load();
    } catch (err) {
      showToast(err instanceof Error ? err.message : "Failed to delete debit note", "error");
    }
  }

  // "Duplicate debit note" — stash the full loaded detail and open New Debit
  // Note, which prefills from it. Same sessionStorage hand-off as Purchase
  // Debit Note (lib/sales/salesDebitNoteDuplicateSeed).
  function duplicateSalesDebitNote(dn: SalesDebitNoteDetail) {
    writeSalesDebitNoteDuplicateSeed(dn);
    setDetailId(null);
    router.push(`/clients/${clientId}/sales/debit-notes/new/edit`);
  }

  // Bulk delete — draft-only (backend rejects issued debit notes with a 422,
  // CGST Act §34: once issued they've already increased the original
  // invoice's payable and there is no cancel/void path for debit notes).
  async function bulkDeleteDebitNotes(selected: SalesDebitNote[]): Promise<boolean> {
    const token = await getAuthToken();
    let deleted = 0;
    const failures: string[] = [];
    await Promise.all(selected.map(async (dn) => {
      try {
        const result = await apiCall(`/api/sales-debit-notes/${dn.id}`, "DELETE", undefined, token);
        if (!result.success) throw new Error(result.error ?? "failed");
        deleted++;
      } catch (e) {
        failures.push(`${dn.debit_note_no}: ${e instanceof Error ? e.message : "failed"}`);
      }
    }));
    const summary = failures.length
      ? `${deleted} deleted, ${failures.length} skipped (${failures.slice(0, 3).join("; ")}${failures.length > 3 ? "…" : ""})`
      : `${deleted} debit note${deleted !== 1 ? "s" : ""} deleted`;
    showToast(summary, failures.length ? "error" : "success");
    if (deleted) load();
    return failures.length === 0;
  }

  // Bulk issue over the DataTable's selected rows. POST /api/sales-debit-notes/{id}/issue
  // is draft-only on the backend — loop per row, at most 8 in flight at once
  // (mapWithConcurrency), mirroring the Purchase Bills tab's handleBulkReceive.
  // Non-draft rows are skipped client-side rather than sent to 422.
  async function bulkIssueDebitNotes(selected: SalesDebitNote[]): Promise<boolean> {
    const token = await getAuthToken();
    const draftRows = selected.filter((dn) => dn.status === "draft");
    const skipped = selected.length - draftRows.length;

    type IssueResult = { ok: true } | { ok: false; reason: string };
    const results: IssueResult[] = await mapWithConcurrency(draftRows, 8, async (dn): Promise<IssueResult> => {
      try {
        const result = await apiCall(`/api/sales-debit-notes/${dn.id}/issue`, "POST", undefined, token);
        if (result.success) return { ok: true };
        return { ok: false, reason: result.error ?? "Failed to issue debit note" };
      } catch (e) {
        return { ok: false, reason: e instanceof Error ? e.message : "Failed to issue debit note" };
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
    showToast(parts.length > 0 ? `${parts.join(", ")}.` : "No draft debit notes selected.", (skipped > 0 || failed > 0) ? "error" : "success");
    return skipped === 0 && failed === 0;
  }

  // ── DataTable columns / filters ───────────────────────────────────────────
  const columns: Column<SalesDebitNote>[] = useMemo(() => [
    { key: "debit_note_no", header: "DN No", accessor: (dn) => dn.debit_note_no, searchable: true, sortable: true, sticky: true, hideable: false,
      render: (dn) => <span className="font-mono font-medium text-ps-ink">{dn.debit_note_no}</span> },
    { key: "debit_note_date", header: "Date", accessor: (dn) => dn.debit_note_date, sortable: true,
      render: (dn) => <span className="text-ps-label whitespace-nowrap">{formatDate(dn.debit_note_date)}</span> },
    { key: "customer_name", header: "Customer", accessor: (dn) => dn.customer_name ?? "", searchable: true,
      render: (dn) => <span className="text-ps-body">{dn.customer_name}</span> },
    { key: "original_invoice_no", header: "Orig. Invoice", accessor: (dn) => dn.original_invoice_no ?? "",
      render: (dn) => <span className="font-mono text-ps-label">{dn.original_invoice_no ?? "—"}</span> },
    { key: "reason", header: "Reason", accessor: (dn) => dn.reason, searchable: true,
      render: (dn) => <span className="block max-w-[120px] truncate text-ps-label">{dn.reason}</span> },
    { key: "total_paise", header: "Total", accessor: (dn) => dn.total_paise, sortable: true, align: "right", exportValue: (dn) => formatPaise(dn.total_paise),
      render: (dn) => <span className="font-mono font-semibold text-ps-ink">{fmt(dn.total_paise)}</span> },
    { key: "status", header: "Status", accessor: (dn) => dn.status, sortable: true,
      render: (dn) => (
        <span className={`px-1.5 py-0.5 rounded-full text-3xs font-medium ${STATUS_BADGE[dn.status] ?? "bg-ps-muted text-ps-label"}`}>
          {statusWords(dn.status)}
        </span>
      ) },
  ], []);

  const filters: FilterDef<SalesDebitNote>[] = useMemo(() => [
    { key: "status", label: "Status", type: "select", accessor: (dn) => dn.status, options: [
      { value: "draft", label: "Draft" },
      { value: "issued", label: "Issued" },
    ] },
  ], []);

  return (
    <div className="space-y-4 max-w-ps-data mx-auto">
      {toast && <Toast msg={toast.msg} type={toast.type} />}

      <div className="flex items-center justify-between">
        <p className="text-xs font-semibold text-ps-body">
          {debitNotes.length} debit note{debitNotes.length !== 1 ? "s" : ""} in FY {financialYear}
        </p>
      </div>

      {/* Row overflow menu — View details always; Edit for any note (draft
          gets the full editor, issued gets the same editor scoped to notes
          only — see SalesDebitNoteEditor's isLocked handling); Delete for
          drafts only. No Cancel — a debit note has no reversal path,
          deliberately (CGST Act §34: correct with a fresh note). */}
      {menu && (() => {
        const d = debitNotes.find((x) => x.id === menu.id);
        if (!d) return null;
        return (
          <RowMenu place={menu} widthClass="w-44" onClose={() => setMenu(null)}>
              <button onClick={() => { setMenu(null); setDetailId(d.id); }}
                className="w-full flex items-center gap-2 px-3 py-2 text-left hover:bg-ps-bg text-ps-body">
                View details
              </button>
              <button onClick={() => { setMenu(null); router.push(`/clients/${clientId}/sales/debit-notes/${d.id}/edit`); }}
                className="w-full flex items-center gap-2 px-3 py-2 text-left hover:bg-ps-bg text-ps-body">
                {d.status === "draft" ? "Edit draft" : "Edit"}
              </button>
              {d.status === "draft" && (
                <>
                  <div className="my-1 border-t border-ps-border" />
                  <Button variant="plain" size="none" onClick={() => { setMenu(null); return deleteSalesDebitNote(d); }}
                    className="w-full flex items-center gap-2 px-3 py-2 text-left hover:bg-state-problem-hover text-state-problem">
                    Delete draft
                  </Button>
                </>
              )}
          </RowMenu>
        );
      })()}

      {detailId && (
        <SalesDebitNoteViewDrawer
          sdnId={detailId}
          clientId={clientId}
          customerName={
            debitNotes.find((d) => d.id === detailId)?.customer_name
            ?? customers.find((c) => c.id === debitNotes.find((d) => d.id === detailId)?.customer_id)?.name
            ?? ""
          }
          onClose={() => setDetailId(null)}
          onEdit={(id) => router.push(`/clients/${clientId}/sales/debit-notes/${id}/edit`)}
          onIssue={(dn) => { setDetailId(null); return issueDebitNote(dn.id); }}
          onDelete={deleteSalesDebitNote}
          onDuplicate={duplicateSalesDebitNote}
        />
      )}

      {/* Bulk import (CSV / XLSX) — reuses the existing create endpoint */}
      {showImport && (
        <CsvImportModal
          title="Import Debit Notes"
          columns={SALES_DEBIT_NOTE_IMPORT_COLUMNS}
          templateFilename="sales_debit_notes_template"
          onImport={handleImport}
          onClose={() => setShowImport(false)}
          uploadOptions={<RatesIncludeGstChoice id="sales-debit-note-import-rates" value={importRatesIncludeGst} onChange={setImportRatesIncludeGst} kind="sales-note" />}
        />
      )}

      {/* Table — shared DataTable (search, sort, filters, pagination, export, prefs) */}
      {noteAddressMiss && <Callout tone="attention">{noteAddressMiss}</Callout>}
      <DataTable
        data={debitNotes}
        columns={columns}
        filters={filters}
        getRowId={(dn) => dn.id}
        onRowClick={(dn) => setDetailId(dn.id)}
        rowHref={(dn) => noteHref(clientId, "sales", "debit-notes", dn.id)}
        highlightRowId={openDoc ?? null}
        loading={loading}
        onRefresh={load}
        searchPlaceholder="Search DN no., customer, or reason…"
        initialSort={{ key: "debit_note_date", dir: "desc" }}
        exportFilename="sales-debit-notes"
        persistKey="sales.debit-notes"
        emptyTitle={`No debit notes in FY ${financialYear}`}
        emptyDescription="A debit note raises what a customer owes after an invoice: an extra charge, an under-billing put right (CGST Act §34)."
        emptyAction={
          <EmptyStateActions>
            <EmptyStateAction requires={["accounting", "write"]} icon={<Plus size={14} />} label="Create Debit Note"
              href={`/clients/${clientId}/sales/debit-notes/new/edit`} />
            <EmptyStateAction requires={["accounting", "write"]} variant="secondary" icon={<Upload size={14} />} label="Import from CSV"
              onClick={() => setShowImport(true)} />
          </EmptyStateActions>
        }
        error={loadFailed ? "Couldn't load debit notes — the request failed or timed out." : null}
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
            <Link href={`/clients/${clientId}/sales/debit-notes/new/edit`}
              className="flex items-center gap-1.5 text-xs bg-gold text-brand-dark px-3 py-1.5 rounded-lg hover:bg-gold-hover">
              <Plus size={12} /> Create Debit Note
            </Link>
          </>
        }
        bulkActions={[
          {
            id: "issue",
            label: "Issue draft(s)",
            icon: <CheckCircle size={13} />,
            confirm: "Issue the selected draft debit notes? This posts a journal entry for each and cannot be undone.",
            run: bulkIssueDebitNotes,
          },
          {
            id: "delete",
            label: "Delete draft(s)",
            icon: <Trash2 size={13} />,
            variant: "danger",
            confirm: "Delete the selected draft debit notes? Issued debit notes will be skipped. This cannot be undone.",
            run: bulkDeleteDebitNotes,
          },
          exportSelectedAction("sales-debit-notes-selected.csv", columns),
        ]}
        rowActions={(dn) => (
          <div className="flex items-center justify-end gap-2">
            {dn.status === "draft" && (
              <Button variant="plain" size="none" spinner={false}
                onClick={() => issueDebitNote(dn.id)}
                disabled={issuingId === dn.id}
                className="text-xs text-link hover:underline flex items-center gap-1 disabled:opacity-50 disabled:no-underline"
              >
                {issuingId === dn.id ? <Loader2 size={11} className="animate-spin" /> : <CheckCircle size={11} />} Issue
              </Button>
            )}
            <button
              onClick={(e) => openMenuFor(e, dn)}
              aria-haspopup="true" aria-expanded={menu?.id === dn.id}
              aria-label={`Actions for debit note ${dn.debit_note_no || dn.id}`}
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

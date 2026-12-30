"use client";

/**
 * The client Purchases screen's Debit Notes tab, in a file of its own and loaded when the tab is opened (POST-A-133). Moved unchanged from
 * `app/clients/[id]/purchases/page.tsx`.
 */
import { noteHref, usePanelAddress } from "@/lib/navigation/panelAddress";
import { Callout } from "@/components/ui/callout";
import Link from "next/link";
import { rowMenuAt, type RowMenuPlace } from "@/lib/ui/rowMenuPosition";
import { useState, useEffect, useCallback, useMemo } from "react";
import { useRouter } from "next/navigation";
import { Plus, Upload, AlertCircle, AlertTriangle, CheckCircle, Trash2, X, Loader2, MoreHorizontal } from "lucide-react";
import { topLevelNotesFrom, dedupeRegisterNotes, type RegisterNote } from "@/lib/purchases/registerNotes";
import { bulkStockNotMovedSentence, bulkStockSentence, joinSentences, stockEffectProblem, stockEffectSummary, stockNotMovedSentence, withMoreStockSentences } from "@/lib/documents/stockEffect";
import { StockEffectNotice } from "@/components/documents/StockEffectNotice";
import { DebitNoteViewDrawer } from "@/components/purchases/DebitNoteViewDrawer";
import type { DebitNoteDetail } from "@/components/purchases/DebitNoteEditor";
import { writeDebitNoteDuplicateSeed } from "@/lib/purchases/debitNoteDuplicateSeed";
import { confirmDialog } from "@/components/ui/confirm-dialog";
import FinancialYearPicker from "@/components/FinancialYearPicker";
import { getSupabaseClient } from "@/lib/supabase/client";
import { selectAll } from "@/lib/supabase/selectAll";
import { DataTable, exportSelectedAction } from "@/components/ui/data-table";
import type { BulkAction, Column, FilterDef } from "@/lib/table/types";
import type { ServiceCatalogueItem } from "@/lib/catalogue/service";
import CsvImportModal from "@/components/LazyCsvImportModal";
import { RatesIncludeGstChoice } from "@/components/invoices/RatesIncludeGstChoice";
import { importNotesOf, noteCreatePath } from "@/lib/imports/noteImport";
import type { ImportRow } from "@/components/CsvImportModal";
import { buildPurchaseDebitNotes, PURCHASE_DEBIT_NOTE_IMPORT_COLUMNS, type NameRef, type PurchaseServiceRef } from "@/lib/imports/mappers";
import { mapWithConcurrency } from "@/lib/table/concurrency";
import { RowMenu } from "@/components/ui/row-menu";
import { Button } from "@/components/ui/button";
import { EmptyStateAction, EmptyStateActions } from "@/components/ui/empty-state-action";
import { formatDate } from "@/lib/dates/format";
import { apiCall, getAuthToken, HELD_DIALOG_MS } from "@/lib/invoices/shared";
import { fmt, fyRange, lookupOriginalBills, STATUS_COLORS, type Vendor } from "@/components/purchases/purchasesShared";
import { statusWords } from "@/lib/text/statusWords";
import type { Body } from "@/lib/api/contract";

// ── Debit Notes (C3) ─────────────────────────────────────────────────────────
// AP-side mirror of Credit Notes (sales/page.tsx): a debit note reduces a
// purchase bill's payable and reverses the ITC (CGST Act §34). Backend
// (/api/debit-notes) only supports list/create-draft/issue — no edit or
// delete — so this UI intentionally has no draft-line-editing or detail view,
// mirroring Credit Notes' own restrictions.

interface DebitNoteRow {
  id: string;
  debit_note_no: string | null;
  debit_note_date: string;
  vendor_id: string;
  vendor_name?: string;
  purchase_bill_id: string | null;
  purchase_bills?: { bill_no: string | null; our_reference: string | null } | null;
  reason: string | null;
  taxable_amount_paise: number;
  total_gst_paise: number;
  total_paise: number;
  status: string;
}

export default function DebitNotes({ clientId, financialYear, onFinancialYearChange, openDoc }: { clientId: string; financialYear: string; onFinancialYearChange: (fy: string) => void; openDoc?: string | null }) {
  const router = useRouter();
  const [debitNotes, setDebitNotes] = useState<DebitNoteRow[]>([]);
  const [vendors, setVendors] = useState<Vendor[]>([]);
  // Client's own Product/Service catalogue, needed only for the CSV import's
  // product_service resolver. apex-sales-purchases-10: the bill register
  // itself is resolved lazily in handleImport, not loaded here — see
  // lookupOriginalBills.
  const [services, setServices] = useState<ServiceCatalogueItem[]>([]);
  const [showImport, setShowImport] = useState(false);
  const [loading, setLoading] = useState(true);
  // See PurchaseBills.loadFailed (audit M17): a failed fetch must show a retryable
  // error, not the "No debit notes" empty state that a genuinely empty FY shows.
  const [loadFailed, setLoadFailed] = useState(false);
  const [msg, setMsg] = useState<{ type: "ok" | "err"; text: string } | null>(null);
  const [registerNotes, setRegisterNotes] = useState<RegisterNote[]>([]);
  // Debit notes issued whose goods did not all leave stock in the books (POST-A-092).
  const [stockNotes, setStockNotes] = useState<string[]>([]);
  // A sentence names a document of the client it was shown for: switching client clears them.
  useEffect(() => { setStockNotes([]); }, [clientId]);
  const [issuingId, setIssuingId] = useState<string | null>(null);
  const [menu, setMenu] = useState<({ id: string } & RowMenuPlace) | null>(null);
  const [detailId, setDetailId] = useState<string | null>(null);

  const load = useCallback(async () => {
    setLoading(true);
    setLoadFailed(false);
    const supabase = getSupabaseClient();
    const { start, end } = fyRange(financialYear);
    try {
      const [dnRes, vendorsRes, servicesRes] = await Promise.all([
        // debit_notes.vendor_id has no FK to vendors — resolve the name via the
        // vendors list below instead of a PostgREST embed.
        selectAll(() => supabase
          .from("debit_notes")
          .select("*, purchase_bills(bill_no, our_reference)")
          .eq("client_id", clientId)
          .gte("debit_note_date", start)
          .lte("debit_note_date", end)
          .order("debit_note_date", { ascending: false })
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
      ]);
      // M17: a failed debit-notes fetch (thrown or non-null PostgREST error) must
      // surface as retryable, not read as an empty FY (identical to having none).
      if (dnRes.error) throw dnRes.error;
      const vendorList = (vendorsRes.data as Vendor[]) ?? [];
      const vendorMap = new Map(vendorList.map((v) => [v.id, v.name]));
      const rows = ((dnRes.data as DebitNoteRow[]) ?? []).map((d) => ({
        ...d,
        vendor_name: vendorMap.get(d.vendor_id) ?? "—",
      }));
      setDebitNotes(rows);
      setVendors(vendorList);
      setServices((servicesRes.data as ServiceCatalogueItem[]) ?? []);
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

  /** Bulk-import handler for the CSV/XLSX modal. Maps flat rows → grouped
   * Purchase Debit Notes via buildPurchaseDebitNotes, then POSTs each note
   * once through the existing create endpoint (draft-only, same as a manually
   * created note). */
  // Whether the file's rates include GST (POST-A-587 (2)); each note's route works them back on the server when they do.
  const [importRatesIncludeGst, setImportRatesIncludeGst] = useState(false);

  async function handleImport(rows: ImportRow[]): Promise<{ imported: number; errors: string[]; notes: string[] }> {
    const vendorRefs: NameRef[] = vendors.map((v) => ({ id: v.id, name: v.name }));
    const serviceRefs: PurchaseServiceRef[] = services.map((s) => ({
      id: s.id, name: s.name, description: s.description, hsn_sac: s.hsn_sac,
      gst_rate_bps: s.gst_rate_bps, purchase_price_paise: s.purchase_price_paise, unit: s.unit,
    }));
    const originalBills = await lookupOriginalBills(clientId, rows);
    const { notes, errors } = buildPurchaseDebitNotes(rows, clientId, vendorRefs, originalBills, serviceRefs);
    if (notes.length === 0) return { imported: 0, errors, notes: [] };
    const token = await getAuthToken();
    let imported = 0;
    const workedBack: string[] = [];
    for (const note of notes) {
      const result = await apiCall(noteCreatePath("/api/debit-notes/", importRatesIncludeGst), "POST", note satisfies Body<"POST /api/debit-notes/">, token);
      if (result.success) workedBack.push(...importNotesOf(result.data));
      if (result.success) imported += 1;
      else errors.push(result.error ?? "Bulk import failed");
    }
    if (imported > 0) load();
    return { imported, errors, notes: workedBack };
  }

  function openMenuFor(e: React.MouseEvent, dn: DebitNoteRow) {
    setMenu({ id: dn.id, ...rowMenuAt(e, 176) });
  }

  async function issueDebitNote(id: string) {
    if (issuingId) return;
    setIssuingId(id);
    try {
      const token = await getAuthToken();
      const result = await apiCall(`/api/debit-notes/${id}/issue`, "POST", undefined, token, { timeoutMs: HELD_DIALOG_MS });
      if (!result.success) throw new Error(result.error ?? "Failed to issue debit note");
      // POST-A-378: the server's own sentence when the CA said no goods went back to the supplier, so stock was left alone on purpose.
      const left = stockNotMovedSentence(result.data);
      setMsg({ type: "ok", text: left ? joinSentences(["Debit note issued", left]) : "Debit note issued." });
      // PUR-23 ≡ TDS-32 — the note is issued and posted; what the server sends
      // back is what the 26Q deductee row now disagrees with. Its own panel,
      // not the toast, because a statutory warning a CA dismisses in passing
      // is one they never acted on.
      setRegisterNotes(dedupeRegisterNotes(topLevelNotesFrom(result.data)));
      const stock = stockEffectProblem(result.data);
      setStockNotes((shown) => withMoreStockSentences(shown, [stock]));
      load();
    } catch (e) {
      setMsg({ type: "err", text: e instanceof Error ? e.message : "Error issuing debit note" });
    } finally {
      setIssuingId(null);
    }
  }

  async function deleteDebitNote(dn: DebitNoteRow | DebitNoteDetail) {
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
      const result = await apiCall(`/api/debit-notes/${dn.id}`, "DELETE", undefined, token, { timeoutMs: HELD_DIALOG_MS });
      if (!result.success) throw new Error(result.error ?? "Failed to delete debit note");
      setMsg({ type: "ok", text: `${dn.debit_note_no || "Debit note"} deleted` });
      load();
    } catch (err) {
      setMsg({ type: "err", text: err instanceof Error ? err.message : "Failed to delete debit note" });
    }
  }

  // "Duplicate debit note" — stash the full loaded detail and open New Debit
  // Note, which prefills from it. Same sessionStorage hand-off as Purchase
  // Bills (lib/purchases/debitNoteDuplicateSeed).
  function duplicateDebitNote(dn: DebitNoteDetail) {
    writeDebitNoteDuplicateSeed(dn);
    setDetailId(null);
    router.push(`/clients/${clientId}/purchases/debit-notes/new/edit`);
  }

  // Bulk delete over the DataTable's selected rows. DELETE /api/debit-notes/{id}
  // is draft-only on the backend (soft-deletes a draft; 422s "Cannot delete an
  // issued debit note…" for anything already issued, 404 if not found) — loop
  // per row so one rejection doesn't abort the rest, reuse the existing load()
  // to refresh, and report a summary. If anything was skipped, keep the
  // selection (return false) so the user can see what's left.
  const handleBulkDelete = useCallback(async (rows: DebitNoteRow[]): Promise<boolean> => {
    const token = await getAuthToken();
    const results = await Promise.all(
      rows.map(async (d) => {
        try {
          const result = await apiCall(`/api/debit-notes/${d.id}`, "DELETE", undefined, token);
          return result.success;
        } catch {
          return false;
        }
      })
    );
    const deleted = results.filter(Boolean).length;
    const skipped = results.length - deleted;
    load();
    if (skipped > 0) {
      setMsg({ type: "err", text: `${deleted} deleted, ${skipped} skipped (issued)` });
      return false;
    }
    setMsg({ type: "ok", text: `${deleted} debit note${deleted === 1 ? "" : "s"} deleted.` });
    return true;
  }, [load]);

  // Bulk issue over the DataTable's selected rows. POST /api/debit-notes/{id}/issue
  // is draft-only on the backend — loop per row, at most 8 in flight at once
  // (see handleBulkReceive on the Bills tab for why unbounded Promise.all
  // breaks down at large selection sizes); non-draft rows are skipped
  // client-side rather than sent to 422.
  const handleBulkIssue = useCallback(async (rows: DebitNoteRow[]): Promise<boolean> => {
    const token = await getAuthToken();
    const draftRows = rows.filter((d) => d.status === "draft");
    const skipped = rows.length - draftRows.length;

    type IssueResult = { ok: true; data: unknown } | { ok: false; reason: string };
    const results: IssueResult[] = await mapWithConcurrency(draftRows, 8, async (d): Promise<IssueResult> => {
      try {
        const result = await apiCall(`/api/debit-notes/${d.id}/issue`, "POST", undefined, token);
        if (result.success) return { ok: true, data: result.data };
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
    const base = parts.length > 0 ? `${parts.join(", ")}.` : "No draft debit notes selected.";
    // POST-A-378: how many were issued with stock left alone on purpose (the CA said no goods went back to the supplier).
    const left = bulkStockNotMovedSentence(results.flatMap((r) => (r.ok ? [r.data] : [])), "debit_note");
    const text = left ? `${base} ${left}` : base;
    // POST-A-092: as for bills, the panel names how many debit notes did not take all their goods out of stock.
    const stockHead = bulkStockSentence(stockEffectSummary(results.flatMap((r) => (r.ok ? [r.data] : []))));
    if (stockHead) setStockNotes((shown) => withMoreStockSentences(shown, [stockHead]));

    if (skipped > 0 || failed > 0) {
      setMsg({ type: "err", text });
      return false;
    }
    setMsg({ type: "ok", text });
    return true;
  }, [load]);

  const columns: Column<DebitNoteRow>[] = useMemo(() => [
    { key: "debit_note_no", header: "DN No", accessor: (d) => d.debit_note_no ?? "", searchable: true, sortable: true, sticky: true, hideable: false,
      render: (d) => <span className="font-mono font-medium text-ps-ink">{d.debit_note_no ?? "—"}</span> },
    { key: "debit_note_date", header: "Date", accessor: (d) => d.debit_note_date, sortable: true,
      render: (d) => <span className="text-ps-label whitespace-nowrap">{formatDate(d.debit_note_date)}</span> },
    { key: "vendor_name", header: "Vendor", accessor: (d) => d.vendor_name ?? "", searchable: true,
      render: (d) => <span className="font-medium text-ps-ink">{d.vendor_name ?? "—"}</span> },
    { key: "linked_bill", header: "Linked Bill", accessor: (d) => d.purchase_bills?.our_reference ?? d.purchase_bills?.bill_no ?? "",
      render: (d) => <span className="font-mono text-ps-label">{d.purchase_bills?.our_reference ?? d.purchase_bills?.bill_no ?? "—"}</span> },
    { key: "reason", header: "Reason", accessor: (d) => d.reason ?? "", searchable: true,
      render: (d) => <span className="block max-w-[120px] truncate text-ps-label">{d.reason ?? "—"}</span> },
    { key: "taxable", header: "Taxable", accessor: (d) => d.taxable_amount_paise, align: "right",
      render: (d) => <span className="font-mono text-ps-body">{fmt(d.taxable_amount_paise)}</span> },
    { key: "gst", header: "GST", accessor: (d) => d.total_gst_paise, align: "right",
      render: (d) => <span className="font-mono text-ps-label">{fmt(d.total_gst_paise)}</span> },
    { key: "total_paise", header: "Total", accessor: (d) => d.total_paise, sortable: true, align: "right",
      render: (d) => <span className="font-mono font-semibold text-ps-ink">{fmt(d.total_paise)}</span> },
    { key: "status", header: "Status", accessor: (d) => d.status, sortable: true,
      render: (d) => (
        <span className={`px-1.5 py-0.5 rounded-full text-3xs font-medium ${STATUS_COLORS[d.status] ?? "bg-ps-muted text-ps-label"}`}>
          {statusWords(d.status)}
        </span>
      ) },
  ], []);

  const filters: FilterDef<DebitNoteRow>[] = useMemo(() => [
    { key: "status", label: "Status", type: "select", accessor: (d) => d.status, options: [
      { value: "draft", label: "Draft" },
      { value: "issued", label: "Issued" },
    ] },
    { key: "vendor_name", label: "Vendor", type: "select", accessor: (d) => d.vendor_name ?? "",
      options: vendors.map((v) => ({ value: v.name, label: v.name })) },
  ], [vendors]);

  // ── DataTable bulk actions — delete is draft-only (backend rejects issued
  // debit notes with a 422); export just CSV-dumps the checked rows. ─────────
  const bulkActions: BulkAction<DebitNoteRow>[] = useMemo(() => [
    {
      id: "issue",
      label: "Issue draft(s)",
      icon: <CheckCircle size={12} />,
      confirm: "Issue the selected draft debit notes? This posts a journal entry for each and cannot be undone.",
      run: handleBulkIssue,
    },
    {
      id: "delete",
      label: "Delete draft(s)",
      icon: <Trash2 size={12} />,
      variant: "danger",
      confirm: "Delete the selected draft debit notes? This cannot be undone.",
      run: handleBulkDelete,
    },
    exportSelectedAction("debit-notes-selected.csv", columns),
  ], [handleBulkIssue, handleBulkDelete, columns]);

  return (
    <div className="space-y-4 max-w-ps-data mx-auto">
      {msg && (
        <div className={`flex items-center gap-2 px-4 py-3 rounded-lg text-sm ${msg.type === "ok" ? "bg-state-ready-surface text-state-ready" : "bg-state-problem-surface text-state-problem"}`}>
          {msg.type === "ok" ? <CheckCircle size={14} /> : <AlertCircle size={14} />}
          {msg.text}
          <button aria-label="Dismiss this message" onClick={() => setMsg(null)} className="ml-auto"><X size={13} /></button>
        </div>
      )}

      {/* PUR-23 ≡ TDS-32 — the note is issued, its journal is posted, and the
          26Q deductee row now reports a credit that has moved. NOT an error:
          §194 charges the aggregate credited while §199 gives the deductee
          credit for tax already paid over, and which of the two applies turns
          on when the challan went — a fact the books do not hold, so the
          software states the divergence and adjusts no figure. The wording is
          the backend's, so this cannot be phrased differently here. */}
      <StockEffectNotice texts={stockNotes} onDismiss={() => setStockNotes([])} />
      {registerNotes.length > 0 && (
        <div className="rounded-lg border border-state-attention-border bg-state-attention-surface px-4 py-3">
          <div className="flex items-start gap-2">
            <AlertTriangle size={14} className="text-state-attention mt-0.5 flex-shrink-0" />
            <div className="flex-1">
              <p className="text-sm font-medium text-state-attention">
                Issued. The TDS register has something to settle before the quarter is filed:
              </p>
              <ul className="mt-1 space-y-0.5">
                {registerNotes.map((n, i) => (
                  <li key={i} className="text-xs text-state-attention">
                    {n.vendor ? <span className="font-medium">{n.vendor}: </span> : null}{n.text}
                  </li>
                ))}
              </ul>
            </div>
            <button aria-label="Dismiss these notes" onClick={() => setRegisterNotes([])} className="text-state-attention"><X size={13} /></button>
          </div>
        </div>
      )}

      <div className="flex items-center justify-between">
        <p className="text-xs font-semibold text-ps-body">
          {debitNotes.length} debit note{debitNotes.length !== 1 ? "s" : ""} in FY {financialYear}
        </p>
      </div>

      {/* Row overflow menu — View details always; Edit for any note (draft gets
          the full editor, issued gets the same editor scoped to notes/
          attachment only — see DebitNoteEditor's isLocked handling); Delete
          for drafts only. No Cancel — a debit note has no reversal path,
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
              <button onClick={() => { setMenu(null); router.push(`/clients/${clientId}/purchases/debit-notes/${d.id}/edit`); }}
                className="w-full flex items-center gap-2 px-3 py-2 text-left hover:bg-ps-bg text-ps-body">
                {d.status === "draft" ? "Edit draft" : "Edit"}
              </button>
              {d.status === "draft" && (
                <>
                  <div className="my-1 border-t border-ps-border" />
                  <Button variant="plain" size="none" onClick={() => { setMenu(null); return deleteDebitNote(d); }}
                    className="w-full flex items-center gap-2 px-3 py-2 text-left hover:bg-state-problem-hover text-state-problem">
                    Delete draft
                  </Button>
                </>
              )}
          </RowMenu>
        );
      })()}

      {detailId && (
        <DebitNoteViewDrawer
          dnId={detailId}
          clientId={clientId}
          vendorName={
            debitNotes.find((d) => d.id === detailId)?.vendor_name
            ?? vendors.find((v) => v.id === debitNotes.find((d) => d.id === detailId)?.vendor_id)?.name
            ?? ""
          }
          onClose={() => setDetailId(null)}
          onEdit={(id) => router.push(`/clients/${clientId}/purchases/debit-notes/${id}/edit`)}
          onIssue={(dn) => { setDetailId(null); return issueDebitNote(dn.id); }}
          onDelete={deleteDebitNote}
          onDuplicate={duplicateDebitNote}
        />
      )}

      {/* Bulk import (CSV / XLSX) — reuses the existing create endpoint */}
      {showImport && (
        <CsvImportModal
          title="Import Debit Notes"
          columns={PURCHASE_DEBIT_NOTE_IMPORT_COLUMNS}
          templateFilename="purchase_debit_notes_template"
          onImport={handleImport}
          onClose={() => setShowImport(false)}
          uploadOptions={<RatesIncludeGstChoice id="purchase-debit-note-import-rates" value={importRatesIncludeGst} onChange={setImportRatesIncludeGst} kind="purchase-note" />}
        />
      )}

      {/* Table — shared DataTable (search, sort, filters, pagination, export, prefs) */}
      {noteAddressMiss && <Callout tone="attention">{noteAddressMiss}</Callout>}
      <DataTable
        data={debitNotes}
        columns={columns}
        filters={filters}
        getRowId={(d) => d.id}
        onRowClick={(d) => setDetailId(d.id)}
        rowHref={(d) => noteHref(clientId, "purchases", "debit-notes", d.id)}
        highlightRowId={openDoc ?? null}
        loading={loading}
        error={loadFailed ? "Couldn't load debit notes — the request failed or timed out." : null}
        onRetry={load}
        onRefresh={load}
        searchPlaceholder="Search DN no., vendor, or reason…"
        initialSort={{ key: "debit_note_date", dir: "desc" }}
        exportFilename="debit-notes"
        persistKey="purchases.debit-notes"
        emptyTitle={`No debit notes in FY ${financialYear}`}
        emptyDescription="A debit note reduces what you owe a supplier after a bill was entered: goods returned, a rate difference, a short supply."
        emptyAction={
          <EmptyStateActions>
            <EmptyStateAction requires={["accounting", "write"]} icon={<Plus size={14} />} label="Create Debit Note"
              href={`/clients/${clientId}/purchases/debit-notes/new/edit`} />
            <EmptyStateAction requires={["accounting", "write"]} variant="secondary" icon={<Upload size={14} />} label="Import from CSV"
              onClick={() => setShowImport(true)} />
          </EmptyStateActions>
        }
        toolbarExtra={
          <>
            <FinancialYearPicker value={financialYear} onChange={onFinancialYearChange} />
            <button
              onClick={() => setShowImport(true)}
              className="flex items-center gap-1.5 text-xs border border-ps-border text-ps-label px-3 py-1.5 rounded-lg hover:bg-ps-bg"
            >
              <Upload size={12} /> Import
            </button>
            <Link href={`/clients/${clientId}/purchases/debit-notes/new/edit`}
              className="flex items-center gap-1.5 text-xs bg-gold text-brand-dark px-3 py-1.5 rounded-lg hover:bg-gold-hover">
              <Plus size={12} /> Create Debit Note
            </Link>
          </>
        }
        bulkActions={bulkActions}
        rowActions={(d) => (
          <div className="flex items-center justify-end gap-2">
            {d.status === "draft" && (
              <Button variant="plain" size="none" spinner={false}
                onClick={() => issueDebitNote(d.id)}
                disabled={issuingId === d.id}
                className="text-xs text-link hover:underline flex items-center gap-1 disabled:opacity-50 disabled:no-underline"
              >
                {issuingId === d.id ? <Loader2 size={11} className="animate-spin" /> : <CheckCircle size={11} />} Issue
              </Button>
            )}
            <button
              onClick={(e) => openMenuFor(e, d)}
              aria-haspopup="true" aria-expanded={menu?.id === d.id}
              aria-label={`Actions for debit note ${d.debit_note_no || d.id}`}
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

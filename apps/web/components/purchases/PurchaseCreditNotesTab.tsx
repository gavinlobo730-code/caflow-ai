"use client";

/**
 * The client Purchases screen's Credit Notes tab (CGST Act s.34(3)), in a file of its own and loaded when the tab is opened (POST-A-133). Moved unchanged from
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
import { PurchaseCreditNoteViewDrawer } from "@/components/purchases/PurchaseCreditNoteViewDrawer";
import type { PurchaseCreditNoteDetail } from "@/components/purchases/PurchaseCreditNoteEditor";
import { writePurchaseCreditNoteDuplicateSeed } from "@/lib/purchases/purchaseCreditNoteDuplicateSeed";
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
import { buildPurchaseCreditNotes, PURCHASE_CREDIT_NOTE_IMPORT_COLUMNS, type NameRef, type PurchaseServiceRef } from "@/lib/imports/mappers";
import { mapWithConcurrency } from "@/lib/table/concurrency";
import { RowMenu } from "@/components/ui/row-menu";
import { Button } from "@/components/ui/button";
import { EmptyStateAction, EmptyStateActions } from "@/components/ui/empty-state-action";
import { formatDate } from "@/lib/dates/format";
import { apiCall, getAuthToken, HELD_DIALOG_MS } from "@/lib/invoices/shared";
import { fmt, fyRange, lookupOriginalBills, STATUS_COLORS, type Vendor } from "@/components/purchases/purchasesShared";
import { statusWords } from "@/lib/text/statusWords";
import type { Body } from "@/lib/api/contract";

// ── Purchase Credit Notes (CGST Act §34(3) — vendor undercharge correction) ──
// The increase-side mirror of Debit Notes above: a vendor undercharged us on
// the original bill and we now owe more. Same shape, same flow, just pointed
// at /api/purchase-credit-notes and the opposite ledger direction (a credit
// note CREDITS — increases — our trade payable).

interface PurchaseCreditNoteRow {
  id: string;
  credit_note_no: string | null;
  credit_note_date: string;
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

export default function PurchaseCreditNotes({ clientId, financialYear, onFinancialYearChange, openDoc }: { clientId: string; financialYear: string; onFinancialYearChange: (fy: string) => void; openDoc?: string | null }) {
  const router = useRouter();
  const [creditNotes, setCreditNotes] = useState<PurchaseCreditNoteRow[]>([]);
  const [vendors, setVendors] = useState<Vendor[]>([]);
  // See DebitNotes' identical fetch above — same import-only purpose. The
  // bill register itself is resolved lazily in handleImport, not loaded here
  // — see lookupOriginalBills.
  const [services, setServices] = useState<ServiceCatalogueItem[]>([]);
  const [showImport, setShowImport] = useState(false);
  const [loading, setLoading] = useState(true);
  // See PurchaseBills.loadFailed (audit M17): a failed fetch must show a retryable
  // error, not the "No credit notes" empty state that a genuinely empty FY shows.
  const [loadFailed, setLoadFailed] = useState(false);
  const [msg, setMsg] = useState<{ type: "ok" | "err"; text: string } | null>(null);
  const [registerNotes, setRegisterNotes] = useState<RegisterNote[]>([]);
  const [issuingId, setIssuingId] = useState<string | null>(null);
  const [menu, setMenu] = useState<({ id: string } & RowMenuPlace) | null>(null);
  const [detailId, setDetailId] = useState<string | null>(null);

  const load = useCallback(async () => {
    setLoading(true);
    setLoadFailed(false);
    const supabase = getSupabaseClient();
    const { start, end } = fyRange(financialYear);
    try {
      const [pcnRes, vendorsRes, servicesRes] = await Promise.all([
        selectAll(() => supabase
          .from("purchase_credit_notes")
          .select("*, purchase_bills(bill_no, our_reference)")
          .eq("client_id", clientId)
          .gte("credit_note_date", start)
          .lte("credit_note_date", end)
          .order("credit_note_date", { ascending: false })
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
      // M17: a failed credit-notes fetch (thrown or non-null PostgREST error) must
      // surface as retryable, not read as an empty FY (identical to having none).
      if (pcnRes.error) throw pcnRes.error;
      const vendorList = (vendorsRes.data as Vendor[]) ?? [];
      const vendorMap = new Map(vendorList.map((v) => [v.id, v.name]));
      const rows = ((pcnRes.data as PurchaseCreditNoteRow[]) ?? []).map((d) => ({
        ...d,
        vendor_name: vendorMap.get(d.vendor_id) ?? "—",
      }));
      setCreditNotes(rows);
      setVendors(vendorList);
      setServices((servicesRes.data as ServiceCatalogueItem[]) ?? []);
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

  /** Bulk-import handler for the CSV/XLSX modal. Maps flat rows → grouped
   * Purchase Credit Notes via buildPurchaseCreditNotes, then POSTs each note
   * once through the existing create endpoint (draft-only). */
  // Whether the file's rates include GST (POST-A-587 (2)); each note's route works them back on the server when they do.
  const [importRatesIncludeGst, setImportRatesIncludeGst] = useState(false);

  async function handleImport(rows: ImportRow[]): Promise<{ imported: number; errors: string[]; notes: string[] }> {
    const vendorRefs: NameRef[] = vendors.map((v) => ({ id: v.id, name: v.name }));
    const serviceRefs: PurchaseServiceRef[] = services.map((s) => ({
      id: s.id, name: s.name, description: s.description, hsn_sac: s.hsn_sac,
      gst_rate_bps: s.gst_rate_bps, purchase_price_paise: s.purchase_price_paise, unit: s.unit,
    }));
    const originalBills = await lookupOriginalBills(clientId, rows);
    const { notes, errors } = buildPurchaseCreditNotes(rows, clientId, vendorRefs, originalBills, serviceRefs);
    if (notes.length === 0) return { imported: 0, errors, notes: [] };
    const token = await getAuthToken();
    let imported = 0;
    const workedBack: string[] = [];
    for (const note of notes) {
      const result = await apiCall(noteCreatePath("/api/purchase-credit-notes/", importRatesIncludeGst), "POST", note satisfies Body<"POST /api/purchase-credit-notes/">, token);
      if (result.success) workedBack.push(...importNotesOf(result.data));
      if (result.success) imported += 1;
      else errors.push(result.error ?? "Bulk import failed");
    }
    if (imported > 0) load();
    return { imported, errors, notes: workedBack };
  }

  function openMenuFor(e: React.MouseEvent, pcn: PurchaseCreditNoteRow) {
    setMenu({ id: pcn.id, ...rowMenuAt(e, 176) });
  }

  async function issueCreditNote(id: string) {
    if (issuingId) return;
    setIssuingId(id);
    try {
      const token = await getAuthToken();
      const result = await apiCall(`/api/purchase-credit-notes/${id}/issue`, "POST", undefined, token, { timeoutMs: HELD_DIALOG_MS });
      if (!result.success) throw new Error(result.error ?? "Failed to issue credit note");
      setMsg({ type: "ok", text: "Credit note issued." });
      // The mirror of the debit-note path. A §34(3) note INCREASES what was
      // credited, so the deduction may be SHORT — the §201(1A) direction.
      setRegisterNotes(dedupeRegisterNotes(topLevelNotesFrom(result.data)));
      load();
    } catch (e) {
      setMsg({ type: "err", text: e instanceof Error ? e.message : "Error issuing credit note" });
    } finally {
      setIssuingId(null);
    }
  }

  async function deletePcn(pcn: PurchaseCreditNoteRow | PurchaseCreditNoteDetail) {
    const ok = await confirmDialog({
      title: `Delete ${pcn.credit_note_no || "this credit note"}?`,
      message: "This cannot be undone.",
      confirmLabel: "Delete",
      danger: true,
    });
    if (!ok) return;
    setDetailId(null);
    try {
      const token = await getAuthToken();
      const result = await apiCall(`/api/purchase-credit-notes/${pcn.id}`, "DELETE", undefined, token, { timeoutMs: HELD_DIALOG_MS });
      if (!result.success) throw new Error(result.error ?? "Failed to delete credit note");
      setMsg({ type: "ok", text: `${pcn.credit_note_no || "Credit note"} deleted` });
      load();
    } catch (err) {
      setMsg({ type: "err", text: err instanceof Error ? err.message : "Failed to delete credit note" });
    }
  }

  function duplicatePcn(pcn: PurchaseCreditNoteDetail) {
    writePurchaseCreditNoteDuplicateSeed(pcn);
    setDetailId(null);
    router.push(`/clients/${clientId}/purchases/credit-notes/new/edit`);
  }

  // Bulk delete over the DataTable's selected rows — draft-only on the
  // backend (422s "Cannot delete an issued credit note…" for anything
  // already issued); loop per row so one rejection doesn't abort the rest.
  const handleBulkDelete = useCallback(async (rows: PurchaseCreditNoteRow[]): Promise<boolean> => {
    const token = await getAuthToken();
    const results = await Promise.all(
      rows.map(async (d) => {
        try {
          const result = await apiCall(`/api/purchase-credit-notes/${d.id}`, "DELETE", undefined, token);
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
    setMsg({ type: "ok", text: `${deleted} credit note${deleted === 1 ? "" : "s"} deleted.` });
    return true;
  }, [load]);

  // Bulk issue over the DataTable's selected rows. POST
  // /api/purchase-credit-notes/{id}/issue is draft-only on the backend — loop
  // per row, at most 8 in flight at once (see handleBulkReceive on the Bills
  // tab for why unbounded Promise.all breaks down at large selection sizes);
  // non-draft rows are skipped client-side rather than sent to 422.
  const handleBulkIssue = useCallback(async (rows: PurchaseCreditNoteRow[]): Promise<boolean> => {
    const token = await getAuthToken();
    const draftRows = rows.filter((d) => d.status === "draft");
    const skipped = rows.length - draftRows.length;

    type IssueResult = { ok: true } | { ok: false; reason: string };
    const results: IssueResult[] = await mapWithConcurrency(draftRows, 8, async (d): Promise<IssueResult> => {
      try {
        const result = await apiCall(`/api/purchase-credit-notes/${d.id}/issue`, "POST", undefined, token);
        if (result.success) return { ok: true };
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
    const text = parts.length > 0 ? `${parts.join(", ")}.` : "No draft credit notes selected.";

    if (skipped > 0 || failed > 0) {
      setMsg({ type: "err", text });
      return false;
    }
    setMsg({ type: "ok", text });
    return true;
  }, [load]);

  const columns: Column<PurchaseCreditNoteRow>[] = useMemo(() => [
    { key: "credit_note_no", header: "CN No", accessor: (d) => d.credit_note_no ?? "", searchable: true, sortable: true, sticky: true, hideable: false,
      render: (d) => <span className="font-mono font-medium text-ps-ink">{d.credit_note_no ?? "—"}</span> },
    { key: "credit_note_date", header: "Date", accessor: (d) => d.credit_note_date, sortable: true,
      render: (d) => <span className="text-ps-label whitespace-nowrap">{formatDate(d.credit_note_date)}</span> },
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

  const filters: FilterDef<PurchaseCreditNoteRow>[] = useMemo(() => [
    { key: "status", label: "Status", type: "select", accessor: (d) => d.status, options: [
      { value: "draft", label: "Draft" },
      { value: "issued", label: "Issued" },
    ] },
    { key: "vendor_name", label: "Vendor", type: "select", accessor: (d) => d.vendor_name ?? "",
      options: vendors.map((v) => ({ value: v.name, label: v.name })) },
  ], [vendors]);

  const bulkActions: BulkAction<PurchaseCreditNoteRow>[] = useMemo(() => [
    {
      id: "issue",
      label: "Issue draft(s)",
      icon: <CheckCircle size={12} />,
      confirm: "Issue the selected draft credit notes? This posts a journal entry for each and cannot be undone.",
      run: handleBulkIssue,
    },
    {
      id: "delete",
      label: "Delete draft(s)",
      icon: <Trash2 size={12} />,
      variant: "danger",
      confirm: "Delete the selected draft credit notes? This cannot be undone.",
      run: handleBulkDelete,
    },
    exportSelectedAction("purchase-credit-notes-selected.csv", columns),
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
          {creditNotes.length} credit note{creditNotes.length !== 1 ? "s" : ""} in FY {financialYear}
        </p>
      </div>

      {/* Row overflow menu — View details always; Edit for any note (draft
          gets the full editor, issued gets the same editor scoped to notes/
          attachment only); Delete for drafts only. No Cancel — a credit note
          has no reversal path, deliberately (CGST Act §34: correct with a
          fresh note). */}
      {menu && (() => {
        const d = creditNotes.find((x) => x.id === menu.id);
        if (!d) return null;
        return (
          <RowMenu place={menu} widthClass="w-44" onClose={() => setMenu(null)}>
              <button onClick={() => { setMenu(null); setDetailId(d.id); }}
                className="w-full flex items-center gap-2 px-3 py-2 text-left hover:bg-ps-bg text-ps-body">
                View details
              </button>
              <button onClick={() => { setMenu(null); router.push(`/clients/${clientId}/purchases/credit-notes/${d.id}/edit`); }}
                className="w-full flex items-center gap-2 px-3 py-2 text-left hover:bg-ps-bg text-ps-body">
                {d.status === "draft" ? "Edit draft" : "Edit"}
              </button>
              {d.status === "draft" && (
                <>
                  <div className="my-1 border-t border-ps-border" />
                  <Button variant="plain" size="none" onClick={() => { setMenu(null); return deletePcn(d); }}
                    className="w-full flex items-center gap-2 px-3 py-2 text-left hover:bg-state-problem-hover text-state-problem">
                    Delete draft
                  </Button>
                </>
              )}
          </RowMenu>
        );
      })()}

      {detailId && (
        <PurchaseCreditNoteViewDrawer
          pcnId={detailId}
          clientId={clientId}
          vendorName={
            creditNotes.find((d) => d.id === detailId)?.vendor_name
            ?? vendors.find((v) => v.id === creditNotes.find((d) => d.id === detailId)?.vendor_id)?.name
            ?? ""
          }
          onClose={() => setDetailId(null)}
          onEdit={(id) => router.push(`/clients/${clientId}/purchases/credit-notes/${id}/edit`)}
          onIssue={(pcn) => { setDetailId(null); return issueCreditNote(pcn.id); }}
          onDelete={deletePcn}
          onDuplicate={duplicatePcn}
        />
      )}

      {/* Bulk import (CSV / XLSX) — reuses the existing create endpoint */}
      {showImport && (
        <CsvImportModal
          title="Import Credit Notes"
          columns={PURCHASE_CREDIT_NOTE_IMPORT_COLUMNS}
          templateFilename="purchase_credit_notes_template"
          onImport={handleImport}
          onClose={() => setShowImport(false)}
          uploadOptions={<RatesIncludeGstChoice id="purchase-credit-note-import-rates" value={importRatesIncludeGst} onChange={setImportRatesIncludeGst} kind="purchase-note" />}
        />
      )}

      {/* Table — shared DataTable (search, sort, filters, pagination, export, prefs) */}
      {noteAddressMiss && <Callout tone="attention">{noteAddressMiss}</Callout>}
      <DataTable
        data={creditNotes}
        columns={columns}
        filters={filters}
        getRowId={(d) => d.id}
        onRowClick={(d) => setDetailId(d.id)}
        rowHref={(d) => noteHref(clientId, "purchases", "credit-notes", d.id)}
        highlightRowId={openDoc ?? null}
        loading={loading}
        error={loadFailed ? "Couldn't load credit notes — the request failed or timed out." : null}
        onRetry={load}
        onRefresh={load}
        searchPlaceholder="Search CN no., vendor, or reason…"
        initialSort={{ key: "credit_note_date", dir: "desc" }}
        exportFilename="purchase-credit-notes"
        persistKey="purchases.credit-notes"
        emptyTitle={`No credit notes in FY ${financialYear}`}
        emptyDescription="A credit note adds to what you owe a supplier after a bill was entered: an extra charge, an under-billing put right (CGST Act §34(3))."
        emptyAction={
          <EmptyStateActions>
            <EmptyStateAction requires={["accounting", "write"]} icon={<Plus size={14} />} label="Create Credit Note"
              href={`/clients/${clientId}/purchases/credit-notes/new/edit`} />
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
            <Link href={`/clients/${clientId}/purchases/credit-notes/new/edit`}
              className="flex items-center gap-1.5 text-xs bg-gold text-brand-dark px-3 py-1.5 rounded-lg hover:bg-gold-hover">
              <Plus size={12} /> Create Credit Note
            </Link>
          </>
        }
        bulkActions={bulkActions}
        rowActions={(d) => (
          <div className="flex items-center justify-end gap-2">
            {d.status === "draft" && (
              <Button variant="plain" size="none" spinner={false}
                onClick={() => issueCreditNote(d.id)}
                disabled={issuingId === d.id}
                className="text-xs text-link hover:underline flex items-center gap-1 disabled:opacity-50 disabled:no-underline"
              >
                {issuingId === d.id ? <Loader2 size={11} className="animate-spin" /> : <CheckCircle size={11} />} Issue
              </Button>
            )}
            <button
              onClick={(e) => openMenuFor(e, d)}
              aria-haspopup="true" aria-expanded={menu?.id === d.id}
              aria-label={`Actions for credit note ${d.credit_note_no || d.id}`}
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

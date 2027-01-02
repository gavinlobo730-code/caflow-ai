"use client";

/**
 * The client Sales screen's Customers tab, in a file of its own and loaded when the tab is opened (POST-A-133). Moved unchanged
 * from `app/clients/[id]/sales/page.tsx`.
 */
import Link from "next/link";
import { rowMenuAt, type RowMenuPlace } from "@/lib/ui/rowMenuPosition";
import { useState, useEffect, useCallback, useMemo } from "react";
import { Plus, FileText, Upload, Pencil, Trash2, MoreHorizontal, RotateCcw, Ban, BookOpen, Paperclip } from "lucide-react";
import { getSupabaseClient } from "@/lib/supabase/client";
import { api } from "@/lib/api";
import { selectAll } from "@/lib/supabase/selectAll";
import { readAtText } from "@/lib/cache/readCache";
import { forgetCustomerLists, readCustomerList } from "@/lib/data/partyLists";
import { formatPaise } from "@/lib/services/formatting";
import { DataTable, exportSelectedAction } from "@/components/ui/data-table";
import { LoadingRegion, SkeletonText } from "@/components/ui/skeleton";
import type { Column, FilterDef } from "@/lib/table/types";
import CsvImportModal from "@/components/LazyCsvImportModal";
import type { ImportRow } from "@/components/CsvImportModal";
import PriceListsPanel from "@/components/sales/PriceListsPanel";
import { buildCustomers, CUSTOMER_IMPORT_COLUMNS } from "@/lib/imports/mappers";
import { clearReports } from "@/lib/accounting/reportCache";
import { CustomerFormModal } from "@/components/customers/CustomerFormModal";
import { apiCall, apiGet, getAuthToken, fmt, type Customer, HELD_DIALOG_MS } from "@/lib/invoices/shared";
import { usePermissions } from "@/lib/auth/AuthContext";
import { RowMenu } from "@/components/ui/row-menu";
import { RecordPapersDialog } from "@/components/documents/RecordPapers";
import { Modal } from "@/components/ui/modal";
import { Button } from "@/components/ui/button";
import { EmptyStateAction, EmptyStateActions } from "@/components/ui/empty-state-action";
import { failureSentence } from "@/lib/api/failureSentence";
import { Toast, SalesTab } from "@/components/sales/salesShared";
import type { Body } from "@/lib/api/contract";

// ── Customers Tab ──────────────────────────────────────────────────────────

interface CustomerDependencies {
  can_delete: boolean;
  dependencies: Record<string, number>;
  total: number;
}

export default function Customers({
  clientId,
  onNavigate,
}: {
  clientId: string;
  onNavigate: (tab: SalesTab, custId?: string) => void;
}) {
  // Adding, importing, editing, reactivating and (one row at a time, written straight to the table under the row policy that
  // asks `client` `write`) deactivating a customer ask `client` `write`, a Manager's or a Partner's. The bulk Deactivate and
  // Delete go through `DELETE /api/customers/{id}` and ask `client` `delete`, a Partner's. Each was offered to every member and
  // came back refused (POST-A-455).
  const { can: canDo } = usePermissions();
  // A customer is added or edited on the books' pair, as its API route asks (POST-B-349, migration 788).
  const mayEditParty = canDo("accounting", "write");
  const mayRemoveParty = canDo("client", "delete");
  const [customers, setCustomers] = useState<Customer[]>([]);
  const [loading, setLoading] = useState(true);
  // See SalesInvoices.loadFailed (audit M17): a failed fetch must not render as
  // an empty customer list.
  const [loadFailed, setLoadFailed] = useState(false);
  /** When the list on screen was read, while it is the last answer painted ahead of the real read (POST-A-124); null once the real one lands. */
  const [paintedFrom, setPaintedFrom] = useState<number | null>(null);
  const [showForm, setShowForm] = useState(false);
  const [showImport, setShowImport] = useState(false);
  const [editCustomer, setEditCustomer] = useState<Customer | null>(null);
  const [deactivateTarget, setDeactivateTarget] = useState<Customer | null>(null);
  const [deactivating, setDeactivating] = useState(false);
  // Row actions overflow menu (anchored to the viewport to avoid table clipping).
  const [menu, setMenu] = useState<({ id: string } & RowMenuPlace) | null>(null);
  /** The customer whose papers are open (POST-A-736). */
  const [papersOf, setPapersOf] = useState<{ id: string; name: string } | null>(null);
  // Permanent-delete flow: target + the dependency report that gates it.
  const [deleteTarget, setDeleteTarget] = useState<Customer | null>(null);
  const [deleteDeps, setDeleteDeps] = useState<CustomerDependencies | null>(null);
  const [deleteBusy, setDeleteBusy] = useState(false);
  // One action at a time: every button that starts work waits for whichever
  // is already running. Guarding each on its own flag alone let two fire at
  // once, and the second could act on what the first was still changing.
  const actionInFlight = deactivating || deleteBusy;
  const [toast, setToast] = useState<{ msg: string; type: "success" | "error" } | null>(null);

  const load = useCallback(async () => {
    setLoading(true);
    const supabase = getSupabaseClient();
    let painted = false;
    try {
      // Load all customers; active/inactive scoping is a client-side DataTable filter. The last answer is painted at once from the shared
      // read cache and the real read always follows (POST-A-124); a failed read throws, so it is never stored.
      const data = await readCustomerList<Customer>(clientId, async () => {
        const { data, error } = await selectAll(() =>
          supabase
            .from("customers")
            .select(
              "id, name, gstin, state_code, pan, tan, email, phone, city, state, opening_balance_paise, opening_balance_date, credit_days, credit_limit_paise, is_active"
            )
            .eq("client_id", clientId)
            .order("name")
            .order("id"),
        );
        if (error) throw error;
        return (data as Customer[]) ?? [];
      }, (last, readAt) => { painted = true; setCustomers(last); setPaintedFrom(readAt); setLoading(false); });
      setCustomers(data);
      setPaintedFrom(null);
      setLoadFailed(false);
    } catch {
      // Was swallowed: a failed fetch rendered as "no customers", which on this
      // tab invites the CA to re-create customers that already exist. A list painted from the last read stays up and says it is not current.
      if (!painted) setCustomers([]);
      setLoadFailed(true);
    } finally {
      setLoading(false);
    }
  }, [clientId]);

  useEffect(() => { load(); }, [load]);

  function showToast(msg: string, type: "success" | "error") {
    setToast({ msg, type });
    setTimeout(() => setToast(null), 4000);
  }

  // Deactivation is destructive (the customer disappears from new-invoice
  // pickers), so it is gated behind an explicit confirmation modal. We only
  // flip is_active; existing invoices, receipts and journal entries are never
  // touched — accounting history must remain intact.
  async function confirmDeactivate() {
    if (!deactivateTarget) return;
    setDeactivating(true);
    let error: unknown = null;
    // Let go of the dialog in a finally, so a write that throws cannot leave it held until the page is reloaded (POST-A-395).
    try {
      await api.customers.setActive(deactivateTarget.id, false);
    } catch (e) {
      error = e;
    } finally {
      setDeactivating(false);
    }
    forgetCustomerLists();  // a write of this family: the cached list is forgotten whatever the answer (POST-A-124)
    if (error) {
      // A request that got no answer may have gone through: it is said as that, not as a failure (POST-A-414).
      showToast(failureSentence(error, "Failed to deactivate customer", "write"), "error");
      setDeactivateTarget(null);
      return;
    }
    showToast("Customer deactivated", "success");
    setDeactivateTarget(null);
    load();
  }

  // Reactivate an inactive customer (Inactive → Active). History is untouched;
  // it simply becomes selectable for new invoices again.
  async function reactivateCustomer(c: Customer) {
    let error: unknown = null;
    try {
      await api.customers.setActive(c.id, true);
    } catch (e) {
      error = e;
    }
    forgetCustomerLists();  // a write of this family: the cached list is forgotten whatever the answer (POST-A-124)
    if (error) { showToast(failureSentence(error, "Failed to reactivate customer", "write"), "error"); return; }
    showToast("Customer reactivated", "success");
    load();
  }

  // Open the permanent-delete flow: ask the backend which accounting records (if
  // any) reference this customer, then show either the blocked or confirm dialog.
  async function startDelete(c: Customer) {
    setDeleteTarget(c);
    setDeleteDeps(null);
    const token = await getAuthToken();
    const res = await apiGet(`/api/customers/${c.id}/dependencies`, token);
    if (res.success) setDeleteDeps(res.data as CustomerDependencies);
    else { showToast(res.error || "Could not check customer dependencies", "error"); setDeleteTarget(null); }
  }

  // Permanent delete — only reachable when the dependency check returned clean.
  // The backend re-checks and refuses (409) if anything was created meanwhile.
  async function confirmDelete() {
    if (!deleteTarget) return;
    setDeleteBusy(true);
    try {
      const token = await getAuthToken();
      const res = await apiCall(`/api/customers/${deleteTarget.id}?permanent=true`, "DELETE", undefined, token, { timeoutMs: HELD_DIALOG_MS });
      forgetCustomerLists();  // a write of this family: the cached list is forgotten whatever the answer (POST-A-124)
      if (!res.success) {
        showToast(res.error ?? "Failed to delete customer", "error");
        return;
      }
      showToast("Customer deleted", "success");
      setDeleteTarget(null);
      setDeleteDeps(null);
      load();
    } catch (e) {
      showToast(e instanceof Error ? e.message : "Failed to delete customer", "error");
    } finally {
      setDeleteBusy(false);
    }
  }

  // Anchor the overflow menu to the viewport (the table scrolls/clips, so an
  // in-flow dropdown would be cut off). Right-align a 176px menu under the button, or above it near the foot of the window (lib/ui/rowMenuPosition).
  function openMenuFor(e: React.MouseEvent, c: Customer) {
    setMenu({ id: c.id, ...rowMenuAt(e, 176) });
  }

  /** Bulk-import customers through /api/customers/bulk — one request for the
   *  whole file instead of one POST per row (was the real bottleneck on a
   *  100-row import: 100 sequential round-trips, each re-running the same
   *  dedup query). Master-data integrity: re-importing the same file must
   *  NOT create duplicates. We detect existing customers BEFORE sending —
   *  by GSTIN (CGST Act §25, preferred), then PAN (IT Act §139A), then
   *  normalised name — and skip them client-side. The bulk endpoint applies
   *  the same GSTIN/PAN guard as a second line of defence (its `duplicates`
   *  entries are also counted as skipped); name-only matching has no backend
   *  equivalent, so that pass stays here. */
  async function handleImport(
    rows: ImportRow[]
  ): Promise<{ imported: number; errors: string[]; skipped: number; skippedDetail: string[] }> {
    const { records, errors } = buildCustomers(rows, clientId);
    if (records.length === 0) return { imported: 0, errors, skipped: 0, skippedDetail: [] };
    const token = await getAuthToken();

    // Snapshot the current active customers to match against.
    const supabase = getSupabaseClient();
    const { data: existingRows, error: existingError } = await selectAll(() => supabase
      .from("customers")
      .select("name, gstin, pan")
      .eq("client_id", clientId)
      .eq("is_active", true)
      .order("id"));
    // The pager hands a failure back as `error` and does not throw. Without the snapshot every row would be taken for a new customer, so a
    // failed read stops the import: nothing is sent, and the person is told why (POST-A-527).
    if (existingError) {
      return {
        imported: 0,
        errors: [...errors, "The customers already on file could not be read, so nothing was imported: without that check a row that already exists would be added again. Try the import again."],
        skipped: 0,
        skippedDetail: [],
      };
    }

    const keyOf = (r: { gstin?: string | null; pan?: string | null; name?: string | null }): string | null => {
      if (r.gstin) return "g:" + r.gstin.trim().toUpperCase();
      if (r.pan) return "p:" + r.pan.trim().toUpperCase();
      if (r.name) return "n:" + r.name.trim().toLowerCase();
      return null;
    };

    const seen = new Set<string>();
    for (const e of existingRows ?? []) {
      const k = keyOf(e);
      if (k) seen.add(k);
    }

    let skipped = 0;
    const skippedDetail: string[] = [];
    const toCreate: typeof records = [];
    for (const c of records) {
      const k = keyOf(c);
      // Already present (in the firm's books or earlier in this same file).
      if (k && seen.has(k)) {
        skipped++;
        skippedDetail.push(`"${c.name}" already exists — skipped`);
        continue;
      }
      if (k) seen.add(k);
      toCreate.push(c);
    }

    let imported = 0;
    if (toCreate.length > 0) {
      const result = await apiCall("/api/customers/bulk", "POST", { customers: toCreate } satisfies Body<"POST /api/customers/bulk">, token);
      forgetCustomerLists();  // a write of this family: the cached list is forgotten whatever the answer (POST-A-124)
      if (result.success) {
        const data = result.data as {
          created: unknown[];
          duplicates: { name?: string }[];
          errors: { name?: string; error: string }[];
        };
        imported = data.created.length;
        for (const d of data.duplicates) {
          skipped++;
          skippedDetail.push(`"${d.name ?? "?"}" already exists — skipped`);
        }
        for (const e of data.errors) {
          errors.push(`Customer "${e.name ?? "?"}": ${e.error}`);
        }
      } else {
        errors.push(result.error ?? "Bulk import failed");
      }
    }

    if (imported > 0) { load(); clearReports(clientId); }
    return { imported, errors, skipped, skippedDetail };
  }

  // Bulk deactivate — routed through the real API (unlike confirmDeactivate
  // above, which writes to Supabase directly and leaves no audit trail) so a
  // batch deactivation is still auditable. Unconditionally safe, same as the
  // single-row version: existing invoices/receipts/journals are untouched.
  async function bulkDeactivate(selected: Customer[]): Promise<boolean> {
    const token = await getAuthToken();
    const targets = selected.filter((c) => c.is_active);
    let deactivated = 0;
    const failures: string[] = [];
    await Promise.all(targets.map(async (c) => {
      try {
        const result = await apiCall(`/api/customers/${c.id}`, "DELETE", undefined, token);
        forgetCustomerLists();  // a write of this family: the cached list is forgotten whatever the answer (POST-A-124)
        if (!result.success) throw new Error(result.error ?? "failed");
        deactivated++;
      } catch (e) {
        failures.push(`${c.name}: ${e instanceof Error ? e.message : "failed"}`);
      }
    }));
    const skipped = selected.length - targets.length;
    const parts: string[] = [];
    if (deactivated) parts.push(`${deactivated} deactivated`);
    if (skipped) parts.push(`${skipped} already inactive`);
    if (failures.length) parts.push(`${failures.length} failed (${failures.slice(0, 3).join("; ")}${failures.length > 3 ? "…" : ""})`);
    showToast(parts.join(", ") || "Nothing to do", failures.length ? "error" : "success");
    if (deactivated) load();
    return failures.length === 0;
  }

  // Bulk permanent delete — no pre-check GET here (unlike the single-row
  // startDelete flow): the backend re-validates dependencies on every call
  // and returns 409 for any customer with linked accounting records, so a
  // blocked row is just reported as a failure rather than fetched twice.
  async function bulkDeletePermanent(selected: Customer[]): Promise<boolean> {
    const token = await getAuthToken();
    let deleted = 0;
    const failures: string[] = [];
    await Promise.all(selected.map(async (c) => {
      try {
        const result = await apiCall(`/api/customers/${c.id}?permanent=true`, "DELETE", undefined, token);
        forgetCustomerLists();  // a write of this family: the cached list is forgotten whatever the answer (POST-A-124)
        if (!result.success) throw new Error(result.error ?? "failed");
        deleted++;
      } catch (e) {
        failures.push(`${c.name}: ${e instanceof Error ? e.message : "failed"}`);
      }
    }));
    const summary = failures.length
      ? `${deleted} deleted, ${failures.length} failed (${failures.slice(0, 3).join("; ")}${failures.length > 3 ? "…" : ""})`
      : `${deleted} customer${deleted !== 1 ? "s" : ""} deleted`;
    showToast(summary, failures.length ? "error" : "success");
    if (deleted) load();
    return failures.length === 0;
  }

  // ── DataTable columns / filters ───────────────────────────────────────────
  const columns: Column<Customer>[] = useMemo(() => [
    { key: "name", header: "Name", accessor: (c) => c.name, searchable: true, sortable: true, sticky: true, hideable: false,
      render: (c) => (
        <div>
          <span className="font-medium text-ps-ink">{c.name}</span>
          {c.email && <div className="text-3xs text-ps-hint">{c.email}</div>}
        </div>
      ) },
    { key: "gstin", header: "GSTIN", accessor: (c) => c.gstin ?? "", searchable: true,
      render: (c) => <span className="font-mono text-ps-label">{c.gstin ?? "—"}</span> },
    // Not shown as a column, but included so search covers phone/email as required.
    { key: "phone", header: "Phone", accessor: (c) => c.phone ?? "", searchable: true, defaultHidden: true,
      render: (c) => <span className="text-ps-label">{c.phone ?? "—"}</span> },
    { key: "state", header: "State", accessor: (c) => c.state ?? c.state_code ?? "",
      render: (c) => <span className="text-ps-label">{c.state ?? c.state_code ?? "—"}</span> },
    { key: "credit_days", header: "Credit Days", accessor: (c) => c.credit_days ?? null, align: "right",
      render: (c) => <span className="text-ps-body">{c.credit_days ?? "—"}</span> },
    { key: "opening_balance_paise", header: "Opening Balance", accessor: (c) => c.opening_balance_paise ?? 0, align: "right",
      exportValue: (c) => formatPaise(c.opening_balance_paise ?? 0),
      render: (c) => <span className="font-mono text-ps-body">{fmt(c.opening_balance_paise ?? 0)}</span> },
    { key: "is_active", header: "Status", accessor: (c) => (c.is_active ? "active" : "inactive"),
      render: (c) => c.is_active ? (
        <span className="px-2 py-0.5 rounded-full text-3xs font-medium bg-state-ready-surface text-state-ready">Active</span>
      ) : (
        <span className="px-2 py-0.5 rounded-full text-3xs font-medium bg-ps-muted text-ps-label">Inactive</span>
      ) },
  ], []);

  const filters: FilterDef<Customer>[] = useMemo(() => [
    { key: "is_active", label: "Status", type: "select", accessor: (c) => (c.is_active ? "active" : "inactive"), options: [
      { value: "active", label: "Active" },
      { value: "inactive", label: "Inactive" },
    ] },
  ], []);

  return (
    <div className="space-y-4 max-w-ps-data mx-auto">
      {toast && <Toast msg={toast.msg} type={toast.type} />}

      <div className="flex items-center justify-between gap-3 flex-wrap">
        <p className="text-xs font-semibold text-ps-body">
          {customers.length} customer{customers.length !== 1 ? "s" : ""}
        </p>
        {mayEditParty && (
          <div className="flex gap-2">
            <button
              onClick={() => setShowImport(true)}
              className="flex items-center gap-1.5 text-xs border border-ps-border text-ps-label px-3 py-1.5 rounded-lg hover:bg-ps-bg"
            >
              <Upload size={12} /> Import
            </button>
            <button
              onClick={() => { setEditCustomer(null); setShowForm(true); }}
              className="flex items-center gap-1.5 text-xs bg-gold text-brand-dark px-3 py-1.5 rounded-lg hover:bg-gold-hover"
            >
              <Plus size={12} /> Add Customer
            </button>
          </div>
        )}
      </div>

      {/* accounting-20 — named price lists and each customer's default one: a PRE-FILL
          source for the rate when an item is picked on a new invoice line. */}
      <PriceListsPanel clientId={clientId} onAddCustomer={() => { setEditCustomer(null); setShowForm(true); }} />

      {showImport && (
        <CsvImportModal
          title="Import Customers"
          columns={CUSTOMER_IMPORT_COLUMNS}
          templateFilename="customers-template.csv"
          onImport={handleImport}
          onClose={() => setShowImport(false)}
        />
      )}

      {showForm && (
        <CustomerFormModal
          clientId={clientId}
          existing={editCustomer}
          onSaved={() => {
            setShowForm(false);
            setEditCustomer(null);
            load();
            showToast(editCustomer ? "Customer updated" : "Customer added", "success");
          }}
          onClose={() => { setShowForm(false); setEditCustomer(null); }}
        />
      )}

      {deactivateTarget && (
        <Modal title="Deactivate Customer?" maxWidthClass="max-w-md" onClose={() => { if (!deactivating) setDeactivateTarget(null); }}>
            <div className="space-y-2">
              <p className="text-sm text-ps-label">
                <span className="font-medium text-ps-ink">{deactivateTarget.name}</span> will no
                longer be available for new invoices.
              </p>
              <p className="text-sm text-ps-label">
                Existing invoices and accounting records will remain unchanged. You can reactivate
                this customer later.
              </p>
            </div>
            <div className="flex justify-end gap-2">
              <button
                onClick={() => setDeactivateTarget(null)}
                disabled={(deactivating) || actionInFlight}
                className="px-4 py-2 text-sm text-ps-label rounded-lg border border-ps-border hover:bg-ps-bg disabled:opacity-50"
              >
                Cancel
              </button>
              <Button variant="plain" size="none"
                onClick={confirmDeactivate}
                disabled={actionInFlight}
                className="px-4 py-2 text-sm font-medium text-white rounded-lg bg-state-problem hover:bg-state-problem/90 disabled:opacity-50"
              >
                {deactivating ? "Deactivating…" : "Deactivate"}
              </Button>
            </div>
        </Modal>
      )}

      {/* Permanent-delete flow: checking → blocked (has records) → confirm (clean) */}
      {deleteTarget && (
        <Modal title={deleteDeps === null ? "Delete customer" : deleteDeps.can_delete ? "Delete Customer?" : "Can't delete this customer"} maxWidthClass="max-w-md"
          onClose={() => { if (!deleteBusy) { setDeleteTarget(null); setDeleteDeps(null); } }}>
            {deleteDeps === null ? (
              <LoadingRegion label="Checking for linked records" noticeClassName="px-6 justify-center text-center"><SkeletonText lines={3} /></LoadingRegion>
            ) : deleteDeps.can_delete ? (
              <>
                <div className="space-y-2">
                  <p className="text-sm text-ps-label">
                    <span className="font-medium text-ps-ink">{deleteTarget.name}</span> has no
                    linked invoices, receipts, credit notes or opening balance.
                  </p>
                  <p className="text-sm text-ps-label">
                    This permanently removes the customer and cannot be undone.
                  </p>
                </div>
                <div className="flex justify-end gap-2">
                  <button
                    onClick={() => { setDeleteTarget(null); setDeleteDeps(null); }}
                    disabled={deleteBusy}
                    className="px-4 py-2 text-sm text-ps-label rounded-lg border border-ps-border hover:bg-ps-bg disabled:opacity-50"
                  >
                    Cancel
                  </button>
                  <Button variant="plain" size="none"
                    onClick={confirmDelete}
                    disabled={actionInFlight}
                    className="px-4 py-2 text-sm font-medium text-white rounded-lg bg-state-problem hover:bg-state-problem/90 disabled:opacity-50"
                  >
                    {deleteBusy ? "Deleting…" : "Delete permanently"}
                  </Button>
                </div>
              </>
            ) : (
              <>
                <div className="space-y-3">
                  <p className="text-sm text-ps-label">
                    <span className="font-medium text-ps-ink">{deleteTarget.name}</span> has linked
                    accounting records, so it can&apos;t be permanently deleted:
                  </p>
                  <ul className="text-sm text-ps-label space-y-1">
                    {([
                      ["invoices", "Invoices"],
                      ["receipts", "Receipts"],
                      ["credit_notes", "Credit notes"],
                      ["debit_notes", "Debit notes"],
                      ["recurring_templates", "Recurring templates"],
                      ["cheques", "Post-dated cheques"],
                      ["old_books", "Vouchers of the client's old books"],
                      ["gst_deducted", "GST they deducted from what they paid"],
                      ["refunds", "Credit paid back to them"],
                      ["journals", "Lines of manual journals"],
                      ["opening_balance", "Opening balance"],
                    ] as const)
                      .filter(([k]) => (deleteDeps.dependencies?.[k] ?? 0) > 0)
                      .map(([k, label]) => (
                        <li key={k} className="flex items-center gap-2">
                          <span className="h-1.5 w-1.5 rounded-full bg-state-attention" />
                          {k === "opening_balance"
                            ? "Has an opening balance"
                            : `${label}: ${deleteDeps.dependencies[k]}`}
                        </li>
                      ))}
                  </ul>
                  <p className="text-sm text-ps-label">
                    Deactivate the customer instead — this keeps all history and removes it from new
                    invoices.
                  </p>
                </div>
                <div className="flex justify-end gap-2">
                  <button disabled={actionInFlight}
                    onClick={() => { setDeleteTarget(null); setDeleteDeps(null); }}
                    className="px-4 py-2 text-sm text-ps-label rounded-lg border border-ps-border hover:bg-ps-bg"
                  >
                    Close
                  </button>
                  {deleteTarget.is_active && (
                    <button
                      onClick={() => { const t = deleteTarget; setDeleteTarget(null); setDeleteDeps(null); setDeactivateTarget(t); }}
                      className="px-4 py-2 text-sm font-medium text-brand-dark rounded-lg bg-gold hover:bg-gold-hover"
                    >
                      Deactivate instead
                    </button>
                  )}
                </div>
              </>
            )}
        </Modal>
      )}

      {papersOf && <RecordPapersDialog kind="customer" recordId={papersOf.id} label={papersOf.name} onClose={() => setPapersOf(null)} />}
      {/* Row actions overflow menu (viewport-anchored to dodge table clipping) */}
      {menu && (() => {
        const c = customers.find((x) => x.id === menu.id);
        if (!c) return null;
        return (
          <RowMenu place={menu} widthClass="w-44" onClose={() => setMenu(null)}>
              {mayEditParty && (
                <button onClick={() => { setMenu(null); setEditCustomer(c); setShowForm(true); }}
                  className="w-full flex items-center gap-2 px-3 py-2 text-left hover:bg-ps-bg text-ps-body">
                  <Pencil size={13} /> Edit
                </button>
              )}
              <button onClick={() => { setMenu(null); onNavigate("invoices", c.id); }}
                className="w-full flex items-center gap-2 px-3 py-2 text-left hover:bg-ps-bg text-ps-body">
                <FileText size={13} /> View Invoices
              </button>
              {/* A customer's statement is a report, opened in Reports since 11-12-2026 (IST), for this customer. A link, so
                  a middle-click opens it in a new tab. */}
              <Link href={`/clients/${clientId}/reports?report=customer-statements&cust=${encodeURIComponent(c.id)}`}
                onClick={() => setMenu(null)}
                className="w-full flex items-center gap-2 px-3 py-2 text-left hover:bg-ps-bg text-ps-body">
                <BookOpen size={13} /> View Ledger
              </Link>
              <button onClick={() => { setMenu(null); setPapersOf({ id: c.id, name: c.name }); }}
                className="w-full flex items-center gap-2 px-3 py-2 text-left hover:bg-ps-bg text-ps-body">
                <Paperclip size={13} /> Papers
              </button>
              {mayEditParty && <div className="my-1 border-t border-ps-border" />}
              {c.is_active && mayEditParty ? (
                <button onClick={() => { setMenu(null); setDeactivateTarget(c); }}
                  className="w-full flex items-center gap-2 px-3 py-2 text-left hover:bg-ps-bg text-ps-body">
                  <Ban size={13} /> Deactivate
                </button>
              ) : !c.is_active && mayEditParty ? (
                <Button variant="plain" size="none" onClick={() => { setMenu(null); return reactivateCustomer(c); }}
                  className="w-full flex items-center gap-2 px-3 py-2 text-left hover:bg-ps-bg text-state-ready">
                  <RotateCcw size={13} /> Reactivate
                </Button>
              ) : null}
              {mayRemoveParty && (
                <button onClick={() => { setMenu(null); startDelete(c); }}
                  className="w-full flex items-center gap-2 px-3 py-2 text-left hover:bg-state-problem-hover text-state-problem">
                  <Trash2 size={13} /> Delete
                </button>
              )}
          </RowMenu>
        );
      })()}

      {/* A list painted ahead of the real read says when it was read, and says so again if the real read failed (POST-A-124). */}
      {paintedFrom !== null && (
        <p role="status" className="text-xs text-ps-hint">
          {loadFailed
            ? `Showing the list as it was read at ${readAtText(paintedFrom)}. It could not be refreshed, so it may not be current.`
            : `Showing the list as it was read at ${readAtText(paintedFrom)} while the current one loads…`}
        </p>
      )}
      {/* Table — shared DataTable (search, sort, filters, pagination, export, prefs) */}
      <DataTable
        data={customers}
        columns={columns}
        filters={filters}
        getRowId={(c) => c.id}
        loading={loading}
        error={loadFailed ? "Couldn't load customers — the request failed or timed out." : null}
        onRefresh={load}
        searchPlaceholder="Search by name, GSTIN, email, or phone…"
        initialSort={{ key: "name", dir: "asc" }}
        initialFilters={{ is_active: "active" }}
        exportFilename="customers"
        persistKey="sales.customers"
        emptyTitle="No customers yet"
        emptyDescription="Add the people and businesses this client invoices, or bring the list in from a CSV file or a Tally export."
        emptyAction={
          <EmptyStateActions>
            <EmptyStateAction requires={["accounting", "write"]} icon={<Plus size={14} />} label="Add Customer"
              onClick={() => { setEditCustomer(null); setShowForm(true); }} />
            <EmptyStateAction requires={["accounting", "write"]} variant="secondary" icon={<Upload size={14} />} label="Import from CSV"
              onClick={() => setShowImport(true)} />
            <EmptyStateAction requires={["accounting", "approve"]} variant="secondary" label="Migrate from Tally" href="/migration" />
          </EmptyStateActions>
        }
        bulkActions={[
          ...(mayRemoveParty ? [
            {
              id: "deactivate",
              label: "Deactivate",
              icon: <Ban size={13} />,
              confirm: "Deactivate the selected customers? They will no longer be available for new invoices. Existing records are unaffected and this can be undone.",
              run: bulkDeactivate,
            },
            {
              id: "delete-permanent",
              label: "Delete permanently",
              icon: <Trash2 size={13} />,
              variant: "danger" as const,
              confirm: "Permanently delete the selected customers? Any customer with linked invoices, receipts, credit notes or an opening balance will be skipped. This cannot be undone.",
              run: bulkDeletePermanent,
            },
          ] : []),
          exportSelectedAction("customers-selected.csv", columns),
        ]}
        rowActions={(c) => (
          <button
            onClick={(e) => openMenuFor(e, c)}
            aria-haspopup="true" aria-expanded={menu?.id === c.id}
            aria-label={`Actions for ${c.name}`}
            className="p-1 rounded hover:bg-ps-muted text-ps-label"
          >
            <MoreHorizontal size={16} />
          </button>
        )}
      />
    </div>
  );
}

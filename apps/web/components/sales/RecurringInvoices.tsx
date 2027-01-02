"use client";

/**
 * The client Sales screen's Recurring tab (Phase 4.3), in a file of its own and loaded when the tab is opened (POST-A-133). Moved
 * unchanged from `app/clients/[id]/sales/page.tsx`: templates generate DRAFT invoices through the invoice engine, never issued or
 * mailed by themselves.
 */
import { taxablePaise } from "@/lib/money/gstLine";
import { templateBasePaise } from "@/lib/recurring/templateBase";
import { useState, useEffect, useCallback, useMemo } from "react";
import { recentFirst, useRecentPartyIds } from "@/lib/lookups/recentParties";
import { api } from "@/lib/api";
import { Plus, RefreshCw, X, Clock, Pencil, Trash2 } from "lucide-react";
import { getSupabaseClient } from "@/lib/supabase/client";
import { selectAll } from "@/lib/supabase/selectAll";
import { paiseFromRupeeInput, parseQuantity } from "@/lib/money/rupeeInput";
import { TableSkeleton, TransactionListSkeleton } from "@/components/ui/skeleton";
import { CustomerLookup } from "@/components/lookups/CustomerLookup";
import { classificationFrom, toClassificationPayload, isNonStandard, SUPPLY_TYPES, INVOICE_TYPES, type ClassificationState } from "@/lib/invoices/classification";
import { serviceToLine, type ServiceCatalogueItem } from "@/lib/catalogue/service";
import { ServiceCataloguePicker } from "@/components/lookups/ServiceCataloguePicker";
import { apiCall, apiGet, getAuthToken, fmt, type Customer, HELD_DIALOG_MS } from "@/lib/invoices/shared";
import { gstRateOptions } from "@/lib/invoices/gst";
import { chosenRate, gstRatePercentFromSelect, rateNotChosen } from "@/lib/invoices/rateChosen";
import { Callout } from "@/components/ui/callout";
import { Modal } from "@/components/ui/modal";
import { Button } from "@/components/ui/button";
import { EmptyState } from "@/components/ui/states";
import { DateInput } from "@/components/ui/date-input";
import { useDateProblems, useDateRefusal } from "@/lib/dates/useDateProblems";
import { EmptyStateAction, EmptyStateActions } from "@/components/ui/empty-state-action";
import { Input, Select } from "@/components/ui/field";
import { formatDate, todayIstISO } from "@/lib/dates/format";
import { Toast } from "@/components/sales/salesShared";
import { statusWords } from "@/lib/text/statusWords";
import { mainAction } from "@/lib/keys/onScreen";
import { ListSearch, NoMatchRow, SortTh } from "@/components/ui/list-tools";
import { useList, useShownSelection } from "@/lib/table/useList";
import type { Body } from "@/lib/api/contract";
import { DocumentCostCentre, LineCostCentre, useCostCentres } from "@/components/journal/LineCostCentre";
import { withCentreOnEvery } from "@/lib/accounting/documentCentre";

// ── Recurring Invoices (Phase 4.3) — draft generation from templates ─────────
// Templates generate DRAFT invoices via the existing invoice engine. Never
// auto-issued, never auto-emailed. All money/GST math is server-side.

interface RecurringLine {
  service_catalogue_id?: string | null;
  description: string; hsn_sac: string | null; quantity: number;
  rate_paise: number; gst_rate_bps: number; is_service: boolean; sort_order?: number; cost_centre_id?: string | null;
}
interface RecurringTemplate {
  id: string; client_id: string; customer_id: string; title: string;
  description: string | null; frequency: string; start_date: string;
  end_date: string | null; next_run_date: string | null; notes: string | null;
  is_inter_state: boolean; status: "active" | "paused" | "archived";
  // GSTR-1 classification stamped on every invoice this template generates
  // (task #160). Optional on the type so a template row fetched before
  // migration 270 still parses; classificationFrom supplies the defaults.
  supply_type?: string | null; invoice_type?: string | null; is_reverse_charge?: boolean | null;
  lines: RecurringLine[];
}
interface RecurringRun {
  id: string; occurrence_date: string; status: string; created_at: string;
  invoice: { id: string; invoice_no: string | null; status: string | null; total_paise: number | null } | null;
}
type RecEditorLine = {
  description: string; hsn_sac: string; quantity: string; rate: string; gst: number | null; is_service: boolean | null;
  service_catalogue_id?: string; product?: ServiceCatalogueItem | null; costCentreId?: string;
};

const FREQ_LABEL: Record<string, string> = {
  weekly: "Weekly", monthly: "Monthly", quarterly: "Quarterly", half_yearly: "Half-Yearly", yearly: "Yearly",
};
const REC_STATUS_BADGE: Record<string, string> = {
  active: "bg-state-ready-surface text-state-ready", paused: "bg-state-attention-surface text-state-attention", archived: "bg-ps-muted text-ps-label",
};
/** Where a template is paused, resumed or archived, each address written out so that a search for it finds this screen. */
function statusAddress(id: string, action: "pause" | "resume" | "archive"): string {
  return { pause: `/api/recurring-invoices/${id}/pause`, resume: `/api/recurring-invoices/${id}/resume`, archive: `/api/recurring-invoices/${id}/archive` }[action];
}
// What the template's lines come to before tax, valued the way the invoice raised from it will value them.
const recBase = (lines: RecurringLine[]) => templateBasePaise(lines);

export default function RecurringInvoices({ clientId }: { clientId: string }) {
  const [templates, setTemplates] = useState<RecurringTemplate[]>([]);
  const [customers, setCustomers] = useState<Customer[]>([]);
  const [loading, setLoading] = useState(true);
  const [toast, setToast] = useState<{ msg: string; type: "success" | "error" } | null>(null);
  const [editor, setEditor] = useState<RecurringTemplate | "new" | null>(null);
  const [historyFor, setHistoryFor] = useState<RecurringTemplate | null>(null);
  const [selected, setSelected] = useState<Set<string>>(new Set());

  const [bulkBusy, setBulkBusy] = useState(false);

  const showToast = (msg: string, type: "success" | "error") => { setToast({ msg, type }); setTimeout(() => setToast(null), 4000); };

  const load = useCallback(async () => {
    setLoading(true);
    try {
      const token = await getAuthToken();
      const supabase = getSupabaseClient();
      const [tplRes, { data: custData }] = await Promise.all([
        apiGet(`/api/recurring-invoices?client_id=${encodeURIComponent(clientId)}`, token),
        selectAll(() => supabase.from("customers")
          .select("id, name, gstin, state_code, pan, tan, email, phone, city, state, opening_balance_paise, credit_days, is_active")
          .eq("client_id", clientId).eq("is_active", true).order("name").order("id")),
      ]);
      setTemplates((tplRes.data as RecurringTemplate[]) ?? []);
      setCustomers((custData as Customer[]) ?? []);
    } finally {
      // Always clear the skeleton, even if the network call throws (audit M17).
      setLoading(false);
    }
  }, [clientId]);
  useEffect(() => { load(); }, [load]);

  const custName = (id: string) => customers.find((c) => c.id === id)?.name ?? "—";

  async function runNow(t: RecurringTemplate) {
    try {
      const token = await getAuthToken();
      const res = await apiCall(`/api/recurring-invoices/${t.id}/run`, "POST", undefined, token, { timeoutMs: HELD_DIALOG_MS });
      if (!res.success) throw new Error(res.error ?? "Run failed");
      const d = res.data as { generated_count: number; skipped_count: number };
      showToast(`Generated ${d.generated_count} draft${d.generated_count === 1 ? "" : "s"}`
        + (d.skipped_count ? `; ${d.skipped_count} already existed` : ""), "success");
      load();
    } catch (e) { showToast(e instanceof Error ? e.message : "Run failed", "error"); }
  }

  async function changeStatus(t: RecurringTemplate, action: "pause" | "resume" | "archive") {
    try {
      const token = await getAuthToken();
      const res = await apiCall(statusAddress(t.id, action), "POST", undefined, token, { timeoutMs: HELD_DIALOG_MS });
      if (!res.success) throw new Error(res.error ?? "Update failed");
      showToast(`Template ${action === "resume" ? "resumed" : action + "d"}`, "success");
      load();
    } catch (e) { showToast(e instanceof Error ? e.message : "Update failed", "error"); }
  }

  function toggleRow(id: string) {
    setSelected((prev) => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id); else next.add(id);
      return next;
    });
  }
  function toggleSelectAll() {
    // The rows a search leaves out keep their own tick.
    setSelected((prev) => { const next = new Set(prev); list.rows.forEach((t) => (everyShown ? next.delete(t.id) : next.add(t.id))); return next; });
  }

  // Bulk pause/resume/archive — eligibility mirrors the single-row buttons
  // (pause only shows for active, resume only for paused, archive for
  // anything not already archived). Ineligible selected rows are reported
  // as "skipped", not "failed".
  async function bulkChangeStatus(action: "pause" | "resume" | "archive") {
    const eligible = templates.filter((t) => selected.has(t.id) && (
      action === "pause" ? t.status === "active" :
      action === "resume" ? t.status === "paused" :
      t.status !== "archived"
    ));
    if (eligible.length === 0) { showToast("No eligible templates in selection", "error"); return; }
    setBulkBusy(true);
    try {
      const token = await getAuthToken();
      let ok = 0;
      const failures: string[] = [];
      await Promise.all(eligible.map(async (t) => {
        try {
          const res = await apiCall(statusAddress(t.id, action), "POST", undefined, token);
          if (!res.success) throw new Error(res.error ?? "failed");
          ok++;
        } catch (e) {
          failures.push(`${t.title}: ${e instanceof Error ? e.message : "failed"}`);
        }
      }));
      const skipped = selected.size - eligible.length;
      const parts: string[] = [];
      if (ok) parts.push(`${ok} ${action === "resume" ? "resumed" : action + "d"}`);
      if (skipped) parts.push(`${skipped} not eligible`);
      if (failures.length) parts.push(`${failures.length} failed (${failures.slice(0, 3).join("; ")}${failures.length > 3 ? "…" : ""})`);
      showToast(parts.join(", "), failures.length ? "error" : "success");
      if (ok) { setSelected(new Set()); load(); }
    } catch (e) {
      // Each template reports its own failure into `failures`, so reaching here
      // means getAuthToken() failed — nothing was attempted at all.
      showToast(e instanceof Error ? e.message : "Could not sign the request — nothing was changed.", "error");
    } finally {
      setBulkBusy(false);
    }
  }

  const list = useList(templates, {
    template: (t) => `${t.title} ${t.description ?? ""}`,
    customer: (t) => custName(t.customer_id),
    frequency: (t) => FREQ_LABEL[t.frequency] ?? t.frequency,
    next: (t) => (t.status === "active" ? t.next_run_date : null),
    base: (t) => recBase(t.lines ?? []),
    status: (t) => statusWords(t.status),
  });
  useShownSelection(list.rows.map((t) => t.id), setSelected);
  const everyShown = list.rows.length > 0 && list.rows.every((t) => selected.has(t.id));
  return (
    <div className="space-y-4 max-w-ps-data mx-auto">
      {toast && <Toast msg={toast.msg} type={toast.type} />}

      {editor && (
        <RecurringEditor
          clientId={clientId}
          customers={customers}
          existing={editor === "new" ? null : editor}
          onClose={() => setEditor(null)}
          onSaved={(msg) => { setEditor(null); showToast(msg, "success"); load(); }}
        />
      )}
      {historyFor && (
        <RecurringHistoryDrawer
          template={historyFor}
          customerName={custName(historyFor.customer_id)}
          onClose={() => setHistoryFor(null)}
        />
      )}

      <div className="flex items-start justify-between">
        <div>
          <p className="text-xs font-semibold text-ps-body">
            {templates.length} template{templates.length !== 1 ? "s" : ""}
          </p>
          <p className="text-2xs text-ps-hint mt-0.5">
            Recurring templates generate <strong>draft</strong> invoices for CA review — never auto-issued or auto-emailed.
          </p>
        </div>
        <div className="flex gap-2">
          <button aria-label="Load the recurring invoices again" onClick={load} className="p-1.5 rounded border border-ps-border hover:bg-ps-bg text-ps-label">
            <RefreshCw size={13} className={loading ? "animate-spin" : ""} />
          </button>
          <button onClick={() => setEditor("new")}
            className="flex items-center gap-1.5 text-xs bg-gold text-brand-dark px-3 py-1.5 rounded-lg hover:bg-gold-hover">
            <Plus size={12} /> New Template
          </button>
        </div>
      </div>

      {loading ? (
        <TableSkeleton cols={8} rows={3} />
      ) : templates.length === 0 ? (
        <div className="bg-white rounded-xl border border-ps-border shadow-sm">
          <EmptyState
            icon={<Clock size={32} />}
            title="No recurring templates yet"
            description="Create one to auto-generate draft invoices on a schedule. Each one arrives as a draft; nothing is issued without you."
            action={
              <EmptyStateActions>
                <EmptyStateAction requires={["accounting", "write"]} icon={<Plus size={14} />} label="New Template"
                  onClick={() => setEditor("new")} />
              </EmptyStateActions>
            }
          />
        </div>
      ) : (
        <>
          {selected.size > 0 && (
            <div className="flex flex-wrap items-center gap-2 rounded-lg border border-brand-light bg-brand-surface px-3 py-2 text-xs">
              <span className="font-semibold text-brand-dark">{selected.size} selected</span>
              <div className="ml-auto flex flex-wrap items-center gap-2">
                <Button variant="plain" size="none" onClick={() => bulkChangeStatus("pause")} disabled={bulkBusy}
                  className="inline-flex items-center gap-1.5 rounded-lg border border-brand-light bg-white px-2.5 py-1.5 font-medium text-brand hover:bg-ps-hover disabled:cursor-not-allowed disabled:opacity-50">
                  Pause
                </Button>
                <Button variant="plain" size="none" onClick={() => bulkChangeStatus("resume")} disabled={bulkBusy}
                  className="inline-flex items-center gap-1.5 rounded-lg border border-brand-light bg-white px-2.5 py-1.5 font-medium text-brand hover:bg-ps-hover disabled:cursor-not-allowed disabled:opacity-50">
                  Resume
                </Button>
                <Button variant="plain" size="none" onClick={() => bulkChangeStatus("archive")} disabled={bulkBusy}
                  className="inline-flex items-center gap-1.5 rounded-lg border border-state-problem-border bg-white px-2.5 py-1.5 font-medium text-state-problem hover:bg-state-problem-hover disabled:cursor-not-allowed disabled:opacity-50">
                  Archive
                </Button>
                <button onClick={() => setSelected(new Set())} disabled={bulkBusy} className="text-ps-label hover:text-brand disabled:opacity-50" aria-label="Clear selection">
                  <X size={14} />
                </button>
              </div>
            </div>
          )}
          <div className="bg-white rounded-xl border border-ps-border overflow-hidden shadow-sm">
            <ListSearch list={list} label="Search the recurring invoices" of={clientId} />
            <div className="overflow-x-auto">
              <table className="w-full text-xs">
                <thead>
                  <tr className="border-b border-ps-border text-ps-label bg-ps-bg">
                    <th className="px-4 py-3 text-left font-semibold w-8">
                      <input
                        type="checkbox"
                        aria-label="Select every template shown"
                        checked={everyShown}
                        ref={(el) => { if (el) el.indeterminate = !everyShown && selected.size > 0; }}
                        onChange={toggleSelectAll}
                        className="h-3.5 w-3.5 rounded border-ps-border-strong"
                      />
                    </th>
                    <SortTh list={list} by="template" className="px-3 py-3 text-left font-semibold">Template</SortTh>
                    <SortTh list={list} by="customer" className="px-3 py-3 text-left font-semibold">Customer</SortTh>
                    <SortTh list={list} by="frequency" className="px-3 py-3 text-left font-semibold">Frequency</SortTh>
                    <SortTh list={list} by="next" className="px-3 py-3 text-left font-semibold">Next Run</SortTh>
                    <SortTh list={list} by="base" className="px-3 py-3 text-right font-semibold">Base (excl. GST)</SortTh>
                    <SortTh list={list} by="status" className="px-3 py-3 text-left font-semibold">Status</SortTh>
                    <th className="px-4 py-3 text-right font-semibold">Action</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-ps-border">
                  {list.rows.map((t) => (
                    <tr key={t.id} className="hover:bg-ps-bg">
                      <td className="px-4 py-2.5">
                        <input
                          type="checkbox"
                          aria-label={`Select ${t.title}`}
                          checked={selected.has(t.id)}
                          onChange={() => toggleRow(t.id)}
                          className="h-3.5 w-3.5 rounded border-ps-border-strong"
                        />
                      </td>
                      <td className="px-3 py-2.5">
                        <div className="font-medium text-ps-ink">{t.title}</div>
                        {t.description && <div className="text-3xs text-ps-hint">{t.description}</div>}
                      </td>
                      <td className="px-3 py-2.5 text-ps-body">{custName(t.customer_id)}</td>
                      <td className="px-3 py-2.5 text-ps-label">{FREQ_LABEL[t.frequency] ?? t.frequency}</td>
                      <td className="px-3 py-2.5 text-ps-label whitespace-nowrap">
                        {t.status === "active" ? formatDate(t.next_run_date) : <span className="text-ps-hint">—</span>}
                      </td>
                      <td className="px-3 py-2.5 text-right font-mono text-ps-body">{fmt(recBase(t.lines ?? []))}</td>
                      <td className="px-3 py-2.5">
                        <span className={`px-1.5 py-0.5 rounded-full text-3xs font-medium ${REC_STATUS_BADGE[t.status] ?? "bg-ps-muted text-ps-label"}`}>
                          {statusWords(t.status)}
                        </span>
                      </td>
                      <td className="px-4 py-2.5">
                        <div className="flex items-center justify-end gap-2.5">
                          {t.status === "active" && (
                            <Button variant="plain" size="none" onClick={() => runNow(t)} className="text-xs text-link hover:underline">Run now</Button>
                          )}
                          <button onClick={() => setHistoryFor(t)} className="text-ps-hint hover:text-ps-body" title="History & upcoming">
                            <Clock size={13} />
                          </button>
                          {t.status !== "archived" && (
                            <button onClick={() => setEditor(t)} className="text-ps-hint hover:text-link" title="Edit"><Pencil size={13} /></button>
                          )}
                          {t.status === "active" && (
                            <Button variant="plain" size="none" onClick={() => changeStatus(t, "pause")} className="text-xs text-state-attention hover:underline">Pause</Button>
                          )}
                          {t.status === "paused" && (
                            <Button variant="plain" size="none" onClick={() => changeStatus(t, "resume")} className="text-xs text-state-ready hover:underline">Resume</Button>
                          )}
                          {t.status !== "archived" && (
                            <Button variant="plain" size="none" spinner={false} onClick={() => changeStatus(t, "archive")} className="text-ps-hint hover:text-state-problem" title="Archive"><Trash2 size={13} /></Button>
                          )}
                        </div>
                      </td>
                    </tr>
                  ))}

                  <NoMatchRow list={list} span={8} />
                </tbody>
              </table>
            </div>
          </div>
        </>
      )}
    </div>
  );
}

function RecurringEditor({
  clientId, customers, existing, onClose, onSaved,
}: {
  clientId: string;
  customers: Customer[];
  existing: RecurringTemplate | null;
  onClose: () => void;
  onSaved: (msg: string) => void;
}) {
  const [customerId, setCustomerId] = useState(existing?.customer_id ?? "");
  // The customers this client invoiced most recently go to the top of the picker (POST-A-155); nothing is pre-selected.
  const recentCustomerIds = useRecentPartyIds(api.customers.recent, clientId, !existing);
  const recentCustomers = useMemo(() => recentFirst(recentCustomerIds, customers), [recentCustomerIds, customers]);
  const [title, setTitle] = useState(existing?.title ?? "");
  const [description, setDescription] = useState(existing?.description ?? "");
  const [frequency, setFrequency] = useState(existing?.frequency ?? "monthly");
  // A new template begins on India's day, not the browser's (a browser a few hours ahead of India would offer a day that has not come there).
  const [startDate, setStartDate] = useState(existing?.start_date ?? todayIstISO());
  const [endDate, setEndDate] = useState(existing?.end_date ?? "");
  // The end date is OPTIONAL: text that is not a date reads as blank, and an invoice template meant to stop would keep raising invoices
  // with nothing said (frontend_ux-19).
  const recurringDates = useDateProblems();
  // The first invoice's day is REQUIRED and a cleared box reports no problem (it is blank, not unreadable), so the sentence for a blank one is derived from the box, beside the dates' own,
  // and said through the latch: it goes when a date is typed.
  const startMissing = startDate ? null : "Start date: enter the date of the first invoice.";
  // The window's ORDER is a fact about the two boxes too, so its sentence is derived and said through the same latch, and goes when the boxes are put in order. (Copied into the form's own error it
  // stayed on the form after the cause was fixed, until the next press.)
  const orderProblem = startDate && endDate && endDate < startDate ? "End date cannot be before start date" : null;
  const refusal = useDateRefusal(recurringDates.first ?? startMissing ?? orderProblem);
  const [isInterState, setIsInterState] = useState(existing?.is_inter_state ?? false);
  // Reuses the invoice form's vocabulary and its unknown-value fallback rather
  // than a second copy of the option lists (task #156 / #157).
  const [classification, setClassification] = useState<ClassificationState>(() => classificationFrom(existing));
  const [notes, setNotes] = useState(existing?.notes ?? "");
  const [lines, setLines] = useState<RecEditorLine[]>(
    existing?.lines?.length
      ? existing.lines.map((l) => ({
          description: l.description, hsn_sac: l.hsn_sac ?? "", quantity: String(l.quantity ?? 1),
          rate: String((l.rate_paise ?? 0) / 100), gst: l.gst_rate_bps / 100, is_service: l.is_service,
          service_catalogue_id: l.service_catalogue_id ?? undefined, costCentreId: l.cost_centre_id ?? undefined,
        }))
      : [{ description: "", hsn_sac: "", quantity: "1", rate: "", gst: null, is_service: null }]
  );
  const costCentres = useCostCentres(clientId);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const setLine = (i: number, patch: Partial<RecEditorLine>) =>
    setLines((ls) => ls.map((l, idx) => (idx === i ? { ...l, ...patch } : l)));
  const addLine = () => setLines((ls) => [...ls, { description: "", hsn_sac: "", quantity: "1", rate: "", gst: null, is_service: null }]);
  const removeLine = (i: number) => setLines((ls) => (ls.length > 1 ? ls.filter((_, idx) => idx !== i) : ls));
  // A Product/Service pick pre-fills description/HSN/rate/GST — the CA can
  // still edit description afterwards, same as every other line editor.
  function onPickProduct(i: number, item: ServiceCatalogueItem) {
    const mapped = serviceToLine(item);
    setLine(i, {
      description: mapped.description, hsn_sac: mapped.hsn_sac ?? "", gst: mapped.gst_rate,
      rate: mapped.rate, service_catalogue_id: item.id, product: item, is_service: item.kind ? item.kind === "service" : null,
    });
  }

  // Rate and quantity read exactly, and a line that is not a number contributes
  // nothing to the preview rather than a value nobody typed — submit() below
  // refuses it outright. `parseFloat(l.rate) || 0` read "1,25,000" as 1, so the
  // total shown here and the invoice raised from it were both a rupee.
  const parsedLines = lines.map((l) => ({
    rate: paiseFromRupeeInput(l.rate || "0"),
    quantity: parseQuantity(l.quantity || ""),
  }));
  // Each line is valued by exact decimal multiplication and truncation, as the invoice raised from this template will
  // value it (`taxablePaise`). `Math.round(rate * quantity)` was binary floating point and rounded, so 0.335 units at
  // Rs 1 showed 34 paise where the invoice carries 33.
  const baseTotal = parsedLines.reduce(
    (s, l) => s + (l.rate !== null && l.quantity !== null
      ? taxablePaise(l.quantity, l.rate) : 0),
    0,
  );

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    // A new press begins, so what the last one said is no longer true.
    setError(null);
    // A blank first day went to the server as "" (a 422 there, and a 500 before it): it is asked for here, in the box's words. A stop day before the first day is refused in the same breath.
    if (recurringDates.first ?? startMissing ?? orderProblem) { refusal.refuse(); return; }
    if (!customerId) { setError("Select a customer"); return; }
    if (!title.trim()) { setError("Title is required"); return; }
    if (lines.some((l) => l.description.trim() && !l.service_catalogue_id)) {
      setError("Select a Product/Service for every line item"); return;
    }
    const filled = lines
      .map((l, i) => ({ ...l, ...parsedLines[i] }))
      .filter((l) => l.description.trim());
    const bad = filled.find((l) => l.rate === null || l.quantity === null);
    if (bad) {
      // A blank quantity used to default to 1 and a bad rate to 0, so a
      // mistyped line was raised silently at a figure nobody entered.
      setError(`"${bad.description.trim()}": enter the rate and quantity as plain `
               + "numbers — e.g. 125000 (or 1,25,000) and 2.");
      return;
    }
    const noRate = rateNotChosen(lines.map((l) => ({ gst_rate: l.gst, described: !!l.description.trim() })), (l) => l.described);
    if (noRate) { setError(noRate); return; }
    const payloadLines = filled.map((l) => ({
      service_catalogue_id: l.service_catalogue_id as string,            // a line without one was refused above
      description: l.description.trim(), hsn_sac: l.hsn_sac.trim() || null,
      quantity: l.quantity as number, rate_paise: l.rate as number,
      gst_rate_percent: chosenRate({ gst_rate: l.gst }), is_service: l.is_service, cost_centre_id: l.costCentreId,
    }));
    if (payloadLines.length === 0) { setError("Add at least one line item"); return; }
    setSaving(true); setError(null);
    try {
      const token = await getAuthToken();
      const body = {
        title: title.trim(), description: description.trim() || null, frequency,
        start_date: startDate, end_date: endDate || null, is_inter_state: isInterState,
        notes: notes.trim() || null, lines: payloadLines,
        ...toClassificationPayload(classification),
      };
      let res;
      if (existing) {
        res = await apiCall(`/api/recurring-invoices/${existing.id}`, "PUT", body satisfies Body<"PUT /api/recurring-invoices/{template_id}">, token, { timeoutMs: HELD_DIALOG_MS });
      } else {
        res = await apiCall(`/api/recurring-invoices`, "POST", { ...body, client_id: clientId, customer_id: customerId } satisfies Body<"POST /api/recurring-invoices">, token, { timeoutMs: HELD_DIALOG_MS });
      }
      if (!res.success) throw new Error(res.error ?? "Save failed");
      onSaved(existing ? "Template updated" : "Template created");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Save failed");
    } finally {
      setSaving(false);
    }
  }

  return (
    <Modal title={`${existing ? "Edit" : "New"} Recurring Template`} maxWidthClass="max-w-2xl" onClose={() => { if (!saving) onClose(); }}>
        <form onSubmit={submit} className="space-y-4">
          <div className="grid grid-cols-2 gap-3 max-sm:grid-cols-1">
            <div>
              <label className="block text-xs font-medium text-ps-label mb-1">Customer</label>
              <CustomerLookup
                customers={customers}
                recent={recentCustomers}
                value={customerId}
                onChange={setCustomerId}
                disabled={!!existing}
                placeholder="Select customer…"
                ariaLabel="Customer"
              />
              {existing && <p className="text-3xs text-ps-hint mt-1">Customer can&apos;t be changed after creation.</p>}
            </div>
            <div>
              <label className="block text-xs font-medium text-ps-label mb-1">Title</label>
              <Input aria-label="Title" value={title} onChange={(e) => setTitle(e.target.value)} placeholder="e.g. Monthly bookkeeping fee"
                size="sm" className="px-3 py-2" />
            </div>
          </div>

          <div>
            <label className="block text-xs font-medium text-ps-label mb-1">Description (optional)</label>
            <Input aria-label="Description (optional)" value={description} onChange={(e) => setDescription(e.target.value)}
              size="sm" className="px-3 py-2" />
          </div>

          <div className="grid grid-cols-3 gap-3 max-sm:grid-cols-1">
            <div>
              <label className="block text-xs font-medium text-ps-label mb-1">Frequency</label>
              <Select aria-label="Frequency" value={frequency} onChange={(e) => setFrequency(e.target.value)}
                size="sm" className="pl-3 py-2">
                {Object.entries(FREQ_LABEL).map(([v, l]) => <option key={v} value={v}>{l}</option>)}
              </Select>
            </div>
            <div>
              <label htmlFor="rec-inv-start" className="block text-xs font-medium text-ps-label mb-1">Start date</label>
              <DateInput id="rec-inv-start" value={startDate} onChange={setStartDate}
                onStateChange={recurringDates.watch("start", "Start date")}
                size="sm" className="px-3 py-2" />
            </div>
            <div>
              <label htmlFor="rec-inv-end" className="block text-xs font-medium text-ps-label mb-1">End date (optional)</label>
              <DateInput id="rec-inv-end" anchor={startDate || null} notBefore={startDate || null} value={endDate} onChange={setEndDate}
                onStateChange={recurringDates.watch("end", "End date")}
                size="sm" className="px-3 py-2" />
            </div>
          </div>

          {/* Line items */}
          <div>
            <div className="flex items-center justify-between mb-1.5">
              <label className="text-xs font-medium text-ps-label">Line items</label>
              <button type="button" onClick={addLine} className="text-2xs text-link hover:underline flex items-center gap-1"><Plus size={11} /> Add line</button>
            </div>
            <DocumentCostCentre centres={costCentres} lines={lines} posted={false} onChange={(id) => setLines((ls) => withCentreOnEvery(ls, id))} />
            <div className="space-y-2">
              {lines.map((l, i) => (
                <div key={i} className="border border-ps-border rounded-lg p-2 space-y-1.5">
                  <ServiceCataloguePicker
                    clientId={clientId}
                    value={l.product}
                    onPick={(item) => onPickProduct(i, item)}
                    size="sm"
                    ariaLabel={`Line ${i + 1} product or service`}
                    placeholder="Product/Service…"
                  />
                  <LineCostCentre centres={costCentres} value={l.costCentreId ?? ""} disabled={false} ariaLabel={`Line ${i + 1} cost centre`} className="" onChange={(id) => setLine(i, { costCentreId: id || undefined })} />
                  <div className="grid grid-cols-12 max-sm:grid-cols-2 gap-2 items-center">
                    <Input aria-label={`Line ${i + 1} description`} value={l.description} onChange={(e) => setLine(i, { description: e.target.value })} placeholder="Description"
                      size="sm" className="col-span-3 max-sm:col-span-2 w-auto" />
                    <Input aria-label={`Line ${i + 1} HSN or SAC code`} value={l.hsn_sac} onChange={(e) => setLine(i, { hsn_sac: e.target.value })} placeholder="HSN/SAC"
                      size="sm" className="col-span-2 max-sm:col-span-1 w-auto" />
                    <Input aria-label={`Line ${i + 1} quantity`} value={l.quantity} onChange={(e) => setLine(i, { quantity: e.target.value })} placeholder="Qty" inputMode="decimal"
                      size="sm" className="col-span-2 max-sm:col-span-1 text-right w-auto" />
                    <Input aria-label={`Line ${i + 1} rate (₹)`} value={l.rate} onChange={(e) => setLine(i, { rate: e.target.value })} placeholder="Rate ₹" inputMode="decimal"
                      size="sm" className="col-span-2 max-sm:col-span-1 text-right w-auto" />
                    <Select aria-label={`Line ${i + 1} GST rate`} value={l.gst ?? ""} onChange={(e) => setLine(i, { gst: gstRatePercentFromSelect(e.target.value) })}
                      size="sm" className="col-span-2 max-sm:col-span-1 pl-1 py-1.5 w-auto">
                      <option value="">Choose</option>
                      {gstRateOptions(l.gst).map((g) => <option key={g} value={g}>{g}%</option>)}
                    </Select>
                    <button aria-label={`Remove line ${i + 1}`} type="button" onClick={() => removeLine(i)} className="col-span-1 max-sm:col-span-2 max-sm:justify-end text-ps-hint hover:text-state-problem flex justify-center"><Trash2 size={13} /></button>
                  </div>
                </div>
              ))}
            </div>
            <p className="text-2xs text-ps-hint mt-2">
              Base (excl. GST): <span className="font-mono text-ps-body">{fmt(baseTotal)}</span>. GST is computed by the invoice engine at generation.
            </p>
          </div>

          <div>
            <label className="block text-xs font-medium text-ps-label mb-1">Notes (optional)</label>
            <Input aria-label="Notes (optional)" value={notes} onChange={(e) => setNotes(e.target.value)}
              size="sm" className="px-3 py-2" />
          </div>

          <label className="flex items-center gap-2 text-xs text-ps-label">
            <input type="checkbox" checked={isInterState} onChange={(e) => setIsInterState(e.target.checked)} />
            Charge IGST even where the customer is in this client&apos;s own State
          </label>
          <p className="text-2xs text-ps-label">Left unticked, each invoice takes IGST, or CGST and SGST, from the two States as they are on record that day.</p>

          {/* GSTR-1 classification (task #160). Set once here, inherited by
              every occurrence — an SEZ retainer is an SEZ supply every month.
              Without it the unattended job stamped each generated invoice as a
              plain domestic taxable sale. */}
          <div className="grid grid-cols-2 gap-3 max-sm:grid-cols-1">
            <div>
              <label className="block text-xs font-medium text-ps-label mb-1">Supply type</label>
              <Select aria-label="Supply type" value={classification.supplyType}
                onChange={(e) => setClassification((c) => ({ ...c, supplyType: e.target.value as ClassificationState["supplyType"] }))}
                size="sm" className="pl-3 py-2">
                {SUPPLY_TYPES.map((o) => <option key={o.value} value={o.value}>{o.label}</option>)}
              </Select>
            </div>
            <div>
              <label className="block text-xs font-medium text-ps-label mb-1">Invoice type</label>
              <Select aria-label="Invoice type" value={classification.invoiceType}
                onChange={(e) => setClassification((c) => ({ ...c, invoiceType: e.target.value as ClassificationState["invoiceType"] }))}
                size="sm" className="pl-3 py-2">
                {INVOICE_TYPES.map((o) => <option key={o.value} value={o.value}>{o.label}</option>)}
              </Select>
            </div>
          </div>
          <label className="flex items-center gap-2 text-xs text-ps-label">
            <input type="checkbox" checked={classification.isReverseCharge}
              onChange={(e) => setClassification((c) => ({ ...c, isReverseCharge: e.target.checked }))} />
            Reverse charge (CGST §9(3)/§9(4))
          </label>
          {isNonStandard(classification) && (
            <p className="text-2xs text-state-attention bg-state-attention-surface rounded px-3 py-2">
              Every invoice this template generates will carry this classification.
            </p>
          )}

          <p className="text-2xs text-ps-hint bg-ps-bg rounded px-3 py-2">
            Each run creates a <strong>draft</strong> invoice for CA review — it is never issued or emailed automatically.
          </p>

          {(error || refusal.shown) && <Callout tone="problem">{error || refusal.shown}</Callout>}
          <div className="flex gap-3 justify-end">
            <button disabled={saving} type="button" onClick={onClose} className="text-xs px-4 py-2 border border-ps-border rounded-lg hover:bg-ps-bg">Cancel</button>
            <button type="submit" disabled={saving} {...mainAction()}
              className="text-xs px-4 py-2 bg-gold text-brand-dark rounded-lg hover:bg-gold-hover disabled:opacity-50">
              {saving ? "Saving…" : existing ? "Save changes" : "Create template"}
            </button>
          </div>
        </form>
    </Modal>
  );
}

function RecurringHistoryDrawer({
  template, customerName, onClose,
}: {
  template: RecurringTemplate;
  customerName: string;
  onClose: () => void;
}) {
  const [runs, setRuns] = useState<RecurringRun[]>([]);
  const [upcoming, setUpcoming] = useState<string[]>([]);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    let cancelled = false;
    (async () => {
      try {
        const token = await getAuthToken();
        const [h, p] = await Promise.all([
          apiGet(`/api/recurring-invoices/${template.id}/history`, token),
          apiGet(`/api/recurring-invoices/${template.id}/preview?count=5`, token),
        ]);
        if (cancelled) return;
        setRuns((h.data as RecurringRun[]) ?? []);
        setUpcoming(((p.data as { occurrences: string[] } | null)?.occurrences) ?? []);
      } finally {
        // Clear the skeleton even if a request throws (audit M17).
        if (!cancelled) setLoading(false);
      }
    })();
    return () => { cancelled = true; };
  }, [template.id]);

  return (
    <Modal title={template.title} maxWidthClass="max-w-lg" onClose={onClose}
      note={<>{customerName} · {FREQ_LABEL[template.frequency] ?? template.frequency}</>}>

        {loading ? (
          <TransactionListSkeleton rows={3} />
        ) : (
          <div className="space-y-5">
            {template.status === "active" && (
              <div>
                <p className="text-2xs font-semibold text-ps-label mb-2 uppercase tracking-wide">Upcoming</p>
                {upcoming.length === 0 ? (
                  <p className="text-xs text-ps-hint">No upcoming runs.</p>
                ) : (
                  <div className="flex flex-wrap gap-1.5">
                    {upcoming.map((d) => <span key={d} className="px-2 py-0.5 rounded bg-ps-bg border border-ps-border text-2xs text-ps-label">{d}</span>)}
                  </div>
                )}
              </div>
            )}
            <div>
              <p className="text-2xs font-semibold text-ps-label mb-2 uppercase tracking-wide">History</p>
              {runs.length === 0 ? (
                <p className="text-xs text-ps-hint">No invoices generated yet.</p>
              ) : (
                <div className="space-y-2">
                  {runs.map((r) => (
                    <div key={r.id} className="border border-ps-border rounded-lg p-3 text-xs flex items-center justify-between">
                      <div>
                        <div className="font-medium text-ps-body">{formatDate(r.occurrence_date)}</div>
                        <div className="text-3xs text-ps-hint">
                          {r.invoice?.invoice_no ? `${r.invoice.invoice_no} · ${r.invoice.status ?? "draft"}` : "—"}
                        </div>
                      </div>
                      <div className="flex items-center gap-2">
                        {r.invoice?.total_paise != null && <span className="font-mono text-ps-body">{fmt(r.invoice.total_paise)}</span>}
                        <span className={`px-1.5 py-0.5 rounded-full text-3xs font-medium ${r.status === "generated" ? "bg-state-ready-surface text-state-ready" : r.status === "failed" ? "bg-state-problem-surface text-state-problem" : "bg-ps-muted text-ps-label"}`}>
                          {statusWords(r.status)}
                        </span>
                      </div>
                    </div>
                  ))}
                </div>
              )}
            </div>
          </div>
        )}
        <div className="flex justify-end mt-5 pt-4 border-t border-ps-border">
          <button onClick={onClose} className="text-xs px-4 py-2 border border-ps-border rounded-lg hover:bg-ps-bg">Close</button>
        </div>
    </Modal>
  );
}

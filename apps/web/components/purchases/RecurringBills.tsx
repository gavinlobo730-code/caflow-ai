"use client";

/**
 * Recurring purchase bills (PUR-26).
 *
 * The AP twin of the Sales tab's Recurring section. A template generates DRAFT
 * bills through the ordinary bill engine and never RECEIVES one — receiving is
 * what posts Dr Expense / Dr GST Input / Cr Trade Payables, withholds the TDS
 * and claims the credit, and that stays the CA's act.
 *
 * ZERO BUSINESS LOGIC HERE. The cadence, the catch-up, the idempotency and
 * every rupee are the server's (`services/recurring_purchase_bill_service.py`
 * over `domain/recurrence.py`). This screen collects what the CA decided and
 * renders what the server answered — including the "next dates" list, which is
 * fetched rather than computed, so the browser can never disagree with the job
 * that actually runs.
 */

import { useCallback, useEffect, useMemo, useState } from "react";
import { recentFirst, useRecentPartyIds } from "@/lib/lookups/recentParties";
import { api } from "@/lib/api";
import { DocumentCostCentre, LineCostCentre, useCostCentres } from "@/components/journal/LineCostCentre";
import { withCentreOnEvery } from "@/lib/accounting/documentCentre";
import { Plus, RefreshCw, Clock, Trash2 } from "lucide-react";

import { apiCall, apiGet, getAuthToken, HELD_DIALOG_MS } from "@/lib/invoices/shared";
import { getSupabaseClient } from "@/lib/supabase/client";
import { selectAll } from "@/lib/supabase/selectAll";
import { paiseFromRupeeInput, bpsFromPercentInput, parseQuantity } from "@/lib/money/rupeeInput";
import { purchaseServiceToLine } from "@/lib/catalogue/service";
import { templateBasePaise } from "@/lib/recurring/templateBase";
import { formatPaise } from "@/lib/services/formatting";
import { TableSkeleton } from "@/components/ui/skeleton";
import { VendorLookup } from "@/components/lookups/VendorLookup";
import { EntityLookup } from "@/components/lookups/EntityLookup";
import { AccountLookup, type AccountLike } from "@/components/lookups/AccountLookup";
import { readBillAccounts } from "@/lib/purchases/editorContext";

import { Callout } from "@/components/ui/callout";
import { Button } from "@/components/ui/button";
import { Modal } from "@/components/ui/modal";
import { Drawer } from "@/components/ui/drawer";
import { EmptyState } from "@/components/ui/states";
import { EmptyStateAction, EmptyStateActions } from "@/components/ui/empty-state-action";
import { formatDate, todayIstISO } from "@/lib/dates/format";
import { DateInput } from "@/components/ui/date-input";
import { Input, Select } from "@/components/ui/field";
import { useDateProblems, useTakenBackWhenFixed } from "@/lib/dates/useDateProblems";
import { UNTAXED_KINDS } from "@/lib/purchases/untaxedKinds";
import { statusWords } from "@/lib/text/statusWords";
import { mainAction } from "@/lib/keys/onScreen";
import { ListSearch, NoMatchRow, SortTh } from "@/components/ui/list-tools";
import { useList } from "@/lib/table/useList";
import type { Body } from "@/lib/api/contract";

/** Said by Save over a window that ends before it starts, and taken back once it does not. */
const END_BEFORE_START = "The end date cannot be before the start date.";

const FREQUENCIES = ["weekly", "monthly", "quarterly", "half_yearly", "yearly"] as const;
type Frequency = (typeof FREQUENCIES)[number];

const FREQUENCY_LABEL: Record<Frequency, string> = {
  weekly: "Weekly", monthly: "Monthly", quarterly: "Quarterly",
  half_yearly: "Half-yearly", yearly: "Yearly",
};

const STATUS_CHIP: Record<string, string> = {
  active: "bg-state-ready-surface text-state-ready",
  paused: "bg-state-attention-surface text-state-attention",
  archived: "bg-ps-muted text-ps-label",
};

export interface RecurringBillLine {
  id?: string;
  service_catalogue_id: string;
  description: string;
  hsn_sac: string | null;
  unit: string | null;
  quantity: number;
  rate_paise: number;
  gst_rate_bps: number;
  is_service: boolean;
  itc_eligible: boolean;
  blocked_credit_reason: string | null;
  untaxed_kind?: string | null;
  tds_applicable: boolean;
  expense_account_id: string | null;
  cost_centre_id?: string | null;
}

export interface RecurringBillTemplate {
  id: string;
  client_id: string;
  vendor_id: string;
  title: string;
  description: string | null;
  frequency: Frequency;
  start_date: string;
  end_date: string | null;
  next_run_date: string | null;
  notes: string | null;
  is_inter_state: boolean;
  is_reverse_charge: boolean;
  status: string;
  lines: RecurringBillLine[];
}

interface Vendor { id: string; name: string }
// Widened from { id, name, kind } (sweep-client-purchases-07): the picker
// used to fetch only enough to render the dropdown, so a pick set nothing
// but `service_catalogue_id` and every other line field silently stayed
// blank — unlike PurchaseBillEditor's picker, which loads the whole item and
// prefills from it via the shared `purchaseServiceToLine`. These five extra
// columns are exactly what that function reads.
interface CatalogueItem {
  id: string;
  name: string;
  kind?: string | null;
  description?: string | null;
  hsn_sac?: string | null;
  gst_rate_bps?: number | null;
  purchase_price_paise?: number | null;
  unit?: string | null;
}

/** Taxable value of a template, before tax — what the bill engine will charge on. */
function templateBase(lines: RecurringBillLine[]): number {
  // Each line valued the way the bill will be (`taxablePaise`: exact decimal multiplication, then truncation).
  return templateBasePaise(lines);
}

function fmt(paise: number): string {
  return paise === 0 ? "—" : formatPaise(paise);
}

// ── The tab ──────────────────────────────────────────────────────────────────

export function RecurringBills({ clientId }: { clientId: string }) {
  const [templates, setTemplates] = useState<RecurringBillTemplate[]>([]);
  const [vendors, setVendors] = useState<Vendor[]>([]);
  const [catalogue, setCatalogue] = useState<CatalogueItem[]>([]);
  const [accounts, setAccounts] = useState<AccountLike[]>([]);
  const [loading, setLoading] = useState(true);
  const [loadFailed, setLoadFailed] = useState(false);
  const [msg, setMsg] = useState<{ type: "ok" | "err"; text: string } | null>(null);
  const [editor, setEditor] = useState<RecurringBillTemplate | "new" | null>(null);
  const [historyFor, setHistoryFor] = useState<RecurringBillTemplate | null>(null);
  const [busy, setBusy] = useState<string | null>(null);

  const say = (type: "ok" | "err", text: string) => {
    setMsg({ type, text });
    setTimeout(() => setMsg(null), 6000);
  };

  const load = useCallback(async () => {
    setLoading(true);
    setLoadFailed(false);
    try {
      const token = await getAuthToken();
      const supabase = getSupabaseClient();
      const [tplRes, vendRes, catRes, accRes] = await Promise.all([
        apiGet(`/api/recurring-purchase-bills?client_id=${encodeURIComponent(clientId)}`, token),
        selectAll(() => supabase.from("vendors").select("id, name")
          .eq("client_id", clientId).eq("is_active", true).order("name").order("id")),
        selectAll(() => supabase.from("service_catalogue")
          .select("id, name, kind, description, hsn_sac, gst_rate_bps, purchase_price_paise, unit")
          .eq("client_id", clientId).order("name").order("id")),
        readBillAccounts(clientId),
      ]);
      if (!tplRes.success) throw new Error(tplRes.error ?? "Could not load templates");
      setTemplates((tplRes.data as RecurringBillTemplate[]) ?? []);
      setVendors((vendRes.data as Vendor[]) ?? []);
      setCatalogue((catRes.data as CatalogueItem[]) ?? []);
      setAccounts((accRes.data as AccountLike[]) ?? []);
    } catch {
      // A failed fetch must read as retryable, not as "no templates" — the
      // same rule the bills and payments tabs carry (audit M17).
      setTemplates([]);
      setLoadFailed(true);
    } finally {
      setLoading(false);
    }
  }, [clientId]);

  useEffect(() => { load(); }, [load]);

  const vendorName = (id: string) => vendors.find((v) => v.id === id)?.name ?? "—";

  async function runNow(t: RecurringBillTemplate) {
    setBusy(t.id);
    try {
      const token = await getAuthToken();
      const res = await apiCall(`/api/recurring-purchase-bills/${t.id}/run`, "POST", undefined, token, { timeoutMs: HELD_DIALOG_MS });
      if (!res.success) throw new Error(res.error ?? "Run failed");
      const d = res.data as { generated_count: number; skipped_count: number; failed_count: number };
      const parts = [`${d.generated_count} draft${d.generated_count === 1 ? "" : "s"} generated`];
      if (d.skipped_count) parts.push(`${d.skipped_count} already existed`);
      if (d.failed_count) parts.push(`${d.failed_count} failed — see History`);
      say(d.failed_count ? "err" : "ok", parts.join(", ")
        + ". Enter the supplier's own bill number on each draft before receiving it.");
      load();
    } catch (e) {
      say("err", e instanceof Error ? e.message : "Run failed");
    } finally {
      setBusy(null);
    }
  }

  /** Catch every template up at once — the same job the daily sweep runs, and
   *  what a CA opening this tab after a fortnight away actually wants. Scoped
   *  to this client; the server confines it further to the caller's own book. */
  async function runAllDue() {
    setBusy("all");
    try {
      const token = await getAuthToken();
      const res = await apiCall(
        `/api/recurring-purchase-bills/run?client_id=${encodeURIComponent(clientId)}`,
        "POST", undefined, token);
      if (!res.success) throw new Error(res.error ?? "Run failed");
      const d = res.data as { generated_count: number; skipped_count: number; failed_count: number };
      const parts = [`${d.generated_count} draft${d.generated_count === 1 ? "" : "s"} generated`];
      if (d.skipped_count) parts.push(`${d.skipped_count} already existed`);
      if (d.failed_count) parts.push(`${d.failed_count} failed — see History`);
      say(d.failed_count ? "err" : "ok", parts.join(", "));
      load();
    } catch (e) {
      say("err", e instanceof Error ? e.message : "Run failed");
    } finally {
      setBusy(null);
    }
  }

  async function changeStatus(t: RecurringBillTemplate, action: "pause" | "resume" | "archive") {
    setBusy(t.id);
    try {
      const token = await getAuthToken();
      // Each URL spelled out rather than built from `action`. It is one line
      // longer and it makes the three endpoints GREPPABLE — which is what
      // tests/test_every_mounted_endpoint_has_a_way_in.py can see, and its own
      // docstring names a verb held in a variable as the blind spot it cannot
      // cover. An endpoint that looks unreachable to that scan is one nobody
      // can prove a screen calls.
      const url =
        action === "pause" ? `/api/recurring-purchase-bills/${t.id}/pause`
        : action === "resume" ? `/api/recurring-purchase-bills/${t.id}/resume`
        : `/api/recurring-purchase-bills/${t.id}/archive`;
      const res = await apiCall(url, "POST", undefined, token, { timeoutMs: HELD_DIALOG_MS });
      if (!res.success) throw new Error(res.error ?? "Update failed");
      say("ok", `Template ${action === "resume" ? "resumed" : `${action}d`}`);
      load();
    } catch (e) {
      say("err", e instanceof Error ? e.message : "Update failed");
    } finally {
      setBusy(null);
    }
  }

  const list = useList(templates, {
    template: (t) => `${t.title} ${t.description ?? ""}`,
    vendor: (t) => vendorName(t.vendor_id),
    every: (t) => FREQUENCY_LABEL[t.frequency] ?? t.frequency,
    next: (t) => (t.status === "active" ? t.next_run_date : null),
    taxable: (t) => templateBase(t.lines ?? []),
    status: (t) => statusWords(t.status),
  });
  return (
    <div className="space-y-4">
      {msg && (
        <div className={`rounded-lg px-3 py-2 text-xs ${msg.type === "ok"
          ? "bg-state-ready-surface text-state-ready border border-state-ready-border"
          : "bg-state-problem-surface text-state-problem border border-state-problem-border"}`}>
          {msg.text}
        </div>
      )}

      {editor && (
        <RecurringBillEditor
          clientId={clientId}
          vendors={vendors}
          catalogue={catalogue}
          accounts={accounts}
          existing={editor === "new" ? null : editor}
          onClose={() => setEditor(null)}
          onSaved={(text) => { setEditor(null); say("ok", text); load(); }}
        />
      )}
      {historyFor && (
        <RecurringBillHistory
          template={historyFor}
          vendorName={vendorName(historyFor.vendor_id)}
          onClose={() => setHistoryFor(null)}
        />
      )}

      <div className="flex items-start justify-between gap-3">
        <div>
          <p className="text-xs font-semibold text-ps-body">
            {templates.length} template{templates.length !== 1 ? "s" : ""}
          </p>
          <p className="text-2xs text-ps-hint mt-0.5">
            Rent, retainers, utilities. Each generates a <strong>draft</strong> bill for
            review — never received, never posted. The supplier&apos;s own bill number is
            left blank for you to enter.
          </p>
        </div>
        <div className="flex gap-2 shrink-0">
          <button onClick={load} aria-label="Reload templates"
            className="p-1.5 rounded border border-ps-border hover:bg-ps-bg text-ps-label">
            <RefreshCw size={13} className={loading ? "animate-spin" : ""} />
          </button>
          {templates.some((t) => t.status === "active") && (
            <Button variant="plain" size="none" onClick={runAllDue} disabled={busy === "all"}
              className="text-xs px-3 py-1.5 border border-ps-border rounded-lg hover:bg-ps-bg disabled:opacity-40">
              {busy === "all" ? "Generating…" : "Generate all due"}
            </Button>
          )}
          <button onClick={() => setEditor("new")}
            className="flex items-center gap-1.5 text-xs bg-gold text-brand-dark px-3 py-1.5 rounded-lg hover:bg-gold-hover">
            <Plus size={12} /> New Template
          </button>
        </div>
      </div>

      {loading ? (
        <TableSkeleton cols={7} rows={3} />
      ) : loadFailed ? (
        <div className="bg-white rounded-xl border border-state-problem-border text-center py-12">
          <p className="text-sm text-state-problem">Could not load recurring templates.</p>
          <button onClick={load} className="mt-2 text-xs px-3 py-1.5 border border-ps-border rounded-lg hover:bg-ps-bg">
            Try again
          </button>
        </div>
      ) : templates.length === 0 ? (
        <div className="bg-white rounded-xl border border-ps-border shadow-sm">
          <EmptyState
            icon={<Clock size={32} />}
            title="No recurring bills yet"
            description="Set one up for the rent or a monthly retainer and the draft appears on schedule. Each one arrives as a draft; nothing is received without you."
            action={
              <EmptyStateActions>
                <EmptyStateAction requires={["accounting", "write"]} icon={<Plus size={14} />} label="New Template"
                  onClick={() => setEditor("new")} />
              </EmptyStateActions>
            }
          />
        </div>
      ) : (
        <div className="bg-white rounded-xl border border-ps-border overflow-hidden shadow-sm">
          <ListSearch list={list} label="Search the recurring bills" of={clientId} />
          <div className="overflow-x-auto">
            <table className="w-full text-xs">
              <thead className="bg-ps-bg text-3xs uppercase tracking-wide text-ps-label">
                <tr>
                  <SortTh list={list} by="template" className="text-left font-medium px-3 py-2">Template</SortTh>
                  <SortTh list={list} by="vendor" className="text-left font-medium px-3 py-2">Vendor</SortTh>
                  <SortTh list={list} by="every" className="text-left font-medium px-3 py-2">Every</SortTh>
                  <SortTh list={list} by="next" className="text-left font-medium px-3 py-2">Next</SortTh>
                  <SortTh list={list} by="taxable" className="text-right font-medium px-3 py-2">Taxable</SortTh>
                  <SortTh list={list} by="status" className="text-left font-medium px-3 py-2">Status</SortTh>
                  <th className="text-right font-medium px-3 py-2">Actions</th>
                </tr>
              </thead>
              <tbody>
                {list.rows.map((t) => (
                  <tr key={t.id} className="border-t border-ps-border">
                    <td className="px-3 py-2">
                      <p className="font-medium text-ps-ink">{t.title}</p>
                      {t.description && <p className="text-3xs text-ps-hint">{t.description}</p>}
                    </td>
                    <td className="px-3 py-2 text-ps-label">{vendorName(t.vendor_id)}</td>
                    <td className="px-3 py-2 text-ps-label">{FREQUENCY_LABEL[t.frequency] ?? t.frequency}</td>
                    <td className="px-3 py-2 text-ps-label tabular-nums">
                      {t.status === "active" ? formatDate(t.next_run_date) : "—"}
                    </td>
                    <td className="px-3 py-2 text-right tabular-nums text-ps-ink">
                      {fmt(templateBase(t.lines ?? []))}
                    </td>
                    <td className="px-3 py-2">
                      <span className={`px-2 py-0.5 rounded-full text-3xs font-medium ${STATUS_CHIP[t.status] ?? ""}`}>
                        {statusWords(t.status)}
                      </span>
                    </td>
                    <td className="px-3 py-2">
                      <div className="flex justify-end gap-1.5 flex-wrap">
                        {t.status === "active" && (
                          <Button variant="plain" size="none" onClick={() => runNow(t)} disabled={busy === t.id}
                            className="text-2xs px-2 py-1 border border-ps-border rounded-md hover:bg-ps-bg disabled:opacity-40">
                            Generate now
                          </Button>
                        )}
                        <button onClick={() => setHistoryFor(t)}
                          className="text-2xs px-2 py-1 border border-ps-border rounded-md hover:bg-ps-bg">
                          History
                        </button>
                        {t.status !== "archived" && (
                          <button onClick={() => setEditor(t)}
                            className="text-2xs px-2 py-1 border border-ps-border rounded-md hover:bg-ps-bg">
                            Edit
                          </button>
                        )}
                        {t.status === "active" && (
                          <Button variant="plain" size="none" onClick={() => changeStatus(t, "pause")} disabled={busy === t.id}
                            className="text-2xs px-2 py-1 border border-ps-border rounded-md hover:bg-ps-bg disabled:opacity-40">
                            Pause
                          </Button>
                        )}
                        {t.status === "paused" && (
                          <Button variant="plain" size="none" onClick={() => changeStatus(t, "resume")} disabled={busy === t.id}
                            className="text-2xs px-2 py-1 border border-ps-border rounded-md hover:bg-ps-bg disabled:opacity-40">
                            Resume
                          </Button>
                        )}
                        {t.status !== "archived" && (
                          <Button variant="plain" size="none" onClick={() => changeStatus(t, "archive")} disabled={busy === t.id}
                            className="text-2xs px-2 py-1 border border-state-problem-border text-state-problem rounded-md hover:bg-state-problem-hover disabled:opacity-40">
                            Archive
                          </Button>
                        )}
                      </div>
                    </td>
                  </tr>
                ))}

                <NoMatchRow list={list} span={7} />
              </tbody>
            </table>
          </div>
        </div>
      )}
    </div>
  );
}

// ── Editor ───────────────────────────────────────────────────────────────────

interface DraftLine {
  service_catalogue_id: string;
  description: string;
  hsn_sac: string;
  unit: string;
  quantity: string;
  rate: string;              // rupees, as typed
  gst_rate: string;          // percent, as typed
  is_service: boolean;
  itc_eligible: boolean;
  blocked_credit_reason: string;
  untaxed_kind: string;
  tds_applicable: boolean;
  /** The ledger the bill's line is posted to, and the cost centre it belongs to. Empty is "not said": Purchases, and none. */
  expense_account_id: string;
  costCentreId?: string;
}

function blankLine(): DraftLine {
  return {
    service_catalogue_id: "", description: "", hsn_sac: "", unit: "",
    quantity: "1", rate: "", gst_rate: "18", is_service: false,
    itc_eligible: true, blocked_credit_reason: "", untaxed_kind: "", tds_applicable: false, expense_account_id: "",
  };
}

/** Catalogue pick → template-line prefill (sweep-client-purchases-07), via
 *  the shared `purchaseServiceToLine` so this form can't drift from
 *  PurchaseBillEditor's picker about what one catalogue item means. `gst_rate`
 *  is re-stringified because DraftLine keeps every numeric field as typed
 *  text, same as every other field on this line. */
function catalogueItemToDraftPatch(item: CatalogueItem): Partial<DraftLine> {
  const prefill = purchaseServiceToLine(item);
  return {
    description: prefill.description,
    hsn_sac: prefill.hsn_sac,
    rate: prefill.rate,
    gst_rate: String(prefill.gst_rate),
    unit: prefill.unit,
  };
}

function paiseToRupeeText(paise: number): string {
  // Integer division and remainder, never a float divide — see
  // lib/money/rupeeInput for why a rupee amount is never round-tripped
  // through a float.
  const n = Math.abs(Math.trunc(paise));
  return `${paise < 0 ? "-" : ""}${Math.trunc(n / 100)}.${String(n % 100).padStart(2, "0")}`;
}

function RecurringBillEditor({
  clientId, vendors, catalogue, accounts, existing, onClose, onSaved,
}: {
  clientId: string;
  vendors: Vendor[];
  catalogue: CatalogueItem[];
  accounts: AccountLike[];
  existing: RecurringBillTemplate | null;
  onClose: () => void;
  onSaved: (msg: string) => void;
}) {
  const [vendorId, setVendorId] = useState(existing?.vendor_id ?? "");
  // The suppliers this client billed against most recently go to the top of the picker (POST-A-155); nothing is pre-selected.
  const recentVendorIds = useRecentPartyIds(api.vendors.recent, clientId, !existing);
  const recentVendors = useMemo(() => recentFirst(recentVendorIds, vendors), [recentVendorIds, vendors]);
  const [title, setTitle] = useState(existing?.title ?? "");
  const [description, setDescription] = useState(existing?.description ?? "");
  const [frequency, setFrequency] = useState<Frequency>(existing?.frequency ?? "monthly");
  const [startDate, setStartDate] = useState(existing?.start_date ?? todayIstISO());
  const [endDate, setEndDate] = useState(existing?.end_date ?? "");
  // The stop date is OPTIONAL: text that is not a date reads as blank, and a bill template meant to stop would keep raising bills with
  // nothing said (frontend_ux-19).
  const dates = useDateProblems();
  const [notes, setNotes] = useState(existing?.notes ?? "");
  const [interState, setInterState] = useState(Boolean(existing?.is_inter_state));
  const [reverseCharge, setReverseCharge] = useState(Boolean(existing?.is_reverse_charge));
  const [lines, setLines] = useState<DraftLine[]>(
    existing?.lines?.length
      ? existing.lines.map((l) => ({
          service_catalogue_id: l.service_catalogue_id ?? "",
          description: l.description ?? "",
          hsn_sac: l.hsn_sac ?? "",
          unit: l.unit ?? "",
          quantity: String(l.quantity ?? 1),
          rate: paiseToRupeeText(l.rate_paise ?? 0),
          gst_rate: String((l.gst_rate_bps ?? 1800) / 100),
          is_service: Boolean(l.is_service),
          itc_eligible: l.itc_eligible !== false,
          blocked_credit_reason: l.blocked_credit_reason ?? "",
          untaxed_kind: l.untaxed_kind ?? "",
          tds_applicable: Boolean(l.tds_applicable),
          expense_account_id: l.expense_account_id ?? "",
          costCentreId: l.cost_centre_id ?? undefined,
        }))
      : [blankLine()]
  );
  const costCentres = useCostCentres(clientId);
  const [saving, setSaving] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  useTakenBackWhenFixed(setErr, END_BEFORE_START, !!endDate && endDate < startDate);

  function setLine(i: number, patch: Partial<DraftLine>) {
    setLines((ls) => ls.map((l, j) => (j === i ? { ...l, ...patch } : l)));
  }

  async function save() {
    setErr(null);
    if (dates.first) { dates.refuseWith(setErr); return; }
    // "First bill on *" is marked required and a cleared box reports no problem, so "" went to the server as the template's start date and
    // came back as a 500 (the date parser cannot read it).
    if (!startDate) { setErr("First bill on: enter the date of the first bill."); return; }
    if (!vendorId) { setErr("Choose the vendor this bill comes from."); return; }
    if (!title.trim()) { setErr("Give the template a name — you will pick it out of a list."); return; }
    if (endDate && endDate < startDate) { setErr(END_BEFORE_START); return; }

    const payloadLines = [];
    // Indexed loop rather than `.entries()`: the tsconfig target predates
    // downlevelIteration and an iterator over a tuple will not compile.
    for (let i = 0; i < lines.length; i++) {
      const l = lines[i];
      if (!l.service_catalogue_id) {
        setErr(`Line ${i + 1}: choose the product or service. A bill the engine `
          + `would refuse cannot be generated unattended.`);
        return;
      }
      const ratePaise = paiseFromRupeeInput(l.rate || "0");
      if (ratePaise === null) {
        setErr(`Line ${i + 1}: the rate must be a number of rupees, e.g. 50000 or 50000.50 (commas only where an amount is usually grouped, as in 1,25,000).`);
        return;
      }
      const gstBps = bpsFromPercentInput(l.gst_rate || "0");
      if (gstBps === null) {
        setErr(`Line ${i + 1}: the GST rate must be a percentage, e.g. 18 or 12.5.`);
        return;
      }
      const qty = parseQuantity(l.quantity) ?? Number.NaN;
      if (!Number.isFinite(qty) || qty <= 0) {
        setErr(`Line ${i + 1}: quantity must be a positive number.`);
        return;
      }
      payloadLines.push({
        service_catalogue_id: l.service_catalogue_id,
        description: l.description || "",
        hsn_sac: l.hsn_sac || undefined,
        unit: l.unit || undefined,
        quantity: qty,
        rate_paise: ratePaise,
        gst_rate_percent: gstBps / 100,
        is_service: l.is_service,
        itc_eligible: l.itc_eligible,
        blocked_credit_reason: l.itc_eligible ? undefined : (l.blocked_credit_reason || undefined),
        untaxed_kind: gstBps === 0 && !reverseCharge ? (l.untaxed_kind || undefined) : undefined,
        tds_applicable: l.tds_applicable,
        expense_account_id: l.expense_account_id || undefined,
        cost_centre_id: l.costCentreId || undefined,
      });
    }

    setSaving(true);
    try {
      const token = await getAuthToken();
      const body = {
        vendor_id: vendorId,
        title: title.trim(),
        description: description || undefined,
        frequency,
        start_date: startDate,
        // null and not undefined: an edit that cleared the box must say so, or the stored stop date stays (JSON drops undefined).
        end_date: endDate || null,
        notes: notes || undefined,
        is_inter_state: interState,
        is_reverse_charge: reverseCharge,
        lines: payloadLines,
      };
      const res = existing
        ? await apiCall(`/api/recurring-purchase-bills/${existing.id}`, "PUT", body satisfies Body<"PUT /api/recurring-purchase-bills/{template_id}">, token, { timeoutMs: HELD_DIALOG_MS })
        : await apiCall(`/api/recurring-purchase-bills`, "POST", { ...body, client_id: clientId } satisfies Body<"POST /api/recurring-purchase-bills">, token, { timeoutMs: HELD_DIALOG_MS });
      if (!res.success) throw new Error(res.error ?? "Save failed");
      onSaved(existing ? "Template updated" : "Template created");
    } catch (e) {
      setErr(e instanceof Error ? e.message : "Save failed");
    } finally {
      setSaving(false);
    }
  }

  return (
    // POST-A-130: the shared dialog (named, Escape, Tab kept inside, focus given back), with its buttons kept in view. It stays open while saving.
    <Modal title={existing ? "Edit recurring bill" : "New recurring bill"} maxWidthClass="max-w-4xl" onClose={() => { if (!saving) onClose(); }}
      footer={<>
        <button disabled={saving} onClick={onClose} className="text-xs px-4 py-2 border border-ps-border rounded-lg hover:bg-ps-bg">
          Cancel
        </button>
        <Button variant="plain" size="none" {...mainAction()} onClick={save} disabled={saving}
          className="text-xs px-4 py-2 bg-gold text-brand-dark rounded-lg hover:bg-gold-hover disabled:opacity-40">
          {saving ? "Saving…" : existing ? "Save changes" : "Create template"}
        </Button>
      </>}>
        <div className="space-y-4">
          {err && <Callout tone="problem">{err}</Callout>}

          <div className="grid grid-cols-2 lg:grid-cols-3 gap-3 max-sm:grid-cols-1">
            <div className="col-span-2 max-sm:col-span-1 lg:col-span-1">
              <label className="block text-xs font-medium text-ps-label mb-1">Vendor *</label>
              <VendorLookup vendors={vendors} recent={recentVendors} value={vendorId} onChange={setVendorId} ariaLabel="Vendor" />
            </div>
            <div className="col-span-2 max-sm:col-span-1 lg:col-span-2">
              <label className="block text-xs font-medium text-ps-label mb-1">Name *</label>
              <Input aria-label="Name" value={title} onChange={(e) => setTitle(e.target.value)}
                placeholder="Office rent — Andheri"
                className="py-1.5" />
            </div>
            <div>
              <label className="block text-xs font-medium text-ps-label mb-1">Every *</label>
              <Select aria-label="Every" value={frequency} onChange={(e) => setFrequency(e.target.value as Frequency)}
                className="py-1.5">
                {FREQUENCIES.map((f) => <option key={f} value={f}>{FREQUENCY_LABEL[f]}</option>)}
              </Select>
            </div>
            <div>
              <label htmlFor="rec-bill-start" className="block text-xs font-medium text-ps-label mb-1">First bill on *</label>
              <DateInput id="rec-bill-start" value={startDate} onChange={setStartDate}
                onStateChange={dates.watch("start", "First bill on")}
                className="py-1.5" />
            </div>
            <div>
              <label htmlFor="rec-bill-end" className="block text-xs font-medium text-ps-label mb-1">Stop after (optional)</label>
              <DateInput id="rec-bill-end" anchor={startDate || null} notBefore={startDate || null} value={endDate} onChange={setEndDate}
                onStateChange={dates.watch("end", "Stop after")}
                className="py-1.5" />
            </div>
            <div className="col-span-2 max-sm:col-span-1 lg:col-span-3 flex flex-wrap gap-4 pt-1">
              <label className="flex items-center gap-2 text-xs text-ps-label">
                <input type="checkbox" checked={interState} onChange={(e) => setInterState(e.target.checked)} />
                Inter-state supply (IGST)
              </label>
              <label className="flex items-center gap-2 text-xs text-ps-label">
                <input type="checkbox" checked={reverseCharge} onChange={(e) => setReverseCharge(e.target.checked)} />
                Reverse charge — CGST §9(3)/(4)
              </label>
            </div>
          </div>

          <div className="border border-ps-border rounded-lg">
            <div className="flex items-center justify-between px-3 py-2 border-b border-ps-border bg-ps-bg rounded-t-lg">
              <p className="text-xs font-semibold text-ps-body">Lines</p>
              <button type="button" onClick={() => setLines((ls) => [...ls, blankLine()])}
                className="text-2xs px-2.5 py-1 border border-ps-border bg-white rounded-md hover:bg-ps-muted">
                <Plus size={11} className="inline mr-1" />Add line
              </button>
            </div>
            <div className="divide-y divide-ps-border">
              {costCentres.list.length > 0 && (
                <div className="px-3 pt-2"><DocumentCostCentre centres={costCentres} lines={lines} posted={false} onChange={(id) => setLines((ls) => withCentreOnEvery(ls, id))} /></div>
              )}
              {lines.map((l, i) => (
                <div key={i} className="p-3 space-y-2">
                  <div className="grid grid-cols-2 lg:grid-cols-6 gap-2 max-sm:grid-cols-1">
                    <div className="col-span-2 max-sm:col-span-1">
                      <label className="block text-3xs text-ps-hint mb-1">Product / Service *</label>
                      <EntityLookup
                        items={catalogue}
                        value={l.service_catalogue_id}
                        onChange={(id) => setLine(i, { service_catalogue_id: id })}
                        onSelect={(item) => { if (item) setLine(i, catalogueItemToDraftPatch(item)); }}
                        getId={(c) => c.id}
                        getLabel={(c) => c.name}
                        getSearchFields={(c) => [c.name]}
                        placeholder="— Choose —"
                        ariaLabel={`Product or service for line ${i + 1}`}
                      />
                    </div>
                    <div className="col-span-2 max-sm:col-span-1">
                      <label className="block text-3xs text-ps-hint mb-1">Description</label>
                      <Input aria-label="Description" value={l.description} onChange={(e) => setLine(i, { description: e.target.value })}
                        size="sm" className="px-2 py-1" />
                    </div>
                    <div>
                      <label className="block text-3xs text-ps-hint mb-1">Qty</label>
                      <Input aria-label="Qty" value={l.quantity} onChange={(e) => setLine(i, { quantity: e.target.value })}
                        inputMode="decimal"
                        size="sm" className="text-right font-mono px-2 py-1" />
                    </div>
                    <div>
                      <label className="block text-3xs text-ps-hint mb-1">Rate (₹)</label>
                      <Input aria-label="Rate (₹)" value={l.rate} onChange={(e) => setLine(i, { rate: e.target.value })}
                        inputMode="decimal" placeholder="0.00"
                        size="sm" className="text-right font-mono px-2 py-1" />
                    </div>
                    <div>
                      <label className="block text-3xs text-ps-hint mb-1">GST %</label>
                      <Input aria-label="GST %" value={l.gst_rate} onChange={(e) => setLine(i, { gst_rate: e.target.value })}
                        inputMode="decimal"
                        size="sm" className="text-right font-mono px-2 py-1" />
                    </div>
                    <div>
                      <label className="block text-3xs text-ps-hint mb-1">HSN / SAC</label>
                      <Input aria-label="HSN / SAC" value={l.hsn_sac} onChange={(e) => setLine(i, { hsn_sac: e.target.value })}
                        size="sm" className="px-2 py-1" />
                    </div>
                    <div>
                      <label className="block text-3xs text-ps-hint mb-1">Unit</label>
                      <Input aria-label="Unit" value={l.unit} onChange={(e) => setLine(i, { unit: e.target.value })}
                        placeholder="NOS"
                        size="sm" className="px-2 py-1" />
                    </div>
                    <div className="col-span-2 max-sm:col-span-1">
                      <label className="block text-3xs text-ps-hint mb-1">Expense account</label>
                      <AccountLookup accounts={accounts} value={l.expense_account_id} onChange={(id) => setLine(i, { expense_account_id: id })}
                        size="sm" placeholder="— Purchases —" ariaLabel={`Expense account for line ${i + 1}`} />
                      <LineCostCentre centres={costCentres} value={l.costCentreId ?? ""} disabled={false} ariaLabel={`Line ${i + 1} cost centre`}
                        onChange={(id) => setLine(i, { costCentreId: id || undefined })} />
                    </div>
                  </div>
                  <div className="flex flex-wrap items-center gap-4">
                    <label className="flex items-center gap-2 text-2xs text-ps-label">
                      <input type="checkbox" checked={l.is_service}
                        onChange={(e) => setLine(i, { is_service: e.target.checked })} />
                      Service
                    </label>
                    <label className="flex items-center gap-2 text-2xs text-ps-label">
                      <input type="checkbox" checked={l.tds_applicable}
                        onChange={(e) => setLine(i, { tds_applicable: e.target.checked })} />
                      TDS applies
                    </label>
                    <label className="flex items-center gap-2 text-2xs text-ps-label">
                      <input type="checkbox" checked={!l.itc_eligible}
                        onChange={(e) => setLine(i, { itc_eligible: !e.target.checked })} />
                      Credit blocked — CGST §17(5)
                    </label>
                    {!l.itc_eligible && (
                      <Input aria-label={`Which clause of §17(5) blocks the credit — line ${i + 1}`} value={l.blocked_credit_reason}
                        onChange={(e) => setLine(i, { blocked_credit_reason: e.target.value })}
                        placeholder="Which clause of §17(5)?"
                        size="sm" className="flex-1 min-w-[12rem] px-2 py-1 w-auto" />
                    )}
                    {bpsFromPercentInput(l.gst_rate) === 0 && !reverseCharge && (
                      <label className="flex items-center gap-2 text-2xs text-ps-label">
                        Why no GST?
                        <Select value={l.untaxed_kind} aria-label={`Why line ${i + 1} bears no GST`}
                          onChange={(e) => setLine(i, { untaxed_kind: e.target.value })}
                          size="sm" className="pl-2 py-1 w-auto">
                          <option value="">Not said</option>
                          {UNTAXED_KINDS.map((k) => <option key={k.code} value={k.code}>{k.label}</option>)}
                        </Select>
                      </label>
                    )}
                    {lines.length > 1 && (
                      <button type="button" aria-label={`Remove line ${i + 1}`}
                        onClick={() => setLines((ls) => ls.filter((_, j) => j !== i))}
                        className="ml-auto text-state-problem">
                        <Trash2 size={13} />
                      </button>
                    )}
                  </div>
                </div>
              ))}
            </div>
          </div>

          <div>
            <label className="block text-xs font-medium text-ps-label mb-1">Description</label>
            <Input aria-label="Description" value={description} onChange={(e) => setDescription(e.target.value)}
              placeholder="What this template is for — shown in the list, not on the bill"
              className="py-1.5" />
          </div>

          <div>
            <label className="block text-xs font-medium text-ps-label mb-1">Notes on every generated bill</label>
            <Input aria-label="Notes on every generated bill" value={notes} onChange={(e) => setNotes(e.target.value)}
              placeholder="Left on each draft — e.g. the lease reference"
              className="py-1.5" />
          </div>

          <p className="text-2xs text-ps-hint">
            Generated bills are <strong>drafts</strong>. The supplier&apos;s own bill number is
            left blank — enter it before you receive the bill, because receiving is what posts
            the journal, withholds the TDS and claims the credit.
          </p>
        </div>
    </Modal>
  );
}

// ── History ──────────────────────────────────────────────────────────────────

interface RunRow {
  id: string;
  occurrence_date: string;
  status: string;
  detail: unknown;
  bill: { id?: string; bill_no?: string | null; our_reference?: string | null;
          status?: string | null; total_paise?: number | null } | null;
}

function RecurringBillHistory({
  template, vendorName, onClose,
}: { template: RecurringBillTemplate; vendorName: string; onClose: () => void }) {
  const [runs, setRuns] = useState<RunRow[]>([]);
  const [upcoming, setUpcoming] = useState<string[]>([]);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    let cancelled = false;
    (async () => {
      try {
        const token = await getAuthToken();
        const [h, p] = await Promise.all([
          apiGet(`/api/recurring-purchase-bills/${template.id}/history`, token),
          // FETCHED, never computed here: the browser must not hold a second
          // opinion about which dates the job will pick.
          apiGet(`/api/recurring-purchase-bills/${template.id}/preview?count=5`, token),
        ]);
        if (cancelled) return;
        setRuns((h.data as RunRow[]) ?? []);
        setUpcoming(((p.data as { occurrences?: string[] } | null)?.occurrences) ?? []);
      } finally {
        if (!cancelled) setLoading(false);
      }
    })();
    return () => { cancelled = true; };
  }, [template.id]);

  return (
    // POST-A-130: the shared side panel (named, Escape, Tab kept inside, focus given back).
    <Drawer open onClose={onClose} title={<span className="font-sans">{template.title}</span>} ariaLabel={`History of ${template.title}`} widthClass="sm:max-w-lg">
        <div className="p-5 space-y-5">
          <p className="text-2xs text-ps-hint">{vendorName}</p>
          <div>
            <p className="text-xs font-semibold text-ps-body mb-2">Next dates</p>
            {upcoming.length === 0 ? (
              <p className="text-2xs text-ps-hint">Nothing further scheduled.</p>
            ) : (
              <ul className="text-xs text-ps-label space-y-1">
                {upcoming.map((d) => <li key={d} className="tabular-nums">{d}</li>)}
              </ul>
            )}
          </div>

          <div>
            <p className="text-xs font-semibold text-ps-body mb-2">Generated so far</p>
            {loading ? (
              <TableSkeleton cols={3} rows={3} />
            ) : runs.length === 0 ? (
              <p className="text-2xs text-ps-hint">Nothing generated yet.</p>
            ) : (
              <div className="ps-table-scroll">
                <table className="w-full text-xs">
                  <thead className="text-3xs uppercase tracking-wide text-ps-label">
                    <tr className="bg-ps-bg">
                      <th className="text-left font-medium py-1">Occurrence</th>
                      <th className="text-left font-medium py-1">Bill</th>
                      <th className="text-right font-medium py-1">Total</th>
                    </tr>
                  </thead>
                  <tbody>
                    {runs.map((r) => (
                      <tr key={r.id} className="border-t border-ps-border">
                        <td className="py-1.5 tabular-nums text-ps-label">{formatDate(r.occurrence_date)}</td>
                        <td className="py-1.5 text-ps-ink">
                          {r.status === "failed" ? (
                            <span className="text-state-problem">
                              Failed{r.detail ? ` — ${String((r.detail as { error?: string })?.error ?? "")}` : ""}
                            </span>
                          ) : (
                            <>
                              {r.bill?.bill_no || r.bill?.our_reference || "—"}
                              <span className="ml-1 text-3xs text-ps-hint">{r.bill?.status ?? ""}</span>
                            </>
                          )}
                        </td>
                        <td className="py-1.5 text-right tabular-nums text-ps-label">
                          {r.bill?.total_paise ? fmt(Number(r.bill.total_paise)) : "—"}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </div>
        </div>
    </Drawer>
  );
}

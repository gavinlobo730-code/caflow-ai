"use client";

/**
 * IT Notices Tracker
 * IT Act Sections 143(1), 143(2), 148, 271, 276 — Income Tax Notices
 * # CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT
 * Never transmit notice responses to government portals without explicit CA confirmation.
 *
 * All amounts in integer paise arithmetic.
 */

import { usePermissions } from "@/lib/auth/AuthContext";
import { paiseFromRupeeInput } from "@/lib/money/rupeeInput";
import { useState, useEffect, useCallback, useRef, ChangeEvent } from "react";
import { ClientLookup } from "@/components/lookups/ClientLookup";
import { Combobox } from "@/components/ui/combobox";
import { Plus, Upload, Download, Trash2, FileText, AlertTriangle, CheckCircle, Clock, Loader2 } from "lucide-react";
import { Card, CardContent } from "@/components/ui/card";
import { Button } from "@/components/ui/button";
import { Modal } from "@/components/ui/modal";
import { DateInput } from "@/components/ui/date-input";
import { useDateProblems } from "@/lib/dates/useDateProblems";
import { TableSkeleton } from "@/components/ui/skeleton";
import { formatPaise } from "@/lib/services/formatting";
import { getSupabaseClient } from "@/lib/supabase/client";
import { api } from "@/lib/api";
import { UploadProgress } from "@/components/ui/upload-progress";
import type { UploadProgress as BytesSent } from "@/lib/api/uploadWithProgress";
import { failureSentence } from "@/lib/api/failureSentence";
import { deleteRowAndConfirm } from "@/lib/data/deleteRowAndConfirm";
import { getFirmId } from "@/lib/data/getFirmId";
import { getClients } from "@/lib/data/clients";
import type { Client } from "@/lib/types";

import { YearPicker } from "@/components/ui/year-picker";
import { Callout } from "@/components/ui/callout";
import { confirmDialog } from "@/components/ui/confirm-dialog";
import { toast } from "@/components/ui/use-toast";
import { PageHeader } from "@/components/ui/page-header";
import { formatDate, todayIstISO } from "@/lib/dates/format";
import { RETURN_YEAR_LABEL, returnYearTitle } from "@/lib/income-tax/assessmentYear";
import { selectAll } from "@/lib/supabase/selectAll";

// ─── Types ────────────────────────────────────────────────────────────────────

type NoticeStatus = "pending" | "responded" | "closed" | "appeal";

interface ITNotice {
  id: string;
  firm_id: string;
  client_id: string;
  notice_type: string;
  assessment_year: string;
  date_received: string;
  amount_demanded_paise: number;
  response_due_date: string | null;
  status: NoticeStatus;
  notice_storage_path: string | null;
  response_storage_path: string | null;
  notes: string | null;
  created_at: string;
}

const NOTICE_TYPES = ["143(1)", "143(2)", "144", "148", "148A", "156", "245", "271", "271A", "272A", "276"] as const;
const STATUS_OPTIONS: NoticeStatus[] = ["pending", "responded", "closed", "appeal"];
// FROM THE CLOCK, NOT A LITERAL — the same rule as the financial-year list,
// derived from it so the two cannot disagree about which year is current
// (IT Act §2(9): the AY is the FY plus one).
function statusBadge(status: NoticeStatus) {
  switch (status) {
    case "pending": return { cls: "text-state-problem bg-state-problem-surface", icon: AlertTriangle, label: "Pending" };
    case "responded": return { cls: "text-state-attention bg-state-attention-surface", icon: Clock, label: "Responded" };
    case "closed": return { cls: "text-state-ready bg-state-ready-surface", icon: CheckCircle, label: "Closed" };
    case "appeal": return { cls: "text-brand bg-brand-surface", icon: AlertTriangle, label: "In Appeal" };
  }
}

function isOverdue(notice: ITNotice) {
  return notice.status === "pending" && notice.response_due_date && notice.response_due_date < todayIstISO();
}

// ─── Add Notice Modal ─────────────────────────────────────────────────────────

interface AddFormState {
  clientId: string;
  noticeType: string;
  assessmentYear: string;
  dateReceived: string;
  responseDueDate: string;
  amountDemandedRs: string;
  status: NoticeStatus;
  notes: string;
}

// A FUNCTION, not a constant: the date received is today, and a module-level `todayIstISO()` is read once when the page's code loads, so a tab left
// open past midnight pre-filled yesterday as a valid date nobody typed.
function blankNotice(): AddFormState {
  return {
    clientId: "",
    noticeType: "143(1)",
    assessmentYear: "2025-26",
    dateReceived: todayIstISO(),
    responseDueDate: "",
    amountDemandedRs: "",
    status: "pending",
    notes: "",
  };
}

function AddModal({ clients, presetClientId, onClose, onAdded }: {
  clients: Client[];
  presetClientId: string;
  onClose: () => void;
  onAdded: () => void;
}) {
  // sweep-income-tax-hub-05: no more silently defaulting to clients[0] — a
  // notice saved against the first client in the list, never chosen by the
  // CA, is exactly the defect this closes. Only a validated ?client_id= from
  // the client workspace link (sweep-income-tax-hub-04) preselects.
  const [form, setForm] = useState<AddFormState>({ ...blankNotice(), clientId: presetClientId });
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  // The response due date is optional and the date received is required: text that is not a date read as blank, so the first saved a
  // notice with no deadline on it and the second said "required" about a box with a date typed in it (frontend_ux-19).
  const dates = useDateProblems();

  function upd(patch: Partial<AddFormState>) { setForm(f => ({ ...f, ...patch })); }
  const inputCls = "w-full border border-ps-border rounded-lg px-3 py-2 text-sm outline-none focus:border-brand";
  const lbl = "text-xs font-medium text-ps-body block mb-1";

  async function handleSave() {
    if (dates.first) { dates.refuseWith(setError); return; }
    if (!form.clientId || !form.dateReceived) { setError("Client and date received are required"); return; }
    // All money in integer paise — no floating point
    const amountPaise = form.amountDemandedRs
      ? paiseFromRupeeInput(form.amountDemandedRs) : 0;
    if (amountPaise === null) {
      setError("Amount demanded must be in rupees, e.g. 125000 (commas only where an amount is usually grouped, as in 1,25,000).");
      return;
    }
    setSaving(true);
    setError(null);
    try {
      const firmId = await getFirmId();
      const sb = getSupabaseClient();
      const { error: err } = await sb.from("it_notices").insert({
        firm_id: firmId,
        client_id: form.clientId,
        notice_type: form.noticeType,
        assessment_year: form.assessmentYear,
        date_received: form.dateReceived,
        amount_demanded_paise: amountPaise,
        response_due_date: form.responseDueDate || null,
        status: form.status,
        notes: form.notes || null,
      });
      if (err) throw new Error(err.message);
      onAdded();
      onClose();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Save failed");
    } finally {
      setSaving(false);
    }
  }

  return (
    // The shared dialog (POST-A-130). Its close (Escape, a click beside it, its ×) is held while the notice is being saved.
    <Modal title="Add IT Notice" maxWidthClass="max-w-md" onClose={() => { if (!saving) onClose(); }}
      footer={<>
        <button disabled={saving} onClick={onClose} className="px-4 py-2 text-sm text-ps-body bg-ps-muted rounded-lg hover:bg-ps-bg disabled:opacity-50">Cancel</button>
        <Button variant="plain" size="none" spinner={false} onClick={handleSave} disabled={saving} className="px-4 py-2 text-sm text-brand-dark bg-gold rounded-lg hover:bg-gold-hover disabled:opacity-60">
          {saving ? "Saving…" : "Add Notice"}
        </Button>
      </>}>
        <div className="space-y-3">
          {error && <Callout tone="problem">{error}</Callout>}
          <div>
            <label className={lbl}>Client *</label>
            <ClientLookup
              clients={clients}
              value={form.clientId}
              onChange={id => upd({ clientId: id })}
              placeholder="Select client…"
              ariaLabel="Client"
            />
          </div>
          <div className="grid grid-cols-2 gap-3 max-sm:grid-cols-1">
            <div>
              <label className={lbl}>Notice Type</label>
              <Combobox<string>
                options={[...NOTICE_TYPES]}
                value={form.noticeType || null}
                onChange={v => upd({ noticeType: (v as string | null) ?? "" })}
                getOptionId={t => t}
                getLabel={t => `Section ${t}`}
                getSearchFields={t => [t]}
                placeholder="Select notice type…"
                searchPlaceholder="Search section…"
                ariaLabel="Notice type"
              />
            </div>
            <div>
              <label className={lbl}>{RETURN_YEAR_LABEL}</label>
              <YearPicker kind="ay" value={form.assessmentYear} onChange={v => upd({ assessmentYear: v })} />
            </div>
          </div>
          <div className="grid grid-cols-2 gap-3 max-sm:grid-cols-1">
            <div>
              <label htmlFor="notice-date-received" className={lbl}>Date Received *</label>
              <DateInput id="notice-date-received" value={form.dateReceived} onChange={v => upd({ dateReceived: v })} onStateChange={dates.watch("received", "Date received")} className={inputCls} />
            </div>
            <div>
              <label htmlFor="notice-response-due" className={lbl}>Response Due Date</label>
              <DateInput id="notice-response-due" anchor={form.dateReceived || null} near={form.dateReceived || null} value={form.responseDueDate} onChange={v => upd({ responseDueDate: v })} onStateChange={dates.watch("due", "Response due date")} className={inputCls} />
            </div>
          </div>
          <div>
            <label className={lbl}>Amount Demanded (₹)</label>
            <input aria-label="Amount Demanded (₹)" type="number" min="0" step="0.01" value={form.amountDemandedRs} onChange={e => upd({ amountDemandedRs: e.target.value })} className={inputCls} placeholder="0.00" />
          </div>
          <div>
            <label className={lbl}>Status</label>
            <select aria-label="Status" value={form.status} onChange={e => upd({ status: e.target.value as NoticeStatus })} className={inputCls}>
              {STATUS_OPTIONS.map(s => <option key={s} value={s}>{s.charAt(0).toUpperCase() + s.slice(1)}</option>)}
            </select>
          </div>
          <div>
            <label className={lbl}>Notes</label>
            <textarea aria-label="Notes" rows={2} value={form.notes} onChange={e => upd({ notes: e.target.value })}
              className="w-full border border-ps-border rounded-lg px-3 py-2 text-sm outline-none focus:border-brand resize-none"
              placeholder="Additional details…" />
          </div>
        </div>
    </Modal>
  );
}

// ─── Upload Document Button ───────────────────────────────────────────────────

function UploadDocButton({ noticeId, field, label, currentPath, onUploaded, mayUpload }: {
  noticeId: string;
  field: "notice_storage_path" | "response_storage_path";
  label: string;
  currentPath: string | null;
  onUploaded: () => void;
  /** `POST /api/income-tax/notices/{id}/attachment` asks `income_tax` `compute`; whoever may read the notice may still download what is there. */
  mayUpload: boolean;
}) {
  const [uploading, setUploading] = useState(false);
  const [sent, setSent] = useState<BytesSent | null>(null);
  const [opening, setOpening] = useState(false);
  const fileRef = useRef<HTMLInputElement>(null);
  // Which slot of the notice this fills; the server names the column, so the browser never chooses one.
  const slot = field === "notice_storage_path" ? "notice" : "response";

  async function handleFile(e: ChangeEvent<HTMLInputElement>) {
    const file = e.target.files?.[0];
    if (!file) return;
    setUploading(true);
    try {
      // The server bounds the file, checks its bytes against its type, names and stores it under the firm, client and
      // notice, and writes the path onto the notice, or removes the file again (POST-A-010).
      await api.incomeTax.attachToNotice(noticeId, slot, file, setSent);
      onUploaded();
    } catch (e) {
      toast({ title: e instanceof Error ? e.message : "Upload failed", variant: "destructive" });
    } finally {
      setSent(null);
      setUploading(false);
      if (fileRef.current) fileRef.current.value = "";
    }
  }

  async function handleDownload() {
    if (!currentPath) return;
    setOpening(true);
    try {
      const res = await api.incomeTax.noticeAttachmentUrl(noticeId, slot);
      if (!res?.data?.download_url) throw new Error("The link to this document could not be made.");
      window.open(res.data.download_url, "_blank");
    } catch (e) {
      toast({ title: e instanceof Error ? e.message : "The link to this document could not be made.", variant: "destructive" });
    } finally {
      setOpening(false);
    }
  }

  return (
    <div className="flex items-center gap-1">
      {currentPath ? (
        <button onClick={handleDownload} disabled={opening} className="flex items-center gap-1 text-xs text-link hover:underline disabled:opacity-50">
          <Download size={11} /> {label}
        </button>
      ) : !mayUpload ? (
        <span className="text-xs text-ps-label">No {label.toLowerCase()}</span>
      ) : (
        <>
          <input aria-label="Notice file to upload" ref={fileRef} type="file" className="hidden" onChange={handleFile} accept=".pdf,.doc,.docx,.png,.jpg,.jpeg" />
          <button onClick={() => fileRef.current?.click()} disabled={uploading}
            className="flex items-center gap-1 text-xs text-ps-label hover:text-brand disabled:opacity-40">
            {uploading ? <Loader2 size={11} className="animate-spin" /> : <Upload size={11} />}
            {uploading ? "Uploading…" : label}
          </button>
          {sent && <UploadProgress progress={sent} what="the file" />}
        </>
      )}
    </div>
  );
}

// ─── Main Page ────────────────────────────────────────────────────────────────

/** The income tax notices tracker. The firm page passes no client and lists every client's; a client's Tax passes the client, and only that
 *  client's are read, counted and offered, with the page's own heading not drawn (the owner's rule of 11-12-2026, IST: a
 *  tool opens where the client is). */
export default function ItNoticesTracker({ clientId: fixedClientId }: { clientId?: string }) {
  // The table's own write policy: adding a notice and moving it on is for someone who may work on income tax, deleting one for its approver's tier (261).
  const { can } = usePermissions();
  const mayWork = can("income_tax", "compute");
  const mayDelete = can("income_tax", "approve");
  const [notices, setNotices] = useState<ITNotice[]>([]);
  const [clients, setClients] = useState<Client[]>([]);
  const [clientFilter, setClientFilter] = useState("all");
  const [statusFilter, setStatusFilter] = useState<NoticeStatus | "all">("all");
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [showAdd, setShowAdd] = useState(false);
  // sweep-income-tax-hub-04: preselect from ?client_id= when arriving from a
  // client's own workspace — filters the table to that client and is the
  // default for a new notice, instead of the CA re-picking the same client.
  const [queryClientId, setQueryClientId] = useState("");
  useEffect(() => {
    const cid = new URLSearchParams(window.location.search).get("client_id");
    if (cid) setQueryClientId(cid);
  }, []);
  const presetClientId = fixedClientId ?? (clients.some(c => c.id === queryClientId) ? queryClientId : "");

  const loadData = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const [cls, fid] = await Promise.all([getClients(), getFirmId()]);
      setClients(cls);
      const sb = getSupabaseClient();
      const { data, error: err } = await selectAll(() => sb
        .from("it_notices")
        .select("*")
        .eq("firm_id", fid)
        .order("date_received", { ascending: false })
        .order("id"));
      if (err) throw new Error(err.message);
      setNotices(((data ?? []) as ITNotice[]).filter(n => !fixedClientId || n.client_id === fixedClientId));
    } catch (e) {
      setError(e instanceof Error ? e.message : "Failed to load");
    } finally {
      setLoading(false);
    }
  }, [fixedClientId]);

  useEffect(() => { loadData(); }, [loadData]);

  useEffect(() => {
    if (presetClientId) setClientFilter(presetClientId);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [presetClientId]);

  async function updateStatus(id: string, status: NoticeStatus) {
    const sb = getSupabaseClient();
    // The answer used to be ignored (POST-A-414): a refusal, or a request that got no answer, looked like a change. `.select("id")` because
    // a policy that refuses an update finds nothing to change and raises no error, so "no error" is not "changed".
    const { data: reached, error: err } = await sb.from("it_notices").update({ status }).eq("id", id).select("id");
    const refusal = err
      ? failureSentence(err, "The notice's status was not changed.", "write")
      : !reached || reached.length === 0
        ? "The notice's status was not changed: it may have been removed, or you may not change notices for this client."
        : null;
    // The list is read again either way (a request that got no answer may have changed the row), and the sentence is set after the read,
    // which clears the page's message as it starts.
    await loadData();
    if (refusal) setError(refusal);
  }

  async function deleteNotice(id: string) {
    if (!(await confirmDialog({ message: "Delete this notice?", danger: true, confirmLabel: "Delete" }))) return;
    const out = await deleteRowAndConfirm(getSupabaseClient(), "it_notices", id);
    if (!out.deleted) { toast({ title: out.message, variant: "destructive" }); return; }
    loadData();
  }

  const clientName = (id: string) => clients.find(c => c.id === id)?.client_name ?? id;

  const filtered = notices.filter(n => {
    if (clientFilter !== "all" && n.client_id !== clientFilter) return false;
    if (statusFilter !== "all" && n.status !== statusFilter) return false;
    return true;
  });

  const urgentCount = notices.filter(n => isOverdue(n)).length;
  const totalDemand = filtered.reduce((s, n) => s + n.amount_demanded_paise, 0);

  const addNotice = mayWork && (
    <Button size="sm" onClick={() => setShowAdd(true)}>
      <Plus size={14} className="mr-1" /> Add Notice
    </Button>
  );

  return (
    <div className={fixedClientId ? "space-y-6" : "p-4 sm:p-6 max-w-ps-data mx-auto space-y-6"}>
      {fixedClientId ? <div className="flex justify-end">{addNotice}</div> : (
      <PageHeader
        back={{ href: "/income-tax", label: "Income Tax" }}
        title="IT Notices Tracker"
        subtitle="Sections 143(1), 148, 271 — Income Tax notices with document upload"
        actions={addNotice}
      />
      )}

      {urgentCount > 0 && (
        <div className="bg-state-problem-surface border border-state-problem-border rounded-xl px-5 py-3 flex items-center gap-3">
          <AlertTriangle size={16} className="text-state-problem shrink-0" />
          <p className="text-sm text-state-problem font-medium">{urgentCount} notice{urgentCount !== 1 ? "s" : ""} overdue — response date has passed</p>
        </div>
      )}

      {/* Summary */}
      <div className="grid grid-cols-2 md:grid-cols-4 gap-3">
        {[
          { label: "Total Notices", value: notices.length },
          { label: "Pending", value: notices.filter(n => n.status === "pending").length },
          { label: "Responded", value: notices.filter(n => n.status === "responded").length },
          { label: "Closed / Appeal", value: notices.filter(n => n.status === "closed" || n.status === "appeal").length },
        ].map(s => (
          <Card key={s.label}>
            <CardContent className="pt-4 pb-3">
              <p className="text-2xl font-bold text-ps-ink">{s.value}</p>
              <p className="text-xs text-ps-label mt-0.5">{s.label}</p>
            </CardContent>
          </Card>
        ))}
      </div>

      {/* Filters */}
      <div className="flex flex-wrap gap-3">
        {!fixedClientId && (
        <ClientLookup ariaLabel="Filter notices by client"
          clients={clients}
          value={clientFilter === "all" ? "" : clientFilter}
          onChange={id => setClientFilter(id || "all")}
          placeholder="All Clients"
          clearable
        />
        )}
        <select aria-label="Filter notices by status" value={statusFilter} onChange={e => setStatusFilter(e.target.value as NoticeStatus | "all")}
          className="border border-ps-border rounded-lg px-3 py-2 text-sm outline-none focus:border-brand">
          <option value="all">All Statuses</option>
          {STATUS_OPTIONS.map(s => <option key={s} value={s}>{s.charAt(0).toUpperCase() + s.slice(1)}</option>)}
        </select>
        {filtered.length > 0 && (
          <div className="ml-auto flex items-center text-sm text-ps-label">
            Total demand: <span className="font-semibold ml-1 text-state-problem">{formatPaise(totalDemand)}</span>
          </div>
        )}
      </div>

      {error && <Callout tone="problem">{error}</Callout>}

      {/* Table */}
      <Card>
        {loading ? (
          <TableSkeleton cols={9} bare />
        ) : filtered.length === 0 ? (
          <div className="p-10 text-center text-ps-hint text-sm">
            <FileText className="w-10 h-10 text-ps-disabled mx-auto mb-3" />
            {notices.length === 0 ? "No notices tracked yet. Add your first notice." : "No notices match filters."}
          </div>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-sm min-w-[1000px]">
              <thead>
                <tr className="border-b border-ps-border text-xs text-ps-label bg-ps-bg">
                  <th className="px-5 py-3 text-left">Client</th>
                  <th className="px-3 py-3 text-left">Notice Type</th>
                  <th className="px-3 py-3 text-left">Year</th>
                  <th className="px-3 py-3 text-left">Date Received</th>
                  <th className="px-3 py-3 text-left">Due Date</th>
                  <th className="px-3 py-3 text-right">Amount Demanded</th>
                  <th className="px-3 py-3 text-left">Documents</th>
                  <th className="px-3 py-3 text-left">Status</th>
                  <th className="px-5 py-3 text-left">Actions</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-ps-border">
                {filtered.map(n => {
                  const badge = statusBadge(n.status);
                  const Icon = badge.icon;
                  const overdue = isOverdue(n);
                  return (
                    <tr key={n.id} className={`hover:bg-ps-bg ${overdue ? "bg-state-problem-surface/40" : ""}`}>
                      <td className="px-5 py-3 text-sm font-medium text-ps-ink">{clientName(n.client_id)}</td>
                      <td className="px-3 py-3 text-sm">Sec. {n.notice_type}</td>
                      <td className="px-3 py-3 text-xs text-ps-label">{n.assessment_year ? returnYearTitle(n.assessment_year) : ""}</td>
                      <td className="px-3 py-3 text-xs text-ps-label">{n.date_received}</td>
                      <td className={`px-3 py-3 text-xs ${overdue ? "text-state-problem font-semibold" : "text-ps-label"}`}>
                        {formatDate(n.response_due_date)}
                        {overdue && " ⚠"}
                      </td>
                      <td className="px-3 py-3 text-sm tabular-nums text-right font-medium text-state-problem">
                        {n.amount_demanded_paise > 0 ? formatPaise(n.amount_demanded_paise) : "—"}
                      </td>
                      <td className="px-3 py-3">
                        <div className="flex flex-col gap-1">
                          <UploadDocButton
                            noticeId={n.id}
                            field="notice_storage_path" label="Notice doc"
                            currentPath={n.notice_storage_path} onUploaded={loadData} mayUpload={mayWork}
                          />
                          <UploadDocButton
                            noticeId={n.id}
                            field="response_storage_path" label="Response doc"
                            currentPath={n.response_storage_path} onUploaded={loadData} mayUpload={mayWork}
                          />
                        </div>
                      </td>
                      <td className="px-3 py-3">
                        <span className={`inline-flex items-center gap-1.5 text-xs px-2.5 py-1 rounded-full font-medium ${badge.cls}`}>
                          <Icon size={11} /> {badge.label}
                        </span>
                      </td>
                      <td className="px-5 py-3">
                        <div className="flex items-center gap-1.5">
                          {mayWork && n.status === "pending" && (
                            <Button variant="plain" size="none" spinner={false} onClick={() => updateStatus(n.id, "responded")}
                              className="text-xs px-2 py-1 bg-state-attention-surface text-state-attention rounded hover:bg-state-attention-hover">
                              Responded
                            </Button>
                          )}
                          {mayWork && n.status === "responded" && (
                            <Button variant="plain" size="none" spinner={false} onClick={() => updateStatus(n.id, "closed")}
                              className="text-xs px-2 py-1 bg-state-ready-surface text-state-ready rounded hover:bg-state-ready-hover">
                              Close
                            </Button>
                          )}
                          {mayWork && (n.status === "pending" || n.status === "responded") && (
                            <Button variant="plain" size="none" spinner={false} onClick={() => updateStatus(n.id, "appeal")}
                              className="text-xs px-2 py-1 bg-brand-surface text-brand rounded hover:bg-brand-light">
                              Appeal
                            </Button>
                          )}
                          {mayDelete && (
                            <Button aria-label="Delete this notice" variant="plain" size="none" onClick={() => deleteNotice(n.id)}
                              className="p-1 text-ps-hint hover:text-state-problem">
                              <Trash2 size={13} />
                            </Button>
                          )}
                        </div>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
      </Card>

      {showAdd && clients.length > 0 && (
        <AddModal clients={clients} presetClientId={presetClientId} onClose={() => setShowAdd(false)} onAdded={loadData} />
      )}
    </div>
  );
}

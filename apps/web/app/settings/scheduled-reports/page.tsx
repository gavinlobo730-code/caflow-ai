"use client";

/**
 * Scheduled Reports — PracticeSync AI
 * Firm staff record which report of which client is prepared when, and send what was prepared (PRE-B-002). A schedule
 * PREPARES its report on its due day as a PDF and a spreadsheet; nothing is mailed until a person opens it and presses Send
 * on the prepared-reports list, and the server judges the recipients again at that moment.
 *
 * What the screen offers is the server's: the report kinds a schedule may hold (and why the older five cannot be prepared),
 * the frequencies, the days, how many recipients, who a client's report may go to, and the sentence saying how it works.
 * The schedules themselves are read and written through the API (`/api/scheduled-reports/schedules`), which judges the client,
 * the report, the frequency, the day and every recipient before a schedule is made, switches one on only where the daily run
 * would prepare it, and keeps one that has prepared a report. Every refusal and every "not prepared" sentence is the server's.
 */

import { useState, useEffect, useCallback } from "react";
import {
  Plus, Trash2, Mail, Calendar, ToggleLeft, ToggleRight,
  AlertCircle, Loader2,
} from "lucide-react";
import { getSupabaseClient } from "@/lib/supabase/client";
import { getFirmId } from "@/lib/data/getFirmId";
import {
  api, type ScheduledReportKinds, type ScheduledReportRecipient, type ScheduledReportSchedule,
} from "@/lib/api";
import { ClientLookup } from "@/components/lookups/ClientLookup";
import { ScheduledReportRuns } from "@/components/settings/ScheduledReportRuns";
import { Callout } from "@/components/ui/callout";
import { confirmDialog } from "@/components/ui/confirm-dialog";
import { PageHeader } from "@/components/ui/page-header";
import { EmptyState } from "@/components/ui/states";
import { EmptyStateAction, EmptyStateActions } from "@/components/ui/empty-state-action";
import { usePermissions } from "@/lib/auth/AuthContext";
import { selectAll } from "@/lib/supabase/selectAll";
import { arrayOrEmpty, objectOrNull } from "@/lib/api/shape";
import { LoadingRegion, SkeletonText } from "@/components/ui/skeleton";

import { Button } from "@/components/ui/button";
import { Modal } from "@/components/ui/modal";
import { SectionPlaceholder } from "@/components/ui/page-frame";
import { ListSearch, NoMatchRow, SortTh } from "@/components/ui/list-tools";
import { useList } from "@/lib/table/useList";
// ─── Types ────────────────────────────────────────────────────────────────────

interface Client {
  id: string;
  name: string;
}

// ─── Constants ────────────────────────────────────────────────────────────────

const FREQUENCY_LABELS: Record<string, string> = {
  monthly: "Monthly",
  quarterly: "Quarterly",
  yearly: "Yearly",
};

/** Keyed on where the address came from (`report_schedule.STAFF`, `PORTAL_CONTACT`, `CLIENT_EMAIL`). */
const RECIPIENT_SOURCE_LABELS: Record<string, string> = {
  staff: "Firm staff",
  portal_contact: "Client's portal contact",
  client_email: "Client's own email",
};

// ─── Toast ────────────────────────────────────────────────────────────────────

function Toast({ message, type, onClose }: { message: string; type: "success" | "error"; onClose: () => void }) {
  useEffect(() => {
    const t = setTimeout(onClose, 6000);
    return () => clearTimeout(t);
  }, [onClose]);
  return (
    <div className={`fixed bottom-4 right-4 z-50 max-w-md text-white text-sm px-4 py-2.5 rounded-lg shadow-lg flex items-center gap-3 ${
      type === "success" ? "bg-state-ready" : "bg-state-problem"
    }`}>
      <span>{message}</span>
      <button onClick={onClose} aria-label="Close" className="text-white/70 hover:text-white">×</button>
    </div>
  );
}

// ─── Page ─────────────────────────────────────────────────────────────────────

const EMPTY_FORM = { report_type: "", client_id: "", frequency: "monthly", day_of_month: "5" };

export default function ScheduledReportsPage() {
  const [schedules, setSchedules] = useState<ScheduledReportSchedule[]>([]);
  const [clients, setClients] = useState<Client[]>([]);
  const [kinds, setKinds] = useState<ScheduledReportKinds | null>(null);
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [showModal, setShowModal] = useState(false);
  const { can } = usePermissions();
  const [toast, setToast] = useState<{ message: string; type: "success" | "error" } | null>(null);

  // Modal form state
  const [form, setForm] = useState(EMPTY_FORM);
  // Who the chosen client's report may go to, as the server answers it, and the addresses ticked.
  const [people, setPeople] = useState<ScheduledReportRecipient[] | null>(null);
  const [peopleError, setPeopleError] = useState<string | null>(null);
  const [chosen, setChosen] = useState<string[]>([]);
  const [saving, setSaving] = useState(false);
  const [formError, setFormError] = useState<string | null>(null);
  // This row's request is in flight. These handlers had no loading state at
  // all, so the button was never disabled and a second click sent it again.
  const [rowBusy, setRowBusy] = useState(false);
  // One action at a time: every button that starts work waits for whichever
  // is already running. Guarding each on its own flag alone let two fire at
  // once, and the second could act on what the first was still changing.
  const actionInFlight = rowBusy || saving;

  const loadData = useCallback(async () => {
    setLoading(true);
    try {
      const supabase = getSupabaseClient();
      const firmId = await getFirmId();

      const [schedulesRes, { data: cl, error: clError }, kindsRes] = await Promise.all([
        api.scheduledReports.schedules(),
        selectAll(() => supabase
          .from("clients")
          .select("id, name:client_name")
          .eq("firm_id", firmId)
          .eq("is_internal", false)
          .order("client_name")
          .order("id")),
        api.scheduledReports.kinds(),
      ]);
      const servedSchedules = schedulesRes?.success ? objectOrNull<{ schedules: unknown }>(schedulesRes.data) : null;
      if (!servedSchedules || !Array.isArray(servedSchedules.schedules)) {
        throw new Error("The schedules could not be read from the server.");
      }
      if (clError) throw new Error(clError.message);
      const served = kindsRes?.success ? objectOrNull<ScheduledReportKinds>(kindsRes.data) : null;
      if (!served || !Array.isArray(served.kinds)) {
        throw new Error("The reports a schedule may hold could not be read from the server.");
      }

      setSchedules(arrayOrEmpty<ScheduledReportSchedule>(servedSchedules.schedules).map(s => ({
        ...s, recipients: arrayOrEmpty<string>(s.recipients),
      })));
      setClients(cl ?? []);
      setKinds(served);
      setLoadError(null);
    } catch (e) {
      setLoadError(e instanceof Error ? e.message : "Failed to load scheduled reports.");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => { loadData(); }, [loadData]);

  const servedKinds = arrayOrEmpty<ScheduledReportKinds["kinds"][number]>(kinds?.kinds);
  const frequencies = arrayOrEmpty<string>(kinds?.frequencies);
  const available = servedKinds.filter(k => k.available);
  const maxRecipients = kinds?.max_recipients ?? 0;
  const minDay = kinds?.min_day ?? 1;
  const maxDay = kinds?.max_day ?? 28;

  async function chooseClient(clientId: string) {
    setForm(f => ({ ...f, client_id: clientId }));
    setChosen([]);
    setPeople(null);
    setPeopleError(null);
    if (!clientId) return;
    try {
      const res = await api.scheduledReports.recipients(clientId);
      if (!res?.data || !Array.isArray(res.data.recipients)) throw new Error("Who this report may go to could not be read.");
      setPeople(res.data.recipients);
    } catch (e) {
      setPeopleError(e instanceof Error ? e.message : "Who this report may go to could not be read.");
    }
  }

  function toggleRecipient(address: string) {
    setChosen(prev => prev.includes(address) ? prev.filter(a => a !== address) : [...prev, address]);
  }

  function openNew() {
    setForm({ ...EMPTY_FORM, report_type: available[0]?.id ?? "" });
    setChosen([]);
    setPeople(null);
    setPeopleError(null);
    setFormError(null);
    setShowModal(true);
  }

  async function handleCreate() {
    setFormError(null);
    if (!form.report_type) { setFormError("Choose a report."); return; }
    if (!form.client_id) {
      setFormError("Choose a client. A report is one client's books, so a schedule is for one client.");
      return;
    }
    if (chosen.length === 0) { setFormError("Tick at least one person to send the report to."); return; }
    if (chosen.length > maxRecipients) {
      setFormError(`A schedule takes at most ${maxRecipients} recipients.`);
      return;
    }
    const day = parseInt(form.day_of_month, 10);
    if (isNaN(day) || day < minDay || day > maxDay) {
      setFormError(`Day of month must be ${minDay}–${maxDay}.`);
      return;
    }
    setSaving(true);
    try {
      // The server judges the client, the report, the frequency, the day and every recipient again, and says what to correct.
      const res = await api.scheduledReports.createSchedule({
        client_id: form.client_id,
        report_type: form.report_type,
        frequency: form.frequency,
        recipients: chosen,
        day_of_month: day,
      });
      if (!res?.success || !objectOrNull<ScheduledReportSchedule>(res.data)) {
        throw new Error(res?.error || "It is not known whether the schedule was made. Refresh the list before making it again.");
      }
      setShowModal(false);
      setForm(EMPTY_FORM);
      setChosen([]);
      setPeople(null);
      setToast({ message: "Schedule created", type: "success" });
      await loadData();
    } catch (e) {
      setFormError(e instanceof Error ? e.message : "Failed to create");
    } finally {
      setSaving(false);
    }
  }

  async function handleToggle(id: string, current: boolean) {
    setRowBusy(true);
    try {
    try {
      // The server switches a schedule on only where the daily run would prepare it, and says why not.
      const res = await api.scheduledReports.switchSchedule(id, !current);
      const saved = res?.success ? objectOrNull<ScheduledReportSchedule>(res.data) : null;
      if (!saved || typeof saved.is_active !== "boolean") {
        throw new Error(res?.error || "It is not known whether the schedule was switched. Refresh the list.");
      }
      setSchedules(prev => prev.map(s => s.id === id ? { ...s, is_active: saved.is_active, problem: saved.problem } : s));
    } catch (e) {
      setToast({ message: e instanceof Error ? e.message : "Update failed", type: "error" });
    }
  } finally { setRowBusy(false); }
  }

  async function handleDelete(id: string) {
    setRowBusy(true);
    try {
    if (!(await confirmDialog({ message: "Delete this schedule?", danger: true, confirmLabel: "Delete" }))) return;
    try {
      // A schedule that has prepared a report is kept with it, and the server's refusal says to switch it off instead.
      const res = await api.scheduledReports.deleteSchedule(id);
      if (!res?.success || objectOrNull<{ deleted?: boolean }>(res.data)?.deleted !== true) {
        throw new Error(res?.error || "It is not known whether the schedule was deleted. Refresh the list.");
      }
      setSchedules(prev => prev.filter(s => s.id !== id));
      setToast({ message: "Schedule deleted", type: "success" });
    } catch (e) {
      setToast({ message: e instanceof Error ? e.message : "Delete failed", type: "error" });
    }
  } finally { setRowBusy(false); }
  }

  const list = useList(schedules, {
    report: (s) => s.report_label ?? s.report_type,
    client: (s) => s.client_name,
    frequency: (s) => FREQUENCY_LABELS[s.frequency] ?? s.frequency,
    day: (s) => s.day_of_month,
    recipients: (s) => s.recipients.join(" "),
  });
  return (
    <div className="p-4 sm:p-6 max-w-ps-data mx-auto space-y-5">
      {toast && <Toast message={toast.message} type={toast.type} onClose={() => setToast(null)} />}

      {/* Header */}
      <PageHeader
        back={{ href: "/settings", label: "Settings" }}
        title="Scheduled Reports"
        subtitle="Plan which report of which client is prepared, and when. You check it and send it."
        actions={can("report", "write") &&
          <button
            onClick={openNew}
            disabled={!kinds || available.length === 0}
            className="flex items-center gap-1.5 text-sm bg-gold text-brand-dark px-4 py-2 rounded-lg hover:bg-gold-hover disabled:opacity-40"
          >
            <Plus size={14} /> New Schedule
          </button>
        }
      />

      {/* How it works, in the server's words */}
      {kinds?.how_it_works && (
        <div className="flex items-start gap-3 bg-brand-surface border border-brand-light rounded-xl px-4 py-3">
          <AlertCircle size={15} className="text-brand mt-0.5 shrink-0" />
          <p className="text-xs text-ps-body leading-relaxed">{kinds.how_it_works}</p>
        </div>
      )}

      {/* List */}
      {loading ? (
        <SectionPlaceholder label="Loading schedules" shape="list" rows={4} />
      ) : loadError ? (
        <div className="bg-white rounded-xl border border-ps-border px-5 py-14 text-center shadow-sm">
          <AlertCircle className="w-8 h-8 text-state-problem mx-auto mb-2" />
          <p className="text-sm text-state-problem font-medium">{loadError}</p>
          <button
            onClick={() => loadData()}
            className="mt-3 text-xs px-3 py-1.5 border border-ps-border rounded-lg hover:bg-ps-bg text-ps-body"
          >
            Retry
          </button>
        </div>
      ) : schedules.length === 0 ? (
        <div className="bg-white rounded-xl border border-ps-border shadow-sm">
          <EmptyState
            icon={<Calendar size={32} />}
            title="No schedules yet"
            description="Plan the first report you mean to send to a client."
            action={<EmptyStateActions><EmptyStateAction label="New Schedule" icon={<Plus size={14} />} requires={["report", "write"]} onClick={openNew}
              disabled={!kinds || available.length === 0} /></EmptyStateActions>}
          />
        </div>
      ) : (
        <div className="bg-white rounded-xl border border-ps-border overflow-hidden shadow-sm">
          <ListSearch list={list} label="Search the schedules" />
          <table className="w-full text-sm">
            <thead>
              <tr className="border-b border-ps-border text-xs text-ps-label bg-ps-bg">
                <SortTh list={list} by="report" className="px-5 py-3 text-left font-semibold">Report</SortTh>
                <SortTh list={list} by="client" className="px-4 py-3 text-left font-semibold">Client</SortTh>
                <SortTh list={list} by="frequency" className="px-4 py-3 text-left font-semibold">Frequency</SortTh>
                <SortTh list={list} by="day" className="px-4 py-3 text-left font-semibold">Day</SortTh>
                <SortTh list={list} by="recipients" className="px-4 py-3 text-left font-semibold">Recipients</SortTh>
                <th className="px-4 py-3 text-left font-semibold">Status</th>
                <th className="px-5 py-3 text-left font-semibold">Actions</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-ps-border">
              {list.rows.map(s => {
                return (
                <tr key={s.id} className="hover:bg-ps-bg align-top">
                  <td className="px-5 py-3 text-xs max-w-[240px]">
                    <p className="font-medium text-ps-ink">{s.report_label ?? s.report_type}</p>
                    {/* The server's own sentence: why the daily run will not prepare this schedule. */}
                    {s.problem && <p className="mt-0.5 text-state-problem">Not prepared: {s.problem}</p>}
                  </td>
                  <td className="px-4 py-3 text-xs text-ps-label max-w-[200px]">
                    {s.client_name ?? (s.client_id
                      ? <span className="text-ps-hint italic">A client not in the firm&apos;s records</span>
                      : <span className="text-ps-hint italic">No client named</span>)}
                  </td>
                  <td className="px-4 py-3 text-xs text-ps-label">
                    {FREQUENCY_LABELS[s.frequency] ?? s.frequency}
                  </td>
                  <td className="px-4 py-3 text-xs text-ps-label">{s.day_of_month}</td>
                  <td className="px-4 py-3 text-xs text-ps-label max-w-[160px]">
                    <div className="flex items-center gap-1 truncate">
                      <Mail size={11} className="shrink-0 text-ps-hint" />
                      <span className="truncate">{s.recipients.join(", ")}</span>
                    </div>
                  </td>
                  <td className="px-4 py-3">
                    <Button variant="plain" size="none" spinner={false} disabled={actionInFlight}
                      onClick={() => handleToggle(s.id, s.is_active)}
                      className={`flex items-center gap-1 text-xs font-medium ${
                        s.is_active ? "text-state-ready" : "text-ps-hint"
                      }`}
                    >
                      {s.is_active
                        ? <ToggleRight size={16} className="text-state-ready" />
                        : <ToggleLeft size={16} />
                      }
                      {s.is_active ? "Active" : "Inactive"}
                    </Button>
                  </td>
                  <td className="px-5 py-3">
                    <Button variant="plain" size="none" disabled={actionInFlight}
                      onClick={() => handleDelete(s.id)}
                      className="flex items-center gap-1 text-xs text-state-problem hover:underline"
                    >
                      <Trash2 size={12} /> Delete
                    </Button>
                  </td>
                </tr>
                );
              })}

              <NoMatchRow list={list} span={7} />
            </tbody>
          </table>
        </div>
      )}

      {/* What the schedules prepared: opened, sent or put aside here */}
      {kinds && (
        <ScheduledReportRuns
          mailSentence={kinds.mail?.enabled === false ? (kinds.mail.sentence ?? null) : null}
          recipientsOf={(scheduleId) => schedules.find(s => s.id === scheduleId)?.recipients}
          onMessage={(message, type) => setToast({ message, type })}
        />
      )}

      {/* New Schedule Modal */}
      {showModal && kinds && (
        // The shared dialog (POST-A-130). Its close is held while the schedule is being created.
        <Modal title="New Schedule" maxWidthClass="max-w-md" onClose={() => { if (!saving) setShowModal(false); }}
          footer={<>
            <button disabled={saving}
              onClick={() => setShowModal(false)}
              className="text-xs px-4 py-2 border border-ps-border rounded-lg hover:bg-ps-bg disabled:opacity-50"
            >
              Cancel
            </button>
            <Button variant="plain" size="none" spinner={false}
              onClick={handleCreate}
              disabled={actionInFlight}
              className="text-xs px-4 py-2 bg-gold text-brand-dark rounded-lg hover:bg-gold-hover disabled:opacity-40 flex items-center gap-1.5"
            >
              {saving && <Loader2 size={12} className="animate-spin" />}
              {saving ? "Creating…" : "Create Schedule"}
            </Button>
          </>}>

            <div className="space-y-3">
              <div>
                <label className="block text-xs font-medium text-ps-body mb-1">Report *</label>
                <select aria-label="Report"
                  value={form.report_type}
                  onChange={e => setForm(f => ({ ...f, report_type: e.target.value }))}
                  className="w-full px-3 py-2 text-sm border border-ps-border rounded-lg focus:outline-none focus:ring-2 focus:ring-brand"
                >
                  {available.map(k => (
                    <option key={k.id} value={k.id}>{k.label}</option>
                  ))}
                </select>
              </div>

              <div>
                <label className="block text-xs font-medium text-ps-body mb-1">Client *</label>
                <div className="w-full">
                  <ClientLookup
                    clients={clients}
                    value={form.client_id}
                    onChange={(id) => { void chooseClient(id); }}
                    ariaLabel="Client"
                    placeholder="Choose a client"
                  />
                </div>
              </div>

              <div>
                <label className="block text-xs font-medium text-ps-body mb-1">Frequency *</label>
                <select aria-label="Frequency"
                  value={form.frequency}
                  onChange={e => setForm(f => ({ ...f, frequency: e.target.value }))}
                  className="w-full px-3 py-2 text-sm border border-ps-border rounded-lg focus:outline-none focus:ring-2 focus:ring-brand"
                >
                  {frequencies.map(v => (
                    <option key={v} value={v}>{FREQUENCY_LABELS[v] ?? v}</option>
                  ))}
                </select>
              </div>

              <fieldset>
                <legend className="block text-xs font-medium text-ps-body mb-1">
                  Send to (up to {maxRecipients}) *
                </legend>
                {!form.client_id ? (
                  <p className="text-xs text-ps-hint">Choose a client first. A report may go to the firm&apos;s staff, the client&apos;s portal contacts and the client&apos;s own email.</p>
                ) : peopleError ? (
                  <Callout tone="problem">{peopleError}</Callout>
                ) : people === null ? (
                  <LoadingRegion label="Reading who this report may go to">
                    <SkeletonText lines={3} />
                  </LoadingRegion>
                ) : people.length === 0 ? (
                  <p className="text-xs text-ps-hint">Nobody this report may go to has an email address on record.</p>
                ) : (
                  <div className="max-h-48 overflow-y-auto space-y-1 border border-ps-border rounded-lg px-3 py-2">
                    {people.map(p => (
                      <label key={p.address} className="flex items-start gap-2 text-xs text-ps-body">
                        <input type="checkbox" className="mt-0.5"
                          checked={chosen.includes(p.address)}
                          onChange={() => toggleRecipient(p.address)} />
                        <span>
                          {p.name ? `${p.name} · ` : ""}{p.address}
                          <span className="text-ps-hint"> ({RECIPIENT_SOURCE_LABELS[p.source] ?? p.source})</span>
                        </span>
                      </label>
                    ))}
                  </div>
                )}
              </fieldset>

              <div>
                <label className="block text-xs font-medium text-ps-body mb-1">Day of month ({minDay}–{maxDay}) *</label>
                <input aria-label={`Day of month (${minDay}–${maxDay})`}
                  type="number"
                  min={minDay}
                  max={maxDay}
                  value={form.day_of_month}
                  onChange={e => setForm(f => ({ ...f, day_of_month: e.target.value }))}
                  className="w-full px-3 py-2 text-sm border border-ps-border rounded-lg focus:outline-none focus:ring-2 focus:ring-brand"
                />
              </div>

              {formError && <Callout tone="problem">{formError}</Callout>}
            </div>

        </Modal>
      )}
    </div>
  );
}

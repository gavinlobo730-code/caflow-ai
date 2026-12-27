"use client";

/**
 * RECURRING TASKS (POST-B-334): the work that comes round again, set up once.
 *
 * The engine and the nightly run had existed since the first task templates and no screen reached them, so a repeating task could only be set up
 * in the database. This is the list and one form. Every rule is the server's: the day a series keeps, the date a resumed one goes on from, and
 * whether the person named will be given the work, which it says in words.
 */
import { useCallback, useEffect, useMemo, useState } from "react";
import { Loader2, Pause, PlayCircle, Plus, Repeat, Trash2, Edit2 } from "lucide-react";
import { ClientLookup } from "@/components/lookups/ClientLookup";
import { Button } from "@/components/ui/button";
import { Callout } from "@/components/ui/callout";
import { confirmDialog } from "@/components/ui/confirm-dialog";
import { DataTable } from "@/components/ui/data-table";
import { DateInput } from "@/components/ui/date-input";
import { EmptyStateAction, EmptyStateActions } from "@/components/ui/empty-state-action";
import { Modal } from "@/components/ui/modal";
import { PageHeader } from "@/components/ui/page-header";
import { pageFrameClass } from "@/components/ui/page-frame";
import { api, type RecurringTask, type RecurringTaskBody } from "@/lib/api";
import { failureSentence } from "@/lib/api/failureSentence";
import { arrayOrEmpty } from "@/lib/api/shape";
import { usePermissions } from "@/lib/auth/AuthContext";
import { getClients } from "@/lib/data/clients";
import { getTeamMembers } from "@/lib/data/tasks";
import { offeredPeople } from "@/lib/team/people";
import { listTaskTemplates } from "@/lib/data/taskTemplates";
import { formatDate } from "@/lib/dates/format";
import { useDateProblems } from "@/lib/dates/useDateProblems";
import { editedText } from "@/lib/forms/editedValue";
import type { Column, FilterDef } from "@/lib/table/types";
import type { Client, FirmUser, TaskTemplate } from "@/lib/types";

const HOW_OFTEN: { value: string; label: string }[] = [
  { value: "daily", label: "Every day" },
  { value: "weekly", label: "Every week" },
  { value: "monthly", label: "Every month" },
  { value: "quarterly", label: "Every quarter" },
  { value: "annual", label: "Every year" },
];
const PRIORITIES = ["low", "medium", "high", "critical"];
const howOften = (f: string) => HOW_OFTEN.find((h) => h.value === f)?.label ?? f;
const BOX = "w-full border rounded-lg px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-brand/30";

interface Form {
  template_id: string; client_id: string; title: string; description: string; priority: string; frequency: string; next_due_date: string; assignee_id: string;
}
const EMPTY: Form = { template_id: "", client_id: "", title: "", description: "", priority: "medium", frequency: "monthly", next_due_date: "", assignee_id: "" };

export default function RecurringTasksPage() {
  const { can } = usePermissions();
  const mayWrite = can("task", "write");
  const [rows, setRows] = useState<RecurringTask[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [said, setSaid] = useState<{ tone: "note" | "problem"; words: string } | null>(null);
  const [busy, setBusy] = useState(false);
  const [open, setOpen] = useState<RecurringTask | "new" | null>(null);

  const load = useCallback(async () => {
    setLoading(true); setError(null);
    try {
      const r = await api.recurringTasks.list();
      setRows(arrayOrEmpty(r.data?.configs));
    } catch (e) { setError(failureSentence(e, "The recurring tasks could not be read.", "read")); }
    finally { setLoading(false); }
  }, []);
  useEffect(() => { load(); }, [load]);

  const act = useCallback(async (run: () => Promise<string>, fallback: string) => {
    setBusy(true); setSaid(null);
    try { const words = await run(); await load(); setSaid({ tone: "note", words }); }
    catch (e) { setSaid({ tone: "problem", words: failureSentence(e, fallback) }); }
    finally { setBusy(false); }
  }, [load]);

  const makeDue = () => act(async () => {
    const r = await api.recurringTasks.makeDue();
    const n = r.data?.generated ?? 0;
    return n === 0 ? "Nothing had fallen due, so no task was made." : `${n} ${n === 1 ? "task was" : "tasks were"} made. They are on the Tasks page.`;
  }, "The due tasks could not be made.");

  const pauseOrResume = useCallback((t: RecurringTask) => act(async () => {
    const r = await api.recurringTasks.update(t.id, { is_active: !t.is_active });
    const next = r.data?.config?.next_due_date;
    return t.is_active ? `"${titleOf(t)}" is paused. No task is made until it is resumed.`
      : `"${titleOf(t)}" is resumed.${next ? ` The next one falls due on ${formatDate(next)}.` : ""}`;
  }, t.is_active ? "It could not be paused." : "It could not be resumed."), [act]);

  const remove = useCallback(async (t: RecurringTask) => {
    const sure = await confirmDialog({
      title: "Delete this recurring task", danger: true, confirmLabel: "Delete",
      message: `"${titleOf(t)}" will not be made again. The tasks it has already made stay where they are.`,
    });
    if (!sure) return;
    await act(async () => { await api.recurringTasks.delete(t.id); return `"${titleOf(t)}" is deleted.`; }, "It could not be deleted.");
  }, [act]);

  const columns = useMemo<Column<RecurringTask>[]>(() => [
    // The sentence about a person who will not be given the work sits under the task's name, so a phone's card shows it without being opened.
    { key: "title", header: "Task", accessor: titleOf, sortable: true, searchable: true,
      render: (t) => (
        <div>
          <span className="text-ps-ink font-medium">{titleOf(t)}</span>
          {t.assignee_problem && <p className="text-xs font-normal text-state-attention mt-0.5 max-w-sm whitespace-normal">{t.assignee_problem}</p>}
        </div>
      ) },
    { key: "next", header: "Next due", accessor: (t) => t.next_due_date, sortable: true, card: "lead",
      exportValue: (t) => (t.is_active ? t.next_due_date : "Paused"),
      render: (t) => <span className="whitespace-nowrap">{t.is_active ? formatDate(t.next_due_date) : "Paused"}</span> },
    { key: "client", header: "Client", accessor: (t) => t.client_name ?? "The practice", sortable: true, searchable: true, card: "line" },
    { key: "frequency", header: "How often", accessor: (t) => howOften(t.frequency), sortable: true, card: "line" },
    { key: "assignee", header: "Given to", accessor: givenTo, sortable: true, searchable: true, card: "line" },
  ], []);
  const filters = useMemo<FilterDef<RecurringTask>[]>(() => [
    { key: "state", label: "Status", type: "select", accessor: (t) => (t.is_active ? "running" : "paused"),
      options: [{ value: "running", label: "Running" }, { value: "paused", label: "Paused" }] },
    { key: "often", label: "How often", type: "select", accessor: (t) => t.frequency, options: HOW_OFTEN },
  ], []);

  return (
    <div className={pageFrameClass("data")}>
      <PageHeader
        icon={<Repeat size={18} className="text-brand" />}
        title="Recurring Tasks"
        subtitle="Work that comes round again. Each task is made on the day it falls due and given to the person named."
        actions={mayWrite ? (
          <div className="flex items-center gap-2 flex-wrap">
            <Button variant="outline" size="sm" className="gap-1.5" disabled={busy} onClick={makeDue}>
              <PlayCircle size={14} /> Make due tasks now
            </Button>
            <Button size="sm" className="gap-1.5" onClick={() => setOpen("new")}><Plus size={14} /> New recurring task</Button>
          </div>
        ) : undefined}
        className="mb-5"
      />
      {said && <Callout tone={said.tone} className="mb-4"><span role="status">{said.words}</span></Callout>}
      <DataTable
        data={rows}
        columns={columns}
        filters={filters}
        getRowId={(t) => t.id}
        loading={loading}
        error={error}
        onRetry={load}
        onRefresh={load}
        searchPlaceholder="Search by task, client or person…"
        initialSort={{ key: "next", dir: "asc" }}
        exportFilename="recurring-tasks"
        persistKey="tasks.recurring"
        emptyTitle="No recurring tasks yet"
        emptyDescription="A recurring task is set up once and made again on each day it falls due, for one client or for the practice itself."
        emptyAction={
          <EmptyStateActions>
            <EmptyStateAction requires={["task", "write"]} icon={<Plus size={14} />} label="New recurring task" onClick={() => setOpen("new")} />
          </EmptyStateActions>
        }
        rowActions={mayWrite ? (t) => (
          <div className="flex items-center justify-end gap-1.5">
            <Button variant="outline" size="sm" className="gap-1" disabled={busy} onClick={() => setOpen(t)} aria-label={`Edit ${titleOf(t)}`}>
              <Edit2 size={12} /> Edit
            </Button>
            <Button variant="outline" size="sm" className="gap-1" disabled={busy} onClick={() => pauseOrResume(t)}
              aria-label={`${t.is_active ? "Pause" : "Resume"} ${titleOf(t)}`}>
              {t.is_active ? <Pause size={12} /> : <PlayCircle size={12} />} {t.is_active ? "Pause" : "Resume"}
            </Button>
            <Button variant="outline" size="sm" className="gap-1" disabled={busy} onClick={() => remove(t)} aria-label={`Delete ${titleOf(t)}`}>
              <Trash2 size={12} /> Delete
            </Button>
          </div>
        ) : undefined}
      />
      {open && (
        <RecurringTaskForm stored={open === "new" ? null : open} onClose={() => setOpen(null)}
          onSaved={async (words) => { setOpen(null); await load(); setSaid({ tone: "note", words }); }} />
      )}
    </div>
  );
}

function titleOf(t: RecurringTask): string {
  return t.title ?? t.template_name ?? "Untitled task";
}

function givenTo(t: RecurringTask): string {
  return t.assignee_name ?? (t.assignee_id ? "Somebody who has left" : "Nobody");
}

function RecurringTaskForm({ stored, onClose, onSaved }: { stored: RecurringTask | null; onClose: () => void; onSaved: (words: string) => Promise<void> }) {
  const [form, setForm] = useState<Form>(stored ? {
    template_id: stored.template_id ?? "", client_id: stored.client_id ?? "", title: titleOf(stored), description: stored.description ?? "",
    priority: stored.priority, frequency: stored.frequency, next_due_date: stored.next_due_date, assignee_id: stored.assignee_id ?? "",
  } : EMPTY);
  const [clients, setClients] = useState<Client[]>([]);
  const [team, setTeam] = useState<FirmUser[]>([]);
  const [templates, setTemplates] = useState<TaskTemplate[]>([]);
  const [unread, setUnread] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const dates = useDateProblems();
  const set = (part: Partial<Form>) => { setError(null); setForm((f) => ({ ...f, ...part })); };

  useEffect(() => {
    let gone = false;
    Promise.all([getClients(), getTeamMembers(), listTaskTemplates()])
      .then(([c, m, t]) => { if (!gone) { setClients(c); setTeam(m); setTemplates(arrayOrEmpty(t.templates)); } })
      .catch((e: unknown) => { if (!gone) setUnread(failureSentence(e, "The clients, members and templates to choose from could not be read.", "read")); });
    return () => { gone = true; };
  }, []);

  // A member whose access is suspended is offered only where they are already the one named, so the choice on file is never shown as somebody else.
  const offered = offeredPeople(team, form.assignee_id);

  function startFrom(id: string) {
    const t = templates.find((x) => x.id === id);
    set(t ? { template_id: id, title: t.name, description: t.description ?? "", priority: t.default_priority } : { template_id: "" });
  }

  async function save() {
    if (!form.title.trim()) { setError("Give the task a title."); return; }
    if (dates.first) { dates.refuseWith(setError); return; }
    if (!form.next_due_date) { setError(stored ? "Give the next due date." : "Give the first due date."); return; }
    setSaving(true); setError(null);
    try {
      const shared = { title: form.title.trim(), priority: form.priority, frequency: form.frequency, next_due_date: form.next_due_date };
      if (stored) {
        const body: Partial<RecurringTaskBody> = { ...shared,
          description: editedText(form.description, stored.description), assignee_id: editedText(form.assignee_id, stored.assignee_id) };
        // The practice's own task stays the practice's until a client is chosen for it.
        if (form.client_id && form.client_id !== stored.client_id) body.client_id = form.client_id;
        await api.recurringTasks.update(stored.id, body);
      } else {
        await api.recurringTasks.create({ ...shared, client_id: form.client_id || undefined, template_id: form.template_id || undefined,
          description: form.description.trim() || undefined, assignee_id: form.assignee_id || undefined });
      }
      await onSaved(stored ? `"${shared.title}" is saved.` : `"${shared.title}" is set up. The first task will be made on ${formatDate(form.next_due_date)}.`);
    } catch (e) { setError(failureSentence(e, "The recurring task could not be saved.")); }
    finally { setSaving(false); }
  }

  return (
    <Modal title={stored ? "Edit recurring task" : "New recurring task"} maxWidthClass="max-w-lg" onClose={() => { if (!saving) onClose(); }}>
      <div className="space-y-3">
        {unread && <Callout tone="problem">{unread}</Callout>}
        {!stored && templates.length > 0 && (
          <div>
            <label className="block text-xs font-medium text-ps-body mb-1">Start from a template</label>
            <select aria-label="Start from a template" value={form.template_id} onChange={(e) => startFrom(e.target.value)} className={BOX}>
              <option value="">No template</option>
              {templates.map((t) => <option key={t.id} value={t.id}>{t.name}</option>)}
            </select>
          </div>
        )}
        <div>
          <label className="block text-xs font-medium text-ps-body mb-1">Task *</label>
          <input aria-label="Task" value={form.title} onChange={(e) => set({ title: e.target.value })} className={BOX} placeholder="e.g. Collect the bank statements" />
        </div>
        <div>
          <label className="block text-xs font-medium text-ps-body mb-1">Description</label>
          <textarea aria-label="Description" value={form.description} onChange={(e) => set({ description: e.target.value })} rows={2} className={`${BOX} resize-none`} />
        </div>
        <div>
          <label className="block text-xs font-medium text-ps-body mb-1">Client</label>
          <ClientLookup ariaLabel="Client" clients={clients} value={form.client_id} onChange={(id) => set({ client_id: id })}
            clearable={!stored?.client_id} placeholder="The practice's own work" />
        </div>
        <div className="grid grid-cols-2 gap-3 max-sm:grid-cols-1">
          <div>
            <label className="block text-xs font-medium text-ps-body mb-1">How often</label>
            <select aria-label="How often" value={form.frequency} onChange={(e) => set({ frequency: e.target.value })} className={BOX}>
              {HOW_OFTEN.map((h) => <option key={h.value} value={h.value}>{h.label}</option>)}
            </select>
          </div>
          <div>
            <label className="block text-xs font-medium text-ps-body mb-1">{stored ? "Next due date *" : "First due date *"}</label>
            <DateInput aria-label={stored ? "Next due date" : "First due date"} value={form.next_due_date} onChange={(v) => set({ next_due_date: v })}
              onStateChange={dates.watch("due", stored ? "Next due date" : "First due date")} className={BOX} />
          </div>
          <div>
            <label className="block text-xs font-medium text-ps-body mb-1">Give it to</label>
            <select aria-label="Give it to" value={form.assignee_id} onChange={(e) => set({ assignee_id: e.target.value })} className={BOX}>
              <option value="">Nobody yet</option>
              {form.assignee_id && !offered.some((m) => m.id === form.assignee_id) && <option value={form.assignee_id}>{stored?.assignee_name ?? "Somebody who has left"}</option>}
              {offered.map((m) => <option key={m.id} value={m.id}>{m.full_name ?? m.email}</option>)}
            </select>
          </div>
          <div>
            <label className="block text-xs font-medium text-ps-body mb-1">Priority</label>
            <select aria-label="Priority" value={form.priority} onChange={(e) => set({ priority: e.target.value })} className={BOX}>
              {PRIORITIES.map((p) => <option key={p} value={p}>{p.charAt(0).toUpperCase() + p.slice(1)}</option>)}
            </select>
          </div>
        </div>
        <p className="text-xs text-ps-hint">
          A task on the 31st falls on the last day of a shorter month. If a run is missed, the latest task is made and older ones are not.
        </p>
        {error && <Callout tone="problem">{error}</Callout>}
      </div>
      <div className="flex gap-2 justify-end pt-3">
        <Button variant="outline" size="sm" disabled={saving} onClick={onClose}>Cancel</Button>
        <Button size="sm" disabled={saving} onClick={save}>
          {saving ? <Loader2 className="animate-spin mr-1" size={13} /> : null}{stored ? "Save changes" : "Set it up"}
        </Button>
      </div>
    </Modal>
  );
}

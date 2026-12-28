"use client";
import { usePermissions } from "@/lib/auth/AuthContext";
import { FigureTile, type FigureTone } from "@/components/ui/figure-tile";

import { EntityLookup } from "@/components/lookups/EntityLookup";
import { ChecklistSection, CommentsSection } from "@/components/tasks/TaskChecklistAndComments";
import { RecordPapers } from "@/components/documents/RecordPapers";
import { TaskBoard } from "@/components/tasks/TaskBoard";
import { ClientLookup } from "@/components/lookups/ClientLookup";
import { useEffect, useRef, useState, useCallback, useMemo } from "react";
import {
  Plus, Clock, AlertTriangle, RefreshCw, Trash2,
  ChevronRight, X, CheckSquare,
} from "lucide-react";
import type { Task, TaskStatus, TaskPriority, Client, FirmUser } from "@/lib/types";
import { TaskFormModal } from "@/components/TaskFormModal";
import { assigneeName, offeredPeople } from "@/lib/team/people";
import {
  getTasksWindow, updateTaskStatus, deleteTask, updateTask, getTeamMembers, getStatusTransitions,
} from "@/lib/data/tasks";
import { Callout } from "@/components/ui/callout";
import { api } from "@/lib/api";
import { getClients } from "@/lib/data/clients";
import { DataTable } from "@/components/ui/data-table";
import type { BulkAction, Column, FilterDef } from "@/lib/table/types";
import { todayIstISO } from "@/lib/dates/format";
import { formatDate } from "@/lib/services/formatting";
import { PageHeader } from "@/components/ui/page-header";
import { EmptyStateAction, EmptyStateActions } from "@/components/ui/empty-state-action";

import { Button } from "@/components/ui/button";
import { Drawer } from "@/components/ui/drawer";
import { DateInput } from "@/components/ui/date-input";
import { useDateProblems } from "@/lib/dates/useDateProblems";
import { LoadingRegion, SkeletonText } from "@/components/ui/skeleton";
import { taskHref, usePanelAddress } from "@/lib/navigation/panelAddress";
import { usePaintedList } from "@/lib/cache/paintedList";
import { PaintedListNote } from "@/components/ui/painted-list-note";
// ── Constants ──────────────────────────────────────────────────────────────

const PRIORITY_BADGE: Record<TaskPriority, string> = {
  critical: "bg-sev-critical-surface text-sev-critical border border-sev-critical-border",
  high:     "bg-sev-high-surface text-sev-high border border-sev-high-border",
  medium:   "bg-sev-medium-surface text-sev-medium border border-sev-medium-border",
  low:      "bg-sev-low-surface text-sev-low border border-sev-low-border",
};

const STATUS_BADGE: Record<TaskStatus, string> = {
  todo:            "bg-ps-muted text-ps-body",
  in_progress:     "bg-state-working-surface text-state-working",
  waiting_client:  "bg-state-waiting-surface text-state-waiting",
  review_required: "bg-state-attention-surface text-state-attention",
  completed:       "bg-state-ready-surface text-state-ready",
};

const STATUS_LABEL: Record<TaskStatus, string> = {
  todo:            "To Do",
  in_progress:     "In Progress",
  waiting_client:  "Waiting Client",
  review_required: "Review Required",
  completed:       "Completed",
};

const PRIORITY_ORDER: Record<TaskPriority, number> = { critical: 4, high: 3, medium: 2, low: 1 };

// ── Helpers ────────────────────────────────────────────────────────────────

function isOverdue(due?: string, status?: string) {
  if (!due || status === "completed") return false;
  return due < todayIstISO();
}

function fmt(date?: string) {
  if (!date) return "—";
  return formatDate(date);
}

// ── Summary Card ──────────────────────────────────────────────────────────

function SummaryCard({ label, value, tone }: { label: string; value: number; tone?: FigureTone }) {
  return <FigureTile label={label} value={value} tone={tone} />;
}

// ── Dependencies Section ──────────────────────────────────────────────────

interface TaskDependency {
  id: string;
  depends_on_task_id: string;
  depends_on_title?: string;
}

interface ApiResponse<T> {
  success: boolean;
  data: T | null;
  error: string | null;
}

function DependenciesSection({ taskId, allTasks }: { taskId: string; allTasks: Task[] }) {
  const mayWriteTasks = usePermissions().can("task", "write");
  const [deps, setDeps] = useState<TaskDependency[]>([]);
  const [loading, setLoading] = useState(true);
  const [addId, setAddId] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const titleMap = new Map(allTasks.map(t => [t.id, t.title]));

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const json = await api.taskExtras.dependencies(taskId) as ApiResponse<{ dependencies: TaskDependency[] }>;
      setDeps(json.data?.dependencies ?? []);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Failed to load dependencies");
    } finally {
      setLoading(false);
    }
  }, [taskId]);

  useEffect(() => { load(); }, [load]);

  async function handleAdd() {
    if (!addId) return;
    setBusy(true);
    setError(null);
    try {
      await api.taskExtras.addDependency(taskId, addId);
      setAddId("");
      await load();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Failed to add dependency");
    } finally {
      setBusy(false);
    }
  }

  async function handleRemove(depId: string) {
    setBusy(true);
    setError(null);
    try {
      await api.taskExtras.removeDependency(taskId, depId);
      setDeps(prev => prev.filter(d => d.id !== depId));
    } catch (e) {
      setError(e instanceof Error ? e.message : "Failed to remove dependency");
    } finally {
      setBusy(false);
    }
  }

  const existingDepIds = new Set(deps.map(d => d.depends_on_task_id));
  const candidates = allTasks.filter(t => t.id !== taskId && !existingDepIds.has(t.id));

  return (
    <div className="space-y-2">
      <h5 className="text-xs font-semibold text-ps-label uppercase tracking-wide">Blocked By</h5>
      {error && <p className="text-xs text-state-problem">{error}</p>}
      {loading ? (
        <LoadingRegion label="Loading dependencies"><SkeletonText lines={2} /></LoadingRegion>
      ) : deps.length === 0 ? (
        <p className="text-xs text-ps-hint">No dependencies</p>
      ) : (
        <div className="space-y-1.5">
          {deps.map(d => (
            <div key={d.id} className="flex items-center justify-between gap-2 bg-ps-bg border border-ps-border rounded-lg px-3 py-2">
              <span className="text-xs text-ps-body line-clamp-1">
                {d.depends_on_title ?? titleMap.get(d.depends_on_task_id) ?? d.depends_on_task_id}
              </span>
              {mayWriteTasks && (
                <Button variant="plain" size="none" spinner={false}
                  onClick={() => handleRemove(d.id)}
                  disabled={busy}
                  className="p-0.5 rounded text-ps-hint hover:text-state-problem shrink-0"
                  title="Remove dependency"
                >
                  <X size={12} />
                </Button>
              )}
            </div>
          ))}
        </div>
      )}
      {mayWriteTasks && (
        <div className="flex gap-2">
          <EntityLookup ariaLabel="Add a blocking task"
            className="flex-1"
            size="sm"
            items={candidates}
            value={addId}
            onChange={setAddId}
            getId={t => t.id}
            getLabel={t => t.title}
            placeholder="Add a blocking task…"
            searchPlaceholder="Search tasks…"
            clearable
          />
          <Button variant="plain" size="none" spinner={false}
            onClick={handleAdd}
            disabled={!addId || busy}
            className="px-3 py-1.5 text-xs border border-brand-light bg-white text-brand hover:bg-brand-surface rounded-lg font-medium disabled:opacity-50"
          >
            Add
          </Button>
        </div>
      )}
    </div>
  );
}

// ── Detail Side Panel ─────────────────────────────────────────────────────

interface DetailPanelProps {
  task: Task | null;
  clients: Client[];
  teamMembers: FirmUser[];
  allTasks: Task[];
  /** The moves the server's status machine allows from each status; null while unread, when every move is offered and the
   *  server refuses the ones it will not make, in words. */
  transitions: Record<string, string[]> | null;
  onClose: () => void;
  onUpdated: (task: Task) => void;
}

function DetailPanel({ task, clients, teamMembers, allTasks, transitions, onClose, onUpdated }: DetailPanelProps) {
  const mayWriteTasks = usePermissions().can("task", "write");
  const [editing, setEditing] = useState(false);
  // FOCUS FOLLOWS THE SWITCH (found in a browser, 23-11-2026). Edit replaces the view with the form and removes the very button that was
  // pressed; Cancel and Save do the reverse. Focus used to be left on nothing each time, so the next Tab started from the top of the
  // document. It goes to the Title box on the way in and back to Edit on the way out.
  const titleRef = useRef<HTMLInputElement>(null);
  const editRef = useRef<HTMLButtonElement>(null);
  const hasEdited = useRef(false);
  useEffect(() => {
    if (editing) { hasEdited.current = true; titleRef.current?.focus(); }
    else if (hasEdited.current) editRef.current?.focus();
  }, [editing]);
  const [form, setForm] = useState<Partial<Task>>({});
  const [saving, setSaving] = useState(false);
  const [saveError, setSaveError] = useState<string | null>(null);
  // The save below sends a blank due date as "clear the due date", so text that is not a date read as blank would have taken a task's
  // deadline off it with nothing said; it is refused in the date's own sentence instead (frontend_ux-19). The box is on the page only
  // while the task is being edited, and a box that goes away takes its problem with it.
  const dates = useDateProblems();

  useEffect(() => {
    if (task) { setForm(task); setEditing(false); setSaveError(null); }
  }, [task]);

  if (!task) return null;

  const clientName = clients.find(c => c.id === task.client_id)?.client_name ?? task.client_name ?? "—";
  const assignee = assigneeName(task.assignee_id, teamMembers);
  const overdue = isOverdue(task.due_date, task.status);

  async function handleSave() {
    if (!task) return;
    if (dates.first) { dates.refuseWith(setSaveError); return; }
    setSaving(true);
    setSaveError(null);
    try {
      await updateTask(task.id, {
        title: form.title,
        description: form.description,
        priority: form.priority,
        status: form.status,
        due_date: form.due_date ?? "",
        client_id: form.client_id,
        assignee_id: form.assignee_id ?? "",
      });
      onUpdated({ ...task, ...form } as Task);
      setEditing(false);
    } catch (e) {
      // The panel stays open with what was typed, and says why. This used to close on a save the database had refused.
      setSaveError(e instanceof Error ? e.message : "The task was not saved.");
    } finally {
      setSaving(false);
    }
  }

  // The statuses this task may be saved as: the one it has, and the moves the server allows from it.
  const statusChoices = (Object.keys(STATUS_LABEL) as TaskStatus[]).filter(
    s => s === task.status || !transitions || (transitions[task.status] ?? []).includes(s));

  return (
    // The shared side sheet (POST-A-130): named, modal, Tab kept inside, Escape closes it, focus given back to the task's row. Its close
    // (Escape, a click beside it, its ×) is held while the task is being saved. Edit sits at the top of the sheet, under its name: a
    // button does not belong inside a heading.
    <Drawer open widthClass="sm:max-w-sm" ariaLabel="Task Detail" onClose={() => { if (!saving) onClose(); }}
      title={<span className="font-sans">Task Detail</span>}>
        {!editing && mayWriteTasks && (
          <div className="flex justify-end px-5 pt-3">
            <button ref={editRef}
              onClick={() => setEditing(true)}
              className="px-3 py-1.5 text-xs border border-brand-light bg-white text-brand hover:bg-brand-surface rounded-lg font-medium"
            >
              Edit
            </button>
          </div>
        )}

        <div className="p-5 space-y-5">
          {editing ? (
            /* Edit mode */
            <div className="space-y-4">
              <div>
                <label className="block text-xs font-medium text-ps-label mb-1">Title</label>
                <input aria-label="Title" ref={titleRef}
                  value={form.title ?? ""}
                  onChange={e => setForm(f => ({ ...f, title: e.target.value }))}
                  className="w-full border border-ps-border-strong rounded-lg px-3 py-2 text-sm outline-none focus:border-brand"
                />
              </div>
              <div>
                <label className="block text-xs font-medium text-ps-label mb-1">Client</label>
                <ClientLookup ariaLabel="Client"
                  clients={clients}
                  value={form.client_id ?? ""}
                  onChange={id => setForm(f => ({ ...f, client_id: id }))}
                />
              </div>
              <div>
                <label className="block text-xs font-medium text-ps-label mb-1">Assign To</label>
                <EntityLookup ariaLabel="Assign To"
                  items={offeredPeople(teamMembers, form.assignee_id)}
                  value={form.assignee_id ?? ""}
                  onChange={id => setForm(f => ({ ...f, assignee_id: id }))}
                  getId={m => m.id}
                  getLabel={m => m.full_name ?? m.email ?? ""}
                  getSearchFields={m => [m.full_name ?? "", m.email ?? ""]}
                  placeholder="Unassigned"
                  searchPlaceholder="Search team members…"
                  clearable
                />
              </div>
              <div className="grid grid-cols-2 gap-3 max-sm:grid-cols-1">
                <div>
                  <label className="block text-xs font-medium text-ps-label mb-1">Priority</label>
                  <select aria-label="Priority"
                    value={form.priority ?? "medium"}
                    onChange={e => setForm(f => ({ ...f, priority: e.target.value as TaskPriority }))}
                    className="w-full border border-ps-border-strong rounded-lg px-3 py-2 text-sm outline-none focus:border-brand"
                  >
                    {(["low","medium","high","critical"] as TaskPriority[]).map(p => (
                      <option key={p} value={p}>{p.charAt(0).toUpperCase() + p.slice(1)}</option>
                    ))}
                  </select>
                </div>
                <div>
                  <label className="block text-xs font-medium text-ps-label mb-1">Status</label>
                  <select aria-label="Status"
                    value={form.status ?? "todo"}
                    onChange={e => setForm(f => ({ ...f, status: e.target.value as TaskStatus }))}
                    className="w-full border border-ps-border-strong rounded-lg px-3 py-2 text-sm outline-none focus:border-brand"
                  >
                    {statusChoices.map(s => (
                      <option key={s} value={s}>{STATUS_LABEL[s]}</option>
                    ))}
                  </select>
                </div>
              </div>
              <div>
                <label className="block text-xs font-medium text-ps-label mb-1">Due Date</label>
                <DateInput
                  aria-label="Due date"
                  value={form.due_date ?? ""}
                  onChange={v => setForm(f => ({ ...f, due_date: v }))}
                  onStateChange={dates.watch("due", "Due date")}
                  className="w-full border border-ps-border-strong rounded-lg px-3 py-2 text-sm outline-none focus:border-brand"
                />
              </div>
              <div>
                <label className="block text-xs font-medium text-ps-label mb-1">Description</label>
                <textarea aria-label="Description"
                  rows={3}
                  value={form.description ?? ""}
                  onChange={e => setForm(f => ({ ...f, description: e.target.value }))}
                  className="w-full border border-ps-border-strong rounded-lg px-3 py-2 text-sm outline-none focus:border-brand resize-none"
                />
              </div>
              {saveError && <Callout tone="problem">{saveError}</Callout>}
              <div className="flex gap-2 pt-1">
                <button disabled={saving}
                  onClick={() => { setForm(task); setSaveError(null); setEditing(false); }}
                  className="flex-1 border border-ps-border-strong rounded-lg px-3 py-2 text-sm text-ps-body hover:bg-ps-bg"
                >
                  Cancel
                </button>
                <Button variant="plain" size="none"
                  onClick={handleSave}
                  disabled={saving}
                  className="flex-1 bg-gold text-brand-dark rounded-lg px-3 py-2 text-sm hover:bg-gold-hover disabled:opacity-60"
                >
                  {saving ? "Saving…" : "Save"}
                </Button>
              </div>
            </div>
          ) : (
            /* View mode */
            <>
              <div>
                <h4 className="text-base font-semibold text-ps-ink leading-tight">{task.title}</h4>
                {task.description && (
                  <p className="text-sm text-ps-label mt-2 leading-relaxed">{task.description}</p>
                )}
              </div>

              <div className="flex flex-wrap gap-2">
                <span className={`text-xs px-2.5 py-1 rounded-full font-medium ${PRIORITY_BADGE[task.priority]}`}>
                  {task.priority.charAt(0).toUpperCase() + task.priority.slice(1)} Priority
                </span>
                <span className={`text-xs px-2.5 py-1 rounded-full font-medium ${STATUS_BADGE[task.status]}`}>
                  {STATUS_LABEL[task.status]}
                </span>
                {overdue && (
                  <span className="text-xs px-2.5 py-1 rounded-full font-medium bg-state-problem-surface text-state-problem flex items-center gap-1">
                    <AlertTriangle size={10} /> Overdue
                  </span>
                )}
              </div>

              <div className="space-y-3">
                <Row label="Client" value={clientName} />
                <Row label="Assignee" value={assignee ?? "Unassigned"} />
                <Row label="Due Date" value={fmt(task.due_date)} highlight={overdue} />
                <Row label="Created" value={fmt(task.created_at)} />
              </div>

              <DependenciesSection taskId={task.id} allTasks={allTasks} />
              <ChecklistSection taskId={task.id} />
              <RecordPapers kind="task" recordId={task.id} />
              <CommentsSection taskId={task.id} teamMembers={teamMembers} />
            </>
          )}
        </div>
    </Drawer>
  );
}

function Row({ label, value, highlight }: { label: string; value: string; highlight?: boolean }) {
  return (
    <div className="flex items-start justify-between gap-4">
      <span className="text-xs text-ps-label shrink-0 pt-0.5">{label}</span>
      <span className={`text-sm font-medium text-right ${highlight ? "text-state-problem" : "text-ps-ink"}`}>{value}</span>
    </div>
  );
}

// ── Main Page ──────────────────────────────────────────────────────────────

// Generous, not enforced — but a ceiling either way, so whether it was reached
// has to be visible. See loadAll().
const TASK_FETCH_LIMIT = 1000;

export default function TasksPage() {
  const { can } = usePermissions();
  const mayWriteTasks = can("task", "write");
  const mayDeleteTasks = can("task", "delete");
  const [tasks, setTasks] = useState<Task[]>([]);
  const [tasksCapped, setTasksCapped] = useState(false);
  const [clients, setClients] = useState<Client[]>([]);
  const [teamMembers, setTeamMembers] = useState<FirmUser[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [modalOpen, setModalOpen] = useState(false);

  // Detail panel
  const [detailTask, setDetailTask] = useState<Task | null>(null);

  // What the server said when it refused a move, a delete or a bulk action. A change is shown at once and put back by a
  // re-read when it is refused, so the sentence is what tells the person why the row came back.
  const [actionError, setActionError] = useState<string | null>(null);
  const [view, setView] = useState<"list" | "board">("list");
  // The server's status machine; null until read (or if it could not be), when every move is offered.
  const [transitions, setTransitions] = useState<Record<string, string[]> | null>(null);

  // True once the list on screen has failed to refresh under a painted one, which stays up and says so.
  const [refreshFailed, setRefreshFailed] = useState(false);
  const { paintedFrom, read: readPainted } = usePaintedList();
  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    setRefreshFailed(false);
    // The tasks as they were last read are drawn at once and the real read always follows (POST-A-124); any change this tab makes empties what was remembered.
    let latest = true; // a read overtaken by a later one leaves the flag to it
    try {
      const outcome = await readPainted(["tasks"], async () => {
        const [taskWindow, clientList, memberList] = await Promise.all([
          // Raised from 200 → 1000: the DataTable paginates client-side, so the old
          // 200-row ceiling silently hid tasks. Fetch the full working set and let
          // the table handle search/sort/filter/pagination in-browser.
          //
          // The ceiling is still a ceiling. A firm past it gets a table whose
          // "of N" is the CAP, not the truth, and nothing on screen says so —
          // which is how a task goes missing without anyone noticing. Detected
          // below and stated, the way the Relationships registry already does it.
          getTasksWindow({ limit: TASK_FETCH_LIMIT }),
          getClients(),
          getTeamMembers().catch(() => [] as FirmUser[]),
        ]);
        // Enrich tasks with client names and assignee info
        // The database's answer (one row more than the window was asked for), not a
        // guess from the window being full: a firm with exactly this many tasks is
        // not told there may be more.
        const taskList = taskWindow.tasks;
        const clientMap = new Map(clientList.map(c => [c.id, c.client_name]));
        const enriched = taskList.map(t => ({
          ...t,
          client_name: clientMap.get(t.client_id) ?? t.client_name,
          assignee_name: assigneeName(t.assignee_id, memberList) ?? undefined,
        }));
        return { tasks: enriched, capped: taskWindow.hasMore, clients: clientList, members: memberList };
      }, (last) => {
        setTasks(last.tasks);
        setTasksCapped(last.capped);
        setClients(last.clients);
        setTeamMembers(last.members);
        setLoading(false);
      });
      latest = outcome.latest;
      if (!latest) return;
      if (outcome.error) {
        if (outcome.painted) setRefreshFailed(true);
        else setError(outcome.error instanceof Error ? outcome.error.message : "Failed to load tasks");
      }
    } finally {
      if (latest) setLoading(false);
    }
  }, [readPainted]);

  useEffect(() => { load(); }, [load]);

  // POST-A-588: the open task is kept in the address as ?task=<id>, so a task opened in a new tab, reloaded or pasted opens its
  // panel. Read once the list has been read; a task the list does not hold is said, never opened silently or not at all.
  const missingTask = useCallback(() => tasksCapped
    ? `The task this address names is not among the first ${TASK_FETCH_LIMIT.toLocaleString("en-IN")} tasks shown here, or it was deleted, so it is not open.`
    : "The task this address names is not in this list: it was deleted, or it is not one you can see. Nothing is open.", [tasksCapped]);
  // A list painted from the last read may not hold a task made since, so a task is not called missing until the current one is in.
  const taskAddressMiss = usePanelAddress("task", {
    ready: !loading && !error && paintedFrom === null, rows: tasks, openId: detailTask?.id ?? null, open: setDetailTask, missing: missingTask,
  });
  useEffect(() => { getStatusTransitions().then(setTransitions).catch(() => setTransitions(null)); }, []);

  // Summary stats
  const stats = useMemo(() => {
    return {
      total: tasks.length,
      pending: tasks.filter(t => t.status === "todo").length,
      in_progress: tasks.filter(t => t.status === "in_progress").length,
      completed: tasks.filter(t => t.status === "completed").length,
      overdue: tasks.filter(t => isOverdue(t.due_date, t.status)).length,
    };
  }, [tasks]);

  function handleSaved(task: Task) {
    const client = clients.find(c => c.id === task.client_id);
    setTasks(prev => [{
      ...task,
      client_name: client?.client_name ?? task.client_name,
      assignee_name: assigneeName(task.assignee_id, teamMembers) ?? undefined,
    }, ...prev]);
  }

  function handleUpdated(updated: Task) {
    setTasks(prev => prev.map(t => t.id === updated.id ? updated : t));
    setDetailTask(updated);
  }

  const handleDelete = useCallback(async (id: string) => {
    setActionError(null);
    setTasks(prev => prev.filter(t => t.id !== id));
    setDetailTask(prev => (prev?.id === id ? null : prev));
    try {
      await deleteTask(id);
    } catch (e) {
      setActionError(e instanceof Error ? e.message : "The task was not deleted.");
      load();
    }
  }, [load]);

  async function handleMove(id: string, status: TaskStatus) {
    setActionError(null);
    setTasks(prev => prev.map(t => t.id === id ? { ...t, status } : t));
    try {
      await updateTaskStatus(id, status);
    } catch (e) {
      setActionError(e instanceof Error ? e.message : "The status was not changed.");
      load();
    }
  }

  // What happened to a bulk action, in words: how many went and, for the ones that did not, the server's first reason.
  const reportBulk = useCallback((verb: string, outcomes: PromiseSettledResult<void>[]) => {
    const refused = outcomes.filter((o): o is PromiseRejectedResult => o.status === "rejected");
    if (!refused.length) return;
    const first = refused[0].reason instanceof Error ? refused[0].reason.message : "the request failed";
    setActionError(`${refused.length} of ${outcomes.length} ${refused.length === 1 ? "was" : "were"} not ${verb}: ${first}`);
  }, []);

  // Bulk "mark complete" over the DataTable's selected rows (reuses updateTaskStatus). A task goes through the server's
  // status machine like any other move, so one that is not yet in progress or in review is refused, and said so.
  const handleBulkComplete = useCallback(async (rows: Task[]) => {
    setActionError(null);
    const ids = rows.map(r => r.id);
    setTasks(prev => prev.map(t => ids.includes(t.id) ? { ...t, status: "completed" as TaskStatus } : t));
    const outcomes = await Promise.allSettled(ids.map(id => updateTaskStatus(id, "completed")));
    reportBulk("completed", outcomes);
    if (outcomes.some(o => o.status === "rejected")) load();
  }, [load, reportBulk]);

  // Bulk delete over the DataTable's selected rows (reuses deleteTask; confirm handled by DataTable).
  const handleBulkDelete = useCallback(async (rows: Task[]) => {
    setActionError(null);
    const ids = rows.map(r => r.id);
    setTasks(prev => prev.filter(t => !ids.includes(t.id)));
    setDetailTask(prev => (prev && ids.includes(prev.id) ? null : prev));
    const outcomes = await Promise.allSettled(ids.map(id => deleteTask(id)));
    reportBulk("deleted", outcomes);
    if (outcomes.some(o => o.status === "rejected")) load();
  }, [load, reportBulk]);

  // ── DataTable columns ──────────────────────────────────────────────────────
  const columns: Column<Task>[] = useMemo(() => [
    {
      key: "title", header: "Task", accessor: (t) => t.title,
      searchable: true, sortable: true, sticky: true, hideable: false,
      render: (t) => (
        <div>
          <span className="font-medium text-ps-ink line-clamp-1">{t.title}</span>
          {t.description && (
            <span className="block text-xs text-ps-hint mt-0.5 line-clamp-1">{t.description}</span>
          )}
        </div>
      ),
    },
    // Description is searchable + exportable but hidden as its own column by default
    // (it already appears as a subtitle under the task title).
    {
      key: "description", header: "Description", accessor: (t) => t.description ?? "",
      searchable: true, defaultHidden: true,
      render: (t) => <span className="text-xs text-ps-label">{t.description || "—"}</span>,
    },
    {
      key: "client_name", header: "Client", accessor: (t) => t.client_name ?? "",
      searchable: true, sortable: true,
      render: (t) => <span className="whitespace-nowrap text-ps-label">{t.client_name ?? "—"}</span>,
    },
    {
      key: "assignee", header: "Assignee", accessor: (t) => t.assignee_name ?? "",
      searchable: true, sortable: true,
      render: (t) => (
        <span className="whitespace-nowrap text-ps-label">
          {t.assignee_name ?? <span className="text-ps-hint">Unassigned</span>}
        </span>
      ),
    },
    {
      key: "priority", header: "Priority",
      // Numeric accessor so sorting orders by severity (critical→low), not alphabetically.
      accessor: (t) => PRIORITY_ORDER[t.priority] ?? 0, sortable: true,
      exportValue: (t) => t.priority,
      render: (t) => (
        <span className={`text-xs px-2 py-0.5 rounded-full font-medium ${PRIORITY_BADGE[t.priority]}`}>
          {t.priority.charAt(0).toUpperCase() + t.priority.slice(1)}
        </span>
      ),
    },
    {
      key: "status", header: "Status", accessor: (t) => t.status, sortable: true,
      exportValue: (t) => STATUS_LABEL[t.status],
      render: (t) => (
        <span className={`text-xs px-2 py-0.5 rounded-full font-medium ${STATUS_BADGE[t.status]}`}>
          {STATUS_LABEL[t.status]}
        </span>
      ),
    },
    {
      key: "due_date", header: "Due Date", accessor: (t) => t.due_date ?? "", sortable: true,
      exportValue: (t) => t.due_date ?? "",
      render: (t) => {
        const overdue = isOverdue(t.due_date, t.status);
        return t.due_date ? (
          <span className={`flex items-center gap-1 whitespace-nowrap text-xs ${overdue ? "text-state-problem font-medium" : "text-ps-label"}`}>
            {overdue ? <AlertTriangle size={11} /> : <Clock size={11} />}
            {fmt(t.due_date)}
          </span>
        ) : <span className="text-ps-hint">—</span>;
      },
    },
    {
      key: "created_at", header: "Created", accessor: (t) => t.created_at, sortable: true, defaultHidden: true,
      exportValue: (t) => t.created_at,
      render: (t) => <span className="whitespace-nowrap text-xs text-ps-label">{fmt(t.created_at)}</span>,
    },
  ], []);

  // ── DataTable filters (preserve status / priority / assignee / client) ───────
  const filters: FilterDef<Task>[] = useMemo(() => {
    const defs: FilterDef<Task>[] = [
      {
        key: "status", label: "Status", type: "select", accessor: (t) => t.status,
        options: (Object.keys(STATUS_LABEL) as TaskStatus[]).map(s => ({ value: s, label: STATUS_LABEL[s] })),
      },
      {
        key: "priority", label: "Priority", type: "select", accessor: (t) => t.priority,
        options: (["critical","high","medium","low"] as TaskPriority[]).map(p => ({
          value: p, label: p.charAt(0).toUpperCase() + p.slice(1),
        })),
      },
    ];
    // Assignee filter only when the firm has team members (matches prior behaviour).
    if (teamMembers.length > 0) {
      defs.push({
        key: "assignee_id", label: "Assignee", type: "select", accessor: (t) => t.assignee_id ?? "",
        // Whoever may be given work, and whoever has left with a task here still in their name: those are the ones to find.
        options: teamMembers.filter(m => m.can_be_given_work || tasks.some(t => t.assignee_id === m.id))
          .map(m => ({ value: m.id, label: m.full_name ?? m.email ?? m.id })),
      });
    }
    defs.push({
      key: "client_id", label: "Client", type: "select", accessor: (t) => t.client_id,
      options: clients.map(c => ({ value: c.id, label: c.client_name })),
    });
    return defs;
  }, [teamMembers, clients, tasks]);

  // ── DataTable bulk actions ───────────────────────────────────────────────────
  const bulkActions: BulkAction<Task>[] = useMemo(() => [
    ...(mayWriteTasks ? [{
      id: "complete", label: "Mark complete", icon: <CheckSquare size={13} />,
      run: handleBulkComplete,
    }] : []),
    ...(mayDeleteTasks ? [{
      id: "delete", label: "Delete", icon: <Trash2 size={13} />, variant: "danger" as const,
      confirm: "Delete the selected tasks? This cannot be undone.",
      run: handleBulkDelete,
    }] : []),
  ], [handleBulkComplete, handleBulkDelete, mayWriteTasks, mayDeleteTasks]);

  return (
    <div className="p-4 sm:p-6 h-full flex flex-col min-h-0">
      {/* Header */}
      <PageHeader
        title="Tasks"
        subtitle={loading ? "\u00a0" : `${tasks.length} task${tasks.length !== 1 ? "s" : ""}`}
        actions={
          <div className="flex items-center gap-2">
            <button
              onClick={load}
              className="p-2 rounded-lg border border-ps-border hover:bg-ps-bg text-ps-label"
              title="Refresh"
            >
              <RefreshCw size={15} className={loading ? "animate-spin" : ""} />
            </button>
            {mayWriteTasks && (
              <button
                onClick={() => setModalOpen(true)}
                className="flex items-center gap-2 px-4 py-2 bg-gold text-brand-dark text-sm rounded-lg hover:bg-gold-hover transition-colors"
              >
                <Plus size={16} /> New Task
              </button>
            )}
          </div>
        }
        className="mb-5"
      />

      {/* Summary cards */}
      <div className="grid grid-cols-2 sm:grid-cols-5 gap-3 mb-5">
        <SummaryCard label="Total" value={stats.total} />
        <SummaryCard label="Pending" value={stats.pending} />
        <SummaryCard label="In Progress" value={stats.in_progress} tone="working" />
        <SummaryCard label="Completed" value={stats.completed} tone="ready" />
        <SummaryCard label="Overdue" value={stats.overdue} tone="problem" />
      </div>

      {/* The ceiling was reached, so the table below is a PREFIX of the tasks
          and its "of N" is the cap. Said out loud rather than left for someone
          to discover by missing a task. */}
      {tasksCapped && (
        <div className="rounded-lg border border-state-attention-border bg-state-attention-surface px-3 py-2 text-xs text-state-attention">
          Showing the first {TASK_FETCH_LIMIT.toLocaleString("en-IN")} tasks. More
          exist that are not shown here, and the counts above cover these only.
          Narrow by client, status or assignee to see the rest.
        </div>
      )}

      {actionError && <Callout tone="problem">{actionError}</Callout>}
      {taskAddressMiss && <Callout tone="attention">{taskAddressMiss}</Callout>}

      {/* List or board (POST-A-199): the same tasks, the board a column per status with a "Move to" choice per card. */}
      <div role="group" aria-label="Show the tasks as" className="inline-flex rounded-lg border border-ps-border bg-white p-0.5 text-xs">
        {(["list", "board"] as const).map((v) => (
          <button key={v} type="button" aria-pressed={view === v} onClick={() => setView(v)}
            className={`rounded-md px-3 py-1 ${view === v ? "bg-brand text-white" : "text-ps-body hover:bg-ps-bg"}`}>
            {v === "list" ? "List" : "Board"}
          </button>
        ))}
      </div>

      {view === "board" && (
        <TaskBoard tasks={tasks} statuses={Object.keys(STATUS_LABEL) as TaskStatus[]} statusLabel={STATUS_LABEL}
          transitions={transitions} mayMove={mayWriteTasks} onMove={handleMove} onOpen={(t) => setDetailTask(t)}
          clientName={(id) => clients.find((c) => c.id === id)?.client_name ?? "—"} />
      )}

      <PaintedListNote from={paintedFrom} failed={refreshFailed} className="mb-2" />
      {/* Task list — shared DataTable (global search, sort, filters, pagination, export, prefs) */}
      {view === "list" && <DataTable
        data={tasks}
        columns={columns}
        filters={filters}
        getRowId={(t) => t.id}
        loading={loading}
        error={error}
        onRetry={load}
        onRefresh={load}
        searchPlaceholder="Search by title, description, client, or assignee…"
        initialSort={{ key: "due_date", dir: "asc" }}
        bulkActions={bulkActions}
        exportFilename="tasks"
        persistKey="tasks.list"
        emptyTitle="No tasks found"
        emptyDescription="A task is one piece of work with a due date and, usually, a client and an owner."
        emptyAction={
          <EmptyStateActions>
            <EmptyStateAction requires={["task", "write"]} icon={<Plus size={14} />} label="New Task"
              onClick={() => setModalOpen(true)} />
          </EmptyStateActions>
        }
        onRowClick={(t) => setDetailTask(t)}
        // POST-A-588: a row carries its task's address, so a middle-click or a Ctrl-click opens the task in a new tab.
        rowHref={(t) => taskHref(t.id)}
        rowActions={(t) => (
          <div className="flex items-center justify-end gap-1">
            <button
              onClick={() => setDetailTask(t)}
              className="p-1 rounded text-ps-hint hover:text-link"
              title="View details"
            >
              <ChevronRight size={14} />
            </button>
            {mayDeleteTasks && (
              <Button variant="plain" size="none"
                onClick={() => handleDelete(t.id)}
                className="p-1 rounded text-ps-hint hover:text-state-problem"
                title="Delete"
              >
                <Trash2 size={13} />
              </Button>
            )}
          </div>
        )}
      />}

      {/* Move quick-action row (for the currently-open task) */}
      {detailTask && mayWriteTasks && (
        <div className="mt-3 flex flex-wrap items-center gap-2 text-xs text-ps-label">
          <span>Move {detailTask.title.slice(0, 30)}{detailTask.title.length > 30 ? "…" : ""}:</span>
          {(Object.keys(STATUS_LABEL) as TaskStatus[])
            .filter(s => s !== detailTask.status && (!transitions || (transitions[detailTask.status] ?? []).includes(s)))
            .map(s => (
              <Button variant="plain" size="none"
                key={s}
                onClick={() => handleMove(detailTask.id, s)}
                className="px-2 py-1 border border-ps-border rounded-lg hover:bg-ps-bg text-ps-label hover:text-ps-ink"
              >
                {STATUS_LABEL[s]}
              </Button>
            ))
          }
        </div>
      )}

      {/* Modals */}
      <TaskFormModal
        open={modalOpen}
        onClose={() => setModalOpen(false)}
        onSaved={handleSaved}
        clients={clients}
        teamMembers={teamMembers}
      />

      <DetailPanel
        task={detailTask}
        clients={clients}
        teamMembers={teamMembers}
        allTasks={tasks}
        transitions={transitions}
        onClose={() => setDetailTask(null)}
        onUpdated={handleUpdated}
      />
    </div>
  );
}

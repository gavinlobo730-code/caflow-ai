"use client";

import { usePermissions } from "@/lib/auth/AuthContext";
import { useCallback, useEffect, useState } from "react";
import { Plus, Loader2, Check } from "lucide-react";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Badge } from "@/components/ui/badge";
import { TransactionListSkeleton } from "@/components/ui/skeleton";
import { TaskFormModal } from "@/components/TaskFormModal";
import { getTasksWindow, getTeamMembers, updateTaskStatus } from "@/lib/data/tasks";
import { getClient } from "@/lib/data/clients";
import type { Task, Client, FirmUser } from "@/lib/types";
import { formatDate } from "@/lib/services/formatting";
import { useClientNav } from "@/lib/workspace/ClientNavContext";

import { todayIstISO } from "@/lib/dates/format";
import { ListWindowNotice } from "@/components/lists/ListWindowNotice";
import { DIRECT_READ_WINDOW_MAX, windowDescription } from "@/lib/lists/window";
import { Button } from "@/components/ui/button";
/**
 * A client's tasks — and, since this change, a place to create and close them.
 *
 * This tab was read-only. Every task in the practice could be created, assigned
 * and closed from /tasks at the firm level, and a CA standing on a client's
 * page who wanted to note "chase for October bank statements" had to leave the
 * client, open the firm task screen, and pick the client back out of a
 * dropdown. The work happens here; the record of it belongs here.
 *
 * TaskFormModal is the SAME component /tasks uses, given defaultClientId — not
 * a second form. Two task forms drift, and the one that ends up missing a field
 * is whichever is edited less.
 */

const TASK_STATUS_COLORS: Record<string, string> = {
  todo: "bg-ps-muted text-ps-label",
  in_progress: "bg-state-working-surface text-state-working",
  waiting_client: "bg-state-waiting-surface text-state-waiting",
  review_required: "bg-state-attention-surface text-state-attention",
  completed: "bg-state-ready-surface text-state-ready",
};

/** Where a task can go next. Closing is one click; the rest of the lifecycle
 *  stays on the firm screen, which has the detail panel for it. */
const NEXT_STATUS: Record<string, { to: string; label: string }> = {
  todo: { to: "in_progress", label: "Start" },
  in_progress: { to: "completed", label: "Done" },
  waiting_client: { to: "in_progress", label: "Resume" },
  review_required: { to: "completed", label: "Done" },
};

export default function TasksPage() {
  const { clientId } = useClientNav();
  const mayWriteTasks = usePermissions().can("task", "write");
  const [tasks, setTasks] = useState<Task[]>([]);
  // The list is a WINDOW (soonest due first); `hasMore` is read from the
  // database, and "Show more" widens the window.
  const [limit, setLimit] = useState(100);
  const [hasMore, setHasMore] = useState(false);
  const [client, setClient] = useState<Client | null>(null);
  const [teamMembers, setTeamMembers] = useState<FirmUser[]>([]);
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [modalOpen, setModalOpen] = useState(false);
  const [busy, setBusy] = useState<string | null>(null);

  const today = todayIstISO();

  const load = useCallback(() => {
    if (!clientId || clientId === "_placeholder") return;
    setLoading(true);
    Promise.all([
      getTasksWindow({ clientId, limit }),
      // The modal needs the client record (it lists clients) and the team (to
      // assign). Both are small and independent, so they load beside the tasks
      // rather than on first open, where the CA would wait for them.
      getClient(clientId).catch(() => null),
      getTeamMembers().catch(() => [] as FirmUser[]),
    ])
      .then(([w, c, m]) => { setTasks(w.tasks); setHasMore(w.hasMore); setClient(c); setTeamMembers(m); setLoadError(null); })
      .catch((e) => { setTasks([]); setHasMore(false); setLoadError(e instanceof Error ? e.message : "Couldn't load tasks."); })
      .finally(() => setLoading(false));
  }, [clientId, limit]);

  useEffect(load, [load]);

  const advance = useCallback(async (task: Task) => {
    const next = NEXT_STATUS[task.status];
    if (!next) return;
    setBusy(task.id);
    setLoadError(null);
    try {
      await updateTaskStatus(task.id, next.to);
      // Optimism would be wrong here: a status change that RLS refused would
      // stay on screen looking done. Re-read instead.
      const fresh = await getTasksWindow({ clientId, limit });
      setTasks(fresh.tasks);
      setHasMore(fresh.hasMore);
    } catch (e) {
      setLoadError(e instanceof Error ? e.message : "Couldn't update the task.");
    } finally {
      setBusy(null);
    }
  }, [clientId, limit]);

  const open = tasks.filter((t) => t.status !== "completed").length;

  return (
    <div className="p-4 sm:p-6 max-w-4xl mx-auto">
      <Card>
        <CardHeader className="pb-3 flex flex-row items-center justify-between space-y-0">
          <CardTitle className="text-sm">
            Tasks {loading ? "…" : hasMore ? `(${open} open among the first ${tasks.length})` : `(${open} open of ${tasks.length})`}
          </CardTitle>
          {mayWriteTasks && (
            <button
              onClick={() => setModalOpen(true)}
              className="flex items-center gap-1.5 text-xs px-2.5 py-1.5 bg-gold text-brand-dark rounded-lg hover:bg-gold-hover"
            >
              <Plus size={13} /> New task
            </button>
          )}
        </CardHeader>
        <CardContent>
          {loading ? (
            <TransactionListSkeleton rows={4} />
          ) : (
            <>
              {loadError && (
                <div className="mb-3 text-center py-3">
                  <p className="text-sm text-state-problem font-medium">{loadError}</p>
                  <button onClick={load} className="mt-2 text-xs px-3 py-1.5 border border-ps-border rounded-lg hover:bg-ps-bg text-ps-body">
                    Retry
                  </button>
                </div>
              )}
              {tasks.length === 0 && !loadError ? (
                <p className="text-sm text-ps-hint text-center py-8">No tasks for this client</p>
              ) : (
                <div className="divide-y divide-ps-border">
                  {tasks.map((t) => {
                    const next = NEXT_STATUS[t.status];
                    return (
                      // On a phone the words have the width to themselves and the date, the stage and the button stand under them.
                      <div key={t.id} className="flex flex-wrap items-center gap-x-4 gap-y-1.5 py-3 sm:flex-nowrap">
                        <div className="min-w-0 basis-full break-words sm:flex-1 sm:basis-0">
                          <p className="text-sm font-medium text-ps-ink">{t.title}</p>
                          {t.description && (
                            <p className="text-xs text-ps-label mt-0.5">{t.description}</p>
                          )}
                        </div>
                        {t.due_date && (
                          <p
                            className={`text-xs shrink-0 ${
                              t.due_date < today && t.status !== "completed"
                                ? "text-state-problem font-medium"
                                : "text-ps-label"
                            }`}
                          >
                            {formatDate(t.due_date)}
                          </p>
                        )}
                        <Badge
                          className={`text-xs shrink-0 ${TASK_STATUS_COLORS[t.status] ?? "bg-ps-muted text-ps-label"}`}
                        >
                          {t.status.replace(/_/g, " ")}
                        </Badge>
                        {next && mayWriteTasks && (
                          <Button variant="plain" size="none"
                            onClick={() => advance(t)}
                            disabled={busy === t.id}
                            className="shrink-0 flex items-center gap-1 text-2xs border border-ps-border rounded-md px-2 py-1 text-ps-label hover:bg-ps-muted disabled:opacity-50"
                          >
                            {busy === t.id
                              ? <Loader2 size={11} className="animate-spin" />
                              : <Check size={11} />}
                            {next.label}
                          </Button>
                        )}
                      </div>
                    );
                  })}
                </div>
              )}
              <ListWindowNotice
                hasMore={hasMore}
                what={windowDescription(tasks.length, "tasks", "first", "soonest due first")}
                limit={limit}
                maxLimit={DIRECT_READ_WINDOW_MAX}
                onShowMore={setLimit}
                elsewhere="All of this client's tasks are on the firm Tasks screen."
              />
            </>
          )}
        </CardContent>
      </Card>

      <TaskFormModal
        open={modalOpen}
        onClose={() => setModalOpen(false)}
        onSaved={(t) => { setTasks((prev) => [t, ...prev]); setModalOpen(false); }}
        clients={client ? [client] : []}
        teamMembers={teamMembers}
        defaultClientId={clientId}
      />
    </div>
  );
}

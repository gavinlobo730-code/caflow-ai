"use client";

import type { Task, TaskStatus } from "@/lib/types";
import { formatDate } from "@/lib/dates/format";
import { Select } from "@/components/ui/field";

/** The Tasks screen as a board (POST-A-199): a column per status, a card per task. A card moves by its "Move to" choice, which
 *  offers only the moves the server's transition rule allows from where the task is (`GET /api/tasks/transitions`), so a move that
 *  is not allowed is never offered; the server asks the rule again on the save and the screen says its answer if it refuses. A
 *  choice rather than dragging, so a card moves by keyboard and on a phone. The tasks are the list's own, so the board shows what
 *  the list's filters and window hold. */
export function TaskBoard({ tasks, statuses, statusLabel, transitions, clientName, mayMove, onMove, onOpen }: {
  tasks: Task[];
  statuses: TaskStatus[];
  statusLabel: Record<TaskStatus, string>;
  transitions: Record<string, string[]> | null;
  clientName: (clientId: string | null | undefined) => string;
  /** Moving a task asks `task` `write`; the board is read by everybody who may read tasks. */
  mayMove: boolean;
  onMove: (id: string, status: TaskStatus) => void;
  onOpen: (task: Task) => void;
}) {
  return (
    <div className="grid gap-3 md:grid-cols-3 xl:grid-cols-5" aria-label="Tasks by status">
      {statuses.map((status) => {
        const column = tasks.filter((t) => t.status === status);
        return (
          <section key={status} aria-label={statusLabel[status]} className="rounded-xl border border-ps-border bg-ps-bg p-2">
            <h3 className="flex items-center justify-between px-1 pb-2 text-xs font-semibold text-ps-ink">
              {statusLabel[status]}
              <span className="rounded-full bg-white px-2 py-0.5 text-3xs font-medium text-ps-label">{column.length}</span>
            </h3>
            <ul className="space-y-2">
              {column.map((t) => {
                const moves = (transitions?.[t.status] ?? []).filter((s): s is TaskStatus => s in statusLabel);
                return (
                  <li key={t.id} className="rounded-lg border border-ps-border bg-white p-2.5 shadow-sm">
                    <button type="button" onClick={() => onOpen(t)}
                      className="block w-full text-left text-xs font-medium text-ps-ink hover:text-link">
                      {t.title}
                    </button>
                    <p className="mt-1 text-3xs text-ps-label">
                      {clientName(t.client_id)}{t.due_date ? ` · due ${formatDate(t.due_date)}` : ""}
                    </p>
                    {mayMove && moves.length > 0 && (
                      <Select aria-label={`Move ${t.title} to`} value=""
                        onChange={(e) => { if (e.target.value) onMove(t.id, e.target.value as TaskStatus); }}
                        size="sm" className="mt-2 text-ps-body pl-2 py-1 text-3xs">
                        <option value="">Move to…</option>
                        {moves.map((s) => <option key={s} value={s}>{statusLabel[s]}</option>)}
                      </Select>
                    )}
                  </li>
                );
              })}
            </ul>
          </section>
        );
      })}
    </div>
  );
}

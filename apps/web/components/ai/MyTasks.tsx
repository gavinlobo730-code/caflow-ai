"use client";

import { useState } from "react";
import Link from "next/link";
import { ListChecks, Check } from "lucide-react";
import { api } from "@/lib/api";
import { Button } from "@/components/ui/button";
import { formatDate } from "@/lib/dates/format";
import { failureSentence } from "@/lib/api/failureSentence";
import { LoadingRegion, SkeletonText } from "@/components/ui/skeleton";

/** One of the person's open tasks, numbered as the general AI is given it (POST-A-677). The server builds the list; the AI is
 *  given it with each client replaced by a placeholder, and this screen shows it with the names, for the person only. */
export interface MyTask {
  ref: string;
  id: string;
  title: string;
  client_id: string | null;
  client_name: string | null;
  due_date: string | null;
  status: string;
  status_words: string;
  priority: string | null;
}

/** A change to one task the AI proposed, which happens only when the person confirms it, through the Tasks screen's own
 *  update (which asks every rule again). */
export interface ProposedTaskChange {
  task_id: string;
  ref: string;
  label: string;
  field: "status" | "due_date";
  from: string | null;
  to: string;
  sentence: string;
}

/** The person's open tasks beside the chat, folded away until opened. A list that could not be read says so. */
export function MyTasksPanel({ tasks, leftOut, error }: { tasks: MyTask[] | null; leftOut: number; error: string | null }) {
  const count = tasks?.length ?? 0;
  return (
    <details className="border-b border-ps-border bg-white px-4 sm:px-6 py-2 max-sm:px-4">
      <summary className="cursor-pointer text-xs font-medium text-ps-ink">
        <ListChecks size={13} className="mr-1.5 inline-block align-[-2px] text-ps-label" aria-hidden="true" />
        Your open tasks{tasks ? ` (${count}${leftOut ? ` of ${count + leftOut}` : ""})` : ""}
        <span className="ml-1.5 font-normal text-ps-label">· the AI is given these with no client&apos;s name</span>
      </summary>
      <div className="mx-auto mt-2 max-w-3xl">
        {error ? (
          <p className="text-xs text-state-problem">{error}</p>
        ) : tasks === null ? (
          <LoadingRegion label="Reading your tasks"><SkeletonText lines={2} /></LoadingRegion>
        ) : count === 0 ? (
          <p className="text-xs text-ps-label">You have no open task assigned to you. Tasks are given out on the Tasks screen.</p>
        ) : (
          <ul className="divide-y divide-ps-border">
            {tasks.map((t) => (
              <li key={t.id} className="flex flex-wrap items-baseline gap-x-2 gap-y-0.5 py-1.5 text-xs">
                <span className="w-7 shrink-0 font-semibold text-ps-label">{t.ref}</span>
                <span className="min-w-0 flex-1 text-ps-ink">{t.title}{t.client_name ? <span className="text-ps-label"> · {t.client_name}</span> : null}</span>
                {/* On a phone the day and the status take their own line under the title, so the title is not squeezed. */}
                <span className="text-ps-label max-sm:basis-full max-sm:pl-9">{t.due_date ? `due ${formatDate(t.due_date)}` : "no due day"} · {t.status_words}</span>
              </li>
            ))}
          </ul>
        )}
        {leftOut > 0 && (
          <p className="mt-1 text-3xs text-ps-label">The AI is given the {count} due soonest. <Link href="/tasks" className="text-brand underline underline-offset-2">All your tasks</Link></p>
        )}
      </div>
    </details>
  );
}

/** The AI's proposed change to one task, with Confirm. Nothing changes until the person presses it. */
export function ProposedTaskChangeCard({ change, onApplied }: { change: ProposedTaskChange; onApplied: () => void }) {
  const [state, setState] = useState<"idle" | "busy" | "done" | "dismissed">("idle");
  const [error, setError] = useState<string | null>(null);
  if (state === "dismissed") return null;
  const confirm = async () => {
    setState("busy");
    setError(null);
    try {
      const res = (await api.tasks.update(change.task_id, { [change.field]: change.to })) as { success?: boolean; error?: string | null };
      if (res && res.success === false) throw new Error(res.error || "the task was not changed.");
      setState("done");
      onApplied();
    } catch (e) {
      setState("idle");
      setError(`The task was not changed: ${failureSentence(e, "the request failed.", "write")}`);
    }
  };
  return (
    <div className="mt-2 rounded-lg border border-ps-border bg-ps-bg px-3 py-2 text-xs" role="group" aria-label="Proposed change to a task">
      <p className="text-ps-ink"><span className="font-medium">Proposed:</span> {change.sentence}</p>
      {state === "done" ? (
        <p className="mt-1.5 flex items-center gap-1 font-medium text-state-ready"><Check size={12} aria-hidden="true" />Done. The task is changed.</p>
      ) : (
        <div className="mt-1.5 flex flex-wrap items-center gap-2">
          <Button size="sm" disabled={state === "busy"} onClick={() => confirm()}>Confirm</Button>
          <Button size="sm" variant="outline" disabled={state === "busy"} onClick={() => setState("dismissed")}>Not now</Button>
          <span className="text-3xs text-ps-label">Nothing changes until you confirm.</span>
        </div>
      )}
      {error && <p role="alert" className="mt-1.5 text-state-problem">{error}</p>}
    </div>
  );
}

"use client";

import { useEffect, useState } from "react";
import { Trash2 } from "lucide-react";
import { api, type TaskChecklist, type TaskComment } from "@/lib/api";
import { arrayOrEmpty, objectOrNull } from "@/lib/api/shape";
import { formatDateTime } from "@/lib/dates/format";
import { usePermissions } from "@/lib/auth/AuthContext";
import type { FirmUser } from "@/lib/types";
import { offeredPeople } from "@/lib/team/people";
import { Button } from "@/components/ui/button";
import { EntityLookup } from "@/components/lookups/EntityLookup";
import { LoadingRegion, SkeletonText } from "@/components/ui/skeleton";

/** Every checklist answer the server gives is the whole replayed checklist; read it, or say why not. */
function readChecklist(res: { success: boolean; data?: unknown; error?: string | null }): TaskChecklist | string {
  const d = objectOrNull<TaskChecklist>(res.data);
  if (!res.success || !d) return res.error || "The checklist could not be read.";
  return { items: arrayOrEmpty(d.items), done: Number(d.done ?? 0), total: Number(d.total ?? 0),
    ...(d.obligation && typeof d.obligation.note === "string" ? { obligation: { moved: Boolean(d.obligation.moved), note: d.obligation.note } } : {}) };
}

/** A task's checklist (POST-A-199): items added, ticked and removed through the server, which keeps each step on the task's
 *  timeline and answers the replayed list; the count done of the total is the server's. */
export function ChecklistSection({ taskId }: { taskId: string }) {
  const { can } = usePermissions();
  const mayWrite = can("task", "write");
  const [list, setList] = useState<TaskChecklist | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [title, setTitle] = useState("");
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    let live = true;
    api.taskExtras.checklist(taskId).then((res) => {
      if (!live) return;
      const out = readChecklist(res);
      if (typeof out === "string") setError(out); else setList(out);
    }).catch((e) => { if (live) setError(e instanceof Error ? e.message : "The checklist could not be read."); });
    return () => { live = false; };
  }, [taskId]);

  async function act(call: () => Promise<{ success: boolean; data?: unknown; error?: string | null }>) {
    setBusy(true); setError(null);
    try {
      const out = readChecklist(await call());
      if (typeof out === "string") { setError(out); return false; }
      setList(out);
      return true;
    } catch (e) {
      setError(e instanceof Error ? e.message : "The checklist could not be saved.");
      return false;
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="space-y-2">
      <h5 className="text-xs font-semibold uppercase tracking-wide text-ps-label">
        Checklist{list && list.total > 0 ? ` · ${list.done} of ${list.total} done` : ""}
      </h5>
      {list?.obligation && (
        <p role="status" className={`text-xs ${list.obligation.moved ? "text-state-ready" : "text-state-attention"}`}>{list.obligation.note}</p>
      )}
      {error && <p role="alert" className="text-xs text-state-problem">{error}</p>}
      {!list && !error && <LoadingRegion label="Loading the checklist"><SkeletonText lines={2} /></LoadingRegion>}
      {list && (list.items ?? []).length === 0 && (
        <p className="text-xs text-ps-hint">Add the steps this task needs; each is ticked as it is done.</p>
      )}
      {list && (list.items ?? []).length > 0 && (
        <ul className="space-y-1.5">
          {list.items.map((i) => (
            <li key={i.item_id} className="flex items-start gap-2 rounded-lg border border-ps-border bg-ps-bg px-3 py-2">
              <input type="checkbox" className="mt-0.5" checked={i.done} disabled={!mayWrite || busy}
                aria-label={`${i.title}: ${i.done ? "done" : "not done"}`}
                onChange={(e) => act(() => api.taskExtras.tickChecklistItem(taskId, i.item_id, e.target.checked))} />
              <span className="min-w-0 flex-1 text-xs text-ps-body">
                <span className={i.done ? "line-through text-ps-label" : ""}>{i.title}</span>
                {i.done && i.ticked_by && (
                  <span className="block text-3xs text-ps-hint">Ticked by {i.ticked_by}{i.ticked_at ? `, ${formatDateTime(i.ticked_at)}` : ""}</span>
                )}
              </span>
              {mayWrite && (
                <Button variant="plain" size="none" spinner={false} disabled={busy} title="Remove this item"
                  aria-label={`Remove ${i.title}`}
                  onClick={() => act(() => api.taskExtras.removeChecklistItem(taskId, i.item_id))}
                  className="shrink-0 rounded p-0.5 text-ps-hint hover:text-state-problem">
                  <Trash2 size={12} />
                </Button>
              )}
            </li>
          ))}
        </ul>
      )}
      {mayWrite && (
        <form className="flex gap-2" onSubmit={async (e) => {
          e.preventDefault();
          if (await act(() => api.taskExtras.addChecklistItem(taskId, title))) setTitle("");
        }}>
          <input aria-label="New checklist item" value={title} onChange={(e) => setTitle(e.target.value)} maxLength={300}
            placeholder="Add a checklist item…"
            className="min-w-0 flex-1 rounded-lg border border-ps-border-strong px-3 py-1.5 text-xs outline-none focus:border-brand" />
          <Button type="submit" variant="plain" size="none" spinner={false} disabled={!title.trim() || busy}
            className="rounded-lg border border-brand-light bg-white px-3 py-1.5 text-xs font-medium text-brand hover:bg-brand-surface disabled:opacity-50">
            Add
          </Button>
        </form>
      )}
    </div>
  );
}

/** A task's comments (POST-A-199), oldest first. A mention is chosen from the firm's team, never typed as a name the server would
 *  have to guess at; the server asks each member mentioned can open the task's client, and tells them in the bell. */
export function CommentsSection({ taskId, teamMembers }: { taskId: string; teamMembers: FirmUser[] }) {
  const [comments, setComments] = useState<TaskComment[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [body, setBody] = useState("");
  const [mentions, setMentions] = useState<string[]>([]);
  const [pick, setPick] = useState("");
  const [busy, setBusy] = useState(false);
  // A member the team list does not hold (it failed to load, or they have left) is "a team member", never a raw id.
  const nameOf = (id: string) => {
    const m = teamMembers.find((t) => t.id === id);
    return m ? (m.full_name ?? m.email ?? "a team member") : "a team member";
  };

  useEffect(() => {
    let live = true;
    api.taskExtras.comments(taskId).then((res) => {
      if (!live) return;
      const d = objectOrNull<{ comments: TaskComment[] }>(res.data);
      if (!res.success || !d) { setError(res.error || "The comments could not be read."); return; }
      setComments(arrayOrEmpty(d.comments));
    }).catch((e) => { if (live) setError(e instanceof Error ? e.message : "The comments could not be read."); });
    return () => { live = false; };
  }, [taskId]);

  async function send() {
    setBusy(true); setError(null);
    try {
      const res = await api.taskExtras.addComment(taskId, body, mentions);
      const c = objectOrNull<{ comment: TaskComment | null }>(res.data)?.comment ?? null;
      if (!res.success || !c) { setError(res.error || "The comment could not be saved."); return; }
      setComments((prev) => [...(prev ?? []), c]);
      setBody(""); setMentions([]);
    } catch (e) {
      setError(e instanceof Error ? e.message : "The comment could not be saved.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="space-y-2">
      <h5 className="text-xs font-semibold uppercase tracking-wide text-ps-label">Comments</h5>
      {!comments && !error && <LoadingRegion label="Loading the comments"><SkeletonText lines={2} /></LoadingRegion>}
      {comments && comments.length > 0 && (
        <ul className="space-y-2">
          {comments.map((c) => (
            <li key={c.id} className="rounded-lg border border-ps-border bg-white px-3 py-2 text-xs">
              <p className="text-3xs text-ps-hint">{c.author_name ?? "A colleague"}{c.created_at ? ` · ${formatDateTime(c.created_at)}` : ""}</p>
              <p className="mt-0.5 whitespace-pre-wrap break-words text-ps-body">{c.body}</p>
              {c.mentions.length > 0 && (
                <p className="mt-1 text-3xs text-ps-label">Mentioned: {c.mentions.map(nameOf).join(", ")}</p>
              )}
            </li>
          ))}
        </ul>
      )}
      <textarea aria-label="New comment" value={body} onChange={(e) => setBody(e.target.value)} maxLength={4000} rows={3}
        placeholder="Write a comment…"
        className="w-full rounded-lg border border-ps-border-strong px-3 py-2 text-xs outline-none focus:border-brand" />
      <div className="flex flex-wrap items-center gap-2">
        <EntityLookup ariaLabel="Mention a team member" className="min-w-0 flex-1" size="sm"
          items={offeredPeople(teamMembers).filter((m) => !mentions.includes(m.id))} value={pick}
          onChange={(id) => { if (id) { setMentions((m) => [...m, id]); setBody((b) => `${b}${b && !b.endsWith(" ") ? " " : ""}@${nameOf(id)} `); } setPick(""); }}
          getId={(m) => m.id} getLabel={(m) => m.full_name ?? m.email ?? m.id}
          placeholder="Mention someone…" searchPlaceholder="Search the team…" clearable />
        <Button variant="plain" size="none" spinner={false} disabled={!body.trim() || busy} onClick={send}
          className="rounded-lg bg-gold px-3 py-1.5 text-xs font-medium text-brand-dark hover:bg-gold-hover disabled:opacity-50">
          Comment
        </Button>
      </div>
      {mentions.length > 0 && (
        <p className="text-3xs text-ps-label">
          Will notify: {mentions.map((id) => (
            <button key={id} type="button" className="mr-1 rounded bg-ps-bg px-1.5 py-0.5 hover:text-state-problem"
              aria-label={`Do not notify ${nameOf(id)}`} onClick={() => setMentions((m) => m.filter((x) => x !== id))}>
              {nameOf(id)} ×
            </button>
          ))}
        </p>
      )}
      {error && <p role="alert" className="text-xs text-state-problem">{error}</p>}
    </div>
  );
}

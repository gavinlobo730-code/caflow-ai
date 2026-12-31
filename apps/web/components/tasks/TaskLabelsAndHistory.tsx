"use client";

import { useEffect, useRef, useState } from "react";
import { X } from "lucide-react";
import { api, type TaskEvent, type TaskTag } from "@/lib/api";
import { arrayOrEmpty, objectOrNull } from "@/lib/api/shape";
import { usePermissions } from "@/lib/auth/AuthContext";
import { formatDateTime } from "@/lib/dates/format";
import { whatHappened } from "@/lib/tasks/taskHistory";
import type { FirmUser } from "@/lib/types";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/field";
import { LoadingRegion, SkeletonText } from "@/components/ui/skeleton";

const said = (e: unknown, otherwise: string) => (e instanceof Error && e.message ? e.message : otherwise);

/** The labels on a task (POST-A-162): added and taken off through the server, which keeps them in small letters and each once. */
export function LabelsSection({ taskId }: { taskId: string }) {
  const mayWrite = usePermissions().can("task", "write");
  const [tags, setTags] = useState<TaskTag[] | null>(null);
  const [typed, setTyped] = useState("");
  const [error, setError] = useState("");
  const [saving, setSaving] = useState(false);
  const busy = useRef(false);

  async function read(): Promise<void> {
    const res = await api.taskExtras.tags(taskId);
    if (!res.success) throw new Error(res.error || "The labels could not be read.");
    setTags(arrayOrEmpty<TaskTag>(objectOrNull<{ tags: unknown }>(res.data)?.tags));
  }
  useEffect(() => {
    let live = true;
    api.taskExtras.tags(taskId)
      .then((res) => { if (!live) return; if (res.success) setTags(arrayOrEmpty<TaskTag>(objectOrNull<{ tags: unknown }>(res.data)?.tags)); else setError(res.error || "The labels could not be read."); })
      .catch((e) => { if (live) setError(said(e, "The labels could not be read.")); });
    return () => { live = false; };
  }, [taskId]);

  async function change(call: () => Promise<{ success: boolean; error?: string | null }>): Promise<boolean> {
    if (busy.current) return false;
    busy.current = true;
    setSaving(true);
    setError("");
    try {
      const res = await call();
      if (!res.success) { setError(res.error || "The label was not saved."); return false; }
      await read();
      return true;
    } catch (e) { setError(said(e, "The label was not saved.")); return false; } finally { busy.current = false; setSaving(false); }
  }

  return (
    <div className="space-y-2">
      <p className="text-xs font-semibold text-ps-ink">Labels</p>
      <div className="flex flex-wrap gap-1.5">
        {(tags ?? []).map((t) => (
          <span key={t.tag} className="inline-flex items-center gap-1 rounded-full bg-ps-muted px-2 py-0.5 text-2xs text-ps-body">
            {t.tag}
            {mayWrite && <button type="button" disabled={saving} aria-label={`Remove the label ${t.tag}`} onClick={() => void change(() => api.taskExtras.removeTag(taskId, t.tag))}><X size={10} /></button>}
          </span>
        ))}
        {tags?.length === 0 && <span className="text-2xs text-ps-hint">None</span>}
      </div>
      {mayWrite && (
        <form className="flex gap-2" onSubmit={async (e) => {
          e.preventDefault();
          const tag = typed.trim();
          if (tag && await change(() => api.taskExtras.addTag(taskId, tag))) setTyped("");
        }}>
          <Input size="sm" aria-label="New label" value={typed} maxLength={40} onChange={(e) => setTyped(e.target.value)} placeholder="Add a label" className="flex-1" />
          <Button type="submit" variant="secondary" size="sm" disabled={saving || !typed.trim()}>Add</Button>
        </form>
      )}
      {error && <p role="alert" className="text-xs text-state-problem">{error}</p>}
    </div>
  );
}

/** What has happened to a task, newest first, read when it is opened. */
export function HistorySection({ taskId, teamMembers }: { taskId: string; teamMembers: FirmUser[] }) {
  const [open, setOpen] = useState(false);
  const [events, setEvents] = useState<TaskEvent[] | null>(null);
  const [error, setError] = useState("");
  useEffect(() => {
    if (!open) return;
    let live = true;
    api.taskExtras.timeline(taskId)
      .then((res) => { if (!live) return; if (res.success) { setEvents(arrayOrEmpty<TaskEvent>(objectOrNull<{ events: unknown }>(res.data)?.events)); setError(""); } else setError(res.error || "The history could not be read."); })
      .catch((e) => { if (live) setError(said(e, "The history could not be read.")); });
    return () => { live = false; };
  }, [open, taskId]);
  return (
    <div className="space-y-2">
      <button type="button" aria-expanded={open} onClick={() => setOpen((o) => !o)} className="text-xs font-semibold text-ps-ink underline">{open ? "Hide the history" : "Show the history"}</button>
      {open && error && <p role="alert" className="text-xs text-state-problem">{error}</p>}
      {open && !events && !error && <LoadingRegion label="Loading the history"><SkeletonText lines={3} /></LoadingRegion>}
      {open && events && (events.length === 0
        ? <p className="text-2xs text-ps-hint">Nothing is recorded yet.</p>
        : (
          <ul className="space-y-1 text-2xs text-ps-label">
            {events.map((e) => <li key={e.id}>{formatDateTime(e.created_at)}: {whatHappened(e, teamMembers)}{e.actor_name ? `, by ${e.actor_name}` : ""}</li>)}
          </ul>
        ))}
    </div>
  );
}

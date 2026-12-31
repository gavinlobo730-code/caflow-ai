"use client";

/** One workflow run (POST-A-162): what each step did, what failed and why, with a way to stop a run that is still going and to say a failure is dealt with. */
import { useCallback, useEffect, useRef, useState } from "react";
import { api, type WorkflowRun } from "@/lib/api";
import { objectWithLists } from "@/lib/api/shape";
import { usePermissions } from "@/lib/auth/AuthContext";
import { formatDateTime } from "@/lib/dates/format";
import { Button } from "@/components/ui/button";
import { Callout } from "@/components/ui/callout";
import { Modal } from "@/components/ui/modal";
import { LoadingRegion, SkeletonText } from "@/components/ui/skeleton";

type Write = () => Promise<{ success: boolean; error?: string | null }>;
const ENDED = ["completed", "failed", "cancelled"];
const words = (v: string | null | undefined) => (v ?? "").replace(/_/g, " ");
const said = (e: unknown, otherwise: string) => (e instanceof Error && e.message ? e.message : otherwise);

export function WorkflowRunDialog({ id, onChanged, onClose }: { id: string; onChanged: () => void; onClose: () => void }) {
  const mayWrite = usePermissions().can("task", "write");
  const [run, setRun] = useState<WorkflowRun | null>(null);
  const [error, setError] = useState("");
  const [saving, setSaving] = useState(false);
  const busy = useRef(false);

  const load = useCallback(async () => {
    try {
      const res = await api.workflowEngine.getInstance(id);
      if (!res.success || !res.data) { setError(res.error || "This run could not be read."); return; }
      setRun(objectWithLists<WorkflowRun>(res.data, "action_logs", "failures"));
    } catch (e) { setError(said(e, "This run could not be read.")); }
  }, [id]);
  useEffect(() => { void load(); }, [load]);

  async function act(call: Write, otherwise: string) {
    if (busy.current) return;
    busy.current = true;
    setSaving(true);
    setError("");
    try {
      const res = await call();
      if (!res.success) { setError(res.error || otherwise); return; }
      await load();
      onChanged();
    } catch (e) { setError(said(e, otherwise)); } finally { busy.current = false; setSaving(false); }
  }

  return (
    <Modal title="Workflow run" note={run ? `${words(run.status)}, started ${formatDateTime(run.started_at)}` : undefined} maxWidthClass="max-w-lg" onClose={() => { if (!saving) onClose(); }}>
      <div className="space-y-4 text-xs">
        {error && <Callout tone="problem">{error}</Callout>}
        {!run && !error && <LoadingRegion label="Loading the run"><SkeletonText lines={4} /></LoadingRegion>}
        {run && (
          <>
            {run.failures.length > 0 && (
              <section className="space-y-2">
                <h3 className="font-semibold text-ps-ink">What failed</h3>
                {run.failures.map((f) => (
                  <div key={f.id} className="flex items-start justify-between gap-3 rounded-lg border border-ps-border p-3">
                    <p><span className="font-medium">{f.step_name || "A step"}</span>: {f.error_message}<span className="block text-2xs text-ps-hint">{formatDateTime(f.created_at)}</span></p>
                    {f.resolved ? <span className="shrink-0 text-state-ready">Dealt with</span>
                      : mayWrite && <Button variant="plain" size="none" disabled={saving} className="shrink-0 underline disabled:opacity-50" onClick={() => act(() => api.workflowEngine.resolveFailure(f.id), "That was not saved.")}>Mark as dealt with</Button>}
                  </div>
                ))}
              </section>
            )}
            <section className="space-y-1">
              <h3 className="font-semibold text-ps-ink">Steps</h3>
              {run.action_logs.length === 0 && <p className="text-ps-hint">The first step has not run yet.</p>}
              <ol className="space-y-1">
                {run.action_logs.map((s) => (
                  <li key={s.id} className="flex justify-between gap-3 border-b border-ps-border py-1">
                    <span>{s.step_name || words(s.action_type)}{s.error_message ? <span className="block text-state-problem">{s.error_message}</span> : null}</span>
                    <span className="shrink-0 text-ps-label">{words(s.status)}</span>
                  </li>
                ))}
              </ol>
            </section>
          </>
        )}
      </div>
      <div className="mt-4 flex justify-end gap-2">
        {run && mayWrite && !ENDED.includes(run.status) && (
          <Button variant="secondary" size="sm" disabled={saving} onClick={() => act(() => api.workflowEngine.cancelInstance(id), "The run was not stopped.")}>Stop this run</Button>
        )}
        <Button size="sm" disabled={saving} onClick={onClose}>Close</Button>
      </div>
    </Modal>
  );
}

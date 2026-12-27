"use client";

/**
 * The stages an obligation is worked in at this firm, and when its task is made (POST-A-206, migration 927).
 *
 * Working an obligation makes a task whose checklist is its stages. The words were the product's for every firm, and the task was made only by a press.
 * Here a Partner writes the firm's own stages for a kind of obligation, or for every kind that has no list, and may have the task made some days before the
 * due date. The server says whose words each kind has and what taking them away gives back; a task already made keeps its checklist.
 */
import { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import { ArrowDown, ArrowUp, ChevronLeft, ListChecks, Plus, Trash2 } from "lucide-react";
import { ReadOnlyNotice, useMayChange } from "@/components/settings/ChangePart";
import { api } from "@/lib/api/index";
import { moved, readObligationStages, sameStages, toSend, whenMade, type ObligationKind, type ObligationStages } from "@/lib/practice/obligationStages";
import { Button } from "@/components/ui/button";
import { Callout } from "@/components/ui/callout";
import { Input } from "@/components/ui/field";
import { Modal } from "@/components/ui/modal";
import { pageFrameClass } from "@/components/ui/page-frame";
import { PageHeader } from "@/components/ui/page-header";
import { LoadingRegion, Skeleton } from "@/components/ui/skeleton";

export default function ObligationStagesPage() {
  const mayChange = useMayChange("settings", "write");
  const [data, setData] = useState<ObligationStages | null>(null);
  const [error, setError] = useState("");
  const [editing, setEditing] = useState<ObligationKind | null>(null);

  const load = useCallback(async () => {
    try {
      const res = await api.complianceOps.stages();
      const read = res?.success ? readObligationStages(res.data) : null;
      if (!read) throw new Error(res?.error || "The stages could not be read.");
      setData(read); setError("");
    } catch (e) {
      setError(e instanceof Error ? e.message : "The stages could not be read.");
    }
  }, []);
  useEffect(() => { load(); }, [load]);

  return (
    <div className={pageFrameClass("data", "space-y-4")}>
      <Link href="/settings" className="inline-flex items-center gap-1 text-xs text-ps-label hover:text-ps-body">
        <ChevronLeft size={13} /> Settings
      </Link>
      <PageHeader icon={<ListChecks size={17} className="text-brand" />} title="Obligation stages"
        subtitle="The steps your team works a return or a deposit through, and when its task is made. A task already made keeps its own list." />
      <ReadOnlyNotice resource="settings" action="write" page="Obligation stages" />
      {error && <Callout tone="problem">{error} <button type="button" onClick={load} className="underline">Try again</button></Callout>}
      {!data && !error ? (
        <LoadingRegion label="Reading the stages"><Skeleton className="h-60 w-full" /></LoadingRegion>
      ) : data && (
        <div className="bg-white rounded-xl border border-ps-border overflow-x-auto shadow-sm">
          <table className="w-full text-xs">
            <thead>
              <tr className="text-left text-ps-label border-b border-ps-border bg-ps-bg">
                <th className="py-2 px-4 font-medium">Obligation</th>
                <th className="py-2 pr-4 font-medium">Stages</th>
                <th className="py-2 pr-4 font-medium">When its task is made</th>
                {mayChange && <th className="py-2 pr-4 font-medium"><span className="sr-only">Change</span></th>}
              </tr>
            </thead>
            <tbody>
              {data.kinds.map((k) => (
                <tr key={k.obligation_type} className="border-b border-ps-border/60 align-top">
                  <td className="py-2 px-4 text-ps-ink font-medium">{k.name}</td>
                  <td className="py-2 pr-4 text-ps-body">
                    {k.stages.join(" → ")}
                    <span className="block text-3xs text-ps-hint">{k.own_stages ? "Your own" : "As supplied"}</span>
                  </td>
                  <td className="py-2 pr-4 text-ps-body">{whenMade(k)}</td>
                  {mayChange && (
                    <td className="py-2 pr-4 text-right">
                      <button type="button" className="text-link hover:underline" aria-label={`Change ${k.name}`} onClick={() => setEditing(k)}>Change</button>
                    </td>
                  )}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {editing && data && (
        <StagesDialog key={editing.obligation_type} kind={editing} limits={data} onClose={() => setEditing(null)}
          onSaved={() => { setEditing(null); load(); }} />
      )}
    </div>
  );
}

function StagesDialog({ kind, limits, onClose, onSaved }: { kind: ObligationKind; limits: ObligationStages; onClose: () => void; onSaved: () => void }) {
  const [stages, setStages] = useState<string[]>(kind.stages);
  const [byItself, setByItself] = useState(kind.make_task_days_before != null);
  const [days, setDays] = useState(String(kind.make_task_days_before ?? 7));
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");
  const asSupplied = sameStages(stages, kind.stages_without_own);

  async function save() {
    const n = byItself ? Number(days) : null;
    if (n != null && (!/^\d+$/.test(days.trim()) || n < 1 || n > limits.max_days)) { setError(`Enter the days as a whole number from 1 to ${limits.max_days}.`); return; }
    setSaving(true); setError("");
    try {
      const res = await api.complianceOps.saveStages(kind.obligation_type, toSend(kind, stages, n));
      if (!res?.success) throw new Error(res?.error || "The stages were not saved.");
      onSaved();
    } catch (e) {
      setError(e instanceof Error ? e.message : "The stages were not saved.");
    } finally {
      setSaving(false);
    }
  }

  return (
    <Modal title={kind.name} note="Your team ticks these in order. Ticking the last one sends the obligation for review." onClose={() => { if (!saving) onClose(); }} maxWidthClass="max-w-lg"
      footer={<div className="flex justify-end gap-2">
        <Button variant="outline" size="sm" onClick={onClose} disabled={saving}>Cancel</Button>
        <Button size="sm" onClick={save} disabled={saving}>{saving ? "Saving…" : "Save"}</Button>
      </div>}>
      <div className="space-y-4">
        <ol className="space-y-2">
          {stages.map((s, i) => (
            <li key={i} className="flex items-center gap-1.5">
              <span className="w-5 text-right text-xs text-ps-hint tabular-nums">{i + 1}</span>
              <Input value={s} maxLength={limits.max_stage_chars} aria-label={`Stage ${i + 1}`}
                onChange={(e) => setStages((all) => all.map((x, j) => (j === i ? e.target.value : x)))} />
              <Button variant="ghost" size="icon" aria-label={`Move stage ${i + 1} up`} disabled={i === 0} onClick={() => setStages((all) => moved(all, i, -1))}><ArrowUp size={14} /></Button>
              <Button variant="ghost" size="icon" aria-label={`Move stage ${i + 1} down`} disabled={i === stages.length - 1} onClick={() => setStages((all) => moved(all, i, 1))}><ArrowDown size={14} /></Button>
              <Button variant="ghost" size="icon" aria-label={`Take stage ${i + 1} out`} disabled={stages.length === 1} onClick={() => setStages((all) => all.filter((_, j) => j !== i))}><Trash2 size={14} /></Button>
            </li>
          ))}
        </ol>
        <div className="flex flex-wrap items-center gap-3 text-xs">
          <button type="button" className="inline-flex items-center gap-1 text-link hover:underline disabled:opacity-50" disabled={stages.length >= limits.max_stages}
            onClick={() => setStages((all) => [...all, ""])}><Plus size={13} /> Add a stage</button>
          {!asSupplied && <button type="button" className="text-link hover:underline" onClick={() => setStages(kind.stages_without_own)}>Go back to the stages as supplied</button>}
        </div>
        <div className="border-t border-ps-border pt-3 space-y-2">
          <label className="flex items-start gap-2 text-sm text-ps-ink">
            <input type="checkbox" className="mt-1" checked={byItself} onChange={(e) => setByItself(e.target.checked)} />
            <span>Make the task by itself before the due date
              <span className="block text-xs text-ps-label">Made in the nightly run, for an obligation with a preparer, who is told. An obligation that has ever had a task is left alone.</span>
            </span>
          </label>
          {byItself && (
            <label className="flex items-center gap-2 text-sm text-ps-body pl-6">
              <Input className="w-20" inputMode="numeric" value={days} aria-label="Days before the due date" onChange={(e) => { setDays(e.target.value); setError(""); }} /> days before the due date
            </label>
          )}
        </div>
        {error && <p role="alert" className="text-sm text-state-problem">{error}</p>}
      </div>
    </Modal>
  );
}

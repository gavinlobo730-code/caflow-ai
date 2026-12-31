"use client";

/**
 * How a person or company is connected to others (POST-A-162): a company's owners and the ones it owns, a person's family and partners. Recorded, and one
 * recorded by mistake taken off. No screen could record either, so the ownership map and the related-party note had nothing to read.
 */
import { useRef, useState } from "react";
import Link from "next/link";
import { api } from "@/lib/api";
import { usePermissions } from "@/lib/auth/AuthContext";
import { formatDate } from "@/lib/dates/format";
import { useDateProblems } from "@/lib/dates/useDateProblems";
import { bpsFromPercentInput } from "@/lib/money/rupeeInput";
import { LINK_KINDS, linkWords, type Link as EntityLink, type LinkTable } from "@/lib/relationships/links";
import { useEntityRegister } from "@/lib/relationships/useEntityRegister";
import { Button } from "@/components/ui/button";
import { Callout } from "@/components/ui/callout";
import { confirmDialog } from "@/components/ui/confirm-dialog";
import { DateInput } from "@/components/ui/date-input";
import { Input, Select } from "@/components/ui/field";
import { EmptyState } from "@/components/ui/states";
import { EntityLookup } from "@/components/lookups/EntityLookup";

type Entity = { id: string; full_name: string; entity_type: string; pan: string | null };
type Write = () => Promise<{ success: boolean; error?: string | null }>;
const EMPTY = { other: "", kind: "", percent: "", from: "" };
const said = (e: unknown, otherwise: string) => (e instanceof Error && e.message ? e.message : otherwise);

export function EntityLinks({ entityId, name, isPerson, ownership, people, onChanged }: {
  entityId: string; name: string; isPerson: boolean; ownership: EntityLink[]; people: EntityLink[]; onChanged: () => void;
}) {
  const mayWrite = usePermissions().can("client", "write");
  const [adding, setAdding] = useState(false);
  const [form, setForm] = useState(EMPTY);
  const [error, setError] = useState("");
  const [saving, setSaving] = useState(false);
  const busy = useRef(false);
  const dates = useDateProblems();
  const register = useEntityRegister<Entity>(500, adding);
  const rows = [...ownership.map((l) => ({ ...l, table: "ownership" as LinkTable })), ...people.map((l) => ({ ...l, table: "people" as LinkTable }))];
  const kind = LINK_KINDS[form.kind];

  async function send(call: Write, otherwise: string): Promise<void> {
    if (busy.current) return;
    busy.current = true;
    setSaving(true);
    setError("");
    try {
      const res = await call();
      if (!res.success) { setError(res.error || otherwise); return; }
      setForm(EMPTY);
      setAdding(false);
      onChanged();
    } catch (e) { setError(said(e, otherwise)); } finally { busy.current = false; setSaving(false); }
  }

  async function save() {
    if (dates.first) { dates.refuseWith(setError, undefined, ""); return; }
    if (!form.other || !kind) { setError("Choose who it is and how they are connected."); return; }
    const share = form.percent.trim() ? bpsFromPercentInput(form.percent) : null;
    if (form.percent.trim() && (share === null || share > 10000)) { setError("Share held: enter a percentage from 0 to 100, for example 51."); return; }
    const ends = { from_entity_id: entityId, to_entity_id: form.other, effective_from: form.from || null };
    await send(() => (kind.table === "ownership"
      ? api.relatedParties.addOwnership({ ...ends, relationship_type: form.kind as "holding", ownership_percent: share === null ? null : Number(form.percent.trim()) })
      : api.relatedParties.addLink({ ...ends, relationship_type: form.kind as "Spouse" })), "The connection was not saved.");
  }

  async function remove(row: EntityLink & { table: LinkTable }) {
    const other = row.related_entity_name ?? "the other one";
    if (!await confirmDialog({ title: "Remove this connection?", message: `"${linkWords(row, entityId)} ${other}" is taken off both. Do this only for one recorded by mistake.`, confirmLabel: "Remove" })) return;
    await send(() => (row.table === "ownership" ? api.relatedParties.removeOwnership(row.id) : api.relatedParties.removeLink(row.id)), "The connection was not removed.");
  }

  return (
    <div className="space-y-4 p-5">
      {error && <Callout tone="problem">{error}</Callout>}
      {rows.length === 0
        ? <EmptyState className="py-6" title="No connections recorded" description="Record who owns whom, or how two people are related, and the related-party note and the ownership map read it." />
        : (
          <ul className="divide-y divide-ps-border text-sm">
            {rows.map((r) => (
              <li key={r.id} className="flex flex-wrap items-center justify-between gap-3 py-2">
                <span>
                  {linkWords(r, entityId)} <Link href={`/relationships/${r.related_entity_id}`} className="text-link underline">{r.related_entity_name ?? "someone whose name could not be read"}</Link>
                  {r.ownership_percent != null && <span className="text-ps-label"> · {r.ownership_percent}% held</span>}
                  {r.effective_from && <span className="text-ps-label"> · from {formatDate(r.effective_from)}</span>}
                </span>
                {mayWrite && <Button variant="plain" size="none" disabled={saving} onClick={() => remove(r)} className="text-xs text-ps-label underline disabled:opacity-50">Remove</Button>}
              </li>
            ))}
          </ul>
        )}
      {mayWrite && !adding && <Button variant="secondary" size="sm" onClick={() => { setForm(EMPTY); setError(""); setAdding(true); }}>Add a connection</Button>}
      {mayWrite && adding && (
        <div className="space-y-3 rounded-lg border border-ps-border p-4 text-xs">
          {register.error && <Callout tone="attention">{register.error}</Callout>}
          <label className="block"><span className="mb-1 block text-ps-label">{name} is the</span>
            <Select size="sm" aria-label="How they are connected" value={form.kind} onChange={(e) => setForm((f) => ({ ...f, kind: e.target.value }))}>
              <option value="">Choose…</option>
              {Object.entries(LINK_KINDS).filter(([, k]) => k.table === "people" || !isPerson).map(([key, k]) => <option key={key} value={key}>{k.from}</option>)}
            </Select>
          </label>
          <div><span className="mb-1 block text-ps-label">Who</span>
            <EntityLookup<Entity> items={register.entities.filter((e) => e.id !== entityId)} value={form.other} onChange={(id) => setForm((f) => ({ ...f, other: id }))}
              getId={(e) => e.id} getLabel={(e) => e.full_name} getSecondary={(e) => e.entity_type} getSearchFields={(e) => [e.full_name, e.pan ?? ""]}
              placeholder={register.loading ? "Loading…" : "Choose a person or company"} searchPlaceholder="Search by name or PAN…" ariaLabel="Who" />
          </div>
          {register.window?.hasMore && (
            <p className="text-ps-hint">The first {register.window.limit} by name are listed. <button type="button" className="underline" disabled={register.moreBusy} onClick={() => register.showMore(register.window!.maxLimit)}>List more</button></p>
          )}
          <div className="grid grid-cols-2 gap-3 max-sm:grid-cols-1">
            {kind?.table === "ownership" && (
              <label className="block"><span className="mb-1 block text-ps-label">Share held, % (optional)</span>
                <Input size="sm" inputMode="decimal" value={form.percent} onChange={(e) => setForm((f) => ({ ...f, percent: e.target.value }))} /></label>
            )}
            <label className="block"><span className="mb-1 block text-ps-label">Since (optional)</span>
              <DateInput aria-label="Connected since" size="sm" value={form.from} onChange={(iso) => setForm((f) => ({ ...f, from: iso }))} onStateChange={dates.watch("from", "Since")} /></label>
          </div>
          <div className="flex justify-end gap-2">
            <Button variant="secondary" size="sm" disabled={saving} onClick={() => setAdding(false)}>Cancel</Button>
            <Button size="sm" disabled={saving} onClick={save}>{saving ? "Saving…" : "Save"}</Button>
          </div>
        </div>
      )}
    </div>
  );
}

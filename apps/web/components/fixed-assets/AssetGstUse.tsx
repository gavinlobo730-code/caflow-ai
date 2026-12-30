"use client";

/**
 * What a capital good is used for under CGST Rule 43, since when, and a change recorded with its day (POST-B-111, migration 971).
 *
 * It decides nothing: what a change comes to is on the Rule 43 working of that month's GSTR-3B, and every refusal is the server's own sentence. The latest change can be
 * taken back, which is how a mistyped day is put right; a use the asset has had from the start is corrected on the asset and is no change.
 */
import { useCallback, useEffect, useRef, useState } from "react";
import { request } from "@/lib/api";
import { usePermissions } from "@/lib/auth/AuthContext";
import { Button } from "@/components/ui/button";
import { DateInput } from "@/components/ui/date-input";
import { Input, Select } from "@/components/ui/field";
import { LoadingRegion, SkeletonText } from "@/components/ui/skeleton";
import { objectWithLists } from "@/lib/api/shape";
import { failureSentence } from "@/lib/api/failureSentence";
import { useDateProblems } from "@/lib/dates/useDateProblems";
import { formatDate, todayIstISO } from "@/lib/dates/format";
import type { Body } from "@/lib/api/contract";

type Use = "common" | "exclusively_exempt" | "exclusively_taxable";
interface Change { id: string; changed_on: string; from_use: Use; to_use: Use; credit_claimed: boolean | null; note: string | null; recorded_by: string | null }
interface Uses { use: Use | null; changes: Change[] }
interface Envelope { success: boolean; data: unknown; error?: string | null }

const WORDS: Record<Use, string> = {
  exclusively_taxable: "taxable or export supplies only",
  common: "both taxable and exempt supplies",
  exclusively_exempt: "exempt or non-business supplies only",
};
const USES = Object.keys(WORDS) as Use[];
const READ_FAILED = "What this asset is used for could not be read.";
const EMPTY = { changed_on: "", from_use: "" as Use | "", to_use: "" as Use | "", claimed: "" as "" | "yes" | "no", note: "" };

export function AssetGstUse({ assetId }: { assetId: string }) {
  const mayWriteBooks = usePermissions().can("accounting", "write");
  const [uses, setUses] = useState<Uses | null>(null);
  const [readError, setReadError] = useState<string | null>(null);
  const [open, setOpen] = useState(false);
  const [form, setForm] = useState(EMPTY);
  const [takingBack, setTakingBack] = useState(false);
  const [saving, setSaving] = useState(false);
  const busy = useRef(false);
  const [error, setError] = useState<string | null>(null);
  const [done, setDone] = useState<string | null>(null);
  const dates = useDateProblems();

  const load = useCallback(async () => {
    setReadError(null);
    try {
      const j = await request<Envelope>(`/api/fixed-assets/${encodeURIComponent(assetId)}/gst-uses`);
      const read = j.success ? objectWithLists<Uses>(j.data, "changes") : null;
      if (read) setUses(read); else setReadError(j.error || READ_FAILED);
    } catch (e) {
      setReadError(failureSentence(e, READ_FAILED));
    }
  }, [assetId]);
  useEffect(() => { void load(); }, [load]);

  /** Sends one write and shows the register as the server then has it. */
  async function send(path: string, init: RequestInit, said: string, failed: string) {
    if (busy.current) return;
    busy.current = true;
    setSaving(true);
    setError(null);
    setDone(null);
    try {
      const j = await request<Envelope>(path, init);
      const now = j.success ? objectWithLists<Uses>(j.data, "changes") : null;
      if (!now) { setError(j.error || failed); return; }
      setUses(now);
      setOpen(false);
      setTakingBack(false);
      setDone(said);
    } catch (e) {
      setError(failureSentence(e, failed));
    } finally {
      busy.current = false;
      setSaving(false);
    }
  }

  const from = uses?.use ?? form.from_use;
  const asksClaim = from === "exclusively_exempt" && form.to_use === "common";

  async function record() {
    if (dates.first) { dates.refuseWith(setError); return; }
    if (!form.changed_on) { setError("Changed on: enter the day the use changed."); return; }
    if (!from || !form.to_use) { setError("Choose what the asset was used for before, and what it is used for since."); return; }
    if (asksClaim && !form.claimed) { setError("Say whether the credit on this asset is claimed."); return; }
    await send(`/api/fixed-assets/${encodeURIComponent(assetId)}/gst-uses`, {
      method: "POST",
      body: JSON.stringify({ changed_on: form.changed_on, from_use: from, to_use: form.to_use, credit_claimed: asksClaim ? form.claimed === "yes" : null, note: form.note || null } satisfies Body<"POST /api/fixed-assets/{asset_id}/gst-uses">),
    }, "Recorded. The Rule 43 working of that month's GSTR-3B now reads it.", "The change was not recorded.");
  }

  async function takeBack(change: Change) {
    await send(`/api/fixed-assets/${encodeURIComponent(assetId)}/gst-uses/${encodeURIComponent(change.id)}`, { method: "DELETE" },
      "Taken back. The register says what it said before.", "The change was not taken back.");
  }

  function openForm() {
    setForm(EMPTY);
    setError(null);
    setDone(null);
    setTakingBack(false);
    setOpen(true);
  }

  return (
    <div className="mt-3 border-t border-ps-border pt-3 text-xs" data-testid={`asset-gst-use-${assetId}`}>
      <div className="flex items-center justify-between mb-2">
        <p className="font-medium text-ps-ink">Used for (CGST Rule 43)</p>
        {uses && !open && mayWriteBooks && <button type="button" onClick={openForm} className="text-2xs text-link hover:underline">Record a change of use</button>}
      </div>
      <p role="status" className="text-2xs text-state-ready">{done ?? ""}</p>
      {!uses && !readError && <LoadingRegion label="Reading what the asset is used for"><SkeletonText lines={2} /></LoadingRegion>}
      {readError && (
        <p role="alert" className="text-2xs text-state-problem">{readError}{" "}
          <button type="button" onClick={() => { void load(); }} className="underline">Try again</button></p>
      )}
      {uses && (
        <>
          <p className="text-2xs text-ps-body">{uses.use ? `Now: ${WORDS[uses.use]}.` : "Nobody has recorded what it is used for."}</p>
          <ul className="mt-1.5 space-y-1.5">
            {uses.changes.map((c, i) => (
              <li key={c.id} className="text-2xs text-ps-body">
                <span className="font-medium">{formatDate(c.changed_on)}</span> · {WORDS[c.from_use]} → {WORDS[c.to_use]}
                {c.credit_claimed !== null && <> · {c.credit_claimed ? "its credit is claimed" : "its credit is not claimed"}</>}
                {c.note && <> · {c.note}</>}
                <span className="text-ps-hint"> · recorded by {c.recorded_by ?? "a member no longer with the firm"}</span>
                {i === 0 && mayWriteBooks && !open && (takingBack ? (
                  <span className="ml-2">Take this change back?{" "}
                    <Button variant="link" size="none" disabled={saving} onClick={() => takeBack(c)} className="text-2xs">Yes, take it back</Button>{" "}
                    <button type="button" disabled={saving} onClick={() => setTakingBack(false)} className="underline">No</button></span>
                ) : <button type="button" onClick={() => { setTakingBack(true); setDone(null); }} className="ml-2 text-link hover:underline">Take back</button>)}
              </li>
            ))}
          </ul>
        </>
      )}
      {error && !open && <p role="alert" className="text-2xs text-state-problem">{error}</p>}
      {open && uses && (
        <div className="mt-2 grid grid-cols-2 gap-2 bg-white border border-ps-border rounded-lg p-3 max-sm:grid-cols-1">
          <label className="flex flex-col gap-1">
            <span className="text-ps-label">Changed on</span>
            <DateInput id={`asset-gst-use-on-${assetId}`} value={form.changed_on} max={todayIstISO()} notAfter={todayIstISO()}
              onChange={(v) => setForm((f) => ({ ...f, changed_on: v }))} onStateChange={dates.watch("gstUseChangedOn", "Changed on", { afterMax: true })} className="py-1.5" />
          </label>
          {uses.use === null && (
            <label className="flex flex-col gap-1">
              <span className="text-ps-label">Until then used for</span>
              <Select aria-label="Until then used for" value={form.from_use} onChange={(e) => setForm((f) => ({ ...f, from_use: e.target.value as Use | "" }))} size="sm" className="pl-2 py-1 w-auto">
                <option value="">Choose</option>{USES.map((u) => <option key={u} value={u}>{WORDS[u]}</option>)}
              </Select>
            </label>
          )}
          <label className="flex flex-col gap-1">
            <span className="text-ps-label">Since then used for</span>
            <Select aria-label="Since then used for" value={form.to_use} onChange={(e) => setForm((f) => ({ ...f, to_use: e.target.value as Use | "" }))} size="sm" className="pl-2 py-1 w-auto">
              <option value="">Choose</option>{USES.filter((u) => u !== from).map((u) => <option key={u} value={u}>{WORDS[u]}</option>)}
            </Select>
          </label>
          {asksClaim && (
            <label className="flex flex-col gap-1">
              <span className="text-ps-label">Is its credit claimed now?</span>
              <Select aria-label="Is its credit claimed now?" value={form.claimed} onChange={(e) => setForm((f) => ({ ...f, claimed: e.target.value as typeof f.claimed }))} size="sm" className="pl-2 py-1 w-auto">
                <option value="">Choose</option><option value="yes">Yes, claimed in that month&apos;s return</option><option value="no">No, or it is blocked under section 17(5)</option>
              </Select>
            </label>
          )}
          <label className="flex flex-col gap-1">
            <span className="text-ps-label">Note (optional)</span>
            <Input aria-label="Note on the change of use (optional)" maxLength={500} value={form.note} onChange={(e) => setForm((f) => ({ ...f, note: e.target.value }))} size="sm" className="px-2 py-1 w-auto" />
          </label>
          {error && <p role="alert" className="col-span-2 max-sm:col-span-1 text-2xs text-state-problem">{error}</p>}
          <div className="col-span-2 max-sm:col-span-1 flex gap-2">
            <Button variant="plain" size="none" onClick={() => record()} disabled={saving} className="px-3 py-1 bg-gold text-brand-dark rounded text-2xs disabled:opacity-50">
              {saving ? "Recording…" : "Record the change of use"}</Button>
            <button type="button" onClick={() => setOpen(false)} disabled={saving} className="px-3 py-1 border rounded text-2xs disabled:opacity-50">Cancel</button>
          </div>
        </div>
      )}
    </div>
  );
}

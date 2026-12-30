"use client";

/**
 * The days an asset worked double or triple shift, recorded a month at a time before that month is charged (POST-A-597, migration 866).
 *
 * Schedule II's lives are for single shift working, and only the classes it does not mark NESD bear more. The product's own category holds both
 * kinds, so the CA says which class the asset is; until then nothing is charged for a shift, and this says so. The server judges the class and the
 * days, and works out what they add.
 */
import { useCallback, useEffect, useRef, useState } from "react";
import { request } from "@/lib/api";
import { usePermissions } from "@/lib/auth/AuthContext";
import { formatMonthYear } from "@/lib/dates/format";
import { readDays, readExtraShift, shiftWords, type ExtraShift } from "@/lib/fixedAssets/extraShift";
import { Button } from "@/components/ui/button";
import { Input, Select } from "@/components/ui/field";
import { LoadingRegion, SkeletonText } from "@/components/ui/skeleton";
import type { Body } from "@/lib/api/contract";
type Envelope = { success: boolean; data: unknown; error?: string | null };
const saidBy = (e: unknown, otherwise: string) => (e instanceof Error && e.message ? e.message : otherwise);

export function ExtraShiftDays({ assetId, onChanged }: { assetId: string; onChanged: () => void }) {
  const mayWriteBooks = usePermissions().can("accounting", "write");
  const [shift, setShift] = useState<ExtraShift | null>(null);
  const [readError, setReadError] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [done, setDone] = useState("");
  const [saving, setSaving] = useState(false);
  const [cls, setCls] = useState("");
  const [form, setForm] = useState({ month: "", double: "", triple: "" });
  const live = useRef(true);
  useEffect(() => { live.current = true; return () => { live.current = false; }; }, []);

  const take = useCallback((data: unknown): boolean => {
    const got = readExtraShift(data);
    if (!live.current) return true;
    setShift(got);
    setReadError(got ? null : "The shift days could not be read.");
    if (got) setCls(got.extra_shift_class ?? "");
    return got !== null;
  }, []);

  const load = useCallback(async () => {
    setReadError(null);
    try {
      const j = await request<Envelope>(`/api/fixed-assets/${encodeURIComponent(assetId)}/shift-days`);
      take(j.success ? j.data : null);
    } catch (e) {
      if (live.current) setReadError(saidBy(e, "The shift days could not be read."));
    }
  }, [assetId, take]);
  useEffect(() => { void load(); }, [load]);

  async function write(send: () => Promise<Envelope>, said: string): Promise<boolean> {
    setSaving(true); setError(null); setDone("");
    try {
      const j = await send();
      if (!j.success) throw new Error(j.error || "Nothing was saved.");
      setDone(said);
      onChanged();
      return true;
    } catch (e) {
      setError(saidBy(e, "Nothing was saved."));
      return false;
    } finally {
      setSaving(false);
    }
  }

  const saveClass = async () => {
    if (await write(() => request<Envelope>(`/api/fixed-assets/${encodeURIComponent(assetId)}`, { method: "PATCH", body: JSON.stringify({ extra_shift_class: cls || null } satisfies Body<"PATCH /api/fixed-assets/{asset_id}">) }),
      cls ? "Saved. The months still to be charged will bear the shift days you record." : "Saved. No extra shift depreciation is charged.")) await load();
  };

  const saveDays = async () => {
    const month = form.month || shift?.months_open[0] || "";
    const [double, triple] = [readDays(form.double), readDays(form.triple)];
    if (double === null || triple === null) { setError("Enter the days as whole numbers, 31 at most."); return; }
    const words = shiftWords({ double_days: double, triple_days: triple });
    await write(async () => {
      const j = await request<Envelope>(`/api/fixed-assets/${encodeURIComponent(assetId)}/shift-days`, { method: "POST", body: JSON.stringify({ month, double_days: double, triple_days: triple } satisfies Body<"POST /api/fixed-assets/{asset_id}/shift-days">) });
      if (j.success) { take(j.data); setForm({ month: "", double: "", triple: "" }); }
      return j;
    }, words ? `Recorded ${words} for ${formatMonthYear(month)}.` : `${formatMonthYear(month)} is back to single shift.`);
  };

  const held = shift?.extra_shift_class;
  const chosen = (shift?.classes ?? []).find((c) => c.key === held);
  return (
    <div className="mt-3 border-t border-ps-border pt-3 space-y-2 text-xs whitespace-normal" data-testid={`extra-shift-${assetId}`}>
      <p className="font-medium text-ps-ink">Extra shift days</p>
      {readError ? (
        <p role="alert" className="text-2xs text-state-problem">
          {readError} <button type="button" onClick={() => { void load(); }} className="underline">Try again</button>
        </p>
      ) : !shift ? (
        <LoadingRegion label="Reading the shift days"><SkeletonText lines={2} /></LoadingRegion>
      ) : (
        <>
          <p className="text-2xs text-ps-label">{shift.note}</p>
          {mayWriteBooks ? (
            <div className="flex flex-wrap items-end gap-2">
              <label className="flex flex-col gap-1 min-w-0 flex-1 basis-64">
                <span className="text-2xs text-ps-label">Class in Schedule II</span>
                <Select size="sm" value={cls} onChange={(e) => setCls(e.target.value)}>
                  <option value="">Not said, or a class marked NESD: no extra shift depreciation</option>
                  {(shift.classes ?? []).map((c) => <option key={c.key} value={c.key}>{c.item} · {c.label} ({c.useful_life_years} years)</option>)}
                </Select>
              </label>
              <Button variant="outline" size="sm" onClick={saveClass} disabled={saving || cls === (shift.extra_shift_class ?? "")}>Save class</Button>
            </div>
          ) : (
            <p className="text-2xs text-ps-label">
              {chosen ? `Class in Schedule II: ${chosen.item} · ${chosen.label}` : "No class is recorded, so no extra shift depreciation is charged."}
            </p>
          )}
          {shift.recorded.length > 0 && (
            <ul className="space-y-1">
              {(shift.recorded ?? []).map((m) => (
                <li key={m.month} className="text-2xs text-ps-body">
                  <span className="font-medium">{formatMonthYear(m.month)}</span>: {shiftWords(m)}
                  <span className="text-ps-label"> · {m.charged ? "charged" : shift.extra_shift_class ? "will be charged with the month" : "not charged: no class is recorded"}</span>
                </li>
              ))}
            </ul>
          )}
          {shift.extra_shift_class && mayWriteBooks && (shift.months_open.length > 0 ? (
            <div className="grid grid-cols-[2fr_1fr_1fr_auto] items-end gap-2 max-sm:grid-cols-2">
              <label className="flex flex-col gap-1 max-sm:col-span-2">
                <span className="text-2xs text-ps-label">Month not charged yet</span>
                <Select size="sm" value={form.month || shift.months_open[0]} onChange={(e) => setForm((f) => ({ ...f, month: e.target.value }))}>
                  {(shift.months_open ?? []).map((m) => <option key={m} value={m}>{formatMonthYear(m)}</option>)}
                </Select>
              </label>
              <label className="flex flex-col gap-1">
                <span className="text-2xs text-ps-label">Days on double shift</span>
                <Input size="sm" inputMode="numeric" value={form.double} onChange={(e) => setForm((f) => ({ ...f, double: e.target.value }))} placeholder="0" />
              </label>
              <label className="flex flex-col gap-1">
                <span className="text-2xs text-ps-label">Days on triple shift</span>
                <Input size="sm" inputMode="numeric" value={form.triple} onChange={(e) => setForm((f) => ({ ...f, triple: e.target.value }))} placeholder="0" />
              </label>
              <Button variant="outline" size="sm" onClick={saveDays} disabled={saving} className="max-sm:col-span-2">{saving ? "Saving…" : "Save days"}</Button>
            </div>
          ) : (
            <p className="text-2xs text-ps-label">Every month so far is charged. Reverse a month to change its shift days.</p>
          ))}
          <p role="status" className="text-2xs text-state-ready">{done}</p>
          {error && <p role="alert" className="text-2xs text-state-problem">{error}</p>}
        </>
      )}
    </div>
  );
}

"use client";

/**
 * What comes out of the exempt turnover of a tax period before CGST Rules 42 and 43 divide it (POST-B-111, migration 971): the kinds are the server's for that month, and so is every
 * refusal. Saving changes the two workings and nothing else. Closed until it is opened, because most clients have nothing to record.
 */
import { useCallback, useEffect, useState } from "react";
import { request } from "@/lib/api";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/field";
import { LoadingRegion, SkeletonText } from "@/components/ui/skeleton";
import { objectWithLists } from "@/lib/api/shape";
import { failureSentence } from "@/lib/api/failureSentence";
import { paiseFromRupeeInput } from "@/lib/money/rupeeInput";
import { formatPaiseBare } from "@/lib/money/format";
import type { Body } from "@/lib/api/contract";

interface Kind { key: string; label: string; from_total: boolean; amount_paise: number | null }
interface Recorded { period: string; kinds: Kind[] }
interface Envelope { success: boolean; data: unknown; error?: string | null }

const READ_FAILED = "What is recorded for this period could not be read.";

export function ExemptTurnoverPanel({ clientId, period, mayRecord, onSaved }: { clientId: string; period: string; mayRecord: boolean; onSaved: () => void }) {
  const [open, setOpen] = useState(false);
  const [kinds, setKinds] = useState<Kind[] | null>(null);
  const [typed, setTyped] = useState<Record<string, string>>({});
  const [error, setError] = useState<string | null>(null);
  const [done, setDone] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);

  const show = useCallback((data: unknown): boolean => {
    const read = objectWithLists<Recorded>(data, "kinds");
    if (!read) return false;
    setKinds(read.kinds);
    setTyped(Object.fromEntries(read.kinds.map((k) => [k.key, k.amount_paise ? formatPaiseBare(k.amount_paise) : ""])));
    return true;
  }, []);

  const load = useCallback(async () => {
    setError(null);
    try {
      const j = await request<Envelope>(`/api/gst-workspace/itc/exempt-turnover?client_id=${encodeURIComponent(clientId)}&period=${encodeURIComponent(period)}`);
      if (!j.success || !show(j.data)) setError(j.error || READ_FAILED);
    } catch (e) {
      setError(failureSentence(e, READ_FAILED));
    }
  }, [clientId, period, show]);
  useEffect(() => { if (open) void load(); }, [open, load]);

  async function save() {
    setError(null);
    setDone(null);
    const amounts: Record<string, number> = {};
    for (const k of kinds ?? []) {
      const text = (typed[k.key] ?? "").trim();
      const paise = text ? paiseFromRupeeInput(text) : 0;
      if (paise === null || paise < 0) { setError(`${k.label}: enter an amount.`); return; }
      amounts[k.key] = paise;
    }
    setSaving(true);
    try {
      const j = await request<Envelope>("/api/gst-workspace/itc/exempt-turnover", { method: "PUT", body: JSON.stringify({ client_id: clientId, period, ...amounts } satisfies Body<"PUT /api/gst-workspace/itc/exempt-turnover">) });
      if (!j.success || !show(j.data)) { setError(j.error || "The amounts were not saved."); return; }
      setDone("Saved. The Rule 42 and Rule 43 workings of this period now leave them out.");
      onSaved();
    } catch (e) {
      setError(failureSentence(e, "The amounts were not saved."));
    } finally {
      setSaving(false);
    }
  }

  return (
    <section className="bg-white border border-ps-border rounded-xl p-4 shadow-sm" aria-label="What comes out of the exempt turnover">
      <button type="button" aria-expanded={open} onClick={() => setOpen((v) => !v)} className="text-sm font-semibold text-ps-body hover:underline">
        {open ? "Hide" : "Record"} what comes out of the exempt turnover (Rules 42 and 43)
      </button>
      {open && (
        <div className="mt-3 space-y-3">
          <p className="text-xs text-ps-label max-w-3xl">
            Amounts already inside this period&apos;s exempt supplies which the Explanations to the two rules leave out. Leave a box empty where there is none.
          </p>
          {!kinds && !error && <LoadingRegion label="Reading what is recorded"><SkeletonText lines={3} /></LoadingRegion>}
          {kinds && (
            <div className="grid grid-cols-2 gap-3 max-sm:grid-cols-1">
              {kinds.map((k) => (
                <label key={k.key} className="flex flex-col gap-1 text-xs text-ps-body">
                  <span>{k.label}{k.from_total ? ". This comes out of the total turnover too" : ""}</span>
                  <Input inputMode="decimal" aria-label={k.label} value={typed[k.key] ?? ""} disabled={!mayRecord || saving}
                    onChange={(e) => setTyped((t) => ({ ...t, [k.key]: e.target.value }))} size="sm" className="text-right font-mono px-2 py-1 w-auto" />
                </label>
              ))}
            </div>
          )}
          <p role="status" className="text-xs text-state-ready">{done ?? ""}</p>
          {error && <p role="alert" className="text-xs text-state-problem">{error}{!kinds && <>{" "}<button type="button" className="underline" onClick={() => { void load(); }}>Try again</button></>}</p>}
          {kinds && mayRecord && <Button size="sm" onClick={() => save()} disabled={saving}>{saving ? "Saving…" : "Save these amounts"}</Button>}
        </div>
      )}
    </section>
  );
}

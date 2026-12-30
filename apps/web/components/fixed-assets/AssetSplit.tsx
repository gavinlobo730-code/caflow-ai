"use client";

/**
 * One recorded asset split into the whole and a significant part of it (Schedule II, Part C, Note 4(a), POST-B-214), and the two put together again.
 *
 * The CA says what the part is, what it cost and how long it lasts; the server shares the register's figures, works out the rate of a reducing-balance part
 * where none is typed, and shows both rows before anything is written. Nothing is worked out here, and a refusal is shown in the server's words.
 */
import { useEffect, useRef, useState } from "react";
import { request } from "@/lib/api";
import { usePermissions } from "@/lib/auth/AuthContext";
import { Button } from "@/components/ui/button";
import { confirmDialog } from "@/components/ui/confirm-dialog";
import { Input } from "@/components/ui/field";
import { formatDate, formatMonthYear } from "@/lib/dates/format";
import { formatPaise } from "@/lib/money/format";
import { bpsFromPercentInput, paiseFromRupeeInput } from "@/lib/money/rupeeInput";
import { readSplitPreview, type SplitPreview, type SplitRow } from "@/lib/fixedAssets/split";
import type { Body } from "@/lib/api/contract";

interface Envelope<T> { success: boolean; data: T | null; error?: string | null }
interface SplitAsset {
  id: string; asset_code?: string | null; asset_name: string; asset_category: string; component_of?: string | null;
  depreciation_method: string; purchase_date: string;
}
const EMPTY = { name: "", cost: "", life: "", rate: "", code: "" };
const NOT_WORKED_OUT = "The split could not be worked out.";

const said = (e: unknown, otherwise: string) => (e instanceof Error && e.message ? e.message : otherwise);

export function AssetSplit({ asset, onChanged }: { asset: SplitAsset; onChanged: () => void }) {
  const mayWriteBooks = usePermissions().can("accounting", "write");
  if (asset.component_of) return <PutBack asset={asset} mayWriteBooks={mayWriteBooks} onChanged={onChanged} />;
  if (!mayWriteBooks || asset.asset_category === "Land") return null;
  return <SplitForm asset={asset} onChanged={onChanged} />;
}

function SplitForm({ asset, onChanged }: { asset: SplitAsset; onChanged: () => void }) {
  const [open, setOpen] = useState(false);
  const [form, setForm] = useState(EMPTY);
  const [shown, setShown] = useState<SplitPreview | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const busyRef = useRef(false);
  const reducing = asset.depreciation_method === "WDV";
  const set = (k: keyof typeof EMPTY, v: string) => { setForm((f) => ({ ...f, [k]: v })); setShown(null); };

  /** What was typed, or the sentence that says which box cannot be read. */
  function typed(): { body: Body<"POST /api/fixed-assets/{asset_id}/split"> } | { problem: string } {
    const cost = paiseFromRupeeInput(form.cost);
    if (!form.name.trim()) return { problem: "Say what the part is." };
    if (cost === null || cost <= 0) return { problem: "Cost of the part: enter an amount in rupees." };
    if (!/^\d{1,3}$/.test(form.life.trim()) || Number(form.life) < 1) return { problem: "Useful life: enter whole years, counted from the day the asset was bought." };
    const rate = form.rate.trim() ? bpsFromPercentInput(form.rate) : null;
    if (form.rate.trim() && (rate === null || rate <= 0)) return { problem: "Rate: enter a percentage, or leave it empty to have it worked out." };
    return { body: { part_name: form.name, cost_paise: cost, useful_life_years: Number(form.life), asset_code: form.code.trim() || null,
      ...(reducing && rate !== null ? { wdv_rate_percent: form.rate.trim() } : {}) } };
  }

  async function send(preview: boolean) {
    if (busyRef.current) return;
    const t = typed();
    if ("problem" in t) { setError(t.problem); return; }
    busyRef.current = true;
    setBusy(true);
    setError(null);
    try {
      const j = await request<Envelope<unknown>>(`/api/fixed-assets/${encodeURIComponent(asset.id)}/split`, {
        method: "POST", body: JSON.stringify({ ...t.body, preview } satisfies Body<"POST /api/fixed-assets/{asset_id}/split">) });
      const answer = j.success ? readSplitPreview(j.data) : null;
      if (!answer) { setError(j.error || NOT_WORKED_OUT); return; }
      if (preview) { setShown(answer); return; }
      onChanged();
    } catch (e) {
      setError(said(e, preview ? NOT_WORKED_OUT : "The asset was not split."));
    } finally {
      busyRef.current = false;
      setBusy(false);
    }
  }

  return (
    <div className="mt-3 border-t border-ps-border pt-3 text-xs" data-testid={`asset-split-${asset.id}`}>
      <div className="flex items-center justify-between">
        <p className="font-medium text-ps-ink">Parts with a life of their own</p>
        {!open && <button type="button" onClick={() => setOpen(true)} className="text-2xs text-link hover:underline">Split out a part</button>}
      </div>
      <p className="text-2xs text-ps-label">
        Where a part costs a significant share of the asset and lasts a different time, Schedule II has its life determined separately. Which part, and how long, is
        your judgement. No entry is posted.
      </p>
      {open && (
        <div className="mt-2 bg-white border border-ps-border rounded-lg p-3">
          <div className="grid grid-cols-3 gap-2 max-sm:grid-cols-1">
            <label className="flex flex-col gap-1"><span className="text-ps-label">What the part is</span>
              <Input aria-label="What the part is" maxLength={200} value={form.name} onChange={(e) => set("name", e.target.value)} size="sm" className="px-2 py-1 w-auto" /></label>
            <label className="flex flex-col gap-1"><span className="text-ps-label">Cost of the part (₹)</span>
              <Input aria-label="Cost of the part" inputMode="decimal" value={form.cost} onChange={(e) => set("cost", e.target.value)} size="sm" className="px-2 py-1 w-auto" /></label>
            <label className="flex flex-col gap-1"><span className="text-ps-label">Useful life in years, from {formatDate(asset.purchase_date)}</span>
              <Input aria-label="Useful life of the part in years" inputMode="numeric" value={form.life} onChange={(e) => set("life", e.target.value)} size="sm" className="px-2 py-1 w-auto" /></label>
            {reducing && (
              <label className="flex flex-col gap-1"><span className="text-ps-label">Rate % (optional)</span>
                <Input aria-label="Rate of the part" inputMode="decimal" placeholder="Worked out from its life" value={form.rate} onChange={(e) => set("rate", e.target.value)} size="sm" className="px-2 py-1 w-auto" /></label>
            )}
            <label className="flex flex-col gap-1"><span className="text-ps-label">Asset code (optional)</span>
              <Input aria-label="Asset code of the part" maxLength={60} placeholder="Next in the series" value={form.code} onChange={(e) => set("code", e.target.value)} size="sm" className="px-2 py-1 w-auto" /></label>
          </div>
          {error && <p role="alert" className="mt-2 text-2xs text-state-problem">{error}</p>}
          {shown && <Preview asset={asset} name={form.name.trim()} shown={shown} />}
          <div className="mt-2 flex gap-2">
            {shown
              ? <Button variant="plain" size="none" onClick={() => send(false)} disabled={busy} className="px-3 py-1 bg-gold text-brand-dark rounded text-2xs disabled:opacity-50">{busy ? "Splitting…" : "Split the asset"}</Button>
              : <Button variant="plain" size="none" onClick={() => send(true)} disabled={busy} className="px-3 py-1 bg-gold text-brand-dark rounded text-2xs disabled:opacity-50">{busy ? "Working it out…" : "Show me first"}</Button>}
            <button type="button" onClick={() => { setOpen(false); setShown(null); setError(null); }} disabled={busy} className="px-3 py-1 border rounded text-2xs disabled:opacity-50">Cancel</button>
          </div>
        </div>
      )}
    </div>
  );
}

function Preview({ asset, name, shown }: { asset: SplitAsset; name: string; shown: SplitPreview }) {
  const lines: [string, (r: SplitRow) => string][] = [
    ["Cost", (r) => formatPaise(r.cost_paise)],
    ["Depreciated so far", (r) => formatPaise(r.accumulated_paise)],
    ["Stands at", (r) => formatPaise(r.stands_at_paise)],
    ["Life", (r) => (r.useful_life_years ? `${r.useful_life_years} years` : "none recorded")],
    ...(asset.depreciation_method === "WDV" ? [["Rate", (r: SplitRow) => (r.wdv_rate_percent === null ? "none recorded" : `${r.wdv_rate_percent}%`)] as [string, (r: SplitRow) => string]] : []),
    [`Charge for ${formatMonthYear(`${shown.first_month}-01`)}`, (r) => formatPaise(r.month_charge_paise)],
  ];
  return (
    <div className="mt-3 overflow-x-auto">
      <table className="w-full text-2xs">
        <thead><tr className="bg-ps-bg text-ps-label">
          <th scope="col" className="text-left font-medium py-1"><span className="sr-only">Figure</span></th>
          <th scope="col" className="text-right font-medium py-1">{asset.asset_code ?? asset.asset_name} now</th>
          <th scope="col" className="text-right font-medium py-1">What stays on it</th>
          <th scope="col" className="text-right font-medium py-1">{name} ({shown.asset_code})</th>
        </tr></thead>
        <tbody>
          {lines.map(([label, of]) => (
            <tr key={label} className="border-t border-ps-border">
              <th scope="row" className="text-left font-normal text-ps-label py-1">{label}</th>
              {[shown.asset, shown.whole, shown.part].map((r, at) => <td key={at} className="text-right font-mono text-ps-ink py-1">{of(r)}</td>)}
            </tr>
          ))}
        </tbody>
      </table>
      <p className="mt-1 text-2xs text-ps-label">
        The part&apos;s life ends on {formatDate(shown.part.life_ends_on)}.
        {shown.part.rate_worked_out ? " Its rate is the one that brings what is left of it to its residual by then." : ""} Figures already charged are shared by cost, and both
        rows stay in the same ledgers.
      </p>
    </div>
  );
}

function PutBack({ asset, mayWriteBooks, onChanged }: { asset: SplitAsset; mayWriteBooks: boolean; onChanged: () => void }) {
  const [split, setSplit] = useState<{ split_out: boolean; split_on: string | null } | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let live = true;
    request<Envelope<{ split_out: boolean; split_on: string | null }>>(`/api/fixed-assets/${encodeURIComponent(asset.id)}/split`)
      .then((j) => { if (live && j.success && j.data) setSplit(j.data); })
      .catch((e: unknown) => { if (live) setError(said(e, "How this part came to be on the register could not be read.")); });
    return () => { live = false; };
  }, [asset.id]);

  if (error && !split) return <p role="alert" className="mt-3 text-2xs text-state-problem">{error}</p>;
  if (!split?.split_out) return null;

  async function putBack() {
    const sure = await confirmDialog({ title: `Put ${asset.asset_code ?? asset.asset_name} back into the asset?`, confirmLabel: "Take back the split",
      message: "Its cost and what has been charged on it go back to the asset it was split out of, and it leaves the register. This can be done while neither has been depreciated since." });
    if (!sure) return;
    setError(null);
    try {
      const j = await request<Envelope<unknown>>(`/api/fixed-assets/${encodeURIComponent(asset.id)}/split/take-back`, { method: "POST" });
      if (!j.success) { setError(j.error || "The split was not taken back."); return; }
      onChanged();
    } catch (e) {
      setError(said(e, "The split was not taken back."));
    }
  }

  return (
    <div className="mt-3 border-t border-ps-border pt-3 text-xs">
      <div className="flex items-center justify-between">
        <p className="text-ps-ink">Split out of the asset it is a component of{split.split_on ? ` on ${formatDate(split.split_on)}` : ""}.</p>
        {mayWriteBooks && <Button variant="plain" size="none" onClick={() => putBack()} className="text-2xs text-link hover:underline">Take back the split</Button>}
      </div>
      {error && <p role="alert" className="mt-1 text-2xs text-state-problem">{error}</p>}
    </div>
  );
}

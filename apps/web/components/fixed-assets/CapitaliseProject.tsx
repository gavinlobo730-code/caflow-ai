"use client";

/**
 * A finished project becomes a fixed asset (AS 10, POST-A-977): the day it was ready, what kind of asset it is and how it depreciates.
 *
 * The register keeps a category and a depreciation method for every asset, and this dialog used to ask for neither, so the server's insert was refused and
 * no project could be capitalised from the screen. The categories, lives and rates are the server's Schedule II table, as on the Add asset form; an asset
 * whose category Schedule II gives no life is refused in the server's words until the CA records one.
 */
import { useCallback, useEffect, useRef, useState } from "react";
import { request } from "@/lib/api";
import { Button } from "@/components/ui/button";
import { Callout } from "@/components/ui/callout";
import { DateInput } from "@/components/ui/date-input";
import { Input, Select } from "@/components/ui/field";
import { Modal } from "@/components/ui/modal";
import { assetCategoriesOf, scheduleIINote, type AssetCategory } from "@/components/fixed-assets/fixedAssetsShared";
import { useDateProblems } from "@/lib/dates/useDateProblems";
import { todayIstISO } from "@/lib/dates/format";
import { formatPaise } from "@/lib/money/format";
import { bpsFromPercentInput } from "@/lib/money/rupeeInput";
import type { Body } from "@/lib/api/contract";

interface Envelope { success: boolean; data: unknown; error?: string | null }

function Row({ label, hint, children }: { label: string; hint?: string; children: React.ReactNode }) {
  return (
    <label className="block text-xs">
      <span className="mb-1 block text-ps-hint">{label}</span>
      {children}
      {hint && <span className="mt-1 block text-3xs text-ps-hint">{hint}</span>}
    </label>
  );
}

export function CapitaliseProject({ clientId, project, onClose, onSaved }: {
  clientId: string; project: { id: string; project_name: string; incurred_paise: number }; onClose: () => void; onSaved: () => void;
}) {
  const [categories, setCategories] = useState<AssetCategory[] | null>(null);
  const [unread, setUnread] = useState(false);
  const [readyOn, setReadyOn] = useState(todayIstISO());
  const [form, setForm] = useState({ category: "", cls: 0, method: "WDV" as "WDV" | "SL", rate: "", life: "" });
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");
  const busy = useRef(false);
  // The date depreciation starts from, on an action that cannot be undone: unreadable text is refused before anything is posted (frontend_ux-19).
  const dates = useDateProblems();

  const load = useCallback(async () => {
    setUnread(false);
    try {
      const j = await request<Envelope>(`/api/fixed-assets/categories?client_id=${encodeURIComponent(clientId)}`);
      const read = j.success ? assetCategoriesOf(j.data) : [];
      setCategories(read);
      setUnread(read.length === 0);
    } catch { setCategories([]); setUnread(true); }
  }, [clientId]);
  useEffect(() => { void load(); }, [load]);

  const chosen = (categories ?? []).find((c) => c.category === form.category);
  const classes = chosen?.classes ?? [];
  /** The category, or one of its Schedule II classes: the life and the rate come from the same served row. */
  const choose = (category: string, cls: number) => {
    const row = (categories ?? []).find((c) => c.category === category)?.classes[cls];
    setForm((f) => ({ ...f, category, cls, rate: row?.wdv_rate_percent != null ? String(row.wdv_rate_percent) : "", life: row?.useful_life_years != null ? String(row.useful_life_years) : "" }));
  };

  async function save() {
    if (busy.current) return;
    if (dates.first) { dates.refuseWith(setError, undefined, ""); return; }
    if (!form.category) { setError("Choose what kind of asset this is."); return; }
    if (form.life.trim() && (!/^\d{1,3}$/.test(form.life.trim()) || Number(form.life) < 1)) { setError("Useful life: enter whole years."); return; }
    const rate = form.rate.trim() ? bpsFromPercentInput(form.rate) : null;
    if (form.rate.trim() && rate === null) { setError("Rate: enter a percentage, for example 12.5."); return; }
    busy.current = true;
    setSaving(true);
    setError("");
    try {
      await request(`/api/cwip/${encodeURIComponent(project.id)}/capitalise`, {
        method: "POST",
        body: JSON.stringify({
          client_id: clientId, put_to_use_date: readyOn, asset_category: form.category, depreciation_method: form.method,
          wdv_rate_percent: rate === null ? null : Number(form.rate.trim()), useful_life_years: form.life.trim() ? Number(form.life) : null,
        } satisfies Body<"POST /api/cwip/{cwip_id}/capitalise">),
      });
      onSaved();
    } catch (e) {
      setError(e instanceof Error ? e.message : "The project was not capitalised.");
    } finally { busy.current = false; setSaving(false); }
  }

  return (
    <Modal title={`Capitalise ${project.project_name}`} maxWidthClass="max-w-lg" onClose={() => { if (!saving) onClose(); }}>
      {error && <Callout tone="problem">{error}</Callout>}
      <p className="text-xs text-ps-label">
        {formatPaise(project.incurred_paise)} accumulated on this project becomes a fixed asset. Depreciation starts from the date it became ready for use.
      </p>
      <Row label="Ready for use on" hint="The date depreciation starts — not the date the build began">
        <DateInput aria-label="Ready for use on" value={readyOn} onChange={setReadyOn} onStateChange={dates.watch("ready", "Ready for use on")} size="sm" />
      </Row>
      {unread && (
        <Callout tone="attention">
          The kinds of asset could not be read, so this project cannot be capitalised yet.{" "}
          <button type="button" onClick={() => void load()} className="underline">Try again</button>
        </Callout>
      )}
      <Row label="Kind of asset">
        <Select size="sm" aria-label="Kind of asset" value={form.category} disabled={!categories || categories.length === 0} onChange={(e) => choose(e.target.value, 0)}>
          <option value="">{categories ? "Choose…" : "Loading…"}</option>
          {(categories ?? []).map((c) => <option key={c.category} value={c.category}>{c.category}</option>)}
        </Select>
      </Row>
      {classes.length > 1 && (
        <Row label="Schedule II class">
          <Select size="sm" aria-label="Schedule II class" value={form.cls} onChange={(e) => choose(form.category, Number(e.target.value))}>
            {classes.map((c, i) => <option key={c.label} value={i}>{c.label}{c.useful_life_years ? ` — ${c.useful_life_years} years` : ""}</option>)}
          </Select>
        </Row>
      )}
      <div className="grid grid-cols-2 gap-3 max-sm:grid-cols-1">
        <Row label="Depreciation method">
          <Select size="sm" aria-label="Depreciation method" value={form.method} onChange={(e) => setForm((f) => ({ ...f, method: e.target.value === "SL" ? "SL" : "WDV" }))}>
            <option value="WDV">Written down value</option>
            <option value="SL">Straight line</option>
          </Select>
        </Row>
        {form.method === "WDV"
          ? <Row label="Rate (% a year)"><Input size="sm" aria-label="Rate (% a year)" inputMode="decimal" value={form.rate} onChange={(e) => setForm((f) => ({ ...f, rate: e.target.value }))} /></Row>
          : <Row label="Useful life (years)"><Input size="sm" aria-label="Useful life (years)" inputMode="numeric" value={form.life} onChange={(e) => setForm((f) => ({ ...f, life: e.target.value }))} /></Row>}
      </div>
      {chosen && <p className="text-3xs text-ps-hint">{scheduleIINote(chosen, classes[form.cls], form.method)}</p>}
      <p className="text-2xs text-state-attention">This cannot be undone from here — it creates the asset and posts a journal entry.</p>
      <div className="flex justify-end gap-2 border-t border-ps-border pt-3">
        <Button variant="secondary" size="sm" onClick={onClose} disabled={saving}>Cancel</Button>
        <Button size="sm" onClick={save} disabled={saving || !categories}>{saving ? "Capitalising…" : "Capitalise"}</Button>
      </div>
    </Modal>
  );
}

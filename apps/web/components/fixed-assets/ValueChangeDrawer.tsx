"use client";

/**
 * Revalue or impair fixed assets (POST-B-222): what is asked is what the notes to the accounts have to say afterwards, and what it does is shown before it is recorded.
 *
 * NOTHING IS WORKED OUT HERE. The server says what each asset stands at on the day, where the difference goes, the entry and the months after it, and refuses in words what the
 * Accounting Standards do not allow. Changing anything puts the answer away, so what is recorded is always what was shown.
 */
import { useState } from "react";
import { Button } from "@/components/ui/button";
import { Callout } from "@/components/ui/callout";
import { confirmDialog } from "@/components/ui/confirm-dialog";
import { DateInput } from "@/components/ui/date-input";
import { Drawer } from "@/components/ui/drawer";
import { Field, Input, Select, Textarea } from "@/components/ui/field";
import { ValueChangeAssets } from "@/components/fixed-assets/ValueChangeAssets";
import { ValueChangePreviewPanel } from "@/components/fixed-assets/ValueChangePreview";
import { assetValuesApi, type ValueChangePreview } from "@/lib/api/assetValues";
import { failureSentence } from "@/lib/api/failureSentence";
import { objectWithLists } from "@/lib/api/shape";
import { useSingleFlight } from "@/lib/async/useSingleFlight";
import { todayIstISO } from "@/lib/dates/format";
import { useDateProblems } from "@/lib/dates/useDateProblems";
import { useDirtyFields } from "@/lib/forms/useDirtyFields";
import { useUnsavedChanges } from "@/lib/invoices/dirtyState";
import { EMPTY_FORM, VALUE_CHANGES, leavesSomeOut, readValueChange, type HeldAsset, type ValueChangeForm, type ValueChangeKind, type YesNo } from "@/lib/fixedAssets/valueChange";
import type { Body } from "@/lib/api/contract";

const NOT_WORKED_OUT = "What this would do could not be worked out.";
const NOT_RECORDED = "This was not recorded.";

export function ValueChangeDrawer({ clientId, held, onClose, onRecorded }: {
  clientId: string; held: readonly HeldAsset[]; onClose: () => void; onRecorded: (id: string, said: string) => void;
}) {
  const [form, setForm] = useState<ValueChangeForm>(EMPTY_FORM);
  const [shown, setShown] = useState<{ body: Body<"POST /api/fixed-assets/valuations">; preview: ValueChangePreview } | null>(null);
  const [error, setError] = useState<string | null>(null);
  const dates = useDateProblems();
  const { flight, pending } = useSingleFlight();
  const { dirty } = useDirtyFields(form);
  const { confirmLeave } = useUnsavedChanges(dirty && !pending, undefined, confirmDialog);
  const leave = async () => { if (!pending && await confirmLeave()) onClose(); };
  const change = (next: Partial<ValueChangeForm>) => { setForm((f) => ({ ...f, ...next })); setShown(null); setError(null); };
  const chosen = VALUE_CHANGES.find((k) => k.kind === form.kind) ?? VALUE_CHANGES[0];
  const classes = [...new Set(held.filter((a) => !a.is_disposed).map((a) => a.asset_category))].sort();

  async function workItOut() {
    if (dates.first) { dates.refuseWith(setError); return; }
    const read = readValueChange(clientId, form, held);
    if (!read.ok) { setError(read.error); return; }
    setError(null);
    try {
      const res = await assetValuesApi.preview(read.body);
      const preview = res.success ? objectWithLists<ValueChangePreview>(res.data, "assets", "notes", "entry") : null;
      if (!preview) { setError(res.error ?? NOT_WORKED_OUT); return; }
      setShown({ body: read.body, preview });
    } catch (e) {
      setError(failureSentence(e, NOT_WORKED_OUT, "read"));
    }
  }

  async function record() {
    if (!shown) return;
    setError(null);
    try {
      const res = await assetValuesApi.record(shown.body);
      if (!res.success || !res.data) { setError(res.error ?? NOT_RECORDED); return; }
      onRecorded(res.data.id, `${res.data.valuation_no} is recorded and its entry is posted.`);
    } catch (e) {
      setError(failureSentence(e, NOT_RECORDED, "write"));
    }
  }

  return (
    <Drawer open onClose={leave} title="Change the value of fixed assets" widthClass="sm:max-w-4xl">
      <div className="space-y-4 p-4">
        <div className="grid grid-cols-2 gap-3 max-sm:grid-cols-1">
          <Field label="What happened" hint={chosen.says}>
            <Select value={form.kind} disabled={pending} onChange={(e) => change({ ...EMPTY_FORM, on: form.on, note: form.note, kind: e.target.value as ValueChangeKind })}>
              {VALUE_CHANGES.map((k) => <option key={k.kind} value={k.kind}>{k.label}</option>)}
            </Select>
          </Field>
          <label className="block text-xs font-medium text-ps-label">As on
            <DateInput className="py-1.5 w-auto" id="value-change-on" notAfter={todayIstISO()} value={form.on} onChange={(on) => change({ on })} onStateChange={dates.watch("on", "As on", { afterMax: true })} />
            <span className="mt-1 block text-2xs font-normal text-ps-hint">The last or the first day of a month, because depreciation is charged by the month.</span>
          </label>
        </div>

        {form.kind === "revaluation" && <Revaluation form={form} classes={classes} change={change} />}
        {(form.kind === "impairment" || form.kind === "impairment_reversal") && <Impairment form={form} change={change} />}

        <div>
          <h3 className="mb-2 text-xs font-semibold text-ps-ink">{form.kind === "revaluation" ? "The assets of the class" : "The assets"}</h3>
          <ValueChangeAssets form={form} held={held} onChange={(id, next) => change({ assets: { ...form.assets, [id]: next } })} />
        </div>
        {leavesSomeOut(form, held) && (
          <label className="block text-xs font-medium text-ps-label">The rest of the class will have been revalued by
            <DateInput className="py-1.5 w-auto" id="value-change-rest-by" anchor={form.on || todayIstISO()} notBefore={form.on || todayIstISO()} value={form.restBy} onChange={(restBy) => change({ restBy })}
              onStateChange={dates.watch("rest_by", "The rest will have been revalued by")} />
            <span className="mt-1 block text-2xs font-normal text-ps-hint">Every asset of a class is revalued together. Part of it can be left for a short time.</span>
          </label>
        )}
        <Field label="Note (optional)"><Textarea rows={2} maxLength={2000} value={form.note} onChange={(e) => change({ note: e.target.value })} /></Field>

        {error && <Callout tone="problem">{error}</Callout>}
        {shown && <ValueChangePreviewPanel shown={shown.preview} />}
        <div className="flex justify-end gap-2 border-t border-ps-border pt-3">
          <Button variant="outline" size="sm" onClick={leave} disabled={pending}>Cancel</Button>
          {shown
            ? <Button size="sm" flight={flight} onClick={record}>{pending ? "Recording…" : "Record it"}</Button>
            : <Button size="sm" flight={flight} onClick={workItOut}>{pending ? "Working it out…" : "Show me first"}</Button>}
        </div>
      </div>
    </Drawer>
  );
}

type Part = { form: ValueChangeForm; change: (next: Partial<ValueChangeForm>) => void };

function Question({ label, value, onChange }: { label: string; value: YesNo; onChange: (v: YesNo) => void }) {
  return (
    <Field label={label}>
      <Select value={value} onChange={(e) => onChange(e.target.value as YesNo)}><option value="">Choose</option><option value="yes">Yes</option><option value="no">No</option></Select>
    </Field>
  );
}

function Revaluation({ form, classes, change }: Part & { classes: string[] }) {
  return (
    <div className="grid grid-cols-2 gap-3 max-sm:grid-cols-1">
      <Field label="Class of assets">
        <Select value={form.category} onChange={(e) => change({ category: e.target.value, assets: {}, restBy: "" })}>
          <option value="">Choose</option>{classes.map((c) => <option key={c} value={c}>{c}</option>)}
        </Select>
      </Field>
      <Field label="The depreciation charged so far">
        <Select value={form.treatment} onChange={(e) => change({ treatment: e.target.value as ValueChangeForm["treatment"] })}>
          <option value="eliminate">Is set against the cost, and the asset is shown at its new value</option>
          <option value="proportionate">Goes up or down in the same proportion as the cost</option>
        </Select>
      </Field>
      <Field label="Who valued the assets"><Input maxLength={200} value={form.valuer} onChange={(e) => change({ valuer: e.target.value })} /></Field>
      <Question label="Are they independent of the client?" value={form.independent} onChange={(independent) => change({ independent })} />
      <Question label="Are they a registered valuer?" value={form.registered} onChange={(registered) => change({ registered })} />
      <Question label="Were the values taken from market prices or recent sales?" value={form.market} onChange={(market) => change({ market })} />
      <div className="col-span-2 max-sm:col-span-1">
        <Field label="How the fair values were found"><Textarea rows={2} maxLength={2000} value={form.method} onChange={(e) => change({ method: e.target.value })} /></Field>
      </div>
    </div>
  );
}

function Impairment({ form, change }: Part) {
  const back = form.kind === "impairment_reversal";
  return (
    <div className="space-y-3">
      <Field label={back ? "What has changed since" : "What happened"}><Textarea rows={2} maxLength={2000} value={form.reason} onChange={(e) => change({ reason: e.target.value })} /></Field>
      <label className="flex items-start gap-2 text-xs text-ps-body">
        <input type="checkbox" className="mt-0.5" checked={form.together} onChange={(e) => change({ together: e.target.checked })} />
        <span>These assets bring in their money together, so what can be recovered is found for the group.</span>
      </label>
      <div className="grid grid-cols-2 gap-3 max-sm:grid-cols-1">
        {form.together && (
          <>
            <div className="col-span-2 max-sm:col-span-1"><Field label="What the group is"><Input maxLength={500} value={form.unit} onChange={(e) => change({ unit: e.target.value })} /></Field></div>
            <Field label="Selling the group would bring (₹)" hint="After the costs of selling."><Input inputMode="decimal" value={form.price} onChange={(e) => change({ price: e.target.value })} /></Field>
            <Field label="Using the group would bring (₹)" hint="Its future cash flows in today's money."><Input inputMode="decimal" value={form.use} onChange={(e) => change({ use: e.target.value })} /></Field>
          </>
        )}
        <Field label="How the selling price was found" hint="A sale agreement, a market price, another way. Needed where a selling price is given."><Input maxLength={2000} value={form.priceBasis} onChange={(e) => change({ priceBasis: e.target.value })} /></Field>
        <Field label="How the value in use was found">
          <Select value={form.estimated ? "estimate" : "discounted"} onChange={(e) => change({ estimated: e.target.value === "estimate" })}>
            <option value="discounted">Future cash flows, discounted</option><option value="estimate">A reasonable estimate (small and medium-sized companies)</option>
          </Select>
        </Field>
        {!form.estimated && (
          <>
            <Field label="Discount rate %" hint="Needed where a value in use is given."><Input inputMode="decimal" value={form.rate} onChange={(e) => change({ rate: e.target.value })} /></Field>
            <Field label="Rate used last time % (if any)"><Input inputMode="decimal" value={form.earlierRate} onChange={(e) => change({ earlierRate: e.target.value })} /></Field>
          </>
        )}
        {back && <div className="col-span-2 max-sm:col-span-1"><Field label="For goodwill only: the outside event that caused the loss, and what has undone it"><Textarea rows={2} maxLength={2000} value={form.event} onChange={(e) => change({ event: e.target.value })} /></Field></div>}
      </div>
    </div>
  );
}

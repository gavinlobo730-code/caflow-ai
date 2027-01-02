"use client";

/**
 * THE CLIENT'S OWN PAY HEADS (POST-A-086): an allowance or a deduction its payroll has beside the fixed ones. What a head can be, what the law says of it and
 * what is proposed for provident fund, ESI and income tax are the server's; this shows them and keeps the CA's answers. Payroll reads the head when it is computed.
 */
import { useCallback, useEffect, useState } from "react";
import { api, type PayHead, type PayHeadInput, type PayHeadList, type PayHeadNature } from "@/lib/api";
import { arrayOrEmpty, objectWithLists } from "@/lib/api/shape";
import { failureSentence } from "@/lib/api/failureSentence";
import { useSingleFlight } from "@/lib/async/useSingleFlight";
import { usePermissions } from "@/lib/auth/AuthContext";
import { paiseFromRupeeInput } from "@/lib/money/rupeeInput";
import { Button } from "@/components/ui/button";
import { Callout } from "@/components/ui/callout";
import { confirmDialog } from "@/components/ui/confirm-dialog";
import { Input, Select } from "@/components/ui/field";
import { LoadingRegion, SkeletonText } from "@/components/ui/skeleton";
import { EmptyState } from "@/components/ui/states";
import { AmountOrFormula, PayHeadFormulaForm, PayHeadFormulas } from "@/components/payroll/PayHeadFormula";
import { payHeadFormulaApi } from "@/lib/api/payHeadFormula";
import { AskYesNo } from "@/components/ui/ask-yes-no";

const LABEL = "text-2xs text-ps-label block";
const LINK = "text-2xs text-link hover:underline disabled:opacity-40";

type Draft = Omit<PayHeadInput, "client_id">;
type Side = "earning" | "deduction";
const EMPTY: Draft = { name: "", side: "earning", nature: "", pf_wages: false, esi_wages: false, taxable: true, follows_attendance: null, carries_forward: null };

const draftOf = (h: PayHead): Draft => ({
  name: h.name, side: h.side, nature: h.nature, pf_wages: h.pf_wages, esi_wages: h.esi_wages, taxable: h.taxable, follows_attendance: h.follows_attendance,
  carries_forward: h.carries_forward, is_active: h.is_active,
});

/** What a head counts for, in one line. */
function countsFor(h: PayHead): string {
  if (h.side === "deduction") return h.carries_forward ? "What a month cannot take is added to the next" : "What a month cannot take is not carried on";
  const yes = [h.pf_wages ? "provident fund" : "", h.esi_wages ? "ESI" : "", h.taxable ? "income tax" : ""].filter(Boolean);
  const no = [h.pf_wages ? "" : "provident fund", h.esi_wages ? "" : "ESI", h.taxable ? "" : "income tax"].filter(Boolean);
  return [yes.length ? `Counts for ${yes.join(", ")}` : "", no.length ? `not for ${no.join(", ")}` : ""].filter(Boolean).join("; ")
    + (h.follows_attendance ? ". Cut by unpaid days" : ". Paid whole whatever the attendance");
}

export function PayHeadsCard({ clientId }: { clientId: string }) {
  const { can } = usePermissions();
  const mayWrite = can("payroll", "write");
  const [data, setData] = useState<PayHeadList | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [note, setNote] = useState<string | null>(null);
  const [editing, setEditing] = useState<{ id: string | null; draft: Draft } | null>(null);
  const [giving, setGiving] = useState<PayHead | null>(null);
  const [writing, setWriting] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const { flight } = useSingleFlight();

  const load = useCallback(async () => {
    setError(null);
    try {
      const res = await api.payroll.payHeads(clientId);
      const read = res?.data ? objectWithLists<PayHeadList>(res.data, "heads") : null;
      if (read) setData(read); else setError("Couldn't read the client's own pay heads.");
    } catch (e) {
      setError(failureSentence(e, "Couldn't read the client's own pay heads.", "read"));
    }
  }, [clientId]);
  useEffect(() => { void load(); }, [load]);

  async function write(send: () => Promise<{ success: boolean; error?: string | null }>, said: string, done?: () => void) {
    setBusy(true); setError(null); setNote(null);
    try {
      const res = await send();
      if (!res.success) { setError(res.error || "That did not save."); return; }
      done?.();
      setNote(said);
      await load();
    } catch (e) {
      setError(failureSentence(e, "That did not save.", "write"));
    } finally {
      setBusy(false);
    }
  }

  const heads = data?.heads ?? [];
  const change = (h: PayHead, more: Partial<Draft>, said: string) =>
    write(() => api.payroll.changePayHead(h.id, { client_id: clientId, ...draftOf(h), ...more }), said);

  async function remove(h: PayHead) {
    const sure = await confirmDialog({ title: `Remove ${h.name}?`, message: "Nobody has ever had it, so nothing else changes.", confirmLabel: "Remove" });
    if (sure) await write(() => api.payroll.removePayHead(clientId, h.id), `${h.name} is removed.`);
  }

  return (
    <div className="bg-white rounded-xl border border-ps-border p-4 space-y-3 shadow-sm">
      <div>
        <h2 className="text-sm font-semibold text-ps-ink">Own pay heads</h2>
        <p className="text-2xs text-ps-label mt-0.5">
          Allowances and deductions this client has beside the fixed ones, such as a shift allowance or a canteen. Each is printed on the payslip by its name.
        </p>
      </div>
      {error && <Callout tone="problem">{error}</Callout>}
      {note && !error && <p role="status" className="text-2xs text-ps-label">{note} A run already drafted keeps its figures until it is recomputed.</p>}
      {!data && !error && <LoadingRegion label="Loading the client's own pay heads"><SkeletonText lines={2} /></LoadingRegion>}
      {data && heads.length === 0 && <EmptyState className="py-4" title="No pay heads of its own" description="Payroll uses basic pay, HRA, DA and the fixed allowances only." />}
      {heads.map((h) => (
        <section key={h.id} aria-label={h.name} className="border-t border-ps-border pt-3 text-xs text-ps-body">
          <p className="font-medium text-ps-ink">
            {h.name} <span className="font-normal text-ps-label">· {h.side === "earning" ? "allowance" : "deduction"}{h.is_active ? "" : ", switched off"}</span>
          </p>
          <p className="text-2xs text-ps-label mt-0.5">
            {countsFor(h)}. {h.people === 1 ? "1 person has it this month." : `${h.people ?? 0} people have it this month.`}
          </p>
          {arrayOrEmpty<NonNullable<PayHead["formulas"]>[number]>(h.formulas).length > 0 && (
            <PayHeadFormulas formulas={h.formulas ?? []} mayWrite={mayWrite} busy={busy}
              onRemove={(f) => write(() => payHeadFormulaApi.remove(clientId, f.id), `The formula of ${h.name} is removed.`)} />
          )}
          {mayWrite && (
            <div className="mt-1.5 flex flex-wrap gap-3">
              {h.is_active && <button type="button" disabled={busy} className={LINK} onClick={() => { setGiving(h); setEditing(null); setWriting(null); }}>Give it to people…</button>}
              {h.is_active && <button type="button" disabled={busy} className={LINK} onClick={() => { setWriting(h.id); setGiving(null); setEditing(null); }}>Write its formula…</button>}
              <button type="button" disabled={busy} className={LINK} onClick={() => { setEditing({ id: h.id, draft: draftOf(h) }); setGiving(null); setWriting(null); }}>Change…</button>
              <Button variant="plain" size="none" flight={flight} disabled={busy} className={LINK}
                onClick={() => change(h, { is_active: !h.is_active }, h.is_active ? `${h.name} is switched off. Whoever has it keeps it until it is ended for them.` : `${h.name} is switched on.`)}>
                {h.is_active ? "Switch it off" : "Switch it on"}
              </Button>
              {!h.ever_given && <Button variant="plain" size="none" flight={flight} disabled={busy} className="text-2xs text-state-problem hover:underline" onClick={() => remove(h)}>Remove</Button>}
            </div>
          )}
          {writing === h.id && <PayHeadFormulaForm key={h.id} clientId={clientId} head={h} help={data?.formula} onCancel={() => setWriting(null)}
            onSaved={async (said) => { setWriting(null); setNote(said); await load(); }} />}
          {giving?.id === h.id && <GiveToPeople key={h.id} clientId={clientId} head={h} busy={busy} onCancel={() => setGiving(null)}
            onGive={(body, count) => write(() => api.payroll.givePayHead(h.id, { client_id: clientId, ...body }),
              `${h.name} is given to ${count === 1 ? "1 person" : `${count} people`}.`, () => setGiving(null))} />}
        </section>
      ))}
      {data && mayWrite && !editing && <Button size="sm" variant="secondary" onClick={() => { setEditing({ id: null, draft: EMPTY }); setGiving(null); setWriting(null); }}>Add a pay head</Button>}
      {data && editing && (
        <HeadForm key={editing.id ?? "new"} list={data} start={editing.draft} isNew={!editing.id} busy={busy} onCancel={() => setEditing(null)}
          onSave={(draft) => write(
            () => (editing.id ? api.payroll.changePayHead(editing.id, { client_id: clientId, ...draft }) : api.payroll.addPayHead({ client_id: clientId, ...draft })),
            `${draft.name.trim()} is saved.`, () => setEditing(null))} />
      )}
    </div>
  );
}

function HeadForm({ list, start, isNew, busy, onSave, onCancel }: {
  list: PayHeadList; start: Draft; isNew: boolean; busy: boolean; onSave: (draft: Draft) => Promise<void>; onCancel: () => void;
}) {
  const [d, setD] = useState<Draft>(start);
  const { flight } = useSingleFlight();
  const natures: PayHeadNature[] = arrayOrEmpty(d.side === "earning" ? list.earning_natures : list.deduction_natures);
  const chosen = natures.find((n) => n.key === d.nature);
  const set = (more: Partial<Draft>) => setD((was) => ({ ...was, ...more }));
  /** Choosing what it is fills the law's own answers in; the CA may then change them. */
  const choose = (key: string) => {
    const n = natures.find((x) => x.key === key);
    set({ nature: key, pf_wages: n?.pf_wages ?? false, esi_wages: n?.esi_wages ?? false, taxable: n?.taxable ?? true });
  };
  const tick = (label: string, key: "pf_wages" | "esi_wages" | "taxable") => (
    <label className="flex items-start gap-2 text-xs text-ps-body">
      <input type="checkbox" checked={d[key]} onChange={(e) => set({ [key]: e.target.checked })} className="mt-0.5" /> {label}
    </label>
  );
  /** The client's own rule, and nobody has said it yet (POST-A-998). */
  const unsaid = (d.side === "earning" ? d.follows_attendance : d.carries_forward) === null;
  return (
    <fieldset disabled={busy} className="rounded-xl border border-ps-border p-3 space-y-3">
      <legend className="px-1 text-2xs font-semibold text-ps-ink">{isNew ? "Add a pay head" : `Change ${start.name}`}</legend>
      <div className="grid grid-cols-2 gap-3 max-sm:grid-cols-1">
        <label className={LABEL}>Name on the payslip
          <Input value={d.name} maxLength={60} onChange={(e) => set({ name: e.target.value })} size="sm" className="mt-1" />
        </label>
        {isNew && (
          <label className={LABEL}>Added to pay or taken from it
            <Select value={d.side} onChange={(e) => setD({ ...EMPTY, name: d.name, side: e.target.value as Side })} size="sm" className="mt-1">
              <option value="earning">An allowance: added to pay</option>
              <option value="deduction">A deduction: taken from pay</option>
            </Select>
          </label>
        )}
        <label className={`${LABEL} sm:col-span-2`}>What it is
          <Select value={d.nature} onChange={(e) => choose(e.target.value)} size="sm" className="mt-1">
            <option value="">Choose</option>
            {natures.map((n) => <option key={n.key} value={n.key}>{n.label}</option>)}
          </Select>
        </label>
      </div>
      {chosen && <p className="text-2xs text-ps-label">{chosen.rule}</p>}
      {chosen && d.side === "earning" && (
        <div className="space-y-1.5">
          {tick("It is wages for provident fund", "pf_wages")}
          {tick("It is wages for ESI", "esi_wages")}
          {(chosen.key === "special_expenses" || !d.taxable) && tick("It is salary for income tax. Clear this only where it is no more than what the person spent on the job", "taxable")}
          <AskYesNo label="Is it cut by unpaid days?" value={d.follows_attendance} onFile={!isNew} yes="Yes, like the rest of the pay" no="No, it is paid whole"
            onChange={(v) => set({ follows_attendance: v })} />
        </div>
      )}
      {chosen && d.side === "deduction" && (
        <div className="space-y-1.5">
          <AskYesNo label="What a month cannot take" value={d.carries_forward} onFile={!isNew} yes="Is added to the next month" no="Is not carried on"
            onChange={(v) => set({ carries_forward: v })} />
          <p className="text-2xs text-ps-label">{list.carry_note} {list.deduction_note}</p>
        </div>
      )}
      {d.side === "deduction" && <p className="text-2xs text-ps-label">{list.not_a_head}</p>}
      <div className="flex items-center gap-3">
        <Button size="sm" flight={flight} disabled={busy || !d.name.trim() || !d.nature || unsaid} onClick={() => onSave(d)}>{busy ? "Saving…" : "Save"}</Button>
        <button type="button" onClick={onCancel} className="text-2xs text-ps-body hover:underline">Cancel</button>
      </div>
    </fieldset>
  );
}

type Person = { id: string; name: string; department?: string | null };

function GiveToPeople({ clientId, head, busy, onGive, onCancel }: {
  clientId: string; head: PayHead; busy: boolean;
  onGive: (body: { employee_ids: string[]; amount_paise: number | null; from_month: string }, count: number) => Promise<void>; onCancel: () => void;
}) {
  const [people, setPeople] = useState<Person[] | null>(null);
  const [picked, setPicked] = useState<string[]>([]);
  const [amount, setAmount] = useState("");
  const hasFormula = (head.formulas ?? []).length > 0;
  const [byFormula, setByFormula] = useState(hasFormula);
  const [from, setFrom] = useState("");
  const [error, setError] = useState<string | null>(null);
  const { flight } = useSingleFlight();
  const load = useCallback(async () => {
    try {
      const res = await api.payroll.listEmployees(clientId) as { data?: unknown };
      setPeople(arrayOrEmpty<Person>(res?.data));
    } catch (e) {
      setError(failureSentence(e, "Couldn't read the client's employees.", "read"));
    }
  }, [clientId]);
  useEffect(() => { void load(); }, [load]);

  async function give() {
    const paise = byFormula ? null : paiseFromRupeeInput(amount);
    if (!byFormula && (paise === null || paise <= 0)) { setError("The amount is not an amount."); return; }
    setError(null);
    await onGive({ employee_ids: picked, amount_paise: paise, from_month: from }, picked.length);
  }

  const everybody = people !== null && people.length > 0 && picked.length === people.length;
  return (
    <fieldset disabled={busy} className="mt-2 rounded-xl border border-ps-border p-3 space-y-3">
      <legend className="px-1 text-2xs font-semibold text-ps-ink">Give {head.name} to people</legend>
      {error && <Callout tone="problem">{error}</Callout>}
      <div className="grid grid-cols-2 gap-3 max-sm:grid-cols-1">
        {hasFormula && <label className={`${LABEL} sm:col-span-2`}>How the amount is found<AmountOrFormula byFormula={byFormula} onChange={setByFormula} /></label>}
        {!byFormula && (
          <label className={LABEL}>Amount a month (₹)
            <Input type="text" inputMode="decimal" value={amount} onChange={(e) => setAmount(e.target.value)} size="sm" className="mt-1" />
          </label>
        )}
        <label className={LABEL}>First salary month
          <Input type="month" value={from} onChange={(e) => setFrom(e.target.value)} size="sm" className="mt-1" />
        </label>
      </div>
      {people === null && !error && <LoadingRegion label="Loading the client's employees"><SkeletonText lines={2} /></LoadingRegion>}
      {people !== null && people.length === 0 && <p className="text-2xs text-ps-label">This client has no active employee.</p>}
      {people !== null && people.length > 0 && (
        <div className="max-h-56 overflow-y-auto rounded-lg border border-ps-border p-2 space-y-1" role="group" aria-label={`Who gets ${head.name}`}>
          <label className="flex items-center gap-2 text-xs font-medium text-ps-ink">
            <input type="checkbox" checked={everybody} onChange={() => setPicked(everybody ? [] : people.map((p) => p.id))} /> Everybody ({people.length})
          </label>
          {people.map((p) => (
            <label key={p.id} className="flex items-center gap-2 text-xs text-ps-body">
              <input type="checkbox" checked={picked.includes(p.id)}
                onChange={() => setPicked((was) => (was.includes(p.id) ? was.filter((x) => x !== p.id) : [...was, p.id]))} />
              {p.name}{p.department ? <span className="text-ps-label"> · {p.department}</span> : null}
            </label>
          ))}
        </div>
      )}
      <div className="flex items-center gap-3">
        <Button size="sm" flight={flight} disabled={busy || picked.length === 0 || (!byFormula && !amount.trim()) || !from} onClick={() => give()}>
          {busy ? "Saving…" : picked.length === 1 ? "Give it to 1 person" : `Give it to ${picked.length} people`}
        </Button>
        <button type="button" onClick={onCancel} className="text-2xs text-ps-body hover:underline">Cancel</button>
      </div>
    </fieldset>
  );
}

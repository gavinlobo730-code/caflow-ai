"use client";

/**
 * WHAT THE CLIENT'S STAFF MAY CLAIM FOR (POST-B-149): each kind, what it is in law, its limits, and whether it comes out of a flexible benefit. What each nature counts for
 * is proposed by the server with the rule that says so; the CA's own answers are what payroll reads.
 */
import { useCallback, useEffect, useState } from "react";
import { claimsApi, type ClaimKind, type ClaimKindInput, type ClaimSetup, type TaxFree } from "@/lib/api/claims";
import { objectWithLists } from "@/lib/api/shape";
import { failureSentence } from "@/lib/api/failureSentence";
import { useSingleFlight } from "@/lib/async/useSingleFlight";
import { usePermissions } from "@/lib/auth/AuthContext";
import { formatPaise } from "@/lib/money/format";
import { paiseFromRupeeInput, rupeeInputFromPaise } from "@/lib/money/rupeeInput";
import { LABEL, LINK } from "@/components/payroll/leaveShared";
import { Button } from "@/components/ui/button";
import { Callout } from "@/components/ui/callout";
import { confirmDialog } from "@/components/ui/confirm-dialog";
import { Input, Select } from "@/components/ui/field";
import { LoadingRegion, SkeletonText } from "@/components/ui/skeleton";
import { EmptyState } from "@/components/ui/states";

/** A kind being written: what it is has not been chosen yet. */
type Draft = Omit<ClaimKindInput, "nature"> & { nature: ClaimKindInput["nature"] | "" };
const EMPTY: Draft = {
  name: "", nature: "", pf_wages: false, esi_wages: false, tax_free: "none", is_flexible: false, needs_bill: true, month_limit_paise: null, year_limit_paise: null, is_active: true,
};
const inputOf = (k: ClaimKind): ClaimKindInput => ({
  name: k.name, nature: k.nature, pf_wages: k.pf_wages, esi_wages: k.esi_wages, tax_free: k.tax_free, is_flexible: k.is_flexible, needs_bill: k.needs_bill,
  month_limit_paise: k.month_limit_paise, year_limit_paise: k.year_limit_paise, is_active: k.is_active,
});

function inWords(k: ClaimKind, setup: ClaimSetup): string {
  const wages = [k.pf_wages ? "provident fund" : "", k.esi_wages ? "ESI" : ""].filter(Boolean);
  const limits = [k.month_limit_paise ? `${formatPaise(k.month_limit_paise)} a month` : "", k.year_limit_paise ? `${formatPaise(k.year_limit_paise)} a year` : ""].filter(Boolean);
  return [setup.natures.find((n) => n.key === k.nature)?.label ?? k.nature, setup.tax_words[k.tax_free], wages.length ? `Wages for ${wages.join(" and ")}` : "Not wages for provident fund or ESI",
    limits.length ? `Up to ${limits.join(" and ")}` : "No limit", k.is_flexible ? "Out of the flexible benefit" : "", k.needs_bill ? "Needs a bill" : "No bill needed"].filter(Boolean).join(". ") + ".";
}

export function ClaimKindsCard({ clientId }: { clientId: string }) {
  const { can } = usePermissions();
  const mayWrite = can("payroll", "write");
  const [data, setData] = useState<ClaimSetup | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [note, setNote] = useState<string | null>(null);
  const [editing, setEditing] = useState<{ id: string | null; draft: Draft } | null>(null);
  const [busy, setBusy] = useState(false);
  const { flight } = useSingleFlight();

  const load = useCallback(async () => {
    setError(null);
    try {
      const res = await claimsApi.setup(clientId);
      const read = objectWithLists<ClaimSetup>(res.data, "kinds", "natures");
      if (read) setData(read); else setError("Couldn't read what the client's staff may claim for.");
    } catch (e) {
      setError(failureSentence(e, "Couldn't read what the client's staff may claim for.", "read"));
    }
  }, [clientId]);
  useEffect(() => { void load(); }, [load]);

  async function write(send: () => Promise<{ success: boolean; error?: string | null }>, said: string) {
    setBusy(true); setError(null); setNote(null);
    try {
      const res = await send();
      if (!res.success) { setError(res.error || "That did not save."); return; }
      setEditing(null);
      setNote(said);
      await load();
    } catch (e) {
      setError(failureSentence(e, "That did not save.", "write"));
    } finally {
      setBusy(false);
    }
  }

  async function remove(k: ClaimKind) {
    const sure = await confirmDialog({ title: `Remove ${k.name}?`, message: "Only a kind nobody has claimed under is removed. Switch it off to keep its claims.", confirmLabel: "Remove" });
    if (sure) await write(() => claimsApi.removeKind(clientId, k.id), `${k.name} is removed.`);
  }

  return (
    <div className="bg-white rounded-xl border border-ps-border p-4 space-y-3 shadow-sm">
      <div>
        <h2 className="text-sm font-semibold text-ps-ink">Expense claims</h2>
        <p className="text-2xs text-ps-label mt-0.5">
          What this client&apos;s staff may claim back, such as client visits or a phone bill. They claim in the employee portal with the bill; you or the person they report to approves it,
          and the next payroll pays it.
        </p>
      </div>
      {error && <Callout tone="problem">{error}</Callout>}
      {note && !error && <p role="status" className="text-2xs text-ps-label">{note}</p>}
      {!data && !error && <LoadingRegion label="Loading what the client's staff may claim for"><SkeletonText lines={2} /></LoadingRegion>}
      {data && (data.kinds ?? []).length === 0 && <EmptyState className="py-4" title="Nothing may be claimed yet" description="Add a kind of claim and the employee portal starts to offer it." />}
      {data && (data.kinds ?? []).map((k) => (
        <section key={k.id} aria-label={k.name} className="border-t border-ps-border pt-3 text-xs text-ps-body">
          <p className="font-medium text-ps-ink">{k.name}{k.is_active ? "" : <span className="font-normal text-ps-label"> · switched off</span>}</p>
          <p className="text-2xs text-ps-label mt-0.5">{inWords(k, data)}</p>
          {mayWrite && (
            <div className="mt-1.5 flex flex-wrap gap-3">
              <button type="button" disabled={busy} className={LINK} onClick={() => setEditing({ id: k.id, draft: inputOf(k) })}>Change…</button>
              <Button variant="plain" size="none" flight={flight} disabled={busy} className={LINK}
                onClick={() => write(() => claimsApi.changeKind(clientId, k.id, { ...inputOf(k), is_active: !k.is_active }), k.is_active ? `${k.name} is switched off.` : `${k.name} is switched on.`)}>
                {k.is_active ? "Switch it off" : "Switch it on"}
              </Button>
              <Button variant="plain" size="none" flight={flight} disabled={busy} className="text-2xs text-state-problem hover:underline" onClick={() => remove(k)}>Remove…</Button>
            </div>
          )}
        </section>
      ))}
      {data && mayWrite && !editing && <Button size="sm" variant="secondary" onClick={() => setEditing({ id: null, draft: EMPTY })}>Add a kind of claim</Button>}
      {data && editing && (
        <KindForm key={editing.id ?? "new"} setup={data} start={editing.draft} isNew={!editing.id} busy={busy} onCancel={() => setEditing(null)}
          onSave={(draft) => write(() => (editing.id ? claimsApi.changeKind(clientId, editing.id, draft) : claimsApi.addKind(clientId, draft)), `${draft.name.trim()} is saved.`)} />
      )}
    </div>
  );
}

function KindForm({ setup, start, isNew, busy, onSave, onCancel }: {
  setup: ClaimSetup; start: Draft; isNew: boolean; busy: boolean; onSave: (draft: ClaimKindInput) => Promise<void>; onCancel: () => void;
}) {
  const [d, setD] = useState<Draft>(start);
  const [month, setMonth] = useState(start.month_limit_paise ? rupeeInputFromPaise(start.month_limit_paise) : "");
  const [year, setYear] = useState(start.year_limit_paise ? rupeeInputFromPaise(start.year_limit_paise) : "");
  const [problem, setProblem] = useState<string | null>(null);
  const { flight } = useSingleFlight();
  const chosen = setup.natures.find((n) => n.key === d.nature);
  const set = (more: Partial<Draft>) => setD((was) => ({ ...was, ...more }));
  /** Choosing what it is fills the law's own answers in; the CA may then change them. */
  const choose = (key: string) => {
    const n = setup.natures.find((x) => x.key === key);
    set({ nature: n?.key ?? "", pf_wages: n?.pf_wages ?? false, esi_wages: n?.esi_wages ?? false, tax_free: n?.tax_free ?? "none" });
  };
  const tick = (label: string, key: "pf_wages" | "esi_wages" | "is_flexible" | "needs_bill") => (
    <label className="flex items-start gap-2 text-xs text-ps-body"><input type="checkbox" checked={d[key]} onChange={(e) => set({ [key]: e.target.checked })} className="mt-0.5" /> {label}</label>
  );
  const taxChoices = (["both", "old", "none"] as TaxFree[]).filter((t) => t === "none" || chosen?.tax_free === "both" || chosen?.tax_free === t);

  async function save() {
    const monthPaise = month.trim() === "" ? null : paiseFromRupeeInput(month);
    const yearPaise = year.trim() === "" ? null : paiseFromRupeeInput(year);
    if ((month.trim() !== "" && !monthPaise) || (year.trim() !== "" && !yearPaise)) { setProblem("A limit is an amount more than nothing, or left empty."); return; }
    if (!d.nature) { setProblem("Choose what it is."); return; }
    setProblem(null);
    await onSave({ ...d, nature: d.nature, month_limit_paise: monthPaise, year_limit_paise: yearPaise });
  }

  return (
    <fieldset disabled={busy} className="rounded-xl border border-ps-border p-3 space-y-3">
      <legend className="px-1 text-2xs font-semibold text-ps-ink">{isNew ? "Add a kind of claim" : `Change ${start.name}`}</legend>
      {problem && <Callout tone="problem">{problem}</Callout>}
      <div className="grid grid-cols-2 gap-3 max-sm:grid-cols-1">
        <label className={LABEL}>Name on the payslip
          <Input value={d.name} maxLength={60} onChange={(e) => set({ name: e.target.value })} size="sm" className="mt-1" />
        </label>
        <label className={LABEL}>What it is
          <Select value={d.nature} onChange={(e) => choose(e.target.value)} size="sm" className="mt-1">
            <option value="">Choose</option>
            {setup.natures.map((n) => <option key={n.key} value={n.key}>{n.label}</option>)}
          </Select>
        </label>
        <label className={LABEL}>Most for a month (₹, empty for no limit)
          <Input type="text" inputMode="decimal" value={month} onChange={(e) => setMonth(e.target.value)} size="sm" className="mt-1" />
        </label>
        <label className={LABEL}>Most for a year (₹, empty for no limit)
          <Input type="text" inputMode="decimal" value={year} onChange={(e) => setYear(e.target.value)} size="sm" className="mt-1" />
        </label>
      </div>
      {chosen && (
        <div className="space-y-1.5">
          <p className="text-2xs text-ps-label">{chosen.rule}</p>
          <label className={LABEL}>Income tax
            <Select value={d.tax_free} onChange={(e) => set({ tax_free: e.target.value as TaxFree })} size="sm" className="mt-1 max-w-md">
              {taxChoices.map((t) => <option key={t} value={t}>{setup.tax_words[t]}</option>)}
            </Select>
          </label>
          {tick("It is wages for provident fund", "pf_wages")}
          {tick("It is wages for ESI", "esi_wages")}
          <p className="text-2xs text-ps-label">{chosen.wages_rule}</p>
          {tick("A bill must come with every claim", "needs_bill")}
          {tick("It comes out of the person's flexible benefit for the year", "is_flexible")}
          {d.is_flexible && <p className="text-2xs text-ps-label">{setup.unclaimed}</p>}
        </div>
      )}
      <div className="flex items-center gap-3">
        <Button size="sm" flight={flight} disabled={busy || !d.name.trim() || !d.nature} onClick={() => save()}>{busy ? "Saving…" : "Save"}</Button>
        <button type="button" onClick={onCancel} className="text-2xs text-ps-body hover:underline">Cancel</button>
      </div>
    </fieldset>
  );
}
